"""Parse a captured Feishu FAQ document into section sources and pending Q&A rows."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402
from tools.import_faq_pairs import keywords_for, normalize_question  # noqa: E402
from bpo.router import detect_intent  # noqa: E402


def read_lines(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8") as handle:
        return [line.strip().replace("\u200b", "") for line in handle if line.strip()]


def known_headings(lines: list[str]) -> list[str]:
    headings = []
    for line in lines[:100]:
        if re.match(r"^\d+\.\d+(?:\s+|$)", line) or re.match(r"^\d+\.\s+\D", line):
            headings.append(line)
    return list(dict.fromkeys(headings))


def section_key(line: str) -> str:
    match = re.match(r"^(\d+(?:\.\d+)?)(?:\.?\s+|$)", line)
    return match.group(1) if match else ""


def section_title(key: str, heading: str) -> str:
    return re.sub(r"^\d+(?:\.\d+)?\.?\s*", "", heading).strip() or key


def parse_sections(lines: list[str]) -> list[dict]:
    headings = known_headings(lines)
    by_key = {}
    for heading in headings:
        key = section_key(heading)
        if key:
            by_key[key] = heading
    positions = []
    for index, line in enumerate(lines):
        key = section_key(line)
        if key in by_key and (
            line == by_key[key]
            or re.match(rf"^{re.escape(key)}(?:\.?\s+|$)", line)
        ):
            positions.append((index, key, line))
    sections = []
    for pos_index, (start, key, heading) in enumerate(positions):
        end = len(lines)
        for later_pos, _, _ in positions[pos_index + 1:]:
            if later_pos > start:
                end = later_pos
                break
        body = "\n".join(lines[start + 1:end]).strip()
        if body:
            sections.append({
                "key": key,
                "title": section_title(key, by_key[key]),
                "text": body,
            })
    # Prefer the latest complete block for repeated numbered headings.
    latest = {}
    for section in sections:
        latest[section["key"]] = section
    return sorted(latest.values(), key=lambda row: [int(x) for x in row["key"].split(".")])


def extract_qa(section: dict) -> list[dict]:
    lines = section["text"].splitlines()
    pairs = []
    index = 0
    while index < len(lines):
        question_match = re.match(r"^Q\s*[:：]\s*(.+)$", lines[index], re.I)
        if not question_match:
            index += 1
            continue
        question = question_match.group(1).strip()
        answer_parts = []
        index += 1
        while index < len(lines) and not re.match(r"^Q\s*[:：]", lines[index], re.I):
            answer_match = re.match(r"^A\s*[:：]\s*(.*)$", lines[index], re.I)
            if answer_match:
                answer_parts.append(answer_match.group(1).strip())
            elif answer_parts:
                answer_parts.append(lines[index].strip())
            index += 1
        answer = "\n".join(part for part in answer_parts if part).strip()
        if question and answer:
            pairs.append({"q": question, "a": answer, "group": section["title"]})
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--text-file", required=True)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--status", default="pending")
    parser.add_argument("--visibility", default="internal")
    parser.add_argument("--replace-source", action="store_true")
    args = parser.parse_args()

    cfg = config.load_project(args.project)
    sections = parse_sections(read_lines(args.text_file))
    source_path = os.path.join(config.KB_SOURCE_DIR, f"{args.project}.jsonl")
    kb_path = os.path.join(config.KB_DIR, f"l2_{args.project}.jsonl")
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
    skipped_duplicates = 0
    existing_questions = {normalize_question(str(row.get("q") or "")) for row in entries}
    for section in sections:
        source_text = f"{section['title']}\n\n{section['text']}".strip()
        section_digest = hashlib.sha1(
            source_text.encode("utf-8")
        ).hexdigest()[:10]
        source_id = f"src-{args.project}-faq-doc-{source_digest}-{section_digest}"
        if source_id not in seen_source_ids:
            sources.append({
                "id": source_id,
                "project": args.project,
                "kind": "feishu_faq_document",
                "title": f"{section['key']} {section['title']}",
                "path": [args.source_name, section["title"]],
                "text": source_text,
                "status": "draft",
                "visibility": "internal",
                "source": {
                    "type": "feishu_faq_document",
                    "name": args.source_name,
                    "locator": f"section {section['key']}",
                    "url": args.source_url,
                },
                "fields": {"section": section["key"]},
            })
            seen_source_ids.add(source_id)
            added_sources += 1

        for pair in extract_qa(section):
            normalized = normalize_question(pair["q"])
            if normalized in existing_questions:
                skipped_duplicates += 1
                continue
            item_digest = hashlib.sha1(
                (pair["q"] + "\n" + pair["a"]).encode("utf-8")
            ).hexdigest()[:10]
            intent, _ = detect_intent(pair["q"] + " " + pair["a"][:120])
            entries.append(knowledge.normalize_entry({
                "id": f"l2-{args.project}-faq-doc-{item_digest}",
                "scope": "l2",
                "intent": intent,
                "q": pair["q"],
                "keywords": keywords_for(pair["q"], pair["a"]),
                "a": pair["a"],
                "status": args.status,
                "visibility": args.visibility,
                "source": {
                    "type": "feishu_faq_document",
                    "name": args.source_name,
                    "locator": f"{section['key']} {section['title']}",
                    "url": args.source_url,
                },
                "source_id": source_id,
                "tags": ["feishu", "faq", args.project],
                "updated_at": knowledge.now_iso(),
            }))
            existing_questions.add(normalized)
            added_entries += 1

    config.write_jsonl(source_path, sources)
    config.write_jsonl(kb_path, entries)
    print(json.dumps({
        "project": args.project,
        "sections": len(sections),
        "added_sources": added_sources,
        "added_entries": added_entries,
        "skipped_duplicates": skipped_duplicates,
        "source_total": len(sources),
        "entry_total": len(entries),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
