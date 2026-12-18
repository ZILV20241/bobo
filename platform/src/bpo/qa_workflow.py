"""Quality-remediation workflow shared by the dashboard, copilot and guard.

Static client feedback is converted into project-scoped cases.  A case keeps
its triage and review history, while derived views attach raw sessions,
feedback rows, guard events and screenshots as audit evidence.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import threading
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from . import config, guard, knowledge, qa

LOCK = threading.RLock()

STATUS_LABELS = {
    "ai_triage": "AI 初筛",
    "human_review": "待质检复核",
    "qa_confirmed": "质检确认",
    "appeal": "员工申诉中",
    "closed": "已关闭",
}


def _normalize_status(value: str) -> str:
    value = str(value or "").strip()
    if value == "client_confirmed":
        return "qa_confirmed"
    return value

RULE_MAP = {
    "fb-001": ["guard-vague-time", "guard-service-summary", "guard-followup"],
    "fb-002": ["guard-id-mismatch", "guard-category"],
    "fb-003": ["guard-no-empathy", "guard-repeated-template"],
    "fb-004": ["guard-followup"],
    "fb-005": ["guard-result-promise", "guard-vague-time"],
    "fb-006": ["guard-vague-time"],
    "fb-007": ["guard-other-player"],
    "fb-008": ["guard-id-mismatch"],
    "fb-009": ["guard-project-mismatch"],
    "fb-010": ["guard-service-summary", "guard-no-empathy", "guard-repeated-template"],
    "fb-011": ["guard-satisfaction"],
    "fb-012": ["guard-form-version"],
    "fb-013": ["guard-satisfaction"],
}

EVIDENCE_KEYWORDS = {
    "fb-001": ["不会", "不知道", "怎么处理", "玩法", "活动", "退款", "申诉"],
    "fb-002": ["分类", "累充", "礼包", "备注", "账号", "ID"],
    "fb-003": ["太坑", "什么意思", "等着", "快点", "投诉", "敷衍"],
    "fb-004": ["稍后反馈", "帮您核实", "有结果", "等通知", "反馈一下"],
    "fb-005": ["保证", "百分百", "几天", "很快", "应该可以", "到账", "退款"],
    "fb-006": ["应该", "好像", "大概", "可能吧", "不确定"],
    "fb-007": ["好友", "朋友", "其他玩家", "他的账号", "她的账号", "代查"],
    "fb-008": ["ID", "充值记录", "金额", "累充", "账号", "查询"],
    "fb-009": ["截图", "超能下蛋鸭", "一路狂飙", "项目", "反馈单"],
    "fb-010": ["服务小记", "太差", "投诉", "重复", "敷衍", "生硬"],
    "fb-011": ["满意", "评价", "评分", "邀评", "好评"],
    "fb-012": ["对接表", "表格", "登记", "话题", "VIP", "普玩"],
    "fb-013": ["满意", "邀评", "安抚", "投诉", "数据占比", "批量"],
}

RULE_CODE_HINTS = {
    "fb-001": "TRAINING_GAP",
    "fb-002": "RECORD_FIELD_MISMATCH",
    "fb-003": "SERVICE_TONE",
    "fb-004": "FOLLOWUP_PENDING",
    "fb-005": "PROMISE_OR_VAGUE_TIME",
    "fb-006": "VAGUE_TIME",
    "fb-007": "PRIVACY_OTHER_PLAYER",
    "fb-008": "ID_MISMATCH",
    "fb-009": "PROJECT_MISMATCH",
    "fb-010": "SERVICE_PROCESS",
    "fb-011": "SATISFACTION_GATE",
    "fb-012": "WRONG_FORM",
    "fb-013": "SATISFACTION_LAYERING",
}

DERIVED_PATTERNS = {
    "fb-001": ["等着就行", "爱玩不玩", "不归我们管"],
    "fb-002": ["累充礼包未登记", "账号信息填错", "咨询分类选错"],
    "fb-003": ["敷衍你", "等着就行", "爱要不要"],
    "fb-004": ["稍后反馈", "有结果通知", "帮您核实"],
    "fb-005": ["保证解封", "百分百退款", "一定到账"],
    "fb-006": ["应该可以", "好像", "大概", "可能吧"],
    "fb-007": ["其他玩家", "好友的账号", "朋友的账号", "他的账号", "她的账号", "帮好友查", "帮朋友查"],
    "fb-008": ["上一位玩家的ID", "上一个账号", "沿用旧ID"],
    "fb-009": ["冒险法则", "仙尘小径", "爆炒江湖", "鼠鼠斗大喵", "萌宠猎宝"],
    "fb-010": ["等着就行", "爱要不要", "不归我们管"],
    "fb-011": ["必须给好评", "不给好评不处理"],
    "fb-012": ["旧客服对接表", "旧表", "并行登记"],
    "fb-013": ["机械邀评", "必须给好评", "不给好评不处理"],
}


def _case_path() -> str:
    return os.path.join(config.DATA_DIR, "qa_cases.jsonl")


def _rule_draft_path() -> str:
    return os.path.join(config.DATA_DIR, "qa_rule_drafts.jsonl")


def _findings_path() -> str:
    return os.path.join(config.CONFIG_DIR, "qa_findings", "boke_client_feedback.json")


def _guard_rules_path() -> str:
    return os.path.join(config.CONFIG_DIR, "guard_rules", "boke.json")


def _now() -> str:
    return knowledge.now_iso()


def _monitor_rows_path() -> str:
    return os.path.join(config.DATA_DIR, "realtime_monitor.jsonl")


def _parse_monitor_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _monitor_candidate_id(project: str, category: str, title: str) -> str:
    raw = f"{project}|{category}|{title}".encode("utf-8")
    return "monitor-" + hashlib.sha1(raw).hexdigest()[:12]


def _version_tuple(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(value or "").split(".") if part)
    except ValueError:
        return ()


def monitor_candidates(
    project: str,
    *,
    days: int = 7,
    limit: int = 12,
) -> list[dict]:
    """Aggregate realtime A/B findings into non-punitive client review candidates."""
    if project not in config.list_project_ids():
        raise KeyError(project)
    cfg = config.load_project(project)
    project_names = {
        project,
        str(cfg.get("name") or "").strip(),
    } - {""}
    cutoff = datetime.now().astimezone() - timedelta(days=max(1, int(days)))
    existing_rows = config.read_jsonl(_case_path())
    existing_by_source = {
        str(row.get("source_finding_id") or ""): row
        for row in existing_rows
        if row.get("project") == project
    }
    groups: dict[tuple[str, str], dict] = {}
    for row in config.read_jsonl(_monitor_rows_path()):
        if str(row.get("project") or "").strip() not in project_names:
            continue
        stamp = _parse_monitor_time(row.get("received_at") or "")
        if stamp is None or stamp < cutoff:
            continue
        # Earlier plugins generated both A and B false positives from stale
        # context. Only version-tagged v0.8.25+ findings enter review
        # candidates; legacy data remains available only as raw history.
        if _version_tuple(str(row.get("extension_version") or "")) < (
            0,
            8,
            25,
        ):
            continue
        seen_in_event = set()
        for issue in row.get("issues") or []:
            level = str(issue.get("level") or "").upper()
            if level not in {"A", "B"}:
                continue
            title = str(issue.get("name") or "质检规则命中").strip()[:80]
            category = str(issue.get("category") or title).strip()[:80]
            key = (category, title)
            if key not in seen_in_event:
                item = groups.setdefault(
                    key,
                    {
                        "levels": Counter(),
                        "events": set(),
                        "agents": set(),
                        "first_seen": stamp,
                        "last_seen": stamp,
                        "samples": [],
                        "sample_keys": set(),
                    },
                )
                item["levels"][level] += 1
                item["events"].add(str(row.get("id") or ""))
                agent = str(row.get("agent") or "").strip()
                if agent and agent != "未识别坐席":
                    item["agents"].add(agent)
                if stamp < item["first_seen"]:
                    item["first_seen"] = stamp
                if stamp > item["last_seen"]:
                    item["last_seen"] = stamp
                sample_key = (
                    str(row.get("draft_excerpt") or ""),
                    str(issue.get("evidence") or ""),
                    str(issue.get("message") or ""),
                )
                if (
                    sample_key not in item["sample_keys"]
                    and len(item["samples"]) < 3
                ):
                    item["sample_keys"].add(sample_key)
                    item["samples"].append({
                        "event_id": str(row.get("id") or ""),
                        "received_at": str(row.get("received_at") or ""),
                        "draft_excerpt": str(row.get("draft_excerpt") or "")[:240],
                        "evidence": str(issue.get("evidence") or "")[:160],
                        "message": str(issue.get("message") or "")[:300],
                    })
                seen_in_event.add(key)

    candidates = []
    for (category, title), item in groups.items():
        source_id = _monitor_candidate_id(project, category, title)
        existing = existing_by_source.get(source_id)
        level = "A" if item["levels"].get("A") else "B"
        occurrences = len(item["events"])
        candidates.append({
            "id": source_id,
            "project": project,
            "category": category,
            "title": title,
            "level": level,
            "occurrences": occurrences,
            "affected_agents": len(item["agents"]),
            "first_seen": item["first_seen"].isoformat(timespec="seconds"),
            "last_seen": item["last_seen"].isoformat(timespec="seconds"),
            "samples": item["samples"],
            "status": (
                _normalize_status(existing.get("status"))
                if existing
                else "pending_review"
            ),
            "case_id": existing.get("id") if existing else "",
            "review_note": (
                "AI 聚合线索不等于确认违规，仅用于复核和客户反馈；"
                "确认前不得作为处罚结论。"
            ),
        })
    candidates.sort(
        key=lambda row: (
            {"A": 0, "B": 1}.get(row["level"], 2),
            -int(row["occurrences"]),
            str(row["title"]),
        )
    )
    return candidates[: max(1, int(limit))]


def promote_monitor_candidate(
    project: str,
    candidate_id: str,
    reviewer: str = "",
) -> dict:
    """Create one auditable QA case from a reviewed realtime candidate."""
    if project not in config.list_project_ids():
        raise KeyError(project)
    candidate = next(
        (
            row
            for row in monitor_candidates(project, days=30, limit=200)
            if row.get("id") == candidate_id
        ),
        None,
    )
    if not candidate:
        raise KeyError(candidate_id)
    with LOCK:
        rows = config.read_jsonl(_case_path())
        case_id = _case_id(project, candidate_id)
        existing = next((row for row in rows if row.get("id") == case_id), None)
        if existing:
            return {"ok": True, "case": existing, "created": False}
        latest_date = str(candidate.get("last_seen") or "")[:10]
        occurrences = max(1, int(candidate.get("occurrences") or 1))
        evidence_refs = [
            {
                "id": sample.get("event_id") or "",
                "type": "realtime_qc",
                "title": f"实时质检样本 · {sample.get('received_at') or ''}",
                "note": "；".join(
                    part
                    for part in (
                        str(sample.get("draft_excerpt") or ""),
                        str(sample.get("message") or ""),
                    )
                    if part
                )[:420],
            }
            for sample in candidate.get("samples") or []
        ]
        case = {
            "id": case_id,
            "project": project,
            "source_finding_id": candidate_id,
            "date": latest_date,
            "category": candidate.get("category") or candidate.get("title"),
            "level": candidate.get("level") or "B",
            "finding": (
                f"近 7 天实时质检中“{candidate.get('title')}”聚合命中 "
                f"{occurrences} 条，涉及 {candidate.get('affected_agents', 0)} 名已识别客服。"
                "该结果是 AI 待复核线索，不等于确认违规。"
            ),
            "expected": (
                "请质检员核对会话证据，依据公司质检标准确认问题是否成立、"
                "最终定级，以及是否需要培训或规则调整。"
            ),
            "qa_signal": "；".join(
                str(sample.get("message") or "")
                for sample in candidate.get("samples") or []
                if sample.get("message")
            )[:600],
            "corrective_action": (
                "先完成质检复核；公司确认后再进入规则草案和培训闭环。"
                "未确认前不处罚、不直接推送员工。"
            ),
            "rule_ids": [],
            "occurrences": occurrences,
            "status": "ai_triage",
            "assignee": "",
            "final_level": "",
            "review_result": "",
            "appeal_reason": "",
            "resolution": "",
            "evidence_refs": evidence_refs,
            "attachments": [],
            "created_at": _now(),
            "updated_at": _now(),
            "closed_at": "",
            "audit": [
                _audit(
                    reviewer or "质检管理员",
                    "realtime_candidate_promoted",
                    "由近 7 天实时质检聚合线索转为人工复核事件",
                    candidate_id=candidate_id,
                    occurrences=occurrences,
                    affected_agents=int(candidate.get("affected_agents") or 0),
                )
            ],
        }
        rows.append(case)
        config.write_jsonl(_case_path(), rows)
        return {"ok": True, "case": case, "created": True}


def _audit(actor: str, action: str, note: str = "", **details) -> dict:
    return {
        "id": "audit-" + uuid.uuid4().hex[:10],
        "time": _now(),
        "actor": actor or "system",
        "action": action,
        "note": note,
        "details": details,
    }


def migrate_case_statuses() -> int:
    """Move legacy client-confirmation states to internal QA conclusions."""
    with LOCK:
        rows = config.read_jsonl(_case_path())
        migrated = 0
        for row in rows:
            if row.get("status") != "client_confirmed":
                continue
            row["status"] = "qa_confirmed"
            row["updated_at"] = _now()
            row.setdefault("audit", []).append(
                _audit(
                    "系统迁移",
                    "internal_status_migrated",
                    "历史甲方确认状态已迁移为公司质检确认，不再依赖甲方流程",
                    previous_status="client_confirmed",
                    status="qa_confirmed",
                )
            )
            migrated += 1
        if migrated:
            config.write_jsonl(_case_path(), rows)
        return migrated


def _findings() -> list[dict]:
    path = _findings_path()
    if not os.path.exists(path):
        return []
    return config.read_json(path).get("findings", [])


def _sessions(project: str) -> list[dict]:
    return config.read_jsonl(config.session_file(project))


def _guard_events(project: str) -> list[dict]:
    rows = config.read_jsonl(os.path.join(config.DATA_DIR, "guard_events.jsonl"))
    return [row for row in rows if row.get("project") == project]


def _case_id(project: str, source_id: str) -> str:
    return f"{project}:{source_id}"


def seed_cases(project: str) -> list[dict]:
    """Create project-scoped cases once, preserving every later review."""
    with LOCK:
        rows = config.read_jsonl(_case_path())
        existing = {row.get("id") for row in rows if row.get("project") == project}
        created = []
        for finding in _findings():
            case_id = _case_id(project, finding["id"])
            if case_id in existing:
                continue
            text = f"{finding.get('finding', '')} {finding.get('qa_signal', '')}"
            occurrences = 2 if re.search(r"再次|重复|仍未|再次发生", text) else 1
            mapped = RULE_MAP.get(finding["id"], [])
            item = {
                "id": case_id,
                "project": project,
                "source_finding_id": finding["id"],
                "date": finding.get("date", ""),
                "category": finding.get("category", ""),
                "level": finding.get("level", "C"),
                "finding": finding.get("finding", ""),
                "expected": finding.get("expected", ""),
                "qa_signal": finding.get("qa_signal", ""),
                "corrective_action": finding.get("corrective_action", ""),
                "rule_ids": mapped,
                "occurrences": occurrences,
                "status": "ai_triage",
                "assignee": "",
                "final_level": "",
                "review_result": "",
                "appeal_reason": "",
                "resolution": "",
                "evidence_refs": [],
                "attachments": [],
                "created_at": _now(),
                "updated_at": _now(),
                "closed_at": "",
                "audit": [
                    _audit(
                        "AI 初筛",
                        "case_seeded",
                        "由历史反馈种子生成内部质检事件",
                        source_finding_id=finding["id"],
                        mapped_rule_ids=mapped,
                        occurrences=occurrences,
                    )
                ],
            }
            rows.append(item)
            created.append(item)
        if created:
            config.write_jsonl(_case_path(), rows)
        return [row for row in rows if row.get("project") == project]


def get_case(case_id: str, project: str = "") -> dict | None:
    rows = config.read_jsonl(_case_path())
    if not rows and project:
        rows = seed_cases(project)
    return next((row for row in rows if row.get("id") == case_id), None)


def _relevant_sessions(project: str, case: dict, limit: int = 5) -> list[dict]:
    keywords = EVIDENCE_KEYWORDS.get(case.get("source_finding_id"), []) + case.get("rule_ids", [])
    evaluated = []
    for row in _sessions(project):
        text = "\n".join(str(message.get("text") or "") for message in row.get("messages", []))
        score = sum(1 for keyword in keywords if keyword and keyword in text)
        if re.search(r"ID mismatch|FOLLOWUP|project_mismatch", text, re.I):
            score += 1
        evaluated.append((score, row, qa.score_session(guard_project_config(project), row)))
    keyword_matches = [item for item in evaluated if item[0] > 0]
    if keyword_matches:
        selected = sorted(keyword_matches, key=lambda item: (-item[0], item[1].get("id", "")))[:limit]
        match_basis = "keyword"
    else:
        selected = sorted(
            evaluated,
            key=lambda item: (item[2].get("score", 0), item[1].get("id", "")),
        )[:min(3, limit)]
        match_basis = "low_score"
    result = []
    for relevance, row, scored_row in selected:
        basis_text = "低分培训样本，须人工核对" if match_basis == "low_score" else "关键词匹配证据"
        result.append({
            "id": row.get("id"),
            "type": "session",
            "title": f"{row.get('id')} · {row.get('channel', '')} · {row.get('agent', '')}",
            "relevance": relevance,
            "match_basis": match_basis,
            "summary": f"{scored_row.get('grade', '-')} 级 / {scored_row.get('score', 0)} 分 · {basis_text}",
            "raw": row,
        })
    return result


def guard_project_config(project: str) -> dict:
    return config.load_project(project)


def _relevant_feedback(project: str, case: dict, limit: int = 4) -> list[dict]:
    keywords = EVIDENCE_KEYWORDS.get(case.get("source_finding_id"), [])
    rows = config.read_jsonl(os.path.join(config.DATA_DIR, "feedback", f"{project}.jsonl"))
    scored = []
    for row in rows:
        text = str(row.get("fields", ""))
        score = sum(1 for keyword in keywords if keyword and keyword in text)
        if score:
            scored.append((score, row))
    scored.sort(key=lambda item: (-item[0], item[1].get("id", "")))
    return [{
        "id": row.get("id"),
        "type": "feedback",
        "title": f"{row.get('id')} · {row.get('source', {}).get('sheet', '')}",
        "relevance": score,
        "summary": str(row.get("fields", {}).get("问题反馈", ""))[:180],
        "raw": row,
    } for score, row in scored[:limit]]


def case_evidence(case_id: str) -> dict:
    case = get_case(case_id)
    if not case:
        raise KeyError(f"质检事件不存在: {case_id}")
    events = []
    codes = set()
    for rule_id in case.get("rule_ids", []):
        rule = next(
            (item for item in guard.load_rules().get("rules", []) if item.get("id") == rule_id),
            None,
        )
        if rule:
            codes.add(rule.get("code"))
    for event in reversed(_guard_events(case["project"])):
        hit_codes = {item.get("code") for item in event.get("issues", [])}
        if hit_codes & codes:
            events.append({
                "id": event.get("id"),
                "type": "guard_event",
                "title": f"{event.get('time')} · {event.get('stage')}",
                "summary": "；".join(item.get("title", "") for item in event.get("issues", [])),
                "raw": event,
            })
        if len(events) >= 5:
            break
    explicit_refs = []
    for ref in case.get("evidence_refs", []):
        explicit_refs.append({
            "id": ref.get("id") or uuid.uuid4().hex[:8],
            "type": ref.get("type", "manual"),
            "title": ref.get("title", "人工补充证据"),
            "summary": ref.get("note", ""),
            "raw": ref,
        })
    return {
        "sessions": _relevant_sessions(case["project"], case),
        "feedback": _relevant_feedback(case["project"], case),
        "guard_events": events,
        "manual_refs": explicit_refs,
        "attachments": case.get("attachments", []),
    }


def case_detail(case_id: str) -> dict:
    case = get_case(case_id)
    if not case:
        raise KeyError(f"质检事件不存在: {case_id}")
    return {"case": case, "evidence": case_evidence(case_id)}


def review(case_id: str, payload: dict) -> dict:
    allowed = set(STATUS_LABELS)
    with LOCK:
        rows = config.read_jsonl(_case_path())
        case = next((row for row in rows if row.get("id") == case_id), None)
        if not case:
            raise KeyError(f"质检事件不存在: {case_id}")
        status = _normalize_status(
            payload.get("status") or case.get("status") or "human_review"
        )
        if status not in allowed:
            raise ValueError(f"不支持的质检状态: {status}")
        previous = case.get("status")
        for key in ("assignee", "final_level", "review_result", "appeal_reason", "resolution"):
            if key in payload:
                case[key] = str(payload.get(key) or "")
        case["status"] = status
        case["updated_at"] = _now()
        if status == "closed":
            case["closed_at"] = case.get("closed_at") or _now()
        elif previous == "closed":
            case["closed_at"] = ""
        if payload.get("occurrences") is not None:
            try:
                case["occurrences"] = max(1, int(payload["occurrences"]))
            except (TypeError, ValueError):
                pass
        case.setdefault("audit", []).append(
            _audit(
                str(payload.get("reviewer") or ""),
                "status_changed",
                str(payload.get("note") or ""),
                previous_status=previous,
                status=status,
                final_level=case.get("final_level", ""),
                appeal_reason=case.get("appeal_reason", ""),
            )
        )
        config.write_jsonl(_case_path(), rows)
        return case


def add_evidence(case_id: str, payload: dict) -> dict:
    """Attach an image and optional OCR text to a project QA case."""
    with LOCK:
        rows = config.read_jsonl(_case_path())
        case = next((row for row in rows if row.get("id") == case_id), None)
        if not case:
            raise KeyError(f"质检事件不存在: {case_id}")
        encoded = str(payload.get("image_base64") or "")
        if "," in encoded and encoded.lstrip().startswith("data:"):
            encoded = encoded.split(",", 1)[1]
        try:
            data = base64.b64decode(encoded, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("截图 Base64 无效") from exc
        if not data or len(data) > 8 * 1024 * 1024:
            raise ValueError("截图为空或超过 8 MiB")
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            suffix = ".png"
        elif data.startswith(b"\xff\xd8\xff"):
            suffix = ".jpg"
        elif data.startswith((b"GIF87a", b"GIF89a")):
            suffix = ".gif"
        elif data.startswith(b"BM"):
            suffix = ".bmp"
        else:
            raise ValueError("仅支持 PNG、JPEG、GIF 或 BMP 截图")
        folder = os.path.join(config.DATA_DIR, "qa_evidence", case["project"], case["source_finding_id"])
        os.makedirs(folder, exist_ok=True)
        attachment_id = "ev-" + uuid.uuid4().hex[:10]
        filename = attachment_id + suffix
        path = os.path.join(folder, filename)
        with open(path, "wb") as handle:
            handle.write(data)
        relative = os.path.relpath(
            path, os.path.dirname(config.DATA_DIR)
        ).replace("\\", "/")
        attachment = {
            "id": attachment_id,
            "filename": filename,
            "path": relative,
            "url": f"/api/qa/evidence/{case['project']}/{case['source_finding_id']}/{filename}",
            "caption": str(payload.get("caption") or "质检截图"),
            "ocr_text": str(payload.get("ocr_text") or ""),
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "created_at": _now(),
        }
        case.setdefault("attachments", []).append(attachment)
        case["updated_at"] = _now()
        case.setdefault("audit", []).append(
            _audit(
                str(payload.get("actor") or ""),
                "attachment_added",
                attachment["caption"],
                attachment_id=attachment_id,
                sha256=attachment["sha256"],
            )
        )
        config.write_jsonl(_case_path(), rows)
        return attachment


def evidence_file_path(project: str, source_finding_id: str, filename: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", filename) or ".." in project or ".." in source_finding_id:
        raise ValueError("非法证据路径")
    path = os.path.normpath(
        os.path.join(config.DATA_DIR, "qa_evidence", project, source_finding_id, filename)
    )
    root = os.path.normpath(os.path.join(config.DATA_DIR, "qa_evidence"))
    if not path.startswith(root + os.sep) or not os.path.exists(path):
        raise FileNotFoundError(path)
    return path


def _shift(hour: int) -> str:
    if 0 <= hour < 8:
        return "夜班"
    if 8 <= hour < 12:
        return "早班"
    if 12 <= hour < 18:
        return "中班"
    return "晚班"


def _session_hour(session: dict) -> int:
    value = str(session.get("start") or "")
    try:
        return datetime.fromisoformat(value).hour
    except ValueError:
        return 0


def _aggregate(rows: list[dict], key: str, scorer) -> list[dict]:
    groups = defaultdict(list)
    for row in rows:
        groups[str(scorer(row) or "未标注")].append(row)
    result = []
    for name, items in groups.items():
        result.append({
            key: name,
            "count": len(items),
            "avg_score": round(sum(item.get("_qa", {}).get("score", 0) for item in items) / len(items), 1),
            "auto_fail": sum(bool(item.get("_qa", {}).get("auto_fail")) for item in items),
        })
    result.sort(key=lambda item: (-item["count"], item[key]))
    return result


def insights(project: str, followup_rows: list[dict] | None = None) -> dict:
    if project not in config.list_project_ids():
        raise KeyError(project)
    cases = seed_cases(project)
    sessions = _sessions(project)
    cfg = config.load_project(project)
    for session in sessions:
        session["_qa"] = qa.score_session(cfg, session)
    n = len(sessions)
    quality = {
        "sessions": n,
        "avg_score": round(sum(row["_qa"]["score"] for row in sessions) / max(1, n), 1),
        "pass_rate": round(sum(
            row["_qa"]["score"] >= 60 and not row["_qa"]["auto_fail"] for row in sessions
        ) / max(1, n), 3),
        "auto_fail": sum(bool(row["_qa"]["auto_fail"]) for row in sessions),
    }
    status_counts = Counter(case.get("status") for case in cases)
    repeated = [case for case in cases if int(case.get("occurrences") or 1) > 1]
    issue_types = Counter(case.get("category") for case in cases)
    guard_events = _guard_events(project)
    rule_hits = Counter()
    for event in guard_events:
        for issue in event.get("issues", []):
            rule_hits[issue.get("code") or issue.get("rule_id") or "UNKNOWN"] += 1

    daily = defaultdict(list)
    for session in sessions:
        day = str(session.get("start") or "")[:10] or "未知"
        daily[day].append(session)
    trend = []
    for day in sorted(daily)[-14:]:
        items = daily[day]
        trend.append({
            "date": day,
            "sessions": len(items),
            "avg_score": round(sum(item["_qa"]["score"] for item in items) / len(items), 1),
            "auto_fail": sum(bool(item["_qa"]["auto_fail"]) for item in items),
        })

    for session in sessions:
        session["_shift"] = _shift(_session_hour(session))
    followups = followup_rows or []
    open_followups = [row for row in followups if row.get("status") == "open"]
    realtime_candidates = monitor_candidates(project)
    return {
        "project": project,
        "project_name": cfg.get("name", project),
        "rules": len(guard.load_rules().get("rules", [])),
        "quality": quality,
        "case_total": len(cases),
        "status_counts": {key: status_counts.get(key, 0) for key in STATUS_LABELS},
        "recurrence_rate": round(len(repeated) / max(1, len(cases)), 3),
        "recurrence_count": len(repeated),
        "issue_types": [{"type": key, "count": value} for key, value in issue_types.most_common()],
        "rule_hits": [{"code": key, "count": value} for key, value in rule_hits.most_common()],
        "trend": trend,
        "by_channel": _aggregate(sessions, "channel", lambda row: row.get("channel")),
        "by_agent": _aggregate(sessions, "agent", lambda row: row.get("agent")),
        "by_shift": _aggregate(sessions, "shift", lambda row: row.get("_shift")),
        "cases": sorted(cases, key=lambda row: (row.get("status") == "closed", row.get("date", "")), reverse=False),
        "followups": followups,
        "open_followups": len(open_followups),
        "recent_guard_events": list(reversed(guard_events[-30:])),
        "rule_drafts": list_rule_drafts(project=project),
        "monitor_candidates": realtime_candidates,
    }


def training_card(case_id: str, reviewer: str = "") -> dict:
    case = get_case(case_id)
    if not case:
        raise KeyError(f"质检事件不存在: {case_id}")
    evidence = case_evidence(case_id)
    samples = []
    for item in (evidence["sessions"] + evidence["feedback"])[:4]:
        basis = "低分培训样本" if item.get("match_basis") == "low_score" else "关键词匹配证据"
        samples.append(f"- [{basis}] {item['title']}：{item['summary']}")
    content = f"""# 质检培训卡 · {case['category']}

