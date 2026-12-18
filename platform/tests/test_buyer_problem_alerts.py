import os
import tempfile
import unittest

from src.bpo.buyer_problem_alerts import (
    BuyerProblemAlerts,
    classify_buyer_problem,
    threshold_for_day,
)


class BuyerProblemAlertsTest(unittest.TestCase):
    def test_classifies_high_frequency_buyer_topics(self):
        self.assertEqual(
            classify_buyer_problem("egg_duck", "半月礼包已经买了，奖励一直没到账")["id"],
            "egg-benefits",
        )
        self.assertEqual(
            classify_buyer_problem("speed_rush", "今天更新完卡顿，闪退好几次")["id"],
            "speed-anomaly",
        )
        self.assertEqual(
            classify_buyer_problem("speed_rush", "空投2.0的奖励怎么领取")["id"],
            "speed-airdrop",
        )

    def test_three_distinct_buyer_conversations_trigger_one_alert(self):
        with tempfile.TemporaryDirectory() as tmp:
            alerts = BuyerProblemAlerts(os.path.join(tmp, "buyers.jsonl"))
            payload = {
                "customer_text": "我今天更新完卡的动不了，一直闪退",
                "project": "speed_rush",
            }
            results = []
            for index in range(4):
                results.append(
                    alerts.record(
                        {
                            **payload,
                            "conversation_key": f"conv-{index}",
                        },
                        {"project": "speed_rush", "analysis": {"intent": "反馈游戏卡顿"}},
                    )
                )
            self.assertTrue(all(item["recorded"] for item in results))
            self.assertIsNone(results[0]["alert"])
            self.assertIsNone(results[1]["alert"])
            self.assertIsNotNone(results[2]["alert"])
            self.assertIsNone(results[3]["alert"])
            alert = results[2]["alert"]
            self.assertEqual(alert["alert_type"], "buyer_problem")
            self.assertEqual(alert["issue_name"], "游戏异常与性能问题")
            self.assertEqual(alert["count"], 3)
            self.assertEqual(len(alert["samples"]), 3)

    def test_duplicate_analysis_in_same_conversation_counts_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            alerts = BuyerProblemAlerts(os.path.join(tmp, "buyers.jsonl"))
            for _ in range(5):
                result = alerts.record(
                    {
                        "project": "speed_rush",
                        "customer_text": "空投2.0领取失败",
                        "conversation_key": "same-conv",
                    },
                    {"project": "speed_rush", "analysis": {"intent": "空投领取"}},
                )
            rows = alerts.rows_for_day()
            self.assertEqual(len(rows), 1)
            self.assertEqual(threshold_for_day(rows, threshold=3), [])
            self.assertFalse(result["recorded"])
            self.assertEqual(result["reason"], "duplicate_conversation_topic")

    def test_sensitive_buyer_text_is_redacted_in_alert_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            alerts = BuyerProblemAlerts(os.path.join(tmp, "buyers.jsonl"))
            result = alerts.record(
                {
                    "project": "egg_duck",
                    "customer_text": "礼包不到账，手机号 13800138000 邮箱 test@example.com",
                    "conversation_key": "conv-redact",
                },
                {"project": "egg_duck", "analysis": {}},
            )
            sample = result["event"]["sample"]
            self.assertNotIn("13800138000", sample)
            self.assertNotIn("test@example.com", sample)
            self.assertIn("<手机号>", sample)

    def test_old_plugin_without_stable_conversation_key_is_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            alerts = BuyerProblemAlerts(os.path.join(tmp, "buyers.jsonl"))
            result = alerts.record(
                {"project": "speed_rush", "customer_text": "空投2.0领不了"},
                {"project": "speed_rush", "analysis": {}},
            )
            self.assertFalse(result["recorded"])
            self.assertEqual(result["reason"], "missing_conversation_key")


if __name__ == "__main__":
    unittest.main()
