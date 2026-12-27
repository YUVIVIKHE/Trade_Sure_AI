"""Scanned page -> table cells. OpenCV cleans up and finds the grid, Tesseract reads cells."""
import os
import re
import csv
import io
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pytesseract

from ..engine.normalize import isin_check_digit_ok
from .types import ExtractionError

CLOSED_WORDS = {"BUY", "SELL", "INR", "USD", "EUR", "GBP"}
AGREEMENT_NEEDED = 0.75
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}\d")
# The command may be an executable on PATH or a local installation selected by the operator.
# TESSDATA_PREFIX is inherited by Tesseract; TESSDATA_BEST_DIR selects the cross-check model.
pytesseract.pytesseract.tesseract_cmd = os.environ.get("TESSERACT_CMD") or "tesseract"
_configured_best_dir = ""
# one thread per Tesseract process; cells are already read in parallel
os.environ.setdefault("OMP_THREAD_LIMIT", "1")


def configure(executable: str = "", data_dir: str = "", best_dir: str = "") -> None:
    """Apply validated app/.env settings at API/worker startup; standalone reads also use env."""
    global _configured_best_dir
    if executable:
        pytesseract.pytesseract.tesseract_cmd = executable
    if data_dir:
        os.environ["TESSDATA_PREFIX"] = data_dir
    if best_dir:
        _configured_best_dir = best_dir


def _gray(image: np.ndarray) -> np.ndarray:
    return image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def _rotate(image: np.ndarray, angle: float) -> np.ndarray:
    h, w = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_CUBIC,
                          borderValue=255, borderMode=cv2.BORDER_CONSTANT)


