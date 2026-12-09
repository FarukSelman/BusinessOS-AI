"""
Services list for the Hizmetler page: total count header, status filter,
stable paging on tied names, and include_deleted (with is_deleted) for
naming the service of old appointments. Existing callers (no new parameters) must see what they saw
before: every non-deleted service, both statuses.

Integration tests use PostgreSQL and are skipped when it is unreachable.
"""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.modules.business.models import Business
from app.modules.membership.models import Membership
from app.modules.services.models import Service
from app.modules.user.models import User
from app.shared.enums.membership import MembershipRole
from app.shared.enums.service import ServiceStatus
from app.shared.enums.user import UserStatus
from tests.pg_support import API, auth, make_client, make_engine, release_client

TIED = 7  # same name, so only the id tie-breaker keeps paging stable
PAGE = 3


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


@pytest.fixture
def world(db):
    sfx = uuid.uuid4().hex[:8]
    users = {}
    for role in MembershipRole:
        u = User(first_name=role.value, last_name="X", email=f"{role.value.lower()}-{sfx}@test.local",
                 password_hash="x", status=UserStatus.ACTIVE)
        db.add(u)
        db.flush()
        users[role] = u
    biz = Business(name=f"Hizmet {sfx}", slug=f"hizmet-{sfx}", industry="beauty", email=f"b-{sfx}@example.com", phone="0")
    db.add(biz)
    db.flush()
    for role, u in users.items():
        db.add(Membership(user_id=u.id, business_id=biz.id, role=role))
    for _ in range(TIED):
        db.add(Service(business_id=biz.id, name="Saç kesimi", price=Decimal("100")))
    db.add(Service(business_id=biz.id, name="Pasif bakım", price=Decimal("50"), status=ServiceStatus.INACTIVE))
    gone = Service(business_id=biz.id, name="Silinen boya", price=Decimal("80"), is_deleted=True)
    db.add(gone)
    db.commit()
    return users, biz, gone


def url(biz):
    return f"{API}/businesses/{biz.id}/services"


def test_default_list_is_unchanged_and_counts_total(client, world):
    users, biz, _ = world
    res = client.get(url(biz), headers=auth(users[MembershipRole.OWNER]))
    assert res.status_code == 200
    names = [s["name"] for s in res.json()]
    assert len(names) == TIED + 1  # active + inactive, deleted left out
    assert "Pasif bakım" in names and "Silinen boya" not in names
    assert res.headers["X-Total-Count"] == str(TIED + 1)
    assert all(s["is_deleted"] is False for s in res.json())


def test_paging_tied_names_returns_every_row_once(client, world):
    users, biz, _ = world
    ids, page = [], 1
    while True:
        res = client.get(url(biz), params={"page": page, "size": PAGE}, headers=auth(users[MembershipRole.OWNER]))
        assert res.headers["X-Total-Count"] == str(TIED + 1)
        rows = res.json()
        ids += [r["id"] for r in rows]
        if len(rows) < PAGE:
            break
        page += 1
    assert len(ids) == len(set(ids)) == TIED + 1


@pytest.mark.parametrize("status, expected", [("ACTIVE", TIED), ("INACTIVE", 1)])
def test_status_filter(client, world, status, expected):
    users, biz, _ = world
    res = client.get(url(biz), params={"status": status}, headers=auth(users[MembershipRole.OWNER]))
    assert res.status_code == 200
    assert len(res.json()) == expected
    assert res.headers["X-Total-Count"] == str(expected)
    assert {s["status"] for s in res.json()} == {status}


def test_include_deleted_flags_deleted_services(client, world):
    users, biz, gone = world
    res = client.get(url(biz), params={"include_deleted": "true"}, headers=auth(users[MembershipRole.EMPLOYEE]))
    assert res.status_code == 200
    by_id = {s["id"]: s for s in res.json()}
    assert by_id[str(gone.id)]["is_deleted"] is True
    assert by_id[str(gone.id)]["name"] == "Silinen boya"
    assert sum(s["is_deleted"] for s in res.json()) == 1


@pytest.mark.parametrize("role", list(MembershipRole))
def test_every_member_can_list_with_prices(client, world, role):
    users, biz, _ = world
    res = client.get(url(biz), headers=auth(users[role]))
    assert res.status_code == 200
    # Sale price is public (booking page shows it); no finance masking here.
    assert all(s["price"] is not None for s in res.json())


@pytest.mark.parametrize("role, allowed", [
    (MembershipRole.OWNER, True), (MembershipRole.ADMIN, True),
    (MembershipRole.EMPLOYEE, False), (MembershipRole.VIEWER, False),
])
def test_writes_stay_owner_and_admin_only(client, world, role, allowed):
    users, biz, _ = world
    res = client.post(url(biz), json={"name": f"Yeni {role.value}", "price": 10}, headers=auth(users[role]))
    assert (res.status_code == 201) is allowed, res.text
    if not allowed:
        assert res.status_code == 403
