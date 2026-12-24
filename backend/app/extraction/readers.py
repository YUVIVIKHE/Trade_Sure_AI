"""One reader per supported format. OCR runs only when a PDF page has no text layer."""
import csv
import io
import zipfile

import numpy as np

from . import ocr
from .tables import is_header, header_map, record_from_pairs, records_from_rows
from .types import Extraction, ExtractionError, RawRecord

SUPPORTED = ("pdf", "xlsx", "xls", "csv", "docx")
MAX_PAGES = 50
MAX_ROWS = 10_000
MAX_UNZIPPED = 100 * 1024 * 1024


def check_content(extension: str, data: bytes) -> None:
    """The bytes must be what the file name claims."""
    if extension not in SUPPORTED:
        raise ExtractionError(f"Unsupported file type .{extension}. "
                              f"Supported: {', '.join(SUPPORTED)}")
    if not data:
        raise ExtractionError("The file is empty")
    if extension == "pdf" and not data.startswith(b"%PDF-"):
        raise ExtractionError("The file is not a valid PDF")
    if extension == "xls" and not data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ExtractionError("The file is not a valid XLS workbook")
    if extension in ("xlsx", "docx"):
        marker = "xl/workbook.xml" if extension == "xlsx" else "word/document.xml"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if marker not in archive.namelist():
                    raise ExtractionError(f"The file is not a valid {extension.upper()} document")
                if sum(i.file_size for i in archive.infolist()) > MAX_UNZIPPED:
                    raise ExtractionError("The file expands to an unsafe size")
        except zipfile.BadZipFile as exc:
            raise ExtractionError(f"The file is not a valid {extension.upper()} document") from exc
    if extension == "csv" and b"\x00" in data[:4096]:
        raise ExtractionError("The file is not a text CSV")


def _finish(records, text, method, pages=1, warnings=None) -> Extraction:
    if not records:
        raise ExtractionError("No trade records found. Expected columns such as Trade Ref, ISIN, "
                              "Quantity and Price.")
    if len(records) > MAX_ROWS:
        raise ExtractionError(f"More than {MAX_ROWS} records; split the file")
    return Extraction(records, text, method, pages, warnings or [])


def _heading(rows) -> str:
    lines = []
    for row in rows:
        if is_header(header_map(row)):
            break
        lines.append(" ".join(str(c) for c in row if c not in (None, "")))
    return "\n".join(lines)


def read_csv(data: bytes) -> Extraction:
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractionError("CSV must be UTF-8 encoded") from exc
    try:
        dialect = csv.Sniffer().sniff(content[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(content), dialect))
    records, _ = records_from_rows(rows)
    return _finish(records, _heading(rows), "csv")


def _sheets(sheets, method: str) -> Extraction:
    records, texts = [], []
    for number, (name, rows) in enumerate(sheets, start=1):
        found, _ = records_from_rows(rows, page=number)
        records += found
        if found:
            texts += [name, _heading(rows)]
    return _finish(records, "\n".join(texts), method)


def read_xlsx(data: bytes) -> Extraction:
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    return _sheets(((s.title, [list(r) for r in s.iter_rows(values_only=True, max_row=MAX_ROWS + 50)])
                    for s in book.worksheets), "xlsx")


def read_xls(data: bytes) -> Extraction:
    import xlrd

    book = xlrd.open_workbook(file_contents=data)

    def value(cell):
        if cell.ctype == xlrd.XL_CELL_DATE:
            return xlrd.xldate_as_datetime(cell.value, book.datemode)
        if cell.ctype == xlrd.XL_CELL_NUMBER and cell.value == int(cell.value):
            return int(cell.value)
        return cell.value

    return _sheets(((s.name, [[value(c) for c in s.row(i)] for i in range(s.nrows)])
                    for s in book.sheets()), "xls")


def read_docx(data: bytes) -> Extraction:
    import docx

    document = docx.Document(io.BytesIO(data))
    records, mapping = [], None
    for number, table in enumerate(document.tables):
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        single = record_from_pairs(rows)
        if single:
            records.append(RawRecord(single, {}, 1, number))
        else:
            found, mapping = records_from_rows(rows, mapping=mapping)
            records += found
    text = "\n".join(p.text for p in document.paragraphs if p.text)
    return _finish(records, text, "docx")


def read_pdf(data: bytes) -> Extraction:
    import pdfplumber
    import pymupdf

    try:
        scanned = pymupdf.open(stream=data, filetype="pdf")
        if scanned.needs_pass:
            raise ExtractionError("The PDF is password protected")
        if scanned.page_count > MAX_PAGES:
            raise ExtractionError(f"PDF has more than {MAX_PAGES} pages")
        records, texts, methods, warnings = [], [], set(), []
        mapping = None
        with pdfplumber.open(io.BytesIO(data)) as native:
            for number, page in enumerate(native.pages, start=1):
                before = len(records)
                text = page.extract_text() or ""
                if len(text.strip()) > 40:
                    methods.add("pdf-text")
                    texts.append(text[:600])
                    for table in page.extract_tables():
                        found, mapping = records_from_rows(table, page=number, mapping=mapping)
                        records += found
                else:
                    methods.add("ocr")
                    rows, confs, heading = _ocr_page(scanned[number - 1])
                    texts.append(heading)
                    found, mapping = records_from_rows(rows, page=number, confidences=confs,
                                                       mapping=mapping)
                    records += found
                if len(records) == before:
                    warnings.append(f"No trade records found on page {number}")
        return _finish(records, "\n".join(texts), "+".join(sorted(methods)),
                       scanned.page_count, warnings)
    except ExtractionError:
        raise
    except Exception as exc:  # parser libraries raise many types for damaged files
        raise ExtractionError("The PDF is damaged or cannot be read") from exc


def _ocr_page(page):
    import pymupdf

    # about 2000-2600 px wide: enough for small print without exhausting memory
    zoom = min(4.0, max(1.0, 2200 / page.rect.width))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
    return ocr.read_page(image)


def extract(extension: str, data: bytes) -> Extraction:
    check_content(extension, data)
    reader = {"csv": read_csv, "xlsx": read_xlsx, "xls": read_xls,
              "docx": read_docx, "pdf": read_pdf}[extension]
    try:
        return reader(data)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Could not read the {extension.upper()} file; "
                              "it may be damaged") from exc
