"""
Audit rows that are not part of a business transaction.

A failed sign-in and a 403 end with an exception, so the request's transaction
is rolled back; their rows are written in a separate short session and
committed on their own. These writes are fail-open: an error goes to the
application log and never blocks the sign-in or changes the 403 response.
"""
import logging
import re

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.modules.audit import context
from app.modules.audit.masking import subject_hash
from app.modules.audit.models import AuditLog
from app.shared.security.rate_limit import RateLimiter

logger = logging.getLogger(__name__)

FORBIDDEN_WINDOW_SECONDS = 60
_forbidden_limiter = None
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _limiter() -> RateLimiter:
    global _forbidden_limiter
    if _forbidden_limiter is None:
        from app.core.config import settings

        _forbidden_limiter = RateLimiter(settings.RATE_LIMIT_REDIS_URL, prefix="audit403")
    return _forbidden_limiter


def route_of(path: str) -> str:
    """'/api/v1/businesses/<uuid>/expenses' -> '/api/v1/businesses/{id}/expenses'."""
    return _UUID.sub("{id}", path)[:200]


def write_independent(bind, **row) -> bool:
    """Inserts one row in its own transaction. Returns False (and logs) on any error."""
    if bind is None:
        logger.warning("audit: no database bind for %s, row not written", row.get("action"))
        return False
    try:
        with Session(bind=bind) as session:
            session.execute(insert(AuditLog.__table__).values(**row))
            session.commit()
        return True
    except Exception:  # fail-open by design (decision 4)
        logger.exception("audit: could not write %s row", row.get("action"))
        return False


def _request_fields() -> dict:
    ctx = context.current()
    return {
        "request_id": ctx.request_id if ctx else None,
        "ip_prefix": ctx.ip_prefix if ctx else None,
        "client": ctx.client if ctx else None,
    }


def record_login(bind, *, success: bool, email: str | None, user_id=None, method: str = "password",
                 reason: str | None = None) -> bool:
    """login_success / login_failure. The e-mail is stored only as an HMAC (subject_hash)."""
    meta = {"method": method}
    if reason:
        meta["reason"] = reason
    return write_independent(
        bind,
        business_id=None,
        actor_user_id=user_id,
        actor_role=None,
        source="api",
        action="login_success" if success else "login_failure",
        entity_type="user" if user_id else None,
        entity_id=user_id,
        meta=meta,
        subject_hash=None if success else subject_hash(email),
        **_request_fields(),
    )


def record_forbidden(method: str, path: str, message: str) -> bool:
    """
    access_denied for a business route, at most once per minute per
    business + user + method + route (shared Redis counter, in-process fallback).
    """
    ctx = context.current()
    if ctx is None or ctx.business_id is None or ctx.actor_user_id is None:
        return False  # not a business route, or not signed in (that is a 401)
    route = route_of(path)
    identity = f"{ctx.business_id}:{ctx.actor_user_id}:{method}:{route}"
    try:
        if not _limiter().hit("forbidden", identity, 1, FORBIDDEN_WINDOW_SECONDS):
            return False
    except Exception:
        logger.exception("audit: 403 throttle failed")
    meta = {"method": method, "route": route, "message": message[:200]}
    actor, hashed = ctx.actor_user_id, None
    if ctx.is_member is False:
        # KVKK: the business' admins must not learn who a stranger is. Keep the
        # attempt in this business' log, but only as an HMAC of the user id.
        actor, hashed = None, subject_hash(f"user:{ctx.actor_user_id}")
        meta["non_member"] = True
    return write_independent(
        ctx.bind,
        business_id=ctx.business_id,
        actor_user_id=actor,
        actor_role=ctx.actor_role,
        source=ctx.source if ctx.source in ("api", "public") else "api",
        action="access_denied",
        meta=meta,
        subject_hash=hashed,
        **_request_fields(),
    )
