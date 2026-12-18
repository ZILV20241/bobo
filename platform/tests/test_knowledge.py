from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, knowledge  # noqa: E402
from bpo.engine import Engine  # noqa: E402
from bpo.live import LiveBoard  # noqa: E402


class KnowledgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = Engine()

    def test_legacy_entries_are_normalized(self):
        stats = self.engine.kb("egg_duck").stats()
        self.assertGreaterEqual(stats["total"], 38)
        self.assertGreaterEqual(stats["answer_eligible"], 31)
        self.assertEqual(stats["by_status"].get("pending", 0), 0)

    def test_only_public_confirmed_or_pending_entries_are_searchable(self):
        entries = self.engine.kb("egg_duck").search_entries
        self.assertTrue(entries)
        self.assertTrue(all(entry["visibility"] == "public" for entry in entries))
        self.assertTrue(
            all(entry["status"] in {"confirmed", "pending"} for entry in entries)
        )

    def test_internal_confirmed_policy_never_returns_auto_decision(self):
        result = self.engine.handle(
            "egg_duck", "超能下蛋鸭扭蛋保底次数是多少"
        )
        self.assertNotEqual(result["decision"], "auto")
        self.assertFalse(
            any(item["status"] == "pending" for item in result["citations"])
        )

    def test_weekly_findings_are_confirmed_but_internal(self):
        expected = {
            "l2-egg-weekly-20261212-star-compensation-review",
            "l2-egg-weekly-20261212-locked-card-review",
            "l2-egg-weekly-20261212-phone-verification-review",
            "l2-egg-weekly-20261212-compensation-answer-rule",
            "l2-speed-weekly-20261212-zombie-card-gap",
            "l2-speed-weekly-20261212-vip-crash-case",
            "l2-speed-weekly-20261212-transfer-channel-matrix",
        }
        entries = {
            entry["id"]: entry
            for project in ("egg_duck", "speed_rush")
            for entry in self.engine.kb(project).entries
        }
        self.assertTrue(expected.issubset(entries))
        for entry_id in expected:
            entry = entries[entry_id]
            self.assertEqual(entry["status"], "confirmed")
            self.assertEqual(entry["visibility"], "internal")
            self.assertFalse(entry["answer_eligible"])
            self.assertFalse(entry["searchable"])
            self.assertIn("weekly-learning-20261212", entry["tags"])

    def test_internal_draft_is_not_answer_eligible(self):
        entry = knowledge.normalize_entry(
            {
                "q": "内部测试问题",
                "a": "内部测试答案",
                "status": "draft",
                "visibility": "internal",
            }
        )
        self.assertFalse(entry["answer_eligible"])
        self.assertFalse(entry["searchable"])

    def test_catalog_reports_sources_and_filters_entries(self):
        cfg = config.load_project("egg_duck")
        entries = self.engine.kb("egg_duck").entries
        result = knowledge.catalog(
            cfg,
            entries,
            query="扭蛋",
            kind="entry",
        )
        self.assertGreaterEqual(len(result["entries"]), 1)
        self.assertGreaterEqual(result["stats"]["sources"], 100)
        self.assertEqual(result["sources"], [])

    def test_internal_source_match_is_not_auto_sent(self):
        result = self.engine.handle("egg_duck", "百鬼夜行词条会影响什么")
        self.assertIn(result["decision"], {"suggest", "escalate"})
        self.assertTrue(result["source_citations"])
        self.assertTrue(
            all(item["visibility"] == "internal" for item in result["source_citations"])
        )

    def test_specific_internal_source_outranks_generic_entry_match(self):
        result = self.engine.handle("egg_duck", "装备品质共鸣是怎么配置的")
        self.assertEqual(result["decision"], "suggest")
        self.assertEqual(result["reason"], "内部资料待确认")
        self.assertIn("内部配置资料", result["reply"])
        self.assertEqual(
            result["source_citations"][0]["id"],
            "src-egg_duck-xlsx-78aeebedb9f4-008-3c92615102ac",
        )

    def test_live_reply_does_not_rewrite_unconfirmed_internal_source(self):
        board = LiveBoard()
        original = board.llm.compose_reply

        def fail_if_called(*args, **kwargs):
            raise AssertionError("internal-source template must bypass the LLM")

        board.llm.compose_reply = fail_if_called
        try:
            result = board.reply("egg_duck", "装备品质共鸣是怎么配置的")
        finally:
            board.llm.compose_reply = original
        self.assertEqual(result["decision"], "suggest")
        self.assertEqual(result["reason"], "内部资料待确认")
        self.assertEqual(result["source"], "template")
        self.assertIn("内部配置资料", result["reply"])


if __name__ == "__main__":
    unittest.main()
