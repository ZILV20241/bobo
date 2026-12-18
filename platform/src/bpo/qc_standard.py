"""Runtime QC standard payload shared with the browser extension."""
from __future__ import annotations

import hashlib
import json


def runtime_payload(standard: dict) -> dict:
    if not isinstance(standard, dict) or not isinstance(
        standard.get("sheets"), dict
    ):
        raise ValueError("质检标准格式不正确")
    canonical = json.dumps(
        standard,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "ok": True,
        "revision": hashlib.sha256(canonical).hexdigest()[:16],
        "updated_at": (
            standard.get("updated_at")
            or standard.get("version")
            or ""
        ),
        "standard": standard,
    }
