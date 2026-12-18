"""Persistent follow-up ledger for promises made to customers."""
from __future__ import annotations

import os
import re
import threading
import uuid
from datetime import datetime, timedelta

from . import config, knowledge

LOCK = threading.RLock()


def _path() -> str:
    return os.path.join(config.DATA_DIR, "followups.jsonl")


def _working_due(base: datetime, days: int) -> datetime:
    current = base
    remaining = max(0, days)
    while remaining:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def infer_due(text: str, base: datetime | None = None) -> str:
    base = base or datetime.now().astimezone()
    match = re.search(r"(\d+)\s*个?\s*工作日", text or "")
    if match:
        return _working_due(base, int(match.group(1))).isoformat(timespec="seconds")
    match = re.search(r"(\d+)\s*小时", text or "")
    if match:
        return (base + timedelta(hours=int(match.group(1)))).isoformat(timespec="seconds")
    match = re.search(r"(\d+)\s*天", text or "")
    if match:
        return (base + timedelta(days=int(match.group(1)))).isoformat(timespec="seconds")
    return _working_due(base, 1).isoformat(timespec="seconds")


def create(payload: dict) -> dict:
    with LOCK:
        rows = config.read_jsonl(_path())
        now = datetime.now().astimezone()
        item = {
            "id": "fu-" + uuid.uuid4().hex[:10],
            "project": str(payload.get("project") or ""),
            "session_id": str(payload.get("session_id") or ""),
            "player_id": str(payload.get("player_id") or ""),
            "customer": str(payload.get("customer") or ""),
            "agent": str(payload.get("agent") or ""),
            "channel": str(payload.get("channel") or ""),
            "content": str(payload.get("content") or "").strip(),
            "due_at": str(payload.get("due_at") or infer_due(payload.get("content", ""))),
            "status": "open",
            "created_at": knowledge.now_iso(),
            "closed_at": "",
            "resolution": "",
        }
        if not item["content"]:
            raise ValueError("回访内容不能为空")
        rows.append(item)
        config.write_jsonl(_path(), rows)
        return item


def list_items(*, project: str = "", status: str = "", session_id: str = "") -> list[dict]:
    rows = config.read_jsonl(_path())
    if project:
        rows = [row for row in rows if row.get("project") == project]
    if status:
        rows = [row for row in rows if row.get("status") == status]
    if session_id:
        rows = [row for row in rows if row.get("session_id") == session_id]
    rows.sort(key=lambda row: (row.get("status") != "open", row.get("due_at", "")))
    return rows


def close(followup_id: str, resolution: str = "") -> dict:
    with LOCK:
        rows = config.read_jsonl(_path())
        for row in rows:
            if row.get("id") != followup_id:
                continue
            row["status"] = "closed"
            row["closed_at"] = knowledge.now_iso()
            row["resolution"] = resolution
            config.write_jsonl(_path(), rows)
            return row
    raise KeyError(f"回访待办不存在: {followup_id}")


def count_open(*, project: str = "", session_id: str = "") -> int:
    return len(list_items(project=project, status="open", session_id=session_id))
