"""
Audit log (app/modules/audit): context on real requests (sync and async
endpoints), same-transaction rollback and fail-closed, masking, no secrets,
append-only trigger, retention, read API (RBAC, scope, filters, paging), the
login / 403 / AI-draft events, and the classification of every table / column.

Integration tests use PostgreSQL and are skipped when it is unreachable.
"""
import json
import re
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import Depends
from sqlalchemy import JSON, Text, func, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.agent_actions.models import AgentAction
from app.modules.audit import context, listener
from app.modules.audit.context import audit_disabled, audit_scope
from app.modules.audit.masking import client_summary, ip_prefix, mask_email, mask_phone, subject_hash
from app.modules.audit.models import AuditLog
from app.modules.audit.policy import AUDITED, NOT_AUDITED, SECRET_NAME
from app.modules.audit.retention import allow_purge, purge_expired
from app.modules.business.models import Business
from app.modules.customer_tags.models import CustomerTag
from app.modules.customers.models import Customer
from app.modules.expenses.models import Expense
from app.modules.invitation.models import Invitation
from app.modules.membership.models import Membership
from app.modules.user.models import User
from app.shared.enums.membership import MembershipRole
from app.shared.enums.user import UserStatus
from app.shared.security.business import get_business_membership
from app.shared.security.password import hash_password
from tests.pg_support import API, auth, make_client, make_engine, release_client

PASSWORD = "Denetim-Test-123"


@pytest.fixture(scope="module")
def engine():
    eng = make_engine()
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def db(engine):
    s = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    yield s
    s.close()


@pytest.fixture
def client(engine):
    with make_client(engine) as c:
        yield c
    release_client()


class World:
    pass


def make_world(db) -> World:
    sfx = uuid.uuid4().hex[:8]
    w = World()
    w.biz = Business(name="Denetim", slug=f"au-{sfx}", industry="beauty", email=f"b-{sfx}@example.com", phone="0")
    db.add(w.biz)
    db.flush()
    for role in MembershipRole:
        u = User(first_name=role.value.title(), last_name="Test", email=f"{role.value.lower()}-{sfx}@example.com",
                 password_hash=hash_password(PASSWORD), status=UserStatus.ACTIVE)
        db.add(u)
        db.flush()
        db.add(Membership(user_id=u.id, business_id=w.biz.id, role=role))
        setattr(w, role.value.lower(), u)
    db.commit()
    return w


@pytest.fixture
def w(db):
    return make_world(db)


def logs(db, **where):
    db.expire_all()
    stmt = select(AuditLog).order_by(AuditLog.id)
    for key, value in where.items():
        stmt = stmt.where(getattr(AuditLog, key) == value)
    return db.scalars(stmt).all()


def biz_url(w, path=""):
    return f"{API}/businesses/{w.biz.id}{path}"


# ---------------------------------------------------------------- context on real requests

def test_sync_endpoint_fills_actor_and_role(client, db, w):
    response = client.post(biz_url(w, "/customers"), headers={**auth(w.employee), "User-Agent":
                           "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"},
                           json={"name": "Ayşe Yılmaz", "phone": "0532 123 45 67", "email": "ayse@example.com"})
    assert response.status_code == 201, response.text
    customer_id = uuid.UUID(response.json()["id"])
    [row] = logs(db, entity_id=customer_id)
    assert row.action == "create" and row.entity_type == "customer"
    assert row.actor_user_id == w.employee.id
    assert row.actor_role == "EMPLOYEE"
    assert row.business_id == w.biz.id
    assert row.source == "api"
    assert row.request_id == response.headers["x-request-id"]
    assert row.client == "Chrome 131 / Windows"


@pytest.fixture
def async_probe():
    """A test-only async route that writes through the ORM (no async write route exists in the app today)."""
    path = f"{API}/businesses/{{business_id}}/__audit_async_probe"

    async def probe(business_id: uuid.UUID, membership: Membership = Depends(get_business_membership),
                    db: Session = Depends(get_db)):
        tag = CustomerTag(business_id=business_id, name=f"async-{uuid.uuid4().hex[:6]}", color="#000000")
        db.add(tag)
        db.commit()
        return {"id": str(tag.id)}

    app.add_api_route(path, probe, methods=["POST"])
    yield path
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != path]


