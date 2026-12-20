"""Post-send quality checks from the agent assistant.

Only issue summaries and short sent-message excerpts are retained. The full customer
conversation is not written to this monitoring stream.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta

from . import config


MAX_EVENTS = 20000
MAX_DEDUPE_ENTRIES = 5000
SIGNATURE_DEDUPE_SECONDS = 24 * 60 * 60
DRAFT_TEXT_DEDUPE_SECONDS = 10 * 60
LEVELS = {"A", "B", "C"}
PLATFORMS = {"udesk", "qiyu"}
CLUSTER_THRESHOLD = 3


def _text(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def clean_agent_message_text(value) -> str:
    """Remove a standalone platform sender label "我" from agent text.

    UD renders "我" as a separate tag inside outgoing rows on some builds.
    Requiring a separator (or the entire value) preserves genuine sentences
    such as "我来帮您处理".
    """
    text = str(value or "")
    if text == "我":
        return ""
    return re.sub(r"^我(?:\s*[:：]\s*|\s+)", "", text).strip()


def _clean_issue_message(value) -> str:
    text = str(value or "")
    cleaned = re.sub(
        r"开头(?:多出|多了个?)[“\"']?我[”\"']?字?[，,；;。]?\s*(?:且|并且)?",
        "",
        text,
    )
    cleaned = re.sub(r"^[，,；;。\s]+", "", cleaned).strip()
    if text and not cleaned:
        return "建议按推荐文案调整表达。"
    return cleaned


def _clean_issue_payload(raw_issues) -> list[dict]:
    cleaned = []
    for raw in raw_issues or []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        original_evidence = str(raw.get("evidence") or "")
        original_replacement = str(raw.get("replacement") or "")
        evidence = clean_agent_message_text(original_evidence)
        replacement = clean_agent_message_text(original_replacement)
        label_only = (
            original_evidence != original_replacement
            and (evidence != original_evidence or replacement != original_replacement)
            and evidence == replacement
            and bool(evidence)
        )
        if label_only:
            continue
        item["evidence"] = evidence
        item["replacement"] = replacement
        item["message"] = _clean_issue_message(raw.get("message"))
        cleaned.append(item)
    return cleaned


def _positive_int(value, default: int = 1) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _version_tuple(value) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(value or "").split(".") if part)
    except ValueError:
        return ()


def _now() -> datetime:
    return datetime.now().astimezone()


def _capture_time(payload):
    # Keep the original day for a short-lived outbox replay over midnight.
    now = _now()
    stamp = _parse_time(payload.get("observed_at"))
    if stamp and stamp.tzinfo and 0 <= (now - stamp).total_seconds() <= 31 * 60:
        return stamp.astimezone()
    return now


def _redact_draft(value) -> str:
    text = str(value or "").strip()[:500]
    text = re.sub(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "<邮箱>",
        text,
    )
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "<手机号>", text)
    text = re.sub(r"(?<!\d)\d{8,}(?!\d)", "<长数字ID>", text)
    return text


def _parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _is_typo(issue: dict) -> bool:
    identity = " ".join(
        str(issue.get(key) or "")
        for key in ("id", "name", "category", "message")
    ).lower()
    return (
        identity.startswith("typo:")
        or "typo:" in identity
        or "错字" in identity
        or "错别字" in identity
        or "术语错写" in identity
    )


def _event_signature(
    *,
    platform: str,
    agent: str,
    agent_id: str,
    project: str,
    conversation_key: str,
    page_path: str,
    draft: str,
    message_state: str = "draft",
    sent_occurrence: int = 1,
) -> str:
    fingerprint = json.dumps(
        {
            "platform": platform,
            "agent": agent_id or agent,
            "project": project,
            "conversation_key": conversation_key,
            "page_path": page_path,
            "draft": draft,
            "message_state": message_state,
            "sent_occurrence": sent_occurrence,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:24]


def _draft_text_signature(
    *,
    platform: str,
    agent: str,
    agent_id: str,
    project: str,
    draft: str,
) -> str:
    """Dedupe pre-send snapshots even when transient conversation keys drift."""
    fingerprint = json.dumps(
        {
            "platform": platform,
            "agent": agent_id or agent,
            "project": project,
            "draft": draft,
            "state": "draft",
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:24]


class RealtimeMonitor:
    def __init__(self, path: str | None = None, draft_path: str | None = None):
        self.path = (
            path
            or os.getenv("BPO_MONITOR_DATA")
            or os.path.join(config.DATA_DIR, "realtime_monitor.jsonl")
        )
        local_draft_path = os.path.join(
            os.path.dirname(self.path), "draft_qc_events.jsonl"
        )
        self.draft_path = draft_path or os.getenv("BPO_DRAFT_MONITOR_DATA") or (
            local_draft_path
            if path
            else os.path.join(config.DATA_DIR, "draft_qc_events.jsonl")
        )
        self._lock = threading.RLock()
        self._recent_keys: list[str] = []
        self._recent_key_set: set[str] = set()
        self._draft_recent_keys: list[str] = []
        self._draft_recent_key_set: set[str] = set()
        self._signature_times: dict[str, float] = {}
        self._draft_text_times: dict[str, float] = {}
        self._load_recent_keys(self.path, self._remember_key)
        self._load_recent_keys(self.draft_path, self._remember_draft_key)

    def _load_recent_keys(self, path: str, remember) -> None:
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                rows = [json.loads(line) for line in handle if line.strip()]
        except (OSError, json.JSONDecodeError):
            return
        for row in rows[-MAX_DEDUPE_ENTRIES:]:
            key = str(row.get("client_event_id") or row.get("id") or "")
            if key:
                remember(key)
            received = _parse_time(row.get("received_at", ""))
            if received is not None:
                signature = _event_signature(
                    platform=str(row.get("platform") or ""),
                    agent=str(row.get("agent") or ""),
                    agent_id=str(row.get("agent_id") or ""),
                    project=str(row.get("project") or ""),
                    conversation_key=str(row.get("conversation_key") or ""),
                    page_path=str(row.get("page_path") or ""),
                    draft=str(row.get("draft_excerpt") or ""),
                    message_state=str(row.get("message_state") or "draft"),
                    sent_occurrence=_positive_int(row.get("sent_occurrence")),
                )
                self._signature_times[signature] = max(
                    received.timestamp(),
                    self._signature_times.get(signature, 0.0),
                )
                if str(row.get("message_state") or "draft") == "draft":
                    draft_signature = _draft_text_signature(
                        platform=str(row.get("platform") or ""),
                        agent=str(row.get("agent") or ""),
                        agent_id=str(row.get("agent_id") or ""),
                        project=str(row.get("project") or ""),
                        draft=str(row.get("draft_excerpt") or ""),
                    )
                    self._draft_text_times[draft_signature] = max(
                        received.timestamp(),
                        self._draft_text_times.get(draft_signature, 0.0),
                    )

    def _remember_key(self, key: str) -> None:
        if key in self._recent_key_set:
            return
        self._recent_keys.append(key)
        self._recent_key_set.add(key)
        if len(self._recent_keys) <= MAX_DEDUPE_ENTRIES:
            return
        removed = self._recent_keys.pop(0)
        self._recent_key_set.discard(removed)

    def _remember_draft_key(self, key: str) -> None:
        if key in self._draft_recent_key_set:
            return
        self._draft_recent_keys.append(key)
        self._draft_recent_key_set.add(key)
        if len(self._draft_recent_keys) <= MAX_DEDUPE_ENTRIES:
            return
        removed = self._draft_recent_keys.pop(0)
        self._draft_recent_key_set.discard(removed)

    def _normalize_issues(self, raw_issues) -> list[dict]:
        issues = []
        for raw in (raw_issues or [])[:30]:
            if not isinstance(raw, dict):
                continue
            level = _text(raw.get("level"), 1).upper()
            if level not in LEVELS:
                level = "C"
            issue_id = _text(raw.get("id"), 120) or "issue"
            issue = {
                "id": issue_id,
                "name": _text(raw.get("name"), 120) or "未命名问题",
                "category": _text(raw.get("category"), 80) or "其他",
                "level": level,
                "action": _text(raw.get("action"), 30) or "suggest",
                "evidence": _text(raw.get("evidence"), 240),
                "message": _text(raw.get("message"), 360),
                "replacement": _text(raw.get("replacement"), 120),
                "source": _text(raw.get("source"), 40),
            }
            issue["kind"] = "typo" if _is_typo(issue) else "other"
            issues.append(issue)
        return issues

    def _day_cluster_data(self, day: str) -> dict[tuple[str, str], dict]:
        clusters: dict[tuple[str, str], dict] = {}
        for row in config.read_jsonl(self.path):
            if str(row.get("date") or str(row.get("received_at", ""))[:10]) != day:
                continue
            # Cluster alerts are for mistakes that were actually sent. Historic
            # rows without a state are draft-era records and must not push a
            # new sent-message occurrence over the threshold.
            if str(row.get("message_state") or "draft") != "sent":
                continue
            project = _text(row.get("project"), 80) or "未识别项目"
            for issue in row.get("issues") or []:
                name = _text(issue.get("name"), 120) or _text(issue.get("id"), 120) or "未命名问题"
                key = (project, name)
                item = clusters.setdefault(
                    key,
                    {
                        "count": 0,
                        "agents": set(),
                        "category": issue.get("category") or "其他",
                        "level": issue.get("level") or "C",
                        "drafts": [],
                        "states": set(),
                    },
                )
                item["count"] += 1
                item["agents"].add(row.get("agent") or "未识别坐席")
                if row.get("draft_excerpt"):
                    item["drafts"].append(row["draft_excerpt"])
                item["states"].add(str(row.get("message_state") or "draft"))
        return clusters

    def record(self, payload: dict) -> dict:
        platform = _text(payload.get("platform"), 20).lower()
        if platform not in PLATFORMS:
            raise ValueError("unsupported platform")
        issues = self._normalize_issues(_clean_issue_payload(payload.get("issues")))
        if not issues:
            return {"ok": True, "recorded": False, "reason": "no_issues"}

        message_state = _text(payload.get("message_state"), 20).lower() or "draft"
        if message_state != "sent":
            # Draft text is intentionally never stored or broadcast. The
            # browser extension must submit only after an outbound message
            # actually appears in the conversation.
            return {
                "ok": True,
                "recorded": False,
                "reason": "draft_not_reported",
            }

        agent = _text(payload.get("agent"), 80) or "未识别坐席"
        project = _text(payload.get("project"), 80)
        conversation_key = _text(payload.get("conversation_key"), 120)
        draft = _redact_draft(clean_agent_message_text(payload.get("draft")))
        page_path = _text(payload.get("page_path"), 160)
        agent_id = _text(payload.get("agent_id"), 80)
        extension_version = _text(payload.get("extension_version"), 20)
        sent_occurrence = _positive_int(payload.get("sent_occurrence"))
        signature = _event_signature(
            platform=platform,
            agent=agent,
            agent_id=agent_id,
            project=project,
            conversation_key=conversation_key,
            page_path=page_path,
            draft=draft,
            message_state=message_state,
            sent_occurrence=sent_occurrence,
        )
        client_event_id = _text(payload.get("client_event_id"), 120)
        if not client_event_id:
            fingerprint = json.dumps(
                {
                    "platform": platform,
                    "agent": agent,
                    "project": project,
                    "draft": draft,
                    "issues": [(item["id"], item["evidence"]) for item in issues],
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            client_event_id = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:24]

        with self._lock:
            if client_event_id in self._recent_key_set:
                return {"ok": True, "recorded": False, "reason": "duplicate"}

            received = _capture_time(payload)
            day = received.date().isoformat()
            previous_signature = self._signature_times.get(signature)
            if (
                previous_signature is not None
                and abs(received.timestamp() - previous_signature)
                <= SIGNATURE_DEDUPE_SECONDS
            ):
                return {
                    "ok": True,
                    "recorded": False,
                    "reason": "duplicate_signature",
                }
            counts = Counter(item["level"] for item in issues)
            event = {
                "id": uuid.uuid4().hex,
                "client_event_id": client_event_id,
                "received_at": received.isoformat(timespec="seconds"),
                "date": day,
                "agent": agent,
                "agent_id": agent_id,
                "extension_version": extension_version,
                "platform": platform,
                "project": project,
                "conversation_key": conversation_key,
                "page_path": page_path,
                "message_state": message_state,
                "sent_occurrence": sent_occurrence,
                "draft_excerpt": draft,
                "issues": issues,
                "counts": {
                    "A": counts.get("A", 0),
                    "B": counts.get("B", 0),
                    "C": counts.get("C", 0),
                    "typo": sum(item["kind"] == "typo" for item in issues),
                    "other": sum(item["kind"] == "other" for item in issues),
                },
            }
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._remember_key(client_event_id)
            self._signature_times[signature] = received.timestamp()

            self._trim_if_needed()
            return {
                "ok": True,
                "recorded": True,
                "event": event,
                # Frequency alerts are reserved for buyer problems. Agent
                # quality findings are reported one sent message at a time.
                "cluster_alerts": [],
            }

    def record_draft(self, payload: dict) -> dict:
        """Persist pre-send draft findings without mixing them with sent events."""
        platform = _text(payload.get("platform"), 20).lower()
        if platform not in PLATFORMS:
            raise ValueError("unsupported platform")
        issues = self._normalize_issues(_clean_issue_payload(payload.get("issues")))
        if not issues:
            return {"ok": True, "recorded": False, "reason": "no_issues"}
        agent = _text(payload.get("agent"), 80) or "未识别坐席"
        project = _text(payload.get("project"), 80)
        conversation_key = _text(payload.get("conversation_key"), 120)
        draft = _redact_draft(clean_agent_message_text(payload.get("draft")))
        page_path = _text(payload.get("page_path"), 160)
        agent_id = _text(payload.get("agent_id"), 80)
        extension_version = _text(payload.get("extension_version"), 20)
        signature = _event_signature(
            platform=platform,
            agent=agent,
            agent_id=agent_id,
            project=project,
            conversation_key=conversation_key,
            page_path=page_path,
            draft=draft,
            message_state="draft",
            sent_occurrence=1,
        )
        draft_text_signature = _draft_text_signature(
            platform=platform,
            agent=agent,
            agent_id=agent_id,
            project=project,
            draft=draft,
        )
        client_event_id = _text(payload.get("client_event_id"), 120)
        if not client_event_id:
            fingerprint = json.dumps(
                {
                    "platform": platform,
                    "agent": agent,
                    "project": project,
                    "conversation_key": conversation_key,
                    "draft": draft,
                    "issues": [(item["id"], item["evidence"]) for item in issues],
                    "state": "draft",
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            client_event_id = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:24]
        with self._lock:
            if client_event_id in self._draft_recent_key_set:
                return {"ok": True, "recorded": False, "reason": "duplicate"}
            received = _capture_time(payload)
            previous_signature = self._signature_times.get(signature)
            if (
                previous_signature is not None
                and abs(received.timestamp() - previous_signature)
                <= SIGNATURE_DEDUPE_SECONDS
            ):
                return {
                    "ok": True,
                    "recorded": False,
                    "reason": "duplicate_signature",
                }
            previous_draft_text = self._draft_text_times.get(
                draft_text_signature
            )
            if (
                previous_draft_text is not None
                and received.timestamp() - previous_draft_text
                <= DRAFT_TEXT_DEDUPE_SECONDS
            ):
                return {
                    "ok": True,
                    "recorded": False,
                    "reason": "duplicate_draft_text",
                }
            counts = Counter(item["level"] for item in issues)
            event = {
                "id": uuid.uuid4().hex,
                "client_event_id": client_event_id,
                "received_at": received.isoformat(timespec="seconds"),
                "date": received.date().isoformat(),
                "agent": agent,
                "agent_id": agent_id,
                "extension_version": extension_version,
                "platform": platform,
                "project": project,
                "conversation_key": conversation_key,
                "page_path": page_path,
                "message_state": "draft",
                "draft_excerpt": draft,
                "issues": issues,
                "counts": {
                    "A": counts.get("A", 0),
                    "B": counts.get("B", 0),
                    "C": counts.get("C", 0),
                    "typo": sum(item["kind"] == "typo" for item in issues),
                    "other": sum(item["kind"] == "other" for item in issues),
                },
            }
            os.makedirs(os.path.dirname(self.draft_path), exist_ok=True)
            with open(self.draft_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._remember_draft_key(client_event_id)
            self._signature_times[signature] = received.timestamp()
            self._draft_text_times[draft_text_signature] = received.timestamp()
            self._trim_if_needed(self.draft_path)
            return {"ok": True, "recorded": True, "event": event}

    def _trim_if_needed(self, path: str | None = None) -> None:
        path = path or self.path
        try:
            with open(path, "r", encoding="utf-8") as handle:
                line_count = sum(1 for _ in handle)
            if line_count <= MAX_EVENTS:
                return
            rows = config.read_jsonl(path)[-MAX_EVENTS:]
            config.write_jsonl(path, rows)
        except OSError:
            return

    def summary(
        self,
        days: int = 7,
        agent: str = "",
        platform: str = "",
        level: str = "",
        project: str = "",
        state: str = "sent",
        window=None,
    ) -> dict:
        state = (state or "sent").strip().lower()
        if state not in {"sent", "draft"}:
            state = "sent"
        path = self.draft_path if state == "draft" else self.path
        days = max(1, min(int(days or 7), 90))
        today = _now().replace(hour=0, minute=0, second=0, microsecond=0)
        since = today - timedelta(days=days - 1)
        if window:
            since, end = window
            days = (end.date()-since.date()).days
        try:
            rows = config.read_jsonl(path)
        except (OSError, json.JSONDecodeError):
            rows = []

        filtered = []
        signatures: dict[str, float] = {}
        available_agents = set()
        projects = set()
        # Bucket the complete filtered stream before truncating recent events.
        steps = (24 if window else _now().hour+1) if days == 1 else days
        series = [
            {"label": f"{i:02}:00" if days == 1 else (since + timedelta(days=i)).strftime("%m/%d"),
             "events": 0, "issues": 0, "high": 0, "typos": 0}
            for i in range(steps)
        ]
        for row in rows:
            if str(row.get("message_state") or "").strip().lower() != state:
                continue
            received = _parse_time(row.get("received_at", ""))
            if window and (received is None or received.astimezone() >= end):
                continue
            if received is not None and received.astimezone() < since:
                continue
            if received is not None:
                signature = _event_signature(
                    platform=str(row.get("platform") or ""),
                    agent=str(row.get("agent") or ""),
                    agent_id=str(row.get("agent_id") or ""),
                    project=str(row.get("project") or ""),
                    conversation_key=str(row.get("conversation_key") or ""),
                    page_path=str(row.get("page_path") or ""),
                    draft=str(row.get("draft_excerpt") or ""),
                    message_state=state,
                    sent_occurrence=_positive_int(row.get("sent_occurrence")),
                )
                previous = signatures.get(signature)
                if (
                    previous is not None
                    and abs(received.timestamp() - previous)
                    <= SIGNATURE_DEDUPE_SECONDS
                ):
                    continue
                signatures[signature] = received.timestamp()
            available_agents.add(row.get("agent") or "未识别坐席")
            if agent and row.get("agent") != agent:
                continue
            if platform and row.get("platform") != platform:
                continue
            if row.get("project"):
                projects.add(row["project"])
            if project and row.get("project") != project:
                continue
            issues = row.get("issues") or []
            if level:
                issues = [item for item in issues if item.get("level") == level]
            if level and not issues:
                continue
            item = dict(row)
            item["issues"] = issues
            filtered.append(item)
            if received is not None:
                local = received.astimezone()
                index = local.hour if days == 1 else (local.date() - since.date()).days
                if 0 <= index < len(series) and local.date() <= today.date():
                    point = series[index]
                    point["events"] += 1
                    point["issues"] += len(issues)
                    point["high"] += sum(i.get("level") == "A" for i in issues)
                    point["typos"] += sum(i.get("kind") == "typo" for i in issues)

        issue_rows = [issue for row in filtered for issue in row.get("issues", [])]
        agents = sorted({row.get("agent") or "未识别坐席" for row in filtered})
        platforms = sorted({row.get("platform") or "未标注" for row in filtered})
        by_agent = Counter(row.get("agent") or "未识别坐席" for row in filtered)
        by_platform = Counter(row.get("platform") or "未标注" for row in filtered)
        by_issue = Counter(issue.get("name") or issue.get("id") or "其他" for issue in issue_rows)
        by_category = Counter(issue.get("category") or "其他" for issue in issue_rows)
        by_level = Counter(issue.get("level") or "C" for issue in issue_rows)
        trend = Counter(row.get("date") or str(row.get("received_at", ""))[:10] for row in filtered)
        cluster_map = {}
        for row in filtered:
            project_name = row.get("project") or "未识别项目"
            for issue in row.get("issues") or []:
                issue_name = issue.get("name") or issue.get("id") or "未命名问题"
                key = (project_name, issue_name)
                cluster = cluster_map.setdefault(
                    key,
                    {
                        "project": project_name,
                        "issue_name": issue_name,
                        "category": issue.get("category") or "其他",
                        "level": issue.get("level") or "C",
                        "count": 0,
                        "agents": set(),
                        "last_seen": row.get("received_at") or "",
                    },
                )
                cluster["count"] += 1
                cluster["agents"].add(row.get("agent") or "未识别坐席")
                cluster["last_seen"] = max(
                    cluster["last_seen"],
                    row.get("received_at") or "",
                )
        clusters = []
        for item in cluster_map.values():
            if item["count"] < CLUSTER_THRESHOLD:
                continue
            item = dict(item)
            item["agents"] = sorted(item["agents"])
            clusters.append(item)
        clusters.sort(key=lambda item: (-item["count"], item["project"], item["issue_name"]))

        typo_count = sum(issue.get("kind") == "typo" for issue in issue_rows)
        coaching = []
        for name, count in by_issue.most_common(5):
            sample = next(
                (
                    issue
                    for issue in issue_rows
                    if (issue.get("name") or issue.get("id") or "其他") == name
                ),
                {},
            )
            coaching.append(
                {
                    "name": name,
                    "count": count,
                    "wrong": sample.get("evidence") or "",
                    "correct": sample.get("replacement") or "",
                    "rule": sample.get("message") or "",
                }
            )
        return {
            "ok": True,
            "days": days,
            "totals": {
                "events": len(filtered),
                "issues": len(issue_rows),
                "typos": typo_count,
                "other_issues": len(issue_rows) - typo_count,
                "agents": len(agents),
                "unknown_agents": sum(
                    row.get("agent") in (None, "", "未识别坐席") for row in filtered
                ),
            },
            "by_agent": [{"agent": key, "count": value} for key, value in by_agent.most_common()],
            "all_agents": sorted(available_agents),
            "projects": sorted(projects),
            "series": series,
            "by_platform": [{"platform": key, "count": value} for key, value in by_platform.most_common()],
            "by_issue": [{"name": key, "count": value} for key, value in by_issue.most_common(20)],
            "by_category": [{"category": key, "count": value} for key, value in by_category.most_common(20)],
            "by_level": [{"level": key, "count": value} for key, value in sorted(by_level.items())],
            "clusters": clusters,
            "trend": [{"date": key, "count": value} for key, value in sorted(trend.items())],
            "recent": list(reversed(filtered[-200:])),
            "coaching": coaching,
        }

    def period_summary(
        self,
        start: datetime,
        end: datetime,
        state: str = "sent",
    ) -> dict:
        """Summarize deduplicated monitor events in a half-open time period.

        state="sent" (default) reads realtime_monitor.jsonl and only counts
        message_state="sent" rows (legacy rows without a state are excluded).
        state="draft" reads draft_qc_events.jsonl and only counts draft rows.
        """
        if start >= end:
            raise ValueError("start must be before end")
        state = (state or "sent").lower()
        path = self.draft_path if state == "draft" else self.path
        try:
            rows = config.read_jsonl(path)
        except (OSError, json.JSONDecodeError):
            rows = []

        filtered = []
        signatures: dict[str, float] = {}
        for row in rows:
            row_state = str(row.get("message_state") or "").lower()
            if row_state != state:
                continue
            # Scheduled QC reports use only the version-tagged context-safe
            # engine. Legacy rows remain available for raw audit history.
            if _version_tuple(row.get("extension_version")) < (0, 8, 25):
                continue
            received = _parse_time(row.get("received_at", ""))
            if received is None:
                continue
            received = received.astimezone(start.tzinfo)
            if received < start or received >= end:
                continue
            signature = _event_signature(
                platform=str(row.get("platform") or ""),
                agent=str(row.get("agent") or ""),
                agent_id=str(row.get("agent_id") or ""),
                project=str(row.get("project") or ""),
                conversation_key=str(row.get("conversation_key") or ""),
                page_path=str(row.get("page_path") or ""),
                draft=str(row.get("draft_excerpt") or ""),
                message_state=state,
                sent_occurrence=_positive_int(row.get("sent_occurrence")),
            )
            previous = signatures.get(signature)
            if (
                previous is not None
                and abs(received.timestamp() - previous)
                <= SIGNATURE_DEDUPE_SECONDS
            ):
                continue
            signatures[signature] = received.timestamp()
            filtered.append(dict(row))

        issue_rows = [issue for row in filtered for issue in row.get("issues", [])]
        levels = Counter(issue.get("level") or "C" for issue in issue_rows)
        by_agent = Counter(row.get("agent") or "未识别坐席" for row in filtered)
        by_issue = Counter(
            issue.get("name") or issue.get("id") or "其他" for issue in issue_rows
        )
        by_category = Counter(issue.get("category") or "其他" for issue in issue_rows)
        typo_count = sum(issue.get("kind") == "typo" for issue in issue_rows)
        coaching = []
        for name, count in by_issue.most_common(5):
            sample = next(
                (
                    issue
                    for issue in issue_rows
                    if (issue.get("name") or issue.get("id") or "其他") == name
                ),
                {},
            )
            coaching.append(
                {
                    "name": name,
                    "count": count,
                    "wrong": sample.get("evidence") or "",
                    "correct": sample.get("replacement") or "",
                    "rule": sample.get("message") or "",
                }
            )
        return {
            "events": len(filtered),
            "issues": len(issue_rows),
            "typos": typo_count,
            "other_issues": len(issue_rows) - typo_count,
            "agents": len(by_agent),
            "levels": {level: levels.get(level, 0) for level in ("A", "B", "C")},
            "by_agent": [
                {"agent": key, "count": value} for key, value in by_agent.most_common(8)
            ],
            "by_issue": [
                {"name": key, "count": value} for key, value in by_issue.most_common(8)
            ],
            "by_category": [
                {"category": key, "count": value}
                for key, value in by_category.most_common(8)
            ],
            "coaching": coaching,
        }
