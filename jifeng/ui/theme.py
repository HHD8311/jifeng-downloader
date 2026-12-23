"""界面主题：样式表与运行时绘制的图标（不依赖外部资源）。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)

ACCENT = "#2f6fed"
ACCENT_DARK = "#1c50c9"

QSS = """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif; }
QMainWindow, QDialog { background: #f5f7fb; }
QWidget { color: #1f2430; font-size: 13px; }

#Toolbar {
    background: #ffffff;
    border: none;
    border-bottom: 1px solid #e6eaf2;
    padding: 8px 10px;
}
QToolButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 6px 12px;
    color: #2b3242;
    font-size: 13px;
}
QToolButton:hover { background: #eef3ff; border-color: #d7e2fb; }
QToolButton:pressed { background: #e2ebff; }
QToolButton:disabled { color: #b3bac7; }
QToolButton#Primary {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3d7bf5, stop:1 #2f6fed);
    color: #ffffff; font-weight: 600; padding: 7px 18px; border-radius: 8px;
}
QToolButton#Primary:hover { background: #2f6fed; }

QLineEdit, QSpinBox, QPlainTextEdit, QComboBox {
    background: #ffffff;
    border: 1px solid #dfe4ee;
    border-radius: 8px;
    padding: 6px 10px;
    selection-background-color: #cfe0ff;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #7aa5f7; }
QLineEdit#Search { padding: 5px 10px; background: #f2f5fb; border-color: #e6eaf2; }
QSpinBox { padding-right: 10px; }
QSpinBox::up-button, QSpinBox::down-button {
    width: 0px; height: 0px; border: none; background: transparent;
}
QSpinBox::up-arrow, QSpinBox::down-arrow { width: 0px; height: 0px; }

QTableWidget {
    background: #ffffff;
    alternate-background-color: #fafbfe;
    border: 1px solid #e6eaf2;
    border-radius: 12px;
    gridline-color: transparent;
    selection-background-color: #eef4ff;
    selection-color: #1f2430;
    outline: none;
}
QTableWidget::item { border: none; padding: 2px 6px; }
QTableWidget::item:selected { background: #eef4ff; color: #1f2430; }
QHeaderView::section {
    background: #fafbfe;
    border: none;
    border-bottom: 1px solid #e9edf5;
    padding: 9px 8px;
    color: #6b7385;
    font-weight: 600;
    font-size: 12px;
}
QTableCornerButton::section { background: #fafbfe; border: none; }

QProgressBar {
    background: #eef1f7;
    border: none;
    border-radius: 7px;
    height: 14px;
    text-align: center;
    color: #ffffff;
    font-size: 10px;
}
QProgressBar::chunk {
    border-radius: 7px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4b86f7, stop:1 #2f6fed);
}

#StatusBar {
    background: #ffffff;
    border-top: 1px solid #e6eaf2;
}
#StatusBar QLabel { color: #59617a; font-size: 12px; }
#SpeedLabel { color: #1f2430; font-weight: 700; font-size: 13px; }

QPushButton {
    background: #ffffff;
    border: 1px solid #dfe4ee;
    border-radius: 8px;
    padding: 6px 16px;
}
QPushButton:hover { background: #f4f7ff; border-color: #c3d5f8; }
QPushButton#Accent {
    background: #2f6fed; color: #ffffff; border: none; font-weight: 600;
}
QPushButton#Accent:hover { background: #2a63d6; }

#NewTaskHint { color: #7b8296; font-size: 12px; }
#ClipboardBar {
    background: #eaf1ff;
    border: 1px solid #cfe0ff;
    border-radius: 10px;
}
#ClipboardBar QLabel { color: #2b3a5c; font-size: 12px; }
#SlowBar {
    background: #fff6e6;
    border: 1px solid #ffe0b2;
    border-radius: 10px;
}
#SlowBar QLabel { color: #7a5a12; font-size: 12px; }
#Hint { color: #7b8296; font-size: 12px; }
#EmptyHint { color: #a8b0c2; font-size: 14px; }
#SectionTitle { font-weight: 700; font-size: 13px; color: #2b3242; }
QSplitter::handle { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #d8dee9; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #c3cbd9; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; }
QScrollBar::handle:horizontal { background: #d8dee9; border-radius: 5px; min-width: 30px; }
QMenu {
    background: #ffffff; border: 1px solid #e6eaf2; border-radius: 10px; padding: 6px;
}
QMenu::item { padding: 7px 26px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: #eef3ff; }
QMenu::separator { height: 1px; background: #eef0f4; margin: 5px 8px; }
QCheckBox { spacing: 8px; }
QGroupBox {
    border: 1px solid #e6eaf2; border-radius: 10px; margin-top: 14px; padding: 16px 12px 10px;
    background: #ffffff; font-weight: 600; color: #3a4256;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 12px; padding: 0 6px; color: #3a4256; font-weight: 700;
}
"""


def make_app_icon(size: int = 256) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0.0, QColor("#4f8cff"))
    g.setColorAt(1.0, QColor("#1b46c2"))
    path = QPainterPath()
    r = QRectF(size * 0.04, size * 0.04, size * 0.92, size * 0.92)
    path.addRoundedRect(r, size * 0.24, size * 0.24)
    p.fillPath(path, g)

    # 向下箭头
    pen = QPen(QColor("#ffffff"))
    pen.setWidthF(size * 0.085)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    cx = size * 0.5
    p.drawLine(QPointF(cx, size * 0.22), QPointF(cx, size * 0.60))
    arrow = QPainterPath()
    arrow.moveTo(cx - size * 0.17, size * 0.44)
    arrow.lineTo(cx, size * 0.63)
    arrow.lineTo(cx + size * 0.17, size * 0.44)
    p.drawPath(arrow)
    # 托盘底座
    p.drawLine(QPointF(size * 0.28, size * 0.76), QPointF(size * 0.72, size * 0.76))
    p.end()
    return QIcon(pm)


def make_tray_pixmap(size: int = 64) -> QPixmap:
    return make_app_icon(size).pixmap(size, size)
