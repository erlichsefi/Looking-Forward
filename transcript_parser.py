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
})


def _is_metadata_header(line: str) -> bool:
    """Check if line is a known metadata header rather than a speaker."""
    stripped = line.strip()
    if not stripped.endswith(":"):
        return True
    name = stripped[:-1].strip()
    return any(skip in name for skip in SKIP_HEADERS)


def extract_text_from_doc(doc_path_or_bytes) -> str:
    """Extract plain text from .doc file. Uses textutil on macOS.
    Accepts: Path to .doc file, or bytes (writes to temp file).
    """
    delete_temp = False
    if isinstance(doc_path_or_bytes, (str, Path)):
        path = Path(doc_path_or_bytes)
        if not path.exists():
            raise FileNotFoundError(f"Document not found: {path}")
    else:
        with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as f:
            f.write(doc_path_or_bytes)
            path = Path(f.name)
        delete_temp = True

    try:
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
    Format: SPEAKER_NAME: at line start, followed by tab-indented content.
    """
    lines = text.split("\n")
    segments = []
    i = 0

    while i < len(lines):
        line = lines[i]
        # Speaker line: not indented (or only spaces), ends with :
        stripped = line.strip()
        if stripped.endswith(":") and not line.startswith("\t"):
            if _is_metadata_header(line):
                i += 1
                # Skip tab-indented content under this header
                while i < len(lines) and (lines[i].startswith("\t") or lines[i].strip() == ""):
                    i += 1
                continue

            speaker = stripped[:-1].strip()
            i += 1
            content = []

            while i < len(lines):
                curr = lines[i]
                # Next speaker: not indented, ends with :
                if curr.strip().endswith(":") and not curr.startswith("\t"):
                    break
                # Content: tab-indented or blank between paragraphs
                if curr.startswith("\t"):
                    content.append(curr.replace("\t", "  ", 1))
                    i += 1
                elif curr.strip() == "":
                    if content and content[-1].strip():
                        content.append("")
                    i += 1
                else:
                    # Unindented line that isn't next speaker - continuation
                    if content or curr.strip():
                        content.append(curr)
                    i += 1

            speech = "\n".join(content).strip()
            if speaker and (speech or not segments):  # Include first speaker even if empty
                segments.append((speaker, speech))

        else:
            i += 1

    return segments
