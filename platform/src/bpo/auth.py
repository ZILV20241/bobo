"""Local account, session, and permission management."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import config


PASSWORD_ITERATIONS = 260000
SESSION_HOURS = 12
REMEMBER_DAYS = 30
MAX_LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 10 * 60
CLIENT_PROJECTS = {"client_egg": "egg_duck", "client_speed": "speed_rush"}
VALID_ROLES = {"admin", "qa", "supervisor", "agent", *CLIENT_PROJECTS}
VALID_CHANNELS = {"ud", "qiyu"}

ROLE_LABELS = {
    "admin": "管理员",
    "qa": "质检员",
    "supervisor": "客服主管",
    "agent": "一线客服",
    "client_egg": "甲方 · 超能下蛋鸭",
    "client_speed": "甲方 · 一路狂飙",
}

ROLE_PERMISSIONS = {
    **{role: ["report.read"] for role in CLIENT_PROJECTS},
    "admin": [
        "workbench",
        "knowledge.read",
        "knowledge.write",
        "extract",
        "board",
        "report.read",
        "monitor.all",
        "qa.review",
        "accounts.manage",
    ],
    "qa": [
        "workbench",
        "knowledge.read",
        "board",
        "report.read",
        "monitor.all",
        "qa.review",
    ],
    "supervisor": [
        "workbench",
        "knowledge.read",
        "board",
        "report.read",
        "monitor.all",
        "qa.review",
    ],
    "agent": [
        "knowledge.read",
        "monitor.self",
    ],
}


def utcnow() -> datetime:
    return datetime.now().astimezone()


def normalize_username(value: str) -> str:
    return str(value or "").strip().lower()


def validate_password(password: str, username: str = "") -> None:
    value = str(password or "")
    if len(value) < 8:
        raise ValueError("密码至少需要 8 位")
    if len(value) > 128:
        raise ValueError("密码不能超过 128 位")
    if username and value.lower() == normalize_username(username):
        raise ValueError("密码不能与账号相同")
    if value.lower() in {"12345678", "password", "admin123", "qwerty123"}:
        raise ValueError("密码过于简单")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return "$".join(
        [
            "pbkdf2_sha256",
            str(PASSWORD_ITERATIONS),
            base64.urlsafe_b64encode(salt).decode("ascii"),
            base64.urlsafe_b64encode(digest).decode("ascii"),
        ]
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = str(encoded).split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_b64)
        expected = base64.urlsafe_b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            int(iterations),
        )
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def generate_temporary_password() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    body = "".join(secrets.choice(alphabet) for _ in range(10))
    return f"Boke@{body}"


class LoginRateLimiter:
    def __init__(self):
        self._lock = threading.RLock()
        self._attempts: dict[str, deque[float]] = defaultdict(deque)

    def check(self, keys: list[str]) -> None:
        now = time.time()
        with self._lock:
            for key in keys:
                attempts = self._attempts[key]
                while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
                    attempts.popleft()
                if len(attempts) >= MAX_LOGIN_FAILURES:
                    raise PermissionError("登录尝试过多，请 10 分钟后再试")

    def failure(self, keys: list[str]) -> None:
        now = time.time()
        with self._lock:
            for key in keys:
                self._attempts[key].append(now)

    def success(self, keys: list[str]) -> None:
        with self._lock:
            for key in keys:
                self._attempts.pop(key, None)


class AuthStore:
    def __init__(
        self,
        db_path: str | None = None,
        seed_path: str | None = None,
    ):
        self.db_path = db_path or os.getenv(
            "BPO_AUTH_DB",
            os.path.join(config.DATA_DIR, "accounts.sqlite3"),
        )
        self.seed_path = seed_path or os.path.join(
            config.CONFIG_DIR, "accounts.seed.json"
        )
        self._limiter = LoginRateLimiter()
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_schema()
        self._seed_if_empty()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _init_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    channels TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    must_change_password INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_login_at TEXT
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    ip TEXT,
                    user_agent TEXT,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    username TEXT,
                    action TEXT NOT NULL,
                    detail TEXT,
                    ip TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user
                    ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_expiry
                    ON sessions(expires_at);
                CREATE INDEX IF NOT EXISTS idx_audit_created
                    ON audit_log(created_at);
                """
            )

    def _seed_if_empty(self) -> None:
        with self._connect() as connection:
            count = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if count:
                return
            if not os.path.exists(self.seed_path):
                return
            with open(self.seed_path, "r", encoding="utf-8") as handle:
                seed = json.load(handle)
            for item in seed.get("users", []):
                username = normalize_username(item.get("username"))
                if not username:
                    continue
                now = utcnow().isoformat(timespec="seconds")
                connection.execute(
                    """
                    INSERT OR IGNORE INTO users
                    (username, display_name, password_hash, role, channels,
                     status, must_change_password, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        username,
                        str(item.get("display_name") or username).strip(),
                        item.get("password_hash") or hash_password(
                            generate_temporary_password()
                        ),
                        item.get("role")
                        if item.get("role") in VALID_ROLES
                        else "agent",
                        json.dumps(
                            sorted(
                                channel
                                for channel in item.get("channels", [])
                                if channel in VALID_CHANNELS
                            ),
                            ensure_ascii=False,
                        ),
                        "active",
                        1 if item.get("must_change_password", True) else 0,
                        now,
                        now,
                    ),
                )

    def _user_from_row(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        role = row["role"] if row["role"] in VALID_ROLES else "agent"
        return {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": role,
            "role_label": ROLE_LABELS[role],
            "channels": json.loads(row["channels"] or "[]"),
            "status": row["status"],
            "must_change_password": bool(row["must_change_password"]),
            "permissions": list(ROLE_PERMISSIONS[role]),
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
        }

    def get_user(self, user_id: int) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return self._user_from_row(row)

    def authenticate(
        self,
        login: str,
        password: str,
        ip: str = "",
        user_agent: str = "",
        remember: bool = False,
    ) -> tuple[dict, str, int]:
        normalized = normalize_username(login)
        limiter_keys = [f"ip:{ip}", f"user:{normalized}"]
        self._limiter.check(limiter_keys)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM users
                WHERE lower(username) = ? OR display_name = ?
                LIMIT 1
                """,
                (normalized, str(login or "").strip()),
            ).fetchone()
            if (
                row is None
                or row["status"] != "active"
                or not verify_password(password, row["password_hash"])
            ):
                self._limiter.failure(limiter_keys)
                self._audit(
                    connection,
                    None,
                    normalized,
                    "login_failed",
                    "",
                    ip,
                )
                raise PermissionError("账号或密码错误")

            now = utcnow()
            connection.execute(
                "UPDATE users SET last_login_at = ? WHERE id = ?",
                (now.isoformat(timespec="seconds"), row["id"]),
            )
            self._audit(
                connection,
                row["id"],
                row["username"],
                "login_success",
                "remember" if remember else "",
                ip,
            )

        self._limiter.success(limiter_keys)
        user = self.get_user(row["id"])
        token, expires_seconds = self._create_session(
            row["id"], ip, user_agent, remember
        )
        return user, token, expires_seconds

    def _create_session(
        self,
        user_id: int,
        ip: str,
        user_agent: str,
        remember: bool,
    ) -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = utcnow()
        expires = now + (
            timedelta(days=REMEMBER_DAYS)
            if remember
            else timedelta(hours=SESSION_HOURS)
        )
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE expires_at < ?",
                (now.isoformat(timespec="seconds"),),
            )
            connection.execute(
                """
                INSERT INTO sessions
                (token_hash, user_id, created_at, expires_at, ip, user_agent)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    token_hash,
                    user_id,
                    now.isoformat(timespec="seconds"),
                    expires.isoformat(timespec="seconds"),
                    ip[:120],
                    user_agent[:300],
                ),
            )
        return token, max(1, int((expires - now).total_seconds()))

    def resolve_session(self, token: str) -> dict | None:
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = utcnow().isoformat(timespec="seconds")
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT u.* FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ? AND s.expires_at >= ?
                """,
                (token_hash, now),
            ).fetchone()
        user = self._user_from_row(row)
        if user and user["status"] != "active":
            return None
        return user

    def revoke_session(self, token: str, user: dict | None, ip: str = "") -> None:
        if not token:
            return
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._connect() as connection:
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            if user:
                self._audit(
                    connection,
                    user["id"],
                    user["username"],
                    "logout",
                    "",
                    ip,
                )

    def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
        ip: str = "",
    ) -> dict:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None or not verify_password(
                current_password, row["password_hash"]
            ):
                raise PermissionError("当前密码不正确")
            validate_password(new_password, row["username"])
            connection.execute(
                """
                UPDATE users
                SET password_hash = ?, must_change_password = 0, updated_at = ?
                WHERE id = ?
                """,
                (
                    hash_password(new_password),
                    utcnow().isoformat(timespec="seconds"),
                    user_id,
                ),
            )
            connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self._audit(
                connection,
                user_id,
                row["username"],
                "password_changed",
                "",
                ip,
            )
        return self.get_user(user_id)

    def list_users(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM users
                ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END,
                         display_name, username
                """
            ).fetchall()
        return [self._user_from_row(row) for row in rows]

    def create_user(
        self,
        username: str,
        display_name: str,
        role: str,
        channels: list[str],
        actor: dict | None = None,
        ip: str = "",
    ) -> tuple[dict, str]:
        normalized = normalize_username(username)
        if not re.fullmatch(r"[a-z0-9_.-]{3,32}", normalized):
            raise ValueError("账号需为 3-32 位小写字母、数字、点、下划线或连字符")
        display_name = str(display_name or "").strip()
        if not display_name:
            raise ValueError("姓名不能为空")
        if role not in VALID_ROLES:
            raise ValueError("角色不合法")
        normalized_channels = sorted(
            channel for channel in channels if channel in VALID_CHANNELS
        )
        temporary_password = generate_temporary_password()
        now = utcnow().isoformat(timespec="seconds")
        with self._connect() as connection:
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO users
                    (username, display_name, password_hash, role, channels,
                     status, must_change_password, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'active', 1, ?, ?)
                    """,
                    (
                        normalized,
                        display_name,
                        hash_password(temporary_password),
                        role,
                        json.dumps(normalized_channels, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("账号已存在") from exc
            self._audit(
                connection,
                actor["id"] if actor else None,
                actor["username"] if actor else "system",
                "user_created",
                normalized,
                ip,
            )
        return self.get_user(cursor.lastrowid), temporary_password

    def update_user(
        self,
        user_id: int,
        display_name: str,
        role: str,
        channels: list[str],
        status: str,
        actor: dict,
        ip: str = "",
    ) -> dict:
        if role not in VALID_ROLES:
            raise ValueError("角色不合法")
        if status not in {"active", "disabled"}:
            raise ValueError("状态不合法")
        display_name = str(display_name or "").strip()
        if not display_name:
            raise ValueError("姓名不能为空")
        if actor["id"] == user_id and status == "disabled":
            raise ValueError("不能停用当前登录账号")
        normalized_channels = sorted(
            channel for channel in channels if channel in VALID_CHANNELS
        )
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise KeyError("账号不存在")
            if row["role"] == "admin" and role != "admin":
                admin_count = connection.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'"
                ).fetchone()[0]
                if admin_count <= 1:
                    raise ValueError("至少需要保留一个启用中的管理员")
            connection.execute(
                """
                UPDATE users
                SET display_name = ?, role = ?, channels = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    display_name,
                    role,
                    json.dumps(normalized_channels, ensure_ascii=False),
                    status,
                    utcnow().isoformat(timespec="seconds"),
                    user_id,
                ),
            )
            if status == "disabled":
                connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self._audit(
                connection,
                actor["id"],
                actor["username"],
                "user_updated",
                row["username"],
                ip,
            )
        return self.get_user(user_id)

    def reset_password(
        self,
        user_id: int,
        actor: dict,
        ip: str = "",
    ) -> str:
        temporary_password = generate_temporary_password()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT username FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise KeyError("账号不存在")
            connection.execute(
                """
                UPDATE users
                SET password_hash = ?, must_change_password = 1, updated_at = ?
                WHERE id = ?
                """,
                (
                    hash_password(temporary_password),
                    utcnow().isoformat(timespec="seconds"),
                    user_id,
                ),
            )
            connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self._audit(
                connection,
                actor["id"],
                actor["username"],
                "password_reset",
                row["username"],
                ip,
            )
        return temporary_password

    def _audit(
        self,
        connection: sqlite3.Connection,
        user_id: int | None,
        username: str,
        action: str,
        detail: str,
        ip: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO audit_log
            (user_id, username, action, detail, ip, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                str(username or "")[:80],
                action,
                str(detail or "")[:300],
                str(ip or "")[:120],
                utcnow().isoformat(timespec="seconds"),
            ),
        )


def has_permission(user: dict | None, permission: str) -> bool:
    return bool(user and permission in user.get("permissions", []))
