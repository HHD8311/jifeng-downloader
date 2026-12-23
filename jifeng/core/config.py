"""应用配置与路径管理。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field, fields
from pathlib import Path

APP_NAME = "疾风下载器"
APP_ID = "JiFeng"


def app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    p = Path(base) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_download_dir() -> str:
    for cand in (Path(os.path.expanduser("~")) / "Downloads",
                 Path("D:/下载"), Path("D:/Downloads")):
        if cand.is_dir():
            return str(cand)
    p = Path(os.path.expanduser("~")) / "Downloads"
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


@dataclass
class Config:
    download_dir: str = field(default_factory=default_download_dir)
    connections: int = 32                 # 单任务默认连接数
    max_concurrent: int = 4               # 同时下载任务数
    global_limit_kb: int = 0              # 0 = 不限速
    proxy: str = ""                       # http://127.0.0.1:7890
    user_agent: str = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
    referer: str = ""
    clipboard_watch: bool = True
    slow_alert: bool = True               # 速度长期偏低时给出提示
    slow_alert_kbps: int = 800            # 低于该速度视为“慢”
    mirror_prefixes: list[str] = field(default_factory=list)  # 空 = 用内置候选
    open_when_done: bool = False
    close_to_tray: bool = True
    bt_port: int = 25113
    bt_dht: bool = True
    bt_upload_limit_kb: int = 0
    bt_sequential: bool = False
    bt_trackers: list[str] = field(default_factory=list)  # 空 = 用内置公共 tracker
    bt_meta_timeout: int = 40            # 磁力链等种子信息的容忍秒数，超时给提示
    bt_meta_relay: bool = True           # DHT 不通时按 infohash 向公共缓存取种子
    bt_meta_relay_timeout: float = 8.0   # 单次取种的超时秒数
    notify_when_done: bool = True

    # ---------- 持久化 ----------
    @classmethod
    def path(cls) -> Path:
        return app_data_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config":
        try:
            raw = json.loads(cls.path().read_text("utf-8"))
        except (OSError, ValueError):
            return cls()
        valid = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in valid})

    def save(self) -> None:
        try:
            self.path().write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8")
        except OSError:
            pass


def tasks_file() -> Path:
    return app_data_dir() / "tasks.json"
