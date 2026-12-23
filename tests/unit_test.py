"""工具函数单元测试。"""
from __future__ import annotations

import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.utils import (decode_special_link, filename_from_cd,  # noqa: E402
                               filename_from_url, format_eta, human_size,
                               human_speed, normalize_url, sanitize_filename)


def main() -> int:
    # 迅雷专用链接：thunder:// + base64("AA"+url+"ZZ")
    real = "https://dldir1.qq.com/weixin/Windows/WeChatSetup.exe"
    enc = base64.b64encode(("AA" + real + "ZZ").encode()).decode()
    url, proto = decode_special_link("thunder://" + enc)
    print("thunder 解码:", url, "| 协议:", proto)
    assert url == real and proto == "thunder"

    # 快车链接
    enc2 = base64.b64encode(("AA" + real + "ZZ").encode()).decode()
    url2, proto2 = decode_special_link("flashget://" + enc2)
    assert url2 == real

    print("Content-Disposition UTF-8:",
          filename_from_cd("attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95.zip"))
    assert filename_from_cd("attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95.zip") == "测试.zip"
    assert filename_from_cd('attachment; filename="a b.mp4"') == "a b.mp4"
    assert filename_from_url("https://x.com/p/%E7%9B%B4%E9%93%BE.iso?x=1") == "直链.iso"

    print("体积:", human_size(0), human_size(1536), human_size(283125176),
          human_size(-1), "| 速度:", human_speed(10.47 * 1024 * 1024),
          "| 剩余:", format_eta(15), format_eta(3725))

    bad = sanitize_filename('a/b:c*?"<>|.txt')
    print("非法字符处理:", bad)
    assert bad == "a_b_c______.txt" and bad.endswith(".txt")
    assert sanitize_filename("CON.txt").startswith("_")
    assert normalize_url("example.com/a.zip") == "http://example.com/a.zip"
    assert normalize_url("magnet:?xt=urn:btih:abc") == "magnet:?xt=urn:btih:abc"
    print("全部通过 ✔")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
