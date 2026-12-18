"""Import reviewed weekly findings as confirmed internal knowledge."""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402


DEFAULT_FILE = os.path.join(
    ROOT, "data", "voc", "new_knowledge_20261206_20261212.json"
)
REQUIRED_TAGS = {"weekly-learning-20261212", "internal-review"}


def load_entries(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as handle:
        rows = json.load(handle)
    if not isinstance(rows, list):
        raise ValueError("周知识文件必须是 JSON 数组")
    return rows


def validate_entry(row: dict) -> dict:
    entry = dict(row)
    project = str(entry.get("project") or "").strip()
    if not project:
        raise ValueError(f"知识条目缺少 project: {entry.get('id', '')}")
    if entry.get("status") != "confirmed":
        raise ValueError(f"周知识必须已确认: {entry.get('id', '')}")
    if entry.get("visibility") != "internal":
        raise ValueError(f"周知识必须仅内部可见: {entry.get('id', '')}")
    if not REQUIRED_TAGS.issubset(set(entry.get("tags") or [])):
        raise ValueError(f"周知识缺少内部审计标签: {entry.get('id', '')}")
    entry.pop("project", None)
    return entry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default=DEFAULT_FILE)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    rows = load_entries(args.file)
    results = []
    for row in rows:
        project = str(row.get("project") or "").strip()
        entry = validate_entry(row)
        cfg = config.load_project(project)
        current = knowledge.normalize_entry(entry)
        existing = {
            item.get("id"): item
            for path in config.kb_files_for_project(cfg)
            for item in config.read_jsonl(path)
        }.get(current["id"])
        action = "update" if existing else "create"
        if args.apply:
            written = knowledge.upsert_entry(cfg, entry)
            action = "updated" if not written["created"] else "created"
        results.append({
            "project": project,
            "id": current["id"],
            "action": action,
            "status": current["status"],
            "visibility": current["visibility"],
            "answer_eligible": current["answer_eligible"],
        })

    print(json.dumps({
        "apply": args.apply,
        "count": len(results),
        "entries": results,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
