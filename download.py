#!/usr/bin/env python3
"""
CLI to download Knesset ParliamentInfo OData by entity type.

Usage:
  python download.py list                    # List available entity types
  python download.py download KNS_Person     # Download KNS_Person to data/
  python download.py download --all         # Download all entity types
"""

import argparse
from pathlib import Path

from knesset_client import get_entity_types, fetch_entity

DATA_DIR = Path(__file__).parent / "data"


def list_types():
    types = get_entity_types()
    print(f"Available entity types ({len(types)}):\n")
    for t in types:
        print(f"  {t['name']}")
    return types


def download_one(entity_type: str, out_dir: Path = DATA_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{entity_type}.json"
    print(f"Downloading {entity_type}...")
    records = fetch_entity(entity_type, out_path)
    print(f"  -> {len(records)} records saved to {out_path}")
    return out_path


def download_all(out_dir: Path = DATA_DIR):
    types = get_entity_types()
    print(f"Downloading all {len(types)} entity types to {out_dir}\n")
    for t in types:
        try:
            download_one(t["name"], out_dir)
        except Exception as e:
            print(f"  ERROR {t['name']}: {e}")
    print("\nDone.")


def main():
    parser = argparse.ArgumentParser(description="Download Knesset ParliamentInfo OData")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List available entity types")

    dl = sub.add_parser("download", help="Download entity type(s)")
    dl.add_argument(
        "entity_type",
        nargs="?",
        help="Entity type (e.g. KNS_Person) or --all for all",
    )
    dl.add_argument("--all", action="store_true", help="Download all entity types")
    dl.add_argument(
        "-o", "--output",
        type=Path,
        default=DATA_DIR,
        help="Output directory (default: data/)",
    )

    args = parser.parse_args()

    if args.cmd == "list":
        list_types()
        return

    if args.cmd == "download":
        if args.all:
            download_all(args.output)
        elif args.entity_type:
            download_one(args.entity_type, args.output)
        else:
            parser.error("Provide entity_type or --all")


if __name__ == "__main__":
    main()
