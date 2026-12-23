"""加速源（镜像 / 中转前缀）管理与测速。

思路：很多海外站点（GitHub 及其 raw/release、SourceForge、PyPI 等）在国内直连很慢，
但同一条链接可以经由“前缀式代理”访问，例如 https://某镜像/https://github.com/xxx。
这里维护一份候选前缀，支持 {url} 占位符，测速后挑最快的那个交给下载引擎。

注意：公共镜像可用性随时间变化很大，本模块只负责“试”，不承诺“通”。
真正稳定的方案见 README「下载慢怎么办」里的接力下载（由云主机代下再回传）。
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import urllib3

# 前缀写法：
#   1) 直接拼接：https://ghproxy.net/      → https://ghproxy.net/https://github.com/a/b
#   2) 占位符：  https://x/{url}           → 替换成完整原链接
DEFAULT_PREFIXES: list[str] = [
    "https://ghfast.top/",
    "https://ghproxy.net/",
    "https://gh-proxy.com/",
    "https://gh.llkk.cc/",
    "https://github.moeyy.xyz/",
    "https://ghproxy.cc/",
    "https://hub.gitmirror.com/",
]

# 国内直连普遍偏慢的站点（用于给界面提示，不参与任何判断逻辑）
SLOW_HOSTS = (
    "github.com",
    "githubusercontent.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "gitlab.com",
    "sourceforge.net",
    "pypi.org",
    "files.pythonhosted.org",
    "nodejs.org",
    "download.jetbrains.com",
    "repo1.maven.org",
)

_PROBE_BYTES = 4 * 1024 * 1024      # 每次测速最多读 4 MB
_POOL = urllib3.PoolManager(num_pools=16, maxsize=16, retries=False,
                            timeout=urllib3.Timeout(connect=6, read=6),
                            cert_reqs="CERT_NONE")


def is_slow_host(url: str) -> bool:
    low = (url or "").lower()
    return any(h in low for h in SLOW_HOSTS)


def apply_prefix(url: str, prefix: str) -> str:
    p = (prefix or "").strip()
    if not p or not url:
        return url
    if "{url}" in p:
        return p.replace("{url}", url)
    if not p.endswith("/"):
        p += "/"
    return p + url


def build_candidates(url: str, prefixes: list[str] | None = None) -> list[str]:
    """原链接 + 各个前缀展开后的候选列表（去重，保持顺序）。"""
    out: list[str] = []
    for u in [url] + [apply_prefix(url, p) for p in (prefixes or [])]:
        if u and u not in out:
            out.append(u)
    return out


def probe_one(url: str, seconds: float = 3.0, max_bytes: int = _PROBE_BYTES) -> float:
    """粗略测速：边读边计时，返回 MB/s（0 表示不可用）。"""
    t0 = time.monotonic()
    got = 0
    try:
        resp = _POOL.request("GET", url, headers={"Range": f"bytes=0-{max_bytes - 1}",
                                                 "Accept-Encoding": "identity",
                                                 "User-Agent": "Mozilla/5.0"},
                             preload_content=False, redirect=True, retries=False)
        if resp.status not in (200, 206):
            resp.release_conn()
            return 0.0
        try:
            while got < max_bytes:
                if time.monotonic() - t0 > seconds:
                    break
                data = resp.read(262144)
                if not data:
                    break
                got += len(data)
        finally:
            resp.release_conn()
    except Exception:  # noqa: BLE001 - 任何异常都算“这个源不可用”
        return 0.0
    dt = max(time.monotonic() - t0, 0.2)
    return got / dt / 1024 / 1024


def rank(url: str, prefixes: list[str] | None = None, seconds: float = 3.0,
         workers: int = 6) -> list[tuple[str, float]]:
    """并发测速所有候选，按速度降序返回 [(url, MB/s)]。"""
    cands = build_candidates(url, prefixes)
    if not cands:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(cands))) as ex:
        speeds = list(ex.map(lambda u: probe_one(u, seconds), cands))
    pairs = list(zip(cands, speeds))
    pairs.sort(key=lambda x: x[1], reverse=True)
    return pairs


def best(url: str, prefixes: list[str] | None = None, seconds: float = 3.0,
         min_mbps: float = 0.3) -> tuple[str, float]:
    """返回 (最快且可用的 url, 速度)；都不可用时返回 (原 url, 0)。"""
    ranked = rank(url, prefixes, seconds)
    for u, s in ranked:
        if s >= min_mbps:
            return u, s
    return url, 0.0


def relay_request_text(url: str, filename: str = "") -> str:
    """生成“交给豆包接力下载”的话术，直接粘到对话里即可。"""
    name = f"（{filename}）" if filename else ""
    return (f"帮我接力下载这个文件{name}，我这边速度太慢：\n{url}")
