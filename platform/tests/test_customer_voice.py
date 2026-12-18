from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import customer_voice  # noqa: E402


class CustomerVoiceTests(unittest.TestCase):
    def test_combined_report_reconciles_source_counts(self):
        result = customer_voice.report(
            "day", "all", "internal", "2026-12-06", "2026-12-10"
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["range"], {
            "start": "2026-12-06",
            "end": "2026-12-10",
        })
        self.assertEqual(result["summary"]["sessions"], 3100)
        self.assertEqual(result["summary"]["qiyu"], 2156)
        self.assertEqual(result["summary"]["udesk"], 944)
        self.assertEqual(len(result["trend"]), 5)
        self.assertEqual(len(result["daily"]), 5)
        self.assertEqual(
            sum(item["total"] for item in result["daily"]),
            result["summary"]["sessions"],
        )
        self.assertEqual(result["quality"]["qiyu_duplicates_removed"], 50)
        self.assertEqual(result["quality"]["udesk_all_business"], 5596)
        self.assertEqual(result["quality"]["udesk_target_total"], 1096)

    def test_project_filter_and_time_grains(self):
        egg = customer_voice.report(
            "month", "egg_duck", "client", "2026-12-06", "2026-12-10"
        )
        speed = customer_voice.report(
            "week", "speed_rush", "client", "2026-12-06", "2026-12-10"
        )

        self.assertEqual(egg["summary"]["sessions"], 2190)
        self.assertEqual(len(egg["trend"]), 1)
        self.assertEqual(len(egg["daily"]), 5)
        self.assertEqual(speed["summary"]["sessions"], 910)
        self.assertEqual(len(speed["trend"]), 2)
        self.assertEqual(sum(item["total"] for item in speed["daily"]), 910)
        self.assertTrue(all(item["total"] > 0 for item in speed["trend"]))

    def test_issue_cards_and_evidence_are_traceable(self):
        result = customer_voice.report(
            "day", "all", "client", "2026-12-06", "2026-12-10"
        )
        issues = {item["id"]: item for item in result["issues"]}

        self.assertEqual(issues["egg-star"]["sessions"], 399)
        self.assertEqual(issues["egg-benefits"]["sessions"], 565)
        self.assertIn("DEMO-EGG-001",
                      {item["id"] for item in issues["egg-star"]["evidence"]})
        self.assertIn("DEMO-SPEED-001",
                      {item["id"] for item in issues["speed-anomaly"]["evidence"]})

    def test_internal_quality_is_not_exposed_to_client_view(self):
        client = customer_voice.report(
            "day", "all", "client", "2026-12-06", "2026-12-10"
        )
        internal = customer_voice.report(
            "day", "all", "internal", "2026-12-06", "2026-12-10"
        )

        self.assertNotIn("quality", client)
        self.assertNotIn("checksums", client)
        self.assertIn("quality", internal)
        self.assertIn("checksums", internal)

    def test_action_state_can_be_updated_and_read_back(self):
        original = customer_voice.ACTIONS_FILE
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                customer_voice.ACTIONS_FILE = os.path.join(temp_dir, "actions.json")
                customer_voice._CACHE = None
                customer_voice._CACHE_SIGNATURE = None
                updated = customer_voice.update_action("egg-star-incident", {
                    "status": "处理中",
                    "owner": "研发负责人",
                    "due": "2026-12-15",
                })
                result = customer_voice.report(
                    "day", "egg_duck", "internal", "2026-12-06", "2026-12-10"
                )
                action = next(
                    item for item in result["actions"]
                    if item["id"] == "egg-star-incident"
                )
                self.assertEqual(updated["status"], "处理中")
                self.assertEqual(action["owner"], "研发负责人")
                self.assertEqual(action["due"], "2026-12-15")
        finally:
            customer_voice.ACTIONS_FILE = original
            customer_voice._CACHE = None
            customer_voice._CACHE_SIGNATURE = None

    def test_20261214_real_daily_import_reconciles(self):
        result = customer_voice.report(
            "day", "all", "internal", "2026-12-14", "2026-12-14"
        )
        self.assertEqual(result["summary"]["sessions"], 740)
        self.assertEqual(result["summary"]["qiyu"], 588)
        self.assertEqual(result["summary"]["udesk"], 152)
        self.assertEqual(len(result["daily"]), 1)
        projects = {item["id"]: item for item in result["projects"]}
        self.assertEqual(projects["egg_duck"]["sessions"], 316)
        self.assertEqual(projects["speed_rush"]["sessions"], 424)


if __name__ == "__main__":
    unittest.main()
