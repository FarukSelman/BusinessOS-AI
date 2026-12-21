"""
Demo business seed (scripts/seed_demo.py): counts and date ranges, finance
derived from completed appointments, idempotency, --reset touching only the
demo business, refusal in production, simulated WhatsApp only.

Integration tests use PostgreSQL and are skipped when it is unreachable.
"""
import uuid
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.modules.appointments.models import Appointment
from app.modules.business.models import Business
from app.modules.customers.models import Customer
from app.modules.document.models import Document
from app.modules.expense_categories.models import ExpenseCategory
from app.modules.expenses.models import Expense
from app.modules.invoice.models import Invoice
from app.modules.membership.models import Membership
from app.modules.reminders.models import ReminderConfig, ReminderLog
from app.modules.services.models import Service
from app.modules.user.models import User
from app.shared.enums.appointment import AppointmentStatus
from app.shared.enums.invoice import InvoiceStatus
from app.shared.enums.membership import MembershipRole
from app.shared.enums.user import UserStatus
from scripts import seed_demo as sd
from tests.pg_support import API, auth, make_client, make_engine, release_client

TODAY = date(2026, 12, 16)
PASSWORD = "demo-test-sifresi"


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


@pytest.fixture(scope="module")
def seeded(engine):
    s = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        return sd.seed_demo(s, today=TODAY, password=PASSWORD, reset=True, env={})
    finally:
        # A failing seed must not leave its transaction open: drop_all at module
        # teardown would wait on its locks forever.
        s.rollback()
        s.close()


def demo_rows(db, model, *where):
    biz = sd.demo_business(db)
    return db.scalars(select(model).where(model.business_id == biz.id, *where)).all()


def snapshot(db):
    return sorted(
        (a.id, a.appointment_date, a.start_time, a.customer_name, a.status.value)
        for a in demo_rows(db, Appointment)
    )


# ---------------------------------------------------------------- contents

def test_counts(seeded, db):
    assert seeded.created
    counts = seeded.counts
    assert counts["users"] == 4
    assert 8 <= counts["services"] <= 12
    assert 3 <= counts["staff"] <= 4
    assert 60 <= counts["customers"] <= 100
    assert counts["appointments"] > 400
    assert counts["documents"] == 0  # --with-docs is off by default
    roles = Counter(m.role for m in demo_rows(db, Membership))
    assert roles == Counter(list(MembershipRole))
    for service in demo_rows(db, Service):
        assert service.price > 0 and service.duration_minutes > 0


def test_date_range_and_statuses(seeded, db):
    appts = demo_rows(db, Appointment)
    days = [a.appointment_date for a in appts]
    assert min(days) >= TODAY - timedelta(days=sd.PAST_DAYS)
    assert min(days) <= TODAY - timedelta(days=80)
    assert max(days) <= TODAY + timedelta(days=sd.FUTURE_DAYS)
    assert max(days) >= TODAY + timedelta(days=10)

    past = Counter(a.status for a in appts if a.appointment_date < TODAY)
    future = Counter(a.status for a in appts if a.appointment_date >= TODAY)
    assert past[AppointmentStatus.CANCELLED] > 0 and past[AppointmentStatus.NO_SHOW] > 0
    assert past[AppointmentStatus.COMPLETED] > 0.8 * sum(past.values())
    assert set(past) <= {AppointmentStatus.COMPLETED, AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW}
    assert future[AppointmentStatus.COMPLETED] == 0 and future[AppointmentStatus.NO_SHOW] == 0
    assert future[AppointmentStatus.CONFIRMED] > 0


def test_realistic_patterns(seeded, db):
    appts = [a for a in demo_rows(db, Appointment) if a.appointment_date < TODAY]
    by_weekday = Counter(a.appointment_date.weekday() for a in appts)
    assert by_weekday[5] > by_weekday[1]  # Saturday busier than Tuesday
    evening = sum(1 for a in appts if a.start_time.hour >= 17)
    morning = sum(1 for a in appts if a.start_time.hour < 12)
    assert evening > morning

    visits = Counter(a.customer_id for a in appts)
    assert any(n >= 6 for n in visits.values())     # loyal customers
    assert sum(1 for n in visits.values() if n == 1) >= 10  # one-time customers

    first = TODAY - timedelta(days=sd.PAST_DAYS)
    invoices = demo_rows(db, Invoice)
    early = sum(i.total_amount for i in invoices if i.paid_at.date() < first + timedelta(days=30))
    late = sum(i.total_amount for i in invoices if i.paid_at.date() >= TODAY - timedelta(days=30))
    assert late > early  # revenue trends upward


