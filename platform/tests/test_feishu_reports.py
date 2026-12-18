import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from src.bpo.feishu_reports import FeishuReportScheduler, build_report_message
from src.bpo.realtime_monitor import RealtimeMonitor


class FeishuReportTest(unittest.TestCase):
    def test_period_summary_filters_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "monitor.jsonl")
            base = {
                "agent": "张三",
                "agent_id": "agent-1",
                "platform": "udesk",
                "project": "超能下蛋鸭",
                "page_path": "/entry/im",
                "draft_excerpt": "试练之塔",
                "issues": [
                    {
                        "id": "typo",
                        "name": "产品术语错写",
                        "category": "错别字",
                        "level": "C",
                        "kind": "typo",
                    }
                ],
            }
            rows = [
                {
                    **base,
                    "id": "1",
                    "client_event_id": "event-1",
                    "received_at": "2026-12-11T13:05:00+08:00",
                },
                {
                    **base,
                    "id": "2",
                    "client_event_id": "event-2",
                    "received_at": "2026-12-11T13:45:00+08:00",
                },
                {
                    **base,
                    "id": "3",
                    "client_event_id": "event-3",
                    "received_at": "2026-12-11T14:05:00+08:00",
                },
            ]
            with open(path, "w", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            monitor = RealtimeMonitor(path)
            start = datetime.fromisoformat("2026-12-11T13:00:00+08:00")
            end = start + timedelta(hours=1)
            summary = monitor.period_summary(start, end)
            self.assertEqual(summary["events"], 1)
            self.assertEqual(summary["issues"], 1)
            self.assertEqual(summary["typos"], 1)
            self.assertEqual(summary["levels"]["C"], 1)

    def test_hourly_message_contains_totals_and_breakdown(self):
        start = datetime.fromisoformat("2026-12-11T13:00:00+08:00")
        end = start + timedelta(hours=1)
        summary = {
            "events": 3,
            "issues": 4,
            "typos": 2,
            "agents": 2,
            "levels": {"A": 1, "B": 1, "C": 2},
            "by_agent": [{"agent": "张三", "count": 2}],
            "by_issue": [{"name": "未正确定位问题", "count": 2}],
            "by_category": [{"category": "语义分析", "count": 2}],
        }
        text = build_report_message("hourly", summary, start, end)
        self.assertIn("客服质检小时报", text)
        self.assertIn("13:00-14:00", text)
        self.assertIn("A 1｜B 1｜C 2", text)
        self.assertIn("未正确定位问题 2", text)

    def test_scheduler_baselines_then_sends_once(self):
        class FakeMonitor:
            def period_summary(self, _start, _end):
                return {
                    "events": 1,
                    "issues": 1,
                    "typos": 0,
                    "agents": 1,
                    "levels": {"A": 0, "B": 1, "C": 0},
                    "by_agent": [{"agent": "张三", "count": 1}],
                    "by_issue": [{"name": "表述不清", "count": 1}],
                    "by_category": [{"category": "语义分析", "count": 1}],
                }

        class FakeNotifier:
            enabled = True

            def __init__(self):
                self.messages = []

            def send_card_now(self, card, retries=1):
                self.messages.append(card)
                return True

        with tempfile.TemporaryDirectory() as temp_dir:
            notifier = FakeNotifier()
            scheduler = FeishuReportScheduler(
                FakeMonitor(),
                notifier,
                state_path=os.path.join(temp_dir, "state.json"),
                daily_hour=9,
                start_worker=False,
            )
            scheduler.initialize_schedule(
                datetime.fromisoformat("2026-12-11T13:30:00+08:00")
            )
            self.assertEqual(notifier.messages, [])
            sent = scheduler.run_due(
                datetime.fromisoformat("2026-12-11T14:00:05+08:00")
            )
            self.assertEqual(sent, ["hourly"])
            self.assertEqual(len(notifier.messages), 1)
            self.assertIn("质检小时报", notifier.messages[0]["header"]["title"]["content"])
            self.assertEqual(
                scheduler.run_due(
                    datetime.fromisoformat("2026-12-11T14:01:00+08:00")
                ),
                [],
            )


if __name__ == "__main__":
    unittest.main()
