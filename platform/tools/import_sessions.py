"""导入真实会话：CSV / Excel / JSONL -> data/sessions/<project>.jsonl

支持三种来源：
1. 客服系统导出（CSV/Excel，一行一条消息，带会话ID和发送方）
2. 标准 JSONL（已经是我们格式）
3. 纯文本对话记录（每行「客户：xxx」/「坐席：xxx」）

用法：
    python tools/import_sessions.py --project egg_duck --file 导出.csv
    python tools/import_sessions.py --project egg_duck --file 导出.csv --encoding gbk
    python tools/import_sessions.py --project egg_duck --file 导出.xlsx --sheet Sheet1
    python tools/import_sessions.py --project egg_duck --file chat.txt --text

列名自动识别，认不出来时手动指定：
    --col-session 会话ID --col-role 发送方 --col-text 内容 --col-time 时间 --col-agent 客服
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from bpo import config  # noqa: E402

SESSION_KEYS = ["会话id", "会话编号", "sessionid", "session_id", "对话id", "咨询id", "ticketid", "工单号"]
ROLE_KEYS = ["发送方", "角色", "role", "方向", "direction", "sender", "发送者", "消息来源"]
TEXT_KEYS = ["内容", "消息内容", "content", "text", "消息", "聊天内容", "msg", "body"]
TIME_KEYS = ["时间", "发送时间", "time", "timestamp", "created_at", "日期", "创建时间"]
AGENT_KEYS = ["客服", "坐席", "agent", "客服昵称", "接待客服", "工号", "客服id"]

CUSTOMER_VALUES = ["客户", "用户", "访客", "玩家", "user", "customer", "visitor", "买家", "1", "in"]
AGENT_VALUES = ["客服", "坐席", "agent", "service", "卖家", "0", "out", "客服消息"]


def find_col(headers: list[str], keys: list[str]) -> str | None:
    low = {h.lower().strip(): h for h in headers}
    for k in keys:
        if k in low:
            return low[k]
    for h in headers:
        hl = h.lower().strip()
        for k in keys:
            if k in hl:
                return h
    return None


def to_role(v: str) -> str:
    v = (v or "").strip().lower()
    if v in [x.lower() for x in CUSTOMER_VALUES]:
        return "customer"
    if v in [x.lower() for x in AGENT_VALUES]:
        return "agent"
    if "customer" in v or "user" in v or "客" in v or "玩家" in v:
        return "customer"
    if "agent" in v or "service" in v or "坐" in v or "客服" in v:
        return "agent"
    return "customer"


def read_rows(path: str, encoding: str, sheet: str | None) -> list[dict]:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(c or "").strip() for c in rows[0]]
        return [dict(zip(headers, r)) for r in rows[1:] if any(r)]
    if ext == ".jsonl":
        out = []
        with open(path, "r", encoding=encoding) as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out
    if ext == ".json":
        with open(path, "r", encoding=encoding) as f:
            data = json.load(f)
        return data if isinstance(data, list) else data.get("data", [])
    with open(path, "r", encoding=encoding, newline="") as f:
        return list(csv.DictReader(f))


def build_sessions(rows: list[dict], cols: dict, project: str) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in rows:
        sid = str(r.get(cols["session"]) or "").strip()
        text = str(r.get(cols["text"]) or "").strip()
        if not sid or not text:
            continue
        role = to_role(str(r.get(cols["role"]) or "")) if cols.get("role") else "customer"
        ts = r.get(cols["time"]) if cols.get("time") else None
        agent = str(r.get(cols["agent"]) or "") if cols.get("agent") else ""
        s = groups.setdefault(sid, {"id": sid, "project": project, "messages": [],
                                    "agent": agent, "channel": "", "start": ts})
        s["messages"].append({"role": role, "text": text, "ts": 0})
        if agent and not s["agent"]:
            s["agent"] = agent
        if ts and not s["start"]:
            s["start"] = ts
    # ts 重新按顺序编号（真实时间差需要时再处理）
    for s in groups.values():
        for i, m in enumerate(s["messages"]):
            m["ts"] = i
        s["intent"] = ""
        s["resolved"] = True
        s["csat"] = None
        s["resolve_reason"] = ""
    return list(groups.values())


def build_from_text(path: str, project: str, encoding: str) -> list[dict]:
    sessions, cur = [], None
    for line in open(path, "r", encoding=encoding):
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(客户|用户|访客|玩家|客服|坐席|agent|customer)\s*[:：]\s*(.+)$", line, re.I)
        if not m:
            continue
        role = "customer" if m.group(1).lower() in ("客户", "用户", "访客", "玩家", "customer") else "agent"
        if cur is None:
            cur = {"id": f"{project}-{len(sessions)+1:04d}", "project": project,
                   "messages": [], "agent": "", "channel": "", "start": None,
                   "intent": "", "resolved": True, "csat": None, "resolve_reason": ""}
        if role == "customer" and cur["messages"] and cur["messages"][-1]["role"] == "customer":
            sessions.append(cur)
            cur = {"id": f"{project}-{len(sessions)+1:04d}", "project": project,
                   "messages": [], "agent": "", "channel": "", "start": None,
                   "intent": "", "resolved": True, "csat": None, "resolve_reason": ""}
        cur["messages"].append({"role": role, "text": m.group(2).strip(), "ts": len(cur["messages"])})
    if cur and cur["messages"]:
        sessions.append(cur)
    return sessions


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, help="项目 id，如 egg_duck")
    ap.add_argument("--file", required=True)
    ap.add_argument("--encoding", default="utf-8-sig")
    ap.add_argument("--sheet", default=None)
    ap.add_argument("--text", action="store_true", help="纯文本对话记录")
    ap.add_argument("--col-session"); ap.add_argument("--col-role")
    ap.add_argument("--col-text"); ap.add_argument("--col-time")
    ap.add_argument("--col-agent")
    ap.add_argument("--append", action="store_true", help="追加而不是覆盖")
    args = ap.parse_args()

    if args.text:
        sessions = build_from_text(args.file, args.project, args.encoding)
    else:
        rows = read_rows(args.file, args.encoding, args.sheet)
        if not rows:
            print("文件为空或读取失败")
            return
        headers = list(rows[0].keys())
        cols = {
            "session": args.col_session or find_col(headers, SESSION_KEYS),
            "role": args.col_role or find_col(headers, ROLE_KEYS),
            "text": args.col_text or find_col(headers, TEXT_KEYS),
            "time": args.col_time or find_col(headers, TIME_KEYS),
            "agent": args.col_agent or find_col(headers, AGENT_KEYS),
        }
        print("识别到的列：", {k: v for k, v in cols.items() if v})
        missing = [k for k in ("session", "text") if not cols.get(k)]
        if missing:
            print(f"缺少必需列：{missing}，请用 --col-session / --col-text 指定。可用列名：{headers}")
            return
        sessions = build_sessions(rows, cols, args.project)

    if not sessions:
        print("没有解析出会话，检查文件格式或列映射")
        return

    target = config.session_file(args.project)
    existing = [] if not args.append else config.read_jsonl(target)
    config.write_jsonl(target, existing + sessions)
    msg = sum(len(s["messages"]) for s in sessions)
    print(f"已导入 {len(sessions)} 个会话 / {msg} 条消息 -> {target}")


if __name__ == "__main__":
    main()
