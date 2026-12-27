# Role and permission matrix

Workspace labels are user-facing personas over the existing `ADMIN`, `OPERATIONS`, `APPROVER`, and `AUDITOR` permission records. This avoids duplicate mutable role-permission tables. Effective permissions are the current legacy role's permissions intersected with the persona limit below.

| Workspace | Backing role | Effective permissions | Limits and intended handoff |
|---|---|---|---|
| Trade Operations Analyst (`TRADE_OPERATIONS`) | `OPERATIONS` | Existing Operations set: document read/write, trade correction, reconciliation run, exception read/write/assign, tickets, email draft/send, AI use, approval request, report read/export | Does not administer users, role permissions, brokers, rules, or knowledge. May request a checker decision; permanent identity check bars self-approval. |
| Reconciliation Specialist (`RECONCILIATION_SPECIALIST`) | `OPERATIONS` intersected with explicit allowlist | document read, reconciliation run, exception read, report read/export | Cannot upload/correct trades, create approvals, or manage exceptions. Receives extracted evidence and resolves matching work through existing deterministic reconciliation. |
| Exception Investigator (`EXCEPTION_INVESTIGATOR`) | `OPERATIONS` intersected with explicit allowlist | document read, exception read/write/assign, tickets, email draft/send, AI use, approval request, report read | Cannot correct reconciled trades or decide approvals. Creates evidence-backed requests and hands them to a different supervisor identity. |
| Supervisor / Approver (`SUPERVISOR`) | `APPROVER` | document read, exception read, approval decide, report read/export | Read-only outside approval decisions; cannot upload or amend records. Maker-checker remains tied to user ID. |
| Auditor (`AUDITOR`) | `AUDITOR` intersected with `READ_ONLY` | document read, exception read, audit read, report read/export | No writes, approvals, document uploads, or workflow changes, even if the stored Auditor role permission list is altered. |
| Administrator (`ADMIN`) | `ADMIN` | Existing fixed administrator permissions | Separate grant, retained only for legacy administrator identities. The role-permission endpoint cannot change the `ADMIN` set; workspace grants reject `ADMIN`. |

Permission keys use the API's existing names (`documents:read`, `documents:write`, `trades:correct`, `recon:run`, `exceptions:read`, `exceptions:write`, `exceptions:assign`, `tickets:write`, `emails:write`, `emails:send`, `ai:use`, `approvals:request`, `approvals:decide`, `reports:read`, `reports:export`, `audit:read`, `users:manage`, `brokers:manage`, `rules:manage`, `knowledge:manage`). The backed `Role` table remains editable for the non-admin legacy roles. Persona allowlists still apply after those changes.

```mermaid
flowchart LR
  A[Unique user identity] --> G{Administrator-granted workspaces}
  G --> TO[Trade Operations Analyst]
  G --> RS[Reconciliation Specialist]
  G --> EI[Exception Investigator]
  G --> S[Supervisor / Approver]
  G --> AU[Auditor: read-only intersection]
  A -. separately controlled legacy grant .-> AD[Administrator]
  TO -->|reviewed evidence| RS
  RS -->|deterministic discrepancy| EI
  EI -->|corrective action request| S
  S -->|independent decision| EI
  EI -->|approved action| RV[Existing reverification]
  RV -->|stored evidence and outcome| AU
```

The assignee picker includes active users with an operational or Admin grant and excludes Auditor-only users. This supports handoff while preserving existing user identity and assignment history.
