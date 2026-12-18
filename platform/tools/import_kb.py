"""导入真实知识库：Excel / CSV / JSONL -> kb/l2_<project>.jsonl

支持列名：问题 / 答案 / 关键词（可选）/ 意图（可选）/ 范围（可选）
认不出列名时手动指定：
    --col-q 问题 --col-a 答案 --col-kw 关键词 --col-intent 意图

用法：
    python tools/import_kb.py --project egg_duck --file 常见问题.xlsx
    python tools/import_kb.py --project egg_duck --file faq.csv --replace
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config, knowledge  # noqa: E402
from bpo.kb import tokenize  # noqa: E402
from bpo.router import detect_intent  # noqa: E402

Q_KEYS = ["问题", "标准问", "question", "query", "客户问题", "问法", "q"]
A_KEYS = ["答案", "回复", "answer", "标准答案", "话术", "a"]
KW_KEYS = ["关键词", "关键字", "keywords", "kw"]
INTENT_KEYS = ["意图", "分类", "intent", "类别"]

STOP = {"你好", "在吗", "在么", "有人", "请问", "一下", "可以", "能不", "你们", "我们",
        "这个", "那个", "什么", "怎么", "已经", "还是", "不是", "就是"}


def find_col(headers: list[str], keys: list[str]) -> str | None:
    low = {h.lower().strip(): h for h in headers}
    for k in keys:
        if k in low:
            return low[k]
    for h in headers:
        for k in keys:
            if k in h.lower().strip():
                return h
    return None


def read_rows(path: str, encoding: str, sheet: str | None) -> list[dict]:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(c or "").strip() for c in rows[0]]
        return [dict(zip(headers, r)) for r in rows[1:] if any(r)]
    if ext == ".jsonl":
        return config.read_jsonl(path)
    if ext == ".json":
        with open(path, "r", encoding=encoding) as f:
            data = json.load(f)
        return data if isinstance(data, list) else data.get("data", [])
    with open(path, "r", encoding=encoding, newline="") as f:
        return list(csv.DictReader(f))


def make_id(project: str, q: str) -> str:
    return f"l2-{project}-" + hashlib.md5(q.encode("utf-8")).hexdigest()[:6]


def auto_keywords(q: str, a: str) -> list[str]:
    toks = [t for t in tokenize(q + " " + a[:40]) if t not in STOP and len(t) >= 2]
    seen, out = set(), []
    for t in toks:
        if t not in seen:
            seen.add(t)
            out.append(t)
        if len(out) >= 8:
            break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--encoding", default="utf-8-sig")
    ap.add_argument("--sheet", default=None)
    ap.add_argument("--col-q"); ap.add_argument("--col-a")
    ap.add_argument("--col-kw"); ap.add_argument("--col-intent")
    ap.add_argument("--replace", action="store_true", help="覆盖现有 L2 知识（默认追加）")
    args = ap.parse_args()

    rows = read_rows(args.file, args.encoding, args.sheet)
    if not rows:
        print("文件为空或读取失败")
        return
    headers = list(rows[0].keys())
    cq = args.col_q or find_col(headers, Q_KEYS)
    ca = args.col_a or find_col(headers, A_KEYS)
    ck = args.col_kw or find_col(headers, KW_KEYS)
    ci = args.col_intent or find_col(headers, INTENT_KEYS)
    print("识别到的列：", {"问题": cq, "答案": ca, "关键词": ck, "意图": ci})
    if not cq or not ca:
        print(f"缺少问题/答案列，请用 --col-q / --col-a 指定。可用列名：{headers}")
        return

    target = os.path.join(config.KB_DIR, f"l2_{args.project}.jsonl")
    existing = [] if args.replace else config.read_jsonl(target)
    seen = {e.get("q", "").strip() for e in existing}
    added = 0
    for r in rows:
        q = str(r.get(cq) or "").strip()
        a = str(r.get(ca) or "").strip()
        if not q or not a or q in seen:
            continue
        raw_kw = r.get(ck) if ck else ""
        if isinstance(raw_kw, list):
            keywords = [str(k).strip() for k in raw_kw if str(k).strip()]
        else:
            kw = str(raw_kw or "").strip()
            keywords = [
                k.strip() for k in re.split(r"[,，;；\s]+", kw) if k.strip()
            ]
        keywords = keywords or auto_keywords(q, a)
        intent = str(r.get(ci) or "").strip() if ci else ""
        if not intent or intent in ("其他", "-"):
            intent, _ = detect_intent(q + " " + a[:30])
        source = r.get("source")
        if not source:
            source = {"type": "file_import", "name": os.path.basename(args.file),
                      "locator": ""}
        status = str(r.get("status") or "confirmed")
        visibility = str(r.get("visibility") or "public")
        entry = knowledge.normalize_entry({
            "id": str(r.get("id") or make_id(args.project, q)),
            "scope": str(r.get("scope") or "l2"),
            "intent": intent,
            "q": q,
            "keywords": keywords,
            "a": a,
            "status": status,
            "visibility": visibility,
            "source": source,
            "source_id": str(r.get("source_id") or ""),
            "owner": str(r.get("owner") or ""),
            "tags": r.get("tags") or [],
            "updated_at": knowledge.now_iso(),
        })
        existing.append(entry)
        seen.add(q)
        added += 1

    config.write_jsonl(target, existing)
    print(f"导入 {added} 条，共 {len(existing)} 条 -> {target}")
    print("重启服务后生效（或调用 /api/extract/apply 后会自动热加载）")


if __name__ == "__main__":
    main()
