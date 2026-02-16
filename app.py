#!/usr/bin/env python3
"""
Unified Knesset Committee Data App.

Run: streamlit run app.py

- Export: Download committee transcripts to CSV (with date filter)
- Speaker Notation: Experiment with transcript parsing logic
- Trends: Explore CSV data (word cloud, time series, filters)
"""

import re
from pathlib import Path
from datetime import datetime
from typing import Optional

import pandas as pd
import plotly.express as px
from bidi.algorithm import get_display
import streamlit as st
from wordcloud import WordCloud

from knesset_client import get_committees
from transcript_parser import parse_transcript, SKIP_HEADERS
from export_committee_transcript import export_committee

# --- csv_explorer constants ---
HEBREW_FONT_PATHS = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/SFHebrew.ttf",
    "/System/Library/Fonts/Supplemental/Raanana.ttc",
]
STOPWORDS = frozenset({
    "את", "של", "על", "ב", "ל", "הוא", "היא", "ו", "כ", "מ", "אין", "יש",
    "זה", "זו", "אלה", "הם", "הן", "אני", "אתה", "אתם", "ה", "א", "ו",
    "the", "and", "or", "is", "are", "was", "were", "be", "been", "to",
    "of", "in", "on", "at", "by", "for", "with", "a", "an",
})
TEXT_COLUMN = "sentence"
DOC_COLUMN = "source_doc_id"
SPEAKER_COLUMN = "speaker"
DATE_COLUMN = "session_date"

PROJECT_ROOT = Path(__file__).parent
DOWNLOAD_DIR = PROJECT_ROOT / "downloads"


st.set_page_config(page_title="Knesset Committee Data", page_icon="📜", layout="wide")

# Sidebar navigation
page = st.sidebar.radio(
    "Page",
    ["Export Data", "Speaker Notation", "Trends"],
    index=0,
)
st.sidebar.caption("Knesset Committee Transcripts & Analysis")


def find_hebrew_font():
    for p in HEBREW_FONT_PATHS:
        if Path(p).exists():
            return p
    return None


# ============== PAGE: Export Data ==============
def render_export_page():
    st.title("⬇️ Export Committee Transcripts")
    st.caption("Select a committee, optionally filter by date range, and export to CSV.")

    @st.cache_data(ttl=3600)
    def load_committees():
        return get_committees()

    committees = load_committees()
    committee_options = {c["Name"]: c["Id"] for c in committees}
    committee_names = sorted(committee_options.keys())

    col1, col2 = st.columns([2, 1])
    with col1:
        selected_name = st.selectbox("Committee (ועדה)", committee_names, key="export_com")
    with col2:
        limit = st.number_input("Limit transcripts (0 = all)", min_value=0, value=0, step=1, key="export_limit")
        if limit == 0:
            limit = None

    st.subheader("📅 Date filter")
    use_date_filter = st.checkbox("Filter by session date range", value=False, key="use_date_filter")
    date_from = None
    date_to = None
    if use_date_filter:
        col_a, col_b = st.columns(2)
        with col_a:
            date_from = st.date_input("From date", value=None, key="date_from")
        with col_b:
            date_to = st.date_input("To date", value=None, key="date_to")
        date_from = date_from.strftime("%Y-%m-%d") if date_from else None
        date_to = date_to.strftime("%Y-%m-%d") if date_to else None

    output_name = f"committee_{committee_options[selected_name]}.csv"
    output_path = DOWNLOAD_DIR / output_name

    if st.button("⬇️ Export to CSV", type="primary", key="export_btn"):
        with st.spinner("Exporting transcripts (this may take a while)..."):
            progress_bar = st.progress(0)
            status_placeholder = st.empty()

            def on_progress(current, total, msg):
                if total > 0:
                    progress_bar.progress(current / total)
                status_placeholder.caption(msg)

            try:
                out_path, num_rows = export_committee(
                    committee_options[selected_name],
                    output_path,
                    date_from=date_from,
                    date_to=date_to,
                    limit=limit,
                    download_dir=DOWNLOAD_DIR,
                    progress_callback=on_progress,
                )
                progress_bar.progress(1.0)
                status_placeholder.empty()
                st.success(f"Exported {num_rows} rows to `{out_path.relative_to(PROJECT_ROOT)}`")
                st.session_state["last_export_path"] = str(out_path)
            except ValueError as e:
                st.error(str(e))


