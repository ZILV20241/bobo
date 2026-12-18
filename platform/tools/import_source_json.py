"""Merge a JSON source array into one project's internal source store without duplicates."""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--sources", required=True)
    args = parser.parse_args()

    source_path = os.path.join(config.KB_SOURCE_DIR, f"{args.project}.jsonl")
    existing = config.read_jsonl(source_path)
    incoming = config.read_json(args.sources) if hasattr(config, "read_json") else None
    if incoming is None:
        with open(args.sources, "r", encoding="utf-8") as handle:
            incoming = json.load(handle)
    if not isinstance(incoming, list):
        raise ValueError("source input must be a JSON array")

    existing_ids = {str(row.get("id") or "") for row in existing}
    added = 0
    skipped = 0
    for row in incoming:
        source_id = str(row.get("id") or "").strip()
        if not source_id:
            raise ValueError("every source must have an id")
        if row.get("project") != args.project:
            raise ValueError(
                f"source {source_id} belongs to {row.get('project')!r}, "
                f"not {args.project!r}"
            )
        if not str(row.get("text") or "").strip():
            raise ValueError(f"source {source_id} has no text")
        if source_id in existing_ids:
            skipped += 1
            continue
        existing.append(row)
        existing_ids.add(source_id)
        added += 1

    config.write_jsonl(source_path, existing)
    print(json.dumps({
        "project": args.project,
        "added": added,
        "skipped_existing": skipped,
        "source_total": len(existing),
        "output": source_path,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
