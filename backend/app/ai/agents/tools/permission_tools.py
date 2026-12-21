"""
Clear refusal for write requests the caller's role may not make.

Write tools the role may not use are not offered to the model (least privilege),
so without a replacement the model tends to ask follow-up questions about a request
it can never carry out. Agents whose role lacks one or more of their write tools get
this tool instead: the model only signals "the user asked for one of these", and the
refusal text is fixed by code (role label from the server-side membership). The agent
loop returns that text as the final answer; nothing is written and no draft exists.
"""
from app.ai.agents.tools.authz import (
    ACTION_LABELS,
    DRAFT_PERMISSIONS,
    ROLE_LABELS,
    normalize_role,
)
from app.ai.agents.tools.base import BaseTool, ToolResult
from app.shared.enums.membership import MembershipRole

NO_PERMISSION_TOOL = "report_no_permission"


def refusal_text(role, action_type: str | None) -> str:
    """'Bu işlem için yetkiniz yok (rolünüz: …).' plus who may do it."""
    role = normalize_role(role)
    label = ROLE_LABELS.get(role, "bilinmiyor")
    what = ACTION_LABELS.get(action_type or "", "bu işlem")
    if role == MembershipRole.VIEWER:
        reason = "İzleyici rolü yalnızca görüntüleme yapabilir; değişiklik ya da taslak oluşturamaz."
    elif DRAFT_PERMISSIONS.get(action_type or "", False) is None:
        reason = f"{what.capitalize()} yalnızca işletme sahibi ve yöneticiler tarafından yapılabilir."
    else:
        reason = f"{what.capitalize()} rolünüzün yetkileri arasında değil."
    return (
        f"Bu işlem için yetkiniz yok (rolünüz: {label}). {reason} "
        "İşletme sahibinden veya bir yöneticiden yapmasını isteyebilirsiniz."
    )


class ReportNoPermissionTool(BaseTool):
    """Read-only signal: the user asked for a write the role may not make."""

    def __init__(self, role, denied_action_types: list[str]):
        self.role = role
        self.denied = list(dict.fromkeys(denied_action_types))

    @property
    def name(self) -> str:
        return NO_PERMISSION_TOOL

    @property
    def description(self) -> str:
        labels = ", ".join(ACTION_LABELS.get(a, a) for a in self.denied)
        return (
            "Kullanıcı, rolünün izin vermediği bir işlem isterse (" + labels + ") HEMEN bu aracı çağır: "
            "soru sorma, ayrıntı isteme, müsaitlik vb. kontrol etme. Ret metnini sistem yazar. "
            "Yalnızca okuma/görüntüleme istekleri için çağırma."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": self.denied,
                    "description": "İstenen işlemin türü.",
                },
            },
            "required": ["action"],
        }

    def execute(self, action: str | None = None, **_) -> ToolResult:
        if action not in self.denied:
            action = self.denied[0] if len(self.denied) == 1 else None
        return ToolResult(
            success=False,
            output=refusal_text(self.role, action),
            data={"access_denied": True, "final_answer": True, "action_type": None},
        )


def with_no_permission_tool(tools: list[BaseTool], role) -> list[BaseTool]:
    """Adds ReportNoPermissionTool when the role may not use some of these write tools."""
    denied = [t.action_type for t in tools if t.action_type is not None and not t.permitted()]
    if not denied:
        return tools
    return [*tools, ReportNoPermissionTool(role, denied)]
