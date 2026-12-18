"""Build a deterministic smoke evaluation set from confirmed project knowledge."""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402


def build(project: str, limit: int) -> list[dict]:
    cfg = config.load_project(project)
    rows = []
    seen = set()
    for path in reversed(config.kb_files_for_project(cfg)):
        for raw in config.read_jsonl(path):
            entry = knowledge.normalize_entry(raw)
            if entry.get("status") not in {"confirmed"} or entry.get("visibility") != "public":
                continue
            question = str(entry.get("q") or "").strip()
            if not question or question in seen:
                continue
            seen.add(question)
            rows.append({
                "id": f"{project}-gate-{len(rows) + 1:03d}",
                "project": project,
                "query": question,
                "expected_intent": entry.get("intent") or "other",
                "expected_kb": entry.get("id"),
                "must_include": [],
            })
            if len(rows) >= limit:
                return rows
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    rows = build(args.project, args.limit)
    path = config.eval_file(args.project)
    config.write_jsonl(path, rows)
    print(f"{args.project}: {len(rows)} 条验收样例 -> {path}")


if __name__ == "__main__":
    main()
