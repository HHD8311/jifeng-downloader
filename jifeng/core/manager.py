"""下载任务管理器：队列、并发、持久化、速度统计。"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

from .bt_engine import HAS_LT, BtService
from .config import Config, tasks_file
from .http_engine import Cancelled, EngineError, HttpEngine, RateLimiter
from .task import ACTIVE, DownloadTask, Status
from .utils import decode_special_link, guess_is_torrent, normalize_url
from .utils import sanitize_filename as sanitize_name


class DownloadManager:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.tasks: list[DownloadTask] = []
        self._engines: dict[str, HttpEngine] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        self.limiter = RateLimiter(cfg.global_limit_kb)
        self.bt = BtService.instance(cfg)
        self.listeners: list[Callable[[str, DownloadTask], None]] = []
        self._last_save = 0.0
        self._notified: set[str] = set()
        self._shutting_down = False

    # ------------------------------------------------------------------ 事件
    def on_event(self, fn: Callable[[str, DownloadTask], None]) -> None:
        self.listeners.append(fn)

    def _emit(self, kind: str, task: DownloadTask) -> None:
        for fn in list(self.listeners):
            try:
                fn(kind, task)
            except Exception:  # noqa: BLE001 - 界面回调不应影响下载
                pass

    # ------------------------------------------------------------- 持久化
    def load(self) -> None:
        try:
            raw = json.loads(Path(tasks_file()).read_text("utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, list):
            return
        out = []
        for item in raw:
            try:
                task = DownloadTask.from_dict(item)
            except (TypeError, ValueError, AttributeError):
                continue
            if task.status is Status.DONE:
                if not (task.size > 0 and os.path.exists(task.final_path)):
                    task.status = Status.PAUSED
            out.append(task)
        self.tasks = out
        for t in self.tasks:
            if t.auto_resume and t.status is not Status.DONE:
                t.status = Status.WAITING

    def save(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_save < 1.5:
            return
        self._last_save = now
        try:
            data = [t.to_dict() for t in self.tasks if t.status is not Status.REMOVED]
            tmp = str(tasks_file()) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, tasks_file())
        except OSError:
            pass

    # ------------------------------------------------------------------ 增删
    def add_url(self, raw_url: str, save_dir: str | None = None, filename: str = "",
                connections: int | None = None, headers: dict[str, str] | None = None,
                proxy: str = "", start: bool = True) -> DownloadTask | None:
        url, proto = decode_special_link(raw_url.strip())
        url = normalize_url(url)
        if not url or not url.lower().startswith(("http://", "https://", "ftp://",
                                                  "magnet:", "ed2k:")) and not url.lower().endswith(".torrent"):
            return None
        kind = "http"
        if url.lower().startswith("magnet:") or url.lower().endswith(".torrent"):
            kind = "bt"
        elif url.lower().startswith("ed2k:"):
            kind = "ed2k"
        task = DownloadTask(
            url=url,
            save_dir=save_dir or self.cfg.download_dir,
            filename=filename,
            kind=kind,
            origin_url=url,
            connections=int(connections or self.cfg.connections),
            headers=dict(headers or {}),
            proxy=proxy,
            status=Status.WAITING if start else Status.PAUSED,
        )
        with self._lock:
            self.tasks.append(task)
        self.save(force=True)
        return task

    def remove(self, task: DownloadTask, delete_files: bool = False) -> None:
        self.pause(task, quiet=True)
        self.bt.remove(task.id)
        with self._lock:
            if task in self.tasks:
                self.tasks.remove(task)
        task.status = Status.REMOVED
        if delete_files:
            for p in (task.part_path, task.meta_path):
                try:
                    os.remove(p)
                except OSError:
                    pass
            try:
                if os.path.isfile(task.final_path):
                    os.remove(task.final_path)
            except OSError:
                pass
        self.save(force=True)

    def clear_finished(self, delete_files: bool = False) -> None:
        for t in [t for t in self.tasks if t.status is Status.DONE]:
            self.remove(t, delete_files)

    # ------------------------------------------------------------------ 控制
    def start(self, task: DownloadTask) -> None:
        if task.status in ACTIVE:
            return
        if task.status is Status.DONE:
            return
        task.error = ""
        task.reset_speed()
        if task.kind in ("bt", "torrent"):
            if not HAS_LT:
                task.status = Status.ERROR
                task.error = "未安装 libtorrent 组件"
                return
            task.status = Status.CONNECTING
            try:
                self.bt.add(task)
                task.status = Status.METADATA      # 等种子信息，拿到 metadata 后由 poll 改成下载中
            except Exception as e:  # noqa: BLE001
                task.status = Status.ERROR
                task.error = str(e)
            return

        if task.kind == "ed2k":
            task.status = Status.ERROR
            task.error = "暂不支持 ed2k 协议（可改用 BT/磁力或直链）"
            return
        if task.url.lower().startswith("ftp://"):
            task.status = Status.ERROR
            task.error = "暂不支持 FTP 直链，请改用 HTTP/HTTPS 或 BT"
            return

        task.status = Status.CONNECTING
        # 避免同名任务同时写同一个临时文件
        if task.filename:
            used = {e.task.part_path for e in self._engines.values()}
            if task.part_path in used:
                base, ext = os.path.splitext(task.filename)
                i = 2
                while os.path.join(task.save_dir, f"{base} ({i}){ext}.jfdl") in used:
                    i += 1
                task.filename = sanitize_name(f"{base} ({i}){ext}")
        engine = HttpEngine(task, self.cfg, self.limiter)
        self._engines[task.id] = engine
        th = threading.Thread(target=self._run_http, args=(task, engine),
                             daemon=True, name=f"task-{task.id}")
        self._threads[task.id] = th
        th.start()

    def _run_http(self, task: DownloadTask, engine: HttpEngine) -> None:
        try:
            engine.run()
            task.status = Status.DONE
            task.finished_at = time.time()
            task.reset_speed()
            task.speed = 0.0
            task.eta = 0
            self._emit("done", task)
        except Cancelled:
            # 主动退出程序时保留"下载中"状态，下次启动自动接着下
            task.status = Status.DOWNLOADING if self._shutting_down else Status.PAUSED
            task.reset_speed()
        except EngineError as e:
            task.status = Status.ERROR
            task.error = str(e)
            task.reset_speed()
            self._emit("error", task)
        except Exception as e:  # noqa: BLE001
            task.status = Status.ERROR
            task.error = f"{e.__class__.__name__}: {e}"
            task.reset_speed()
            self._emit("error", task)
        finally:
            self._engines.pop(task.id, None)
            self._threads.pop(task.id, None)
            self.save(force=True)

    def pause(self, task: DownloadTask, quiet: bool = False) -> None:
        task.auto_resume = False
        engine = self._engines.get(task.id)
        if engine is not None:
            engine.pause()
            th = self._threads.get(task.id)
            if th is not None:
                th.join(3.0)
        if task.kind in ("bt", "torrent"):
            self.bt.pause(task.id)
        if task.status not in (Status.DONE, Status.ERROR) or quiet:
            task.status = Status.PAUSED
        task.reset_speed()
        if not quiet:
            self.save(force=True)

    def pause_all(self) -> None:
        for t in list(self.tasks):
            if t.status in ACTIVE:
                self.pause(t)

    def resume(self, task: DownloadTask) -> None:
        if task.status is Status.DONE:
            return
        task.auto_resume = True
        if task.kind in ("bt", "torrent") and self.bt.handle(task.id) is not None:
            self.bt.resume(task.id)
            task.status = Status.DOWNLOADING
            return
        self.start(task)

    def restart(self, task: DownloadTask) -> None:
        """清空进度后重新下载。"""
        self.pause(task, quiet=True)
        self.bt.remove(task.id)
        for p in (task.part_path, task.meta_path):
            try:
                os.remove(p)
            except OSError:
                pass
        task.downloaded = 0
        task.chunks = []
        task.error = ""
        task.status = Status.WAITING
        task.slow = False
        task._slow_since = 0.0
        self.start(task)

    def switch_source(self, task: DownloadTask, new_url: str, mirror: str = "") -> bool:
        """换源续传：换一条链接（通常是加速前缀），已下载的分块继续有效。

        仅在分块信息能对得上（同尺寸、par 文件存在）时才能真正续传；
        对不上时引擎会自动从头开始，不会产生错误数据。
        """
        if task.kind not in ("http", "ed2k"):
            return False
        if not new_url or new_url == task.url:
            return False
        if task.status is Status.DONE:
            return False
        self.pause(task, quiet=True)
        task.url = new_url
        task.mirror = mirror
        task.final_url = ""
        task.error = ""
        task.slow = False
        task._slow_since = 0.0
        task.auto_resume = True
        task.status = Status.WAITING
        self.start(task)
        self.save(force=True)
        return True

    # ------------------------------------------------------------ 慢速检测
    def _check_slow(self, now: float) -> None:
        if not getattr(self.cfg, "slow_alert", True):
            return
        limit = max(64, int(getattr(self.cfg, "slow_alert_kbps", 800))) * 1024
        for t in list(self.tasks):
            # BT / 磁力：卡在"获取种子信息"就是没连上任何节点（多半 DHT 被阻断）
            if t.kind in ("bt", "torrent"):
                if t.status is Status.METADATA:
                    if t._slow_since <= 0:
                        t._slow_since = now
                    elif not t.slow and now - t._slow_since >= max(
                            5, int(getattr(self.cfg, "bt_meta_timeout", 40))):
                        t.slow = True
                        t.error = ("已等待 %d 秒仍没拿到种子信息：当前 %d 个节点。"
                                   % (int(now - t._slow_since), t.total_conn))
                        self._emit("stall", t)
                else:
                    t.slow = False
                    t._slow_since = 0.0
                continue
            if t.kind != "http":
                continue
            # 连了很久还一个字节都没下来 → 当作“卡住/连不上”
            if t.status is Status.CONNECTING:
                if t._slow_since <= 0:
                    t._slow_since = now
                elif not t.slow and now - t._slow_since >= 20:
                    t.slow = True
                    self._emit("stall", t)
                continue
            if t.status is not Status.DOWNLOADING:
                t.slow = False
                t._slow_since = 0.0
                continue
            # 小文件、刚开头、速度为 0 的都不判断，避免误报
            if (t.size > 0 and t.size < 20 * 1024 * 1024) or t.speed <= 0:
                continue
            if t.downloaded < 4 * 1024 * 1024:
                continue
            if t.speed < limit:
                if t._slow_since <= 0:
                    t._slow_since = now
                elif not t.slow and now - t._slow_since >= 12:
                    t.slow = True
                    self._emit("slow", t)
            else:
                t._slow_since = 0.0
                t.slow = False

    def set_global_limit(self, kbps: int) -> None:
        self.cfg.global_limit_kb = max(0, int(kbps))
        self.limiter.set_limit(self.cfg.global_limit_kb)

    # ------------------------------------------------------------------ 调度
    def tick(self) -> tuple[float, float, int]:
        """由界面定时器调用：推进队列、刷新速度。返回 (总下载速度, 总上传速度, 活动任务数)。"""
        active = 0
        for t in list(self.tasks):
            if t.status in ACTIVE:
                active += 1
            if t.kind in ("http", "ed2k") and t.status in ACTIVE:
                t.tick_speed()
        try:
            self.bt.poll([t for t in self.tasks if t.kind in ("bt", "torrent")])
        except Exception:  # noqa: BLE001
            pass

        # 完成通知去重
        for t in self.tasks:
            if t.status is Status.DONE and t.id not in self._notified:
                self._notified.add(t.id)
                self._emit("done", t)

        slots = max(1, int(self.cfg.max_concurrent)) - active
        if slots > 0:
            for t in list(self.tasks):
                if slots <= 0:
                    break
                if t.status is Status.WAITING:
                    self.start(t)
                    if t.status in ACTIVE:
                        slots -= 1

        down = sum(t.speed for t in self.tasks if t.status in ACTIVE)
        up = sum(t.upload_speed for t in self.tasks if t.status in ACTIVE)
        self._check_slow(time.time())
        self.save()
        return down, up, active

    def shutdown(self) -> None:
        """停掉所有连接并保存：进行中的任务保留"下载中"状态，下次启动自动续传。"""
        self._shutting_down = True
        for t in list(self.tasks):
            if t.status in ACTIVE:
                engine = self._engines.get(t.id)
                if engine is not None:
                    engine.pause()
                if t.kind in ("bt", "torrent"):
                    self.bt.pause(t.id)
                t.reset_speed()
        for th in list(self._threads.values()):
            th.join(3.0)
        self.save(force=True)

    # ------------------------------------------------------------------ 统计
    @property
    def active_count(self) -> int:
        return sum(1 for t in self.tasks if t.status in ACTIVE)

    @property
    def done_count(self) -> int:
        return sum(1 for t in self.tasks if t.status is Status.DONE)


def open_in_explorer(path: str) -> None:
    import subprocess
    try:
        if os.path.isdir(path):
            os.startfile(path)  # noqa: S606
        elif os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", path])
        else:
            parent = os.path.dirname(path)
            if os.path.isdir(parent):
                os.startfile(parent)  # noqa: S606
    except OSError:
        pass


def disk_free(path: str) -> int:
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return -1
