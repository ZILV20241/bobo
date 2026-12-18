import unittest

from src.bpo import frontline_brief


class FrontlineBriefTest(unittest.TestCase):
    def test_daily_brief_returns_top_real_buyer_issues_and_safe_answer_status(self):
        result = frontline_brief.build_frontline_brief("2026-12-14", "all")
        self.assertTrue(result["ok"])
        self.assertEqual(result["date"], "2026-12-14")
        self.assertGreaterEqual(len(result["top_issues"]), 1)
        self.assertLessEqual(len(result["top_issues"]), 3)
        volumes = [issue["sessions"] for issue in result["top_issues"]]
        self.assertEqual(volumes, sorted(volumes, reverse=True))
        for issue in result["top_issues"]:
            self.assertIn("project_name", issue)
            self.assertIn("title", issue)
            self.assertGreater(issue["sessions"], 0)
            self.assertIn(issue["answer_status"], {"approved", "verify_first"})
            if issue["answer_status"] == "verify_first":
                self.assertIsNone(issue["approved_answer"])
        self.assertTrue(any("不自行承诺" in rule for rule in result["frontline_rules"]))


if __name__ == "__main__":
    unittest.main()
