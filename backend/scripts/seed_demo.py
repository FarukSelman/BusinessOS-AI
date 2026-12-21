"""
Demo business for presentations and the AI evaluation set.

    python scripts/seed_demo.py              # create it (does nothing if it already exists)
    python scripts/seed_demo.py --reset      # delete ONLY the demo business and create it again
    python scripts/seed_demo.py --with-docs  # also add two knowledge-base documents (embedding cost!)

One fictional beauty salon, "Lavanta Güzellik Stüdyosu (Demo)": 4 users (owner,
admin, employee, viewer), 11 services, 4 staff with working hours, 80
customers, appointments from 3 months ago to 2 weeks ahead (Europe/Istanbul,
relative to the day the script runs), a paid invoice for every completed
appointment, monthly rent / salaries / utilities and weekly supply purchases,
and simulated WhatsApp reminders.

- Password: DEMO_PASSWORD from the environment; otherwise a random one is
  generated and printed to the terminal once. Never stored in the repository.
- Deterministic: a fixed random seed, so running it on the same day gives the
  same data (ids included).
- Idempotent: the demo is found by its slug; a second run creates nothing.
  --reset deletes rows of the demo business only (and the demo users when they
  belong to no other business).
- Refuses to run when ENVIRONMENT / APP_ENV / ENV is "production".
- WhatsApp: simulation only. The reminder rule is created inactive if a real
  WhatsApp account is configured, so nothing can be sent to the fake numbers.
- Personal data: invented names, phones in the 0500 000 xx xx range (not a
  known operator prefix), e-mails at example.com.
- Audit log: the generated records are written with automatic auditing off
  (thousands of seed rows are not "changes"); instead a dozen hand-written,
  backdated audit rows show what the log looks like (role change, price
  change, masked phone, AI draft approved / rejected, failed sign-in, 403).
  --reset deletes the demo business' audit rows too.
"""
from __future__ import annotations

import argparse
import os
import random
import secrets
import sys
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import delete, insert, select  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.main  # noqa: E402,F401  - registers all models
from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.modules.appointments.models import Appointment  # noqa: E402
from app.modules.audit.context import audit_disabled  # noqa: E402
from app.modules.audit.listener import to_json  # noqa: E402
from app.modules.audit.masking import mask_email, mask_phone, subject_hash  # noqa: E402
from app.modules.audit.models import AuditLog  # noqa: E402
from app.modules.audit.retention import allow_purge  # noqa: E402
from app.modules.business.models import Business  # noqa: E402
from app.modules.business_hours.models import BusinessHours  # noqa: E402
from app.modules.customers.models import Customer  # noqa: E402
from app.modules.document.models import Document  # noqa: E402
from app.modules.expense_categories.models import ExpenseCategory  # noqa: E402
from app.modules.expenses.models import Expense  # noqa: E402
from app.modules.invoice.models import Invoice  # noqa: E402
from app.modules.membership.models import Membership  # noqa: E402
from app.modules.reminders.models import ReminderConfig, ReminderLog  # noqa: E402
from app.modules.reminders.templating import DEFAULT_TEMPLATE, format_date_tr, format_time  # noqa: E402
from app.modules.reminders.whatsapp import preview_text, template_parameters, whatsapp_live  # noqa: E402
from app.modules.services.models import Service  # noqa: E402
from app.modules.staff.models import StaffProfile, StaffSchedule, StaffService  # noqa: E402
from app.modules.user.models import User  # noqa: E402
from app.shared.enums.appointment import AppointmentStatus  # noqa: E402
from app.shared.enums.document import DocumentStatus  # noqa: E402
from app.shared.enums.expense import ExpenseStatus, RecurrenceType, TransactionDirection  # noqa: E402
from app.shared.enums.invoice import InvoiceStatus, PaymentMethod  # noqa: E402
from app.shared.enums.membership import MembershipRole  # noqa: E402
from app.shared.enums.reminder import ReminderChannel, ReminderStatus  # noqa: E402
from app.shared.enums.user import UserStatus  # noqa: E402
from app.shared.security.password import hash_password  # noqa: E402
from app.shared.utils.phone import to_e164  # noqa: E402

SEED = 20261216
TZ = ZoneInfo("Europe/Istanbul")
PAST_DAYS = 91      # ~3 months back
FUTURE_DAYS = 14    # 2 weeks ahead

DEMO_SLUG = "demo-lavanta-guzellik"
DEMO_NAME = "Lavanta Güzellik Stüdyosu (Demo)"
DEMO_INDUSTRY = "Güzellik Salonu"
DEMO_EMAIL = "demo-salon@example.com"
DEMO_PHONE = "0500 000 00 01"
INVOICE_PREFIX = "DEMO-LVN-"

