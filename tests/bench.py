"""命令行压测：对比单连接与多连接分段下载的实际速度，并校验文件完整性。"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.config import Config          # noqa: E402
from jifeng.core.http_engine import HttpEngine  # noqa: E402
from jifeng.core.task import DownloadTask      # noqa: E402


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def run(url: str, conns: int, outdir: str, label: str) -> tuple[float, str, int]:
    cfg = Config()
    task = DownloadTask(url=url, save_dir=outdir, connections=conns)
    engine = HttpEngine(task, cfg)
    box: dict[str, BaseException | None] = {"err": None}

    def target():
        try:
            engine.run()
        except BaseException as e:  # noqa: BLE001
            box["err"] = e

    th = threading.Thread(target=target, daemon=True)
    t0 = time.time()
    th.start()
    marks: list[tuple[float, int]] = []
    while th.is_alive():
        time.sleep(0.25)
        marks.append((time.time() - t0, task.downloaded))
        el = max(0.001, time.time() - t0)
        print(f"\r  [{label}] {task.downloaded / 1e6:7.1f} MB  "
              f"{task.downloaded / 1e6 / el:6.2f} MB/s  连接 {task.total_conn}", end="", flush=True)
    th.join()
    total = time.time() - t0
    print()
    if box["err"]:
        print(f"  [{label}] 失败: {box['err']}")
        return 0.0, "", 0
    # 去掉启动握手阶段的前 1 秒，得到稳定段速度
    steady = [m for m in marks if m[0] > 1.0]
    if len(steady) >= 2:
        dt = steady[-1][0] - steady[0][0]
        rate = (steady[-1][1] - steady[0][1]) / dt if dt > 0 else 0
    else:
        rate = task.size / total
    size = os.path.getsize(task.final_path)
    digest = sha256(task.final_path)
    print(f"  [{label}] 平均 {task.size / 1e6 / total:.2f} MB/s，稳定段 {rate / 1e6:.2f} MB/s，"
          f"耗时 {total:.1f}s，大小 {size} B，sha256 {digest[:16]}…")
    return rate, digest, size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--conns", default="1,8,32")
    ap.add_argument("--dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bench"))
    args = ap.parse_args()
    os.makedirs(args.dir, exist_ok=True)
    results = {}
    for c in [int(x) for x in args.conns.split(",")]:
        rate, digest, size = run(args.url, c, args.dir, f"{c} 线程")
        results[c] = (rate, digest, size)
        # 清掉，下一轮重新下发
        for f in os.listdir(args.dir):
            try:
                os.remove(os.path.join(args.dir, f))
            except OSError:
                pass
    print("\n=== 汇总 ===")
    base = results.get(1, (1.0,))[0] or 1.0
    hashes = {v[1] for v in results.values() if v[1]}
    for c, (rate, _, _) in results.items():
        print(f"{c:>3} 线程: {rate / 1e6:6.2f} MB/s  相对单线程 {rate / base:4.2f}x")
    print("文件一致性:", "一致 ✔" if len(hashes) == 1 else f"不一致 ✘ {hashes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
