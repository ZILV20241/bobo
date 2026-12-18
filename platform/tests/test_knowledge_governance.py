import unittest
from datetime import datetime, timedelta

from src.bpo import knowledge
from src.bpo.kb import KnowledgeBase


class KnowledgeGovernanceTest(unittest.TestCase):
    def test_expired_and_future_entries_are_not_answerable(self):
        now = datetime.now(knowledge.CST)
        expired = knowledge.normalize_entry(
            {
                "id": "expired",
                "q": "旧活动",
                "a": "旧口径",
                "status": "confirmed",
                "visibility": "public",
                "expires_at": (now - timedelta(hours=1)).isoformat(),
            }
        )
        future = knowledge.normalize_entry(
            {
                "id": "future",
                "q": "新活动",
                "a": "尚未生效",
                "status": "confirmed",
                "visibility": "public",
                "effective_at": (now + timedelta(hours=1)).isoformat(),
            }
        )
        self.assertEqual(expired["governance_state"], "expired")
        self.assertFalse(expired["answer_eligible"])
        self.assertFalse(expired["searchable"])
        self.assertEqual(future["governance_state"], "not_yet_effective")
        self.assertFalse(future["searchable"])

    def test_latest_confirmed_entry_wins_conflict_key(self):
        now = datetime.now(knowledge.CST)
        old = knowledge.normalize_entry(
            {
                "id": "old-rule",
                "scope": "l2",
                "intent": "recharge",
                "q": "补偿多久到账",
                "a": "旧口径 7 天",
                "status": "confirmed",
                "visibility": "public",
                "conflict_key": "egg-recharge-compensation",
                "version": 1,
                "updated_at": (now - timedelta(days=2)).isoformat(),
            }
        )
        new = knowledge.normalize_entry(
            {
                "id": "new-rule",
                "scope": "l2",
                "intent": "recharge",
                "q": "补偿多久到账",
                "a": "新口径 48 小时",
                "status": "confirmed",
                "visibility": "public",
                "conflict_key": "egg-recharge-compensation",
                "version": 2,
                "updated_at": now.isoformat(),
            }
        )
        resolved = {item["id"]: item for item in knowledge.resolve_conflicts([old, new])}
        self.assertEqual(resolved["new-rule"]["governance_state"], "active")
        self.assertTrue(resolved["new-rule"]["answer_eligible"])
        self.assertEqual(resolved["old-rule"]["governance_state"], "superseded")
        self.assertEqual(resolved["old-rule"]["superseded_by"], "new-rule")
        self.assertFalse(resolved["old-rule"]["searchable"])

    def test_learning_candidate_requires_resolved_satisfied_no_repeat_and_qa(self):
        good = {
            "project": "egg_duck",
            "session_id": "s-1",
            "intent": "recharge",
            "question": "累充奖励在哪里领？",
            "answer": "请到游戏内活动中心查看已确认口径。",
            "resolved": True,
            "satisfaction": "满意",
            "repeat_count": 0,
            "qa_confirmed": True,
        }
        self.assertEqual(knowledge.learning_eligibility(good), (True, []))
        candidate = knowledge.learning_candidate(good)
        self.assertEqual(candidate["status"], "draft")
        self.assertEqual(candidate["visibility"], "internal")
        self.assertEqual(candidate["owner"], "待主管确认")
        for field, value in (
            ("resolved", False),
            ("satisfaction", "未评价"),
            ("repeat_count", 1),
            ("qa_confirmed", False),
        ):
            bad = {**good, field: value}
            eligible, reasons = knowledge.learning_eligibility(bad)
            self.assertFalse(eligible)
            self.assertTrue(reasons)
            self.assertIsNone(knowledge.learning_candidate(bad))


if __name__ == "__main__":
    unittest.main()
