"""Governed, provenance-preserving local knowledge ingestion and retrieval."""
from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.errors import AppError, conflict, forbidden, invalid, not_found
from ..models import Chunk, KnowledgeDocument, KnowledgeEmbedding, User, uid
from . import activity, audit
from .storage import storage

CATEGORIES = ("REGULATORY_REFERENCE", "SETTLEMENT_GUIDANCE", "INTERNAL_OPERATIONAL_POLICY",
              "RECONCILIATION_RULES", "STANDARD_OPERATING_PROCEDURE", "EXCEPTION_RESOLUTION",
              "APPROVED_HISTORICAL_CASE", "SOP", "BROKER_RULES", "RECONCILIATION_POLICY",
              "EXCEPTION_HANDLING", "SETTLEMENT", "GUIDELINE")
ALLOWED_EXTENSIONS = {"txt", "md", "pdf", "docx", "csv", "xlsx"}
ACTIVE_STATUSES = ("APPROVED",)


@dataclass(frozen=True)
class TextBlock:
    text: str
    location: str
    heading: str = ""


class EmbeddingProvider(Protocol):
    model_id: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalSentenceTransformerProvider:
    """Genuine local sentence embeddings; explicitly offline and opt-in by local model presence."""
    def __init__(self, model_id: str):
        from sentence_transformers import SentenceTransformer

        # Never download model files from this application process.
        self.model = SentenceTransformer(model_id, device="cpu", local_files_only=True)
        self.model_id = model_id

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True, convert_to_numpy=True).tolist()


class RemoteEmbeddingProvider:
    """Opt-in OpenAI/Gemini compatible embedding provider; never called in local mode."""
    def __init__(self, provider_name: str, api_key: str, model_id: str):
        from openai import OpenAI

        base_url = "https://generativelanguage.googleapis.com/v1beta/openai/" if provider_name == "gemini" else None
        self.client = OpenAI(api_key=api_key, timeout=30.0, max_retries=1, base_url=base_url)
        self.model_id = model_id

    def embed(self, texts: list[str]) -> list[list[float]]:
        response = self.client.embeddings.create(model=self.model_id, input=texts)
        return [item.embedding for item in response.data]


@lru_cache(maxsize=2)
def _load_embedding_provider(model_id: str) -> EmbeddingProvider | None:
    settings = get_settings()
    if settings.knowledge_embedding_provider in ("openai", "gemini"):
        key = (settings.knowledge_embedding_api_key
               or (settings.gemini_api_key if settings.knowledge_embedding_provider == "gemini"
                   else settings.openai_api_key))
        target_model = settings.knowledge_embedding_api_model or model_id
        if not key or not target_model:
            return None
        try:
            return RemoteEmbeddingProvider(settings.knowledge_embedding_provider, key, target_model)
        except Exception:
            return None
    try:
        return LocalSentenceTransformerProvider(model_id)
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def embedding_status() -> dict:
    settings = get_settings()
    provider = _load_embedding_provider(settings.knowledge_embedding_model)
    if provider is None:
        return {"available": False, "provider": settings.knowledge_embedding_provider,
                "model_id": settings.knowledge_embedding_model,
                "reason": "Local model or sentence-transformers runtime is unavailable; no network download was attempted."}
    try:
        vector = provider.embed(["local embedding health check"])[0]
        return {"available": True, "provider": settings.knowledge_embedding_provider,
                "model_id": provider.model_id, "dimension": len(vector)}
    except Exception:
        return {"available": False, "provider": settings.knowledge_embedding_provider,
                "model_id": settings.knowledge_embedding_model, "reason": "Local embedding execution failed."}


