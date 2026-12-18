import io
import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from unittest.mock import patch

from src.bpo import config, extension_package, quality_review
from src.bpo.realtime_monitor import RealtimeMonitor


class RacingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = patch.object(config, "DATA_DIR", temp.name)
        directory.start()
        self.addCleanup(directory.stop)
        rows = [{
            "id": str(i), "agent": "坐席甲", "platform": "qiyu",
            "received_at": datetime.now().astimezone().isoformat(),
            "project": "甲" if i % 2 else "乙", "message_state": "sent",
            "conversation_key": str(i), "extension_version": "0.9.0",
            "issues": [{"level": "A", "name": "风险", "id": "q1"}],
        } for i in range(210)]
        config.write_jsonl(quality_review._events_path(), rows)

    def test_trend_uses_all_rows(self):
        monitor = RealtimeMonitor(quality_review._events_path())
        data = monitor.summary(days=1)
        self.assertEqual(len(data["recent"]), 200)
        self.assertEqual(sum(row["high"] for row in data["series"]), 210)
        self.assertEqual(monitor.summary(project="乙")["totals"]["events"], 105)

    def test_review_pagination(self):
        data = quality_review.list_queue(offset=100, limit=20, project="甲")
        self.assertEqual(data["filtered_total"], 105)
        self.assertEqual(len(data["items"]), 5)
        self.assertEqual(data["summary"]["counts"]["pending"], 105)

    def test_appeal_history_and_concurrent_decision(self):
        key = quality_review.list_queue()["items"][0]["finding_key"]
        quality_review.decide(key, {"decision":"confirm", "final_level":"C", "note":"改判"}, "质检")
        self.assertEqual(quality_review.summary()["by_agent"][0]["deduction"], 20)
        quality_review.submit_appeal(key, "坐席甲", "补充完整证据")
        with self.assertRaises(ValueError):
            quality_review.decide(key, {"decision":"dismiss"}, "其他质检")
        quality_review.resolve_appeal(key, "accept", "证据成立", "质检")
        data = quality_review.list_queue(status="appeal_accepted")
        self.assertEqual(data["summary"]["by_agent"][0]["deduction"], 0)
        self.assertEqual(len(data["items"][0]["decision_history"]), 3)

    def test_extension_package(self):
        with zipfile.ZipFile(io.BytesIO(extension_package.package())) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertIn(manifest["side_panel"]["default_path"], archive.namelist())
            self.assertIn("shared/outbox.js", archive.namelist())
            self.assertNotIn(b"apiKey", archive.read("data/deployment-config.js"))
