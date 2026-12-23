"""任务数据模型。"""
from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any

from .utils import sanitize_filename


class Status(str, Enum):
    WAITING = "等待中"
    CONNECTING = "连接中"
    METADATA = "获取种子信息"
    DOWNLOADING = "下载中"
    PAUSED = "已暂停"
    DONE = "已完成"
    ERROR = "出错"
    SEEDING = "做种中"
    REMOVED = "已删除"


ACTIVE = {Status.CONNECTING, Status.METADATA, Status.DOWNLOADING, Status.SEEDING}
FINISHED = {Status.DONE}


@dataclass
class DownloadTask:
    url: str
    save_dir: str
    filename: str = ""
    kind: str = "http"          # http | bt | torrent
    origin_url: str = ""        # 用户最初给的链接（换源/加速时的基准）
    mirror: str = ""            # 当前使用的加速前缀，空 = 直连
    size: int = -1              # -1 未知
    connections: int = 32
    status: Status = Status.WAITING
    downloaded: int = 0
    error: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    proxy: str = ""             # 空 = 用全局设置
    final_url: str = ""
    chunks: list[list[int]] = field(default_factory=list)  # [start, end, done]
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    total_conn: int = 0         # 当前活跃连接数
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    info_hash: str = ""
    auto_resume: bool = False   # 上次退出时仍在下载 → 启动后自动续传

    # 运行期字段（不落盘）
    speed: float = field(default=0.0, repr=False, compare=False)
    eta: float = field(default=-1.0, repr=False, compare=False)
    upload_speed: float = field(default=0.0, repr=False, compare=False)
    slow: bool = field(default=False, repr=False, compare=False)
    _slow_since: float = field(default=0.0, repr=False, compare=False)
    _last_bytes: int = field(default=0, repr=False, compare=False)
    _last_time: float = field(default=0.0, repr=False, compare=False)

    @property
    def base_url(self) -> str:
        """换源时用的原始链接。"""
        return self.origin_url or self.url

    # ---------- 路径 ----------
    @property
    def display_name(self) -> str:
        return self.filename or self.url

    @property
    def final_path(self) -> str:
        return os.path.join(self.save_dir, self.filename or "download")

    @property
    def part_path(self) -> str:
        return self.final_path + ".jfdl"

    @property
    def meta_path(self) -> str:
        return self.final_path + ".jfmeta"

    # ---------- 序列化 ----------
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("speed", "eta", "upload_speed", "slow", "_slow_since",
                  "_last_bytes", "_last_time"):
            d.pop(k, None)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DownloadTask":
        data = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        data.pop("speed", None)
        data.pop("eta", None)
        try:
            status = Status(data.get("status", Status.WAITING.value))
        except ValueError:
            status = Status.WAITING
        data["auto_resume"] = status in ACTIVE
        if status in ACTIVE:
            status = Status.PAUSED
        data["status"] = status
        return cls(**data)

    # ---------- 速度统计 ----------
    def tick_speed(self, now: float | None = None) -> None:
        now = now or time.time()
        if self._last_time == 0:
            self._last_time, self._last_bytes = now, self.downloaded
            return
        dt = now - self._last_time
        if dt < 0.2:
            return
        delta = max(0, self.downloaded - self._last_bytes)
        inst = delta / dt
        # 指数平滑，避免数字乱跳
        self.speed = inst if self.speed <= 0 else self.speed * 0.55 + inst * 0.45
        self._last_time, self._last_bytes = now, self.downloaded
        remain = (self.size - self.downloaded) if self.size > 0 else -1
        self.eta = remain / self.speed if self.speed > 500 and remain > 0 else (-1 if remain > 0 else 0)

    def reset_speed(self) -> None:
        self.speed = 0.0
        self.eta = -1.0
        self._last_time = 0.0
        self._last_bytes = self.downloaded
        self.total_conn = 0

    def set_filename(self, name: str) -> None:
        self.filename = sanitize_filename(name)
