"""Extract every populated worksheet from a Feishu-exported XLSX as internal sources."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_id(*parts: object) -> str:
    payload = "\0".join(str(part) for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def display_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def used_bounds(worksheet) -> tuple[int, int, int, int, int]:
    min_row = None
    min_col = None
    max_row = 0
    max_col = 0
    nonempty = 0
    for row in worksheet.iter_rows():
        for cell in row:
            if cell.value is None or display_value(cell.value) == "":
                continue
            nonempty += 1
            min_row = cell.row if min_row is None else min(min_row, cell.row)
            min_col = cell.column if min_col is None else min(min_col, cell.column)
            max_row = max(max_row, cell.row)
            max_col = max(max_col, cell.column)
    if min_row is None or min_col is None:
        return 0, 0, 0, 0, 0
    return min_row, min_col, max_row, max_col, nonempty


def cell_text(formula_cell, value_cell) -> str:
    formula = formula_cell.value
    value = value_cell.value
    if isinstance(formula, str) and formula.startswith("="):
        cached = display_value(value)
        if cached:
            return f"{formula} [缓存值: {cached}]"
        return f"{formula} [缓存值未保存]"
    return display_value(value if value is not None else formula)


def table_text(formula_sheet, value_sheet, name: str, bounds: tuple[int, int, int, int, int]) -> str:
    min_row, min_col, max_row, max_col, _ = bounds
    if not min_row:
        return ""
    first_col = get_column_letter(min_col)
    last_col = get_column_letter(max_col)
    lines = [
        f"飞书表格导出：{name}",
        f"非空范围：{first_col}{min_row}:{last_col}{max_row}",
        "格式：Excel 行号",
        "公式说明：以“=”开头的单元格是原始 Excel 公式；“缓存值未保存”表示导出文件没有计算缓存，不能据此推断单元格为空或为零。",
        "\t".join(["Excel行"] + [
            get_column_letter(col) for col in range(min_col, max_col + 1)
        ]),
    ]
    for row_index in range(min_row, max_row + 1):
        values = [
            cell_text(
                formula_sheet.cell(row_index, col_index),
                value_sheet.cell(row_index, col_index),
            )
            for col_index in range(min_col, max_col + 1)
        ]
        if not any(values):
            continue
        lines.append("\t".join([str(row_index), *values]))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--index-output")
    parser.add_argument("--url", default="")
    args = parser.parse_args()

    path = Path(args.input)
    formula_workbook = load_workbook(path, read_only=False, data_only=False)
    value_workbook = load_workbook(path, read_only=False, data_only=True)
    workbook_digest = sha256_file(path)
    sources: list[dict] = []
    index: list[dict] = []

    for sheet_index, sheet_name in enumerate(formula_workbook.sheetnames, start=1):
        formula_sheet = formula_workbook[sheet_name]
        value_sheet = value_workbook[sheet_name]
        bounds = used_bounds(formula_sheet)
        if not bounds[4]:
            continue
        min_row, min_col, max_row, max_col, nonempty = bounds
        formula_count = 0
        formulas_without_cached_value = 0
        for row in formula_sheet.iter_rows(
            min_row=min_row,
            max_row=max_row,
            min_col=min_col,
            max_col=max_col,
        ):
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    formula_count += 1
                    if value_sheet[cell.coordinate].value is None:
                        formulas_without_cached_value += 1
        text = table_text(formula_sheet, value_sheet, sheet_name, bounds)
        source_id = (
            f"src-{args.project}-xlsx-{workbook_digest[:12]}-"
            f"{sheet_index:03d}-{stable_id(sheet_name)}"
        )
        source = {
            "id": source_id,
            "project": args.project,
            "kind": "spreadsheet_sheet",
            "title": f"{args.source_name} / {sheet_name}",
            "path": [args.source_name, sheet_name],
            "text": text,
            "status": "draft",
            "visibility": "internal",
            "source": {
                "type": "feishu_xlsx",
                "name": args.source_name,
                "locator": (
                    f"工作表 {sheet_name}，"
                    f"{get_column_letter(min_col)}{min_row}:"
                    f"{get_column_letter(max_col)}{max_row}"
                ),
                "document_id": f"doc-{workbook_digest[:12]}",
                "sha256": workbook_digest,
                "url": args.url,
                "export_file": path.name,
            },
            "fields": {
                "sheet_index": sheet_index,
                "row_count": max_row - min_row + 1,
                "column_count": max_col - min_col + 1,
                "nonempty_cells": nonempty,
                "formula_cells": formula_count,
                "formulas_without_cached_value": formulas_without_cached_value,
            },
        }
        sources.append(source)
        index.append({
            "id": source_id,
            "sheet_index": sheet_index,
            "sheet_name": sheet_name,
            "range": source["source"]["locator"],
            "row_count": source["fields"]["row_count"],
            "column_count": source["fields"]["column_count"],
            "nonempty_cells": nonempty,
            "formula_cells": formula_count,
            "formulas_without_cached_value": formulas_without_cached_value,
            "text_chars": len(text),
        })

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(sources, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    summary = {
        "input": str(path),
        "sha256": workbook_digest,
        "project": args.project,
        "source_name": args.source_name,
        "sheet_total": len(formula_workbook.sheetnames),
        "populated_sheets": len(sources),
        "nonempty_cells": sum(item["nonempty_cells"] for item in index),
        "formula_cells": sum(item["formula_cells"] for item in index),
        "formulas_without_cached_value": sum(
            item["formulas_without_cached_value"] for item in index
        ),
        "text_chars": sum(item["text_chars"] for item in index),
        "sheets": index,
    }
    index_path = Path(args.index_output) if args.index_output else output.with_suffix(".index.json")
    index_path.parent.mkdir(parents=True, exist_ok=True)
    with index_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print(json.dumps(summary | {"output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
