"""BT / 磁力 引擎连通性测试：加载 .torrent、抓取元数据、观察下载速率。"""
from __future__ import annotations

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.bt_engine import BtService, HAS_LT  # noqa: E402
from jifeng.core.config import Config                # noqa: E402
from jifeng.core.task import DownloadTask, Status    # noqa: E402

TORRENT = "https://webtorrent.io/torrents/sintel.torrent"


def main() -> int:
    if not HAS_LT:
        print("libtorrent 缺失")
        return 1
    tmp = tempfile.mkdtemp(prefix="jf_bt_")
    cfg = Config()
    cfg.download_dir = tmp
    bt = BtService(cfg)
    task = DownloadTask(url=TORRENT, save_dir=tmp, kind="bt", status=Status.DOWNLOADING)
    print("添加种子:", TORRENT)
    bt.add(task)
    print("名称:", task.filename)
    for i in range(40):
        time.sleep(1)
        bt.poll([task])
        print(f"\r{i:2d}s  {task.downloaded / 1e6:8.2f} MB / "
              f"{(task.size / 1e6 if task.size > 0 else -1):8.2f} MB  "
              f"↓{task.speed / 1e6:5.2f} MB/s  连接 {task.total_conn}  状态 {task.status.value}",
              end="", flush=True)
        if task.status is Status.DONE:
            break
    print()
    files = []
    for root, _, fs in os.walk(tmp):
        for f in fs:
            files.append(os.path.join(root, f))
    print("下载目录内容:", [(os.path.basename(f), os.path.getsize(f)) for f in files][:6])
    bt.remove(task.id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
