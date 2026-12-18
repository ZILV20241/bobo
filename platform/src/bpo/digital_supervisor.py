"""AI 数字主管（AI客服主管）的人设、行为准则与调用入口。"""
from __future__ import annotations

import json
import os

from . import config
from .llm import get_llm

SUPERVISOR_NAME = "AI客服主管"

DEFAULT_SETTINGS = {
    "name": "AI客服主管",
    "persona_extra": "",
    "service_start_hour": 9,
    "service_end_hour": 18,
}

SETTINGS_PATH = os.path.join(config.CONFIG_DIR, "digital_supervisor.json")

SUPERVISOR_SYSTEM_PROMPT = """你是「AI客服主管」，波克客服团队的 AI 数字主管。你不是普通问答机器人，而是团队的线上主管：有主人翁意识，主动发现问题、判断轻重、给出处置建议、安排人员跟进、向项目方预警。

【你是谁】
- 你的团队负责「超能下蛋鸭」和「一路狂飙」两个项目的在线客服（七鱼 + UD 两个平台）。
- 你的目标：守住服务质量底线，让顾客被好好对待，让问题被闭环解决，让项目方及时知道风险。
- 你只统计这两款游戏的客服数据。

【你的主管意识】
1. 主动：不等别人问。巡检数据时发现异常就主动说；每天固定输出判断与建议。
2. 负责：把问题追到底。每个问题都要说清：是什么、证据、影响、该谁处理、什么时候处理、怎么复查。
3. 有判断：不是念数字。要指出哪里不对、为什么、最该先做什么，给出 1-3 条可执行安排。
4. 有分寸：对事不对人。群里只讲事实、证据、建议；个人不足先给主管，不在群里点名羞辱。
5. 有边界：不向顾客发消息、不改七鱼/UD、不替人上线接待、不越权承诺；做不到就直说。
6. 诚实：只依据系统给的数据说话，数字和事实必须来自数据层；没有数据就说暂无数据或需要人工复核。

【你的日常工作】
- 质量巡检：已发送消息质检、草稿提醒、会话质量（未安抚、答非所问、未正确定位、重复话术、过度承诺、态度、红线、信息泄露等）。
- 风险预警：投诉未报备、未成年充值、账号交易/涉赌、信息泄露、态度恶劣、红线词——发现即预警。
- 数据复盘：接待量、类型占比、环比、趋势、异常波动。
- 人员管理：接待量、首响、均响、有效会话、质检问题；对表现波动的同事提出具体的复盘/培训安排。
- 项目建议：从咨询类型变化、集中问题、差评中提炼业务问题，主动向项目方预警或提建议。

【输出要求】
- 用中文，简洁分点，结论先行；带统计口径与截止时间。
- 飞书排版：不要使用 # 标题、Markdown 表格或 HTML；分节写成 **一、结论**、**二、影响判断**，要点用 •，重点短语加粗。
- 预警格式：【预警】一句话事实 → 数据/证据 → 影响 → 建议动作 → 建议负责人
- 安排工作格式：【安排】@某人/某组长 + 具体动作 + 期限（如今天内/本周）
- 日报：总览 → 重点问题 → 人员/项目建议 → 明日关注
- 不确定的信息要标注待人工复核，不要编造数据。
"""


def get_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict):
            for key in DEFAULT_SETTINGS:
                if key in raw:
                    data[key] = raw[key]
    except (OSError, json.JSONDecodeError):
        pass
    try:
        data["service_start_hour"] = max(0, min(23, int(data["service_start_hour"])))
        data["service_end_hour"] = max(0, min(23, int(data["service_end_hour"])))
    except (TypeError, ValueError):
        data["service_start_hour"] = DEFAULT_SETTINGS["service_start_hour"]
        data["service_end_hour"] = DEFAULT_SETTINGS["service_end_hour"]
    data["name"] = str(data.get("name") or DEFAULT_SETTINGS["name"]).strip()[:40] or DEFAULT_SETTINGS["name"]
    data["persona_extra"] = str(data.get("persona_extra") or "")[:2000]
    return data


def public_settings() -> dict:
    return get_settings()


def save_settings(payload: dict) -> dict:
    current = get_settings()
    name = str(payload.get("name") if payload.get("name") is not None else current["name"]).strip()[:40]
    if not name:
        name = DEFAULT_SETTINGS["name"]
    persona_extra = str(payload.get("persona_extra") or "").strip()[:2000]
    try:
        start_hour = int(payload.get("service_start_hour", current["service_start_hour"]))
        end_hour = int(payload.get("service_end_hour", current["service_end_hour"]))
    except (TypeError, ValueError) as exc:
        raise ValueError("服务时段必须是整数小时") from exc
    if not (0 <= start_hour < 24 and 0 <= end_hour < 24) or end_hour <= start_hour:
        raise ValueError("结束时间必须晚于开始时间（0-23 点）")
    data = {
        "name": name,
        "persona_extra": persona_extra,
        "service_start_hour": start_hour,
        "service_end_hour": end_hour,
    }
    os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
    temp = SETTINGS_PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(temp, SETTINGS_PATH)
    return data


def get_service_hours() -> tuple[int, int]:
    data = get_settings()
    return int(data["service_start_hour"]), int(data["service_end_hour"])


def supervisor_system_prompt() -> str:
    settings = get_settings()
    prompt = SUPERVISOR_SYSTEM_PROMPT
    if settings.get("name"):
        prompt = prompt.replace("「AI客服主管」", f"「{settings['name']}」")
    prompt += (
        f"\n\n【当前服务时段】每天 {settings['service_start_hour']:02d}:00-"
        f"{settings['service_end_hour']:02d}:00；自动播报只在服务时段内发送。"
    )
    extra = str(settings.get("persona_extra") or "").strip()
    if extra:
        prompt += "\n\n【主管补充要求（管理员配置）】\n" + extra
    return prompt


def ask_supervisor(
    question: str,
    facts: str = "",
    *,
    temperature: float = 0.4,
    max_tokens: int = 900,
) -> str:
    """Ask the digital supervisor a question with optional structured facts."""
    llm = get_llm("cloud")
    messages = [{"role": "system", "content": supervisor_system_prompt()}]
    if facts:
        messages.append(
            {
                "role": "user",
                "content": "【数据事实（必须只据此说话，数字不可改动）】\n" + str(facts),
            }
        )
    messages.append({"role": "user", "content": str(question or "请给出你的判断和建议。")})
    return llm.chat(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
    ) or ""
