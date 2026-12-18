"""Feishu bot gateway for the AI 数字主管 (long-connection mode)."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime

from . import config, reception_analysis, realtime_monitor
from .digital_supervisor import ask_supervisor

_STATE = {
    "started": False,
    "last_error": "",
    "messages": 0,
    "replies": 0,
    "thread": None,
    "client": None,
}

_DEFAULT_CHAT_ID = ""


def _credentials() -> tuple[str, str]:
    path = os.path.join(config.CONFIG_DIR, "feishu_bot.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        app_id = str(data.get("app_id") or "").strip()
        app_secret = str(data.get("app_secret") or "").strip()
        if app_id and app_secret:
            return app_id, app_secret
    except (OSError, json.JSONDecodeError):
        pass
    return "", ""


def _configured_chat_id() -> str:
    path = os.path.join(config.CONFIG_DIR, "feishu_bot.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        chat_id = str(data.get("chat_id") or "").strip()
        if chat_id:
            return chat_id
    except (OSError, json.JSONDecodeError):
        pass
    return _DEFAULT_CHAT_ID


def send_card_to_default_chat(card: dict, timeout: float | None = None) -> bool:
    """Send an interactive card through the same Feishu app as the bot."""
    del timeout  # The Lark SDK client manages its own HTTP timeout.
    from lark_oapi.api.im.v1 import (
        CreateMessageRequest,
        CreateMessageRequestBody,
    )

    client = _STATE.get("client")
    if client is None:
        raise RuntimeError("Feishu bot client is not ready")
    body = (
        CreateMessageRequestBody.builder()
        .receive_id(_configured_chat_id())
        .msg_type("interactive")
        .content(json.dumps(card, ensure_ascii=False))
        .build()
    )
    request = (
        CreateMessageRequest.builder()
        .receive_id_type("chat_id")
        .request_body(body)
        .build()
    )
    response = client.im.v1.message.create(request)
    if not response or not response.success():
        code = getattr(response, "code", "")
        message = getattr(response, "msg", "") or "unknown Feishu API error"
        raise RuntimeError(f"Feishu app card send failed: code={code}, msg={message}")
    return True


def _seconds_text(value) -> str:
    try:
        return f"{float(value):.1f} 秒"
    except (TypeError, ValueError):
        return "--"


def _agent_line(number: int, item: dict) -> str:
    return (
        f"{number}. {item.get('agent') or '未识别'}：接待 {item.get('sessions', 0)}，"
        f"有效 {item.get('valid', 0)}，首响 {_seconds_text(item.get('first_response_avg_sec'))}"
        f"（{item.get('first_response_samples', 0)} 样本），"
        f"均响 {_seconds_text(item.get('avg_response_avg_sec'))}"
        f"（{item.get('avg_response_samples', 0)} 样本）"
    )


def _md_field(label: str, value: str) -> dict:
    return {
        "is_short": True,
        "text": {
            "tag": "lark_md",
            "content": f"**{label}**\n{value}",
        },
    }


def _card_note(text: str) -> dict:
    return {
        "tag": "note",
        "elements": [{"tag": "plain_text", "content": text}],
    }


def _agent_card_block(number: int, item: dict) -> str:
    return (
        f"**{number:02d}　{item.get('agent') or '未识别'}**\n"
        f"接待 **{item.get('sessions', 0)}** · 有效 {item.get('valid', 0)}  \n"
        f"首响 {_seconds_text(item.get('first_response_avg_sec'))} · "
        f"均响 {_seconds_text(item.get('avg_response_avg_sec'))}"
    )


def _reception_people_card() -> dict:
    """Build a Feishu interactive card for the employee reception report."""
    result = reception_analysis.analyze()
    today = datetime.now().astimezone().date().isoformat()
    if not (result.get("range") or {}).get("start"):
        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "grey",
                "title": {
                    "tag": "plain_text",
                    "content": "AI客服主管 · 接待人员数据",
                },
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "系统里暂无可用的接待数据。",
                    },
                }
            ],
        }
    date_start = result["range"]["start"]
    date_end = result["range"]["end"]
    totals = result.get("totals") or {}
    agents = result.get("by_agent") or []
    template = "blue" if date_end == today else "orange"
    summary_lines = [
        f"**📅 统计范围**　{date_start} ~ {date_end}",
        "**🎮 项目**　超能下蛋鸭 · 一路狂飙",
        "**🧮 接待口径**　仅客户主动发起的新会话，排除关联/重复会话与零客户消息会话",
    ]
    if date_end != today:
        summary_lines.append(
            f"**⚠️ 数据提示**　今天（{today}）尚未入库，以下为最新可用数据"
        )
    elements = [
        {
            "tag": "div",
            "text": {"tag": "lark_md", "content": "\n".join(summary_lines)},
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "fields": [
                _md_field("👥 接待会话", f"**{totals.get('sessions', 0)}** 场"),
                _md_field("✅ 有效 / 无效", f"{totals.get('valid', 0)} / {totals.get('invalid', 0)}"),
                _md_field("🧑‍💻 人员数量", f"{len(agents)} 人"),
                _md_field("⏱ 整体首响", _seconds_text(totals.get("first_response_avg_sec"))),
                _md_field("🕒 整体均响", _seconds_text(totals.get("avg_response_avg_sec"))),
                _md_field("🗂 业务类型", f"{totals.get('categories', 0)} 类"),
            ],
        },
        {"tag": "hr"},
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": "**📋 人员明细 · 按接待量降序**\n首响 / 均响仅统计有样本的有效会话",
            },
        },
    ]
    if agents:
        middle = (len(agents) + 1) // 2
        columns = []
        for offset, chunk in ((0, agents[:middle]), (middle, agents[middle:])):
            content = "\n\n".join(
                _agent_card_block(index, item)
                for index, item in enumerate(chunk, offset + 1)
            )
            columns.append(
                {
                    "is_short": True,
                    "text": {"tag": "lark_md", "content": content or "—"},
                }
            )
        elements.append({"tag": "div", "fields": columns})
    else:
        elements.append(
            {
                "tag": "div",
                "text": {"tag": "lark_md", "content": "当前范围没有人员明细。"},
            }
        )
    capture_note = ""
    notes = [
        note
        for note in (result.get("capture_notes") or [])
        if note.get("date") == date_end
    ]
    if notes:
        capture_note = notes[-1].get("note") or ""
    elements.append({"tag": "hr"})
    elements.append(
        _card_note(
            "数据口径：" + (
                capture_note
                or "接待统计仅包含超能下蛋鸭与一路狂飙；未结束日不是全天终值。"
            )
        )
    )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {
                "tag": "plain_text",
                "content": "AI客服主管 · 接待人员数据",
            },
        },
        "elements": elements,
    }


def _is_table_row(line: str) -> bool:
    text = line.strip()
    return text.startswith("|") and text.endswith("|") and text.count("|") >= 2


def _table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_table_separator(cells: list[str]) -> bool:
    return bool(cells) and all(
        re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in cells
    )


def _clean_supervisor_line(line: str) -> str:
    text = line.rstrip()
    text = re.sub(r"^(\s*)[-*]\s+", r"\1• ", text)
    text = re.sub(r"^(\s*)__+$", "", text)
    return text


def _parse_supervisor_blocks(text: str) -> list[tuple[str, object]]:
    """Convert common LLM Markdown into blocks rendered reliably by Lark."""
    blocks: list[tuple[str, object]] = []
    paragraph: list[str] = []
    table: list[str] = []

    def flush_paragraph() -> None:
        if not paragraph:
            return
        values = [value for value in (_clean_supervisor_line(line) for line in paragraph) if value.strip()]
        if values:
            blocks.append(("text", "\n".join(values)))
        paragraph.clear()

    def flush_table() -> None:
        if not table:
            return
        rows = [_table_cells(line) for line in table]
        header: list[str] = []
        if len(rows) >= 2 and _is_table_separator(rows[1]):
            header = rows[0]
            rows = rows[2:]
        else:
            rows = [row for row in rows if not _is_table_separator(row)]
        normalized = []
        for row in rows:
            if not any(row):
                continue
            values = row[1:]
            if len(values) == 2 and header and any(
                key in header[2] for key in ("占", "比例", "率")
            ):
                value_text = f"**{values[0]}** 场 · {values[1]}"
            else:
                value_text = " · ".join(value for value in values if value)
            normalized.append((row[0] or "未命名", value_text))
        if normalized:
            blocks.append(("table", normalized))
        table.clear()

    for raw_line in str(text or "").splitlines():
        line = raw_line.rstrip()
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        heading_tail = ""
        if not heading:
            heading = re.fullmatch(r"\s*\*\*([^*]{1,48})\*\*\s*[:：]?\s*", line)
        if not heading:
            heading = re.fullmatch(
                r"\s*【?([一二三四五六七八九十]+、[^】]{1,46})】?\s*",
                line,
            )
        if not heading:
            inline = re.match(r"\s*\*\*([^*]{1,46})\*\*\s*[:：]\s*(.+)$", line)
            if inline and re.match(
                r"^(?:[一二三四五六七八九十]+、|【|结论|判断|建议|安排|风险|预警|数据|总览|问题|影响|人员|项目|日报|明日)",
                inline.group(1),
            ):
                heading = inline
                heading_tail = inline.group(2).strip()
        if heading:
            flush_paragraph()
            flush_table()
            title = heading.group(1).strip().strip("*").strip()
            if title:
                blocks.append(("heading", title))
            if heading_tail:
                paragraph.append(heading_tail)
            continue
        if re.fullmatch(r"\s*(?:---+|___+|\*\*\*+)\s*", line):
            flush_paragraph()
            flush_table()
            blocks.append(("hr", ""))
            continue
        if _is_table_row(line):
            flush_paragraph()
            table.append(line)
            continue
        flush_table()
        paragraph.append(line)
    flush_paragraph()
    flush_table()
    return blocks


def _supervisor_blocks_to_elements(blocks: list[tuple[str, object]]) -> list[dict]:
    elements: list[dict] = []
    for kind, payload in blocks:
        if kind == "heading":
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**▍{payload}**",
                    },
                }
            )
        elif kind == "text":
            content = str(payload or "").strip()
            if content:
                elements.append(
                    {
                        "tag": "div",
                        "text": {"tag": "lark_md", "content": content[:2400]},
                    }
                )
        elif kind == "table":
            rows = list(payload or [])[:12]
            fields = [
                _md_field(label, value or "—")
                for label, value in rows
            ]
            if fields:
                elements.append({"tag": "div", "fields": fields})
            if len(payload or []) > 12:
                elements.append(
                    {
                        "tag": "div",
                        "text": {
                            "tag": "lark_md",
                            "content": f"另有 {len(payload) - 12} 项数据，请到系统接待分析查看。",
                        },
                    }
                )
        elif kind == "hr":
            if elements and elements[-1].get("tag") != "hr":
                elements.append({"tag": "hr"})
        if len(elements) >= 24:
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "内容较长，已收起后续部分，请到系统查看完整分析。",
                    },
                }
            )
            break
    return elements


def _reply_title_for_question(question: str) -> str:
    value = str(question or "")
    if any(key in value for key in ("预警", "风险", "投诉", "异常")):
        return "AI客服主管 · 风险研判"
    if any(key in value for key in ("质检", "问题", "草稿", "已发")):
        return "AI客服主管 · 质检分析"
    if any(key in value for key in ("接待", "数据", "类型", "员工", "人员", "首响", "均响")):
        return "AI客服主管 · 数据分析"
    if any(key in value for key in ("日报", "周报", "汇报", "总结")):
        return "AI客服主管 · 团队汇报"
    return "AI客服主管 · 工作回复"


def _supervisor_reply_card(text: str, title: str = "AI客服主管 · 工作回复") -> dict:
    blocks = _parse_supervisor_blocks(text)
    elements = _supervisor_blocks_to_elements(blocks)
    if not elements:
        elements = [
            {
                "tag": "div",
                "text": {"tag": "lark_md", "content": "暂无内容"},
            }
        ]
    elements.append({"tag": "hr"})
    elements.append(
        _card_note(
            f"AI客服主管 · 波克客服团队 · {datetime.now():%m月%d日 %H:%M}"
        )
    )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "indigo",
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": elements,
    }


def _reception_people_reply() -> str:
    """Deterministic employee report for explicit personnel-data questions."""
    try:
        result = reception_analysis.analyze()
    except Exception as exc:  # noqa: BLE001
        return f"【接待人员数据】读取失败：{exc}"
    if not (result.get("range") or {}).get("start"):
        return "【接待人员数据】系统里暂无可用的接待数据。"
    today = datetime.now().astimezone().date().isoformat()
    date_start = result["range"]["start"]
    date_end = result["range"]["end"]
    totals = result.get("totals") or {}
    lines = [
        "【AI客服主管 · 接待人员数据】",
        f"统计范围：{date_start} ~ {date_end}｜总接待 {totals.get('sessions', 0)}，"
        f"有效 {totals.get('valid', 0)}",
    ]
    if date_end != today:
        lines.append(
            f"说明：今天（{today}）的接待数据尚未入库，下面是当前最新已入库的 {date_end} 数据。"
        )
    if date_start != date_end:
        lines.append("人员明细按当前筛选范围汇总，不按单日拆分。")
    agents = result.get("by_agent") or []
    if not agents:
        lines.append("当前范围没有人员明细。")
    else:
        lines.append("人员明细（按接待量降序；首响/均响只统计有响应样本的有效会话）：")
        lines.extend(_agent_line(index, item) for index, item in enumerate(agents, 1))
    notes = [
        note for note in (result.get("capture_notes") or []) if note.get("date") == date_end
    ]
    if notes and notes[-1].get("note"):
        lines.append("数据口径：" + notes[-1]["note"])
    return "\n".join(lines)


def _reception_facts() -> str:
    try:
        result = reception_analysis.analyze()
    except Exception as exc:  # noqa: BLE001
        return f"【接待分析】读取失败：{exc}"
    if not (result.get("range") or {}).get("start"):
        return "【接待分析】暂无数据。"
    today = datetime.now().astimezone().date().isoformat()
    totals = result.get("totals") or {}
    lines = [
        f"【今日日期】{today}",
        f"【接待分析·最新已入库】数据日期 {result['range']['start']} ~ {result['range']['end']}"
        f"（数据可用 {result['available']['start']} ~ {result['available']['end']}；仅超能下蛋鸭+一路狂飙）",
    ]
    if result["range"]["end"] != today:
        lines.append(
            f"注意：今天（{today}）的接待数据尚未入库；若用户问“今天”，必须先明确说明，"
            f"不得把 {result['range']['end']} 说成今天。"
        )
    lines.extend([
        "接待口径：" + str(result.get("methodology") or "按客户主动发起的新会话统计"),
        f"总接待 {totals.get('sessions', 0)}；有效 {totals.get('valid', 0)}；"
        f"无效 {totals.get('invalid', 0)}；类型数 {totals.get('categories', 0)}；"
        f"未分类 {totals.get('unclassified', 0)}",
        f"整体首响 {_seconds_text(totals.get('first_response_avg_sec'))}"
        f"（{totals.get('first_response_samples', 0)} 样本）；"
        f"整体均响 {_seconds_text(totals.get('avg_response_avg_sec'))}"
        f"（{totals.get('avg_response_samples', 0)} 样本）",
        "分游戏：" + "；".join(
            f"{item['name']} {item['count']}（{item['share']}%）"
            for item in (result.get("by_project") or [])
        ),
        "类型 Top8：" + "；".join(
            f"{item['name']} {item['count']}（{item['share']}%）"
            for item in (result.get("by_category") or [])[:8]
        ),
        "人员接待汇总（全部人员，按接待量降序）：",
    ])
    lines.extend(
        _agent_line(index, item)
        for index, item in enumerate(result.get("by_agent") or [], 1)
    )
    daily = result.get("daily") or []
    if len(daily) <= 3:
        lines.append(
            "每日：" + "；".join(
                f"{item['date']} {item['total']} 场" for item in daily
            )
        )
    notes = [
        note
        for note in (result.get("capture_notes") or [])
        if note.get("date") == result["range"]["end"]
    ]
    if notes and notes[-1].get("note"):
        lines.append("最新数据口径：" + notes[-1]["note"])
    return "\n".join(lines)


def _qc_facts() -> str:
    try:
        monitor = realtime_monitor.RealtimeMonitor()
        now = datetime.now().astimezone()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        sent = monitor.period_summary(start, now, state="sent")
        draft = monitor.period_summary(start, now, state="draft")
    except Exception as exc:  # noqa: BLE001
        return f"【今日质检】读取失败：{exc}"

    def _fmt(summary: dict) -> str:
        return (
            f"事件 {summary.get('events', 0)}，问题点 {summary.get('issues', 0)}，"
            f"错别字 {summary.get('typos', 0)}，涉及坐席 {summary.get('agents', 0)}，"
            f"A {summary.get('levels', {}).get('A', 0)} / "
            f"B {summary.get('levels', {}).get('B', 0)} / "
            f"C {summary.get('levels', {}).get('C', 0)}"
        )

    lines = [
        f"【今日质检 · 插件上报】统计范围 {start:%Y-%m-%d} 00:00 至 {now:%H:%M}",
        "已发出问题版：" + _fmt(sent),
        "已发出高频问题：" + ("；".join(
            f"{item['name']} {item['count']}" for item in (sent.get("by_issue") or [])[:6]
        ) or "无"),
        "草稿问题版（发送前提醒）：" + _fmt(draft),
        "草稿高频问题：" + ("；".join(
            f"{item['name']} {item['count']}" for item in (draft.get("by_issue") or [])[:6]
        ) or "无"),
    ]
    return "\n".join(lines)


_SEEN_IDS: set[str] = set()
_SEEN_ORDER: list[str] = []
_SEEN_LOCK = threading.Lock()


def _remember_message_id(message_id: str) -> bool:
    """Return True once per message id (guards against Feishu event retries)."""
    with _SEEN_LOCK:
        if message_id in _SEEN_IDS:
            return False
        _SEEN_IDS.add(message_id)
        _SEEN_ORDER.append(message_id)
        if len(_SEEN_ORDER) > 500:
            _SEEN_IDS.discard(_SEEN_ORDER.pop(0))
        return True


def _reply_text(message_id: str, text: str) -> bool:
    from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

    client = _STATE.get("client")
    if client is None:
        return False
    body = (
        ReplyMessageRequestBody.builder()
        .msg_type("text")
        .content(json.dumps({"text": text}, ensure_ascii=False))
        .build()
    )
    request = (
        ReplyMessageRequest.builder()
        .message_id(message_id)
        .request_body(body)
        .build()
    )
    response = client.im.v1.message.reply(request)
    return bool(response and response.success())


def _reply_card(message_id: str, card: dict) -> bool:
    from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

    client = _STATE.get("client")
    if client is None:
        return False
    body = (
        ReplyMessageRequestBody.builder()
        .msg_type("interactive")
        .content(json.dumps(card, ensure_ascii=False))
        .build()
    )
    request = (
        ReplyMessageRequest.builder()
        .message_id(message_id)
        .request_body(body)
        .build()
    )
    response = client.im.v1.message.reply(request)
    return bool(response and response.success())


def _process_message(
    message_id: str,
    message_type: str,
    content_raw: str,
    mention_keys: list[str],
) -> None:
    try:
        try:
            content = json.loads(content_raw or "{}")
        except json.JSONDecodeError:
            content = {}
        question = ""
        if message_type == "text":
            question = str(content.get("text") or "")
            for key in mention_keys:
                if key:
                    question = question.replace(key, " ")
            question = " ".join(question.split())
        if not question:
            question = "请用主管视角给我们一个当前提醒。"
        facts = _reception_facts() + "\n\n" + _qc_facts()
        if (
            any(key in question for key in ("每个员工", "每个人", "员工数据", "人员数据", "人员情况"))
            and any(key in question for key in ("数据", "接待", "首响", "均响", "情况", "汇报"))
        ):
            if _reply_card(message_id, _reception_people_card()):
                _STATE["replies"] += 1
            return
        answer = ""
        try:
            personnel_question = any(
                key in question for key in ("员工", "人员", "每个人", "坐席", "首响", "均响")
            )
            answer = ask_supervisor(
                question,
                facts,
                temperature=0.4,
                max_tokens=1700 if personnel_question else 900,
            )
        except Exception as exc:  # noqa: BLE001
            _STATE["last_error"] = str(exc)[:300]
        if not answer:
            answer = (
                "我是 AI客服主管。你可以这样问我：今日接待数据 / 今日质检 / "
                "今日风险 / 人员数据 / 发日报 / 你能做什么。"
            )
        if len(answer) > 3000:
            answer = answer[:3000]
        if (
            _reply_card(
                message_id,
                _supervisor_reply_card(
                    answer,
                    title=_reply_title_for_question(question),
                ),
            )
            or _reply_text(message_id, answer)
        ):
            _STATE["replies"] += 1
    except Exception as exc:  # noqa: BLE001
        _STATE["last_error"] = str(exc)[:300]


def _handle_message(data) -> None:
    """Event callback. Must return fast so the SDK can ACK the event.

    All slow work (LLM call, reply) runs in a background thread; otherwise
    Feishu retries the event after its ACK timeout and the bot replies twice.
    """
    try:
        event = getattr(data, "event", None)
        message = getattr(event, "message", None)
        if message is None:
            return
        message_id = str(getattr(message, "message_id", "") or "")
        if not message_id or not _remember_message_id(message_id):
            return
        _STATE["messages"] += 1
        message_type = str(getattr(message, "message_type", "") or "")
        content_raw = str(getattr(message, "content", "") or "")
        mention_keys = [
            str(getattr(mention, "key", "") or "")
            for mention in (getattr(message, "mentions", None) or [])
        ]
        threading.Thread(
            target=_process_message,
            args=(message_id, message_type, content_raw, mention_keys),
            name="feishu-bot-reply",
            daemon=True,
        ).start()
    except Exception as exc:  # noqa: BLE001
        _STATE["last_error"] = str(exc)[:300]


def start_bot() -> bool:
    """Start the Feishu long-connection bot in a daemon thread."""
    if _STATE["started"]:
        return True
    app_id, app_secret = _credentials()
    if not app_id or not app_secret:
        _STATE["last_error"] = "missing feishu_bot.json"
        return False
    try:
        import lark_oapi as lark
    except Exception as exc:  # noqa: BLE001
        _STATE["last_error"] = f"lark_oapi import failed: {exc}"
        return False
    try:
        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(_handle_message)
            .build()
        )
        ws = lark.ws.Client(
            app_id,
            app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.WARNING,
        )
        client = (
            lark.Client.builder()
            .app_id(app_id)
            .app_secret(app_secret)
            .log_level(lark.LogLevel.WARNING)
            .build()
        )
        _STATE["client"] = client

        def run() -> None:
            try:
                ws.start()
            except Exception as exc:  # noqa: BLE001
                _STATE["last_error"] = f"ws start failed: {exc}"[:300]
                _STATE["started"] = False

        thread = threading.Thread(target=run, name="feishu-bot-ws", daemon=True)
        thread.start()
        _STATE["thread"] = thread
        _STATE["started"] = True
        _STATE["last_error"] = ""
        return True
    except Exception as exc:  # noqa: BLE001
        _STATE["last_error"] = str(exc)[:300]
        return False


def status() -> dict:
    return {
        "started": bool(_STATE["started"]),
        "running": bool(_STATE["thread"] and _STATE["thread"].is_alive()),
        "messages": _STATE["messages"],
        "replies": _STATE["replies"],
        "last_error": _STATE["last_error"],
    }
