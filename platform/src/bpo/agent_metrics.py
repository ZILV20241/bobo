"""Hourly operational metrics for agents using the browser assistant.

Reception count and response times are observed in the live agent console by
the installed extension. Satisfaction is joined from the latest read-only
Qiyu/UDesk exports; when an hourly export is not yet available, the report
shows the latest same-day source snapshot and its timestamp explicitly.
"""
from __future__ import annotations

import csv
import json
import math
import os
import threading
from datetime import datetime, timedelta

from . import config


DATE_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


def _version_tuple(value) -> tuple[int, ...]:
    parts = []
    for item in str(value or "").split("."):
        try:
            parts.append(int(item))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def _parse_time(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone()


def _local(value: datetime) -> datetime:
    return value.astimezone()


def _agent_key(row: dict) -> str:
    return str(row.get("agent") or "").strip() or "未识别坐席"


def _fmt_seconds(value) -> str:
    if value is None:
        return "—"
    seconds = max(0.0, float(value))
    if seconds < 60:
        return f"{seconds:.0f}秒"
    minutes, remain = divmod(int(round(seconds)), 60)
    return f"{minutes}分{remain:02d}秒"


def _satisfaction_value(raw: str) -> str:
    value = str(raw or "").strip()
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


def load_satisfaction_records(voc_dir: str | None = None) -> tuple[list[dict], dict[str, float]]:
    root = voc_dir or os.path.join(config.DATA_DIR, "voc")
    records: list[dict] = []
    files: dict[str, float] = {}
    if not os.path.isdir(root):
        return records, files
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        if name.startswith("qiyu_") and name.endswith("_all.json"):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    rows = json.load(handle)
                year = int(name.split("_", 1)[1][:4])
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            files["qiyu"] = max(files.get("qiyu", 0.0), os.path.getmtime(path))
            for row in rows if isinstance(rows, list) else []:
                try:
                    stamp = datetime.strptime(
                        f"{year}-{row.get('start')}", "%Y-%m-%d %H:%M"
                    ).astimezone()
                except (TypeError, ValueError):
                    continue
                rating = _satisfaction_value(row.get("satisfaction"))
                if not rating:
                    continue
                records.append(
                    {
                        "platform": "qiyu",
                        "id": str(row.get("sid") or ""),
                        "agent": str(row.get("agent") or "").strip(),
                        "time": stamp,
                        "rating": rating,
                    }
                )
        elif name.startswith("udesk_") and name.endswith("_all.csv"):
            try:
                handle = open(path, "r", encoding="utf-8-sig", newline="")
            except OSError:
                continue
            files["udesk"] = max(files.get("udesk", 0.0), os.path.getmtime(path))
            with handle:
                for row in csv.DictReader(handle):
                    rating = _satisfaction_value(row.get("满意度-服务评价"))
                    if not rating:
                        continue
                    stamp = _parse_time(row.get("对话开始时间"))
                    if stamp is None:
                        continue
                    records.append(
                        {
                            "platform": "udesk",
                            "id": str(row.get("对话ID") or ""),
                            "agent": str(row.get("客服") or "").strip(),
                            "time": stamp,
                            "rating": rating,
                        }
                    )
    # Newer files can overlap dates; keep one latest record per platform+session.
    deduped: dict[tuple[str, str], dict] = {}
    for row in records:
        deduped[(row["platform"], row["id"] or f"{row['time']}|{row['agent']}")] = row
    return list(deduped.values()), files


def _rating_summary(rows: list[dict]) -> dict:
    positive = sum(row["rating"] == "positive" for row in rows)
    rated = len(rows)
    return {
        "rated": rated,
        "satisfied": positive,
        "rate": round(positive / rated * 100, 1) if rated else None,
    }


def satisfaction_for_agents(
    agents: list[str],
    start: datetime,
    end: datetime,
    voc_dir: str | None = None,
) -> dict[str, dict]:
    start = _local(start)
    end = _local(end)
    records, files = load_satisfaction_records(voc_dir)
    latest_mtime = datetime.fromtimestamp(max(files.values()), tz=start.tzinfo) if files else None
    fresh_platforms = {
        platform
        for platform, mtime in files.items()
        if datetime.fromtimestamp(mtime, tz=start.tzinfo) >= end
    }
    output = {}
    for agent in agents:
        agent_rows = [row for row in records if row["agent"] == agent]
        period_rows = [row for row in agent_rows if start <= row["time"] < end]
        if fresh_platforms:
            fresh_period_rows = [
                row for row in period_rows if row["platform"] in fresh_platforms
            ]
            summary = _rating_summary(fresh_period_rows)
            summary.update(
                {
                    "scope": "hour",
                    "as_of": latest_mtime.strftime("%H:%M") if latest_mtime else "",
                }
            )
        else:
            day_rows = [row for row in agent_rows if row["time"].date() == start.date()]
            summary = _rating_summary(day_rows)
            summary.update(
                {
                    "scope": "day",
                    "as_of": latest_mtime.strftime("%m-%d %H:%M") if latest_mtime else "",
                }
            )
        output[agent] = summary
    return output


class AgentMetricsMonitor:
    def __init__(self, path: str | None = None, max_rows: int = 100000):
        self.path = (
            path
            or os.getenv("BPO_AGENT_METRICS_DATA")
            or os.path.join(config.DATA_DIR, "agent_metrics.jsonl")
        )
        self.max_rows = max_rows
        self._lock = threading.RLock()
        self._rows: list[dict] = []
        self._load()
        self._received = {row["client_event_id"] for row in self._rows if row.get("client_event_id")}

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                self._rows = [json.loads(line) for line in handle if line.strip()]
        except (OSError, json.JSONDecodeError):
            self._rows = []

    def record(self, payload: dict) -> dict:
        event_type = str(payload.get("type") or "").strip().lower()
        if event_type not in {"heartbeat", "reception", "response", "feedback", "adoption"}:
            return {"ok": False, "recorded": False, "error": "unsupported event type"}
        agent = str(payload.get("agent") or "").strip() or "未识别坐席"
        platform = str(payload.get("platform") or "").strip().lower()
        if platform not in {"qiyu", "udesk"}:
            return {"ok": False, "recorded": False, "error": "unsupported platform"}
        observed_at = _parse_time(payload.get("observed_at") or "") or datetime.now().astimezone()
        row = {
            "id": payload.get("id") or f"{event_type}-{datetime.now().timestamp()}",
            "type": event_type,
            "observed_at": observed_at.isoformat(timespec="seconds"),
            "date": observed_at.date().isoformat(),
            "agent": agent,
            "agent_id": str(payload.get("agent_id") or "").strip()[:80],
            "platform": platform,
            "extension_version": str(payload.get("extension_version") or "").strip()[:20],
        }
        if event_type in {"reception", "response", "feedback", "adoption"}:
            row["conversation_key"] = str(payload.get("conversation_key") or "").strip()[:120]
            if not row["conversation_key"]:
                return {"ok": False, "recorded": False, "error": "missing conversation key"}
        if event_type == "response":
            try:
                duration = float(payload.get("duration_sec"))
            except (TypeError, ValueError):
                return {"ok": False, "recorded": False, "error": "invalid duration"}
            if not math.isfinite(duration) or duration <= 0:
                return {
                    "ok": False,
                    "recorded": False,
                    "error": "non_positive duration",
                }
            row["duration_sec"] = round(duration, 2)
            row["is_first"] = bool(payload.get("is_first"))
        if event_type == "feedback":
            rating = str(payload.get("rating") or "").strip().lower()
            if rating not in {"useful", "not_useful"}:
                return {"ok": False, "recorded": False, "error": "invalid feedback rating"}
            row["rating"] = rating
            row["intent"] = str(payload.get("intent") or "").strip()[:240]
            row["suggestion_excerpt"] = str(payload.get("suggestion") or "").strip()[:300]
        if event_type == "adoption":
            try:
                similarity = float(payload.get("similarity"))
            except (TypeError, ValueError):
                return {"ok": False, "recorded": False, "error": "invalid similarity"}
            row["similarity"] = round(max(0.0, min(1.0, similarity)), 3)
            try:
                row["edit_distance"] = max(0, int(payload.get("edit_distance") or 0))
            except (TypeError, ValueError):
                row["edit_distance"] = 0
            row["accepted_without_edit"] = bool(payload.get("accepted_without_edit"))
            row["suggestion_excerpt"] = str(payload.get("suggestion_excerpt") or "").strip()[:300]
            row["sent_excerpt"] = str(payload.get("sent_excerpt") or "").strip()[:300]
        retry_id = str(payload.get("client_event_id") or "")[:128]
        with self._lock:
            if retry_id:
                if retry_id in self._received:
                    return {"ok":True, "recorded":False, "reason":"duplicate"}
                row["client_event_id"] = retry_id
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._rows.append(row)
            if retry_id:
                self._received.add(retry_id)
            if len(self._rows) > self.max_rows * 2:
                self._rows = self._rows[-self.max_rows :]
                self._received = {r["client_event_id"] for r in self._rows if r.get("client_event_id")}
                config.write_jsonl(self.path, self._rows)
        return {"ok": True, "recorded": True}

    def service_today(self, now: datetime, employee: str | None = None, *, window=None) -> dict:
        """Only observed, completed responses. Heartbeats are not staffing counts."""
        with self._lock:
            rows = list(self._rows)
        now = _local(now)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        first, replies = [], []
        sessions = set()
        latest = None
        for row in rows:
            agent = _agent_key(row)
            if employee is not None and (agent != employee or agent == "未识别坐席"):
                continue
            at = _parse_time(row.get("observed_at") or "")
            if not at or not (window[0] <= at < window[1] if window else start <= at <= now):
                continue
            key = row.get("conversation_key")
            if row.get("type") == "reception" and key:
                if str(key).startswith("local-") and _version_tuple(row.get("extension_version")) < (0, 8, 24):
                    continue
                sessions.add((at.date(), agent, row.get("platform"), key))
            elif row.get("type") == "response":
                try:
                    seconds = float(row.get("duration_sec"))
                except (ValueError, TypeError):
                    continue
                if not math.isfinite(seconds) or seconds <= 0:
                    continue
                replies.append(seconds)
                if row.get("is_first"):
                    first.append(seconds)
            else:
                continue
            latest = max(at, latest) if latest else at
        return {
            "sessions": len(sessions), "samples": len(replies), "first": len(first),
            "within": sum(sec <= 60 for sec in first),
            "average": round(sum(replies) / len(replies), 1) if replies else None,
            "p90": round(sorted(replies)[math.ceil(.9 * len(replies)) - 1], 1) if replies else None,
            "latest": latest.strftime("%H:%M") if latest else "",
        }

    def summary(self, start: datetime, end: datetime, voc_dir: str | None = None) -> dict:
        start = _local(start)
        end = _local(end)
        with self._lock:
            rows = list(self._rows)
        period = []
        for row in rows:
            stamp = _parse_time(row.get("observed_at") or "")
            if stamp is not None and start <= stamp < end:
                period.append(row)
        day_rows = []
        for row in rows:
            stamp = _parse_time(row.get("observed_at") or "")
            if (
                stamp is not None
                and stamp.date() == start.date()
                and stamp < end
            ):
                day_rows.append(row)

        roster: dict[str, dict] = {}
        for row in day_rows:
            if row.get("type") == "heartbeat":
                item = roster.setdefault(
                    _agent_key(row),
                    {"agent": _agent_key(row), "platforms": set(), "last_seen": ""},
                )
                item["platforms"].add(row.get("platform") or "")
                item["last_seen"] = max(item["last_seen"], str(row.get("observed_at") or ""))
        for row in period:
            if row.get("type") in {"reception", "response"}:
                item = roster.setdefault(
                    _agent_key(row),
                    {"agent": _agent_key(row), "platforms": set(), "last_seen": ""},
                )
                item["platforms"].add(row.get("platform") or "")

        agents = sorted(roster)
        satisfaction = satisfaction_for_agents(agents, start, end, voc_dir)
        stats = {
            agent: {
                "agent": agent,
                "platforms": [],
                "receptions": 0,
                "first_response_avg_sec": None,
                "avg_response_sec": None,
                "responses_observed": 0,
                "satisfaction": {},
            }
            for agent in agents
        }
        reception_keys: dict[str, set[tuple]] = {agent: set() for agent in agents}
        first_durations: dict[str, list[float]] = {agent: [] for agent in agents}
        all_durations: dict[str, list[float]] = {agent: [] for agent in agents}
        for row in period:
            agent = _agent_key(row)
            if agent not in stats:
                continue
            if row.get("type") == "reception":
                key = str(row.get("conversation_key") or "")
                version = _version_tuple(row.get("extension_version"))
                # Before 0.8.24, local-* keys were derived from transient
                # in-memory ids and could change every second for one chat.
                if (
                    key.startswith("local-")
                    and version < (0, 8, 24)
                ):
                    continue
                if key:
                    reception_keys[agent].add((row.get("date"),row.get("platform"),key))
            elif row.get("type") == "response":
                duration = float(row.get("duration_sec") or 0)
                if not math.isfinite(duration) or duration <= 0:
                    # Historic 0.8.20 builds emitted thousands of zero-second
                    # response samples from repeated DOM mutations. They are
                    # telemetry noise, not real agent responses.
                    continue
                all_durations[agent].append(duration)
                if row.get("is_first"):
                    first_durations[agent].append(duration)

        for agent in agents:
            item = stats[agent]
            item["platforms"] = sorted(platform for platform in roster[agent]["platforms"] if platform)
            item["receptions"] = len(reception_keys[agent])
            if first_durations[agent]:
                item["first_response_avg_sec"] = round(
                    sum(first_durations[agent]) / len(first_durations[agent]), 1
                )
            if all_durations[agent]:
                item["avg_response_sec"] = round(
                    sum(all_durations[agent]) / len(all_durations[agent]), 1
                )
            item["responses_observed"] = len(all_durations[agent])
            item["satisfaction"] = satisfaction.get(agent, {})
        ordered = sorted(
            stats.values(),
            key=lambda item: (-int(item["receptions"]), str(item["agent"])),
        )
        total_receptions = sum(item["receptions"] for item in ordered)
        first_all = [value for values in first_durations.values() for value in values]
        response_all = [value for values in all_durations.values() for value in values]
        feedback_rows = [row for row in period if row.get("type") == "feedback"]
        useful_feedback = sum(row.get("rating") == "useful" for row in feedback_rows)
        adoption_rows = [row for row in period if row.get("type") == "adoption"]
        direct_use = sum(bool(row.get("accepted_without_edit")) for row in adoption_rows)
        satisfaction_rows = [item["satisfaction"] for item in ordered if item.get("satisfaction")]
        rated_total = sum(int(item.get("rated") or 0) for item in satisfaction_rows)
        satisfied_total = sum(int(item.get("satisfied") or 0) for item in satisfaction_rows)
        satisfaction_meta = satisfaction_rows[0] if satisfaction_rows else {}
        return {
            "agents": ordered,
            "totals": {
                "installed_agents": len(ordered),
                "receptions": total_receptions,
                "first_response_avg_sec": round(sum(first_all) / len(first_all), 1)
                if first_all
                else None,
                "avg_response_sec": round(sum(response_all) / len(response_all), 1)
                if response_all
                else None,
                "responses_observed": len(response_all),
                "feedback_total": len(feedback_rows),
                "feedback_useful": useful_feedback,
                "feedback_useful_rate": round(
                    useful_feedback / len(feedback_rows) * 100, 1
                )
                if feedback_rows
                else None,
                "suggestions_adopted": len(adoption_rows),
                "suggestions_direct_use": direct_use,
                "direct_use_rate": round(direct_use / len(adoption_rows) * 100, 1)
                if adoption_rows
                else None,
                "satisfaction": {
                    "rated": rated_total,
                    "satisfied": satisfied_total,
                    "rate": round(satisfied_total / rated_total * 100, 1)
                    if rated_total
                    else None,
                    "scope": satisfaction_meta.get("scope") or "",
                    "as_of": satisfaction_meta.get("as_of") or "",
                },
            },
        }


def build_agent_hourly_card(summary: dict, start: datetime, end: datetime) -> dict:
    start = _local(start)
    end = _local(end)
    agents = list(summary.get("agents") or [])
    totals = summary.get("totals") or {}
    elements = [
        {
            "tag": "div",
            "fields": [
                {"is_short": True, "text": {"tag": "plain_text", "content": f"🕒 统计时段\n{start:%m-%d %H:%M}-{end:%H:%M}"}},
                {"is_short": True, "text": {"tag": "plain_text", "content": f"🧩 装插件客服\n{len(agents)} 人"}},
                {"is_short": True, "text": {"tag": "plain_text", "content": f"💬 合并接待量\n{totals.get('receptions', 0)}"}},
                {"is_short": True, "text": {"tag": "plain_text", "content": f"⏱ 团队首响 / 均响\n{_fmt_seconds(totals.get('first_response_avg_sec'))} / {_fmt_seconds(totals.get('avg_response_sec'))}"}},
            ],
        },
        {"tag": "hr"},
    ]
    if not agents:
        elements.append(
            {
                "tag": "div",
                "text": {
                    "tag": "plain_text",
                    "content": "本时段暂无装插件客服的在线心跳或会话数据。请确认现场已升级到 v0.8.13 并保持七鱼/UD 会话页打开。",
                },
            }
        )
    else:
        lines = []
        for index, item in enumerate(agents, 1):
            platforms = "/".join(
                {"qiyu": "七鱼", "udesk": "UD"}.get(value, value)
                for value in (item.get("platforms") or [])
            )
            sat = item.get("satisfaction") or {}
            if sat.get("rated"):
                prefix = "本小时" if sat.get("scope") == "hour" else "当日"
                sat_text = f"{prefix}满意率 {sat.get('rate')}%（{sat.get('satisfied')}/{sat.get('rated')}）"
                if sat.get("scope") == "day" and sat.get("as_of"):
                    sat_text += f"，源数据截至{sat.get('as_of')}"
            else:
                sat_text = "暂无评价"
            lines.extend(
                [
                    f"{index}. {item.get('agent')}｜{platforms or '工作台'}",
                    (
                        f"   接待量 {item.get('receptions', 0)} ｜ "
                        f"首响 {_fmt_seconds(item.get('first_response_avg_sec'))} ｜ "
                        f"均响 {_fmt_seconds(item.get('avg_response_sec'))} ｜ "
                        f"满意度 {sat_text}"
                    ),
                ]
            )
        elements.append(
            {
                "tag": "div",
                "text": {"tag": "plain_text", "content": "客服通晒\n" + "\n".join(lines)},
            }
        )
    elements.append(
        {
            "tag": "note",
            "elements": [
                {
                    "tag": "plain_text",
                    "content": "口径：接待量与首响/均响由 v0.8.13 插件在客服会话页实时采集；首响为首次客服回复耗时，均响为需要客服回应的消息平均回复耗时。满意度来自七鱼/UDesk只读导出，源数据未覆盖本小时时明确标注为当日最新快照。",
                }
            ],
        }
    )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": f"装插件客服小时通晒 · {start:%H:%M}-{end:%H:%M}"},
        },
        "elements": elements,
    }


