# TradeSure AI: Seven Agent Investigation Architecture

## Phase 13 implementation

The Phase 13 implementation adds a deterministic local investigation path behind the existing `POST /api/v1/ai/investigate` route. It uses seven bounded agents, versioned case evidence, typed `AgentFinding` contracts, a read-only tool registry and durable run/attempt records. It does not make external model calls. The previous OpenAI and Gemini structured-response adapter remains in `backend/app/services/ai.py` as an optional provider integration and is not invoked by the local path.

## Responsibility matrix

| Agent | Responsibility | Authoritative input | Output boundary |
|---|---|---|---|
| Document Analysis | Review bank and broker snapshots, source file/page/row and missing values | Immutable reconciliation snapshots | Cites stored fields; flags missing evidence |
| Trade Matching | Explain identity evidence and existing match result | Deterministic result and trade snapshots | Cannot revise match decision |
| Discrepancy Analysis | Explain differences and retrieve exact decimal exposure | Stored reconciliation differences and `Numeric(28,10)` exposure | No new LLM arithmetic |
| Settlement Validation | Review settlement fields and recorded validation flags | Existing snapshots and financial flags | Applies no new settlement rule |
| Risk Assessment | Explain stored severity, score, exposure and case status | Existing result and workflow state | Score is not a probability |
| Evidence Retrieval | Collect case, trades, source documents and keyword policy excerpts | Authorized case and existing `knowledge.search` | No fabricated citations or semantic RAG |
| Resolution Recommendation | Consolidate evidence and propose an advisory next action | Validated preceding results | No write, approval, settlement or email side effect |

## Architecture

```mermaid
flowchart LR
  UI[Exception detail workspace] --> API[Authorized FastAPI routes]
  API --> ORCH[Local investigation orchestrator]
  ORCH --> SNAP[Immutable evidence snapshot and SHA-256]
  ORCH --> REG[Read-only tool registry]
  REG --> CASE[Case and deterministic reconciliation result]
  REG --> DOC[Stored trade/document snapshots]
  REG --> KNOW[Existing keyword policy retrieval]
  ORCH --> A1[Document analysis]
  ORCH --> A2[Trade matching]
  A1 --> A3[Discrepancy analysis]
  A2 --> A3
  A3 --> A4[Settlement validation]
  A3 --> A5[Risk assessment]
  A4 --> A5
  A1 --> A7[Resolution recommendation]
  A2 --> A7
  A3 --> A7
  A4 --> A7
  A5 --> A7
  A6[Evidence retrieval] --> A7
  REG --> A1
  REG --> A2
  REG --> A3
  REG --> A4
  REG --> A5
  REG --> A6
  ORCH --> DB[(InvestigationRun and AgentExecution)]
  ORCH --> ACT[(workflow_events)]
  A7 --> HUMAN[Existing human approval workflow]
```

## State and persistence

`InvestigationRun` stores the exact case/result, rule version, trade revisions, document hashes, result values, execution mode, status, recommendation and evidence hash. `AgentExecution` stores one record per agent per run, including dependency names, attempt, status, bounded tool summaries, typed result and failure class. Earlier runs are retained. A partial unique index prevents a second active or completed run for the same case/evidence snapshot. Stale status is recomputed when a run is read.

Alembic revisions `0005` and `0006` add these tables and the uniqueness guard without dropping existing data. Phase 13 applied both revisions additively to `phase10_1_dev`.

## Local and model modes

`LOCAL_RULES` is the only enabled Phase 13 mode. It executes real read-only tools and deterministic agent code. `ai_available` continues to report whether a live provider has credentials; local investigations are available independently. `call_model` remains for existing OpenAI/Gemini compatibility but is not used by this orchestrator. See [provider handover](AI_PROVIDER_INTEGRATION_HANDOVER.md).

## Boundaries

The implementation is synchronous in the API process. Per-agent commits make current execution observable and allow a concurrent cancellation request to be seen between agents, but this does not provide worker recovery or distributed execution. Redis/Celery remain unverified in this environment. Existing keyword retrieval is not semantic RAG. Settlement validation consumes current results only. Final recommendations are advisory and never make case or trade mutations.
