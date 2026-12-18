"""Hourly read-only reception capture from Qiyu and UDesk."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta

from . import config, secret_store

_ROOT = os.path.dirname(config.BASE_DIR)
_RUNTIME_DIR = os.path.join(_ROOT, "runtime")
_DEFAULT_STATE_PATH = os.path.join(config.DATA_DIR, "reception_sync_state.json")
_SECRETS_PATH = os.path.join(_RUNTIME_DIR, "external-login-secrets.json")
_SCRIPT_PATH = os.path.join(config.BASE_DIR, "automation", "sync_reception.cjs")
_PROFILE_ROOT = os.path.join(_RUNTIME_DIR, "reception-browser")
_NOTES_PATH = os.path.join(config.VOC_DIR, "reception_capture_notes.json")
_SAFE_FILE = re.compile(r"^(qiyu|udesk)_\d{8}_all\.(json|csv)$")


def _now() -> datetime:
    return datetime.now().astimezone()


def _next_run(now: datetime) -> datetime:
    candidate = now.replace(minute=5, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(hours=1)
    return candidate


def _node_executable() -> str:
    candidates = [
        os.getenv("BPO_NODE_EXE", ""),
        os.path.join(_RUNTIME_DIR, "automation", "node.exe"),
        os.path.join(_RUNTIME_DIR, "node", "node.exe"),
        shutil.which("node") or "",
        r"C:\Program Files\nodejs\node.exe",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    raise RuntimeError("系统未找到 Node.js，无法执行接待数据同步")


def _chrome_executable() -> str:
    candidates = [
        os.getenv("BPO_CHROME_EXE", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    raise RuntimeError("系统未找到 Google Chrome，无法执行接待数据同步")


class ReceptionSyncManager:
    """Refresh today's cumulative reception files once per hour at minute 05."""

    def __init__(
        self,
        *,
        state_path: str | None = None,
        secrets_path: str | None = None,
        script_path: str | None = None,
        profile_root: str | None = None,
        voc_dir: str | None = None,
        poll_seconds: int = 20,
        start_worker: bool = True,
        runner=None,
    ):
        self.state_path = state_path or _DEFAULT_STATE_PATH
        self.secrets_path = secrets_path or _SECRETS_PATH
        self.script_path = script_path or _SCRIPT_PATH
        self.profile_root = profile_root or _PROFILE_ROOT
        self.voc_dir = voc_dir or config.VOC_DIR
        self.notes_path = os.path.join(self.voc_dir, "reception_capture_notes.json")
        self.poll_seconds = max(5, int(poll_seconds))
        self._runner = runner or self._run_capture
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._in_progress = False
        self._state = self._load_state()
        if start_worker:
            self.start()

    def start(self) -> bool:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True
            self._thread = threading.Thread(
                target=self._run,
                name="reception-hourly-sync",
                daemon=True,
            )
            self._thread.start()
        return True

    def _load_state(self) -> dict:
        try:
            with open(self.state_path, "r", encoding="utf-8") as handle:
                value = json.load(handle)
            return value if isinstance(value, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_state_locked(self) -> None:
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        temporary = self.state_path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self._state, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, self.state_path)

    def _load_credentials(self) -> dict[str, dict[str, str]]:
        try:
            with open(self.secrets_path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("未配置接待数据同步凭据") from exc
        accounts = payload.get("accounts") if isinstance(payload, dict) else None
        if not isinstance(accounts, dict):
            raise RuntimeError("接待数据同步凭据格式错误")
        output = {}
        for provider in ("qiyu", "udesk"):
            item = accounts.get(provider) or {}
            try:
                password = secret_store.unprotect_text(
                    item.get("password_protected") or ""
                )
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"{provider} 登录凭据解密失败") from exc
            output[provider] = {
                "username": str(item.get("username") or ""),
                "password": password,
            }
        return output

    def _run_capture(self, date_text: str, staging_dir: str) -> dict:
        credentials = self._load_credentials()
        node = _node_executable()
        chrome = _chrome_executable()
        env = os.environ.copy()
        env["NODE_PATH"] = os.pathsep.join(
            value
            for value in (
                os.path.join(_RUNTIME_DIR, "automation", "node_modules"),
                env.get("NODE_PATH", ""),
            )
            if value
        )
        env["BPO_CHROME_EXE"] = chrome
        env["BPO_QIYU_USER"] = credentials["qiyu"]["username"]
        env["BPO_QIYU_PASS"] = credentials["qiyu"]["password"]
        env["BPO_UD_USER"] = credentials["udesk"]["username"]
        env["BPO_UD_PASS"] = credentials["udesk"]["password"]
        command = [
            node,
            self.script_path,
            "--date",
            date_text,
            "--out-dir",
            staging_dir,
            "--profile-root",
            self.profile_root,
        ]
        try:
            result = subprocess.run(
                command,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("自动取数超过 5 分钟，已中止") from exc
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "").strip()
            for line in reversed(message.splitlines()):
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    parsed = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if parsed.get("error"):
                    message = str(parsed["error"])
                    break
            for account in credentials.values():
                if account["password"]:
                    message = message.replace(account["password"], "***")
            raise RuntimeError(message[-500:] or "接待数据自动抓取失败")
        try:
            manifest = json.loads((result.stdout or "").strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError) as exc:
            raise RuntimeError("自动抓取未返回有效结果") from exc
        if not isinstance(manifest, dict) or not manifest.get("ok"):
            raise RuntimeError("自动抓取结果无效")
        return manifest

    def _apply_manifest(self, date_text: str, staging_dir: str, manifest: dict) -> None:
        os.makedirs(self.voc_dir, exist_ok=True)
        copied = []
        for provider in ("qiyu", "udesk"):
            item = manifest.get(provider)
            if not isinstance(item, dict):
                continue
            filename = os.path.basename(str(item.get("filename") or ""))
            if not _SAFE_FILE.fullmatch(filename):
                raise RuntimeError("抓取返回了非法数据文件名")
            source = os.path.join(staging_dir, filename)
            if not os.path.isfile(source):
                raise RuntimeError(f"抓取缺少数据文件：{filename}")
            destination = os.path.join(self.voc_dir, filename)
            temporary = destination + ".sync.tmp"
            shutil.copyfile(source, temporary)
            os.replace(temporary, destination)
            copied.append(filename)
        if not copied:
            raise RuntimeError("本轮没有可入库的数据文件")

        notes = {}
        try:
            with open(self.notes_path, "r", encoding="utf-8") as handle:
                existing = json.load(handle)
            if isinstance(existing, dict):
                notes = existing
        except (OSError, json.JSONDecodeError):
            pass
        try:
            captured = datetime.fromisoformat(
                str(manifest.get("captured_at") or "").replace("Z", "+00:00")
            ).astimezone()
        except ValueError:
            captured = _now()
        captured_names = [
            label
            for provider, label in (("qiyu", "七鱼"), ("udesk", "UD"))
            if isinstance(manifest.get(provider), dict)
        ]
        missing_names = [
            label
            for provider, label in (("qiyu", "七鱼"), ("udesk", "UD"))
            if not isinstance(manifest.get(provider), dict)
        ]
        scope_text = "+".join(captured_names) or "未知平台"
        missing_text = (
            f"；{'、'.join(missing_names)}本轮未成功" if missing_names else ""
        )
        notes[date_text] = {
            "captured_at": captured.isoformat(timespec="seconds"),
            "qiyu_captured_at": (
                captured.isoformat(timespec="seconds")
                if manifest.get("qiyu")
                else ""
            ),
            "udesk_captured_at": (
                captured.isoformat(timespec="seconds")
                if manifest.get("udesk")
                else ""
            ),
            "note": (
                f"{date_text} 每小时自动同步（{scope_text}）的累计快照，最近抓取 "
                f"{captured:%H:%M}{missing_text}；未结束日不是最终值。"
            ),
            "source": "hourly_auto_sync",
        }
        temporary_notes = self.notes_path + ".tmp"
        with open(temporary_notes, "w", encoding="utf-8") as handle:
            json.dump(notes, handle, ensure_ascii=False, indent=2)
        os.replace(temporary_notes, self.notes_path)

    def _execute(self, date_text: str, *, slot: str, manual: bool) -> None:
        started = _now()
        staging_dir = tempfile.mkdtemp(prefix="reception-sync-")
        try:
            manifest = self._runner(date_text, staging_dir)
            self._apply_manifest(date_text, staging_dir, manifest)
            finished = _now()
            errors = manifest.get("errors") if isinstance(manifest, dict) else {}
            with self._lock:
                self._state.update(
                    {
                        "last_attempt_at": started.isoformat(timespec="seconds"),
                        "last_success_at": finished.isoformat(timespec="seconds"),
                        "last_attempt_slot": slot,
                        "last_slot": slot,
                        "last_date": date_text,
                        "status": "partial" if errors else "success",
                        "last_manual": bool(manual),
                        "duration_ms": int((finished - started).total_seconds() * 1000),
                        "counts": {
                            "qiyu": (manifest.get("qiyu") or {}).get("rows", 0),
                            "udesk": (manifest.get("udesk") or {}).get("rows", 0),
                        },
                        "errors": errors if isinstance(errors, dict) else {},
                        "error": "",
                    }
                )
                self._save_state_locked()
        except Exception as exc:  # noqa: BLE001
            finished = _now()
            with self._lock:
                self._state.update(
                    {
                        "last_attempt_at": started.isoformat(timespec="seconds"),
                        "last_attempt_slot": slot,
                        "last_date": date_text,
                        "status": "error",
                        "last_manual": bool(manual),
                        "duration_ms": int((finished - started).total_seconds() * 1000),
                        "error": str(exc)[:500],
                    }
                )
                self._save_state_locked()
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)
            with self._lock:
                self._in_progress = False

    def _start_attempt(self, date_text: str, slot: str, *, manual: bool) -> bool:
        with self._lock:
            if self._in_progress:
                return False
            self._in_progress = True
            if not manual:
                self._state["last_attempt_slot"] = slot
                self._state["status"] = "running"
                self._state["error"] = ""
                self._save_state_locked()
        threading.Thread(
            target=self._execute,
            args=(date_text,),
            kwargs={"slot": slot, "manual": manual},
            name="reception-sync-job",
            daemon=True,
        ).start()
        return True

    def trigger_now(self, date_text: str = "") -> bool:
        date_text = date_text or _now().date().isoformat()
        slot = f"{date_text} manual {_now():%H%M%S}"
        return self._start_attempt(date_text, slot, manual=True)

    def tick(self, now: datetime | None = None) -> bool:
        current = (now or _now()).astimezone()
        if current.minute < 5:
            return False
        slot = current.strftime("%Y-%m-%d %H")
        with self._lock:
            if not self._in_progress:
                self._state.update(self._load_state())
            if self._state.get("last_attempt_slot") == slot:
                return False
        return self._start_attempt(
            current.date().isoformat(),
            slot,
            manual=False,
        )

    def _run(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                continue

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        now = _now()
        with self._lock:
            if not self._in_progress:
                self._state.update(self._load_state())
            state = dict(self._state)
            in_progress = self._in_progress
        return {
            "ok": True,
            "enabled": True,
            "running": bool(self._thread and self._thread.is_alive()),
            "in_progress": in_progress,
            "schedule": "每小时第 5 分钟自动抓取一次（七鱼 + UD，按会话 ID 去重）",
            "next_run_at": _next_run(now).isoformat(timespec="seconds"),
            "state": state,
        }
