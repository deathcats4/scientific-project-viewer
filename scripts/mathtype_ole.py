#!/usr/bin/env python3
"""Read-only MathType OLE (.bin) -> LaTeX converter with local hash cache.

Uses pure-Python CFBF/OLE2 parsing to extract the 'Equation Native' MTEF stream
and invokes local 64-bit MathType MT6.dll (when installed on Windows) to convert
equations to AMS LaTeX. Falls back gracefully to {} when unavailable.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

_MT6_CANDIDATES = (
    r"C:\Program Files (x86)\MathType\System\64\MT6.dll",
    r"C:\Program Files\MathType\System\64\MT6.dll",
    r"C:\Program Files (x86)\MathType\System\MT6.dll",
)

_MEM_CACHE: dict[str, str] | None = None


def _cache_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or str(Path.home())
    return Path(base) / "scientific-project-viewer" / "cache" / "mathtype_latex_v1.json"


def _load_cache() -> dict[str, str]:
    global _MEM_CACHE
    if _MEM_CACHE is not None:
        return _MEM_CACHE
    path = _cache_path()
    try:
        if path.is_file() and path.stat().st_size <= 16 * 1024 * 1024:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _MEM_CACHE = {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
                return _MEM_CACHE
    except Exception:
        pass
    _MEM_CACHE = {}
    return _MEM_CACHE


def _save_cache(cache: dict[str, str]) -> None:
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def extract_mtef_from_ole(ole_bytes: bytes) -> bytes | None:
    """Minimal pure-Python OLE2/CFBF reader for the 'Equation Native' MTEF stream."""
    if len(ole_bytes) < 512 or ole_bytes[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return None
    try:
        sec_shift = struct.unpack_from("<H", ole_bytes, 30)[0]
        mini_shift = struct.unpack_from("<H", ole_bytes, 32)[0]
        if not (6 <= sec_shift <= 16) or not (4 <= mini_shift <= sec_shift):
            return None
        sec_size = 1 << sec_shift
        mini_size = 1 << mini_shift
        first_dir_sec = struct.unpack_from("<I", ole_bytes, 48)[0]
        mini_cutoff = struct.unpack_from("<I", ole_bytes, 56)[0]
        first_minifat_sec = struct.unpack_from("<I", ole_bytes, 60)[0]
        num_minifat_secs = struct.unpack_from("<I", ole_bytes, 64)[0]

        difat = list(struct.unpack_from("<109I", ole_bytes, 76))
        fat: list[int] = []
        for s in difat:
            if s >= 0xFFFFFFFC:
                break
            off = (s + 1) * sec_size
            if off + sec_size > len(ole_bytes):
                break
            fat.extend(struct.unpack_from(f"<{sec_size // 4}I", ole_bytes, off))

        def read_chain(start_sec: int) -> bytes:
            out = bytearray()
            cur = start_sec
            seen = 0
            while cur < 0xFFFFFFFE and cur < len(fat) and seen < 10000:
                off = (cur + 1) * sec_size
                if off + sec_size > len(ole_bytes):
                    break
                out.extend(ole_bytes[off:off + sec_size])
                cur = fat[cur]
                seen += 1
            return bytes(out)

        dir_bytes = read_chain(first_dir_sec)
        root_mini = b""
        minifat: list[int] = []
        if first_minifat_sec < 0xFFFFFFFE and num_minifat_secs > 0:
            mf_bytes = read_chain(first_minifat_sec)
            minifat = list(struct.unpack_from(f"<{len(mf_bytes) // 4}I", mf_bytes, 0))

        target: tuple[int, int] | None = None
        for i in range(0, len(dir_bytes), 128):
            entry = dir_bytes[i:i + 128]
            if len(entry) < 128:
                break
            nl = struct.unpack_from("<H", entry, 64)[0]
            if nl < 2 or nl > 64:
                continue
            name = entry[:nl - 2].decode("utf-16-le", errors="ignore")
            etype = entry[66]
            ss = struct.unpack_from("<I", entry, 116)[0]
            sz = struct.unpack_from("<I", entry, 120)[0]
            if etype == 5:
                root_mini = read_chain(ss)[:sz]
            elif name == "Equation Native":
                target = (ss, sz)

        if not target:
            return None
        ss, sz = target
        if sz < mini_cutoff and root_mini and minifat:
            out = bytearray()
            cur = ss
            seen = 0
            while cur < 0xFFFFFFFE and cur < len(minifat) and len(out) < sz and seen < 10000:
                off = cur * mini_size
                out.extend(root_mini[off:off + mini_size])
                cur = minifat[cur]
                seen += 1
            eq = bytes(out[:sz])
        else:
            eq = read_chain(ss)[:sz]

        if len(eq) < 28:
            return None
        cb_hdr = struct.unpack_from("<H", eq, 0)[0]
        if cb_hdr >= len(eq):
            return None
        return eq[cb_hdr:]
    except Exception:
        return None


def _clean_mathtype_latex(raw: str) -> str:
    # Strip MathType comment headers first so outer math delimiters are exposed
    s = "\n".join(ln for ln in raw.splitlines() if not ln.lstrip().startswith("%")).strip()
    if s.startswith(r"\[") and s.endswith(r"\]"):
        s = s[2:-2].strip()
    elif s.startswith("$$") and s.endswith("$$"):
        s = s[2:-2].strip()
    elif s.startswith("$") and s.endswith("$"):
        s = s[1:-1].strip()
    # Collapse single-line whitespace and empty \text{ } spacers
    s = re.sub(r"\{\\text\{\s+\}\}", " ", s)
    s = re.sub(r"\\text\{\s+\}", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _find_mt6_dll() -> str | None:
    if sys.platform != "win32":
        return None
    for cand in _MT6_CANDIDATES:
        if os.path.isfile(cand):
            return cand
    return None


def batch_convert_ole_map(ole_bytes_by_rid: dict[str, bytes]) -> dict[str, str]:
    """Convert {rId: ole_bytes} -> {rId: clean_latex} using local cache + MT6.dll."""
    if not ole_bytes_by_rid:
        return {}
    cache = _load_cache()
    result: dict[str, str] = {}
    missing: list[tuple[str, str, bytes]] = []

    for rid, raw in ole_bytes_by_rid.items():
        digest = hashlib.sha256(raw).hexdigest()[:24]
        cached = cache.get(digest)
        if cached is not None:
            if cached:
                result[rid] = cached
        else:
            missing.append((rid, digest, raw))

    if not missing:
        return result

    dll_path = _find_mt6_dll()
    if not dll_path:
        return result

    try:
        mt6 = ctypes.WinDLL(dll_path)
        mt6.MTXFormEqn.argtypes = [
            ctypes.c_short, ctypes.c_short, ctypes.c_void_p, ctypes.c_long,
            ctypes.c_short, ctypes.c_short, ctypes.c_void_p, ctypes.c_long,
            ctypes.c_char_p, ctypes.c_void_p,
        ]
        mt6.MTXFormEqn.restype = ctypes.c_long
        mt6.MTXFormSetTranslator.argtypes = [ctypes.c_ushort, ctypes.c_char_p]
        mt6.MTXFormSetTranslator.restype = ctypes.c_long
    except Exception:
        return result

    connected = False
    dirty = False
    try:
        if mt6.MTAPIConnect(1, 30) != 0:
            return result
        connected = True
        mt6.MTXFormReset()
        mt6.MTXFormSetTranslator(0, b"AMS LaTeX.tdl")
        dst_buf = ctypes.create_string_buffer(65536)
        dims = (ctypes.c_long * 4)()

        for rid, digest, raw in missing:
            mtef = extract_mtef_from_ole(raw)
            if not mtef:
                cache[digest] = ""
                dirty = True
                continue
            src_buf = ctypes.create_string_buffer(mtef, len(mtef))
            rc = mt6.MTXFormEqn(-3, 4, src_buf, len(mtef), -3, 7, dst_buf, len(dst_buf), b"", dims)
            if rc == 0:
                latex = _clean_mathtype_latex(dst_buf.value.decode("utf-8", errors="replace"))
                cache[digest] = latex
                dirty = True
                if latex:
                    result[rid] = latex
            else:
                cache[digest] = ""
                dirty = True
    except Exception:
        pass
    finally:
        if connected:
            try:
                mt6.MTAPIDisconnect()
            except Exception:
                pass
        if dirty:
            _save_cache(cache)

    return result
