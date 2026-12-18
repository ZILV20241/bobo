"""诊断：打印验收测试集的错误明细。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "src"))

from bpo import config, evaluate  # noqa: E402
from bpo.engine import Engine  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

eng = Engine()
for pid in eng.projects:
    ev = evaluate.run_eval(eng, pid)
    print(f"\n=== {pid}  acc={ev['intent_accuracy']} kb={ev['kb_hit_rate']} ===")
    for d in ev["details"]:
        flag = "OK " if d["intent"] == d["expected"] else "ERR"
        print(f"{flag} {d['query']:<24} got={d['intent']:<14} exp={d['expected']:<14} "
              f"conf={d['conf']} dec={d['decision']}")
