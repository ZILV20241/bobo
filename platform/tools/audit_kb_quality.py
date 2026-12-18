"""Audit imported knowledge for duplicates and unsafe public eligibility."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from difflib import SequenceMatcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config, knowledge  # noqa: E402

RISKY_PUBLIC = [
    "身份证", "手机号", "密码", "total_rmb", "数数", "后台", "工单链接",
    "查询记录", "充值总额", "累充", "内部", "项目组", "提单",
]


def norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text or "").lower()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--threshold", type=float, default=0.86)
    parser.add_argument("--output")
    args = parser.parse_args()
    path = os.path.join(config.KB_DIR, f"l2_{args.project}.jsonl")
    rows = [knowledge.normalize_entry(row) for row in config.read_jsonl(path)]
    source_rows = config.read_jsonl(
        os.path.join(config.KB_SOURCE_DIR, f"{args.project}.jsonl")
    )
    source_ids = [str(row.get("id") or "") for row in source_rows]
    duplicate_source_ids = sorted({
        source_id for source_id in source_ids if source_id and source_ids.count(source_id) > 1
    })
    empty_sources = [
        {"id": row.get("id"), "title": row.get("title")}
        for row in source_rows
        if not str(row.get("title") or "").strip() or not str(row.get("text") or "").strip()
    ]
    near_duplicates = []
    for index, left in enumerate(rows):
        left_q = norm(left.get("q", ""))
        for right in rows[index + 1:]:
            right_q = norm(right.get("q", ""))
            if not left_q or not right_q:
                continue
            ratio = SequenceMatcher(None, left_q, right_q).ratio()
            if ratio >= args.threshold:
                near_duplicates.append({
                    "left": {"id": left.get("id"), "q": left.get("q")},
                    "right": {"id": right.get("id"), "q": right.get("q")},
                    "ratio": round(ratio, 3),
                })
    near_duplicates.sort(key=lambda row: -row["ratio"])
    public_risks = [
        {
            "id": row.get("id"),
            "q": row.get("q"),
            "status": row.get("status"),
            "visibility": row.get("visibility"),
            "hits": [word for word in RISKY_PUBLIC if word in row.get("q", "") + row.get("a", "")],
        }
        for row in rows
        if row.get("visibility") == "public"
        and row.get("status") in {"confirmed", "pending"}
        and any(word in row.get("q", "") + row.get("a", "") for word in RISKY_PUBLIC)
    ]
    result = {
        "project": args.project,
        "entries": len(rows),
        "status": dict(Counter(row.get("status") for row in rows)),
        "visibility": dict(Counter(row.get("visibility") for row in rows)),
        "short_answers": [
            {"id": row.get("id"), "q": row.get("q"), "a": row.get("a")}
            for row in rows
            if len(str(row.get("a") or "").strip()) < 5
        ],
        "near_duplicates": near_duplicates[:100],
        "public_internal_risk": public_risks[:100],
        "sources": {
            "count": len(source_rows),
            "duplicate_ids": duplicate_source_ids,
            "empty": empty_sources[:100],
        },
    }
    if args.output:
        config.write_json(args.output, result)
    print(json.dumps({
        "project": args.project,
        "entries": len(rows),
        "status": result["status"],
        "visibility": result["visibility"],
        "short_answers": len(result["short_answers"]),
        "near_duplicates": len(result["near_duplicates"]),
        "public_internal_risk": len(result["public_internal_risk"]),
        "sources": len(source_rows),
        "duplicate_source_ids": len(duplicate_source_ids),
        "empty_sources": len(empty_sources),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
