"""VOC 客户之声：意图分布、负面原话、未解决、CSAT、知识缺口。"""
from __future__ import annotations

from collections import Counter, defaultdict

from . import router


def build_voc(sessions_by_project: dict[str, list[dict]], qa_rows: list[dict]) -> dict:
    out = {}
    low_by_project = defaultdict(list)
    for r in qa_rows:
        if r["score"] < 60 or r["auto_fail"]:
            low_by_project[r["project"]].append(r["session_id"])

    for pid, sessions in sessions_by_project.items():
        intents = Counter()
        negative = []
        unresolved = []
        csat = []
        for s in sessions:
            text = " ".join(m.get("text", "") for m in s.get("messages", []) if m.get("role") == "customer")
            intent, _ = router.detect_intent(text)
            intents[intent] += 1
            if s.get("csat") is not None:
                csat.append(s["csat"])
            if router.emotion_score(text) >= 0.3:
                negative.append({"id": s["id"], "text": text[:80], "emotion": router.emotion_score(text)})
            if not s.get("resolved", True):
                unresolved.append({"id": s["id"], "text": text[:80], "reason": s.get("resolve_reason", "")})
        out[pid] = {
            "sessions": len(sessions),
            "top_intents": intents.most_common(8),
            "negative_count": len(negative),
            "negative_samples": sorted(negative, key=lambda x: -x["emotion"])[:5],
            "unresolved_count": len(unresolved),
            "unresolved_samples": unresolved[:5],
            "csat_avg": round(sum(csat) / len(csat), 3) if csat else None,
            "low_quality_sessions": low_by_project.get(pid, [])[:10],
        }
    return out


def knowledge_gaps(sessions_by_project: dict[str, list[dict]], qa_rows: list[dict]) -> list[dict]:
    """低分会话 + 未解决 -> 知识缺口候选。"""
    by_id = {}
    for pid, sessions in sessions_by_project.items():
        for s in sessions:
            by_id[s["id"]] = (pid, s)
    gaps = []
    for r in qa_rows:
        if r["score"] >= 60 and not r["auto_fail"]:
            continue
        pid, s = by_id.get(r["session_id"], (None, None))
        if not s:
            continue
        text = " ".join(m.get("text", "") for m in s.get("messages", []) if m.get("role") == "customer")
        issues = []
        for d in r["dimensions"]:
            if d["got"] < d["weight"] * 0.6 and d["note"] not in issues:
                issues.append(d["note"])
        gaps.append({"project": pid, "session": r["session_id"], "score": r["score"],
                     "intent": r["intent"], "question": text[:60],
                     "issue": "；".join(issues)[:80]})
    gaps.sort(key=lambda x: x["score"])
    return gaps[:20]
