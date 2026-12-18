"""Daily reception type analysis built from read-only Qiyu / UDesk exports."""
from __future__ import annotations

import csv
import glob
import json
import math
import os
import re
import threading
from collections import Counter, defaultdict
from datetime import datetime

from . import config

_LOCK = threading.RLock()
_CACHE: dict = {"signature": (), "rows": []}

_UNCLASSIFIED = "未分类"
_UNKNOWN_AGENT = "未识别"
_CAPTURE_NOTES_FILE = "reception_capture_notes.json"
_PROJECTS = {
    "超能下蛋鸭": ("超能下蛋鸭", "疯狂下蛋鸭"),
    "一路狂飙": ("一路狂飙",),
}
_PROJECT_ORDER = tuple(_PROJECTS)
_UDESK_CATEGORY_COLUMNS = (
    "业务收集分类",
    "咨询分类",
    "业务分类",
    "主题",
    "分类",
)


def _qiyu_files() -> list[str]:
    return sorted(glob.glob(os.path.join(config.VOC_DIR, "qiyu_*_all.json")))


def _udesk_files() -> list[str]:
    return sorted(glob.glob(os.path.join(config.VOC_DIR, "udesk_*_all.csv")))


def _signature() -> tuple:
    paths = [*_qiyu_files(), *_udesk_files()]
    return tuple(
        (
            path,
            os.path.getmtime(path) if os.path.exists(path) else 0,
            os.path.getsize(path) if os.path.exists(path) else 0,
        )
        for path in paths
    )


def _clean(value) -> str:
    return str(value or "").strip()


def _satisfaction_value(raw) -> str:
    """Map a platform satisfaction label to positive/negative/neutral/unrated."""
    value = _clean(raw)
    if value in {"", "--", "未评价", "未选择"}:
        return ""
    if value in {"满意", "满意评价", "好评"}:
        return "positive"
    if value in {"不满意", "差评", "非常不满意"}:
        return "negative"
    if value in {"一般", "中评"}:
        return "neutral"
    if "不满意" in value or "差评" in value:
        return "negative"
    if "满意" in value:
        return "positive"
    if "一般" in value:
        return "neutral"
    return ""