def _blocks(filename: str, data: bytes) -> list[TextBlock]:
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise invalid("Knowledge documents must be TXT, MD, PDF, DOCX, CSV or XLSX")
    blocks: list[TextBlock] = []
    if extension in {"txt", "md"}:
        try:
            text = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise invalid("Knowledge text files must use UTF-8") from exc
        blocks = [TextBlock(p.strip(), f"paragraph {i + 1}")
                  for i, p in enumerate(re.split(r"\n\s*\n", text)) if p.strip()]
    elif extension == "docx":
        from ..extraction.readers import check_content
        check_content(extension, data)
        import docx

        document = docx.Document(io.BytesIO(data))
        current_heading = ""
        for i, paragraph in enumerate(document.paragraphs):
            content = paragraph.text.strip()
            if not content:
                continue
            if paragraph.style and paragraph.style.name.lower().startswith("heading"):
                current_heading = content
            blocks.append(TextBlock(content, f"paragraph {i + 1}", current_heading))
        for table_no, table in enumerate(document.tables, start=1):
            for row_no, row in enumerate(table.rows, start=1):
                content = " | ".join(cell.text.strip() for cell in row.cells)
                if content.strip(" |"):
                    blocks.append(TextBlock(content, f"table {table_no}, row {row_no}", current_heading))
    elif extension == "pdf":
        from ..extraction.readers import check_content
        check_content(extension, data)
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > 200:
                raise invalid("Knowledge PDFs are limited to 200 pages")
            for page_no, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                for i, paragraph in enumerate(re.split(r"\n\s*\n", text)):
                    if paragraph.strip():
                        blocks.append(TextBlock(paragraph.strip(), f"page {page_no}, paragraph {i + 1}"))
                for table_no, table in enumerate(page.extract_tables() or [], start=1):
                    for row_no, row in enumerate(table, start=1):
                        content = " | ".join(str(cell or "").strip() for cell in row)
                        if content.strip(" |"):
                            blocks.append(TextBlock(content, f"page {page_no}, table {table_no}, row {row_no}"))
    elif extension == "csv":
        from ..extraction.readers import check_content
        check_content(extension, data)
        try:
            text = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise invalid("Knowledge CSV files must use UTF-8") from exc
        for row_no, row in enumerate(csv.reader(io.StringIO(text)), start=1):
            line = " | ".join(cell.strip() for cell in row)
            if line.strip(" |"):
                blocks.append(TextBlock(line, f"row {row_no}"))
    elif extension == "xlsx":
        from ..extraction.readers import check_content
        check_content(extension, data)
        import openpyxl

        try:
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            for sheet in book.worksheets:
                for row_no, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                    line = " | ".join(str(value).strip() for value in row if value is not None)
                    if line.strip(" |"):
                        blocks.append(TextBlock(line, f"sheet {sheet.title}, row {row_no}"))
        except Exception as exc:
            raise invalid("The XLSX knowledge file could not be read") from exc
    return blocks


def chunk_text(blocks: list[TextBlock], size: int | None = None,
               overlap: int | None = None) -> list[dict]:
    settings = get_settings()
    size = size or settings.knowledge_chunk_chars
    overlap = settings.knowledge_chunk_overlap if overlap is None else overlap
    if size < 200 or size > 4000 or overlap < 0 or overlap >= size // 2:
        raise ValueError("Chunk size must be 200–4000 and overlap less than half the chunk size")
    chunks: list[dict] = []
    current, current_location, current_heading = "", "", ""
    for block in blocks:
        text = block.text.strip()
        if not text:
            continue
        if current and (block.location != current_location or block.heading != current_heading):
            chunks.append({"text": current, "source_location": current_location,
                           "heading": current_heading})
            current, current_location, current_heading = "", "", ""
        if len(text) > size:
            if current:
                chunks.append({"text": current, "source_location": current_location,
                               "heading": current_heading})
                current = ""
            start = 0
            while start < len(text):
                end = min(len(text), start + size)
                piece = text[start:end].strip()
                if piece:
                    chunks.append({"text": piece, "source_location": block.location,
                                   "heading": block.heading})
                if end == len(text):
                    break
                start = end - overlap
            continue
        merged = f"{current}\n\n{text}".strip() if current else text
        if current and len(merged) > size:
            chunks.append({"text": current, "source_location": current_location,
                           "heading": current_heading})
            tail = current[-overlap:] if overlap else ""
            current = f"{tail}\n\n{text}".strip() if tail else text
            current_location, current_heading = block.location, block.heading
        else:
            current = merged
        if not current_location:
            current_location = block.location
        if block.heading:
            current_heading = block.heading
    if current:
        chunks.append({"text": current, "source_location": current_location,
                       "heading": current_heading})
    return chunks


def _event(db: Session, actor: User | None, event_type: str, status: str, message: str,
           *, document_id: str | None = None, case_id: str | None = None, details=None) -> None:
    activity.emit(db, actor_id=actor.id if actor else None, case_id=case_id,
                  stage="KNOWLEDGE", event_type=event_type, status=status, message=message,
                  dedup_key=f"knowledge:{uid()}:{event_type}", related_type="knowledge_document" if document_id else None,
                  related_id=document_id, details=details or {})


