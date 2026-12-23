"""打包脚本：调用 PyInstaller 生成单文件 exe。

注意：本机 Python 3.13 的 platform.win32_ver() 会走 WMI 查询，在部分受限环境中会卡死，
PyInstaller 的 compat 模块启动时正好调它，所以这里先打补丁再导入 PyInstaller。
"""
from __future__ import annotations

import os
import platform
import sys

# ---- 绕过 WMI（否则 import PyInstaller 会挂住）----
platform.win32_ver = lambda *a, **k: ("10", "10.0.19045", "SP0", "Multiprocessor Free")
platform.win32_edition = lambda *a, **k: "Enterprise"

ROOT = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    from PyInstaller.__main__ import run

    args = [
        "--noconfirm", "--clean",
        "--onefile", "--windowed",
        "--name", "JiFengDownloader",
        "--icon", os.path.join(ROOT, "assets", "jifeng.ico"),
        "--collect-all", "libtorrent",
        "--hidden-import", "libtorrent",
        "--runtime-hook", os.path.join(ROOT, "build_env", "rth_patch_platform.py"),
        "--exclude-module", "tkinter",
        "--exclude-module", "setuptools",
        "--exclude-module", "pkg_resources",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--distpath", os.path.join(ROOT, "dist"),
        "--workpath", os.path.join(ROOT, "build_out"),
        "--specpath", os.path.join(ROOT, "build_out"),
        os.path.join(ROOT, "run.py"),
    ]
    print("PyInstaller 参数:", " ".join(args), flush=True)
    return int(run(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
