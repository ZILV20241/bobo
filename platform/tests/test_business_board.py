import unittest

from src.bpo import business_board


def insight(project, name, score=82.0):
    cases = [
        {
            "id": f"{project}:fb-privacy",
            "project": project,
            "category": "玩家信息与隐私",
            "level": "A",
            "finding": "客服查询了其他玩家账号",
            "expected": "只能查询当前进线玩家",
            "occurrences": 2,
            "status": "human_review",
            "assignee": "质检一组",
            "date": "2026-12-12",
        },
        {
            "id": f"{project}:fb-promise",
            "project": project,
            "category": "承诺与时效",
            "level": "B",
            "finding": "客服使用应该可以等模糊表达",
            "expected": "说明当前动作和明确时效",
            "occurrences": 1,
            "status": "ai_triage",
            "assignee": "",
            "date": "2026-12-11",
        },
        {
            "id": f"{project}:fb-closed",
            "project": project,
            "category": "服务态度与表达",
            "level": "C",
            "finding": "回复生硬",
            "expected": "使用自然礼貌表达",
            "occurrences": 1,
            "status": "closed",
            "assignee": "客服主管",
            "date": "2026-12-10",
        },
    ]
    return {
        "project": project,
        "project_name": name,
        "quality": {
            "sessions": 100,
            "avg_score": score,
            "pass_rate": 0.7,
        },
        "open_followups": 2,
        "cases": cases,
        "rule_drafts": [
            {"id": f"{project}:rule", "name": "禁止代查其他玩家", "status": "待审批"}
        ],
    }


def monitor(name):
    return {
        "totals": {"events": 4, "issues": 5, "typos": 1, "agents": 3},
        "by_level": [{"level": "A", "count": 1}, {"level": "B", "count": 2}],
        "by_issue": [{"name": "模糊时效", "count": 3}],
        "recent": [
            {
                "received_at": "2026-12-12T18:00:00+08:00",
                "agent": "张三",
                "project": name,
                "draft_excerpt": "应该可以",
                "issues": [{"level": "B", "name": "模糊时效"}],
            }
        ],
    }


class BusinessBoardTests(unittest.TestCase):
    def test_summary_prioritizes_business_risk_and_open_cases(self):
        projects = {
            "egg_duck": {"name": "超能下蛋鸭"},
            "speed_rush": {"name": "一路狂飙"},
        }
        result = business_board.build_summary(
            project_id="all",
            days=30,
            project_insights={
                "egg_duck": insight("egg_duck", "超能下蛋鸭", 80),
                "speed_rush": insight("speed_rush", "一路狂飙", 90),
            },
            monitor_by_project={
                "egg_duck": monitor("超能下蛋鸭"),
                "speed_rush": monitor("一路狂飙"),
            },
            projects=projects,
        )

        self.assertEqual(result["totals"]["quality_sessions"], 200)
        self.assertEqual(result["totals"]["avg_score"], 85.0)
        self.assertEqual(result["totals"]["open_cases"], 4)
        self.assertEqual(result["totals"]["redline_cases"], 2)
        self.assertEqual(result["totals"]["recurrence_cases"], 2)
        self.assertEqual(result["totals"]["monitor_issues"], 10)
        self.assertEqual(result["priority_queue"][0]["level"], "A")
        privacy = next(item for item in result["risk_lanes"] if item["id"] == "privacy")
        self.assertEqual(privacy["open"], 2)
        self.assertEqual(privacy["redline"], 2)
        self.assertEqual(len(result["projects"]), 2)


if __name__ == "__main__":
    unittest.main()
