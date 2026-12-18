"""Import original Boke feedback rows without redaction."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from openpyxl import load_workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402

SHEETS = {
    "超能下蛋鸭问题反馈": "egg_duck",
    "一路狂飙问题反馈": "speed_rush",
}


def json_value(value):
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--xlsx", required=True)
    args = parser.parse_args()
    wb = load_workbook(args.xlsx, read_only=True, data_only=True)
    counts = {}
    for sheet_name, project in SHEETS.items():
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        rows = ws.iter_rows(values_only=True)
        headers = [str(value or "").strip() for value in next(rows, [])]
        records = []
        for row_number, values in enumerate(rows, 2):
            if not values or not any(value not in (None, "") for value in values):
                continue
            fields = {
                headers[index] if index < len(headers) and headers[index] else f"column_{index + 1}":
                json_value(value)
                for index, value in enumerate(values)
            }
            records.append(
                {
                    "id": f"{project}-feedback-{row_number:05d}",
                    "project": project,
                    "source_row": row_number,
                    "fields": fields,
                    "source": {
                        "type": "xlsx",
                        "name": os.path.basename(args.xlsx),
                        "sheet": sheet_name,
                    },
                    "status": "raw_internal",
                }
            )
        target = os.path.join(config.DATA_DIR, "feedback", f"{project}.jsonl")
        config.write_jsonl(target, records)
        counts[project] = {"rows": len(records), "file": target}
    print(json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
