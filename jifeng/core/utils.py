"""通用工具函数：体积/速度格式化、文件名解析、迅雷链接解码等。"""
from __future__ import annotations

import base64
import binascii
import os
import re
import unicodedata
from urllib.parse import unquote, urlparse

__all__ = [
    "human_size", "human_speed", "format_eta", "sanitize_filename",
    "filename_from_cd", "filename_from_url", "normalize_url",
    "decode_special_link", "guess_is_torrent",
]

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]')


def human_size(n: float | int | None) -> str:
    if n is None or n < 0:
        return "-"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(n)} {unit}"
            return f"{n:.2f} {unit}" if n < 100 else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"


def human_speed(bps: float | None) -> str:
    if bps is None or bps <= 0:
        return "0 B/s"
    return human_size(bps) + "/s"


def format_eta(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or seconds != seconds or seconds > 86400 * 99:
        return "-"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def sanitize_filename(name: str, fallback: str = "download") -> str:
    name = unicodedata.normalize("NFC", name or "").strip().strip(".")
    name = _ILLEGAL.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip()
    # Windows 保留名
    stem = name.split(".")[0].upper()
    if stem in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}:
        name = "_" + name
    if len(name) > 180:
        root, ext = os.path.splitext(name)
        name = root[:180 - len(ext)] + ext
    return name or fallback


def filename_from_cd(header: str | None) -> str | None:
    """从 Content-Disposition 解析文件名，优先 RFC 5987 的 filename*。"""
    if not header:
        return None
    m = re.search(r"filename\*\s*=\s*([^;]+)", header, re.I)
    if m:
        raw = m.group(1).strip().strip('"')
        parts = raw.split("''", 1)
        charset = parts[0] or "utf-8"
        value = parts[1] if len(parts) > 1 else parts[0]
        try:
            return unquote(value, encoding=charset, errors="replace")
        except (LookupError, UnicodeDecodeError):
            return unquote(value)
    m = re.search(r'filename\s*=\s*"([^"]*)"', header, re.I) or \
        re.search(r"filename\s*=\s*([^;]+)", header, re.I)
    if m:
        name = m.group(1).strip().strip('"')
        # 有些站点直接把 UTF-8 字节塞进 latin-1 头里
        try:
            if any(ord(c) > 127 for c in name):
                fixed = name.encode("latin-1", errors="ignore").decode("utf-8", errors="ignore")
                if fixed:
                    return fixed
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return unquote(name)
    return None


def filename_from_url(url: str) -> str | None:
    path = urlparse(url).path
    name = unquote(path.rstrip("/").split("/")[-1])
    return name or None


def normalize_url(url: str) -> str:
    url = url.strip().strip('"').strip("'")
    if url.lower().startswith("magnet:"):
        return url
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        return url
    if re.match(r"^(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:/|$)", url, re.I):
        return "http://" + url
    return url


def _b64_fix(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9+/=]", "", s)
    s += "=" * (-len(s) % 4)
    try:
        return base64.b64decode(s).decode("utf-8", errors="ignore")
    except (binascii.Error, ValueError):
        return ""


def decode_special_link(url: str) -> tuple[str, str]:
    """解码 thunder:// / flashget:// / qqdl:// 等专用链接，返回 (url, 原始协议)。

    迅雷链接格式：thunder:// + base64("AA" + 真实地址 + "ZZ")
    """
    low = url.lower()
    for scheme in ("thunder://", "flashget://", "qqdl://", "qqdl://"):
        if low.startswith(scheme):
            text = _b64_fix(url[len(scheme):])
            text = text.replace("AA", "", 1) if text.startswith("AA") else text
            if text.endswith("ZZ"):
                text = text[:-2]
            text = text.strip()
            if text:
                return text, scheme[:-3]
            return url, scheme[:-3]
    if low.startswith("ed2k://"):
        return url, "ed2k"
    if low.startswith("magnet:"):
        return url, "magnet"
    return url, ""


def guess_is_torrent(url: str) -> bool:
    return url.lower().startswith("magnet:") or url.lower().endswith(".torrent")
