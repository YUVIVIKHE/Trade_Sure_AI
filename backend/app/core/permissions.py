ADMIN, OPERATIONS, APPROVER, AUDITOR = "ADMIN", "OPERATIONS", "APPROVER", "AUDITOR"

PERMISSIONS = (
    "documents:read", "documents:write", "trades:correct", "recon:run", "exceptions:read",
    "exceptions:write", "exceptions:assign", "tickets:write", "emails:write", "emails:send",
    "ai:use", "approvals:request", "approvals:decide", "reports:read", "reports:export",
    "audit:read", "users:manage", "brokers:manage", "rules:manage", "knowledge:manage",
    "knowledge:approve",
)

DEFAULT_ROLE_PERMISSIONS = {
    ADMIN: list(PERMISSIONS),
    OPERATIONS: ["documents:read", "documents:write", "trades:correct", "recon:run",
                 "exceptions:read", "exceptions:write", "exceptions:assign", "tickets:write",
                 "emails:write", "emails:send", "ai:use", "approvals:request", "reports:read",
                 "reports:export"],
    APPROVER: ["documents:read", "exceptions:read", "approvals:decide", "reports:read",
               "reports:export", "knowledge:approve"],
    AUDITOR: ["documents:read", "exceptions:read", "audit:read", "reports:read",
              "reports:export"],
}
# an auditor stays read-only whatever an administrator configures
READ_ONLY = {"documents:read", "exceptions:read", "audit:read", "reports:read", "reports:export"}

TRADE_OPERATIONS = "TRADE_OPERATIONS"
RECONCILIATION_SPECIALIST = "RECONCILIATION_SPECIALIST"
EXCEPTION_INVESTIGATOR = "EXCEPTION_INVESTIGATOR"
SUPERVISOR = "SUPERVISOR"
WORKSPACES = (TRADE_OPERATIONS, RECONCILIATION_SPECIALIST, EXCEPTION_INVESTIGATOR,
              SUPERVISOR, AUDITOR, ADMIN)
WORKSPACE_LABELS = {
    TRADE_OPERATIONS: "Trade Operations Analyst",
    RECONCILIATION_SPECIALIST: "Reconciliation Specialist",
    EXCEPTION_INVESTIGATOR: "Exception Investigator",
    SUPERVISOR: "Supervisor / Approver",
    AUDITOR: "Auditor",
    ADMIN: "Administrator",
}
WORKSPACE_BASE_ROLE = {
    TRADE_OPERATIONS: OPERATIONS,
    RECONCILIATION_SPECIALIST: OPERATIONS,
    EXCEPTION_INVESTIGATOR: OPERATIONS,
    SUPERVISOR: APPROVER,
    AUDITOR: AUDITOR,
    ADMIN: ADMIN,
}

WORKSPACE_PERMISSION_LIMITS = {
    RECONCILIATION_SPECIALIST: {
        "documents:read", "recon:run", "exceptions:read", "reports:read", "reports:export",
    },
    EXCEPTION_INVESTIGATOR: {
        "documents:read", "exceptions:read", "exceptions:write", "exceptions:assign",
        "tickets:write", "emails:write", "emails:send", "ai:use", "approvals:request",
        "reports:read",
    },
    SUPERVISOR: {"documents:read", "exceptions:read", "approvals:decide", "reports:read",
                 "reports:export", "knowledge:approve"},
}


def workspace_permissions(db, workspace: str) -> set[str]:
    """Map personas onto the existing fixed permission roles without role duplication."""
    from .errors import forbidden
    from ..models import Role

    if workspace not in WORKSPACE_BASE_ROLE:
        raise forbidden("Unknown workspace role")
    role = db.get(Role, WORKSPACE_BASE_ROLE[workspace])
    base = set(role.permissions) if role else set()
    if workspace in WORKSPACE_PERMISSION_LIMITS:
        base &= WORKSPACE_PERMISSION_LIMITS[workspace]
    if workspace == AUDITOR:
        base &= READ_ONLY
    return base
