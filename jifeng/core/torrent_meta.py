"""磁力链元数据兜底：不依赖 DHT，直接向公共种子缓存取 .torrent。

DHT 被运营商/网关挡掉时，磁力链会永远停在"获取种子信息"。
可用的替代通路是按 infohash 向公共缓存站取原始种子文件：
拿到 .torrent 后本地就有完整分片表，直接进下载，不再等 metadata。

本模块只做三件事：
  1. 从磁力链解析 infohash（40 位 hex 或 32 位 base32）；
  2. 按 infohash 拉 .torrent，并校验拿到的种子确实是同一个 infohash；
  3. 给种子补公共 tracker（不改 info 段，哈希保持不变）。
"""
from __future__ import annotations

import base64
import hashlib
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JiFeng/1.2"

# 按实测可用性排序；拦得住就下一个
SOURCES_TEMPLATE = [
    "https://itorrents.net/torrent/{h}.torrent",
    "https://itorrents.org/torrent/{h}.torrent",
]
POST_SOURCES = [
    "https://magnet2torrent.com/upload/index.php",
]


# --------------------------------------------------------------------- bencode
def _skip(data: bytes, i: int) -> int:
    c = data[i:i + 1]
    if c == b"i":
        return data.index(b"e", i) + 1
    if c == b"l":
        i += 1
        while data[i:i + 1] != b"e":
            i = _skip(data, i)
        return i + 1
    if c == b"d":
        i += 1
        while data[i:i + 1] != b"e":
            i = _skip(data, i)
            i = _skip(data, i)
        return i + 1
    j = data.index(b":", i)
    n = int(data[i:j])
    return j + 1 + n


def _value(data: bytes, i: int) -> tuple[bytes | None, int]:
    c = data[i:i + 1]
    if c in (b"i", b"l", b"d"):
        return None, _skip(data, i)
    j = data.index(b":", i)
    n = int(data[i:j])
    return data[j + 1:j + 1 + n], j + 1 + n


def top_items(data: bytes) -> dict[bytes, tuple[int, int]]:
    """顶层字典的每个 key -> 其 value 的原始字节区间。"""
    if data[:1] != b"d":
        raise ValueError("不是 torrent 文件")
    items: dict[bytes, tuple[int, int]] = {}
    i = 1
    while data[i:i + 1] != b"e":
        key, i = _value(data, i)
        start = i
        i = _skip(data, i)
        items[key] = (start, i)
    return items


def info_span(data: bytes) -> bytes:
    s, e = top_items(data)[b"info"]
    return data[s:e]


def infohash(data: bytes) -> str:
    return hashlib.sha1(info_span(data)).hexdigest()


def _enc(x) -> bytes:
    if isinstance(x, int):
        return b"i%de" % x
    if isinstance(x, str):
        x = x.encode()
    if isinstance(x, bytes):
        return str(len(x)).encode() + b":" + x
    if isinstance(x, list):
        return b"l" + b"".join(_enc(v) for v in x) + b"e"
    raise TypeError(type(x))


def inject_trackers(data: bytes, trackers: list[str]) -> bytes:
    """补 announce / announce-list，合并原有 tracker，不动 info 段。"""
    items = top_items(data)
    existing: list[str] = []
    if b"announce" in items:
        s, e = items[b"announce"]
        v = data[s:e]
        if v[:1].isdigit():
            j = v.index(b":")
            url = v[j + 1:].decode("utf-8", "ignore")
            if url:
                existing.append(url)
    merged: list[str] = []
    for t in existing + list(trackers):
        if t and t not in merged:
            merged.append(t)
    if not merged:
        return data
    items[b"announce"] = (None, _enc(merged[0]))          # type: ignore[assignment]
    items[b"announce-list"] = (None, _enc([[t] for t in merged]))  # type: ignore[assignment]
    out = b"d"
    for key in sorted(items):
        s, val = items[key]
        out += _enc(key)
        out += val if s is None else data[s:val]
    out += b"e"
    return out


# ------------------------------------------------------------------- 磁力解析
def infohash_from_magnet(magnet: str) -> str:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(magnet).query)
    for xt in q.get("xt", []):
        if "urn:btih:" not in xt.lower():
            continue
        h = xt.split(":")[-1].strip()
        if len(h) == 40:
            return h.lower()
        if len(h) == 32:
            return base64.b32decode(h.upper()).hex()
    raise ValueError("磁力链里没有 btih")


# --------------------------------------------------------------------- 抓种子
def _get(url: str, timeout: float, proxy: str = "") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}) if proxy
        else urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return r.read()


def _post(url: str, magnet: str, timeout: float, proxy: str = "") -> bytes:
    body = urllib.parse.urlencode({"magnet": magnet}).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"User-Agent": UA,
                 "Content-Type": "application/x-www-form-urlencoded"})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}) if proxy
        else urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return r.read()


def fetch(magnet: str, trackers: list[str], timeout: float = 10.0,
          proxy: str = "") -> tuple[bytes | None, str]:
    """返回 (种子字节, 说明)。拿不到就是 (None, 原因)。"""
    try:
        want = infohash_from_magnet(magnet)
    except ValueError as e:
        return None, str(e)
    errors: list[str] = []
    for tpl in SOURCES_TEMPLATE:
        url = tpl.format(h=want)
        try:
            data = _get(url, timeout, proxy)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{urllib.parse.urlparse(url).hostname}: {e.__class__.__name__}")
            continue
        got = _verify(data, want)
        if got:
            return inject_trackers(got, trackers), f"命中 {urllib.parse.urlparse(url).hostname}"
        errors.append(f"{urllib.parse.urlparse(url).hostname}: 哈希不符")
    for url in POST_SOURCES:
        try:
            data = _post(url, magnet, max(timeout, 20.0), proxy)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{urllib.parse.urlparse(url).hostname}: {e.__class__.__name__}")
            continue
        got = _verify(data, want)
        if got:
            return inject_trackers(got, trackers), f"命中 {urllib.parse.urlparse(url).hostname}"
        errors.append(f"{urllib.parse.urlparse(url).hostname}: 哈希不符")
    return None, "；".join(errors) or "没有可用通道"


def _verify(data: bytes, want: str) -> bytes | None:
    if not data or data[:1] != b"d":
        return None
    try:
        if infohash(data) != want:
            return None
    except (ValueError, KeyError):
        return None
    return data
