"""Daily 18:00 customer-voice report delivery to Feishu."""
from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime

from . import config, customer_voice
from .feishu_notify import _card_field, _card_note, _text


DEFAULT_REPORT_HOUR = 18


def build_customer_voice_message(data: dict, day: date) -> str:
    summary = data.get("summary") or {}
    lines = [
        f"【客户之声日报】{day:%Y-%m-%d}",
        (
            f"去重会话 {summary.get('sessions', 0)}"
            f" · 七鱼 {summary.get('qiyu', 0)}"
            f" · UDesk {summary.get('udesk', 0)}"
        ),
        (
            f"负向情绪 {summary.get('negative_rate', 0)}%"
            f" · 报警会话 {summary.get('alarm_rate', 0)}%"
        ),
    ]
    if not summary.get("sessions"):
        lines.append("截至 18:00，当天数据尚未同步或暂无会话。")
        return "\n".join(lines)
    for project in data.get("projects") or []:
        lines.append(
            f"{project.get('name')}：{project.get('sessions', 0)} 会话"
            f"，负向 {project.get('negative_rate', 0)}%"
            f"，报警 {project.get('alarm_rate', 0)}%"
        )
    lines.append("重点问题：")
    for index, issue in enumerate((data.get("issues") or [])[:5], 1):
        lines.append(
            f"{index}. [{issue.get('priority')}] {issue.get('title')}"
            f" · {issue.get('sessions', 0)} 会话"
        )
    return "\n".join(lines)


def build_customer_voice_card(
    data: dict,
    day: date,
    *,
    preview: bool = False,
    cutoff_label: str = "截至 18:00",
) -> dict:
    summary = data.get("summary") or {}
    projects = data.get("projects") or []
    issues = data.get("issues") or []
    actions = data.get("actions") or []
    has_data = bool(summary.get("sessions"))
    has_risk = any(item.get("priority") == "P1" for item in issues)
    template = "orange" if has_risk else "blue" if has_data else "green"

    period_note = "最新完整数据 · 排版预览" if preview else cutoff_label
    elements = [
        {
            "tag": "div",
            "text": {
                "tag": "plain_text",
                "content": f"📅 统计日期\n{day:%Y年%m月%d日} · {period_note}",
            },
        },
        {
            "tag": "div",
            "fields": [
                _card_field("💬 去重会话", summary.get("sessions", 0)),
                _card_field("🟦 七鱼", summary.get("qiyu", 0)),
                _card_field("🟨 UDesk", summary.get("udesk", 0)),
                _card_field("🌡️ 负向情绪", f"{summary.get('negative_rate', 0)}%"),
                _card_field("🚨 报警会话", f"{summary.get('alarm_rate', 0)}%"),
                _card_field(
                    "✅ 一解率",
                    f"{summary.get('first_resolution_rate')}%"
                    if summary.get("first_resolution_rate") is not None
                    else "暂无样本",
                ),
            ],
        },
    ]

    if not has_data:
        elements.extend(
            [
                {"tag": "hr"},
                {
                    "tag": "div",
                    "text": {
                        "tag": "plain_text",
                        "content": f"⏳ {cutoff_label}，当天数据尚未同步或暂无会话。\n日报不会使用其他日期的数据代替当天结果。",
                    },
                },
            ]
        )
    else:
        by_project = {item.get("id"): item for item in projects}
        project_styles = (
            ("egg_duck", "🦆 超能下蛋鸭"),
            ("speed_rush", "🏁 一路狂飙"),
        )
        columns = []
        for project_id, heading in project_styles:
            project = by_project.get(project_id) or {
                "id": project_id,
                "name": heading.split(" ", 1)[-1],
                "sessions": 0,
                "qiyu": 0,
                "udesk": 0,
                "negative": 0,
                "negative_rate": 0,
                "alarms": 0,
                "alarm_rate": 0,
                "first_resolution_rate": 0,
            }
            project_issues = [
                item for item in issues if item.get("project") == project_id
            ][:4]
            project_actions = [
                item for item in actions if item.get("project") in {project_id, "all"}
            ][:3]
            section_elements = [
                {
                    "tag": "div",
                    "text": {
                        "tag": "plain_text",
                        "content": f"{heading}\n{project.get('sessions', 0)} 个去重会话",
                    },
                },
                {
                    "tag": "div",
                    "fields": [
                        _card_field("🟦 七鱼", project.get("qiyu", 0)),
                        _card_field("🟨 UDesk", project.get("udesk", 0)),
                        _card_field("🌡️ 负向", f"{project.get('negative_rate', 0)}%"),
                        _card_field("🚨 报警", f"{project.get('alarm_rate', 0)}%"),
                        _card_field(
                            "✅ 一解率",
                            f"{project.get('first_resolution_rate')}%"
                            if project.get("first_resolution_rate") is not None
                            else "暂无样本",
                        ),
                        _card_field(
                            "🧾 抱怨/生气",
                            project.get("negative", 0),
                        ),
                    ],
                },
            ]
            issue_lines = ["⚠️ 当日重点"]
            if project_issues:
                for index, issue in enumerate(project_issues, 1):
                    issue_lines.append(
                        f"{index}. [{_text(issue.get('priority'), 4)}] "
                        f"{_text(issue.get('title'), 80)}"
                        f" · {issue.get('sessions', 0)}"
                    )
            else:
                issue_lines.append("暂无达到阈值的重点问题")
            section_elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "plain_text",
                        "content": "\n".join(issue_lines),
                    },
                }
            )

            action_lines = ["🎯 待甲方拍板"]
            if project_actions:
                for index, action in enumerate(project_actions, 1):
                    action_lines.append(
                        f"{index}. {_text(action.get('title'), 80)}"
                        f"\n　{_text(action.get('owner') or '待确认', 28)}"
                        f"｜{_text(action.get('status') or '待确认', 18)}"
                    )
            else:
                action_lines.append("暂无待决策事项")
            section_elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "plain_text",
                        "content": "\n".join(action_lines),
                    },
                }
            )
            columns.append(
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "vertical_align": "top",
                    "elements": section_elements,
                }
            )
        elements.extend(
            [
                {"tag": "hr"},
                {
                    "tag": "column_set",
                    "flex_mode": "none",
                    "background_style": "grey",
                    "horizontal_spacing": "default",
                    "columns": columns,
                },
            ]
        )

    elements.append(
        _card_note("波克客服智能中台 · 每日客户之声｜全量统计，重点问题根因待后台核实")
    )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {
                "tag": "plain_text",
                "content": f"客户之声日报 · {day:%m月%d日}",
            },
        },
        "elements": elements,
    }


