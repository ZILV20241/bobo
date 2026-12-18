"""Real-time buyer-problem frequency alerts.

Agent quality findings are deliberately not clustered here. This stream only
tracks problems reported by buyers through conversations handled with the
assistant installed. One conversation counts at most once per topic per day.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timedelta

from . import config


THRESHOLD = 3
PROJECT_NAMES = {
    "egg_duck": "超能下蛋鸭",
    "speed_rush": "一路狂飙",
}

TOPIC_RULES = {
    "egg_duck": [
        {
            "id": "egg-star",
            "title": "星际远征改版与资源异常",
            "terms": ("星际", "1209维护", "燃料", "远征"),
        },
        {
            "id": "egg-benefits",
            "title": "礼包与累计充值权益",
            "terms": ("半月礼包", "累充", "生日礼包", "礼包", "权益", "兑换码", "充值奖励"),
        },
        {
            "id": "egg-access",
            "title": "账号登录与转端",
            "terms": ("转app", "转端", "小程序", "app", "登录", "登陆", "换绑", "验证码", "账号", "帐号", "客户端"),
        },
        {
            "id": "egg-anomaly",
            "title": "游戏异常与资源损失",
            "terms": ("掉战力", "闪退", "卡顿", "卡死", "卡了", "动不了", "资源", "道具", "丢失", "异常", "报错", "无法合成"),
        },
    ],
    "speed_rush": [
        {
            "id": "speed-anomaly",
            "title": "游戏异常与性能问题",
            "terms": ("卡顿", "卡死", "卡了", "动不了", "闪退", "页面显示错误", "卡牌缺口", "掉战力", "掉帧", "异常", "报错"),
        },
        {
            "id": "speed-airdrop",
            "title": "空投2.0与活动领取",
            "terms": ("空投", "空投2.0", "空投 2.0", "活动领取", "领空投"),
        },
        {
            "id": "speed-gameplay",
            "title": "玩法机制与关卡规则",
            "terms": ("禁区", "芯片", "机兵", "载具", "符文", "玩法", "关卡", "规则", "技能", "怎么玩"),
        },
        {
            "id": "speed-account",
            "title": "下载转端与账号问题",
            "terms": ("转app", "转到app", "转端", "下载", "登录", "登陆", "封禁", "封号", "换绑", "验证码", "账号互通"),
        },
        {
            "id": "speed-benefits",
            "title": "充值福利与奖励到账",
            "terms": ("累充", "福利", "礼包", "奖励", "彩钻", "星钻", "充值", "兑换码", "到账"),
        },
        {
            "id": "speed-fairness",
            "title": "抽奖概率与公平感",
            "terms": ("概率", "抽奖", "保底", "公平"),
        },
    ],
}


def _redact(value: str, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()[:500]
    text = re.sub(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "<邮箱>",
        text,
    )
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "<手机号>", text)
    text = re.sub(r"(?<!\d)\d{8,}(?!\d)", "<长数字ID>", text)
    return text[:limit]


def classify_buyer_problem(project: str, text: str) -> dict | None:
    rules = TOPIC_RULES.get(project) or []
    compact = re.sub(r"\s+", "", str(text or "")).lower()
    if not compact:
        return None
    best = None
    best_score = 0
    best_hit = ""
    for definition in rules:
        hits = []
        score = 0
        for term in definition["terms"]:
            normalized = re.sub(r"\s+", "", term).lower()
            if normalized and normalized in compact:
                hits.append(term)
                score += max(2, len(normalized))
        if score > best_score:
            best = definition
            best_score = score
            best_hit = max(hits, key=len) if hits else ""
    if not best:
        return None
    return {**best, "matched": best_hit, "score": best_score}


class BuyerProblemAlerts:
    def __init__(self, path: str | None = None, threshold: int = THRESHOLD):
        self.path = (
            path
            or os.getenv("BPO_BUYER_ALERT_DATA")
            or os.path.join(config.DATA_DIR, "buyer_problem_alerts.jsonl")
        )
        self.threshold = max(2, int(threshold))
        self._lock = threading.RLock()
        self._seen: set[tuple[str, str, str, str]] = set()
        self._rows: list[dict] = []
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                self._rows = [json.loads(line) for line in handle if line.strip()]
        except (OSError, json.JSONDecodeError):
            self._rows = []
        for row in self._rows:
            self._seen.add(
                (
                    str(row.get("date") or ""),
                    str(row.get("project") or ""),
                    str(row.get("topic_id") or ""),
                    str(row.get("conversation_key") or ""),
                )
            )

    def record(self, payload: dict, analysis_result: dict | None = None) -> dict:
        result = analysis_result or {}
        project = str(result.get("project") or payload.get("project") or "")
        if project not in PROJECT_NAMES:
            return {"recorded": False, "reason": "unsupported_project"}
        customer_text = str(payload.get("customer_text") or "").strip()
        screenshot_text = str(payload.get("screenshot_text") or "").strip()
        intent = str((result.get("analysis") or {}).get("intent") or "").strip()
        corpus = "\n".join(part for part in (customer_text, screenshot_text, intent) if part)
        if len(re.sub(r"\s+", "", customer_text)) < 2:
            return {"recorded": False, "reason": "empty_customer_text"}
        topic = classify_buyer_problem(project, corpus)
        if not topic:
            return {"recorded": False, "reason": "no_matching_topic"}

        now = datetime.now().astimezone()
        day = now.date().isoformat()
        conversation_key = str(payload.get("conversation_key") or "").strip()
        if not conversation_key:
            # Older extensions did not send a stable conversation key. Skip
            # them rather than risk counting one conversation many times.
            return {"recorded": False, "reason": "missing_conversation_key"}
        dedupe_key = (day, project, topic["id"], conversation_key)
        with self._lock:
            if dedupe_key in self._seen:
                return {"recorded": False, "reason": "duplicate_conversation_topic"}
            row = {
                "id": uuid.uuid4().hex,
                "received_at": now.isoformat(timespec="seconds"),
                "date": day,
                "project": project,
                "project_name": PROJECT_NAMES[project],
                "topic_id": topic["id"],
                "topic_title": topic["title"],
                "matched": topic["matched"],
                "conversation_key": conversation_key,
                "sample": _redact(customer_text or intent),
            }
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._rows.append(row)
            self._seen.add(dedupe_key)
            matching = [
                item
                for item in self._rows
                if item.get("date") == day
                and item.get("project") == project
                and item.get("topic_id") == topic["id"]
            ]
            alert = None
            if len(matching) == self.threshold:
                samples = [
                    {
                        "time": str(item.get("received_at") or "")[11:16],
                        "text": str(item.get("sample") or ""),
                    }
                    for item in matching[-3:]
                ]
                alert = {
                    "alert_type": "buyer_problem",
                    "project": PROJECT_NAMES[project],
                    "issue_name": topic["title"],
                    "count": len(matching),
                    "threshold": self.threshold,
                    "first_seen": str(matching[0].get("received_at") or "")[11:19],
                    "latest_seen": now.strftime("%H:%M:%S"),
                    "samples": samples,
                }
            return {"recorded": True, "event": row, "alert": alert}

    def rows_for_day(self, day: str | None = None) -> list[dict]:
        target = day or datetime.now().astimezone().date().isoformat()
        with self._lock:
            return [item for item in self._rows if item.get("date") == target]


def threshold_for_day(rows: list[dict], threshold: int = THRESHOLD) -> list[dict]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        grouped.setdefault((row["project"], row["topic_title"]), []).append(row)
    output = []
    for (project, title), items in grouped.items():
        if len(items) < threshold:
            continue
        output.append(
            {
                "alert_type": "buyer_problem",
                "project": project,
                "issue_name": title,
                "count": len(items),
                "threshold": threshold,
                "first_seen": items[0].get("received_at", ""),
                "latest_seen": items[-1].get("received_at", ""),
                "samples": [
                    {"time": str(item.get("received_at", ""))[11:16], "text": item.get("sample", "")}
                    for item in items[-3:]
                ],
            }
        )
    return output
