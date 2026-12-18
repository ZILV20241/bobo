from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import config, copilot, live  # noqa: E402


class FakeLLM:
    enabled = True
    last_error = ""

    def chat(self, messages, temperature=None, max_tokens=500, json_mode=False):
        self.messages = messages
        return json.dumps(
            {
                "analysis": {
                    "intent": "查询登录记录",
                    "knownFacts": ["买家担心账号安全"],
                    "triedActions": [],
                    "emotion": "焦急",
                    "risk": "账号安全",
                    "imageEvidence": ["订单号 A123456789"],
                    "missingInfo": ["角色 ID"],
                },
                "suggestedReply": "理解您的担心，我来帮您核实登录记录。",
                "issues": [
                    {
                        "rule": "intent-mismatch",
                        "level": "B",
                        "evidence": "好的",
                        "original": "好的",
                        "replacement": "",
                        "message": "没有回应查询登录记录的诉求",
                        "confidence": 0.95,
                    },
                    {
                        "rule": "typo",
                        "level": "C",
                        "evidence": "试练之塔",
                        "original": "试练之塔",
                        "replacement": "试炼之塔",
                        "message": "产品名称错误",
                        "confidence": 0.98,
                    },
                ],
            },
            ensure_ascii=False,
        )


class FakeLocalLLM(FakeLLM):
    provider = "local"


class ReaskLLM(FakeLLM):
    def chat(self, messages, temperature=None, max_tokens=500, json_mode=False):
        self.messages = messages
        return json.dumps(
            {
                "analysis": {
                    "intent": "玩家要把抖音小程序账号转到APP继续游玩",
                    "knownFacts": ["玩家需要转到APP游玩"],
                    "triedActions": [],
                    "emotion": "焦急",
                    "risk": "无",
                    "imageEvidence": [],
                    "missingInfo": ["游戏UID"],
                },
                "suggestedReply": "您说的抖音账号改绑具体想怎么操作，方便发下账号吗？",
                "issues": [],
            },
            ensure_ascii=False,
        )


class TransferOmissionLLM(FakeLLM):
    def chat(self, messages, temperature=None, max_tokens=500, json_mode=False):
        self.messages = messages
        return json.dumps(
            {
                "analysis": {
                    "intent": "小程序和APP无法进入",
                    "knownFacts": ["小程序和APP都进不去"],
                    "triedActions": [],
                    "emotion": "焦急",
                    "risk": "无",
                    "missingInfo": ["微信版本号", "手机型号", "报错截图"],
                    "nextActions": ["核对微信版本号、手机型号和报错截图", "提交技术排查"],
                },
                "suggestedReply": "可能是微信版本导致的，麻烦提供微信版本号、手机型号和截图。",
                "issues": [],
            },
            ensure_ascii=False,
        )


class ComplaintLLM(TransferOmissionLLM):
    def chat(self, messages, temperature=None, max_tokens=500, json_mode=False):
        self.messages = messages
        return json.dumps(
            {
                "analysis": {
                    "intent": "买家希望核实游戏卡顿原因",
                    "knownFacts": ["买家反馈游戏卡顿闪退"],
                    "triedActions": [],
                    "emotion": "不满",
                    "risk": "无",
                    "missingInfo": ["手机型号"],
                    "nextActions": ["核对手机型号", "提交技术排查"],
                },
                "suggestedReply": "理解您反馈的闪退问题，麻烦提供手机型号，我们尽快处理。",
                "issues": [],
            },
            ensure_ascii=False,
        )


class InvalidLocalLLM:
    enabled = True
    provider = "local"
    last_error = ""

    def chat(self, _messages, temperature=None, max_tokens=500, json_mode=False):
        return json.dumps(
            {
                "analysis": {"intent": ""},
                "issues": [
                    {
                        "rule": "intent-mismatch",
                        "level": "High",
                        "confidence": "high",
                    }
                ],
            }
        )


