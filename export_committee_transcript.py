#!/usr/bin/env python3
"""
Export all transcripts of one committee to a single CSV.

Usage:
  python export_committee_transcript.py <committee_id_or_name> [-o output.csv]
  python export_committee_transcript.py 2                    # Finance Committee by ID
  python export_committee_transcript.py "ועדת הכספים"       # Finance Committee by name

Output CSV columns: committee, session_date, speaker, sentence, source_doc_id
"""

import argparse
import csv
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import requests

from knesset_client import (
    get_committees,
    get_committee_sessions,
    get_transcripts_for_sessions,
)
from transcript_parser import extract_date_from_transcript, extract_text_from_doc, parse_transcript

# Sentence boundaries: period, question mark, exclamation, newline, Hebrew sof pasuk (׃)
SENTENCE_PATTERN = re.compile(r"[.!?\n׃]+")


def merge_consecutive_speaker_rows(rows: list[tuple]) -> list[tuple]:
    """Merge consecutive rows with the same speaker (same committee, session_date, source_doc_id)."""
    if not rows:
        return []
    merged = []
    current = list(rows[0])
    for r in rows[1:]:
        if r[0] == current[0] and r[1] == current[1] and r[2] == current[2] and r[4] == current[4]:
            # Same committee, session_date, speaker, source_doc_id → merge sentences
            current[3] = f"{current[3]} {r[3]}".strip()
        else:
            merged.append(tuple(current))
            current = list(r)
    merged.append(tuple(current))
    return merged


def split_into_sentences(text: str) -> list[str]:
    """Split text into sentences. Returns non-empty trimmed chunks."""
    if not text or not text.strip():
        return []
    parts = SENTENCE_PATTERN.split(text)
    return [s.strip() for s in parts if s.strip()]


def resolve_committee(committees: list, arg: str) -> Optional[tuple]:
    """Resolve committee by ID or name. Returns (id, name) or None."""
    arg_clean = arg.strip()
    # Try as numeric ID first
    try:
        cid = int(arg_clean)
        for c in committees:
            if c["Id"] == cid:
                return c["Id"], c["Name"]
        return None
    except ValueError:
        pass
    # Try as name (exact or partial)
    for c in committees:
        if c["Name"] == arg_clean or arg_clean in c["Name"]:
            return c["Id"], c["Name"]
    return None


def process_transcript(url: str, download_dir: Path, filename: str) -> tuple[Optional[str], list[tuple[str, str]]]:
    """
    Download transcript, save to download_dir, extract text, parse into (speaker, sentence) pairs.
    Returns (date_from_doc_or_none, rows). Date is ISO YYYY-MM-DD if found in document.
    """
    resp = requests.get(url, stream=True, timeout=60)
    resp.raise_for_status()
    data = resp.content

    download_dir.mkdir(parents=True, exist_ok=True)
    save_path = download_dir / filename
    with open(save_path, "wb") as f:
        f.write(data)

    text = extract_text_from_doc(save_path)
    doc_date = extract_date_from_transcript(text)

    segments = parse_transcript(text)
    rows = []
    for speaker, speech in segments:
        sentences = split_into_sentences(speech)
        if not sentences:
            # Keep segments with no parseable sentences as one row
            if speech.strip():
                rows.append((speaker, speech.strip()))
            elif speaker:
                rows.append((speaker, ""))
        else:
            for sent in sentences:
                rows.append((speaker, sent))
    return doc_date, rows


def _parse_session_date(start: str) -> Optional[datetime]:
    """Parse session StartDate to datetime or None."""
    if not start:
        return None
    try:
        return datetime.fromisoformat(start.replace("Z", "+00:00")[:19])
    except Exception:
        return None