# ============== PAGE: Speaker Notation ==============
def render_speaker_notation_page():
    st.title("🔤 Speaker Notation Playground")
    st.caption("Paste transcript text and see how it gets parsed into speaker segments.")

    with st.expander("ℹ️ Format", expanded=True):
        st.markdown("""
        Parser expects: **SPEAKER_NAME:** at line start, followed by tab-indented content.
        Metadata headers (נכחו, סדר היום, etc.) are skipped.
        """)
        st.code("דובר א:\n\tטקסט כאן...\nדובר ב:\n\tעוד טקסט...", language=None)

    sample = """יושב ראש הוועדה:
	בואו נתחיל את הישיבה.

חבר כנסת פלוני:
	אני מסכים עם הדברים."""

    raw = st.text_area(
        "Paste transcript text",
        value=sample,
        height=200,
        placeholder="Paste Knesset transcript text here...",
        key="notation_text",
    )

    if st.button("Parse", type="primary", key="parse_btn"):
        if not raw.strip():
            st.warning("Enter some text first.")
        else:
            segments = parse_transcript(raw.strip())
            st.success(f"Parsed {len(segments)} speaker segments")
            for i, (speaker, speech) in enumerate(segments):
                with st.expander(f"**{speaker or '(unnamed)'}**", expanded=(i < 3)):
                    st.text(speech if speech else "(no content)")

    st.divider()
    st.subheader("Metadata headers (skipped)")
    st.caption("Lines matching these patterns are treated as metadata, not speakers.")
    st.code(", ".join(sorted(SKIP_HEADERS)))


# ============== PAGE: Trends ==============
def list_csv_files():
    found = []
    for d in [PROJECT_ROOT, DOWNLOAD_DIR]:
        if d.exists():
            found.extend(d.glob("*.csv"))
    return sorted(set(found), key=lambda p: p.name)


def tokenize(text):
    if pd.isna(text) or not isinstance(text, str):
        return []
    tokens = re.findall(r"[\u0590-\u05FFa-zA-Z0-9]+", str(text))
    return [t for t in tokens if len(t) > 1 and t.lower() not in STOPWORDS and not t.isdigit()]


def make_wordcloud_text(df):
    if TEXT_COLUMN not in df.columns:
        return ""
    all_words = []
    for val in df[TEXT_COLUMN].dropna():
        all_words.extend(tokenize(val))
    return " ".join(all_words)


def generate_wordcloud(text, font_path):
    if not text.strip():
        return None
    display_text = get_display(text)
    kwargs = dict(
        width=800, height=400, background_color="white", max_words=150,
        colormap="viridis", prefer_horizontal=0.7,
    )
    if font_path:
        kwargs["font_path"] = font_path
    wc = WordCloud(**kwargs).generate(display_text)
    return wc.to_image()


def parse_word_list(text):
    if not text or not text.strip():
        return []
    words = []
    for line in text.replace(",", "\n").splitlines():
        for w in line.split():
            w = w.strip()
            if w:
                words.append(w)
    return list(dict.fromkeys(words))


def row_passes(text, must, must_not):
    if pd.isna(text):
        return False
    s = str(text).lower()
    for w in must:
        if w.lower() not in s:
            return False
    for w in must_not:
        if w.lower() in s:
            return False
    return True


