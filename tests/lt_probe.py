import sys

print("frozen:", getattr(sys, "frozen", False))
print("meipass:", getattr(sys, "_MEIPASS", None))
try:
    import libtorrent as lt
    print("libtorrent OK", lt.__version__)
    s = lt.session({"listen_interfaces": "0.0.0.0:25999"})
    print("session OK", s is not None)
except BaseException as e:  # noqa: BLE001
    print("libtorrent FAIL:", type(e).__name__, e)