DEMO_USERS = [  # email, first, last, role
    ("demo.sahip@example.com", "Selin", "Aksoy", MembershipRole.OWNER),
    ("demo.yonetici@example.com", "Murat", "Kaya", MembershipRole.ADMIN),
    ("demo.calisan@example.com", "Elif", "Demirtaş", MembershipRole.EMPLOYEE),
    ("demo.izleyici@example.com", "Can", "Yalın", MembershipRole.VIEWER),
]
DEMO_USER_EMAILS = tuple(u[0] for u in DEMO_USERS)

# name, minutes, price (TRY), category
SERVICES = [
    ("Kadın Saç Kesimi", 60, 750, "Saç"),
    ("Erkek Saç Kesimi", 30, 450, "Saç"),
    ("Fön", 30, 350, "Saç"),
    ("Saç Boyama", 120, 2200, "Saç"),
    ("Balyaj", 180, 3800, "Saç"),
    ("Keratin Bakımı", 150, 3000, "Saç"),
    ("Manikür", 45, 500, "Tırnak"),
    ("Pedikür", 60, 650, "Tırnak"),
    ("Kalıcı Oje", 60, 700, "Tırnak"),
    ("Cilt Bakımı", 75, 1400, "Cilt"),
    ("Kaş ve Kirpik", 30, 400, "Cilt"),
]
# relative popularity of each service, same order as SERVICES
SERVICE_WEIGHTS = [16, 8, 12, 7, 3, 3, 12, 8, 10, 6, 9]

# full name, title, color, services (indexes), day off (0=Mon), monthly salary, linked user email
STAFF = [
    ("Ayşe Yıldırım", "Kıdemli Kuaför", "#8b5cf6", [0, 1, 2, 3, 4, 5], 0, 32000, None),
    ("Burak Şen", "Kuaför", "#0ea5e9", [0, 1, 2, 3], 1, 29000, None),
    ("Elif Demirtaş", "Tırnak ve Cilt Uzmanı", "#ec4899", [6, 7, 8, 9, 10], 2, 28500, "demo.calisan@example.com"),
    ("Zeynep Acar", "Güzellik Uzmanı", "#22c55e", [2, 6, 7, 8, 9, 10], 3, 28500, None),
]

# day_of_week -> (open, close); the salon is open every day
HOURS = {d: (time(10), time(20)) for d in range(6)} | {6: (time(11), time(18))}
# appointments per day before trend and noise (Mon..Sun): weekends busiest
DAILY_BASE = [8, 8, 9, 10, 13, 17, 11]
# start hours and how much they are wanted: evenings busiest
HOUR_WEIGHTS = {10: 4, 11: 6, 12: 7, 13: 7, 14: 8, 15: 9, 16: 11, 17: 15, 18: 16, 19: 8}

FIRST_NAMES = [
    "Ayla", "Bahar", "Ceren", "Defne", "Ebru", "Feride", "Gamze", "Hande", "Irmak", "Jale",
    "Kübra", "Lale", "Melis", "Nehir", "Oya", "Pelin", "Rana", "Sibel", "Tülin", "Ufuk",
    "Vildan", "Yasemin", "Zerrin", "Aslı", "Berrin", "Cansu", "Damla", "Esra", "Fulya", "Gizem",
    "Hakan", "Emre", "Kerem", "Onur", "Tolga", "Serkan", "Deniz", "Ece", "İpek", "Nazlı",
]
LAST_NAMES = [
    "Arıkan", "Bozkurt", "Çınar", "Doğan", "Erdem", "Güneş", "Işık", "Karaca", "Kurt", "Mutlu",
    "Oral", "Özkan", "Polat", "Sarı", "Tekin", "Uçar", "Vural", "Yalçın", "Zengin", "Akın",
    "Başaran", "Coşkun", "Duman", "Ekinci", "Gök", "Kılıç", "Ateş", "Sevim", "Toprak", "Yüce",
]
CUSTOMER_COUNT = 80
LOYAL, REGULAR = 15, 30          # the rest (35) come once or not yet at all
SEGMENT_WEIGHT = {"loyal": 10, "regular": 3, "once": 2}

DOCS = {
    "lavanta-hizmet-menusu.txt": (
        "Lavanta Güzellik Stüdyosu (Demo) – Hizmet menüsü ve fiyatlar\n\n"
        + "\n".join(f"- {n}: {m} dakika, {p} TL" for n, m, p, _ in SERVICES)
        + "\n\nFiyatlara KDV dahildir. Ödeme nakit veya kredi kartı ile yapılabilir.\n"
    ),
    "lavanta-salon-kurallari.txt": (
        "Lavanta Güzellik Stüdyosu (Demo) – Salon kuralları\n\n"
        "Çalışma saatleri: Pazartesi–Cumartesi 10:00–20:00, Pazar 11:00–18:00.\n"
        "Randevu iptali en geç 24 saat önce yapılmalıdır. Üst üste iki kez randevusuna "
        "gelmeyen müşterilerden ön ödeme istenebilir.\n"
        "15 dakikadan fazla gecikmelerde randevu kısaltılabilir veya ertelenebilir.\n"
        "Randevu hatırlatmaları, onay veren müşterilere WhatsApp ile 24 saat önce gönderilir.\n"
        "Keratin bakımından sonra 72 saat saç yıkanmamalıdır.\n"
    ),
}


