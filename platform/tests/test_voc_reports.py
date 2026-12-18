import os
import tempfile
import unittest
from datetime import datetime

from src.bpo import voc_reports


def sample_report():
    return {
        "summary": {
            "sessions": 12,
            "qiyu": 8,
            "udesk": 4,
            "negative_rate": 8.3,
            "alarm_rate": 16.7,
            "first_resolution_rate": 75.0,
        },
        "projects": [
            {
                "id": "egg_duck",
                "name": "超能下蛋鸭",
                "sessions": 7,
                "negative_rate": 0,
                "alarm_rate": 14.3,
            },
            {
                "id": "speed_rush",
                "name": "一路狂飙",
                "sessions": 5,
                "negative_rate": 20,
                "alarm_rate": 20,
            },
        ],
        "issues": [
            {
                "priority": "P1",
                "title": "星际远征改版与资源异常",
                "sessions": 4,
                "project": "egg_duck",
            }
        ],
        "actions": [
            {
                "title": "补充资源流水查询",
                "owner": "研发负责人",
                "status": "处理中",
                "project": "egg_duck",
            }
        ],
    }


class CustomerVoiceReportTests(unittest.TestCase):
    def test_card_contains_daily_metrics_and_disclaimer(self):
        card = voc_reports.build_customer_voice_card(
            sample_report(), datetime(2026, 12, 12).date()
        )
        text = str(card)
        self.assertIn("客户之声日报", text)
        self.assertIn("12月12日", text)
        self.assertIn("去重会话", text)
        self.assertIn("超能下蛋鸭", text)
        self.assertIn("一路狂飙", text)
        self.assertIn("column_set", text)
        self.assertIn("星际远征改版与资源异常", text)
        self.assertIn("根因待后台核实", text)

    def test_scheduler_sends_once_at_configured_hour(self):
        class FakeNotifier:
            enabled = True

            def __init__(self):
                self.cards = []

            def send_card_now(self, card, retries=1):
                self.cards.append(card)
                return True

        with tempfile.TemporaryDirectory() as temp_dir:
            notifier = FakeNotifier()
            scheduler = voc_reports.CustomerVoiceReportScheduler(
                notifier,
                state_path=os.path.join(temp_dir, "state.json"),
                report_hour=18,
                start_worker=False,
            )
            scheduler.initialize_schedule(
                datetime.fromisoformat("2026-12-12T17:00:00+08:00")
            )
            self.assertEqual(
                scheduler.run_due(
                    datetime.fromisoformat("2026-12-12T17:59:00+08:00")
                ),
                [],
            )
            self.assertEqual(
                scheduler.run_due(
                    datetime.fromisoformat("2026-12-12T18:00:10+08:00")
                ),
                ["customer_voice_daily"],
            )
            self.assertEqual(len(notifier.cards), 1)
            self.assertEqual(
                scheduler.run_due(
                    datetime.fromisoformat("2026-12-12T18:05:00+08:00")
                ),
                [],
            )

    def test_restart_after_hour_does_not_send_overdue_report(self):
        class FakeNotifier:
            enabled = True

            def send_card_now(self, card, retries=1):
                raise AssertionError("overdue report must not send")

        with tempfile.TemporaryDirectory() as temp_dir:
            scheduler = voc_reports.CustomerVoiceReportScheduler(
                FakeNotifier(),
                state_path=os.path.join(temp_dir, "state.json"),
                report_hour=18,
                start_worker=False,
            )
            scheduler.initialize_schedule(
                datetime.fromisoformat("2026-12-12T21:30:00+08:00")
            )
            self.assertEqual(
                scheduler.run_due(
                    datetime.fromisoformat("2026-12-12T21:31:00+08:00")
                ),
                [],
            )


if __name__ == "__main__":
    unittest.main()