def _filter_docs_by_date_range(
    docs: list,
    session_by_id: dict,
    date_from: Optional[str],
    date_to: Optional[str],
) -> list:
    """Filter docs to sessions within [date_from, date_to] (inclusive). Dates as YYYY-MM-DD."""
    if not date_from and not date_to:
        return docs
    from_dt = datetime.strptime(date_from, "%Y-%m-%d") if date_from else None
    to_dt = datetime.strptime(date_to, "%Y-%m-%d") if date_to else None
    if to_dt:
        to_dt = to_dt.replace(hour=23, minute=59, second=59)
    filtered = []
    for d in docs:
        sid = d.get("CommitteeSessionID")
        session = session_by_id.get(sid, {})
        start = session.get("StartDate", "")
        dt = _parse_session_date(start)
        if dt:
            dt_naive = dt.replace(tzinfo=None) if dt.tzinfo else dt
            if from_dt and dt_naive < from_dt:
                continue
            if to_dt and dt_naive > to_dt:
                continue
        filtered.append(d)
    return filtered


def export_committee(
    committee: str,
    output: Path,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: Optional[int] = None,
    download_dir: Optional[Path] = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> tuple[Path, int]:
    """
    Export committee transcripts to CSV. Returns (output_path, num_rows).
    committee: committee ID (int) or name (str).
    date_from, date_to: optional YYYY-MM-DD strings to filter sessions.
    """
    if download_dir is None:
        download_dir = Path(__file__).parent / "downloads"
    committees = get_committees()
    resolved = resolve_committee(committees, str(committee))
    if not resolved:
        raise ValueError(f"Committee not found: {committee}")
    committee_id, committee_name = resolved

    sessions = get_committee_sessions(committee_id)
    if not sessions:
        raise ValueError("No sessions found.")

    session_ids = [s["Id"] for s in sessions]
    session_by_id = {s["Id"]: s for s in sessions}
    docs = get_transcripts_for_sessions(session_ids)

    def _doc_sort_key(d):
        session = session_by_id.get(d.get("CommitteeSessionID"), {})
        return session.get("StartDate") or ""

    docs = sorted(docs, key=_doc_sort_key, reverse=True)
    docs = _filter_docs_by_date_range(docs, session_by_id, date_from, date_to)

    if limit:
        docs = docs[:limit]

    all_rows = []
    for i, doc in enumerate(docs):
        sid = doc["CommitteeSessionID"]
        session = session_by_id.get(sid, {})
        start = session.get("StartDate", "")
        if start:
            try:
                dt = datetime.fromisoformat(start.replace("Z", "+00:00")[:19])
                session_date = dt.strftime("%Y-%m-%d")
            except Exception:
                session_date = start[:10] if len(start) >= 10 else start
        else:
            session_date = ""

        url = doc.get("FilePath")
        if not url:
            if progress_callback:
                progress_callback(i + 1, len(docs), f"Skipping {doc.get('Id')}: no FilePath")
            continue

        ext = Path(url).suffix or ".doc"
        filename = f"transcript_{doc.get('Id')}{ext}"
        if progress_callback:
            progress_callback(i + 1, len(docs), f"{filename} ({session_date})")
        try:
            doc_date, speaker_sentences = process_transcript(url, download_dir, filename)
            session_date = doc_date or session_date
            for speaker, sentence in speaker_sentences:
                all_rows.append((committee_name, session_date, speaker, sentence, filename))
        except Exception as e:
            if progress_callback:
                progress_callback(i + 1, len(docs), f"ERROR: {e}")
            continue

    all_rows = merge_consecutive_speaker_rows(all_rows)

    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["committee", "session_date", "speaker", "sentence", "source_doc_id"])
        w.writerows(all_rows)

    return output, len(all_rows)


def main():
    parser = argparse.ArgumentParser(
        description="Export committee transcripts to CSV (committee, session_date, speaker, sentence)"
    )
    parser.add_argument(
        "committee",
        help="Committee ID (e.g. 2) or name (e.g. 'ועדת הכספים')",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=Path("committee_transcript.csv"),
        help="Output CSV path (default: committee_transcript.csv)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of transcripts to process (for testing)",
    )
    parser.add_argument(
        "--from-date",
        type=str,
        default=None,
        help="Filter sessions from this date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--to-date",
        type=str,
        default=None,
        help="Filter sessions to this date (YYYY-MM-DD)",
    )
    args = parser.parse_args()

    try:
        out_path, num_rows = export_committee(
            args.committee,
            args.output,
            date_from=args.from_date,
            date_to=args.to_date,
            limit=args.limit,
        )
        print(f"Wrote {num_rows} rows to {out_path}")
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
