"""Small Windows DPAPI wrapper for machine-local service credentials."""
from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes

_CRYPTPROTECT_LOCAL_MACHINE = 0x4
_ENTROPY = b"bpo-reception-sync-v1"


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return (
        _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))),
        buffer,
    )


def _run(data: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI is required for service credentials")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    input_blob, _input_buffer = _blob(data)
    entropy_blob, _entropy_buffer = _blob(_ENTROPY)
    output_blob = _DataBlob()
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            _CRYPTPROTECT_LOCAL_MACHINE,
            ctypes.byref(output_blob),
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            0,
            ctypes.byref(output_blob),
        )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)


def protect_text(value: str) -> str:
    raw = str(value or "").encode("utf-8")
    if not raw:
        raise ValueError("empty secret")
    return base64.b64encode(_run(raw, protect=True)).decode("ascii")


def unprotect_text(value: str) -> str:
    try:
        raw = base64.b64decode(str(value or ""), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid protected secret") from exc
    if not raw:
        raise ValueError("empty protected secret")
    return _run(raw, protect=False).decode("utf-8")
