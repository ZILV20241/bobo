"""Customer Voice analytics built from UDesk exports and Qiyu session indexes."""
from __future__ import annotations

import csv
import glob
import hashlib
import json
import os
import re
import threading
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import config

PROJECTS = {
    "egg_duck": {
        "name": "超能下蛋鸭",
        "short": "下蛋鸭",
        "terms": ("超能下蛋鸭", "下蛋鸭"),
    },
    "speed_rush": {
        "name": "一路狂飙",
        "short": "狂飙",
        "terms": ("一路狂飙",),
    },
}

QIYU_FILE = os.path.join(config.VOC_DIR, "qiyu_20261206_20261210_all.json")
UDESK_FILE = os.path.join(config.VOC_DIR, "udesk_20261206_20261210_all.csv")
EVIDENCE_FILE = os.path.join(config.VOC_DIR, "evidence_index.csv")
ACTIONS_FILE = os.path.join(config.VOC_DIR, "actions.json")

_LOCK = threading.RLock()
_CACHE: dict | None = None
_CACHE_SIGNATURE: tuple | None = None


def _signature() -> tuple:
    paths = [EVIDENCE_FILE, ACTIONS_FILE, *_qiyu_files(), *_udesk_files()]
    return tuple(
        (
            path,
            os.path.getmtime(path) if os.path.exists(path) else 0,
            os.path.getsize(path) if os.path.exists(path) else 0,
        )
        for path in paths
    )


def _qiyu_files() -> list[str]:
    return sorted(glob.glob(os.path.join(config.VOC_DIR, "qiyu_*_all.json")))


def _udesk_files() -> list[str]:
    return sorted(glob.glob(os.path.join(config.VOC_DIR, "udesk_*_all.csv")))


def _parse_qiyu_datetime(value: str) -> datetime | None:
    value = str(value or "").strip()
    match = re.match(r"(\d{2})-(\d{2})\s+(\d{2}):(\d{2})", value)
    if not match:
        return None
    month, day, hour, minute = map(int, match.groups())
    return datetime(2026, month, day, hour, minute)