def _store_embeddings(db: Session, actor: User | None, document: KnowledgeDocument,
                      chunks: list[Chunk], texts: list[str]) -> None:
    settings = get_settings()
    provider = _load_embedding_provider(settings.knowledge_embedding_model)
    if provider is None:
        document.indexing_mode = "KEYWORD_FALLBACK"
        _event(db, actor, "KNOWLEDGE_EMBEDDINGS_UNAVAILABLE", "SKIPPED",
               "Keyword indexing retained; local semantic model is unavailable", document_id=document.id,
               details={"model_id": settings.knowledge_embedding_model})
        return
    _event(db, actor, "KNOWLEDGE_EMBEDDING_GENERATION_STARTED", "RUNNING",
           "Local sentence embeddings started", document_id=document.id,
           details={"model_id": provider.model_id})
    vectors = provider.embed(texts)
    dimension = len(vectors[0]) if vectors else 0
    if (not dimension or len(vectors) != len(chunks)
            or any(len(vector) != dimension or not all(math.isfinite(x) for x in vector)
                   for vector in vectors)):
        raise ValueError("Local embedding model returned invalid or inconsistent dimensions")
    db.add_all(KnowledgeEmbedding(chunk_id=chunk.id, knowledge_document_id=document.id,
        document_version=document.version, model_id=provider.model_id, dimension=dimension, vector=vector)
        for chunk, vector in zip(chunks, vectors, strict=True))
    document.indexing_mode = "HYBRID_READY"
    _event(db, actor, "KNOWLEDGE_EMBEDDINGS_GENERATED", "DONE",
           "Local sentence embeddings generated", document_id=document.id,
           details={"model_id": provider.model_id, "dimension": dimension, "count": len(vectors)})


def _clean_filename(filename: str) -> str:
    from .documents import safe_filename
    name = safe_filename(filename)
    if "." not in name or name.rsplit(".", 1)[-1].lower() not in ALLOWED_EXTENSIONS:
        raise invalid("Unsupported knowledge document format")
    return name


def add(db: Session, user: User, title: str, category: str, filename: str, data: bytes,
        *, description: str = "", issuer: str = "Fictional demonstration source",
        source_reference: str = "", effective_from: date | None = None,
        effective_to: date | None = None, family_id: str | None = None,
        document_code: str = "", conflict_group: str = "",
        submit_for_review: bool = True) -> KnowledgeDocument:
    settings = get_settings()
    name = _clean_filename(filename)
    if category not in CATEGORIES:
        raise invalid(f"category must be one of {CATEGORIES}")
    if not data or len(data) > min(5 * 1024 * 1024, settings.max_upload_mb * 1024 * 1024):
        raise invalid("Knowledge file must be non-empty and no larger than 5 MB")
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.sha256 == digest,
                                                          KnowledgeDocument.sha256 != ""))
    if duplicate:
        raise conflict("This knowledge file already exists", "DUPLICATE_KNOWLEDGE",
                       {"document_id": duplicate.id, "version": duplicate.version})
    parent = db.get(KnowledgeDocument, family_id) if family_id else None
    if family_id and not parent:
        raise not_found("Knowledge document version family")
    family = parent.family_id if parent else uid()
    version = (db.scalar(select(func.max(KnowledgeDocument.version)).where(
        KnowledgeDocument.family_id == family)) or 0) + 1
    doc_id = uid()
    storage_key = f"knowledge/{doc_id}.{name.rsplit('.', 1)[-1].lower()}"
    document = KnowledgeDocument(id=doc_id, family_id=family, document_code=document_code.strip()[:80],
        conflict_group=conflict_group.strip()[:80],
        version=version, title=title.strip()[:200] or name, category=category, filename=name,
        description=description.strip()[:4000], issuer=issuer.strip()[:200] or "Fictional demonstration source",
        source_reference=source_reference.strip()[:500], effective_from=effective_from,
        effective_to=effective_to, sha256=digest, storage_key=storage_key, status="PROCESSING",
        review_status="PENDING", approval_status="PENDING", uploaded_by=user.id)
    if effective_from and effective_to and effective_to < effective_from:
        raise invalid("Effective end date cannot be before effective start date")
    storage().put(storage_key, data)
    db.add(document)
    _event(db, user, "KNOWLEDGE_DOCUMENT_UPLOADED", "DONE", "Knowledge source uploaded",
           document_id=doc_id, details={"filename": name, "sha256": digest, "version": version})
    _event(db, user, "KNOWLEDGE_TEXT_EXTRACTION_STARTED", "RUNNING", "Local text extraction started",
           document_id=doc_id)
    try:
        parts = chunk_text(_blocks(name, data))
        if not parts:
            raise invalid("No text was extracted from the knowledge document")
        chunks = [Chunk(knowledge_document_id=doc_id, ordinal=i, position=i,
            source_location=item["source_location"], heading=item["heading"],
            content_hash=hashlib.sha256(item["text"].encode()).hexdigest(),
            chunk_metadata={"document_code": document_code, "filename": name}, text=item["text"])
            for i, item in enumerate(parts)]
        db.add_all(chunks)
        db.flush()
        document.status = "READY_FOR_REVIEW" if submit_for_review else "DRAFT"
        if not submit_for_review:
            document.review_status = "DRAFT"
        document.indexed_at = datetime.now(timezone.utc)
        document.processing_error = None
        _store_embeddings(db, user, document, chunks, [item["text"] for item in parts])
        _event(db, user, "KNOWLEDGE_TEXT_EXTRACTION_COMPLETED", "DONE",
               "Knowledge text extracted with source locations", document_id=doc_id,
               details={"chunk_count": len(chunks)})
        _event(db, user, "KNOWLEDGE_CHUNKING_COMPLETED", "DONE", "Provenance-preserving chunks created",
               document_id=doc_id, details={"chunk_count": len(chunks)})
        _event(db, user, "KNOWLEDGE_INDEXED", "DONE",
               "Knowledge is ready for human review" if submit_for_review else "Draft indexed but excluded from retrieval",
               document_id=doc_id, details={"indexing_mode": document.indexing_mode})
        audit.record(db, user, "knowledge.upload", "knowledge", doc_id,
                     title=document.title, sha256=digest, version=version)
        db.commit()
        return document
    except IntegrityError as exc:
        db.rollback()
        storage().delete(storage_key)
        raise conflict("This knowledge file already exists", "DUPLICATE_KNOWLEDGE") from exc
    except Exception as exc:
        db.rollback()
        document.status = "FAILED"
        document.processing_error = type(exc).__name__
        document.review_status = "FAILED"
        document.approval_status = "NOT_APPROVED"
        db.add(document)
        _event(db, user, "KNOWLEDGE_PROCESSING_FAILED", "FAILED",
               "Knowledge processing failed; source remains unapproved", document_id=doc_id,
               details={"error_type": type(exc).__name__})
        db.commit()
        raise invalid("Knowledge document processing failed; it was not approved or indexed") from exc


