"""
WhatsApp reminders through the Meta WhatsApp Cloud API, or a simulation.

Outside a customer service window Meta only delivers approved template
messages, so a WhatsApp reminder is always the one template named in settings
(WHATSAPP_TEMPLATE_NAME / WHATSAPP_TEMPLATE_LANGUAGE) with five body
parameters in this order: customer name, business, date, time, service. The
business's own reminder text is used for e-mail; it cannot replace an approved
template.

Live vs simulation is decided by settings only: with WHATSAPP_ACCESS_TOKEN and
WHATSAPP_PHONE_NUMBER_ID set, messages are sent; without them nothing is sent
and the reminder log keeps a preview of what would have gone out.

The access token is never logged and never put into an error message.
"""
import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Body parameter order of the Meta template ({{1}} .. {{5}}).
PARAM_ORDER = ("customer_name", "business_name", "appointment_date", "start_time", "service_name")

# Body text to create in WhatsApp Manager (category UTILITY); also used for the simulation preview.
TEMPLATE_BODY = (
    "Merhaba {{1}}, {{2}} randevunuzu hatırlatırız: {{3}}, saat {{4}} – {{5}}.\n"
    "Randevunuza gelemeyecekseniz lütfen işletmeyle iletişime geçin.\n"
    "Bu hatırlatmaları WhatsApp'tan almak istemiyorsanız işletmeye bildirmeniz yeterli."
)


def whatsapp_live() -> bool:
    return bool(settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID)


def template_parameters(context: dict) -> list[str]:
    """The five body parameters; Meta rejects empty ones, so a missing value becomes '-'."""
    return [(str(context.get(key) or "").strip() or "-") for key in PARAM_ORDER]


def preview_text(params: list[str]) -> str:
    text = TEMPLATE_BODY
    for i, value in enumerate(params, start=1):
        text = text.replace("{{%d}}" % i, value)
    return text


class WhatsAppError(Exception):
    """A send failed; the message is safe to store and show (no token, no request body)."""


class CloudAPIClient:
    """Sends the approved reminder template with the Graph API."""

    def send_template(self, to: str, params: list[str]) -> str:
        url = (f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/"
               f"{settings.WHATSAPP_PHONE_NUMBER_ID}/messages")
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": {
                "name": settings.WHATSAPP_TEMPLATE_NAME,
                "language": {"code": settings.WHATSAPP_TEMPLATE_LANGUAGE},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}],
            },
        }
        try:
            res = httpx.post(url, json=body, timeout=settings.WHATSAPP_TIMEOUT_SECONDS,
                             headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"})
        except httpx.HTTPError as exc:
            raise WhatsAppError(f"WhatsApp servisine ulaşılamadı ({type(exc).__name__}).") from None
        if res.status_code >= 400:
            code = None
            try:
                code = res.json().get("error", {}).get("code")
            except Exception:
                pass
            detail = f"HTTP {res.status_code}" + (f", kod {code}" if code else "")
            raise WhatsAppError(f"WhatsApp gönderimi başarısız ({detail}).")
        try:
            return str(res.json()["messages"][0]["id"])
        except Exception:
            return ""


def get_whatsapp_client() -> CloudAPIClient | None:
    """The live client, or None in simulation mode."""
    return CloudAPIClient() if whatsapp_live() else None
