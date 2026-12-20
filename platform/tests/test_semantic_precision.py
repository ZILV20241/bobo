from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bpo import copilot  # noqa: E402


class IssueLLM:
    enabled = True
    provider = "local"
    last_error = ""

    def __init__(self, issues):
        self.issues = issues
        self.messages = []

    def chat(self, messages, temperature=None, max_tokens=500, json_mode=False):
        self.messages = messages
        return json.dumps({"issues": self.issues}, ensure_ascii=False)


def semantic_issue(rule, message, quote, evidence="目前不在名单内，活动是随机抽取的"):
    return {
        "rule": rule,
        "level": "B",
        "evidence": evidence,
        "original": evidence,
        "customer_quote": quote,
        "replacement": "",
        "message": message,
        "confidence": 0.94,
    }


class SemanticPrecisionTests(unittest.TestCase):
    def test_popup_conclusion_is_not_marked_unrelated_or_missing_fact(self):
        llm = IssueLLM(
            [
                semantic_issue(
                    "intent-mismatch",
                    "草稿未说明核实依据，属于答非所问。",
                    "可是最近都没看到弹窗",
                ),
                semantic_issue(
                    "missing-fact",
                    "草稿没有提及顾客已经提供过信息。",
                    "上次弹窗出来只复制了口令",
                ),
            ]
        )
        result = copilot.analyze_draft(
            llm,
            customer_text=(
                "上次弹窗出来只复制了口令，可是最近都没看到弹窗"
            ),
            draft="确实抱歉，目前查到不在名单内，这个活动是随机抽取的。",
            history=[],
            knowledge_hits=[],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["issues"], [])

    def test_answer_without_repeating_existing_id_is_not_missing_fact(self):
        llm = IssueLLM(
            [
                semantic_issue(
                    "missing-fact",
                    "顾客已经提供ID，草稿没有再次提及该ID。",
                    "玩家ID是 76200773851782563",
                    evidence="这边已经为您重新核实。",
                )
            ]
        )
        result = copilot.analyze_draft(
            llm,
            customer_text="玩家ID是 76200773851782563，活动为什么不能报名",
            draft="这边已经为您重新核实，目前不在活动名单内。",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_semantic_issue_without_verifiable_customer_quote_is_dropped(self):
        issue = semantic_issue(
            "intent-mismatch",
            "没有回答顾客问题。",
            "顾客从未说过的内容",
        )
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="礼包充值后一直没有到账",
            draft="您好，请问有什么可以帮您？",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_failed_image_ocr_cannot_become_missing_fact(self):
        result = copilot.analyze_draft(
            IssueLLM(
                [
                    semantic_issue(
                        "missing-fact",
                        "截图中的玩家ID没有在草稿中说明。",
                        "图片已发送",
                    )
                ]
            ),
            customer_text="图片已发送",
            draft="这边已经为您核实并提交处理。",
            history=[],
            knowledge_hits=[],
            screenshot_text="",
            customer_images=[
                {
                    "ocr_text": "",
                    "player_ids": [],
                    "order_numbers": [],
                    "amounts": [],
                }
            ],
        )
        self.assertEqual(result["issues"], [])

    def test_genuine_mismatch_with_quote_is_kept(self):
        issue = semantic_issue(
            "intent-mismatch",
            "顾客要求退款，草稿却在回答登录记录。",
            "我要退款",
            evidence="您的登录记录正常",
        )
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="我要退款",
            draft="您的登录记录正常",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(
            [item["rule"] for item in result["issues"]],
            ["intent-mismatch"],
        )

    def test_prompt_contains_quote_and_ocr_unknown_guards(self):
        llm = IssueLLM([])
        copilot.analyze_draft(
            llm,
            customer_text="你好",
            draft="您好",
            history=[],
            knowledge_hits=[],
            customer_images=[{"ocr_text": ""}],
        )
        prompt = "\n".join(message["content"] for message in llm.messages)
        self.assertIn("customer_quote", prompt)
        self.assertIn("图片OCR为空", prompt)
        self.assertIn("必须把图片内容当作未知证据", prompt)

    def test_one_evidence_cannot_be_counted_as_two_context_issues(self):
        evidence = "您的登录记录正常"
        result = copilot.analyze_draft(
            IssueLLM(
                [
                    semantic_issue(
                        "intent-mismatch",
                        "顾客要求退款，草稿却在回答登录记录。",
                        "我要退款",
                        evidence=evidence,
                    ),
                    semantic_issue(
                        "missing-fact",
                        "顾客已说明充值事实，草稿没有结合该事实。",
                        "我充值后礼包一直没到账",
                        evidence=evidence,
                    ),
                ]
            ),
            customer_text="我要退款，我充值后礼包一直没到账",
            draft=evidence,
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(len(result["issues"]), 1)
        self.assertEqual(result["issues"][0]["rule"], "intent-mismatch")
        self.assertIn("顾客已说明充值事实", result["issues"][0]["message"])

    def test_polite_short_reply_is_not_over_reported_as_unclear(self):
        issue = semantic_issue(
            "wording",
            "称呼置于句末不够自然，建议调整称呼位置。",
            "",
            evidence="稍等一下，大大",
        )
        issue["level"] = "C"
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="好的，我等你查",
            draft="稍等一下，大大",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_real_incomplete_sentence_is_still_reported(self):
        issue = semantic_issue(
            "wording",
            "句子不完整，缺少谓语和后续说明。",
            "",
            evidence="这边查到不恰当的言论被",
        )
        issue["level"] = "C"
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="为什么我被禁言了",
            draft="这边查到不恰当的言论被",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(
            [item["rule"] for item in result["issues"]],
            ["wording"],
        )

    def test_repeated_apology_is_not_mislabeled_as_duplicate_guidance(self):
        issue = semantic_issue(
            "duplicate-guidance",
            "同一句内连续堆叠抱歉，共情重复。",
            "我真的很失望",
            evidence="真的很抱歉，实在抱歉让您有了不好的体验。",
        )
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="我真的很失望",
            draft="真的很抱歉，实在抱歉让您有了不好的体验。",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_normal_ack_holding_and_clarification_are_not_mismatches(self):
        drafts = [
            "在的哦大大",
            "稍等哦大大，这边看下您之前描述的问题呢",
            "我去核实一下呢",
            "大大，这边尝试帮您申诉呐",
            "是已经攻打下来驻守的基地嘛",
            "辛苦提供下截图为您看看呢",
        ]
        for draft in drafts:
            with self.subTest(draft=draft):
                issue = semantic_issue(
                    "intent-mismatch",
                    "草稿只表示正在处理，没有给出最终结论。",
                    "基地迁移了几次",
                    evidence=draft,
                )
                result = copilot.analyze_draft(
                    IssueLLM([issue]),
                    customer_text="基地迁移了几次",
                    draft=draft,
                    history=[],
                    knowledge_hits=[],
                )
                self.assertEqual(result["issues"], [])

    def test_apology_cue_is_not_reported_as_missing_empathy(self):
        draft = "也是理解您的心情的，非常抱歉给您带来困扰。"
        issue = semantic_issue(
            "empathy-missing",
            "共情表达不自然，缺少有效安抚。",
            "我抽了很多次都没有出",
            evidence=draft,
        )
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="我抽了很多次都没有出",
            draft=draft,
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_absolute_reassurance_does_not_escalate_to_overpromise(self):
        draft = "大大放心概率是绝对按照规则显示进行的"
        issue = semantic_issue(
            "overpromise",
            "草稿以绝对作保证，属于未经核实的过度承诺。",
            "你们是不是暗改概率了",
            evidence=draft,
        )
        result = copilot.analyze_draft(
            IssueLLM([issue]),
            customer_text="你们是不是暗改概率了",
            draft=draft,
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

        concrete = semantic_issue(
            "overpromise",
            "草稿承诺一定到账，属于具体结果承诺。",
            "充值什么时候到账",
            evidence="系统已经核实，后续一定到账并补发",
        )
        kept = copilot.analyze_draft(
            IssueLLM([concrete]),
            customer_text="充值什么时候到账",
            draft="系统已经核实，后续一定到账并补发",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(
            [item["rule"] for item in kept["issues"]],
            ["overpromise"],
        )

    def test_closing_courtesy_is_not_intent_mismatch(self):
        result = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "intent-mismatch",
                    "顾客询问忘记密码找回，草稿没有回应。",
                    "忘记密码找回",
                    evidence="大大还有其他问题需要咨询吗，辛苦您给个好评",
                )
            ]),
            customer_text="我忘记密码找回了，怎么处理",
            draft=(
                "大大还有其他问题需要咨询吗，如果没有其他需要咨询的，"
                "很高兴为您服务，辛苦您给个好评，鼓励一下"
            ),
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_progress_reply_about_known_issue_is_not_intent_mismatch(self):
        result = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "intent-mismatch",
                    "草稿没有回应顾客问题。",
                    "闪退卡顿",
                    evidence="宝子这边闪退卡顿问题会尽快修复",
                )
            ]),
            customer_text="我这边一直闪退卡顿",
            draft="宝子这边闪退卡顿问题会尽快修复",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_routine_reply_window_is_not_overpromise(self):
        for draft in (
            "是的大大，在您提交申请后，将在3个工作日内给您邮件回复",
            "宝子，我们会在12月25日前给您回复",
            "这边会在本周五前给您反馈进展",
            "三个工作日内会通知您处理进度",
        ):
            result = copilot.analyze_draft(
                IssueLLM([
                    semantic_issue(
                        "overpromise",
                        "草稿给出了具体回复时限。",
                        "什么时候回复",
                        evidence=draft,
                    )
                ]),
                customer_text="提交申请后什么时候回复我",
                draft=draft,
                history=[],
                knowledge_hits=[],
            )
            self.assertEqual(result["issues"], [], draft)

    def test_incomplete_or_pedantic_wording_is_filtered(self):
        incomplete = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "wording",
                    "草稿表述不清。",
                    "咨询",
                    evidence="您的sh",
                )
            ]),
            customer_text="咨询一下",
            draft="您的sh",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(incomplete["issues"], [])

        pedantic = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "wording",
                    "“已经领取过了之后然后就”重复累赘，语序和搭配不顺，建议精简。",
                    "领取过了",
                    evidence="已经领取过了之后然后就开启下一轮",
                )
            ]),
            customer_text="奖励领取过了吗",
            draft="查询250抽的奖励已经领取过了之后然后就开启下一轮的累计奖励了，并无异常呢",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(pedantic["issues"], [])

    def test_short_or_note_like_draft_is_not_intent_mismatch(self):
        for draft in ("概率", "询问活动时间"):
            result = copilot.analyze_draft(
                IssueLLM([
                    semantic_issue(
                        "intent-mismatch",
                        "草稿没有回答问题。",
                        "活动时间",
                    )
                ]),
                customer_text="活动时间是什么时候",
                draft=draft,
                history=[],
                knowledge_hits=[],
            )
            self.assertEqual(result["issues"], [], draft)

    def test_fragment_note_url_and_echoed_question_are_not_intent_mismatch(self):
        for draft in (
            "玩家反馈军团对垒人数多",
            "能量球显示问题",
            "https://boke.udesk.cn/ticket_sdk/feedback.html?form=41",
            "组队模式为什么领不了首胜奖励？",
        ):
            result = copilot.analyze_draft(
                IssueLLM([
                    semantic_issue(
                        "intent-mismatch",
                        "草稿没有回答问题。",
                        "首胜奖励",
                    )
                ]),
                customer_text="组队模式为什么领不了首胜奖励？",
                draft=draft,
                history=[],
                knowledge_hits=[],
            )
            self.assertEqual(result["issues"], [], draft)

    def test_short_real_answer_and_unrelated_progress_are_still_flagged(self):
        short_answer = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "intent-mismatch",
                    "顾客询问能否退款，草稿只回复“不对”。",
                    "能不能退款",
                    evidence="不对",
                )
            ]),
            customer_text="这个能不能退款",
            draft="不对",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(
            [item["rule"] for item in short_answer["issues"]],
            ["intent-mismatch"],
        )

        unrelated_progress = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "intent-mismatch",
                    "顾客要求退款，草稿只回答闪退卡顿的修复进度。",
                    "我要退款",
                    evidence="关于闪退卡顿问题会尽快修复",
                )
            ]),
            customer_text="这笔充值我要退款",
            draft="关于闪退卡顿问题会尽快修复",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(
            [item["rule"] for item in unrelated_progress["issues"]],
            ["intent-mismatch"],
        )

    def test_empathy_repetition_is_not_duplicate_guidance(self):
        result = copilot.analyze_draft(
            IssueLLM([
                semantic_issue(
                    "duplicate-guidance",
                    "连续堆叠的道歉和共情，没有提出新的处理动作。",
                    "我要退款",
                )
            ]),
            customer_text="我要退款，已经等很久了",
            draft="真的很抱歉，让您有了不好的体验，实在对不起。",
            history=[],
            knowledge_hits=[],
        )
        self.assertEqual(result["issues"], [])

    def test_fact_conflict_ai_level_is_clamped_to_review_level_b(self):
        result = copilot.normalize_qc_issues({
            "issues": [
                {
                    "rule": "fact-conflict",
                    "level": "A",
                    "evidence": "错误断言",
                    "original": "错误断言",
                    "replacement": "",
                    "message": "与顾客陈述冲突",
                    "confidence": 0.95,
                }
            ]
        })
        self.assertEqual(result["issues"][0]["level"], "B")


if __name__ == "__main__":
    unittest.main()