def test_async_endpoint_fills_actor_and_role(client, db, w, async_probe):
    response = client.post(async_probe.replace("{business_id}", str(w.biz.id)), headers=auth(w.admin))
    assert response.status_code == 200, response.text
    [row] = logs(db, entity_id=uuid.UUID(response.json()["id"]))
    assert row.actor_user_id == w.admin.id
    assert row.actor_role == "ADMIN"
    assert row.entity_type == "customer_tag" and row.source == "api"


def test_public_paths_get_the_public_source():
    seen = {}
    path = f"{API}/public/__audit_source_probe"

    def probe():
        seen["source"] = context.current().source
        return {}

    app.add_api_route(path, probe, methods=["GET"])
    try:
        from fastapi.testclient import TestClient

        with TestClient(app) as c:
            assert c.get(path).status_code == 200
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != path]
    assert seen["source"] == "public"


def test_given_request_id_is_kept_and_a_bad_one_replaced(client, w):
    good = client.get(biz_url(w, "/customers"), headers={**auth(w.owner), "X-Request-ID": "abc-123"})
    assert good.headers["x-request-id"] == "abc-123"
    bad = client.get(biz_url(w, "/customers"), headers={**auth(w.owner), "X-Request-ID": "x" * 100})
    assert uuid.UUID(bad.headers["x-request-id"])



def test_request_id_header_is_exposed_to_the_browser(client, w):
    response = client.get(biz_url(w, "/customers"), headers={**auth(w.owner), "Origin": "http://localhost:3000"})
    exposed = response.headers["access-control-expose-headers"].lower()
    assert "x-request-id" in exposed and "x-total-count" in exposed

# ---------------------------------------------------------------- transaction

def test_rollback_removes_the_audit_row_too(db, w):
    with audit_scope(source="system"):
        customer = Customer(business_id=w.biz.id, name="Geri Alınacak")
        db.add(customer)
        db.flush()
        customer_id = customer.id
        assert len(logs(db, entity_id=customer_id)) == 1  # visible inside the transaction
        db.rollback()
    assert logs(db, entity_id=customer_id) == []


def test_audit_failure_rolls_the_business_change_back(db, w, monkeypatch):
    """Fail-closed: if the audit row cannot be written, the change is not saved either."""
    real = listener.build_row

    def broken(obj, kind, ctx):
        row = real(obj, kind, ctx)
        return row and {**row, "source": "not-a-source"}  # violates ck_audit_logs_source

    monkeypatch.setattr(listener, "build_row", broken)
    name = f"Kaydedilmeyecek {uuid.uuid4().hex[:6]}"
    db.add(Customer(business_id=w.biz.id, name=name))
    with pytest.raises(DBAPIError):
        db.commit()
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Customer).where(Customer.name == name)) == 0


def test_disabled_scope_writes_no_rows(db, w):
    with audit_disabled():
        customer = Customer(business_id=w.biz.id, name="Sessiz")
        db.add(customer)
        db.commit()
    assert logs(db, entity_id=customer.id) == []


def test_update_soft_delete_and_restore(db, w):
    customer = Customer(business_id=w.biz.id, name="Durum")
    db.add(customer)
    db.commit()
    customer.name = "Durum 2"
    db.commit()
    customer.is_deleted = True
    db.commit()
    customer.is_deleted = False
    db.commit()
    db.commit()  # nothing changed: no row
    rows = logs(db, entity_id=customer.id)
    assert [r.action for r in rows] == ["create", "update", "delete", "restore"]
    assert rows[1].changes == {"name": {"old": "Durum", "new": "Durum 2"}}
    assert rows[1].source == "system"  # no request, no scope


