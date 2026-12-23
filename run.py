"""疾风下载器启动脚本（双击即可运行 / 携带链接参数运行）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jifeng.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
