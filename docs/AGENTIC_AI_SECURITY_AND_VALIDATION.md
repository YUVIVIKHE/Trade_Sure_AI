# Agentic AI Security and Validation

## Boundaries implemented

- Start, retry and cancel require existing `ai:use`; result inspection requires `exceptions:read`.
- The tool registry is a finite allowlist of read-only calls. Unknown tools return 403. No agent-facing write, approval, email-send, shell, raw SQL or unrestricted network capability exists.
- Local analysis does not invoke a model. Uploaded content and policy excerpts are not interpreted as executable instructions.
- Financial exposure is read from the deterministic reconciliation result and serialized from `Decimal`; the agent does no authoritative arithmetic.
- Structured findings use Pydantic with forbidden extra fields. Evidence source identifiers are checked against snapshot IDs, findings retain source IDs and run state is linked to an immutable evidence hash.
- Recommendations are advisory. Agents cannot mutate original documents/trades, approve cases, send email or initiate settlement.
- Events and tool records store concise operational summaries, not prompts or hidden reasoning.
- Retry attempts are bounded by two failed runs per evidence snapshot; prior runs remain persisted. Same-snapshot duplicate runs are blocked with case locking and a unique partial index.

## Review gaps and limits

The Phase 13 local implementation has no model prompt surface, so runtime prompt-injection resistance for a future model adapter is not established. Future provider work must preserve the data/instruction boundary and test malicious document text. The current keyword knowledge service has no semantic retrieval or new policy authorization layer; it is reused as-is and should be reviewed before connecting a model. Result access follows current global role permissions; no new per-case ACL was introduced. The synchronous local API is not Celery recovery or distributed execution. Provider credentials and live calls were not tested.

Existing Phase 12 dependency-audit and Pillow advisory limitations carry forward as recorded in [Phase 12 tests](PHASE_12_TEST_REPORT.md). This work did not run a fresh vulnerability scan or alter dependencies.

## Validation checklist

Tests exercise successful seven-agent persistence, mode labeling, tool allowlisting, role restrictions, idempotency, evidence references and Phase 11/12 regression. See [Phase 13 test report](PHASE_13_TEST_REPORT.md) for commands and outcomes.
