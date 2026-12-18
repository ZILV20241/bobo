"""报告输出：HTML 看板 / Markdown 验收报告 / 质检 CSV / VOC 报告。"""
from __future__ import annotations

import csv
import html
import os
from datetime import datetime

from . import config

INDUSTRY_CN = {
    "game": "游戏",
    "ecommerce": "电商",
    "retail": "零售",
    "education": "教育",
}
INTENT_CN = {
    "minor_refund": "未成年退款",
    "ban_appeal": "封号申诉",
    "cheat_report": "外挂举报",
    "ad_reward": "广告奖励",
    "stamina": "体力",
    "gacha": "抽卡概率",
    "save_lost": "存档异常",
    "wx_login": "微信登录",
    "account_recover": "账号找回",
    "price_protection": "价保",
    "address_change": "改地址",
    "invoice": "发票",
    "size": "尺码",
    "exchange": "换货",
    "return": "退货",
    "refund": "退款",
    "item_lost": "道具异常",
    "recharge": "充值到账",
    "event_reward": "活动奖励",
    "game_bug": "游戏异常",
    "logistics": "物流",
    "coupon": "优惠券",
    "complaint": "投诉",
    "greeting": "问候",
    "thanks": "致谢",
    "other": "其他",
}


def industry_name(value: str) -> str:
    return INDUSTRY_CN.get(value, "其他行业")


