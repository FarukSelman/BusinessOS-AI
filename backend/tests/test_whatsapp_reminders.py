"""
WhatsApp appointment reminders (Meta WhatsApp Cloud API, or a simulation).

- Unit tests: phone normalisation and masking, template parameters, the Cloud
  API client (request shape; the access token never reaches an error).
- Integration tests (PostgreSQL, skipped when unreachable): consent rules,
  simulation, duplicates, retries, per-channel "closest reminder" rule, and the
  API (masking by role, test send, consent who/when).

Nothing is sent to Meta: a FakeWhatsApp collects messages and httpx is mocked.
"""
import logging
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.modules.customers.models import Customer
from app.modules.membership.models import Membership
from app.modules.reminders.delivery import (
    SKIP_NO_CONSENT, SKIP_NO_CUSTOMER, SKIP_NO_PHONE, SKIP_SUPERSEDED, send_due_reminders,
)
from app.modules.reminders.models import ReminderLog
from app.modules.reminders.whatsapp import (
    PARAM_ORDER, TEMPLATE_BODY, CloudAPIClient, WhatsAppError, get_whatsapp_client, preview_text,
    template_parameters,
)
from app.modules.user.models import User
from app.shared.enums.membership import MembershipRole
from app.shared.enums.reminder import ReminderChannel, ReminderStatus
from app.shared.enums.user import UserStatus
from app.shared.security.rate_limit import limiter
from app.shared.utils.phone import mask_phone, to_e164
from tests.pg_support import API, auth, make_client, release_client
# Shared PostgreSQL fixtures and helpers of the e-mail reminder tests.
from tests.test_reminders import (  # noqa: F401  (fixtures are used by name)
    NOW, FakeMailer, Session, db, engine, logs_for, reminder_defaults, shop,
)

TOKEN = "EAAG-super-secret-token-123"
WA = ReminderChannel.WHATSAPP


# ====================================================================== unit: phone

@pytest.mark.parametrize("raw, expected", [
    ("0532 123 45 67", "+905321234567"),
    ("05321234567", "+905321234567"),
    ("5321234567", "+905321234567"),
    ("+90 (532) 123-45-67", "+905321234567"),
    ("905321234567", "+905321234567"),
    ("00905321234567", "+905321234567"),
    ("+44 7911 123456", "+447911123456"),
])
def test_to_e164_accepts_common_formats(raw, expected):
    assert to_e164(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "abc", "0212 123 45 67", "053212345", "+1 23", "0532 123 45 67 89"])
def test_to_e164_rejects_landlines_and_garbage(raw):
    assert to_e164(raw) is None


def test_mask_phone_keeps_only_prefix_and_last_two_digits():
    assert mask_phone("+905321234567") == "+90532***67"
    assert mask_phone(None) is None


# ====================================================================== unit: template

def test_template_parameters_follow_the_meta_order_and_fill_blanks():
    ctx = {"customer_name": "Ayşe", "business_name": "Kuaför", "appointment_date": "6 Ekim 2026 Salı",
           "start_time": "14:00", "service_name": None, "staff_name": "x"}
    assert PARAM_ORDER == ("customer_name", "business_name", "appointment_date", "start_time", "service_name")
    assert template_parameters(ctx) == ["Ayşe", "Kuaför", "6 Ekim 2026 Salı", "14:00", "-"]


def test_preview_fills_every_placeholder_and_keeps_the_opt_out_line():
    text = preview_text(["Ayşe", "Kuaför", "6 Ekim", "14:00", "Saç Kesimi"])
    assert "{{" not in text
    assert text.startswith("Merhaba Ayşe, Kuaför randevunuzu hatırlatırız: 6 Ekim, saat 14:00 – Saç Kesimi.")
    assert "almak istemiyorsanız" in text
    assert TEMPLATE_BODY.count("{{") == 5


def test_simulation_without_token_or_phone_number_id(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123")
    assert get_whatsapp_client() is None
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    assert get_whatsapp_client() is None
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123")
    assert isinstance(get_whatsapp_client(), CloudAPIClient)


# ====================================================================== unit: Cloud API client

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "111222")
    monkeypatch.setattr(settings, "WHATSAPP_API_VERSION", "v23.0")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", "randevu_hatirlatma")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_LANGUAGE", "tr")
    monkeypatch.setattr(settings, "WHATSAPP_TIMEOUT_SECONDS", 9)


