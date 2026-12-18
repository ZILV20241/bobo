"""Read-only aggregation for the draft/sent quality dashboard."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta

from . import config


SYSTEM_TEXT_RE = re.compile(
    r"小助手|对话开始\s*小助手|系统发送|系统消息|系统提示|系统已主动关闭|客户超时未响应"
)


def _read_rows(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.exists(path):
        return rows
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    rows.append(item)
    except OSError:
        return []
    return rows


def _conversation_key(row: dict) -> tuple[str, str, str]:
    return (
        str(row.get("platform") or ""),
        str(row.get("agent") or "未识别坐席"),
        str(row.get("conversation_key") or row.get("id") or ""),
    )


def _sample(row: dict, issue: dict) -> dict:
    return {
        "level": str(issue.get("level") or ""),
        "evidence": str(issue.get("evidence") or "")[:120],
        "draft": str(row.get("draft_excerpt") or "")[:160],
        "issue": str(issue.get("name") or issue.get("id") or "未命名问题")[:80],
    }


def _summarize(rows: list[dict], *, detect_system_text: bool = False) -> dict:
    conversations = set()
    agents = set()
    levels = Counter()
    categories = Counter()
    issue_map: dict[str, dict] = {}
    issue_hits = 0
    system_texts = 0
    for row in rows:
        key = _conversation_key(row)
        conversations.add(key)
        agents.add(key[1])
        text = str(row.get("draft_excerpt") or "")
        if detect_system_text and SYSTEM_TEXT_RE.search(text):
            system_texts += 1
        for issue in row.get("issues") or []:
            if not isinstance(issue, dict):
                continue
            issue_hits += 1
            level = str(issue.get("level") or "").upper()
            name = str(issue.get("name") or issue.get("id") or "未命名问题")
            category = str(issue.get("category") or "其他")
            if level:
                levels[level] += 1
            categories[category] += 1
            item = issue_map.setdefault(
                name,
                {
                    "name": name,
                    "category": category,
                    "hits": 0,
                    "conversations": set(),
                    "levels": Counter(),
                    "samples": [],
                },
            )
            item["hits"] += 1
            item["conversations"].add(key)
            if level:
                item["levels"][level] += 1
            sample = _sample(row, issue)
            if len(item["samples"]) < 3 and sample not in item["samples"]:
                item["samples"].append(sample)
    issues = []
    for item in issue_map.values():
        issues.append(
            {
                "name": item["name"],
                "category": item["category"],
                "hits": item["hits"],
                "conversations": len(item["conversations"]),
                "levels": {k: item["levels"].get(k, 0) for k in ("A", "B", "C")},
                "samples": item["samples"],
            }
        )
    issues.sort(key=lambda item: (-item["hits"], item["name"]))
    return {
        "records": len(rows),
        "issue_hits": issue_hits,
        "conversations": len(conversations),
        "agents": len(agents),
        "levels": {k: levels.get(k, 0) for k in ("A", "B", "C")},
        "categories": [
            {"name": name, "count": count}
            for name, count in categories.most_common(12)
        ],
        "issues": issues,
        "system_text_records": system_texts,
    }


def build_dashboard(day_value: str | None = None, days: int = 7) -> dict:
    days = max(2, min(30, int(days or 7)))
    today = datetime.now().astimezone().date()
    try:
        selected = date.fromisoformat(str(day_value or today.isoformat()))
    except ValueError:
        selected = today
    base = config.DATA_DIR
    draft_rows = [
        row
        for row in _read_rows(os.path.join(base, "draft_qc_events.jsonl"))
        if row.get("message_state") == "draft"
    ]
    sent_rows = [
        row
        for row in _read_rows(os.path.join(base, "realtime_monitor.jsonl"))
        if row.get("message_state") == "sent"
    ]

    def row_day(row: dict) -> str:
        return str(row.get("date") or str(row.get("received_at") or "")[:10])

    day_text = selected.isoformat()
    draft_day = [row for row in draft_rows if row_day(row) == day_text]
    sent_day = [row for row in sent_rows if row_day(row) == day_text]
    start = selected - timedelta(days=days - 1)
    trend = []
    cursor = start
    while cursor <= selected:
        key = cursor.isoformat()
        draft = _summarize([row for row in draft_rows if row_day(row) == key])
        sent = _summarize(
            [row for row in sent_rows if row_day(row) == key],
            detect_system_text=True,
        )
        trend.append(
            {
                "date": key,
                "draft_hits": draft["issue_hits"],
                "draft_records": draft["records"],
                "draft_conversations": draft["conversations"],
                "sent_hits": sent["issue_hits"],
                "sent_records": sent["records"],
                "sent_conversations": sent["conversations"],
            }
        )
        cursor += timedelta(days=1)
    available = sorted(
        {row_day(row) for row in draft_rows + sent_rows if row_day(row)},
        reverse=True,
    )
    return {
        "ok": True,
        "day": day_text,
        "days": days,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "draft": _summarize(draft_day),
        "sent": _summarize(sent_day, detect_system_text=True),
        "trend": trend,
        "available_dates": available[:30],
    }
