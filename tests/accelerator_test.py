"""加速源 / 慢速检测 的单元测试（不联网）。"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core import accelerator                              # noqa: E402
from jifeng.core.config import Config                            # noqa: E402
from jifeng.core.manager import DownloadManager                  # noqa: E402
from jifeng.core.task import DownloadTask, Status                # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    print(("  ok   " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra else ""))
    if not cond:
        FAILS.append(name)


def test_prefix() -> None:
    print("[apply_prefix]")
    u = "https://github.com/a/b/releases/download/v1/x.zip"
    check("直接拼接", accelerator.apply_prefix(u, "https://ghproxy.net/") ==
          "https://ghproxy.net/" + u)
    check("补斜杠", accelerator.apply_prefix(u, "https://ghproxy.net") ==
          "https://ghproxy.net/" + u)
    check("{url} 占位", accelerator.apply_prefix(u, "https://r.example/?u={url}") ==
          "https://r.example/?u=" + u)
    check("空前缀原样返回", accelerator.apply_prefix(u, "") == u)


def test_candidates() -> None:
    print("[build_candidates]")
    u = "https://github.com/a/b/raw/x"
    cands = accelerator.build_candidates(u, ["https://p1/", "https://p2/{url}", "https://p1/"])
    check("首项是原链接", cands[0] == u)
    check("前缀去重", len(cands) == 3, str(cands))
    check("占位符展开", cands[2] == "https://p2/" + u)


def test_host() -> None:
    print("[is_slow_host]")
    check("github 判定为慢站", accelerator.is_slow_host("https://github.com/x/y"))
    check("raw 判定为慢站", accelerator.is_slow_host(
        "https://raw.githubusercontent.com/x/y/main/a.txt"))
    check("国内 CDN 不算慢站", not accelerator.is_slow_host("https://dldir1.qq.com/a.exe"))


def test_relay_text() -> None:
    print("[relay_request_text]")
    t = accelerator.relay_request_text("https://github.com/a/b.zip", "b.zip")
    check("含链接", "https://github.com/a/b.zip" in t)
    check("含文件名", "b.zip" in t)


def test_slow_detect() -> None:
    print("[慢速检测]")
    cfg = Config()
    cfg.slow_alert = True
    cfg.slow_alert_kbps = 800
    mgr = DownloadManager(cfg)
    events: list[str] = []
    mgr.on_event(lambda kind, task: events.append(kind))

    t = DownloadTask(url="https://github.com/a/b.zip", save_dir=os.getcwd(),
                     size=100 * 1024 * 1024, downloaded=8 * 1024 * 1024,
                     status=Status.DOWNLOADING)
    t.speed = 0.6 * 1024 * 1024
    mgr.tasks = [t]
    mgr._check_slow(time.time())          # 第一次只是开始计时
    check("尚未触发", not t.slow)
    t._slow_since = time.time() - 13      # 模拟已经慢了 13 秒
    mgr._check_slow(time.time())
    check("触发慢速标记", t.slow)
    check("发出 slow 事件", events.count("slow") == 1, str(events))

    # 速度恢复后自动解除
    t.speed = 8 * 1024 * 1024
    mgr._check_slow(time.time())
    check("速度恢复即解除", not t.slow)

    # 小文件不提示
    small = DownloadTask(url="https://github.com/a/s.zip", save_dir=os.getcwd(),
                         size=3 * 1024 * 1024, downloaded=2 * 1024 * 1024,
                         status=Status.DOWNLOADING)
    small.speed = 0.1 * 1024 * 1024
    small._slow_since = time.time() - 30
    mgr.tasks = [small]
    mgr._check_slow(time.time())
    check("小文件不打扰", not small.slow)

    # 关闭开关后不提示
    cfg.slow_alert = False
    t.slow = False
    t._slow_since = time.time() - 30
    mgr.tasks = [t]
    mgr._check_slow(time.time())
    check("开关关闭不提示", not t.slow)


def test_task_serialization() -> None:
    print("[任务字段]")
    t = DownloadTask(url="https://x/y", save_dir=os.getcwd(), origin_url="https://x/y")
    t.slow = True
    t._slow_since = 123.0
    d = t.to_dict()
    check("运行期字段不落盘", "slow" not in d and "_slow_since" not in d)
    check("origin_url 落盘", d.get("origin_url") == "https://x/y")
    t2 = DownloadTask.from_dict(d)
    check("能还原", t2.origin_url == "https://x/y" and t2.base_url == "https://x/y")


def main() -> int:
    test_prefix()
    test_candidates()
    test_host()
    test_relay_text()
    test_slow_detect()
    test_task_serialization()
    print("\n" + ("全部通过 ✔" if not FAILS else f"失败 {len(FAILS)} 项: {FAILS}"))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
