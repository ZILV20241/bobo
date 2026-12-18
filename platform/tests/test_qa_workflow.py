from __future__ import annotations

import base64
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, guard, qa_workflow  # noqa: E402
from bpo.live import LiveBoard  # noqa: E402


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z5ZkAAAAASUVORK5CYII="
)


class QaWorkflowTests(unittest.TestCase):
    def test_case_review_training_attachment_and_rule_draft(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir = os.path.join(temp, "config")
            shutil.copytree(os.path.join(ROOT, "config"), config_dir)
            data_dir = os.path.join(temp, "data")
            with patch.object(config, "DATA_DIR", data_dir), \
                    patch.object(config, "CONFIG_DIR", config_dir), \
                    patch.object(config, "SESSION_DIR", os.path.join(data_dir, "sessions")):
                config.write_jsonl(
                    config.session_file("egg_duck"),
                    [{
                        "id": "S1",
                        "project": "egg_duck",
                        "channel": "qiyu",
                        "agent": "E01",
                        "intent": "complaint",
                        "start": "2026-12-10T09:00",
                        "messages": [
                            {"role": "customer", "text": "帮我好友查一下他的账号充值"},
                            {"role": "agent", "text": "好的，我帮您查。"},
                        ],
                    }],
                )
                cases = qa_workflow.seed_cases("egg_duck")
                self.assertEqual(len(cases), 13)
                case_id = "egg_duck:fb-007"
                reviewed = qa_workflow.review(case_id, {
                    "status": "client_confirmed",
                    "reviewer": "qa",
                    "final_level": "A",
                    "review_result": "确认泄露其他玩家信息",
                })
                self.assertEqual(reviewed["status"], "client_confirmed")
                self.assertGreaterEqual(len(reviewed["audit"]), 2)

                attachment = qa_workflow.add_evidence(case_id, {
                    "image_base64": base64.b64encode(PNG_1X1).decode("ascii"),
                    "caption": "泄露截图",
                    "ocr_text": "好友账号信息",
                })
                self.assertTrue(os.path.exists(os.path.join(temp, attachment["path"])))
                detail = qa_workflow.case_detail(case_id)
                self.assertEqual(detail["case"]["attachments"][0]["caption"], "泄露截图")
                self.assertIn("S1", [item["id"] for item in detail["evidence"]["sessions"]])

                card = qa_workflow.training_card(case_id, "qa")
                self.assertIn("质检培训卡", card["content"])
                self.assertTrue(os.path.exists(card["path"]))

                draft = qa_workflow.create_rule_draft(case_id, {"reviewer": "qa"})
                self.assertEqual(draft["status"], "pending_review")
                approved = qa_workflow.decide_rule_draft(draft["id"], {
                    "decision": "approve",
                    "reviewer": "qa",
                    "note": "确认发布",
                })
                self.assertEqual(approved["status"], "approved")
                updated_rules = config.read_json(
                    os.path.join(config_dir, "guard_rules", "boke.json")
                )
                target = next(
                    rule for rule in updated_rules["rules"]
                    if rule["id"] == "guard-other-player"
                )
                self.assertEqual(target["last_qa_source"], case_id)

    def test_approved_generic_rule_is_enforced_without_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            rules_path = os.path.join(temp, "guard_rules", "boke.json")
            data = config.read_json(
                os.path.join(ROOT, "config", "guard_rules", "boke.json")
            )
            data["rules"].append({
                "id": "guard-qa-test",
                "code": "QA_TEST_RISK",
                "title": "测试审批规则",
                "severity": "block",
                "type": "reviewed_feedback",
                "patterns": ["不要再联系我了"],
                "target": "both",
                "stage": "send",
                "source": "unit test",
                "action": "停止发送并转人工复核",
            })
            config.write_json(rules_path, data)
            with patch.object(config, "CONFIG_DIR", temp):
                result = guard.check({
                    "project": "egg_duck",
                    "stage": "send",
                    "customer_text": "不要再联系我了",
                }, persist=False)
                self.assertTrue(result["blocked"])
                self.assertIn("QA_TEST_RISK", [item["code"] for item in result["issues"]])

    def test_ocr_context_is_frozen_in_session_send_guard(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(config, "DATA_DIR", temp):
                board = LiveBoard()
                session = next(
                    row for row in board.sessions.values() if row["project"] == "speed_rush"
                )
                board.attach_vision(session["id"], {
                    "text": "超能下蛋鸭 龙宫探险",
                    "detected_projects": ["egg_duck"],
                })
                result = board.send(session["id"], "agent", "我帮您核实一下")
                self.assertFalse(result["ok"])
                self.assertTrue(result["blocked"])
                codes = [item["code"] for item in result["guard"]["issues"]]
                self.assertIn("PROJECT_MISMATCH", codes)


if __name__ == "__main__":
    unittest.main()
