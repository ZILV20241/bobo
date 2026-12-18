"""Business-focused quality dashboard aggregation."""
from __future__ import annotations

from collections import Counter
from datetime import datetime

from .qa_workflow import STATUS_LABELS


LEVEL_ORDER = {"A": 0, "B": 1, "C": 2}
STATUS_ORDER = {
    "ai_triage": 0,
    "human_review": 1,
    "client_confirmed": 2,
    "appeal": 3,
    "closed": 4,
}

RISK_LANES = (
    {
        "id": "privacy",
        "title": "玩家隐私与异号查询",
        "owner_hint": "客服管理、合规",
        "keywords": ("玩家信息", "隐私", "其他玩家", "异号", "代查", "泄露"),
    },
    {
        "id": "account",
        "title": "账号、ID 与充值数据准确性",
        "owner_hint": "客服管理、数据运营",
        "keywords": ("账号", "ID", "数据准确", "累充", "礼包", "充值"),
    },
    {
        "id": "project",
        "title": "项目、截图与证据串单",
        "owner_hint": "质检、项目接口人",
        "keywords": ("项目与证据", "项目", "截图", "串单", "证据", "表格版本"),
    },
    {
        "id": "promise",
        "title": "结果承诺与时效口径",
        "owner_hint": "项目负责人、客服管理",
        "keywords": ("承诺", "时效", "应该", "好像", "大概", "保证", "百分百"),
    },
    {
        "id": "service",
        "title": "服务态度、安抚与自然表达",
        "owner_hint": "客服主管、培训",
        "keywords": ("服务态度", "表达", "安抚", "生硬", "敷衍", "敬语"),
    },
    {
        "id": "closure",
        "title": "反馈登记与回访闭环",
        "owner_hint": "客服主管",
        "keywords": ("反馈闭环", "回访", "待办", "登记", "核实"),
    },
    {
        "id": "workflow",
        "title": "表格、分类与满意度流程",
        "owner_hint": "流程管理、质检",
        "keywords": ("流程规范", "满意度", "邀评", "分类", "对接表"),
    },
    {
        "id": "capability",
        "title": "培训与业务熟练度",
        "owner_hint": "培训、客服管理",
        "keywords": ("培训", "业务熟练", "实操", "玩法", "数数"),
    },
)


def _case_text(case: dict) -> str:
    return " ".join(
        str(case.get(key) or "")
        for key in ("category", "finding", "qa_signal", "expected", "corrective_action")
    )


def _lane_for_case(case: dict) -> str:
    text = _case_text(case)
    for lane in RISK_LANES:
        if any(keyword in text for keyword in lane["keywords"]):
            return lane["id"]
    return "service"


def _case_priority(case: dict) -> tuple:
    level = case.get("final_level") or case.get("level") or "C"
    return (
        LEVEL_ORDER.get(level, 3),
        STATUS_ORDER.get(case.get("status"), 9),
        -int(case.get("occurrences") or 1),
        str(case.get("date") or ""),
    )


