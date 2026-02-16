"""
Parse Knesset committee transcript structure.
Format: SPEAKER_NAME: followed by tab-indented text.
"""

import re
import subprocess
# Gregorian month names in Hebrew (for "4 בפברואר, 2003" style)
_HEBREW_MONTHS = {
    "ינואר": 1, "פברואר": 2, "מרץ": 3, "אפריל": 4, "מאי": 5,
    "יוני": 6, "יולי": 7, "אוגוסט": 8, "ספטמבר": 9,
    "אוקטובר": 10, "נובמבר": 11, "דצמבר": 12,
}
# Pattern: "4 בפברואר, 2003" or "4 פברואר 2003"
_DATE_PATTERN = re.compile(
    r"(\d{1,2})\s+(?:ב)?(\w+),?\s*(\d{4})",
    re.UNICODE,
)
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple


# Metadata headers to skip (not actual speakers)
SKIP_HEADERS = frozenset({
    "נכחו", "סדר היום", "חברי הוועדה", "מוזמנים", "ייעוץ משפטי",
    "מנהלת הוועדה", "קצרנית", "מזכיר הכנסת", "סגן מזכיר", "סגנית מזכיר",
    "רישום פרלמנטרי", "משתתפים",
})

# Knesset protocol: << יור >> Name: << יור >> or << דובר >> Name (Party): << דובר >>
_KNESSET_SPEAKER_RE = re.compile(r"<<\s*(?:יור|דובר)\s*>>\s*(.+?):", re.UNICODE)

# Max length for a plausible speaker name (avoids sentence-with-colon false positives)
_MAX_SPEAKER_LEN = 60

# When document has no Knesset protocol markers, treat as annexed doc (single segment)
_ANNEXED_DOC_SPEAKER = "[מסמך צירוף]"


def _is_metadata_header(line: str) -> bool:
    """Check if line is a known metadata header rather than a speaker."""
    stripped = line.strip()
    if not stripped.endswith(":"):
        return True
    name = stripped[:-1].strip()
    return any(skip in name for skip in SKIP_HEADERS)


def _is_next_speaker_line(line: str) -> bool:
    """Check if line starts a new speaker (Knesset or traditional format)."""
    if _KNESSET_SPEAKER_RE.search(line):
        return True
    stripped = line.strip()
    if not stripped.endswith(":") or line.startswith("\t"):
        return False
    if _is_metadata_header(line):
        return False
    name = stripped[:-1].strip()
    return len(name) <= _MAX_SPEAKER_LEN


def _extract_text_pdf(path: Path) -> str:
    """Extract plain text from PDF using PyMuPDF. Handles Hebrew/Unicode correctly."""
    import fitz  # pymupdf

    doc = fitz.open(path)
    chunks = []
    for page in doc:
        chunks.append(page.get_text())
    doc.close()
    return "\n".join(chunks)


