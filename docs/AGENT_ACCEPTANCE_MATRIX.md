# Phase 13.1 Agent Acceptance Matrix

Date: 27 December 2026. This matrix distinguishes executed evidence from source-only review. “PASS” means the named behavior was exercised and its stated assertion passed. PARTIAL and BLOCKED items do not count as full acceptance.

| # | Requirement | Status | Evidence and limits |
|---:|---|---|---|
| 1 | Investigation creation | PASS | `test_seven_agent_execution_is_persisted_and_read_only`; browser run created/opened a persisted investigation for `TSP13-200B`. |
| 2 | Seven agent registrations | PASS | Focused test asserts the persisted execution keys equal all seven `AGENT_SPECS`; browser displays the result panel. |
| 3 | Meaningful tool execution | PASS | Test asserts tools were recorded for each tool-using agent and a persisted `AGENT_TOOL_CALLED` event exists. |
| 4 | Structured result validation | PASS | `AgentFinding` rejects extra fields in the new contract test; production path persists `model_dump(mode="json")`. |
| 5 | Authorized tool access | PASS | Admin investigation executes allowlisted tools in the full test; `ReadOnlyToolRegistry.call` checks `ai:use` before dispatch. |
| 6 | Unauthorized tool rejection | PASS | `test_agent_tool_registry_is_allowlisted` verifies unregistered tool rejection; auditor start is denied in role test. |
| 7 | Agent dependency ordering | PASS | Focused test verifies every declared dependency completed before its dependent agent started. |
| 8 | Duplicate investigation prevention | PASS | `test_local_investigation_is_idempotent` verifies same key returns the original run; unique index and row lock are source-reviewed. Concurrent race behavior is #22. |
| 9 | Financial accuracy | PASS | Decimal-backed test checks recorded INR 1000; browser reconciliation shows 200 × INR 1500 = INR 300000, 200 × INR 1505 = INR 301000, discrepancy INR 1000. |
| 10 | Missing document evidence | PASS | Unit test confirms unreviewed extraction requires human review; browser explicitly reviews both source rows before reconciliation. |
| 11 | Ambiguous trade identity | PASS | `test_identity_conflict_withholds_corrective_recommendation` verifies the recommendation is held when matching has identity warnings. |
| 12 | Missing policy evidence | PASS | Browser run reached the missing-policy state and screenshot `missing-policy-evidence-1440.png` records it. |
| 13 | Conflicting findings | PARTIAL | Identity conflict is tested and emits a human-review state; no separate test injects two contradictory validated agent findings. |
| 14 | Invalid evidence references | PARTIAL | Source path marks unknown trade/document references for human review; no direct invalid-reference injection test was executed. |
| 15 | Unsupported financial values | PARTIAL | Agent value is sourced from deterministic reconciliation and cannot authoritatively calculate; no dedicated fabricated-number injection test was run. |
| 16 | Prompt injection resistance | BLOCKED | Local rules mode has no model prompt surface and does not interpret source text as instructions. Runtime protection for a future model adapter cannot be validated in this implementation. |
| 17 | Agent failure handling | BLOCKED | Exception handling is source-reviewed; controlled runtime fault injection was not executed. |
| 18 | Bounded retries | PARTIAL | Two-failure cap and retry event are source-reviewed; retry exhaustion was not exercised. |
| 19 | Cancellation | PARTIAL | Route/service and state guards are source-reviewed; no long-running cancellation was executed. |
| 20 | Historical investigation preservation | PARTIAL | Browser refresh recovers the saved investigation; multiple distinct runs and prior-run preservation were not exercised. |
| 21 | Stale investigation detection | PARTIAL | Snapshot hash changes across revisions are unit-tested; no persisted run was made stale by modifying its evidence and rereading the API. |
| 22 | Concurrent investigation attempts | BLOCKED | Case lock and unique index are source-reviewed; no competing request test was run. |
| 23 | Case authorization | PASS | Existing protected exception/investigation API and role regression tests passed; investigation start without `ai:use` is explicitly denied. No new per-case ACL exists. |
| 24 | Role-switching authorization | PARTIAL | Authorized operational workspace selection was observed; a direct unauthorized role-switch attempt was not separately executed in this pass. |
| 25 | Unauthorized trade amendments | PASS | Agent test confirms trade revision remains unchanged after investigation; registry exposes only read-only tools. |
| 26 | Agent approval actions | PASS | Registry allowlist has no approval/write operation; recommendation remains advisory in source and browser. |
| 27 | Persistent Live Activity events | PASS | Agent tool event persistence is asserted in the backend test and observed in the browser timeline. |
| 28 | Local execution mode isolation | PASS | API result and agent executions use `LOCAL_RULES`; browser displays local rules label. No real LLM call was made. |
| 29 | Prevention of external AI calls | PASS | Executed path instantiates `LocalRuleProvider`; no external credentials or network AI calls were used. This is not provider integration verification. |
| 30 | Phase 11 and Phase 12 regression | PASS | Final serial backend run: 128 passed, 0 failed, 0 skipped; frontend: 9 passed; TypeScript and production build passed. |

## Browser evidence

Supplemental local browser command: `node scripts/phase13_1_browser.mjs` with the synthetic account password supplied through the process environment. The script refuses non-loopback hosts. It runs against frontend `http://127.0.0.1:5174`, API `http://127.0.0.1:8001`, and the separate `phase10_1_e2e` database. It uploaded fictional CSVs, reviewed extracted rows, reconciled, inspected the discrepancy and investigation, observed activity, refreshed, and checked 1024px and 390px layouts. It recorded no page exceptions or 5xx responses. See [screenshot index](screens/PHASE_13_SCREENSHOT_INDEX.md).

## Isolation and regression

Pytest’s destructive schema fixture now refuses databases unless the configured name exactly matches `TEST_DATABASE_NAME` and ends in `_test`. A process-wide file lock serializes runs sharing that disposable test DB. The E2E database is separately named and was used only for the synthetic browser scenario. The development database was not reset. Full test counts and any failure are recorded in [Phase 13 tests](PHASE_13_TEST_REPORT.md).
