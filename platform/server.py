"""BPO 客服中台 HTTP 服务（标准库，零依赖）。

启动：python server.py [port]
页面：http://127.0.0.1:8767
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import urllib.parse
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))
_VENDOR_DIR = os.path.join(HERE, "vendor")
if os.path.isdir(_VENDOR_DIR) and _VENDOR_DIR not in sys.path:
    sys.path.insert(0, _VENDOR_DIR)

from bpo import (  # noqa: E402
    agent_metrics,
    extension_package,
    auth,
    buyer_problem_alerts,
    business_board,
    config,
    customer_voice,
    digital_supervisor,
    feishu_bot,
    frontline_brief,
    knowledge,
    qa_workflow,
    qc_standard,
    quality_review,
    reception_analysis,
    reception_sync,
    realtime_monitor,
    vision,
)
from bpo.feishu_notify import FeishuNotifier  # noqa: E402
from bpo.feishu_reports import DualQcReportScheduler, FeishuReportScheduler  # noqa: E402
from bpo.live import get_board  # noqa: E402
from bpo.llm import get_llm  # noqa: E402
from bpo.voc_reports import CustomerVoiceReportScheduler  # noqa: E402

WEB_DIR = os.path.join(HERE, "web")
BOARD_PATH = os.path.join(config.OUT_DIR, "看板.html")
EXTENSION_DOWNLOAD = os.path.join(
    HERE, "downloads", "boke-ai-copilot-extension-v0.9.4.zip"
)
EXTENSION_FILENAME = os.path.basename(EXTENSION_DOWNLOAD)
EXTENSION_VERSION = EXTENSION_FILENAME.replace(
    "boke-ai-copilot-extension-v", ""
).removesuffix(".zip")
EXTENSION_ID = "gccdelhgkkiecjeanlgeboodcemliejh"
EXTENSION_CRX = os.path.join(HERE, "downloads", "boke-ai-copilot.crx")
EXTENSION_UPDATE_SCRIPT = os.path.join(
    HERE, "downloads", "setup-extension-autoupdate.ps1"
)
EXTENSION_UPDATE_BASE_URL = os.getenv(
    "BPO_PUBLIC_BASE_URL", "http://127.0.0.1:8767"
).rstrip("/")
QC_STANDARD_PATH = os.path.join(config.CONFIG_DIR, "qa_rubrics", "boke.json")
MONITOR = realtime_monitor.RealtimeMonitor()
BUYER_ALERTS = buyer_problem_alerts.BuyerProblemAlerts()
AGENT_METRICS = agent_metrics.AgentMetricsMonitor()
FEISHU = FeishuNotifier(bot_sender=feishu_bot.send_card_to_default_chat)
FEISHU_REPORTS = FeishuReportScheduler(
    MONITOR,
    FEISHU,
    summary_provider=quality_review.confirmed_period_summary,
)
DUAL_REPORTS = DualQcReportScheduler(
    MONITOR,
    FEISHU,
    confirmed_sent_provider=quality_review.confirmed_period_summary,
)
# Disabled until metrics are rebuilt on authoritative platform user/session
# identities and workforce exports. Do not broadcast provisional DOM metrics.
BUYER_ALERT_BROADCAST_ENABLED = False
AGENT_HOURLY_BROADCAST_ENABLED = False
AGENT_REPORTS = agent_metrics.AgentMetricsReportScheduler(
    AGENT_METRICS,
    FEISHU,
    start_worker=AGENT_HOURLY_BROADCAST_ENABLED,
)
# 客户之声已下线；保留对象但不启动 18:00 飞书播报线程。
VOC_REPORTS = CustomerVoiceReportScheduler(FEISHU, start_worker=False)
RECEPTION_SYNC = reception_sync.ReceptionSyncManager(start_worker=False)
try:
    FEISHU_BOT_STARTED = feishu_bot.start_bot()
except Exception:  # noqa: BLE001
    FEISHU_BOT_STARTED = False
AUTH = auth.AuthStore()
try:
    QA_STATUS_MIGRATED = qa_workflow.migrate_case_statuses()
except Exception:  # noqa: BLE001
    QA_STATUS_MIGRATED = 0
SESSION_COOKIE = "bpo_session"
EXTENSION_ENDPOINTS = {
    "/api/reply",
    "/api/copilot/analyze",
    "/api/guard/check",
    "/api/monitor/events",
    "/api/monitor/draft-events",
    "/api/agent-metrics/events",
    "/api/frontline/brief",
    "/api/vision/ocr",
    "/api/feishu/reception-report",
}
EXTERNAL_ALLOWED_ORIGINS = {
    "https://boke.udesk.cn",
    "https://bokecs.qiyukf.com",
}

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def guard_rule_count() -> int:
    path = os.path.join(config.CONFIG_DIR, "guard_rules", "boke.json")
    return len(config.read_json(path).get("rules", []))


def recent_guard_events(project_id: str, limit: int = 30) -> list[dict]:
    rows = config.read_jsonl(os.path.join(config.DATA_DIR, "guard_events.jsonl"))
    rows = [row for row in rows if row.get("project") == project_id]
    return list(reversed(rows[-limit:]))


def calendar_window(params):
    """Inclusive local dates on the wire, exclusive next midnight in queries."""
    if 'start' not in params and 'end' not in params:
        return None
    lo = params.get('start', params.get('end'))[0]
    hi = params.get('end', params.get('start'))[0]
    start, end = date.fromisoformat(lo), date.fromisoformat(hi)
    if start.isoformat()!=lo or end.isoformat()!=hi or start>end or end>date.today() or (end-start).days>=366:
        raise ValueError("invalid date range")
    return (datetime.combine(start, datetime.min.time()).astimezone(),
            datetime.combine(end+timedelta(days=1), datetime.min.time()).astimezone())


class Handler(BaseHTTPRequestHandler):
    server_version = "BPO/0.3"

    def log_message(self, fmt, *args):  # 静音
        pass

    # ---------- 工具 ----------
    def _origin_allowed(self, origin: str) -> bool:
        if not origin:
            return False
        if origin in EXTERNAL_ALLOWED_ORIGINS:
            return True
        if origin.startswith("chrome-extension://"):
            return True
        parsed = urllib.parse.urlparse(origin)
        return parsed.scheme in {"http", "https"} and parsed.hostname in {
            "127.0.0.1",
            "localhost",
            "::1",
        }

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "SAMEORIGIN")

    def _queue_cookie(self, value: str) -> None:
        if not hasattr(self, "_pending_cookies"):
            self._pending_cookies = []
        self._pending_cookies.append(value)

    def _send_pending_cookies(self) -> None:
        for value in getattr(self, "_pending_cookies", []):
            self.send_header("Set-Cookie", value)

    def _json(self, obj, code: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        origin = self.headers.get("Origin", "")
        if self._origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, X-BPO-Extension",
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")
        self._send_pending_cookies()
        self.end_headers()
        self.wfile.write(data)

    def _bytes(self, data: bytes, ctype: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self._security_headers()
        self._send_pending_cookies()
        self.end_headers()
        self.wfile.write(data)

    def _static(self, base: str, rel: str, ctype: str | None = None) -> None:
        path = os.path.normpath(os.path.join(base, rel))
        if not path.startswith(os.path.normpath(base)) or not os.path.exists(path):
            self._json({"error": "not found", "path": rel}, 404)
            return
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            self._bytes(f.read(), ctype)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _client_ip(self) -> str:
        forwarded = self.headers.get("X-Forwarded-For", "")
        return (forwarded.split(",", 1)[0].strip() or self.client_address[0])[:120]

    def _session_token(self) -> str:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:  # noqa: BLE001
            return ""
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel else ""

    def _current_user(self) -> dict | None:
        if hasattr(self, "_auth_user"):
            return self._auth_user
        self._auth_user = AUTH.resolve_session(self._session_token())
        return self._auth_user

    def _set_session_cookie(self, token: str, max_age: int) -> None:
        secure = (
            self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        )
        attributes = [
            f"{SESSION_COOKIE}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        if secure:
            attributes.append("Secure")
        self._queue_cookie("; ".join(attributes))

    def _clear_session_cookie(self) -> None:
        self._queue_cookie(
            f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        )

    def _redirect(self, location: str, code: int = 302) -> None:
        self.send_response(code)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self._send_pending_cookies()
        self.end_headers()

    def _require_user(self, api: bool = False) -> dict | None:
        user = self._current_user()
        if user:
            return user
        if api:
            self._json({"error": "未登录或登录已过期"}, 401)
        else:
            next_path = urllib.parse.quote(self.path or "/", safe="/?=&")
            self._redirect(f"/login?next={next_path}")
        return None

    def _require_permission(self, user: dict, permission: str) -> bool:
        if auth.has_permission(user, permission):
            return True
        self._json({"error": "没有访问该功能的权限"}, 403)
        return False

    # ---------- GET ----------
    def do_OPTIONS(self) -> None:
        self.send_response(204)
        origin = self.headers.get("Origin", "")
        if self._origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, X-BPO-Extension",
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")
        self._security_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/health":
            feishu_status = FEISHU.status()
            try:
                reception = reception_analysis.analyze()
                reception_health = {
                    "latest_date": (reception.get("available") or {}).get("end", ""),
                    "sessions": (reception.get("totals") or {}).get("sessions", 0),
                    "agents": len(reception.get("by_agent") or []),
                }
                sync_status = RECEPTION_SYNC.status()
                reception_health["sync"] = {
                    "in_progress": bool(sync_status.get("in_progress")),
                    "status": (sync_status.get("state") or {}).get("status", ""),
                    "last_success_at": (
                        sync_status.get("state") or {}
                    ).get("last_success_at", ""),
                }
            except Exception as exc:  # noqa: BLE001
                reception_health = {"error": str(exc)[:200]}
            return self._json(
                {
                    "ok": True,
                    "extension_version": EXTENSION_VERSION,
                    "feishu_enabled": bool(feishu_status.get("enabled")),
                    "feishu_worker_alive": bool(
                        feishu_status.get("worker_alive")
                    ),
                    "feishu_bot": feishu_bot.status(),
                    "reception": reception_health,
                }
            )
        if path == "/login":
            if self._current_user():
                return self._redirect("/")
            return self._static(WEB_DIR, "login.html", "text/html; charset=utf-8")
        if path.startswith("/static/"):
            return self._static(WEB_DIR, path[len("/static/"):])
        if path == "/extension/updates.xml":
            codebase = f"{EXTENSION_UPDATE_BASE_URL}/extension/boke-ai-copilot.crx"
            payload = (
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                "<gupdate xmlns=\"http://www.google.com/update2/response\" protocol=\"2.0\">\n"
                f"  <app appid=\"{EXTENSION_ID}\">\n"
                f"    <updatecheck codebase=\"{codebase}\" version=\"{EXTENSION_VERSION}\" />\n"
                "  </app>\n"
                "</gupdate>\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/extension/boke-ai-copilot.crx":
            if not os.path.exists(EXTENSION_CRX):
                return self._json({"error": "extension crx not found"}, 404)
            with open(EXTENSION_CRX, "rb") as handle:
                payload = handle.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-chrome-extension")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/download/extension-auto-update":
            if not os.path.exists(EXTENSION_UPDATE_SCRIPT):
                return self._json({"error": "auto update installer not found"}, 404)
            with open(EXTENSION_UPDATE_SCRIPT, "rb") as handle:
                payload = handle.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header(
                "Content-Disposition",
                'attachment; filename="setup-extension-autoupdate.ps1"',
            )
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/api/extension/ping":
            if self.headers.get("X-BPO-Extension", "") != EXTENSION_ID:
                return self._json({"error":"forbidden"},403)
            return self._json({"ok": True, "metrics_retry": True, "version": EXTENSION_VERSION})
        if path == "/api/extension/qc-standard":
            if self.headers.get("X-BPO-Extension", "") != EXTENSION_ID:
                return self._json({"error": "forbidden"}, 403)
            return self._json(
                qc_standard.runtime_payload(config.read_json(QC_STANDARD_PATH))
            )

        if path.startswith("/api/"):
            user = self._require_user(api=True)
        else:
            user = self._require_user()
        if not user:
            return

        if path == "/api/auth/me":
            return self._json({"ok": True, "user": user})
        if path.startswith("/api/") and user.get("must_change_password"):
            return self._json(
                {"error": "首次登录需要先修改密码", "code": "password_change_required"},
                403,
            )
        client_project = auth.CLIENT_PROJECTS.get(user.get("role"))
        if path == "/api/service-report":
            if not self._require_permission(user, "report.read"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            project = params.get("project", [client_project or "egg_duck"])[0]
            if client_project and project != client_project:
                return self._json({"error": "无此项目权限"}, 403)
            period = params.get("days", ["7"])[0]
            if period not in {"7", "30"} or project not in customer_voice.PROJECTS:
                return self._json({"error": "无效的项目或周期"}, 400)
            return self._json(customer_voice.service_report(project, int(period)))
        if client_project and path not in {"/", "/index.html"}:
            return self._json({"error": "甲方账号仅可查看项目服务报告"}, 403)
        if path == "/api/admin/users":
            if not self._require_permission(user, "accounts.manage"):
                return
            return self._json({"ok": True, "users": AUTH.list_users()})

        board = get_board()
        if path == "/api/state":
            if not self._require_permission(user, "workbench"):
                return
            return self._json(board.snapshot())
        window = None
        if path in {"/api/service-today","/api/agent-metrics/summary","/api/monitor/summary","/api/quality/review/queue"}:
            try:
                window = calendar_window(urllib.parse.parse_qs(parsed.query,keep_blank_values=True))
            except (ValueError, OverflowError, OSError):
                return self._json({"error":"请选择有效日期，不能选择未来，单次最多366天"},400)
        if path == "/api/service-today":
            team = auth.has_permission(user, "monitor.all")
            if not team and not self._require_permission(user, "monitor.self"):
                return
            return self._json(AGENT_METRICS.service_today(
                datetime.now().astimezone(), None if team else user["display_name"], window=window
            ))
        if path == "/api/agent-metrics/summary":
            if not self._require_permission(user, "workbench"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            try:
                days = max(1, min(30, int(params.get("days", ["1"])[0])))
            except ValueError:
                days = 1
            now = datetime.now().astimezone()
            start = now - timedelta(days=days)
            end = now + timedelta(seconds=1)
            if window:
                start,end = window
                days = (end.date()-start.date()).days
                now = end-timedelta(seconds=1)
            return self._json(
                {
                    "days": days,
                    "start": start.isoformat(timespec="seconds"),
                    "end": now.isoformat(timespec="seconds"),
                    **AGENT_METRICS.summary(start, end),
                }
            )
        if path.startswith("/api/session/"):
            if not self._require_permission(user, "workbench"):
                return
            sid = urllib.parse.unquote(path.split("/api/session/", 1)[1])
            detail = board.detail(sid)
            return self._json(detail or {"error": "not found"}, 200 if detail else 404)
        if path == "/api/llm":
            if not self._require_permission(user, "workbench"):
                return
            status = board.llm.status()
            status["local"] = board.local_llm.status()
            return self._json(status)
        if path == "/api/feishu/status":
            if not self._require_permission(user, "monitor.all"):
                return
            return self._json(FEISHU.status())
        if path == "/api/feishu/reports/status":
            if not self._require_permission(user, "monitor.all"):
                return
            return self._json({
                **FEISHU_REPORTS.status(),
                "qc_dual": DUAL_REPORTS.status(),
                "customer_voice": VOC_REPORTS.status(),
                "agent_metrics": AGENT_REPORTS.status(),
            })
        if path == "/api/supervisor":
            llm_status = get_llm("cloud").status()
            return self._json({
                "ok": True,
                "settings": digital_supervisor.public_settings(),
                "llm": {
                    "enabled": bool(llm_status.get("enabled")),
                    "model": llm_status.get("model") or "",
                    "error": llm_status.get("error") or "",
                },
                "bot": feishu_bot.status(),
                "reports": {
                    "hourly_daily": FEISHU_REPORTS.status(),
                    "dual": DUAL_REPORTS.status(),
                },
            })
        if path == "/api/projects":
            if not self._require_permission(user, "knowledge.read"):
                return
            return self._json({pid: {"name": c["name"], "industry": c["industry"]}
                               for pid, c in board.engine.projects.items()})
        if path in {"/api/voc", "/api/voc/summary"}:
            if not self._require_permission(user, "knowledge.read"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            audience = params.get("audience", ["client"])[0]
            if audience == "internal" and not auth.has_permission(user, "qa.review"):
                audience = "client"
            return self._json(customer_voice.report(
                grain=params.get("grain", ["day"])[0],
                project=params.get("project", ["all"])[0],
                audience=audience,
                start=params.get("start", [""])[0],
                end=params.get("end", [""])[0],
            ))
        if path == "/api/voc/export":
            if not self._require_permission(user, "knowledge.read"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            csv_text = customer_voice.export_csv(
                grain=params.get("grain", ["day"])[0],
                project=params.get("project", ["all"])[0],
                start=params.get("start", [""])[0],
                end=params.get("end", [""])[0],
            )
            payload = csv_text.encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header(
                "Content-Disposition",
                'attachment; filename="customer-voice.csv"',
            )
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/api/kb":
            if not self._require_permission(user, "knowledge.read"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            project_id = params.get("project", [next(iter(board.engine.projects))])[0]
            try:
                data = board.knowledge_catalog(
                    project_id,
                    query=params.get("q", [""])[0],
                    scope=params.get("scope", [""])[0],
                    status=params.get("status", [""])[0],
                    visibility=params.get("visibility", [""])[0],
                    kind=params.get("kind", [""])[0],
                )
            except KeyError:
                return self._json({"error": "no project"}, 404)
            return self._json(data)
        if path == "/api/guard/rules":
            if not self._require_permission(user, "qa.review"):
                return
            return self._json(board.rules())
        if path == "/api/followups":
            if not self._require_permission(user, "qa.review"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            return self._json({
                "items": board.followup_list(
                    project=params.get("project", [""])[0],
                    status=params.get("status", [""])[0],
                    session_id=params.get("session_id", [""])[0],
                )
            })
        if path == "/api/qa/insights":
            if not self._require_permission(user, "qa.review"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            project_id = params.get("project", [next(iter(board.engine.projects))])[0]
            if project_id not in board.engine.projects:
                return self._json({"error": "no project"}, 404)
            return self._json(board.qa_insights(project_id))
        if path == "/api/board/summary":
            if not self._require_permission(user, "board"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            project_id = params.get("project", ["all"])[0]
            try:
                days = max(1, min(int(params.get("days", ["30"])[0]), 365))
            except ValueError:
                days = 30
            project_ids = (
                list(board.engine.projects)
                if project_id == "all"
                else [project_id] if project_id in board.engine.projects else []
            )
            if not project_ids:
                return self._json({"error": "no project"}, 400)
            insights = {
                pid: board.qa_insights(pid)
                for pid in project_ids
            }
            monitor = {
                pid: MONITOR.summary(
                    days=days,
                    project=board.engine.projects[pid]["name"],
                )
                for pid in project_ids
            }
            return self._json(business_board.build_summary(
                project_id=project_id,
                days=days,
                project_insights=insights,
                monitor_by_project=monitor,
                projects=board.engine.projects,
            ))
        if path.startswith("/api/qa/cases/"):
            if not self._require_permission(user, "qa.review"):
                return
            case_id = urllib.parse.unquote(path.split("/api/qa/cases/", 1)[1])
            try:
                return self._json(board.qa_case(case_id))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
        if path.startswith("/api/qa/evidence/"):
            if not self._require_permission(user, "qa.review"):
                return
            parts = path.split("/api/qa/evidence/", 1)[1].split("/")
            if len(parts) != 3:
                return self._json({"error": "invalid evidence path"}, 400)
            try:
                evidence_path = qa_workflow.evidence_file_path(*map(urllib.parse.unquote, parts))
            except (ValueError, FileNotFoundError):
                return self._json({"error": "not found"}, 404)
            ctype = mimetypes.guess_type(evidence_path)[0] or "application/octet-stream"
            with open(evidence_path, "rb") as handle:
                return self._bytes(handle.read(), ctype)
        if path == "/api/qa/rule-drafts":
            if not self._require_permission(user, "qa.review"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            return self._json({"items": qa_workflow.list_rule_drafts(
                project=params.get("project", [""])[0]
            )})
        if path == "/api/qc/standard":
            if not self._require_permission(user, "qa.review"):
                return
            return self._json({"ok": True, "standard": config.read_json(QC_STANDARD_PATH)})
        if path == "/api/monitor/summary":
            if not auth.has_permission(user, "monitor.all"):
                self._json({"error": "没有访问实时监控的权限"}, 403)
                return
            params = urllib.parse.parse_qs(parsed.query)
            try:
                days = int(params.get("days", ["7"])[0])
            except ValueError:
                days = 7
            agent_filter = params.get("agent", [""])[0]
            monitor_data = MONITOR.summary(
                window=window,
                days=days,
                agent=agent_filter,
                platform=params.get("platform", [""])[0],
                level=params.get("level", [""])[0],
                project=params.get("project", [""])[0],
                state=params.get("state", ["sent"])[0],
            )
            return self._json(monitor_data)
        if path == "/api/quality/review/queue":
            if not self._require_permission(user, "qa.review"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            try:
                days = max(1, min(90, int(params.get("days", ["7"])[0])))
                limit = max(1, min(500, int(params.get("limit", ["200"])[0])))
                offset = max(0, int(params.get("offset", ["0"])[0]))
            except ValueError:
                days, limit, offset = 7, 200, 0
            return self._json(quality_review.list_queue(
                window=window,
                offset=offset,
                project=params.get("project", [""])[0],
                platform=params.get("platform", [""])[0],
                days=days,
                status=params.get("status", [""])[0],
                level=params.get("level", [""])[0],
                agent=params.get("agent", [""])[0],
                limit=limit,
            ))
        if path == "/api/quality/my-findings":
            if not (
                auth.has_permission(user, "monitor.self")
                or auth.has_permission(user, "monitor.all")
            ):
                self._json({"error": "没有访问本人质检结果的权限"}, 403)
                return
            params = urllib.parse.parse_qs(parsed.query)
            try:
                days = max(1, min(90, int(params.get("days", ["30"])[0])))
            except ValueError:
                days = 30
            employee = (
                params.get("employee", [""])[0]
                if auth.has_permission(user, "monitor.all")
                else user["display_name"]
            )
            return self._json(quality_review.my_findings(
                employee or user["display_name"],
                days=days,
            ))
        if path == "/api/reception/analysis":
            params = urllib.parse.parse_qs(parsed.query)
            return self._json(reception_analysis.analyze(
                start=params.get("start", [""])[0],
                end=params.get("end", [""])[0],
                platform=params.get("platform", ["all"])[0],
                project=params.get("project", ["all"])[0],
                only_valid=params.get("only_valid", ["0"])[0] in ("1", "true", "yes"),
                hour=params.get("hour", [""])[0],
            ))
        if path == "/api/reception/board":
            if not self._require_permission(user, "board"):
                return
            params = urllib.parse.parse_qs(parsed.query)
            return self._json(reception_analysis.agent_board(
                start=params.get("start", [""])[0],
                end=params.get("end", [""])[0],
                platform=params.get("platform", ["all"])[0],
                project=params.get("project", ["all"])[0],
                only_valid=params.get("only_valid", ["0"])[0] in ("1", "true", "yes"),
                hour=params.get("hour", [""])[0],
            ))
        if path == "/api/reception/sync/status":
            return self._json(RECEPTION_SYNC.status())
        if path in ("/board", "/board.html"):
            if not self._require_permission(user, "board"):
                return
            return self._static(WEB_DIR, "board.html", "text/html; charset=utf-8")
        if path in ("/reception-board", "/reception-board.html"):
            if not self._require_permission(user, "board"):
                return
            self._redirect("/#reception")
            return
        if path in extension_package.ASSETS:
            if not self._require_permission(user, "qa.review"):
                return
            return self._static(str(extension_package.ROOT), extension_package.ASSETS[path], "text/javascript")
        if path in ("/qc-rules", "/qc-rules.html"):
            if not self._require_permission(user, "qa.review"):
                return
            return self._static(WEB_DIR, "qc_rules.html", "text/html; charset=utf-8")
        if path in ("/", "/index.html"):
            return self._static(WEB_DIR, "index.html", "text/html; charset=utf-8")
        if path == "/download/extension":
            if os.path.exists(EXTENSION_DOWNLOAD):
                with open(EXTENSION_DOWNLOAD, "rb") as handle:
                    data = handle.read()
            else:
                try:
                    data = extension_package.package()
                except OSError:
                    return self._json({"error": "找不到插件源码或安装包"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(data)))
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{EXTENSION_FILENAME}"',
            )
            self.send_header("X-Extension-Version", EXTENSION_VERSION)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        return self._json({"error": "not found"}, 404)

    # ---------- POST ----------
    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        body = self._body()
        ip = self._client_ip()
        user_agent = self.headers.get("User-Agent", "")

        if path == "/api/auth/login":
            try:
                user, token, max_age = AUTH.authenticate(
                    body.get("login", ""),
                    body.get("password", ""),
                    ip=ip,
                    user_agent=user_agent,
                    remember=bool(body.get("remember")),
                )
            except PermissionError as exc:
                return self._json({"error": str(exc)}, 401)
            self._set_session_cookie(token, max_age)
            return self._json({"ok": True, "user": user})

        if path == "/api/auth/logout":
            AUTH.revoke_session(self._session_token(), self._current_user(), ip)
            self._clear_session_cookie()
            return self._json({"ok": True})

        user = self._current_user()
        extension_request = path in EXTENSION_ENDPOINTS
        if not user and not extension_request:
            return self._json({"error": "未登录或登录已过期"}, 401)

        if path == "/api/auth/change-password":
            try:
                changed = AUTH.change_password(
                    user["id"],
                    body.get("current_password", ""),
                    body.get("new_password", ""),
                    ip=ip,
                )
            except PermissionError as exc:
                return self._json({"error": str(exc)}, 403)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            self._clear_session_cookie()
            return self._json(
                {
                    "ok": True,
                    "user": changed,
                    "message": "密码已更新，请重新登录",
                }
            )

        if user and user.get("must_change_password"):
            return self._json(
                {"error": "首次登录需要先修改密码", "code": "password_change_required"},
                403,
            )

        if user and user.get("role") in auth.CLIENT_PROJECTS:
            return self._json({"error": "项目报告为只读"}, 403)

        if path == "/api/admin/users":
            if not self._require_permission(user, "accounts.manage"):
                return
            try:
                created, temporary_password = AUTH.create_user(
                    body.get("username", ""),
                    body.get("display_name", ""),
                    body.get("role", "agent"),
                    body.get("channels", []),
                    actor=user,
                    ip=ip,
                )
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json(
                {
                    "ok": True,
                    "user": created,
                    "temporary_password": temporary_password,
                }
            )

        if path == "/api/admin/users/update":
            if not self._require_permission(user, "accounts.manage"):
                return
            try:
                updated = AUTH.update_user(
                    int(body.get("id") or 0),
                    body.get("display_name", ""),
                    body.get("role", "agent"),
                    body.get("channels", []),
                    body.get("status", "active"),
                    actor=user,
                    ip=ip,
                )
            except (KeyError, ValueError) as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json({"ok": True, "user": updated})

        if path == "/api/admin/users/reset-password":
            if not self._require_permission(user, "accounts.manage"):
                return
            try:
                temporary_password = AUTH.reset_password(
                    int(body.get("id") or 0), actor=user, ip=ip
                )
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            return self._json(
                {"ok": True, "temporary_password": temporary_password}
            )

        board = get_board()

        if path == "/api/session/open":
            if not self._require_permission(user, "workbench"):
                return
            return self._json(board.open_session(body.get("id", "")))
        if path == "/api/session/send":
            if not self._require_permission(user, "workbench"):
                return
            sid = body.get("id", "")
            if sid not in board.sessions:
                return self._json({"error": "no session"}, 404)
            return self._json(board.send(
                sid,
                body.get("role", "agent"),
                body.get("text", ""),
                context=body.get("context") or {},
                force=bool(body.get("force")),
            ))
        if path == "/api/session/close":
            if not self._require_permission(user, "workbench"):
                return
            return self._json(board.close(
                body.get("id", ""),
                body.get("reason", ""),
                summary=body.get("summary", ""),
                category=body.get("category", ""),
                force=bool(body.get("force")),
                override_reason=body.get("override_reason", ""),
            ))
        if path == "/api/suggest":
            if not self._require_permission(user, "workbench"):
                return
            sid = body.get("id", "")
            if sid not in board.sessions:
                return self._json({"error": "no session"}, 404)
            return self._json(board.suggest(sid))
        if path == "/api/reply":
            text = (body.get("text") or "").strip()
            if not text:
                return self._json({"error": "empty text"}, 400)
            return self._json(board.reply(body.get("project"), text, body.get("history")))
        if path == "/api/copilot/analyze":
            body = dict(body)
            body["draft"] = realtime_monitor.clean_agent_message_text(
                body.get("draft")
            )
            body["history"] = [
                {
                    **item,
                    "text": realtime_monitor.clean_agent_message_text(
                        item.get("text")
                    ),
                }
                if isinstance(item, dict) and item.get("role") == "agent"
                else item
                for item in (body.get("history") or [])
            ]
            result = board.copilot_analyze(body)
            buyer_result = {"recorded": False, "reason": "disabled_pending_metric_rebuild"}
            if BUYER_ALERT_BROADCAST_ENABLED:
                try:
                    buyer_result = BUYER_ALERTS.record(body, result)
                    if buyer_result.get("alert"):
                        FEISHU.notify_cluster(buyer_result["alert"])
                except Exception:  # noqa: BLE001
                    buyer_result = {"recorded": False, "reason": "recording_failed"}
            return self._json({**result, "buyer_problem_signal": buyer_result})
        if path == "/api/agent-metrics/events":
            return self._json(AGENT_METRICS.record(body))
        if path == "/api/reception/sync/run":
            if not (
                auth.has_permission(user, "monitor.all")
                or auth.has_permission(user, "qa.review")
                or auth.has_permission(user, "accounts.manage")
            ):
                return self._json({"error": "没有权限"}, 403)
            date_text = str(
                body.get("date")
                or datetime.now().astimezone().date().isoformat()
            ).strip()
            try:
                date.fromisoformat(date_text)
            except ValueError:
                return self._json({"error": "date 必须为 YYYY-MM-DD"}, 400)
            accepted = RECEPTION_SYNC.trigger_now(date_text)
            if not accepted:
                return self._json(
                    {"ok": False, "error": "接待数据正在同步，请稍后再试"},
                    409,
                )
            return self._json(
                {
                    "ok": True,
                    "accepted": True,
                    "date": date_text,
                    "status": RECEPTION_SYNC.status(),
                }
            )
        if path == "/api/qc/standard":
            if not self._require_permission(user, "qa.review"):
                return
            standard = body.get("standard")
            if not isinstance(standard, dict) or not isinstance(standard.get("sheets"), dict):
                return self._json({"error": "质检标准格式不正确"}, 400)
            standard["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            backup_dir = os.path.join(config.DATA_DIR, "qc_rule_backups")
            os.makedirs(backup_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            if os.path.exists(QC_STANDARD_PATH):
                import shutil
                shutil.copy2(
                    QC_STANDARD_PATH,
                    os.path.join(backup_dir, f"boke-{stamp}.json"),
                )
            config.write_json(QC_STANDARD_PATH, standard)
            audit_path = os.path.join(config.DATA_DIR, "qc_standard_audit.jsonl")
            with open(audit_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "time": standard["updated_at"],
                    "actor": user.get("display_name") or user.get("username") or "管理员",
                    "action": "update_standard",
                }, ensure_ascii=False) + "\n")
            runtime = qc_standard.runtime_payload(standard)
            return self._json({
                "ok": True,
                "revision": runtime["revision"],
                "standard": standard,
            })
        if path == "/api/frontline/brief":
            return self._json(
                frontline_brief.build_frontline_brief(
                    body.get("day"),
                    str(body.get("project") or "all"),
                )
            )
        if path == "/api/monitor/draft-events":
            try:
                return self._json(MONITOR.record_draft(body))
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/monitor/events":
            try:
                result = MONITOR.record(body)
                if result.get("recorded"):
                    # Raw AI findings are review leads, not group conclusions.
                    # Every confirmed A/B/C result is queued from the QA
                    # decision endpoints, which avoids duplicate group cards
                    # and keeps false positives out of the group.
                    result["notified"] = False
                    result["notification_policy"] = "confirmed_results_only"
                    for alert in result.get("cluster_alerts", []):
                        FEISHU.notify_cluster(alert)
                return self._json(result)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/voc/action":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json({"ok": True, "action": customer_voice.update_action(
                    str(body.get("id") or ""), body
                )})
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
        if path == "/api/feishu/test":
            if not self._require_permission(user, "monitor.all"):
                return
            if not FEISHU.enabled:
                return self._json({"error": "飞书播报尚未配置"}, 409)
            if FEISHU.send_test_now():
                return self._json({"ok": True, "message": "测试消息已发送"})
            return self._json(
                {"ok": False, "error": FEISHU.status().get("last_error") or "发送失败"},
                502,
            )
        if path == "/api/feishu/reception-report":
            from_extension = (
                self.headers.get("X-BPO-Extension", "") == EXTENSION_ID
                and self._client_ip() in ("127.0.0.1", "::1")
            )
            if not from_extension:
                if not user:
                    return self._json({"error": "未登录或登录已过期"}, 401)
                if not self._require_permission(user, "monitor.all"):
                    return
            card = body.get("card")
            if not isinstance(card, dict) or not card.get("elements"):
                return self._json({"error": "缺少 card 内容"}, 400)
            if not FEISHU.enabled:
                return self._json({"error": "飞书播报尚未配置"}, 409)
            if FEISHU.send_card_now(card, retries=2):
                return self._json({"ok": True, "message": "接待日报已发送到飞书群"})
            return self._json(
                {"ok": False, "error": FEISHU.status().get("last_error") or "发送失败"},
                502,
            )
        if path == "/api/feishu/reports/run":
            if not self._require_permission(user, "monitor.all"):
                return
            kind = str(body.get("kind") or "hourly")
            if kind not in {"hourly", "daily"}:
                return self._json({"error": "unsupported report kind"}, 400)
            now = datetime.now().astimezone()
            current_hour = now.replace(minute=0, second=0, microsecond=0)
            if kind == "hourly":
                start = current_hour - timedelta(hours=1)
                end = current_hour
            else:
                end = now.replace(hour=0, minute=0, second=0, microsecond=0)
                start = end - timedelta(days=1)
            ok = FEISHU_REPORTS.send_period(kind, start, end)
            agent_ok = (
                AGENT_REPORTS.send_period(start, end)
                if kind == "hourly" and AGENT_HOURLY_BROADCAST_ENABLED
                else True
            )
            return self._json(
                {
                    "ok": ok and agent_ok,
                    "kind": kind,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "agent_metrics": agent_ok if kind == "hourly" else None,
                }
            )
        if path == "/api/voc/report/run":
            if not self._require_permission(user, "qa.review"):
                return
            day_value = str(body.get("date") or "")
            try:
                day = (
                    date.fromisoformat(day_value)
                    if day_value
                    else datetime.now().astimezone().date()
                )
            except ValueError:
                return self._json({"error": "date 必须为 YYYY-MM-DD"}, 400)
            ok = VOC_REPORTS.send_day(day)
            return self._json({"ok": ok, "date": day.isoformat()})
        if path == "/api/supervisor/config":
            if not user or not (
                auth.has_permission(user, "monitor.all")
                or auth.has_permission(user, "qa.review")
            ):
                return self._json({"error": "没有权限"}, 403)
            try:
                settings = digital_supervisor.save_settings(
                    body.get("settings") if isinstance(body.get("settings"), dict) else body
                )
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json({"ok": True, "settings": settings})
        if path == "/api/supervisor/test":
            if not user or not (
                auth.has_permission(user, "monitor.all")
                or auth.has_permission(user, "qa.review")
            ):
                return self._json({"error": "没有权限"}, 403)
            question = str(body.get("question") or "").strip()
            if not question:
                return self._json({"error": "请输入问题"}, 400)
            facts = feishu_bot._reception_facts() + "\n\n" + feishu_bot._qc_facts()
            answer = digital_supervisor.ask_supervisor(question, facts, max_tokens=700)
            if not answer:
                return self._json({"ok": False, "answer": "大模型暂不可用或返回为空，请检查模型配置。", "error": "llm_empty"})
            return self._json({"ok": True, "answer": answer})
        if path == "/api/guard/check":
            if user and not self._require_permission(user, "workbench"):
                return
            body = dict(body)
            body["draft"] = realtime_monitor.clean_agent_message_text(
                body.get("draft")
            )
            body["previous_agent_messages"] = [
                realtime_monitor.clean_agent_message_text(item)
                for item in (body.get("previous_agent_messages") or [])
            ]
            return self._json(board.guard_check(body))
        if path == "/api/followup/create":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.create_followup(body))
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/followup/close":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.close_followup(
                    body.get("id", ""), body.get("resolution", "")
                ))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
        if path == "/api/vision/ocr":
            if user and not self._require_permission(user, "workbench"):
                return
            try:
                result = vision.ocr_base64(body.get("image_base64", ""))
                sid = body.get("session_id", "")
                if sid:
                    if sid not in board.sessions:
                        return self._json({"error": "no session"}, 404)
                    result["session_context"] = board.attach_vision(sid, result)
                return self._json(result)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            except RuntimeError as exc:
                return self._json({"error": str(exc)}, 503)
        if path == "/api/qa/case/review":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.qa_review(body.get("id", ""), body))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/quality/review/decide":
            if not self._require_permission(user, "qa.review"):
                return
            reviewer = (
                user.get("display_name")
                or user.get("username")
                or "质检员"
            )
            try:
                result = quality_review.decide(
                    str(body.get("finding_key") or ""),
                    body,
                    reviewer,
                )
                finding = result.get("finding") or {}
                if (
                    result.get("changed")
                    and finding.get("status") == "confirmed"
                ):
                    result["notified"] = FEISHU.notify_quality_result(
                        finding,
                        "confirmed",
                    )
                return self._json(result)
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/quality/appeal":
            if not self._require_permission(user, "monitor.self"):
                return
            try:
                return self._json(quality_review.submit_appeal(
                    str(body.get("finding_key") or ""),
                    str(user.get("display_name") or ""),
                    str(body.get("reason") or ""),
                ))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except PermissionError as exc:
                return self._json({"error": str(exc)}, 403)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/quality/appeal/resolve":
            if not self._require_permission(user, "qa.review"):
                return
            reviewer = (
                user.get("display_name")
                or user.get("username")
                or "质检员"
            )
            try:
                result = quality_review.resolve_appeal(
                    str(body.get("finding_key") or ""),
                    str(body.get("resolution") or ""),
                    str(body.get("note") or ""),
                    reviewer,
                )
                finding = result.get("finding") or {}
                outcome = str(finding.get("status") or "")
                if outcome in {"appeal_accepted", "appeal_rejected"}:
                    result["notified"] = FEISHU.notify_quality_result(
                        finding,
                        outcome,
                    )
                return self._json(result)
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/qa/monitor-candidate/promote":
            if not self._require_permission(user, "qa.review"):
                return
            reviewer = (
                user.get("display_name")
                or user.get("username")
                or "质检管理员"
            )
            try:
                return self._json(qa_workflow.promote_monitor_candidate(
                    str(body.get("project") or ""),
                    str(body.get("id") or ""),
                    reviewer,
                ))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/qa/case/training":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.qa_training(
                    body.get("id", ""), body.get("reviewer", "")
                ))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
        if path == "/api/qa/case/evidence":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.qa_add_evidence(body.get("id", ""), body))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/qa/rule-draft":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.qa_rule_draft(body.get("case_id", ""), body))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
        if path == "/api/qa/rule-draft/decide":
            if not self._require_permission(user, "qa.review"):
                return
            try:
                return self._json(board.qa_rule_draft_decide(body.get("id", ""), body))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/extract":
            if not self._require_permission(user, "extract"):
                return
            pid = body.get("project")
            if pid not in board.engine.projects:
                return self._json({"error": "no project"}, 400)
            drafts = board.extract(pid, int(body.get("min_support", 2)),
                                   bool(body.get("use_llm")))
            return self._json({"project": pid, "count": len(drafts), "drafts": drafts})
        if path == "/api/extract/apply":
            if not self._require_permission(user, "knowledge.write"):
                return
            pid = body.get("project")
            drafts = body.get("drafts") or []
            if pid not in board.engine.projects:
                return self._json({"error": "no project"}, 400)
            return self._json(board.apply_drafts(pid, drafts))
        if path == "/api/kb/entry":
            if not self._require_permission(user, "knowledge.write"):
                return
            pid = body.get("project")
            entry = body.get("entry") or {}
            try:
                return self._json(board.upsert_knowledge(pid, entry))
            except KeyError:
                return self._json({"error": "no project"}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/kb/update":
            if not self._require_permission(user, "knowledge.write"):
                return
            pid = body.get("project")
            entry_id = body.get("id")
            patch = body.get("patch") or {}
            try:
                return self._json(board.update_knowledge(pid, entry_id, patch))
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
        if path == "/api/session/reset":
            if not self._require_permission(user, "accounts.manage"):
                return
            board.seed()
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)


def main() -> None:
    port = int(os.getenv("BPO_PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8767))
    host = os.getenv("BPO_HOST", "127.0.0.1")
    srv = ThreadingHTTPServer((host, port), Handler)
    RECEPTION_SYNC.start()
    print(f"BPO 客服中台已启动: http://{host}:{port}")
    print(f"  LLM: {get_board().llm.status()}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