def _parse_udesk_datetime(value: str) -> datetime | None:
    try:
        return datetime.strptime(str(value or "")[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _seconds(value: str) -> int | None:
    text = str(value or "").strip()
    if not text or text in {"--", "-"}:
        return None
    parts = text.split(":")
    if parts and all(part.isdigit() for part in parts):
        numbers = [int(part) for part in parts]
        if len(numbers) == 3:
            return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
        if len(numbers) == 2:
            return numbers[0] * 60 + numbers[1]
    total = 0
    units = (("小时", 3600), ("分", 60), ("秒", 1))
    matched = False
    for unit, factor in units:
        match = re.search(rf"(\d+)\s*{unit}", text)
        if match:
            total += int(match.group(1)) * factor
            matched = True
    return total if matched else None


def _project_from_qiyu(category: str) -> str | None:
    if "超能下蛋鸭" in category:
        return "egg_duck"
    if "一路狂飙" in category:
        return "speed_rush"
    return None


def _project_from_udesk(source_plugin: str) -> str | None:
    if "超能下蛋鸭" in source_plugin:
        return "egg_duck"
    if "一路狂飙" in source_plugin:
        return "speed_rush"
    return None


def _severity_for_alarm(alarm: str) -> str:
    if "满意度警报" in alarm or "敏感词" in alarm:
        return "P1"
    if "响应超时" in alarm or "对话超时" in alarm:
        return "P2"
    return "P3"


def _load_qiyu() -> tuple[list[dict], dict]:
    paths = _qiyu_files()
    if not paths:
        return [], {"raw": 0, "unique": 0, "duplicates_removed": 0}
    raw_rows = []
    for path in paths:
        with open(path, "r", encoding="utf-8") as handle:
            raw_rows.extend(json.load(handle))
    seen = set()
    rows = []
    for raw in raw_rows:
        sid = str(raw.get("sid") or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        project = _project_from_qiyu(str(raw.get("category") or ""))
        if not project:
            continue
        occurred = _parse_qiyu_datetime(str(raw.get("start") or raw.get("time") or ""))
        if not occurred:
            continue
        alarm = str(raw.get("alarm") or "").strip()
        rows.append({
            "platform": "qiyu",
            "platform_name": "七鱼",
            "session_id": sid,
            "project": project,
            "occurred_at": occurred,
            "date": occurred.date().isoformat(),
            "channel": str(raw.get("source") or "七鱼"),
            "agent": str(raw.get("agent") or ""),
            "category": str(raw.get("category") or ""),
            "topic": str(raw.get("category") or ""),
            "sentiment": "",
            "satisfaction": str(raw.get("satisfaction") or ""),
            "resolved": str(raw.get("agent_resolve") or ""),
            "first_resolved": str(raw.get("first_resolve") or ""),
            "alarm": alarm,
            "alarm_level": _severity_for_alarm(alarm) if alarm and alarm != "--" else "",
            "first_response_sec": _seconds(str(raw.get("response_time") or "")),
            "duration_sec": None,
            "turn_count": int(raw.get("turns") or 0),
            "agent_messages": int(raw.get("agent_msgs") or 0),
            "customer_messages": int(raw.get("visitor_msgs") or 0),
            "source_plugin": "",
        })
    return rows, {
        "raw": len(raw_rows),
        "unique": len(rows),
        "duplicates_removed": max(0, len(raw_rows) - len(seen)),
    }


def _load_udesk() -> tuple[list[dict], dict]:
    paths = _udesk_files()
    if not paths:
        return [], {"raw": 0, "target": 0}
    raw_rows = []
    for path in paths:
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            raw_rows.extend(csv.DictReader(handle))
    rows = []
    seen = set()
    for raw in raw_rows:
        plugin = str(raw.get("来源插件") or "")
        project = _project_from_udesk(plugin)
        if not project:
            continue
        sid = str(raw.get("对话ID") or "")
        if not sid or sid in seen:
            continue
        occurred = _parse_udesk_datetime(str(raw.get("对话开始时间") or ""))
        if not occurred:
            continue
        seen.add(sid)
        alarm = str(raw.get("报警项") or "").strip()
        rows.append({
            "platform": "udesk",
            "platform_name": "UDesk",
            "session_id": sid,
            "project": project,
            "occurred_at": occurred,
            "date": occurred.date().isoformat(),
            "channel": plugin,
            "agent": str(raw.get("客服") or ""),
            "category": str(raw.get("主题") or ""),
            "topic": "",
            "sentiment": str(raw.get("客户情绪") or ""),
            "satisfaction": str(raw.get("满意度-服务评价") or ""),
            "resolved": str(raw.get("对话结束方式") or ""),
            "first_resolved": "",
            "alarm": alarm,
            "alarm_level": _severity_for_alarm(alarm) if alarm else "",
            "first_response_sec": _seconds(str(raw.get("首次响应时间(时分秒)") or "")),
            "duration_sec": _seconds(str(raw.get("持续时间(时分秒)") or "")),
            "turn_count": 0,
            "agent_messages": int(raw.get("客服消息数") or 0),
            "customer_messages": int(raw.get("对话客户消息数") or 0),
            "source_plugin": plugin,
            "daily_dialog_count": int(raw.get("当日对话次数") or 0),
            "ticket_count": int(raw.get("工单数量") or 0),
        })
    return rows, {"raw": len(raw_rows), "target": len(rows)}


def _load_evidence() -> dict[str, dict]:
    if not os.path.exists(EVIDENCE_FILE):
        return {}
    with open(EVIDENCE_FILE, "r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    evidence = {}
    for row in rows:
        key = str(row.get("证据标识") or "")
        if key:
            evidence[key] = {
                "id": key,
                "platform": row.get("平台") or "",
                "project": row.get("项目") or "",
                "type": row.get("统计类型") or "",
                "time": row.get("发生时间") or "",
                "sample": row.get("样本量") or "",
                "statistic": row.get("统计数据") or "",
                "summary": row.get("证据摘要") or "",
                "grade": row.get("证据等级") or "",
                "judgement": row.get("当前判断") or "",
                "pending": row.get("待甲方核实") or "",
            }
    return evidence


DEFAULT_ACTIONS = [
    {
        "id": "egg-star-incident",
        "project": "egg_duck",
        "priority": "P1",
        "title": "发布星际异常问题清单与补偿口径",
        "impact": "付费权益、玩家信任与高价值用户流失",
        "owner": "待甲方确认",
        "due": "",
        "status": "待确认",
    },
    {
        "id": "egg-resource-audit",
        "project": "egg_duck",
        "priority": "P1",
        "title": "核查燃料、锁定卡片与活动材料流水",
        "impact": "资源争议、回档公平性和重复投诉",
        "owner": "待甲方确认",
        "due": "",
        "status": "待确认",
    },
    {
        "id": "speed-battle-defect",
        "project": "speed_rush",
        "priority": "P1",
        "title": "复现僵尸斗战场卡牌缺口",
        "impact": "对局公平、掉分局与负面情绪扩散",
        "owner": "待甲方确认",
        "due": "",
        "status": "待确认",
    },
    {
        "id": "speed-channel-matrix",
        "project": "speed_rush",
        "priority": "P1",
        "title": "统一小程序、APP 与账号换绑说明",
        "impact": "下载、登录和转端失败造成的用户流失",
        "owner": "待甲方确认",
        "due": "",
        "status": "待确认",
    },
    {
        "id": "self-service-benefits",
        "project": "all",
        "priority": "P2",
        "title": "将礼包、累充和空投转为自助查询",
        "impact": "减少重复进线，释放客服处理真实异常的时间",
        "owner": "待甲方确认",
        "due": "",
        "status": "待确认",
    },
]


def _load_actions() -> list[dict]:
    if not os.path.exists(ACTIONS_FILE):
        config.write_json(ACTIONS_FILE, DEFAULT_ACTIONS)
        return [dict(item) for item in DEFAULT_ACTIONS]
    try:
        rows = config.read_json(ACTIONS_FILE)
    except (OSError, ValueError):
        rows = []
    by_id = {str(item.get("id")): item for item in rows if item.get("id")}
    merged = []
    for default in DEFAULT_ACTIONS:
        merged.append({**default, **by_id.get(default["id"], {})})
    for key, item in by_id.items():
        if key not in {row["id"] for row in DEFAULT_ACTIONS}:
            merged.append(item)
    return merged


def _load() -> dict:
    global _CACHE, _CACHE_SIGNATURE
    with _LOCK:
        signature = _signature()
        if _CACHE is not None and signature == _CACHE_SIGNATURE:
            return _CACHE
        qiyu, qiyu_meta = _load_qiyu()
        udesk, udesk_meta = _load_udesk()
        _CACHE = {
            "rows": qiyu + udesk,
            "qiyu": qiyu,
            "udesk": udesk,
            "qiyu_meta": qiyu_meta,
            "udesk_meta": udesk_meta,
            "evidence": _load_evidence(),
            "actions": _load_actions(),
        }
        _CACHE_SIGNATURE = signature
        return _CACHE


def _bucket_day(value: date) -> date:
    return value


def _bucket_week(value: date) -> date:
    return value - timedelta(days=value.weekday())


def _bucket_month(value: date) -> date:
    return value.replace(day=1)


def _bucket(value: str, grain: str) -> tuple[str, str]:
    current = date.fromisoformat(value)
    bucket = {"day": _bucket_day, "week": _bucket_week, "month": _bucket_month}.get(
        grain, _bucket_day
    )(current)
    if grain == "week":
        end = bucket + timedelta(days=6)
        return bucket.isoformat(), f"{bucket:%m/%d}—{end:%m/%d}"
    if grain == "month":
        return bucket.isoformat(), f"{bucket:%Y 年 %m 月}"
    return bucket.isoformat(), f"{bucket:%m/%d}"


def _is_negative(row: dict) -> bool:
    return row.get("sentiment") in {"抱怨", "生气"}


def _project_name(project: str) -> str:
    if project == "all":
        return "双项目"
    return PROJECTS.get(project, {}).get("name", project)


ISSUE_DEFS = {
    "egg_duck": [
        {
            "id": "egg-star",
            "title": "星际远征改版与资源异常",
            "priority": "P1",
            "terms": ("星际", "1209维护反馈"),
            "impact": "付费权益、规则信任与高价值玩家流失",
            "signal": "补偿资格、燃料恢复、锁定卡片与占坑规则集中出现",
            "action": "发布已确认问题清单、补偿条件和资源流水查询",
            "evidence": ("QIYU-EGG-1209", "DEMO-EGG-001", "DEMO-EGG-002"),
            "grade": "A+B",
        },
        {
            "id": "egg-benefits",
            "title": "礼包与累计充值权益",
            "priority": "P2",
            "terms": ("半月礼包", "累充", "生日礼包"),
            "impact": "客服工时与玩家对权益到账的确定感",
            "signal": "领取方式、兑换码、充值进度与奖励到账查询为主",
            "action": "增加游戏内权益中心、下一档门槛与到账状态",
            "evidence": ("QIYU-EGG-RECHARGE",),
            "grade": "A+B",
        },
        {
            "id": "egg-access",
            "title": "账号、登录与客户端访问",
            "priority": "P1",
            "terms": ("帐号咨询", "客户端更新", "APP咨询", "ios上架", "开服时间"),
            "impact": "首次进入和跨渠道登录，直接影响激活与留存",
            "signal": "换绑验证码、微信/手机号登录、iOS 与小程序关系不清",
            "action": "统一渠道兼容矩阵和换绑验证码失败处理",
            "evidence": ("DEMO-EGG-003",),
            "grade": "A+B",
        },
        {
            "id": "egg-anomaly",
            "title": "游戏异常与资源损失",
            "priority": "P1",
            "terms": ("游戏异常", "活动问题"),
            "impact": "道具损失、对局体验与补偿争议",
            "signal": "锁定卡片合成、闪退、联合作战卡顿和活动数据异常",
            "action": "统一案件字段并核对资源日志",
            "evidence": ("DEMO-EGG-002",),
            "grade": "A+B",
        },
    ],
    "speed_rush": [
        {
            "id": "speed-gameplay",
            "title": "玩法机制与关卡规则",
            "priority": "P2",
            "terms": ("玩法功能咨询", "反馈建议/功能玩法建议"),
            "impact": "理解成本、上手门槛和玩法流失",
            "signal": "51禁区、芯片、机兵、载具、符文与竞技场规则",
            "action": "制作带示例和例外的机制规则卡",
            "evidence": ("QIYU-SPEED-MECHANIC",),
            "grade": "A+B",
        },
        {
            "id": "speed-airdrop",
            "title": "空投 2.0 与活动领取",
            "priority": "P2",
            "terms": ("空投2.0",),
            "impact": "活动参与感与人工查询成本",
            "signal": "活动入口、空投领取和到账状态",
            "action": "开放自助领取与到账状态",
            "evidence": ("QIYU-SPEED-AIRDROP",),
            "grade": "A+B",
        },
        {
            "id": "speed-anomaly",
            "title": "游戏异常与性能问题",
            "priority": "P1",
            "terms": ("游戏异常", "游戏卡顿", "闪退"),
            "impact": "对局公平、掉分、设备兼容与高付费玩家流失",
            "signal": "僵尸斗战场卡牌缺口、闪退和活动异常",
            "action": "采集对局 ID、设备、版本与录屏，建立研发证据包",
            "evidence": ("DEMO-SPEED-001", "DEMO-SPEED-002", "UDESK-SPEED-NEG"),
            "grade": "A+B",
        },
        {
            "id": "speed-account",
            "title": "下载、转端与账号封禁",
            "priority": "P1",
            "terms": ("客户端咨询", "账号是否互通", "转App", "账号被封", "换绑账号"),
            "impact": "无法进入游戏、账号争议和付费用户流失",
            "signal": "小程序转 APP、苹果/安卓互通、禁言申诉与验证码",
            "action": "统一账号矩阵；处罚展示违规类型、时限和申诉入口",
            "evidence": ("DEMO-EGG-003", "UDESK-SPEED-NEG"),
            "grade": "A+B",
        },
        {
            "id": "speed-fairness",
            "title": "抽奖概率与公平感",
            "priority": "P2",
            "terms": ("抽奖概率", "概率"),
            "impact": "付费公平感、投诉与外部舆情",
            "signal": "保底进度、抽取记录和概率解释需求",
            "action": "提供个人抽取记录与保底进度查询",
            "evidence": ("UDESK-SPEED-NEG",),
            "grade": "A+B",
        },
    ],
}


def _filter_rows(rows: list[dict], project: str, start: str, end: str) -> list[dict]:
    output = []
    for row in rows:
        if project != "all" and row["project"] != project:
            continue
        if start and row["date"] < start:
            continue
        if end and row["date"] > end:
            continue
        output.append(row)
    return output


def _period_summary(rows: list[dict]) -> dict:
    qiyu = [row for row in rows if row["platform"] == "qiyu"]
    udesk = [row for row in rows if row["platform"] == "udesk"]
    negative = sum(_is_negative(row) for row in udesk)
    alarms = sum(bool(row["alarm"]) for row in rows if row["alarm"] not in {"", "--", "-"})
    rated = [row for row in rows if row["satisfaction"] in {"满意", "一般", "不满意"}]
    first_resolve = [row for row in qiyu if row["first_resolved"] in {"是", "否"}]
    first_resolution_rate = (
        round(
            sum(row["first_resolved"] == "是" for row in first_resolve)
            / len(first_resolve)
            * 100,
            1,
        )
        if first_resolve
        else None
    )
    return {
        "sessions": len(rows),
        "qiyu": len(qiyu),
        "udesk": len(udesk),
        "negative": negative,
        "negative_rate": round(negative / len(udesk) * 100, 1) if udesk else 0,
        "alarms": alarms,
        "alarm_rate": round(alarms / len(rows) * 100, 1) if rows else 0,
        "rated": len(rated),
        "rated_satisfied": sum(row["satisfaction"] == "满意" for row in rated),
        "first_resolution_rate": first_resolution_rate,
    }


def _trend(rows: list[dict], grain: str) -> list[dict]:
    buckets: dict[str, dict] = {}
    for row in rows:
        key, label = _bucket(row["date"], grain)
        item = buckets.setdefault(
            key,
            {
                "key": key,
                "label": label,
                "egg_duck": 0,
                "speed_rush": 0,
                "total": 0,
                "qiyu": 0,
                "udesk": 0,
                "negative": 0,
                "alarms": 0,
            },
        )
        item[row["project"]] += 1
        item["total"] += 1
        item[row["platform"]] += 1
        item["negative"] += int(_is_negative(row))
        item["alarms"] += int(bool(row["alarm"]) and row["alarm"] not in {"", "--", "-"})
    output = sorted(buckets.values(), key=lambda item: item["key"])
    for index, item in enumerate(output):
        if index and output[index - 1]["total"]:
            item["change_pct"] = round(
                (item["total"] - output[index - 1]["total"])
                / output[index - 1]["total"]
                * 100,
                1,
            )
        else:
            item["change_pct"] = None
    return output


def _issue_rows(rows: list[dict], project: str, evidence: dict[str, dict]) -> list[dict]:
    qiyu = [row for row in rows if row["platform"] == "qiyu"]
    output = []
    project_ids = list(PROJECTS) if project == "all" else [project]
    for project_id in project_ids:
        project_rows = [row for row in qiyu if row["project"] == project_id]
        for definition in ISSUE_DEFS[project_id]:
            matched = [
                row for row in project_rows
                if any(term in row["category"] for term in definition["terms"])
            ]
            if not matched:
                continue
            source_evidence = [
                {
                    **evidence[key],
                    "key": key,
                    "reference_only": True,
                    "evidence_scope": "历史参考案例，不代表本次统计周期的原始会话正文",
                }
                for key in definition["evidence"]
                if key in evidence
            ]
            output.append({
                **definition,
                "project": project_id,
                "project_name": PROJECTS[project_id]["name"],
                "sessions": len(matched),
                "share": round(len(matched) / max(1, len(project_rows)) * 100, 1),
                "source_scope": "七鱼业务分类",
                "evidence_scope": "分类统计为当前周期；所附证据为历史参考案例，待结合完整原始会话核实",
                "evidence": source_evidence,
                "first_date": min(row["date"] for row in matched),
                "last_date": max(row["date"] for row in matched),
            })
    return sorted(
        output,
        key=lambda item: ({"P1": 0, "P2": 1, "P3": 2}.get(item["priority"], 9), -item["sessions"]),
    )


def _project_stats(rows: list[dict]) -> list[dict]:
    output = []
    for project_id, project in PROJECTS.items():
        project_rows = [row for row in rows if row["project"] == project_id]
        if not project_rows:
            continue
        stats = _period_summary(project_rows)
        channels = Counter(row["source_plugin"] for row in project_rows if row["source_plugin"])
        output.append({
            "id": project_id,
            "name": project["name"],
            **stats,
            "channels": [{"name": key, "sessions": value} for key, value in channels.most_common()],
        })
    return output


def _quality(rows: list[dict], data: dict) -> dict:
    selected_qiyu = [row for row in rows if row["platform"] == "qiyu"]
    selected_udesk = [row for row in rows if row["platform"] == "udesk"]
    all_qiyu = data["qiyu"]
    all_udesk = data["udesk"]
    all_dates = [row["date"] for row in data["rows"]]
    return {
        "qiyu_raw": data["qiyu_meta"]["raw"],
        "qiyu_unique_total": len(all_qiyu),
        "qiyu_selected": len(selected_qiyu),
        "qiyu_duplicates_removed": data["qiyu_meta"]["duplicates_removed"],
        "udesk_all_business": data["udesk_meta"]["raw"],
        "udesk_target_total": len(all_udesk),
        "udesk_selected": len(selected_udesk),
        "target_total": len(data["rows"]),
        "selected_total": len(rows),
        "unique_session_ids": len({(row["platform"], row["session_id"]) for row in rows}),
        "date_min": min(all_dates) if all_dates else "",
        "date_max": max(all_dates) if all_dates else "",
        "rule": "七鱼按项目分类筛选并按会话ID去重；UDesk按来源插件识别项目。",
        "limitation": "UDesk导出不含正文，主题分析以七鱼分类及重点会话证据为主。",
    }


def _checksums() -> dict:
    output = {}
    for key, paths in {
        "qiyu": _qiyu_files(),
        "udesk": _udesk_files(),
        "evidence": [EVIDENCE_FILE],
    }.items():
        paths = [path for path in paths if os.path.exists(path)]
        if not paths:
            output[key] = ""
            continue
        digest = hashlib.sha256()
        for path in paths:
            digest.update(os.path.basename(path).encode("utf-8"))
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
        output[key] = digest.hexdigest().upper()
    return output


def report(grain: str = "day", project: str = "all", audience: str = "client",
           start: str = "", end: str = "") -> dict:
    data = _load()
    grain = grain if grain in {"day", "week", "month"} else "day"
    project = project if project in {"all", *PROJECTS.keys()} else "all"
    rows = data["rows"]
    if not start:
        start = min(row["date"] for row in rows) if rows else ""
    if not end:
        end = max(row["date"] for row in rows) if rows else ""
    filtered = _filter_rows(rows, project, start, end)
    actions = [
        item for item in data["actions"]
        if item.get("project") in {"all", project} or project == "all"
    ]
    result = {
        "ok": True,
        "audience": audience,
        "grain": grain,
        "project": project,
        "project_name": _project_name(project),
        "range": {"start": start, "end": end},
        "summary": _period_summary(filtered),
        "projects": _project_stats(filtered),
        "trend": _trend(filtered, grain),
        "daily": _trend(filtered, "day"),
        "issues": _issue_rows(filtered, project, data["evidence"]),
        "actions": actions,
    }
    if audience == "internal":
        result["quality"] = _quality(filtered, data)
        result["checksums"] = _checksums()
        result["source_counts"] = {
            "qiyu": len([row for row in filtered if row["platform"] == "qiyu"]),
            "udesk": len([row for row in filtered if row["platform"] == "udesk"]),
        }
    return result


def update_action(action_id: str, payload: dict) -> dict:
    with _LOCK:
        actions = _load_actions()
        target = next((item for item in actions if item.get("id") == action_id), None)
        if not target:
            raise KeyError("客户之声决策不存在")
        for key in ("owner", "due", "status", "note"):
            if key in payload:
                target[key] = str(payload.get(key) or "").strip()[:200]
        config.write_json(ACTIONS_FILE, actions)
        global _CACHE, _CACHE_SIGNATURE
        _CACHE = None
        _CACHE_SIGNATURE = None
        return target


def export_csv(grain: str = "day", project: str = "all",
               start: str = "", end: str = "") -> str:
    result = report(grain=grain, project=project, audience="client", start=start, end=end)
    lines = ["维度,时间,超能下蛋鸭,一路狂飙,总会话,七鱼,UDesk,负向情绪,报警"]
    for item in result["trend"]:
        lines.append(",".join(str(part) for part in (
            result["grain"], item["label"], item["egg_duck"], item["speed_rush"],
            item["total"], item["qiyu"], item["udesk"], item["negative"], item["alarms"],
        )))
    return "\n".join(lines) + "\n"


def service_report(project: str, days: int = 7, today: date | None = None) -> dict:
    """A single project's completed calendar days. Never return raw rows or evidence."""
    if project not in PROJECTS or days not in (7, 30):
        raise ValueError("无效的项目或周期")
    today = today or date.today()
    rows = _filter_rows(_load()["rows"], project, "", (today - timedelta(days=1)).isoformat())

    def period(end):
        start = end - timedelta(days=days)
        subset = [row for row in rows if start.isoformat() <= row["date"] < end.isoformat()]
        summary = _period_summary(subset)
        rated = summary["rated"]
        summary.update(
            start=start.isoformat(), end=(end - timedelta(days=1)).isoformat(),
            covered_days=len({row["date"] for row in subset}),
            satisfaction=round(summary["rated_satisfied"] / rated * 100, 1) if rated else None,
            resolution_samples=sum(row["platform"] == "qiyu" and row["first_resolved"] in {"是", "否"}
                                   for row in subset),
        )
        for key, denominator in (("alarm_rate", "sessions"), ("negative_rate", "udesk")):
            if not summary[denominator]:
                summary[key] = None
        return subset, summary

    current, summary = period(today)
    _, previous = period(today - timedelta(days=days))
    issues = _issue_rows(current, project, {})
    # Titles, impact and suggested decisions come from the curated taxonomy.
    # No action owners, notes, chat excerpts or historical examples are included.
    return {
        "project": project, "name": PROJECTS[project]["name"], "days": days,
        "latest": max((row["date"] for row in rows), default=""),
        "current": summary, "previous": previous,
        "trend": [{"date": day, "sessions": count} for day, count in
                  sorted(Counter(row["date"] for row in current).items())],
        "decisions": [{key: item[key] for key in
                       ("title", "priority", "sessions", "share", "impact", "action")}
                      for item in issues[:5]],
    }