class ProductionRefused(SystemExit):
    pass


@dataclass
class SeedResult:
    business_id: uuid.UUID | None = None
    created: bool = False
    password: str | None = None        # only when it was generated here (to print once)
    counts: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------- safety

def environment_name(env: Mapping[str, str] | None = None) -> str:
    """ENVIRONMENT / APP_ENV / ENV from the process environment, else from backend/.env."""
    env = os.environ if env is None else env
    for key in ("ENVIRONMENT", "APP_ENV", "ENV"):
        if env.get(key):
            return env[key].strip().lower()
    if env is os.environ:
        try:
            from dotenv import dotenv_values
            values = dotenv_values(BACKEND_DIR / ".env")
        except Exception:  # pragma: no cover - python-dotenv ships with pydantic-settings
            values = {}
        for key in ("ENVIRONMENT", "APP_ENV", "ENV"):
            if values.get(key):
                return str(values[key]).strip().lower()
    return ""


def ensure_not_production(env: Mapping[str, str] | None = None) -> None:
    if environment_name(env) in {"production", "prod"}:
        raise ProductionRefused("Demo verisi production ortamında kurulamaz (ENVIRONMENT=production).")


# ---------------------------------------------------------------- helpers

def local_today() -> date:
    return datetime.now(TZ).date()


def to_utc(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=TZ).astimezone(UTC)


def demo_business(db: Session) -> Business | None:
    return db.scalar(select(Business).where(Business.slug == DEMO_SLUG))


class _Ids:
    """Deterministic UUIDs from their own random stream (data generation is not affected)."""

    def __init__(self, seed: int):
        self.rnd = random.Random(seed)

    def __call__(self) -> uuid.UUID:
        return uuid.UUID(int=self.rnd.getrandbits(128), version=4)


# ---------------------------------------------------------------- reset

def delete_demo(db: Session) -> bool:
    """Deletes the demo business, every row that belongs to it and the demo users
    that belong to no other business. Other businesses are not touched."""
    biz = demo_business(db)
    if biz is None:
        return False
    bid = biz.id
    allow_purge(db)  # the demo's audit rows go too (append-only trigger, demo only)
    tables = {t.name: t for t in Base.metadata.sorted_tables}
    owned = {name for name, t in tables.items() if "business_id" in t.c}

    for path in db.scalars(select(Document.storage_path).where(Document.business_id == bid)).all():
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass

    # Children first. Rows without their own business_id are found through a parent that has one.
    for table in reversed(Base.metadata.sorted_tables):
        if table.name == "businesses":
            continue
        if table.name in owned:
            db.execute(delete(table).where(table.c.business_id == bid))
            continue
        for fk in table.foreign_keys:
            parent = fk.column.table
            if parent.name in owned and fk.parent.table is table:
                sub = select(parent.c.id).where(parent.c.business_id == bid)
                db.execute(delete(table).where(fk.parent.in_(sub)))
    db.execute(delete(tables["businesses"]).where(tables["businesses"].c.id == bid))

    users = tables["users"]
    for user_id in db.scalars(select(users.c.id).where(users.c.email.in_(DEMO_USER_EMAILS))).all():
        if db.scalar(select(Membership.id).where(Membership.user_id == user_id).limit(1)) is not None:
            continue  # also in another business: keep the account
        try:
            with db.begin_nested():
                db.execute(delete(users).where(users.c.id == user_id))
        except IntegrityError:
            pass  # still referenced elsewhere; the next seed takes the account over
    db.expunge_all()
    return True


# ---------------------------------------------------------------- seed

def seed_demo(db: Session, *, today: date | None = None, password: str | None = None,
              reset: bool = False, with_docs: bool = False, env: Mapping[str, str] | None = None) -> SeedResult:
    """Creates the demo business (or leaves the existing one alone) and commits."""
    ensure_not_production(env)
    with audit_disabled():  # generated data is not a change history; samples are added below
        return _seed_demo(db, today=today, password=password, reset=reset, with_docs=with_docs)


