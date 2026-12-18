"""实时坐席工作台状态：会话队列、SLA 计时、副驾建议。"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time

from . import actions, config, copilot, followups, guard, knowledge, qa_workflow
from .engine import Engine
from .llm import get_llm

CUSTOMER_PROFILES = [
    ("普通客户", "3 单", "无明显偏好"),
    ("老客", "28 单", "偏好顺丰，历史退款 1 次"),
    ("高价值", "61 单", "客单价高，对时效敏感"),
    ("新客", "0 单", "首单，价格敏感"),
    ("风险客户", "9 单", "历史投诉 2 次，需谨慎承诺"),
]


def choose_copilot_project(engine: Engine, evidence: str) -> str:
    """Select a project only when evidence clearly identifies one."""
    text = str(evidence or "").strip()
    if not text:
        return ""
    compact = re.sub(r"\s+", "", text).lower()
    direct = [
        pid
        for pid, cfg in engine.projects.items()
        if str(cfg.get("name") or "").lower() in compact
    ]
    if len(direct) == 1:
        return direct[0]
    if len(direct) > 1:
        return ""

    rules = guard.load_rules().get("project_keywords", {})
    keyword_scores = {}
    for pid in engine.projects:
        words = rules.get(pid, [])
        keyword_scores[pid] = sum(
            1 for word in words if str(word).lower() in compact
        )
    ranked = sorted(keyword_scores.items(), key=lambda item: item[1], reverse=True)
    if ranked and ranked[0][1] > 0:
        if len(ranked) == 1 or ranked[0][1] > ranked[1][1]:
            return ranked[0][0]

    kb_scores = []
    for pid in engine.projects:
        hits = engine.kb(pid).search(text, top_k=1)
        kb_scores.append((pid, float(hits[0].get("_score", 0)) if hits else 0.0))
    kb_scores.sort(key=lambda item: item[1], reverse=True)
    if not kb_scores:
        return ""
    best_pid, best_score = kb_scores[0]
    second_score = kb_scores[1][1] if len(kb_scores) > 1 else 0.0
    if best_score >= 12 and best_score >= max(second_score * 1.2, second_score + 3):
        return best_pid
    return ""


class LiveBoard:
    def __init__(self):
        self.lock = threading.RLock()
        self.engine = Engine()
        self.llm = get_llm("cloud")
        self.local_llm = get_llm("local")
        self.copilot_provider = os.getenv("BPO_COPILOT_PROVIDER", "cloud").lower()
        self.sessions: dict[str, dict] = {}
        self.seed()

    # ---------------- 初始化 ----------------
    def seed(self, per_project: int = 8) -> None:
        self.sessions = {}
        rng = random.Random(20261210)
        now = time.time()
        for pid, cfg in self.engine.projects.items():
            rows = config.read_jsonl(config.session_file(pid))[:per_project]
            for i, row in enumerate(rows):
                created = now - rng.randint(0, 110)
                first = row["messages"][0]["text"]
                sid = row["id"]
                self.sessions[sid] = {
                    "id": sid,
                    "project": pid,
                    "project_name": cfg["name"],
                    "industry": cfg["industry"],
                    "channel": row["channel"],
                    "customer": f"C{rng.randint(10000, 99999)}",
                    "player_id": str(rng.randint(10000000, 999999999)),
                    "customer_name": f"客户{rng.randint(100, 999)}",
                    "profile": CUSTOMER_PROFILES[i % len(CUSTOMER_PROFILES)],
                    "status": "open" if i % 3 else "active",
                    "messages": [{"role": "customer", "text": first, "ts": 0}],
                    "created_at": created,
                    "responded_at": None if i % 3 else created + rng.randint(5, 40),
                    "closed_at": None,
                    "agent": None if i % 3 else f"{pid[:1].upper()}{rng.randint(1, 5):02d}",
                    "intent": row.get("intent", ""),
                    "emotion": 0.0,
                    "decision": None,
                    "unread": 1 if i % 3 else 0,
                    "sla_sec": cfg.get("sla", {}).get("first_response_sec", 30),
                    "evidence_context": {
                        "screenshot_text": "",
                        "screenshot_projects": [],
                        "attachments": [],
                        "updated_at": "",
                    },
                }
                # 让部分会话处于临界/超时，便于演示
                if i % 7 == 0:
                    self.sessions[sid]["created_at"] = now - cfg["sla"]["first_response_sec"] - 12

    # ---------------- 查询 ----------------
    def _sla(self, s: dict) -> dict:
        if s["responded_at"]:
            used = s["responded_at"] - s["created_at"]
            return {"state": "done", "elapsed": round(used), "remaining": 0,
                    "ok": used <= s["sla_sec"]}
        elapsed = time.time() - s["created_at"]
        remaining = s["sla_sec"] - elapsed
        state = "over" if remaining <= 0 else ("warn" if remaining <= 10 else "ok")
        return {"state": state, "elapsed": round(elapsed), "remaining": round(remaining),
                "ok": remaining > 0}

    def snapshot(self) -> dict:
        with self.lock:
            items = []
            for s in self.sessions.values():
                sla = self._sla(s)
                items.append({
                    "id": s["id"], "project": s["project"], "project_name": s["project_name"],
                    "industry": s["industry"], "channel": s["channel"],
                    "player_id": s["player_id"],
                    "customer_name": s["customer_name"], "status": s["status"],
                    "intent": s["intent"], "emotion": s["emotion"], "unread": s["unread"],
                    "msg_count": len(s["messages"]), "sla": sla,
                    "last": s["messages"][-1]["text"][:40] if s["messages"] else "",
                })
            items.sort(key=lambda x: (x["status"] == "closed", x["sla"]["state"] != "over",
                                      x["sla"]["remaining"]))
            stats = {
                "total": len(items),
                "open": sum(1 for i in items if i["status"] == "open"),
                "active": sum(1 for i in items if i["status"] == "active"),
                "closed": sum(1 for i in items if i["status"] == "closed"),
                "overdue": sum(1 for i in items if i["sla"]["state"] == "over"),
                "warn": sum(1 for i in items if i["sla"]["state"] == "warn"),
            }
            return {"sessions": items, "stats": stats,
                    "llm": self.llm.status(),
                    "local_llm": self.local_llm.status(),
                    "projects": {
                        pid: {"name": c["name"], "industry": c["industry"]}
                        for pid, c in self.engine.projects.items()}}

    def detail(self, sid: str) -> dict | None:
        with self.lock:
            s = self.sessions.get(sid)
            if not s:
                return None
            return {
                "id": s["id"], "project": s["project"], "project_name": s["project_name"],
                "channel": s["channel"], "customer_name": s["customer_name"],
                "customer": s["customer"], "player_id": s["player_id"],
                "profile": s["profile"], "status": s["status"],
                "messages": s["messages"], "sla": self._sla(s), "agent": s["agent"],
                "intent": s["intent"], "emotion": s["emotion"],
                "evidence_context": s.get("evidence_context", {}),
            }

    # ---------------- 操作 ----------------
    def open_session(self, sid: str) -> dict:
        with self.lock:
            s = self.sessions[sid]
            if s["status"] == "open":
                s["status"] = "active"
                s["agent"] = "A01"
                s["unread"] = 0
            return {"ok": True, "status": s["status"]}

    def send(self, sid: str, role: str, text: str, *, context: dict | None = None,
             force: bool = False) -> dict:
        with self.lock:
            s = self.sessions[sid]
            if role == "agent":
                payload = {
                    "project": s["project"],
                    "session_id": sid,
                    "agent": s["agent"] or context.get("agent", "") if context else s["agent"],
                    "channel": s["channel"],
                    "current_player_id": s["player_id"],
                    "customer_text": "\n".join(
                        m["text"] for m in s["messages"] if m["role"] == "customer"
                    ),
                    "draft": text,
                    "intent": s.get("intent", ""),
                    "stage": "send",
                    "open_followups": followups.count_open(session_id=sid),
                    "previous_agent_messages": [
                        m["text"] for m in s["messages"] if m["role"] == "agent"
                    ],
                }
                evidence = s.get("evidence_context") or {}
                payload["screenshot_text"] = evidence.get("screenshot_text", "")
                payload["screenshot_projects"] = evidence.get("screenshot_projects", [])
                payload.update(context or {})
                checked = guard.check(payload)
                if checked["blocked"]:
                    return {"ok": False, "blocked": True, "guard": checked}
            else:
                checked = None
            s["messages"].append({"role": role, "text": text,
                                  "ts": round(time.time() - s["created_at"])})
            if role == "agent" and not s["responded_at"]:
                s["responded_at"] = time.time()
            if role == "customer":
                s["unread"] += 1
                s["status"] = "active"
            s["last_active"] = time.time()
            return {"ok": True, "messages": s["messages"], "guard": checked}

    def close(self, sid: str, reason: str = "", *, summary: str = "",
              category: str = "", force: bool = False, override_reason: str = "") -> dict:
        with self.lock:
            s = self.sessions[sid]
            payload = {
                "project": s["project"],
                "session_id": sid,
                "agent": s["agent"],
                "channel": s["channel"],
                "current_player_id": s["player_id"],
                "customer_text": "\n".join(
                    m["text"] for m in s["messages"] if m["role"] == "customer"
                ),
                "draft": "",
                "intent": s.get("intent", ""),
                "summary": summary or reason,
                "category": category,
                "stage": "close",
                "open_followups": followups.count_open(session_id=sid),
                "screenshot_text": (s.get("evidence_context") or {}).get("screenshot_text", ""),
            }
            checked = guard.check(payload)
            hard = any(item["severity"] == "hard_block" for item in checked["issues"])
            if hard or (checked["blocked"] and not (force and override_reason.strip())):
                return {"ok": False, "blocked": True, "guard": checked}
            s["status"] = "closed"
            s["closed_at"] = time.time()
            s["close_reason"] = reason
            s["service_summary"] = summary or reason
            s["category"] = category
            return {"ok": True, "guard": checked}

    # ---------------- 发送前守卫 ----------------
    def guard_check(self, payload: dict) -> dict:
        return guard.check(payload, persist=bool(payload.get("persist", True)))

    def rules(self) -> dict:
        rules = guard.load_rules()
        findings_path = os.path.join(config.CONFIG_DIR, "qa_findings", "boke_client_feedback.json")
        findings = config.read_json(findings_path)
        return {"rules": rules, "findings": findings}

    def create_followup(self, payload: dict) -> dict:
        return followups.create(payload)

    def followup_list(self, **filters) -> list[dict]:
        return followups.list_items(**filters)

    def close_followup(self, followup_id: str, resolution: str = "") -> dict:
        return followups.close(followup_id, resolution)

    # ---------------- 质检证据与整改 ----------------
    def attach_vision(self, sid: str, result: dict, attachment: dict | None = None) -> dict:
        with self.lock:
            s = self.sessions.get(sid)
            if not s:
                raise KeyError(f"会话不存在: {sid}")
            context = s.setdefault("evidence_context", {})
            context["screenshot_text"] = result.get("text", "")
            context["screenshot_projects"] = result.get("detected_projects", [])
            context["player_ids"] = result.get("player_ids", [])
            context["order_numbers"] = result.get("order_numbers", [])
            context["amounts"] = result.get("amounts", [])
            context["updated_at"] = knowledge.now_iso()
            if attachment:
                context.setdefault("attachments", []).append(attachment)
            return context

    def qa_insights(self, project: str) -> dict:
        return qa_workflow.insights(project, self.followup_list(project=project))

    def qa_case(self, case_id: str) -> dict:
        return qa_workflow.case_detail(case_id)

    def qa_review(self, case_id: str, payload: dict) -> dict:
        return qa_workflow.review(case_id, payload)

    def qa_training(self, case_id: str, reviewer: str = "") -> dict:
        return qa_workflow.training_card(case_id, reviewer)

    def qa_add_evidence(self, case_id: str, payload: dict) -> dict:
        return qa_workflow.add_evidence(case_id, payload)

    def qa_rule_draft(self, case_id: str, payload: dict) -> dict:
        return qa_workflow.create_rule_draft(case_id, payload)

    def qa_rule_draft_decide(self, draft_id: str, payload: dict) -> dict:
        return qa_workflow.decide_rule_draft(draft_id, payload)

    # ---------------- 副驾建议 ----------------
    def suggest(self, sid: str) -> dict:
        with self.lock:
            s = self.sessions[sid]
            history = [m for m in s["messages"] if m["role"] in ("customer", "agent")]
            last_customer = next((m["text"] for m in reversed(history)
                                  if m["role"] == "customer"), "")
            project_id = s["project"]
            cfg = self.engine.projects[project_id]

        res = self.engine.handle(project_id, last_customer,
                                 turn=len(history) // 2 + 1,
                                 is_vip="高价值" in s["profile"][0])
        # 内部来源尚未转成对外口径时必须保留模板提示，避免 LLM 自行改写或索要无关信息。
        if res.get("reason") == "内部资料待确认":
            llm_res = {"text": "", "source": "template", "low_grounding": False}
        else:
            llm_res = self.llm.compose_reply(cfg, last_customer, res["citations"],
                                             res["action"], history, res["intent"])
        text = llm_res["text"] or res["reply"]
        source = llm_res["source"] if llm_res["text"] else "template"
        low = llm_res["low_grounding"] if llm_res["text"] else False
        if llm_res["text"] and res.get("knowledge_warnings"):
            text = f"{text}\n\n[内部提示] {'；'.join(res['knowledge_warnings'])}，请核对后再发送。"

        if res["decision"] == "escalate" and not text:
            text = self.engine._handoff_text(cfg)

        with self.lock:
            s["intent"] = res["intent"]
            s["emotion"] = res["emotion"]
            s["decision"] = res["decision"]

        return {
            "reply": text,
            "source": source,
            "low_grounding": low,
            "intent": res["intent"],
            "intent_conf": res["intent_conf"],
            "emotion": res["emotion"],
            "confidence": res["confidence"],
            "decision": res["decision"],
            "reason": res["reason"],
            "knowledge_warnings": res.get("knowledge_warnings", []),
            "source_citations": res.get("source_citations", []),
            "citations": res["citations"],
            "action": res["action"],
            "sla": self._sla(s),
            "llm_error": self.llm.last_error if source != "llm" and self.llm.enabled else "",
        }

    # ---------------- 无状态建议（供浏览器插件 / 外部调用） ----------------
    def reply(self, project_id: str | None, text: str, history: list[dict] | None = None) -> dict:
        if not project_id or project_id not in self.engine.projects:
            # 未指定项目时，用各项目知识库的检索得分自动判定
            best_pid, best_score = None, 0.0
            for pid in self.engine.projects:
                hits = self.engine.kb(pid).search(text, top_k=1)
                if hits and hits[0]["_score"] > best_score:
                    best_pid, best_score = pid, hits[0]["_score"]
            if not best_pid:
                from . import router
                best_pid, _ = router.detect_project(text, None, self.engine.projects)
            project_id = best_pid
        cfg = self.engine.projects[project_id]
        history = history or []
        res = self.engine.handle(project_id, text, turn=len(history) // 2 + 1)
        if res.get("reason") == "内部资料待确认":
            llm_res = {"text": "", "source": "template", "low_grounding": False}
        else:
            llm_res = self.llm.compose_reply(cfg, text, res["citations"], res["action"],
                                             history, res["intent"])
        reply_text = llm_res["text"] or res["reply"]
        return {
            "project": project_id,
            "project_name": cfg["name"],
            "reply": reply_text,
            "source": llm_res["source"] if llm_res["text"] else "template",
            "low_grounding": llm_res["low_grounding"] if llm_res["text"] else False,
            "intent": res["intent"],
            "emotion": res["emotion"],
            "confidence": res["confidence"],
            "decision": res["decision"],
            "reason": res["reason"],
            "knowledge_warnings": res.get("knowledge_warnings", []),
            "source_citations": res.get("source_citations", []),
            "citations": res["citations"],
            "action": res["action"],
        }

    def copilot_analyze(self, payload: dict) -> dict:
        customer_text = str(payload.get("customer_text") or "").strip()
        draft = str(payload.get("draft") or "").strip()
        history = payload.get("history") or []
        screenshot_text = str(payload.get("screenshot_text") or "").strip()
        customer_images = payload.get("customer_images") or []
        page_profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
        project_id = str(payload.get("project") or "")

        if project_id not in self.engine.projects:
            project_id = ""

        if not project_id:
            history_text = "\n".join(
                str(item.get("text") or "")
                for item in history[-8:]
                if isinstance(item, dict)
            )
            project_id = choose_copilot_project(
                self.engine,
                "\n".join(
                    [customer_text, screenshot_text, draft, history_text]
                ),
            )

        cfg = self.engine.projects.get(project_id)
        knowledge_hits = (
            self.engine.kb(project_id).search(
                customer_text + "\n" + screenshot_text + "\n" + draft,
                top_k=3,
            )
            if cfg
            else []
        )
        primary_llm = (
            self.local_llm
            if self.copilot_provider == "local"
            else self.llm
        )
        fallback_llm = self.llm if primary_llm is self.local_llm else self.local_llm
        result = copilot.analyze_draft(
            primary_llm,
            customer_text=customer_text,
            draft=draft,
            history=history,
            knowledge_hits=knowledge_hits,
            screenshot_text=screenshot_text,
            customer_images=customer_images,
            page_profile=page_profile,
        )
        model_provider = primary_llm.provider
        if (
            not result.get("ok")
            and fallback_llm.enabled
        ):
            result = copilot.analyze_draft(
                fallback_llm,
                customer_text=customer_text,
                draft=draft,
                history=history,
                knowledge_hits=knowledge_hits,
                screenshot_text=screenshot_text,
                customer_images=customer_images,
                page_profile=page_profile,
            )
            model_provider = f"{fallback_llm.provider}_fallback"
        return {
            "project": project_id,
            "project_name": cfg["name"] if cfg else "",
            "citations": knowledge_hits,
            "model_provider": model_provider,
            **result,
        }

    # ---------------- 知识抽取 ----------------
    def extract(self, project_id: str, min_support: int = 2, use_llm: bool = False) -> list[dict]:
        from .extractor import extract_faqs
        rows = config.read_jsonl(config.session_file(project_id))
        cfg = self.engine.projects[project_id]
        drafts = extract_faqs(rows, cfg, min_support=min_support, llm=self.llm if use_llm else None)
        return drafts

    def apply_drafts(self, project_id: str, drafts: list[dict]) -> dict:
        target = os.path.join(config.KB_DIR, f"l2_{project_id}.jsonl")
        rows = config.read_jsonl(target)
        existing = {e["id"] for e in rows}
        added = 0
        for draft in drafts:
            if draft["id"] in existing:
                continue
            rows.append(knowledge.normalize_entry({
                "id": draft["id"], "scope": "l2", "intent": draft["intent"],
                "q": draft["q"], "keywords": draft["keywords"], "a": draft["a"],
                "status": "draft", "visibility": "internal",
                "source": {"type": "session_extract", "name": "历史会话自动抽取",
                           "locator": draft["id"]},
                "updated_at": knowledge.now_iso(),
            }))
            added += 1
        config.write_jsonl(target, rows)
        self.engine = Engine()  # 热加载知识库
        return {"ok": True, "added": added, "file": target}

    # ---------------- 知识库 ----------------
    def knowledge_catalog(self, project_id: str, **filters) -> dict:
        if project_id not in self.engine.projects:
            raise KeyError(project_id)
        cfg = self.engine.projects[project_id]
        return knowledge.catalog(cfg, self.engine.kb(project_id).entries, **filters)

    def upsert_knowledge(self, project_id: str, entry: dict) -> dict:
        if project_id not in self.engine.projects:
            raise KeyError(project_id)
        result = knowledge.upsert_entry(self.engine.projects[project_id], entry)
        self.engine = Engine()
        return result

    def update_knowledge(self, project_id: str, entry_id: str, patch: dict) -> dict:
        if project_id not in self.engine.projects:
            raise KeyError(project_id)
        result = knowledge.update_entry(self.engine.projects[project_id], entry_id, patch)
        self.engine = Engine()
        return result


board: LiveBoard | None = None


def get_board() -> LiveBoard:
    global board
    if board is None:
        board = LiveBoard()
    return board