def build_summary(
    project_id: str,
    days: int,
    project_insights: dict[str, dict],
    monitor_by_project: dict[str, dict],
    projects: dict[str, dict],
) -> dict:
    selected = list(project_insights)
    all_cases = [
        case
        for insight in project_insights.values()
        for case in insight.get("cases") or []
    ]
    open_cases = [case for case in all_cases if case.get("status") != "closed"]
    redline_cases = [
        case
        for case in open_cases
        if (case.get("final_level") or case.get("level")) == "A"
    ]
    repeated_cases = [
        case for case in open_cases if int(case.get("occurrences") or 1) > 1
    ]
    status_counts = Counter(case.get("status") for case in all_cases)
    monitor_totals = {
        "events": sum(item.get("totals", {}).get("events", 0) for item in monitor_by_project.values()),
        "issues": sum(item.get("totals", {}).get("issues", 0) for item in monitor_by_project.values()),
        "typos": sum(item.get("totals", {}).get("typos", 0) for item in monitor_by_project.values()),
        "agents": sum(item.get("totals", {}).get("agents", 0) for item in monitor_by_project.values()),
    }
    monitor_levels = Counter()
    for item in monitor_by_project.values():
        for level in item.get("by_level") or []:
            monitor_levels[level.get("level") or "C"] += int(level.get("count") or 0)

    project_cards = []
    for pid, insight in project_insights.items():
        cfg = projects.get(pid, {})
        cases = insight.get("cases") or []
        monitor = monitor_by_project.get(pid) or {}
        monitor_levels_by_project = {
            item.get("level"): int(item.get("count") or 0)
            for item in monitor.get("by_level") or []
        }
        project_cards.append({
            "id": pid,
            "name": cfg.get("name") or insight.get("project_name") or pid,
            "quality": insight.get("quality") or {},
            "case_total": len(cases),
            "open_cases": sum(case.get("status") != "closed" for case in cases),
            "redline_cases": sum(
                case.get("status") != "closed"
                and (case.get("final_level") or case.get("level")) == "A"
                for case in cases
            ),
            "recurrence_cases": sum(
                case.get("status") != "closed"
                and int(case.get("occurrences") or 1) > 1
                for case in cases
            ),
            "open_followups": insight.get("open_followups", 0),
            "monitor_issues": (monitor.get("totals") or {}).get("issues", 0),
            "monitor_a": monitor_levels_by_project.get("A", 0),
        })

    lanes = []
    for lane in RISK_LANES:
        matching = [
            case for case in all_cases if _lane_for_case(case) == lane["id"]
        ]
        matching_open = [case for case in matching if case.get("status") != "closed"]
        top = sorted(matching_open or matching, key=_case_priority)[:1]
        lanes.append({
            "id": lane["id"],
            "title": lane["title"],
            "owner_hint": lane["owner_hint"],
            "total": len(matching),
            "open": len(matching_open),
            "redline": sum(
                (case.get("final_level") or case.get("level")) == "A"
                for case in matching_open
            ),
            "recurrence": sum(
                int(case.get("occurrences") or 1) > 1 for case in matching_open
            ),
            "top_case": ({
                "id": top[0].get("id"),
                "project": projects.get(top[0].get("project"), {}).get("name")
                or top[0].get("project"),
                "finding": top[0].get("finding"),
            } if top else None),
        })

    priority_queue = []
    for case in sorted(open_cases, key=_case_priority)[:16]:
        priority_queue.append({
            "id": case.get("id"),
            "project": projects.get(case.get("project"), {}).get("name")
            or case.get("project"),
            "category": case.get("category"),
            "level": case.get("final_level") or case.get("level"),
            "finding": case.get("finding"),
            "expected": case.get("expected"),
            "occurrences": int(case.get("occurrences") or 1),
            "status": case.get("status"),
            "status_label": STATUS_LABELS.get(case.get("status"), case.get("status")),
            "assignee": case.get("assignee") or "待分配",
            "date": case.get("date"),
        })

    recent = []
    for pid, monitor in monitor_by_project.items():
        for event in monitor.get("recent") or []:
            item = dict(event)
            item["project_name"] = projects.get(pid, {}).get("name") or pid
            recent.append(item)
    recent.sort(key=lambda item: str(item.get("received_at") or ""), reverse=True)

    merged_issue_counts = Counter()
    monitor_clusters = []
    for monitor in monitor_by_project.values():
        for item in monitor.get("by_issue") or []:
            merged_issue_counts[item.get("name") or "其他"] += int(item.get("count") or 0)
        monitor_clusters.extend(monitor.get("clusters") or [])
    monitor_clusters.sort(
        key=lambda item: (
            -int(item.get("count") or 0),
            str(item.get("project") or ""),
            str(item.get("issue_name") or ""),
        )
    )

    rule_drafts = [
        draft
        for insight in project_insights.values()
        for draft in insight.get("rule_drafts") or []
    ]
    rule_drafts.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)

    quality_sessions = sum(
        int((insight.get("quality") or {}).get("sessions") or 0)
        for insight in project_insights.values()
    )
    weighted_score = sum(
        float((insight.get("quality") or {}).get("avg_score") or 0)
        * int((insight.get("quality") or {}).get("sessions") or 0)
        for insight in project_insights.values()
    )
    weighted_pass = sum(
        float((insight.get("quality") or {}).get("pass_rate") or 0)
        * int((insight.get("quality") or {}).get("sessions") or 0)
        for insight in project_insights.values()
    )
    return {
        "ok": True,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope_notes": {
            "cases": "历史甲方反馈与人工建立的整改台账，不代表今日实时质检问题；实时问题请看 monitor。",
            "monitor": "近 N 天插件实时质检事件。",
        },
        "project": project_id,
        "days": days,
        "projects": project_cards,
        "totals": {
            "quality_sessions": quality_sessions,
            "avg_score": round(weighted_score / max(1, quality_sessions), 1),
            "pass_rate": round(weighted_pass / max(1, quality_sessions), 3),
            "cases": len(all_cases),
            "open_cases": len(open_cases),
            "redline_cases": len(redline_cases),
            "recurrence_cases": len(repeated_cases),
            "open_followups": sum(
                int(insight.get("open_followups") or 0)
                for insight in project_insights.values()
            ),
            "monitor_events": monitor_totals["events"],
            "monitor_issues": monitor_totals["issues"],
            "monitor_typos": monitor_totals["typos"],
            "monitor_a": monitor_levels.get("A", 0),
        },
        "status_counts": {
            key: status_counts.get(key, 0) for key in STATUS_LABELS
        },
        "risk_lanes": lanes,
        "priority_queue": priority_queue,
        "monitor": {
            "totals": monitor_totals,
            "levels": {level: monitor_levels.get(level, 0) for level in ("A", "B", "C")},
            "by_issue": [
                {"name": name, "count": count}
                for name, count in merged_issue_counts.most_common(12)
            ],
            "clusters": monitor_clusters[:12],
            "recent": recent[:20],
        },
        "rule_drafts": rule_drafts[:12],
        "selected_projects": selected,
    }
