import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from src.bpo.agent_metrics import (
    AgentMetricsMonitor,
    AgentMetricsReportScheduler,
    build_agent_hourly_card,
    satisfaction_for_agents,
)


class FakeNotifier:
    enabled = True

    def __init__(self):
        self.cards = []

    def send_card_now(self, card, retries=3):
        self.cards.append(card)
        return True


class AgentMetricsTests(unittest.TestCase):
    def test_usefulness_feedback_is_recorded_for_product_evaluation(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = AgentMetricsMonitor(os.path.join(tmp, "metrics.jsonl"))
            result = monitor.record(
                {
                    "type": "feedback",
                    "platform": "udesk",
                    "agent": "客服甲",
                    "conversation_key": "hist-conv-1",
                    "rating": "useful",
                    "intent": "核实充值未到账",
                    "suggestion": "麻烦提供游戏UID和订单号",
                    "observed_at": datetime.now().astimezone().isoformat(),
                }
            )
            self.assertTrue(result["recorded"])
            row = monitor._rows[0]
            self.assertEqual(row["rating"], "useful")
            self.assertEqual(row["intent"], "核实充值未到账")

            adopted = monitor.record(
                {
                    "type": "adoption",
                    "platform": "udesk",
                    "agent": "客服甲",
                    "conversation_key": "hist-conv-1",
                    "similarity": 1.0,
                    "edit_distance": 0,
                    "accepted_without_edit": True,
                    "suggestion_excerpt": "请提供游戏UID",
                    "sent_excerpt": "请提供游戏UID",
                    "observed_at": datetime.now().astimezone().isoformat(),
                }
            )
            self.assertTrue(adopted["recorded"])
            now = datetime.now().astimezone()
            summary = monitor.summary(now.replace(minute=0, second=0, microsecond=0), now + timedelta(hours=1))
            self.assertEqual(summary["totals"]["feedback_total"], 1)
            self.assertEqual(summary["totals"]["feedback_useful_rate"], 100.0)
            self.assertEqual(summary["totals"]["suggestions_adopted"], 1)
            self.assertEqual(summary["totals"]["direct_use_rate"], 100.0)

    def test_hourly_reception_first_average_and_satisfaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "agent_metrics.jsonl")
            monitor = AgentMetricsMonitor(path)
            tz = datetime.now().astimezone().tzinfo
            start = datetime(2026, 12, 14, 16, 0, tzinfo=tz)
            end = datetime(2026, 12, 14, 17, 0, tzinfo=tz)
            for minute in (5, 30):
                monitor.record(
                    {
                        "type": "heartbeat",
                        "platform": "udesk",
                        "agent": "客服甲",
                        "observed_at": datetime(2026, 12, 14, 16, minute, tzinfo=tz).isoformat(),
                    }
                )
            for index, stamp in enumerate(("16:01:00", "16:20:00")):
                monitor.record(
                    {
                        "type": "reception",
                        "platform": "udesk",
                        "agent": "客服甲",
                        "conversation_key": f"conv-{index}",
                        "observed_at": datetime.fromisoformat(f"2026-12-14T{stamp}").replace(tzinfo=tz).isoformat(),
                    }
                )
            for duration, first, stamp in ((8, True, "16:01:08"), (12, False, "16:02:00"), (10, False, "16:04:00")):
                monitor.record(
                    {
                        "type": "response",
                        "platform": "udesk",
                        "agent": "客服甲",
                        "conversation_key": "conv-0",
                        "duration_sec": duration,
                        "is_first": first,
                        "observed_at": datetime.fromisoformat(f"2026-12-14T{stamp}").replace(tzinfo=tz).isoformat(),
                    }
                )
            # Another agent from a different day must not appear in this hour.
            monitor.record(
                {
                    "type": "heartbeat",
                    "platform": "qiyu",
                    "agent": "另一位",
                    "observed_at": datetime(2026, 12, 14, 18, 0, tzinfo=tz).isoformat(),
                }
            )
            voc = os.path.join(tmp, "voc")
            os.makedirs(voc)
            qiyu_path = os.path.join(voc, "qiyu_20261214_all.json")
            rows = [
                {"sid": "1", "agent": "客服甲", "start": "12-14 16:05", "satisfaction": "满意"},
                {"sid": "2", "agent": "客服甲", "start": "12-14 16:30", "satisfaction": "不满意"},
                {"sid": "3", "agent": "客服甲", "start": "12-14 16:40", "satisfaction": "一般"},
            ]
            with open(qiyu_path, "w", encoding="utf-8") as handle:
                json.dump(rows, handle, ensure_ascii=False)
            fresh_timestamp = end.timestamp() + 60
            os.utime(qiyu_path, (fresh_timestamp, fresh_timestamp))

            summary = monitor.summary(start, end, voc)
            agent = summary["agents"][0]
            self.assertEqual(agent["agent"], "客服甲")
            self.assertEqual(agent["receptions"], 2)
            self.assertEqual(agent["first_response_avg_sec"], 8)
            self.assertEqual(agent["avg_response_sec"], 10)
            self.assertEqual(agent["satisfaction"]["scope"], "hour")
            self.assertEqual(agent["satisfaction"]["rated"], 3)
            self.assertEqual(agent["satisfaction"]["rate"], 33.3)
            self.assertNotIn("另一位", [item["agent"] for item in summary["agents"]])
            card = build_agent_hourly_card(summary, start, end)
            text = str(card)
            self.assertIn("装插件客服小时通晒", text)
            self.assertIn("接待量 2", text)
            self.assertIn("首响 8秒", text)
            self.assertIn("均响 10秒", text)
            self.assertIn("本小时满意率 33.3%", text)

    def test_stale_export_is_labeled_as_day_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            voc = os.path.join(tmp, "voc")
            os.makedirs(voc)
            qiyu_path = os.path.join(voc, "qiyu_20261214_all.json")
            with open(qiyu_path, "w", encoding="utf-8") as handle:
                json.dump(
                    [{"sid": "1", "agent": "客服甲", "start": "12-14 10:05", "satisfaction": "满意"}],
                    handle,
                    ensure_ascii=False,
                )
            tz = datetime.now().astimezone().tzinfo
            start = datetime(2026, 12, 14, 23, 0, tzinfo=tz)
            end = datetime(2026, 12, 15, 0, 0, tzinfo=tz)
            os.utime(qiyu_path, (start.timestamp() - 3600, start.timestamp() - 3600))
            result = satisfaction_for_agents(["客服甲"], start, end, voc)["客服甲"]
            self.assertEqual(result["scope"], "day")
            self.assertEqual(result["rated"], 1)
            self.assertTrue(result["as_of"])

    def test_scheduler_sends_once_per_completed_hour(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = AgentMetricsMonitor(os.path.join(tmp, "metrics.jsonl"))
            notifier = FakeNotifier()
            state_path = os.path.join(tmp, "report_state.json")
            scheduler = AgentMetricsReportScheduler(
                monitor,
                notifier,
                state_path=state_path,
                start_worker=False,
                voc_dir=os.path.join(tmp, "voc"),
            )
            tz = datetime.now().astimezone().tzinfo
            now = datetime(2026, 12, 14, 17, 0, 5, tzinfo=tz)
            scheduler.initialize_schedule(now)
            # Startup at 17:00 baselines the 16:00 hour; the next completed
            # hour is 17:00-18:00.
            self.assertFalse(scheduler.run_due(now))
            self.assertTrue(scheduler.run_due(now.replace(hour=18, minute=1)))
            self.assertFalse(scheduler.run_due(now.replace(hour=18, minute=2)))
            self.assertEqual(len(notifier.cards), 1)
            self.assertIn("17:00-18:00", str(notifier.cards[0]))


if __name__ == "__main__":
    unittest.main()
