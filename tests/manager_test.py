"""管理器集成测试：排队下载 → 完成 → 暂停续传 → 持久化恢复。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core import manager as mgr_mod  # noqa: E402
from jifeng.core.config import Config       # noqa: E402
from jifeng.core.task import Status         # noqa: E402

URL = "https://registry.npmmirror.com/-/binary/node/v20.11.0/node-v20.11.0-win-x64.zip"


def wait(mgr, cond, timeout=180, on_tick=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        down, up, active = mgr.tick()
        if on_tick:
            on_tick(down, up, active)
        if cond():
            return True
        time.sleep(0.3)
    return False


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="jf_test_")
    store = os.path.join(tmp, "tasks.json")
    mgr_mod.tasks_file = lambda: store       # 隔离测试用的任务存档

    cfg = Config()
    cfg.download_dir = os.path.join(tmp, "dl")
    cfg.max_concurrent = 2
    cfg.connections = 16

    mgr = mgr_mod.DownloadManager(cfg)

    print("[1] 添加两个任务（第二个立即暂停）")
    t1 = mgr.add_url(URL, save_dir=cfg.download_dir, connections=16)
    t2 = mgr.add_url(URL + "?dup", save_dir=cfg.download_dir, connections=16, start=False)
    assert t1 and t2, "任务创建失败"
    ok = wait(mgr, lambda: t1.status is Status.DONE, 180,
              lambda d, u, a: print(f"\r    下载中 {t1.downloaded / 1e6:6.1f} MB  "
                                    f"{d / 1e6:5.2f} MB/s  状态 {t1.status.value}",
                                    end="", flush=True))
    print()
    print(f"    状态={t1.status.value} 大小={t1.size} 文件存在={os.path.exists(t1.final_path)}")
    assert ok and os.path.exists(t1.final_path)
    assert os.path.getsize(t1.final_path) == t1.size

    print("[2] 暂停后继续（续传）")
    t3 = mgr.add_url(URL + "?resume", save_dir=cfg.download_dir, connections=8)
    wait(mgr, lambda: t3.downloaded > 5_000_000, 60)
    mgr.pause(t3)
    got = t3.downloaded
    assert t3.status is Status.PAUSED, t3.status
    print(f"    暂停在 {got / 1e6:.1f} MB，状态={t3.status.value}")
    mgr.resume(t3)
    time.sleep(0.6)
    print(f"    继续后已下载 {t3.downloaded / 1e6:.1f} MB（未清零 = 续传生效）")
    ok = wait(mgr, lambda: t3.status in (Status.DONE, Status.ERROR), 180)
    print(f"    结果={t3.status.value} 错误={t3.error}")
    assert ok and t3.status is Status.DONE

    print("[3] 持久化恢复")
    mgr.save(force=True)
    mgr2 = mgr_mod.DownloadManager(cfg)
    mgr2.load()
    print(f"    重新载入任务数={len(mgr2.tasks)}，完成数={mgr2.done_count}，"
          f"自动续传标记={[t.auto_resume for t in mgr2.tasks]}")
    assert len(mgr2.tasks) == 3

    print("[4] 删除任务 + 删除文件")
    mgr.remove(t2, delete_files=True)
    print(f"    剩余任务 {len(mgr.tasks)}")

    mgr.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n全部通过 ✔")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