def _approved_query(today: date, historical: bool = False):
    query = select(Chunk, KnowledgeDocument).join(
        KnowledgeDocument, KnowledgeDocument.id == Chunk.knowledge_document_id)
    if historical:
        query = query.where(KnowledgeDocument.status.in_(("APPROVED", "SUPERSEDED", "ARCHIVED")))
    else:
        query = query.where(KnowledgeDocument.status == "APPROVED")
    return query.where(KnowledgeDocument.approval_status == "APPROVED").where(
        (KnowledgeDocument.effective_from.is_(None)) | (KnowledgeDocument.effective_from <= today)).where(
        (KnowledgeDocument.effective_to.is_(None)) | (KnowledgeDocument.effective_to >= today))


def _keyword_candidates(db: Session, query: str, limit: int, *, category=None, issuer=None,
                        source=None, version=None, historical=False) -> list[tuple[Chunk, KnowledgeDocument, float]]:
    expanded = query.strip()
    aliases = {"px": "price execution", "qty": "quantity shares",
               "ssi": "standing settlement instruction", "sop": "standard operating procedure",
               "isin": "security identifier"}
    expanded += " " + " ".join(value for key, value in aliases.items()
                               if re.search(rf"\b{key}\b", query, re.I))
    vector = func.to_tsvector("english", Chunk.text)
    terms = sorted(set(re.findall(r"[a-z0-9]{2,}", expanded.lower())))[:80]
    plain = func.to_tsquery("english", " | ".join(terms)) if terms else func.plainto_tsquery("english", expanded)
    phrase = func.phraseto_tsquery("english", query.strip()) if query.strip() else plain
    rank = func.ts_rank(vector, plain) + func.ts_rank(vector, phrase)
    statement = _approved_query(date.today(), historical).where(
        vector.op("@@")(plain) | KnowledgeDocument.title.ilike(f"%{query.strip()}%"))
    if category:
        statement = statement.where(KnowledgeDocument.category == category)
    if issuer:
        statement = statement.where(KnowledgeDocument.issuer.ilike(f"%{issuer}%"))
    if source:
        statement = statement.where(KnowledgeDocument.source_reference.ilike(f"%{source}%"))
    if version is not None:
        statement = statement.where(KnowledgeDocument.version == version)
    statement = statement.add_columns(rank.label("rank_score")).order_by(
        rank.desc(), KnowledgeDocument.title, KnowledgeDocument.version.desc(), Chunk.position, Chunk.id).limit(limit)
    return [(chunk, document, float(score)) for chunk, document, score in db.execute(statement).all()]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or len(a) != len(b):
        return -1.0
    den = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / den if den else -1.0


