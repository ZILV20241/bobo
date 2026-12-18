"""Optional local screenshot OCR using Windows.Media.Ocr."""
from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tempfile

from . import guard

MAX_IMAGE_BYTES = 8 * 1024 * 1024


def available() -> bool:
    return sys.platform == "win32" and bool(_powershell())


def _powershell() -> str:
    if sys.platform != "win32":
        return ""
    root = os.environ.get("SystemRoot", r"C:\Windows")
    path = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return path if os.path.exists(path) else ""


def _image_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"BM"):
        return ".bmp"
    raise ValueError("仅支持 PNG、JPEG、GIF 或 BMP 截图")


def ocr_base64(image_base64: str) -> dict:
    if not available():
        raise RuntimeError("当前环境未提供 Windows 离线 OCR")
    if "," in image_base64 and image_base64.lstrip().startswith("data:"):
        image_base64 = image_base64.split(",", 1)[1]
    try:
        data = base64.b64decode(image_base64, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("图片 Base64 无效") from exc
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片为空或超过 8 MiB")
    suffix = _image_type(data)
    script = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "tools",
        "windows_ocr_image.ps1",
    )
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
        handle.write(data)
        image_path = handle.name
    try:
        proc = subprocess.run(
            [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
             "-Path", image_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or "OCR 执行失败").strip()[:500])
        text = proc.stdout.strip()
    finally:
        try:
            os.unlink(image_path)
        except OSError:
            pass

    compact = re.sub(r"\s+", "", text)
    joined_numbers = re.sub(r"(?<=\d)\s+(?=\d)", "", text)
    rules = guard.load_rules()
    detected = sorted({
        project for project, keywords in rules.get("project_keywords", {}).items()
        if any(re.sub(r"\s+", "", keyword) in compact for keyword in keywords)
    })
    return {
        "text": text,
        "detected_projects": detected,
        "player_ids": list(dict.fromkeys(re.findall(r"(?<!\d)\d{6,20}(?!\d)", joined_numbers))),
        "order_numbers": list(dict.fromkeys(re.findall(r"(?<![A-Z0-9])[A-Z]{1,5}\d{6,20}(?![A-Z0-9])", text))),
        "amounts": list(dict.fromkeys(re.findall(r"(?:¥|￥|金额[:：]?\s*)(\d+(?:\.\d{1,2})?)", text))),
    }
