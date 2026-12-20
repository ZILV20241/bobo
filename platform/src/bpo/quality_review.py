"""Internal QC review, employee appeal, and formal result ledger.

Raw realtime monitor findings are AI leads, never formal deductions. Only a
quality reviewer's decision creates a confirmed result. Employees see confirmed
results and can appeal them without depending on the client organization.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta

from . import config

LOCK = threading.RLock()

STATUS_LABELS = {
    "pending": "待质检复核",
    "confirmed": "质检确认",
    "dismissed": "误报/不成立",
    "appealed": "申诉处理中",
    "appeal_rejected": "申诉驳回（维持）",
    "appeal_accepted": "申诉通过（撤销）",
}

FORMAL_STATUSES = {
    "confirmed",
    "appealed",
    "appeal_rejected",
    "appeal_accepted",
}

DEDUCTIONS = {"A": 100, "B": 40, "C": 20}


def _now() -> datetime:
    return datetime.now().astimezone()


def _events_path() -> str:
    return os.path.join(config.DATA_DIR, "realtime_monitor.jsonl")


def _decisions_path() -> str:
    return os.path.join(config.DATA_DIR, "quality_review_decisions.jsonl")


def _parse_time(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _version_tuple(value) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(value or "").split(".") if part)
    except ValueError:
        return ()


def _finding_key(event_id: str, issue: dict, index: int) -> str:
    raw = "|".join(
        (
            event_id,
            str(index),
            str(issue.get("id") or ""),
            str(issue.get("evidence") or ""),
            str(issue.get("message") or ""),
        )
    )
    return "qr-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _read_decisions() -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for row in config.read_jsonl(_decisions_path()):
        key = str(row.get("finding_key") or "")
        if key:
            latest[key] = row
    return latest


def _append_decision(record: dict) -> None:
    os.makedirs(os.path.dirname(_decisions_path()), exist_ok=True)
    with open(_decisions_path(), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _base_findings(days: int = 14, window=None) -> list[dict]:
    cutoff = window[0] if window else _now() - timedelta(days=max(1, int(days)))
    rows = config.read_jsonl(_events_path())
    decisions = _read_decisions()
    findings = []
    for row in rows:
        if str(row.get("message_state") or "sent").lower() != "sent":
            continue
        received = _parse_time(row.get("received_at"))
        if received is None or received < cutoff or (window and received >= window[1]):
            continue
        event_id = str(row.get("id") or "").strip()
        if not event_id:
            continue
        for index, issue in enumerate(row.get("issues") or []):
            ai_level = str(issue.get("level") or "").upper()
            if ai_level not in {"A", "B", "C"}:
                continue
            # The first v0.8.25 engine is the first one with guarded context
            # evidence. Legacy judgments stay out of formal review.
            if _version_tuple(
                row.get("extension_version")
            ) < (0, 8, 25):
                continue
            key = _finding_key(event_id, issue, index)
            decision = decisions.get(key) or {}
            status = str(decision.get("status") or "pending")
            final_level = str(decision.get("final_level") or "")
            if status in {"confirmed", "appealed", "appeal_rejected"}:
                final_level = final_level or ai_level
            elif status in {"pending", "dismissed", "appeal_accepted"}:
                final_level = ""
            findings.append({
                "finding_key": key,
                "event_id": event_id,
                "received_at": str(row.get("received_at") or ""),
                "platform": str(row.get("platform") or ""),
                "project": str(row.get("project") or ""),
                "conversation_key": str(row.get("conversation_key") or ""),
                "agent": str(row.get("agent") or "未识别坐席"),
                "agent_id": str(row.get("agent_id") or ""),
                "extension_version": str(row.get("extension_version") or ""),
                "message_excerpt": str(row.get("draft_excerpt") or "")[:600],
                "issue_id": str(issue.get("id") or ""),
                "issue_name": str(issue.get("name") or "质检规则命中"),
                "category": str(issue.get("category") or "其他"),
                "ai_level": ai_level,
                "final_level": final_level,
                "evidence": str(issue.get("evidence") or "")[:300],
                "issue_message": str(issue.get("message") or "")[:600],
                "replacement": str(issue.get("replacement") or "")[:300],
                "status": status,
                "status_label": STATUS_LABELS.get(status, status),
                "reviewer": str(decision.get("reviewer") or ""),
                "review_note": str(decision.get("review_note") or ""),
                "decided_at": str(decision.get("updated_at") or ""),
                "appeal_reason": str(decision.get("appeal_reason") or ""),
                "appeal_submitted_at": str(
                    decision.get("appeal_submitted_at") or ""
                ),
                "appeal_resolution": str(
                    decision.get("appeal_resolution") or ""
                ),
                "appeal_resolution_note": str(
                    decision.get("appeal_resolution_note") or ""
                ),
                "appeal_resolved_by": str(
                    decision.get("appeal_resolved_by") or ""
                ),
                "appeal_resolved_at": str(
                    decision.get("appeal_resolved_at") or ""
                ),
                "deduction": (
                    DEDUCTIONS.get(final_level, 0)
                    if status in {"confirmed", "appealed", "appeal_rejected"}
                    else 0
                ),
                "needs_identity": str(row.get("agent") or "") in {
                    "",
                    "未识别坐席",
                },
                "decision_history": list(decision.get("history") or []),
            })
    findings.extend(_metric_findings(days=days, window=window))
    return findings


def _metric_findings(days: int = 14, window=None) -> list[dict]:
    """Turn authoritative response-time metrics into critical B candidates."""
    cutoff = window[0] if window else _now() - timedelta(days=max(1, int(days)))
    rows = config.read_jsonl(
        os.path.join(config.DATA_DIR, "agent_metrics.jsonl")
    )
    groups: dict[tuple[str, str, str], dict] = {}
    for row in rows:
        if str(row.get("type") or "") != "response":
            continue
        if _version_tuple(row.get("extension_version")) < (0, 8, 25):
            continue
        observed = _parse_time(row.get("observed_at"))
        if observed is None or observed < cutoff or (window and observed >= window[1]):
            continue
        conversation = str(row.get("conversation_key") or "")
        if not conversation or conversation.startswith("local-"):
            continue
        agent = str(row.get("agent") or "").strip()
        if not agent or agent == "未识别坐席":
            continue
        try:
            duration = float(row.get("duration_sec") or 0)
        except (TypeError, ValueError):
            continue
        if duration <= 0:
            continue
        key = (str(row.get("platform") or ""), conversation, agent)
        group = groups.setdefault(
            key,
            {
                "agent_id": str(row.get("agent_id") or ""),
                "extension_version": str(row.get("extension_version") or ""),
                "durations": [],
                "first_duration": 0.0,
                "last_seen": observed,
            },
        )
        group["durations"].append(duration)
        if row.get("is_first") and duration > group["first_duration"]:
            group["first_duration"] = duration
        if observed > group["last_seen"]:
            group["last_seen"] = observed
    decisions = _read_decisions()
    findings = []
    for (platform, conversation, agent), group in groups.items():
        durations = group["durations"]
        average = sum(durations) / len(durations)
        first = group["first_duration"]
        if first <= 600 and average <= 600:
            continue
        raw = f"metric:response-severe|{platform}|{conversation}|{agent}"
        key = "qr-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
        decision = decisions.get(key) or {}
        status = str(decision.get("status") or "pending")
        final_level = (
            str(decision.get("final_level") or "B")
            if status in {"confirmed", "appealed", "appeal_rejected"}
            else ""
        )
        findings.append({
            "finding_key": key,
            "event_id": f"metric:{platform}:{conversation}:{agent}",
            "received_at": group["last_seen"].isoformat(timespec="seconds"),
            "platform": platform,
            "project": "",
            "conversation_key": conversation,
            "agent": agent,
            "agent_id": group["agent_id"],
            "extension_version": group["extension_version"],
            "message_excerpt": (
                f"首响 {round(first)} 秒，均响 {round(average)} 秒，"
                f"样本 {len(durations)} 条"
            ),
            "issue_id": "metric:response-severe",
            "issue_name": "用户问题未及时回复",
            "category": "响应时效",
            "ai_level": "B",
            "final_level": final_level,
            "evidence": (
                f"首响 {round(first)} 秒 / 均响 {round(average)} 秒"
            ),
            "issue_message": (
                "公司标准：首响超过 1 分钟或均响超过 3 分钟为 C 类，"
                "首响或均响超过 10 分钟升为 B 类。"
            ),
            "replacement": "",
            "status": status,
            "status_label": STATUS_LABELS.get(status, status),
            "reviewer": str(decision.get("reviewer") or ""),
            "review_note": str(decision.get("review_note") or ""),
            "decided_at": str(decision.get("updated_at") or ""),
            "appeal_reason": str(decision.get("appeal_reason") or ""),
            "appeal_submitted_at": str(
                decision.get("appeal_submitted_at") or ""
            ),
            "appeal_resolution": str(
                decision.get("appeal_resolution") or ""
            ),
            "appeal_resolution_note": str(
                decision.get("appeal_resolution_note") or ""
            ),
            "appeal_resolved_by": str(
                decision.get("appeal_resolved_by") or ""
            ),
            "appeal_resolved_at": str(
                decision.get("appeal_resolved_at") or ""
            ),
            "deduction": (
                DEDUCTIONS.get(final_level, 0)
                if status in {"confirmed", "appealed", "appeal_rejected"}
                else 0
            ),
            "needs_identity": False,
            "decision_history": list(decision.get("history") or []),
        })
    return findings


def _history(decision: dict | None, action: str, actor: str, note: str) -> list[dict]:
    history = list((decision or {}).get("history") or [])
    history.append({
        "id": "audit-" + uuid.uuid4().hex[:10],
        "time": _now().isoformat(timespec="seconds"),
        "actor": actor or "系统",
        "action": action,
        "note": note,
    })
    return history


def _find(finding_key: str, days: int = 90) -> dict | None:
    return next(
        (
            item
            for item in _base_findings(days=days)
            if item.get("finding_key") == finding_key
        ),
        None,
    )


def summary(days: int = 7) -> dict:
    return _summarize(_base_findings(days=days), days)


def confirmed_period_summary(start: datetime, end: datetime) -> dict:
    """Build a Feishu report summary from formal, QA-confirmed results only."""
    start = (start if start.tzinfo else start.astimezone()).astimezone()
    end = (end if end.tzinfo else end.astimezone()).astimezone()
    confirmed = []
    for item in _base_findings(days=90):
        if item.get("status") not in {
            "confirmed",
            "appealed",
            "appeal_rejected",
        }:
            continue
        decided = _parse_time(item.get("decided_at"))
        if decided is None:
            continue
        decided = decided.astimezone()
        if start <= decided < end:
            confirmed.append(item)
    levels = Counter(str(item.get("final_level") or "C") for item in confirmed)
    agents = Counter(item.get("agent") or "未识别坐席" for item in confirmed)
    issues = Counter(item.get("issue_name") or "质检规则命中" for item in confirmed)
    categories = Counter(item.get("category") or "其他" for item in confirmed)
    events = {
        str(item.get("event_id") or item.get("finding_key") or "")
        for item in confirmed
    }
    return {
        "events": len(events),
        "issues": len(confirmed),
        "typos": sum(
            "错别字" in str(item.get("category") or "")
            or "typo" in str(item.get("issue_id") or "")
            for item in confirmed
        ),
        "agents": len(agents),
        "levels": {
            level: levels.get(level, 0) for level in ("A", "B", "C")
        },
        "by_agent": [
            {"agent": name, "count": count}
            for name, count in agents.most_common()
        ],
        "by_issue": [
            {"name": name, "count": count}
            for name, count in issues.most_common()
        ],
        "by_category": [
            {"category": name, "count": count}
            for name, count in categories.most_common()
        ],
        "confirmed_only": True,
    }


def _summarize(findings: list[dict], days: int) -> dict:
    counts = Counter(item["status"] for item in findings)
    by_agent: dict[str, dict] = {}
    confirmed = {}
    for item in findings:
        agent = item["agent"]
        bucket = by_agent.setdefault(
            agent,
            {
                "agent": agent,
                "pending": 0,
                "confirmed": 0,
                "dismissed": 0,
                "appealed": 0,
                "deduction": 0,
            },
        )
        bucket[item["status"]] = bucket.get(item["status"], 0) + 1
        bucket["deduction"] += int(item.get("deduction") or 0)
        if item["status"] in {"confirmed", "appeal_rejected"}:
            confirmed.setdefault(agent, Counter())[item["issue_name"]] += 1
    for agent, names in confirmed.items():
        name, count = names.most_common(1)[0]
        if count > 1:
            by_agent[agent]["recurring"] = {"name": name, "count": count}
    pending = [row for row in findings if row["status"] == "pending"]
    oldest = min((dt for row in pending if (dt := _parse_time(row["received_at"]))), default=None)
    agents = sorted(
        by_agent.values(),
        key=lambda row: (-row["deduction"], -row["pending"], row["agent"]),
    )
    return {
        "ok": True,
        "days": days,
        "total": len(findings),
        "attention": {
            "pending_a": sum(row["ai_level"] == "A" for row in pending),
            "slow": sum(row["issue_id"] == "metric:response-severe" for row in pending),
            "oldest_pending": oldest.isoformat() if oldest else "",
        },
        "counts": {
            key: counts.get(key, 0) for key in STATUS_LABELS
        },
        "by_agent": agents,
    }


def list_queue(
    *,
    days: int = 7,
    status: str = "",
    level: str = "",
    agent: str = "",
    limit: int = 200,
    offset: int = 0,
    project: str = "",
    platform: str = "",
    window=None,
) -> dict:
    if window:
        days=(window[1].date()-window[0].date()).days
    findings = _base_findings(days=days,window=window)
    if project:
        findings = [row for row in findings if row["project"] == project]
    if platform:
        findings = [row for row in findings if row["platform"] == platform]
    if agent:
        findings = [item for item in findings if item["agent"] == agent]
    total = len(findings)
    overview = _summarize(findings, days)
    offset = max(0, offset)
    if status == "actionable":
        findings = [
            item for item in findings
            if item["status"] in {"pending", "appealed"}
        ]
    elif status == "slow":
        findings = [row for row in findings if row["status"] == "pending"
                    and row["issue_id"] == "metric:response-severe"]
    elif status == "oldest":
        findings = [row for row in findings if row["status"] == "pending"]
    elif status == "recurring":
        findings = [row for row in findings if row["status"] in {"confirmed", "appeal_rejected"}
                    and row["agent"] != "未识别坐席"]
        repeats = Counter((row["agent"], row["issue_name"]) for row in findings)
        findings = [row for row in findings if repeats[row["agent"], row["issue_name"]] > 1]
    elif status:
        findings = [item for item in findings if item["status"] == status]
    if level:
        findings = [item for item in findings if item["ai_level"] == level]
    priority = {
        "appealed": 0,
        "pending": 1,
        "confirmed": 2,
        "appeal_rejected": 3,
        "appeal_accepted": 4,
        "dismissed": 5,
    }
    findings.sort(
        key=lambda item: (
            priority.get(item["status"], 9),
            {"A": 0, "B": 1, "C": 2}.get(item["ai_level"], 3),
            str(item.get("received_at") or ""),
        )
    )
    if status == "oldest":
        findings.sort(key=lambda row: _parse_time(row["received_at"]) or _now())
    return {
        "ok": True,
        "days": days,
        "total": total,
        "filtered_total": len(findings),
        "offset": offset,
        "items": findings[offset:offset + max(1, min(int(limit), 500))],
        "summary": overview,
    }


def decide(finding_key: str, payload: dict, reviewer: str) -> dict:
    action = str(payload.get("decision") or "").strip().lower()
    if action not in {"confirm", "dismiss"}:
        raise ValueError("决定只能是 confirm 或 dismiss")
    with LOCK:
        finding = _find(finding_key)
        if not finding:
            raise KeyError("质检线索不存在")
        prior = _read_decisions().get(finding_key)
        note = str(payload.get("note") or "").strip()[:600]
        if action == "confirm":
            if finding.get("needs_identity"):
                raise ValueError("客服身份未识别，不能确认定责")
            final_level = str(
                payload.get("final_level") or finding["ai_level"]
            ).upper()
            if final_level not in {"A", "B", "C"}:
                raise ValueError("正式定级只能是 A、B 或 C")
            status = "confirmed"
            message = f"质检员确认 {final_level} 类"
        else:
            final_level = ""
            status = "dismissed"
            message = "质检员判定误报或不成立"
        if (
            prior
            and prior.get("status") == status
            and str(prior.get("final_level") or "") == final_level
        ):
            return {
                "ok": True,
                "finding": _find(finding_key),
                "changed": False,
            }
        if prior and prior.get("status") != "pending":
            raise ValueError("线索已处理，请刷新队列。申诉请通过申诉流程处理")
        record = {
            "id": "decision-" + uuid.uuid4().hex[:12],
            "finding_key": finding_key,
            "event_id": finding["event_id"],
            "agent": finding["agent"],
            "status": status,
            "final_level": final_level,
            "reviewer": reviewer or "质检员",
            "review_note": note,
            "appeal_reason": "",
            "appeal_submitted_at": "",
            "appeal_resolution": "",
            "appeal_resolution_note": "",
            "appeal_resolved_by": "",
            "appeal_resolved_at": "",
            "updated_at": _now().isoformat(timespec="seconds"),
            "history": _history(prior, action, reviewer, note or message),
        }
        _append_decision(record)
        return {
            "ok": True,
            "finding": _find(finding_key),
            "changed": True,
        }


def submit_appeal(
    finding_key: str,
    employee_name: str,
    reason: str,
) -> dict:
    text = str(reason or "").strip()
    if len(text) < 4:
        raise ValueError("请填写具体申诉原因")
    with LOCK:
        finding = _find(finding_key)
        if not finding:
            raise KeyError("质检结果不存在")
        if finding["agent"] != str(employee_name or "").strip():
            raise PermissionError("只能申诉本人的质检结果")
        prior = _read_decisions().get(finding_key) or {}
        if prior.get("status") != "confirmed":
            raise ValueError("当前结果不能申诉")
        record = {
            **prior,
            "id": "decision-" + uuid.uuid4().hex[:12],
            "status": "appealed",
            "appeal_reason": text[:1000],
            "appeal_submitted_at": _now().isoformat(timespec="seconds"),
            "appeal_resolution": "",
            "appeal_resolution_note": "",
            "appeal_resolved_by": "",
            "appeal_resolved_at": "",
            "updated_at": _now().isoformat(timespec="seconds"),
            "history": _history(
                prior,
                "employee_appeal",
                employee_name,
                text[:600],
            ),
        }
        _append_decision(record)
        return {"ok": True, "finding": _find(finding_key)}


def resolve_appeal(
    finding_key: str,
    resolution: str,
    note: str,
    reviewer: str,
) -> dict:
    outcome = str(resolution or "").strip().lower()
    if outcome not in {"accept", "uphold"}:
        raise ValueError("申诉结果只能是 accept 或 uphold")
    with LOCK:
        finding = _find(finding_key)
        if not finding:
            raise KeyError("质检结果不存在")
        prior = _read_decisions().get(finding_key) or {}
        if prior.get("status") != "appealed":
            raise ValueError("当前没有待处理的申诉")
        record = {
            **prior,
            "id": "decision-" + uuid.uuid4().hex[:12],
            "status": (
                "appeal_accepted"
                if outcome == "accept"
                else "appeal_rejected"
            ),
            "final_level": (
                ""
                if outcome == "accept"
                else str(prior.get("final_level") or finding["ai_level"])
            ),
            "appeal_resolution": outcome,
            "appeal_resolution_note": str(note or "").strip()[:1000],
            "appeal_resolved_by": reviewer or "质检员",
            "appeal_resolved_at": _now().isoformat(timespec="seconds"),
            "updated_at": _now().isoformat(timespec="seconds"),
            "history": _history(
                prior,
                "appeal_resolved",
                reviewer,
                f"{outcome}: {str(note or '').strip()}"[:600],
            ),
        }
        _append_decision(record)
        return {"ok": True, "finding": _find(finding_key)}


def my_findings(employee_name: str, days: int = 30) -> dict:
    name = str(employee_name or "").strip()
    findings = [
        item
        for item in _base_findings(days=days)
        if item["agent"] == name
        and item["status"] in {
            "confirmed",
            "appealed",
            "appeal_rejected",
            "appeal_accepted",
        }
    ]
    findings.sort(
        key=lambda item: str(item.get("received_at") or ""),
        reverse=True,
    )
    return {
        "ok": True,
        "employee": name,
        "days": days,
        "items": findings,
        "summary": {
            "confirmed": sum(
                item["status"] in {"confirmed", "appeal_rejected"}
                for item in findings
            ),
            "appealed": sum(item["status"] == "appealed" for item in findings),
            "overturned": sum(
                item["status"] == "appeal_accepted" for item in findings
            ),
            "deduction": sum(int(item.get("deduction") or 0) for item in findings),
        },
    }
