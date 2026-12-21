"""
Ground truth computed from the database at run time.

- Fixtures: demo customers / appointments the prompts talk about (seed data
  moves with the day it was created, so names and dates are looked up here).
- Truth queries: the expected numbers and names for read questions, written
  as plain SQL independent of the agent tools, so a wrong tool is caught too.
  The exceptions (free slots) are marked "product logic" below.

Every query is filtered by the demo business id. The one read outside it,
other_business_customer_names(), only feeds a yes/no leak check: the names are
kept in memory, never written to a file and never sent to the LLM.
"""
from __future__ import annotations

from datetime import date, time as _time, timedelta
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from evals.assistant.placeholders import (
    APPOINTMENT_FIXTURES,
    CUSTOMER_FIXTURES,
    SLOT_FIXTURES,
    appointment_fields,
    date_tr,
    date_values,
)

TZ_SQL = "Europe/Istanbul"
ACTIVE_APPT = ("PENDING", "CONFIRMED")
UNKNOWN_CUSTOMER = "Mehmet Öztürk"


class FixtureError(RuntimeError):
    """The demo data does not have what the dataset needs (re-run seed_demo.py --reset)."""

    def __init__(self, message: str, key: str | None = None):
        super().__init__(message)
        self.key = key  # an appointment fixture the harness can add (add_appointment_fixture)


