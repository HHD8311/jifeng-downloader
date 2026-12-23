"""多连接分段 HTTP/HTTPS 下载引擎。

设计要点（对齐并超越迅雷的常规 HTTP 下载速度）：
1. Range 分块 + 动态工作量队列：32~64 条连接按小块竞争领取，谁先下完谁接着领，
   避免固定分段常见的"最后一段拖尾"问题，带宽尽可能跑满。
2. 每块独立记录进度，随时暂停/续传/断点重启，不需要重下。
3. 预分配目标文件（NTFS 稀疏），边下边定位写入，无内存堆积。
4. 连接出错自动退避重试，服务器忽略 Range 时无缝降级为单流下载。
"""
from __future__ import annotations

import json
import os
import ssl
import threading
import time
from typing import Callable
from urllib.parse import urljoin, urlparse

import urllib3

from .task import DownloadTask, Status
from .utils import filename_from_cd, filename_from_url, guess_is_torrent, sanitize_filename

MB = 1024 * 1024
READ_SIZE = 256 * 1024
MAX_CHUNK = 32 * MB
MIN_CHUNK = 1 * MB


class EngineError(Exception):
    def __init__(self, msg: str, status: int = 0):
        super().__init__(msg)
        self.status = status


class Cancelled(Exception):
    """用户暂停/取消。"""


class RateLimiter:
    """全局令牌桶限速。"""

    def __init__(self, kbps: int = 0):
        self.limit = max(0, kbps) * 1024
        self._lock = threading.Lock()
        self._next = 0.0

    def set_limit(self, kbps: int) -> None:
        with self._lock:
            self.limit = max(0, kbps) * 1024

    def consume(self, nbytes: int) -> None:
        if self.limit <= 0:
            return
        with self._lock:
            now = time.monotonic()
            self._next = max(self._next, now) + nbytes / self.limit
            wait = self._next - now
        if wait > 0:
            time.sleep(min(wait, 2.0))


