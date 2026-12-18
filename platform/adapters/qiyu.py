"""网易七鱼适配器骨架。

未在真实租户验证：鉴权与端点以贵司七鱼开放平台文档为准
（https://b.163.com/docs/qiyu/ ，机器人消息接口 / 会话接口）。

七鱼两种接入形态：
A. 机器人托管：把本项目注册为「第三方机器人」，七鱼把访客消息转发过来，
   我们返回答案。关键接口：POST /openapi/robot/session/create、
   POST /openapi/robot/... （以文档为准）。
B. 数据同步：拉会话记录做质检/VOC，需要「会话记录」接口权限。

签名方式（以文档为准）：通常为 appKey + appSecret + timestamp 的摘要，
不同接口可能不同，请在 _sign() 中按实际文档实现。

用法：
    export QIYU_APP_KEY=xxx  QIYU_APP_SECRET=xxx
    from adapters.qiyu import QiyuClient
    c = QiyuClient(); c.create_robot_session(uid="u1", product_id="p1")
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.parse
import urllib.request

BASE = os.getenv("QIYU_BASE", "https://qiyukf.com").rstrip("/")
APP_KEY = os.getenv("QIYU_APP_KEY", "")
APP_SECRET = os.getenv("QIYU_APP_SECRET", "")


class QiyuClient:
    def __init__(self, base: str = BASE, app_key: str = APP_KEY, app_secret: str = APP_SECRET):
        self.base = base.rstrip("/")
        self.app_key = app_key
        self.app_secret = app_secret

    # ---------- 签名 ----------
    def _sign(self, params: dict) -> str:
        """TODO: 按七鱼文档实现。常见形式为 appKey + timestamp + appSecret 的 md5。

        这里给出的是可替换的占位实现，联调时用文档里的算法替换。
        """
        ts = str(int(time.time() * 1000))
        raw = f"{self.app_key}{ts}{self.app_secret}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest() + "|" + ts

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = f"{self.base}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json",
            "AppKey": self.app_key,
            "Sign": self._sign(payload or {}),
        })
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # ---------- 机器人会话 ----------
    def create_robot_session(self, uid: str, product_id: str) -> dict:
        return self._request("POST", "/openapi/robot/session/create",
                             {"uid": uid, "productId": product_id})

    def send_robot_message(self, session_id: str, text: str) -> dict:
        return self._request("POST", "/openapi/robot/session/message",
                             {"sessionId": session_id, "msgType": "text",
                              "msgBody": {"text": text}})

    # ---------- 会话记录（质检/VOC 用） ----------
    def list_sessions(self, start_time: int, end_time: int, page: int = 1) -> dict:
        q = urllib.parse.urlencode({"startTime": start_time, "endTime": end_time, "page": page})
        return self._request("GET", f"/openapi/session/list?{q}")

    # ---------- 转本项目标准结构 ----------
    @staticmethod
    def to_standard(raw: dict) -> dict:
        msgs = []
        for m in raw.get("messages") or raw.get("data", {}).get("messages", []):
            role = "customer" if m.get("from") in ("user", "visitor", 1) else "agent"
            msgs.append({"role": role, "text": m.get("content", ""),
                         "ts": m.get("time") or m.get("createTime", 0)})
        return {"project": None, "messages": msgs, "raw": raw}
