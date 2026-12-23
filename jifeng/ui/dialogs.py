"""新建任务 / 设置 对话框。"""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from ..core import accelerator
from ..core.config import Config
from ..core.utils import normalize_url

URL_RE = re.compile(r"(https?://[^\s\"'<>]+|magnet:\?[^\s\"'<>]+|"
                    r"thunder://[^\s\"'<>]+|ed2k://[^\s\"'<>]+)", re.I)


def _row(widgets: list[QWidget]) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for w in widgets:
        lay.addWidget(w)
    return box


class NewTaskDialog(QDialog):
    def __init__(self, cfg: Config, parent=None, preset_url: str = ""):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("新建下载任务")
        self.setMinimumWidth(620)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        tip = QLabel("支持 HTTP/HTTPS 直链、磁力链接、种子文件，以及迅雷专用链接（thunder:// 自动解码）；"
                     "每行一个地址可批量添加。")
        tip.setWordWrap(True)
        tip.setObjectName("NewTaskHint")
        root.addWidget(tip)

        self.ed_urls = QPlainTextEdit()
        self.ed_urls.setPlaceholderText("在此粘贴下载地址…")
        self.ed_urls.setFixedHeight(96)
        if preset_url:
            self.ed_urls.setPlainText(preset_url)
        root.addWidget(self.ed_urls)

        self.ed_dir = QLineEdit(cfg.download_dir)
        btn_dir = QPushButton("浏览…")
        btn_dir.clicked.connect(self._pick_dir)
        root.addWidget(QLabel("保存到"))
        root.addWidget(_row([self.ed_dir, btn_dir]))

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)

        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("留空则自动识别（推荐）")
        form.addRow("文件名", self.ed_name)

        self.sp_conn = QSpinBox()
        self.sp_conn.setRange(1, 256)
        self.sp_conn.setValue(max(1, min(256, cfg.connections)))
        self.sp_conn.setSuffix("  条连接")
        form.addRow("连接数", self.sp_conn)

        self.ed_referer = QLineEdit()
        self.ed_referer.setPlaceholderText("部分站点防盗链需要，可留空")
        form.addRow("Referer", self.ed_referer)

        self.ed_cookie = QLineEdit()
        self.ed_cookie.setPlaceholderText("需要登录才能下载的链接可填 Cookie，可留空")
        form.addRow("Cookie", self.ed_cookie)

        self.ed_proxy = QLineEdit()
        self.ed_proxy.setPlaceholderText(f"留空使用全局设置（{cfg.proxy or '直连'}）")
        form.addRow("代理", self.ed_proxy)

        root.addLayout(form)

        hint = QLabel("提示：服务器对单连接限速时，提高连接数能显著提速（32 条为常用最佳值）。")
        hint.setObjectName("NewTaskHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        bb = QDialogButtonBox()
        ok = QPushButton("立即下载")
        ok.setObjectName("Accent")
        ok.setDefault(True)
        cancel = QPushButton("取消")
        bb.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        ok.clicked.connect(self._accept)
        cancel.clicked.connect(self.reject)
        root.addWidget(bb)

    # ------------------------------------------------------------------
    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择保存目录", self.ed_dir.text())
        if d:
            self.ed_dir.setText(os.path.normpath(d))

    def _accept(self) -> None:
        text = self.ed_urls.toPlainText()
        found = URL_RE.findall(text)
        if not found:
            self.ed_urls.setFocus()
            self.ed_urls.setStyleSheet("border:1px solid #e5484d;")
            return
        self.result_urls = [normalize_url(u) for u in found]
        self.result_dir = self.ed_dir.text().strip() or self.cfg.download_dir
        self.result_name = self.ed_name.text().strip()
        self.result_conn = self.sp_conn.value()
        self.result_headers = {}
        if self.ed_referer.text().strip():
            self.result_headers["Referer"] = self.ed_referer.text().strip()
        if self.ed_cookie.text().strip():
            self.result_headers["Cookie"] = self.ed_cookie.text().strip()
        self.result_proxy = self.ed_proxy.text().strip()
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("设置")
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        # ---- 下载 ----
        box1 = QGroupBox("下载")
        f1 = QFormLayout(box1)
        f1.setVerticalSpacing(10)
        self.ed_dir = QLineEdit(cfg.download_dir)
        btn = QPushButton("浏览…")
        btn.clicked.connect(self._pick_dir)
        f1.addRow("默认保存目录", _row([self.ed_dir, btn]))

        self.sp_conn = QSpinBox()
        self.sp_conn.setRange(1, 256)
        self.sp_conn.setValue(cfg.connections)
        self.sp_conn.setSuffix(" 条")
        f1.addRow("默认连接数", self.sp_conn)

        self.sp_max = QSpinBox()
        self.sp_max.setRange(1, 20)
        self.sp_max.setValue(cfg.max_concurrent)
        self.sp_max.setSuffix(" 个任务")
        f1.addRow("同时下载任务", self.sp_max)

        self.sp_limit = QSpinBox()
        self.sp_limit.setRange(0, 1024 * 100)
        self.sp_limit.setSingleStep(256)
        self.sp_limit.setValue(cfg.global_limit_kb)
        self.sp_limit.setSuffix(" KB/s（0 = 不限速）")
        f1.addRow("全局限速", self.sp_limit)

        self.ed_proxy = QLineEdit(cfg.proxy)
        self.ed_proxy.setPlaceholderText("如 http://127.0.0.1:7890，留空直连")
        f1.addRow("代理服务器", self.ed_proxy)

        self.ed_ua = QLineEdit(cfg.user_agent)
        f1.addRow("User-Agent", self.ed_ua)
        root.addWidget(box1)

        # ---- 行为 ----
        box2 = QGroupBox("行为")
        v2 = QVBoxLayout(box2)
        self.ck_clip = QCheckBox("自动监听剪贴板中的下载链接")
        self.ck_clip.setChecked(cfg.clipboard_watch)
        self.ck_notify = QCheckBox("下载完成时发送通知")
        self.ck_notify.setChecked(cfg.notify_when_done)
        self.ck_open = QCheckBox("下载完成后自动打开文件")
        self.ck_open.setChecked(cfg.open_when_done)
        self.ck_tray = QCheckBox("点击关闭按钮时最小化到托盘继续下载")
        self.ck_tray.setChecked(cfg.close_to_tray)
        self.ck_slow = QCheckBox("下载速度长期偏低时提示解决方案")
        self.ck_slow.setChecked(cfg.slow_alert)
        for w in (self.ck_clip, self.ck_notify, self.ck_open, self.ck_tray, self.ck_slow):
            v2.addWidget(w)
        root.addWidget(box2)

        # ---- 加速源 ----
        box4 = QGroupBox("加速源（可选）")
        v4 = QVBoxLayout(box4)
        v4.setSpacing(8)
        tip = QLabel("一行一个前缀，用于给慢站（GitHub 等）套一层镜像。支持 {url} 占位符；"
                     "留空则使用内置候选。右键任务 →「加速：测速换源」会自动挑最快的。")
        tip.setWordWrap(True)
        tip.setObjectName("Hint")
        v4.addWidget(tip)
        self.ed_mirror = QPlainTextEdit("\n".join(cfg.mirror_prefixes))
        self.ed_mirror.setPlaceholderText("\n".join(accelerator.DEFAULT_PREFIXES))
        self.ed_mirror.setFixedHeight(96)
        v4.addWidget(self.ed_mirror)
        b_reset = QPushButton("填入内置候选")
        b_reset.setFixedWidth(120)
        b_reset.clicked.connect(
            lambda: self.ed_mirror.setPlainText("\n".join(accelerator.DEFAULT_PREFIXES)))
        v4.addWidget(b_reset)
        root.addWidget(box4)

        # ---- BT ----
        box3 = QGroupBox("BT / 磁力")
        f3 = QFormLayout(box3)
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1024, 65535)
        self.sp_port.setValue(cfg.bt_port)
        f3.addRow("监听端口", self.sp_port)
        self.sp_bt_up = QSpinBox()
        self.sp_bt_up.setRange(0, 1024 * 100)
        self.sp_bt_up.setValue(cfg.bt_upload_limit_kb)
        self.sp_bt_up.setSuffix(" KB/s（0 = 不限）")
        f3.addRow("上传限速", self.sp_bt_up)
        self.ck_dht = QCheckBox("启用 DHT / 磁力网络")
        self.ck_dht.setChecked(cfg.bt_dht)
        self.ck_seq = QCheckBox("优先顺序下载（边下边播更友好）")
        self.ck_seq.setChecked(cfg.bt_sequential)
        f3.addRow(self.ck_dht)
        f3.addRow(self.ck_seq)
        root.addWidget(box3)

        bb = QDialogButtonBox()
        ok = QPushButton("保存")
        ok.setObjectName("Accent")
        cancel = QPushButton("取消")
        bb.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        ok.clicked.connect(self._accept)
        cancel.clicked.connect(self.reject)
        root.addWidget(bb)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择默认保存目录", self.ed_dir.text())
        if d:
            self.ed_dir.setText(os.path.normpath(d))

    def _accept(self) -> None:
        c = self.cfg
        c.download_dir = self.ed_dir.text().strip() or c.download_dir
        c.connections = self.sp_conn.value()
        c.max_concurrent = self.sp_max.value()
        c.global_limit_kb = self.sp_limit.value()
        c.proxy = self.ed_proxy.text().strip()
        c.user_agent = self.ed_ua.text().strip() or c.user_agent
        c.clipboard_watch = self.ck_clip.isChecked()
        c.notify_when_done = self.ck_notify.isChecked()
        c.open_when_done = self.ck_open.isChecked()
        c.close_to_tray = self.ck_tray.isChecked()
        c.slow_alert = self.ck_slow.isChecked()
        c.mirror_prefixes = [ln.strip() for ln in self.ed_mirror.toPlainText().splitlines()
                             if ln.strip()]
        c.bt_port = self.sp_port.value()
        c.bt_upload_limit_kb = self.sp_bt_up.value()
        c.bt_dht = self.ck_dht.isChecked()
        c.bt_sequential = self.ck_seq.isChecked()
        c.save()
        self.accept()
