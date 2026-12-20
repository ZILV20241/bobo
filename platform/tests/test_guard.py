from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, followups, guard, live  # noqa: E402


class GuardTests(unittest.TestCase):
    def test_advisory_http_check_can_skip_persisting_an_unsent_draft(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            config, "DATA_DIR", temp_dir
        ):
            result = live.LiveBoard.guard_check(
                None,
                {
                    "project": "egg_duck",
                    "stage": "send",
                    "draft": "建议先核对角色 UID。",
                    "persist": False,
                },
            )
            self.assertIn("issues", result)
            self.assertFalse(
                os.path.exists(os.path.join(temp_dir, "guard_events.jsonl"))
            )

    def test_identity_mismatch_is_hard_block(self):
        result = guard.check(
            {
                "project": "egg_duck",
                "stage": "send",
                "current_player_id": "12345678",
                "backend_player_id": "87654321",
                "draft": "已经帮您查到充值记录。",
            },
            persist=False,
        )
        self.assertTrue(result["blocked"])
        self.assertIn("ID_MISMATCH", [item["code"] for item in result["issues"]])

    def test_other_player_privacy_query_is_blocked(self):
        result = guard.check(
            {
                "project": "speed_rush",
                "stage": "send",
                "customer_text": "帮我好友查一下他的账号充值和入库资格",
                "current_player_id": "12345678",
                "draft": "好的，我帮您查。",
            },
            persist=False,
        )
        self.assertTrue(result["blocked"])
        self.assertIn(
            "PRIVACY_OTHER_PLAYER",
            [item["code"] for item in result["issues"]],
        )

    def test_cross_project_screenshot_is_blocked(self):
        result = guard.check(
            {
                "project": "speed_rush",
                "stage": "submit_form",
                "screenshot_text": "超能下蛋鸭 龙宫探险 星际远征",
                "form_ok": True,
            },
            persist=False,
        )
        self.assertTrue(result["blocked"])
        self.assertIn(
            "PROJECT_MISMATCH",
            [item["code"] for item in result["issues"]],
        )

    def test_result_promise_is_blocked(self):
        result = guard.check(
            {
                "project": "egg_duck",
                "stage": "send",
                "draft": "您放心，保证解封，百分百退款。",
            },
            persist=False,
        )
        self.assertTrue(result["blocked"])
        self.assertIn("RESULT_PROMISE", [item["code"] for item in result["issues"]])

    def test_close_requires_summary_category_and_followups(self):
        result = guard.check(
            {
                "project": "egg_duck",
                "stage": "close",
                "customer_text": "充值没到账",
                "summary": "",
                "category": "",
                "open_followups": 1,
            },
            persist=False,
        )
        codes = {item["code"] for item in result["issues"]}
        self.assertTrue(result["blocked"])
        self.assertIn("SERVICE_SUMMARY_MISSING", codes)
        self.assertIn("CATEGORY_MISMATCH", codes)
        self.assertIn("FOLLOWUP_PENDING", codes)

    def test_followup_can_be_created_and_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(config, "DATA_DIR", temp):
                item = followups.create(
                    {
                        "project": "egg_duck",
                        "session_id": "s1",
                        "content": "已在2个工作日内反馈",
                    }
                )
                self.assertEqual(item["status"], "open")
                self.assertEqual(followups.count_open(session_id="s1"), 1)
                closed = followups.close(item["id"], "已回访")
                self.assertEqual(closed["status"], "closed")
                self.assertEqual(followups.count_open(session_id="s1"), 0)

    def test_other_game_keyword_from_history_is_not_a_recurring_a_alarm(self):
        result = guard.check(
            {
                "project": "",
                "stage": "send",
                "customer_text": "之前咨询过爆炒江湖，现在这个号怎么找回",
                "draft": "感谢大大理解，请稍等。",
            },
            persist=False,
        )
        self.assertNotIn(
            "PROJECT_MISMATCH",
            [item["code"] for item in result["issues"]],
        )

        screenshot = guard.check(
            {
                "project": "egg_duck",
                "stage": "send",
                "screenshot_text": "爆炒江湖 主厨大人 申诉界面",
                "draft": "您好，请提供账号。",
            },
            persist=False,
        )
        self.assertIn(
            "PROJECT_MISMATCH",
            [item["code"] for item in screenshot["issues"]],
        )


if __name__ == "__main__":
    unittest.main()
