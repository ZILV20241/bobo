"""Scheduled hourly and daily Feishu quality summaries."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta

from . import config
from .digital_supervisor import get_service_hours
from .feishu_notify import build_dual_report_card, build_summary_card


DEFAULT_DAILY_HOUR = 9
DEFAULT_DUAL_REPORT_HOUR = 18
# 客服服务时间：自动播报只在这个时间窗口内发送（09:00-18:59 允许，18:00 是最后一次）。
SERVICE_START_HOUR = 9
SERVICE_END_HOUR = 18


def _service_hours() -> tuple[int, int]:
    try:
        start, end = get_service_hours()
        start = max(0, min(23, int(start)))
        end = max(0, min(23, int(end)))
        if end <= start:
            return SERVICE_START_HOUR, SERVICE_END_HOUR
        return start, end
    except Exception:  # noqa: BLE001
        return SERVICE_START_HOUR, SERVICE_END_HOUR


def _local_datetime(value: datetime) -> datetime:
    return value.astimezone()


def _hour_label(value: datetime) -> str:
    return f"{value:%H}:00-{value + timedelta(hours=1):%H}:00"


def build_report_message(
    kind: str,
    summary: dict,
    start: datetime,
    end: datetime,
) -> str:
    start = _local_datetime(start)
    end = _local_datetime(end)
    if kind == "hourly":
        title = f"【客服质检小时报】{start:%Y-%m-%d} {_hour_label(start)}"
    elif kind == "daily":
        title = f"【客服质检日报】{start:%Y-%m-%d}"
    else:
        raise ValueError("unsupported report kind")

    levels = summary.get("levels") or {}
    lines = [
        title,
        (
            f"事件 {summary.get('events', 0)} · 错误点 {summary.get('issues', 0)}"
            f" · 错别字 {summary.get('typos', 0)} · 涉及坐席 {summary.get('agents', 0)}"
        ),
        (
            f"等级：A {levels.get('A', 0)}｜B {levels.get('B', 0)}"
            f"｜C {levels.get('C', 0)}"
        ),
    ]
    if not summary.get("issues"):
        lines.append("本时段未记录到质检错误点。")
        return "\n".join(lines)

    agents = summary.get("by_agent") or []
    if agents:
        lines.append(
            "坐席分布："
            + "；".join(
                f"{item.get('agent')} {item.get('count')}" for item in agents[:5]
            )
        )
    issues = summary.get("by_issue") or []
    if issues:
        lines.append(
            "高频问题："
            + "；".join(
                f"{item.get('name')} {item.get('count')}" for item in issues[:5]
            )
        )
    categories = summary.get("by_category") or []
    if categories:
        lines.append(
            "问题分类："
            + "；".join(
                f"{item.get('category')} {item.get('count')}"
                for item in categories[:5]
            )
        )
    lines.append("请相关坐席结合明细及时复盘和修正。")
    return "\n".join(lines)


class FeishuReportScheduler:
    """Send one report per completed period, with restart-safe state."""

    def __init__(
        self,
        monitor,
        notifier,
        state_path: str | None = None,
        daily_hour: int | None = None,
        poll_seconds: int = 20,
        start_worker: bool = True,
        summary_provider=None,
    ):
        self.monitor = monitor
        self.notifier = notifier
        self.summary_provider = summary_provider
        self.state_path = state_path or os.getenv(
            "BPO_FEISHU_REPORT_STATE",
            os.path.join(config.DATA_DIR, "feishu_report_state.json"),
        )
        try:
            configured_hour = int(
                os.getenv("BPO_FEISHU_DAILY_HOUR", str(DEFAULT_DAILY_HOUR))
            )
        except ValueError:
            configured_hour = DEFAULT_DAILY_HOUR
        self.daily_hour = max(
            0,
            min(
                23,
                daily_hour if daily_hour is not None else configured_hour,
            ),
        )
        self.poll_seconds = max(5, poll_seconds)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._last_error = ""
        self._state = self._load_state()
        self._initialized = bool(self._state.get("initialized_at"))
        if start_worker and self.notifier.enabled:
            self._thread = threading.Thread(
                target=self._run,
                name="feishu-report-scheduler",
                daemon=True,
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

    def status(self) -> dict:
        start_hour, end_hour = _service_hours()
        with self._lock:
            return {
                "enabled": bool(self.notifier.enabled),
                "running": bool(self._thread and self._thread.is_alive()),
                "initialized": self._initialized,
                "initialized_at": self._state.get("initialized_at", ""),
                "hourly": "每小时整点发送上一小时总结",
                "daily": f"每天 {self.daily_hour:02d}:00 发送前一日总结",
                "service_hours": f"{start_hour:02d}:00-{end_hour:02d}:00（仅服务时段播报）",
                "last_hourly": self._state.get("last_hourly", ""),
                "last_daily": self._state.get("last_daily", ""),
                "last_error": self._last_error,
            }

    def _periods(self, now: datetime) -> list[tuple[str, datetime, datetime, str]]:
        now = _local_datetime(now)
        current_hour = now.replace(minute=0, second=0, microsecond=0)
        hourly_start = current_hour - timedelta(hours=1)
        periods = []
        start_hour, end_hour = _service_hours()
        # 小时报只覆盖服务时间内的整点小时（09:00-18:00 共 9 个小时）。
        if start_hour <= hourly_start.hour < end_hour:
            periods.append(
                (
                    "hourly",
                    hourly_start,
                    current_hour,
                    f"{hourly_start:%Y-%m-%dT%H}",
                )
            )
        if self.daily_hour <= now.hour <= end_hour:
            today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            daily_start = today - timedelta(days=1)
            periods.append(
                (
                    "daily",
                    daily_start,
                    today,
                    f"{daily_start:%Y-%m-%d}",
                )
            )
        return periods

    def initialize_schedule(self, now: datetime | None = None) -> bool:
        """Baseline the current period without sending historical reports."""
        with self._lock:
            if self._initialized:
                return False
            now = _local_datetime(now or datetime.now().astimezone())
            for kind, _start, _end, key in self._periods(now):
                self._state[f"last_{kind}"] = key
            self._state["initialized_at"] = now.isoformat(timespec="seconds")
            self._save_state()
            self._initialized = True
            return True

    def send_period(self, kind: str, start: datetime, end: datetime) -> bool:
        provider = self.summary_provider or self.monitor.period_summary
        summary = provider(start, end)
        card = build_summary_card(kind, summary, start, end)
        return self.notifier.send_card_now(card, retries=3)

    def run_due(self, now: datetime | None = None) -> list[str]:
        sent = []
        for kind, start, end, key in self._periods(now or datetime.now().astimezone()):
            state_key = f"last_{kind}"
            with self._lock:
                if self._state.get(state_key) == key:
                    continue
            try:
                if self.send_period(kind, start, end):
                    with self._lock:
                        self._state[state_key] = key
                        self._save_state()
                        self._last_error = ""
                    sent.append(kind)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._last_error = str(exc)[:500]
        return sent

    def _run(self) -> None:
        self.initialize_schedule()
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(self.poll_seconds)

    def stop(self) -> None:
        self._stop.set()


class DualQcReportScheduler:
    """Send the daily dual-version QC report to Feishu.

    At report_hour each day it sends two separate cards:
    - 草稿问题版（发送前提醒）
    - 已发出问题版（只统计确认已发送的消息）
    """

    def __init__(
        self,
        monitor,
        notifier,
        state_path: str | None = None,
        report_hour: int | None = None,
        poll_seconds: int = 20,
        start_worker: bool = True,
        confirmed_sent_provider=None,
    ):
        self.monitor = monitor
        self.notifier = notifier
        self.confirmed_sent_provider = confirmed_sent_provider
        self.state_path = state_path or os.getenv(
            "BPO_DUAL_REPORT_STATE",
            os.path.join(config.DATA_DIR, "qc_dual_report_state.json"),
        )
        try:
            configured_hour = int(
                os.getenv("BPO_DUAL_REPORT_HOUR", str(DEFAULT_DUAL_REPORT_HOUR))
            )
        except ValueError:
            configured_hour = DEFAULT_DUAL_REPORT_HOUR
        self.report_hour = max(
            0,
            min(
                23,
                report_hour if report_hour is not None else configured_hour,
            ),
        )
        self.poll_seconds = max(5, poll_seconds)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._last_error = ""
        self._state = self._load_state()
        self._initialized = bool(self._state.get("initialized_at"))
        if start_worker and self.notifier.enabled:
            self._thread = threading.Thread(
                target=self._run,
                name="qc-dual-report-scheduler",
                daemon=True,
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

    def status(self) -> dict:
        start_hour, end_hour = _service_hours()
        with self._lock:
            return {
                "enabled": bool(self.notifier.enabled),
                "running": bool(self._thread and self._thread.is_alive()),
                "initialized": self._initialized,
                "initialized_at": self._state.get("initialized_at", ""),
                "schedule": f"每天 {self.report_hour:02d}:00 发送当天双版质检（草稿问题版 + 已发出问题版）",
                "service_hours": f"{start_hour:02d}:00-{end_hour:02d}:00（仅服务时段播报）",
                "report_hour": self.report_hour,
                "last_draft_day": self._state.get("last_draft_day", ""),
                "last_sent_day": self._state.get("last_sent_day", ""),
                "last_error": self._last_error,
            }

    def initialize_schedule(self, now: datetime | None = None) -> bool:
        """Baseline today's key after report_hour so restart does not resend."""
        with self._lock:
            if self._initialized:
                return False
            now = _local_datetime(now or datetime.now().astimezone())
            if now.hour >= self.report_hour:
                key = now.date().isoformat()
                self._state.setdefault("last_draft_day", key)
                self._state.setdefault("last_sent_day", key)
            self._state["initialized_at"] = now.isoformat(timespec="seconds")
            self._save_state()
            self._initialized = True
            return True

    def run_due(self, now: datetime | None = None) -> list[str]:
        now = _local_datetime(now or datetime.now().astimezone())
        start_hour, end_hour = _service_hours()
        if not (start_hour <= now.hour <= end_hour):
            return []
        if now.hour < self.report_hour:
            return []
        day_key = now.date().isoformat()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        sent = []
        for variant, state_key in (
            ("draft", "last_draft_day"),
            ("sent", "last_sent_day"),
        ):
            with self._lock:
                if self._state.get(state_key) == day_key:
                    continue
            try:
                if variant == "sent" and self.confirmed_sent_provider:
                    summary = self.confirmed_sent_provider(start, now)
                else:
                    summary = self.monitor.period_summary(
                        start,
                        now,
                        state=variant,
                    )
                card = build_dual_report_card(variant, summary, start, now)
                if self.notifier.send_card_now(card, retries=3):
                    with self._lock:
                        self._state[state_key] = day_key
                        self._save_state()
                        self._last_error = ""
                    sent.append(variant)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._last_error = str(exc)[:500]
        return sent

    def _run(self) -> None:
        self.initialize_schedule()
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(self.poll_seconds)

    def stop(self) -> None:
        self._stop.set()
