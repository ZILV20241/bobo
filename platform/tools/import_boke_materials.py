"""导入波克 Word 产品资料和 Excel 质检标准。

产品资料先进入 kb/sources/<project>.jsonl，默认 internal/draft，不参与自动回复。
质检标准写入 config/qa_rubrics/boke.json，结构化保存规则、级别、说明和豁免。

该工具需要 python-docx 和 openpyxl，仅用于离线导入；Web 服务仍保持标准库零依赖。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config, knowledge  # noqa: E402

HEADING_RE = re.compile(
    r"^(?:[一二三四五六七八九十]+、|\d+(?:\.\d+){1,3}\s*|第[一二三四五六七八九十]+[章节])"
)
PLACEHOLDER_RE = re.compile(r"点击图片可查看完整电子表格|嵌入图片|嵌入表格")


def iter_blocks(doc: Document):
    for child in doc.element.body.iterchildren():
        if child.tag.endswith("}p"):
            yield Paragraph(child, doc)
        elif child.tag.endswith("}tbl"):
            yield Table(child, doc)


def paragraph_parts(paragraph: Paragraph) -> tuple[str, int, int]:
    visible = []
    struck = 0
    image_count = len(paragraph._p.xpath(".//a:blip"))
    for run in paragraph.runs:
        text = run.text or ""
        if run.font.strike or run.font.double_strike:
            struck += len(text)
            continue
        visible.append(text)
    return "".join(visible).strip(), struck, image_count


def cell_text(cell) -> tuple[str, int]:
    parts = []
    struck = 0
    for paragraph in cell.paragraphs:
        text, hidden, _ = paragraph_parts(paragraph)
        if text:
            parts.append(text)
        struck += hidden
    return "\n".join(parts).strip(), struck


def table_text(table: Table) -> tuple[str, int, int]:
    rows = []
    struck = 0
    image_count = len(table._tbl.xpath(".//a:blip"))
    for row in table.rows:
        cells = []
        for cell in row.cells:
            text, hidden = cell_text(cell)
            struck += hidden
            cells.append(text)
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows), struck, image_count


def doc_blocks(path: Path) -> tuple[list[str], dict]:
    doc = Document(path)
    visible_blocks = []
    struck_total = 0
    image_count = 0
    table_count = 0
    for block in iter_blocks(doc):
        if isinstance(block, Paragraph):
            text, struck, images = paragraph_parts(block)
            struck_total += struck
            image_count += images
            if text:
                visible_blocks.append(text)
            elif images:
                visible_blocks.append("[嵌入图片未提取]")
        else:
            text, struck, images = table_text(block)
            table_count += 1
            struck_total += struck
            image_count += images
            if text:
                visible_blocks.append(text)
            elif images:
                visible_blocks.append("[嵌入表格/图片未提取]")
    with zipfile.ZipFile(path) as zf:
        media = [
            {"name": name, "bytes": zf.getinfo(name).file_size}
            for name in zf.namelist()
            if name.startswith("word/media/")
        ]
    meta = {
        "struck_chars_excluded": struck_total,
        "image_refs": image_count,
        "table_count": table_count,
        "media_count": len(media),
        "media_bytes": sum(item["bytes"] for item in media),
    }
    return visible_blocks, meta


def sectionize(blocks: list[str], fallback_title: str) -> list[dict]:
    sections = []
    current = {
        "title": "文档说明",
        "heading": "",
        "path": [fallback_title, "文档说明"],
        "lines": [],
        "media_gaps": 0,
    }
    top_heading = ""

    def flush():
        text = "\n".join(line for line in current["lines"] if line.strip()).strip()
        if text or current["media_gaps"]:
            sections.append(
                {
                    "title": current["title"],
                    "path": list(current["path"]),
                    "text": text or "[原始内容仅为图片或嵌入表格，尚未提取]",
                    "media_gaps": current["media_gaps"],
                }
            )

    for line in blocks:
        stripped = line.strip()
        if not stripped:
            continue
        is_heading = len(stripped) <= 100 and bool(HEADING_RE.match(stripped))
        if is_heading:
            flush()
            if re.match(r"^[一二三四五六七八九十]+、", stripped):
                top_heading = stripped
                path = [fallback_title, stripped]
            else:
                path = [fallback_title]
                if top_heading:
                    path.append(top_heading)
                path.append(stripped)
            current = {
                "title": stripped,
                "heading": stripped,
                "path": path,
                "lines": [],
                "media_gaps": 1 if PLACEHOLDER_RE.search(stripped) else 0,
            }
            continue
        if PLACEHOLDER_RE.search(stripped):
            current["media_gaps"] += 1
            continue
        current["lines"].append(stripped)
    flush()
    return sections


def import_docx(project_id: str, path: Path) -> dict:
    cfg = config.load_project(project_id)
    blocks, meta = doc_blocks(path)
    fallback = path.stem
    sections = sectionize(blocks, fallback)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    document_id = f"doc-{digest[:12]}"
    target = os.path.join(config.KB_SOURCE_DIR, f"{project_id}.jsonl")
    existing = [
        row for row in config.read_jsonl(target)
        if row.get("source", {}).get("document_id") != document_id
    ]
    rows = []
    for index, section in enumerate(sections, 1):
        text_hash = hashlib.sha1(section["text"].encode("utf-8")).hexdigest()[:10]
        rows.append(
            {
                "id": f"src-{project_id}-{digest[:8]}-{index:03d}-{text_hash}",
                "project": project_id,
                "kind": "document_section",
                "title": section["title"],
                "path": section["path"],
                "text": section["text"],
                "status": "draft",
                "visibility": "internal",
                "source": {
                    "type": "docx",
                    "name": path.name,
                    "locator": f"section {index}",
                    "document_id": document_id,
                    "sha256": digest,
                },
                "fields": {
                    "media_gaps": section["media_gaps"],
                    "struck_chars_excluded": meta["struck_chars_excluded"],
                },
            }
        )
    config.write_jsonl(target, existing + rows)
    return {
        "project": cfg["id"],
        "file": str(path),
        "document_id": document_id,
        "sections": len(rows),
        **meta,
        "target": target,
    }


def clean_value(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def import_qa_rubric(path: Path, target: Path) -> dict:
    wb = load_workbook(path, data_only=True)
    sheets = {}
    for sheet_name in ("服务能力", "红线", "业务能力"):
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        source_rows = [
            [clean_value(cell.value) for cell in row]
            for row in ws.iter_rows()
        ]
        if not source_rows:
            continue
        headers = source_rows[0]
        # Excel stores the shared level/rule/note/exemption only in the
        # top-left cell of a merged range. Expand those values before parsing
        # so every detailed rule keeps its real context and exemption.
        rows = [list(row) for row in source_rows]
        for merged in ws.merged_cells.ranges:
            anchor = rows[merged.min_row - 1][merged.min_col - 1]
            for row_index in range(merged.min_row - 1, merged.max_row):
                for column_index in range(
                    merged.min_col - 1, merged.max_col
                ):
                    rows[row_index][column_index] = anchor
        rules = []
        section = ""
        item = ""
        level = ""
        rule = ""
        detail = ""
        example = ""
        note = ""
        exemption = ""
        for row_index, row in enumerate(rows[1:], 2):
            if not any(row):
                continue
            values = row + [""] * (len(headers) - len(row))
            raw_values = source_rows[row_index - 1] + [""] * (
                len(headers) - len(source_rows[row_index - 1])
            )
            section = values[0] or section
            if sheet_name == "服务能力":
                # Scoring notes and total-grade remarks are not individual
                # rule rows. They must never become disableable QC rules.
                if not any(raw_values[1:]):
                    continue
                item = section
                level = values[1] or level
                rule = values[2] or rule
                detail, note = values[3], values[4]
                exemption = values[5]
                example = ""
            elif sheet_name == "红线":
                # The final rows are the A-grade general provisions rather
                # than additional redline categories.
                if not any(raw_values[1:]):
                    continue
                item = values[1] or item
                level = "A"
                rule, detail, example = values[1], values[2], values[3]
                note = ""
                exemption = "无豁免"
            else:
                # Rule rows always carry an item and grade. This avoids an
                # isolated example cell below the table becoming a fake rule.
                if not raw_values[1] or not raw_values[2]:
                    continue
                item = values[1] or item
                level = values[2] or level
                rule, detail, example = values[3], values[4], values[5]
                note = ""
                exemption = values[6]
            if not any((rule, detail, example, note, exemption)):
                continue
            rules.append(
                {
                    "id": f"{sheet_name}-{row_index}",
                    "section": section,
                    "item": item,
                    "level": level,
                    "rule": rule,
                    "details": detail,
                    "example": example,
                    "notes": note,
                    "exemption": exemption,
                    "source_row": row_index,
                }
            )
        sheets[sheet_name] = {
            "headers": headers,
            "rows": len(rows),
            "rules": rules,
        }

    payload = {
        "id": "boke-qa",
        "name": "波克客服质检标准",
        "version": datetime.fromtimestamp(path.stat().st_mtime).strftime(
            "%Y-%m-%d"
        ),
        "source": {
            "type": "xlsx",
            "name": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        },
        "deductions": {"C": 20, "B": 40, "A": 100},
        "pass_threshold": 80,
        "sheets": sheets,
    }
    config.write_json(str(target), payload)
    return {
        "file": str(path),
        "target": str(target),
        "sheets": {name: len(data["rules"]) for name, data in sheets.items()},
        "total_rules": sum(len(data["rules"]) for data in sheets.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", help="项目 ID")
    parser.add_argument("--docx", action="append", default=[], help="产品知识 Word 文件")
    parser.add_argument("--xlsx", help="质检标准 Excel 文件")
    parser.add_argument(
        "--qa-out",
        default=os.path.join(config.QA_RUBRIC_DIR, "boke.json"),
        help="质检标准输出 JSON",
    )
    args = parser.parse_args()

    if args.docx and not args.project:
        parser.error("导入 Word 时必须提供 --project")
    config.ensure_dirs()
    for value in args.docx:
        result = import_docx(args.project, Path(value))
        print(json.dumps({"type": "docx", **result}, ensure_ascii=False))
    if args.xlsx:
        result = import_qa_rubric(Path(args.xlsx), Path(args.qa_out))
        print(json.dumps({"type": "xlsx", **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