def test_hard_delete_keeps_a_masked_snapshot(db, w):
    customer = Customer(business_id=w.biz.id, name="Silinecek", phone="0532 765 43 21", notes="alerji: lateks")
    db.add(customer)
    db.commit()
    db.delete(customer)
    db.commit()
    row = logs(db, entity_id=customer.id)[-1]
    assert row.action == "delete"
    assert row.changes["name"] == {"old": "Silinecek"}
    assert row.changes["phone"] == {"old": "0*** *** ** 21"}
    assert row.changes["notes"] == {"changed": True}


# ---------------------------------------------------------------- masking and secrets

def test_mask_helpers():
    assert mask_phone("+90 532 123 45 12") == "+90 *** *** ** 12"
    assert mask_phone("05321234512") == "0********12"
    assert mask_phone("123") == "***"
    assert mask_email("ayse.yilmaz@gmail.com") == "a***@g***.com"
    assert mask_email("x@localhost") == "x***@l***"
    assert ip_prefix("203.0.113.77") == "203.0.113.0"
    assert ip_prefix("2001:db8:85a3:8d3:1319:8a2e:370:7348") == "2001:db8:85a3::"
    assert ip_prefix("::ffff:198.51.100.9") == "198.51.100.0"
    assert ip_prefix("testclient") is None
    ua = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML) Chrome/131.0 Mobile Safari/537.36"
    assert client_summary(ua) == "Chrome 131 / Android"
    assert client_summary("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18.0 Mobile/15E148 Safari/604.1") \
        == "Safari 18 / iOS"
    assert subject_hash("Ayse@Example.com ") == subject_hash("ayse@example.com")
    assert len(subject_hash("ayse@example.com")) == 64


def test_phone_email_masked_and_free_text_redacted_in_a_real_update(client, db, w):
    created = client.post(biz_url(w, "/customers"), headers=auth(w.owner),
                          json={"name": "Maske Test", "phone": "0532 111 22 33", "email": "maske@example.com",
                                "notes": "hamile, 2. ay"})
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    updated = client.patch(biz_url(w, f"/customers/{cid}"), headers=auth(w.owner),
                           json={"phone": "0532 999 88 77", "email": "yeni.adres@example.com", "notes": "değişti"})
    assert updated.status_code == 200, updated.text
    create_row, update_row = logs(db, entity_id=uuid.UUID(cid))
    stored = db.get(Customer, uuid.UUID(cid))
    assert update_row.action == "update"
    assert update_row.changes["phone"]["new"] == mask_phone(stored.phone)
    assert update_row.changes["phone"]["new"].endswith("77") and "999" not in update_row.changes["phone"]["new"]
    assert update_row.changes["email"] == {"old": "m***@e***.com", "new": "y***@e***.com"}
    assert update_row.changes["notes"] == {"changed": True}
    assert create_row.changes["notes"] == {"changed": True}
    dump = json.dumps([create_row.changes, update_row.changes], ensure_ascii=False)
    for raw in ("111 22", "999 88", "maske@", "yeni.adres", "hamile", "değişti"):
        assert raw not in dump


def test_no_password_hash_token_or_email_in_any_row(client, db, w):
    # failed and successful sign-in, an invitation with a token, a user written by the ORM
    client.post(f"{API}/auth/login", data={"username": w.owner.email, "password": "yanlis-sifre"})
    client.post(f"{API}/auth/login", data={"username": w.owner.email, "password": PASSWORD})
    token = f"tok-{uuid.uuid4().hex}"
    db.add(Invitation(business_id=w.biz.id, email="davet.edilen@example.com", role=MembershipRole.EMPLOYEE,
                      token=token, expires_at=datetime.now(UTC) + timedelta(days=7)))
    w.owner.password_hash = hash_password("baska-sifre-456")
    db.commit()

    rows = db.execute(text("select row_to_json(a)::text from audit_logs a")).scalars().all()
    dump = "\n".join(rows)
    assert token not in dump
    assert w.owner.password_hash not in dump and "$2b$" not in dump and "$argon2" not in dump
    assert w.owner.email not in dump and "davet.edilen" not in dump
    assert PASSWORD not in dump and "yanlis-sifre" not in dump
    [invitation_row] = logs(db, entity_type="invitation")
    assert "token" not in invitation_row.changes
    assert invitation_row.changes["email"] == {"new": "d***@e***.com"}


