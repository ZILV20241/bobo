from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import report  # noqa: E402


class ReportingLocalizationTests(unittest.TestCase):
    def test_intents_and_industries_have_chinese_names(self):
        self.assertEqual(report.intent_name("recharge"), "充值到账")
        self.assertEqual(report.intent_name("ad_reward"), "广告奖励")
        self.assertEqual(report.intent_name("stamina"), "体力")
        self.assertEqual(report.intent_name("ban_appeal"), "封号申诉")
        self.assertEqual(report.industry_name("game"), "游戏")
        self.assertEqual(report.industry_name("ecommerce"), "电商")


if __name__ == "__main__":
    unittest.main()