def render_trends_page():
    st.title("📊 CSV Trends Explorer")
    st.caption("Load exported CSV, view word cloud, time series, and apply filters.")

    csv_files = list_csv_files()
    file_options = ["(Upload file)"] + [str(p.relative_to(PROJECT_ROOT)) if str(p).startswith(str(PROJECT_ROOT)) else p.name for p in csv_files]

    selected = st.selectbox("Select CSV file", file_options, key="trends_csv")
    uploaded = st.file_uploader("Or upload a CSV", type=["csv"], key="trends_upload")

    df = None
    if uploaded:
        df = pd.read_csv(uploaded)
        st.session_state["trends_csv_path"] = None
    elif selected and selected != "(Upload file)":
        path = PROJECT_ROOT / selected
        if not path.exists():
            for p in csv_files:
                if p.name == Path(selected).name or str(p).endswith(selected):
                    path = p
                    break
        if path.exists():
            df = pd.read_csv(path)
            st.session_state["trends_csv_path"] = str(path)

    if df is None:
        st.info("Select or upload a CSV to begin (e.g. from Export Data page).")
        return

    if TEXT_COLUMN not in df.columns:
        st.error(f"CSV must have a '{TEXT_COLUMN}' column. Found: {list(df.columns)}")
        return

    has_doc_col = DOC_COLUMN in df.columns

    st.success(f"Loaded {len(df)} rows. Columns: {list(df.columns)}")
    with st.expander("Preview"):
        st.dataframe(df.head(20), use_container_width=True)

    st.divider()
    st.subheader("☁️ Word Cloud")
    font_path = find_hebrew_font()
    if not font_path:
        st.caption("No Hebrew font found; Hebrew may display as boxes.")
    filter_word = st.text_input("Filter by word (only docs containing)", key="trends_filter_word")
    display_df = df
    if filter_word and has_doc_col:
        word_clean = filter_word.strip()
        if word_clean:
            mask = df[TEXT_COLUMN].fillna("").str.contains(word_clean, case=False, na=False)
            docs_with_word = df.loc[mask, DOC_COLUMN].dropna().unique().tolist()
            display_df = df[df[DOC_COLUMN].isin(docs_with_word)]
            st.caption(f"Showing {len(display_df)} rows from {len(docs_with_word)} document(s).")
    cloud_text = make_wordcloud_text(display_df)
    img = generate_wordcloud(cloud_text, font_path)
    if img:
        st.image(img, use_container_width=True)
    else:
        st.caption("No words to display.")

    st.divider()
    st.subheader("📈 Time Series by Speaker")
    has_speaker = SPEAKER_COLUMN in df.columns
    has_date = DATE_COLUMN in df.columns
    if has_speaker and has_date:
        fd = st.session_state.get("filtered_df")
        use_filtered = fd is not None and isinstance(fd, pd.DataFrame) and "passes_filter" in fd.columns
        if use_filtered:
            ts_df = st.session_state["filtered_df"]
            agg_df = ts_df[ts_df["passes_filter"]].groupby([DATE_COLUMN, SPEAKER_COLUMN]).size().reset_index(name="count")
            st.caption("Count of rows that pass filter, per speaker per date")
        else:
            agg_df = df.groupby([DATE_COLUMN, SPEAKER_COLUMN]).size().reset_index(name="count")
            st.caption("Count of sentences per speaker per date")
        all_speakers = sorted(agg_df[SPEAKER_COLUMN].dropna().unique().tolist(), key=str)
        selected_speakers = st.multiselect(
            "Speakers to show",
            all_speakers,
            default=all_speakers[:10] if len(all_speakers) > 10 else all_speakers,
            key="trends_speakers",
        )
        if selected_speakers:
            plot_df = agg_df[agg_df[SPEAKER_COLUMN].isin(selected_speakers)].copy()
            plot_df[DATE_COLUMN] = pd.to_datetime(plot_df[DATE_COLUMN], errors="coerce")
            plot_df = plot_df.dropna(subset=[DATE_COLUMN]).sort_values(DATE_COLUMN)
            if not plot_df.empty:
                fig = px.line(plot_df, x=DATE_COLUMN, y="count", color=SPEAKER_COLUMN, title="Sentences per speaker over time", markers=True)
                fig.update_layout(height=400, xaxis_title="Date", yaxis_title="Count")
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.caption("No data for selected speakers.")
    else:
        st.caption("Time series requires 'speaker' and 'session_date' columns.")

    st.divider()
    st.subheader("🔍 Filter & Export")
    col1, col2 = st.columns(2)
    with col1:
        must_have = st.text_area("Words that MUST appear", height=60, placeholder="תקציב\nהפחתה", key="trends_must")
    with col2:
        must_not = st.text_area("Words that must NOT appear", height=60, placeholder="להחריג", key="trends_mustnot")
    if st.button("Execute filter", type="primary", key="trends_execute"):
        must_list = parse_word_list(must_have)
        must_not_list = parse_word_list(must_not)
        if not must_list and not must_not_list:
            st.warning("Enter at least one word.")
        else:
            mask = df[TEXT_COLUMN].apply(lambda x: row_passes(x, must_list, must_not_list))
            df_out = df.copy()
            df_out["passes_filter"] = mask
            st.session_state["filtered_df"] = df_out
            st.success(f"{mask.sum()} of {len(df)} rows pass the filter.")
            st.rerun()

    if "filtered_df" in st.session_state:
        df_out = st.session_state["filtered_df"]
        with st.expander("Filtered result preview"):
            st.dataframe(df_out.head(50), use_container_width=True)
        st.download_button(
            "📥 Download filtered CSV",
            data=df_out.to_csv(index=False).encode("utf-8"),
            file_name="filtered_output.csv",
            mime="text/csv",
            key="trends_download",
        )


# ============== Router ==============
if page == "Export Data":
    render_export_page()
elif page == "Speaker Notation":
    render_speaker_notation_page()
else:
    render_trends_page()