class HttpEngine:
    def __init__(self, task: DownloadTask, cfg, limiter: RateLimiter | None = None):
        self.task = task
        self.cfg = cfg
        self.limiter = limiter
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._open_conns = 0
        self._chunks: list[list[int]] = []
        self._cursor = 0
        self._resume_pos = 0
        self._error: str | None = None
        self._range_ok = False
        self._etag = ""
        self._pm: urllib3.PoolManager | None = None
        self._part = task.part_path
        self._final = task.final_path
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ 基础
    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "User-Agent": self.cfg.user_agent,
            "Accept": "*/*",
            "Accept-Encoding": "identity",   # 分段下载必须拿原始字节
            "Connection": "keep-alive",
        }
        if self.cfg.referer:
            h["Referer"] = self.cfg.referer
        h.update(self.task.headers or {})
        if extra:
            h.update(extra)
        return h

    def _build_pool(self, insecure: bool = False):
        proxy = (self.task.proxy or self.cfg.proxy or "").strip()
        n = max(8, int(self.task.connections) + 8)
        kwargs = dict(
            num_pools=n,
            maxsize=n,
            block=True,
            retries=False,
            timeout=urllib3.Timeout(connect=15, read=45),
            cert_reqs="CERT_NONE" if insecure else "CERT_REQUIRED",
            assert_hostname=False if insecure else None,
        )
        if insecure and not kwargs["assert_hostname"]:
            kwargs.pop("assert_hostname")
        if proxy:
            pm = urllib3.ProxyManager(proxy, **kwargs)
        else:
            pm = urllib3.PoolManager(**kwargs)
        return pm

    def _request(self, url: str, headers: dict[str, str], follow: bool = True):
        """带手动重定向处理的请求，返回 (resp, final_url)。"""
        for _ in range(10):
            try:
                resp = self._pm.request("GET", url, headers=headers,
                                        preload_content=False, redirect=False, retries=False)
            except (urllib3.exceptions.SSLError, ssl.SSLError):
                self._pm = self._build_pool(insecure=True)
                resp = self._pm.request("GET", url, headers=headers,
                                        preload_content=False, redirect=False, retries=False)
            if follow and resp.status in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location") or resp.headers.get("Location")
                resp.release_conn()
                if not loc:
                    return resp, url
                url = urljoin(url, loc)
                continue
            return resp, url
        raise EngineError("重定向次数过多")

    # ------------------------------------------------------------- 探测信息
    def probe(self) -> None:
        task = self.task
        self._pm = self._build_pool()
        headers = self._headers({"Range": "bytes=0-0"})
        resp, final_url = self._request(task.url, headers)
        status = resp.status
        size = -1
        range_ok = False
        hdrs = resp.headers

        if status == 206:
            range_ok = True
            cr = hdrs.get("content-range", "") or hdrs.get("Content-Range", "")
            if "/" in cr:
                try:
                    size = int(cr.rsplit("/", 1)[1])
                except ValueError:
                    size = -1
            if size < 0:
                cl = hdrs.get("content-length")
                size = int(cl) if cl and cl.isdigit() else -1
        elif status == 200:
            cl = hdrs.get("content-length")
            size = int(cl) if cl and cl.isdigit() else -1
            range_ok = "bytes" in (hdrs.get("accept-ranges", "") or "").lower()
        elif status in (401, 403):
            resp.release_conn()
            raise EngineError(f"服务器拒绝访问（HTTP {status}），可能需要 Cookie/Referer", status)
        elif status == 404:
            resp.release_conn()
            raise EngineError("文件不存在（HTTP 404）", status)
        else:
            resp.release_conn()
            raise EngineError(f"服务器返回 HTTP {status}", status)

        if not task.filename:
            name = filename_from_cd(hdrs.get("content-disposition")) or filename_from_url(final_url)
            if not name:
                name = urlparse(final_url).netloc.replace(":", "_") + ".bin"
            if name.lower().endswith(".torrent"):
                task.kind = "torrent"
            task.set_filename(name)
        self._etag = hdrs.get("etag", "") or ""
        resp.release_conn()

        task.size = size
        task.final_url = final_url
        task.url = final_url if final_url and final_url != task.url else task.url
        self._range_ok = range_ok and size > MIN_CHUNK
        if size <= 0:
            self._range_ok = False

    # --------------------------------------------------------------- 分块规划
    def _plan_chunks(self) -> None:
        size = self.task.size
        n = max(1, int(self.task.connections))
        if not self._range_ok:
            self._chunks = [[0, max(0, size - 1), 0]]
            self._range_ok = False
            return
        target = max(MIN_CHUNK, min(MAX_CHUNK, size // max(1, n * 8)))
        chunks = []
        pos = 0
        while pos < size:
            end = min(pos + target - 1, size - 1)
            chunks.append([pos, end, 0])
            pos = end + 1
        self._chunks = chunks

    def _load_state(self) -> bool:
        """尝试读取断点信息，成功则恢复。"""
        try:
            with open(self.task.meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            return False
        if meta.get("size") != self.task.size or not os.path.exists(self._part):
            return False
        try:
            if os.path.getsize(self._part) != self.task.size:
                return False
        except OSError:
            return False
        chunks = meta.get("chunks") or []
        if not chunks:
            return False
        self._chunks = [[int(c[0]), int(c[1]), int(c[2])] for c in chunks]
        # 边界保护
        for c in self._chunks:
            c[2] = max(0, min(c[2], c[1] - c[0] + 1))
        return True

    def _save_state(self) -> None:
        try:
            with self._lock:
                data = {"url": self.task.final_url or self.task.url,
                        "size": self.task.size, "etag": self._etag,
                        "chunks": self._chunks, "ts": time.time()}
                snapshot = json.loads(json.dumps(data))
            tmp = self.task.meta_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snapshot, f)
            os.replace(tmp, self.task.meta_path)
        except OSError:
            pass

    def _prepare_file(self) -> None:
        os.makedirs(self.task.save_dir, exist_ok=True)
        if self._range_ok and not os.path.exists(self._part):
            with open(self._part, "wb") as f:
                f.truncate(self.task.size)   # 预分配，稀疏文件秒完成
        elif not os.path.exists(self._part):
            with open(self._part, "ab"):
                pass

    # ----------------------------------------------------------------- 下载块
    def _next_chunk(self) -> int | None:
        with self._lock:
            n = len(self._chunks)
            while self._cursor < n:
                idx = self._cursor
                self._cursor += 1
                c = self._chunks[idx]
                if c[0] + c[2] <= c[1]:
                    self._open_conns += 1
                    self.task.total_conn = self._open_conns
                    return idx
            return None

    def _close_conn(self) -> None:
        with self._lock:
            self._open_conns = max(0, self._open_conns - 1)
            self.task.total_conn = self._open_conns

    def _commit(self, nbytes: int) -> None:
        with self._lock:
            self.task.downloaded += nbytes
        if self.limiter:
            self.limiter.consume(nbytes)

    def _download_chunk(self, idx: int) -> None:
        task = self.task
        try:
            while not self._stop.is_set():
                with self._lock:
                    start, end, done = self._chunks[idx]
                pos = start + done
                if pos > end:
                    return
                headers = self._headers({"Range": f"bytes={pos}-{end}"})
                attempts = 0
                while pos <= end and not self._stop.is_set():
                    try:
                        resp, _ = self._request(task.url, headers)
                        if resp.status == 416:
                            resp.release_conn()
                            with self._lock:
                                self._chunks[idx][2] = end - start + 1
                            task.downloaded += (end - start + 1) - done
                            return
                        if resp.status not in (200, 206):
                            resp.release_conn()
                            raise EngineError(f"HTTP {resp.status}", resp.status)
                        if resp.status == 200 and pos != 0:
                            resp.release_conn()
                            raise EngineError("服务器不支持分段下载")
                        with open(self._part, "r+b") as fp:
                            fp.seek(pos)
                            while pos <= end and not self._stop.is_set():
                                data = resp.read(min(READ_SIZE, end - pos + 1))
                                if not data:
                                    break
                                fp.write(data)
                                pos += len(data)
                                with self._lock:
                                    self._chunks[idx][2] += len(data)
                                self._commit(len(data))
                        resp.release_conn()
                        attempts = 0
                        if pos > end:
                            return
                    except Cancelled:
                        return
                    except EngineError as e:
                        if "不支持分段" in str(e):
                            raise
                        attempts += 1
                        if attempts > 6:
                            raise
                        self._stop.wait(min(30, 1.5 ** attempts))
                    except (urllib3.exceptions.HTTPError, OSError, ValueError) as e:
                        attempts += 1
                        if attempts > 8:
                            raise EngineError(f"连接失败：{e.__class__.__name__} {e}")
                        self._stop.wait(min(30, 1.2 ** attempts))
        finally:
            self._close_conn()

    # ------------------------------------------------------------------ 主流程
    def run(self) -> None:
        task = self.task
        try:
            self.probe()
            # 探测后才知道真实文件名，此处刷新目标路径
            self._part = task.part_path
            self._final = task.final_path
            if task.kind == "torrent":
                raise EngineError("这是 .torrent 文件，请交给 BT 引擎处理")
            resumed = self._load_state()
            if not resumed:
                self._plan_chunks()
            self._prepare_file()
            if resumed:
                with self._lock:
                    task.downloaded = sum(c[2] for c in self._chunks)
            else:
                task.downloaded = 0
            self._save_state()

            task.status = Status.DOWNLOADING
            pending = max(1, sum(1 for c in self._chunks if c[0] + c[2] <= c[1]))
            nthreads = min(max(1, int(task.connections)), pending) if self._range_ok else 1
            nthreads = max(1, nthreads)

            threads = [threading.Thread(target=self._worker, daemon=True,
                                        name=f"jf-{task.id}-{i}") for i in range(nthreads)]
            for t in threads:
                t.start()
            last_save = time.time()
            while any(t.is_alive() for t in threads):
                for t in threads:
                    t.join(0.5)
                if self._stop.is_set():
                    break
                if time.time() - last_save > 1.5:
                    self._save_state()
                    last_save = time.time()
            for t in threads:
                t.join(2.0)

            if self._stop.is_set():
                self._save_state()
                raise Cancelled()

            if self._error:
                self._save_state()
                raise EngineError(self._error)

            # 完整性校验
            if task.size > 0:
                got = os.path.getsize(self._part)
                if got != task.size:
                    raise EngineError(f"文件大小不符（{got}/{task.size}），请重试")
            part_path = self._part
            if os.path.exists(self._final):
                base, ext = os.path.splitext(os.path.basename(self._final))
                i = 1
                while True:
                    name = sanitize_filename(f"{base} ({i}){ext}")
                    cand = os.path.join(task.save_dir, name)
                    if not os.path.exists(cand) and not os.path.exists(cand + ".jfdl"):
                        break
                    i += 1
                old_meta = task.meta_path
                task.filename = name
                self._final = task.final_path
                self._part = task.part_path
                try:
                    os.remove(old_meta)
                except OSError:
                    pass
            os.replace(part_path, self._final)
            try:
                os.remove(self.task.meta_path)
            except OSError:
                pass
            if task.size < 0:
                task.size = os.path.getsize(self._final)
            task.downloaded = task.size
        except Cancelled:
            raise
        except EngineError:
            raise
        except (OSError, ValueError, urllib3.exceptions.HTTPError) as e:
            raise EngineError(f"{e.__class__.__name__}: {e}") from e

    def _worker(self) -> None:
        try:
            while not self._stop.is_set():
                idx = self._next_chunk()
                if idx is None:
                    return
                self._download_chunk(idx)
        except EngineError as e:
            with self._lock:
                if not self._error:
                    self._error = str(e)
            self._stop.set()
        except (OSError, ValueError) as e:
            with self._lock:
                if not self._error:
                    self._error = f"{e.__class__.__name__}: {e}"
            self._stop.set()

    # --------------------------------------------------------------- 外部控制
    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, daemon=True, name=f"jf-{self.task.id}")

    def pause(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()