class CustomerVoiceReportScheduler:
    """Send one customer-voice report per day, restart-safe."""

    def __init__(
        self,
        notifier,
        state_path: str | None = None,
        report_hour: int | None = None,
        poll_seconds: int = 20,
        start_worker: bool = True,
    ):
        self.notifier = notifier
        self.state_path = state_path or os.getenv(
            "BPO_VOC_REPORT_STATE",
            os.path.join(config.VOC_DIR, "daily_report_state.json"),
        )
        try:
            configured_hour = int(
                os.getenv("BPO_VOC_REPORT_HOUR", str(DEFAULT_REPORT_HOUR))
            )
        except ValueError:
            configured_hour = DEFAULT_REPORT_HOUR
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
                name="customer-voice-report-scheduler",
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
        with self._lock:
            return {
                "enabled": bool(self.notifier.enabled),
                "running": bool(self._thread and self._thread.is_alive()),
                "schedule": f"每天 {self.report_hour:02d}:00 发送当天客户之声",
                "last_day": self._state.get("last_day", ""),
                "last_sent_at": self._state.get("last_sent_at", ""),
                "last_error": self._last_error,
            }

    def _due_day(self, now: datetime) -> date | None:
        now = now.astimezone()
        return now.date() if now.hour >= self.report_hour else None

    def initialize_schedule(self, now: datetime | None = None) -> bool:
        """Avoid sending an overdue report immediately after a restart."""
        with self._lock:
            if self._initialized:
                return False
            now = (now or datetime.now().astimezone()).astimezone()
            due_day = self._due_day(now)
            if due_day is not None:
                self._state["last_day"] = due_day.isoformat()
            self._state["initialized_at"] = now.isoformat(timespec="seconds")
            self._save_state()
            self._initialized = True
            return True

    def send_day(self, day: date, *, cutoff_label: str = "") -> bool:
        start = day.isoformat()
        data = customer_voice.report(
            grain="day",
            project="all",
            audience="client",
            start=start,
            end=start,
        )
        if not cutoff_label:
            now = datetime.now().astimezone()
            cutoff_label = (
                f"截至 {now:%H:%M}" if day == now.date() else "截至 18:00"
            )
        card = build_customer_voice_card(data, day, cutoff_label=cutoff_label)
        return self.notifier.send_card_now(card, retries=3)

    def run_due(self, now: datetime | None = None) -> list[str]:
        due_day = self._due_day(now or datetime.now().astimezone())
        if due_day is None:
            return []
        key = due_day.isoformat()
        with self._lock:
            if self._state.get("last_day") == key:
                return []
        try:
            if not self.send_day(
                due_day,
                cutoff_label=f"截至 {self.report_hour:02d}:00",
            ):
                return []
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._last_error = str(exc)[:500]
            return []
        with self._lock:
            self._state["last_day"] = key
            self._state["last_sent_at"] = datetime.now().astimezone().isoformat(
                timespec="seconds"
            )
            self._save_state()
            self._last_error = ""
        return ["customer_voice_daily"]

    def _run(self) -> None:
        self.initialize_schedule()
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(self.poll_seconds)

    def stop(self) -> None:
        self._stop.set()
