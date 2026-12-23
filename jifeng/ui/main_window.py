"""主窗口。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QGuiApplication
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
                               QMenu, QMessageBox, QProgressBar, QPushButton,
                               QSizePolicy, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..core import accelerator
from ..core.config import Config
from ..core.manager import DownloadManager, open_in_explorer
from ..core.task import ACTIVE, DownloadTask, Status
from ..core.utils import format_eta, human_size, human_speed
from .dialogs import NewTaskDialog, SettingsDialog
from .theme import make_app_icon, make_tray_pixmap

COLUMNS = ["文件名称", "大小", "进度", "速度", "剩余时间", "状态", "连接"]


class ProbeWorker(QThread):
    """后台并发测速，避免界面卡住。"""

    finished_probe = Signal(str, str, float)   # task_id, 选中的 url, MB/s

    def __init__(self, task_id: str, url: str, prefixes: list[str], parent=None):
        super().__init__(parent)
        self.task_id = task_id
        self.url = url
        self.prefixes = prefixes

    def run(self) -> None:
        try:
            best_url, mbps = accelerator.best(self.url, self.prefixes, seconds=3.0)
        except Exception:  # noqa: BLE001
            best_url, mbps = self.url, 0.0
        self.finished_probe.emit(self.task_id, best_url, mbps)



class ProgressCell(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 12, 0)
        lay.setSpacing(8)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(12)
        self.lb = QLabel("0%")
        self.lb.setFixedWidth(48)
        self.lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lb.setStyleSheet("color:#59617a;font-size:11px;")
        lay.addWidget(self.bar, 1)
        lay.addWidget(self.lb)
        self._state: Status | None = None

    def set_progress(self, downloaded: int, size: int, status: Status) -> None:
        if status is not self._state:
            self._state = status
            color = {Status.DONE: "#1a9c5b"}.get(status, "#e5484d" if status is Status.ERROR else "")
            if color:
                self.bar.setStyleSheet(
                    f"QProgressBar::chunk{{border-radius:6px;background:{color};}}")
            else:
                self.bar.setStyleSheet("")
        if size > 0:
            pct = max(0.0, min(1.0, downloaded / size))
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(pct * 1000))
            self.lb.setText(f"{pct * 100:.1f}%")
        else:
            self.bar.setRange(0, 0)   # 未知大小 → 忙碌动画
            self.lb.setText(human_size(downloaded))


class MainWindow(QMainWindow):
    task_added = Signal(str)

    def __init__(self, cfg: Config, manager: DownloadManager):
        super().__init__()
        self.cfg = cfg
        self.manager = manager
        self._rows: dict[str, int] = {}
        self._items: dict[str, dict] = {}
        self._bars: dict[str, ProgressCell] = {}
        self._last_clip = ""
        self._quitting = False

        self.setWindowTitle("疾风下载器")
        self.setWindowIcon(make_app_icon())
        self.resize(1080, 660)
        self.setMinimumSize(860, 520)
        self.setAcceptDrops(True)

        self._build_ui()
        self._build_tray()
        self._bind_manager()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(500)

        self.clip_timer = QTimer(self)
        self.clip_timer.timeout.connect(self._check_clipboard)
        self.clip_timer.start(900)

        self._rebuild_rows()
        self._refresh()

    # ------------------------------------------------------------------ 构建
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 8)
        root.setSpacing(10)

        # 顶部工具条
        bar = QFrame()
        bar.setObjectName("Toolbar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(4)

        self.btn_new = self._tool_button("＋  新建任务", self.new_task, primary=True)
        self.btn_start = self._tool_button("▶  开始", self.start_selected)
        self.btn_pause = self._tool_button("⏸  暂停", self.pause_selected)
        self.btn_remove = self._tool_button("✕  删除", self.remove_selected)
        self.btn_clear = self._tool_button("清空已完成", self.clear_finished)
        self.btn_settings = self._tool_button("⚙  设置", self.open_settings)

        for b in (self.btn_new, self.btn_start, self.btn_pause, self.btn_remove,
                  self.btn_clear):
            lay.addWidget(b)
        lay.addStretch(1)
        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("Search")
        self.ed_search.setPlaceholderText("搜索任务…")
        self.ed_search.setFixedWidth(180)
        self.ed_search.textChanged.connect(lambda *_: self._rebuild_rows())
        lay.addWidget(self.ed_search)
        lay.addWidget(self.btn_settings)
        root.addWidget(bar)

        # 剪贴板提示条
        self.clip_bar = QFrame()
        self.clip_bar.setObjectName("ClipboardBar")
        cl = QHBoxLayout(self.clip_bar)
        cl.setContentsMargins(12, 7, 8, 7)
        self.clip_label = QLabel("")
        self.clip_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cl.addWidget(self.clip_label, 1)
        b_go = QPushButton("下载")
        b_go.setObjectName("Accent")
        b_go.setFixedWidth(76)
        b_go.clicked.connect(self._clip_download)
        b_no = QPushButton("忽略")
        b_no.setFixedWidth(64)
        b_no.clicked.connect(lambda: self.clip_bar.setVisible(False))
        cl.addWidget(b_go)
        cl.addWidget(b_no)
        self.clip_bar.setVisible(False)
        root.addWidget(self.clip_bar)

        # 慢速提示条
        self.slow_bar = QFrame()
        self.slow_bar.setObjectName("SlowBar")
        sb = QHBoxLayout(self.slow_bar)
        sb.setContentsMargins(12, 7, 8, 7)
        self.slow_label = QLabel("")
        self.slow_label.setWordWrap(True)
        sb.addWidget(self.slow_label, 1)
        self._slow_task_id = ""
        self.btn_slow_relay = QPushButton("交给豆包接力")
        self.btn_slow_relay.setObjectName("Accent")
        self.btn_slow_relay.setFixedWidth(112)
        self.btn_slow_relay.setToolTip("复制链接和说明，粘到豆包对话里即可让我先下载好再回传给你")
        self.btn_slow_relay.clicked.connect(self._slow_relay)
        self.btn_slow_mirror = QPushButton("试试镜像加速")
        self.btn_slow_mirror.setFixedWidth(104)
        self.btn_slow_mirror.setToolTip("并发测速所有加速前缀，挑最快的换源续传")
        self.btn_slow_mirror.clicked.connect(lambda: self._accelerate(self._slow_task_id))
        b_ignore = QPushButton("忽略")
        b_ignore.setFixedWidth(64)
        b_ignore.clicked.connect(lambda: self.slow_bar.setVisible(False))
        sb.addWidget(self.btn_slow_relay)
        sb.addWidget(self.btn_slow_mirror)
        sb.addWidget(b_ignore)
        self.slow_bar.setVisible(False)
        root.addWidget(self.slow_bar)

        # 任务表
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(self._open_selected_file)

        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, w in ((1, 96), (2, 210), (3, 104), (4, 92), (5, 96), (6, 66)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(i, w)
        hh.setHighlightSections(False)
        root.addWidget(self.table, 1)

        self.empty_hint = QLabel("把下载链接、磁力链接或 .torrent 文件拖到这里，或点击左上角「新建任务」")
        self.empty_hint.setObjectName("EmptyHint")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.empty_hint)

        # 底部状态栏
        status = QFrame()
        status.setObjectName("StatusBar")
        sl = QHBoxLayout(status)
        sl.setContentsMargins(10, 6, 10, 6)
        sl.setSpacing(16)
        self.lb_speed = QLabel("↓ 0 B/s")
        self.lb_speed.setObjectName("SpeedLabel")
        self.lb_upload = QLabel("↑ 0 B/s")
        self.lb_count = QLabel("任务 0 · 进行 0 · 完成 0")
        self.lb_hint = QLabel(f"默认 {self.cfg.connections} 连接 / 任务")
        for w in (self.lb_speed, self.lb_upload, self.lb_count):
            sl.addWidget(w)
        sl.addStretch(1)
        sl.addWidget(self.lb_hint)
        root.addWidget(status)

    def _tool_button(self, text: str, slot, primary: bool = False) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if primary:
            b.setObjectName("Primary")
        b.clicked.connect(slot)
        return b

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_tray_pixmap(), self)
        self.tray.setToolTip("疾风下载器")
        menu = QMenu()
        act_show = QAction("显示主窗口", self)
        act_show.triggered.connect(self._show_from_tray)
        act_new = QAction("新建任务…", self)
        act_new.triggered.connect(self.new_task)
        act_pause = QAction("全部暂停", self)
        act_pause.triggered.connect(self.manager.pause_all)
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_show)
        menu.addAction(act_new)
        menu.addSeparator()
        menu.addAction(act_pause)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def _bind_manager(self) -> None:
        def on_event(kind: str, task: DownloadTask) -> None:
            if kind == "done":
                self._notify_done(task)
            elif kind == "slow":
                self._on_slow(task)
            elif kind == "stall":
                self._on_stall(task)
            elif kind == "error":
                self._on_error(task)
            self._rebuild_rows()

        self.manager.on_event(on_event)

    # ------------------------------------------------------------ 慢速与加速
    def _show_hint(self, task: DownloadTask) -> None:
        if not self.cfg.slow_alert:
            return
        self._slow_task_id = task.id
        is_bt = task.kind in ("bt", "torrent")
        # 镜像加速和接力只对 HTTP 直链有意义
        self.btn_slow_relay.setVisible(not is_bt)
        self.btn_slow_mirror.setVisible(not is_bt)
        self.slow_bar.setVisible(True)
        self._refresh_hint()

    def _hint_reason(self, task: DownloadTask) -> str:
        """按任务当前真实状态给原因，避免提示内容和实际速度对不上。"""
        if task.kind in ("bt", "torrent"):
            if task.status is Status.METADATA:
                waited = int(time.time() - task._slow_since) if task._slow_since else 0
                return (f"等了 {waited} 秒还没拿到种子信息，当前只连上 {task.total_conn} 个节点"
                        f"（磁力链靠 DHT 找节点，不少网络会把它挡掉）")
            return f"节点只有 {task.total_conn} 个，速度上不去"
        if task.status is Status.ERROR:
            low = (task.error or "").lower()
            if "timed out" in low or "timeout" in low:
                return "连接超时"
            if "ssl" in low or "handshake" in low:
                return "TLS 握手失败"
            if "refused" in low:
                return "连接被拒绝"
            return "连接被中断"
        if task.status is Status.CONNECTING:
            return "连了 20 秒还没下来数据，线路多半被拦住了"
        if accelerator.is_slow_host(task.base_url):
            return f"只有 {human_speed(task.speed)}，这类海外站点直连普遍很慢"
        return f"只有 {human_speed(task.speed)}，这个服务器可能对单点限速"

    def _refresh_hint(self) -> None:
        """刷新提示条：内容实时跟随任务状态，恢复正常或结束后自动收起。"""
        if not self.slow_bar.isVisible() or not self._slow_task_id:
            return
        task = next((t for t in self.manager.tasks if t.id == self._slow_task_id), None)
        if task is None or task.status in (Status.DONE, Status.PAUSED, Status.WAITING,
                                           Status.REMOVED):
            self.slow_bar.setVisible(False)
            return
        limit = max(64, int(self.cfg.slow_alert_kbps)) * 1024
        if task.kind in ("bt", "torrent"):
            # BT 拿到种子信息并开始有流量后就不提示了
            if task.status is Status.DOWNLOADING and task.speed > 0:
                self.slow_bar.setVisible(False)
                return
        elif task.status is Status.DOWNLOADING and task.speed >= limit:
            self.slow_bar.setVisible(False)
            return
        if task.kind in ("bt", "torrent"):
            tail = ("建议换个种子／磁力链，或改用 HTTP 直链——把资源名发我，我帮你找能直连的源。")
        else:
            tail = "可「交给豆包接力」（我先下好再给直链）或「试试镜像加速」。"
        self.slow_label.setText(f"「{task.display_name}」{self._hint_reason(task)}。　{tail}")

    def _on_slow(self, task: DownloadTask) -> None:
        if task.slow:
            self._show_hint(task)

    def _on_stall(self, task: DownloadTask) -> None:
        if task.slow:
            self._show_hint(task)

    def _on_error(self, task: DownloadTask) -> None:
        if task.status is not Status.ERROR:
            return
        if not accelerator.is_slow_host(task.base_url):
            return
        self._show_hint(task)

    def _relay_task(self, task: DownloadTask) -> None:
        text = accelerator.relay_request_text(task.base_url, task.display_name)
        QGuiApplication.clipboard().setText(text)
        if self.tray is not None:
            self.tray.showMessage("已复制接力说明",
                                  "把剪贴板内容粘到豆包对话里，我来下载好再回传给你",
                                  QSystemTrayIcon.MessageIcon.Information, 4000)

    def _slow_relay(self) -> None:
        for t in self.manager.tasks:
            if t.id == self._slow_task_id:
                self._relay_task(t)
                self.slow_bar.setVisible(False)
                return

    def _accelerate(self, task_id: str) -> None:
        task = next((t for t in self.manager.tasks if t.id == task_id), None)
        if task is None or task.kind != "http":
            return
        if task.status is Status.DONE:
            return
        prefixes = list(self.cfg.mirror_prefixes) or accelerator.DEFAULT_PREFIXES
        self.slow_bar.setVisible(False)
        self.lb_hint.setText("正在测速候选加速源…")
        worker = ProbeWorker(task.id, task.base_url, prefixes, self)
        worker.finished_probe.connect(self._on_probe_done)
        self._probe_worker = worker
        worker.start()

    def _on_probe_done(self, task_id: str, best_url: str, mbps: float) -> None:
        task = next((t for t in self.manager.tasks if t.id == task_id), None)
        limit = f"默认 {self.cfg.connections} 连接 / 任务"
        self.lb_hint.setText(limit)
        if task is None:
            return
        if best_url == task.base_url or mbps <= 0:
            QMessageBox.information(
                self, "没找到更快的源",
                "当前所有加速前缀都不通或没有更快。\n\n"
                "建议：把这个任务「交给豆包接力」——我先把文件下好，再给你一条国内直链。")
            return
        ok = self.manager.switch_source(task, best_url, mirror=best_url)
        if ok:
            self.lb_hint.setText(f"已换源，测速 {mbps:.1f} MB/s")
            QTimer.singleShot(4000, lambda: self.lb_hint.setText(limit))
            self._rebuild_rows()

    def _accelerate_selected(self) -> None:
        for t in self._selected_tasks()[:1]:
            self._accelerate(t.id)

    def _relay_selected(self) -> None:
        for t in self._selected_tasks()[:1]:
            self._relay_task(t)

    # ------------------------------------------------------------------ 行管理
    def _visible_tasks(self) -> list[DownloadTask]:
        kw = self.ed_search.text().strip().lower()
        if not kw:
            return list(self.manager.tasks)
        return [t for t in self.manager.tasks if kw in t.display_name.lower()]

    def _rebuild_rows(self) -> None:
        tasks = self._visible_tasks()
        ids = [t.id for t in tasks]
        if self.table.rowCount() == len(ids) and all(
                self.table.item(i, 0) is not None and
                self.table.item(i, 0).data(Qt.ItemDataRole.UserRole) == ids[i]
                for i in range(len(ids))):
            return
        self.table.setRowCount(0)
        self._rows.clear()
        self._items.clear()
        self._bars.clear()
        self.table.setRowCount(len(tasks))
        for row, task in enumerate(tasks):
            self._rows[task.id] = row
            items = {}
            for col in range(len(COLUMNS)):
                it = QTableWidgetItem("")
                it.setData(Qt.ItemDataRole.UserRole, task.id)
                if col in (1, 3, 4, 5, 6):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, it)
                items[col] = it
            cell = ProgressCell()
            self.table.setCellWidget(row, 2, cell)
            self._bars[task.id] = cell
            self._items[task.id] = items
        self.empty_hint.setVisible(not tasks)

    def _refresh(self) -> None:
        down, up, active = self.manager.tick()
        tasks = self._visible_tasks()
        if len(tasks) != self.table.rowCount():
            self._rebuild_rows()
        for task in tasks:
            items = self._items.get(task.id)
            if not items:
                continue
            items[0].setText(task.display_name)
            items[0].setToolTip(f"{task.final_path}\n{task.error or task.url}")
            items[1].setText(human_size(task.size) if task.size > 0 else (
                human_size(task.downloaded) if task.downloaded else "-"))
            self._bars[task.id].set_progress(task.downloaded, task.size, task.status)
            if task.status in ACTIVE:
                items[3].setText(human_speed(task.speed))
                items[4].setText(format_eta(task.eta if task.eta and task.eta > 0 else -1))
            else:
                items[3].setText("-")
                items[4].setText("-")
            items[5].setText("下载中 · 慢" if (task.slow and task.status is Status.DOWNLOADING)
                             else task.status.value)
            items[5].setForeground(QColor("#c47a00") if (task.slow and task.status is Status.DOWNLOADING)
                                   else self._status_color(task.status))
            items[6].setText(str(task.total_conn) if task.status in ACTIVE else "-")
            if task.status is Status.ERROR:
                items[5].setToolTip(task.error)

        self.lb_speed.setText(f"↓ {human_speed(down)}")
        self.lb_upload.setText(f"↑ {human_speed(up)}")
        self._refresh_hint()
        self.lb_count.setText(f"任务 {len(self.manager.tasks)} · 进行 {active} · "
                              f"完成 {self.manager.done_count}")
        limit = self.cfg.global_limit_kb
        self.lb_hint.setText(f"全局限速 {limit} KB/s" if limit else
                             f"默认 {self.cfg.connections} 连接 / 任务")
        self.empty_hint.setVisible(self.table.rowCount() == 0)
        has_sel = bool(self.table.selectionModel().selectedRows()) if self.table.selectionModel() else False
        self.btn_start.setEnabled(has_sel)
        self.btn_pause.setEnabled(has_sel)
        self.btn_remove.setEnabled(has_sel)

    @staticmethod
    def _status_color(status: Status) -> QColor:
        return {
            Status.DONE: QColor("#1a9c5b"),
            Status.ERROR: QColor("#e5484d"),
            Status.PAUSED: QColor("#8b93a7"),
            Status.WAITING: QColor("#b07d00"),
            Status.SEEDING: QColor("#1a9c5b"),
        }.get(status, QColor("#2f6fed"))

    def _selected_tasks(self) -> list[DownloadTask]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        out = []
        for r in rows:
            it = self.table.item(r, 0)
            if it is None:
                continue
            tid = it.data(Qt.ItemDataRole.UserRole)
            for t in self.manager.tasks:
                if t.id == tid:
                    out.append(t)
                    break
        return out

    # ------------------------------------------------------------------ 操作
    def new_task(self, preset: str = "") -> None:
        dlg = NewTaskDialog(self.cfg, self, preset if isinstance(preset, str) else "")
        if dlg.exec() != NewTaskDialog.DialogCode.Accepted:
            return
        ed2k = [u for u in dlg.result_urls if u.lower().startswith("ed2k://")]
        if ed2k:
            dlg.result_urls = [u for u in dlg.result_urls
                               if not u.lower().startswith("ed2k://")]
            QMessageBox.information(
                self, "eD2k 链接暂不支持",
                f"这次有 {len(ed2k)} 条 eD2k（电驴）链接不会下载：本版没有实现 eD2k 协议，"
                "硬加进来只会一直停着。\n\n"
                "可以这样处理：\n"
                "· 换成同一资源的 HTTP/HTTPS 直链或 BT／磁力链接\n"
                "· 用 eMule 之类的客户端下载 eD2k\n"
                "· 把资源名发给我，我帮你找能直连的源\n\n"
                "（同批次里的其他链接会照常添加）")
        added = 0
        for url in dlg.result_urls:
            t = self.manager.add_url(url, save_dir=dlg.result_dir,
                                     filename=dlg.result_name if len(dlg.result_urls) == 1 else "",
                                     connections=dlg.result_conn,
                                     headers=dlg.result_headers,
                                     proxy=dlg.result_proxy)
            if t is not None:
                added += 1
        self._rebuild_rows()
        if added:
            self.manager.tick()

    def start_selected(self) -> None:
        for t in self._selected_tasks():
            self.manager.resume(t)

    def pause_selected(self) -> None:
        for t in self._selected_tasks():
            self.manager.pause(t)

    def remove_selected(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            return
        box = QMessageBox(self)
        box.setWindowTitle("删除任务")
        box.setText(f"确定删除选中的 {len(tasks)} 个任务吗？")
        cb = box.addButton("仅删除任务", QMessageBox.ButtonRole.AcceptRole)
        cb2 = box.addButton("同时删除文件", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked not in (cb, cb2):
            return
        for t in tasks:
            self.manager.remove(t, delete_files=(clicked is cb2))
        self._rebuild_rows()

    def clear_finished(self) -> None:
        if self.manager.done_count == 0:
            return
        if QMessageBox.question(self, "清空已完成",
                                f"从列表移除 {self.manager.done_count} 个已完成任务？（不会删除文件）",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                ) == QMessageBox.StandardButton.Yes:
            self.manager.clear_finished(False)
            self._rebuild_rows()

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self.manager.set_global_limit(self.cfg.global_limit_kb)
            self.manager.cfg = self.cfg
            try:
                self.manager.bt.apply_limits()
            except Exception:  # noqa: BLE001
                pass
            self._refresh()

    def _open_selected_file(self) -> None:
        for t in self._selected_tasks()[:1]:
            if t.status is Status.DONE and os.path.exists(t.final_path):
                os.startfile(t.final_path)  # noqa: S606
            else:
                open_in_explorer(t.final_path)

    def _copy_link(self) -> None:
        tasks = self._selected_tasks()
        if tasks:
            QGuiApplication.clipboard().setText(tasks[0].url)

    def _open_dir(self) -> None:
        for t in self._selected_tasks()[:1]:
            open_in_explorer(t.final_path)

    def _restart(self) -> None:
        for t in self._selected_tasks():
            self.manager.restart(t)

    def _context_menu(self, pos) -> None:
        tasks = self._selected_tasks()
        menu = QMenu(self)
        if tasks:
            one = tasks[0]
            menu.addAction("打开文件", self._open_selected_file)
            menu.addAction("打开所在文件夹", self._open_dir)
            menu.addSeparator()
            menu.addAction("复制下载链接", self._copy_link)
            menu.addSeparator()
            menu.addAction("加速：测速换源（保留进度）", self._accelerate_selected)
            menu.addAction("交给豆包接力下载…", self._relay_selected)
            menu.addSeparator()
            act_start = menu.addAction("继续下载", self.start_selected)
            act_pause = menu.addAction("暂停", self.pause_selected)
            act_start.setEnabled(one.status not in ACTIVE and one.status is not Status.DONE)
            act_pause.setEnabled(one.status in ACTIVE)
            menu.addAction("重新下载（清空进度）", self._restart)
            menu.addSeparator()
            menu.addAction("删除任务…", self.remove_selected)
        else:
            menu.addAction("新建任务…", self.new_task)
            menu.addAction("设置…", self.open_settings)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ 剪贴板
    def _check_clipboard(self) -> None:
        if not self.cfg.clipboard_watch or not self.isVisible():
            return
        text = QGuiApplication.clipboard().text().strip()
        if not text or text == self._last_clip:
            return
        self._last_clip = text
        low = text.lower()
        if not (low.startswith(("http://", "https://", "magnet:", "thunder://", "ed2k://"))
                or low.endswith(".torrent")):
            return
        if any(t.url == text for t in self.manager.tasks):
            return
        short = text if len(text) <= 96 else text[:93] + "…"
        self.clip_label.setText(f"剪贴板里发现下载链接：{short}")
        self.clip_label.setToolTip(text)
        self.clip_bar.setVisible(True)

    def _clip_download(self) -> None:
        url = self.clip_label.toolTip()
        self.clip_bar.setVisible(False)
        if url:
            self.new_task(url)

    # ------------------------------------------------------------------ 通知
    def _notify_done(self, task: DownloadTask) -> None:
        if not self.cfg.notify_when_done or self.tray is None:
            return
        if self.isActiveWindow():
            return
        self.tray.showMessage("下载完成", task.display_name,
                              QSystemTrayIcon.MessageIcon.Information, 4000)
        if self.cfg.open_when_done and os.path.exists(task.final_path):
            try:
                os.startfile(task.final_path)  # noqa: S606
            except OSError:
                pass

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------------ 拖拽
    def dragEnterEvent(self, event) -> None:
        md = event.mimeData()
        if md.hasUrls() or md.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        md = event.mimeData()
        urls = []
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    p = u.toLocalFile()
                    if p.lower().endswith(".torrent"):
                        self.manager.add_url(p)
                        continue
                else:
                    urls.append(u.toString())
        if md.hasText():
            urls.append(md.text().strip())
        self._rebuild_rows()
        if urls:
            self.new_task("\n".join(urls))
        event.acceptProposedAction()

    # ------------------------------------------------------------------ 退出
    def quit_app(self) -> None:
        self._quitting = True
        self.timer.stop()
        self.clip_timer.stop()
        self.manager.shutdown()
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:
        if self._quitting:
            event.accept()
            return
        if self.cfg.close_to_tray and self.tray.isVisible():
            self.hide()
            self.tray.showMessage("疾风下载器", "已最小化到托盘，下载继续进行",
                                  QSystemTrayIcon.MessageIcon.Information, 2500)
            event.ignore()
            return
        self.quit_app()
        event.accept()
