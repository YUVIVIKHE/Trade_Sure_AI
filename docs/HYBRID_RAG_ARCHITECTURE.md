# TradeSure Hybrid RAG Architecture

## Phase 14 implementation boundary

Knowledge ingestion, governance, provenance and keyword retrieval are implemented. The semantic provider is an offline-only `sentence-transformers` adapter. This workspace has neither the runtime package nor a cached model, and PostgreSQL does not have pgvector. Consequently, observed retrieval is **KEYWORD_FALLBACK**; Hybrid and Semantic modes are not reported as active.

When a compatible model is installed locally and `KNOWLEDGE_EMBEDDING_MODEL` points to it, the provider creates genuine normalized sentence embeddings. No application path downloads model files. Vectors are currently stored as JSON arrays in PostgreSQL with model ID and dimension checks. The repository’s PostgreSQL design can migrate this adapter to pgvector without changing the retrieval contract.

```mermaid
flowchart LR
  Upload[Authorized knowledge upload] --> Hash[SHA-256 and duplicate guard]
  Hash --> Extract[Local PDF / DOCX / TXT / CSV / XLSX extraction]
  Extract --> Chunk[Structure-aware chunks with source locations]
  Chunk --> Keyword[(PostgreSQL full-text index)]
  Chunk --> Embed{Offline local embedding available?}
  Embed -->|yes| Vector[(Versioned JSON vector adapter)]
  Embed -->|no| Fallback[Keyword fallback status]
  Keyword --> Review[Independent approval]
  Vector --> Review
  Fallback --> Review
  Review --> Active[Current, approved, effective sources]
  Active --> Search[Keyword candidates]
  Active --> Search2[Semantic candidates, only when real vectors exist]
  Search --> Fusion[RRF, deterministic tie order]
  Search2 --> Fusion
  Fusion --> Citation[Exact document / version / chunk validation]
  Citation --> Agent06[Evidence Retrieval Agent]
  Agent06 --> Agent07[Advisory Resolution Agent]
```

## Current hybrid retrieval algorithm

1. Apply lifecycle, approval, effective-date, category, issuer, source, and version filters.
2. Retrieve a bounded keyword candidate list from PostgreSQL full-text search. Exact phrases receive a ranking boost; common trade abbreviations receive a small local expansion.
3. If a local model is available, retrieve at most `KNOWLEDGE_SEMANTIC_CANDIDATE_LIMIT` current model/dimension-compatible vectors and compute cosine similarity. Semantic matches below `KNOWLEDGE_SEMANTIC_MIN_SIMILARITY` are discarded.
4. Deduplicate by chunk ID and apply reciprocal-rank fusion: `sum(1 / (60 + rank))`.
5. Use deterministic ordering on fused score, source title, version, position, and chunk ID. Limit each document to three selected chunks.
6. Return the actual mode: `HYBRID`, `SEMANTIC`, `KEYWORD`, or `KEYWORD_FALLBACK`. The latter is returned when the local semantic provider is unavailable.

RRF scores are rank signals, not probabilities that a policy is accurate. Source approval and citation validation remain separate from relevance ranking.

## Agent integration

Agent 06 calls the existing authorized `policy_search` read-only tool. Its query is built from the deterministic reconciliation status, explanation, and difference fields. It records the actual retrieval mode, validated policy references, conflicts, and insufficient-evidence state. Agent 07 uses only these validated references and the existing deterministic `Decimal` discrepancy. It abstains for missing or conflicting approved policy evidence. Recommendations remain advisory and cannot mutate trades, approve exceptions, send communications, or settle trades.

The investigation evidence hash now includes the currently effective approved knowledge IDs, versions, source hashes, effective dates, and snapshot date. A knowledge activation/archive or effective-date boundary change makes prior investigation data stale on reread.

## Database changes in Alembic 0007

- `knowledge_documents`: version family, version, document code, source metadata, SHA-256, original storage key, processing/review/approval states, approver, effective dates, index status, and error.
- `document_chunks`: source location, heading, position, chunk content hash, metadata, and PostgreSQL GIN full-text index.
- `knowledge_embeddings`: chunk/document/version/model/dimension/vector/timestamp. JSON vectors are a bounded portable fallback with unique `(chunk_id, model_id)` records.
- Partial unique source hash index prevents concurrent duplicate file records while allowing pre-migration empty hashes.

Existing knowledge rows migrate as version 1 `READY_FOR_REVIEW`; they are not silently trusted or deleted.

## Configuration

`KNOWLEDGE_CHUNK_CHARS`, `KNOWLEDGE_CHUNK_OVERLAP`, `KNOWLEDGE_SEARCH_LIMIT`, `KNOWLEDGE_SEMANTIC_CANDIDATE_LIMIT`, `KNOWLEDGE_SEMANTIC_MIN_SIMILARITY`, `KNOWLEDGE_EMBEDDING_PROVIDER`, and `KNOWLEDGE_EMBEDDING_MODEL` are read through the existing Pydantic settings layer. The configured model is opened in local-only mode. There is no provider API key, remote request, or automatic model download.
