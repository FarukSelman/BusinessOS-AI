"""
Data minimisation for the audit log (KVKK).

- Phone and e-mail values are masked before they reach a diff.
- IP addresses are shortened (IPv4 /24, IPv6 /48) and the user agent is reduced
  to "browser major / OS", so the log identifies a device class, not a person.
- A failed sign-in stores an HMAC of the e-mail, never the e-mail itself:
  repeated attempts on the same account can be grouped, but the address cannot
  be read back or found with a dictionary without the server key.
"""
import hashlib
import hmac
import ipaddress
import re

from app.core.config import settings


def mask_phone(value) -> str | None:
    """'+90 532 123 45 12' -> '+90 *** *** ** 12'. Keeps separators, the country code and the last two digits."""
    if value is None:
        return None
    text = str(value)
    digits = [i for i, ch in enumerate(text) if ch.isdigit()]
    if len(digits) <= 4:
        return "*" * len(text)
    keep = set(digits[-2:])
    keep.update(digits[:2] if text.lstrip().startswith("+") else digits[:1])
    return "".join(ch if (not ch.isdigit() or i in keep) else "*" for i, ch in enumerate(text))


def mask_email(value) -> str | None:
    """'ayse.yilmaz@gmail.com' -> 'a***@g***.com'."""
    if value is None:
        return None
    text = str(value).strip()
    local, sep, domain = text.partition("@")
    if not sep:
        return (text[:1] + "***") if text else ""
    name, dot, tld = domain.rpartition(".")
    if not dot:
        name, tld = domain, ""
    masked_domain = (name[:1] + "***") + (f".{tld}" if tld else "")
    return f"{local[:1]}***@{masked_domain}"


def ip_prefix(host: str | None) -> str | None:
    """Network part only: IPv4 /24 ('203.0.113.0'), IPv6 /48 ('2001:db8:85a3::'). Non-IP hosts give None."""
    if not host:
        return None
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    prefix = 24 if addr.version == 4 else 48
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False).network_address)


_BROWSERS = (
    ("Edge", re.compile(r"Edg(?:e|A|iOS)?/(\d+)")),
    ("Opera", re.compile(r"OPR/(\d+)")),
    ("Samsung Internet", re.compile(r"SamsungBrowser/(\d+)")),
    ("Firefox", re.compile(r"(?:Firefox|FxiOS)/(\d+)")),
    ("Chrome", re.compile(r"(?:Chrome|CriOS)/(\d+)")),
    ("Safari", re.compile(r"Version/(\d+)[\d.]* (?:Mobile/\S+ )?Safari/")),
)
_SYSTEMS = (
    ("Android", re.compile(r"Android")),
    ("iOS", re.compile(r"iPhone|iPad|iPod")),
    ("Windows", re.compile(r"Windows")),
    ("macOS", re.compile(r"Mac OS X|Macintosh")),
    ("Linux", re.compile(r"Linux|X11")),
)


def client_summary(user_agent: str | None) -> str | None:
    """'Chrome 131 / Windows'. The full user-agent string is never stored."""
    if not user_agent:
        return None
    browser = next((f"{name} {m.group(1)}" for name, rx in _BROWSERS if (m := rx.search(user_agent))), "Diğer")
    system = next((name for name, rx in _SYSTEMS if rx.search(user_agent)), "Diğer")
    return f"{browser} / {system}"[:60]


def subject_hash(email: str | None) -> str | None:
    """
    HMAC-SHA256 with AUDIT_HMAC_KEY (derived from SECRET_KEY when unset) of a
    normalised identifier: the e-mail of a failed sign-in, or "user:<id>" of a
    non-member refused by a business.
    """
    if not email:
        return None
    key = settings.AUDIT_HMAC_KEY or hmac.new(settings.SECRET_KEY.encode(), b"audit-subject", hashlib.sha256).hexdigest()
    return hmac.new(key.encode(), email.strip().lower().encode(), hashlib.sha256).hexdigest()
