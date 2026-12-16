"""
JWT handling after the python-jose -> PyJWT move.

Only HS256 tokens signed with SECRET_KEY are accepted: expired, re-signed,
unsigned ('alg: none'), other-algorithm and bad-'sub' tokens all answer 401.
Tokens built byte-by-byte the way python-jose built them still verify, so
sessions issued before the switch stay valid.

API tests run against PostgreSQL and are skipped when it is unreachable.
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import time
import uuid
from datetime import timedelta

import jwt
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.exceptions import UnauthorizedException
from app.db.base import Base
from app.modules.auth import google
from app.modules.business.models import Business
from app.modules.membership.models import Membership
from app.modules.user.models import User
from app.shared.enums.membership import MembershipRole
from app.shared.enums.user import UserStatus
from app.shared.security.business import STAFF_ONLY
from app.shared.security.jwt import (
    _create_token,
    create_access_token,
    signing_algorithm,
    verify_access_token,
)
from app.shared.security.password import hash_password
from tests.pg_support import API, auth, make_client, make_engine, release_client

PASSWORD = "StrongPassword123!"
ADMIN_ONLY_MESSAGE = "Bu işlem yalnızca işletme sahibi ve yöneticilere açıktır."


# ---------------------------------------------------------------- token builders

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def raw_token(payload: dict, alg: str = "HS256", key: str | None = None, digest=hashlib.sha256) -> str:
    """Builds a JWT by hand, so tests do not depend on what the library is willing to sign."""
    header = {"alg": alg, "typ": "JWT"}
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(payload).encode())}"
    if digest is None:  # unsigned token
        return f"{signing_input}."
    sig = hmac.new((key or settings.SECRET_KEY).encode(), signing_input.encode(), digest).digest()
    return f"{signing_input}.{_b64(sig)}"


def claims(sub="__uuid__", type_="access", ttl=600) -> dict:
    now = int(time.time())
    data = {"type": type_, "iat": now, "exp": now + ttl}
    if sub is not None:
        data["sub"] = str(uuid.uuid4()) if sub == "__uuid__" else sub
    return data


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------- unit

def test_python_jose_is_not_installed():
    assert importlib.util.find_spec("jose") is None


def test_configured_algorithm_is_hs256():
    assert signing_algorithm() == "HS256"
    assert jwt.get_unverified_header(create_access_token(str(uuid.uuid4())))["alg"] == "HS256"


@pytest.mark.parametrize("value", ["none", "None", "NONE", " none ", ""])
def test_none_algorithm_is_refused(monkeypatch, value):
    monkeypatch.setattr(settings, "ALGORITHM", value)
    with pytest.raises(RuntimeError):
        signing_algorithm()
    with pytest.raises(RuntimeError):
        create_access_token(str(uuid.uuid4()))


def test_sub_is_always_written_as_a_string():
    user_id = uuid.uuid4()
    token = _create_token({"sub": user_id, "type": "access"}, timedelta(minutes=5))
    assert verify_access_token(token)["sub"] == str(user_id)
    token = _create_token({"sub": 42, "type": "access"}, timedelta(minutes=5))
    assert verify_access_token(token)["sub"] == "42"


def test_token_built_like_python_jose_still_verifies():
    # python-jose wrote {"alg":"HS256","typ":"JWT"} and integer iat/exp, exactly like raw_token
    user_id = str(uuid.uuid4())
    payload = verify_access_token(raw_token(claims(sub=user_id)))
    assert payload["sub"] == user_id and payload["type"] == "access"


@pytest.mark.parametrize("token", [
    raw_token(claims(), alg="none", digest=None),
    raw_token(claims(), alg="None", digest=None),
    raw_token(claims(), alg="HS512", digest=hashlib.sha512),
    raw_token(claims(), alg="HS384", digest=hashlib.sha384),
    raw_token(claims(), key="some-other-secret"),
    raw_token(claims(ttl=-60)),
    raw_token({k: v for k, v in claims().items() if k != "exp"}),  # no expiry
    raw_token(claims(sub=123)),  # non-string sub
    "not-a-token",
])
def test_verify_access_token_rejects(token):
    with pytest.raises(UnauthorizedException):
        verify_access_token(token)


def test_google_state_rejects_unsigned_and_foreign_algorithms():
    nonce = "n" * 16
    state = {"type": google.STATE_TYPE, "nonce": nonce, "redirect": "/x", "exp": int(time.time()) + 60}
    assert google.check_state(raw_token(state), nonce) == "/x"
    for bad in (raw_token(state, alg="none", digest=None), raw_token(state, alg="HS512", digest=hashlib.sha512)):
        with pytest.raises(google.GoogleAuthError):
            google.check_state(bad, nonce)


# ---------------------------------------------------------------- API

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


@pytest.fixture
def w(db):
    sfx = uuid.uuid4().hex[:8]
    w = World()
    w.biz = Business(name="Jwt", slug=f"jwt-{sfx}", industry="beauty", email=f"b-{sfx}@example.com", phone="0")
    db.add(w.biz)
    db.flush()
    pw = hash_password(PASSWORD)
    for role in MembershipRole:
        u = User(first_name=role.value.title(), last_name="Test", email=f"jwt-{role.value.lower()}-{sfx}@example.com",
                 password_hash=pw, status=UserStatus.ACTIVE)
        db.add(u)
        db.flush()
        db.add(Membership(user_id=u.id, business_id=w.biz.id, role=role))
        setattr(w, role.value.lower(), u)
    db.commit()
    w.base = f"{API}/businesses/{w.biz.id}"
    return w


def login(client, user) -> dict:
    response = client.post(f"{API}/auth/login", data={"username": user.email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


@pytest.mark.parametrize("case", [
    "expired", "wrong_signature", "alg_none", "alg_hs512", "missing_sub", "non_uuid_sub", "int_sub", "empty_sub",
])
def test_bad_tokens_get_401(client, w, case):
    sub = str(w.owner.id)  # a real, active user: only the token itself is wrong
    token = {
        "expired": lambda: raw_token(claims(sub=sub, ttl=-60)),
        "wrong_signature": lambda: raw_token(claims(sub=sub), key=settings.SECRET_KEY + "x"),
        "alg_none": lambda: raw_token(claims(sub=sub), alg="none", digest=None),
        "alg_hs512": lambda: raw_token(claims(sub=sub), alg="HS512", digest=hashlib.sha512),
        "missing_sub": lambda: raw_token(claims(sub=None)),
        "non_uuid_sub": lambda: raw_token(claims(sub="not-a-uuid")),
        "int_sub": lambda: raw_token(claims(sub=12345)),
        "empty_sub": lambda: raw_token(claims(sub="")),
    }[case]()
    response = client.get(f"{API}/auth/me", headers=bearer(token))
    assert response.status_code == 401, (case, response.text)
    assert client.get(f"{w.base}/customers", headers=bearer(token)).status_code == 401


def test_same_user_with_a_good_token_gets_in(client, w):
    assert client.get(f"{API}/auth/me", headers=bearer(raw_token(claims(sub=str(w.owner.id))))).status_code == 200


def test_login_token_works_and_carries_a_string_sub(client, w):
    headers = login(client, w.owner)
    payload = jwt.decode(headers["Authorization"].split()[1], settings.SECRET_KEY, algorithms=["HS256"])
    assert payload["sub"] == str(w.owner.id)
    me = client.get(f"{API}/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == w.owner.email


def test_refresh_flow_with_pyjwt_tokens(client, w):
    tokens = client.post(f"{API}/auth/login", data={"username": w.owner.email, "password": PASSWORD}).json()
    refreshed = client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    assert client.get(f"{API}/auth/me", headers=bearer(refreshed.json()["access_token"])).status_code == 200


def test_roles_after_login(client, w):
    viewer, employee, owner = login(client, w.viewer), login(client, w.employee), login(client, w.owner)

    # everyone can read
    for headers in (viewer, employee, owner):
        assert client.get(f"{w.base}/customers", headers=headers).status_code == 200

    # viewer: read-only
    response = client.post(f"{w.base}/customers", headers=viewer, json={})
    assert response.status_code == 403
    assert response.json()["message"] == STAFF_ONLY

    # employee: no structural writes
    response = client.post(f"{w.base}/customer-tags", headers=employee, json={})
    assert response.status_code == 403
    assert response.json()["message"] == ADMIN_ONLY_MESSAGE

    # owner passes the role checks (the empty body then fails validation)
    assert client.post(f"{w.base}/customer-tags", headers=owner, json={}).status_code == 422


def test_pg_support_auth_helper_still_works(client, w):
    assert client.get(f"{API}/auth/me", headers=auth(w.admin)).status_code == 200