def _response(status, payload):
    return httpx.Response(status, json=payload, request=httpx.Request("POST", "https://graph.facebook.com/x"))


def test_client_sends_the_template_from_settings(live):
    with mock.patch("app.modules.reminders.whatsapp.httpx.post",
                    return_value=_response(200, {"messages": [{"id": "wamid.ABC"}]})) as post:
        message_id = CloudAPIClient().send_template("+905321234567", ["a", "b", "c", "d", "e"])
    assert message_id == "wamid.ABC"
    url = post.call_args.args[0]
    kwargs = post.call_args.kwargs
    assert url == "https://graph.facebook.com/v23.0/111222/messages"
    assert kwargs["timeout"] == 9
    assert kwargs["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    body = kwargs["json"]
    assert body["to"] == "+905321234567" and body["type"] == "template"
    assert body["template"]["name"] == "randevu_hatirlatma"
    assert body["template"]["language"] == {"code": "tr"}
    assert [p["text"] for p in body["template"]["components"][0]["parameters"]] == ["a", "b", "c", "d", "e"]


def test_client_error_messages_never_contain_the_token(live):
    # A transport error whose text carries the token (e.g. a proxy echoing headers)
    with mock.patch("app.modules.reminders.whatsapp.httpx.post",
                    side_effect=httpx.ConnectError(f"boom Authorization: Bearer {TOKEN}")):
        with pytest.raises(WhatsAppError) as exc:
            CloudAPIClient().send_template("+905321234567", ["a"] * 5)
    assert TOKEN not in str(exc.value) and "ConnectError" in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__  # no chained traceback

    # An API error whose body repeats the token
    payload = {"error": {"code": 190, "message": f"Invalid OAuth access token {TOKEN}"}}
    with mock.patch("app.modules.reminders.whatsapp.httpx.post", return_value=_response(401, payload)):
        with pytest.raises(WhatsAppError) as exc:
            CloudAPIClient().send_template("+905321234567", ["a"] * 5)
    assert str(exc.value) == "WhatsApp gönderimi başarısız (HTTP 401, kod 190)."


# ====================================================================== integration helpers

class FakeWhatsApp:
    def __init__(self, fail_times=0, error=None):
        self.sent: list[dict] = []
        self.fail_times = fail_times
        self.error = error or WhatsAppError("WhatsApp gönderimi başarısız (HTTP 500).")

    def send_template(self, to, params):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise self.error
        self.sent.append({"to": to, "params": params})
        return f"wamid.{len(self.sent)}"


def customer(db, shop, phone="0532 123 45 67", opt_in=True):
    c = Customer(business_id=shop.business.id, name="Ayşe Kaya", phone=phone, whatsapp_opt_in=opt_in)
    db.add(c)
    db.commit()
    return c


def run_wa(db, at=NOW, whatsapp=None, mailer=None):
    """whatsapp=None means simulation (no account)."""
    mailer = mailer or FakeMailer()
    report = send_due_reminders(db, now=at, mailer=mailer, whatsapp=whatsapp)
    return report, mailer


# ====================================================================== integration: delivery

def test_opted_in_customer_gets_the_template_with_e164_number(db, shop):
    shop.config(24, channel=WA)
    appt = shop.appointment(timedelta(hours=20), customer=customer(db, shop))
    wa = FakeWhatsApp()
    report, mailer = run_wa(db, whatsapp=wa)

    assert report.sent == 1 and mailer.sent == []
    [msg] = wa.sent
    assert msg["to"] == "+905321234567"
    assert msg["params"][0] == "Ayşe Kaya" and msg["params"][1] == "Kuaför"
    assert msg["params"][3] == (NOW + timedelta(hours=20)).strftime("%H:%M")
    assert msg["params"][4] == "Saç Kesimi"
    [log] = logs_for(db, appt)
    assert log.status == ReminderStatus.SENT and log.channel == WA
    assert log.recipient_phone == "+905321234567" and log.provider_message_id == "wamid.1"
    assert log.is_simulated is False and log.rendered_preview.startswith("Merhaba Ayşe Kaya")


def test_simulation_records_preview_and_sends_nothing(db, shop):
    shop.config(24, channel=WA)
    appt = shop.appointment(timedelta(hours=20), customer=customer(db, shop))
    with mock.patch("app.modules.reminders.whatsapp.httpx.post") as post:
        report, _ = run_wa(db, whatsapp=None)
    post.assert_not_called()
    assert report.simulated == 1 and report.sent == 0
    [log] = logs_for(db, appt)
    assert log.status == ReminderStatus.SENT and log.is_simulated is True
    assert "Saç Kesimi" in log.rendered_preview and log.provider_message_id is None

    again, _ = run_wa(db, at=NOW + timedelta(minutes=5), whatsapp=None)
    assert again.simulated == 0  # recorded once, like a real send


@pytest.mark.parametrize("make, reason", [
    (lambda db, shop: customer(db, shop, opt_in=False), SKIP_NO_CONSENT),
    (lambda db, shop: customer(db, shop, phone="0212 123 45 67"), SKIP_NO_PHONE),
    (lambda db, shop: None, SKIP_NO_CUSTOMER),
])
def test_no_consent_invalid_phone_or_no_customer_is_skipped(db, shop, make, reason):
    shop.config(24, channel=WA)
    appt = shop.appointment(timedelta(hours=20), customer=make(db, shop))
    wa = FakeWhatsApp()
    report, _ = run_wa(db, whatsapp=wa)
    assert wa.sent == [] and report.skipped == 1
    [log] = logs_for(db, appt)
    assert log.status == ReminderStatus.SKIPPED and log.error_message == reason


def test_opted_out_customer_gets_nothing(db, shop):
    c = customer(db, shop)
    c.whatsapp_opt_in = False  # withdrawn after opting in
    db.commit()
    shop.config(24, channel=WA)
    shop.appointment(timedelta(hours=20), customer=c)
    wa = FakeWhatsApp()
    run_wa(db, whatsapp=wa)
    assert wa.sent == []


def test_customer_of_another_business_is_not_used(db, shop):
    from tests.test_reminders import Shop
    other = Shop(db, name="Berber")
    foreign = customer(db, other)
    shop.config(24, channel=WA)
    appt = shop.appointment(timedelta(hours=20), customer=foreign)
    wa = FakeWhatsApp()
    run_wa(db, whatsapp=wa)
    assert wa.sent == []
    [log] = logs_for(db, appt)
    assert log.error_message == SKIP_NO_CUSTOMER


def test_second_scan_does_not_send_again(db, shop):
    shop.config(24, channel=WA)
    shop.appointment(timedelta(hours=20), customer=customer(db, shop))
    wa = FakeWhatsApp()
    run_wa(db, whatsapp=wa)
    run_wa(db, at=NOW + timedelta(minutes=5), whatsapp=wa)
    run_wa(db, at=NOW + timedelta(minutes=10), whatsapp=wa)
    assert len(wa.sent) == 1


def test_failed_send_is_retried_then_stops_at_max_attempts(db, shop):
    shop.config(24, channel=WA)
    appt = shop.appointment(timedelta(hours=20), customer=customer(db, shop))
    wa = FakeWhatsApp(fail_times=1)
    first, _ = run_wa(db, whatsapp=wa)
    assert first.failed == 1
    [log] = logs_for(db, appt)
    assert log.status == ReminderStatus.FAILED and log.error_message == "WhatsApp gönderimi başarısız (HTTP 500)."
    second, _ = run_wa(db, at=NOW + timedelta(minutes=5), whatsapp=wa)
    assert second.sent == 1 and len(wa.sent) == 1

    appt2 = shop.appointment(timedelta(hours=21), customer=customer(db, shop, phone="05329998877"))
    always = FakeWhatsApp(fail_times=99)
    for i in range(5):
        run_wa(db, at=NOW + timedelta(minutes=10 + 5 * i), whatsapp=always)
    [log2] = logs_for(db, appt2)
    assert log2.status == ReminderStatus.FAILED and log2.attempts == settings.REMINDER_MAX_ATTEMPTS


def test_token_never_reaches_logs_db_or_report(db, shop, live, caplog):
    """A real client whose transport error and API error both echo the token."""
    shop.config(24, channel=WA)
    a1 = shop.appointment(timedelta(hours=20), customer=customer(db, shop))
    a2 = shop.appointment(timedelta(hours=21), customer=customer(db, shop, phone="05329998877"))
    calls = iter([
        httpx.ConnectError(f"proxy said Bearer {TOKEN}"),
        _response(400, {"error": {"code": 131000, "message": f"bad token {TOKEN}"}}),
    ])

    def fake_post(*args, **kwargs):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    caplog.set_level(logging.DEBUG)
    with mock.patch("app.modules.reminders.whatsapp.httpx.post", side_effect=fake_post):
        report = send_due_reminders(db, now=NOW, mailer=FakeMailer())  # client from settings: live
    assert report.failed == 2
    stored = [l.error_message for l in logs_for(db, a1) + logs_for(db, a2)]
    assert all(TOKEN not in (e or "") for e in stored), stored
    assert TOKEN not in caplog.text
    assert TOKEN not in str(report.as_dict())


def test_unexpected_exception_text_is_not_stored(db, shop):
    shop.config(24, channel=WA)
    appt = shop.appointment(timedelta(hours=20), customer=customer(db, shop))
    run_wa(db, whatsapp=FakeWhatsApp(fail_times=1, error=RuntimeError(f"leak {TOKEN}")))
    [log] = logs_for(db, appt)
    assert log.error_message == "WhatsApp gönderimi başarısız (RuntimeError)."


def test_whatsapp_budget_per_scan(db, shop, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_MAX_PER_SCAN", 2)
    shop.config(24, channel=WA)
    for i in range(3):
        shop.appointment(timedelta(hours=20 + i), customer=customer(db, shop, phone=f"053200000{i:02d}"))
    wa = FakeWhatsApp()
    run_wa(db, whatsapp=wa)
    assert len(wa.sent) == 2
    run_wa(db, at=NOW + timedelta(minutes=5), whatsapp=wa)
    assert len(wa.sent) == 3


# ====================================================================== regression: rule per channel

def test_email_and_whatsapp_at_the_same_hours_do_not_skip_each_other(db, shop):
    """Regression: "send the closest due reminder, skip the others" runs per channel.

    Across channels, an e-mail and a WhatsApp config with the same hours (or a
    late booking with e-mail 24 h + WhatsApp 2 h) would mark one as superseded.
    """
    email24, wa24, wa2 = shop.config(24), shop.config(24, channel=WA), shop.config(2, channel=WA)
    appt = shop.appointment(timedelta(hours=20), email="musteri@example.com", customer=customer(db, shop))
    late = shop.appointment(timedelta(hours=1, minutes=30), email="gec@example.com",
                            customer=customer(db, shop, phone="05329998877"))
    wa = FakeWhatsApp()
    report, mailer = run_wa(db, whatsapp=wa)

    # 20 h ahead: one e-mail (24 h) and one WhatsApp (24 h)
    assert [m["to"] for m in mailer.sent].count("musteri@example.com") == 1
    assert [m["to"] for m in wa.sent].count("+905321234567") == 1
    by_config = {l.reminder_config_id: l for l in logs_for(db, appt)}
    assert by_config[email24.id].status == ReminderStatus.SENT
    assert by_config[wa24.id].status == ReminderStatus.SENT

    # Late booking: e-mail 24 h is still sent; WhatsApp sends 2 h and skips its own 24 h only
    assert [m["to"] for m in mailer.sent].count("gec@example.com") == 1
    assert [m["to"] for m in wa.sent].count("+905329998877") == 1
    late_logs = {l.reminder_config_id: l for l in logs_for(db, late)}
    assert late_logs[email24.id].status == ReminderStatus.SENT
    assert late_logs[wa2.id].status == ReminderStatus.SENT
    assert late_logs[wa24.id].status == ReminderStatus.SKIPPED
    assert late_logs[wa24.id].error_message == SKIP_SUPERSEDED
    assert report.sent == 4 and report.skipped == 1


# ====================================================================== consent storage

def test_existing_and_new_customers_start_without_consent(db, shop):
    c = Customer(business_id=shop.business.id, name="Yeni", phone="05320001122")
    db.add(c)
    db.commit()
    db.refresh(c)
    assert c.whatsapp_opt_in is False and c.whatsapp_opt_in_at is None


def test_migration_adds_columns_without_bulk_opt_in():
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "f2a3b4c5d6e8_faz15_whatsapp_reminders.py"
    source = path.read_text(encoding="utf-8")
    upgrade = source.split("def upgrade")[1].split("def downgrade")[0]
    assert "whatsapp_opt_in" in upgrade
    assert "UPDATE" not in upgrade.upper().replace("ON UPDATE", "")
    assert "server_default=sa.false()" in upgrade or "server_default=sa.text('false')" in upgrade


# ====================================================================== API

@pytest.fixture
def wa_api(engine, db, shop, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    monkeypatch.setattr(limiter, "redis_url", None)
    limiter.reset()
    sfx = uuid.uuid4().hex[:8]
    users = {}
    for role in ("owner", "admin", "employee", "viewer"):
        users[role] = User(first_name=role.capitalize(), last_name="Test", email=f"{role}-{sfx}@test.local",
                           password_hash="x", status=UserStatus.ACTIVE)
    db.add_all(users.values())
    db.flush()
    for role, user in users.items():
        db.add(Membership(user_id=user.id, business_id=shop.business.id, role=MembershipRole[role.upper()]))
    db.commit()
    with make_client(engine) as client:
        yield client, users
    release_client()


def rbase(shop):
    return f"{API}/businesses/{shop.business.id}/reminders"


def test_logs_show_masked_phone_and_preview_only_to_owner_admin(wa_api, db, shop):
    client, users = wa_api
    shop.config(24, channel=WA)
    shop.appointment(timedelta(hours=20), email=None, customer=customer(db, shop))
    run_wa(db, whatsapp=None)

    for role in ("owner", "admin"):
        [row] = client.get(f"{rbase(shop)}/logs", headers=auth(users[role])).json()
        assert row["channel"] == "WHATSAPP" and row["is_simulated"] is True
        assert row["recipient_phone"] == "+90532***67"
        assert row["rendered_preview"].startswith("Merhaba Ayşe Kaya")
    for role in ("employee", "viewer"):
        r = client.get(f"{rbase(shop)}/logs", headers=auth(users[role]))
        assert r.status_code == 200, r.text
        [row] = r.json()
        assert row["recipient_phone"] is None and row["rendered_preview"] is None
        assert "1234567" not in r.text


def test_whatsapp_status_reports_simulation(wa_api, shop):
    client, users = wa_api
    r = client.get(f"{rbase(shop)}/whatsapp", headers=auth(users["employee"]))
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "simulation" and "simülasyon" in data["message"]
    assert data["template_name"] == settings.WHATSAPP_TEMPLATE_NAME
    assert data["template_body"] == TEMPLATE_BODY
    assert TOKEN not in r.text


def test_whatsapp_config_can_be_created(wa_api, shop):
    client, users = wa_api
    r = client.post(f"{rbase(shop)}/configs", headers=auth(users["owner"]),
                    json={"channel": "WHATSAPP", "hours_before": 24, "message_template": "x"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["channel"] == "WHATSAPP"


def test_send_test_in_simulation_returns_preview_and_masked_number(wa_api, shop):
    client, users = wa_api
    config = shop.config(24, channel=WA)
    with mock.patch("app.modules.reminders.whatsapp.httpx.post") as post:
        r = client.post(f"{rbase(shop)}/send-test/{config.id}?phone=0532 123 45 67", headers=auth(users["owner"]))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "simulated" and r.json()["recipient"] == "+90532***67"
    assert "Merhaba" in r.json()["preview"]
    post.assert_not_called()


def test_send_test_live_sends_and_needs_a_valid_number(wa_api, shop, live):
    client, users = wa_api
    config = shop.config(24, channel=WA)
    with mock.patch("app.modules.reminders.whatsapp.httpx.post",
                    return_value=_response(200, {"messages": [{"id": "wamid.T"}]})) as post:
        bad = client.post(f"{rbase(shop)}/send-test/{config.id}?phone=0212 000 00 00", headers=auth(users["owner"]))
        ok = client.post(f"{rbase(shop)}/send-test/{config.id}?phone=05321234567", headers=auth(users["owner"]))
    assert bad.status_code == 400 and "geçerli bir cep telefonu" in bad.json()["message"]
    assert ok.status_code == 200 and ok.json()["status"] == "sent"
    assert post.call_count == 1


def test_send_test_live_failure_is_502_without_token(wa_api, shop, live):
    client, users = wa_api
    config = shop.config(24, channel=WA)
    with mock.patch("app.modules.reminders.whatsapp.httpx.post",
                    return_value=_response(401, {"error": {"code": 190, "message": TOKEN}})):
        r = client.post(f"{rbase(shop)}/send-test/{config.id}?phone=05321234567", headers=auth(users["owner"]))
    assert r.status_code == 502 and TOKEN not in r.text


def test_send_test_is_admin_only_and_rate_limited(wa_api, shop, monkeypatch):
    client, users = wa_api
    monkeypatch.setattr(settings, "REMINDER_TEST_LIMIT", 2)
    config = shop.config(24, channel=WA)
    url = f"{rbase(shop)}/send-test/{config.id}"
    assert client.post(url, headers=auth(users["employee"])).status_code == 403
    assert client.post(url, headers=auth(users["viewer"])).status_code == 403
    assert client.post(url, headers=auth(users["owner"])).status_code == 200
    assert client.post(url, headers=auth(users["owner"])).status_code == 200
    limited = client.post(url, headers=auth(users["owner"]))
    assert limited.status_code == 429 and "Çok fazla test" in limited.json()["message"]
    assert client.post(url, headers=auth(users["admin"])).status_code == 200  # counted per user


def test_consent_put_records_who_and_when_for_opt_in_and_out(wa_api, db, shop):
    client, users = wa_api
    c = customer(db, shop, opt_in=False)
    url = f"{API}/businesses/{shop.business.id}/customers/{c.id}/whatsapp-consent"

    r = client.put(url, headers=auth(users["admin"]), json={"opt_in": True})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["opt_in"] is True and data["opt_in_source"] == "STAFF"
    assert data["opt_in_by_name"] == "Admin Test" and data["opt_in_at"]

    r = client.put(url, headers=auth(users["owner"]), json={"opt_in": False})
    data = r.json()
    assert data["opt_in"] is False
    assert data["opt_out_by_name"] == "Owner Test" and data["opt_out_at"]
    assert data["opt_in_by_name"] == "Admin Test"  # history of the opt-in is kept

    db.expire_all()
    stored = db.get(Customer, c.id)
    assert stored.whatsapp_opt_out_by == users["owner"].id and stored.whatsapp_opt_in_by == users["admin"].id

    detail = client.get(f"{API}/businesses/{shop.business.id}/customers/{c.id}", headers=auth(users["owner"]))
    assert detail.json()["whatsapp_opt_in"] is False


def test_consent_change_is_owner_admin_only(wa_api, db, shop):
    client, users = wa_api
    c = customer(db, shop, opt_in=False)
    url = f"{API}/businesses/{shop.business.id}/customers/{c.id}/whatsapp-consent"
    for role in ("employee", "viewer"):
        assert client.put(url, headers=auth(users[role]), json={"opt_in": True}).status_code == 403
        assert client.get(url, headers=auth(users[role])).status_code == 200
    db.expire_all()
    assert db.get(Customer, c.id).whatsapp_opt_in is False


def test_consent_of_another_business_customer_is_not_found(wa_api, db, shop):
    from tests.test_reminders import Shop
    client, users = wa_api
    foreign = customer(db, Shop(db, name="Berber"), opt_in=False)
    url = f"{API}/businesses/{shop.business.id}/customers/{foreign.id}/whatsapp-consent"
    assert client.put(url, headers=auth(users["owner"]), json={"opt_in": True}).status_code == 404
    db.expire_all()
    assert db.get(Customer, foreign.id).whatsapp_opt_in is False
