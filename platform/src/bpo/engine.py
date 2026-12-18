"""回复引擎：检索 -> 意图/情绪 -> 任务闭环 -> 生成回复 -> 自动/建议/转人工。"""
from __future__ import annotations

import re

from . import actions, config, router
from .kb import KnowledgeBase

EMPATHY_HIGH = ["非常抱歉给您添麻烦了，", "理解您的心情，", "实在不好意思，", "让您久等了，"]
EMPATHY_MID = ["理解您的顾虑，", "好的，", ""]
CLOSING = "还有其他可以帮您的吗？"


def longest_common_substring_length(left: str, right: str) -> int:
    """Return the longest shared contiguous text length for source specificity checks."""
    left = re.sub(r"\s+", "", left or "")
    right = re.sub(r"\s+", "", right or "")
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    best = 0
    for left_char in left:
        current = [0]
        for index, right_char in enumerate(right, start=1):
            value = previous[index - 1] + 1 if left_char == right_char else 0
            current.append(value)
            best = max(best, value)
        previous = current
    return best


class Engine:
    def __init__(self):
        self.projects = config.load_all_projects()
        self.kbs: dict[str, KnowledgeBase] = {}
        for pid, cfg in self.projects.items():
            self.kbs[pid] = KnowledgeBase().load_for_project(cfg)

    def kb(self, pid: str) -> KnowledgeBase:
        return self.kbs[pid]

    def handle(self, project_id: str, message: str, *, turn: int = 1,
               is_vip: bool = False, channel: str | None = None) -> dict:
        cfg = self.projects[project_id]
        intent, iconf = router.detect_intent(message)
        emo = router.emotion_score(message)

        hits = self.kb(project_id).search(message, top_k=3, intent=intent)
        source_hits = self.kb(project_id).search_sources(message, top_k=3)
        top = hits[0] if hits else None
        source_top = source_hits[0] if source_hits else None
        conf = max(iconf, top["_conf"] if top else 0.0)
        source_title_match = (
            longest_common_substring_length(message, source_top.get("title", ""))
            if source_top else 0
        )
        entry_title_match = (
            longest_common_substring_length(message, top.get("q", ""))
            if top else 0
        )
        source_is_more_specific = bool(
            source_top
            and source_top.get("_conf", 0) >= 0.85
            and source_title_match >= 4
            and source_title_match > entry_title_match
        )

        action_result = actions.run_action(intent, message, cfg.get("actions", []))
        escalate, reason = router.should_escalate(
            cfg, emotion=emo, conf=conf, intent=intent, is_vip=is_vip, turn=turn)

        if source_is_more_specific:
            reply = "已找到与当前问题高度匹配的内部配置资料，但该资料尚未形成经确认的对外标准答案，请先核对来源后人工回复。"
            decision = "suggest"
            reason = "内部资料待确认"
        elif action_result and action_result.get("ok") is False and action_result.get("need"):
            reply = self._ask_param(action_result["need"])
            decision = "auto"
        elif action_result:
            reply = self._compose_action(cfg, intent, emo, action_result, top, hits)
            decision = "auto"
        elif top and conf >= 0.55:
            reply = self._compose_kb(cfg, emo, top, hits)
            decision = "auto"
        elif top and conf >= 0.38:
            reply = self._compose_suggest(cfg, top)
            decision = "suggest"
        else:
            reply = ""
            decision = "escalate"
            reason = reason or "知识未覆盖"
            if source_hits:
                reply = "已找到相关内部资料，但尚未形成经确认的对外标准答案，请核对资料后人工回复。"
                decision = "suggest"
                reason = "内部资料待确认"

        if escalate:
            decision = "escalate"
        knowledge_warnings = []
        if top and top.get("status") == "pending":
            knowledge_warnings.append(f"知识条目 {top['id']} 尚待甲方确认")
            if decision == "auto":
                decision = "suggest"
            if reply and "待确认" not in reply:
                reply = f"{reply}\n\n[内部提示] 本条政策尚待甲方确认，请核对后再发送。"
        if decision == "escalate" and not reply:
            reply = self._handoff_text(cfg)

        return {
            "project": project_id,
            "intent": intent,
            "intent_conf": iconf,
            "emotion": emo,
            "confidence": round(conf, 3),
            "decision": decision,
            "reason": reason,
            "reply": reply,
            "action": action_result,
            "knowledge_warnings": knowledge_warnings,
            "source_citations": [{
                "id": source.get("id"),
                "title": source.get("title"),
                "path": source.get("path", []),
                "conf": source.get("_conf"),
                "status": source.get("status"),
                "visibility": source.get("visibility"),
                "excerpt": str(source.get("text", ""))[:280],
                "source": source.get("source", {}),
            } for source in source_hits],
            "citations": [{"id": h["id"], "scope": h["scope"], "q": h["q"],
                           "a": h["a"], "conf": h["_conf"], "status": h.get("status"),
                           "visibility": h.get("visibility"), "source": h.get("source", {}),
                           "source_id": h.get("source_id", "")}
                          for h in hits],
        }

    # ---------- 回复拼装 ----------
    def _empathy(self, emo: float) -> str:
        if emo >= 0.45:
            return EMPATHY_HIGH[int(emo * 10) % len(EMPATHY_HIGH)]
        return EMPATHY_MID[int(emo * 10) % len(EMPATHY_MID)]

    def _compose_action(self, cfg, intent, emo, r, top, hits) -> str:
        parts = [self._empathy(emo)]
        if r["action"] == "order_query" or r["action"] == "logistics":
            parts.append(f"已为您查到订单 {r['order_id']}：当前状态「{r['status']}」，"
                         f"{r['carrier']} 运单 {r['tracking']}，预计 {r['eta']}。")
        elif r["action"] == "refund":
            parts.append(f"已为您提交订单 {r['order_id']} 的退款申请，退款单号 {r['refund_no']}，"
                         f"金额 {r['amount']} 元，预计 {r['eta_hours']} 小时内原路退回。")
        elif r["action"] == "address_change":
            if r["ok"]:
                parts.append(f"订单 {r['order_id']} 收货地址已修改成功。")
            else:
                parts.append("改地址需要您提供新的完整收货地址（省市区+详细地址+电话）。")
            parts.append(f"提示：{r['note']}。")
        elif r["action"] == "invoice":
            parts.append(f"订单 {r['order_id']} 已提交开票，发票号 {r['invoice_no']}，"
                         f"预计 {r['eta_hours']} 小时内发送到您的邮箱。")
        elif r["action"] == "recharge_query":
            parts.append(f"已查到账号 {r['uid']} 的充值记录：{r['last_recharge']}，当前状态「{r['status']}」。")
        elif r["action"] == "ban_appeal":
            parts.append(f"已为账号 {r['uid']} 提交申诉，申诉单号 {r['appeal_no']}，"
                         f"安全团队会在 {r['eta_hours']} 小时内复核并回复。")
        elif r["action"] == "item_recover":
            parts.append(f"已为账号 {r['uid']} 提交道具核查工单 {r['ticket_no']}，预计 {r['eta_hours']} 小时内处理。")
        elif r["action"] == "account_recover":
            parts.append(f"账号 {r['uid']} 已进入找回流程，{r['next']}。")
        elif r["action"] == "report_cheat":
            parts.append(f"举报已受理，编号 {r['report_no']}，反外挂系统会复核该玩家行为。")
        if top and r["action"] not in ("order_query", "logistics"):
            parts.append(top["a"] if len(top["a"]) <= 80 else top["a"][:80] + "…")
        parts.append(CLOSING)
        return self._join_unique(parts)

    def _compose_kb(self, cfg, emo, top, hits) -> str:
        text = self._empathy(emo) + top["a"]
        if len(text) < 40 and len(hits) > 1:
            text += hits[1]["a"]
        return text + CLOSING

    def _compose_suggest(self, cfg, top) -> str:
        return f"[建议话术] {top['a']}（参考知识 {top['id']}/{top['scope']}）"

    def _handoff_text(self, cfg) -> str:
        return ("好的，这个问题我帮您转接人工客服进一步处理，已记录您的情况，"
                "稍后会有同事跟进，请您稍等。")

    def _ask_param(self, need: str) -> str:
        if need == "order_id":
            return "好的，麻烦您提供一下订单号（订单详情页可直接复制），我马上帮您查询处理。"
        if need == "uid":
            return "好的，麻烦您提供一下角色 ID（游戏内「设置-个人信息」可查看），我马上帮您处理。"
        return "麻烦您补充一下相关信息，我马上帮您处理。"

    def _join_unique(self, parts: list[str]) -> str:
        seen, out = set(), []
        for p in parts:
            for s in re.split(r"(?<=[。！？])", p):
                s = s.strip()
                if not s:
                    continue
                key = s[:12]
                if key in seen:
                    continue
                seen.add(key)
                out.append(s)
        return "".join(out)
