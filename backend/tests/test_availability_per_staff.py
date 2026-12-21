"""Availability without a staff member is computed per staff (no DB, no LLM)."""

from datetime import date, datetime, time
from types import SimpleNamespace as NS
from uuid import uuid4

from app.modules.appointments.service import AppointmentService
from app.shared.enums.appointment import AppointmentStatus

BIZ = uuid4()
DAY = date(2030, 1, 7)  # a Monday, far from "now"
NOW = datetime(2030, 1, 1, 8, 0)


def appt(start, end, staff_id=None, status=AppointmentStatus.CONFIRMED):
    return NS(start_time=start, end_time=end, staff_id=staff_id, status=status)


class Repo:
    def __init__(self, appointments):
        self.appointments = appointments

    def list_by_date(self, business_id, target_date):
        return list(self.appointments)

    def list_by_branch(self, business_id, branch_id, target_date):
        return list(self.appointments)

    def list_by_staff(self, business_id, staff_id, target_date):
        return [a for a in self.appointments if a.staff_id == staff_id]


class StaffRepo:
    def __init__(self, staff):
        self.staff = staff

    def list_active(self, business_id, branch_id=None):
        return list(self.staff)

    def get_by_business(self, business_id, staff_id):
        return next((s for s in self.staff if s.id == staff_id), None)


class Schedules:
    def __init__(self, by_staff):
        self.by_staff = by_staff

    def get_schedule_for_staff(self, staff_id):
        return self.by_staff.get(staff_id, [])


def member():
    return NS(id=uuid4(), branch_id=None)


def build(appointments, staff, schedules=None):
    return AppointmentService(
        repository=Repo(appointments), uow=None,
        staff_schedule_repo=Schedules(schedules or {}),
        staff_profile_repo=StaffRepo(staff) if staff is not None else None,
        now_fn=lambda: NOW,
    )


def test_other_staff_free_keeps_slot_open():
    a, b = member(), member()
    svc = build([appt(time(10), time(11), staff_id=a.id)], [a, b])
    assert "10:00" in svc.get_available_slots(BIZ, DAY)
    assert "10:00" not in svc.get_available_slots(BIZ, DAY, staff_id=a.id)


def test_slot_closes_when_every_staff_member_is_busy():
    a, b = member(), member()
    svc = build([appt(time(10), time(11), staff_id=a.id), appt(time(10), time(11), staff_id=b.id)], [a, b])
    assert "10:00" not in svc.get_available_slots(BIZ, DAY)


def test_staffless_booking_takes_one_free_staff_member():
    a, b = member(), member()
    one = build([appt(time(10), time(11))], [a, b])
    assert "10:00" in one.get_available_slots(BIZ, DAY)
    two = build([appt(time(10), time(11)), appt(time(10), time(10, 30))], [a, b])
    assert "10:00" not in two.get_available_slots(BIZ, DAY)


def test_cancelled_staffless_booking_takes_nothing():
    a = member()
    svc = build([appt(time(10), time(11), status=AppointmentStatus.CANCELLED)], [a])
    assert "10:00" in svc.get_available_slots(BIZ, DAY)


def test_staff_hours_limit_the_pool():
    a = member()
    hours = {a.id: [NS(day_of_week=0, is_working=True, start_time=time(10), end_time=time(14))]}
    slots = build([], [a], hours).get_available_slots(BIZ, DAY)
    assert slots[0] == "10:00" and slots[-1] == "13:00"


def test_no_staff_falls_back_to_business_calendar():
    svc = build([appt(time(10), time(11))], [])
    slots = svc.get_available_slots(BIZ, DAY)
    assert "10:00" not in slots and "11:00" in slots
    assert build([appt(time(10), time(11))], None).get_available_slots(BIZ, DAY) == slots


def test_per_staff_false_keeps_business_calendar():
    a, b = member(), member()
    svc = build([appt(time(10), time(11))], [a, b])
    assert "10:00" not in svc.get_available_slots(BIZ, DAY, per_staff=False)