def test_finance_derives_from_completed_appointments(seeded, db):
    appts = {a.id: a for a in demo_rows(db, Appointment)}
    services = {s.id: s for s in demo_rows(db, Service)}
    invoices = demo_rows(db, Invoice)
    completed = {i for i, a in appts.items() if a.status == AppointmentStatus.COMPLETED}

    assert {i.appointment_id for i in invoices} == completed
    assert len(invoices) == len(completed)
    for inv in invoices:
        appt = appts[inv.appointment_id]
        assert inv.status == InvoiceStatus.PAID
        assert inv.total_amount == services[appt.service_id].price
        assert inv.customer_id == appt.customer_id
        assert inv.invoice_number.startswith(sd.INVOICE_PREFIX)

    expenses = demo_rows(db, Expense)
    cats = {c.id: c.name for c in demo_rows(db, ExpenseCategory)}
    names = Counter(cats[e.category_id] for e in expenses)
    assert names["Kira"] >= 3 and names["Personel"] >= 9 and names["Malzeme"] >= 10
    assert all(e.transaction_date <= TODAY for e in expenses)
    revenue = sum(i.total_amount for i in invoices)
    supplies = sum(e.amount for e in expenses if cats[e.category_id] == "Malzeme")
    assert abs(supplies - revenue * Decimal("0.09")) < 5  # derived from the same revenue
    assert revenue > sum(e.amount for e in expenses)  # the salon makes a profit


def test_fake_personal_data_and_simulated_whatsapp(seeded, db):
    for c in demo_rows(db, Customer):
        assert c.phone.startswith("0500 000 ")
        assert c.email is None or c.email.endswith("@example.com")
        if c.whatsapp_opt_in:
            assert c.whatsapp_opt_in_at and c.whatsapp_opt_in_source == "STAFF" and c.whatsapp_opt_in_by
    users = db.scalars(select(User).where(User.email.in_(sd.DEMO_USER_EMAILS))).all()
    assert len(users) == 4 and all(u.email.endswith("@example.com") for u in users)

    logs = demo_rows(db, ReminderLog)
    assert logs and all(log.is_simulated and log.rendered_preview for log in logs)
    assert all(log.recipient_phone.startswith("+90500000") for log in logs)
    [config] = demo_rows(db, ReminderConfig)
    assert config.is_active  # tests run without a WhatsApp account


def test_whatsapp_rule_inactive_when_an_account_is_configured(engine, db):
    with mock.patch.object(sd, "whatsapp_live", return_value=True):
        sd.seed_demo(db, today=TODAY, password=PASSWORD, reset=True, env={})
    [config] = demo_rows(db, ReminderConfig)
    assert not config.is_active
    sd.seed_demo(db, today=TODAY, password=PASSWORD, reset=True, env={})  # back to the shared state


def test_demo_users_can_log_in(seeded, engine):
    client = make_client(engine)
    try:
        r = client.post(f"{API}/auth/login", data={"username": "demo.izleyici@example.com", "password": PASSWORD})
        assert r.status_code == 200, r.text
        assert client.post(f"{API}/auth/login",
                           data={"username": "demo.sahip@example.com", "password": "yanlis"}).status_code != 200
    finally:
        release_client()


def test_reports_are_filled(seeded, engine, db):
    owner = db.scalar(select(User).where(User.email == "demo.sahip@example.com"))
    client = make_client(engine)
    try:
        params = {"start_date": str(TODAY - timedelta(days=90)), "end_date": str(TODAY), "group_by": "month"}
        r = client.get(f"{API}/businesses/{seeded.business_id}/reports/finance", params=params, headers=auth(owner))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["totals"]["income"] > 0 and body["totals"]["expense"] > 0
    finally:
        release_client()


# ---------------------------------------------------------------- behaviour

def test_second_run_creates_nothing(seeded, db):
    before = sd.count_demo(db, seeded.business_id)
    businesses = db.scalar(select(func.count()).select_from(Business))
    users = db.scalar(select(func.count()).select_from(User))
    again = sd.seed_demo(db, today=TODAY, env={})
    assert not again.created and again.password is None
    assert again.business_id == seeded.business_id
    assert sd.count_demo(db, seeded.business_id) == before
    assert db.scalar(select(func.count()).select_from(Business)) == businesses
    assert db.scalar(select(func.count()).select_from(User)) == users


def test_same_day_gives_same_data(seeded, db):
    before = snapshot(db)
    sd.seed_demo(db, today=TODAY, password=PASSWORD, reset=True, env={})
    assert snapshot(db) == before


