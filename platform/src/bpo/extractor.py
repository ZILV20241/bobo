"""知识自动抽取：历史会话 -> L2 知识草案。

流程：意图分类 -> 问题聚类（token Jaccard）-> 选最佳回答 -> 去重 -> 可选 LLM 润色
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter

from . import config, qa, router
from .kb import tokenize

STOP_TOKENS = {"你好", "在吗", "在么", "有人", "请问", "一下", "可以", "能不", "能不",
               "你们", "我们", "这个", "那个", "什么", "怎么", "已经", "还是"}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _clean(text: str, limit: int = 60) -> str:
    text = re.sub(r"\s+", "", text or "")
    return text[:limit]


def _draft_id(project_id: str, q: str) -> str:
    h = hashlib.md5((project_id + q).encode("utf-8")).hexdigest()[:6]
    return f"l2-{project_id}-{h}"


PREFIX = {"RF": "退款单号", "AP": "申诉单号", "IT": "工单号", "RC": "举报编号", "INV": "发票号"}


def _generalize(text: str) -> str:
    """知识条目要通用：去掉案例里的具体单号、时间戳、客套结尾。"""
    text = re.sub(r"(退款单号|申诉单号|工单号|举报编号|发票号)\s*(RF|AP|IT|RC|INV)\d{6,}", r"\1", text)
    text = re.sub(r"\b(RF|AP|IT|RC|INV)\d{6,}", lambda m: PREFIX.get(m.group(1), "单号"), text)
    text = re.sub(r"20\d{2}-\d{2}-\d{2}[ T]\d{2}:\d{2}", "", text)
    text = text.replace("还有其他可以帮您的吗？", "")
    return re.sub(r"\s{2,}", " ", text).strip()


def _existing_qs(project_id: str) -> list[set]:
    path = os.path.join(config.KB_DIR, f"l2_{project_id}.jsonl")
    return [set(tokenize(e.get("q", ""))) for e in config.read_jsonl(path)]


def extract_faqs(sessions: list[dict], cfg: dict, min_support: int = 2,
                 llm=None) -> list[dict]:
    project_id = cfg["id"]
    items = []
    for s in sessions:
        cust = next((m["text"] for m in s["messages"] if m["role"] == "customer"), "")
        agent = next((m["text"] for m in s["messages"] if m["role"] == "agent"), "")
        if not cust or not agent or len(agent) < 10:
            continue
        qa_row = qa.score_session(cfg, s)
        if qa_row["auto_fail"]:
            continue
        intent, _ = router.detect_intent(cust)
        items.append({"q": cust, "a": agent, "intent": intent,
                      "score": qa_row["score"], "sid": s["id"]})

    # 聚类
    clusters: list[dict] = []
    for it in items:
        toks = set(tokenize(it["q"]))
        for c in clusters:
            if c["intent"] == it["intent"] and jaccard(c["tokens"], toks) >= 0.45:
                c["items"].append(it)
                c["tokens"] |= toks
                break
        else:
            clusters.append({"intent": it["intent"], "tokens": toks, "items": [it]})

    existing = _existing_qs(project_id)
    drafts = []
    for c in clusters:
        if len(c["items"]) < min_support:
            continue
        best = max(c["items"], key=lambda x: (x["score"], len(x["a"])))
        if best["score"] < 55:
            continue
        q = _clean(best["q"])
        if any(jaccard(set(tokenize(q)), e) >= 0.6 for e in existing):
            continue

        freq = Counter()
        for it in c["items"]:
            freq.update(t for t in tokenize(it["q"]) if t not in STOP_TOKENS and len(t) >= 2)
        bad_head = set("个这那哪什怎为是了和与就都也还你我他")
        bad_tail = set("吗呢吧的了啊呀么")
        keywords = [w for w, _ in freq.most_common(30)
                    if w[0] not in bad_head and w[-1] not in bad_tail][:8] or [q[:6]]

        answer = best["a"]
        if llm is not None:
            try:
                polished = llm.polish_faq(q, answer, cfg)
                m = re.search(r"\{.*\}", polished or "", re.S)
                if m:
                    obj = json.loads(m.group(0))
                    q = _clean(obj.get("q") or q, 20)
                    answer = (obj.get("a") or answer)[:120]
            except Exception:  # noqa: BLE001
                pass

        drafts.append({
            "id": _draft_id(project_id, q),
            "project": project_id,
            "intent": c["intent"],
            "q": q,
            "keywords": keywords,
            "a": _generalize(answer)[:120],
            "support": len(c["items"]),
            "avg_score": round(sum(i["score"] for i in c["items"]) / len(c["items"]), 1),
            "samples": [i["sid"] for i in c["items"][:5]],
        })

    drafts.sort(key=lambda d: (-d["support"], -d["avg_score"]))
    return drafts
