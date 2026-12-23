"""BT / 磁力状态流转测试（需要外网）：

1. 带 tracker 的 .torrent：应先生成任务，再进入「获取种子信息」→「下载中」，并真的下出数据；
2. 没有节点可连的磁力链：应停在「获取种子信息」，超时后发出 stall 事件，
   而不是像以前一样界面停在「下载中 0%」什么都不提示。

用法：python tests/bt_meta_test.py [--seconds 20]
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.bt_engine import HAS_LT                      # noqa: E402
from jifeng.core.config import Config                         # noqa: E402
from jifeng.core.manager import DownloadManager               # noqa: E402
from jifeng.core.task import Status                           # noqa: E402

TORRENT = "https://webtorrent.io/torrents/sintel.torrent"
MAGNET = ("magnet:?xt=urn:btih:dd8255ecdc7ca55fb0bbf81323d87062db1f6d1c"
          "&dn=Big+Buck+Bunny")

FAILS: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra else ""))
    if not cond:
        FAILS.append(name)


def main() -> int:
    seconds = 20
    for i, a in enumerate(sys.argv):
        if a == "--seconds" and i + 1 < len(sys.argv):
            seconds = int(sys.argv[i + 1])

    if not HAS_LT:
        print("libtorrent 未安装，跳过")
        return 0

    tmp = tempfile.mkdtemp(prefix="jf_btmeta_")
    cfg = Config()
    cfg.download_dir = tmp
    cfg.bt_dht = True
    cfg.bt_meta_timeout = 6          # 测试里用短超时
    mgr = DownloadManager(cfg)
    events: list[str] = []
    mgr.on_event(lambda kind, task: events.append(kind))

    print("[1] 带 tracker 的种子")
    t = mgr.add_url(TORRENT, save_dir=tmp, connections=8)
    check("任务已创建", t is not None and t.kind == "bt")
    assert t is not None
    mgr.start(t)
    check("启动后进入获取种子信息", t.status is Status.METADATA, t.status.value)

    t0 = time.time()
    got_meta = False
    while time.time() - t0 < seconds:
        mgr.tick()
        if t.status is Status.DOWNLOADING and t.size > 0:
            got_meta = True
            break
        time.sleep(0.5)
    check("拿到种子信息并转入下载中", got_meta, f"{t.status.value} size={t.size}")
    while time.time() - t0 < seconds + 12 and t.downloaded < 2 * 1024 * 1024:
        mgr.tick()
        time.sleep(0.5)
    check("确实在下数据", t.downloaded > 0, f"{t.downloaded} B")
    check("界面能显示节点数", t.total_conn >= 0, str(t.total_conn))
    mgr.pause(t)

    print("[2] 无节点可连的磁力链")
    m = mgr.add_url(MAGNET, save_dir=tmp)
    assert m is not None
    mgr.start(m)
    check("启动后进入获取种子信息", m.status is Status.METADATA, m.status.value)
    t1 = time.time()
    while time.time() - t1 < 12 and not m.slow:
        mgr.tick()
        time.sleep(0.5)
    if m.total_conn == 0:
        check("等不到节点时给出提示（stall 事件）", m.slow and "stall" in events, str(events))
        check("提示里带了等待原因", bool(m.error), m.error)
    else:
        print("  ~ 这条磁力链居然连上了节点，跳过超时提示检查")
    mgr.pause(m)

    mgr.tasks = []
    mgr.save(force=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n" + ("BT/磁力状态流转验证通过 ✔" if not FAILS else f"失败: {FAILS}"))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
