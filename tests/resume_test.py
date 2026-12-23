"""断点续传验证：下载 → 中途暂停 → 继续 → 校验与完整下载的哈希一致。"""
from __future__ import annotations

import hashlib
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.config import Config           # noqa: E402
from jifeng.core.http_engine import HttpEngine  # noqa: E402
from jifeng.core.task import DownloadTask       # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bench")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def clean() -> None:
    for f in os.listdir(OUT) if os.path.isdir(OUT) else []:
        try:
            os.remove(os.path.join(OUT, f))
        except OSError:
            pass


def main(url: str) -> int:
    os.makedirs(OUT, exist_ok=True)
    cfg = Config()

    # ---- 1. 完整下载作为基准 ----
    clean()
    t1 = DownloadTask(url=url, save_dir=OUT, connections=8)
    e1 = HttpEngine(t1, cfg)
    th = threading.Thread(target=e1.run, daemon=True)
    th.start()
    th.join()
    ref = sha256(t1.final_path)
    print(f"[基准] 完整下载 {t1.size} B  sha256={ref[:20]}…")

    # ---- 2. 下载 → 暂停 → 续传 ----
    clean()
    t2 = DownloadTask(url=url, save_dir=OUT, connections=8)
    e2 = HttpEngine(t2, cfg)
    th = threading.Thread(target=e2.run, daemon=True)
    th.start()
    time.sleep(4)
    e2.pause()
    th.join()
    part = t2.downloaded
    has_part = os.path.exists(t2.part_path)
    has_meta = os.path.exists(t2.meta_path)
    print(f"[暂停] 已下载 {part / 1e6:.1f} MB，分片文件={has_part} 断点信息={has_meta}")
    assert part > 0 and has_part and has_meta, "暂停后应保留分片与断点信息"

    t3 = DownloadTask.from_dict(t2.to_dict())   # 模拟重启后从磁盘恢复任务
    e3 = HttpEngine(t3, cfg)
    th = threading.Thread(target=e3.run, daemon=True)
    th.start()
    th.join()
    got = sha256(t3.final_path)
    print(f"[续传] 续传完成，起步已下载 {t3.downloaded and part} B → 文件 sha256={got[:20]}…")
    ok = got == ref
    print("[结果]", "哈希一致 ✔ 断点续传正确" if ok else "哈希不一致 ✘")
    assert ok
    clean()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1
                          else "https://dldir1.qq.com/weixin/Windows/WeChatSetup.exe"))
