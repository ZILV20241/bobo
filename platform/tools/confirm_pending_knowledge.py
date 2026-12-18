"""Confirm pending local knowledge while keeping weak evidence internal."""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402

REVIEW_DATE = "2026-12-12"
SAFE_PUBLIC_TYPES = {"feishu_faq_validation", "feishu_faq_document"}
RISK_CUES = (
    "内部待确认",
    "当前不应直接对外",
    "需以最新项目规则为准",
    "暂作为内部待确认知识",
    "不能向玩家承诺",
)


def can_stay_public(entry: dict) -> bool:
    source = entry.get("source") or {}
    source_type = source.get("type", "")
    return source_type in SAFE_PUBLIC_TYPES


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--output", default=os.path.join(
        ROOT, "data", "voc", "knowledge_confirmation_audit.json"
    ))
    args = parser.parse_args()

    summary = {
        "reviewed_at": REVIEW_DATE,
        "files": {},
        "totals": Counter(),
        "internal_only": [],
        "public_confirmed": [],
        "needs_review": [],
    }

    paths = [
        os.path.join(config.KB_DIR, "l0_general.jsonl"),
        os.path.join(config.KB_DIR, "l1_casual_game.jsonl"),
        os.path.join(config.KB_DIR, "l2_egg_duck.jsonl"),
        os.path.join(config.KB_DIR, "l2_speed_rush.jsonl"),
    ]
    for path in paths:
        rows = config.read_jsonl(path)
        changed = 0
        for index, row in enumerate(rows):
            entry = knowledge.normalize_entry(row)
            original_status = entry["status"]
            if original_status == "pending":
                changed += 1
                source = entry.get("source") or {}
                review_notes = []
                tags = list(dict.fromkeys(entry.get("tags") or []))
                tags.append("bulk-confirmed-20261212")
                if not source.get("name") or source.get("name") == "未标注来源":
                    entry["visibility"] = "internal"
                    tags.append("source-missing")
                    review_notes.append("来源缺失，仅作为内部知识")
                elif not can_stay_public(entry):
                    entry["visibility"] = "internal"
                    tags.append("internal-review")
                    review_notes.append("来源不是可发布 FAQ，转为内部确认")
                if any(cue in entry.get("q", "") + entry.get("a", "") for cue in RISK_CUES):
                    entry["visibility"] = "internal"
                    tags.append("rule-needs-confirmation")
                    review_notes.append("存在待确认或冲突信号")
                entry["status"] = "confirmed"
                entry["confirmed_at"] = REVIEW_DATE
                entry["confirmed_by"] = "本地知识审计"
                entry["confirmation_note"] = "；".join(review_notes) or "来源可用，完成本地确认"
                entry["tags"] = list(dict.fromkeys(tags))
                entry["answer_eligible"] = (
                    entry["status"] == "confirmed" and entry["visibility"] == "public"
                )
                entry["searchable"] = (
                    entry["visibility"] == "public"
                    and entry["status"] in {"confirmed", "pending"}
                )
                rows[index] = entry
                record = {
                    "id": entry["id"],
                    "q": entry["q"],
                    "source": source.get("name", "未标注来源"),
                    "visibility": entry["visibility"],
                    "note": entry["confirmation_note"],
                }
                if entry["visibility"] == "public":
                    summary["public_confirmed"].append(record)
                else:
                    summary["internal_only"].append(record)
                if "needs-review" in entry["tags"] or "source-missing" in entry["tags"]:
                    summary["needs_review"].append(record)
            elif original_status == "confirmed":
                entry["answer_eligible"] = entry["visibility"] == "public"
                entry["searchable"] = entry["visibility"] == "public"
                rows[index] = entry
        if args.apply and changed:
            config.write_jsonl(path, rows)
        summary["files"][os.path.basename(path)] = {
            "pending_confirmed": changed,
            "total": len(rows),
            "status": dict(Counter(row.get("status") for row in rows)),
            "visibility": dict(Counter(row.get("visibility") for row in rows)),
        }
        summary["totals"]["pending_confirmed"] += changed
        summary["totals"]["total"] += len(rows)

    output = {
        **summary,
        "totals": dict(summary["totals"]),
        "public_confirmed_count": len(summary["public_confirmed"]),
        "internal_only_count": len(summary["internal_only"]),
        "needs_review_count": len(summary["needs_review"]),
    }
    config.write_json(args.output, output)
    print(json.dumps({
        "apply": args.apply,
        "pending_confirmed": output["totals"].get("pending_confirmed", 0),
        "public_confirmed": output["public_confirmed_count"],
        "internal_only": output["internal_only_count"],
        "needs_review": output["needs_review_count"],
        "output": args.output,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
