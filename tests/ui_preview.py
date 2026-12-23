"""离屏渲染主窗口，产出界面截图（便于无显示环境下自检 UI）。"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from jifeng.core.config import Config  # noqa: E402
from jifeng.core.manager import DownloadManager  # noqa: E402
from jifeng.core.task import DownloadTask, Status  # noqa: E402
from jifeng.ui.main_window import MainWindow  # noqa: E402
from jifeng.ui.theme import QSS  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_preview.png")


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(QSS)

    cfg = Config()
    mgr = DownloadManager(cfg)
    sample = [
        ("WeChatSetup.exe", 283125176, 130_000_000, Status.DOWNLOADING, 9.8, 2600, 32),
        ("ubuntu-24.04.1-desktop-amd64.iso", 6_100_000_000, 2_100_000_000,
         Status.DOWNLOADING, 4.2, 15000, 32),
        ("电影.2024.2160p.WEB-DL.mkv", 21_400_000_000, 21_400_000_000, Status.DONE, 0, 0, 0),
        ("node-v20.11.0-win-x64.zip", 29701389, 12_000_000, Status.PAUSED, 0, 0, 0),
        ("photoshop 安装包.rar", -1, 88_000_000, Status.ERROR, 0, 0, 0),
    ]
    for name, size, done, st, spd, _, conns in sample:
        t = DownloadTask(url="https://example.com/" + name, save_dir="D:/下载",
                         filename=name, size=size, status=st, downloaded=done,
                         connections=32, total_conn=conns)
        t.speed = spd
        t.eta = (size - done) / spd if spd and size > 0 else -1
        if st is Status.ERROR:
            t.error = "服务器拒绝访问（HTTP 403），可能需要 Cookie/Referer"
        mgr.tasks.append(t)

    win = MainWindow(cfg, mgr)
    win.resize(1120, 680)
    win.show()
    app.processEvents()
    win._refresh()
    app.processEvents()
    win.grab().save(OUT)
    print("saved", OUT, os.path.getsize(OUT))

    from jifeng.ui.dialogs import NewTaskDialog, SettingsDialog
    d1 = NewTaskDialog(cfg, win, "https://dldir1.qq.com/weixin/Windows/WeChatSetup.exe")
    d1.resize(640, 560)
    d1.show()
    app.processEvents()
    p1 = OUT.replace(".png", "_new.png")
    d1.grab().save(p1)
    d2 = SettingsDialog(cfg, win)
    d2.resize(580, 700)
    d2.show()
    app.processEvents()
    p2 = OUT.replace(".png", "_settings.png")
    d2.grab().save(p2)
    print("saved", p1, p2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
