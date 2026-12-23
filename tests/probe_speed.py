"""限时测速：下载 N 秒就停，用来比较不同源/镜像/接力的实际速度。

用法：python tests/probe_speed.py <url> [秒数] [连接数]
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.config import Config           # noqa: E402
from jifeng.core.http_engine import HttpEngine  # noqa: E402
from jifeng.core.task import DownloadTask       # noqa: E402


def probe(url: str, seconds: float = 12, conns: int = 32) -> tuple[float, int, str]:
    tmp = tempfile.mkdtemp(prefix="jf_probe_")
    task = DownloadTask(url=url, save_dir=tmp, connections=conns)
    engine = HttpEngine(task, Config())
    box: dict[str, BaseException | None] = {"err": None}

    def run():
        try:
            engine.run()
        except BaseException as e:  # noqa: BLE001
            box["err"] = e

    th = threading.Thread(target=run, daemon=True)
    t0 = time.time()
    th.start()
    marks = []
    while th.is_alive() and time.time() - t0 < seconds:
        time.sleep(0.4)
        marks.append((time.time() - t0, task.downloaded))
    engine.pause()
    th.join(5)
    elapsed = time.time() - t0
    # 用 1 秒之后的线性段估算稳定速度
    steady = [m for m in marks if m[0] > 1.0]
    if len(steady) >= 2:
        dt = steady[-1][0] - steady[0][0]
        rate = (steady[-1][1] - steady[0][1]) / dt if dt > 0 else 0
    else:
        rate = task.downloaded / max(elapsed, 0.001)
    err = str(box["err"]) if box["err"] and not isinstance(box["err"], SystemExit) else ""
    shutil.rmtree(tmp, ignore_errors=True)
    return rate, task.size, err


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    url = sys.argv[1]
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 12
    conns = int(sys.argv[3]) if len(sys.argv) > 3 else 32
    rate, size, err = probe(url, seconds, conns)
    print(f"{url}\n  稳定速度 {rate / 1024 / 1024:6.2f} MB/s   文件大小 "
          f"{(size / 1024 / 1024 if size and size > 0 else -1):.1f} MB   {('错误: ' + err) if err else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
