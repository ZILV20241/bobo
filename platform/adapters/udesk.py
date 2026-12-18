"""UDesk 适配器骨架。

未在真实租户验证：鉴权方式与端点以贵司 UDesk 开放平台文档为准
（https://www.udesk.cn/doc/ ，通用说明 / IM 会话接口）。

典型流程：
1. 鉴权：POST /api/v2/tokens  (email + password)  -> token
   或企业版 appid/appkey 签名（按合同开通的接口版本）
2. 拉会话：GET /im/sessions/im_sub_session?im_sub_session_id=xxx
3. 发消息：按开放平台「IM 消息」接口，需申请写权限

用法：
    export UDESK_BASE=https://your-tenant.udesk.cn
    export UDESK_EMAIL=xxx  UDESK_PASSWORD=xxx
    from adapters.udesk import UdeskClient
    c = UdeskClient(); c.login(); c.get_session("...")
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

BASE = os.getenv("UDESK_BASE", "https://your-tenant.udesk.cn").rstrip("/")
EMAIL = os.getenv("UDESK_EMAIL", "")
PASSWORD = os.getenv("UDESK_PASSWORD", "")
TOKEN = os.getenv("UDESK_TOKEN", "")


class UdeskClient:
    def __init__(self, base: str = BASE):
        self.base = base.rstrip("/")
        self.token = TOKEN

    # ---------- 基础设施 ----------
    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = f"{self.base}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            **({"Authorization": f"Bearer {self.token}"} if self.token else {}),
        })
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # ---------- 鉴权 ----------
    def login(self, email: str = EMAIL, password: str = PASSWORD) -> str:
        """换 token。若租户使用 appid/appkey 签名，请在此替换为签名逻辑。"""
        if not email or not password:
            raise RuntimeError("缺少 UDESK_EMAIL / UDESK_PASSWORD")
        res = self._request("POST", "/api/v2/tokens",
                            {"email": email, "password": password})
        self.token = res.get("token") or res.get("data", {}).get("token", "")
        if not self.token:
            raise RuntimeError(f"登录取 token 失败: {res}")
        return self.token

    # ---------- 会话 ----------
    def list_sessions(self, start: str, end: str, page: int = 1) -> dict:
        q = urllib.parse.urlencode({"start_time": start, "end_time": end, "page": page})
        return self._request("GET", f"/im/sessions?{q}")

    def get_session(self, session_id: str) -> dict:
        q = urllib.parse.urlencode({"im_sub_session_id": session_id})
        return self._request("GET", f"/im/sessions/im_sub_session?{q}")

    # ---------- 消息 ----------
    def send_message(self, session_id: str, text: str, agent_id: str = "") -> dict:
        """发送坐席消息。需要开放平台写权限，端点以文档为准。"""
        return self._request("POST", "/im/messages", {
            "im_sub_session_id": session_id,
            "content": text,
            "content_type": "text",
            "agent_id": agent_id,
        })

    # ---------- 转本项目标准结构 ----------
    @staticmethod
    def to_standard(raw: dict) -> dict:
        """把 UDesk 会话详情转成本项目 {role,text,ts} 结构。

        字段名以实际返回为准，这里按常见结构做的映射，需要联调时校正。
        """
        msgs = []
        for m in raw.get("messages") or raw.get("data", {}).get("messages", []):
            role = "customer" if m.get("direction") in ("in", "receive", 0) else "agent"
            msgs.append({
                "role": role,
                "text": m.get("content") or m.get("text", ""),
                "ts": m.get("created_at") or m.get("timestamp", 0),
            })
        return {"project": None, "messages": msgs, "raw": raw}
