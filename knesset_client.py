"""Knesset OData V4 API client."""

import json
import requests
from pathlib import Path
from typing import Iterator, Optional

BASE_URL = "https://knesset.gov.il/OdataV4/ParliamentInfo"
PAGE_SIZE = 1000


def get_entity_types() -> list[dict]:
    """Fetch available entity sets from the API."""
    resp = requests.get(BASE_URL)
    resp.raise_for_status()
    data = resp.json()
    return [{"name": v["name"], "url": v["url"]} for v in data.get("value", [])]


def fetch_entity(entity_type: str, output_path: Optional[Path] = None) -> list[dict]:
    """
    Download all records for an entity type using OData pagination.
    Uses $top and @odata.nextLink for server-driven pagination.
    """
    url = f"{BASE_URL}/{entity_type}"
    all_records = []
    page = 0

    while url:
        params = {"$top": PAGE_SIZE} if "?" not in url else {}
        # Append to existing params if URL already has query string
        if "?" in url:
            resp = requests.get(url)
        else:
            resp = requests.get(url, params=params)

        resp.raise_for_status()
        data = resp.json()

        records = data.get("value", [])
        all_records.extend(records)
        page += 1

        url = data.get("@odata.nextLink", "")
        if url and not url.startswith("http"):
            url = f"https://knesset.gov.il{url}" if url.startswith("/") else f"{BASE_URL}/{entity_type}{url}"

    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(all_records, f, ensure_ascii=False, indent=2)

    return all_records


def stream_entity(entity_type: str) -> Iterator[dict]:
    """Stream records for an entity type (memory-efficient)."""
    url = f"{BASE_URL}/{entity_type}"
    params = {"$top": PAGE_SIZE}

    while url:
        if "?" in url:
            resp = requests.get(url)
        else:
            resp = requests.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()

        for record in data.get("value", []):
            yield record

        url = data.get("@odata.nextLink", "")
        if url and not url.startswith("http"):
            url = f"https://knesset.gov.il{url}" if url.startswith("/") else f"{BASE_URL}/{entity_type}{url}"


# --- Committee transcripts ---

def _paginate_all(entity_type: str, filt: Optional[str] = None) -> list[dict]:
    """Fetch all records with optional $filter."""
    url = f"{BASE_URL}/{entity_type}"
    params = {"$top": PAGE_SIZE}
    if filt:
        params["$filter"] = filt
    all_records = []
    while url:
        if "?" in url:
            resp = requests.get(url)
        else:
            resp = requests.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        all_records.extend(data.get("value", []))
        url = data.get("@odata.nextLink", "")
        if url and not url.startswith("http"):
            url = f"https://knesset.gov.il{url}" if url.startswith("/") else f"{BASE_URL}/{entity_type}{url}"
    return all_records


def get_committees() -> list[dict]:
    """Get all committees."""
    return _paginate_all("KNS_Committee")


def get_committee_sessions(committee_id: int) -> list[dict]:
    """Get all sessions for a committee."""
    return _paginate_all("KNS_CommitteeSession", f"CommitteeID eq {committee_id}")


def get_transcripts_for_sessions(session_ids: list[int], chunk_size: int = 100) -> list[dict]:
    """Get transcript documents for given committee session IDs."""
    if not session_ids:
        return []
    all_docs = []
    for i in range(0, len(session_ids), chunk_size):
        chunk = session_ids[i : i + chunk_size]
        ids_str = ",".join(str(s) for s in chunk)
        filt = f"CommitteeSessionID in ({ids_str})"
        all_docs.extend(_paginate_all("KNS_DocumentCommitteeSession", filt))
    return all_docs


def download_file(url: str, save_path: Path) -> Path:
    """Download file from URL to save_path."""
    resp = requests.get(url, stream=True)
    resp.raise_for_status()
    save_path.parent.mkdir(parents=True, exist_ok=True)
    with open(save_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
    return save_path
