"""Daily frontline brief derived from real buyer voice and approved knowledge."""
from __future__ import annotations

from datetime import date, datetime

from . import config, customer_voice, kb, knowledge


PROJECT_IDS = {"all": "all", "egg_duck": "egg_duck", "speed_rush": "speed_rush"}


def _approved_answer(project_id: str, issue_title: str, signal: str) -> dict | None:
    if project_id not in {"egg_duck", "speed_rush"}:
        return None
    try:
        cfg = config.load_project(project_id)
        hits = kb.KnowledgeBase().load_for_project(cfg).search(
            f"{issue_title} {signal} 买家 怎么处理 标准口径",
            top_k=3,
        )
    except Exception:  # noqa: BLE001
        return None
    for hit in hits:
        if not hit.get("answer_eligible"):
            continue
        entry = knowledge.normalize_entry(hit)
        if not entry.get("answer_eligible"):
            continue
        source_name = str(
            (entry.get("source") or {}).get("name") or ""
        ).strip()
        if not source_name or source_name in {
            "未标注来源",
            "未知",
            "unknown",
            "-",
            "—",
        }:
            # A bare knowledge entry without a traceable owner, document or
            # confirmed chat is a draft hint, not an approved frontline answer.
            continue
        return {
            "id": entry["id"],
            "question": entry["q"],
            "answer": entry["a"][:360],
            "source": source_name,
            "updated_at": entry.get("updated_at") or "",
            "effective_at": entry.get("effective_at") or "",
        }
    return None


def build_frontline_brief(
    day_value: str | None = None,
    project: str = "all",
) -> dict:
    project_id = PROJECT_IDS.get(project, "all")
    target_day = str(day_value or date.today().isoformat())
    report = customer_voice.report(
        "day", project_id, "client", target_day, target_day
    )
    issues = list(report.get("issues") or [])
    # "最集中" means actual buyer volume first; priority only breaks ties.
    issues.sort(
        key=lambda item: (
            -int(item.get("sessions") or 0),
            {"P1": 0, "P2": 1, "P3": 2}.get(item.get("priority"), 9),
        )
    )
    top = []
    seen = set()
    for issue in issues:
        key = (issue.get("project"), issue.get("title"))
        if key in seen:
            continue
        seen.add(key)
        approved = _approved_answer(
            str(issue.get("project") or ""),
            str(issue.get("title") or ""),
            str(issue.get("signal") or ""),
        )
        top.append(
            {
                "project": issue.get("project"),
                "project_name": issue.get("project_name"),
                "title": issue.get("title"),
                "sessions": int(issue.get("sessions") or 0),
                "share": issue.get("share"),
                "priority": issue.get("priority"),
                "signal": issue.get("signal") or "",
                "action": issue.get("action") or "",
                "approved_answer": approved,
                "answer_status": "approved" if approved else "verify_first",
            }
        )
        if len(top) >= 3:
            break
    return {
        "ok": True,
        "date": target_day,
        "project": project_id,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": "当日真实买家反馈；不含内部质检告警与系统误报",
        "top_issues": top,
        "frontline_rules": [
            "知识库没有已确认口径时，先核实，不自行承诺金额、时效、补偿或资格。",
            "客户已经说明或资料中已有的信息，不重复索要。",
            "涉及集中故障或高风险情绪时，按项目流程升级组长、项目或技术专员协同。",
        ],
    }
