"""BitTorrent / 磁力链接引擎（libtorrent 2.x）。"""
from __future__ import annotations

import os
import tempfile
import threading
import time

import urllib3

from .task import DownloadTask, Status
from . import torrent_meta

try:
    import libtorrent as lt
    HAS_LT = True
except Exception as _e:  # noqa: BLE001  打包环境里 DLL 缺失等情况也要能降级
    lt = None
    HAS_LT = False
    LT_ERROR = repr(_e)
else:
    LT_ERROR = ""

# 公共 tracker：磁力链没带 tr= 时补上，绕开被阻断的 DHT
DEFAULT_TRACKERS = [
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.tracker.cl:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "http://tracker.openbittorrent.com:80/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "https://tracker.tamersunion.org:443/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.moeking.me:6969/announce",
    "udp://explodie.org:6969/announce",
]

# DHT 引导节点（libtorrent 2.x 用 dht_bootstrap_nodes 设置项，不再调 add_dht_node）
DHT_ROUTERS = [
    "router.bittorrent.com",
    "dht.transmissionbt.com",
    "router.utorrent.com",
    "dht.aelitis.com",
    "router.bitcomet.com",
    "dht.libtorrent.org",
]


def _state_text(st) -> str:
    try:
        name = str(st.state)
    except (AttributeError, ValueError):
        return "下载中"
    mapping = {
        "checking_files": "校验中", "checking_resume_data": "校验中",
        "downloading_metadata": "获取种子信息", "downloading": "下载中",
        "finished": "做种中", "seeding": "做种中", "allocating": "分配空间",
        "queued_for_checking": "排队校验",
    }
    return mapping.get(name, "下载中")