def reciprocal_rank_fusion(keyword: list[tuple[Chunk, KnowledgeDocument, float]],
                           semantic: list[tuple[Chunk, KnowledgeDocument, float]],
                           constant: int = 60) -> list[tuple[Chunk, KnowledgeDocument, float, set[str]]]:
    fused: dict[str, tuple[Chunk, KnowledgeDocument, float, set[str]]] = {}
    for method, rows in (("keyword", keyword), ("semantic", semantic)):
        for rank, (chunk, document, _score) in enumerate(rows, start=1):
            if chunk.id not in fused:
                fused[chunk.id] = (chunk, document, 0.0, set())
            old_chunk, old_document, score, methods = fused[chunk.id]
            methods.add(method)
            fused[chunk.id] = (old_chunk, old_document, score + 1 / (constant + rank), methods)
    return sorted(fused.values(), key=lambda item: (-item[2], item[1].title,
                  item[1].version, item[0].position, item[0].id))


def _semantic_candidates(db: Session, query: str, limit: int, *, category=None, issuer=None,
                         source=None, version=None, historical=False) -> list[tuple[Chunk, KnowledgeDocument, float]]:
    settings = get_settings()
    provider = _load_embedding_provider(settings.knowledge_embedding_model)
    if provider is None:
        return []
    query_vector = provider.embed([query])[0]
    status_filter = (KnowledgeDocument.status.in_(("APPROVED", "SUPERSEDED", "ARCHIVED"))
                     if historical else KnowledgeDocument.status == "APPROVED")
    stmt = select(KnowledgeEmbedding, Chunk, KnowledgeDocument).join(
        Chunk, Chunk.id == KnowledgeEmbedding.chunk_id).join(
        KnowledgeDocument, KnowledgeDocument.id == KnowledgeEmbedding.knowledge_document_id).where(
        KnowledgeEmbedding.model_id == provider.model_id,
        KnowledgeEmbedding.dimension == len(query_vector),
        KnowledgeEmbedding.document_version == KnowledgeDocument.version,
        status_filter, KnowledgeDocument.approval_status == "APPROVED",
        (KnowledgeDocument.effective_from.is_(None)) | (KnowledgeDocument.effective_from <= date.today()),
        (KnowledgeDocument.effective_to.is_(None)) | (KnowledgeDocument.effective_to >= date.today()))
    if category:
        stmt = stmt.where(KnowledgeDocument.category == category)
    if issuer:
        stmt = stmt.where(KnowledgeDocument.issuer.ilike(f"%{issuer}%"))
    if source:
        stmt = stmt.where(KnowledgeDocument.source_reference.ilike(f"%{source}%"))
    if version is not None:
        stmt = stmt.where(KnowledgeDocument.version == version)
    rows = db.execute(stmt.limit(settings.knowledge_semantic_candidate_limit)).all()
    scored = [(chunk, document, _cosine(query_vector, embedding.vector))
              for embedding, chunk, document in rows if len(embedding.vector) == len(query_vector)]
    scored = [row for row in scored if row[2] >= settings.knowledge_semantic_min_similarity]
    return sorted(scored, key=lambda row: (-row[2], row[1].title, row[1].version, row[0].position, row[0].id))[:limit]