class AgentMetricsReportScheduler:
    """Send one installed-agent operations card for each completed hour."""

    def __init__(
        self,
        monitor: AgentMetricsMonitor,
        notifier,
        state_path: str | None = None,
        poll_seconds: int = 20,
        start_worker: bool = True,
        voc_dir: str | None = None,
    ):
        self.monitor = monitor
        self.notifier = notifier
        self.voc_dir = voc_dir
        self.state_path = state_path or os.getenv(
            "BPO_AGENT_REPORT_STATE",
            os.path.join(config.DATA_DIR, "agent_report_state.json"),
        )
        self.poll_seconds = max(5, int(poll_seconds))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._state = self._load_state()
        self._initialized = bool(self._state.get("initialized_at"))
        if start_worker and self.notifier.enabled:
            self._thread = threading.Thread(
                target=self._run, name="agent-metrics-report-scheduler", daemon=True
            )
            self._thread.start()

    def _load_state(self) -> dict:
        try:
            with open(self.state_path, "r", encoding="utf-8") as handle:
                value = json.load(handle)
            return value if isinstance(value, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_state(self) -> None:
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        temp = f"{self.state_path}.tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(self._state, handle, ensure_ascii=False, indent=2)
        os.replace(temp, self.state_path)

    def _period(self, now: datetime) -> tuple[datetime, datetime, str]:
        end = _local(now).replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(hours=1)
        return start, end, f"{start:%Y-%m-%dT%H}"

    def initialize_schedule(self, now: datetime | None = None) -> bool:
        with self._lock:
            if self._initialized:
                return False
            start, _end, key = self._period(now or datetime.now().astimezone())
            self._state["last_hourly"] = key
            self._state["initialized_at"] = _local(now or datetime.now().astimezone()).isoformat(timespec="seconds")
            self._save_state()
            self._initialized = True
            return True

    def send_period(self, start: datetime, end: datetime) -> bool:
        summary = self.monitor.summary(start, end, self.voc_dir)
        card = build_agent_hourly_card(summary, start, end)
        return self.notifier.send_card_now(card, retries=3)

    def run_due(self, now: datetime | None = None) -> bool:
        start, end, key = self._period(now or datetime.now().astimezone())
        with self._lock:
            if self._state.get("last_hourly") == key:
                return False
        if self.send_period(start, end):
            with self._lock:
                self._state["last_hourly"] = key
                self._save_state()
            return True
        return False

    def _run(self) -> None:
        self.initialize_schedule()
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(self.poll_seconds)

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": bool(self.notifier.enabled),
                "running": bool(self._thread and self._thread.is_alive()),
                "initialized": self._initialized,
                "last_hourly": self._state.get("last_hourly", ""),
                "schedule": "每小时整点发送上一小时装插件客服通晒",
            }

    def stop(self) -> None:
        self._stop.set()
