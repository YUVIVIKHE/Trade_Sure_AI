"""Labeled, local-only retrieval checks; metrics are computed from observed results."""
from __future__ import annotations

import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import KnowledgeDocument
from .services import knowledge

EVALUATION = (
    ("execution price discrepancy and corrected confirmation", {"DEMO-PRICE-01", "DEMO-PRICE-CONFLICT-A", "DEMO-PRICE-CONFLICT-B"}),
    ("quantity mismatch", {"DEMO-QUANTITY-01"}),
    ("missing broker confirmation", {"DEMO-MISSING-BROKER-01"}),
    ("duplicate trade handling", {"DEMO-DUPLICATE-01"}),
    ("ambiguous trade identifier", {"DEMO-IDENTITY-01"}),
    ("settlement date mismatch", {"DEMO-SETTLE-01"}),
    ("standing settlement instruction mismatch", {"DEMO-SSI-01"}),
    ("independent human approval maker checker", {"DEMO-MAKER-CHECKER-01"}),
    ("amended confirmation fresh deterministic reverification", {"DEMO-AMEND-01"}),
    ("unrelated orbital spacecraft propulsion", set()),
)


def evaluate(db: Session, k: int = 5) -> dict:
    if not 1 <= k <= 20:
        raise ValueError("k must be in [1, 20]")
    known_codes = {row.document_code for row in db.scalars(select(KnowledgeDocument).where(
        KnowledgeDocument.status == "APPROVED"))}
    rows, precisions, recalls, hits, reciprocals, latencies = [], [], [], [], [], []
    insufficient_hits = []
    citation_total = citation_valid = insufficient_total = insufficient_correct = 0
    method_counts = {"KEYWORD": 0, "SEMANTIC": 0, "HYBRID": 0, "KEYWORD_FALLBACK": 0}
    for query, expected in EVALUATION:
        start = time.perf_counter()
        result = knowledge.search(db, query, limit=k)
        latency = (time.perf_counter() - start) * 1000
        latencies.append(latency)
        # Score unique source documents; multiple matching chunks from one
        # document must not inflate document-level precision or rank.
        found = list(dict.fromkeys(item["document_code"] for item in result["items"]))
        hit_count = len(set(found) & expected)
        precision = hit_count / k
        recall = hit_count / len(expected) if expected else None
        reciprocal = next((1 / position for position, code in enumerate(found, start=1)
                           if code in expected), 0.0)
        if expected:
            precisions.append(precision); recalls.append(recall)
            hits.append(float(hit_count > 0))
            reciprocals.append(reciprocal)
        method_counts[result["mode"]] = method_counts.get(result["mode"], 0) + 1
        if not expected:
            insufficient_total += 1
            detected = bool(result["insufficient_evidence"])
            insufficient_correct += int(detected)
            insufficient_hits.append(detected)
        for item in result["items"]:
            citation_total += 1
            try:
                knowledge.validate_citations(db, [item])
                citation_valid += 1
            except Exception:
                pass
        rows.append({"query": query, "expected_document_codes": sorted(expected),
                     "retrieved_document_codes": found, "mode": result["mode"],
                     "precision_at_k": round(precision, 4),
                     "recall_at_k": round(recall, 4) if recall is not None else None,
                     "hit_at_k": (bool(hit_count) if expected else None),
                     "reciprocal_rank": round(reciprocal, 4) if expected else None,
                     "latency_ms": round(latency, 3),
                     "insufficient_evidence_detected": bool(result["insufficient_evidence"])})
    invalid_ref_rejected = False
    try:
        knowledge.validate_citations(db, [{"document_id": "forged-document", "chunk_id": "forged-chunk",
                                           "document_version": 1, "excerpt": "forged"}])
    except Exception:
        invalid_ref_rejected = True
    return {"k": k, "query_count": len(rows), "approved_demo_code_count": len(known_codes),
        "precision_at_k": round(sum(precisions) / len(precisions), 4) if precisions else None,
        "recall_at_k": round(sum(recalls) / len(recalls), 4) if recalls else None,
        "hit_rate_at_k": round(sum(hits) / len(hits), 4) if hits else None,
        "mean_reciprocal_rank": round(sum(reciprocals) / len(reciprocals), 4) if reciprocals else None,
        "mean_latency_ms": round(sum(latencies) / len(latencies), 3),
        "citation_validity_rate": round(citation_valid / citation_total, 4) if citation_total else None,
        "citation_count": citation_total, "invalid_reference_rejected": invalid_ref_rejected,
        "insufficient_evidence_detection_rate": round(insufficient_correct / insufficient_total, 4)
            if insufficient_total else None,
        "retrieval_mode_counts": method_counts, "results": rows}