def _to_seconds(value) -> float | None:
    """Parse a positive response duration into seconds.

    Zero usually means "no response sample" in platform exports, so it is
    deliberately treated as missing instead of dragging averages down.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    text = _clean(value).replace("：", ":")
    if not text or text in {"--", "-", "无"}:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        number = float(text)
        return number if number > 0 else None
    if ":" in text:
        parts = text.split(":")
        if len(parts) in {2, 3}:
            try:
                numbers = [float(part) for part in parts]
            except ValueError:
                return None
            if len(numbers) == 3:
                seconds = numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
            else:
                seconds = numbers[0] * 60 + numbers[1]
            return seconds if math.isfinite(seconds) and seconds > 0 else None
    total = 0.0
    matched = False
    for pattern, multiplier in (
        (r"(\d+(?:\.\d+)?)\s*(?:小时|时|h)", 3600),
        (r"(\d+(?:\.\d+)?)\s*(?:分钟|分|m)", 60),
        (r"(\d+(?:\.\d+)?)\s*(?:秒钟|秒|s)", 1),
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            matched = True
            total += float(match.group(1)) * multiplier
    return total if matched and math.isfinite(total) and total > 0 else None


def _first_seconds(raw: dict, keys: tuple[str, ...]) -> float | None:
    for key in keys:
        parsed = _to_seconds(raw.get(key))
        if parsed is not None:
            return parsed
    return None


def _split_path(raw: str) -> list[str]:
    text = _clean(raw)
    if not text or text in {"--", "-", "无", "未分类"}:
        return []
    text = re.sub(r"\s*[/＞>|→]\s*", "/", text)
    return [part.strip() for part in text.split("/") if part.strip()]


def _project_of(parts: list[str], raw: str = "") -> str:
    joined = "/".join(parts) if parts else raw
    for name, aliases in _PROJECTS.items():
        if any(alias in joined for alias in aliases):
            return name
    return ""


def _parse_qiyu_time(value: str, year: int) -> datetime | None:
    match = re.match(r"(\d{2})-(\d{2})\s+(\d{2}):(\d{2})", _clean(value))
    if not match:
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})", _clean(value))
        if not match:
            return None
        try:
            return datetime(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
                int(match.group(4)),
                int(match.group(5)),
            )
        except ValueError:
            return None
    month, day, hour, minute = map(int, match.groups())
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError:
        return None


def _parse_udesk_time(value: str) -> datetime | None:
    text = _clean(value)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _load_rows() -> list[dict]:
    signature = _signature()
    with _LOCK:
        if _CACHE["signature"] == signature:
            return list(_CACHE["rows"])
        rows: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for path in _qiyu_files():
            year_match = re.search(r"qiyu_(\d{4})", os.path.basename(path))
            year = int(year_match.group(1)) if year_match else datetime.now().year
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    raw_rows = json.load(handle)
            except (OSError, json.JSONDecodeError):
                continue
            for raw in raw_rows if isinstance(raw_rows, list) else []:
                sid = _clean(raw.get("sid"))
                if not sid or ("qiyu", sid) in seen:
                    continue
                occurred = _parse_qiyu_time(
                    raw.get("start") or raw.get("entry_time") or "",
                    year,
                )
                if not occurred:
                    continue
                seen.add(("qiyu", sid))
                category = _clean(raw.get("category"))
                parts = _split_path(category)
                valid_text = _clean(raw.get("valid"))
                project = _project_of(parts, category)
                if not project:
                    continue
                # Reception volume means customer-initiated new sessions.
                # Related/reopened sessions (beginer=2/relatedSessionType=3)
                # and zero-visitor-message rows are session records, not a
                # new reception, so they must not inflate employee totals.
                if "customer_initiated" in raw:
                    if not raw.get("customer_initiated"):
                        continue
                elif "visitor_msgs" in raw:
                    try:
                        if int(raw.get("visitor_msgs") or 0) <= 0:
                            continue
                    except (TypeError, ValueError):
                        continue
                rows.append(
                    {
                        "platform": "qiyu",
                        "session_id": sid,
                        "date": occurred.date().isoformat(),
                        "hour": occurred.strftime("%Y-%m-%d %H"),
                        "occurred_at": occurred.isoformat(timespec="minutes"),
                        "valid": (
                            bool(raw.get("effective"))
                            if "effective" in raw
                            else valid_text != "无效会话"
                        ),
                        "valid_raw": valid_text,
                        "category": category,
                        "parts": parts,
                        "project": project,
                        "agent": _clean(raw.get("agent")),
                        "satisfaction": _satisfaction_value(raw.get("satisfaction")),
                        "first_response_sec": _first_seconds(
                            raw,
                            (
                                "first_response_sec",
                                "first_response_time",
                                "response_time",
                            ),
                        ),
                        "avg_response_sec": _first_seconds(
                            raw,
                            (
                                "avg_response_sec",
                                "average_response_time",
                                "avg_response_time",
                            ),
                        ),
                    }
                )
        for path in _udesk_files():
            try:
                with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                    raw_rows = list(csv.DictReader(handle))
            except OSError:
                continue
            for raw in raw_rows:
                sid = _clean(raw.get("对话ID"))
                if not sid or ("udesk", sid) in seen:
                    continue
                occurred = _parse_udesk_time(raw.get("对话开始时间") or "")
                if not occurred:
                    continue
                seen.add(("udesk", sid))
                category = ""
                for column in _UDESK_CATEGORY_COLUMNS:
                    if _clean(raw.get(column)):
                        category = _clean(raw.get(column))
                        break
                parts = _split_path(category)
                project = _project_of(parts, category)
                if not project:
                    plugin = _clean(raw.get("来源插件"))
                    for name, aliases in _PROJECTS.items():
                        if any(alias in plugin for alias in aliases):
                            project = name
                            break
                if not project:
                    continue
                if "对话客户消息数" in raw and _clean(raw.get("对话客户消息数")):
                    try:
                        if int(float(raw.get("对话客户消息数"))) <= 0:
                            continue
                    except (TypeError, ValueError):
                        pass
                rows.append(
                    {
                        "platform": "udesk",
                        "session_id": sid,
                        "date": occurred.date().isoformat(),
                        "hour": occurred.strftime("%Y-%m-%d %H"),
                        "occurred_at": occurred.isoformat(timespec="minutes"),
                        "valid": True,
                        "valid_raw": _clean(raw.get("对话结束方式")),
                        "category": category,
                        "parts": parts,
                        "project": project,
                        "agent": _clean(raw.get("客服")),
                        "satisfaction": _satisfaction_value(
                            raw.get("满意度-服务评价")
                        ),
                        "first_response_sec": _first_seconds(
                            raw,
                            ("首次响应时间(时分秒)", "首次响应时间"),
                        ),
                        "avg_response_sec": _first_seconds(
                            raw,
                            ("平均响应时长(秒)", "平均响应时长"),
                        ),
                    }
                )
        rows.sort(key=lambda row: (row["date"], row["platform"], row["session_id"]))
        _CACHE["signature"] = signature
        _CACHE["rows"] = rows
        return list(rows)


def _label(parts: list[str]) -> str:
    return " / ".join(parts) if parts else _UNCLASSIFIED


def _response_stats(items: list[dict]) -> dict:
    """Average only valid sessions that actually contain a response sample."""
    valid_items = [item for item in items if item.get("valid")]
    first_values = [
        float(item["first_response_sec"])
        for item in valid_items
        if item.get("first_response_sec") is not None
    ]
    avg_values = [
        float(item["avg_response_sec"])
        for item in valid_items
        if item.get("avg_response_sec") is not None
    ]
    return {
        "first_response_avg_sec": (
            round(sum(first_values) / len(first_values), 1)
            if first_values
            else None
        ),
        "first_response_samples": len(first_values),
        "avg_response_avg_sec": (
            round(sum(avg_values) / len(avg_values), 1) if avg_values else None
        ),
        "avg_response_samples": len(avg_values),
    }


def _capture_notes() -> list[dict]:
    path = os.path.join(config.VOC_DIR, _CAPTURE_NOTES_FILE)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, dict):
        return []
    notes = []
    for date, note in raw.items():
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)) or not isinstance(note, dict):
            continue
        item = {"date": str(date)}
        for key in ("captured_at", "qiyu_captured_at", "udesk_captured_at", "note"):
            value = _clean(note.get(key))
            if value:
                item[key] = value
        notes.append(item)
    return sorted(notes, key=lambda item: item["date"])


def _normalize_hour(value: str) -> str:
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2})[ T](\d{2})(?::00)?",
        _clean(value),
    )
    if not match:
        return ""
    hour = int(match.group(2))
    if not 0 <= hour <= 23:
        return ""
    return f"{match.group(1)} {hour:02d}"


def analyze(
    start: str = "",
    end: str = "",
    platform: str = "all",
    project: str = "all",
    only_valid: bool = False,
    hour: str = "",
) -> dict:
    rows = _load_rows()
    dates = sorted({row["date"] for row in rows})
    if not dates:
        return {
            "ok": True,
            "range": {"start": "", "end": ""},
            "available": {"start": "", "end": "", "dates": []},
            "totals": {
                "sessions": 0,
                "valid": 0,
                "invalid": 0,
                "categories": 0,
                "unclassified": 0,
                "avg_daily": 0,
                "top_category": None,
            },
            "by_category": [],
            "by_l1": [],
            "by_l2": [],
            "by_platform": [],
            "by_project": [],
            "by_agent": [],
            "project_options": [],
            "hour_options": [],
            "hour_filter": "",
            "daily": [],
            "sources": [],
            "capture_notes": [],
            "methodology": (
                "接待量按客户主动发起的新会话统计：七鱼排除关联/重复会话与无客户消息会话，"
                "UD排除无客户消息会话；按平台会话ID去重。"
            ),
        }
    if not end:
        end = dates[-1]
    if not start:
        start = end
    if start > end:
        start, end = end, start

    platform = (platform or "all").strip().lower()
    hour = _normalize_hour(hour)
    filtered = [row for row in rows if start <= row["date"] <= end]
    if platform in {"qiyu", "udesk"}:
        filtered = [row for row in filtered if row["platform"] == platform]
    if only_valid:
        filtered = [row for row in filtered if row["valid"]]
    project_options = [
        {"name": name, "count": count}
        for name, count in Counter(row["project"] for row in filtered).most_common()
    ]
    if project and project != "all":
        filtered = [row for row in filtered if row["project"] == project]

    hour_counter = Counter(row["hour"] for row in filtered)
    hour_options = [
        {
            "value": key,
            "label": f"{key}:00-{int(key[-2:]) + 1:02d}:00",
            "count": count,
        }
        for key, count in sorted(hour_counter.items())
    ]
    if hour and hour in hour_counter:
        filtered = [row for row in filtered if row["hour"] == hour]
    else:
        hour = ""

    total = len(filtered)
    valid_total = sum(1 for row in filtered if row["valid"])

    def share(count: int) -> float:
        return round(count / total * 100, 1) if total else 0.0

    label_counter: Counter = Counter()
    parts_by_label: dict[str, list[str]] = {}
    for row in filtered:
        label = _label(row["parts"])
        label_counter[label] += 1
        parts_by_label.setdefault(label, row["parts"] or [_UNCLASSIFIED])

    by_category = [
        {
            "name": label,
            "parts": parts_by_label[label],
            "count": count,
            "share": share(count),
        }
        for label, count in label_counter.most_common()
    ]
    l1_counter = Counter(
        row["parts"][0] if row["parts"] else _UNCLASSIFIED for row in filtered
    )
    l2_counter = Counter(
        " / ".join(row["parts"][:2]) if row["parts"] else _UNCLASSIFIED
        for row in filtered
    )
    by_l1 = [
        {"name": name, "count": count, "share": share(count)}
        for name, count in l1_counter.most_common()
    ]
    by_l2 = [
        {"name": name, "count": count, "share": share(count)}
        for name, count in l2_counter.most_common()
    ]

    platform_counter = Counter(row["platform"] for row in filtered)
    project_counter = Counter(row["project"] for row in filtered)
    by_platform = [
        {"platform": name, "count": count, "share": share(count)}
        for name, count in platform_counter.most_common()
    ]
    by_project = [
        {"name": name, "count": count, "share": share(count)}
        for name, count in project_counter.most_common()
    ]

    agent_groups: dict[str, list[dict]] = defaultdict(list)
    for row in filtered:
        agent_groups[row.get("agent") or _UNKNOWN_AGENT].append(row)
    by_agent = []
    for agent, items in agent_groups.items():
        agent_valid = sum(1 for row in items if row["valid"])
        response = _response_stats(items)
        agent_projects = Counter(row["project"] for row in items)
        by_agent.append(
            {
                "agent": agent,
                "sessions": len(items),
                "valid": agent_valid,
                "invalid": len(items) - agent_valid,
                "share": share(len(items)),
                **response,
                "by_project": [
                    {"name": name, "count": count}
                    for name, count in agent_projects.most_common()
                ],
            }
        )
    by_agent.sort(
        key=lambda item: (
            item["agent"] == _UNKNOWN_AGENT,
            -item["sessions"],
            item["agent"],
        )
    )

    total_response = _response_stats(filtered)

    day_groups: dict[str, list[dict]] = defaultdict(list)
    for row in filtered:
        day_groups[row["date"]].append(row)
    daily = []
    for day in sorted(day_groups):
        items = day_groups[day]
        day_total = len(items)
        day_valid = sum(1 for row in items if row["valid"])
        day_counter = Counter(_label(row["parts"]) for row in items)
        day_response = _response_stats(items)
        top = [
            {
                "name": name,
                "count": count,
                "share": round(count / day_total * 100, 1) if day_total else 0.0,
            }
            for name, count in day_counter.most_common(8)
        ]
        daily.append(
            {
                "date": day,
                "total": day_total,
                "valid": day_valid,
                "types": len(day_counter),
                "top": top,
                "first_response_avg_sec": day_response["first_response_avg_sec"],
                "avg_response_avg_sec": day_response["avg_response_avg_sec"],
            }
        )

    top_named = next(
        (item for item in by_category if item["name"] != _UNCLASSIFIED),
        by_category[0] if by_category else None,
    )
    return {
        "ok": True,
        "range": {"start": start, "end": end},
        "available": {"start": dates[0], "end": dates[-1], "dates": dates},
        "totals": {
            "sessions": total,
            "valid": valid_total,
            "invalid": total - valid_total,
            "categories": len(label_counter),
            "unclassified": label_counter.get(_UNCLASSIFIED, 0),
            "avg_daily": round(total / len(daily), 1) if daily else 0,
            "top_category": top_named,
            **total_response,
        },
        "by_category": by_category[:40],
        "by_l1": by_l1[:30],
        "by_l2": by_l2[:40],
        "by_platform": by_platform,
        "by_project": by_project,
        "by_agent": by_agent,
        "project_options": project_options,
        "hour_options": hour_options,
        "hour_filter": hour,
        "daily": daily,
        "sources": [os.path.basename(path) for path in (*_qiyu_files(), *_udesk_files())],
        "capture_notes": [
            note for note in _capture_notes() if start <= note["date"] <= end
        ],
        "methodology": (
            "接待量按客户主动发起的新会话统计：七鱼排除关联/重复会话与无客户消息会话，"
            "UD排除无客户消息会话；按平台会话ID去重。"
        ),
    }


def _board_stats(items: list[dict]) -> dict:
    response = _response_stats(items)
    satisfied = sum(1 for row in items if row.get("satisfaction") == "positive")
    rated = sum(
        1
        for row in items
        if row.get("satisfaction") in {"positive", "negative", "neutral"}
    )
    receptions = len(items)
    return {
        "receptions": receptions,
        "first_response_avg_sec": response["first_response_avg_sec"],
        "first_response_samples": response["first_response_samples"],
        "avg_response_avg_sec": response["avg_response_avg_sec"],
        "avg_response_samples": response["avg_response_samples"],
        "satisfied": satisfied,
        "rated": rated,
        "absolute_satisfaction": (
            round(satisfied / receptions * 100, 1) if receptions else None
        ),
        "relative_satisfaction": (
            round(satisfied / rated * 100, 1) if rated else None
        ),
    }


def agent_board(
    start: str = "",
    end: str = "",
    platform: str = "all",
    project: str = "all",
    only_valid: bool = False,
    hour: str = "",
) -> dict:
    """Per-agent, per-business reception board for the two configured projects.

    接待量、首响、均响沿用 reception_analysis 的接待口径；绝对满意度 = 满意数 /
    接待量（未评价、一般、不满意均不计为满意）。
    """
    rows = _load_rows()
    dates = sorted({row["date"] for row in rows})
    if not dates:
        return {
            "ok": True,
            "range": {"start": "", "end": ""},
            "available": {"start": "", "end": "", "dates": []},
            "totals": _board_stats([]),
            "by_project": [],
            "udesk_satisfaction_coverage": "missing",
            "sources": [],
            "methodology": (
                "接待量=客户主动发起的新会话（七鱼排除关联/重复与无客户消息会话，"
                "UD排除无客户消息会话，按会话ID去重）。"
                "首响=有效会话的首次回复耗时均值；均响=有效会话的平均回复耗时均值。"
                "绝对满意度=满意评价数÷接待量×100%（未评价、一般、不满意均不计为满意）。"
            ),
        }
    if not end:
        end = dates[-1]
    if not start:
        start = end
    if start > end:
        start, end = end, start
    filtered = [row for row in rows if start <= row["date"] <= end]
    platform = (platform or "all").strip().lower()
    hour = _normalize_hour(hour)
    if platform in {"qiyu", "udesk"}:
        filtered = [row for row in filtered if row["platform"] == platform]
    if only_valid:
        filtered = [row for row in filtered if row["valid"]]
    if project and project != "all":
        filtered = [row for row in filtered if row["project"] == project]
    if hour:
        filtered = [row for row in filtered if row["hour"] == hour]

    udesk_rows = [row for row in filtered if row["platform"] == "udesk"]
    if not udesk_rows:
        udesk_coverage = "none"
    else:
        udesk_rated = sum(1 for row in udesk_rows if row.get("satisfaction"))
        udesk_coverage = (
            "full"
            if udesk_rated == len(udesk_rows)
            else ("partial" if udesk_rated else "missing")
        )

    by_project = []
    project_names = [
        name
        for name in _PROJECT_ORDER
        if (not project or project == "all" or name == project)
    ]
    for name in project_names:
        items = [row for row in filtered if row["project"] == name]
        agent_groups: dict[str, list[dict]] = defaultdict(list)
        for row in items:
            agent_groups[row.get("agent") or _UNKNOWN_AGENT].append(row)
        agents = []
        for agent, agent_items in agent_groups.items():
            agents.append({"agent": agent, **_board_stats(agent_items)})
        agents.sort(
            key=lambda item: (
                item["agent"] == _UNKNOWN_AGENT,
                -item["receptions"],
                item["agent"],
            )
        )
        platform_counter = Counter(row["platform"] for row in items)
        by_project.append(
            {
                "name": name,
                "stats": _board_stats(items),
                "platforms": [
                    {"platform": platform, "count": count}
                    for platform, count in platform_counter.most_common()
                ],
                "agents": agents,
            }
        )

    return {
        "ok": True,
        "range": {"start": start, "end": end},
        "available": {"start": dates[0], "end": dates[-1], "dates": dates},
        "totals": _board_stats(filtered),
        "by_project": by_project,
        "udesk_satisfaction_coverage": udesk_coverage,
        "sources": [
            os.path.basename(path) for path in (*_qiyu_files(), *_udesk_files())
        ],
        "methodology": (
            "接待量=客户主动发起的新会话（七鱼排除关联/重复与无客户消息会话，"
            "UD排除无客户消息会话，按会话ID去重）。"
            "首响=有效会话的首次回复耗时均值；均响=有效会话的平均回复耗时均值。"
            "绝对满意度=满意评价数÷接待量×100%（未评价、一般、不满意均不计为满意）。"
        ),
    }
