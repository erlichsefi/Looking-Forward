#!/usr/bin/env python3
"""
Streamlit UI: Load CSV, word cloud, filter by documents, add boolean filter column.

Run: streamlit run csv_explorer.py
"""

import re
from pathlib import Path
from typing import Optional

import pandas as pd
import plotly.express as px
from bidi.algorithm import get_display
import streamlit as st
from wordcloud import WordCloud

# Paths to try for Hebrew-supporting fonts (macOS)
HEBREW_FONT_PATHS = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/SFHebrew.ttf",
    "/System/Library/Fonts/Supplemental/Raanana.ttc",
]

# Minimal Hebrew stopwords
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


def find_hebrew_font():
    for p in HEBREW_FONT_PATHS:
        if Path(p).exists():
            return p
    return None


def tokenize(text: str) -> list[str]:
    """Extract words from text (Hebrew + Latin), filter stopwords and short tokens."""
    if pd.isna(text) or not isinstance(text, str):
        return []
    # Keep Hebrew letters, Latin letters, digits; split on rest
    tokens = re.findall(r"[\u0590-\u05FFa-zA-Z0-9]+", str(text))
    return [
        t for t in tokens
        if len(t) > 1 and t.lower() not in STOPWORDS and not t.isdigit()
    ]


def make_wordcloud_text(df: pd.DataFrame) -> str:
    """Build space-joined text for wordcloud from sentence column."""
    if TEXT_COLUMN not in df.columns:
        return ""
    all_words = []
    for val in df[TEXT_COLUMN].dropna():
        all_words.extend(tokenize(val))
    return " ".join(all_words)


def generate_wordcloud(text: str, font_path: Optional[str]):
    """Generate wordcloud image. Uses get_display for correct Hebrew RTL rendering."""
    if not text.strip():
        return None
    # Fix RTL (Hebrew/Arabic) character order so text displays correctly
    display_text = get_display(text)
    kwargs = dict(
        width=800, height=400, background_color="white", max_words=150,
        colormap="viridis", prefer_horizontal=0.7,
    )
    if font_path:
        kwargs["font_path"] = font_path
    wc = WordCloud(**kwargs).generate(display_text)
    return wc.to_image()


def list_csv_files() -> list[Path]:
    """List CSV files in project root and downloads."""
    root = Path(__file__).parent
    found = []
    for d in [root, root / "downloads"]:
        if d.exists():
            found.extend(d.glob("*.csv"))
    return sorted(set(found), key=lambda p: p.name)


st.set_page_config(page_title="CSV Explorer", page_icon="📊", layout="wide")
st.title("📊 CSV Transcript Explorer")

# --- Load CSV ---
csv_files = list_csv_files()
file_options = ["(Upload file)"] + [str(p.relative_to(Path(__file__).parent)) for p in csv_files]

selected = st.selectbox("Select CSV file", file_options, key="csv_select")

df = None
uploaded = st.file_uploader("Or upload a CSV", type=["csv"], key="upload")

if uploaded:
    df = pd.read_csv(uploaded)
    st.session_state["current_csv_path"] = None
elif selected and selected != "(Upload file)":
    path = Path(__file__).parent / selected
    if path.exists():
        df = pd.read_csv(path)
        st.session_state["current_csv_path"] = path

if df is None:
    st.info("Select or upload a CSV to begin.")
    st.stop()

# Ensure we have required columns
if TEXT_COLUMN not in df.columns:
    st.error(f"CSV must have a '{TEXT_COLUMN}' column. Found: {list(df.columns)}")
    st.stop()

has_doc_col = DOC_COLUMN in df.columns

st.success(f"Loaded {len(df)} rows. Columns: {list(df.columns)}")
with st.expander("Preview"):
    st.dataframe(df.head(20), use_container_width=True)

# --- Part 1: Word Cloud ---
st.divider()
st.subheader("☁️ Word Cloud")

font_path = find_hebrew_font()
if not font_path:
    st.caption("No Hebrew font found; Hebrew may display as boxes.")

# Filter by word (documents containing it)
filter_word = st.text_input("Filter by word (only documents containing this word)", key="filter_word")
display_df = df
if filter_word and has_doc_col:
    word_clean = filter_word.strip()
    if word_clean:
        # Rows where sentence contains the word
        mask = df[TEXT_COLUMN].fillna("").str.contains(word_clean, case=False, na=False)
        docs_with_word = df.loc[mask, DOC_COLUMN].dropna().unique().tolist()
        display_df = df[df[DOC_COLUMN].isin(docs_with_word)]
        st.caption(f"Showing {len(display_df)} rows from {len(docs_with_word)} document(s) containing '{word_clean}'.")

