"""Role dashboard regressions. Data stays in memory or a temporary directory."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from src.bpo import agent_metrics, auth, customer_voice, quality_review


class ServiceViews(unittest.TestCase):
    def test_client_permissions(self):
        for role in auth.CLIENT_PROJECTS:
            self.assertEqual(auth.ROLE_PERMISSIONS[role], ["report.read"])
        self.assertNotIn("report.read", auth.ROLE_PERMISSIONS["agent"])

    def test_report_scope_and_missing_denominators(self):
        day = date(2026, 1, 16)
        row = dict(platform="qiyu", project="egg_duck", first_resolved="是",
                   satisfaction="", alarm="", category="星际", date="2026-01-15",
                   agent="SECRET_OPERATOR", session_id="SECRET_SESSION")
        data = {"rows": [row, dict(row, project="speed_rush"),
                         dict(row, date="2026-01-08"), dict(row, date=str(day))]}
        with patch.object(customer_voice, "_load", return_value=data):
            report = customer_voice.service_report("egg_duck", 7, day)
            self.assertRaises(ValueError, customer_voice.service_report, "all")
        self.assertEqual(report["current"]["sessions"], 1)
        self.assertEqual(report["previous"]["sessions"], 1)
        self.assertEqual(report["current"]["first_resolution_rate"], 100)
        self.assertIsNone(report["current"]["satisfaction"])
        self.assertIsNone(report["current"]["negative_rate"])
        self.assertEqual(len(report["decisions"]), 1)
        self.assertNotIn("SECRET", json.dumps(report))
        self.assertNotIn("evidence", report["decisions"][0])

    def test_personal_day_and_boundary(self):
        now = datetime(2026, 1, 16, 13).astimezone()
        with tempfile.TemporaryDirectory() as tmp:
            m = agent_metrics.AgentMetricsMonitor(str(Path(tmp) / "metrics.jsonl"))
            row = dict(agent="李", platform="qiyu", conversation_key="test",
                       observed_at=now.isoformat(), type="response", duration_sec=60, is_first=True)
            for event in (row, dict(row, agent="张"), dict(row, duration_sec=61),
                          dict(row, observed_at=(now - timedelta(days=1)).isoformat())):
                m.record(event)
            personal = m.service_today(now, "李")
            self.assertEqual(personal["first"], 2)
            self.assertEqual(personal["within"], 1)
            self.assertEqual(personal["p90"], 61)
            self.assertEqual(m.service_today(now)["samples"], 3)
            self.assertIsNone(m.service_today(now, "无记录")["average"])

    def test_queues_match_counts(self):
        row = dict(agent="林", issue_name="时效", issue_id="metric:response-severe",
                   status="pending", ai_level="B", received_at="2026-01-01T11:00:00+08:00")
        rows = [row, dict(row, ai_level="A", issue_id="risk", received_at="2026-01-02"),
                dict(row, status="confirmed"), dict(row, status="appeal_rejected"),
                dict(row, status="appeal_accepted")]
        with patch.object(quality_review, "_base_findings", return_value=rows):
            queue = quality_review.list_queue(status="oldest")
            self.assertEqual(queue["items"][0], row)
            self.assertEqual(queue["summary"]["attention"]["pending_a"], 1)
            self.assertEqual(quality_review.list_queue(status="slow")["filtered_total"], 1)
            self.assertEqual(quality_review.list_queue(status="recurring")["filtered_total"], 2)
