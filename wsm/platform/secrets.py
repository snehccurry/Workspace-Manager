"""Protecting small secrets (the OBS websocket password) at rest.

On Windows the text is encrypted with DPAPI (``CryptProtectData``) for the current Windows user
and stored as ``"dpapi:<base64>"``; only the same user on the same computer can read it back.
Elsewhere (tests on Linux) it is stored as ``"plain:<base64>"`` — obfuscated, not encrypted.
"""

from __future__ import annotations

import base64
import logging
import sys

__all__ = ["protect", "unprotect"]

log = logging.getLogger(__name__)

_ENTROPY = b"WorkspaceManager.OBS"


def _blob_type():  # type: ignore[no-untyped-def]
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):  # noqa: N801 - Win32 name
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    return DATA_BLOB


def _dpapi(data: bytes, encrypt: bool) -> bytes | None:
    import ctypes

    blob_t = _blob_type()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    src_buf = ctypes.create_string_buffer(data, len(data))
    ent_buf = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    src = blob_t(len(data), ctypes.cast(src_buf, ctypes.POINTER(ctypes.c_char)))
    ent = blob_t(len(_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out = blob_t()
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(blob_t),
        ctypes.c_wchar_p if encrypt else ctypes.c_void_p,
        ctypes.POINTER(blob_t),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(blob_t),
    ]
    fn.restype = ctypes.c_int
    ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x01, ctypes.byref(out))  # UI_FORBIDDEN
    if not ok:
        return None
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(text: str) -> str:
    """Stored form of *text* (``""`` stays ``""``)."""
    if not text:
        return ""
    raw = text.encode("utf-8")
    if sys.platform == "win32":
        try:
            enc = _dpapi(raw, True)
            if enc is not None:
                return "dpapi:" + base64.b64encode(enc).decode("ascii")
        except Exception:  # noqa: BLE001 - fall back to obfuscation
            log.warning("DPAPI is unavailable; storing the OBS password obfuscated", exc_info=True)
    return "plain:" + base64.b64encode(raw).decode("ascii")


def unprotect(stored: str) -> str:
    """The original text for a value made by :func:`protect` (``""`` when unreadable)."""
    if not stored:
        return ""
    try:
        kind, _, payload = stored.partition(":")
        data = base64.b64decode(payload.encode("ascii"))
        if kind == "plain":
            return data.decode("utf-8")
        if kind == "dpapi" and sys.platform == "win32":
            dec = _dpapi(data, False)
            return dec.decode("utf-8") if dec is not None else ""
    except Exception:  # noqa: BLE001 - a damaged value reads as "no password"
        log.warning("Could not read the stored OBS password", exc_info=True)
    return ""
