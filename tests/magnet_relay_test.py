"""磁力链兜底取种的自测：DHT 不通时也要能拿到种子信息。

用法：python tests/magnet_relay_test.py [磁力链接]
默认用 Win11 26H2 那条（本机 DHT 被挡，纯磁力链原本必然卡住）。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.bt_engine import BtService          # noqa: E402
from jifeng.core.config import Config               # noqa: E402
from jifeng.core.task import DownloadTask, Status   # noqa: E402

DEFAULT_MAGNET = (
    "magnet:?xt=urn:btih:47675d66186d505c9b4683d59462dcf1a8a53ff8"
    "&dn=zh-cn_windows_11_consumer_editions_version_26h2_updated_dec_2026"
    "_x64_dvd_9a9c5aa2.iso&xl=9645996032"
)


def main() -> int:
    magnet = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MAGNET
    cfg = Config()
    tmp = tempfile.mkdtemp(prefix="jf_meta_")
    cfg.download_dir = tmp
    cfg.bt_dht = True          # 保持真实设置：DHT 开着但本机拿不到节点
    cfg.bt_meta_relay = True
    svc = BtService.instance(cfg)
    task = DownloadTask(url=magnet, save_dir=tmp, kind="bt")
    t0 = time.time()
    svc.add(task)
    print("add 返回 %.1fs，状态=%s" % (time.time() - t0, task.status.value))

    ok_meta = False
    for _ in range(12):
        time.sleep(1.0)
        svc.poll([task])
        print("  %4.1fs 状态=%-8s size=%d 节点=%d 速度=%.0f KB/s" % (
            time.time() - t0, task.status.value, task.size, task.total_conn,
            task.speed / 1024))
        if task.size > 0 and task.status is not Status.METADATA:
            ok_meta = True
            break

    print("种子信息:", "ok" if ok_meta else "没拿到")
    print("文件名:", task.filename[:60])
    svc.remove(task.id)
    return 0 if ok_meta else 1


if __name__ == "__main__":
    raise SystemExit(main())
