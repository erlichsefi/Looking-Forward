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
from typing import Optional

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
    args = parser.parse_args()

    print("Loading committees...")
    committees = get_committees()
    resolved = resolve_committee(committees, args.committee)
    if not resolved:
        print(f"Committee not found: {args.committee}", file=sys.stderr)
        sys.exit(1)
    committee_id, committee_name = resolved
    print(f"Committee: {committee_name} (ID {committee_id})")

    print("Loading sessions and transcripts...")
    sessions = get_committee_sessions(committee_id)
    if not sessions:
        print("No sessions found.", file=sys.stderr)
        sys.exit(1)

    session_ids = [s["Id"] for s in sessions]
    session_by_id = {s["Id"]: s for s in sessions}
    docs = get_transcripts_for_sessions(session_ids)
    print(f"Found {len(docs)} transcript document(s) across {len(sessions)} session(s).")

    # Sort by session date descending (most recent first)
    def _doc_sort_key(d):
        session = session_by_id.get(d.get("CommitteeSessionID"), {})
        start = session.get("StartDate") or ""
        return start  # ISO format sorts correctly

    docs = sorted(docs, key=_doc_sort_key, reverse=True)

    if args.limit:
        docs = docs[: args.limit]
        print(f"Processing {len(docs)} most recent transcript(s) (--limit).")

    download_dir = Path(__file__).parent / "downloads"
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
            print(f"  Skipping doc {doc.get('Id')}: no FilePath")
            continue

        ext = Path(url).suffix or ".doc"
        filename = f"transcript_{doc.get('Id')}{ext}"
        print(f"  [{i + 1}/{len(docs)}] {filename} (session {session_date})...")
        try:
            doc_date, speaker_sentences = process_transcript(url, download_dir, filename)
            session_date = doc_date or session_date
            for speaker, sentence in speaker_sentences:
                all_rows.append((committee_name, session_date, speaker, sentence, filename))
        except Exception as e:
            print(f"    ERROR: {e}")
            continue

    all_rows = merge_consecutive_speaker_rows(all_rows)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["committee", "session_date", "speaker", "sentence", "source_doc_id"])
        w.writerows(all_rows)

    print(f"\nWrote {len(all_rows)} rows to {args.output}")


if __name__ == "__main__":
    main()
