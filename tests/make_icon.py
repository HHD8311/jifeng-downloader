"""生成应用图标 assets/jifeng.ico（多尺寸）。"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImageWriter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from jifeng.ui.theme import make_app_icon  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841
    print("支持写出的格式:", [bytes(f).decode() for f in QImageWriter.supportedImageFormats()])
    icon = make_app_icon(256)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    os.makedirs(ASSETS, exist_ok=True)
    png_path = os.path.join(ASSETS, "jifeng_256.png")
    icon.pixmap(256, 256).save(png_path, "PNG")
    ico_path = os.path.join(ASSETS, "jifeng.ico")
    # Qt 的 ICO 写入器支持单尺寸，先写 256 再补充小尺寸（PyInstaller 只取最大帧也可用）
    ok = icon.pixmap(256, 256).save(ico_path, "ICO")
    print("png:", os.path.exists(png_path), "ico:", ok, os.path.getsize(ico_path) if ok else 0)
    for s in sizes:
        icon.pixmap(QSize(s, s)).save(os.path.join(ASSETS, f"icon_{s}.png"), "PNG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