def test_secret_names_are_always_dropped():
    for name in ("password_hash", "access_token", "api_key", "client_secret", "embedding", "hash"):
        assert SECRET_NAME.search(name), name
    for name in ("phone", "name", "whatsapp_opt_in", "cash_register_id"):
        assert not SECRET_NAME.search(name), name


# ---------------------------------------------------------------- append-only trigger

@pytest.fixture
def one_row(db, w):
    db.execute(insert(AuditLog.__table__).values(business_id=w.biz.id, source="system", action="create"))
    db.commit()
    return db.scalar(select(func.max(AuditLog.id)))


def test_trigger_refuses_update(db, one_row):
    with pytest.raises(DBAPIError, match="append-only: UPDATE"):
        db.execute(text("update audit_logs set action = 'delete' where id = :i"), {"i": one_row})
    db.rollback()


def test_trigger_refuses_truncate(db, one_row):
    with pytest.raises(DBAPIError, match="append-only: TRUNCATE"):
        db.execute(text("truncate audit_logs"))
    db.rollback()


def test_trigger_refuses_delete_without_purge_flag(db, one_row):
    with pytest.raises(DBAPIError, match="append-only: DELETE"):
        db.execute(text("delete from audit_logs where id = :i"), {"i": one_row})
    db.rollback()
    allow_purge(db)
    assert db.execute(text("delete from audit_logs where id = :i"), {"i": one_row}).rowcount == 1
    db.commit()
    # the flag is LOCAL: the next transaction is refused again
    db.execute(insert(AuditLog.__table__).values(source="system", action="create"))
    db.commit()
    with pytest.raises(DBAPIError):
        db.execute(text("delete from audit_logs"))
    db.rollback()


# ---------------------------------------------------------------- retention

def test_purge_deletes_only_expired_rows_and_records_itself(db, w, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "AUDIT_RETENTION_DAYS", 365)
    monkeypatch.setattr(settings, "AUDIT_SECURITY_RETENTION_DAYS", 180)
    now = datetime.now(UTC)
    marker = uuid.uuid4()

    def add(days_ago, action):
        db.execute(insert(AuditLog.__table__).values(
            occurred_at=now - timedelta(days=days_ago), business_id=marker, source="system", action=action))

    add(400, "update")         # general, expired
    add(300, "update")         # general, kept
    add(200, "login_failure")  # security, expired
    add(200, "access_denied")  # security, expired
    add(100, "login_success")  # security, kept
    db.commit()

    with audit_scope(source="celery"):
        result = purge_expired(db, now=now)

    assert result["deleted_general"] >= 1 and result["deleted_security"] >= 2
    left = sorted(r.action for r in logs(db, business_id=marker))
    assert left == ["login_success", "update"]
    purge = logs(db, action="purge")[-1]
    assert purge.source == "celery" and purge.meta["deleted_security"] == result["deleted_security"]
    assert purge_expired(db, now=now)["deleted_general"] == 0  # idempotent


def test_purge_task_is_scheduled():
    from app.workers.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["purge-expired-audit-logs"]
    assert entry["task"] == "audit.purge_expired"


# ---------------------------------------------------------------- read API

@pytest.mark.parametrize("role", ["employee", "viewer"])
def test_employee_and_viewer_get_403(client, w, role):
    response = client.get(biz_url(w, "/audit-logs"), headers=auth(getattr(w, role)))
    assert response.status_code == 403
    assert response.json()["message"] == "Bu işlem yalnızca işletme sahibi ve yöneticilere açıktır."


