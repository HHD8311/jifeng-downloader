"""换源续传的确定性测试（不依赖外网）：本地起两个支持 Range 的 HTTP 服务，
A 源限速，下到 1/3 时切到 B 源，检查是否接着下、最终哈希是否正确。

用法：python tests/switch_local_test.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jifeng.core.config import Config, tasks_file          # noqa: E402
from jifeng.core.manager import DownloadManager            # noqa: E402
from jifeng.core.task import Status                        # noqa: E402

SIZE = 12 * 1024 * 1024 + 7      # 故意不整除，覆盖尾部边界
DATA = os.urandom(SIZE)
EXPECT = hashlib.sha256(DATA).hexdigest()


class RangeHandler(BaseHTTPRequestHandler):
    payload: bytes = b""
    throttle: float = 0.0        # 每块写入后的 sleep 秒数（模拟慢源）

    def do_GET(self) -> None:  # noqa: N802
        rng = self.headers.get("Range")
        start, end = 0, len(self.payload) - 1
        status = 200
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else 0
            end = int(b) if b else len(self.payload) - 1
            end = min(end, len(self.payload) - 1)
            status = 206
        body = self.payload[start:end + 1]
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", 'attachment; filename="payload.bin"')
        if status == 206:
            self.send_header("Content-Range",
                             f"bytes {start}-{end}/{len(self.payload)}")
        self.end_headers()
        try:
            step = 64 * 1024
            for i in range(0, len(body), step):
                self.wfile.write(body[i:i + step])
                if self.throttle:
                    time.sleep(self.throttle)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, *args) -> None:
        pass

    def handle_error(self, *args) -> None:   # 切源时被主动断开的连接，不必打印
        pass


def serve(throttle: float) -> tuple[ThreadingHTTPServer, int]:
    handler = type("H", (RangeHandler,), {"payload": DATA, "throttle": throttle})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def main() -> int:
    backup = None
    tf = Path(tasks_file())
    if tf.exists():
        backup = tf.read_text("utf-8")

    slow_srv, slow_port = serve(throttle=0.02)     # ~3 MB/s，模拟“慢”
    fast_srv, fast_port = serve(throttle=0.0)      # 满速

    tmp = tempfile.mkdtemp(prefix="jf_switch_local_")
    cfg = Config()
    cfg.download_dir = tmp
    cfg.connections = 8
    cfg.slow_alert = False
    mgr = DownloadManager(cfg)

    slow_url = f"http://127.0.0.1:{slow_port}/payload.bin"
    fast_url = f"http://127.0.0.1:{fast_port}/payload.bin"
    task = mgr.add_url(slow_url, save_dir=tmp, connections=8)
    assert task is not None

    target = SIZE // 3
    t0 = time.time()
    while task.downloaded < target and time.time() - t0 < 60:
        mgr.tick()
        time.sleep(0.2)
    part = task.downloaded
    print(f"① 慢源下到 {part / 1024 / 1024:.2f} MB（{part / SIZE * 100:.1f}%），"
          f"用时 {time.time() - t0:.1f}s")

    ok = mgr.switch_source(task, fast_url, mirror="test-fast")
    print(f"② 换源返回 {ok}，切换瞬间进度 {task.downloaded / 1024 / 1024:.2f} MB")
    kept = task.downloaded >= part - 256 * 1024

    t1 = time.time()
    while task.status in (Status.WAITING, Status.CONNECTING, Status.DOWNLOADING) \
            and time.time() - t1 < 60:
        mgr.tick()
        time.sleep(0.2)

    h = hashlib.sha256()
    with open(task.final_path, "rb") as f:
        for blk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(blk)

    checks = [
        ("换源保留进度（不清零）", kept and part > 0),
        ("换源后完成", task.status is Status.DONE),
        ("大小正确", os.path.getsize(task.final_path) == SIZE),
        ("哈希一致", h.hexdigest() == EXPECT),
        ("临时文件已清理", not os.path.exists(task.part_path)
         and not os.path.exists(task.meta_path)),
    ]
    for n, c in checks:
        print(("  ok   " if c else "  FAIL ") + n)
    fails = [n for n, c in checks if not c]
    print(f"\n换源后剩余部分用时 {time.time() - t1:.1f}s")

    slow_srv.shutdown()
    fast_srv.shutdown()
    mgr.tasks = []
    mgr.save(force=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if backup is not None:
        tf.write_text(backup, "utf-8")
    else:
        try:
            tf.unlink()
        except OSError:
            pass

    print("换源续传（本地确定性）验证通过 ✔" if not fails else f"失败: {fails}")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
