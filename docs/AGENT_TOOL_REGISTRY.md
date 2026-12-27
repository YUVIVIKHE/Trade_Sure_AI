# Agent Tool Registry

## Phase 13 allowlist

`backend/app/services/agent_investigation.py:ReadOnlyToolRegistry` is an explicit allowlist. It accepts only the following calls and gets the case object only after the API's `ai:use` authorization and case lookup.

| Tool | Agent use | Data returned | Writes/network |
|---|---|---|---|
| `case_details` | Evidence Retrieval | Authorized case ID/status, result ID, trade reference, priority and stored score | None |
| `document_evidence` | Document Analysis | Bank/broker stored snapshots, source locations and trade IDs | None |
| `matching_result` | Trade Matching | Existing deterministic status, differences and identity snapshots | None |
| `financial_result` | Discrepancy, Settlement and Risk | Stored decimal exposure, currency, differences, flags, triggered rules and dates | None |
| `policy_search` | Evidence Retrieval | Existing keyword search excerpts with chunk ID/title/category/section | None |

Unknown names fail with `403 TOOL_NOT_ALLOWED`. There is no generic SQL, shell, arbitrary database, network, mutation, approval, settlement or email tool. Tool summaries are persisted on each agent execution and only names/counts are included in workflow events.

## Authorization and evidence

Routes require `ai:use` for start/retry/cancel and `exceptions:read` for inspection. The run captures a SHA-256 over canonical JSON containing the case/result IDs, batch rule version, active rule version, trade revisions, document SHA-256 values, match output, exact decimal exposure and relevant result values. A read recomputes that hash and sets `stale` if it differs.

Policy content and document values are treated as data. The local implementation does not pass untrusted content to a model. Returned source identifiers are checked against the captured trade/document snapshot where applicable. Policy source IDs come from the existing retrieval service.

## Audit trail

Persisted `workflow_events` summarize investigation start, agent start, validated agent completion, final completion/cancellation, execution mode, evidence hash and bounded counts. They do not contain prompts, hidden reasoning, raw document content or provider credentials. `AgentExecution.tool_summaries` records the allowlisted tool names used in that attempt.
