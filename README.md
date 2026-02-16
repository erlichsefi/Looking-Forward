# Knesset ParliamentInfo Data Downloader

Downloads data from the [Knesset OData V4 API](https://knesset.gov.il/OdataV4/ParliamentInfo).

## Setup

```bash
pip install -r requirements.txt
```

## Usage

**List available entity types:**
```bash
python download.py list
```

**Download a specific entity (e.g. KNS_Person):**
```bash
python download.py download KNS_Person
```

**Download all entity types:**
```bash
python download.py download --all
```

**Custom output directory:**
```bash
python download.py download KNS_Bill -o ./exports
```

## Committee Transcripts UI (Streamlit)

Browse and download committee protocol transcripts (פרוטוקול ועדה) by committee:

```bash
streamlit run app.py
```

1. Select a committee from the dropdown
2. Choose a transcript from the list (by session date)
3. Click **Download** to fetch the file
4. Click **Save to your computer** to save it locally

## Programmatic Usage

```python
from knesset_client import get_entity_types, fetch_entity, stream_entity

# List entity types
types = get_entity_types()

# Download to file
fetch_entity("KNS_Person", Path("data/KNS_Person.json"))

# Get records in memory
records = fetch_entity("KNS_Committee")

# Stream (memory-efficient for large datasets)
for record in stream_entity("KNS_Bill"):
    process(record)
```
