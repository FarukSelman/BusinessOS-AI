"""
Which tables are audited and how each field appears in a diff.

Keyed by table name so this module imports no models (it is loaded while
app.db.base is still importing them).

Field classes
- phone / email : masked (mask_phone / mask_email)
- redact        : free text that may hold personal or special-category data
                  (KVKK art. 6: e.g. an allergy in a customer note) -> {"changed": true}
- exclude       : never stored (secrets, internal paths, large payloads)
- plain         : free text / JSON reviewed and judged to be business content
Any other column is stored as is (names, prices, dates, statuses, ids).

Every table in the metadata must be either in AUDITED or in NOT_AUDITED, and
every column that looks personal or is free text must be classified; both are
enforced by tests/test_audit_log.py, so a new model or column cannot slip in
unreviewed.
"""
import re
from dataclasses import dataclass, field

# Always dropped, whatever the policy says (safety net for secrets).
ALWAYS_EXCLUDED = frozenset({"id", "created_at", "updated_at"})
SECRET_NAME = re.compile(r"password|token|secret|api_key|apikey|(^|_)hash($|_)|embedding", re.IGNORECASE)


@dataclass(frozen=True)
class AuditPolicy:
    entity_type: str
    phone: frozenset[str] = frozenset()
    email: frozenset[str] = frozenset()
    redact: frozenset[str] = frozenset()
    exclude: frozenset[str] = frozenset()
    plain: frozenset[str] = frozenset()
    # An update that changes only these fields is not recorded (background status churn).
    quiet: frozenset[str] = frozenset()
    # Source forced on INSERT (agent drafts are always written by the assistant).
    insert_source: str | None = None
    # Who acted when no request user is known (e.g. requested_by of an agent draft).
    actor_field: str | None = None
    # field -> {new value -> action}, e.g. status EXECUTED -> "approve".
    status_actions: dict[str, dict[str, str]] = field(default_factory=dict)


def _p(entity_type: str, **kw) -> AuditPolicy:
    return AuditPolicy(entity_type, **{k: frozenset(v) if isinstance(v, (set, list, tuple)) else v for k, v in kw.items()})


AUDITED: dict[str, AuditPolicy] = {
    "businesses": _p("business", phone={"phone"}, email={"email"}, plain={"logo_url"}),
    "memberships": _p("membership"),
    "invitations": _p("invitation", email={"email"}, exclude={"token"}),
    "branches": _p("branch", phone={"phone"}, email={"email"}, plain={"address", "working_hours"}),
    "business_hours": _p("business_hours"),
    "schedule_blocks": _p("schedule_block", redact={"reason"}),
    "customers": _p("customer", phone={"phone"}, email={"email"}, redact={"notes"}),
    "customer_tags": _p("customer_tag", plain={"description"}),
    "customer_tag_assignments": _p("customer_tag_assignment"),
    "services": _p("service", plain={"description"}),
    "staff_profiles": _p("staff", phone={"phone"}, email={"email"}, redact={"bio"}, exclude={"avatar_url"}),
    "staff_services": _p("staff_service"),
    "staff_schedules": _p("staff_schedule"),
    "appointments": _p("appointment", phone={"customer_phone"}, email={"customer_email"}, redact={"notes"}),
    "invoices": _p("invoice", email={"customer_email"}, redact={"notes"}, plain={"items"}),
    "expenses": _p("expense", redact={"description"}, exclude={"receipt_url"}),
    "expense_categories": _p("expense_category"),
    "cash_registers": _p("cash_register", redact={"notes"}),
    "cash_transactions": _p("cash_transaction", redact={"description"}),
    "products": _p("product", redact={"description"}, exclude={"image_url"}),
    "product_sales": _p("product_sale", redact={"notes"}, plain={"items"}),
    "service_packages": _p("service_package", redact={"description"}, plain={"services"}),
    "customer_packages": _p("customer_package", redact={"notes"}),
    "package_sessions": _p("package_session", redact={"notes"}),
    "installments": _p("installment", redact={"notes"}),
    "loyalty_rules": _p("loyalty_rule"),
    "loyalty_transactions": _p("loyalty_transaction", redact={"description"}),
    "reminder_configs": _p("reminder_config", plain={"message_template"}),
    "surveys": _p("survey", plain={"description", "questions"}),
    "customer_reviews": _p("customer_review", redact={"comment"}, plain={"reply"}),
    "documents": _p("document", exclude={"storage_path", "file_name"}, quiet={"status", "file_size"}),
    "agent_actions": _p(
        "agent_action",
        exclude={"payload", "result"},
        redact={"rejection_reason"},
        insert_source="ai_agent",
        actor_field="requested_by",
        status_actions={"status": {"EXECUTED": "approve", "REJECTED": "reject"}},
    ),
}

# Not audited, with the reason (shown in the thesis' "kaydedilmeyenler" list).
NOT_AUDITED: dict[str, str] = {
    "audit_logs": "the log itself",
    "users": "account level, outside any business; sign-ins are recorded as login events",
    "conversation_sessions": "chat history: personal content and high volume",
    "conversation_messages": "chat history: personal content and high volume",
    "document_chunks": "derived from documents (text + embeddings)",
    "business_insights": "derived data generated by the nightly AI task",
    "notifications": "derived messages to members",
    "reminder_logs": "already a delivery log; written with Core SQL",
    "stock_movements": "automatic ledger; the product's stock change is recorded",
    "loyalty_wallets": "running balance; every point movement is recorded as a transaction",
    "survey_responses": "customers' own answers, not a change to business data",
}


def policy_for(table_name: str) -> AuditPolicy | None:
    return AUDITED.get(table_name)
