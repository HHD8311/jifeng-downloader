"""构建期补丁：本机 Windows 上 WMI 查询会卡死，Python 3.13 的 platform 模块会走 WMI。
通过 PYTHONPATH 注入，让 PyInstaller 父进程与 isolated 子进程都加载到本补丁。"""
from __future__ import annotations

import platform


def _fix() -> None:
    platform.win32_ver = lambda *a, **k: ("10", "10.0.19045", "SP0", "Multiprocessor Free")
    platform.win32_edition = lambda *a, **k: "Enterprise"
    platform._get_machine_win32 = lambda *a, **k: "AMD64"
    platform.processor = lambda *a, **k: "Intel64 Family 6 Model 158 Stepping 10, GenuineIntel"


try:
    _fix()
except Exception:  # noqa: BLE001
    pass
