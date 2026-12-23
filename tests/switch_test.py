"""换源续传实测：从慢源（GitHub 直连）下到一半，换到快源继续，校验哈希。

用法：python tests/switch_test.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.config import Config, tasks_file          # noqa: E402
from jifeng.core.manager import DownloadManager            # noqa: E402
from jifeng.core.task import Status                        # noqa: E402

DIRECT = ("https://github.com/git-for-windows/git/releases/download/"
          "v2.45.0.windows.1/Git-2.45.0-64-bit.exe")
RELAY = "https://aka.doubaocdn.com/s/JkZNaeMINd"
EXPECT = "7694a2118ac80146636be1ee751ee81d2aea7e9106d29dd8fed06c32cff0c59f"
SIZE = 67797640


def main() -> int:
    backup = None
    tf = Path(tasks_file())
    if tf.exists():
        backup = tf.read_text("utf-8")

    tmp = tempfile.mkdtemp(prefix="jf_switch_")
    cfg = Config()
    cfg.download_dir = tmp
    cfg.connections = 16
    cfg.slow_alert = False
    mgr = DownloadManager(cfg)

    task = mgr.add_url(DIRECT, save_dir=tmp, connections=16)
    assert task is not None
    print(f"① 直连 GitHub 开始下载：{task.status.value}")

    t0 = time.time()
    while time.time() - t0 < 30 and task.downloaded < 6 * 1024 * 1024:
        mgr.tick()                      # 界面定时器平时就是干这个
        time.sleep(0.5)
    part = task.downloaded
    speed_before = part / max(time.time() - t0, 0.1) / 1024 / 1024
    print(f"② 10 秒左右下了 {part / 1024 / 1024:.1f} MB，直连约 {speed_before:.2f} MB/s")

    ok = mgr.switch_source(task, RELAY, mirror="relay")
    print(f"③ 换源到国内直链：{ok}，进度保留 {task.downloaded / 1024 / 1024:.1f} MB")
    kept = task.downloaded >= part - 1024 * 1024

    t1 = time.time()
    while time.time() - t1 < 120 and task.status in (Status.WAITING, Status.CONNECTING,
                                                     Status.DOWNLOADING):
        mgr.tick()
        time.sleep(0.5)
    print(f"④ 换源后 {time.time() - t1:.1f}s 结束，状态 {task.status.value}，"
          f"大小 {task.size}")

    h = hashlib.sha256()
    with open(task.final_path, "rb") as f:
        for blk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(blk)
    digest = h.hexdigest()

    print(f"⑤ sha256 {digest[:16]}… 期望 {EXPECT[:16]}…")
    checks = [
        ("换源后保留已下进度", kept),
        ("状态已完成", task.status is Status.DONE),
        ("文件大小正确", task.size == SIZE),
        ("哈希一致", digest == EXPECT),
        ("临时文件已清理", not os.path.exists(task.part_path)
         and not os.path.exists(task.meta_path)),
    ]
    fails = [n for n, c in checks if not c]
    for n, c in checks:
        print(("  ok   " if c else "  FAIL ") + n)

    mgr.tasks = []
    mgr.save(force=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if backup is not None:
        tf.write_text(backup, "utf-8")
    else:
        try:
            tf.unlink()
        except OSError:
            pass

    print("\n" + ("换源续传验证通过 ✔" if not fails else f"失败: {fails}"))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
