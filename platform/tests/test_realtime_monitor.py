import os
import tempfile
import unittest
import json

from src.bpo.realtime_monitor import RealtimeMonitor


class RealtimeMonitorTest(unittest.TestCase):
    def test_records_typos_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            payload = {
                "client_event_id": "fixed-event-1",
                "agent": "张三",
                "agent_id": "u-1",
                "platform": "udesk",
                "project": "超能下蛋鸭",
                "page_path": "/entry/im",
                "message_state": "sent",
                "draft": "您可以从试练之塔进入，联系 13800138000 或 test@example.com，账号 123456789。",
                "issues": [
                    {
                        "id": "typo:试练之塔",
                        "name": "产品术语错写",
                        "category": "错别字",
                        "level": "C",
                        "action": "suggest",
                        "evidence": "试练之塔",
                        "replacement": "试炼之塔",
                    },
                    {
                        "id": "forbidden:返利",
                        "name": "承诺返利",
                        "category": "红线",
                        "level": "A",
                        "action": "block",
                        "evidence": "返利",
                    },
                ],
            }
            first = monitor.record(payload)
            duplicate = monitor.record(payload)
            summary = monitor.summary(days=7)

            self.assertTrue(first["recorded"])
            self.assertFalse(duplicate["recorded"])
            self.assertEqual(duplicate["reason"], "duplicate")
            self.assertEqual(summary["totals"]["events"], 1)
            self.assertEqual(summary["totals"]["issues"], 2)
            self.assertEqual(summary["totals"]["typos"], 1)
            self.assertEqual(summary["totals"]["other_issues"], 1)
            self.assertEqual(summary["totals"]["agents"], 1)
            self.assertEqual(summary["recent"][0]["agent"], "张三")
            self.assertEqual(summary["recent"][0]["issues"][0]["kind"], "typo")
            self.assertNotIn("13800138000", summary["recent"][0]["draft_excerpt"])
            self.assertNotIn("test@example.com", summary["recent"][0]["draft_excerpt"])
            self.assertNotIn("123456789", summary["recent"][0]["draft_excerpt"])

    def test_ignores_empty_issue_list_and_validates_platform(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            ignored = monitor.record(
                {"platform": "qiyu", "agent": "李四", "issues": []}
            )
            self.assertFalse(ignored["recorded"])
            draft = monitor.record(
                {
                    "platform": "qiyu",
                    "agent": "李四",
                    "message_state": "draft",
                    "issues": [{"id": "x", "level": "C"}],
                }
            )
            self.assertFalse(draft["recorded"])
            self.assertEqual(draft["reason"], "draft_not_reported")
            with self.assertRaises(ValueError):
                monitor.record(
                    {
                        "platform": "unknown",
                        "agent": "李四",
                        "issues": [{"id": "x", "level": "C"}],
                    }
                )

    def test_draft_findings_are_written_to_a_separate_stream(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sent_path = os.path.join(temp_dir, "realtime_monitor.jsonl")
            draft_path = os.path.join(temp_dir, "draft_qc_events.jsonl")
            monitor = RealtimeMonitor(sent_path, draft_path)
            base = {
                "platform": "udesk",
                "agent": "张三",
                "agent_id": "u-1",
                "project": "超能下蛋鸭",
                "conversation_key": "hist-a",
                "page_path": "/entry/im",
                "draft": "你好",
                "issues": [
                    {
                        "id": "copilot:intent-mismatch:0",
                        "name": "未正确定位问题",
                        "category": "语义分析",
                        "level": "B",
                        "action": "confirm",
                        "evidence": "你好",
                    }
                ],
            }
            draft = monitor.record_draft(base)
            self.assertTrue(draft["recorded"])
            self.assertTrue(os.path.exists(draft_path))
            self.assertFalse(os.path.exists(sent_path))
            with open(draft_path, encoding="utf-8") as handle:
                draft_rows = [
                    json.loads(line) for line in handle if line.strip()
                ]
            self.assertEqual(len(draft_rows), 1)
            self.assertEqual(draft_rows[0]["message_state"], "draft")
            self.assertEqual(monitor.summary(days=7)["totals"]["events"], 0)

            sent = monitor.record({**base, "message_state": "sent"})
            self.assertTrue(sent["recorded"])
            self.assertTrue(os.path.exists(sent_path))
            with open(sent_path, encoding="utf-8") as handle:
                self.assertEqual(
                    len([line for line in handle if line.strip()]),
                    1,
                )
            with open(draft_path, encoding="utf-8") as handle:
                self.assertEqual(
                    len([line for line in handle if line.strip()]),
                    1,
                )

    def test_same_agent_and_draft_are_one_case_even_when_issue_type_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            base = {
                "agent": "陈坤明",
                "agent_id": "agent-1",
                "platform": "udesk",
                "project": "自动（未识别）",
                "conversation_key": "ctx-a",
                "page_path": "/entry/im",
                "message_state": "sent",
                "draft": "你好",
                "issues": [
                    {
                        "id": "copilot:intent-mismatch:0",
                        "name": "未正确定位问题",
                        "category": "语义分析",
                        "level": "B",
                        "action": "confirm",
                        "evidence": "你好",
                        "message": "草稿仅重复问候。",
                    }
                ],
            }
            first = monitor.record({**base, "client_event_id": "event-a"})
            changed_message = {
                **base,
                "client_event_id": "event-b",
                "issues": [
                    {
                        **base["issues"][0],
                        "id": "copilot:wording:0",
                        "name": "表述不清",
                        "level": "C",
                        "message": "模型换了一种说法，但问题类型和草稿完全相同。",
                    }
                ],
            }
            duplicate = monitor.record(changed_message)
            summary = monitor.summary(days=7)

            self.assertTrue(first["recorded"])
            self.assertFalse(duplicate["recorded"])
            self.assertEqual(duplicate["reason"], "duplicate_signature")
            self.assertEqual(summary["totals"]["events"], 1)

    def test_same_draft_in_different_conversations_is_not_suppressed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            base = {
                "agent": "陈坤明",
                "agent_id": "agent-1",
                "platform": "udesk",
                "project": "自动（未识别）",
                "page_path": "/entry/im",
                "message_state": "sent",
                "draft": "返利",
                "issues": [
                    {
                        "id": "forbidden:返利",
                        "name": "禁用词",
                        "category": "禁用词/极限词",
                        "level": "A",
                        "action": "block",
                        "evidence": "返利",
                    }
                ],
            }
            first = monitor.record(
                {
                    **base,
                    "client_event_id": "conversation-a",
                    "conversation_key": "ctx-a",
                }
            )
            second = monitor.record(
                {
                    **base,
                    "client_event_id": "conversation-b",
                    "conversation_key": "ctx-b",
                }
            )
            summary = monitor.summary(days=7)

            self.assertTrue(first["recorded"])
            self.assertTrue(second["recorded"])
            self.assertEqual(summary["totals"]["events"], 2)

    def test_identical_sent_messages_are_counted_as_separate_occurrences(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            base = {
                "agent": "张三",
                "agent_id": "agent-1",
                "platform": "udesk",
                "project": "超能下蛋鸭",
                "conversation_key": "ctx-repeat",
                "page_path": "/entry/im",
                "message_state": "sent",
                "draft": "请您耐心等待处理结果",
                "issues": [
                    {
                        "id": "repeat:multiple",
                        "name": "重复话术",
                        "category": "个性服务缺失",
                        "level": "B",
                        "evidence": "请您耐心等待处理结果",
                        "message": "相同话术已多次出现。",
                    }
                ],
            }
            first = monitor.record(
                {
                    **base,
                    "client_event_id": "sent-repeat-1",
                    "sent_occurrence": 1,
                }
            )
            second = monitor.record(
                {
                    **base,
                    "client_event_id": "sent-repeat-2",
                    "sent_occurrence": 2,
                }
            )
            self.assertTrue(first["recorded"])
            self.assertTrue(second["recorded"])
            self.assertEqual(first["event"]["message_state"], "sent")
            self.assertEqual(second["event"]["sent_occurrence"], 2)

    def test_agent_and_level_filters(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            for agent, level in (("张三", "A"), ("李四", "C")):
                monitor.record(
                    {
                        "client_event_id": agent,
                        "agent": agent,
                        "platform": "qiyu",
                        "message_state": "sent",
                        "draft": "测试草稿",
                        "issues": [
                            {
                                "id": "error",
                                "name": "测试错误",
                                "category": "表达",
                                "level": level,
                            }
                        ],
                    }
                )
            agent_summary = monitor.summary(agent="李四")
            level_summary = monitor.summary(level="A")
            self.assertEqual(agent_summary["totals"]["events"], 1)
            self.assertEqual(agent_summary["all_agents"], ["张三", "李四"])
            self.assertEqual(level_summary["totals"]["events"], 1)
            self.assertEqual(level_summary["recent"][0]["agent"], "张三")
            project_summary = monitor.summary(project="超能下蛋鸭")
            self.assertEqual(project_summary["totals"]["events"], 0)

    def test_agent_quality_findings_never_trigger_buyer_cluster_alerts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            monitor = RealtimeMonitor(os.path.join(temp_dir, "monitor.jsonl"))
            alerts = []
            for index in range(4):
                result = monitor.record(
                    {
                        "client_event_id": f"cluster-event-{index}",
                        "agent": f"坐席{index + 1}",
                        "agent_id": f"agent-{index + 1}",
                        "platform": "udesk",
                        "project": "超能下蛋鸭",
                        "conversation_key": f"conversation-{index + 1}",
                        "message_state": "sent",
                        "draft": f"不同草稿 {index + 1} 应该可以处理",
                        "issues": [
                            {
                                "id": "vague-time",
                                "name": "模糊时效",
                                "category": "承诺与时效",
                                "level": "B",
                                "evidence": "应该可以",
                            }
                        ],
                    }
                )
                self.assertTrue(result["recorded"])
                self.assertEqual(result.get("cluster_alerts"), [])
                alerts.extend(result.get("cluster_alerts") or [])

            self.assertEqual(alerts, [])
            summary = monitor.summary(days=1)
            self.assertEqual(summary["clusters"][0]["count"], 4)
            self.assertEqual(summary["clusters"][0]["issue_name"], "模糊时效")

    def test_historic_draft_rows_do_not_trigger_sent_message_cluster_alert(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "monitor.jsonl")
            base = {
                "agent": "张三",
                "agent_id": "agent-1",
                "platform": "udesk",
                "project": "超能下蛋鸭",
                "page_path": "/entry/im",
                "draft": "应该可以到账",
                "issues": [
                    {
                        "id": "vague-time",
                        "name": "模糊时效",
                        "category": "承诺与时效",
                        "level": "B",
                        "evidence": "应该可以",
                    }
                ],
            }
            with open(path, "w", encoding="utf-8") as handle:
                for index in range(2):
                    handle.write(
                        json.dumps(
                            {
                                **base,
                                "id": f"legacy-{index}",
                                "client_event_id": f"legacy-{index}",
                                "received_at": "2026-12-14T10:00:00+08:00",
                                "date": "2026-12-14",
                                "draft_excerpt": base["draft"],
                                "counts": {"A": 0, "B": 1, "C": 0},
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
            monitor = RealtimeMonitor(path)
            sent = monitor.record(
                {
                    **base,
                    "client_event_id": "sent-1",
                    "conversation_key": "sent-conv-1",
                    "message_state": "sent",
                    "sent_occurrence": 1,
                }
            )
            self.assertTrue(sent["recorded"])
            self.assertEqual(sent["cluster_alerts"], [])


if __name__ == "__main__":
    unittest.main()