def intent_name(value: str) -> str:
    return INTENT_CN.get(value, "其他")


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2430;--sub:#64748b;--line:#e6e8ec;
--blue:#2563eb;--green:#16a34a;--amber:#d97706;--red:#dc2626;--violet:#7c3aed}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:24px;margin:0 0 6px}
h2{font-size:17px;margin:28px 0 12px;padding-left:10px;border-left:4px solid var(--blue)}
h3{font-size:14px;margin:0 0 8px;color:var(--sub);font-weight:600}
.sub{color:var(--sub);font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card .k{font-size:12px;color:var(--sub)}
.card .v{font-size:24px;font-weight:700;margin-top:2px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--sub);font-weight:600;background:#fafbfc}
tr:last-child td{border-bottom:none}
.barwrap{background:#eef1f5;border-radius:99px;height:8px;overflow:hidden;min-width:80px}
.bar{height:100%;border-radius:99px}
.metric{display:grid;grid-template-columns:120px 1fr 56px;gap:10px;align-items:center;margin:6px 0}
.metric .m{color:var(--sub);font-size:12px}
.metric .v{text-align:right;font-variant-numeric:tabular-nums;font-size:12px}
.tag{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;font-weight:600}
.A{background:#e7f6ec;color:#166534}.B{background:#e8f0fe;color:#1d4ed8}
.C{background:#fef3c7;color:#92400e}.D{background:#fee2e2;color:#991b1b}.F{background:#7f1d1d;color:#fff}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:760px){.grid2{grid-template-columns:1fr}}
.q{color:var(--sub);font-size:12px}
.pill{background:#f1f5f9;border-radius:6px;padding:1px 6px;font-size:12px;color:#475569}
.foot{margin-top:40px;color:var(--sub);font-size:12px;text-align:center}
"""


def _bar(pct: float, color: str = "#2563eb") -> str:
    w = max(0.0, min(1.0, pct)) * 100
    return f'<div class="barwrap"><div class="bar" style="width:{w:.1f}%;background:{color}"></div></div>'


def _metric(label: str, pct: float, color: str = "#2563eb") -> str:
    return (f'<div class="metric"><div class="m">{html.escape(label)}</div>'
            f'{_bar(pct, color)}<div class="v">{pct*100:.1f}%</div></div>')


def _grade_tag(g: str) -> str:
    return f'<span class="tag {g}">{g}</span>'


def _project_card(pid: str, cfg: dict, ev: dict, qs: dict, v: dict, kb: dict) -> str:
    top_intents = "、".join(
        f"{intent_name(k)}（{n}）" for k, n in v.get("top_intents", [])[:5]
    )
    grades = qs.get("grade_dist", {})
    grade_txt = " ".join(f"{g}:{grades.get(g,0)}" for g in "ABCDF")
    return f"""
    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap">
        <div><b>{html.escape(cfg['name'])}</b> <span class="pill">{html.escape(industry_name(cfg['industry']))}</span>
        <span class="pill">{html.escape(cfg['client'])}</span></div>
        <div class="q">首次响应时限 {cfg.get('sla',{}).get('first_response_sec','-')} 秒</div>
      </div>
      <div class="grid2" style="margin-top:12px">
        <div>
          <h3>验收评估（{ev.get('total',0)} 条测试集）</h3>
          {_metric("意图准确率", ev.get("intent_accuracy", 0), "#2563eb")}
          {_metric("知识命中率", ev.get("kb_hit_rate", 0), "#2563eb")}
          {_metric("答案要点覆盖", ev.get("answer_include_rate", 0), "#2563eb")}
          {_metric("自动回复率", ev.get("auto_rate", 0), "#16a34a")}
          {_metric("建议模式", ev.get("suggest_rate", 0), "#d97706")}
          {_metric("转人工率", ev.get("escalate_rate", 0), "#dc2626")}
        </div>
        <div>
          <h3>全量质检（{qs.get('sessions',0)} 条会话）</h3>
          <div class="metric"><div class="m">平均分</div><div class="barwrap"></div><div class="v">{qs.get('avg_score',0)}</div></div>
          {_metric("及格率", qs.get("pass_rate", 0), "#16a34a")}
          {_metric("红线率", qs.get("auto_fail_rate", 0), "#dc2626")}
          {_metric("首响达标", qs.get("sla_ok_rate", 0), "#2563eb")}
          <div class="q" style="margin-top:8px">等级分布：{grade_txt}</div>
          <div class="q" style="margin-top:8px">知识量：{kb.get('total',0)} 条（L0 {kb.get('by_scope',{}).get('l0',0)} / L1 {kb.get('by_scope',{}).get('l1',0)} / L2 {kb.get('by_scope',{}).get('l2',0)}）</div>
        </div>
      </div>
      <div style="margin-top:10px" class="q">高频意图：{html.escape(top_intents)}</div>
    </div>"""


def render_html(ctx: dict) -> str:
    projects, evals, qa_sum, vocs, kbs = (ctx["projects"], ctx["eval"], ctx["qa_summary"],
                                          ctx["voc"], ctx["kb_stats"])
    n_sessions = sum(v["sessions"] for v in vocs.values())
    avg_qa = sum(q["avg_score"] * q["sessions"] for q in qa_sum.values()) / max(1, n_sessions)
    auto_rate = (sum(e["auto_rate"] * e["total"] for e in evals.values()) /
                 max(1, sum(e["total"] for e in evals.values())))
    fail_rate = sum(q["auto_fail_rate"] * q["sessions"] for q in qa_sum.values()) / max(1, n_sessions)

    cards = f"""
    <div class="cards">
      <div class="card"><div class="k">在管项目</div><div class="v">{len(projects)}</div></div>
      <div class="card"><div class="k">纳入会话</div><div class="v">{n_sessions}</div></div>
      <div class="card"><div class="k">平均质检分</div><div class="v">{avg_qa:.1f}</div></div>
      <div class="card"><div class="k">自动化率</div><div class="v">{auto_rate*100:.1f}%</div></div>
      <div class="card"><div class="k">红线命中率</div><div class="v" style="color:#dc2626">{fail_rate*100:.1f}%</div></div>
    </div>"""

    rows = []
    for pid, cfg in projects.items():
        ev, qs = evals[pid], qa_sum[pid]
        rows.append(f"""<tr>
          <td><b>{html.escape(cfg['name'])}</b></td>
          <td>{ev.get('intent_accuracy',0)*100:.0f}%</td>
          <td>{ev.get('auto_rate',0)*100:.0f}%</td>
          <td>{qs.get('avg_score',0)}</td>
          <td>{qs.get('pass_rate',0)*100:.0f}%</td>
          <td>{qs.get('auto_fail_rate',0)*100:.0f}%</td>
          <td>{qs.get('sla_ok_rate',0)*100:.0f}%</td>
        </tr>""")
    table = f"""<div class="panel"><table>
      <tr><th>项目</th><th>意图准确率</th><th>自动化率</th><th>质检均分</th><th>及格率</th><th>红线率</th><th>首响达标</th></tr>
      {''.join(rows)}</table></div>"""

    cards_html = "".join(_project_card(pid, projects[pid], evals[pid], qa_sum[pid],
                                       vocs[pid], kbs[pid]) for pid in projects)

    gap_rows = "".join(
        f"<tr><td>{html.escape(projects[g['project']]['name'])}</td><td>{g['score']}</td>"
        f"<td>{html.escape(intent_name(g['intent']))}</td><td>{html.escape(g['question'])}</td>"
        f"<td class='q'>{html.escape(g['issue'])}</td></tr>"
        for g in ctx["gaps"]) or "<tr><td colspan=5 class='q'>无</td></tr>"

    neg_rows = []
    for pid, v in vocs.items():
        for s in v["negative_samples"][:3]:
            neg_rows.append(f"<tr><td>{html.escape(projects[pid]['name'])}</td><td>{s['emotion']}</td>"
                            f"<td>{html.escape(s['text'])}</td></tr>")

    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BPO 多项目客服 AI 运营看板</title><style>{CSS}</style></head><body><div class="wrap">
<h1>BPO 多项目客服 AI 运营看板</h1>
<div class="sub">三层知识库 · 项目即配置 · 全量质检 · VOC 洞察　|　生成时间 {ts}</div>
{cards}
<h2>项目对比</h2>
{table}
<h2>分项目明细</h2>
{cards_html}
<h2>知识缺口（低分会话 → 待补知识）</h2>
<div class="panel"><table>
<tr><th>项目</th><th>得分</th><th>意图</th><th>客户原话</th><th>问题点</th></tr>
{gap_rows}</table></div>
<h2>负面情绪样本</h2>
<div class="panel"><table>
<tr><th>项目</th><th>情绪强度</th><th>客户原话</th></tr>
{''.join(neg_rows) or "<tr><td colspan=3 class='q'>无</td></tr>"}</table></div>
<div class="foot">BPO AI Ops Platform · 数据为模拟样本，结构可直接对接真实业务</div>
</div></body></html>"""


def render_markdown(ctx: dict) -> str:
    lines = ["# BPO 多项目客服 AI 平台 · 验收报告", "",
             f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
    lines += ["## 一、项目概览", "", "| 项目 | 行业 | 测试集 | 意图准确率 | 自动化率 | 质检均分 | 及格率 | 红线率 |",
              "|---|---|---|---|---|---|---|---|"]
    for pid, cfg in ctx["projects"].items():
        ev, qs = ctx["eval"][pid], ctx["qa_summary"][pid]
        lines.append(f"| {cfg['name']} | {industry_name(cfg['industry'])} | {ev.get('total',0)} | "
                     f"{ev.get('intent_accuracy',0)*100:.0f}% | {ev.get('auto_rate',0)*100:.0f}% | "
                     f"{qs.get('avg_score',0)} | {qs.get('pass_rate',0)*100:.0f}% | "
                     f"{qs.get('auto_fail_rate',0)*100:.0f}% |")
    lines += ["", "## 二、三层知识库", ""]
    for pid, kb in ctx["kb_stats"].items():
        s = kb["by_scope"]
        lines.append(f"- **{ctx['projects'][pid]['name']}**：共 {kb['total']} 条（L0 {s.get('l0',0)} / L1 {s.get('l1',0)} / L2 {s.get('l2',0)}）")
    lines += ["", "## 三、知识缺口 Top", ""]
    for g in ctx["gaps"][:8]:
        lines.append(f"- [{ctx['projects'][g['project']]['name']}] {g['score']} 分 · {intent_name(g['intent'])} · 「{g['question']}」 → {g['issue']}")
    lines += ["", "## 四、VOC 摘要", ""]
    for pid, v in ctx["voc"].items():
        lines.append(f"- **{ctx['projects'][pid]['name']}**：会话 {v['sessions']}，满意度 {v['csat_avg']}，"
                     f"负面 {v['negative_count']}，未解决 {v['unresolved_count']}，"
                     f"高频意图 {'、'.join(f'{intent_name(k)}（{n}）' for k, n in v['top_intents'][:4])}")
    return "\n".join(lines) + "\n"


def write_csv(rows: list[dict], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["session_id", "project", "agent", "intent", "score", "grade",
                    "auto_fail", "red_lines", "first_response_sec", "sla_ok", "text"])
        for r in rows:
            w.writerow([r["session_id"], r["project"], r["agent"], r["intent"], r["score"],
                        r["grade"], r["auto_fail"], "|".join(r["auto_fail_hits"]),
                        r["first_response_sec"], r["sla_ok"], r["text"]])


def write_all(ctx: dict) -> dict:
    config.ensure_dirs()
    paths = {
        "html": os.path.join(config.OUT_DIR, "看板.html"),
        "md": os.path.join(config.OUT_DIR, "验收报告.md"),
        "csv": os.path.join(config.OUT_DIR, "质检明细.csv"),
    }
    with open(paths["html"], "w", encoding="utf-8") as f:
        f.write(render_html(ctx))
    with open(paths["md"], "w", encoding="utf-8") as f:
        f.write(render_markdown(ctx))
    write_csv(ctx["qa_rows"], paths["csv"])
    return paths
