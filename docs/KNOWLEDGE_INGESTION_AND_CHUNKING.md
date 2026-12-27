# Knowledge Ingestion and Chunking

## Ingestion path

```mermaid
sequenceDiagram
  actor U as Authorized uploader
  participant API as Knowledge API
  participant S as Existing file storage
  participant P as Local parser
  participant DB as PostgreSQL
  participant E as Workflow events
  U->>API: File and source metadata
  API->>API: Extension, byte limit, hash and duplicate checks
  API->>S: Preserve original bytes under generated key
  API->>E: Upload and extraction-start events
  API->>P: Parse locally and retain page / row / paragraph locations
  P->>DB: Store ordered chunks, hashes and metadata
  API->>E: Extraction, chunking and index status events
  API-->>U: READY_FOR_REVIEW, not active retrieval
```

Supported files are UTF-8 TXT/MD, text-layer PDF, DOCX, CSV, and XLSX. File uploads are capped at 5 MB by the knowledge service. PDF extraction is limited to 200 pages. DOCX tables and XLSX/CSV rows retain table or sheet/row provenance. Scanned PDFs without an extractable text layer fail safely; OCR was not added to the knowledge-specific parser in this phase.

The original bytes are stored using the existing local/S3-compatible storage interface at an application-generated key. SHA-256 is retained in the database. Identical file bytes are rejected and a partial unique index closes the concurrent duplicate race. Failed extraction stays unapproved, reports a safe error type, and does not create retrievable chunks.

## Chunking

`chunk_text` accepts source blocks containing text, source location, and heading. Heading, page, paragraph, sheet/row, and table/row boundaries are preserved. Default target is 1,000 characters with 120 characters of overlap; values are configurable. Each saved chunk includes:

- unique chunk ID and parent knowledge document ID;
- parent document version;
- zero-based position and one-based section for display;
- source page/paragraph/table/sheet/row location and heading;
- exact text and SHA-256 content hash;
- document-code and filename metadata.

Chunk IDs are stable only for a given index build. Citations also retain document ID and document version. Reprocessing deletes and recreates chunks only for the selected unapproved source; it does not touch another document or investigation. Reindexing operates on the selected source’s vector rows and leaves text/chunks unchanged.

## Embedding provider and resources

The optional provider implements a small `EmbeddingProvider.embed(texts)` interface and uses `sentence-transformers` locally in CPU mode with `local_files_only=True`. No provider, package, model, license file, or checkpoint is bundled. A compatible local installation requires the `sentence-transformers` runtime and the selected checkpoint already present on disk. The configured identifier is `sentence-transformers/all-MiniLM-L6-v2`; its model card lists 384 output dimensions, 22.7M parameters, Apache-2.0 licensing, and sentence/short-paragraph encoding with input truncation after 256 wordpieces ([official model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)). At float32, 22.7M weights imply roughly 91 MB before tokenizer/runtime overhead; CPU RAM is therefore several hundred MB as a planning estimate, not a measurement on this machine. The checkpoint was absent and not downloaded during verification.

Embedding dimension is read from actual output; inconsistent/non-finite vectors fail indexing. A document with no real embeddings is labeled `KEYWORD_FALLBACK`. Test fixtures may inject deterministic vectors into unit tests, but are not stored as product embeddings or reported as semantic retrieval.

## Errors and recovery

Upload events cover upload, extraction, chunking, embedding started/generated/unavailable, indexing, and safe processing failure. There are no fabricated percentage events or artificial delays. Reprocess and reindex operations are targeted by knowledge-document ID and require `knowledge:manage`.