cloud_text = make_wordcloud_text(display_df)
img = generate_wordcloud(cloud_text, font_path)
if img:
    st.image(img, use_container_width=True)
else:
    st.caption("No words to display.")

# --- Part 2: Filter & Export ---
st.divider()
st.subheader("🔍 Filter & Export")

# Time series by speaker (require speaker + session_date columns)
has_speaker = SPEAKER_COLUMN in df.columns
has_date = DATE_COLUMN in df.columns
if has_speaker and has_date:
    use_filtered = (
        "filtered_df" in st.session_state
        and "passes_filter" in st.session_state["filtered_df"].columns
    )
    if use_filtered:
        ts_df = st.session_state["filtered_df"]
        agg_df = (
            ts_df[ts_df["passes_filter"]]
            .groupby([DATE_COLUMN, SPEAKER_COLUMN])
            .size()
            .reset_index(name="count")
        )
        st.caption("Time series: count of rows that pass filter, per speaker per date")
    else:
        agg_df = df.groupby([DATE_COLUMN, SPEAKER_COLUMN]).size().reset_index(name="count")
        st.caption("Time series: count of sentences per speaker per date")
    all_speakers = sorted(agg_df[SPEAKER_COLUMN].dropna().unique().tolist(), key=str)
    selected_speakers = st.multiselect(
        "Select speakers to show",
        options=all_speakers,
        default=all_speakers[:10] if len(all_speakers) > 10 else all_speakers,
        key="speaker_filter",
    )
    if selected_speakers:
        plot_df = agg_df[agg_df[SPEAKER_COLUMN].isin(selected_speakers)]
        plot_df[DATE_COLUMN] = pd.to_datetime(plot_df[DATE_COLUMN], errors="coerce")
        plot_df = plot_df.dropna(subset=[DATE_COLUMN]).sort_values(DATE_COLUMN)
        if not plot_df.empty:
            fig = px.line(
                plot_df,
                x=DATE_COLUMN,
                y="count",
                color=SPEAKER_COLUMN,
                title="Sentences per speaker over time",
                markers=True,
            )
            fig.update_layout(height=400, xaxis_title="Date", yaxis_title="Count")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.caption("No data for selected speakers.")
    else:
        st.caption("Select at least one speaker.")
else:
    st.caption("Time series requires 'speaker' and 'session_date' columns.")

st.divider()
col1, col2 = st.columns(2)
with col1:
    must_have = st.text_area(
        "Words that MUST appear (one per line or comma-separated)",
        height=80,
        placeholder="תקציב\nהפחתה",
        key="must_have",
    )
with col2:
    must_not = st.text_area(
        "Words that must NOT appear (one per line or comma-separated)",
        height=80,
        placeholder="להחריג",
        key="must_not",
    )


def parse_word_list(text: str) -> list[str]:
    """Parse user input into list of non-empty words."""
    if not text or not text.strip():
        return []
    words = []
    for line in text.replace(",", "\n").splitlines():
        for w in line.split():
            w = w.strip()
            if w:
                words.append(w)
    return list(dict.fromkeys(words))  # dedup


def row_passes(text: str, must: list[str], must_not: list[str]) -> bool:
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


if st.button("Execute", type="primary"):
    must_list = parse_word_list(must_have)
    must_not_list = parse_word_list(must_not)
    if not must_list and not must_not_list:
        st.warning("Enter at least one word in one of the filter boxes.")
    else:
        mask = df[TEXT_COLUMN].apply(lambda x: row_passes(x, must_list, must_not_list))
        df_out = df.copy()
        df_out["passes_filter"] = mask
        st.session_state["filtered_df"] = df_out
        passed = mask.sum()
        st.success(f"Done. {passed} of {len(df)} rows pass the filter.")

if "filtered_df" in st.session_state:
    df_out = st.session_state["filtered_df"]
    with st.expander("Filtered result preview"):
        st.dataframe(df_out.head(50), use_container_width=True)
    csv_bytes = df_out.to_csv(index=False).encode("utf-8")
    st.download_button(
        "📥 Download CSV with passes_filter column",
        data=csv_bytes,
        file_name="filtered_output.csv",
        mime="text/csv",
        key="download_btn",
    )
