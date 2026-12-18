"""Import read-only Feishu page screenshots' OCR text as internal sources."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402


def clean(text: str) -> str:
    text = (text or "").replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def scrub_pii(text: str) -> str:
    text = re.sub(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        "[EMAIL]",
        text,
    )
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[PHONE]", text)
    text = re.sub(r"(?<!\d)\d{8,}(?!\d)", "[ID]", text)
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--ocr", required=True)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--chunk-chars", type=int, default=12000)
    parser.add_argument("--replace-source", action="store_true")
    parser.add_argument("--no-redact", action="store_true")
    args = parser.parse_args()

    rows = config.read_jsonl(args.ocr)
    page_texts = []
    for row in rows:
        path = str(row.get("file") or "")
        page = os.path.splitext(os.path.basename(path))[0]
        text = clean(row.get("text", ""))
        if not args.no_redact:
            text = scrub_pii(text)
        if text:
            page_texts.append(f"[页面 {page}]\n{text}")
    full_text = "\n\n".join(page_texts)
    if not full_text:
        raise ValueError("OCR 文件中没有可用文本")

    chunks = []
    for offset in range(0, len(full_text), args.chunk_chars):
        chunks.append(full_text[offset:offset + args.chunk_chars])
    digest = hashlib.sha256(full_text.encode("utf-8")).hexdigest()[:12]
    target = os.path.join(config.KB_SOURCE_DIR, f"{args.project}.jsonl")
    existing = config.read_jsonl(target)
    if args.replace_source:
        existing = [
            row for row in existing
            if not (
                row.get("source", {}).get("type") == "feishu_page_ocr"
                and row.get("source", {}).get("name") == args.source_name
            )
        ]
    existing = [
        row for row in existing
        if not (
            row.get("source", {}).get("type") == "feishu_page_ocr"
            and row.get("source", {}).get("document_id") == digest
        )
    ]
    new_rows = []
    for index, chunk in enumerate(chunks, 1):
        new_rows.append(
            {
                "id": f"src-{args.project}-feishu-ocr-{digest}-{index:03d}",
                "project": args.project,
                "kind": "feishu_page_ocr",
                "title": f"{args.title}（第{index}段）",
                "path": [args.title],
                "text": chunk,
                "status": "draft",
                "visibility": "internal",
                "source": {
                    "type": "feishu_page_ocr",
                    "name": args.source_name,
                    "locator": f"page OCR {index}/{len(chunks)}",
                    "url": args.url,
                    "document_id": digest,
                },
                "fields": {
                    "pages": len(page_texts),
                    "chunks": len(chunks),
                },
            }
        )
    config.write_jsonl(target, existing + new_rows)
    print(json.dumps(
        {
            "project": args.project,
            "pages": len(page_texts),
            "chunks": len(chunks),
            "chars": len(full_text),
            "target": target,
        },
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