class BtService:
    """全局单例：管理一个 libtorrent session 与所有 BT 任务。"""

    _instance: "BtService | None" = None
    _lock = threading.Lock()

    @classmethod
    def instance(cls, cfg=None) -> "BtService":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(cfg)
            return cls._instance

    def __init__(self, cfg):
        self.cfg = cfg
        self._handles: dict[str, object] = {}
        self._ses = None
        self._ses_lock = threading.Lock()

    # ------------------------------------------------------------------ 会话
    @property
    def session(self):
        with self._ses_lock:
            if self._ses is None:
                if not HAS_LT:
                    raise RuntimeError("未安装 libtorrent，无法下载 BT/磁力任务")
                settings = {
                    "listen_interfaces": f"0.0.0.0:{self.cfg.bt_port},[::]:{self.cfg.bt_port}",
                    "enable_dht": bool(self.cfg.bt_dht),
                    "enable_lsd": True,
                    "enable_upnp": True,
                    "enable_natpmp": True,
                    "alert_mask": 0,
                    "download_rate_limit": 0,
                    "upload_rate_limit": int(self.cfg.bt_upload_limit_kb) * 1024,
                    "announce_to_all_trackers": True,
                    "announce_to_all_tiers": True,
                    "prefer_udp_trackers": True,
                    "connections_limit": 800,
                    "active_downloads": 8,
                    "active_seeds": 8,
                    "active_limit": 20,
                    "aio_threads": 8,
                    "checking_mem_usage": 256,
                    "allow_multiple_connections_per_ip": True,
                }
                if self.cfg.bt_dht:
                    settings["dht_bootstrap_nodes"] = ",".join(
                        f"{h}:6881" for h in DHT_ROUTERS)
                self._ses = lt.session(settings)
            return self._ses

    def apply_limits(self) -> None:
        if self._ses is None:
            return
        self._ses.apply_settings({
            "upload_rate_limit": int(self.cfg.bt_upload_limit_kb) * 1024,
        })

    # ------------------------------------------------------------------ 添加
    def _torrent_file(self, url: str) -> str:
        pm = urllib3.PoolManager(retries=False, timeout=urllib3.Timeout(connect=15, read=60))
        headers = {"User-Agent": self.cfg.user_agent}
        if self.cfg.proxy:
            pm = urllib3.ProxyManager(self.cfg.proxy, retries=False,
                                      timeout=urllib3.Timeout(connect=15, read=60))
        resp = pm.request("GET", url, headers=headers, preload_content=False, redirect=True)
        if resp.status != 200:
            raise RuntimeError(f"种子文件下载失败 HTTP {resp.status}")
        fd, path = tempfile.mkstemp(suffix=".torrent")
        with os.fdopen(fd, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
        resp.release_conn()
        return path

    def add(self, task: DownloadTask) -> None:
        ses = self.session
        url = task.url
        if url.lower().startswith("magnet:"):
            trackers = [t.strip() for t in (self.cfg.bt_trackers or []) if t.strip()]
            trackers = trackers or DEFAULT_TRACKERS
            params = None
            # 兜底通道：DHT 被挡时直接按 infohash 向公共缓存取种子，拿到就不用等
            if getattr(self.cfg, "bt_meta_relay", True):
                data, why = torrent_meta.fetch(
                    url, trackers,
                    timeout=float(getattr(self.cfg, "bt_meta_relay_timeout", 8.0)),
                    proxy=self.cfg.proxy)
                if data:
                    fd, path = tempfile.mkstemp(suffix=".torrent")
                    with os.fdopen(fd, "wb") as f:
                        f.write(data)
                    try:
                        ti = lt.torrent_info(path)
                        params = lt.add_torrent_params()
                        params.ti = ti
                        task.final_url = path
                        task.error = ""
                        if not task.filename:
                            task.filename = ti.name()
                    except Exception:  # noqa: BLE001
                        params = None
                        try:
                            os.remove(path)
                        except OSError:
                            pass
            if params is None:
                params = lt.parse_magnet_uri(url)
                name = params.name or ""
                if name and not task.filename:
                    task.filename = name
                # 磁力链没自带 tracker 时补公共 tracker，避免只靠被阻断的 DHT
                if not list(params.trackers):
                    params.trackers = trackers
        else:
            path = url
            if url.lower().startswith("http"):
                path = self._torrent_file(url)
                task.final_url = path
            if not os.path.exists(path):
                raise RuntimeError("找不到种子文件")
            ti = lt.torrent_info(path)
            params = lt.add_torrent_params()
            params.ti = ti
            if not task.filename:
                task.filename = ti.name()
        os.makedirs(task.save_dir, exist_ok=True)
        params.save_path = task.save_dir
        if self.cfg.bt_sequential:
            params.flags |= lt.torrent_flags.sequential_download
        try:
            params.flags |= lt.torrent_flags.auto_managed
        except AttributeError:
            pass
        handle = ses.add_torrent(params)
        self._handles[task.id] = handle

    # ------------------------------------------------------------------ 控制
    def handle(self, task_id: str):
        return self._handles.get(task_id)

    def pause(self, task_id: str) -> None:
        h = self._handles.get(task_id)
        if h is not None:
            try:
                h.pause()
            except RuntimeError:
                pass

    def resume(self, task_id: str) -> None:
        h = self._handles.get(task_id)
        if h is not None:
            try:
                h.resume()
            except RuntimeError:
                pass

    def remove(self, task_id: str) -> None:
        h = self._handles.pop(task_id, None)
        if h is None:
            return
        try:
            self.session.remove_torrent(h)
        except RuntimeError:
            pass

    def torrent_handle_ids(self) -> list[str]:
        return list(self._handles)

    # ------------------------------------------------------------------ 状态
    def poll(self, tasks: list[DownloadTask]) -> None:
        for task in tasks:
            if task.kind not in ("bt", "torrent"):
                continue
            h = self._handles.get(task.id)
            if h is None:
                continue
            try:
                st = h.status()
            except RuntimeError:
                continue
            if not st.has_metadata:
                # 磁力链：还在等种子信息（peers 为 0 说明一个节点都没连上）
                task.total_conn = int(getattr(st, "num_peers", 0) or 0)
                task.speed = 0.0
                task.upload_speed = 0.0
                if task.status is not Status.METADATA:
                    task.status = Status.METADATA
                continue
            if task.status is Status.METADATA:
                task.status = Status.DOWNLOADING
            try:
                total = int(st.total_wanted)
            except AttributeError:
                total = int(getattr(st, "total", 0))
            task.size = total
            task.downloaded = int(st.total_wanted_done if hasattr(st, "total_wanted_done") else st.total_done)
            task.speed = float(st.download_rate)
            task.upload_speed = float(st.upload_rate)
            task.total_conn = int(st.num_peers) + int(getattr(st, "num_seeds", 0) or 0)
            if not task.filename and st.name:
                task.filename = st.name
            remain = max(0, total - task.downloaded)
            task.eta = remain / task.speed if task.speed > 1024 else -1
            if st.progress >= 0.99999 or bool(getattr(st, "is_seeding", False)):
                if task.status is not Status.DONE:
                    task.status = Status.DONE
                    task.finished_at = time.time()
                    task.downloaded = total or task.downloaded
            elif task.status is Status.DONE:
                pass
