ADMIN, OPERATIONS, APPROVER, AUDITOR = "ADMIN", "OPERATIONS", "APPROVER", "AUDITOR"

PERMISSIONS = (
    "documents:read", "documents:write", "trades:correct", "recon:run", "exceptions:read",
    "exceptions:write", "exceptions:assign", "tickets:write", "emails:write", "emails:send",
    "ai:use", "approvals:request", "approvals:decide", "reports:read", "reports:export",
    "audit:read", "users:manage", "brokers:manage", "rules:manage", "knowledge:manage",
)

DEFAULT_ROLE_PERMISSIONS = {
    ADMIN: list(PERMISSIONS),
    OPERATIONS: ["documents:read", "documents:write", "trades:correct", "recon:run",
                 "exceptions:read", "exceptions:write", "exceptions:assign", "tickets:write",
                 "emails:write", "emails:send", "ai:use", "approvals:request", "reports:read",
                 "reports:export"],
    APPROVER: ["documents:read", "exceptions:read", "approvals:decide", "reports:read",
               "reports:export"],
    AUDITOR: ["documents:read", "exceptions:read", "audit:read", "reports:read",
              "reports:export"],
}
# an auditor stays read-only whatever an administrator configures
READ_ONLY = {"documents:read", "exceptions:read", "audit:read", "reports:read", "reports:export"}
