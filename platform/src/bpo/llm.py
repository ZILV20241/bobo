"""LLM 接入层：DeepSeek Chat API，无 Key 时自动回退到模板回复。

配置来源（优先级从高到低）：
1. 环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL / DEEPSEEK_MODEL
2. config/llm.json: {"api_key": "...", "base_url": "...", "model": "..."}

设计原则：LLM 只负责“把检索结果说人话”，政策事实必须来自知识库，
生成后再做一次引用覆盖校验，覆盖不足则标记 low_grounding 并回退模板。
"""
from __future__ import annotations

import json
import hashlib
import os
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict

from . import config
from .copilot import voice_guidance


def _load_cfg(provider: str = "cloud") -> dict:
    if provider == "local":
        return {
            "api_key": "local",
            "base_url": os.getenv(
                "BPO_LOCAL_LLM_BASE_URL",
                "http://127.0.0.1:11434/v1",
            ),
            "model": os.getenv(
                "BPO_LOCAL_LLM_MODEL",
                "qwen2.5-3b-instruct",
            ),
            "temperature": 0,
            "timeout": int(os.getenv("BPO_LOCAL_LLM_TIMEOUT", "120")),
        }
    cfg = {"api_key": os.getenv("DEEPSEEK_API_KEY", ""),
           "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
           "model": os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
           "temperature": 0.4, "timeout": 25}
    path = os.path.join(config.CONFIG_DIR, "llm.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg.update({k: v for k, v in json.load(f).items() if v})
        except Exception:
            pass
    return cfg


class LLM:
    def __init__(self, provider: str = "cloud"):
        self.provider = provider if provider in {"cloud", "local"} else "cloud"
        self.cfg = _load_cfg(self.provider)
        self.enabled = bool(self.cfg.get("api_key"))
        self.last_error = ""
        self._cache = OrderedDict()
        self._cache_lock = threading.RLock()
        self._cache_hits = 0
        self._cache_misses = 0
        self._usage = {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cache_hits": 0,
        }
        try:
            self._cache_ttl = max(
                0,
                int(os.getenv("BPO_LLM_CACHE_TTL_SECONDS", "300")),
            )
        except ValueError:
            self._cache_ttl = 300
        try:
            self._cache_max = max(
                1,
                int(os.getenv("BPO_LLM_CACHE_MAX_ENTRIES", "200")),
            )
        except ValueError:
            self._cache_max = 200

    def status(self) -> dict:
        with self._cache_lock:
            cache_entries = len(self._cache)
            usage = dict(self._usage)
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "model": self.cfg.get("model"),
            "base_url": self.cfg.get("base_url"),
            "error": self.last_error,
            "cache_entries": cache_entries,
            "cache_hits": self._cache_hits,
            "cache_misses": self._cache_misses,
            "cache_ttl_seconds": self._cache_ttl,
            "usage": usage,
        }

    def _cache_key(
        self,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        value = json.dumps(
            {
                "model": self.cfg.get("model"),
                "temperature": temperature,
                "max_tokens": max_tokens,
                "json_mode": json_mode,
                "messages": messages,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _cache_get(self, key: str) -> str | None:
        if self._cache_ttl <= 0:
            return None
        with self._cache_lock:
            item = self._cache.get(key)
            if not item:
                self._cache_misses += 1
                return None
            timestamp, value = item
            if time.time() - timestamp > self._cache_ttl:
                self._cache.pop(key, None)
                self._cache_misses += 1
                return None
            self._cache.move_to_end(key)
            self._cache_hits += 1
            self._usage["cache_hits"] += 1
            return value

    def _cache_put(self, key: str, value: str) -> None:
        if self._cache_ttl <= 0 or not value:
            return
        with self._cache_lock:
            self._cache[key] = (time.time(), value)
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_max:
                self._cache.popitem(last=False)

    def chat(
        self,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int = 500,
        json_mode: bool = False,
    ) -> str | None:
        if not self.enabled:
            return None
        actual_temperature = (
            self.cfg.get("temperature", 0.4)
            if temperature is None
            else temperature
        )
        max_tokens = max(32, min(4096, int(max_tokens)))
        cache_key = self._cache_key(
            messages,
            actual_temperature,
            max_tokens,
            json_mode,
        )
        cached = self._cache_get(cache_key)
        if cached is not None:
            self.last_error = ""
            return cached
        url = self.cfg["base_url"].rstrip("/") + "/chat/completions"
        request_body = {
            "model": self.cfg["model"],
            "messages": messages,
            "temperature": actual_temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if self.provider == "cloud":
            request_body["thinking"] = {"type": "disabled"}
        if json_mode:
            request_body["response_format"] = {"type": "json_object"}
        body = json.dumps(request_body).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.cfg['api_key']}",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.get("timeout", 25)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"].strip()
            usage = data.get("usage") or {}
            with self._cache_lock:
                self._usage["requests"] += 1
                self._usage["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
                self._usage["completion_tokens"] += int(
                    usage.get("completion_tokens") or 0
                )
            self._cache_put(cache_key, text)
            self.last_error = ""
            return text
        except urllib.error.HTTPError as e:
            self.last_error = f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'ignore')}"
        except Exception as e:  # noqa: BLE001
            self.last_error = f"{type(e).__name__}: {e}"
        return None

    # ---------------- 回复生成 ----------------
    def compose_reply(self, cfg: dict, query: str, hits: list[dict], action: dict | None,
                      history: list[dict] | None = None, intent: str = "") -> dict:
        """返回 {text, source: llm|template|fallback, low_grounding: bool}"""
        if not self.enabled:
            return {"text": "", "source": "template", "low_grounding": False}

        persona = cfg.get("persona", {})
        kb_block = "\n".join(
            f"[{i}] ({h.get('scope','l1').upper()}/{h.get('intent','')}) {h.get('q','')}：{h.get('a','')}"
            for i, h in enumerate(hits[:3], 1)) or "（无匹配知识）"
        action_block = json.dumps(action, ensure_ascii=False) if action else "无"
        hist = "\n".join(f"{m['role']}：{m['text']}" for m in (history or [])[-6:]) or "无"

        system = (
            f"你是{cfg.get('client','')}的在线客服“{persona.get('name','客服')}”，"
            f"服务风格：{persona.get('tone','专业')}，称呼客户为“{persona.get('address','您')}”。\n"
            f"真实会话风格要求：\n{voice_guidance()}\n"
            "硬性要求：\n"
            f"1. 严禁出现这些词：{'、'.join(persona.get('banned_words', [])) or '无'}\n"
            "2. 先回应客户问题；有负面情绪时只做一次简短共情，然后给结论、已执行动作或下一步\n"
            "3. 只能使用知识片段和系统动作结果中的事实，严禁编造政策、金额、单号、时效；"
            "知识里没有时限就写“会尽快处理”，不要编具体天数\n"
            "4. 120 字以内，口语化，不要 markdown、不要分点编号\n"
            "5. 如果信息不足，就直接向客户索要订单号或角色 ID\n"
            "6. 只回应客户最后一条消息，不要主动翻旧账或提及无关的历史问题\n"
            "7. 不要连续堆叠“抱歉”；未解决时说明已记录、已反馈或正在核实，不擅自承诺结果和完成时间"
        )
        user = (
            f"知识片段：\n{kb_block}\n\n"
            f"系统动作结果：{action_block}\n\n"
            f"最近对话：\n{hist}\n\n"
            f"客户最新消息：{query}\n意图：{intent}\n\n请生成回复。"
        )
        text = self.chat([{"role": "system", "content": system},
                          {"role": "user", "content": user}])
        if not text:
            return {"text": "", "source": "fallback", "low_grounding": False}

        low = self._low_grounding(text, hits)
        return {"text": text, "source": "llm", "low_grounding": low}

    @staticmethod
    def _low_grounding(text: str, hits: list[dict]) -> bool:
        """粗校验：回复是否覆盖了知识里的关键要素（数字/政策词）。无知识可引用时不算低引用。"""
        if not hits:
            return False
        import re
        keys = set()
        for h in hits[:3]:
            keys.update(re.findall(r"\d+\s*(?:小时|天|分钟|个工作日)?", h.get("a", "")))
            keys.update(re.findall(r"(原路|运费险|无理由|申诉|工单|补单|复核|价保)", h.get("a", "")))
        if not keys:
            return False
        hit = sum(1 for k in keys if k.strip() and k.strip() in text)
        return hit == 0

    # ---------------- 知识润色 ----------------
    def polish_faq(self, query: str, answer: str, project: dict) -> str:
        if not self.enabled:
            return ""
        system = ("你是客服知识库编辑。把客户问题和坐席回复整理成一条标准 FAQ。"
                  "输出 JSON：{\"q\":\"标准问法(15字内)\",\"a\":\"标准答案(80字内，含政策要点和时限)\"}。"
                  "只输出 JSON，不要解释。")
        user = f"项目：{project.get('name')}（{project.get('industry')}）\n客户：{query}\n坐席：{answer}"
        text = self.chat([{"role": "system", "content": system},
                          {"role": "user", "content": user}], temperature=0.2)
        return text or ""


_llms: dict[str, LLM] = {}


def get_llm(provider: str = "cloud") -> LLM:
    provider = provider if provider in {"cloud", "local"} else "cloud"
    if provider not in _llms:
        _llms[provider] = LLM(provider)
    return _llms[provider]


def reload_llms() -> None:
    """Reload cached LLM configs after llm.json changes (hot apply)."""
    for provider, instance in _llms.items():
        try:
            instance.cfg = _load_cfg(provider)
            instance.enabled = bool(instance.cfg.get("api_key"))
            instance._cache.clear()
        except Exception:  # noqa: BLE001
            pass
