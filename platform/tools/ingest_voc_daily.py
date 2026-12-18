"""Convert read-only Qiyu/UDesk table extracts into daily VOC source files."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402


QIYU_FIELDS = [
    "sid", "entry_time", "agent", "username", "start", "queue_time",
    "response_time", "valid", "category", "initiator", "source",
    "end_reason", "transfer_from", "terminator", "terminal", "ip",
    "source_page", "agent_resolve", "eval_resolve", "first_resolve",
    "satisfaction", "review_source", "turns", "invite_source",
    "agent_invited", "invite_time", "review_time", "sent_form",
    "has_ticket", "agent_msgs", "withdrawn", "visitor_msgs",
]

UDESK_HEADERS = [
    "客户", "客服", "渠道", "对话ID", "报警项", "对话客户消息数",
    "客服消息数", "客户情绪", "客服情绪", "最后消息发送方",
    "对话开始时间", "排队队列", "排队时长(时分秒)",
    "首次响应时间(时分秒)", "持续时间(时分秒)", "主题", "客服邀请评价次数",
    "工单数量", "工单编号", "满意度-服务评价", "满意度评价标签",
    "满意度备注", "排队开始时间", "来源", "来源URL", "来源插件",
    "搜索关键词", "自定义渠道信息", "访问着陆页", "对话发起页",
    "IP地址", "IP所在地", "当日对话次数", "对话发起方", "访客邀请",
    "导航菜单", "对话结束方式",
]


def normalize_time(value: str, day: str) -> str:
    text = str(value or "").strip()
    match = re.match(r"今天\s+(\d{2}:\d{2})", text)
    if match:
        return f"{day[5:7]}-{day[8:10]} {match.group(1)}"
    match = re.match(r"(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})", text)
    if match:
        return f"{match.group(1)[5:7]}-{match.group(1)[8:10]} {match.group(2)}"
    return text


def convert_qiyu(raw_rows: list[list[str]], day: str) -> list[dict]:
    output = []
    seen = set()
    for row in raw_rows:
        if len(row) < 36:
            continue
        sid = str(row[2] or "").strip()
        category = str(row[10] or "").strip()
        if not sid or sid in seen:
            continue
        if not category.startswith(("超能下蛋鸭/", "一路狂飙/")):
            continue
        seen.add(sid)
        values = [
            sid, normalize_time(row[3], day), row[4], row[5],
            normalize_time(row[6], day), row[7], row[8], row[9],
            category, row[11], row[12], row[13], row[14], row[15],
            row[16], row[17], row[18], row[19], row[20], row[21],
            row[22], row[23], row[24], row[25], row[26],
            normalize_time(row[27], day), normalize_time(row[28], day), row[29],
            row[30], row[31], row[32], row[33],
        ]
        item = dict(zip(QIYU_FIELDS, values))
        item["alarm"] = ""
        output.append(item)
    return output


def convert_udesk(raw_rows: list[list[str]], day: str) -> list[list[str]]:
    output = []
    seen = set()
    for row in raw_rows:
        if len(row) != len(UDESK_HEADERS):
            continue
        if not str(row[10] or "").startswith(day):
            continue
        sid = str(row[3] or "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        output.append([str(value or "").strip() for value in row])
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qiyu-raw", required=True)
    parser.add_argument("--udesk-raw", required=True)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    with open(args.qiyu_raw, "r", encoding="utf-8") as handle:
        qiyu_raw = json.load(handle)
    with open(args.udesk_raw, "r", encoding="utf-8") as handle:
        udesk_raw = json.load(handle)

    qiyu = convert_qiyu(qiyu_raw, args.date)
    udesk = convert_udesk(udesk_raw, args.date)
    compact = args.date.replace("-", "")
    qiyu_path = os.path.join(config.VOC_DIR, f"qiyu_{compact}_all.json")
    udesk_path = os.path.join(config.VOC_DIR, f"udesk_{compact}_all.csv")
    config.write_json(qiyu_path, qiyu)
    os.makedirs(os.path.dirname(udesk_path), exist_ok=True)
    with open(udesk_path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(UDESK_HEADERS)
        writer.writerows(udesk)
    print(json.dumps({
        "date": args.date,
        "qiyu_target": len(qiyu),
        "udesk_all": len(udesk),
        "qiyu_file": qiyu_path,
        "udesk_file": udesk_path,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