def test_reset_touches_only_the_demo_business(seeded, db):
    sfx = uuid.uuid4().hex[:6]
    other = Business(name="Başka İşletme", slug=f"baska-{sfx}", industry="Kuaför",
                     email=f"baska-{sfx}@example.com", phone="0500 000 99 99")
    user = User(first_name="Başka", last_name="Kullanıcı", email=f"baska-{sfx}@example.com",
                password_hash="x", status=UserStatus.ACTIVE)
    db.add_all([other, user])
    db.flush()
    service = Service(business_id=other.id, name="Kesim", price=Decimal(300), duration_minutes=30)
    customer = Customer(business_id=other.id, name="Başka Müşteri", phone="0500 000 98 98")
    db.add_all([Membership(user_id=user.id, business_id=other.id, role=MembershipRole.OWNER), service, customer])
    db.flush()
    appt = Appointment(business_id=other.id, customer_id=customer.id, service_id=service.id,
                       customer_name=customer.name, appointment_date=TODAY, start_time=sd.time(10),
                       status=AppointmentStatus.COMPLETED)
    db.add(appt)
    db.flush()
    db.add(Invoice(business_id=other.id, customer_name=customer.name, appointment_id=appt.id,
                   invoice_number=f"INV-{sfx}", items=[], subtotal=300, tax_amount=0, total_amount=300,
                   status=InvoiceStatus.PAID))
    db.commit()
    old_demo = seeded.business_id

    result = sd.seed_demo(db, today=TODAY, password=PASSWORD, reset=True, env={})

    assert result.created
    assert db.get(Business, other.id) is not None
    for model in (Service, Customer, Appointment, Invoice, Membership):
        assert db.scalar(select(func.count()).select_from(model).where(model.business_id == other.id)) == 1
    assert db.get(User, user.id) is not None
    # the demo itself was rebuilt, not duplicated
    assert db.scalar(select(func.count()).select_from(Business).where(Business.slug == sd.DEMO_SLUG)) == 1
    assert result.business_id == old_demo  # deterministic ids
    assert result.counts["appointments"] == seeded.counts["appointments"]


def test_reset_keeps_a_demo_user_who_joined_another_business(seeded, db):
    sfx = uuid.uuid4().hex[:6]
    other = Business(name="Ortak", slug=f"ortak-{sfx}", industry="Kuaför",
                     email=f"ortak-{sfx}@example.com", phone="0500 000 97 97")
    db.add(other)
    db.flush()
    viewer = db.scalar(select(User).where(User.email == "demo.izleyici@example.com"))
    db.add(Membership(user_id=viewer.id, business_id=other.id, role=MembershipRole.VIEWER))
    db.commit()

    sd.seed_demo(db, today=TODAY, password=PASSWORD, reset=True, env={})

    assert db.get(User, viewer.id) is not None
    assert db.scalar(select(func.count()).select_from(Membership).where(Membership.business_id == other.id)) == 1
    assert len(demo_rows(db, Membership)) == 4


def test_refuses_production(db):
    for env in ({"ENVIRONMENT": "production"}, {"APP_ENV": "Production"}, {"ENV": "prod"}):
        with pytest.raises(sd.ProductionRefused):
            sd.seed_demo(db, today=TODAY, reset=True, env=env)
    assert sd.environment_name({"ENVIRONMENT": "development"}) == "development"
    sd.ensure_not_production({})


def test_cli_refuses_production_before_touching_the_database(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    with mock.patch.object(sd, "seed_demo") as seed:
        assert sd.main(["--reset"]) == 2
    seed.assert_not_called()


def test_documents_only_with_flag(seeded, db):
    assert demo_rows(db, Document) == []
    with mock.patch.object(sd, "_add_documents", return_value=2) as add_docs:
        sd.seed_demo(db, today=TODAY, env={})
        add_docs.assert_not_called()
        result = sd.seed_demo(db, today=TODAY, with_docs=True, env={})
        add_docs.assert_called_once()
    assert result.counts["documents"] == 0  # mocked: nothing was really added


# ---------------------------------------------------------------- audit log

def test_audit_log_holds_only_the_hand_written_samples(seeded, db):
    """Thousands of generated rows are not 'changes': only the ~13 backdated samples are in the log."""
    from app.modules.audit.models import AuditLog

    rows = db.scalars(select(AuditLog).where(AuditLog.business_id == seeded.business_id)).all()
    assert 10 <= len(rows) <= 20
    assert {r.action for r in rows} >= {"update", "create", "approve", "reject", "access_denied"}
    assert {r.source for r in rows} >= {"api", "ai_agent", "public"}
    assert all(r.occurred_at.date() < TODAY for r in rows)
    customer_change = next(r for r in rows if r.entity_type == "customer")
    assert customer_change.changes["notes"] == {"changed": True}
    assert "*" in customer_change.changes["phone"]["new"]
    sd.seed_demo(db, today=TODAY, password=PASSWORD, reset=True, env={})  # reset clears and rebuilds them
    assert db.scalar(select(func.count()).select_from(AuditLog)
                     .where(AuditLog.business_id == seeded.business_id)) == len(rows)