def search(db: Session, query: str, limit: int = 4, *, actor: User | None = None,
           case_id: str | None = None, category: str | None = None, issuer: str | None = None,
           source: str | None = None, version: int | None = None,
           historical: bool = False) -> dict:
    if not query.strip() or len(query) > 1000:
        raise invalid("Search text must contain 1–1000 characters")
    if not 1 <= limit <= 20:
        raise invalid("Search limit must be between 1 and 20")
    if actor is not None:
        from ..api.deps import permissions_of
        if not permissions_of(db, actor).intersection({"knowledge:approve", "knowledge:manage", "ai:use", "exceptions:read"}):
            raise forbidden("You are not authorized to search the knowledge base")
    _event(db, actor, "KNOWLEDGE_RETRIEVAL_INITIATED", "RUNNING", "Knowledge retrieval initiated",
           case_id=case_id, details={"requested_limit": limit})
    candidate_limit = max(limit * 4, limit)
    keyword = _keyword_candidates(db, query, candidate_limit, category=category, issuer=issuer,
                                  source=source, version=version, historical=historical)
    semantic = _semantic_candidates(db, query, candidate_limit, category=category, issuer=issuer,
                                    source=source, version=version,
                                    historical=historical)
    provider_available = _load_embedding_provider(get_settings().knowledge_embedding_model) is not None
    if keyword and semantic:
        mode = "HYBRID"
    elif semantic:
        mode = "SEMANTIC"
    elif keyword:
        mode = "KEYWORD" if provider_available else "KEYWORD_FALLBACK"
    else:
        mode = "KEYWORD_FALLBACK"
    ranked = reciprocal_rank_fusion(keyword, semantic)
    selected: list[tuple[Chunk, KnowledgeDocument, float, set[str]]] = []
    source_counts: dict[str, int] = {}
    for item in ranked:
        chunk, document = item[0], item[1]
        if source_counts.get(document.id, 0) >= 3:
            continue
        source_counts[document.id] = source_counts.get(document.id, 0) + 1
        selected.append(item)
        if len(selected) >= limit:
            break
    results = [{"document_id": document.id, "document_code": document.document_code,
        "title": document.title, "category": document.category, "issuer": document.issuer,
        "source_reference": document.source_reference, "document_version": document.version,
        "document_status": document.status, "conflict_group": document.conflict_group,
        "chunk_id": chunk.id, "source_id": chunk.id, "source_location": chunk.source_location,
        "section": chunk.position + 1, "heading": chunk.heading, "excerpt": chunk.text,
        "effective_from": document.effective_from.isoformat() if document.effective_from else None,
        "effective_to": document.effective_to.isoformat() if document.effective_to else None,
        "retrieval_methods": sorted(methods), "retrieval_mode": mode,
        # RRF score is a rank signal and is not a probability.
        "relevance_score": round(score, 8)}
        for chunk, document, score, methods in selected]
    result_groups: dict[str, list[dict]] = {}
    for item in results:
        doc = db.get(KnowledgeDocument, item["document_id"])
        if doc.conflict_group:
            result_groups.setdefault(doc.conflict_group, []).append(item)
    conflicts = [{"group": group, "sources": [{"document_id": item["document_id"],
        "title": item["title"], "document_version": item["document_version"],
        "effective_from": item["effective_from"], "chunk_id": item["chunk_id"]} for item in items]}
        for group, items in sorted(result_groups.items())
        if len({item["document_id"] for item in items}) > 1]
    outcome = "DONE" if results else "NEEDS_HUMAN_REVIEW"
    _event(db, actor, "KNOWLEDGE_RELEVANT_SOURCES_IDENTIFIED" if results else "KNOWLEDGE_INSUFFICIENT_EVIDENCE",
           outcome, f"{len(results)} approved source excerpt(s) retrieved" if results else
           "Insufficient approved policy evidence is available to support this recommendation.",
           case_id=case_id, details={"count": len(results), "retrieval_mode": mode,
                                     "source_ids": [item["chunk_id"] for item in results]})
    return {"mode": mode, "semantic_available": provider_available, "items": results,
            "insufficient_evidence": not bool(results), "conflicts": conflicts,
            "message": None if results else
                "Insufficient approved policy evidence is available to support this recommendation."}


