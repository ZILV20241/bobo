"""Consolidate per-image Windows OCR output into section-level knowledge sources."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import OrderedDict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402


def clean_text(text: str) -> str:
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
    parser.add_argument("--coverage-out", required=True)
    parser.add_argument("--no-redact", action="store_true")
    args = parser.parse_args()

    rows = config.read_jsonl(args.ocr)
    grouped: "OrderedDict[str, dict]" = OrderedDict()
    seen_by_section: dict[str, set[str]] = {}
    for row in rows:
        section = str(row.get("section") or "未分章节")
        sha = str(row.get("sha256") or "")
        seen = seen_by_section.setdefault(section, set())
        if sha and sha in seen:
            continue
        seen.add(sha)
        group = grouped.setdefault(
            section,
            {
                "section": section,
                "path": row.get("path") or [args.source_name, section],
                "images": [],
            },
        )
        group["images"].append(row)

    target = os.path.join(config.KB_SOURCE_DIR, f"{args.project}.jsonl")
    existing = config.read_jsonl(target)
    ocr_digest = hashlib.sha256(
        "\n".join(sorted(str(row.get("sha256") or "") for row in rows)).encode("utf-8")
    ).hexdigest()[:12]
    existing = [
        row for row in existing
        if not (
            row.get("source", {}).get("type") == "docx_ocr"
            and row.get("source", {}).get("document_id") == ocr_digest
        )
    ]
    output_rows = []
    coverage_sections = []
    for index, (section, group) in enumerate(grouped.items(), 1):
        blocks = []
        image_facts = []
        empty_count = 0
        for image_index, image in enumerate(group["images"], 1):
            text = clean_text(image.get("text", ""))
            if not args.no_redact:
                text = scrub_pii(text)
            if not text:
                empty_count += 1
            blocks.append(
                f"[图片 {image_index}]\n{text or '[OCR未识别出文字]'}"
            )
            image_facts.append(
                {
                    "sha256": image.get("sha256"),
                    "path": image.get("image_path"),
                    "width": image.get("width"),
                    "height": image.get("height"),
                    "status": image.get("status"),
                }
            )
        text = f"{section}\n\n" + "\n\n".join(blocks)
        text_hash = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
        row_id = f"src-{args.project}-ocr-{ocr_digest}-{index:03d}-{text_hash}"
        output_rows.append(
            {
                "id": row_id,
                "project": args.project,
                "kind": "docx_ocr_section",
                "title": section,
                "path": group["path"],
                "text": text,
                "status": "draft",
                "visibility": "internal",
                "source": {
                    "type": "docx_ocr",
                    "name": args.source_name,
                    "locator": section,
                    "document_id": ocr_digest,
                },
                "fields": {
                    "image_count": len(group["images"]),
                    "ocr_empty_count": empty_count,
                    "images": image_facts,
                },
            }
        )
        coverage_sections.append(
            {
                "section": section,
                "image_count": len(group["images"]),
                "ocr_empty_count": empty_count,
                "text_chars": len(text),
                "source_id": row_id,
            }
        )

    config.write_jsonl(target, existing + output_rows)
    coverage = {
        "project": args.project,
        "source_name": args.source_name,
        "ocr_rows": len(rows),
        "sections": len(output_rows),
        "images": sum(item["image_count"] for item in coverage_sections),
        "ocr_empty": sum(item["ocr_empty_count"] for item in coverage_sections),
        "section_coverage": coverage_sections,
    }
    config.write_json(args.coverage_out, coverage)
    print(json.dumps(
        {
            "project": args.project,
            "sections": len(output_rows),
            "images": coverage["images"],
            "ocr_empty": coverage["ocr_empty"],
            "source_file": target,
            "coverage": args.coverage_out,
        },
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
