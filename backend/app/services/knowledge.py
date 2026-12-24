"""Policy documents for AI context. Keyword (PostgreSQL full-text) retrieval, not embeddings."""
import io
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.errors import invalid
from ..extraction.readers import ExtractionError, check_content
from ..models import Chunk, KnowledgeDocument, User
from . import audit
from .documents import safe_filename

CATEGORIES = ("SOP", "BROKER_RULES", "RECONCILIATION_POLICY", "EXCEPTION_HANDLING",
              "SETTLEMENT", "GUIDELINE")


def _text(filename: str, data: bytes) -> str:
    extension = filename.rsplit(".", 1)[-1].lower()
    if extension in ("txt", "md"):
        return data.decode("utf-8", errors="strict")
    if extension not in ("pdf", "docx"):
        raise ExtractionError("Policy documents must be TXT, MD, PDF or DOCX")
    check_content(extension, data)
    if extension == "docx":
        import docx

        return "\n\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n\n".join(page.extract_text() or "" for page in pdf.pages[:200])


def chunks(text: str, size: int = 900) -> list[str]:
    out, current = [], ""
    for paragraph in (p.strip() for p in re.split(r"\n\s*\n", text)):
        if not paragraph:
            continue
        if current and len(current) + len(paragraph) > size:
            out.append(current)
            current = ""
        while len(paragraph) > size:
            out.append(paragraph[:size])
            paragraph = paragraph[size:]
        current = f"{current}\n\n{paragraph}".strip()
    return out + ([current] if current else [])


def add(db: Session, user: User, title: str, category: str, filename: str, data: bytes):
    if category not in CATEGORIES:
        raise invalid(f"category must be one of {CATEGORIES}")
    name = safe_filename(filename)
    if len(data) > 5 * 1024 * 1024:
        raise invalid("Policy documents are limited to 5 MB")
    try:
        parts = chunks(_text(name, data))
    except (ExtractionError, UnicodeDecodeError) as exc:
        raise invalid(str(exc)) from exc
    except Exception as exc:
        raise invalid("The document could not be read") from exc
    if not parts:
        raise invalid("No text found in the document")
    document = KnowledgeDocument(title=title.strip()[:200] or name, category=category,
                                 filename=name, uploaded_by=user.id)
    db.add(document)
    db.flush()
    db.add_all(Chunk(knowledge_document_id=document.id, ordinal=i, text=t)
               for i, t in enumerate(parts))
    audit.record(db, user, "knowledge.add", "knowledge", document.id, title=document.title)
    db.commit()
    return document


def search(db: Session, query: str, limit: int = 4) -> list[dict]:
    words = sorted(set(re.findall(r"[a-z]{3,}", query.lower())))[:30]
    if not words:
        return []
    vector = func.to_tsvector("english", Chunk.text)
    wanted = func.to_tsquery("english", " | ".join(words))
    rows = db.execute(
        select(Chunk, KnowledgeDocument).join(
            KnowledgeDocument, KnowledgeDocument.id == Chunk.knowledge_document_id)
        .where(vector.op("@@")(wanted))
        .order_by(func.ts_rank(vector, wanted).desc()).limit(limit)).all()
    return [{"source_id": c.id, "title": d.title, "category": d.category, "section": c.ordinal + 1,
             "text": c.text} for c, d in rows]
