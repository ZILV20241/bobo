"""知识条目规范、来源库和本地管理操作。"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timedelta, timezone

from . import config

VALID_STATUS = {"confirmed", "pending", "draft", "archived"}
VALID_VISIBILITY = {"public", "internal"}
STATUS_WEIGHT = {"confirmed": 2, "pending": 1, "draft": 0, "archived": -1}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def slug_id(text: str, prefix: str = "kb") -> str:
    digest = hashlib.sha1((text or "").strip().encode("utf-8")).hexdigest()[:10]
    return f"{prefix}-{digest}"


def normalize_source(value) -> dict:
    if isinstance(value, dict):
        source = dict(value)
    elif value:
        source = {"type": "manual", "name": str(value)}
    else:
        source = {"type": "manual", "name": "未标注来源"}
    source.setdefault("type", "manual")
    source.setdefault("name", "未标注来源")
    source.setdefault("locator", "")
    source.setdefault("url", "")
    return source


def _parse_iso(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CST)
    return parsed.astimezone(CST)


def governance_state(entry: dict, now: datetime | None = None) -> str:
    current = now or datetime.now(CST)
    if entry.get("status") == "archived" or entry.get("superseded_by"):
        return "superseded"
    effective = _parse_iso(entry.get("effective_at") or "")
    expires = _parse_iso(entry.get("expires_at") or "")
    if effective is not None and effective > current:
        return "not_yet_effective"
    if expires is not None and expires <= current:
        return "expired"
    return "active"


def normalize_entry(row: dict, *, default_scope: str = "l2") -> dict:
    entry = dict(row)
    entry["scope"] = str(entry.get("scope") or default_scope)
    entry["intent"] = str(entry.get("intent") or "other")
    entry["q"] = str(entry.get("q") or "").strip()
    entry["a"] = str(entry.get("a") or "").strip()
    entry["id"] = str(entry.get("id") or slug_id(entry["q"] or entry["a"]))
    keywords = entry.get("keywords") or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in re.split(r"[,，;；\s]+", keywords) if k.strip()]
    entry["keywords"] = list(dict.fromkeys(str(k).strip() for k in keywords if str(k).strip()))

    status = str(entry.get("status") or "confirmed").lower()
    entry["status"] = status if status in VALID_STATUS else "draft"
    visibility = str(entry.get("visibility") or "public").lower()
    entry["visibility"] = visibility if visibility in VALID_VISIBILITY else "internal"
    entry["source"] = normalize_source(entry.get("source"))
    entry.setdefault("source_id", "")
    entry.setdefault("owner", "")
    entry.setdefault("tags", [])
    entry.setdefault("updated_at", "")
    entry.setdefault("version", 1)
    entry["owner"] = str(entry.get("owner") or "").strip()
    entry["applicable_scope"] = str(
        entry.get("applicable_scope") or entry.get("scope") or ""
    ).strip()
    entry["effective_at"] = str(entry.get("effective_at") or "").strip()
    entry["expires_at"] = str(entry.get("expires_at") or "").strip()
    entry["supersedes"] = str(entry.get("supersedes") or "").strip()
    entry["superseded_by"] = str(entry.get("superseded_by") or "").strip()
    entry["conflict_key"] = str(entry.get("conflict_key") or "").strip()
    state = governance_state(entry)
    entry["governance_state"] = state
    entry["expired"] = state == "expired"
    entry["answer_eligible"] = (
        entry["status"] == "confirmed"
        and entry["visibility"] == "public"
        and state == "active"
    )
    entry["searchable"] = (
        entry["visibility"] == "public"
        and entry["status"] in {"confirmed", "pending"}
        and state == "active"
    )
    return entry


def resolve_conflicts(entries: list[dict], now: datetime | None = None) -> list[dict]:
    """Choose one active winner for entries explicitly sharing a conflict key."""
    normalized = [normalize_entry(dict(entry), default_scope=str(entry.get("scope") or "l2")) for entry in entries]
    groups: dict[str, list[dict]] = {}
    for entry in normalized:
        if entry.get("governance_state") == "active" and entry.get("conflict_key"):
            groups.setdefault(entry["conflict_key"], []).append(entry)
    for items in groups.values():
        if len(items) <= 1:
            continue
        winner = max(
            items,
            key=lambda item: (
                1 if item.get("status") == "confirmed" else 0,
                int(item.get("version") or 1),
                _parse_iso(item.get("updated_at") or "") or datetime.min.replace(tzinfo=CST),
            ),
        )
        for item in items:
            if item is winner:
                continue
            item["superseded_by"] = winner["id"]
            item["governance_state"] = "superseded"
            item["searchable"] = False
            item["answer_eligible"] = False
    return normalized


def public_answerable(entry: dict) -> bool:
    return bool(entry.get("answer_eligible"))


def pending_public(entry: dict) -> bool:
    return entry.get("visibility") == "public" and entry.get("status") == "pending"


def entry_file(cfg: dict, scope: str) -> str:
    if scope == "l0":
        return os.path.join(config.KB_DIR, "l0_general.jsonl")
    if scope.startswith("l1:"):
        industry = scope.split(":", 1)[1]
        return os.path.join(config.KB_DIR, f"l1_{industry}.jsonl")
    return os.path.join(config.KB_DIR, f"l2_{cfg['id']}.jsonl")


def source_files(project_id: str) -> list[str]:
    files = [
        os.path.join(config.KB_SOURCE_DIR, "_shared.jsonl"),
        os.path.join(config.KB_SOURCE_DIR, f"{project_id}.jsonl"),
    ]
    return [path for path in files if os.path.exists(path)]


def read_sources(project_id: str) -> list[dict]:
    rows = []
    seen = set()
    for path in source_files(project_id):
        for row in config.read_jsonl(path):
            rid = str(row.get("id") or "")
            if not rid or rid in seen:
                continue
            seen.add(rid)
            item = dict(row)
            item.setdefault("project", project_id)
            item.setdefault("kind", "document_section")
            item.setdefault("status", "draft")
            item.setdefault("visibility", "internal")
            item.setdefault("title", "")
            item.setdefault("text", "")
            item.setdefault("path", [])
            item.setdefault("source", normalize_source(""))
            item.setdefault("fields", {})
            rows.append(item)
    return rows


def catalog(
    cfg: dict,
    entries: list[dict],
    *,
    query: str = "",
    scope: str = "",
    status: str = "",
    visibility: str = "",
    kind: str = "",
) -> dict:
    q = (query or "").strip().lower()

    def matches(text: str) -> bool:
        return not q or q in (text or "").lower()

    entry_rows = []
    for raw in entries:
        entry = normalize_entry(raw)
        if scope and entry["scope"] != scope:
            continue
        if status and entry["status"] != status:
            continue
        if visibility and entry["visibility"] != visibility:
            continue
        haystack = " ".join(
            [
                entry["id"],
                entry["q"],
                entry["a"],
                entry["intent"],
                " ".join(entry["keywords"]),
                entry["source"].get("name", ""),
            ]
        )
        if kind not in ("", "entry") or not matches(haystack):
            continue
        row = dict(entry)
        row["kind"] = "entry"
        entry_rows.append(row)

    source_rows = []
    if kind in ("", "source"):
        for raw in read_sources(cfg["id"]):
            if status and raw.get("status") != status:
                continue
            if visibility and raw.get("visibility") != visibility:
                continue
            haystack = " ".join(
                [
                    str(raw.get("id", "")),
                    str(raw.get("title", "")),
                    str(raw.get("text", "")),
                    " ".join(str(v) for v in raw.get("path", [])),
                    str(raw.get("source", {}).get("name", "")),
                ]
            )
            if not matches(haystack):
                continue
            source_rows.append(raw)

    status_counts = {key: 0 for key in ("confirmed", "pending", "draft", "archived")}
    governance_counts: dict[str, int] = {}
    scope_counts: dict[str, int] = {}
    for raw in entries:
        entry = normalize_entry(raw)
        status_counts[entry["status"]] = status_counts.get(entry["status"], 0) + 1
        scope_counts[entry["scope"]] = scope_counts.get(entry["scope"], 0) + 1
        governance_counts[entry["governance_state"]] = governance_counts.get(entry["governance_state"], 0) + 1

    entry_rows.sort(
        key=lambda row: (
            -STATUS_WEIGHT.get(row["status"], -1),
            {"l2": 0, "l1": 1, "l0": 2}.get(row["scope"], 3),
            row["q"],
        )
    )
    source_rows.sort(key=lambda row: (str(row.get("path", [])), str(row.get("title", ""))))
    return {
        "project": cfg["id"],
        "project_name": cfg["name"],
        "stats": {
            "entries": len(entries),
            "status": status_counts,
            "scope": scope_counts,
            "sources": len(read_sources(cfg["id"])),
            "governance": governance_counts,
        },
        "entries": entry_rows,
        "sources": source_rows,
    }


def upsert_entry(cfg: dict, payload: dict) -> dict:
    entry = normalize_entry(payload)
    if not entry["q"] or not entry["a"]:
        raise ValueError("知识条目的问题和答案不能为空")
    path = entry_file(cfg, entry["scope"])
    rows = config.read_jsonl(path)
    entry["updated_at"] = now_iso()
    replaced = False
    for index, row in enumerate(rows):
        if str(row.get("id")) == entry["id"]:
            entry["version"] = int(row.get("version") or 1) + 1
            entry["created_at"] = row.get("created_at") or entry["updated_at"]
            rows[index] = entry
            replaced = True
            break
    if not replaced:
        entry["version"] = int(entry.get("version") or 1)
        entry["created_at"] = entry.get("created_at") or entry["updated_at"]
        rows.append(entry)
    if entry.get("conflict_key") and entry.get("status") == "confirmed":
        rows = [normalize_entry(row) for row in rows]
        for index, row in enumerate(rows):
            if (
                row["id"] != entry["id"]
                and row.get("conflict_key") == entry["conflict_key"]
                and row.get("status") in {"confirmed", "pending"}
            ):
                row["superseded_by"] = entry["id"]
                row["status"] = "archived"
                row["updated_at"] = entry["updated_at"]
                row["version"] = int(row.get("version") or 1) + 1
                rows[index] = normalize_entry(row)
        entry = next((row for row in rows if row["id"] == entry["id"]), entry)
    entry["supersedes"] = entry.get("supersedes") or ""
    config.write_jsonl(path, rows)
    return {"entry": entry, "created": not replaced, "file": path}


def update_entry(cfg: dict, entry_id: str, patch: dict) -> dict:
    allowed = {
        "status",
        "visibility",
        "owner",
        "tags",
        "source",
        "updated_at",
        "version",
        "applicable_scope",
        "effective_at",
        "expires_at",
        "supersedes",
        "superseded_by",
        "conflict_key",
    }
    clean = {key: value for key, value in patch.items() if key in allowed}
    if "status" in clean and clean["status"] not in VALID_STATUS:
        raise ValueError("无效的知识状态")
    if "visibility" in clean and clean["visibility"] not in VALID_VISIBILITY:
        raise ValueError("无效的知识可见性")
    for path in config.kb_files_for_project(cfg):
        rows = config.read_jsonl(path)
        for index, row in enumerate(rows):
            if str(row.get("id")) != entry_id:
                continue
            merged = dict(row)
            merged.update(clean)
            merged["updated_at"] = now_iso()
            merged["version"] = int(row.get("version") or 1) + 1
            merged = normalize_entry(merged, default_scope=str(row.get("scope") or "l2"))
            rows[index] = merged
            config.write_jsonl(path, rows)
            return {"entry": merged, "file": path}
    raise KeyError(f"知识条目不存在: {entry_id}")


def learning_eligibility(case: dict) -> tuple[bool, list[str]]:
    """Only successful, confirmed cases may create a supervisor-review candidate."""
    reasons = []
    resolved = case.get("resolved")
    if resolved is None:
        resolved = str(case.get("resolution") or "").lower() in {
            "resolved",
            "solved",
            "已解决",
        }
    if not resolved:
        reasons.append("会话未确认解决")
    satisfaction = str(case.get("satisfaction") or "").strip().lower()
    if satisfaction not in {"满意", "satisfied", "positive", "非常满意"}:
        reasons.append("缺少正常或满意评价")
    repeat_count = case.get("repeat_count")
    repeat_contact = case.get("repeat_contact")
    if repeat_contact is True or (repeat_count is not None and int(repeat_count or 0) > 0):
        reasons.append("存在重复进线")
    qa_confirmed = case.get("qa_confirmed")
    qa_status = str(case.get("qa_status") or "").lower()
    if not (qa_confirmed is True or qa_status in {"confirmed", "passed", "qualified", "已确认"}):
        reasons.append("回复正确性未经质检确认")
    return (not reasons, reasons)


def learning_candidate(case: dict) -> dict | None:
    eligible, _reasons = learning_eligibility(case)
    if not eligible:
        return None
    question = str(case.get("question") or case.get("q") or "").strip()
    answer = str(case.get("answer") or case.get("a") or "").strip()
    if not question or not answer:
        return None
    return normalize_entry(
        {
            "id": slug_id(f"{case.get('project')}|{question}", prefix="cand"),
            "scope": f"l2:{case.get('project')}" if case.get("project") else "l2",
            "intent": case.get("intent") or "other",
            "q": question,
            "a": answer,
            "keywords": case.get("keywords") or [],
            "status": "draft",
            "visibility": "internal",
            "owner": "待主管确认",
            "source": {
                "type": "session_candidate",
                "name": case.get("session_id") or "成功会话候选",
                "locator": case.get("session_id") or "",
            },
            "effective_at": "",
            "expires_at": case.get("expires_at") or "",
        },
        default_scope="l2",
    )
