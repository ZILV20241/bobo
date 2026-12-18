"""Aggregate and de-identify Boke feedback spreadsheets."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

from openpyxl import load_workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402

CATEGORIES = {
    "登录与账号": ["登录", "账号", "授权", "微信", "换绑", "找回", "手机号", "验证码", "注销"],
    "充值支付": ["充值", "支付", "扣款", "订单", "未到账", "退款", "累充", "礼包", "钻石"],
    "奖励与邮件": ["奖励", "邮件", "领取", "兑换码", "兑换", "补偿", "发放", "活动奖励"],
    "道具与背包": ["道具", "背包", "碎片", "消失", "丢失", "补回", "补发", "物品"],
    "抽卡与概率": ["抽奖", "抽卡", "机台", "扭蛋", "保底", "概率", "召唤", "开蛋"],
    "闪退与卡顿": ["闪退", "卡顿", "黑屏", "掉线", "卡死", "闪屏", "无法进入", "未知异常"],
    "活动与赛季": ["活动", "赛季", "排行", "排名", "结算", "争霸", "深渊", "星际远征"],
    "封禁与举报": ["封禁", "封号", "申诉", "解封", "举报", "外挂", "禁言"],
    "商店与购买": ["商店", "购买", "礼包", "价格", "限购", "兑换"],
    "玩法规则": ["关卡", "玩法", "技能", "角色", "战车", "机兵", "伙伴", "芯片", "基地", "军团"],
}
RESULT_STATES = {
    "已补偿": ["已补偿", "补发", "已补"],
    "已修复": ["已修复", "修复完成"],
    "已到账": ["已到账", "正常到账", "已经到账"],
    "正常/规则": ["正常", "以游戏内为准", "随机", "概率"],
    "待核实": ["核实", "查询", "稍等", "反馈"],
    "拒绝/不发": ["无法补", "不补", "不符合", "无法退", "不支持"],
}


def scrub(text: str) -> str:
    text = text or ""
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL]", text)
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[PHONE]", text)
    text = re.sub(r"(?<!\d)\d{12,}(?!\d)", "[ID]", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def classify(text: str) -> list[str]:
    labels = []
    for label, keywords in CATEGORIES.items():
        if any(keyword in text for keyword in keywords):
            labels.append(label)
    return labels or ["其他"]


def result_state(text: str) -> str:
    for label, keywords in RESULT_STATES.items():
        if any(keyword in text for keyword in keywords):
            return label
    return "其他"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--xlsx", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    wb = load_workbook(args.xlsx, read_only=True, data_only=True)
    summary = {"source": os.path.basename(args.xlsx), "sheets": {}}
    for sheet_name in ("超能下蛋鸭问题反馈", "一路狂飙问题反馈"):
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        rows = ws.iter_rows(values_only=True)
        headers = next(rows, None)
        if not headers:
            continue
        question_idx = 1
        result_idx = 2
        category_counts = Counter()
        state_counts = Counter()
        samples = defaultdict(list)
        total = 0
        for row in rows:
            if not row or len(row) < 3:
                continue
            question = scrub(str(row[question_idx] or ""))
            result = scrub(str(row[result_idx] or ""))
            if not question:
                continue
            total += 1
            labels = classify(question + " " + result)
            state = result_state(result)
            state_counts[state] += 1
            for label in labels:
                category_counts[label] += 1
                if len(samples[label]) < 4 and result:
                    samples[label].append(
                        {"issue": question[:260], "result": result[:220]}
                    )
        summary["sheets"][sheet_name] = {
            "total": total,
            "categories": dict(category_counts.most_common()),
            "result_states": dict(state_counts.most_common()),
            "samples": dict(samples),
        }
    config.write_json(args.output, summary)
    print(json.dumps(
        {
            "output": args.output,
            "sheets": {
                name: {
                    "total": data["total"],
                    "top_categories": list(data["categories"].items())[:8],
                }
                for name, data in summary["sheets"].items()
            },
        },
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
