import unittest

from src.bpo.feishu_notify import (
    FeishuNotifier,
    build_cluster_card,
    build_event_card,
    build_event_message,
    build_summary_card,
)


EVENT = {
    "received_at": "2026-12-11T14:00:00+08:00",
    "agent": "张三",
    "platform": "udesk",
    "project": "超能下蛋鸭",
    "draft_excerpt": "您从试练之塔进入。",
    "counts": {"A": 0, "B": 1, "C": 1},
    "issues": [
        {
            "level": "B",
            "name": "未正确定位问题",
            "category": "语义分析",
            "message": "请先询问玩家具体问题。",
            "evidence": "你好",
        },
        {
            "level": "C",
            "name": "产品术语错写",
            "category": "错别字",
            "message": "请修正文案。",
            "evidence": "试练之塔",
            "replacement": "试炼之塔",
        },
    ],
}


class FeishuNotifierTest(unittest.TestCase):
    def test_message_contains_alert_details(self):
        text = build_event_message(EVENT)
        self.assertIn("B级需关注", text)
        self.assertIn("张三", text)
        self.assertIn("UD", text)
        self.assertIn("未正确定位问题", text)
        self.assertIn("试练之塔 → 试炼之塔", text)
        self.assertNotIn("https://open.feishu.cn", text)

    def test_event_card_is_structured(self):
        card = build_event_card(EVENT)
        self.assertEqual(card["header"]["template"], "orange")
        self.assertIn("实时质检提醒", card["header"]["title"]["content"])
        fields = card["elements"][0]["fields"]
        self.assertEqual(len(fields), 4)
        self.assertTrue(any("未正确定位问题" in item.get("text", {}).get("content", "") for item in card["elements"]))

    def test_sent_event_is_labeled_as_sent_content_not_draft(self):
        sent_event = {
            **EVENT,
            "message_state": "sent",
            "sent_occurrence": 2,
        }
        message = build_event_message(sent_event)
        card = build_event_card(sent_event)
        card_text = str(card)
        self.assertIn("已发送内容", message)
        self.assertIn("复核已发送内容", message)
        self.assertNotIn("草稿：", message)
        self.assertIn("已发送内容", card_text)
        self.assertIn("复核已发送内容", card_text)
        self.assertNotIn("修正草稿", card_text)


    def test_cluster_card_contains_threshold_and_samples(self):
        card = build_cluster_card({
            "alert_type": "buyer_problem",
            "project": "超能下蛋鸭",
            "issue_name": "礼包与累计充值权益",
            "count": 3,
            "threshold": 3,
            "first_seen": "10:01:00",
            "latest_seen": "10:26:00",
            "samples": [
                {"time": "10:01", "text": "半月礼包领不了"},
                {"time": "10:12", "text": "累充奖励什么时候到"},
                {"time": "10:26", "text": "礼包到账了吗"},
            ],
        })
        text = str(card)
        self.assertIn("买家高频问题预警", text)
        self.assertIn("礼包与累计充值权益", text)
        self.assertIn("当日第 3 个会话", text)
        self.assertIn("不是客服质检扣分", text)
        self.assertIn("半月礼包领不了", text)

    def test_sends_through_injected_sender(self):
        calls = []

        def sender(webhook, payload, timeout):
            calls.append((webhook, payload, timeout))
            return {"code": 0}

        notifier = FeishuNotifier(
            webhook="https://example.invalid/hook",
            sender=sender,
            enable_worker=False,
        )
        self.assertTrue(notifier.send_event_now(EVENT))
        self.assertEqual(calls[0][1]["msg_type"], "interactive")
        self.assertEqual(calls[0][1]["card"]["header"]["template"], "orange")
        self.assertEqual(notifier.status()["sent"], 1)

    def test_disabled_notifier_is_safe(self):
        notifier = FeishuNotifier(webhook="", enable_worker=False)
        self.assertFalse(notifier.enabled)
        self.assertFalse(notifier.notify_event(EVENT))
        self.assertFalse(notifier.send_test_now())

    def test_hourly_summary_turns_frequent_error_into_short_training(self):
        from datetime import datetime

        tz = datetime.now().astimezone().tzinfo
        card = build_summary_card(
            "hourly",
            {
                "events": 2,
                "issues": 2,
                "typos": 2,
                "agents": 1,
                "levels": {"A": 0, "B": 0, "C": 2},
                "by_agent": [{"agent": "张三", "count": 2}],
                "by_issue": [{"name": "产品术语错写", "count": 2}],
                "by_category": [{"category": "错别字", "count": 2}],
                "coaching": [
                    {
                        "name": "产品术语错写",
                        "count": 2,
                        "wrong": "试练之塔",
                        "correct": "试炼之塔",
                        "rule": "产品名称必须使用标准写法。",
                    }
                ],
            },
            datetime(2026, 12, 14, 16, 0, tzinfo=tz),
            datetime(2026, 12, 14, 17, 0, tzinfo=tz),
        )
        text = str(card)
        self.assertIn("本期短培训", text)
        self.assertIn("错误/命中：试练之塔", text)
        self.assertIn("正确示例：试炼之塔", text)
        self.assertIn("判断规则：产品名称必须使用标准写法", text)


if __name__ == "__main__":
    unittest.main()
