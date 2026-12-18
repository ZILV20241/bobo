"""验收评估：意图准确率、检索命中、自动化率、转人工率。"""
from __future__ import annotations

from . import config
from .engine import Engine


def run_eval(engine: Engine, project_id: str) -> dict:
    rows = config.read_jsonl(config.eval_file(project_id))
    if not rows:
        return {"project": project_id, "total": 0, "intent_accuracy": 0.0, "kb_hit_rate": 0.0,
                "kb_top1_rate": 0.0, "answer_include_rate": 0.0, "auto_rate": 0.0,
                "suggest_rate": 0.0, "escalate_rate": 0.0, "details": []}
    n = len(rows)
    intent_ok = 0
    kb_ok = 0
    kb_top1 = 0
    auto = 0
    suggest = 0
    escalate = 0
    include_ok = 0
    details = []

    for r in rows:
        res = engine.handle(project_id, r["query"], turn=1)
        if res["intent"] == r["expected_intent"]:
            intent_ok += 1
        cite_ids = [c["id"] for c in res["citations"]]
        top = cite_ids[0] if cite_ids else None
        if r.get("expected_kb") and top == r["expected_kb"]:
            kb_top1 += 1
        if r.get("expected_kb") and r["expected_kb"] in cite_ids:
            kb_ok += 1
        elif not r.get("expected_kb") and top:
            kb_ok += 1
            kb_top1 += 1
        must = r.get("must_include", [])
        if not must or all(k in res["reply"] for k in must):
            include_ok += 1
        if res["decision"] == "auto":
            auto += 1
        elif res["decision"] == "suggest":
            suggest += 1
        else:
            escalate += 1
        details.append({"id": r["id"], "query": r["query"], "intent": res["intent"],
                        "expected": r["expected_intent"], "decision": res["decision"],
                        "conf": res["confidence"]})

    return {
        "project": project_id,
        "total": n,
        "intent_accuracy": round(intent_ok / n, 3),
        "kb_hit_rate": round(kb_ok / n, 3),
        "kb_top1_rate": round(kb_top1 / n, 3),
        "answer_include_rate": round(include_ok / n, 3),
        "auto_rate": round(auto / n, 3),
        "suggest_rate": round(suggest / n, 3),
        "escalate_rate": round(escalate / n, 3),
        "details": details,
    }


def run_all(engine: Engine, project_ids: list[str]) -> list[dict]:
    return [run_eval(engine, pid) for pid in project_ids]