def fix_orientation(gray: np.ndarray) -> np.ndarray:
    try:
        osd = pytesseract.image_to_osd(gray, output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError:
        return gray  # too little text to judge
    turn = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180,
            270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(osd.get("rotate", 0))
    if turn is None or osd.get("orientation_conf", 0) < 2:
        return gray
    return cv2.rotate(gray, turn)


def deskew(gray: np.ndarray) -> np.ndarray:
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 1800, threshold=100,
                            minLineLength=gray.shape[1] // 8, maxLineGap=10)
    if lines is None:
        return gray
    angles = [np.degrees(np.arctan2(y2 - y1, x2 - x1))
              for x1, y1, x2, y2 in lines.reshape(-1, 4)]
    angles = [a for a in angles if abs(a) < 10]
    if not angles:
        return gray
    angle = float(np.median(angles))
    return _rotate(gray, angle) if abs(angle) > 0.05 else gray


def preprocess(image: np.ndarray) -> np.ndarray:
    gray = fix_orientation(_gray(image))
    gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    return deskew(gray)


def _grid_cells(gray: np.ndarray) -> list[list[tuple]]:
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                   cv2.THRESH_BINARY_INV, 31, 12)
    h, w = gray.shape
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                                  cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 40), 1)))
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                                cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(15, h // 45))))
    grid = cv2.dilate(cv2.add(horizontal, vertical), np.ones((3, 3), np.uint8))
    contours, hierarchy = cv2.findContours(grid, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return []
    boxes = []
    for contour, info in zip(contours, hierarchy[0]):
        x, y, bw, bh = cv2.boundingRect(contour)
        if info[3] >= 0 and bw > 25 and bh > 15 and bw < w * 0.9 and bh < h * 0.5:
            boxes.append((x, y, bw, bh))
    boxes.sort(key=lambda b: (b[1] + b[3] / 2, b[0]))
    rows: list[list[tuple]] = []
    for box in boxes:
        centre = box[1] + box[3] / 2
        if rows and abs(centre - (rows[-1][0][1] + rows[-1][0][3] / 2)) < rows[-1][0][3] * 0.6:
            rows[-1].append(box)
        else:
            rows.append([box])
    return [sorted(r) for r in rows if len(r) >= 3]


def _glyph_boxes(binary: np.ndarray) -> list[list[int]]:
    """Character boxes left to right; parts stacked vertically (i, j) are merged."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
    out: list[list[int]] = []
    for x, y, w, h in sorted(list(map(int, stats[i][:4])) for i in range(1, count)
                             if stats[i][4] >= 3):
        if out:
            px, py, pw, ph = out[-1]
            if min(px + pw, x + w) - max(px, x) > 0.5 * min(pw, w):
                left, top = min(px, x), min(py, y)
                out[-1] = [left, top, max(px + pw, x + w) - left, max(py + ph, y + h) - top]
                continue
        out.append([x, y, w, h])
    return out


def _settle_zero_vs_o(text: str, glyphs: list) -> str:
    """Zero is narrower than capital O. Decide from the glyph shape, not from context."""
    chars = [c for c in text if not c.isspace()]
    if len(chars) != len(glyphs):
        return text  # cannot line characters up with shapes; leave as read
    fixed = iter(("0" if g[2] / g[3] < 0.82 else "O") if c in "O0" else c
                 for c, g in zip(chars, glyphs))
    return "".join(c if c.isspace() else next(fixed) for c in text)


def _engines() -> list[tuple[str | None, float]]:
    """(language-data directory, zoom) for each independent reading of a cell."""
    best = (os.environ.get("TESSDATA_BEST_DIR") or _configured_best_dir
            or str(Path(__file__).parents[2] / "tessdata"))
    if (Path(best) / "eng.traineddata").is_file():
        return [(None, 1), (best, 1), (best, 2), (best, 3)]
    return [(None, 1), (None, 1.5), (None, 2), (None, 3)]


def _cell_data(image: np.ndarray, data_dir: str | None) -> dict:
    # pytesseract 0.3.13 retains literal quotes when splitting configuration on Windows.
    # Passing the directory as an argv entry avoids that bug, including paths with spaces.
    if os.name != "nt" or data_dir is None:
        option = f'--tessdata-dir "{data_dir}"' if data_dir else ""
        return pytesseract.image_to_data(image, config=f"--psm 7 {option}",
                                        output_type=pytesseract.Output.DICT)
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="tradesure-ocr-") as folder:
        filename = Path(folder) / "cell.png"
        Image.fromarray(image).save(filename)
        try:
            result = subprocess.run(
                [pytesseract.pytesseract.tesseract_cmd, str(filename), "stdout", "--psm", "7",
                 "--tessdata-dir", data_dir, "-c", "tessedit_create_tsv=1"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW)
        except FileNotFoundError as exc:
            raise pytesseract.TesseractNotFoundError() from exc
    if result.returncode:
        raise pytesseract.TesseractError(result.returncode, result.stderr)
    reader = csv.DictReader(io.StringIO(result.stdout), delimiter="\t")
    if not reader.fieldnames or not {"text", "conf"} <= set(reader.fieldnames):
        raise pytesseract.TesseractError(1, "OCR returned no valid TSV confidence data")
    rows = list(reader)
    return {"text": [r["text"] for r in rows], "conf": [float(r["conf"]) for r in rows]}


def vote(readings: list[tuple[str, float, bool]]) -> tuple[str, float]:
    """readings: (text, tesseract confidence, glyph count matched).

    Returns the per-character majority and a 0-100 score. The score is the weakest
    share of readings that agreed on any character, capped by Tesseract's own
    confidence when that is very low.
    """
    pool = [r for r in readings if r[2]] or readings
    length = Counter(len(t) for t, _, _ in pool).most_common(1)[0][0]
    same = [t for t, _, _ in pool if len(t) == length]
    columns = [Counter(column).most_common(1)[0] for column in zip(*same)]
    text = "".join(c for c, _ in columns)
    share = min((n for _, n in columns), default=0) / len(readings)
    valid = [t for t in [text, *(r[0] for r in pool)]
             if ISIN.fullmatch(t) and isin_check_digit_ok(t)]
    if valid and text not in valid:  # prefer a reading whose ISIN check digit holds
        text = Counter(valid).most_common(1)[0][0]
        share = max(share, sum(r[0] == text for r in readings) / len(readings))
    # Fields with an independent check need less agreement: an ISIN has a check digit,
    # side and currency come from a fixed list that no other reading contradicts.
    agreeing = sum(r[0] == text for r in readings)
    verified = (ISIN.fullmatch(text) and isin_check_digit_ok(text)) or (
        text in CLOSED_WORDS and not any(r[0] in CLOSED_WORDS - {text} for r in readings))
    if verified and agreeing >= 2:
        share = max(share, AGREEMENT_NEEDED)
    best = max((conf for t, conf, _ in readings if t == text), default=100.0)
    score = share * 100
    return text, min(score, best) if best < 40 else score


def _read_cell(gray: np.ndarray, box: tuple) -> tuple[str, float | None]:
    x, y, w, h = box
    pad = 4
    crop = gray[y + pad:y + h - pad, x + pad:x + w - pad]
    ink = np.argwhere(crop < 140)
    if len(ink) < 5:
        return "", None
    (top, left), (bottom, right) = ink.min(0), ink.max(0)
    crop = crop[max(0, top - 3):bottom + 4, max(0, left - 3):right + 4]
    large = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    glyphs = _glyph_boxes(cv2.threshold(large, 0, 255,
                                        cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1])
    readings = []
    for data_dir, zoom in _engines():
        image = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        image = cv2.copyMakeBorder(image, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
        data = _cell_data(image, data_dir)
        words = [(t, float(c)) for t, c in zip(data["text"], data["conf"]) if t.strip()]
        text = " ".join(t for t, _ in words)
        matched = sum(len(t) for t, _ in words) == len(glyphs)
        readings.append((_settle_zero_vs_o(text, glyphs),
                         min((c for _, c in words), default=0.0), matched))
    text, score = vote(readings)
    return (text, score) if text else ("", 0.0)  # ink present but unreadable


def _borderless_rows(gray: np.ndarray):
    """Fallback for layouts without ruled lines: align words under the header words."""
    from .tables import field_for, header_map, is_header

    data = pytesseract.image_to_data(gray, config="--psm 6", output_type=pytesseract.Output.DICT)
    lines: dict = {}
    for i, text in enumerate(data["text"]):
        if text.strip():
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines.setdefault(key, []).append(
                (data["left"][i], data["width"][i], text, float(data["conf"][i]), data["height"][i]))

    def cells(words):  # join words separated by less than one line height
        groups: list[list] = []
        for word in sorted(words):
            if groups and word[0] - (groups[-1][-1][0] + groups[-1][-1][1]) < word[4] * 0.9:
                groups[-1].append(word)
            else:
                groups.append([word])
        return [(g[0][0], " ".join(w[2] for w in g), min(w[3] for w in g)) for g in groups]

    rows, confs, starts = [], [], None
    for key in sorted(lines):
        line = cells(lines[key])
        if starts is None:
            if is_header(header_map([c[1] for c in line])) and all(field_for(c[1]) for c in line):
                starts = [c[0] for c in line]
                rows.append([c[1] for c in line])
                confs.append([None] * len(line))
            continue
        row, conf = [""] * len(starts), [None] * len(starts)
        for left, text, score in line:
            column = max((i for i, s in enumerate(starts) if s <= left + 15), default=0)
            row[column] = f"{row[column]} {text}".strip()
            conf[column] = score if conf[column] is None else min(conf[column], score)
        rows.append(row)
        confs.append(conf)
    return rows, confs


def read_page(image: np.ndarray):
    """Returns (rows of cell text, rows of confidence, page heading text)."""
    try:
        gray = preprocess(image)
        grid = _grid_cells(gray)
        if len(grid) >= 2:
            with ThreadPoolExecutor(max_workers=8) as pool:
                read = [list(pool.map(lambda box: _read_cell(gray, box), row)) for row in grid]
            rows = [[text for text, _ in row] for row in read]
            confs = [[conf for _, conf in row] for row in read]
            heading = gray[: max(1, min(b[1] for b in grid[0]) - 5), :]
        else:
            rows, confs = _borderless_rows(gray)
            heading = gray[: gray.shape[0] // 5, :]
        text = pytesseract.image_to_string(heading) if heading.shape[0] > 20 else ""
    except pytesseract.TesseractNotFoundError as exc:
        raise ExtractionError("OCR engine (Tesseract) is not installed on the server") from exc
    except pytesseract.TesseractError as exc:
        raise ExtractionError("OCR failed; check the engine and language-data configuration") from exc
    return rows, confs, text
