"""Asynchronous Feishu group notifications for realtime quality alerts."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta


FALLBACK_WEBHOOK = ""
MAX_ISSUES_IN_MESSAGE = 8
MAX_QUEUE_SIZE = 200
PLATFORM_LABELS = {"udesk": "UD", "qiyu": "七鱼"}
LEVEL_LABELS = {"A": "A级红线线索", "B": "B级待复核", "C": "C级改进建议"}
LEVEL_TEMPLATES = {"A": "red", "B": "orange", "C": "blue"}


def _text(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def build_event_message(event: dict) -> str:
    """Build a concise, group-readable alert without full conversations."""
    issues = list(event.get("issues") or [])
    sent = str(event.get("message_state") or "draft").lower() == "sent"
    counts = event.get("counts") or {}
    level = next((item for item in ("A", "B", "C") if counts.get(item)), "C")
    summary = LEVEL_LABELS.get(level, f"{level}级")
    platform = PLATFORM_LABELS.get(
        str(event.get("platform") or "").lower(),
        _text(event.get("platform"), 20) or "未标注",
    )
    lines = [
        f"【波克客服实时质检】{summary} · {len(issues)} 项规则命中",
        f"时间：{_text(event.get('received_at'), 40) or '未知'}",
        f"坐席：{_text(event.get('agent'), 80) or '未识别坐席'}",
        f"平台：{platform}",
        f"项目：{_text(event.get('project'), 80) or '自动（未识别）'}",
        f"{'已发送内容' if sent else '草稿'}：{_text(event.get('draft_excerpt'), 260) or '（空）'}",
        "规则命中：",
    ]
    for index, issue in enumerate(issues[:MAX_ISSUES_IN_MESSAGE], 1):
        issue_level = _text(issue.get("level"), 1).upper() or "C"
        name = _text(issue.get("name"), 120) or "未命名问题"
        category = _text(issue.get("category"), 80) or "其他"
        lines.append(f"{index}. [{issue_level}] {name}（{category}）")
        message = _text(issue.get("message"), 360)
        evidence = _text(issue.get("evidence"), 240)
        replacement = _text(issue.get("replacement"), 160)
        if message:
            lines.append(f"   说明：{message}")
        if evidence:
            suffix = f" → {replacement}" if replacement else ""
            lines.append(f"   命中：{evidence}{suffix}")
        elif replacement:
            lines.append(f"   建议：{replacement}")
    remaining = len(issues) - MAX_ISSUES_IN_MESSAGE
    if remaining > 0:
        lines.append(f"另有 {remaining} 项规则命中，请到中台核实。")
    lines.append(
        "请相关坐席复核已发送内容，并在后续接待中纠正。"
        if sent
        else "请相关坐席及时核对并修正草稿。"
    )
    return "\n".join(lines)


def _card_field(label: str, value, limit: int = 100) -> dict:
    return {
        "is_short": True,
        "text": {
            "tag": "lark_md",
            "content": f"**{label}**\n{_text(value, limit)}",
        },
    }


def _card_note(text: str) -> dict:
    return {
        "tag": "note",
        "elements": [{"tag": "plain_text", "content": text}],
    }


def build_event_card(event: dict) -> dict:
    issues = list(event.get("issues") or [])
    sent = str(event.get("message_state") or "draft").lower() == "sent"
    counts = event.get("counts") or {}
    level = next((item for item in ("A", "B", "C") if counts.get(item)), "C")
    level_label = LEVEL_LABELS.get(level, f"{level}级")
    platform = PLATFORM_LABELS.get(
        str(event.get("platform") or "").lower(),
        _text(event.get("platform"), 20) or "未标注",
    )
    draft = _text(event.get("draft_excerpt"), 320) or "（空）"
    elements = [
        {
            "tag": "div",
            "fields": [
                _card_field("👤 坐席", event.get("agent") or "未识别坐席"),
                _card_field("💬 平台", platform),
                _card_field("🎮 项目", event.get("project") or "自动（未识别）"),
                _card_field("🕒 时间", _text(event.get("received_at"), 40) or "未知", 60),
            ],
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"**📨 已发送内容**\n> {draft}"
                    if sent
                    else f"**📝 草稿摘要**\n> {draft}"
                ),
            },
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": f"**⚠️ 命中问题 · {len(issues)} 项**",
            },
        },
    ]
    markers = {"A": "🔴", "B": "🟠", "C": "🔵"}
    for index, issue in enumerate(issues[:MAX_ISSUES_IN_MESSAGE], 1):
        issue_level = _text(issue.get("level"), 1).upper() or "C"
        name = _text(issue.get("name"), 120) or "未命名问题"
        category = _text(issue.get("category"), 80) or "其他"
        lines = [
            f"{markers.get(issue_level, '⚪')} **{index}. {name}**",
            f"{LEVEL_LABELS.get(issue_level, issue_level + '级')} · {category}",
        ]
        if issue.get("message"):
            lines.append(_text(issue.get("message"), 360))
        if issue.get("evidence"):
            evidence = _text(issue.get("evidence"), 240)
            replacement = _text(issue.get("replacement"), 160)
            if replacement:
                evidence = f"{evidence} → {replacement}"
            lines.append(f"命中：`{evidence}`")
        elif issue.get("replacement"):
            lines.append(f"建议：{_text(issue.get('replacement'), 160)}")
        elements.append(
            {
                "tag": "div",
                "text": {"tag": "lark_md", "content": "\n".join(lines)},
            }
        )
    remaining = len(issues) - MAX_ISSUES_IN_MESSAGE
    if remaining > 0:
        elements.append(
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"➕ 另有 **{remaining}** 项规则命中，请到中台复核。",
                },
            }
        )
    elements.append({"tag": "hr"})
    elements.append(
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    "**✅ 建议动作**\n请相关坐席复核已发送内容，并在后续接待中纠正。"
                    if sent
                    else "**✅ 建议动作**\n请相关坐席及时核对并修正草稿。"
                ),
            },
        }
    )
    elements.append(_card_note("波克客服智能中台 · 实时质检自动播报"))
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": LEVEL_TEMPLATES.get(level, "blue"),
            "title": {
                "tag": "plain_text",
                "content": f"实时质检提醒 · {level_label}",
            },
        },
        "elements": elements,
    }


def build_quality_result_card(finding: dict, event_type: str = "confirmed") -> dict:
    """Build a group card for a QC-reviewed formal result or appeal update."""
    outcome = str(event_type or "confirmed").lower()
    final_level = str(finding.get("final_level") or "").upper()
    ai_level = str(finding.get("ai_level") or "C").upper()
    level = final_level or ai_level
    if outcome == "appeal_accepted":
        template = "green"
        title = "质检更正 · 员工申诉通过并撤销"
    elif outcome == "appeal_rejected":
        template = "orange"
        title = f"申诉复核 · 维持 {level} 类"
    else:
        template = LEVEL_TEMPLATES.get(level, "blue")
        title = f"质检确认 · {level} 类"
    platform = PLATFORM_LABELS.get(
        str(finding.get("platform") or "").lower(),
        _text(finding.get("platform"), 20) or "未标注",
    )
    deduction = int(finding.get("deduction") or 0)
    elements = [
        {
            "tag": "div",
            "fields": [
                _card_field("👤 客服", finding.get("agent") or "未识别坐席"),
                _card_field("💬 平台", platform),
                _card_field("🎮 项目", finding.get("project") or "自动（未识别）"),
                _card_field("🕒 时间", _text(finding.get("received_at"), 40) or "未知", 60),
                _card_field("📌 规则", finding.get("issue_name") or "未命名问题", 120),
                _card_field(
                    "⚖️ 定级 / 扣分",
                    f"{final_level or '已撤销'} 类 / {deduction} 分",
                    60,
                ),
            ],
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    "**📨 已发送内容**\n"
                    f"> {_text(finding.get('message_excerpt'), 360) or '（空）'}"
                ),
            },
        },
    ]
    details = []
    if finding.get("evidence"):
        details.append(f"**命中证据**：{_text(finding.get('evidence'), 220)}")
    if finding.get("review_note"):
        details.append(f"**质检说明**：{_text(finding.get('review_note'), 500)}")
    elif finding.get("issue_message"):
        details.append(
            f"**规则说明**：{_text(finding.get('issue_message'), 500)}"
        )
    if finding.get("appeal_resolution_note"):
        details.append(
            f"**申诉复核意见**：{_text(finding.get('appeal_resolution_note'), 500)}"
        )
    if details:
        elements.extend([
            {"tag": "hr"},
            {"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(details)}},
        ])
    elements.append(_card_note(
        "波克客服内部质检 · 每条正式结果同步到群；未复核的 AI 线索不在此播报"
    ))
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": elements,
    }


def build_cluster_card(alert: dict) -> dict:
    project = _text(alert.get("project"), 80) or "未识别项目"
    issue_name = _text(alert.get("issue_name"), 120) or "未命名问题"
    count = int(alert.get("count") or 0)
    threshold = int(alert.get("threshold") or 3)
    samples = list(alert.get("samples") or alert.get("sample_drafts") or [])
    template = "red" if count >= max(5, threshold + 2) else "orange"

    elements = [
        {
            "tag": "div",
            "fields": [
                _card_field("🎮 项目", project),
                _card_field("🔥 高频问题", issue_name),
                _card_field("💬 当日会话", f"{count} 个"),
                _card_field("🚨 预警阈值", f"{threshold} 个会话"),
                _card_field("🟠 首次出现", _text(alert.get("first_seen"), 40)),
                _card_field("🕒 最近出现", _text(alert.get("latest_seen"), 40)),
            ],
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"今日已有 {count} 个买家会话集中反馈「{issue_name}」，"
                    f"已达到 {threshold} 个会话的预警阈值。\n"
                    "这是买家问题聚集提醒，不是客服质检扣分。请优先核查是否为集中故障、"
                    "活动规则变化、权益到账或集中咨询点，并准备统一解释。"
                ),
            },
        },
    ]
    if samples:
        elements.append({"tag": "hr"})
        sample_lines = []
        for index, item in enumerate(samples[-3:], 1):
            if isinstance(item, dict):
                time_text = _text(item.get("time"), 12)
                sample_text = _text(item.get("text"), 180)
                sample_lines.append(
                    f"{index}. {time_text + ' ' if time_text else ''}{sample_text}"
                )
            else:
                sample_lines.append(f"{index}. {_text(item, 180)}")
        elements.append(
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": "**🗣 最近买家反馈样本**\n" + "\n".join(sample_lines),
                },
            }
        )
    elements.append(_card_note("波克客服智能中台 · 买家高频问题预警"))
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {
                "tag": "plain_text",
                "content": f"买家高频问题预警 · 当日第 {count} 个会话",
            },
        },
        "elements": elements,
    }


def build_summary_card(
    kind: str,
    summary: dict,
    start: datetime,
    end: datetime,
) -> dict:
    start = start.astimezone()
    end = end.astimezone()
    if kind == "hourly":
        title = f"📊 质检小时报 · {start:%H:%M}-{end:%H:%M}"
        period = f"{start:%Y-%m-%d} {start:%H:%M}-{end:%H:%M}"
    elif kind == "daily":
        title = f"📊 质检日报 · {start:%m月%d日}"
        period = f"{start:%Y-%m-%d} 全天"
    else:
        raise ValueError("unsupported report kind")
    levels = summary.get("levels") or {}
    if levels.get("A"):
        template = "red"
    elif levels.get("B"):
        template = "orange"
    elif summary.get("issues"):
        template = "blue"
    else:
        template = "green"
    elements = [
        {
            "tag": "div",
            "text": {"tag": "lark_md", "content": f"🗓 **统计周期**　{period}"},
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "fields": [
                _card_field("📨 事件", summary.get("events", 0)),
                _card_field("⚠️ 规则命中", summary.get("issues", 0)),
                _card_field("✏️ 错别字", summary.get("typos", 0)),
                _card_field("👥 涉及坐席", summary.get("agents", 0)),
                _card_field("🔴 A级线索", levels.get("A", 0)),
                _card_field("🟠🟦 B / C级", f"{levels.get('B', 0)} / {levels.get('C', 0)}"),
            ],
        },
    ]
    if not summary.get("issues"):
        elements.append({"tag": "hr"})
        elements.append(
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": "✅ **本时段未记录到质检规则命中**",
                },
            }
        )
    else:
        distributions = [
            ("坐席分布", summary.get("by_agent") or [], "agent"),
            ("高频问题", summary.get("by_issue") or [], "name"),
            ("问题分类", summary.get("by_category") or [], "category"),
        ]
        for label, values, key in distributions:
            if not values:
                continue
            elements.append({"tag": "hr"})
            lines = [f"**📌 {label}**"]
            for index, item in enumerate(values[:6], 1):
                lines.append(
                    f"{index}. {_text(item.get(key), 100)} · **{item.get('count', 0)}**"
                )
            elements.append(
                {
                    "tag": "div",
                    "text": {"tag": "lark_md", "content": "\n".join(lines)},
                }
            )
        coaching = summary.get("coaching") or []
        if coaching:
            elements.append({"tag": "hr"})
            training_lines = ["**🎓 本期短培训**"]
            for index, item in enumerate(coaching[:3], 1):
                wrong = _text(item.get("wrong"), 80)
                correct = _text(item.get("correct"), 80)
                rule = _text(item.get("rule"), 140)
                training_lines.append(
                    f"**{index}. {item.get('name')}**（{item.get('count', 0)}次）"
                )
                if wrong:
                    training_lines.append(f"> 错误/命中：{wrong}")
                if correct:
                    training_lines.append(f"> 正确示例：{correct}")
                if rule:
                    training_lines.append(f"> 判断规则：{rule}")
            elements.append(
                {
                    "tag": "div",
                    "text": {"tag": "lark_md", "content": "\n".join(training_lines)},
                }
            )
    elements.append(_card_note("波克客服智能中台 · 自动质检总结"))
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": elements,
    }


def build_dual_report_card(
    variant: str,
    summary: dict,
    start: datetime,
    end: datetime,
) -> dict:
    """Build one card of the daily dual-version QC report.

    variant="draft": pre-send draft reminders (not sent messages).
    variant="sent": issues that were actually sent to customers.
    """
    start = start.astimezone()
    end = end.astimezone()
    variant = (variant or "sent").lower()
    if variant == "draft":
        title = f"📝 质检日报 · 草稿问题版（发送前提醒） · {start:%m月%d日}"
        footer = "波克客服智能中台 · 草稿规则命中版（发送前提醒，不代表已发出）"
        empty_text = "✅ **今日未记录到草稿问题（发送前提醒）**"
    elif variant == "sent":
        title = f"📤 质检日报 · 已发出问题版 · {start:%m月%d日}"
        footer = "波克客服智能中台 · 已发出规则命中版（B/C为AI待复核，不作直接处罚结论）"
        empty_text = "✅ **今日未记录到已发出的质检问题**"
    else:
        raise ValueError("unsupported dual report variant")
    levels = summary.get("levels") or {}
    if levels.get("A"):
        template = "red"
    elif levels.get("B"):
        template = "orange"
    elif summary.get("issues"):
        template = "blue"
    else:
        template = "green"
    period = f"{start:%Y-%m-%d} 00:00 至 {end:%H:%M}"
    elements = [
        {
            "tag": "div",
            "text": {"tag": "lark_md", "content": f"🗓 **统计周期**　{period}"},
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "fields": [
                _card_field("📨 记录", summary.get("events", 0)),
                _card_field("⚠️ 规则命中", summary.get("issues", 0)),
                _card_field("✏️ 错别字", summary.get("typos", 0)),
                _card_field("👥 涉及坐席", summary.get("agents", 0)),
                _card_field("🔴 A级线索", levels.get("A", 0)),
                _card_field("🟠待复核 / 🔵建议", f"{levels.get('B', 0)} / {levels.get('C', 0)}"),
            ],
        },
    ]
    if not summary.get("issues"):
        elements.append({"tag": "hr"})
        elements.append(
            {"tag": "div", "text": {"tag": "lark_md", "content": empty_text}}
        )
    else:
        distributions = [
            ("坐席分布", summary.get("by_agent") or [], "agent"),
            ("高频问题", summary.get("by_issue") or [], "name"),
            ("问题分类", summary.get("by_category") or [], "category"),
        ]
        for label, values, key in distributions:
            if not values:
                continue
            elements.append({"tag": "hr"})
            lines = [f"**📌 {label}**"]
            for index, item in enumerate(values[:6], 1):
                lines.append(
                    f"{index}. {_text(item.get(key), 100)} · **{item.get('count', 0)}**"
                )
            elements.append(
                {
                    "tag": "div",
                    "text": {"tag": "lark_md", "content": "\n".join(lines)},
                }
            )
    elements.append(_card_note(footer))
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": elements,
    }


def build_text_card(title: str, text: str, template: str = "blue") -> dict:
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": _text(title, 80)},
        },
        "elements": [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": _text(text, 6000),
                },
            },
            _card_note("波克客服智能中台 · 自动播报"),
        ],
    }


def _post_json(webhook: str, payload: dict, timeout: float) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        webhook,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", "replace")
    try:
        result = json.loads(body) if body else {}
    except json.JSONDecodeError:
        result = {"raw": body[:200]}
    code = result.get("code", result.get("StatusCode", 0))
    if code not in (0, None):
        raise RuntimeError(
            f"Feishu webhook rejected message: code={code}, msg={result.get('msg') or result.get('StatusMessage') or ''}"
        )
    return result


class FeishuNotifier:
    """Queue Feishu alerts so network latency never blocks the reply API."""

    def __init__(
        self,
        webhook: str | None = None,
        signing_secret: str | None = None,
        sender=None,
        bot_sender=None,
        timeout: float = 6.0,
        enable_worker: bool = True,
    ):
        self.webhook = (
            webhook
            if webhook is not None
            else os.getenv("BPO_FEISHU_WEBHOOK", FALLBACK_WEBHOOK)
        ).strip()
        self.signing_secret = (
            signing_secret
            if signing_secret is not None
            else os.getenv("BPO_FEISHU_WEBHOOK_SIGNING_SECRET", "")
        ).strip()
        self.timeout = timeout
        self._sender = sender or _post_json
        self._bot_sender = bot_sender
        self._queue: queue.Queue[dict | None] = queue.Queue(maxsize=MAX_QUEUE_SIZE)
        self._lock = threading.RLock()
        self._sent = 0
        self._failed = 0
        self._dropped = 0
        self._last_error = ""
        self._last_sent_at = ""
        self._worker = None
        if self.enabled and enable_worker:
            self._worker = threading.Thread(
                target=self._run,
                name="feishu-notifier",
                daemon=True,
            )
            self._worker.start()

    @property
    def enabled(self) -> bool:
        return bool(self.webhook or self._bot_sender)

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self.enabled,
                "queued": self._queue.qsize(),
                "sent": self._sent,
                "failed": self._failed,
                "dropped": self._dropped,
                "last_error": self._last_error,
                "last_sent_at": self._last_sent_at,
                "signing": bool(self.signing_secret),
                "transport": "webhook" if self.webhook else (
                    "bot" if self._bot_sender else "disabled"
                ),
                "worker_alive": bool(self._worker and self._worker.is_alive()),
            }

    def _payload(self, card: dict) -> dict:
        payload = {"msg_type": "interactive", "card": card}
        if self.signing_secret:
            timestamp = str(int(time.time()))
            string_to_sign = f"{timestamp}\n{self.signing_secret}".encode("utf-8")
            digest = hmac.new(
                self.signing_secret.encode("utf-8"),
                string_to_sign,
                hashlib.sha256,
            ).digest()
            payload["timestamp"] = timestamp
            payload["sign"] = base64.b64encode(digest).decode("ascii")
        return payload

    def _safe_error(self, error: Exception) -> str:
        message = str(error or "")
        if self.webhook:
            message = message.replace(self.webhook, "<Feishu Webhook>")
        return _text(message, 500)

    def _deliver(self, card: dict) -> bool:
        try:
            if self.webhook:
                self._sender(
                    self.webhook,
                    self._payload(card),
                    self.timeout,
                )
            else:
                self._bot_sender(card, self.timeout)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._last_error = self._safe_error(exc)
            return False
        with self._lock:
            self._sent += 1
            self._last_error = ""
            self._last_sent_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        return True

    def send_event_now(self, event: dict) -> bool:
        if not self.enabled:
            return False
        return self._deliver(build_event_card(event))

    def notify_event(self, event: dict) -> bool:
        if not self.enabled:
            return False
        card = build_event_card(event)
        try:
            self._queue.put_nowait(card)
            return True
        except queue.Full:
            with self._lock:
                self._dropped += 1
                self._last_error = "Feishu notification queue is full"
            return False

    def notify_quality_result(
        self,
        finding: dict,
        event_type: str = "confirmed",
    ) -> bool:
        if not self.enabled:
            return False
        card = build_quality_result_card(finding, event_type)
        try:
            self._queue.put_nowait(card)
            return True
        except queue.Full:
            with self._lock:
                self._dropped += 1
                self._last_error = "Feishu notification queue is full"
            return False

    def notify_cluster(self, alert: dict) -> bool:
        if not self.enabled:
            return False
        card = build_cluster_card(alert)
        try:
            self._queue.put_nowait(card)
            return True
        except queue.Full:
            with self._lock:
                self._dropped += 1
                self._last_error = "Feishu notification queue is full"
            return False

    def send_test_now(self) -> bool:
        if not self.enabled:
            return False
        card = build_text_card(
            "智能质检播报测试",
            "✅ 连接正常\n\n后续每条质检员确认的 A/B/C 正式结果都会同步到本群；未复核的 AI 线索不播报。",
            "green",
        )
        return self._deliver(card)

    def send_text_now(self, text: str, retries: int = 1) -> bool:
        return self.send_card_now(
            build_text_card("智能质检通知", text),
            retries=retries,
        )

    def send_card_now(self, card: dict, retries: int = 1) -> bool:
        if not self.enabled:
            return False
        for attempt in range(max(1, retries)):
            if self._deliver(card):
                return True
            if attempt + 1 < max(1, retries):
                time.sleep(attempt + 1)
        return False

    def _run(self) -> None:
        while True:
            card = self._queue.get()
            if card is None:
                self._queue.task_done()
                break
            delivered = False
            for attempt in range(3):
                if self._deliver(card):
                    delivered = True
                    break
                if attempt < 2:
                    time.sleep(attempt + 1)
            if not delivered:
                with self._lock:
                    self._failed += 1
            self._queue.task_done()