def validate_citations(db: Session, citations: list[dict], *, require_current: bool = True) -> list[dict]:
    """Return only exact, approved source/version/chunk matches; fail closed on any invalid ref."""
    validated = []
    for citation in citations:
        doc_id, chunk_id = citation.get("document_id"), citation.get("chunk_id")
        document = db.get(KnowledgeDocument, doc_id) if doc_id else None
        chunk = db.get(Chunk, chunk_id) if chunk_id else None
        if not document or not chunk or chunk.knowledge_document_id != document.id:
            raise invalid("Knowledge citation references an unknown source or chunk")
        if (document.version != citation.get("document_version") or document.approval_status != "APPROVED"
                or (require_current and document.status != "APPROVED")):
            raise invalid("Knowledge citation references an unapproved, superseded or mismatched version")
        if document.effective_from and document.effective_from > date.today():
            raise invalid("Knowledge citation is not yet effective")
        if document.effective_to and document.effective_to < date.today():
            raise invalid("Knowledge citation has expired")
        excerpt = citation.get("excerpt", "")
        if excerpt and excerpt.strip() != chunk.text.strip():
            raise invalid("Knowledge citation excerpt does not match the stored source chunk")
        validated.append({"document_id": document.id, "document_code": document.document_code,
            "document_title": document.title, "document_version": document.version,
            "chunk_id": chunk.id, "source_location": chunk.source_location,
            "excerpt": chunk.text, "effective_from": document.effective_from.isoformat()
                if document.effective_from else None,
            "effective_to": document.effective_to.isoformat() if document.effective_to else None,
            "retrieval_mode": citation.get("retrieval_mode", "KEYWORD_FALLBACK"),
            "relevance_score": citation.get("relevance_score")})
    return validated


def approve(db: Session, actor: User, document_id: str) -> KnowledgeDocument:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    if document.status != "READY_FOR_REVIEW" or not db.scalar(
            select(Chunk.id).where(Chunk.knowledge_document_id == document.id).limit(1)):
        raise conflict("Only successfully indexed documents ready for review can be approved")
    if document.uploaded_by == actor.id:
        raise forbidden("A knowledge document must be approved by a different authorized user")
    previous = db.scalars(select(KnowledgeDocument).where(
        KnowledgeDocument.family_id == document.family_id,
        KnowledgeDocument.id != document.id, KnowledgeDocument.status == "APPROVED")).all()
    for old in previous:
        old.status = "SUPERSEDED"
    document.status = "APPROVED"
    document.review_status = "APPROVED"
    document.approval_status = "APPROVED"
    document.approved_by = actor.id
    document.approved_at = datetime.now(timezone.utc)
    _event(db, actor, "KNOWLEDGE_DOCUMENT_APPROVED", "DONE", "Knowledge version approved for retrieval",
           document_id=document.id, details={"version": document.version})
    audit.record(db, actor, "knowledge.approve", "knowledge", document.id,
                 version=document.version, superseded=[old.id for old in previous])
    db.commit()
    return document


def submit_for_review(db: Session, actor: User, document_id: str) -> KnowledgeDocument:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    if document.status != "DRAFT" or not db.scalar(
            select(Chunk.id).where(Chunk.knowledge_document_id == document.id).limit(1)):
        raise conflict("Only a successfully indexed draft can be submitted for review")
    document.status = "READY_FOR_REVIEW"
    document.review_status = "PENDING"
    document.approval_status = "PENDING"
    _event(db, actor, "KNOWLEDGE_SUBMITTED_FOR_REVIEW", "DONE",
           "Draft submitted for independent approval", document_id=document.id,
           details={"version": document.version})
    audit.record(db, actor, "knowledge.submit_for_review", "knowledge", document.id,
                 version=document.version)
    db.commit()
    return document


def archive(db: Session, actor: User, document_id: str) -> KnowledgeDocument:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    if document.status == "ARCHIVED":
        return document
    document.status = "ARCHIVED"
    document.review_status = "RETIRED"
    _event(db, actor, "KNOWLEDGE_DOCUMENT_ARCHIVED", "DONE", "Knowledge version archived",
           document_id=document.id, details={"version": document.version})
    audit.record(db, actor, "knowledge.archive", "knowledge", document.id, version=document.version)
    db.commit()
    return document


def reprocess(db: Session, actor: User, document_id: str) -> KnowledgeDocument:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    if document.status == "APPROVED":
        raise conflict("Archive or supersede an approved source before reprocessing it")
    try:
        data = storage().get(document.storage_key)
    except (OSError, ValueError) as exc:
        raise AppError(409, "KNOWLEDGE_SOURCE_UNAVAILABLE", "The preserved source file is unavailable") from exc
    db.execute(delete(Chunk).where(Chunk.knowledge_document_id == document.id))
    db.flush()
    parts = chunk_text(_blocks(document.filename, data))
    if not parts:
        raise invalid("No text was extracted from the knowledge document")
    db.add_all(Chunk(knowledge_document_id=document.id, ordinal=i, position=i,
        source_location=item["source_location"], heading=item["heading"],
        content_hash=hashlib.sha256(item["text"].encode()).hexdigest(), text=item["text"])
        for i, item in enumerate(parts))
    new_chunks = list(db.scalars(select(Chunk).where(Chunk.knowledge_document_id == document.id)
                                 .order_by(Chunk.position)))
    db.flush()
    _store_embeddings(db, actor, document, new_chunks, [item["text"] for item in parts])
    document.status = "READY_FOR_REVIEW"
    document.review_status = "PENDING"
    document.approval_status = "PENDING"
    document.processing_error = None
    document.indexed_at = datetime.now(timezone.utc)
    _event(db, actor, "KNOWLEDGE_DOCUMENT_REPROCESSED", "DONE", "Knowledge chunks rebuilt without duplicate rows",
           document_id=document.id, details={"chunk_count": len(parts)})
    audit.record(db, actor, "knowledge.reprocess", "knowledge", document.id, version=document.version)
    db.commit()
    return document


