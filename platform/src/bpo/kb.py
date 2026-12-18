"""三层知识库：L0 通用 / L1 行业 / L2 项目，带继承与 BM25 检索。"""
from __future__ import annotations

import math
import re
from collections import Counter

from . import config, knowledge

_CJK = re.compile(r"[\u4e00-\u9fff]")
_ASCII = re.compile(r"[a-zA-Z0-9]+")

# 常见停用片段（2-gram 噪声），命中则丢弃
STOP = {"的了", "的是", "是不", "不是", "这个", "那个", "什么", "怎么", "可以", "能不",
        "能不", "不能", "请问", "一下", "帮我", "我想", "我要", "你们", "我们", "就是",
        "还是", "但是", "而且", "因为", "所以", "如果", "现在", "已经", "一个", "没有"}

SCOPE_WEIGHT = {"l0": 1.00, "l1": 1.18, "l2": 1.38}


def tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    toks: list[str] = []
    for m in _ASCII.findall(text):
        toks.append(m)
    chars = _CJK.findall(text)
    for i in range(len(chars) - 1):
        bg = chars[i] + chars[i + 1]
        if bg not in STOP:
            toks.append(bg)
    return toks


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.2, b: float = 0.75):
        self.docs = docs
        self.k1 = k1
        self.b = b
        self.N = len(docs)
        self.avgdl = sum(len(d) for d in docs) / max(1, self.N)
        self.tf = [Counter(d) for d in docs]
        self.df = Counter()
        for d in docs:
            for t in set(d):
                self.df[t] += 1

    def idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1 + (self.N - df + 0.5) / (df + 0.5))

    def score(self, query_tokens: list[str], idx: int) -> float:
        tf = self.tf[idx]
        dl = len(self.docs[idx]) or 1
        s = 0.0
        for t in set(query_tokens):
            f = tf.get(t, 0)
            if not f:
                continue
            s += self.idf(t) * (f * (self.k1 + 1)) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
        return s


class KnowledgeBase:
    """按 kb_scope 加载 L0/L1/L2，L2 优先命中，未命中回落 L1/L0。"""

    def __init__(self):
        self.entries: list[dict] = []
        self.search_entries: list[dict] = []
        self.by_id: dict[str, dict] = {}
        self.bm25: BM25 | None = None
        self.sources: list[dict] = []
        self.source_bm25: BM25 | None = None

    def load_for_project(self, cfg: dict) -> "KnowledgeBase":
        entries: list[dict] = []
        seen: set[str] = set()
        for path in config.kb_files_for_project(cfg):
            for row in config.read_jsonl(path):
                if row["id"] in seen:
                    continue
                seen.add(row["id"])
                row.setdefault("scope", "l2")
                entries.append(knowledge.normalize_entry(row))
        self.entries = knowledge.resolve_conflicts(entries)
        self.search_entries = [entry for entry in entries if entry.get("searchable")]
        self.by_id = {e["id"]: e for e in entries}
        docs = [tokenize(e.get("q", "") + " " + " ".join(e.get("keywords", [])) + " " + e.get("a", "")[:60])
                for e in self.search_entries]
        self.bm25 = BM25(docs)
        self.sources = [
            source for source in knowledge.read_sources(cfg["id"])
            if source.get("status") != "archived"
        ]
        source_docs = [
            tokenize(
                str(source.get("title", "")) + " "
                + " ".join(str(part) for part in source.get("path", [])) + " "
                + str(source.get("text", ""))[:6000]
            )
            for source in self.sources
        ]
        self.source_bm25 = BM25(source_docs)
        return self

    def search(self, query: str, top_k: int = 3, intent: str | None = None) -> list[dict]:
        assert self.bm25 is not None
        q = tokenize(query)
        if not q:
            return []
        scored = []
        for i, e in enumerate(self.search_entries):
            raw = self.bm25.score(q, i)
            if raw <= 0:
                continue
            score = raw * SCOPE_WEIGHT.get(e.get("scope", "l0"), 1.0)
            # 意图一致加分
            if intent and e.get("intent") == intent:
                score *= 1.35
            # 关键词直接命中加分
            for kw in e.get("keywords", []):
                if kw and kw in query:
                    score *= 1.15
            scored.append((score, e))
        scored.sort(key=lambda x: x[0], reverse=True)
        out = []
        if not scored and intent:
            # 口语化说法（如「号被封了」）可能一个词都对不上，按意图兜底
            fallback = [e for e in self.search_entries if e.get("intent") == intent]
            fallback.sort(key=lambda e: {"l2": 0, "l1": 1, "l0": 2}.get(e.get("scope"), 3))
            for e in fallback[:top_k]:
                item = dict(e)
                item["_score"] = 0.4
                item["_conf"] = 0.35
                out.append(item)
            return out
        for score, e in scored[:top_k]:
            conf = 1 - math.exp(-score / 3.2)
            item = dict(e)
            item["_score"] = round(score, 4)
            item["_conf"] = round(min(0.99, conf), 4)
            out.append(item)
        return out

    def search_sources(self, query: str, top_k: int = 3) -> list[dict]:
        """Search internal evidence sources; these never become public facts directly."""
        assert self.source_bm25 is not None
        q = tokenize(query)
        if not q:
            return []
        scored = []
        for index, source in enumerate(self.sources):
            raw = self.source_bm25.score(q, index)
            if raw <= 0:
                continue
            title = str(source.get("title", "")).lower()
            bonus = 1.0
            for token in set(q):
                if token and token in title:
                    bonus += 0.08
            scored.append((raw * bonus, source))
        scored.sort(key=lambda item: item[0], reverse=True)
        results = []
        for score, source in scored[:top_k]:
            item = dict(source)
            item["_score"] = round(score, 4)
            item["_conf"] = round(min(0.95, 1 - math.exp(-score / 5.0)), 4)
            results.append(item)
        return results

    def stats(self) -> dict:
        by_scope = Counter(e.get("scope", "?") for e in self.entries)
        by_intent = Counter(e.get("intent", "other") for e in self.entries)
        by_status = Counter(e.get("status", "draft") for e in self.entries)
        by_visibility = Counter(e.get("visibility", "internal") for e in self.entries)
        return {
            "total": len(self.entries),
            "searchable": len(self.search_entries),
            "answer_eligible": sum(1 for e in self.entries if e.get("answer_eligible")),
            "sources": len(self.sources),
            "by_scope": dict(by_scope),
            "by_intent": dict(by_intent),
            "by_status": dict(by_status),
            "by_visibility": dict(by_visibility),
        }
