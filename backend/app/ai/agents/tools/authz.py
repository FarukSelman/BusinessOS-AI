"""
Who may create which approval draft from the chat.

The role is the caller's membership role, read on the server from the request
(never from the LLM or the user's message). Each draft type needs the same
right the REST route that would make the change needs, taken from the backend
role matrix (app/shared/security/permission_matrix.py):

    CREATE_APPOINTMENT     APPOINTMENT_CREATE   OWNER, ADMIN, EMPLOYEE
    CANCEL_APPOINTMENT     APPOINTMENT_UPDATE   OWNER, ADMIN, EMPLOYEE
    CREATE_SCHEDULE_BLOCK  APPOINTMENT_UPDATE   OWNER, ADMIN, EMPLOYEE (calendar change)
    REPLY_TO_REVIEW        CRM_MANAGE           OWNER, ADMIN (REST: require_admin)
    CREATE_CAMPAIGN        CRM_MANAGE           OWNER, ADMIN
    CREATE_INVOICE         finance roles        OWNER, ADMIN (REST: require_finance)
    CREATE_EXPENSE         finance roles        OWNER, ADMIN (REST: require_finance)

VIEWER is read-only and may create no draft at all. An unknown action type or
a missing role is refused (fail closed).
"""
from app.shared.auth.permissions import Permission
from app.shared.enums.membership import MembershipRole
from app.shared.security.permission_matrix import ROLE_PERMISSIONS

FINANCE_ROLES = frozenset({MembershipRole.OWNER, MembershipRole.ADMIN})

DRAFT_PERMISSIONS: dict[str, Permission | None] = {
    "CREATE_APPOINTMENT": Permission.APPOINTMENT_CREATE,
    "CANCEL_APPOINTMENT": Permission.APPOINTMENT_UPDATE,
    "CREATE_SCHEDULE_BLOCK": Permission.APPOINTMENT_UPDATE,
    "REPLY_TO_REVIEW": Permission.CRM_MANAGE,
    "CREATE_CAMPAIGN": Permission.CRM_MANAGE,
    # None = finance roles (there is no finance permission in the matrix; REST uses require_finance)
    "CREATE_INVOICE": None,
    "CREATE_EXPENSE": None,
}

ACTION_LABELS = {
    "CREATE_APPOINTMENT": "randevu oluşturma",
    "CANCEL_APPOINTMENT": "randevu iptali",
    "CREATE_SCHEDULE_BLOCK": "takvim kapatma",
    "REPLY_TO_REVIEW": "yorum yanıtı",
    "CREATE_CAMPAIGN": "kampanya taslağı",
    "CREATE_INVOICE": "fatura taslağı",
    "CREATE_EXPENSE": "gider kaydı",
}

ROLE_LABELS = {
    MembershipRole.OWNER: "İşletme sahibi",
    MembershipRole.ADMIN: "Yönetici",
    MembershipRole.EMPLOYEE: "Çalışan",
    MembershipRole.VIEWER: "İzleyici",
}


def normalize_role(role) -> MembershipRole | None:
    """MembershipRole, its value ('VIEWER') or None -> MembershipRole | None."""
    if role is None:
        return None
    try:
        return MembershipRole(getattr(role, "value", role))
    except ValueError:
        return None


def may_create_draft(role, action_type: str) -> bool:
    role = normalize_role(role)
    if role is None or role == MembershipRole.VIEWER or action_type not in DRAFT_PERMISSIONS:
        return False
    permission = DRAFT_PERMISSIONS[action_type]
    if permission is None:
        return role in FINANCE_ROLES
    return permission in ROLE_PERMISSIONS.get(role, set())


def denial_message(role, action_type: str) -> str:
    """The text the tool returns to the assistant when the role may not create the draft."""
    role = normalize_role(role)
    who = ROLE_LABELS.get(role, "Bu kullanıcı")
    what = ACTION_LABELS.get(action_type, "bu işlem")
    if DRAFT_PERMISSIONS.get(action_type, False) is None:
        reason = f"Finansal kayıtlar ({what}) yalnızca işletme sahibi ve yöneticileri tarafından oluşturulabilir."
    elif role == MembershipRole.VIEWER:
        reason = "İzleyici rolü yalnızca okuma yapabilir; hiçbir değişiklik ya da taslak oluşturamaz."
    else:
        reason = f"{who} rolünün {what} yetkisi yok."
    return (
        f"YETKİ YOK: {reason} Taslak oluşturulmadı. "
        "Kullanıcıya bu işlemi yapamayacağını kibarca söyle ve işletme sahibi veya yöneticisine "
        "başvurmasını öner. Aynı işlemi başka bir araçla deneme."
    )