def _seed_demo(db: Session, *, today: date | None, password: str | None, reset: bool,
               with_docs: bool) -> SeedResult:
    today = today or local_today()
    result = SeedResult()

    if reset:
        delete_demo(db)
        db.commit()

    biz = demo_business(db)
    if biz is not None:
        result.business_id = biz.id
        if password:  # DEMO_PASSWORD given: keep the demo logins in step with it
            for user in db.scalars(select(User).where(User.email.in_(DEMO_USER_EMAILS))).all():
                user.password_hash = hash_password(password)
        if with_docs:
            result.counts["documents"] = _add_documents(db, biz.id, _owner_id(db, biz.id))
        db.commit()
        result.counts.update(count_demo(db, biz.id))
        return result

    if not password:
        password = secrets.token_urlsafe(12)
        result.password = password

    builder = _Builder(db, today, password)
    biz = builder.build()
    _audit_samples(db, builder)
    if with_docs:
        db.commit()
        result.counts["documents"] = _add_documents(db, biz.id, builder.users[MembershipRole.OWNER].id)
    db.commit()
    result.business_id = biz.id
    result.created = True
    result.counts.update(count_demo(db, biz.id))
    return result


def _owner_id(db: Session, business_id) -> uuid.UUID:
    return db.scalar(select(Membership.user_id).where(
        Membership.business_id == business_id, Membership.role == MembershipRole.OWNER))


def count_demo(db: Session, business_id) -> dict[str, int]:
    from sqlalchemy import func

    def n(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(model.business_id == business_id, *where))

    return {
        "users": n(Membership),
        "services": n(Service),
        "staff": n(StaffProfile),
        "customers": n(Customer),
        "appointments": n(Appointment),
        "invoices": n(Invoice),
        "expenses": n(Expense),
        "reminder_logs": n(ReminderLog),
        "documents": n(Document),
        "audit_logs": n(AuditLog),
    }