def _extract_text_doc(path: Path) -> str:
    """Extract plain text from .doc/.docx using textutil on macOS."""
    result = subprocess.run(
        ["textutil", "-convert", "txt", "-stdout", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"textutil failed: {result.stderr}")
    return result.stdout or ""


def extract_text_from_doc(doc_path_or_bytes) -> str:
    """Extract plain text from .doc, .docx, or .pdf file.
    - PDF: uses PyMuPDF (handles Hebrew/Unicode correctly)
    - DOC/DOCX: uses textutil on macOS
    Accepts: Path to file, or bytes (writes to temp file).
    """
    delete_temp = False
    if isinstance(doc_path_or_bytes, (str, Path)):
        path = Path(doc_path_or_bytes)
        if not path.exists():
            raise FileNotFoundError(f"Document not found: {path}")
    else:
        data = doc_path_or_bytes
        if data[:4] == b"%PDF":
            suffix = ".pdf"
        else:
            suffix = ".doc"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(data)
            path = Path(f.name)
        delete_temp = True

    try:
        suffix_lower = path.suffix.lower()
        if suffix_lower == ".pdf":
            return _extract_text_pdf(path)
        if suffix_lower in (".doc", ".docx"):
            return _extract_text_doc(path)
        # Fallback: try textutil first, then PDF
        try:
            return _extract_text_doc(path)
        except Exception:
            if path.read_bytes()[:4] == b"%PDF":
                return _extract_text_pdf(path)
            raise ValueError(f"Unsupported format: {path.suffix}. Use .pdf, .doc, or .docx")
    finally:
        if delete_temp:
            path.unlink(missing_ok=True)


def extract_date_from_transcript(text: str) -> Optional[str]:
    """
    Extract session date from transcript text.
    Looks for patterns like "4 בפברואר, 2003" in the first 500 chars.
    Returns ISO date "YYYY-MM-DD" or None if not found.
    """
    head = text[:500]
    for m in _DATE_PATTERN.finditer(head):
        day_s, month_name, year_s = m.groups()
        month = _HEBREW_MONTHS.get(month_name)
        if month is not None:
            try:
                day, year = int(day_s), int(year_s)
                if 1 <= day <= 31 and 1900 <= year <= 2100:
                    return f"{year:04d}-{month:02d}-{day:02d}"
            except ValueError:
                pass
    return None


def parse_transcript(text: str) -> List[Tuple[str, str]]:
    """
    Parse transcript text into (speaker, speech) pairs.
    Supports:
    - Knesset format: << יור >> Name: << יור >> or << דובר >> Name (Party): << דובר >>
    - Traditional: SPEAKER_NAME: at line start, followed by tab-indented content.
    - Annexed docs (reports, etc.): if no protocol markers, single segment with [מסמך צירוף].
    """
    # Annexed docs (research reports, etc.) have no protocol markers - treat as single block
    if "<< יור >>" not in text and "<< דובר >>" not in text:
        cleaned = "\n".join(line for line in text.split("\n") if line.strip()).strip()
        if cleaned:
            return [(_ANNEXED_DOC_SPEAKER, cleaned)]
        return []

    lines = text.split("\n")
    segments = []
    i = 0

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # 1. Knesset protocol format
        knesset_match = _KNESSET_SPEAKER_RE.search(line)
        if knesset_match:
            speaker = knesset_match.group(1).strip()
            i += 1
            content = []
            while i < len(lines):
                curr = lines[i]
                if _is_next_speaker_line(curr):
                    break
                if curr.startswith("\t"):
                    content.append(curr.replace("\t", "  ", 1))
                elif curr.strip() == "":
                    if content and content[-1].strip():
                        content.append("")
                elif curr.strip():
                    content.append(curr)
                i += 1
            speech = "\n".join(content).strip()
            if speaker:
                segments.append((speaker, speech))
            continue

        # 2. Traditional format: SPEAKER_NAME: at line start
        if stripped.endswith(":") and not line.startswith("\t"):
            if _is_metadata_header(line):
                i += 1
                while i < len(lines) and (lines[i].startswith("\t") or lines[i].strip() == ""):
                    i += 1
                continue

            speaker = stripped[:-1].strip()
            if len(speaker) > _MAX_SPEAKER_LEN:
                # Likely sentence with colon, not a speaker
                i += 1
                continue

            i += 1
            content = []
            while i < len(lines):
                curr = lines[i]
                if _is_next_speaker_line(curr):
                    break
                if curr.startswith("\t"):
                    content.append(curr.replace("\t", "  ", 1))
                    i += 1
                elif curr.strip() == "":
                    if content and content[-1].strip():
                        content.append("")
                    i += 1
                else:
                    if content or curr.strip():
                        content.append(curr)
                    i += 1

            speech = "\n".join(content).strip()
            if speaker and (speech or not segments):
                segments.append((speaker, speech))

        else:
            i += 1

    return segments
