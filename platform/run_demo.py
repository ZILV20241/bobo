"""一键跑通：生成模拟数据 -> 验收评估 -> 全量质检 -> VOC -> 看板报告 -> 在线演示。"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))

from bpo import config, evaluate, qa, report, voc  # noqa: E402
from bpo.engine import Engine  # noqa: E402


def ensure_data() -> None:
    print("[1/5] 使用现有知识库（演示数据：python tools/gen_demo_data.py）")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ensure_data()

    print("[2/5] 加载项目与三层知识库 ...")
    eng = Engine()
    for pid, kb in eng.kbs.items():
        print(f"      {pid}: {kb.stats()['total']} 条知识 {kb.stats()['by_scope']}")

    project_ids = list(eng.projects)
    sessions_by_project = {pid: config.read_jsonl(config.session_file(pid)) for pid in project_ids}
    if not any(sessions_by_project.values()):
        print("\n暂无会话数据，先导入真实会话：")
        print("  python tools/import_sessions.py --project egg_duck --file 导出的会话.csv")
        print("  python tools/import_sessions.py --project speed_rush --file 导出的会话.xlsx")
        print("\n导入知识库：")
        print("  python tools/import_kb.py --project egg_duck --file 常见问题.xlsx")
        return

    print("[3/5] 跑验收测试集 + 全量质检 ...")
    eval_rows = evaluate.run_all(eng, project_ids)
    qa_rows = qa.run_all(sessions_by_project, eng.projects)
    qa_sum = {}
    for pid in project_ids:
        rows = [r for r in qa_rows if r["project"] == pid]
        qa_sum[pid] = qa.summary(rows)

    print("[4/5] 生成 VOC 与知识缺口 ...")
    voc_data = voc.build_voc(sessions_by_project, qa_rows)
    gaps = voc.knowledge_gaps(sessions_by_project, qa_rows)

    print("[5/5] 输出看板与报告 ...")
    ctx = {
        "projects": eng.projects,
        "eval": {r["project"]: r for r in eval_rows},
        "qa_rows": qa_rows,
        "qa_summary": qa_sum,
        "voc": voc_data,
        "gaps": gaps,
        "kb_stats": {pid: kb.stats() for pid, kb in eng.kbs.items()},
    }
    paths = report.write_all(ctx)

    print("\n================ 验收结果 ================")
    for r in eval_rows:
        print(f"{r['project']:<14} 意图准确率 {r['intent_accuracy']*100:5.1f}% | "
              f"知识命中 {r['kb_hit_rate']*100:5.1f}% | 自动 {r['auto_rate']*100:5.1f}% | "
              f"转人工 {r['escalate_rate']*100:5.1f}%")
    print("\n================ 质检结果 ================")
    for pid, s in qa_sum.items():
        print(f"{pid:<14} 均分 {s['avg_score']:5.1f} | 及格率 {s['pass_rate']*100:5.1f}% | "
              f"红线率 {s['auto_fail_rate']*100:5.1f}% | 首响达标 {s['sla_ok_rate']*100:5.1f}%")

    print("\n================ 在线演示 ================")
    demos = [
        ("egg_duck", "我看了三个激励视频，奖励一直没到账"),
        ("egg_duck", "我的号被封了，我是误封，帮我申诉"),
        ("speed_rush", "活动奖励没领到，车手ID 12345678"),
        ("speed_rush", "我要投诉，客服回复太敷衍了"),
        ("egg_duck", "星际远征燃料被扣了怎么补偿"),
    ]
    for pid, msg in demos:
        res = eng.handle(pid, msg)
        print(f"\n[{pid}] 客户：{msg}")
        print(f"  意图={res['intent']}({res['intent_conf']}) 情绪={res['emotion']} "
              f"置信={res['confidence']} 决策={res['decision']} {res['reason']}")
        print(f"  回复：{res['reply'][:160]}")

    print("\n================ 跨项目知识路由（同一句话，不同项目不同知识域） ================")
    for pid in project_ids:
        cfg = eng.projects[pid]
        res = eng.handle(pid, "我要退款")
        top = res["citations"][0] if res["citations"] else None
        print(f"[{pid:<14}] {cfg['name']:<10} intent={res['intent']:<8} "
              f"命中={top['id'] if top else '-':<12}({top['scope'] if top else '-'}) "
              f"决策={res['decision']}")

    print("\n输出文件：")
    for k, v in paths.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
