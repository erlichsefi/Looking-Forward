#!/usr/bin/env python3
"""
Streamlit UI to browse and download Knesset committee transcripts.

Run: streamlit run app.py
"""

import streamlit as st
from pathlib import Path
from datetime import datetime
import requests

from knesset_client import (
    get_committees,
    get_committee_sessions,
    get_transcripts_for_sessions,
)
from transcript_parser import extract_text_from_doc, parse_transcript

DOWNLOAD_DIR = Path(__file__).parent / "downloads"

st.set_page_config(page_title="Knesset Committee Transcripts", page_icon="📜")
st.title("📜 Knesset Committee Transcripts")
st.caption("Select a committee, pick a transcript, parse speaker segments, and download.")

# Load committees (cached)
@st.cache_data(ttl=3600)
def load_committees():
    return get_committees()

committees = load_committees()
committee_options = {c["Name"]: c["Id"] for c in committees}
committee_names = sorted(committee_options.keys())

selected_name = st.selectbox(
    "Select Committee (ועדה)",
    options=committee_names,
    index=0,
)

committee_id = committee_options[selected_name]

# Load sessions and transcripts for selected committee
@st.cache_data(ttl=600)
def load_transcripts(com_id: int):
    sessions = get_committee_sessions(com_id)
    if not sessions:
        return [], []
    session_ids = [s["Id"] for s in sessions]
    session_by_id = {s["Id"]: s for s in sessions}
    docs = get_transcripts_for_sessions(session_ids)
    return docs, session_by_id

with st.spinner("Loading transcripts..."):
    transcripts, session_by_id = load_transcripts(committee_id)

if not transcripts:
    st.info(f"No transcripts found for {selected_name}.")
    st.stop()

# Build display rows
rows = []
for doc in transcripts:
    sid = doc["CommitteeSessionID"]
    session = session_by_id.get(sid, {})
    start = session.get("StartDate", "")
    if start:
        try:
            dt = datetime.fromisoformat(start.replace("Z", "+00:00")[:19])
            start = dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            pass
    ext = Path(doc.get("FilePath", "")).suffix or ".doc"
    rows.append({
        "doc_id": doc["Id"],
        "session_id": sid,
        "session_date": start,
        "url": doc["FilePath"],
        "filename": f"transcript_{doc['Id']}{ext}",
    })

st.subheader(f"Transcripts ({len(rows)} total)")

options = [
    f"{r['session_date']} — Protocol #{r['doc_id']}"
    for r in rows
]
selected_idx = st.selectbox(
    "Choose a transcript",
    range(len(options)),
    format_func=lambda i: options[i],
    key=f"transcript_sel_{committee_id}",
)

if selected_idx is not None:
    row = rows[selected_idx]
    st.write(f"**Session date:** {row['session_date']} | **Document ID:** {row['doc_id']}")

    if "parsed_transcript" in st.session_state:
        cached_id, _, _, _ = st.session_state["parsed_transcript"]
        if cached_id != row["doc_id"]:
            if "parsed_transcript" in st.session_state:
                del st.session_state["parsed_transcript"]

    if st.button("⬇️ Download & Parse", type="primary", key="dl_btn"):
        with st.spinner("Downloading and parsing transcript..."):
            try:
                resp = requests.get(row["url"], stream=True)
                resp.raise_for_status()
                data = resp.content
                DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
                save_path = DOWNLOAD_DIR / row["filename"]
                with open(save_path, "wb") as f:
                    f.write(data)
                # Parse the file we just saved (guarantees we parse the downloaded doc)
                text = extract_text_from_doc(save_path)
                segments = parse_transcript(text)
                st.session_state["parsed_transcript"] = (
                    row["doc_id"],
                    segments,
                    data,
                    row["filename"],
                )
                st.success(f"Parsed {len(segments)} speaker segments")
                st.rerun()
            except Exception as e:
                st.error(f"Failed: {e}")
                import traceback
                st.code(traceback.format_exc())

    if "parsed_transcript" in st.session_state:
        cached_id, segments, data, fname = st.session_state["parsed_transcript"]
        if cached_id == row["doc_id"]:
            st.divider()
            st.subheader("📋 Speaker segments")
            st.caption(f"Parsed from: {fname} (Document ID {cached_id})")

            # Show segments in expandable blocks (first 5 expanded as preview)
            for i, (speaker, speech) in enumerate(segments):
                with st.expander(f"{speaker}", expanded=(i < 5)):
                    if speech:
                        st.text_area("", value=speech, height=150, disabled=True, key=f"seg_{cached_id}_{i}")
                    else:
                        st.caption("(no text)")

            st.divider()
            st.download_button(
                "💾 Save original .doc file",
                data=data,
                file_name=fname,
                mime="application/octet-stream",
                key="save_btn",
            )
