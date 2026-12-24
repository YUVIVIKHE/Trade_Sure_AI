from dataclasses import dataclass, field


class ExtractionError(Exception):
    """The document cannot be read. The message is safe to show to users."""


@dataclass
class RawRecord:
    values: dict
    confidence: dict = field(default_factory=dict)  # field -> 0..100, OCR only
    page: int = 1
    row: int = 0


@dataclass
class Extraction:
    records: list[RawRecord]
    text: str  # headings / free text, used for classification
    method: str
    page_count: int = 1
    warnings: list[str] = field(default_factory=list)