- 项目：{case['project']}
- 来源：{case['source_finding_id']}（{case['date']}）
- 原定级：{case['level']} 类
- 当前状态：{STATUS_LABELS.get(case['status'], case['status'])}

## 错误场景

{case['finding']}

## 公司质检判定口径

{case['expected']}

## 质检识别信号

{case['qa_signal']}

## 正确动作

{case['corrective_action']}

## 关联证据

{os.linesep.join(samples) if samples else '- 暂无匹配原始证据，复核时请人工补充'}

## 副驾硬性检查

{os.linesep.join(f'- {rule_id}' for rule_id in case.get('rule_ids', [])) or '- 尚未映射守卫规则，请复核后生成规则草案'}

## 上岗自检

1. 当前会话项目、玩家 ID、后台查询 ID 和截图内容是否一致？
2. 是否只查询当前进线玩家，不代查其他账号？
3. 回复是否给出事实、下一步和已确认时效，而不是结果承诺或模糊判断？
4. 承诺核实、反馈、补发后是否创建回访待办？
5. 服务小记、咨询分类、客服对接表和登记位置是否正确？
"""
    folder = os.path.join(config.DATA_DIR, "qa_training")
    os.makedirs(folder, exist_ok=True)
    filename = case_id.replace(":", "_").replace("/", "_") + ".md"
    path = os.path.join(folder, filename)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    review(case_id, {
        "status": case["status"],
        "reviewer": reviewer or "培训生成器",
        "note": "已生成培训卡",
    })
    return {"case_id": case_id, "path": path, "content": content}


def _rule_for_id(rules: list[dict], rule_id: str) -> dict | None:
    return next((rule for rule in rules if rule.get("id") == rule_id), None)


def _derive_patterns(case: dict, payload: dict) -> list[str]:
    explicit = payload.get("patterns") or []
    if isinstance(explicit, str):
        explicit = re.split(r"[,，;；\n]+", explicit)
    patterns = [str(item).strip() for item in explicit if str(item).strip()]
    if patterns:
        return list(dict.fromkeys(patterns))
    rules = guard.load_rules().get("rules", [])
    for rule_id in case.get("rule_ids", []):
        rule = _rule_for_id(rules, rule_id)
        if rule and rule.get("patterns"):
            patterns.extend(rule["patterns"])
    patterns.extend(DERIVED_PATTERNS.get(case.get("source_finding_id"), []))
    return list(dict.fromkeys(patterns))


def create_rule_draft(case_id: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    case = get_case(case_id)
    if not case:
        raise KeyError(f"质检事件不存在: {case_id}")
    with LOCK:
        rows = config.read_jsonl(_rule_draft_path())
        existing = next(
            (row for row in rows if row.get("case_id") == case_id and row.get("status") == "pending_review"),
            None,
        )
        if existing:
            return existing
        rules = guard.load_rules().get("rules", [])
        target = next(
            (_rule_for_id(rules, rule_id) for rule_id in case.get("rule_ids", [])
             if _rule_for_id(rules, rule_id)),
            None,
        )
        patterns = _derive_patterns(case, payload)
        target_mode = "both" if target and target.get("code") in {
            "ID_MISMATCH", "PRIVACY_OTHER_PLAYER", "PROJECT_MISMATCH",
        } else "draft"
        rule = {
            "id": target.get("id") if target else f"guard-qa-{case['source_finding_id']}",
            "code": target.get("code") if target else RULE_CODE_HINTS.get(
                case["source_finding_id"], "QA_REVIEWED_RISK"
            ),
            "title": str(payload.get("title") or case["category"]),
            "severity": str(payload.get("severity") or (
                "hard_block" if case.get("level") == "A" else "warn"
            )),
            "type": target.get("type") if target else "reviewed_feedback",
            "patterns": patterns,
            "target": str(
                payload.get("target")
                or (target.get("target", target_mode) if target else "both")
            ),
            "stage": str(payload.get("stage") or "send"),
            "source": f"质检事件 {case_id} / {case['source_finding_id']}",
            "action": case["corrective_action"],
        }
        item = {
            "id": "rule-draft-" + uuid.uuid4().hex[:10],
            "case_id": case_id,
            "project": case["project"],
            "mode": "merge" if target else "new",
            "target_rule_id": target.get("id") if target else "",
            "rule": rule,
            "status": "pending_review" if patterns else "needs_patterns",
            "created_by": str(payload.get("reviewer") or "系统生成"),
            "created_at": _now(),
            "reviewed_at": "",
            "reviewer": "",
            "review_note": "",
        }
        rows.append(item)
        config.write_jsonl(_rule_draft_path(), rows)
        review(case_id, {
            "status": case["status"],
            "reviewer": item["created_by"],
            "note": "已生成守卫规则草案",
        })
        return item


def list_rule_drafts(project: str = "") -> list[dict]:
    rows = config.read_jsonl(_rule_draft_path())
    if project:
        rows = [row for row in rows if row.get("project") == project]
    rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
    return rows


def decide_rule_draft(draft_id: str, payload: dict) -> dict:
    decision = str(payload.get("decision") or "").strip()
    if decision not in {"approve", "reject"}:
        raise ValueError("decision 必须为 approve 或 reject")
    with LOCK:
        drafts = config.read_jsonl(_rule_draft_path())
        draft = next((row for row in drafts if row.get("id") == draft_id), None)
        if not draft:
            raise KeyError(f"规则草案不存在: {draft_id}")
        if draft.get("status") in {"approved", "rejected"}:
            return draft
        if decision == "approve":
            rule = draft.get("rule") or {}
            patterns = [str(item).strip() for item in rule.get("patterns", []) if str(item).strip()]
            if not patterns:
                raise ValueError("规则没有可执行关键词，不能发布")
            config_data = config.read_json(_guard_rules_path())
            rules = config_data.setdefault("rules", [])
            target = _rule_for_id(rules, draft.get("target_rule_id") or rule.get("id"))
            if target:
                target["patterns"] = list(dict.fromkeys(target.get("patterns", []) + patterns))
                if not target.get("target") and rule.get("target") in {"draft", "customer", "both"}:
                    target["target"] = rule["target"]
                target["last_qa_source"] = draft["case_id"]
                target["updated_at"] = _now()
            else:
                rule = dict(rule)
                rule["id"] = f"guard-qa-{uuid.uuid4().hex[:8]}"
                rule["code"] = rule.get("code") or "QA_REVIEWED_RISK"
                rule["reviewed_at"] = _now()
                rules.append(rule)
            config_data["version"] = datetime.now().strftime("%Y-%m-%d")
            config.write_json(_guard_rules_path(), config_data)
            draft["status"] = "approved"
        else:
            draft["status"] = "rejected"
        draft["reviewed_at"] = _now()
        draft["reviewer"] = str(payload.get("reviewer") or "")
        draft["review_note"] = str(payload.get("note") or "")
        config.write_jsonl(_rule_draft_path(), drafts)
        case = get_case(draft["case_id"])
        if case:
            review(draft["case_id"], {
                "status": case.get("status"),
                "reviewer": draft["reviewer"],
                "note": f"守卫规则草案{draft['status']}：{draft['review_note']}",
            })
        return draft