class CopilotTests(unittest.TestCase):
    def test_generic_question_does_not_force_an_unrelated_project(self):
        board = live.LiveBoard()
        self.assertEqual(
            live.choose_copilot_project(board.engine, "怎么修改绑定手机号？"),
            "",
        )
        self.assertEqual(
            live.choose_copilot_project(
                board.engine, "超能下蛋鸭登录后一直闪退"
            ),
            "egg_duck",
        )
        self.assertEqual(
            live.choose_copilot_project(
                board.engine, "一路狂飙充值礼包没到账"
            ),
            "speed_rush",
        )

    def test_explicit_transfer_request_is_preserved_without_inventing_wechat(self):
        result = copilot.analyze_draft(
            TransferOmissionLLM(),
            customer_text=(
                "我抖音有账号，现在明确要转到APP游玩，"
                "昨天到现在小程序和APP都进不去。"
            ),
            draft="",
            history=[],
            knowledge_hits=[],
        )
        self.assertTrue(result["ok"])
        self.assertIn("转到APP", result["analysis"]["intent"])
        self.assertTrue(
            any("转端" in item for item in result["analysis"]["nextActions"])
        )
        self.assertTrue(
            any("手机型号" in item for item in result["analysis"]["nextActions"])
        )
        self.assertTrue(
            all("微信" not in item for item in result["analysis"]["nextActions"])
        )
        self.assertNotIn("微信", result["analysis"]["missingInfo"])
        self.assertIn("转到APP", result["analysis"]["suggestedReply"])
        self.assertNotIn("微信", result["analysis"]["suggestedReply"])

    def test_unidentified_project_uses_safe_deterministic_guidance(self):
        board = live.LiveBoard()
        result = board.copilot_analyze(
            {
                "project": None,
                "customer_text": "怎么修改绑定手机号？",
                "draft": "",
                "history": [{"role": "customer", "text": "怎么修改绑定手机号？"}],
            }
        )
        self.assertEqual(result["project"], "")
        self.assertEqual(result["model_provider"], "deterministic_guardrail")
        self.assertIn("绑定手机号", result["analysis"]["intent"])
        self.assertNotIn("充值", result["analysis"]["intent"])
        self.assertIn("哪一款游戏", result["analysis"]["suggestedReply"])

    def test_explicit_complaint_is_never_labelled_as_no_risk(self):
        result = copilot.analyze_draft(
            ComplaintLLM(),
            customer_text="你们这游戏太垃圾了，一直闪退，我要投诉！",
            draft="好的",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["analysis"]["risk"], "投诉")
        self.assertIn("投诉", result["analysis"]["intent"])
        self.assertTrue(
            any("报备" in item for item in result["analysis"]["nextActions"])
        )
        self.assertIn("投诉", result["analysis"]["suggestedReply"])

    def test_empty_draft_returns_guidance_without_false_draft_issues(self):
        result = copilot.analyze_draft(
            FakeLLM(),
            customer_text="我充值后礼包一直没到账",
            draft="",
            history=[{"role": "customer", "text": "我充值后礼包一直没到账"}],
            knowledge_hits=[],
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["analysis"]["suggestedReply"])
        self.assertEqual(result["issues"], [])

    def test_analysis_contains_context_and_typos(self):
        result = copilot.analyze_draft(
            FakeLLM(),
            customer_text="我担心账号安全，帮我查登录记录",
            draft="好的，试练之塔",
            history=[
                {"role": "customer", "text": "我担心账号安全"},
                 {"role": "agent", "text": "好的"},
            ],
            knowledge_hits=[],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["analysis"]["intent"], "查询登录记录")
        self.assertEqual(len(result["issues"]), 2)
        self.assertEqual(result["issues"][1]["replacement"], "试炼之塔")

    def test_low_confidence_and_invalid_levels_are_removed(self):
        normalized = copilot.normalize_payload(
            {
                "issues": [
                    {"rule": "typo", "level": "C", "confidence": 0.2},
                    {"rule": "typo", "level": "Z", "confidence": 0.99},
                ]
            }
        )
        self.assertEqual(normalized["issues"], [])

    def test_blank_suggestion_gets_safe_fallback(self):
        normalized = copilot.normalize_payload(
            {
                "analysis": {
                    "intent": "确认登录失败原因",
                    "knownFacts": ["用户无法进入游戏"],
                    "missingInfo": ["报错截图", "手机型号"],
                },
                "suggestedReply": "",
            }
        )
        reply = normalized["analysis"]["suggestedReply"]
        self.assertTrue(reply)
        self.assertIn("报错截图", reply)
        self.assertIn("手机型号", reply)

    def test_next_actions_are_explicit_human_agent_steps(self):
        normalized = copilot.normalize_payload(
            {
                "analysis": {
                    "intent": "核实充值未到账",
                    "knownFacts": ["客户已经充值"],
                    "triedActions": ["客户已重新登录"],
                    "missingInfo": ["游戏UID", "充值订单号"],
                },
                "suggestedReply": "",
            }
        )
        actions = normalized["analysis"]["nextActions"]
        self.assertGreaterEqual(len(actions), 2)
        self.assertTrue(any("已尝试过的方案" in item for item in actions))
        self.assertTrue(any("游戏UID" in item for item in actions))
        self.assertTrue(any("已确认知识库口径" in item for item in actions))
        self.assertNotIn("转人工", " ".join(actions))

        llm = FakeLLM()
        copilot.analyze_draft(
            llm,
            customer_text="充值没到账",
            draft="",
            history=[],
            knowledge_hits=[],
        )
        system_prompt = llm.messages[0]["content"]
        self.assertIn("nextActions", system_prompt)
        self.assertIn("不是机器人转人工", system_prompt)
        self.assertIn("已确认知识或当前对话可见事实", system_prompt)

    def test_real_chat_voice_profile_is_included_in_model_prompt(self):
        profile = copilot.load_service_voice()
        self.assertIn("大大", profile["address_policy"]["preferred"])
        self.assertIn("宝子", profile["address_policy"]["preferred"])
        self.assertIn("车手", profile["address_policy"]["avoid"])

        llm = FakeLLM()
        copilot.analyze_draft(
            llm,
            customer_text="这个活动怎么又异常了",
            draft="少侠您好，稍等",
            history=[],
            knowledge_hits=[],
        )
        system_prompt = llm.messages[0]["content"]
        self.assertIn("不得把“车手”“少侠”作为玩家统一称呼", system_prompt)
        self.assertIn("先解题", system_prompt)
        self.assertIn("开场参考", system_prompt)

    def test_local_provider_uses_compact_chinese_json_prompt(self):
        llm = FakeLocalLLM()
        result = copilot.analyze_draft(
            llm,
            customer_text="充值后钻石没到账",
            draft="你好",
            history=[{"role": "customer", "text": "充钱了"}],
            knowledge_hits=[],
        )
        self.assertTrue(result["ok"])
        system_prompt = llm.messages[0]["content"]
        self.assertIn("必须使用简体中文", system_prompt)
        self.assertIn("confidence必须是0到1的数字", system_prompt)
        self.assertNotIn("开场参考", system_prompt)

    def test_invalid_local_output_is_rejected_for_cloud_fallback(self):
        result = copilot.analyze_draft(
            InvalidLocalLLM(),
            customer_text="充值后钻石没到账",
            draft="你好",
            history=[],
            knowledge_hits=[],
        )
        self.assertFalse(result["ok"])
        self.assertIn("解析失败", result["error"])

    def test_customer_image_ocr_is_included_as_evidence(self):
        llm = FakeLLM()
        result = copilot.analyze_draft(
            llm,
            customer_text="我充钱了但没到账",
            draft="",
            history=[],
            knowledge_hits=[],
            screenshot_text="订单号 A123456789 金额 98",
            customer_images=[
                {
                    "ocr_text": "订单号 A123456789 金额 98",
                    "player_ids": [],
                    "order_numbers": ["A123456789"],
                    "amounts": ["98"],
                    "detected_projects": ["egg_duck"],
                }
            ],
        )
        user_prompt = llm.messages[1]["content"]
        self.assertIn("顾客图片证据", user_prompt)
        self.assertIn("A123456789", user_prompt)
        self.assertIn("不得猜测", llm.messages[0]["content"])
        self.assertIn("禁止再次询问", llm.messages[0]["content"])
        self.assertEqual(result["analysis"]["missingInfo"], ["角色 ID"])
        self.assertEqual(result["analysis"]["imageEvidence"], ["订单号 A123456789"])

    def test_profile_facts_are_injected_and_do_not_get_requested_again(self):
        llm = FakeLLM()
        result = copilot.analyze_draft(
            llm,
            customer_text="我转APP后还是进不去，帮我看看",
            draft="",
            history=[{"role": "customer", "text": "我转APP后还是进不去"}],
            knowledge_hits=[],
            screenshot_text="报错提示 登录失败",
            page_profile={"uid": "537632660", "server": "赤阳2470服", "platform": "iOS"},
        )
        self.assertEqual(result["analysis"]["missingInfo"], [])
        self.assertTrue(any("537632660" in item for item in result["analysis"]["knownFacts"]))
        self.assertIn("页面已识别资料", llm.messages[1]["content"])
        self.assertIn("537632660", llm.messages[1]["content"])
        self.assertIn("不得重复索要", llm.messages[0]["content"])

    def test_project_personas_use_observed_address_terms(self):
        for project_id in ("egg_duck", "speed_rush"):
            cfg = config.load_project(project_id)
            self.assertEqual(cfg["persona"]["address"], "大大")
            self.assertIn("车手", cfg["persona"]["banned_words"])
            self.assertIn("少侠", cfg["persona"]["banned_words"])

    def test_reply_reasking_explicit_app_transfer_is_replaced(self):
        llm = ReaskLLM()
        result = copilot.analyze_draft(
            llm,
            customer_text="我抖音有账号，现在明确要转到APP游玩，麻烦帮我处理。",
            draft="确实抱歉的 下蛋鸭暂时不支持转端哦大大~",
            history=[
                {
                    "role": "customer",
                    "text": "我抖音有账号，现在明确要转到APP游玩，麻烦帮我处理。",
                }
            ],
            knowledge_hits=[],
        )
        self.assertTrue(result["ok"])
        reply = result["analysis"]["suggestedReply"]
        self.assertNotIn("具体想怎么操作", reply)
        self.assertNotIn("抖音账号改绑", reply)
        self.assertIn("转", reply)
        self.assertIn("游戏UID", reply)
        self.assertIn("禁止再问", llm.messages[0]["content"])
        self.assertIn("不得擅自带入", llm.messages[0]["content"])

    def test_specific_followup_question_is_not_treated_as_reask(self):
        self.assertFalse(
            copilot._reply_reasks_known_need(
                "我已经转到APP了，但还是无法登录。",
                "大大您好，这边已经了解，麻烦补充转APP时填写的邮箱。",
            )
        )


if __name__ == "__main__":
    unittest.main()
