"""Local OpenAI-compatible text generation service backed by DirectML."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import onnxruntime_genai as og


ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = ROOT / "runtime" / "local-model" / os.getenv(
    "BPO_LOCAL_MODEL_DIR",
    "qwen2.5-3b-instruct",
)
HOST = os.getenv("BPO_LOCAL_MODEL_HOST", "127.0.0.1")
PORT = int(os.getenv("BPO_LOCAL_MODEL_PORT", "11434"))
PROVIDER = os.getenv("BPO_LOCAL_MODEL_PROVIDER", "cpu").lower()
MAX_CONTEXT_TOKENS = int(os.getenv("BPO_LOCAL_MODEL_CONTEXT", "4096"))
MAX_OUTPUT_TOKENS = int(os.getenv("BPO_LOCAL_MODEL_MAX_OUTPUT", "512"))

model = None
tokenizer = None
chat_template = ""
inference_lock = threading.Lock()
loaded_at = ""
device_type = ""
last_error = ""


def load_model() -> None:
    global model, tokenizer, chat_template, loaded_at, device_type, last_error
    if model is not None:
        return
    if not (MODEL_PATH / "model.onnx").exists():
        raise FileNotFoundError(f"Local model not found: {MODEL_PATH}")
    started = time.perf_counter()
    if PROVIDER == "cpu":
        model = og.Model(str(MODEL_PATH))
    else:
        config = og.Config(str(MODEL_PATH))
        config.clear_providers()
        config.append_provider(PROVIDER)
        config.set_provider_option(PROVIDER, "enable_graph_capture", "0")
        model = og.Model(config)
    tokenizer = og.Tokenizer(model)
    template_path = MODEL_PATH / "chat_template.jinja"
    chat_template = template_path.read_text(encoding="utf-8") if template_path.exists() else ""
    device_type = str(getattr(model, "device_type", "directml"))
    loaded_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    last_error = ""
    print(
        f"Local model ready in {time.perf_counter() - started:.2f}s "
        f"device={device_type} path={MODEL_PATH}",
        flush=True,
    )


def _trim_messages(messages: list[dict]) -> list[dict]:
    trimmed = []
    for message in messages[-16:]:
        role = str(message.get("role") or "user")
        if role not in {"system", "user", "assistant"}:
            role = "user"
        content = str(message.get("content") or "")
        limit = 5000 if role == "system" else 9000
        trimmed.append({"role": role, "content": content[:limit]})
    return trimmed


def generate(payload: dict) -> dict:
    global last_error
    messages = payload.get("messages") or []
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty list")
    requested_max = int(payload.get("max_tokens") or 320)
    max_new_tokens = max(32, min(MAX_OUTPUT_TOKENS, requested_max))
    temperature = max(0.0, min(1.5, float(payload.get("temperature") or 0)))
    message_text = json.dumps(_trim_messages(messages), ensure_ascii=False)
    prompt = tokenizer.apply_chat_template(
        message_text,
        template_str=chat_template or None,
        add_generation_prompt=True,
    )
    prompt_tokens = tokenizer.encode(prompt)
    if len(prompt_tokens) >= MAX_CONTEXT_TOKENS - max_new_tokens:
        available_chars = max(1000, int(len(prompt) * (MAX_CONTEXT_TOKENS * 0.72) / max(len(prompt_tokens), 1)))
        message_text = message_text[-available_chars:]
        prompt = tokenizer.apply_chat_template(
            message_text,
            template_str=chat_template or None,
            add_generation_prompt=True,
        )
        prompt_tokens = tokenizer.encode(prompt)
    started = time.perf_counter()
    with inference_lock:
        params = og.GeneratorParams(model)
        params.set_search_options(
            max_length=min(
                MAX_CONTEXT_TOKENS,
                int(len(prompt_tokens)) + max_new_tokens,
            ),
            do_sample=temperature > 0,
            temperature=temperature if temperature > 0 else 1.0,
            top_p=0.92,
            repetition_penalty=1.05,
        )
        generator = og.Generator(model, params)
        generator.append_tokens(prompt_tokens)
        while not generator.is_done():
            generator.generate_next_token()
        sequence = generator.get_sequence(0)
        generated_ids = sequence[int(len(prompt_tokens)) :].copy()
        content = tokenizer.decode(generated_ids).strip()
    for marker in (
        "<|im_end|>",
        "<|endoftext|>",
        "<|end|>",
        "<|assistant|>",
        "<|user|>",
        "<|system|>",
    ):
        content = content.replace(marker, "")
    elapsed = time.perf_counter() - started
    last_error = ""
    return {
        "id": f"chatcmpl-local-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": payload.get("model") or MODEL_PATH.name,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content.strip()},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": int(len(prompt_tokens)),
            "completion_tokens": int(max(0, len(sequence) - len(prompt_tokens))),
            "total_tokens": int(len(sequence)),
            "generation_seconds": round(elapsed, 3),
        },
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "BPO-LocalModel/1.0"

    def log_message(self, _format, *_args):
        return

    def _json(self, value: dict, status: int = 200) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path in {"/health", "/v1/models"}:
            self._json(
                {
                    "ok": model is not None,
                    "model": MODEL_PATH.name,
                    "device": device_type,
                    "loaded_at": loaded_at,
                    "error": last_error,
                }
            )
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        global last_error
        if self.path not in {"/chat/completions", "/v1/chat/completions"}:
            self._json({"error": "not found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            self._json(generate(payload))
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            self._json({"error": last_error}, 500)


def main() -> None:
    load_model()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Local model server listening on http://{HOST}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
