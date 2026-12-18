"""Import validated Feishu FAQ rows as internal sources and reviewable KB entries."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from difflib import SequenceMatcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402
from bpo.kb import tokenize  # noqa: E402
from bpo.router import detect_intent  # noqa: E402

STOP = {
    "请问", "一下", "可以", "怎么", "如何", "为什么", "是否", "什么",
    "游戏", "玩家", "客服", "处理", "需要",
}


def normalize_question(text: str) -> str:
    text = re.sub(r"[\s，。！？!?、；;：:（）()《》\"'“”‘’]+", "", text or "")
    return text.lower()


def keywords_for(question: str, answer: str) -> list[str]:
    tokens = [
        token for token in tokenize(question + " " + answer[:240])
        if token not in STOP and len(token) >= 2
    ]
    return list(dict.fromkeys(tokens))[:12]


def read_array(path: str) -> list:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError("输入 JSON 必须是数组")
    return data


def collapse_consecutive(values: list[str]) -> list[str]:
    result = []
    for value in values:
        value = str(value or "").strip()
        if value and (not result or result[-1] != value):
            result.append(value)
    return result


def read_pairs(path: str) -> list[dict]:
    data = read_array(path)
    rows = []
    for item in data:
        q = str(item.get("q") or item.get("question") or "").strip()
        a = str(item.get("a") or item.get("answer") or "").strip()
        if q and a:
            rows.append({**item, "q": q, "a": a})
    return rows


def pairs_from_columns(questions_path: str, answers_path: str, reverse_answers: bool) -> list[dict]:
    questions = collapse_consecutive(read_array(questions_path))
    answers = [str(item or "").strip() for item in read_array(answers_path)]
    if reverse_answers:
        answers.reverse()
    answers = collapse_consecutive(answers)
    if len(questions) != len(answers):
        raise ValueError(f"问题与答案数量不一致: questions={len(questions)}, answers={len(answers)}")
    return [{"q": question, "a": answer} for question, answer in zip(questions, answers)]


def is_duplicate(question: str, existing: list[dict]) -> str | None:
    normalized = normalize_question(question)
    for row in existing:
        old = normalize_question(str(row.get("q") or ""))
        if not old:
            continue
        if normalized == old or SequenceMatcher(None, normalized, old).ratio() >= 0.94:
            return str(row.get("id") or "")
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--pairs-file")
    parser.add_argument("--questions-file")
    parser.add_argument("--answers-file")
    parser.add_argument("--answers-order", choices=["forward", "reverse"], default="forward")
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--status", default="pending")
    parser.add_argument("--visibility", default="internal")
    parser.add_argument("--replace-source", action="store_true")
    args = parser.parse_args()

    cfg = config.load_project(args.project)
    source_path = os.path.join(config.KB_SOURCE_DIR, f"{cfg['id']}.jsonl")
    kb_path = os.path.join(config.KB_DIR, f"l2_{cfg['id']}.jsonl")
    sources = config.read_jsonl(source_path)
    entries = config.read_jsonl(kb_path)
    if args.replace_source:
        sources = [
            row for row in sources
            if row.get("source", {}).get("name") != args.source_name
        ]

    source_digest = hashlib.sha256(
        (args.source_name + "\n" + args.source_url).encode("utf-8")
    ).hexdigest()[:12]
    seen_source_ids = {row.get("id") for row in sources}
    added_sources = 0
    added_entries = 0
    duplicates = []
    skipped = []
    if args.pairs_file:
        pairs = read_pairs(args.pairs_file)
    elif args.questions_file and args.answers_file:
        pairs = pairs_from_columns(
            args.questions_file,
            args.answers_file,
            reverse_answers=args.answers_order == "reverse",
        )
    else:
        parser.error("需要 --pairs-file，或同时提供 --questions-file 与 --answers-file")
    for index, pair in enumerate(pairs, 1):
        question = pair["q"]
        answer = pair["a"]
        if len(question) < 3 or len(answer) < 3:
            skipped.append({"row": index, "reason": "too_short", "q": question})
            continue
        item_digest = hashlib.sha1(
            f"{args.project}\n{question}\n{answer}".encode("utf-8")
        ).hexdigest()[:10]
        source_id = f"src-{args.project}-faq-check-{source_digest}-{index:04d}-{item_digest}"
        if source_id not in seen_source_ids:
            sources.append({
                "id": source_id,
                "project": args.project,
                "kind": "feishu_faq_validation",
                "title": question,
                "path": [args.source_name, pair.get("group") or "FAQ 校验"],
                "text": f"标准问：{question}\n标准答：{answer}",
                "status": "draft",
                "visibility": "internal",
                "source": {
                    "type": "feishu_faq_validation",
                    "name": args.source_name,
                    "locator": f"FAQ row {index}",
                    "url": args.source_url,
                },
                "fields": {
                    "question": question,
                    "answer": answer,
                    "category": pair.get("group") or "",
                },
            })
            seen_source_ids.add(source_id)
            added_sources += 1

        duplicate_id = is_duplicate(question, entries)
        if duplicate_id:
            duplicates.append({"q": question, "existing_id": duplicate_id})
            continue
        intent, _ = detect_intent(question + " " + answer[:120])
        entry_id = f"l2-{args.project}-faq-check-{item_digest}"
        entries.append(knowledge.normalize_entry({
            "id": entry_id,
            "scope": "l2",
            "intent": intent,
            "q": question,
            "keywords": keywords_for(question, answer),
            "a": answer,
            "status": args.status,
            "visibility": args.visibility,
            "source": {
                "type": "feishu_faq_validation",
                "name": args.source_name,
                "locator": f"FAQ row {index}",
                "url": args.source_url,
            },
            "source_id": source_id,
            "tags": ["feishu", "faq_validation", args.project],
            "updated_at": knowledge.now_iso(),
        }))
        added_entries += 1

    config.write_jsonl(source_path, sources)
    config.write_jsonl(kb_path, entries)
    print(json.dumps({
        "project": args.project,
        "added_sources": added_sources,
        "added_entries": added_entries,
        "duplicates": len(duplicates),
        "skipped": len(skipped),
        "source_total": len(sources),
        "entry_total": len(entries),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
