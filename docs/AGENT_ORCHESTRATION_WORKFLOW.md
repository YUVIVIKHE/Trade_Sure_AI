# Agent Orchestration Workflow

## Dependency graph

```mermaid
flowchart TD
  D[01 Document Analysis] --> X[03 Discrepancy Analysis]
  M[02 Trade Matching] --> X
  X --> S[04 Settlement Validation]
  X --> R[05 Risk Assessment]
  S --> R
  D --> F[07 Resolution Recommendation]
  M --> F
  X --> F
  S --> F
  R --> F
  E[06 Evidence Retrieval] --> F
```

Document analysis, matching and evidence retrieval have bounded independent inputs. The local implementation runs tasks in a deterministic sequence. Discrepancy and downstream findings use the stored reconciliation result; the resolution agent runs last.

## Execution sequence

```mermaid
sequenceDiagram
  actor Operator
  participant API
  participant Orchestrator
  participant Tools as Read-only tools
  participant DB as PostgreSQL
  participant Activity as workflow_events
  Operator->>API: POST /ai/investigate (ai:use)
  API->>Orchestrator: case ID + optional Idempotency-Key
  Orchestrator->>DB: Lock case, capture and persist evidence snapshot
  Orchestrator->>Activity: Investigation started
  loop Seven bounded agents
    Orchestrator->>DB: Persist agent RUNNING
    Orchestrator->>Activity: Agent started
    Orchestrator->>Tools: Call named allowlisted tools
    Tools-->>Orchestrator: Case/result/doc/policy evidence
    Orchestrator->>Orchestrator: Validate typed result and evidence refs
    Orchestrator->>DB: Persist status, findings and tool summary
    Orchestrator->>Activity: Findings validated
  end
  Orchestrator->>DB: Persist recommendation and terminal status
  Orchestrator-->>API: Local result (advisory)
  API-->>Operator: Investigation + human review required
```

## Status and recovery behavior

Runs and executions use `QUEUED`, `RUNNING`, `COMPLETED`, `BLOCKED`, `FAILED`, `RETRY_PENDING`, `CANCELLED` or `NEEDS_HUMAN_REVIEW` as applicable. Local runs commit agent boundaries, so a failure retains earlier findings and the failed agent exception class. A user with `ai:use` can retry a failed run; the retry creates a new immutable run and is capped at two failed runs for the same evidence hash. It reruns the deterministic sequence, rather than resuming inside an agent. A concurrent cancellation is read between agents. Distributed retry/recovery is unverified because Celery/Redis are unavailable.

Missing snapshots and identity conflicts produce missing-evidence or warning fields and put the run into human review. No policy excerpt is explicitly reported. An unchanged snapshot is idempotent; a unique partial index and per-case row lock prevent duplicate active/completed runs for the same evidence. Earlier evidence hashes remain available.

## Human handoff

The result is written to the existing `ai_analyses` shape for current case history and email draft compatibility, with model label `local-rules/seven-agent-v1` and explicit `execution_mode=LOCAL_RULES`. The full run is available from exception detail and `GET /ai/investigations/{run_id}`. Approval remains in the existing approval UI and API; the agent does not create or decide an approval. Stale findings are flagged and must not be treated as a current recommendation.