def test_no_write_methods_on_the_log(client, w):
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        response = client.request(method, biz_url(w, "/audit-logs"), headers=auth(w.owner))
        assert response.status_code == 405, method


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_owner_and_admin_read_their_business_only(client, db, w, role):
    other = make_world(db)
    db.add_all([Customer(business_id=w.biz.id, name="Bizim"), Customer(business_id=other.biz.id, name="Onların")])
    db.commit()
    response = client.get(biz_url(w, "/audit-logs"), headers=auth(getattr(w, role)))
    assert response.status_code == 200, response.text
    items = response.json()
    assert items
    names = [i["changes"]["name"]["new"] for i in items if i["entity_type"] == "customer"]
    assert names == ["Bizim"]
    assert "subject_hash" not in items[0]
    # another business' owner cannot read this one
    assert client.get(biz_url(w, "/audit-logs"), headers=auth(other.owner)).status_code == 403


def test_filters_and_paging(client, db, w):
    for i in range(5):
        db.add(Customer(business_id=w.biz.id, name=f"Sayfa {i}"))
    db.commit()
    with audit_scope(actor_user_id=w.admin.id, actor_role="ADMIN"):
        db.add(CustomerTag(business_id=w.biz.id, name="filtre", color="#111111"))
        db.commit()
    h = auth(w.owner)
    page = client.get(biz_url(w, "/audit-logs"), headers=h, params={"entity_type": "customer", "size": 2, "page": 2})
    assert page.status_code == 200
    assert page.headers["X-Total-Count"] == "5" and len(page.json()) == 2
    by_actor = client.get(biz_url(w, "/audit-logs"), headers=h, params={"actor_user_id": str(w.admin.id)}).json()
    assert [i["entity_type"] for i in by_actor] == ["customer_tag"]
    assert by_actor[0]["actor_name"] == "Admin Test"
    # creates: business + 4 memberships (make_world) + 5 customers + 1 tag
    by_action = client.get(biz_url(w, "/audit-logs"), headers=h, params={"action": "create"})
    assert by_action.headers["X-Total-Count"] == "11"
    today = date.today()
    future = client.get(biz_url(w, "/audit-logs"), headers=h,
                        params={"date_from": str(today + timedelta(days=2))})
    assert future.json() == []
    window = client.get(biz_url(w, "/audit-logs"), headers=h,
                        params={"date_from": str(today - timedelta(days=1)), "date_to": str(today + timedelta(days=1))})
    assert window.headers["X-Total-Count"] == "11"
    assert client.get(biz_url(w, "/audit-logs"), headers=h, params={"action": "drop"}).status_code == 422
    newest_first = [i["id"] for i in client.get(biz_url(w, "/audit-logs"), headers=h).json()]
    assert newest_first == sorted(newest_first, reverse=True)


# ---------------------------------------------------------------- sign-in, 403, AI drafts

def test_login_events(client, db, w):
    assert client.post(f"{API}/auth/login", data={"username": w.employee.email, "password": "yanlis"}).status_code == 400
    client.post(f"{API}/auth/login", data={"username": f"yok-{uuid.uuid4().hex[:6]}@example.com", "password": "x"})
    assert client.post(f"{API}/auth/login", data={"username": w.employee.email, "password": PASSWORD}).status_code == 200

    failed, success = logs(db, actor_user_id=w.employee.id)[-2:]
    assert failed.action == "login_failure" and failed.meta == {"method": "password", "reason": "bad_password"}
    assert failed.subject_hash == subject_hash(w.employee.email) and failed.business_id is None
    assert success.action == "login_success" and success.subject_hash is None
    unknown = [r for r in logs(db, action="login_failure") if r.meta.get("reason") == "unknown_user"][-1]
    assert unknown.actor_user_id is None and unknown.subject_hash

    # the business panel shows its members' sign-ins, not strangers'
    items = client.get(biz_url(w, "/audit-logs"), headers=auth(w.owner), params={"action": "login_failure"}).json()
    assert [i["actor_user_id"] for i in items] == [str(w.employee.id)]


