"""Shared pre-send, pre-close, screenshot and quality guard rules."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from difflib import SequenceMatcher

from . import config, knowledge

NEGATIVE_WORDS = [
    "垃圾", "骗子", "气死", "恶心", "太差", "投诉", "差评", "曝光", "退款",
    "没人管", "敷衍", "糊弄", "封号", "申诉", "报警", "12315", "退钱",
]
EMPATHY_WORDS = [
    "理解", "抱歉", "不好意思", "给您添麻烦", "着急", "辛苦您", "让您久等",
    "非常理解", "请放心", "帮您", "为您核实", "马上帮您",
]
PROMISE_WORDS = [
    "稍后反馈", "有结果通知", "帮您核实", "提交反馈", "等通知", "后续回复",
    "跟进", "补发", "处理结果", "会回复您",
]
OTHER_PLAYER_WORDS = ["其他玩家", "别人的", "好友的", "朋友的", "他的账号", "她的账号", "帮朋友", "帮好友"]
OTHER_PLAYER_QUERY_WORDS = ["充值", "账号", "ID", "资格", "入库", "记录", "封禁", "订单"]
CATEGORY_HINTS = {
    "充值到账": ["充值", "扣款", "未到账", "到账", "礼包"],
    "封号申诉": ["封号", "封禁", "申诉", "解封", "被盗"],
    "未成年退款": ["未成年", "小孩", "孩子", "误充", "退款"],
    "游戏异常": ["闪退", "卡顿", "黑屏", "异常", "bug", "打不开"],
    "活动奖励": ["活动", "奖励", "未发", "领取", "兑换码"],
    "道具异常": ["道具", "碎片", "物品", "丢失", "补回", "补发"],
    "账号找回": ["账号找回", "换绑", "换手机", "微信"],
}


def load_rules() -> dict:
    path = os.path.join(config.CONFIG_DIR, "guard_rules", "boke.json")
    return config.read_json(path)


def _ids(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"(?<!\d)\d{6,20}(?!\d)", text or "")))


def _same_text(a: str, b: str) -> float:
    return SequenceMatcher(None, a or "", b or "").ratio()


def _project_hits(text: str, mapping: dict[str, list[str]]) -> set[str]:
    text = text or ""
    compact = re.sub(r"\s+", "", text)
    return {
        project for project, keywords in mapping.items()
        if any(re.sub(r"\s+", "", keyword) in compact for keyword in keywords)
    }


def _category_mismatch(actual: str, customer_text: str) -> tuple[bool, str]:
    if not actual:
        return True, "咨询分类为空"
    for category, keywords in CATEGORY_HINTS.items():
        if category in actual or actual in category:
            if any(keyword.lower() in (customer_text or "").lower() for keyword in keywords):
                return False, ""
            return True, f"分类“{actual}”与当前问题关键词不一致"
    return False, ""


def check(payload: dict, *, persist: bool = True) -> dict:
    rules_cfg = load_rules()
    project = str(payload.get("project") or "")
    stage = str(payload.get("stage") or "send")
    draft = str(payload.get("draft") or "").strip()
    customer_text = str(payload.get("customer_text") or "")
    screenshot_text = str(payload.get("screenshot_text") or "")
    current_id = str(payload.get("current_player_id") or "").strip()
    backend_id = str(payload.get("backend_player_id") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    category = str(payload.get("category") or "").strip()
    previous_replies = payload.get("previous_agent_messages") or []
    issues = []

    def add(rule_id: str, evidence: str, action: str | None = None):
        rule = next((item for item in rules_cfg["rules"] if item["id"] == rule_id), None)
        if not rule:
            return
        issues.append({
            "rule_id": rule["id"],
            "code": rule["code"],
            "title": rule["title"],
            "severity": rule["severity"],
            "evidence": evidence,
            "action": action or rule.get("action", ""),
            "source": rule.get("source", ""),
        })

    if current_id and backend_id and current_id != backend_id:
        add("guard-id-mismatch", f"当前会话 ID={current_id}，后台查询 ID={backend_id}")
    all_ids = _ids(customer_text + "\n" + screenshot_text)
    if current_id and any(player_id != current_id for player_id in all_ids):
        mismatched = [value for value in all_ids if value != current_id]
        add("guard-id-mismatch", f"当前会话 ID={current_id}，上下文出现其他 ID={mismatched[:5]}")

    if any(word in customer_text for word in OTHER_PLAYER_WORDS) and any(
        word in customer_text for word in OTHER_PLAYER_QUERY_WORDS
    ):
        add("guard-other-player", "玩家询问其他账号的充值、资格、记录或信息")

    mapping = rules_cfg.get("project_keywords", {})
    detected = _project_hits(screenshot_text + "\n" + customer_text, mapping)
    if project and detected and project not in detected:
        add("guard-project-mismatch", f"当前项目={project}，证据识别项目={sorted(detected)}")
    # Only treat another game's name as a project mismatch when the current
    # project is confidently known, and the other-game keyword is in the
    # current evidence/reply (not merely lingering in older customer history).
    compact_screenshot = re.sub(r"\s+", "", screenshot_text)
    compact_draft = re.sub(r"\s+", "", draft)
    scope = set(rules_cfg.get("project_scope", []))
    known_project = project in scope or project in {"超能下蛋鸭", "一路狂飙"}
    forbidden = [
        word for word in rules_cfg.get("non_project_keywords", [])
        if known_project
        and (
            re.sub(r"\s+", "", word) in compact_screenshot
            or re.sub(r"\s+", "", word) in compact_draft
        )
    ]
    if forbidden:
        add("guard-project-mismatch", "出现非本项目关键词：" + "、".join(forbidden))

    combined = draft + "\n" + summary
    rule_by_id = {item["id"]: item for item in rules_cfg["rules"]}
    for rule_id in ("guard-result-promise", "guard-private-transaction"):
        rule = rule_by_id[rule_id]
        hits = [pattern for pattern in rule.get("patterns", []) if pattern in combined]
        if hits:
            add(rule_id, "命中：" + "、".join(hits))

    vague_hits = [
        word for word in rule_by_id["guard-vague-time"].get("patterns", [])
        if word in draft
    ]
    if vague_hits:
        add("guard-vague-time", "命中：" + "、".join(vague_hits))

    if any(word in customer_text for word in NEGATIVE_WORDS):
        if not any(word in draft for word in EMPATHY_WORDS):
            add("guard-no-empathy", "玩家文本有负面情绪，草稿未识别到安抚表达")

    if stage == "close":
        if len(summary) < 8:
            add("guard-service-summary", f"服务小记长度={len(summary)}")
        mismatch, reason = _category_mismatch(category, customer_text)
        if mismatch:
            add("guard-category", reason)
        if payload.get("open_followups", 0):
            add("guard-followup", f"仍有 {payload['open_followups']} 条未完成回访")

    if stage == "send" and any(word in draft for word in PROMISE_WORDS):
        if not payload.get("followup_created"):
            add("guard-followup", "回复中包含承诺核实、反馈或后续通知，但没有回访待办")

    if stage == "submit_form" and payload.get("form_ok") is False:
        add("guard-form-version", str(payload.get("form_url") or "当前不是指定客服对接表"))

    if draft:
        for previous in previous_replies[-5:]:
            if _same_text(draft, str(previous)) >= 0.9:
                add("guard-repeated-template", "与最近坐席回复高度重复")
                break

    if payload.get("ask_satisfaction"):
        if payload.get("resolved") is False or any(word in customer_text for word in NEGATIVE_WORDS):
            add(
                "guard-satisfaction",
                "问题尚未解决或玩家仍有负面情绪，暂不建议邀评",
                "先完成处理和安抚；确认问题解决后再按分层规则邀评。",
            )
        else:
            add(
                "guard-satisfaction",
                "当前问题已解决且未识别到高风险情绪",
                "可使用甲方确认后的满意度邀评话术。",
            )

    # Rules approved from the quality-remediation workflow are loaded on every
    # check, so publishing a draft takes effect without restarting the service.
    for rule in rules_cfg.get("rules", []):
        if not rule.get("patterns") or any(
            issue.get("rule_id") == rule.get("id") for issue in issues
        ):
            continue
        rule_stage = str(rule.get("stage") or "")
        if rule_stage and rule_stage != stage:
            continue
        target = str(rule.get("target") or "draft")
        haystack = {
            "draft": draft,
            "customer": customer_text,
            "both": draft + "\n" + customer_text,
            "summary": summary,
        }.get(target, draft)
        hits = [pattern for pattern in rule.get("patterns", []) if pattern in haystack]
        if hits:
            add(rule["id"], "命中：" + "、".join(hits[:8]))

    rank = {"hard_block": 4, "block": 3, "warn": 2, "info": 1}
    issues.sort(key=lambda item: (-rank.get(item["severity"], 0), item["code"]))
    blocked = any(item["severity"] in {"hard_block", "block"} for item in issues)
    result = {
        "ok": not blocked,
        "blocked": blocked,
        "requires_review": any(item["severity"] == "warn" for item in issues),
        "project": project,
        "stage": stage,
        "issues": issues,
        "counts": {
            "hard_block": sum(item["severity"] == "hard_block" for item in issues),
            "block": sum(item["severity"] == "block" for item in issues),
            "warn": sum(item["severity"] == "warn" for item in issues),
        },
    }
    if persist:
        config.ensure_dirs()
        event = {
            "id": "guard-" + hashlib.sha1(
                (knowledge.now_iso() + project + str(payload.get("session_id") or "") + draft).encode("utf-8")
            ).hexdigest()[:12],
            "time": knowledge.now_iso(),
            "project": project,
            "session_id": payload.get("session_id"),
            "agent": payload.get("agent"),
            "stage": stage,
            "draft": draft,
            "screenshot_text": screenshot_text,
            "issues": issues,
            "blocked": blocked,
        }
        path = os.path.join(config.DATA_DIR, "guard_events.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    return result
