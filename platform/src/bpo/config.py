"""项目配置与路径管理：项目即配置（Project-as-Config）。"""
from __future__ import annotations

import glob
import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
PROJECT_DIR = os.path.join(CONFIG_DIR, "projects")
KB_DIR = os.path.join(BASE_DIR, "kb")
KB_SOURCE_DIR = os.path.join(KB_DIR, "sources")
QA_RUBRIC_DIR = os.path.join(CONFIG_DIR, "qa_rubrics")
DATA_DIR = os.path.join(BASE_DIR, "data")
SESSION_DIR = os.path.join(DATA_DIR, "sessions")
EVAL_DIR = os.path.join(DATA_DIR, "eval")
VOC_DIR = os.path.join(DATA_DIR, "voc")
OUT_DIR = os.path.join(BASE_DIR, "out")


def read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def read_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = f"{path}.tmp"
    with open(temp, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(temp, path)


def list_project_ids() -> list[str]:
    ids = []
    for path in sorted(glob.glob(os.path.join(PROJECT_DIR, "*.json"))):
        ids.append(os.path.splitext(os.path.basename(path))[0])
    return ids


def load_project(project_id: str) -> dict:
    path = os.path.join(PROJECT_DIR, f"{project_id}.json")
    if not os.path.exists(path):
        raise FileNotFoundError(f"项目配置不存在: {path}")
    cfg = read_json(path)
    cfg.setdefault("id", project_id)
    return cfg


def load_all_projects() -> dict[str, dict]:
    return {pid: load_project(pid) for pid in list_project_ids()}


def kb_files_for_project(cfg: dict) -> list[str]:
    """按 kb_scope 解析知识库文件，返回按优先级从低到高的顺序（L0 -> L1 -> L2）。"""
    files = []
    for scope in cfg.get("kb_scope", ["l0"]):
        if scope == "l0":
            files.append(os.path.join(KB_DIR, "l0_general.jsonl"))
        elif scope.startswith("l1:"):
            industry = scope.split(":", 1)[1]
            files.append(os.path.join(KB_DIR, f"l1_{industry}.jsonl"))
        elif scope == "l2":
            files.append(os.path.join(KB_DIR, f"l2_{cfg['id']}.jsonl"))
    return [f for f in files if os.path.exists(f)]


def session_file(project_id: str) -> str:
    return os.path.join(SESSION_DIR, f"{project_id}.jsonl")


def eval_file(project_id: str) -> str:
    return os.path.join(EVAL_DIR, f"{project_id}.jsonl")


def ensure_dirs() -> None:
    for d in (PROJECT_DIR, KB_DIR, KB_SOURCE_DIR, QA_RUBRIC_DIR,
              SESSION_DIR, EVAL_DIR, VOC_DIR, OUT_DIR):
        os.makedirs(d, exist_ok=True)
