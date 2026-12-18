"""任务闭环：mock 业务系统 API（订单/退款/物流/充值/封号申诉/道具找回）。

真实落地时把这里换成甲方只读/写接口，函数签名与返回结构保持不变。
"""
from __future__ import annotations

import hashlib
import re

ORDER_RE = re.compile(r"(?:A|ORD)?(\d{8,16})")
UID_RE = re.compile(r"(?:uid|UID|账号|ID)[:：\s]*(\d{6,12})")


def _h(s: str, mod: int) -> int:
    return int(hashlib.md5(s.encode("utf-8")).hexdigest(), 16) % mod


def _pick(seed: str, options: list):
    return options[_h(seed, len(options))]


def extract_order_id(text: str) -> str | None:
    m = ORDER_RE.search(text)
    return m.group(0) if m else None


def extract_uid(text: str) -> str | None:
    m = UID_RE.search(text)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{8,10})\b", text)
    return m.group(1) if m else None


def order_query(order_id: str | None) -> dict:
    oid = order_id or "UNKNOWN"
    return {
        "action": "order_query",
        "ok": True,
        "order_id": oid,
        "status": _pick(oid, ["已签收", "运输中", "待发货", "已发货"]),
        "carrier": _pick(oid, ["中通", "圆通", "顺丰", "韵达"]),
        "tracking": "SF" + str(_h(oid, 10**10)).zfill(10),
        "eta": _pick(oid, ["今天 18:00 前", "明天下午", "1-2 天内", "已到驿站"]),
    }


def logistics(order_id: str | None) -> dict:
    return order_query(order_id)


def refund(order_id: str | None, reason: str = "") -> dict:
    oid = order_id or "UNKNOWN"
    return {
        "action": "refund",
        "ok": True,
        "order_id": oid,
        "refund_no": "RF" + str(_h(oid + "rf", 10**10)).zfill(10),
        "amount": round(39 + _h(oid, 400) + 0.9, 2),
        "eta_hours": _pick(oid, [24, 48, 72]),
        "status": "已提交，待商家审核",
    }


def address_change(order_id: str | None, new_addr: str = "") -> dict:
    oid = order_id or "UNKNOWN"
    return {
        "action": "address_change",
        "ok": bool(new_addr),
        "order_id": oid,
        "status": "已修改" if new_addr else "缺少新地址",
        "note": "仅未发货订单可改，已发货需联系快递转寄",
    }


def invoice(order_id: str | None, title: str = "") -> dict:
    oid = order_id or "UNKNOWN"
    return {"action": "invoice", "ok": True, "order_id": oid,
            "invoice_no": "INV" + str(_h(oid + "inv", 10**8)).zfill(8),
            "eta_hours": 24, "status": "已提交开票"}


def recharge_query(uid: str | None) -> dict:
    u = uid or "UNKNOWN"
    rec = _pick(u, ["2026-12-09 21:14 648元 已到账", "2026-12-10 10:02 30元 已到账",
                    "2026-12-08 19:40 128元 处理中"])
    status = "已到账" if "已到账" in rec else "处理中（银行通道延迟，2 小时内自动补单）"
    return {
        "action": "recharge_query",
        "ok": True,
        "uid": u,
        "last_recharge": rec,
        "status": status,
    }


def ban_appeal(uid: str | None, reason: str = "") -> dict:
    u = uid or "UNKNOWN"
    return {
        "action": "ban_appeal",
        "ok": True,
        "uid": u,
        "appeal_no": "AP" + str(_h(u + "ap", 10**8)).zfill(8),
        "eta_hours": 48,
        "status": "申诉已提交，安全团队 48 小时内复核",
    }


def item_recover(uid: str | None, item: str = "") -> dict:
    u = uid or "UNKNOWN"
    return {"action": "item_recover", "ok": True, "uid": u,
            "ticket_no": "IT" + str(_h(u + "it", 10**8)).zfill(8),
            "eta_hours": 24, "status": "道具核查工单已提交"}


def account_recover(uid: str | None) -> dict:
    u = uid or "UNKNOWN"
    return {"action": "account_recover", "ok": True, "uid": u,
            "status": "已进入账号找回流程", "next": "请提供注册手机号后 4 位与最近一次充值金额"}


def report_cheat(uid: str | None, target: str = "") -> dict:
    u = uid or "UNKNOWN"
    return {"action": "report_cheat", "ok": True, "uid": u,
            "report_no": "RC" + str(_h(u + "rc", 10**8)).zfill(8),
            "status": "举报已受理，反外挂系统将复核"}


ACTION_MAP = {
    "order_query": order_query,
    "logistics": logistics,
    "refund": refund,
    "address_change": address_change,
    "invoice": invoice,
    "recharge_query": recharge_query,
    "ban_appeal": ban_appeal,
    "item_recover": item_recover,
    "account_recover": account_recover,
    "report_cheat": report_cheat,
}

INTENT_ACTION = {
    "logistics": "logistics",
    "refund": "refund",
    "return": "refund",
    "address_change": "address_change",
    "invoice": "invoice",
    "recharge": "recharge_query",
    "ban_appeal": "ban_appeal",
    "item_lost": "item_recover",
    "account_recover": "account_recover",
    "cheat_report": "report_cheat",
}


ORDER_ACTIONS = ("order_query", "logistics", "refund", "address_change", "invoice")
UID_ACTIONS = ("recharge_query", "ban_appeal", "item_recover", "account_recover", "report_cheat")


def run_action(intent: str, text: str, allowed: list[str]) -> dict | None:
    """按意图调用 mock 接口；缺关键参数时返回追问，不编造业务结果。"""
    name = INTENT_ACTION.get(intent)
    if not name or name not in allowed:
        return None
    order_id = extract_order_id(text)
    uid = extract_uid(text)
    if name in ORDER_ACTIONS and not order_id:
        return {"action": name, "ok": False, "need": "order_id"}
    if name in UID_ACTIONS and not uid:
        return {"action": name, "ok": False, "need": "uid"}

    fn = ACTION_MAP[name]
    if name in ORDER_ACTIONS:
        return fn(order_id)
    if name == "recharge_query":
        return fn(uid)
    if name == "ban_appeal":
        return fn(uid, text)
    if name == "item_recover":
        return fn(uid, text)
    if name == "account_recover":
        return fn(uid)
    if name == "report_cheat":
        return fn(uid, text)
    return None