def test_login_audit_failure_never_blocks_sign_in(client, db, w, monkeypatch):
    from app.modules.audit import writer

    def boom(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(writer, "insert", boom)
    response = client.post(f"{API}/auth/login", data={"username": w.owner.email, "password": PASSWORD})
    assert response.status_code == 200


def test_403_is_recorded_once_a_minute_per_user_and_route(client, db, w):
    first = client.get(biz_url(w, "/expenses"), headers=auth(w.employee))
    second = client.get(biz_url(w, "/expenses"), headers=auth(w.employee))
    assert first.status_code == second.status_code == 403
    assert first.json() == second.json()  # the response is not changed by the audit write
    assert first.json()["message"] == "Bu işlem yalnızca işletme sahibi ve yöneticilere açıktır."
    rows = logs(db, business_id=w.biz.id, action="access_denied")
    assert len(rows) == 1
    assert rows[0].actor_user_id == w.employee.id and rows[0].actor_role == "EMPLOYEE"
    assert rows[0].meta["route"] == "/api/v1/businesses/{id}/expenses" and rows[0].meta["method"] == "GET"
    # another route is a separate key
    client.post(biz_url(w, "/services"), headers=auth(w.employee), json={})
    assert len(logs(db, business_id=w.biz.id, action="access_denied")) == 2


def test_viewer_write_refusal_is_recorded(client, db, w):
    response = client.post(biz_url(w, "/customers"), headers=auth(w.viewer), json={"name": "İzleyici"})
    assert response.status_code == 403
    [row] = logs(db, business_id=w.biz.id, action="access_denied")
    assert row.actor_role == "VIEWER" and row.meta["method"] == "POST"



def test_non_member_403_is_recorded_without_their_identity(client, db, w):
    """KVKK: a stranger's id must not be shown to this business' admins."""
    stranger = make_world(db).owner
    response = client.get(biz_url(w, "/customers"), headers=auth(stranger))
    assert response.status_code == 403
    [row] = logs(db, business_id=w.biz.id, action="access_denied")
    assert row.actor_user_id is None and row.actor_role is None
    assert row.meta["non_member"] is True
    assert row.subject_hash == subject_hash(f"user:{stranger.id}")
    dump = db.execute(text("select row_to_json(a)::text from audit_logs a where id = :i"), {"i": row.id}).scalar()
    assert str(stranger.id) not in dump
    items = client.get(biz_url(w, "/audit-logs"), headers=auth(w.owner), params={"action": "access_denied"}).json()
    assert [(i["actor_user_id"], i["actor_name"], i["meta"]["non_member"]) for i in items] == [(None, None, True)]
    assert "subject_hash" not in items[0]

def _draft(db, w, action_type, payload):
    action = AgentAction(business_id=w.biz.id, requested_by=w.employee.id, action_type=action_type,
                         status="PENDING", payload=payload)
    db.add(action)
    db.commit()
    return action


def test_agent_draft_create_approve_and_the_record_it_writes(client, db, w):
    action = _draft(db, w, "CREATE_EXPENSE", {"title": "Kira", "amount": 15000, "transaction_date": str(date.today()),
                                              "description": "Aralık kirası"})
    [created] = logs(db, entity_id=action.id)
    assert created.source == "ai_agent" and created.actor_user_id == w.employee.id  # requested_by
    assert "payload" not in (created.changes or {})

    response = client.post(biz_url(w, f"/agent-actions/{action.id}/approve"), headers=auth(w.owner))
    assert response.status_code == 200, response.text
    approve = logs(db, entity_id=action.id)[-1]
    assert approve.action == "approve" and approve.source == "ai_agent"
    assert approve.actor_user_id == w.owner.id and approve.actor_role == "OWNER"
    assert approve.meta == {"agent_action_id": str(action.id), "agent_action_type": "CREATE_EXPENSE"}
    expense_id = uuid.UUID(response.json()["result"]["expense_id"])
    [expense_row] = logs(db, entity_id=expense_id)
    assert expense_row.entity_type == "expense" and expense_row.source == "ai_agent"
    assert expense_row.meta["agent_action_id"] == str(action.id)
    assert expense_row.changes["description"] == {"changed": True}
    assert db.get(Expense, expense_id) is not None


def test_agent_draft_reject(client, db, w):
    action = _draft(db, w, "CREATE_INVOICE", {"customer_id": str(uuid.uuid4())})
    response = client.post(biz_url(w, f"/agent-actions/{action.id}/reject"), headers=auth(w.admin),
                           json={"reason": "Müşteri bilgisi yanlış"})
    assert response.status_code == 200, response.text
    reject = logs(db, entity_id=action.id)[-1]
    assert reject.action == "reject" and reject.source == "ai_agent" and reject.actor_role == "ADMIN"
    assert reject.changes["rejection_reason"] == {"changed": True}
    assert reject.changes["status"] == {"old": "PENDING", "new": "REJECTED"}


def test_role_change_is_recorded(db, w):
    membership = db.scalar(select(Membership).where(Membership.user_id == w.employee.id))
    with audit_scope(actor_user_id=w.owner.id, actor_role="OWNER"):
        membership.role = MembershipRole.ADMIN
        db.commit()
    row = logs(db, entity_id=membership.id)[-1]
    assert row.entity_type == "membership" and row.changes == {"role": {"old": "EMPLOYEE", "new": "ADMIN"}}


# ---------------------------------------------------------------- classification

PERSONAL_HINT = re.compile(
    r"phone|email|mail|note|description|comment|bio|reason|message|address|answer|payload|result|"
    r"token|password|secret|key|hash|reply|template|items|services|questions|working_hours|url|path|file_name",
    re.IGNORECASE,
)


def test_every_table_is_classified():
    tables = set(Base.metadata.tables)
    assert tables - set(AUDITED) - set(NOT_AUDITED) == set(), "new table: add it to AUDITED or NOT_AUDITED"
    assert set(AUDITED) & set(NOT_AUDITED) == set()
    assert (set(AUDITED) | set(NOT_AUDITED)) - tables == set(), "stale entry in the audit policy"


@pytest.mark.parametrize("table_name", sorted(AUDITED))
def test_personal_and_free_text_columns_are_classified(table_name):
    """A column that may hold personal data or free text must be masked, redacted, excluded or reviewed as plain."""
    policy = AUDITED[table_name]
    table = Base.metadata.tables[table_name]
    classes = [policy.phone, policy.email, policy.redact, policy.exclude, policy.plain]
    unclassified = []
    for column in table.columns:
        if SECRET_NAME.search(column.name) or column.name in ("id", "created_at", "updated_at"):
            continue  # always dropped
        risky = PERSONAL_HINT.search(column.name) or isinstance(column.type, (Text, JSON))
        if risky and sum(column.name in c for c in classes) != 1:
            unclassified.append(column.name)
    assert unclassified == [], f"{table_name}: classify {unclassified} in app/modules/audit/policy.py"
    for c in classes:
        assert c <= set(table.columns.keys()), f"{table_name}: unknown column in policy {c - set(table.columns.keys())}"


def test_listener_columns_match_mapper_keys():
    """The listener reads mapper attribute keys; the policy uses column names. They must be the same here."""
    for mapper in Base.registry.mappers:
        if mapper.local_table.name in AUDITED:
            for attr in mapper.column_attrs:
                assert attr.key == attr.columns[0].name, (mapper.class_.__name__, attr.key)


def test_invitation_token_never_reaches_a_row():
    inv = Invitation(business_id=uuid.uuid4(), email="a@example.com", role=MembershipRole.ADMIN, token="SECRET-T",
                     expires_at=datetime.now(UTC))
    inv.id = uuid.uuid4()
    row = listener.build_row(inv, "insert", None)
    assert "token" not in row["changes"] and "SECRET-T" not in json.dumps(row["changes"])
    assert inspect(inv).transient