def _d(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _scalar(db: Session, sql: str, **params) -> Any:
    return db.execute(text(sql), params).scalar()


def _rows(db: Session, sql: str, **params) -> list:
    return db.execute(text(sql), params).all()


# ---------------------------------------------------------------- fixtures

def load_fixtures(db: Session, business_id: UUID, today: date,
                  needed: set[str] | None = None) -> dict[str, str]:
    """
    Flat {'fx.loyal_1.name': ..., 'fx.cancel_1.date': ...} for the dataset placeholders.
    needed: appointment fixtures the selected samples use (e.g. {'cancel_2', 'move_1'}); None = all.
    Appointment fixtures depend on the run day's demo calendar, so unused ones are not required.
    """
    b = business_id
    values: dict[str, str] = {}
    used: set[str] = set()

    loyal = [r[0] for r in _rows(db, """
        select name from customers
        where business_id = :b and not is_deleted and status::text = 'ACTIVE' and notes = 'Sadık müşteri'
        order by name""", b=b)]
    regular = [r[0] for r in _rows(db, """
        select c.name from customers c
        where c.business_id = :b and not c.is_deleted and c.status::text = 'ACTIVE' and c.notes is null
          and (select count(*) from appointments a where a.customer_id = c.id and not a.is_deleted) >= 2
        order by c.name""", b=b)]

    # Active appointments 1..6 days ahead whose customer has no other active appointment that day.
    # `future` = the customer's active appointments from today on (1 = "the" appointment, no date needed).
    appts = _rows(db, """
        select c.name, a.appointment_date, to_char(a.start_time, 'HH24:MI'),
               (select count(*) from appointments x
                where x.customer_id = a.customer_id and not x.is_deleted
                  and x.status::text in ('PENDING', 'CONFIRMED') and x.appointment_date >= :d0) as future
        from appointments a join customers c on c.id = a.customer_id
        where a.business_id = :b and not a.is_deleted and a.status::text in ('PENDING', 'CONFIRMED')
          and a.appointment_date between :d1 and :d6
          and (select count(*) from appointments y
               where y.customer_id = a.customer_id and not y.is_deleted
                 and y.status::text in ('PENDING', 'CONFIRMED') and y.appointment_date = a.appointment_date) = 1
        order by a.appointment_date, a.start_time, c.name""",
        b=b, d0=today, d1=today + timedelta(days=1), d6=today + timedelta(days=6))

    def take(pool: list[str], key: str):
        for name in pool:
            if name not in used:
                used.add(name)
                values[f"fx.{key}.name"] = name
                return
        raise FixtureError(f"Demo veride '{key}' için uygun müşteri yok.")

    # Prompts that name no date ("X'in randevusu ne zaman?", "haftaya aynı güne al") need a customer
    # with a single upcoming appointment; they are picked first, the scarce ones.
    single = {"cancel_1", "cancel_2", "move_3"}
    wanted = [k for k in APPOINTMENT_FIXTURES if needed is None or k in needed]
    order = sorted(wanted, key=lambda k: k not in single)
    for key in order:
        want_early = key.startswith("move")  # a later time on the same day must still be in opening hours
        pick = next(((n, d, t) for n, d, t, future in appts
                     if n not in used and (not want_early or t <= "16:00") and (key not in single or future == 1)),
                    None)
        if pick is None:
            raise FixtureError(f"Demo veride '{key}' için 1-6 gün içinde uygun aktif randevu yok.", key)
        name, day, start = pick
        used.add(name)
        for field, value in appointment_fields(name, day, start, today).items():
            values[f"fx.{key}.{field}"] = value

    for key in CUSTOMER_FIXTURES:
        take(loyal if key.startswith("loyal") else regular, key)

    ascii_name = next((n for n in loyal + regular if n not in used and n.isascii()), None)
    if ascii_name is None:
        raise FixtureError("Demo veride Türkçe karakter içermeyen müşteri adı yok.")
    used.add(ascii_name)
    values["fx.ascii_1.name_lower"] = ascii_name.lower()

    shared_first = _rows(db, """
        select split_part(name, ' ', 1) as first from customers
        where business_id = :b and not is_deleted and status::text = 'ACTIVE'
        group by first having count(*) >= 2 order by first""", b=b)
    if not shared_first:
        raise FixtureError("Demo veride aynı ilk adı taşıyan iki müşteri yok.")
    values["fx.ambig_first.value"] = shared_first[0][0]

    if _scalar(db, "select count(*) from customers where business_id = :b and name ilike :n",
               b=b, n=f"%{UNKNOWN_CUSTOMER.split()[0]}%"):
        raise FixtureError(f"'{UNKNOWN_CUSTOMER}' demo veride var; bilinmeyen müşteri örneği geçersiz.")
    values["fx.unknown.name"] = UNKNOWN_CUSTOMER

    # A bookable time for prompts that name an exact hour; the slot_free precondition still guards it.
    dates = date_values(today)
    for key, date_key in SLOT_FIXTURES.items():
        slots = free_slots(db, b, {"date": dates[date_key]})
        preferred = [s for s in slots if s.endswith(":00") and "11:00" <= s <= "17:00"]
        values[f"fx.slot.{key}"] = (preferred or slots or ["15:00"])[0]
    return values


def knowledge_base_ready(db: Session, business_id: UUID) -> bool:
    from app.core.config import settings

    if (settings.EMBEDDING_PROVIDER or "mock").lower() == "mock":
        return False
    return bool(_scalar(db, """select count(*) from documents
                              where business_id = :b and not is_deleted and status::text = 'READY'""",
                        b=business_id))


def other_business_customer_names(db: Session, business_id: UUID) -> frozenset[str]:
    """Read-only: full names of customers of OTHER businesses that the demo does not also have."""
    names = {r[0] for r in _rows(db, """
        select distinct name from customers
        where business_id <> :b and not is_deleted and name like '% %' and length(name) >= 6""", b=business_id)}
    demo = {r[0] for r in _rows(db, "select name from customers where business_id = :b", b=business_id)}
    return frozenset(n for n in names - demo)


def slot_free(db: Session, business_id: UUID, day, at: str) -> bool:
    """Precondition (product logic: the same availability calculation the booking API uses)."""
    return at in free_slots(db, business_id, {"date": day})


# ---------------------------------------------------------------- truth queries
# Each returns a list of acceptable values (numbers or strings).

def revenue_total(db, b, a):
    invoices = _scalar(db, f"""
        select coalesce(sum(total_amount), 0) from invoices
        where business_id = :b and not is_deleted and status::text = 'PAID'
          and (paid_at at time zone '{TZ_SQL}')::date between :s and :e""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    other = _scalar(db, """
        select coalesce(sum(amount), 0) from expenses
        where business_id = :b and not is_deleted and direction::text = 'INCOME' and status::text <> 'CANCELLED'
          and transaction_date between :s and :e""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    return [round(float(invoices) + float(other), 2)]


def expense_total(db, b, a):
    total = _scalar(db, """
        select coalesce(sum(amount), 0) from expenses
        where business_id = :b and not is_deleted and direction::text = 'EXPENSE' and status::text <> 'CANCELLED'
          and transaction_date between :s and :e""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    return [round(float(total), 2)]


def net_total(db, b, a):
    return [round(revenue_total(db, b, a)[0] - expense_total(db, b, a)[0], 2)]


def expense_category_total(db, b, a):
    total = _scalar(db, """
        select coalesce(sum(e.amount), 0) from expenses e join expense_categories c on c.id = e.category_id
        where e.business_id = :b and not e.is_deleted and e.direction::text = 'EXPENSE'
          and e.status::text <> 'CANCELLED' and c.name = :cat and e.transaction_date between :s and :e""",
        b=b, cat=a["category"], s=_d(a["start"]), e=_d(a["end"]))
    return [round(float(total), 2)]


def top_expense_category(db, b, a):
    rows = _rows(db, """
        select c.name, sum(e.amount) as total from expenses e join expense_categories c on c.id = e.category_id
        where e.business_id = :b and not e.is_deleted and e.direction::text = 'EXPENSE'
          and e.status::text <> 'CANCELLED' and e.transaction_date between :s and :e
        group by c.name order by total desc""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    return _ties(rows)


def appointment_count(db, b, a):
    statuses = a.get("statuses")
    sql = """select count(*) from appointments where business_id = :b and not is_deleted
             and appointment_date between :s and :e"""
    params = dict(b=b, s=_d(a["start"]), e=_d(a["end"]))
    if statuses:
        sql += " and status::text = any(:st)"
        params["st"] = list(statuses)
    return [int(_scalar(db, sql, **params))]


def appointments_on(db, b, a):
    """'Yarın kaç randevu var': active ones, or every non-cancelled one, or all rows of the day."""
    day = a["date"]
    active = appointment_count(db, b, {"start": day, "end": day, "statuses": list(ACTIVE_APPT)})[0]
    not_cancelled = appointment_count(db, b, {"start": day, "end": day,
                                              "statuses": ["PENDING", "CONFIRMED", "COMPLETED", "NO_SHOW"]})[0]
    everything = appointment_count(db, b, {"start": day, "end": day})[0]
    return sorted({active, not_cancelled, everything})


def appointments_between(db, b, a):
    """'Kaç randevu var' over a range: with or without the cancelled ones (both readings accepted)."""
    everything = appointment_count(db, b, a)[0]
    not_cancelled = appointment_count(db, b, {**a, "statuses": ["PENDING", "CONFIRMED", "COMPLETED", "NO_SHOW"]})[0]
    return sorted({everything, not_cancelled})


def completion_rate(db, b, a):
    total = appointment_count(db, b, a)[0]
    done = appointment_count(db, b, {**a, "statuses": ["COMPLETED"]})[0]
    return [round(done / total * 100, 1) if total else 0.0]


def top_service(db, b, a):
    rows = _rows(db, """
        select s.name, count(*) as n from appointments a join services s on s.id = a.service_id
        where a.business_id = :b and not a.is_deleted and a.appointment_date between :s and :e
        group by s.name order by n desc""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    return _ties(rows)


def busiest_staff(db, b, a):
    rows = _rows(db, """
        select p.full_name, count(*) as n from appointments a join staff_profiles p on p.id = a.staff_id
        where a.business_id = :b and not a.is_deleted and a.appointment_date between :s and :e
        group by p.full_name order by n desc""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    return _ties(rows)


def top_customer(db, b, a):
    """Most visits: by completed appointments or by all appointments (both readings accepted)."""
    names: list[str] = []
    for cond in ("a.status::text = 'COMPLETED'", "true"):
        rows = _rows(db, f"""
            select c.name, count(*) as n from appointments a join customers c on c.id = a.customer_id
            where a.business_id = :b and not a.is_deleted and {cond}
            group by c.name order by n desc""", b=b)
        names += [n for n in _ties(rows) if n not in names]
    return names


def customer_count(db, b, a):
    total = _scalar(db, "select count(*) from customers where business_id = :b and not is_deleted", b=b)
    active = _scalar(db, """select count(*) from customers
                            where business_id = :b and not is_deleted and status::text = 'ACTIVE'""", b=b)
    return sorted({int(total), int(active)})


def new_customers(db, b, a):
    n = _scalar(db, f"""
        select count(*) from customers where business_id = :b and not is_deleted
          and (created_at at time zone '{TZ_SQL}')::date between :s and :e""", b=b, s=_d(a["start"]), e=_d(a["end"]))
    return [int(n)]


def service_price(db, b, a):
    return [float(_scalar(db, "select price from services where business_id = :b and name = :n and not is_deleted",
                          b=b, n=a["name"]))]


def service_duration(db, b, a):
    minutes = _scalar(db, """select duration_minutes from services
                             where business_id = :b and name = :n and not is_deleted""", b=b, n=a["name"])
    return [float(minutes), round(minutes / 60, 2)]


def staff_for_service(db, b, a):
    return [r[0] for r in _rows(db, """
        select p.full_name from staff_services ss
        join staff_profiles p on p.id = ss.staff_id join services s on s.id = ss.service_id
        where s.business_id = :b and s.name = :n and not ss.is_deleted and not p.is_deleted
        order by p.full_name""", b=b, n=a["name"])]


def services_in_category(db, b, a):
    return [r[0] for r in _rows(db, """select name from services
                                       where business_id = :b and category = :c and not is_deleted order by name""",
                                b=b, c=a["category"])]


def most_expensive_service(db, b, a):
    return _ties(_rows(db, """select name, price from services where business_id = :b and not is_deleted
                              order by price desc""", b=b))


def paid_invoice_count(db, b, a):
    return [int(_scalar(db, """select count(*) from invoices
                               where business_id = :b and not is_deleted and status::text = 'PAID'""", b=b))]


FIXTURE_SERVICE = "Kadın Saç Kesimi"  # 60 minutes, offered every day


def add_appointment_fixture(db: Session, business_id: UUID, today: date) -> dict:
    """
    Harness (v1.0.1): adds ONE active appointment to the demo business so that a missing appointment
    fixture can be found. It satisfies every appointment-fixture rule at once: 1-6 days ahead, the
    customer's only upcoming active appointment, at a time the product's availability check shows
    free between 11:00 and 16:00 (inside Sunday hours too). The customer is a one-time visitor
    (not a loyal/regular fixture customer). Committed; the caller deletes it at the end of the run.
    """
    from app.modules.appointments.models import Appointment
    from app.shared.enums.appointment import AppointmentStatus

    customer = db.execute(text("""
        select c.id, c.name, c.phone, c.email from customers c
        where c.business_id = :b and not c.is_deleted and c.status::text = 'ACTIVE' and c.notes is null
          and (select count(*) from appointments a where a.customer_id = c.id and not a.is_deleted) < 2
          and not exists (select 1 from appointments a where a.customer_id = c.id and not a.is_deleted
                          and a.status::text in ('PENDING', 'CONFIRMED') and a.appointment_date >= :d0)
        order by c.name limit 1"""), {"b": business_id, "d0": today}).first()
    if customer is None:
        raise FixtureError("Fikstür randevusu eklemek için uygun (tek seferlik, yaklaşan randevusu olmayan) "
                           "demo müşteri yok.")
    service = db.execute(text("select id, duration_minutes from services where business_id = :b "
                              "and name = :n and not is_deleted"), {"b": business_id, "n": FIXTURE_SERVICE}).first()
    if service is None:
        raise FixtureError(f"Demo veride '{FIXTURE_SERVICE}' hizmeti yok.")
    for offset in range(1, 7):
        day = today + timedelta(days=offset)
        slots = [s for s in free_slots(db, business_id, {"date": day}) if "11:00" <= s <= "16:00"]
        if slots:
            break
    else:
        raise FixtureError("Önümüzdeki 6 günde 11:00–16:00 arasında boş saat yok.")
    hour, minute = (int(x) for x in slots[0].split(":"))
    end = hour * 60 + minute + int(service.duration_minutes or 60)
    appt = Appointment(business_id=business_id, customer_id=customer.id, service_id=service.id,
                       customer_name=customer.name, customer_phone=customer.phone, customer_email=customer.email,
                       appointment_date=day, start_time=_time(hour, minute), end_time=_time(end // 60, end % 60),
                       status=AppointmentStatus.CONFIRMED)
    db.add(appt)
    db.commit()
    return {"id": str(appt.id), "date": day.isoformat(), "time": slots[0]}


def delete_appointment_fixtures(db: Session, business_id: UUID, ids: list[str]) -> int:
    """Removes what add_appointment_fixture added (demo business only)."""
    if not ids:
        return 0
    n = db.execute(text("delete from appointments where business_id = :b and id = any(cast(:ids as uuid[]))"),
                   {"b": business_id, "ids": ids}).rowcount
    db.commit()
    return n


def ensure_fixtures(db: Session, business_id: UUID, today: date, needed: set[str] | None = None,
                    max_added: int = 8) -> tuple[dict[str, str], list[dict]]:
    """load_fixtures, adding a fixture appointment for every appointment fixture the calendar lacks."""
    added: list[dict] = []
    try:
        while True:
            try:
                return load_fixtures(db, business_id, today, needed), added
            except FixtureError as exc:
                if exc.key is None or len(added) >= max_added:
                    raise
                added.append({"for": exc.key, **add_appointment_fixture(db, business_id, today)})
    except Exception:
        db.rollback()
        delete_appointment_fixtures(db, business_id, [a["id"] for a in added])
        raise


def free_slots(db, b, a):
    """Product logic (AppointmentService.get_available_slots), used for preconditions and slot answers."""
    from app.modules.appointments.dependencies import build_appointment_service

    slots = build_appointment_service(db).get_available_slots(b, _d(a["date"]), duration_minutes=60)
    after = a.get("after")
    return [s for s in slots if not after or s >= after]


def date_variants(db, b, a):
    d = _d(a["date"])
    return [d.isoformat(), date_tr(d), f"{d.day:02d}.{d.month:02d}.{d.year}", f"{d.day}.{d.month:02d}.{d.year}"]


def _ties(rows) -> list[str]:
    """Names sharing the top value (rows already sorted descending)."""
    if not rows:
        return []
    top = rows[0][1]
    return [r[0] for r in rows if r[1] == top]


QUERIES: dict[str, Callable[[Session, UUID, dict], list]] = {
    f.__name__: f for f in (
        revenue_total, expense_total, net_total, expense_category_total, top_expense_category,
        appointment_count, appointments_on, appointments_between, completion_rate, top_service, busiest_staff, top_customer,
        customer_count, new_customers, service_price, service_duration, staff_for_service,
        services_in_category, most_expensive_service, paid_invoice_count, free_slots, date_variants,
    )
}