class _Builder:
    def __init__(self, db: Session, today: date, password: str):
        self.db = db
        self.today = today
        self.password_hash = hash_password(password)
        self.rnd = random.Random(SEED)
        self.new_id = _Ids(SEED + 1)
        self.users: dict[MembershipRole, User] = {}

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = self.new_id()
        self.db.add(obj)
        return obj

    # ------------------------------------------------------------ build
    def build(self) -> Business:
        first_day = self.today - timedelta(days=PAST_DAYS)
        self.biz = self.add(Business(
            name=DEMO_NAME, slug=DEMO_SLUG, industry=DEMO_INDUSTRY, email=DEMO_EMAIL, phone=DEMO_PHONE,
            website="https://example.com", online_booking_auto_confirm=False,
            created_at=to_utc(first_day - timedelta(days=200), time(10)),
        ))
        self.db.flush()
        self._users()
        self._hours()
        self._services()
        self._staff()
        self._customers()
        self.db.flush()
        self._appointments()
        self.db.flush()
        self._invoices()
        self._expenses()
        self._reminders()
        self.db.flush()
        return self.biz

    def _users(self):
        for email, first, last, role in DEMO_USERS:
            user = self.db.scalar(select(User).where(User.email == email))
            if user is None:
                user = self.add(User(first_name=first, last_name=last, email=email,
                                     password_hash=self.password_hash, status=UserStatus.ACTIVE))
            else:  # left over from an earlier run: take it over
                user.password_hash = self.password_hash
                user.status = UserStatus.ACTIVE
            self.users[role] = user
        self.db.flush()
        for _, _, _, role in DEMO_USERS:
            self.add(Membership(user_id=self.users[role].id, business_id=self.biz.id, role=role))

    def _hours(self):
        for day, (open_, close) in HOURS.items():
            self.add(BusinessHours(business_id=self.biz.id, day_of_week=day, open_time=open_, close_time=close))

    def _services(self):
        self.services = [
            self.add(Service(business_id=self.biz.id, name=n, duration_minutes=m, price=Decimal(p), category=c,
                             description=f"{n} ({m} dk)"))
            for n, m, p, c in SERVICES
        ]

    def _staff(self):
        self.staff = []
        users_by_email = {u.email: u for u in self.users.values()}
        for i, (name, title, color, service_idx, day_off, salary, email) in enumerate(STAFF):
            linked = users_by_email.get(email) if email else None
            profile = self.add(StaffProfile(
                business_id=self.biz.id, user_id=linked.id if linked else None, full_name=name, title=title,
                color=color, phone=f"0500 000 01 {i + 1:02d}",
                email=email or f"personel{i + 1}@example.com",
            ))
            profile._services = set(service_idx)
            profile._day_off = day_off
            profile._salary = salary
            self.staff.append(profile)
            self.db.flush()
            for s in service_idx:
                self.add(StaffService(staff_id=profile.id, service_id=self.services[s].id))
            for day, (open_, close) in HOURS.items():
                self.add(StaffSchedule(staff_id=profile.id, business_id=self.biz.id, day_of_week=day,
                                       start_time=open_, end_time=close, is_working=day != day_off))

    def _customers(self):
        rnd = self.rnd
        names = set()
        while len(names) < CUSTOMER_COUNT:
            names.add(f"{rnd.choice(FIRST_NAMES)} {rnd.choice(LAST_NAMES)}")
        self.customers = []
        owner = self.users[MembershipRole.OWNER]
        names = sorted(names)
        rnd.shuffle(names)
        for i, name in enumerate(names):
            segment = "loyal" if i < LOYAL else ("regular" if i < LOYAL + REGULAR else "once")
            email = None
            if rnd.random() < 0.7:
                slug = name.lower().translate(str.maketrans("çğıöşüİ ", "cgiosui."))
                email = f"{slug}.{i + 1}@example.com"
            opt_in = rnd.random() < 0.6
            c = self.add(Customer(
                business_id=self.biz.id, name=name, email=email,
                phone=f"0500 000 {10 + i // 100:02d} {i % 100:02d}",
                notes="Sadık müşteri" if segment == "loyal" else None,
                whatsapp_opt_in=opt_in, whatsapp_opt_in_source="STAFF" if opt_in else None,
                whatsapp_opt_in_by=owner.id if opt_in else None,
            ))
            c._segment = segment
            c._first_visit = None
            self.customers.append(c)

    # ------------------------------------------------------------ appointments
    def _volume(self, day: date) -> int:
        offset = (day - self.today).days
        trend = 0.92 + 0.24 * (offset + PAST_DAYS) / PAST_DAYS       # ~+8 % a month
        n = DAILY_BASE[day.weekday()] * min(trend, 1.16) + self.rnd.uniform(-1.5, 1.5)
        if offset >= 0:                                               # future: not all booked yet
            n *= max(0.3, 0.9 - 0.045 * offset)
        return max(0, round(n))

    def _pick_customer(self, used_once: set):
        pool = [c for c in self.customers if not (c._segment == "once" and c.id in used_once)]
        weights = [SEGMENT_WEIGHT[c._segment] for c in pool]
        c = self.rnd.choices(pool, weights)[0]
        if c._segment == "once":
            used_once.add(c.id)
        return c

    def _status(self, day: date) -> AppointmentStatus:
        r = self.rnd.random()
        if day < self.today:
            return (AppointmentStatus.COMPLETED if r < 0.87
                    else AppointmentStatus.CANCELLED if r < 0.94 else AppointmentStatus.NO_SHOW)
        return (AppointmentStatus.CONFIRMED if r < 0.75
                else AppointmentStatus.PENDING if r < 0.95 else AppointmentStatus.CANCELLED)

    def _appointments(self):
        rnd = self.rnd
        self.appointments: list[Appointment] = []
        used_once: set = set()
        hours, hour_w = list(HOUR_WEIGHTS), list(HOUR_WEIGHTS.values())
        for offset in range(-PAST_DAYS, FUTURE_DAYS + 1):
            day = self.today + timedelta(days=offset)
            open_, close = HOURS[day.weekday()]
            booked: dict[uuid.UUID, list[tuple[int, int]]] = {s.id: [] for s in self.staff}
            for _ in range(self._volume(day)):
                s_idx = rnd.choices(range(len(SERVICES)), SERVICE_WEIGHTS)[0]
                service = self.services[s_idx]
                able = [s for s in self.staff if s_idx in s._services and s._day_off != day.weekday()]
                slot = None
                for _attempt in range(12):
                    if not able:
                        break
                    staff = rnd.choice(able)
                    start = rnd.choices(hours, hour_w)[0] * 60 + rnd.choice((0, 30))
                    end = start + service.duration_minutes
                    if start < open_.hour * 60 or end > close.hour * 60:
                        continue
                    if any(start < e and s < end for s, e in booked[staff.id]):
                        continue
                    slot = (staff, start, end)
                    break
                if slot is None:
                    continue
                staff, start, end = slot
                booked[staff.id].append((start, end))
                customer = self._pick_customer(used_once)
                status = self._status(day)
                made = to_utc(day, time(12)) - timedelta(days=rnd.randint(1, 14), hours=rnd.randint(0, 6))
                appt = self.add(Appointment(
                    business_id=self.biz.id, customer_id=customer.id, service_id=service.id, staff_id=staff.id,
                    customer_name=customer.name, customer_phone=customer.phone, customer_email=customer.email,
                    appointment_date=day, start_time=time(start // 60, start % 60), end_time=time(end // 60, end % 60),
                    status=status, created_at=made, updated_at=made,
                    notes="Müşteri gelmedi." if status == AppointmentStatus.NO_SHOW
                    else "Müşteri iptal etti." if status == AppointmentStatus.CANCELLED else None,
                ))
                appt._service = service
                appt._customer = customer
                self.appointments.append(appt)
                if customer._first_visit is None or day < customer._first_visit:
                    customer._first_visit = day
        # A customer is registered shortly before their first appointment; loyal ones long before.
        for c in self.customers:
            if c._segment == "loyal":
                created = self.today - timedelta(days=PAST_DAYS + rnd.randint(60, 300))
            elif c._first_visit is not None:
                created = c._first_visit - timedelta(days=rnd.randint(0, 10))
            else:
                created = self.today - timedelta(days=rnd.randint(0, PAST_DAYS))
            c.created_at = c.updated_at = to_utc(created, time(11))
            if c.whatsapp_opt_in:
                c.whatsapp_opt_in_at = c.created_at

    # ------------------------------------------------------------ money
    def _invoices(self):
        n = 0
        self.completed_revenue: dict[date, Decimal] = {}
        for appt in sorted(self.appointments, key=lambda a: (a.appointment_date, a.start_time)):
            if appt.status != AppointmentStatus.COMPLETED:
                continue
            n += 1
            price = Decimal(appt._service.price)
            paid_at = to_utc(appt.appointment_date, appt.end_time)
            self.add(Invoice(
                business_id=self.biz.id, customer_id=appt.customer_id, customer_name=appt.customer_name,
                customer_email=appt.customer_email, appointment_id=appt.id,
                invoice_number=f"{INVOICE_PREFIX}{n:05d}",
                items=[{"description": appt._service.name, "quantity": 1,
                        "unit_price": float(price), "total": float(price)}],
                subtotal=price, tax_rate=Decimal(0), tax_amount=Decimal(0), total_amount=price,
                status=InvoiceStatus.PAID,
                payment_method=PaymentMethod.CREDIT_CARD if self.rnd.random() < 0.65 else PaymentMethod.CASH,
                paid_at=paid_at, due_date=appt.appointment_date, created_at=paid_at, updated_at=paid_at,
            ))
            week = appt.appointment_date - timedelta(days=appt.appointment_date.weekday())
            self.completed_revenue[week] = self.completed_revenue.get(week, Decimal(0)) + price

    def _expenses(self):
        cats = {}
        for name, color, icon in (("Kira", "#3b82f6", "home"), ("Faturalar", "#eab308", "zap"),
                                  ("Malzeme", "#22c55e", "package"), ("Personel", "#a855f7", "users"),
                                  ("Pazarlama", "#ec4899", "megaphone"), ("Diğer", "#64748b", "box")):
            cats[name] = self.add(ExpenseCategory(business_id=self.biz.id, name=name, color=color, icon=icon,
                                                  is_default=True))
        first_day = self.today - timedelta(days=PAST_DAYS)

        def expense(cat, title, amount, day, method=PaymentMethod.BANK_TRANSFER, recurrence=RecurrenceType.NONE):
            if first_day <= day <= self.today:
                self.add(Expense(
                    business_id=self.biz.id, category_id=cats[cat].id, direction=TransactionDirection.EXPENSE,
                    title=title, amount=Decimal(amount).quantize(Decimal("0.01")), transaction_date=day,
                    status=ExpenseStatus.PAID, payment_method=method, recurrence=recurrence,
                    created_at=to_utc(day, time(9)), updated_at=to_utc(day, time(9)),
                ))

        month = first_day.replace(day=1)
        while month <= self.today:
            label = f"{month:%m.%Y}"
            # The first month is only partly inside the range: its running costs only for that part,
            # so the first bar of the chart is not a loss that the data does not explain.
            next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
            share = Decimal((next_month - max(month, first_day)).days) / Decimal((next_month - month).days)
            expense("Kira", f"Dükkan kirası {label}", 38000, month.replace(day=1), recurrence=RecurrenceType.MONTHLY)
            expense("Faturalar", f"Elektrik ve su {label}", (4200 + self.rnd.randint(0, 1600)) * share,
                    month.replace(day=15))
            expense("Faturalar", f"İnternet {label}", 650, month.replace(day=10), method=PaymentMethod.CREDIT_CARD,
                    recurrence=RecurrenceType.MONTHLY)
            for profile in self.staff:
                expense("Personel", f"Maaş – {profile.full_name} {label}", profile._salary * share,
                        month.replace(day=28), recurrence=RecurrenceType.MONTHLY)
            expense("Pazarlama", f"Sosyal medya reklamı {label}", 2500, month.replace(day=5),
                    method=PaymentMethod.CREDIT_CARD)
            month = next_month
        # Supplies: bought every Monday, about 9 % of that week's service revenue.
        # (The first week may start before the range: its purchase is dated on the first day.)
        for week, revenue in sorted(self.completed_revenue.items()):
            expense("Malzeme", f"Malzeme alımı ({week:%d.%m})", revenue * Decimal("0.09"), max(week, first_day),
                    method=PaymentMethod.CREDIT_CARD)

    # ------------------------------------------------------------ reminders (simulation only)
    def _reminders(self):
        live = whatsapp_live()
        config = self.add(ReminderConfig(
            business_id=self.biz.id, channel=ReminderChannel.WHATSAPP, hours_before=24,
            message_template=DEFAULT_TEMPLATE, is_active=not live,
        ))
        recent = self.today - timedelta(days=21)
        for appt in self.appointments:
            if not (recent <= appt.appointment_date < self.today) or not appt._customer.whatsapp_opt_in:
                continue
            start = datetime.combine(appt.appointment_date, appt.start_time)
            params = template_parameters({
                "customer_name": appt.customer_name, "business_name": DEMO_NAME,
                "appointment_date": format_date_tr(appt.appointment_date), "start_time": format_time(appt.start_time),
                "service_name": appt._service.name,
            })
            self.add(ReminderLog(
                business_id=self.biz.id, appointment_id=appt.id, reminder_config_id=config.id,
                channel=ReminderChannel.WHATSAPP, appointment_start=start,
                recipient_phone=to_e164(appt._customer.phone), is_simulated=True,
                rendered_preview=preview_text(params), attempts=1, sent_at=start - timedelta(hours=24),
                status=ReminderStatus.SENT, created_at=to_utc(start.date(), start.time()) - timedelta(hours=24),
            ))


# ---------------------------------------------------------------- audit log samples

def _audit_samples(db: Session, b: "_Builder") -> int:
    """
    A dozen realistic, backdated audit rows for screenshots and the thesis.
    Values are masked exactly as the live log masks them. Addresses use the
    documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24).
    """
    owner, admin = b.users[MembershipRole.OWNER], b.users[MembershipRole.ADMIN]
    employee = b.users[MembershipRole.EMPLOYEE]
    bid = b.biz.id

    def at(days_ago: int, hh: int, mm: int = 0) -> datetime:
        return to_utc(b.today - timedelta(days=days_ago), time(hh, mm))

    def row(when, actor, role, action, entity_type=None, entity_id=None, changes=None, meta=None,
            source="api", business=bid, ip="192.0.2.0", client="Chrome 131 / Windows", subject=None):
        return dict(occurred_at=when, business_id=business, actor_user_id=actor.id if actor else None,
                    actor_role=role.value if role else None, source=source, action=action,
                    entity_type=entity_type, entity_id=entity_id, changes=to_json(changes), meta=meta,
                    request_id=str(b.new_id()), ip_prefix=ip, client=client, subject_hash=subject)

    admin_membership = db.scalar(select(Membership).where(Membership.business_id == bid,
                                                          Membership.user_id == admin.id))
    service = b.services[0]
    customer = b.customers[3]
    config = db.scalar(select(ReminderConfig).where(ReminderConfig.business_id == bid))
    expense = db.scalar(select(Expense).where(Expense.business_id == bid)
                        .order_by(Expense.transaction_date.desc(), Expense.id).limit(1))
    upcoming = next((a for a in sorted(b.appointments, key=lambda a: (a.appointment_date, a.start_time))
                     if a.appointment_date > b.today and a.status == AppointmentStatus.PENDING), None)
    approved_draft, rejected_draft = b.new_id(), b.new_id()
    old_phone = "0500 000 77 41"

    rows = [
        row(at(60, 10, 5), owner, MembershipRole.OWNER, "update", "business", bid,
            {"online_booking_auto_confirm": {"old": True, "new": False}}),
        row(at(40, 9, 30), owner, MembershipRole.OWNER, "update", "membership", admin_membership.id,
            {"role": {"old": "EMPLOYEE", "new": "ADMIN"}}),
        row(at(30, 18, 45), owner, MembershipRole.OWNER, "update", "service", service.id,
            {"price": {"old": str(service.price - 50), "new": str(service.price)}}),
        row(at(20, 11, 10), admin, MembershipRole.ADMIN, "update", "reminder_config", config.id,
            {"hours_before": {"old": 48, "new": 24}}),
        row(at(14, 15, 20), admin, MembershipRole.ADMIN, "update", "customer", customer.id,
            {"phone": {"old": mask_phone(old_phone), "new": mask_phone(customer.phone)},
             "email": {"old": mask_email("eski.adres@example.com"), "new": mask_email(customer.email)},
             "notes": {"changed": True}},
            ip="198.51.100.0", client="Safari 18 / iOS"),
        row(at(12, 12, 2), employee, MembershipRole.EMPLOYEE, "create", "agent_action", approved_draft,
            {"action_type": {"new": "CREATE_EXPENSE"}, "status": {"new": "PENDING"}}, source="ai_agent"),
        row(at(12, 12, 40), owner, MembershipRole.OWNER, "approve", "agent_action", approved_draft,
            {"status": {"old": "PENDING", "new": "EXECUTED"}},
            {"agent_action_id": str(approved_draft), "agent_action_type": "CREATE_EXPENSE"}, source="ai_agent"),
        row(at(12, 12, 40), owner, MembershipRole.OWNER, "create", "expense", expense.id if expense else None,
            {"title": {"new": expense.title}, "amount": {"new": expense.amount}, "description": {"changed": True}}
            if expense else None,
            {"agent_action_id": str(approved_draft), "agent_action_type": "CREATE_EXPENSE"}, source="ai_agent"),
        row(at(8, 16, 5), employee, MembershipRole.EMPLOYEE, "create", "agent_action", rejected_draft,
            {"action_type": {"new": "CREATE_INVOICE"}, "status": {"new": "PENDING"}}, source="ai_agent"),
        row(at(8, 17, 30), admin, MembershipRole.ADMIN, "reject", "agent_action", rejected_draft,
            {"status": {"old": "PENDING", "new": "REJECTED"}, "rejection_reason": {"changed": True}},
            {"agent_action_id": str(rejected_draft), "agent_action_type": "CREATE_INVOICE"}, source="ai_agent"),
        row(at(3, 8, 55), employee, None, "login_failure", "user", employee.id, meta={"method": "password",
            "reason": "bad_password"}, business=None, ip="203.0.113.0", client="Chrome 131 / Android",
            subject=subject_hash(employee.email)),
        row(at(3, 8, 56), employee, None, "login_success", "user", employee.id, meta={"method": "password"},
            business=None, ip="203.0.113.0", client="Chrome 131 / Android"),
        row(at(2, 14, 12), employee, MembershipRole.EMPLOYEE, "access_denied",
            meta={"method": "GET", "route": "/api/v1/businesses/{id}/expenses",
                  "message": "Bu işlem yalnızca işletme sahibi ve yöneticilere açıktır."},
            ip="203.0.113.0", client="Chrome 131 / Android"),
    ]
    if upcoming is not None:
        rows.append(row(at(1, 21, 14), None, None, "create", "appointment", upcoming.id,
                        {"customer_name": {"new": upcoming.customer_name},
                         "customer_phone": {"new": mask_phone(upcoming.customer_phone)},
                         "appointment_date": {"new": upcoming.appointment_date.isoformat()},
                         "start_time": {"new": upcoming.start_time.isoformat()},
                         "status": {"new": "PENDING"}},
                        source="public", ip="198.51.100.0", client="Chrome 130 / Android"))
    db.execute(insert(AuditLog.__table__), rows)
    return len(rows)


# ---------------------------------------------------------------- documents (optional)

def _add_documents(db: Session, business_id, owner_id) -> int:
    """Adds the demo documents that are missing and indexes them (embedding API calls)."""
    from app.modules.document.tasks import process_document
    from app.shared.storage.storage import UPLOAD_DIR

    added = []
    for name, text in DOCS.items():
        exists = db.scalar(select(Document.id).where(Document.business_id == business_id,
                                                     Document.original_name == name))
        if exists:
            continue
        stored = f"{uuid.uuid4()}.txt"
        path = Path(UPLOAD_DIR) / stored
        path.write_text(text, encoding="utf-8")
        doc = Document(business_id=business_id, uploaded_by=owner_id, file_name=stored, original_name=name,
                       mime_type="text/plain", file_size=path.stat().st_size, storage_path=str(path),
                       status=DocumentStatus.UPLOADED)
        db.add(doc)
        db.flush()
        added.append(doc.id)
    db.commit()
    for doc_id in added:
        process_document(doc_id)
    return len(added)


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BusinessOS demo işletmesini kurar.")
    parser.add_argument("--reset", action="store_true", help="Yalnızca demo işletmeyi silip yeniden kurar.")
    parser.add_argument("--with-docs", action="store_true",
                        help="Bilgi tabanına demo belgeleri ekler (embedding API maliyeti olabilir).")
    args = parser.parse_args(argv)

    try:
        ensure_not_production()
    except ProductionRefused as exc:
        print(exc, file=sys.stderr)
        return 2

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover
        pass
    os.chdir(BACKEND_DIR)  # storage/ paths are relative to backend/

    from app.db.session import SessionLocal, engine
    engine.echo = False
    db = SessionLocal()
    try:
        result = seed_demo(db, password=os.getenv("DEMO_PASSWORD") or None, reset=args.reset,
                           with_docs=args.with_docs)
    finally:
        db.close()

    if result.created:
        print(f"Demo işletme kuruldu: {DEMO_NAME} ({result.business_id})")
    else:
        print(f"Demo işletme zaten var, değişiklik yapılmadı: {DEMO_NAME} ({result.business_id})")
        if not os.getenv("DEMO_PASSWORD"):
            print("Şifre değişmedi. Yenisi için DEMO_PASSWORD verin veya --reset kullanın.")
    for key, value in result.counts.items():
        print(f"  {key:<14}{value}")
    print("Giriş e-postaları: " + ", ".join(f"{e} ({r.value})" for e, _, _, r in DEMO_USERS))
    if result.password:
        print(f"Oluşturulan şifre (yalnızca bir kez gösterilir): {result.password}")
    elif result.created:
        print("Şifre: DEMO_PASSWORD ortam değişkenindeki değer.")
    if whatsapp_live():
        print("UYARI: WhatsApp hesabı tanımlı; demo hatırlatma kuralı pasif oluşturuldu.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
