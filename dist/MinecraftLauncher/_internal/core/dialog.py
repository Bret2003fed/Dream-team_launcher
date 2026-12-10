from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

DIALOG_STYLESHEET = """
QDialog {
    background-color: transparent;
}
QFrame#DialogBox {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #0d1320,
        stop: 1 #131b2e
    );
    border: 1px solid rgba(56, 189, 248, 0.45);
    border-radius: 16px;
}
QLabel#DialogTitle {
    background-color: transparent;
    color: #ffffff;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 16px;
    font-weight: 800;
}
QLabel#DialogMessage {
    background-color: transparent;
    color: #cbd5e1;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
    line-height: 1.45;
}
QPushButton#DialogOkBtn {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #0284c7,
        stop: 1 #0ea5e9
    );
    color: #ffffff;
    border: none;
    border-radius: 9px;
    padding: 9px 26px;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
    font-weight: 700;
}
QPushButton#DialogOkBtn:hover {
    background-color: #38bdf8;
}
"""


class StyledDialog(QDialog):
    """Кастомне діалогове вікно у темному стилі лаунчера."""

    THEMES = {
        "info": ("ℹ", "#38bdf8", "rgba(56, 189, 248, 0.16)"),
        "warning": ("⚠", "#f59e0b", "rgba(245, 158, 11, 0.16)"),
        "error": ("✕", "#ef4444", "rgba(239, 68, 68, 0.18)"),
        "success": ("✓", "#10b981", "rgba(16, 185, 129, 0.16)"),
    }

    def __init__(self, parent: QWidget, title: str, message: str, kind: str = "info"):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setMaximumWidth(520)
        self._drag_pos = QPoint()

        self.setStyleSheet(DIALOG_STYLESHEET)

        icon_char, accent_color, badge_bg = self.THEMES.get(kind, self.THEMES["info"])

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        box = QFrame()
        box.setObjectName("DialogBox")
        box.setStyleSheet(
            f"QFrame#DialogBox {{ border: 1px solid {accent_color}; }}"
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setXOffset(0)
        shadow.setYOffset(6)
        shadow.setColor(QColor(0, 0, 0, 170))
        box.setGraphicsEffect(shadow)

        outer.addWidget(box)

        layout = QVBoxLayout(box)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        # Верхній рядок з іконкою та заголовком
        header = QHBoxLayout()
        header.setSpacing(12)

        badge = QLabel(icon_char)
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(
            f"background-color: {badge_bg}; color: {accent_color}; "
            f"border: 1px solid {accent_color}; border-radius: 10px; "
            f"font-size: 16px; font-weight: 900;"
        )
        header.addWidget(badge)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("DialogTitle")
        title_lbl.setWordWrap(True)
        header.addWidget(title_lbl, stretch=1)

        close_x = QPushButton("✕")
        close_x.setFixedSize(28, 28)
        close_x.setCursor(Qt.PointingHandCursor)
        close_x.setStyleSheet(
            "background: transparent; color: #94a3b8; border: none; font-weight: bold;"
        )
        close_x.clicked.connect(self.accept)
        header.addWidget(close_x)

        layout.addLayout(header)

        # Текст повідомлення
        msg_lbl = QLabel(message)
        msg_lbl.setObjectName("DialogMessage")
        msg_lbl.setWordWrap(True)
        layout.addWidget(msg_lbl)

        # Кнопка підтвердження
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        ok_btn = QPushButton("Зрозуміло")
        ok_btn.setObjectName("DialogOkBtn")
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)

        layout.addLayout(btn_row)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and not self._drag_pos.isNull():
            self.move(event.globalPos() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = QPoint()

    @classmethod
    def show_message(cls, parent: QWidget, title: str, message: str, kind: str = "info"):
        dlg = cls(parent, title, message, kind)
        dlg.exec_()