"""PyInstaller 运行时钩子：冻结程序启动时先给 platform 打补丁。

原因：本机（受限环境）里 Python 3.13 的 platform.win32_ver()/uname() 会走 WMI 查询并卡死，
而打包后的某些运行时钩子（pkg_resources 等）会在主程序之前调用 platform.system()，
导致 exe 启动后无窗口、无响应。这里在最早的时机把相关函数替换掉。
"""
from __future__ import annotations

import platform

platform.win32_ver = lambda *a, **k: ("10", "10.0.19045", "SP0", "Multiprocessor Free")
platform.win32_edition = lambda *a, **k: "Enterprise"
platform._get_machine_win32 = lambda *a, **k: "AMD64"
platform.processor = lambda *a, **k: "Intel64 Family 6 Model 158 Stepping 10, GenuineIntel"
