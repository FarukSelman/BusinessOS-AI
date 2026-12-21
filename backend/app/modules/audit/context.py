"""
Who is acting, from where: the context every audit row is stamped with.

AuditContextMiddleware puts ONE mutable AuditContext object in a contextvar at
the start of each HTTP request. get_current_user and get_business_membership
then fill in the user, role and business ON THAT OBJECT.

Why a mutable object and not separate contextvars: FastAPI runs sync
dependencies and sync endpoints in a thread pool, each call with a COPY of the
context. A contextvar set inside a dependency is therefore lost before the
endpoint runs; a field changed on an object that the middleware already put in
the context is seen by every copy.

Outside a request (Celery, scripts) there is no object until audit_scope()
creates one; rows written without any context get source "system".
"""
import contextvars
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.modules.audit.masking import client_summary, ip_prefix

SOURCES = ("api", "ai_agent", "system", "celery", "public")


@dataclass
class AuditContext:
    request_id: str | None = None
    ip_prefix: str | None = None
    client: str | None = None
    source: str = "system"
    actor_user_id: uuid.UUID | None = None
    actor_role: str | None = None
    business_id: uuid.UUID | None = None
    is_member: bool | None = None  # False: signed in, but not a member of the business in the path
    meta: dict[str, Any] = field(default_factory=dict)
    bind: Any = None  # engine of the request's session, for writes outside the business transaction


_context: contextvars.ContextVar[AuditContext | None] = contextvars.ContextVar("audit_context", default=None)
_disabled: contextvars.ContextVar[bool] = contextvars.ContextVar("audit_disabled", default=False)


def current() -> AuditContext | None:
    return _context.get()


def is_disabled() -> bool:
    return _disabled.get()


def set_actor(user_id, bind=None) -> None:
    """Called by get_current_user once the token's user is loaded."""
    ctx = _context.get()
    if ctx is None:
        return
    ctx.actor_user_id = user_id
    if bind is not None:
        ctx.bind = bind


def set_membership(business_id, role, bind=None) -> None:
    """Called by get_business_membership: business from the path, the member's role at this moment."""
    ctx = _context.get()
    if ctx is None:
        return
    ctx.business_id = business_id
    ctx.is_member = role is not None
    ctx.actor_role = getattr(role, "value", role)
    if bind is not None:
        ctx.bind = bind


@contextmanager
def audit_scope(*, source: str | None = None, actor_user_id=None, actor_role=None, meta: dict | None = None):
    """
    Overrides the source / actor / meta for the writes inside the block, e.g.
    an AI draft being approved (source "ai_agent", meta.agent_action_id) or a
    Celery task (source "celery"). Restores the previous values afterwards.
    """
    if source is not None and source not in SOURCES:
        raise ValueError(f"unknown audit source: {source}")
    ctx = _context.get()
    token = None
    if ctx is None:
        ctx = AuditContext()
        token = _context.set(ctx)
    saved = (ctx.source, ctx.actor_user_id, ctx.actor_role, ctx.meta)
    if source is not None:
        ctx.source = source
    if actor_user_id is not None:
        ctx.actor_user_id = actor_user_id
    if actor_role is not None:
        ctx.actor_role = getattr(actor_role, "value", actor_role)
    if meta:
        ctx.meta = {**ctx.meta, **meta}
    try:
        yield ctx
    finally:
        ctx.source, ctx.actor_user_id, ctx.actor_role, ctx.meta = saved
        if token is not None:
            _context.reset(token)


@contextmanager
def audit_disabled():
    """No automatic rows inside the block (demo seed: thousands of generated records are not 'changes')."""
    token = _disabled.set(True)
    try:
        yield
    finally:
        _disabled.reset(token)


# ---------------------------------------------------------------- middleware

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class AuditContextMiddleware:
    """Pure ASGI middleware (runs in the same task as the endpoint, so the contextvar is visible there)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        given = headers.get(b"x-request-id", b"").decode("latin-1")
        request_id = given if _REQUEST_ID.match(given) else str(uuid.uuid4())
        client = scope.get("client")
        path = scope.get("path", "")
        ctx = AuditContext(
            request_id=request_id,
            ip_prefix=ip_prefix(client[0] if client else None),
            client=client_summary(headers.get(b"user-agent", b"").decode("latin-1")),
            source="public" if "/public/" in path else "api",
        )
        token = _context.set(ctx)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                message["headers"] = list(message["headers"]) + [(b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            _context.reset(token)