def reindex(db: Session, actor: User, document_id: str) -> KnowledgeDocument:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    if document.status not in {"APPROVED", "READY_FOR_REVIEW"}:
        raise conflict("Only current approved or review-ready sources can be reindexed")
    chunks = list(db.scalars(select(Chunk).where(Chunk.knowledge_document_id == document.id)
                             .order_by(Chunk.position)))
    if not chunks:
        raise conflict("This source has no processed chunks; reprocess the original file first")
    db.execute(delete(KnowledgeEmbedding).where(KnowledgeEmbedding.knowledge_document_id == document.id))
    db.flush()
    _store_embeddings(db, actor, document, chunks, [chunk.text for chunk in chunks])
    _event(db, actor, "KNOWLEDGE_REINDEXED", "DONE", "Knowledge vector index refreshed",
           document_id=document.id, details={"indexing_mode": document.indexing_mode,
                                             "model_id": get_settings().knowledge_embedding_model})
    audit.record(db, actor, "knowledge.reindex", "knowledge", document.id,
                 version=document.version, indexing_mode=document.indexing_mode)
    db.commit()
    return document


def versions(db: Session, document_id: str) -> list[KnowledgeDocument]:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise not_found("Knowledge document")
    return list(db.scalars(select(KnowledgeDocument).where(
        KnowledgeDocument.family_id == document.family_id).order_by(KnowledgeDocument.version.desc())))


def serialize_document(db: Session, document: KnowledgeDocument) -> dict:
    chunk_count = db.scalar(select(func.count()).select_from(Chunk).where(
        Chunk.knowledge_document_id == document.id)) or 0
    embedding_count = db.scalar(select(func.count()).select_from(KnowledgeEmbedding).where(
        KnowledgeEmbedding.knowledge_document_id == document.id,
        KnowledgeEmbedding.document_version == document.version)) or 0
    return {"id": document.id, "family_id": document.family_id, "document_code": document.document_code,
        "conflict_group": document.conflict_group, "version": document.version, "title": document.title,
        "category": document.category, "filename": document.filename, "description": document.description,
        "issuer": document.issuer, "source_reference": document.source_reference,
        "effective_from": document.effective_from.isoformat() if document.effective_from else None,
        "effective_to": document.effective_to.isoformat() if document.effective_to else None,
        "sha256": document.sha256, "status": document.status, "review_status": document.review_status,
        "approval_status": document.approval_status, "uploaded_by": document.uploaded_by,
        "approved_by": document.approved_by,
        "uploaded_at": document.uploaded_at.isoformat() if document.uploaded_at else None,
        "approved_at": document.approved_at.isoformat() if document.approved_at else None,
        "indexed_at": document.indexed_at.isoformat() if document.indexed_at else None,
        "indexing_mode": document.indexing_mode, "chunk_count": chunk_count,
        "embedding_count": embedding_count, "processing_error": document.processing_error}


def snapshot(db: Session) -> list[dict]:
    rows = db.scalars(select(KnowledgeDocument).where(
        KnowledgeDocument.status == "APPROVED", KnowledgeDocument.approval_status == "APPROVED",
        (KnowledgeDocument.effective_from.is_(None)) | (KnowledgeDocument.effective_from <= date.today()),
        (KnowledgeDocument.effective_to.is_(None)) | (KnowledgeDocument.effective_to >= date.today()))
        .order_by(KnowledgeDocument.id, KnowledgeDocument.version)).all()
    return [{"id": row.id, "version": row.version, "sha256": row.sha256,
             "effective_from": row.effective_from.isoformat() if row.effective_from else None,
             "effective_to": row.effective_to.isoformat() if row.effective_to else None}
            for row in rows]
