"""多项目质检引擎：按项目 rubric 全量打分，红线一票否决。

评分语义：
- policy_accuracy  回答是否有知识/政策依据（敷衍、无信息量 -> 低分）
- empathy          是否有共情表达（轻场景不考核）
- closure          是否给出明确时限/下一步（轻场景不考核）
- compliance       禁语与红线，命中即一票否决
"""
from __future__ import annotations

import re

HEDGE_WORDS = ["不知道", "自己查", "不归我们管", "等着就行", "随便", "爱要不要", "爱玩不玩",
               "没办法", "找不回", "退不了", "开不了", "改不了", "不补", "没达标", "管不了", "怪谁"]
INFO_WORDS = ["已发货", "已提交", "已申请", "已为您", "预计", "处理中", "请提供", "建议", "核实",
              "支持", "规则", "到账", "审核", "状态", "申请", "帮您", "查询", "原路", "7天",
              "48小时", "24小时", "可以"]
LIGHT_INTENTS = {"greeting", "thanks"}


def _agent_messages(session: dict) -> list[dict]:
    return [m for m in session.get("messages", []) if m.get("role") == "agent"]


def _first_response_sec(session: dict) -> float | None:
    msgs = session.get("messages", [])
    first_customer = next((m for m in msgs if m.get("role") == "customer"), None)
    first_agent = next((m for m in msgs if m.get("role") == "agent"), None)
    if not first_customer or not first_agent:
        return None
    return float(first_agent.get("ts", 0) - first_customer.get("ts", 0))


def _has_substance(text: str) -> bool:
    if any(h in text for h in HEDGE_WORDS):
        return False
    return any(w in text for w in INFO_WORDS) or bool(re.search(r"\d", text))


def score_session(cfg: dict, session: dict) -> dict:
    rubric = cfg["qa_rubric"]
    agents = _agent_messages(session)
    full_agent = "\n".join(m.get("text", "") for m in agents)
    intent = session.get("intent", "")
    light = intent in LIGHT_INTENTS
    dims = []
    total = 0.0
    weight_sum = 0.0
    auto_fail_hits = []

    for d in rubric["dimensions"]:
        w = d["weight"]
        weight_sum += w
        got, note = 0.0, ""
        if light and d["key"] in ("policy_accuracy", "empathy", "closure"):
            got, note = w, "轻场景不考核"
        elif d["type"] == "regex":
            hit = [p for p in d["patterns"] if re.search(p, full_agent)]
            got = w if hit else w * 0.5
            note = f"命中{len(hit)}项" if hit else "未命中安抚/时限表达"
        elif d["type"] == "banned":
            hit = [p for p in d["patterns"] if p in full_agent]
            if hit:
                got = 0.0
                note = "违规：" + "、".join(hit)
                auto_fail_hits.extend(hit)
            else:
                got = w
                note = "无违规"
        elif d["type"] == "kb_grounding":
            cites = session.get("citations") or []
            ok = bool(cites) or _has_substance(full_agent)
            got = w if ok else w * 0.2
            note = "有知识依据" if ok else "敷衍/无依据"
        dims.append({"key": d["key"], "name": d["name"], "weight": w,
                     "got": round(got, 1), "note": note})
        total += got

    score = round(total / max(1, weight_sum) * 100, 1)
    if light and (len(full_agent) < 6 or any(h in full_agent for h in HEDGE_WORDS)):
        score = round(score * 0.5, 1)

    if auto_fail_hits:
        grade = "F"
    else:
        g = rubric.get("grade", {"A": 90, "B": 78, "C": 60})
        grade = "A" if score >= g["A"] else "B" if score >= g["B"] else "C" if score >= g["C"] else "D"

    fr = _first_response_sec(session)
    sla = cfg.get("sla", {}).get("first_response_sec", 30)
    sla_ok = fr is not None and fr <= sla

    return {
        "session_id": session.get("id"),
        "project": cfg["id"],
        "agent": session.get("agent"),
        "intent": intent,
        "score": score,
        "grade": grade,
        "auto_fail": bool(auto_fail_hits),
        "auto_fail_hits": auto_fail_hits,
        "first_response_sec": fr,
        "sla_ok": sla_ok,
        "dimensions": dims,
        "text": full_agent[:200],
    }


def run_all(sessions_by_project: dict[str, list[dict]], projects: dict[str, dict]) -> list[dict]:
    rows = []
    for pid, sessions in sessions_by_project.items():
        cfg = projects[pid]
        for s in sessions:
            rows.append(score_session(cfg, s))
    return rows


def summary(rows: list[dict]) -> dict:
    if not rows:
        return {}
    n = len(rows)
    return {
        "sessions": n,
        "avg_score": round(sum(r["score"] for r in rows) / n, 1),
        "pass_rate": round(sum(1 for r in rows if r["score"] >= 60 and not r["auto_fail"]) / n, 3),
        "auto_fail_rate": round(sum(1 for r in rows if r["auto_fail"]) / n, 3),
        "grade_dist": {g: sum(1 for r in rows if r["grade"] == g) for g in "ABCDF"},
        "sla_ok_rate": round(sum(1 for r in rows if r["sla_ok"]) / n, 3),
    }
