"""Cluster raw Feishu feedback rows for knowledge-gap review."""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402

TOPICS = [
    ("未成年与退款", ["未成年", "小孩", "孩子", "误充", "退款", "退钱"]),
    ("封禁与举报", ["封禁", "解封", "申诉", "举报", "开挂", "外挂", "作弊", "禁言"]),
    ("充值到账", ["充值", "未到账", "到账", "订单", "扣款", "支付"]),
    ("活动与礼包", ["活动", "礼包", "兑换码", "签到", "基金", "通行证", "战令"]),
    ("奖励与邮件", ["奖励", "邮件", "领取", "发放", "补发", "补偿"]),
    ("道具与背包", ["道具", "背包", "碎片", "物品", "丢失", "消失", "少了", "扣除"]),
    ("抽卡与概率", ["抽奖", "抽卡", "扭蛋", "召唤", "概率", "保底", "机台"]),
    ("登录与账号", ["登录", "账号", "换绑", "密码", "手机号", "找回", "注销", "区服"]),
    ("闪退与卡顿", ["闪退", "卡顿", "黑屏", "掉线", "卡住", "加载", "网络"]),
    ("玩法与结算", ["结算", "战斗", "关卡", "挑战", "联合作战", "求生之路", "世界争霸", "深渊"]),
    ("芯片与装备", ["芯片", "装备", "合成", "锻造", "洗练", "词条", "共鸣"]),
    ("其他", []),
]


def fields(row: dict) -> tuple[str, str]:
    data = row.get("fields", {})
    issue = next((str(value) for key, value in data.items() if "问题" in key or "反馈" == key), "")
    result = next((str(value) for key, value in data.items() if "结果" in key or "处理" in key), "")
    return issue.strip(), result.strip()


def topic_for(text: str) -> str:
    for name, keywords in TOPICS:
        if any(keyword in text for keyword in keywords):
            return name
    return "其他"


def compact_result(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:160]


def compact_issue(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:220]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--output")
    parser.add_argument("--sources-output")
    args = parser.parse_args()
    rows = config.read_jsonl(
        os.path.join(config.DATA_DIR, "feedback", f"{args.project}.jsonl")
    )
    grouped = collections.defaultdict(list)
    for row in rows:
        issue, result = fields(row)
        grouped[topic_for(issue)].append({
            "id": row.get("id"),
            "issue": issue,
            "result": result,
            "source_row": row.get("source_row"),
        })
    output = []
    for topic, items in sorted(grouped.items(), key=lambda pair: -len(pair[1])):
        exact_results = collections.Counter(
            compact_result(item["result"]) for item in items if item["result"]
        )
        output.append({
            "topic": topic,
            "count": len(items),
            "top_results": [
                {"result": text, "count": count}
                for text, count in exact_results.most_common(12)
            ],
            "samples": items[:12],
        })
    payload = {
        "project": args.project,
        "rows": len(rows),
        "topics": output,
    }
    if args.output:
        config.write_json(args.output, payload)
    if args.sources_output:
        source_rows = []
        for topic in output:
            result_lines = [
                f"{item['count']} 次：{item['result']}"
                for item in topic["top_results"][:8]
            ]
            sample_lines = [
                f"[{item.get('id')}] 问题：{compact_issue(item['issue'])}；结果：{compact_result(item['result'])}"
                for item in topic["samples"][:6]
            ]
            source_rows.append({
                "title": f"历史反馈聚类：{topic['topic']}",
                "path": ["飞书历史问题反馈", topic["topic"]],
                "text": (
                    f"共 {topic['count']} 条。\n"
                    "常见处理结果：\n" + "\n".join(result_lines) +
                    "\n代表样本：\n" + "\n".join(sample_lines)
                ),
                "source_type": "feedback_cluster",
                "locator": f"{topic['topic']} / {topic['count']} rows",
                "fields": {"count": topic["count"]},
            })
        config.write_json(args.sources_output, source_rows)
    print(json.dumps({
        "project": args.project,
        "rows": len(rows),
        "topics": [
            {
                "topic": topic["topic"],
                "count": topic["count"],
                "top_results": topic["top_results"][:5],
            }
            for topic in output
        ],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
