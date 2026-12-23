"""应用入口。"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from .core.config import APP_NAME, Config, app_data_dir
from .core.manager import DownloadManager
from .ui.main_window import MainWindow
from .ui.theme import make_app_icon


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("JiFeng")
    app.setWindowIcon(make_app_icon())
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))

    # 单实例：避免两个进程同时写任务存档
    lock = QLockFile(str(app_data_dir() / "app.lock"))
    lock.setStaleLockTime(30000)
    if not lock.tryLock(120):
        QMessageBox.information(None, APP_NAME, "疾风下载器已经在运行中，请在任务栏或托盘里查看。")
        return 0
    app._jf_lock = lock  # type: ignore[attr-defined]

    from .ui.theme import QSS
    app.setStyleSheet(QSS)

    cfg = Config.load()
    manager = DownloadManager(cfg)
    manager.load()

    win = MainWindow(cfg, manager)
    win.show()

    # 命令行带链接时直接建任务
    if len(argv) > 1:
        urls = [a for a in argv[1:] if a and not a.startswith("-")]
        if urls:
            win.new_task("\n".join(urls))

    app.aboutToQuit.connect(manager.save)
    app.aboutToQuit.connect(cfg.save)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
