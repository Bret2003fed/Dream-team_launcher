import json
import math
import os
import re
import shutil
import ssl
import sys
import uuid
import zipfile
from pathlib import Path
from ui.skin_3d_viewer import Skin3DViewer

try:
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())
except Exception:
    ssl._create_default_https_context = ssl._create_unverified_context

from PyQt5.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt5.QtGui import QColor, QDesktopServices, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from core.config import (
    GAME_DIR,
    SKINS_DIR,
    get_system_ram_gb,
    get_version_game_dir,
    load_config,
    make_offline_account,
    save_config,
)
from core.dialog import DIALOG_STYLESHEET, StyledDialog
from core.modrinth_installer import (
    ModpackOrModInstallWorker,
    ModrinthIconFetchWorker,
    ModrinthProjectVersionsWorker,
    ModrinthSearchWorker,
)
from core.mods_manager import (
    add_mod_files_to_version,
    delete_mod_file,
    list_mods_for_version,
    toggle_mod_state,
)
from core.ms_auth import MicrosoftLoginWorker, delete_ms_tokens
from core.servers_reader import (
    add_server_to_version,
    get_servers_for_version,
    remove_server_from_version,
)
from core.updater import APP_VERSION, UpdateCheckWorker, UpdateDownloadWorker, run_installer_and_exit
from core.worker import (
    GameLaunchWorker,
    LoaderVersionOptionsWorker,
    LoaderVersionsFetchWorker,
    ModLoaderInstallWorker,
    ServerStatusPingWorker,
    SkinFetchWorker,
    VersionFetchWorker,
)

MAX_OFFLINE_ACCOUNTS = 2


def extract_pack_icon(entry: Path, size: int = 64) -> QIcon:
    """Load a pack icon from a folder or archive without extracting it."""
    candidates = ("pack.png", "icon.png", "logo.png")
    try:
        if entry.is_dir():
            icon_path = next(
                (entry / name for name in candidates if (entry / name).is_file()),
                None,
            )
            if icon_path is None:
                return QIcon()
            pixmap = QPixmap(str(icon_path))
        elif entry.is_file() and entry.suffix.lower() == ".zip":
            with zipfile.ZipFile(entry) as archive:
                members = archive.infolist()
                icon_member = next(
                    (
                        member
                        for member in sorted(
                            members,
                            key=lambda item: (
                                Path(item.filename).name.lower() not in candidates,
                                item.filename.count("/"),
                            ),
                        )
                        if not member.is_dir()
                        and Path(member.filename).name.lower() in candidates
                        and member.file_size <= 8 * 1024 * 1024
                    ),
                    None,
                )
                if icon_member is None:
                    return QIcon()
                pixmap = QPixmap()
                if not pixmap.loadFromData(archive.read(icon_member)):
                    return QIcon()
        else:
            return QIcon()

        if pixmap.isNull():
            return QIcon()
        return QIcon(
            pixmap.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
    except (OSError, RuntimeError, zipfile.BadZipFile, KeyError):
        return QIcon()


STYLESHEET = """
QMainWindow {
    background-color: transparent;
}
QWidget#RootFrame {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #090d16,
        stop: 0.55 #0e1422,
        stop: 1 #0a111e
    );
    border: 1px solid rgba(56, 189, 248, 0.25);
    border-radius: 16px;
    color: #f1f5f9;
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
    font-size: 14px;
}
QWidget#RootFrame[windowMaximized="true"] {
    border-radius: 0px;
    border: none;
}
QWidget#Page, QStackedWidget, QScrollArea, QWidget#ScrollContent {
    background-color: transparent;
    border: none;
}
QLabel, QCheckBox {
    background-color: transparent;
    color: #e2e8f0;
}
QLabel#Hint {
    color: #7c8ba1;
    font-size: 12px;
}
QLabel#SectionTitle {
    font-size: 24px;
    font-weight: 800;
    color: #ffffff;
    letter-spacing: 0.3px;
}

/* Кастомний верхній заголовок */
QFrame#TitleBar {
    background-color: rgba(8, 11, 18, 0.65);
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    border-top-left-radius: 16px;
    border-top-right-radius: 16px;
}
QFrame#TitleBar[windowMaximized="true"] {
    border-top-left-radius: 0px;
    border-top-right-radius: 0px;
}
QPushButton#WinCtrlBtn {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-radius: 7px;
    font-size: 14px;
    font-weight: bold;
    padding: 4px 11px;
}
QPushButton#WinCtrlBtn:hover {
    background-color: rgba(255, 255, 255, 0.1);
    color: #ffffff;
}
QPushButton#WinCloseBtn {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-radius: 7px;
    font-size: 14px;
    font-weight: bold;
    padding: 4px 11px;
}
QPushButton#WinCloseBtn:hover {
    background-color: #ef4444;
    color: #ffffff;
}

/* Ліве навігаційне меню */
QFrame#Sidebar {
    background-color: rgba(10, 14, 23, 0.78);
    border-right: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-left-radius: 16px;
}
QFrame#Sidebar[windowMaximized="true"] {
    border-bottom-left-radius: 0px;
}
QPushButton#NavBtn {
    background-color: transparent;
    color: #8b9bb4;
    text-align: left;
    padding: 13px 16px;
    border: 1px solid transparent;
    border-radius: 12px;
    font-weight: 600;
    font-size: 14px;
}
QPushButton#NavBtn:hover {
    background-color: rgba(56, 189, 248, 0.08);
    color: #ffffff;
}
QPushButton#NavBtn[active="true"] {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 rgba(14, 165, 233, 0.25),
        stop: 1 rgba(14, 165, 233, 0.05)
    );
    color: #38bdf8;
    border: 1px solid rgba(56, 189, 248, 0.35);
}
QPushButton#NavBtn[sidebarExpanded="false"] {
    text-align: center;
    padding: 8px 0px;
}
QPushButton#NavBtn[sidebarExpanded="true"] {
    text-align: left;
    padding: 13px 16px;
}
QPushButton#SecondaryBtn[sidebarExpanded="false"] {
    padding: 8px 0px;
}
QPushButton#SecondaryBtn[sidebarExpanded="true"] {
    padding: 8px 13px;
}
QPushButton#SidebarVersionBtn {
    background-color: rgba(15, 22, 36, 0.7);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 9px;
    color: #e2e8f0;
    font-size: 12px;
    font-weight: 600;
    text-align: center;
    padding: 6px 0px;
}
QPushButton#SidebarVersionBtn[sidebarExpanded="true"] {
    text-align: left;
    padding-left: 10px;
}
QPushButton#SidebarVersionBtn:hover {
    border: 1px solid rgba(56, 189, 248, 0.55);
    background-color: rgba(30, 41, 59, 0.9);
}
QPushButton#SidebarVersionBtn:checked {
    border: 1px solid #38bdf8;
    background-color: rgba(14, 165, 233, 0.22);
    color: #ffffff;
}
QPushButton#SidebarAddVersionBtn {
    background-color: rgba(14, 165, 233, 0.14);
    border: 1px dashed rgba(56, 189, 248, 0.5);
    border-radius: 10px;
    color: #38bdf8;
    font-size: 16px;
    font-weight: 800;
}
QPushButton#SidebarAddVersionBtn:hover {
    background-color: rgba(14, 165, 233, 0.26);
    border: 1px solid #38bdf8;
    color: #ffffff;
}
QPushButton#SidebarAddVersionBtn[sidebarExpanded="false"] {
    padding: 6px 0px;
}
QPushButton#SidebarAddVersionBtn[sidebarExpanded="true"] {
    text-align: left;
    padding-left: 14px;
}

/* Вкладки всередині сторінки */
QPushButton#SubTabBtn {
    background-color: rgba(15, 23, 42, 0.75);
    color: #94a3b8;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 10px;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton#SubTabBtn:hover {
    color: #ffffff;
    border: 1px solid rgba(56, 189, 248, 0.45);
}
QPushButton#SubTabBtn[active="true"] {
    background-color: rgba(14, 165, 233, 0.22);
    color: #38bdf8;
    border: 1px solid #38bdf8;
}

/* Скляні картки */
QFrame#GlassCard {
    background-color: rgba(20, 27, 42, 0.75);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 16px;
}
QFrame#AccountRow {
    background-color: rgba(11, 16, 26, 0.85);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 12px;
}
QFrame#AccountRow[selected="true"] {
    background-color: rgba(14, 165, 233, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.45);
}
QFrame#HeroBanner {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 rgba(14, 165, 233, 0.22),
        stop: 0.6 rgba(16, 185, 129, 0.14),
        stop: 1 rgba(20, 27, 42, 0.8)
    );
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 16px;
}
QFrame#SkinStage {
    background-color: qradialgradient(
        cx: 0.5, cy: 0.40, radius: 0.65,
        fx: 0.5, fy: 0.40,
        stop: 0 rgba(56, 189, 248, 0.22),
        stop: 0.55 rgba(17, 24, 39, 0.85),
        stop: 1 rgba(12, 17, 28, 0.95)
    );
    border: 1px solid rgba(56, 189, 248, 0.22);
    border-radius: 18px;
}

/* Поля вводу, селектори та SpinBox */
QLineEdit, QComboBox, QSpinBox {
    background-color: rgba(9, 13, 22, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 10px;
    padding: 8px 13px;
    color: #f8fafc;
    font-size: 13px;
    font-weight: 500;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover {
    border: 1px solid rgba(56, 189, 248, 0.5);
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #38bdf8;
    background-color: rgba(12, 18, 30, 0.95);
}
QComboBox:disabled {
    color: #64748b;
    border: 1px solid rgba(148, 163, 184, 0.12);
}
QComboBox::drop-down {
    border: none;
    width: 30px;
}
QComboBox QAbstractItemView {
    background-color: #0f1624;
    border: 1px solid #38bdf8;
    selection-background-color: #0284c7;
    color: #f8fafc;
    padding: 4px;
}

/* Чекбокси */
QCheckBox {
    spacing: 8px;
    font-size: 13px;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid rgba(148, 163, 184, 0.35);
    background-color: rgba(9, 13, 22, 0.85);
}
QCheckBox::indicator:checked {
    background-color: #0ea5e9;
    border: 1px solid #38bdf8;
}

/* Кнопки */
QPushButton#SecondaryBtn {
    background-color: rgba(30, 41, 59, 0.65);
    color: #cbd5e1;
    border: 1px solid rgba(148, 163, 184, 0.2);
    border-radius: 10px;
    padding: 8px 13px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#SecondaryBtn:hover {
    background-color: rgba(56, 189, 248, 0.16);
    color: #ffffff;
    border: 1px solid rgba(56, 189, 248, 0.5);
}
QPushButton#SecondaryBtn:disabled {
    color: #475569;
    border: 1px solid rgba(148, 163, 184, 0.1);
}
QPushButton#DangerBtn {
    background-color: rgba(239, 68, 68, 0.14);
    color: #fca5a5;
    border: 1px solid rgba(239, 68, 68, 0.35);
    border-radius: 8px;
    padding: 7px 11px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#DangerBtn:hover {
    background-color: #ef4444;
    color: #ffffff;
}
QPushButton#InstallBtn {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #0284c7,
        stop: 1 #2563eb
    );
    color: #ffffff;
    border: none;
    border-radius: 10px;
    padding: 9px 15px;
    font-size: 12px;
    font-weight: bold;
}
QPushButton#InstallBtn:hover {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #0ea5e9,
        stop: 1 #3b82f6
    );
}
QPushButton#InstallBtn:disabled {
    background-color: #1e293b;
    color: #64748b;
}

QPushButton#MsLoginBtn {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #059669,
        stop: 1 #0284c7
    );
    color: #ffffff;
    border: 1px solid rgba(52, 211, 153, 0.45);
    border-radius: 10px;
    padding: 9px 16px;
    font-size: 13px;
    font-weight: 700;
}
QPushButton#MsLoginBtn:hover {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #10b981,
        stop: 1 #0ea5e9
    );
}
QPushButton#MsLoginBtn:disabled {
    background-color: #1e293b;
    color: #64748b;
    border: 1px solid #334155;
}

/* Головна кнопка ГРАТИ */
QPushButton#PlayBtn {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #10b981,
        stop: 0.55 #059669,
        stop: 1 #0ea5e9
    );
    color: #ffffff;
    font-size: 17px;
    font-weight: 800;
    border: 1px solid rgba(52, 211, 153, 0.55);
    border-radius: 16px;
    padding: 16px 22px;
    letter-spacing: 1px;
}
QPushButton#PlayBtn:hover {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #34d399,
        stop: 0.55 #10b981,
        stop: 1 #38bdf8
    );
}

/* Кнопка ЗУПИНИТИ під час роботи гри */
QPushButton#StopBtn {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #ef4444,
        stop: 0.55 #dc2626,
        stop: 1 #b91c1c
    );
    color: #ffffff;
    font-size: 17px;
    font-weight: 800;
    border: 1px solid rgba(252, 165, 165, 0.55);
    border-radius: 16px;
    padding: 16px 22px;
    letter-spacing: 1px;
}
QPushButton#StopBtn:hover {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #f87171,
        stop: 0.55 #ef4444,
        stop: 1 #dc2626
    );
}

/* Прогрес-бар */
QProgressBar {
    background-color: rgba(9, 13, 22, 0.9);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 6px;
    height: 10px;
}
QProgressBar::chunk {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #10b981,
        stop: 1 #38bdf8
    );
    border-radius: 5px;
}

/* Повзунок RAM */
QSlider::groove:horizontal {
    height: 6px;
    background: rgba(9, 13, 22, 0.9);
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0ea5e9, stop:1 #10b981);
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #38bdf8;
    border: 2px solid #ffffff;
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
}
"""


def get_app_icon() -> QIcon:
    """Повертає QIcon з launcher.ico (працює і в звичайному Python, і в PyInstaller)."""
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    icon_file = base_path / "launcher.ico"
    if icon_file.exists():
        return QIcon(str(icon_file))
    return QIcon()


def resource_path(relative_path: str) -> str:
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return str(base_path / relative_path)


def import_skin_to_storage(source_path: str) -> str:
    src = Path(source_path)
    if not src.exists():
        return ""
    SKINS_DIR.mkdir(parents=True, exist_ok=True)
    dest = SKINS_DIR / f"skin_{uuid.uuid4().hex[:10]}.png"
    shutil.copy2(src, dest)
    return str(dest)


def import_avatar_to_storage(source_path: str) -> str:
    src = Path(source_path)
    if not src.exists():
        return ""
    SKINS_DIR.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    dest = SKINS_DIR / f"avatar_{uuid.uuid4().hex[:10]}{ext}"
    shutil.copy2(src, dest)
    return str(dest)


def render_skin_head_pixmap(skin_img: QImage, size: int = 38) -> QPixmap:
    """Вирізає голову скіна (8x8 + верхній шар 40,8) та масштабує без розмиття."""
    if skin_img is None or skin_img.isNull() or skin_img.width() < 64:
        return QPixmap()

    s = max(1, skin_img.width() // 64)
    head_canvas = QImage(8 * s, 8 * s, QImage.Format_ARGB32)
    head_canvas.fill(Qt.transparent)

    p = QPainter(head_canvas)
    p.drawImage(0, 0, skin_img.copy(8 * s, 8 * s, 8 * s, 8 * s))
    if skin_img.height() >= 64 * s:
        p.drawImage(0, 0, skin_img.copy(40 * s, 8 * s, 8 * s, 8 * s))
    p.end()

    scaled = head_canvas.scaled(size, size, Qt.KeepAspectRatio, Qt.FastTransformation)
    return QPixmap.fromImage(scaled)


def detect_profile_mc_and_loader(ver_id: str, alias: str = "") -> tuple[str, str]:
    """Визначає точну версію Minecraft та ядро (fabric / forge / neoforge / quilt / vanilla) для збірки."""
    v_low = ver_id.lower()
    meta_path = GAME_DIR / "versions" / ver_id / f"{ver_id}.json"
    mc_ver = ""
    loader = "vanilla"

    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            mc_ver = (meta.get("inheritsFrom") or meta.get("clientVersion") or "").strip()

            main_cls = (meta.get("mainClass") or "").lower()
            lib_names = " ".join(
                (lib.get("name") or "").lower() for lib in meta.get("libraries", [])
            )

            if "neoforge" in lib_names or "neoforged" in lib_names or "neoforge" in main_cls:
                loader = "neoforge"
            elif "fabric" in main_cls or "net.fabricmc" in lib_names:
                loader = "fabric"
            elif "quilt" in main_cls or "org.quiltmc" in lib_names:
                loader = "quilt"
            elif (
                "forge" in main_cls
                or "net.minecraftforge" in lib_names
                or "cpw.mods" in main_cls
            ):
                loader = "forge"

            if not mc_ver:
                game_args = [
                    str(arg)
                    for arg in meta.get("arguments", {}).get("game", [])
                    if isinstance(arg, str)
                ]
                for idx, arg in enumerate(game_args):
                    if arg in ("--fml.mcVersion", "--mcVersion") and idx + 1 < len(game_args):
                        mc_ver = game_args[idx + 1].strip()
                        break

            if not mc_ver:
                m_lib = re.search(
                    r"(?:intermediary|mappings|forge|neoforge|client)[-:](1\.\d+(?:\.\d+)?)",
                    lib_names,
                )
                if m_lib:
                    mc_ver = m_lib.group(1)

            if not mc_ver and loader == "vanilla" and meta.get("type") in ("release", "snapshot"):
                mc_ver = (meta.get("id") or "").strip()

        except Exception:
            pass

    if loader == "vanilla":
        combined_low = f"{v_low} {alias.lower()}"
        if "neoforge" in combined_low:
            loader = "neoforge"
        elif "fabric" in combined_low:
            loader = "fabric"
        elif "quilt" in combined_low:
            loader = "quilt"
        elif "forge" in combined_low:
            loader = "forge"

    if not mc_ver:
        m = re.search(r"(1\.\d+(?:\.\d+)?)", f"{ver_id} {alias}")
        if m:
            mc_ver = m.group(1)

    return mc_ver, loader


class InstallProjectDialog(QDialog):
    """Модальне вікно вибору версії збірки/мода з Modrinth та автовибором сумісного ядра."""

    def __init__(
        self,
        parent: QWidget,
        project_hit: dict,
        project_type: str,
        installed_versions: set,
        version_aliases: dict,
        active_version: str,
        filter_mc_ver: str = "",
        filter_loader: str = "",
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setMinimumWidth(540)
        self.setStyleSheet(DIALOG_STYLESHEET)

        self.project_hit = project_hit
        self.project_type = project_type
        self.installed_versions = sorted(installed_versions, reverse=True)
        self.version_aliases = version_aliases
        self.active_version = active_version
        self.versions_data = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        box = QFrame()
        box.setObjectName("DialogBox")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setXOffset(0)
        shadow.setYOffset(6)
        shadow.setColor(QColor(0, 0, 0, 175))
        box.setGraphicsEffect(shadow)
        outer.addWidget(box)

        layout = QVBoxLayout(box)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)

        kind_text = "Встановити цілу збірку" if project_type == "modpack" else "Встановити окремий мод"
        title_lbl = QLabel(f"{kind_text}: {project_hit.get('title', 'Проєкт')}")
        title_lbl.setObjectName("DialogTitle")
        title_lbl.setWordWrap(True)
        layout.addWidget(title_lbl)

        desc_lbl = QLabel(project_hit.get("description", ""))
        desc_lbl.setObjectName("DialogMessage")
        desc_lbl.setWordWrap(True)
        layout.addWidget(desc_lbl)

        ver_lbl = QLabel("1. Обери реліз (версію гри та ядро для мода):")
        ver_lbl.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 700;")
        layout.addWidget(ver_lbl)

        self.release_combo = QComboBox()
        self.release_combo.addItem("Завантаження списку версій з Modrinth...")
        self.release_combo.setStyleSheet(
            "background-color: #090d16; border: 1px solid #38bdf8; border-radius: 9px; "
            "padding: 8px 12px; color: #ffffff; font-size: 12px;"
        )
        self.release_combo.currentIndexChanged.connect(self._on_release_changed)
        layout.addWidget(self.release_combo)

        self.target_combo = None
        self.auto_core_hint = None

        if project_type == "mod":
            tgt_lbl = QLabel("2. Куди встановити (підбирається автоматично під ядро мода):")
            tgt_lbl.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 700; margin-top: 4px;")
            layout.addWidget(tgt_lbl)

            self.target_combo = QComboBox()
            self.target_combo.setStyleSheet(
                "background-color: #090d16; border: 1px solid #334155; border-radius: 9px; "
                "padding: 8px 12px; color: #ffffff; font-size: 12px;"
            )
            self.target_combo.addItem("✨ Створити нову збірку автоматично", userData="")

            for v_id in self.installed_versions:
                alias = self.version_aliases.get(v_id, "").strip()
                disp = f"{alias} ({v_id})" if alias else v_id
                self.target_combo.addItem(f"У збірку: {disp}", userData=v_id)

            layout.addWidget(self.target_combo)

            self.auto_core_hint = QLabel("")
            self.auto_core_hint.setStyleSheet("color: #10b981; font-size: 12px; font-weight: 600;")
            self.auto_core_hint.setWordWrap(True)
            layout.addWidget(self.auto_core_hint)
        else:
            note_lbl = QLabel(
                "Лаунчер автоматично встановить потрібну версію Minecraft, ядро (Fabric/Forge), "
                "усі моди зі збірки та конфіги в окрему ізольовану збірку."
            )
            note_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; padding-top: 4px;")
            note_lbl.setWordWrap(True)
            layout.addWidget(note_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Скасувати")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "background-color: #1e293b; color: #cbd5e1; border: 1px solid #334155; "
            "border-radius: 9px; padding: 8px 18px; font-weight: 600;"
        )
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.install_btn = QPushButton("Встановити")
        self.install_btn.setObjectName("DialogOkBtn")
        self.install_btn.setEnabled(False)
        self.install_btn.setCursor(Qt.PointingHandCursor)
        self.install_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.install_btn)

        layout.addLayout(btn_row)

        self.ver_worker = ModrinthProjectVersionsWorker(
            project_id=project_hit.get("project_id", ""),
            mc_version=filter_mc_ver,
            loader=filter_loader,
        )
        self.ver_worker.versions_ready.connect(self._on_versions_loaded)
        self.ver_worker.start()

    @staticmethod
    def _is_loader_compatible(profile_loader: str, mod_loaders: list[str]) -> bool:
        if profile_loader in mod_loaders:
            return True
        if profile_loader == "quilt" and "fabric" in mod_loaders:
            return True
        return False

    def _on_versions_loaded(self, project_id: str, versions: list, err: str):
        self.release_combo.blockSignals(True)
        self.release_combo.clear()
        if err or not versions:
            self.release_combo.addItem(err or "Підходящих файлів не знайдено (спробуй змінити фільтр версії)")
            self.release_combo.blockSignals(False)
            return

        self.versions_data = versions
        active_alias = self.version_aliases.get(self.active_version, "")
        act_mc, act_loader = detect_profile_mc_and_loader(self.active_version, active_alias)

        best_release_idx = 0
        for idx, v in enumerate(versions[:40]):
            v_num = v.get("version_number", "release")
            g_vers = v.get("game_versions", [])
            loaders_low = [l.lower() for l in v.get("loaders", [])]
            loaders_disp = ", ".join([l.capitalize() for l in v.get("loaders", [])])
            label = f"{v_num}   |   MC: {', '.join(g_vers[:3])}   |   Ядро: {loaders_disp}"
            self.release_combo.addItem(label, userData=v)

            if (
                best_release_idx == 0
                and act_mc
                and act_mc in g_vers
                and self._is_loader_compatible(act_loader, loaders_low)
            ):
                best_release_idx = idx

        self.release_combo.setCurrentIndex(best_release_idx)
        self.release_combo.blockSignals(False)
        self.install_btn.setEnabled(True)
        self._on_release_changed(best_release_idx)

    def _on_release_changed(self, idx: int):
        if self.project_type != "mod" or self.target_combo is None:
            return

        ver_obj = self.release_combo.itemData(idx)
        if not ver_obj:
            return

        mod_game_vers = ver_obj.get("game_versions", [])
        mod_loaders = [l.lower() for l in ver_obj.get("loaders", [])]

        target_mc = mod_game_vers[0] if mod_game_vers else "1.20.4"
        if "fabric" in mod_loaders:
            target_loader = "Fabric"
        elif "forge" in mod_loaders:
            target_loader = "Forge"
        elif "neoforge" in mod_loaders:
            target_loader = "NeoForge"
        elif "quilt" in mod_loaders:
            target_loader = "Fabric"
        else:
            target_loader = "Fabric"

        self.target_combo.setItemText(
            0, f"✨ Створити нову збірку автоматично ({target_loader} {target_mc})"
        )

        ordered_candidates = []
        if self.active_version in self.installed_versions:
            ordered_candidates.append(self.active_version)
        for v_id in self.installed_versions:
            if v_id not in ordered_candidates:
                ordered_candidates.append(v_id)

        matched_ver_id = ""
        for v_id in ordered_candidates:
            alias = self.version_aliases.get(v_id, "")
            prof_mc, prof_loader = detect_profile_mc_and_loader(v_id, alias)
            if prof_mc in mod_game_vers and self._is_loader_compatible(prof_loader, mod_loaders):
                matched_ver_id = v_id
                break

        if matched_ver_id:
            combo_idx = self.target_combo.findData(matched_ver_id)
            if combo_idx >= 0:
                self.target_combo.setCurrentIndex(combo_idx)
            disp = self.version_aliases.get(matched_ver_id, "") or matched_ver_id
            if self.auto_core_hint:
                self.auto_core_hint.setText(
                    f"✓ Автоматично обрано сумісну збірку «{disp}» (ядро підходить під цей мод)."
                )
        else:
            self.target_combo.setCurrentIndex(0)
            if self.auto_core_hint:
                self.auto_core_hint.setText(
                    f"⚡ Підходящої збірки не знайдено — лаунчер сам встановить ядро {target_loader} {target_mc} і додасть туди мод."
                )

    def get_selected_version_obj(self) -> dict | None:
        return self.release_combo.currentData()

    def get_target_version_id(self) -> str:
        if self.target_combo is None:
            return ""
        return self.target_combo.currentData() or ""


class SignalBarsWidget(QWidget):
    """Індикатор потужності зв'язку (5 смужок як у Minecraft)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 18)
        self._state = "checking"
        self._bars = 0

    def set_checking(self):
        self._state = "checking"
        self._bars = 0
        self.update()

    def set_offline(self):
        self._state = "offline"
        self._bars = 0
        self.update()

    def set_ping_ms(self, ping_ms: int):
        self._state = "online"
        if ping_ms < 65:
            self._bars = 5
        elif ping_ms < 120:
            self._bars = 4
        elif ping_ms < 200:
            self._bars = 3
        elif ping_ms < 350:
            self._bars = 2
        else:
            self._bars = 1
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)

        bar_w = 3
        gap = 2
        heights = [5, 8, 11, 14, 17]

        if self._state == "online":
            if self._bars >= 4:
                active_color = QColor("#10b981")
            elif self._bars >= 2:
                active_color = QColor("#f59e0b")
            else:
                active_color = QColor("#ef4444")
        else:
            active_color = QColor("#334155")

        inactive_color = QColor("#1e293b")

        for i in range(5):
            x = i * (bar_w + gap) + 1
            h = heights[i]
            y = self.height() - h
            color = active_color if (self._state == "online" and i < self._bars) else inactive_color
            painter.fillRect(x, y, bar_w, h, color)

        if self._state == "offline":
            pen = QPen(QColor("#ef4444"), 1.6)
            painter.setPen(pen)
            painter.drawLine(3, 3, self.width() - 3, self.height() - 3)
            painter.drawLine(self.width() - 3, 3, 3, self.height() - 3)


class AddServerDialog(QDialog):
    """Темне модальне вікно для додавання нового сервера у servers.dat."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setStyleSheet(DIALOG_STYLESHEET)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        box = QFrame()
        box.setObjectName("DialogBox")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setXOffset(0)
        shadow.setYOffset(6)
        shadow.setColor(QColor(0, 0, 0, 175))
        box.setGraphicsEffect(shadow)
        outer.addWidget(box)

        layout = QVBoxLayout(box)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)

        title_lbl = QLabel("Додати сервер Minecraft")
        title_lbl.setObjectName("DialogTitle")
        layout.addWidget(title_lbl)

        sub_lbl = QLabel("Сервер збережеться у файл servers.dat обраної збірки та одразу з'явиться в грі.")
        sub_lbl.setObjectName("DialogMessage")
        sub_lbl.setWordWrap(True)
        layout.addWidget(sub_lbl)

        name_lbl = QLabel("Назва сервера:")
        name_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600;")
        layout.addWidget(name_lbl)

        self.name_input = QLineEdit("Сервер Minecraft")
        self.name_input.setPlaceholderText("Наприклад: SunFlower Vanilla+")
        self.name_input.setStyleSheet(
            "background-color: #090d16; border: 1px solid #334155; border-radius: 9px; "
            "padding: 8px 12px; color: #ffffff; font-size: 13px;"
        )
        layout.addWidget(self.name_input)

        ip_lbl = QLabel("Адреса сервера (IP або домен):")
        ip_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600;")
        layout.addWidget(ip_lbl)

        self.ip_input = QLineEdit()
        self.ip_input.setPlaceholderText("Наприклад: play.sunflower.in.ua або 127.0.0.1:25565")
        self.ip_input.setStyleSheet(
            "background-color: #090d16; border: 1px solid #38bdf8; border-radius: 9px; "
            "padding: 8px 12px; color: #ffffff; font-size: 13px;"
        )
        self.ip_input.returnPressed.connect(self.accept)
        layout.addWidget(self.ip_input)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Скасувати")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "background-color: #1e293b; color: #cbd5e1; border: 1px solid #334155; "
            "border-radius: 9px; padding: 8px 18px; font-weight: 600;"
        )
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        ok_btn = QPushButton("Додати")
        ok_btn.setObjectName("DialogOkBtn")
        ok_btn.setCursor(Qt.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)

        layout.addLayout(btn_row)


class EngineAnimationWidget(QWidget):
    """Анімоване 3D-ядро графічного рушія."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(160, 160)
        self._angle = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def _tick(self):
        self._angle = (self._angle + 0.045) % (2 * math.pi)
        self.update()

    def stop_animation(self):
        self._timer.stop()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        pulse = 0.5 + 0.5 * math.sin(self._angle * 2.0)

        glow_pen = QPen(QColor(56, 189, 248, int(45 + 45 * pulse)), 2.0)
        painter.setPen(glow_pen)
        painter.setBrush(Qt.NoBrush)
        r_outer = 64 + 4 * pulse
        painter.drawEllipse(QPointF(cx, cy), r_outer, r_outer)

        start_deg = int(math.degrees(self._angle) * 16)
        arc_pen = QPen(QColor("#38bdf8"), 3.0, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(arc_pen)
        painter.drawArc(int(cx - 56), int(cy - 56), 112, 112, start_deg, 110 * 16)

        arc_pen2 = QPen(QColor("#10b981"), 3.0, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(arc_pen2)
        painter.drawArc(int(cx - 56), int(cy - 56), 112, 112, start_deg + 180 * 16, 110 * 16)

        size = 24.0
        vertices = [
            (-size, -size, -size),
            (size, -size, -size),
            (size, size, -size),
            (-size, size, -size),
            (-size, -size, size),
            (size, -size, size),
            (size, size, size),
            (-size, size, size),
        ]
        edges = [
            (0, 1), (1, 2), (2, 3), (3, 0),
            (4, 5), (5, 6), (6, 7), (7, 4),
            (0, 4), (1, 5), (2, 6), (3, 7),
        ]

        ay = self._angle
        ax = 0.55 + 0.25 * math.sin(self._angle)
        projected = []
        for x, y, z in vertices:
            x1 = x * math.cos(ay) + z * math.sin(ay)
            z1 = -x * math.sin(ay) + z * math.cos(ay)
            y2 = y * math.cos(ax) - z1 * math.sin(ax)
            z2 = y * math.sin(ax) + z1 * math.cos(ax)
            factor = 140.0 / (140.0 + z2)
            projected.append(QPointF(cx + x1 * factor, cy + y2 * factor))

        face_poly = QPolygonF([projected[4], projected[5], projected[6], projected[7]])
        grad = QLinearGradient(cx - 25, cy - 25, cx + 25, cy + 25)
        grad.setColorAt(0.0, QColor(16, 185, 129, 85))
        grad.setColorAt(1.0, QColor(14, 165, 233, 85))
        painter.setBrush(grad)
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(face_poly)

        edge_pen = QPen(QColor("#e0f2fe"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(edge_pen)
        for i, j in edges:
            painter.drawLine(projected[i], projected[j])


class EngineSplashWindow(QDialog):
    """Окреме сплеш-вікно завантаження графічного рушія під час запуску Minecraft."""

    def __init__(self, parent: QWidget, version_label: str):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(440, 320)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame()
        card.setStyleSheet(
            """
            QFrame {
                background-color: qlineargradient(
                    x1: 0, y1: 0, x2: 1, y2: 1,
                    stop: 0 #080c15,
                    stop: 0.5 #0d1526,
                    stop: 1 #09111e
                );
                border: 1px solid rgba(56, 189, 248, 0.45);
                border-radius: 18px;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(30)
        shadow.setXOffset(0)
        shadow.setYOffset(6)
        shadow.setColor(QColor(0, 0, 0, 190))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(8)

        badge = QLabel("ЗАПУСК ГРАФІЧНОГО РУШІЯ")
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet("font-size: 11px; font-weight: 800; color: #38bdf8; letter-spacing: 1.6px; border: none;")
        layout.addWidget(badge)

        ver_lbl = QLabel(version_label)
        ver_lbl.setAlignment(Qt.AlignCenter)
        ver_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #ffffff; border: none;")
        layout.addWidget(ver_lbl)

        anim_row = QHBoxLayout()
        anim_row.addStretch()
        self.anim_widget = EngineAnimationWidget(self)
        anim_row.addWidget(self.anim_widget)
        anim_row.addStretch()
        layout.addLayout(anim_row)

        self.status_lbl = QLabel("Підготовка JVM та OpenGL / LWJGL...")
        self.status_lbl.setAlignment(Qt.AlignCenter)
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("font-size: 12px; color: #cbd5e1; border: none;")
        layout.addWidget(self.status_lbl)

        self.pbar = QProgressBar()
        self.pbar.setRange(0, 0)
        self.pbar.setTextVisible(False)
        self.pbar.setFixedHeight(8)
        self.pbar.setStyleSheet(
            """
            QProgressBar {
                background-color: #090d16;
                border: 1px solid rgba(56, 189, 248, 0.25);
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10b981, stop:1 #38bdf8);
                border-radius: 4px;
            }
            """
        )
        layout.addWidget(self.pbar)

    def update_status(self, text: str):
        self.status_lbl.setText(text)

    def update_progress(self, value: int, maximum: int):
        if maximum > 0 and value > 0:
            self.pbar.setRange(0, maximum)
            self.pbar.setValue(value)

    def closeEvent(self, event):
        self.anim_widget.stop_animation()
        super().closeEvent(event)


class VersionInputDialog(QDialog):
    """Темне модальне вікно для перейменування версії або підтвердження дії."""

    def __init__(self, parent: QWidget, title: str, subtitle: str, current_text: str = "", confirm_only: bool = False):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setStyleSheet(DIALOG_STYLESHEET)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        box = QFrame()
        box.setObjectName("DialogBox")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setXOffset(0)
        shadow.setYOffset(6)
        shadow.setColor(QColor(0, 0, 0, 175))
        box.setGraphicsEffect(shadow)
        outer.addWidget(box)

        layout = QVBoxLayout(box)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("DialogTitle")
        layout.addWidget(title_lbl)

        sub_lbl = QLabel(subtitle)
        sub_lbl.setObjectName("DialogMessage")
        sub_lbl.setWordWrap(True)
        layout.addWidget(sub_lbl)

        self.input_field = None
        if not confirm_only:
            self.input_field = QLineEdit(current_text)
            self.input_field.setPlaceholderText("Наприклад: Збірка з шейдерами 1.20.4...")
            self.input_field.setStyleSheet(
                "background-color: #090d16; border: 1px solid #38bdf8; border-radius: 9px; "
                "padding: 9px 12px; color: #ffffff; font-size: 13px;"
            )
            self.input_field.returnPressed.connect(self.accept)
            layout.addWidget(self.input_field)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Скасувати")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "background-color: #1e293b; color: #cbd5e1; border: 1px solid #334155; "
            "border-radius: 9px; padding: 8px 18px; font-weight: 600;"
        )
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        ok_btn = QPushButton("Видалити" if confirm_only else "Зберегти")
        ok_btn.setCursor(Qt.PointingHandCursor)
        if confirm_only:
            ok_btn.setStyleSheet(
                "background-color: #ef4444; color: #ffffff; border: none; "
                "border-radius: 9px; padding: 8px 20px; font-weight: 700;"
            )
        else:
            ok_btn.setObjectName("DialogOkBtn")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)

        layout.addLayout(btn_row)


class ClickableFrame(QFrame):
    clicked = pyqtSignal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class CollapsibleSidebar(QFrame):
    def __init__(self, collapsed_width: int = 64, expanded_width: int = 210, parent=None):
        super().__init__(parent)
        self.collapsed_width = collapsed_width
        self.expanded_width = expanded_width
        self._items = []
        self._version_items = []
        self._expanded = False

        self.setMinimumWidth(collapsed_width)
        self.setMaximumWidth(collapsed_width)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)

        self._min_width_animation = QPropertyAnimation(self, b"minimumWidth", self)
        self._max_width_animation = QPropertyAnimation(self, b"maximumWidth", self)
        for animation in (self._min_width_animation, self._max_width_animation):
            animation.setDuration(180)
            animation.setEasingCurve(QEasingCurve.OutCubic)
        self._max_width_animation.finished.connect(self._finish_collapse)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self._collapse)

    def register_button(self, button: QPushButton, icon_text: str, full_text: str):
        button.setProperty("sidebarExpanded", False)
        button.setText(icon_text)
        button.setToolTip(full_text)
        self._items.append((button, icon_text, full_text))

    def register_version_button(
        self,
        button: QPushButton,
        icon_text: str,
        full_text: str,
        has_icon: bool,
    ):
        self._version_items.append((button, icon_text, full_text, has_icon))
        self._set_version_button_expanded(button, icon_text, full_text, has_icon, self._expanded)

    def clear_version_buttons(self):
        self._version_items.clear()

    def enterEvent(self, event):
        self._collapse_timer.stop()
        self._expand()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._collapse_timer.start(120)
        super().leaveEvent(event)

    def _set_buttons_expanded(self, expanded: bool):
        for button, icon_text, full_text in self._items:
            button.setText(f"{icon_text}   {full_text}" if expanded else icon_text)
            button.setToolTip("" if expanded else full_text)
            button.setProperty("sidebarExpanded", expanded)
            button.style().unpolish(button)
            button.style().polish(button)
        for button, icon_text, full_text, has_icon in self._version_items:
            self._set_version_button_expanded(button, icon_text, full_text, has_icon, expanded)

    @staticmethod
    def _set_version_button_expanded(
        button: QPushButton,
        icon_text: str,
        full_text: str,
        has_icon: bool,
        expanded: bool,
    ):
        if expanded:
            button.setText(f"{icon_text}  {full_text}" if icon_text else full_text)
            button.setToolTip("")
        else:
            button.setText("" if has_icon else icon_text)
            button.setToolTip(full_text)
        button.setProperty("sidebarExpanded", expanded)
        button.style().unpolish(button)
        button.style().polish(button)

    def _animate_width(self, target_width: int):
        current_width = self.width()
        for animation in (self._min_width_animation, self._max_width_animation):
            animation.stop()
            animation.setStartValue(current_width)
            animation.setEndValue(target_width)
            animation.start()

    def _expand(self):
        if self._expanded:
            return
        self._expanded = True
        self._set_buttons_expanded(True)
        self._animate_width(self.expanded_width)

    def _collapse(self):
        if self._expanded:
            self._expanded = False
            self._animate_width(self.collapsed_width)

    def _finish_collapse(self):
        if not self._expanded:
            self._set_buttons_expanded(False)


class AddProfileDialog(QDialog):
    def __init__(self, parent=None, offline_limit_reached: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Новий профіль")
        self.setFixedSize(400, 365 if offline_limit_reached else 315)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #0b1120;
                color: #f8fafc;
            }
            QLabel { color: #cbd5e1; }
            QLineEdit {
                background-color: #090d16;
                border: 1px solid rgba(56, 189, 248, 0.35);
                border-radius: 10px;
                padding: 10px 12px;
                color: #ffffff;
                font-size: 14px;
            }
            QLineEdit:focus { border: 1px solid #38bdf8; }
            """
        )
        self.picked_skin_path = ""
        self.result_mode = None
        self.skin_model = "classic"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        title = QLabel("Додати акаунт")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #f8fafc;")
        layout.addWidget(title)

        ms_btn = QPushButton("Увійти через Microsoft")
        ms_btn.setObjectName("MsLoginBtn")
        ms_btn.setMinimumHeight(40)
        ms_btn.setCursor(Qt.PointingHandCursor)
        ms_btn.clicked.connect(self._choose_ms)
        layout.addWidget(ms_btn)

        sep = QLabel("— або створіть офлайн-профіль —")
        sep.setAlignment(Qt.AlignCenter)
        sep.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(sep)

        self.nick_input = QLineEdit()
        self.nick_input.setPlaceholderText("Введіть нікнейм...")
        self.nick_input.returnPressed.connect(self._choose_offline)
        layout.addWidget(self.nick_input)

        model_row = QHBoxLayout()
        model_row.setSpacing(8)

        model_lbl = QLabel("Модель рук:")
        model_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        model_row.addWidget(model_lbl)

        self.classic_btn = QPushButton("Classic (4px)")
        self.slim_btn = QPushButton("Slim (3px)")
        for button, mode in (
            (self.classic_btn, "classic"),
            (self.slim_btn, "slim"),
        ):
            button.setCheckable(True)
            button.setMinimumHeight(32)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(
                """
                QPushButton {
                    background-color: #090d16;
                    border: 1px solid rgba(148, 163, 184, 0.3);
                    border-radius: 8px;
                    color: #cbd5e1;
                    font-size: 12px;
                    font-weight: 600;
                    padding: 0 10px;
                }
                QPushButton:checked {
                    background-color: rgba(14, 165, 233, 0.22);
                    border: 1px solid #38bdf8;
                    color: #ffffff;
                }
                """
            )
            button.clicked.connect(
                lambda checked, selected=mode: self._set_skin_model(selected)
                if checked
                else self._set_skin_model(self.skin_model)
            )
            model_row.addWidget(button, stretch=1)

        self.classic_btn.setChecked(True)
        layout.addLayout(model_row)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(10)

        self.skin_btn = QPushButton("🖼 Скін (.png)")
        self.skin_btn.setObjectName("SecondaryBtn")
        self.skin_btn.setMinimumHeight(38)
        self.skin_btn.setCursor(Qt.PointingHandCursor)
        self.skin_btn.clicked.connect(self._pick_skin)
        bottom_row.addWidget(self.skin_btn, stretch=1)

        create_btn = QPushButton("+ Створити")
        create_btn.setMinimumHeight(38)
        create_btn.setCursor(Qt.PointingHandCursor)
        create_btn.setStyleSheet(
            "background-color: #0ea5e9; color: #ffffff; font-weight: 700; "
            "border-radius: 9px; border: none; padding: 0 18px;"
        )
        create_btn.clicked.connect(self._choose_offline)
        bottom_row.addWidget(create_btn, stretch=1)
        layout.addLayout(bottom_row)

        if offline_limit_reached:
            limit_lbl = QLabel(
                f"Досягнуто ліміт: максимум {MAX_OFFLINE_ACCOUNTS} офлайн-акаунти.\n"
                "Видаліть один із наявних, щоб створити новий."
            )
            limit_lbl.setAlignment(Qt.AlignCenter)
            limit_lbl.setWordWrap(True)
            limit_lbl.setStyleSheet(
                "color: #fbbf24; background-color: rgba(251, 191, 36, 0.12); "
                "border: 1px solid rgba(251, 191, 36, 0.35); border-radius: 8px; "
                "padding: 8px; font-size: 11px; font-weight: 600;"
            )
            layout.addWidget(limit_lbl)

            self.nick_input.setEnabled(False)
            self.skin_btn.setEnabled(False)
            self.classic_btn.setEnabled(False)
            self.slim_btn.setEnabled(False)
            create_btn.setEnabled(False)
            create_btn.setStyleSheet(
                "background-color: #1e293b; color: #64748b; font-weight: 700; "
                "border-radius: 9px; border: none; padding: 0 18px;"
            )

    def _set_skin_model(self, mode: str):
        self.skin_model = mode
        self.classic_btn.setChecked(mode == "classic")
        self.slim_btn.setChecked(mode == "slim")

    def _pick_skin(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Оберіть скін", "", "PNG зображення (*.png)"
        )
        if path:
            self.picked_skin_path = path
            self.skin_btn.setText("✓ Скін обрано")

    def _choose_ms(self):
        self.result_mode = "microsoft"
        self.accept()

    def _choose_offline(self):
        if not self.nick_input.text().strip():
            self.nick_input.setFocus()
            return
        self.result_mode = "offline"
        self.accept()


class AddVersionDialog(QDialog):
    def __init__(self, mc_versions: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Додати версію гри")
        self.setFixedWidth(500)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setStyleSheet(
            """
            QDialog { background-color: #0b1120; color: #f8fafc; }
            QLabel { color: #cbd5e1; font-size: 12px; font-weight: 600; }
            QComboBox, QLineEdit {
                background-color: #090d16;
                border: 1px solid rgba(56, 189, 248, 0.35);
                border-radius: 10px;
                padding: 9px 12px;
                color: #ffffff;
                font-size: 13px;
                font-weight: 700;
            }
            QComboBox:focus, QLineEdit:focus { border: 1px solid #38bdf8; }
            QComboBox::drop-down { border: none; width: 26px; }
            QComboBox QAbstractItemView {
                background-color: #0f172a;
                color: #f8fafc;
                selection-background-color: #0ea5e9;
                border: 1px solid rgba(56, 189, 248, 0.35);
            }
            """
        )

        self.selected_version = ""
        self.selected_loader = "vanilla"
        self.selected_loader_version = ""
        self.custom_name = ""
        self._loader_workers = []
        self._loader_versions_request = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        title = QLabel("Встановити версію Minecraft")
        title.setStyleSheet("font-size: 19px; font-weight: 800; color: #f8fafc;")
        layout.addWidget(title)

        layout.addWidget(QLabel("Версія гри:"))
        self.version_combo = QComboBox()
        self.version_combo.addItems(
            mc_versions or ["1.21.4", "1.21.1", "1.20.4", "1.20.1", "1.19.2", "1.16.5"]
        )
        self.version_combo.currentIndexChanged.connect(self._on_mc_version_changed)
        layout.addWidget(self.version_combo)

        layout.addWidget(QLabel("Модлоадер:"))
        loader_row = QHBoxLayout()
        loader_row.setSpacing(6)
        self.loader_buttons = {}
        self.loader_button_group = QButtonGroup(self)
        self.loader_button_group.setExclusive(True)
        for loader_id, label in (
            ("vanilla", "Vanilla"),
            ("fabric", "Fabric"),
            ("forge", "Forge"),
            ("quilt", "Quilt"),
        ):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setMinimumHeight(36)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(
                """
                QPushButton {
                    background-color: #090d16;
                    border: 1px solid rgba(148, 163, 184, 0.25);
                    border-radius: 8px;
                    color: #94a3b8;
                    font-size: 12px;
                    font-weight: 700;
                    padding: 0 8px;
                }
                QPushButton:hover {
                    border: 1px solid rgba(56, 189, 248, 0.6);
                    color: #f8fafc;
                }
                QPushButton:checked {
                    background-color: rgba(14, 165, 233, 0.22);
                    border: 1px solid #38bdf8;
                    color: #ffffff;
                }
                """
            )
            button.clicked.connect(
                lambda checked, key=loader_id:
                self._set_loader(key) if checked else None
            )
            loader_row.addWidget(button, stretch=1)
            self.loader_buttons[loader_id] = button
            self.loader_button_group.addButton(button)
        layout.addLayout(loader_row)

        self.loader_version_box = QWidget()
        loader_version_layout = QVBoxLayout(self.loader_version_box)
        loader_version_layout.setContentsMargins(0, 0, 0, 0)
        loader_version_layout.setSpacing(6)
        self.loader_version_label = QLabel("Версія модлоадера:")
        loader_version_layout.addWidget(self.loader_version_label)

        self.loader_version_combo = QComboBox()
        loader_version_layout.addWidget(self.loader_version_combo)
        self.loader_version_status = QLabel("")
        self.loader_version_status.setWordWrap(True)
        self.loader_version_status.setStyleSheet("color: #fbbf24; font-size: 11px;")
        loader_version_layout.addWidget(self.loader_version_status)
        self.loader_version_box.setVisible(False)
        layout.addWidget(self.loader_version_box)

        layout.addWidget(QLabel("Назва профілю:"))
        self.name_input = QLineEdit()
        layout.addWidget(self.name_input)

        button_row = QHBoxLayout()
        button_row.setSpacing(10)

        cancel_button = QPushButton("Скасувати")
        cancel_button.setMinimumHeight(38)
        cancel_button.setCursor(Qt.PointingHandCursor)
        cancel_button.setStyleSheet(
            "background-color: #1e293b; color: #e2e8f0; "
            "border: 1px solid rgba(148, 163, 184, 0.25); "
            "border-radius: 10px; font-weight: 700; font-size: 13px;"
        )
        cancel_button.clicked.connect(self.reject)
        button_row.addWidget(cancel_button, stretch=1)

        self.install_button = QPushButton("Встановити")
        self.install_button.setMinimumHeight(40)
        self.install_button.setCursor(Qt.PointingHandCursor)
        self.install_button.setStyleSheet(
            """
            QPushButton {
                background-color: #0ea5e9;
                color: #ffffff;
                border-radius: 10px;
                border: none;
                font-weight: 800;
                font-size: 13px;
            }
            QPushButton:hover { background-color: #38bdf8; }
            QPushButton:disabled { background-color: #1e293b; color: #64748b; }
            """
        )
        self.install_button.clicked.connect(self._confirm)
        button_row.addWidget(self.install_button, stretch=1)
        layout.addLayout(button_row)

        self.loader_buttons["vanilla"].setChecked(True)
        self._update_name_placeholder()

    def _confirm(self):
        self.selected_version = self.version_combo.currentText().strip()
        self.selected_loader_version = ""
        if self.selected_loader != "vanilla":
            self.selected_loader_version = self.loader_version_combo.currentData() or ""
        self.custom_name = self.name_input.text().strip()
        self.accept()

    def _set_loader(self, loader_key: str):
        self.selected_loader = loader_key
        self.loader_buttons[loader_key].setChecked(True)
        self._update_name_placeholder()

        is_vanilla = loader_key == "vanilla"
        self.loader_version_box.setVisible(not is_vanilla)
        self.install_button.setEnabled(True)
        if not is_vanilla:
            loader_name = self.loader_buttons[loader_key].text()
            self.loader_version_label.setText(f"Версія {loader_name}:")
            self._load_loader_versions()
        self.adjustSize()

    def _on_mc_version_changed(self, index: int):
        if index < 0:
            return
        self._update_name_placeholder()
        if self.selected_loader != "vanilla":
            self._load_loader_versions()

    def _update_name_placeholder(self):
        mc_version = self.version_combo.currentText().strip()
        loader_name = self.loader_buttons[self.selected_loader].text()
        self.name_input.setPlaceholderText(
            f"Напр.: {loader_name} {mc_version} (необов'язково)"
        )

    def _load_loader_versions(self):
        mc_version = self.version_combo.currentText().strip()
        if not mc_version:
            return

        self._loader_versions_request += 1
        request_id = self._loader_versions_request
        self.loader_version_combo.clear()
        self.loader_version_combo.addItem("Завантаження...")
        self.loader_version_combo.setEnabled(False)
        self.loader_version_status.setText("")
        self.install_button.setEnabled(False)

        worker = LoaderVersionOptionsWorker(self.selected_loader, mc_version, self)
        self._loader_workers.append(worker)
        worker.versions_loaded.connect(
            lambda loader, loaded_mc, versions, error:
            self._on_loader_versions_loaded(
                request_id, loader, loaded_mc, versions, error
            )
        )
        worker.finished.connect(lambda current_worker=worker: self._forget_loader_worker(current_worker))
        worker.start()

    def _on_loader_versions_loaded(
        self,
        request_id: int,
        loader: str,
        mc_version: str,
        versions: list,
        error: str,
    ):
        if (
            request_id != self._loader_versions_request
            or loader != self.selected_loader
            or mc_version != self.version_combo.currentText().strip()
        ):
            return

        self.loader_version_combo.clear()
        if versions:
            for version in versions:
                # Forge installer expects the full "<minecraft>-<forge>" version ID.
                display = version
                if loader == "forge":
                    prefix = f"{mc_version}-"
                    display = version.removeprefix(prefix)
                self.loader_version_combo.addItem(display, userData=version)
            self.loader_version_combo.setEnabled(True)
            self.loader_version_status.setText("")
        else:
            automatic_label = (
                "Автоматично (рекомендована)"
                if loader == "forge"
                else "Автоматично (остання)"
            )
            self.loader_version_combo.addItem(automatic_label, userData="")
            self.loader_version_combo.setEnabled(False)
            self.loader_version_status.setText(error)

        self.install_button.setEnabled(True)

    def _forget_loader_worker(self, worker: LoaderVersionOptionsWorker):
        if worker in self._loader_workers:
            self._loader_workers.remove(worker)

    def closeEvent(self, event):
        for worker in self._loader_workers:
            if worker.isRunning():
                worker.wait(9000)
        super().closeEvent(event)


class LauncherWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Minecraft Launcher")
        app_icon = get_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)

        self.resize(1120, 680)
        self.setMinimumSize(1000, 620)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self._drag_pos = QPoint()
        self._is_maximized = False
        self._was_maximized_before_game = None
        self.config = load_config()
        self.config.setdefault("version_aliases", {})
        self.launch_worker = None
        self.splash_window = None
        self._is_game_running = False
        self.skin_worker = None
        self.loader_worker = None
        self.loader_versions_worker = None
        self.server_ping_worker = None
        self.modrinth_search_worker = None
        self.modrinth_install_worker = None
        self.modrinth_icon_worker = None
        self.ms_login_worker = None
        self.update_check_worker = None
        self.update_download_worker = None
        self._available_update_info = None
        self._manual_update_check = False
        self._current_skin_image = QImage()
        self._profile_skin_workers = {}
        self._profile_skin_images = {}
        self._account_avatar_labels = {}
        self._catalog_icon_labels = {}
        self._icon_bytes_cache = {}
        self._server_row_widgets = {}
        self.installed_versions = set()
        self.available_mc_versions = []
        self._sidebar_version_buttons = {}
        self._pending_version_alias = ""
        self._catalog_mode = "modpack"

        self._init_ui()
        self._setup_tray_icon()
        self._sync_accounts_ui()
        self._load_versions()
        self._refresh_skin_preview()
        self._refresh_servers_list()
        self._fetch_loader_builds_for_mc(self.loader_mc_version_combo.currentText())
        self._search_modrinth_catalog()
        self._check_for_launcher_updates()

    @staticmethod
    def _get_initial(name: str) -> str:
        clean = name.strip()
        return clean[0].upper() if clean else "P"

    def _add_glow(self, widget: QWidget, color_hex: str = "#0ea5e9", blur: int = 28):
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(blur)
        shadow.setXOffset(0)
        shadow.setYOffset(4)
        c = QColor(color_hex)
        c.setAlpha(95)
        shadow.setColor(c)
        widget.setGraphicsEffect(shadow)

    def _init_ui(self):
        self.outer_shell = QWidget()
        self.outer_shell_layout = QVBoxLayout(self.outer_shell)
        self.outer_shell_layout.setContentsMargins(10, 10, 10, 10)
        self.setCentralWidget(self.outer_shell)

        self.root_frame = QFrame()
        self.root_frame.setObjectName("RootFrame")
        self.outer_shell_layout.addWidget(self.root_frame)

        main_vbox = QVBoxLayout(self.root_frame)
        main_vbox.setContentsMargins(0, 0, 0, 0)
        main_vbox.setSpacing(0)

        # === КАСТОМНИЙ ВЕРХНІЙ ЗАГОЛОВОК ===
        self.title_bar = QFrame()
        self.title_bar.setObjectName("TitleBar")
        self.title_bar.setFixedHeight(44)
        tb_layout = QHBoxLayout(self.title_bar)
        tb_layout.setContentsMargins(18, 0, 12, 0)

        app_badge = QLabel("◆  MINECRAFT LAUNCHER")
        app_badge.setStyleSheet("font-size: 12px; font-weight: 800; color: #38bdf8; letter-spacing: 1.5px;")
        tb_layout.addWidget(app_badge)
        tb_layout.addStretch()

        self.profile_box = ClickableFrame()
        self.profile_box.setObjectName("TopProfileBox")
        self.profile_box.setFixedHeight(30)
        self.profile_box.setCursor(Qt.PointingHandCursor)
        self.profile_box.setToolTip("Профілі та 3D-скін")
        self.profile_box.setStyleSheet(
            """
            QFrame#TopProfileBox {
                background-color: rgba(15, 22, 36, 0.85);
                border: 1px solid rgba(56, 189, 248, 0.35);
                border-radius: 0px;
            }
            QFrame#TopProfileBox:hover {
                background-color: rgba(30, 41, 59, 0.95);
                border: 1px solid #38bdf8;
            }
            """
        )
        self.profile_box.clicked.connect(lambda: self._switch_page(4))

        p_layout = QHBoxLayout(self.profile_box)
        p_layout.setContentsMargins(4, 3, 10, 3)
        p_layout.setSpacing(6)

        self.avatar_badge = QPushButton(self._get_initial(self.config.get("username", "P")))
        self.avatar_badge.setFixedSize(22, 22)
        self.avatar_badge.setCursor(Qt.PointingHandCursor)
        self.avatar_badge.setToolTip("Відкрити профілі")
        self.avatar_badge.setStyleSheet(
            "border-radius: 0px; background-color: #0284c7; color: #fff; "
            "font-size: 11px; font-weight: 800; border: none;"
        )
        self.avatar_badge.clicked.connect(lambda: self._switch_page(4))
        p_layout.addWidget(self.avatar_badge)

        self.side_status_dot = QLabel("●")
        self.side_status_dot.setStyleSheet(
            "color: #38bdf8; font-size: 9px; border: none; background: transparent;"
        )
        p_layout.addWidget(self.side_status_dot)

        self.side_nick_label = QLabel(self.config.get("username", "Player"))
        self.side_nick_label.setMaximumWidth(150)
        self.side_nick_label.setStyleSheet(
            "color: #f8fafc; font-size: 12px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        p_layout.addWidget(self.side_nick_label)

        tb_layout.addWidget(self.profile_box)
        tb_layout.addSpacing(8)

        min_btn = QPushButton("—")
        min_btn.setObjectName("WinCtrlBtn")
        min_btn.setToolTip("Згорнути")
        min_btn.setCursor(Qt.PointingHandCursor)
        min_btn.clicked.connect(self.showMinimized)
        tb_layout.addWidget(min_btn)

        self.max_btn = QPushButton("□")
        self.max_btn.setObjectName("WinCtrlBtn")
        self.max_btn.setToolTip("На весь екран")
        self.max_btn.setCursor(Qt.PointingHandCursor)
        self.max_btn.clicked.connect(self._toggle_maximize)
        tb_layout.addWidget(self.max_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("WinCloseBtn")
        close_btn.setToolTip("Закрити")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        tb_layout.addWidget(close_btn)

        main_vbox.addWidget(self.title_bar)

        # === ТІЛО ВІКНА ===
        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.sidebar = CollapsibleSidebar(collapsed_width=64, expanded_width=210)
        self.sidebar.setObjectName("Sidebar")
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(8, 14, 8, 14)
        side_layout.setSpacing(8)

        self.nav_buttons = []
        nav_items = [
            ("▶", "Головна"),
            ("📦", "Мої версії"),
            ("🧩", "Моди та збірки"),
            ("⚙", "Налаштування"),
        ]
        for idx, (icon_text, title) in enumerate(nav_items):
            btn = QPushButton()
            btn.setObjectName("NavBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setProperty("active", idx == 0)
            btn.setMinimumHeight(42)
            btn.clicked.connect(lambda _, i=idx: self._switch_page(i))
            self.sidebar.register_button(btn, icon_text, title)
            side_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(
            "background-color: rgba(148, 163, 184, 0.22); border: none; margin: 6px 4px;"
        )
        side_layout.addWidget(divider)

        versions_scroll = QScrollArea()
        versions_scroll.setWidgetResizable(True)
        versions_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        versions_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        versions_scroll.setFrameShape(QFrame.NoFrame)
        versions_scroll.setStyleSheet("background: transparent; border: none;")

        versions_wrap = QWidget()
        versions_wrap.setStyleSheet("background: transparent;")
        self.side_versions_layout = QVBoxLayout(versions_wrap)
        self.side_versions_layout.setContentsMargins(0, 2, 0, 2)
        self.side_versions_layout.setSpacing(6)
        self.side_versions_layout.setAlignment(Qt.AlignTop)
        versions_scroll.setWidget(versions_wrap)
        side_layout.addWidget(versions_scroll, stretch=1)

        self.sidebar_add_version_btn = QPushButton()
        self.sidebar_add_version_btn.setObjectName("SidebarAddVersionBtn")
        self.sidebar_add_version_btn.setMinimumHeight(40)
        self.sidebar_add_version_btn.setCursor(Qt.PointingHandCursor)
        self.sidebar_add_version_btn.clicked.connect(self._open_add_version_dialog)
        self.sidebar.register_button(self.sidebar_add_version_btn, "+", "Додати версію")
        side_layout.addWidget(self.sidebar_add_version_btn)

        side_layout.addStretch()

        folder_btn = QPushButton()
        folder_btn.setObjectName("SecondaryBtn")
        folder_btn.setMinimumHeight(38)
        folder_btn.setCursor(Qt.PointingHandCursor)
        folder_btn.clicked.connect(self._open_game_folder)
        self.sidebar.register_button(folder_btn, "📁", "Відкрити папку гри")
        side_layout.addWidget(folder_btn)

        body_layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        body_layout.addWidget(self.stack)

        self.stack.addWidget(self._build_play_page())            # 0 - Головна
        self.stack.addWidget(self._build_versions_page())        # 1 - Мої версії
        self.stack.addWidget(self._build_unified_mods_page())    # 2 - Моди та збірки
        self.stack.addWidget(self._build_settings_page())        # 3 - Налаштування
        self.stack.addWidget(self._build_profiles_page())        # 4 - Профілі
        self.stack.addWidget(self._build_version_workspace_page())  # 5 - Версія

        main_vbox.addLayout(body_layout)

    # === ПОВНОЕКРАННИЙ РЕЖИМ ТА ПЕРЕТЯГУВАННЯ ===

    def _toggle_maximize(self):
        self._set_maximized_state(not self._is_maximized)

    def _set_maximized_state(self, maximized: bool):
        self._is_maximized = maximized
        if maximized:
            self.outer_shell_layout.setContentsMargins(0, 0, 0, 0)
            self.max_btn.setText("❐")
            self.max_btn.setToolTip("Відновити розмір")
            self.showMaximized()
        else:
            self.outer_shell_layout.setContentsMargins(10, 10, 10, 10)
            self.max_btn.setText("□")
            self.max_btn.setToolTip("На весь екран")
            self.showNormal()

        for widget in (self.root_frame, self.title_bar, self.sidebar):
            widget.setProperty("windowMaximized", maximized)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and event.pos().y() <= 54:
            self._toggle_maximize()
            event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.pos().y() <= 54 and not self._is_maximized:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and not self._drag_pos.isNull() and not self._is_maximized:
            self.move(event.globalPos() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = QPoint()

    # === 0. ГОЛОВНА СТОРІНКА ===

    def _build_play_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        outer_layout = QVBoxLayout(page)
        outer_layout.setContentsMargins(26, 22, 26, 24)
        outer_layout.setSpacing(16)

        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        servers_card = QFrame()
        servers_card.setObjectName("GlassCard")
        srv_card_layout = QVBoxLayout(servers_card)
        srv_card_layout.setContentsMargins(18, 14, 18, 14)
        srv_card_layout.setSpacing(10)

        srv_header = QHBoxLayout()
        srv_title = QLabel("🌐  СПИСОК СЕРВЕРІВ")
        srv_title.setStyleSheet("font-size: 11px; font-weight: 800; color: #38bdf8; letter-spacing: 1px;")
        srv_header.addWidget(srv_title)

        self.servers_source_lbl = QLabel("")
        self.servers_source_lbl.setObjectName("Hint")
        srv_header.addWidget(self.servers_source_lbl)
        srv_header.addStretch()

        add_srv_btn = QPushButton("+ Додати сервер")
        add_srv_btn.setObjectName("InstallBtn")
        add_srv_btn.setCursor(Qt.PointingHandCursor)
        add_srv_btn.setStyleSheet("padding: 5px 12px; font-size: 11px; border-radius: 8px;")
        add_srv_btn.clicked.connect(self._on_add_server_clicked)
        srv_header.addWidget(add_srv_btn)

        refresh_srv_btn = QPushButton("↻ Оновити")
        refresh_srv_btn.setObjectName("SecondaryBtn")
        refresh_srv_btn.setCursor(Qt.PointingHandCursor)
        refresh_srv_btn.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        refresh_srv_btn.clicked.connect(self._refresh_servers_list)
        srv_header.addWidget(refresh_srv_btn)

        srv_card_layout.addLayout(srv_header)

        srv_scroll = QScrollArea()
        srv_scroll.setWidgetResizable(True)
        srv_scroll_content = QWidget()
        srv_scroll_content.setObjectName("ScrollContent")
        self.servers_list_layout = QVBoxLayout(srv_scroll_content)
        self.servers_list_layout.setContentsMargins(0, 0, 4, 0)
        self.servers_list_layout.setSpacing(8)
        srv_scroll.setWidget(srv_scroll_content)

        srv_card_layout.addWidget(srv_scroll, stretch=1)
        left_col.addWidget(servers_card, stretch=1)

        outer_layout.addLayout(left_col, stretch=1)

        return page

    def _build_version_workspace_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 22, 26, 24)
        layout.setSpacing(14)

        header = QFrame()
        header.setObjectName("GlassCard")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 12, 16, 12)
        header_layout.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        heading = QLabel("АКТИВНА ВЕРСІЯ")
        heading.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #38bdf8; "
            "letter-spacing: 0.8px; border: none; background: transparent;"
        )
        title_col.addWidget(heading)

        self.ws_ver_title = QLabel()
        self.ws_ver_title.setStyleSheet(
            "font-size: 18px; font-weight: 800; color: #f8fafc; "
            "border: none; background: transparent;"
        )
        title_col.addWidget(self.ws_ver_title)
        header_layout.addLayout(title_col, stretch=1)

        open_version_dir_btn = QPushButton("📁 Відкрити папку")
        open_version_dir_btn.setObjectName("SecondaryBtn")
        open_version_dir_btn.setCursor(Qt.PointingHandCursor)
        open_version_dir_btn.setMinimumHeight(42)
        open_version_dir_btn.clicked.connect(
            lambda: self._open_active_version_subfolder("")
        )
        header_layout.addWidget(open_version_dir_btn)

        self.play_btn = QPushButton("▶  ГРАТИ")
        self.play_btn.setObjectName("PlayBtn")
        self.play_btn.setMinimumSize(205, 56)
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.clicked.connect(self._on_play_or_stop_clicked)
        self._add_glow(self.play_btn, "#10b981", blur=30)
        header_layout.addWidget(self.play_btn)
        layout.addWidget(header)

        status_row = QHBoxLayout()
        self.status_label = QLabel("Система готова до запуску")
        self.status_label.setStyleSheet(
            "color: #94a3b8; font-size: 13px; font-weight: 500;"
        )
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        self.percent_label = QLabel("")
        self.percent_label.setStyleSheet(
            "color: #38bdf8; font-weight: 800; font-size: 13px;"
        )
        status_row.addWidget(self.percent_label)
        layout.addLayout(status_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)

        self.ws_tabs = QTabWidget()
        self.ws_tabs.setDocumentMode(True)
        self.ws_tabs.tabBar().setExpanding(True)
        self.ws_tabs.setStyleSheet(
            """
            QTabWidget::pane {
                background-color: rgba(15, 22, 36, 0.72);
                border: 1px solid rgba(148, 163, 184, 0.18);
                border-radius: 12px;
                top: -1px;
            }
            QTabBar::tab {
                background-color: rgba(15, 22, 36, 0.55);
                color: #94a3b8;
                padding: 10px 8px;
                margin: 0px;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                font-weight: 700;
                font-size: 13px;
                text-align: center;
            }
            QTabBar::tab:selected {
                background-color: rgba(14, 165, 233, 0.2);
                color: #38bdf8;
                border: 1px solid rgba(56, 189, 248, 0.45);
                border-bottom: none;
            }
            QTabBar::tab:hover:!selected {
                color: #f8fafc;
            }
            """
        )

        self.ws_folder_lists = {}
        folders = [
            ("🧩 Моди", "mods"),
            ("🎨 Ресурспаки", "resourcepacks"),
            ("✨ Шейдери", "shaderpacks"),
            ("📸 Скріншоти", "screenshots"),
        ]
        view_modes = self.config.get("ws_view_modes")
        if not isinstance(view_modes, dict):
            view_modes = {}
            self.config["ws_view_modes"] = view_modes
        if "screenshots" not in view_modes:
            view_modes["screenshots"] = self.config.get(
                "screenshots_view_mode",
                "grid",
            )
        self.ws_view_buttons = {}
        for tab_title, folder_name in folders:
            tab = QWidget()
            tab_layout = QVBoxLayout(tab)
            tab_layout.setContentsMargins(14, 14, 14, 14)
            tab_layout.setSpacing(10)

            toolbar = QHBoxLayout()
            folder_label = QLabel(f"Вміст папки: {folder_name}")
            folder_label.setObjectName("Hint")
            toolbar.addWidget(folder_label, stretch=1)
            if folder_name == "mods":
                self.mods_count_label = QLabel(
                    "Увімкнено: 0  •  Вимкнено: 0  •  Всього: 0"
                )
                self.mods_count_label.setStyleSheet(
                    "color: #38bdf8; background-color: rgba(14, 165, 233, 0.14); "
                    "border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 6px; "
                    "padding: 4px 10px; font-size: 11px; font-weight: 700;"
                )
                toolbar.addWidget(self.mods_count_label)

            default_mode = "grid" if folder_name == "screenshots" else "list"
            current_mode = view_modes.get(folder_name, default_mode)
            if current_mode not in ("list", "grid", "large"):
                current_mode = default_mode
                view_modes[folder_name] = current_mode

            view_row = QHBoxLayout()
            view_row.setSpacing(4)
            self.ws_view_buttons[folder_name] = {}
            for mode_key, mode_label in (
                ("list", "☰ Список"),
                ("grid", "▦ Сітка"),
                ("large", "▣ Великі"),
            ):
                view_button = QPushButton(mode_label)
                view_button.setCheckable(True)
                view_button.setChecked(mode_key == current_mode)
                view_button.setCursor(Qt.PointingHandCursor)
                view_button.setStyleSheet(
                    """
                    QPushButton {
                        background-color: #0f172a;
                        color: #94a3b8;
                        border: 1px solid rgba(148, 163, 184, 0.2);
                        border-radius: 6px;
                        padding: 5px 10px;
                        font-size: 11px;
                        font-weight: 700;
                    }
                    QPushButton:hover {
                        color: #f8fafc;
                        border: 1px solid rgba(56, 189, 248, 0.45);
                    }
                    QPushButton:checked {
                        background-color: rgba(14, 165, 233, 0.22);
                        color: #38bdf8;
                        border: 1px solid #38bdf8;
                    }
                    """
                )
                view_button.clicked.connect(
                    lambda checked, folder=folder_name, mode=mode_key:
                    self._set_folder_view_mode(folder, mode) if checked else None
                )
                view_row.addWidget(view_button)
                self.ws_view_buttons[folder_name][mode_key] = view_button
            toolbar.addLayout(view_row)
            toolbar.addSpacing(8)

            refresh_btn = QPushButton("↻ Оновити")
            refresh_btn.setObjectName("SecondaryBtn")
            refresh_btn.setCursor(Qt.PointingHandCursor)
            refresh_btn.clicked.connect(self.refresh_version_workspace)
            toolbar.addWidget(refresh_btn)

            open_folder_btn = QPushButton(f"📂 Відкрити {folder_name}")
            open_folder_btn.setObjectName("SecondaryBtn")
            open_folder_btn.setCursor(Qt.PointingHandCursor)
            open_folder_btn.clicked.connect(
                lambda _, folder=folder_name:
                self._open_active_version_subfolder(folder)
            )
            toolbar.addWidget(open_folder_btn)
            tab_layout.addLayout(toolbar)

            if folder_name == "mods":
                self.mods_subtabs = QTabWidget()
                self.mods_subtabs.setDocumentMode(True)
                self.mods_subtabs.tabBar().setExpanding(True)
                self.mods_subtabs.setStyleSheet(
                    """
                    QTabWidget::pane {
                        background: transparent;
                        border: none;
                    }
                    QTabBar::tab {
                        background-color: rgba(15, 22, 36, 0.55);
                        color: #94a3b8;
                        padding: 7px 12px;
                        margin-right: 4px;
                        border-radius: 7px;
                        font-size: 12px;
                        font-weight: 700;
                    }
                    QTabBar::tab:selected {
                        background-color: rgba(16, 185, 129, 0.18);
                        color: #34d399;
                        border: 1px solid rgba(16, 185, 129, 0.45);
                    }
                    """
                )

                list_style = """
                    QListWidget {
                        background-color: #090d16;
                        border: 1px solid rgba(148, 163, 184, 0.14);
                        border-radius: 8px;
                        color: #e2e8f0;
                        font-size: 13px;
                        padding: 6px;
                    }
                    QListWidget::item { padding: 7px 10px; border-radius: 6px; }
                    QListWidget::item:hover { background-color: rgba(30, 41, 59, 0.8); }
                """
                self.mods_enabled_list = QListWidget()
                self.mods_disabled_list = QListWidget()
                for mod_list in (
                    self.mods_enabled_list,
                    self.mods_disabled_list,
                ):
                    mod_list.setStyleSheet(list_style)
                    self._apply_folder_view_style(
                        mod_list,
                        "mods",
                        current_mode,
                    )

                self.mods_subtabs.addTab(self.mods_enabled_list, "Увімкнені (0)")
                self.mods_subtabs.addTab(self.mods_disabled_list, "Вимкнені (0)")
                tab_layout.addWidget(self.mods_subtabs, stretch=1)
                self.mods_workspace_tab = tab
                self.ws_folder_lists[folder_name] = self.mods_enabled_list
                self.ws_tabs.addTab(tab, tab_title)
                continue

            folder_list = QListWidget()
            folder_list.setStyleSheet(
                """
                QListWidget {
                    background-color: #090d16;
                    border: 1px solid rgba(148, 163, 184, 0.14);
                    border-radius: 8px;
                    color: #e2e8f0;
                    font-size: 13px;
                    padding: 6px;
                }
                QListWidget::item {
                    padding: 7px 10px;
                    border-radius: 6px;
                }
                QListWidget::item:hover {
                    background-color: rgba(30, 41, 59, 0.8);
                }
                """
            )
            folder_list.setMovement(QListWidget.Static)
            folder_list.setResizeMode(QListWidget.Adjust)
            self._apply_folder_view_style(folder_list, folder_name, current_mode)
            folder_list.itemDoubleClicked.connect(self._open_workspace_item)
            tab_layout.addWidget(folder_list, stretch=1)

            self.ws_folder_lists[folder_name] = folder_list
            self.ws_tabs.addTab(tab, tab_title)

        layout.addWidget(self.ws_tabs, stretch=1)
        self._update_workspace_version_title()
        return page

    # === ЛОГІКА СПИСКУ СЕРВЕРІВ ===

    def _on_add_server_clicked(self):
        dlg = AddServerDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            srv_name = dlg.name_input.text().strip() or "Сервер Minecraft"
            srv_ip = dlg.ip_input.text().strip()
            if not srv_ip:
                StyledDialog.show_message(
                    self,
                    "Порожня адреса",
                    "Вкажи IP-адресу або домен сервера (наприклад: play.sunflower.in.ua).",
                    "warning",
                )
                return

            ver_id = self.config.get("version", "1.20.4")
            add_server_to_version(ver_id, srv_name, srv_ip)
            self._refresh_servers_list()

    def _on_delete_server_clicked(self, srv_ip: str, srv_name: str):
        ver_id = self.config.get("version", "1.20.4")
        remove_server_from_version(ver_id, srv_ip, srv_name)
        self._refresh_servers_list()

    def _copy_server_ip(self, ip: str, btn: QPushButton):
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(ip)
        btn.setText("✓ Скопійовано")
        QTimer.singleShot(1500, lambda: btn.setText("📋 IP"))

    def _refresh_servers_list(self):
        if not hasattr(self, "servers_list_layout"):
            return

        if self.server_ping_worker is not None:
            self.server_ping_worker.cancel()
            self.server_ping_worker = None

        self._server_row_widgets.clear()

        while self.servers_list_layout.count():
            item = self.servers_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        ver_id = self.config.get("version", "1.20.4")
        servers, source_path = get_servers_for_version(ver_id)

        if source_path.exists():
            rel_hint = f"({source_path.parent.name}/servers.dat)"
        else:
            rel_hint = "(servers.dat ще не створено)"
        self.servers_source_lbl.setText(rel_hint)

        if not servers:
            empty_lbl = QLabel(
                "У цій збірці ще немає збережених серверів.\n"
                "Натисни «+ Додати сервер» вище або додай його у грі."
            )
            empty_lbl.setObjectName("Hint")
            empty_lbl.setAlignment(Qt.AlignCenter)
            empty_lbl.setWordWrap(True)
            empty_lbl.setStyleSheet("padding: 24px 12px; color: #7c8ba1; font-size: 12px;")
            self.servers_list_layout.addWidget(empty_lbl)
            self.servers_list_layout.addStretch()
            return

        ips_to_ping = []
        for srv in servers:
            ip_addr = srv["ip"]
            ips_to_ping.append(ip_addr)

            row = QFrame()
            row.setObjectName("AccountRow")
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(12, 9, 12, 9)
            r_layout.setSpacing(12)

            icon_lbl = QLabel()
            icon_lbl.setFixedSize(36, 36)
            icon_lbl.setAlignment(Qt.AlignCenter)
            icon_pix = QPixmap()
            if srv.get("icon_bytes") and icon_pix.loadFromData(srv["icon_bytes"]):
                icon_lbl.setPixmap(icon_pix.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                icon_lbl.setStyleSheet("border-radius: 8px; background-color: #090d16;")
            else:
                icon_lbl.setText("🌐")
                icon_lbl.setStyleSheet(
                    "background-color: rgba(56, 189, 248, 0.14); color: #38bdf8; "
                    "border-radius: 8px; font-size: 16px;"
                )
            r_layout.addWidget(icon_lbl)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)

            name_lbl = QLabel(srv["name"])
            name_lbl.setStyleSheet("font-weight: 700; font-size: 14px; color: #ffffff;")
            info_col.addWidget(name_lbl)

            ip_lbl = QLabel(ip_addr)
            ip_lbl.setStyleSheet("font-size: 12px; color: #38bdf8; font-family: Consolas, monospace;")
            info_col.addWidget(ip_lbl)

            r_layout.addLayout(info_col, stretch=1)

            status_box = QVBoxLayout()
            status_box.setSpacing(2)
            status_box.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

            top_status_row = QHBoxLayout()
            top_status_row.setSpacing(6)
            top_status_row.setAlignment(Qt.AlignRight)

            status_lbl = QLabel("● Перевірка...")
            status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #94a3b8;")
            top_status_row.addWidget(status_lbl)

            signal_widget = SignalBarsWidget()
            signal_widget.set_checking()
            top_status_row.addWidget(signal_widget)

            status_box.addLayout(top_status_row)

            ping_detail_lbl = QLabel("Опитування сервера...")
            ping_detail_lbl.setAlignment(Qt.AlignRight)
            ping_detail_lbl.setStyleSheet("font-size: 11px; color: #64748b;")
            status_box.addWidget(ping_detail_lbl)

            r_layout.addLayout(status_box)

            copy_btn = QPushButton("📋 IP")
            copy_btn.setObjectName("SecondaryBtn")
            copy_btn.setCursor(Qt.PointingHandCursor)
            copy_btn.setToolTip("Скопіювати адресу сервера")
            copy_btn.clicked.connect(lambda _, a=ip_addr, b=copy_btn: self._copy_server_ip(a, b))
            r_layout.addWidget(copy_btn)

            del_srv_btn = QPushButton("🗑")
            del_srv_btn.setObjectName("DangerBtn")
            del_srv_btn.setCursor(Qt.PointingHandCursor)
            del_srv_btn.setToolTip("Видалити сервер зі списку")
            del_srv_btn.clicked.connect(
                lambda _, a=ip_addr, n=srv["name"]: self._on_delete_server_clicked(a, n)
            )
            r_layout.addWidget(del_srv_btn)

            self._server_row_widgets.setdefault(ip_addr, []).append(
                (status_lbl, ping_detail_lbl, signal_widget, icon_lbl)
            )
            self.servers_list_layout.addWidget(row)

        self.servers_list_layout.addStretch()

        self.server_ping_worker = ServerStatusPingWorker(ips_to_ping)
        self.server_ping_worker.server_pinged.connect(self._on_server_pinged)
        self.server_ping_worker.start()

    def _on_server_pinged(self, ip_addr: str, info: dict):
        widgets_list = self._server_row_widgets.get(ip_addr, [])
        for status_lbl, ping_detail_lbl, signal_widget, icon_lbl in widgets_list:
            if info.get("online"):
                ping_ms = info.get("ping_ms", 0)
                p_on = info.get("players_online", 0)
                p_max = info.get("players_max", 0)

                status_lbl.setText("● Онлайн")
                status_lbl.setStyleSheet("font-size: 12px; font-weight: 800; color: #10b981;")
                ping_detail_lbl.setText(f"{p_on}/{p_max} гравців  ·  {ping_ms} мс")
                ping_detail_lbl.setStyleSheet("font-size: 11px; color: #94a3b8; font-weight: 600;")
                signal_widget.set_ping_ms(ping_ms)

                fav = info.get("favicon_bytes", b"")
                if fav and icon_lbl.pixmap() is None:
                    pix = QPixmap()
                    if pix.loadFromData(fav):
                        icon_lbl.setText("")
                        icon_lbl.setPixmap(pix.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                        icon_lbl.setStyleSheet("border-radius: 8px; background-color: #090d16;")
            else:
                status_lbl.setText("● Вимкнено")
                status_lbl.setStyleSheet("font-size: 12px; font-weight: 800; color: #ef4444;")
                ping_detail_lbl.setText("Немає зв'язку")
                ping_detail_lbl.setStyleSheet("font-size: 11px; color: #64748b;")
                signal_widget.set_offline()

    # === 1. МЕНЕДЖЕР ВСТАНОВЛЕНИХ ВЕРСІЙ ===

    def _build_versions_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)

        top_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Мої встановлені версії та збірки")
        title.setObjectName("SectionTitle")
        title_box.addWidget(title)

        sub = QLabel(
            "Кожна встановлена збірка має власну ізольовану папку mods, конфіги та список серверів."
        )
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        title_box.addWidget(sub)
        top_row.addLayout(title_box, stretch=1)

        refresh_btn = QPushButton("↻  Оновити список")
        refresh_btn.setObjectName("SecondaryBtn")
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.clicked.connect(self._load_versions)
        top_row.addWidget(refresh_btn)

        layout.addLayout(top_row)

        search_card = QFrame()
        search_card.setObjectName("GlassCard")
        s_layout = QHBoxLayout(search_card)
        s_layout.setContentsMargins(16, 10, 16, 10)
        s_layout.setSpacing(12)

        self.installed_search_input = QLineEdit()
        self.installed_search_input.setPlaceholderText("🔍 Пошук серед встановлених версій за назвою або ID...")
        self.installed_search_input.textChanged.connect(self._refresh_installed_versions_manager)
        s_layout.addWidget(self.installed_search_input)

        self.installed_count_label = QLabel("Встановлено: 0")
        self.installed_count_label.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 13px;")
        s_layout.addWidget(self.installed_count_label)

        layout.addWidget(search_card)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_content.setObjectName("ScrollContent")
        self.installed_versions_layout = QVBoxLayout(scroll_content)
        self.installed_versions_layout.setContentsMargins(0, 0, 6, 0)
        self.installed_versions_layout.setSpacing(10)
        scroll.setWidget(scroll_content)

        layout.addWidget(scroll, stretch=1)
        return page

    def _get_version_display_name(self, ver_id: str) -> str:
        aliases = self.config.get("version_aliases", {})
        custom_name = aliases.get(ver_id, "").strip()
        if custom_name:
            return custom_name
        return ver_id

    def _refresh_installed_versions_manager(self):
        while self.installed_versions_layout.count():
            item = self.installed_versions_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        query = self.installed_search_input.text().strip().lower() if hasattr(self, "installed_search_input") else ""
        aliases = self.config.get("version_aliases", {})
        active_ver = self.config.get("version", "")

        sorted_installed = sorted(self.installed_versions, reverse=True)
        self.installed_count_label.setText(f"Встановлено: {len(sorted_installed)}")

        shown = 0
        for ver_id in sorted_installed:
            custom_name = aliases.get(ver_id, "").strip()
            if query and query not in ver_id.lower() and query not in custom_name.lower():
                continue

            shown += 1
            is_active = ver_id == active_ver

            row = QFrame()
            row.setObjectName("AccountRow")
            row.setProperty("selected", is_active)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(16, 12, 16, 12)
            row_layout.setSpacing(12)

            v_low = ver_id.lower()
            prof_mc, prof_loader = detect_profile_mc_and_loader(ver_id, custom_name)
            if custom_name and ("(" in custom_name or "pack" in v_low):
                badge_text, badge_color = "ЗБІРКА", "#a855f7"
            elif prof_loader == "fabric":
                badge_text, badge_color = "FABRIC", "#38bdf8"
            elif prof_loader in ("forge", "neoforge"):
                badge_text, badge_color = prof_loader.upper(), "#f59e0b"
            else:
                badge_text, badge_color = "VANILLA", "#10b981"

            icon_lbl = QLabel()
            icon_lbl.setFixedSize(46, 46)
            icon_lbl.setAlignment(Qt.AlignCenter)

            icon_path = GAME_DIR / "versions" / ver_id / "icon.png"
            pix = QPixmap(str(icon_path)) if icon_path.exists() else QPixmap()

            if not pix.isNull():
                icon_lbl.setPixmap(pix.scaled(46, 46, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
                icon_lbl.setStyleSheet("border-radius: 10px; background-color: #090d16; border: 1px solid rgba(56, 189, 248, 0.35);")
            else:
                emoji = "📦" if (custom_name and ("(" in custom_name or "pack" in v_low)) else ("🧩" if prof_loader != "vanilla" else "🟩")
                icon_lbl.setText(emoji)
                icon_lbl.setStyleSheet(
                    f"background-color: rgba(255,255,255,0.05); color: {badge_color}; "
                    f"border: 1px solid {badge_color}; border-radius: 10px; font-size: 20px;"
                )
            row_layout.addWidget(icon_lbl)

            info_col = QVBoxLayout()
            info_col.setSpacing(3)

            main_title = custom_name if custom_name else ver_id
            active_mark = "   ✓ Обрано для запуску" if is_active else ""
            title_lbl = QLabel(f"{main_title}{active_mark}")
            title_lbl.setStyleSheet(
                "font-size: 15px; font-weight: 800; color: #38bdf8;"
                if is_active
                else "font-size: 15px; font-weight: 700; color: #ffffff;"
            )
            info_col.addWidget(title_lbl)

            sub_parts = [f"[{badge_text}]", f"ID: {ver_id}"]
            if prof_mc:
                sub_parts.append(f"MC {prof_mc}")
            if prof_loader != "vanilla":
                sub_parts.append(f"Ядро: {prof_loader.capitalize()}")
            sub_lbl = QLabel("  ·  ".join(sub_parts))
            sub_lbl.setObjectName("Hint")
            info_col.addWidget(sub_lbl)

            row_layout.addLayout(info_col, stretch=1)

            if not is_active and not self._is_game_running:
                select_btn = QPushButton("Обрати")
                select_btn.setObjectName("SecondaryBtn")
                select_btn.setCursor(Qt.PointingHandCursor)
                select_btn.clicked.connect(lambda _, v=ver_id: self._select_version_from_manager(v))
                row_layout.addWidget(select_btn)

            mods_btn = QPushButton("🧩 Моди збірки")
            mods_btn.setObjectName("SecondaryBtn")
            mods_btn.setCursor(Qt.PointingHandCursor)
            mods_btn.clicked.connect(lambda _, v=ver_id: self._open_installed_mods_for_version(v))
            row_layout.addWidget(mods_btn)

            rename_btn = QPushButton("✏ Переназвати")
            rename_btn.setObjectName("SecondaryBtn")
            rename_btn.setCursor(Qt.PointingHandCursor)
            rename_btn.clicked.connect(lambda _, v=ver_id: self._rename_installed_version(v))
            row_layout.addWidget(rename_btn)

            del_btn = QPushButton("🗑 Видалити")
            del_btn.setObjectName("DangerBtn")
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.clicked.connect(lambda _, v=ver_id: self._delete_installed_version(v))
            row_layout.addWidget(del_btn)

            self.installed_versions_layout.addWidget(row)

        if shown == 0:
            empty_lbl = QLabel("Встановлених версій поки немає. Встанови збірку або версію у вкладці «Моди та збірки».")
            empty_lbl.setObjectName("Hint")
            empty_lbl.setWordWrap(True)
            empty_lbl.setAlignment(Qt.AlignCenter)
            empty_lbl.setStyleSheet("padding: 32px; color: #7c8ba1; font-size: 13px;")
            self.installed_versions_layout.addWidget(empty_lbl)

        self.installed_versions_layout.addStretch()

    def _select_version_from_manager(self, ver_id: str):
        if self._is_game_running:
            return
        self.config["version"] = ver_id
        save_config(self.config)
        self._update_workspace_version_title()
        self._sync_sidebar_version_selection()
        self._refresh_installed_versions_manager()
        self._refresh_servers_list()
        self._sync_installed_mods_ver_combo(preferred_ver=ver_id)
        if self._catalog_mode == "mod":
            self._apply_active_pack_filters_to_catalog()
            self._search_modrinth_catalog()

    def _rename_installed_version(self, ver_id: str):
        aliases = self.config.get("version_aliases", {})
        current_alias = aliases.get(ver_id, "")

        dlg = VersionInputDialog(
            self,
            title="Переназвати версію або збірку",
            subtitle=f"Задай зрозумілу назву для «{ver_id}»:",
            current_text=current_alias,
            confirm_only=False,
        )
        if dlg.exec_() == QDialog.Accepted and dlg.input_field is not None:
            new_name = dlg.input_field.text().strip()
            if new_name:
                aliases[ver_id] = new_name
            else:
                aliases.pop(ver_id, None)

            self.config["version_aliases"] = aliases
            save_config(self.config)
            self._update_workspace_version_title()
            self._refresh_installed_versions_manager()
            self.refresh_sidebar_versions()
            self._sync_installed_mods_ver_combo()

    def _delete_installed_version(self, ver_id: str):
        if self._is_game_running and self.config.get("version") == ver_id:
            StyledDialog.show_message(
                self,
                "Версія зараз запущена",
                "Спочатку натисни «⏹ ЗУПИНИТИ» на сторінці версії.",
                "warning",
            )
            return

        dlg = VersionInputDialog(
            self,
            title="Видалити встановлену версію?",
            subtitle=f"Папка «versions/{ver_id}» разом із модами та конфігами буде повністю видалена.",
            confirm_only=True,
        )
        if dlg.exec_() != QDialog.Accepted:
            return

        ver_folder = GAME_DIR / "versions" / ver_id
        try:
            if ver_folder.exists() and ver_folder.is_dir():
                shutil.rmtree(ver_folder)
        except Exception as exc:
            StyledDialog.show_message(self, "Помилка видалення", f"Не вдалося видалити папку:\n{exc}", "error")
            return

        aliases = self.config.get("version_aliases", {})
        aliases.pop(ver_id, None)
        self.config["version_aliases"] = aliases
        if self.config.get("version") == ver_id:
            remaining_versions = self.installed_versions - {ver_id}
            self.config["version"] = (
                sorted(remaining_versions, reverse=True)[0]
                if remaining_versions
                else ""
            )
        save_config(self.config)
        self._update_workspace_version_title()
        self.refresh_version_workspace()

        self._load_versions()
        StyledDialog.show_message(self, "Видалено", f"Збірку «{ver_id}» видалено.", "success")

    # === 2. СУЦІЛЬНА ВКЛАДКА: МОДИ, ЦІЛІ ЗБІРКИ ТА ЯДРА ===

    def _build_unified_mods_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 20, 28, 22)
        layout.setSpacing(12)

        top_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Моди та цілі збірки")
        title.setObjectName("SectionTitle")
        title_box.addWidget(title)

        sub = QLabel(
            "Встановлюй готові збірки модів у 1 клік, завантажуй окремі моди під обрану збірку або керуй вже встановленими."
        )
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        title_box.addWidget(sub)
        top_row.addLayout(title_box, stretch=1)

        self.subtab_modpacks_btn = QPushButton("📦 Готові збірки")
        self.subtab_modpacks_btn.setObjectName("SubTabBtn")
        self.subtab_modpacks_btn.setCursor(Qt.PointingHandCursor)
        self.subtab_modpacks_btn.setProperty("active", True)
        self.subtab_modpacks_btn.clicked.connect(lambda: self._switch_mods_subtab("modpack"))
        top_row.addWidget(self.subtab_modpacks_btn)

        self.subtab_mods_btn = QPushButton("🧩 Окремі моди")
        self.subtab_mods_btn.setObjectName("SubTabBtn")
        self.subtab_mods_btn.setCursor(Qt.PointingHandCursor)
        self.subtab_mods_btn.setProperty("active", False)
        self.subtab_mods_btn.clicked.connect(lambda: self._switch_mods_subtab("mod"))
        top_row.addWidget(self.subtab_mods_btn)

        self.subtab_installed_btn = QPushButton("🗂 Встановлені у збірці")
        self.subtab_installed_btn.setObjectName("SubTabBtn")
        self.subtab_installed_btn.setCursor(Qt.PointingHandCursor)
        self.subtab_installed_btn.setProperty("active", False)
        self.subtab_installed_btn.clicked.connect(lambda: self._switch_mods_subtab("installed"))
        top_row.addWidget(self.subtab_installed_btn)

        layout.addLayout(top_row)

        self.mods_sub_stack = QStackedWidget()
        self.mods_sub_stack.addWidget(self._build_catalog_subview())
        self.mods_sub_stack.addWidget(self._build_installed_mods_subview())
        layout.addWidget(self.mods_sub_stack, stretch=1)

        self.loader_status_label = QLabel("Обери збірку або мод зі списку для автоматичного встановлення")
        self.loader_status_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(self.loader_status_label)

        self.loader_progress_bar = QProgressBar()
        self.loader_progress_bar.setValue(0)
        self.loader_progress_bar.setTextVisible(False)
        layout.addWidget(self.loader_progress_bar)

        return page

    def _build_catalog_subview(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Page")
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        search_card = QFrame()
        search_card.setObjectName("GlassCard")
        s_layout = QHBoxLayout(search_card)
        s_layout.setContentsMargins(14, 10, 14, 10)
        s_layout.setSpacing(10)

        self.catalog_search_input = QLineEdit()
        self.catalog_search_input.setPlaceholderText("🔍 Пошук збірок або модів (наприклад: Sodium, Create, Better MC, Cobblemon)...")
        self.catalog_search_input.returnPressed.connect(self._search_modrinth_catalog)
        s_layout.addWidget(self.catalog_search_input, stretch=3)

        self.catalog_mc_combo = QComboBox()
        self.catalog_mc_combo.setMinimumWidth(135)
        self.catalog_mc_combo.addItems(["Усі версії", "1.21.4", "1.21.1", "1.20.4", "1.20.1", "1.19.4", "1.18.2", "1.16.5", "1.12.2"])
        self.catalog_mc_combo.currentIndexChanged.connect(self._search_modrinth_catalog)
        s_layout.addWidget(self.catalog_mc_combo)

        self.catalog_loader_combo = QComboBox()
        self.catalog_loader_combo.setMinimumWidth(125)
        self.catalog_loader_combo.addItems(["Усі ядра", "Fabric", "Forge", "NeoForge"])
        self.catalog_loader_combo.currentIndexChanged.connect(self._search_modrinth_catalog)
        s_layout.addWidget(self.catalog_loader_combo)

        search_btn = QPushButton("Знайти")
        search_btn.setObjectName("InstallBtn")
        search_btn.setCursor(Qt.PointingHandCursor)
        search_btn.clicked.connect(self._search_modrinth_catalog)
        s_layout.addWidget(search_btn)

        layout.addWidget(search_card)

        quick_core_bar = QFrame()
        quick_core_bar.setObjectName("AccountRow")
        qc_layout = QHBoxLayout(quick_core_bar)
        qc_layout.setContentsMargins(14, 7, 14, 7)
        qc_layout.setSpacing(10)

        qc_lbl = QLabel("⚡ Швидке створення чистого ядра:")
        qc_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #38bdf8;")
        qc_layout.addWidget(qc_lbl)

        self.loader_mc_version_combo = QComboBox()
        self.loader_mc_version_combo.setMinimumWidth(110)
        self.loader_mc_version_combo.addItems(["1.21.4", "1.21.1", "1.20.4", "1.20.1", "1.19.4", "1.18.2", "1.16.5", "1.12.2"])
        self.loader_mc_version_combo.currentTextChanged.connect(self._fetch_loader_builds_for_mc)
        qc_layout.addWidget(self.loader_mc_version_combo)

        self.fabric_version_combo = QComboBox()
        self.fabric_version_combo.setMinimumWidth(155)
        self.fabric_version_combo.addItem("Автоматично (остання)")
        qc_layout.addWidget(self.fabric_version_combo)

        btn_fabric = QPushButton("+ Fabric")
        btn_fabric.setObjectName("SecondaryBtn")
        btn_fabric.setCursor(Qt.PointingHandCursor)
        btn_fabric.clicked.connect(lambda: self._on_install_loader("fabric"))
        qc_layout.addWidget(btn_fabric)

        self.forge_version_combo = QComboBox()
        self.forge_version_combo.setMinimumWidth(155)
        self.forge_version_combo.addItem("Автоматично (рекомендована)")
        qc_layout.addWidget(self.forge_version_combo)

        btn_forge = QPushButton("+ Forge")
        btn_forge.setObjectName("SecondaryBtn")
        btn_forge.setCursor(Qt.PointingHandCursor)
        btn_forge.clicked.connect(lambda: self._on_install_loader("forge"))
        qc_layout.addWidget(btn_forge)

        self.loader_buttons = [btn_fabric, btn_forge]
        qc_layout.addStretch()
        layout.addWidget(quick_core_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_content.setObjectName("ScrollContent")
        self.catalog_results_layout = QVBoxLayout(scroll_content)
        self.catalog_results_layout.setContentsMargins(0, 0, 6, 0)
        self.catalog_results_layout.setSpacing(8)
        scroll.setWidget(scroll_content)

        layout.addWidget(scroll, stretch=1)
        return w

    def _build_installed_mods_subview(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Page")
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QFrame()
        bar.setObjectName("GlassCard")
        b_layout = QHBoxLayout(bar)
        b_layout.setContentsMargins(14, 10, 14, 10)
        b_layout.setSpacing(10)

        lbl = QLabel("Збірка:")
        lbl.setStyleSheet("font-weight: 700; color: #ffffff;")
        b_layout.addWidget(lbl)

        self.installed_mods_ver_combo = QComboBox()
        self.installed_mods_ver_combo.setMinimumWidth(230)
        self.installed_mods_ver_combo.currentIndexChanged.connect(self._refresh_installed_mods_list)
        b_layout.addWidget(self.installed_mods_ver_combo)

        self.installed_mods_search = QLineEdit()
        self.installed_mods_search.setPlaceholderText("🔍 Фільтр встановлених модів...")
        self.installed_mods_search.textChanged.connect(self._refresh_installed_mods_list)
        b_layout.addWidget(self.installed_mods_search, stretch=1)

        add_local_btn = QPushButton("+ Додати .jar з ПК")
        add_local_btn.setObjectName("InstallBtn")
        add_local_btn.setCursor(Qt.PointingHandCursor)
        add_local_btn.clicked.connect(self._on_add_local_mods_clicked)
        b_layout.addWidget(add_local_btn)

        open_dir_btn = QPushButton("📂 Папка mods")
        open_dir_btn.setObjectName("SecondaryBtn")
        open_dir_btn.setCursor(Qt.PointingHandCursor)
        open_dir_btn.clicked.connect(
            lambda: self._open_mods_folder(self.installed_mods_ver_combo.currentData() or "")
        )
        b_layout.addWidget(open_dir_btn)

        layout.addWidget(bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_content.setObjectName("ScrollContent")
        self.installed_mods_list_layout = QVBoxLayout(scroll_content)
        self.installed_mods_list_layout.setContentsMargins(0, 0, 6, 0)
        self.installed_mods_list_layout.setSpacing(8)
        scroll.setWidget(scroll_content)

        layout.addWidget(scroll, stretch=1)
        return w

    def _apply_active_pack_filters_to_catalog(self):
        """Автоматично виставляє фільтри під активну збірку."""
        active_ver = self.config.get("version", "")
        alias = self.config.get("version_aliases", {}).get(active_ver, "")
        mc_ver, loader = detect_profile_mc_and_loader(active_ver, alias)

        self.catalog_mc_combo.blockSignals(True)
        if mc_ver:
            idx = self.catalog_mc_combo.findText(mc_ver)
            if idx < 0:
                self.catalog_mc_combo.insertItem(1, mc_ver)
                idx = 1
            self.catalog_mc_combo.setCurrentIndex(idx)
        else:
            self.catalog_mc_combo.setCurrentIndex(0)
        self.catalog_mc_combo.blockSignals(False)

        self.catalog_loader_combo.blockSignals(True)
        loader_map = {
            "fabric": "Fabric",
            "quilt": "Fabric",
            "forge": "Forge",
            "neoforge": "NeoForge",
        }
        target_loader_label = loader_map.get(loader, "Усі ядра")
        l_idx = self.catalog_loader_combo.findText(target_loader_label)
        if l_idx < 0 and target_loader_label != "Усі ядра":
            self.catalog_loader_combo.addItem(target_loader_label)
            l_idx = self.catalog_loader_combo.findText(target_loader_label)
        self.catalog_loader_combo.setCurrentIndex(l_idx if l_idx >= 0 else 0)
        self.catalog_loader_combo.blockSignals(False)

    def _switch_mods_subtab(self, mode: str):
        self._catalog_mode = mode
        self.subtab_modpacks_btn.setProperty("active", mode == "modpack")
        self.subtab_mods_btn.setProperty("active", mode == "mod")
        self.subtab_installed_btn.setProperty("active", mode == "installed")

        for b in (self.subtab_modpacks_btn, self.subtab_mods_btn, self.subtab_installed_btn):
            b.style().unpolish(b)
            b.style().polish(b)

        if mode == "installed":
            self.mods_sub_stack.setCurrentIndex(1)
            self._sync_installed_mods_ver_combo()
        else:
            self.mods_sub_stack.setCurrentIndex(0)
            if mode == "mod":
                self._apply_active_pack_filters_to_catalog()
            else:
                self.catalog_mc_combo.blockSignals(True)
                self.catalog_mc_combo.setCurrentIndex(0)
                self.catalog_mc_combo.blockSignals(False)
                self.catalog_loader_combo.blockSignals(True)
                self.catalog_loader_combo.setCurrentIndex(0)
                self.catalog_loader_combo.blockSignals(False)
            self._search_modrinth_catalog()

    def _open_installed_mods_for_version(self, ver_id: str):
        self._switch_page(2)
        self._switch_mods_subtab("installed")
        self._sync_installed_mods_ver_combo(preferred_ver=ver_id)

    def _search_modrinth_catalog(self):
        if not hasattr(self, "catalog_results_layout") or self._catalog_mode == "installed":
            return

        if self.modrinth_icon_worker is not None:
            self.modrinth_icon_worker.cancel()
            self.modrinth_icon_worker = None
        self._catalog_icon_labels.clear()

        while self.catalog_results_layout.count():
            item = self.catalog_results_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        loading_lbl = QLabel("Завантаження каталогу Modrinth...")
        loading_lbl.setAlignment(Qt.AlignCenter)
        loading_lbl.setStyleSheet("padding: 36px; color: #38bdf8; font-size: 13px; font-weight: 600;")
        self.catalog_results_layout.addWidget(loading_lbl)
        self.catalog_results_layout.addStretch()

        self.modrinth_search_worker = ModrinthSearchWorker(
            query=self.catalog_search_input.text(),
            project_type=self._catalog_mode,
            mc_version=self.catalog_mc_combo.currentText(),
            loader=self.catalog_loader_combo.currentText(),
        )
        self.modrinth_search_worker.results_ready.connect(self._on_modrinth_results)
        self.modrinth_search_worker.start()

    def _on_modrinth_results(self, hits: list, err: str):
        if self.modrinth_icon_worker is not None:
            self.modrinth_icon_worker.cancel()
            self.modrinth_icon_worker = None
        self._catalog_icon_labels.clear()

        while self.catalog_results_layout.count():
            item = self.catalog_results_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if err or not hits:
            msg = err or "Нічого не знайдено. Спробуй інший запит або вибери «Усі версії»."
            empty_lbl = QLabel(msg)
            empty_lbl.setAlignment(Qt.AlignCenter)
            empty_lbl.setWordWrap(True)
            empty_lbl.setStyleSheet("padding: 36px; color: #7c8ba1; font-size: 13px;")
            self.catalog_results_layout.addWidget(empty_lbl)
            self.catalog_results_layout.addStretch()
            return

        is_pack = self._catalog_mode == "modpack"
        icons_to_fetch: list[tuple[str, str]] = []

        for hit in hits:
            pid = hit.get("project_id", "")
            icon_url = (hit.get("icon_url") or "").strip()

            row = QFrame()
            row.setObjectName("AccountRow")
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(14, 10, 14, 10)
            r_layout.setSpacing(12)

            icon_lbl = QLabel()
            icon_lbl.setFixedSize(52, 52)
            icon_lbl.setAlignment(Qt.AlignCenter)
            badge_color = "#a855f7" if is_pack else "#38bdf8"

            cached_bytes = self._icon_bytes_cache.get(pid)
            pix = QPixmap()
            if cached_bytes and pix.loadFromData(cached_bytes):
                icon_lbl.setPixmap(pix.scaled(52, 52, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
                icon_lbl.setStyleSheet("border-radius: 10px; background-color: #090d16;")
            else:
                icon_lbl.setText("📦" if is_pack else "🧩")
                icon_lbl.setStyleSheet(
                    f"background-color: rgba(255,255,255,0.05); color: {badge_color}; "
                    f"border: 1px solid {badge_color}; border-radius: 10px; font-size: 20px;"
                )
                if pid and icon_url:
                    icons_to_fetch.append((pid, icon_url))

            if pid:
                self._catalog_icon_labels[pid] = icon_lbl
            r_layout.addWidget(icon_lbl)

            info_col = QVBoxLayout()
            info_col.setSpacing(3)

            title_row = QHBoxLayout()
            title_row.setSpacing(8)

            kind_pill = QLabel("ЗБІРКА" if is_pack else "МОД")
            kind_pill.setStyleSheet(
                f"background-color: rgba(255,255,255,0.06); color: {badge_color}; "
                f"border-radius: 5px; padding: 2px 6px; font-size: 10px; font-weight: 800;"
            )
            title_row.addWidget(kind_pill)

            name_lbl = QLabel(hit.get("title", "Без назви"))
            name_lbl.setStyleSheet("font-weight: 800; font-size: 15px; color: #ffffff;")
            title_row.addWidget(name_lbl)

            author = hit.get("author", "")
            if author:
                auth_lbl = QLabel(f"від {author}")
                auth_lbl.setStyleSheet("font-size: 11px; color: #7c8ba1;")
                title_row.addWidget(auth_lbl)

            downloads = hit.get("downloads", 0)
            dl_lbl = QLabel(f"⬇ {downloads:,}".replace(",", " "))
            dl_lbl.setStyleSheet("font-size: 11px; color: #10b981; font-weight: 700;")
            title_row.addWidget(dl_lbl)
            title_row.addStretch()
            info_col.addLayout(title_row)

            desc_text = (hit.get("description") or "").replace("\n", " ")
            if len(desc_text) > 125:
                desc_text = desc_text[:125] + "..."
            desc_lbl = QLabel(desc_text)
            desc_lbl.setObjectName("Hint")
            info_col.addWidget(desc_lbl)

            cats = [c.capitalize() for c in hit.get("categories", []) if c.lower() in ("fabric", "forge", "neoforge", "quilt")]
            vers = hit.get("versions", [])[-4:]
            meta_lbl = QLabel(
                f"Ядра: {', '.join(cats) or 'Універсально'}   ·   Версії MC: {', '.join(vers)}"
            )
            meta_lbl.setStyleSheet("font-size: 11px; color: #38bdf8;")
            info_col.addWidget(meta_lbl)

            r_layout.addLayout(info_col, stretch=1)

            install_btn = QPushButton("⬇ Встановити збірку" if is_pack else "⬇ Встановити мод")
            install_btn.setObjectName("InstallBtn")
            install_btn.setCursor(Qt.PointingHandCursor)
            install_btn.clicked.connect(lambda _, h=hit: self._on_open_install_dialog(h))
            r_layout.addWidget(install_btn)

            self.catalog_results_layout.addWidget(row)

        self.catalog_results_layout.addStretch()

        if icons_to_fetch:
            self.modrinth_icon_worker = ModrinthIconFetchWorker(icons_to_fetch)
            self.modrinth_icon_worker.icon_loaded.connect(self._on_catalog_icon_loaded)
            self.modrinth_icon_worker.start()

    def _on_catalog_icon_loaded(self, project_id: str, img_bytes: bytes):
        self._icon_bytes_cache[project_id] = img_bytes
        lbl = self._catalog_icon_labels.get(project_id)
        if lbl is None:
            return
        try:
            pix = QPixmap()
            if pix.loadFromData(img_bytes):
                lbl.setText("")
                lbl.setPixmap(pix.scaled(52, 52, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
                lbl.setStyleSheet("border-radius: 10px; background-color: #090d16;")
        except RuntimeError:
            pass

    def _on_open_install_dialog(self, hit: dict):
        dlg = InstallProjectDialog(
            parent=self,
            project_hit=hit,
            project_type=self._catalog_mode,
            installed_versions=self.installed_versions,
            version_aliases=self.config.get("version_aliases", {}),
            active_version=self.config.get("version", ""),
            filter_mc_ver=self.catalog_mc_combo.currentText(),
            filter_loader=self.catalog_loader_combo.currentText(),
        )
        if dlg.exec_() != QDialog.Accepted:
            return

        ver_obj = dlg.get_selected_version_obj()
        if not ver_obj:
            return

        target_ver = dlg.get_target_version_id()
        pref_mc = self.catalog_mc_combo.currentText()
        if pref_mc == "Усі версії":
            pref_mc = ""
        pref_loader = self.catalog_loader_combo.currentText()
        if pref_loader == "Усі ядра":
            pref_loader = ""

        self.loader_progress_bar.setValue(0)
        self.loader_status_label.setText(f"Початок встановлення «{hit.get('title')}»...")

        self.modrinth_install_worker = ModpackOrModInstallWorker(
            project_title=hit.get("title", "Проєкт"),
            project_type=self._catalog_mode,
            version_obj=ver_obj,
            target_version_id=target_ver,
            preferred_mc_ver=pref_mc,
            preferred_loader=pref_loader,
            icon_url=hit.get("icon_url", ""),
        )
        self.modrinth_install_worker.status_changed.connect(self.loader_status_label.setText)
        self.modrinth_install_worker.progress_changed.connect(self._on_loader_progress)
        self.modrinth_install_worker.finished_install.connect(self._on_modrinth_install_finished)
        self.modrinth_install_worker.start()

    def _on_modrinth_install_finished(self, success: bool, message: str, installed_id: str, alias_name: str):
        self.loader_status_label.setText(message)
        if success:
            self.loader_progress_bar.setValue(self.loader_progress_bar.maximum())
            if installed_id:
                self.config["version"] = installed_id
                if alias_name:
                    aliases = self.config.get("version_aliases", {})
                    aliases[installed_id] = alias_name
                    self.config["version_aliases"] = aliases
                save_config(self.config)
                self._update_workspace_version_title()
                self._sync_sidebar_version_selection()
                self.refresh_version_workspace()
            self._load_versions()
            StyledDialog.show_message(
                self,
                "Встановлення завершено!",
                f"{message}\n\nЗбірку вже обрано для запуску.",
                "success",
            )
        else:
            StyledDialog.show_message(self, "Помилка встановлення", message, "warning")

    # === ЛОГІКА ПІД-ВКЛАДКИ «ВСТАНОВЛЕНІ У ЗБІРЦІ» ===

    def _sync_installed_mods_ver_combo(self, preferred_ver: str = ""):
        if not hasattr(self, "installed_mods_ver_combo"):
            return
        target = preferred_ver or self.installed_mods_ver_combo.currentData() or self.config.get("version", "")
        candidates = sorted(self.installed_versions, reverse=True)
        if target and target not in candidates:
            candidates.insert(0, target)

        self.installed_mods_ver_combo.blockSignals(True)
        self.installed_mods_ver_combo.clear()
        sel_idx = 0
        for idx, vid in enumerate(candidates):
            disp = self._get_version_display_name(vid)
            lbl = f"{disp} ({vid})" if disp != vid else vid
            self.installed_mods_ver_combo.addItem(lbl, userData=vid)
            if vid == target:
                sel_idx = idx
        self.installed_mods_ver_combo.setCurrentIndex(sel_idx)
        self.installed_mods_ver_combo.blockSignals(False)
        self._refresh_installed_mods_list()

    def _on_add_local_mods_clicked(self):
        ver_id = self.installed_mods_ver_combo.currentData() or self.config.get("version", "1.20.4")
        files, _ = QFileDialog.getOpenFileNames(
            self, f"Додати .jar моди у {ver_id}", "", "Моди Minecraft (*.jar *.jar.disabled)"
        )
        if files:
            add_mod_files_to_version(ver_id, files)
            self._refresh_installed_mods_list()

    def _refresh_installed_mods_list(self):
        if not hasattr(self, "installed_mods_list_layout"):
            return
        while self.installed_mods_list_layout.count():
            item = self.installed_mods_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        ver_id = self.installed_mods_ver_combo.currentData() or self.config.get("version", "1.20.4")
        query = self.installed_mods_search.text().strip().lower()
        mods = list_mods_for_version(ver_id)

        shown = 0
        for mod in mods:
            if query and query not in mod["name"].lower() and query not in mod["filename"].lower():
                continue
            shown += 1
            enabled = mod["enabled"]

            row = QFrame()
            row.setObjectName("AccountRow")
            row.setProperty("selected", enabled)
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(14, 9, 14, 9)
            r_layout.setSpacing(12)

            icon_lbl = QLabel()
            icon_lbl.setFixedSize(36, 36)
            icon_lbl.setAlignment(Qt.AlignCenter)
            pix = QPixmap()
            if mod["icon_bytes"] and pix.loadFromData(mod["icon_bytes"]):
                icon_lbl.setPixmap(pix.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                icon_lbl.setStyleSheet("border-radius: 8px; background-color: #090d16;")
            else:
                icon_lbl.setText("🧩" if enabled else "💤")
                icon_lbl.setStyleSheet("background-color: rgba(56, 189, 248, 0.14); border-radius: 8px; font-size: 16px;")
            r_layout.addWidget(icon_lbl)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            name_lbl = QLabel(f"{mod['name']}  {('v' + mod['mod_version']) if mod['mod_version'] else ''}")
            name_lbl.setStyleSheet(
                "font-weight: 700; font-size: 14px; color: #ffffff;" if enabled else "font-weight: 600; font-size: 14px; color: #64748b;"
            )
            info_col.addWidget(name_lbl)

            meta_lbl = QLabel(f"{mod['filename']}  ·  {mod['size_kb']} КБ")
            meta_lbl.setObjectName("Hint")
            info_col.addWidget(meta_lbl)
            r_layout.addLayout(info_col, stretch=1)

            toggle_btn = QPushButton("✓ Увімкнено" if enabled else "○ Вимкнено")
            toggle_btn.setCursor(Qt.PointingHandCursor)
            toggle_btn.setFixedWidth(112)
            toggle_btn.setStyleSheet(
                "background-color: rgba(16, 185, 129, 0.18); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.45); border-radius: 8px; padding: 6px; font-size: 12px; font-weight: 700;"
                if enabled
                else "background-color: rgba(30, 41, 59, 0.65); color: #94a3b8; border: 1px solid rgba(148, 163, 184, 0.25); border-radius: 8px; padding: 6px; font-size: 12px;"
            )
            toggle_btn.clicked.connect(lambda _, p=mod["path"]: (toggle_mod_state(p), self._refresh_installed_mods_list()))
            r_layout.addWidget(toggle_btn)

            del_btn = QPushButton("🗑")
            del_btn.setObjectName("DangerBtn")
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.clicked.connect(lambda _, p=mod["path"]: (delete_mod_file(p), self._refresh_installed_mods_list()))
            r_layout.addWidget(del_btn)

            self.installed_mods_list_layout.addWidget(row)

        if shown == 0:
            empty_lbl = QLabel("У цій збірці поки немає модів. Встанови їх у вкладці «Окремі моди» або «Готові збірки».")
            empty_lbl.setObjectName("Hint")
            empty_lbl.setAlignment(Qt.AlignCenter)
            empty_lbl.setStyleSheet("padding: 32px; color: #7c8ba1;")
            self.installed_mods_list_layout.addWidget(empty_lbl)

        self.installed_mods_list_layout.addStretch()

    def _fetch_loader_builds_for_mc(self, mc_ver: str):
        clean_mc = mc_ver.strip()
        if not clean_mc or not hasattr(self, "fabric_version_combo"):
            return

        self.fabric_version_combo.clear()
        self.fabric_version_combo.addItem("Завантаження...")
        self.forge_version_combo.clear()
        self.forge_version_combo.addItem("Завантаження...")

        self.loader_versions_worker = LoaderVersionsFetchWorker(clean_mc)
        self.loader_versions_worker.loaders_fetched.connect(self._on_loader_builds_fetched)
        self.loader_versions_worker.start()

    def _on_loader_builds_fetched(self, mc_ver: str, fabric_list: list, forge_list: list):
        if mc_ver != self.loader_mc_version_combo.currentText().strip():
            return

        self.fabric_version_combo.clear()
        self.fabric_version_combo.addItem("Автоматично (остання)")
        if fabric_list:
            self.fabric_version_combo.addItems(fabric_list)

        self.forge_version_combo.clear()
        self.forge_version_combo.addItem("Автоматично (рекомендована)")
        if forge_list:
            self.forge_version_combo.addItems(forge_list)

    def _on_install_loader(self, loader_type: str):
        mc_ver = self.loader_mc_version_combo.currentText().strip()
        if not mc_ver:
            return

        selected_build = ""
        if loader_type == "fabric":
            selected_build = self.fabric_version_combo.currentText().strip()
        elif loader_type == "forge":
            selected_build = self.forge_version_combo.currentText().strip()

        for btn in self.loader_buttons:
            btn.setEnabled(False)
        self.loader_progress_bar.setValue(0)
        self.loader_status_label.setText(f"Встановлення ядра {loader_type.upper()} для {mc_ver}...")

        self.loader_worker = ModLoaderInstallWorker(
            loader_type=loader_type,
            mc_version=mc_ver,
            loader_version=selected_build,
        )
        self.loader_worker.status_changed.connect(self.loader_status_label.setText)
        self.loader_worker.progress_changed.connect(self._on_loader_progress)
        self.loader_worker.install_finished.connect(self._on_loader_finished)
        self.loader_worker.start()

    def _on_loader_progress(self, value: int, maximum: int):
        self.loader_progress_bar.setMaximum(maximum)
        self.loader_progress_bar.setValue(value)

    def _on_loader_finished(self, success: bool, message: str, installed_id: str):
        for btn in self.loader_buttons:
            btn.setEnabled(True)
        self.sidebar_add_version_btn.setEnabled(not self._is_game_running)
        self.loader_status_label.setText(message)
        pending_alias = self._pending_version_alias
        self._pending_version_alias = ""

        if success:
            self.loader_progress_bar.setValue(self.loader_progress_bar.maximum())
            if installed_id:
                self.config["version"] = installed_id
                if pending_alias:
                    aliases = self.config.get("version_aliases", {})
                    aliases[installed_id] = pending_alias
                    self.config["version_aliases"] = aliases
                save_config(self.config)
                self._update_workspace_version_title()
                self._sync_sidebar_version_selection()
                self.refresh_version_workspace()
            self._load_versions()
            StyledDialog.show_message(self, "Готово!", message, "success")
        else:
            StyledDialog.show_message(self, "Помилка встановлення", message, "warning")

    # === СТОРІНКА ПРОФІЛІВ ===

    def _build_profiles_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        layout = QHBoxLayout(page)
        layout.setContentsMargins(26, 22, 26, 24)
        layout.setSpacing(22)

        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        header_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        title = QLabel("Профілі та акаунти")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #f8fafc;")
        title_col.addWidget(title)

        hint = QLabel("Оберіть профіль для гри або створіть новий.")
        hint.setStyleSheet("font-size: 12px; color: #94a3b8;")
        title_col.addWidget(hint)
        header_row.addLayout(title_col, stretch=1)

        add_profile_btn = QPushButton("+ Додати профіль")
        add_profile_btn.setCursor(Qt.PointingHandCursor)
        add_profile_btn.setMinimumHeight(40)
        add_profile_btn.setStyleSheet(
            "background-color: #0ea5e9; color: #ffffff; font-weight: 700; "
            "border-radius: 10px; border: none; padding: 0 18px; font-size: 13px;"
        )
        add_profile_btn.clicked.connect(self._open_add_profile_dialog)
        header_row.addWidget(add_profile_btn)
        left_col.addLayout(header_row)

        accounts_scroll = QScrollArea()
        accounts_scroll.setWidgetResizable(True)
        accounts_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        accounts_scroll.setFrameShape(QFrame.NoFrame)

        self.accounts_container = QWidget()
        self.accounts_container.setObjectName("ScrollContent")
        self.accounts_list_layout = QVBoxLayout(self.accounts_container)
        self.accounts_list_layout.setContentsMargins(0, 4, 0, 4)
        self.accounts_list_layout.setSpacing(10)
        self.accounts_list_layout.setAlignment(Qt.AlignTop)
        accounts_scroll.setWidget(self.accounts_container)
        left_col.addWidget(accounts_scroll, stretch=1)

        layout.addLayout(left_col, stretch=1)

        skin_card = QFrame()
        skin_card.setObjectName("GlassCard")
        skin_card.setFixedWidth(245)
        skin_layout = QVBoxLayout(skin_card)
        skin_layout.setContentsMargins(16, 16, 16, 16)
        skin_layout.setSpacing(10)

        skin_tag = QLabel("3D ПЕРСОНАЖ")
        skin_tag.setAlignment(Qt.AlignCenter)
        skin_tag.setStyleSheet("font-size: 11px; font-weight: 800; color: #38bdf8; letter-spacing: 1.2px;")
        skin_layout.addWidget(skin_tag)

        self.skin_viewer = Skin3DViewer(skin_card)
        self.skin_viewer.setMinimumHeight(245)
        skin_layout.addWidget(self.skin_viewer, stretch=1)

        drag_hint = QLabel("↻ Потягніть мишкою • 2× клік — скинути")
        drag_hint.setAlignment(Qt.AlignCenter)
        drag_hint.setStyleSheet("color: #64748b; font-size: 11px;")
        skin_layout.addWidget(drag_hint)

        info_box = QFrame()
        info_box.setStyleSheet(
            "background-color: rgba(9, 13, 22, 0.7); border-radius: 10px; "
            "border: 1px solid rgba(56, 189, 248, 0.25);"
        )
        info_layout = QVBoxLayout(info_box)
        info_layout.setContentsMargins(10, 8, 10, 8)
        info_layout.setSpacing(2)

        self.skin_acc_badge_lbl = QLabel("АКТИВНИЙ АКАУНТ")
        self.skin_acc_badge_lbl.setAlignment(Qt.AlignCenter)
        self.skin_acc_badge_lbl.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #38bdf8; letter-spacing: 0.8px; "
            "border: none; background-color: transparent;"
        )
        info_layout.addWidget(self.skin_acc_badge_lbl)

        self.skin_nick_label = QLabel(self.config.get("username", "Player"))
        self.skin_nick_label.setAlignment(Qt.AlignCenter)
        self.skin_nick_label.setStyleSheet(
            "font-size: 17px; font-weight: 800; color: #ffffff; "
            "border: none; background-color: transparent;"
        )
        info_layout.addWidget(self.skin_nick_label)

        self.skin_status_label = QLabel("Оновлення...")
        self.skin_status_label.setObjectName("Hint")
        self.skin_status_label.setAlignment(Qt.AlignCenter)
        self.skin_status_label.setStyleSheet(
            "font-size: 11px; color: #7c8ba1; border: none; background-color: transparent;"
        )
        info_layout.addWidget(self.skin_status_label)
        skin_layout.addWidget(info_box)

        model_switch_row = QHBoxLayout()
        model_switch_row.setSpacing(6)

        self.active_classic_btn = QPushButton("Classic")
        self.active_slim_btn = QPushButton("Slim")
        for button, mode in (
            (self.active_classic_btn, "classic"),
            (self.active_slim_btn, "slim"),
        ):
            button.setCheckable(True)
            button.setMinimumHeight(30)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(
                """
                QPushButton {
                    background-color: #090d16;
                    border: 1px solid rgba(148, 163, 184, 0.25);
                    border-radius: 7px;
                    color: #94a3b8;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:checked {
                    background-color: rgba(14, 165, 233, 0.2);
                    border: 1px solid #38bdf8;
                    color: #f8fafc;
                }
                """
            )
            button.clicked.connect(
                lambda checked, selected=mode: self._on_active_skin_model_changed(selected)
                if checked
                else self._sync_skin_model_buttons()
            )
            model_switch_row.addWidget(button, stretch=1)
        skin_layout.addLayout(model_switch_row)

        upload_skin_btn = QPushButton("🖼 Змінити скін (.png)")
        upload_skin_btn.setObjectName("SecondaryBtn")
        upload_skin_btn.setCursor(Qt.PointingHandCursor)
        upload_skin_btn.clicked.connect(self._choose_custom_skin)
        skin_layout.addWidget(upload_skin_btn)

        avatar_btn = QPushButton("🖼 Змінити аватар")
        avatar_btn.setObjectName("SecondaryBtn")
        avatar_btn.setCursor(Qt.PointingHandCursor)
        avatar_btn.clicked.connect(lambda: self._on_avatar_clicked(avatar_btn))
        skin_layout.addWidget(avatar_btn)

        self.reset_skin_btn = QPushButton("↺ Скинути до нікнейму")
        self.reset_skin_btn.setObjectName("SecondaryBtn")
        self.reset_skin_btn.setCursor(Qt.PointingHandCursor)
        self.reset_skin_btn.clicked.connect(self._reset_custom_skin)
        self.reset_skin_btn.setVisible(bool(self.config.get("custom_skin_path")))
        skin_layout.addWidget(self.reset_skin_btn)

        layout.addWidget(skin_card)
        self._sync_skin_model_buttons()
        return page

    # === СТОРІНКА НАЛАШТУВАНЬ ===

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 22, 28, 24)
        outer.setSpacing(14)

        title = QLabel("Налаштування")
        title.setObjectName("SectionTitle")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_content.setObjectName("ScrollContent")
        layout = QVBoxLayout(scroll_content)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(16)

        game_card = QFrame()
        game_card.setObjectName("GlassCard")
        game_layout = QVBoxLayout(game_card)
        game_layout.setContentsMargins(22, 20, 22, 20)
        game_layout.setSpacing(14)

        max_ram = get_system_ram_gb()
        current_ram = min(self.config.get("ram_gb", 4), max_ram)

        ram_top = QHBoxLayout()
        self.ram_label = QLabel(f"Виділена оперативна пам'ять (ОЗУ) — доступно {max_ram} ГБ:")
        self.ram_label.setStyleSheet("font-weight: 700; font-size: 15px; color: #ffffff;")
        ram_top.addWidget(self.ram_label)
        ram_top.addStretch()

        self.ram_spinbox = QSpinBox()
        self.ram_spinbox.setMinimum(1)
        self.ram_spinbox.setMaximum(max_ram)
        self.ram_spinbox.setValue(current_ram)
        self.ram_spinbox.setSuffix(" ГБ")
        self.ram_spinbox.setFixedWidth(115)
        self.ram_spinbox.valueChanged.connect(self._on_ram_spinbox_changed)
        ram_top.addWidget(self.ram_spinbox)

        game_layout.addLayout(ram_top)

        self.ram_slider = QSlider(Qt.Horizontal)
        self.ram_slider.setMinimum(1)
        self.ram_slider.setMaximum(max_ram)
        self.ram_slider.setValue(current_ram)
        self.ram_slider.valueChanged.connect(self._on_ram_slider_changed)
        game_layout.addWidget(self.ram_slider)

        self.hide_on_launch_cb = QCheckBox(
            "Згортати лаунчер у системний трей після запуску Minecraft"
        )
        self.hide_on_launch_cb.setChecked(
            self.config.get("hide_to_tray_on_launch", True)
        )
        self.hide_on_launch_cb.setStyleSheet(
            "color: #cbd5e1; font-size: 13px; margin-top: 6px;"
        )
        self.hide_on_launch_cb.stateChanged.connect(
            self._on_hide_on_launch_changed
        )
        game_layout.addWidget(self.hide_on_launch_cb)

        layout.addWidget(game_card)

        upd_card = QFrame()
        upd_card.setObjectName("GlassCard")
        upd_layout = QHBoxLayout(upd_card)
        upd_layout.setContentsMargins(22, 18, 22, 18)
        upd_layout.setSpacing(14)

        upd_info_col = QVBoxLayout()
        upd_info_col.setSpacing(4)

        upd_title = QLabel(f"ОНОВЛЕННЯ ЛАУНЧЕРА  ·  ПОТОЧНА ВЕРСІЯ v{APP_VERSION}")
        upd_title.setStyleSheet("font-size: 12px; font-weight: 800; color: #38bdf8; letter-spacing: 1px;")
        upd_info_col.addWidget(upd_title)

        self.settings_update_status_lbl = QLabel("Перевірка наявності нової версії на GitHub...")
        self.settings_update_status_lbl.setObjectName("Hint")
        self.settings_update_status_lbl.setWordWrap(True)
        upd_info_col.addWidget(self.settings_update_status_lbl)

        upd_layout.addLayout(upd_info_col, stretch=1)

        self.check_update_btn = QPushButton("↻ Перевірити")
        self.check_update_btn.setObjectName("SecondaryBtn")
        self.check_update_btn.setCursor(Qt.PointingHandCursor)
        self.check_update_btn.clicked.connect(
            lambda: self._check_for_launcher_updates(manual=True)
        )
        upd_layout.addWidget(self.check_update_btn)

        self.install_update_btn = QPushButton("⬆ Оновити")
        self.install_update_btn.setObjectName("MsLoginBtn")
        self.install_update_btn.setCursor(Qt.PointingHandCursor)
        self.install_update_btn.setVisible(False)
        self.install_update_btn.clicked.connect(self._start_launcher_update_install)
        upd_layout.addWidget(self.install_update_btn)

        layout.addWidget(upd_card)
        layout.addStretch()

        scroll.setWidget(scroll_content)
        outer.addWidget(scroll)
        return page

    # === ЛОГІКА ОЗУ ТА АКАУНТІВ (MICROSOFT + ОФЛАЙН) ===

    def _on_ram_slider_changed(self, value: int):
        self.ram_spinbox.blockSignals(True)
        self.ram_spinbox.setValue(value)
        self.ram_spinbox.blockSignals(False)
        self.config["ram_gb"] = value
        save_config(self.config)

    def _on_ram_spinbox_changed(self, value: int):
        self.ram_slider.blockSignals(True)
        self.ram_slider.setValue(value)
        self.ram_slider.blockSignals(False)
        self.config["ram_gb"] = value
        save_config(self.config)

    def _on_hide_on_launch_changed(self, state: int):
        self.config["hide_to_tray_on_launch"] = bool(state)
        save_config(self.config)

    def _open_add_profile_dialog(self):
        limit_reached = self._get_offline_accounts_count() >= MAX_OFFLINE_ACCOUNTS
        dlg = AddProfileDialog(self, offline_limit_reached=limit_reached)
        if dlg.exec_() != QDialog.Accepted:
            return

        if dlg.result_mode == "microsoft":
            self._start_microsoft_login()
        elif dlg.result_mode == "offline":
            self._create_offline_account(
                dlg.nick_input.text().strip(),
                dlg.picked_skin_path,
                skin_model=dlg.skin_model,
            )

    def _start_microsoft_login(self):
        if self.ms_login_worker is not None and self.ms_login_worker.isRunning():
            return
        self.status_label.setText("Очікування входу через Microsoft у браузері...")
        self.ms_login_worker = MicrosoftLoginWorker()
        self.ms_login_worker.status_changed.connect(self.status_label.setText)
        self.ms_login_worker.login_finished.connect(self._on_microsoft_login_finished)
        self.ms_login_worker.start()

    def _on_microsoft_login_finished(self, success: bool, message: str, account_entry: dict):
        self.status_label.setText(message)

        if not success:
            StyledDialog.show_message(self, "Авторизація Microsoft", message, "warning")
            return

        accounts = self.config.get("accounts", [])
        account_entry.setdefault("skin_model", "classic")
        accounts = [a for a in accounts if a.get("uuid") != account_entry["uuid"]]
        accounts.append(account_entry)

        self.config["accounts"] = accounts
        self.config["username"] = account_entry["username"]
        self.config["account_type"] = "microsoft"
        self.config["account_uuid"] = account_entry["uuid"]
        self.config["custom_skin_path"] = ""
        self.config["custom_avatar_path"] = account_entry.get("avatar_path", "")
        save_config(self.config)

        self._sync_accounts_ui()
        self._refresh_skin_preview()
        StyledDialog.show_message(self, "Ліцензійний вхід", message, "success")

    def _create_offline_account(
        self,
        username: str,
        skin_path: str = "",
        skin_model: str = "classic",
    ):
        if self._get_offline_accounts_count() >= MAX_OFFLINE_ACCOUNTS:
            StyledDialog.show_message(
                self,
                "Ліміт акаунтів",
                f"Можна створити максимум {MAX_OFFLINE_ACCOUNTS} офлайн-акаунти. "
                "Видаліть один із наявних, щоб додати новий.",
                "warning",
            )
            return

        raw_nick = username.strip()
        if len(raw_nick) < 3 or len(raw_nick) > 16 or " " in raw_nick:
            StyledDialog.show_message(self, "Некоректний нікнейм", "Від 3 до 16 символів без пробілів.", "warning")
            return
        if skin_model not in ("classic", "slim"):
            skin_model = "classic"

        accounts = self.config.get("accounts", [])
        if any(
            acc["username"].lower() == raw_nick.lower() and acc.get("type", "offline") == "offline"
            for acc in accounts
        ):
            StyledDialog.show_message(self, "Акаунт вже існує", f"Офлайн-акаунт «{raw_nick}» вже створено.", "info")
            return

        stored_skin_path = (import_skin_to_storage(skin_path) or skin_path) if skin_path else ""
        new_acc = make_offline_account(raw_nick, stored_skin_path)
        new_acc["skin_model"] = skin_model
        accounts.append(new_acc)
        self.config["accounts"] = accounts
        self.config["username"] = new_acc["username"]
        self.config["account_type"] = "offline"
        self.config["account_uuid"] = new_acc["uuid"]
        self.config["custom_skin_path"] = new_acc["skin_path"]
        self.config["custom_avatar_path"] = ""
        save_config(self.config)

        self._sync_accounts_ui()
        self._refresh_skin_preview()

    def _get_offline_accounts_count(self) -> int:
        accounts = self.config.get("accounts", [])
        return sum(1 for account in accounts if account.get("type", "offline") != "microsoft")

    def _select_account(self, account_uuid: str):
        if account_uuid == self.config.get("account_uuid"):
            return
        accounts = self.config.get("accounts", [])
        target = next((a for a in accounts if a.get("uuid") == account_uuid), None)
        if not target:
            return
        self.config["username"] = target["username"]
        self.config["account_type"] = target.get("type", "offline")
        self.config["account_uuid"] = target.get("uuid", "")
        self.config["custom_skin_path"] = target.get("skin_path", "")
        self.config["custom_avatar_path"] = target.get("avatar_path", "")
        save_config(self.config)
        self._sync_accounts_ui()
        self._refresh_skin_preview()

    def _get_active_account(self):
        active_uuid = self.config.get("account_uuid", "")
        active_name = self.config.get("username", "")
        return next(
            (
                account
                for account in self.config.get("accounts", [])
                if (active_uuid and account.get("uuid") == active_uuid)
                or (not active_uuid and account.get("username") == active_name)
            ),
            None,
        )

    def _on_active_skin_model_changed(self, mode: str):
        if mode not in ("classic", "slim"):
            return

        account = self._get_active_account()
        if account is not None:
            account["skin_model"] = mode
            save_config(self.config)

        self.active_classic_btn.setChecked(mode == "classic")
        self.active_slim_btn.setChecked(mode == "slim")
        self.skin_viewer.set_slim(mode == "slim")

    def _sync_skin_model_buttons(self):
        account = self._get_active_account()
        mode = account.get("skin_model", "classic") if account else "classic"
        self.active_classic_btn.setChecked(mode == "classic")
        self.active_slim_btn.setChecked(mode == "slim")
        self.skin_viewer.set_slim(mode == "slim")

    def _delete_account(self, account_uuid: str):
        accounts = self.config.get("accounts", [])
        if len(accounts) <= 1:
            return

        target = next((a for a in accounts if a.get("uuid") == account_uuid), None)
        if target and target.get("type") == "microsoft":
            delete_ms_tokens(account_uuid)

        accounts = [a for a in accounts if a.get("uuid") != account_uuid]
        self.config["accounts"] = accounts
        if self.config.get("account_uuid") == account_uuid or not any(
            a.get("username") == self.config.get("username") for a in accounts
        ):
            first = accounts[0]
            self.config["username"] = first["username"]
            self.config["account_type"] = first.get("type", "offline")
            self.config["account_uuid"] = first.get("uuid", "")
            self.config["custom_skin_path"] = first.get("skin_path", "")
            self.config["custom_avatar_path"] = first.get("avatar_path", "")
        save_config(self.config)
        self._sync_accounts_ui()
        self._refresh_skin_preview()

    def _set_account_head(self, label: QLabel, pixmap: QPixmap, username: str):
        if pixmap.isNull():
            label.setPixmap(QPixmap())
            label.setText(self._get_initial(username))
            label.setStyleSheet(
                "background-color: #0284c7; color: #ffffff; font-size: 16px; "
                "font-weight: 800; border-radius: 10px;"
            )
            return

        label.setText("")
        label.setPixmap(pixmap.scaled(44, 44, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        label.setStyleSheet(
            "background-color: #090d16; border-radius: 10px; "
            "border: 1px solid rgba(56, 189, 248, 0.4);"
        )

    def _fetch_profile_skin(self, account_uuid: str, username: str):
        if not account_uuid or account_uuid in self._profile_skin_images or account_uuid in self._profile_skin_workers:
            return

        worker = SkinFetchWorker(username=username)
        worker.setProperty("account_uuid", account_uuid)
        worker.skin_texture_loaded.connect(self._on_profile_skin_worker_loaded)
        worker.finished.connect(self._on_profile_skin_worker_finished)
        self._profile_skin_workers[account_uuid] = worker
        worker.start()

    def _on_profile_skin_worker_loaded(self, skin_img: QImage, status: str):
        worker = self.sender()
        if worker is None:
            return
        account_uuid = worker.property("account_uuid")
        self._on_profile_skin_loaded(account_uuid, skin_img, status)

    def _on_profile_skin_loaded(self, account_uuid: str, skin_img: QImage, status: str):
        if skin_img.isNull() or status.startswith("Стандартний скін"):
            return
        self._profile_skin_images[account_uuid] = skin_img
        label = self._account_avatar_labels.get(account_uuid)
        if label is not None:
            pixmap = render_skin_head_pixmap(skin_img, size=44)
            username = next(
                (
                    acc.get("username", "Player")
                    for acc in self.config.get("accounts", [])
                    if acc.get("uuid") == account_uuid
                ),
                "Player",
            )
            self._set_account_head(label, pixmap, username)

    def _on_profile_skin_worker_finished(self):
        worker = self.sender()
        if worker is None:
            return
        account_uuid = worker.property("account_uuid")
        worker = self._profile_skin_workers.pop(account_uuid, None)
        if worker is not None:
            worker.deleteLater()

    def _fetch_missing_profile_skins(self):
        for account in self.config.get("accounts", []):
            account_uuid = account.get("uuid", "")
            avatar_path = account.get("avatar_path", "")
            skin_path = account.get("skin_path", "")
            if (
                account_uuid
                and account_uuid != self.config.get("account_uuid")
                and not (avatar_path and Path(avatar_path).exists())
                and not (skin_path and Path(skin_path).exists())
            ):
                self._fetch_profile_skin(account_uuid, account.get("username", ""))

    def _sync_accounts_ui(self):
        accounts = self.config.get("accounts", [])
        accounts_updated = False
        for account in accounts:
            if "skin_model" not in account:
                account["skin_model"] = "classic"
                accounts_updated = True
        if accounts_updated:
            save_config(self.config)

        active_name = self.config.get("username", "Player")
        active_uuid = self.config.get("account_uuid", "")
        active_type = self.config.get("account_type", "offline")

        self.skin_nick_label.setText(active_name)
        self.side_nick_label.setText(active_name)
        self.side_nick_label.setToolTip(active_name)
        self._sync_skin_model_buttons()
        self._update_profile_avatar()
        self.reset_skin_btn.setVisible(bool(self.config.get("custom_skin_path")))

        if active_type == "microsoft":
            self.side_status_dot.setStyleSheet(
                "color: #22c55e; font-size: 9px; border: none; background: transparent;"
            )
            self.profile_box.setToolTip(f"Профілі та 3D-скін · Microsoft · {active_name}")
            self.skin_acc_badge_lbl.setText("ЛІЦЕНЗІЯ MICROSOFT")
            self.skin_acc_badge_lbl.setStyleSheet(
                "font-size: 9px; font-weight: 800; color: #10b981; letter-spacing: 1px; "
                "border: none; background-color: transparent;"
            )
        else:
            self.side_status_dot.setStyleSheet(
                "color: #38bdf8; font-size: 9px; border: none; background: transparent;"
            )
            self.profile_box.setToolTip(f"Профілі та 3D-скін · Офлайн · {active_name}")
            self.skin_acc_badge_lbl.setText("АКТИВНИЙ АКАУНТ")
            self.skin_acc_badge_lbl.setStyleSheet(
                "font-size: 9px; font-weight: 800; color: #38bdf8; letter-spacing: 1px; "
                "border: none; background-color: transparent;"
            )

        while self.accounts_list_layout.count():
            item = self.accounts_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._account_avatar_labels = {}

        if not accounts:
            empty_label = QLabel("Профілі ще не додані. Натисніть «+ Додати профіль».")
            empty_label.setObjectName("Hint")
            empty_label.setWordWrap(True)
            empty_label.setAlignment(Qt.AlignCenter)
            self.accounts_list_layout.addWidget(empty_label)

        for acc in accounts:
            acc_uuid = acc.get("uuid", "")
            acc_type = acc.get("type", "offline")
            is_active = (acc_uuid == active_uuid) if active_uuid else (acc["username"] == active_name)

            row = ClickableFrame()
            row.setObjectName("AccountRow")
            row.setProperty("selected", is_active)
            row.setCursor(Qt.PointingHandCursor)
            row.setToolTip("Обрати цей профіль")
            row.clicked.connect(lambda u=acc_uuid: self._select_account(u))
            row.setFixedHeight(74)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(10, 6, 10, 6)
            row_layout.setSpacing(8)

            head_label = QLabel()
            head_label.setFixedSize(44, 44)
            head_label.setAlignment(Qt.AlignCenter)
            row_layout.addWidget(head_label)

            avatar_path = acc.get("avatar_path", "")
            skin_path = acc.get("skin_path", "")
            head_pixmap = QPixmap()
            if avatar_path and Path(avatar_path).exists():
                head_pixmap = QPixmap(avatar_path)
            if head_pixmap.isNull() and skin_path and Path(skin_path).exists():
                head_pixmap = render_skin_head_pixmap(QImage(skin_path), size=44)
            if head_pixmap.isNull() and acc_uuid in self._profile_skin_images:
                head_pixmap = render_skin_head_pixmap(self._profile_skin_images[acc_uuid], size=44)
            if head_pixmap.isNull() and is_active and not self._current_skin_image.isNull():
                head_pixmap = render_skin_head_pixmap(self._current_skin_image, size=44)

            username = acc.get("username", "Player")
            self._set_account_head(head_label, head_pixmap, username)
            self._account_avatar_labels[acc_uuid] = head_label

            info_col = QVBoxLayout()
            info_col.setSpacing(2)

            type_tag = "🪟 Microsoft" if acc_type == "microsoft" else "Офлайн"
            name_lbl = QLabel(f"{username}   [{type_tag}]   {'✓ Активний' if is_active else ''}")
            name_lbl.setMinimumWidth(0)
            name_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            name_lbl.setStyleSheet(
                "font-weight: 700; color: #38bdf8;" if is_active else "font-weight: 600; color: #f1f5f9;"
            )
            info_col.addWidget(name_lbl)

            uuid_short = acc_uuid[:18]
            skin_info = (
                f"Скін: {Path(acc['skin_path']).name}"
                if acc.get("skin_path")
                else ("Ліцензійний скін" if acc_type == "microsoft" else "Скін: за нікнеймом")
            )
            meta_lbl = QLabel(f"UUID: {uuid_short}...  |  {skin_info}")
            meta_lbl.setObjectName("Hint")
            meta_lbl.setMinimumWidth(0)
            meta_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            info_col.addWidget(meta_lbl)
            row_layout.addLayout(info_col, stretch=1)
            actions_col = QVBoxLayout()
            actions_col.setSpacing(2)

            del_btn = QPushButton("Видалити")
            del_btn.setObjectName("DangerBtn")
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.setStyleSheet("padding: 2px 6px; font-size: 10px;")
            del_btn.clicked.connect(lambda _, u=acc_uuid: self._delete_account(u))
            actions_col.addWidget(del_btn)
            row_layout.addLayout(actions_col)

            self.accounts_list_layout.addWidget(row)

        self.accounts_list_layout.addStretch()
        if self.stack.currentIndex() == 4:
            self._fetch_missing_profile_skins()

    def _refresh_skin_preview(self):
        username = self.config.get("username", "Steve")
        custom_path = self.config.get("custom_skin_path", "")
        if custom_path and not Path(custom_path).exists():
            custom_path = ""
            self.config["custom_skin_path"] = ""
            save_config(self.config)

        self.skin_status_label.setText("Оновлення...")
        self.skin_worker = SkinFetchWorker(username=username, custom_skin_path=custom_path)
        active_uuid = self.config.get("account_uuid", "")
        self.skin_worker.setProperty("account_uuid", active_uuid)
        self.skin_worker.skin_texture_loaded.connect(self._on_skin_texture_loaded)
        self.skin_worker.start()

    def _on_skin_texture_loaded(self, skin_img: QImage, status_text: str):
        worker = self.sender()
        account_uuid = (
            worker.property("account_uuid")
            if worker is not None
            else self.config.get("account_uuid", "")
        )
        if account_uuid != self.config.get("account_uuid", ""):
            self._on_profile_skin_loaded(account_uuid, skin_img, status_text)
            return

        self._current_skin_image = skin_img
        self.skin_status_label.setText(status_text)
        self.skin_viewer.set_skin_image(skin_img)
        self._sync_skin_model_buttons()
        active_uuid = self.config.get("account_uuid", "")
        if active_uuid and not skin_img.isNull():
            self._profile_skin_images[active_uuid] = skin_img
            head_label = self._account_avatar_labels.get(active_uuid)
            if head_label is not None:
                head_pixmap = render_skin_head_pixmap(skin_img, size=44)
                self._set_account_head(head_label, head_pixmap, self.config.get("username", "Player"))
        self._update_profile_avatar()

    def _on_avatar_clicked(self, anchor=None):
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #0f1624;
                border: 1px solid #38bdf8;
                border-radius: 10px;
                padding: 6px;
                color: #f8fafc;
            }
            QMenu::item {
                padding: 8px 14px;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 600;
            }
            QMenu::item:selected {
                background-color: #0284c7;
                color: #ffffff;
            }
            """
        )
        pick_img_action = menu.addAction("🖼  Обрати зображення аватара...")
        use_head_action = menu.addAction("🧑  Використовувати голову скіна")

        anchor = anchor or self.avatar_badge
        action = menu.exec_(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))
        if action == pick_img_action:
            self._choose_custom_avatar()
        elif action == use_head_action:
            self._use_skin_head_as_avatar()

    def _choose_custom_avatar(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Оберіть зображення для аватара", "", "Зображення (*.png *.jpg *.jpeg *.webp)"
        )
        if not file_path:
            return

        stored_path = import_avatar_to_storage(file_path) or file_path
        active_uuid = self.config.get("account_uuid")
        for acc in self.config.get("accounts", []):
            if acc.get("uuid") == active_uuid:
                acc["avatar_path"] = stored_path
        self.config["custom_avatar_path"] = stored_path
        save_config(self.config)
        self._sync_accounts_ui()

    def _use_skin_head_as_avatar(self):
        active_uuid = self.config.get("account_uuid")
        for acc in self.config.get("accounts", []):
            if acc.get("uuid") == active_uuid:
                acc["avatar_path"] = ""
        self.config["custom_avatar_path"] = ""
        save_config(self.config)
        self._sync_accounts_ui()

    def _update_profile_avatar(self):
        active_name = self.config.get("username", "Player")
        active_uuid = self.config.get("account_uuid", "")
        avatar_path = self.config.get("custom_avatar_path", "")

        for acc in self.config.get("accounts", []):
            if acc.get("uuid") == active_uuid:
                avatar_path = acc.get("avatar_path", "")
                break

        if avatar_path and Path(avatar_path).exists():
            pix = QPixmap(avatar_path)
            if not pix.isNull():
                scaled = pix.scaled(
                    22, 22,
                    Qt.KeepAspectRatioByExpanding,
                    Qt.SmoothTransformation,
                )
                self.avatar_badge.setText("")
                self.avatar_badge.setIcon(QIcon(scaled))
                self.avatar_badge.setIconSize(QSize(22, 22))
                self.avatar_badge.setStyleSheet(
                    "background-color: #090d16; border-radius: 0px; "
                    "border: 1px solid #38bdf8; padding: 0px;"
                )
                return

        head_pix = render_skin_head_pixmap(self._current_skin_image, size=22)
        if not head_pix.isNull():
            self.avatar_badge.setText("")
            self.avatar_badge.setIcon(QIcon(head_pix))
            self.avatar_badge.setIconSize(QSize(22, 22))
            self.avatar_badge.setStyleSheet(
                "background-color: #090d16; border-radius: 0px; "
                "border: 1px solid rgba(56, 189, 248, 0.55); padding: 0px;"
            )
            return

        self.avatar_badge.setIcon(QIcon())
        self.avatar_badge.setText(self._get_initial(active_name))
        self.avatar_badge.setStyleSheet(
            "background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0ea5e9, stop:1 #10b981);"
            "color: #ffffff; font-size: 11px; font-weight: 800; border-radius: 0px; "
            "border: 1px solid rgba(56, 189, 248, 0.45); padding: 0px;"
        )

    def _choose_custom_skin(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Оберіть скін", "", "Зображення PNG (*.png)")
        if file_path:
            stored_path = import_skin_to_storage(file_path) or file_path
            active_uuid = self.config.get("account_uuid")
            for acc in self.config.get("accounts", []):
                if acc.get("uuid") == active_uuid:
                    acc["skin_path"] = stored_path
            self.config["custom_skin_path"] = stored_path
            save_config(self.config)
            self._sync_accounts_ui()
            self._refresh_skin_preview()

    def _reset_custom_skin(self):
        active_uuid = self.config.get("account_uuid")
        for acc in self.config.get("accounts", []):
            if acc.get("uuid") == active_uuid:
                acc["skin_path"] = ""
        self.config["custom_skin_path"] = ""
        save_config(self.config)
        self._sync_accounts_ui()
        self._refresh_skin_preview()

    def _open_game_folder(self):
        GAME_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(GAME_DIR)))

    def _open_mods_folder(self, version_id: str = ""):
        target_ver = version_id or self.config.get("version", "")
        instance_dir = get_version_game_dir(target_ver)
        mods_dir = instance_dir / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(mods_dir)))

    def _switch_page(self, index: int):
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if index == 5:
            self.refresh_version_workspace()

        if index == 4:
            self.profile_box.setStyleSheet(
                """
                QFrame#TopProfileBox {
                    background-color: rgba(14, 165, 233, 0.22);
                    border: 1px solid #38bdf8;
                    border-radius: 0px;
                }
                """
            )
            self._fetch_missing_profile_skins()
        else:
            self.profile_box.setStyleSheet(
                """
                QFrame#TopProfileBox {
                    background-color: rgba(15, 22, 36, 0.85);
                    border: 1px solid rgba(56, 189, 248, 0.35);
                    border-radius: 0px;
                }
                QFrame#TopProfileBox:hover {
                    background-color: rgba(30, 41, 59, 0.95);
                    border: 1px solid #38bdf8;
                }
                """
            )

        if index == 2:
            if self._catalog_mode == "installed":
                self._sync_installed_mods_ver_combo()
            elif self._catalog_mode == "mod":
                self._apply_active_pack_filters_to_catalog()
                self._search_modrinth_catalog()

    def refresh_sidebar_versions(self):
        if not hasattr(self, "side_versions_layout"):
            return

        self.sidebar.clear_version_buttons()
        self._sidebar_version_buttons = {}
        while self.side_versions_layout.count():
            item = self.side_versions_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        aliases = self.config.get("version_aliases", {})
        active_version = self.config.get("version", "")
        for ver_id in sorted(self.installed_versions, reverse=True):
            display_name = self._get_version_display_name(ver_id)
            alias = aliases.get(ver_id, "").strip()
            _, loader = detect_profile_mc_and_loader(ver_id, alias)
            if alias and ("(" in alias or "pack" in ver_id.lower()):
                icon_text = "📦"
            elif loader == "fabric":
                icon_text = "🧩"
            elif loader in ("forge", "neoforge"):
                icon_text = "⚒"
            elif loader == "quilt":
                icon_text = "🧶"
            else:
                icon_text = "🟩"

            button = QPushButton()
            button.setObjectName("SidebarVersionBtn")
            button.setCheckable(True)
            button.setChecked(ver_id == active_version)
            button.setFixedHeight(40)
            button.setCursor(Qt.PointingHandCursor)
            button.setEnabled(
                not self._is_game_running or ver_id == active_version
            )
            button.setContextMenuPolicy(Qt.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda position, selected_version=ver_id, version_button=button:
                self._show_sidebar_version_menu(selected_version, version_button, position)
            )

            icon_path = GAME_DIR / "versions" / ver_id / "icon.png"
            version_icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
            has_icon = not version_icon.isNull()
            if has_icon:
                button.setIcon(version_icon)
                button.setIconSize(QSize(26, 26))

            button.clicked.connect(
                lambda _, selected_version=ver_id:
                self._select_version_from_sidebar(selected_version)
            )
            self.sidebar.register_version_button(
                button,
                "" if has_icon else icon_text,
                display_name,
                has_icon,
            )
            self.side_versions_layout.addWidget(button)
            self._sidebar_version_buttons[ver_id] = button

        self._update_workspace_version_title()
        if hasattr(self, "sidebar_add_version_btn"):
            self.sidebar_add_version_btn.setEnabled(
                not self._is_game_running
                and not (self.loader_worker is not None and self.loader_worker.isRunning())
            )

    def _sync_sidebar_version_selection(self):
        active_version = self.config.get("version", "")
        for ver_id, button in self._sidebar_version_buttons.items():
            button.setChecked(ver_id == active_version)
            button.setEnabled(
                not self._is_game_running or ver_id == active_version
            )

    def _select_version_from_sidebar(self, ver_id: str):
        if self._is_game_running:
            if ver_id != self.config.get("version", ""):
                return
        elif ver_id != self.config.get("version", ""):
            self._select_version_from_manager(ver_id)
        self._sync_sidebar_version_selection()
        self._switch_page(5)

    def _open_add_version_dialog(self):
        if self._is_game_running:
            return

        if self.loader_worker is not None and self.loader_worker.isRunning():
            StyledDialog.show_message(
                self,
                "Встановлення вже триває",
                "Зачекай, доки завершиться поточне встановлення версії або ядра.",
                "info",
            )
            return

        mc_versions = list(self.available_mc_versions)
        if not mc_versions and hasattr(self, "loader_mc_version_combo"):
            mc_versions = [
                self.loader_mc_version_combo.itemText(index)
                for index in range(self.loader_mc_version_combo.count())
            ]
        if not mc_versions:
            mc_versions = [self.config.get("version", "1.20.4")]

        dialog = AddVersionDialog(mc_versions, self)
        if dialog.exec_() != QDialog.Accepted:
            return

        mc_version = dialog.selected_version
        if dialog.selected_loader == "vanilla" and mc_version in self.installed_versions:
            if dialog.custom_name:
                aliases = self.config.get("version_aliases", {})
                aliases[mc_version] = dialog.custom_name
                self.config["version_aliases"] = aliases
                save_config(self.config)
                self._update_workspace_version_title()
                self._refresh_installed_versions_manager()
                self.refresh_sidebar_versions()
            self._select_version_from_sidebar(mc_version)
            return

        self._pending_version_alias = dialog.custom_name
        self.sidebar_add_version_btn.setEnabled(False)
        for button in self.loader_buttons:
            button.setEnabled(False)
        self.loader_progress_bar.setValue(0)
        self.loader_status_label.setText(
            f"Підготовка {dialog.selected_loader.capitalize()} для Minecraft {mc_version}..."
        )
        self.status_label.setText(self.loader_status_label.text())

        self.loader_worker = ModLoaderInstallWorker(
            loader_type=dialog.selected_loader,
            mc_version=mc_version,
            loader_version=dialog.selected_loader_version,
        )
        self.loader_worker.status_changed.connect(self.loader_status_label.setText)
        self.loader_worker.status_changed.connect(self.status_label.setText)
        self.loader_worker.progress_changed.connect(self._on_loader_progress)
        self.loader_worker.install_finished.connect(self._on_loader_finished)
        self.loader_worker.start()

    def _load_versions(self):
        self.version_worker = VersionFetchWorker(include_snapshots=False)
        self.version_worker.versions_loaded.connect(self._on_versions_loaded)
        self.version_worker.start()

    def _show_sidebar_version_menu(self, ver_id: str, button: QPushButton, position: QPoint):
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #0f1624;
                border: 1px solid #38bdf8;
                border-radius: 10px;
                padding: 6px;
                color: #f8fafc;
            }
            QMenu::item {
                padding: 8px 14px;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 600;
            }
            QMenu::item:selected {
                background-color: #0284c7;
                color: #ffffff;
            }
            """
        )
        pick_action = menu.addAction("🖼  Обрати власну іконку...")
        reset_action = menu.addAction("↺  Скинути іконку за замовчуванням")

        action = menu.exec_(button.mapToGlobal(position))
        if action == pick_action:
            self._choose_custom_version_icon(ver_id)
        elif action == reset_action:
            self._reset_custom_version_icon(ver_id)

    def _update_workspace_version_title(self):
        if not hasattr(self, "ws_ver_title"):
            return

        ver_id = self.config.get("version", "").strip()
        self.ws_ver_title.setText(
            self._get_version_display_name(ver_id)
            if ver_id
            else "Версію не обрано"
        )

    def _get_folder_view_mode(self, folder_name: str) -> str:
        defaults = {
            "mods": "list",
            "resourcepacks": "list",
            "shaderpacks": "list",
            "screenshots": "grid",
        }
        view_modes = self.config.get("ws_view_modes", {})
        mode = view_modes.get(folder_name, defaults.get(folder_name, "list"))
        return mode if mode in ("list", "grid", "large") else defaults.get(folder_name, "list")

    def _set_folder_view_mode(self, folder_name: str, mode: str):
        if mode not in ("list", "grid", "large"):
            return

        view_modes = self.config.setdefault("ws_view_modes", {})
        if not isinstance(view_modes, dict):
            view_modes = {}
            self.config["ws_view_modes"] = view_modes
        view_modes[folder_name] = mode
        if folder_name == "screenshots":
            self.config["screenshots_view_mode"] = mode
        save_config(self.config)
        for button_mode, button in self.ws_view_buttons.get(folder_name, {}).items():
            button.setChecked(button_mode == mode)

        folder_list = self.ws_folder_lists.get(folder_name)
        if folder_list is None:
            return
        if folder_name == "mods":
            for mod_list in (self.mods_enabled_list, self.mods_disabled_list):
                self._apply_folder_view_style(mod_list, folder_name, mode)
        else:
            self._apply_folder_view_style(folder_list, folder_name, mode)

        ver_id = self.config.get("version", "").strip()
        if ver_id:
            self._populate_workspace_folder(ver_id, folder_name, folder_list)

    @staticmethod
    def _apply_folder_view_style(
        folder_list: QListWidget,
        folder_name: str,
        mode: str,
    ):
        if mode not in ("list", "grid", "large"):
            mode = "grid" if folder_name == "screenshots" else "list"

        folder_list.setMovement(QListWidget.Static)
        folder_list.setWordWrap(mode != "list")
        if mode == "list":
            folder_list.setViewMode(QListWidget.ListMode)
            folder_list.setWrapping(False)
            folder_list.setFlow(QListWidget.TopToBottom)
            icon_size = (
                QSize(96, 54)
                if folder_name == "screenshots"
                else QSize(36, 36) if folder_name == "mods"
                else QSize(32, 32)
            )
            folder_list.setIconSize(icon_size)
            folder_list.setGridSize(QSize())
            folder_list.setSpacing(4)
            return

        folder_list.setViewMode(QListWidget.IconMode)
        folder_list.setWrapping(True)
        folder_list.setFlow(QListWidget.LeftToRight)
        folder_list.setSpacing(10 if mode == "large" else 8)

        if folder_name == "screenshots":
            if mode == "large":
                folder_list.setIconSize(QSize(320, 180))
                folder_list.setGridSize(QSize(344, 224))
            else:
                folder_list.setIconSize(QSize(192, 108))
                folder_list.setGridSize(QSize(212, 148))
        elif folder_name == "mods":
            if mode == "large":
                folder_list.setIconSize(QSize(56, 56))
                folder_list.setGridSize(QSize(210, 178))
            else:
                folder_list.setIconSize(QSize(42, 42))
                folder_list.setGridSize(QSize(156, 142))
        elif mode == "large":
            folder_list.setIconSize(QSize(96, 96))
            folder_list.setGridSize(QSize(185, 160))
        else:
            folder_list.setIconSize(QSize(64, 64))
            folder_list.setGridSize(QSize(145, 126))

    def _populate_screenshots_list(
        self,
        folder_list: QListWidget,
        screenshots_dir: Path,
    ):
        folder_list.clear()
        if not screenshots_dir.is_dir():
            folder_list.addItem("Папка «screenshots» ще не створена.")
            return

        try:
            entries = sorted(
                screenshots_dir.iterdir(),
                key=lambda entry: entry.name.casefold(),
            )
        except OSError as exc:
            folder_list.addItem(f"Не вдалося прочитати папку: {exc}")
            return

        image_extensions = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
        screenshots = [
            entry
            for entry in entries
            if entry.is_file() and entry.suffix.lower() in image_extensions
        ]
        if not screenshots:
            folder_list.addItem("У папці «screenshots» поки немає зображень.")
            return

        mode = self._get_folder_view_mode("screenshots")
        thumb_sizes = {
            "list": QSize(96, 54),
            "grid": QSize(192, 108),
            "large": QSize(320, 180),
        }
        thumb_size = thumb_sizes.get(mode, thumb_sizes["grid"])
        for entry in screenshots:
            item = QListWidgetItem(entry.name)
            item.setData(Qt.UserRole, str(entry))
            item.setToolTip(str(entry))
            pixmap = QPixmap(str(entry))
            if not pixmap.isNull():
                item.setIcon(
                    QIcon(
                        pixmap.scaled(
                            thumb_size,
                            Qt.KeepAspectRatio,
                            Qt.SmoothTransformation,
                        )
                    )
                )
            if mode != "list":
                item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
            folder_list.addItem(item)

    def refresh_version_workspace(self):
        if not hasattr(self, "ws_folder_lists"):
            return

        self._update_workspace_version_title()
        ver_id = self.config.get("version", "").strip()
        for folder_name, folder_list in self.ws_folder_lists.items():
            if not ver_id:
                if folder_name == "mods":
                    self.mods_enabled_list.clear()
                    self.mods_disabled_list.clear()
                    message = "Спочатку виберіть версію на бічній панелі."
                    self.mods_enabled_list.addItem(message)
                    self.mods_disabled_list.addItem(message)
                    self._update_mods_counts(0, 0)
                    continue
                folder_list.clear()
                folder_list.addItem("Спочатку виберіть версію на бічній панелі.")
                continue
            self._populate_workspace_folder(ver_id, folder_name, folder_list)

    def _populate_workspace_folder(
        self,
        ver_id: str,
        folder_name: str,
        folder_list: QListWidget,
    ):
        folder_list.clear()
        target_dir = get_version_game_dir(ver_id) / folder_name
        if folder_name == "mods":
            self._populate_version_mods(ver_id, target_dir)
            return
        if folder_name == "screenshots":
            self._populate_screenshots_list(folder_list, target_dir)
            return

        if not target_dir.is_dir():
            folder_list.addItem(f"Папка «{folder_name}» ще не створена.")
            return

        try:
            entries = sorted(target_dir.iterdir(), key=lambda entry: entry.name.casefold())
        except OSError as exc:
            folder_list.addItem(f"Не вдалося прочитати папку: {exc}")
            return

        if not entries:
            folder_list.addItem(f"Папка «{folder_name}» поки порожня.")
            return

        mode = self._get_folder_view_mode(folder_name)
        pack_icon_size = {
            "list": 32,
            "grid": 64,
            "large": 96,
        }[mode]
        for entry in entries:
            item = QListWidgetItem(entry.name)
            item.setData(Qt.UserRole, str(entry))
            item.setToolTip(str(entry))
            if folder_name in ("resourcepacks", "shaderpacks"):
                icon = extract_pack_icon(entry, size=pack_icon_size)
                if not icon.isNull():
                    item.setIcon(icon)
            if mode != "list":
                item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
            folder_list.addItem(item)

    def _populate_version_mods(self, ver_id: str, mods_dir: Path):
        self.mods_enabled_list.clear()
        self.mods_disabled_list.clear()
        enabled_count = 0
        disabled_count = 0

        if not mods_dir.is_dir():
            self.mods_enabled_list.addItem("Папка «mods» ще не створена.")
            self.mods_disabled_list.addItem("Папка «mods» ще не створена.")
            self._update_mods_counts(0, 0)
            return

        mode = self._get_folder_view_mode("mods")
        item_sizes = {
            "list": QSize(0, 58),
            "grid": QSize(144, 130),
            "large": QSize(198, 166),
        }
        for mod in list_mods_for_version(ver_id):
            enabled = mod["enabled"]
            target_list = (
                self.mods_enabled_list if enabled else self.mods_disabled_list
            )
            if enabled:
                enabled_count += 1
            else:
                disabled_count += 1

            item = QListWidgetItem()
            item.setSizeHint(item_sizes[mode])
            item.setToolTip(mod["filename"])
            target_list.addItem(item)
            target_list.setItemWidget(
                item,
                self._build_version_mod_row(mod, mode),
            )

        if enabled_count == 0:
            self.mods_enabled_list.addItem("Немає увімкнених модів.")
        if disabled_count == 0:
            self.mods_disabled_list.addItem("Немає вимкнених модів.")
        self._update_mods_counts(enabled_count, disabled_count)

    def _update_mods_counts(self, enabled_count: int, disabled_count: int):
        total = enabled_count + disabled_count
        self.mods_count_label.setText(
            f"Увімкнено: {enabled_count}  •  "
            f"Вимкнено: {disabled_count}  •  Всього: {total}"
        )
        self.mods_subtabs.setTabText(0, f"Увімкнені ({enabled_count})")
        self.mods_subtabs.setTabText(1, f"Вимкнені ({disabled_count})")
        mods_tab_index = self.ws_tabs.indexOf(self.mods_workspace_tab)
        if mods_tab_index >= 0:
            self.ws_tabs.setTabText(mods_tab_index, f"🧩 Моди ({total})")

    def _build_version_mod_row(self, mod: dict, mode: str) -> QWidget:
        enabled = mod["enabled"]
        is_grid = mode in ("grid", "large")
        icon_size = 56 if mode == "large" else 42 if mode == "grid" else 36

        row = QFrame()
        row.setObjectName("AccountRow")
        row.setProperty("selected", enabled)
        row.setStyleSheet(
            "QFrame#AccountRow { background-color: rgba(15, 22, 36, 0.72); "
            "border: 1px solid rgba(148, 163, 184, 0.16); border-radius: 8px; }"
            if is_grid
            else "QFrame#AccountRow { background: transparent; border: none; }"
        )

        icon_label = QLabel()
        icon_label.setFixedSize(icon_size, icon_size)
        icon_label.setAlignment(Qt.AlignCenter)
        pixmap = QPixmap()
        if mod["icon_bytes"] and pixmap.loadFromData(mod["icon_bytes"]):
            icon_label.setPixmap(
                pixmap.scaled(
                    icon_size,
                    icon_size,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
            )
            icon_label.setStyleSheet("border: none;")
        else:
            icon_label.setText("🧩" if enabled else "💤")
            icon_label.setStyleSheet(
                f"font-size: {max(16, icon_size // 2)}px; color: #64748b; border: none;"
            )

        version_text = f"v{mod['mod_version']}" if mod["mod_version"] else ""
        name_label = QLabel(
            "  ".join(part for part in (mod["name"], version_text) if part)
        )
        name_label.setStyleSheet(
            "font-weight: 700; font-size: 11px; color: #e2e8f0; border: none;"
            if enabled and is_grid
            else "font-weight: 600; font-size: 11px; color: #64748b; border: none;"
            if is_grid
            else "font-weight: 700; font-size: 14px; color: #ffffff; border: none;"
            if enabled
            else "font-weight: 600; font-size: 14px; color: #64748b; border: none;"
        )

        toggle_btn = QPushButton("Увімкнено" if enabled else "Вимкнено")
        toggle_btn.setCursor(Qt.PointingHandCursor)
        toggle_btn.setFixedHeight(28 if not is_grid else 26)
        toggle_btn.setStyleSheet(
            "QPushButton { background-color: rgba(16, 185, 129, 0.2); "
            "border: 1px solid #10b981; border-radius: 6px; color: #34d399; "
            "font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background-color: rgba(16, 185, 129, 0.32); }"
            if enabled
            else "QPushButton { background-color: rgba(100, 116, 139, 0.18); "
            "border: 1px solid #475569; border-radius: 6px; color: #94a3b8; "
            "font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background-color: rgba(100, 116, 139, 0.3); }"
        )
        toggle_btn.clicked.connect(
            lambda _, mod_path=mod["path"]: self._toggle_version_mod(mod_path)
        )

        if is_grid:
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(8, 8, 8, 8)
            row_layout.setSpacing(6)
            row_layout.addWidget(icon_label, alignment=Qt.AlignHCenter)
            name_label.setWordWrap(True)
            name_label.setAlignment(Qt.AlignCenter)
            row_layout.addWidget(name_label, stretch=1)
            row_layout.addWidget(toggle_btn)
        else:
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(8, 4, 10, 4)
            row_layout.setSpacing(10)
            row_layout.addWidget(icon_label)
            row_layout.addWidget(name_label, stretch=1)
            toggle_btn.setFixedWidth(112)
            row_layout.addWidget(toggle_btn)
        return row

    def _toggle_version_mod(self, mod_path: Path):
        if not mod_path.exists():
            self.refresh_version_workspace()
            return

        name = mod_path.name
        if name.lower().endswith(".jar.disabled"):
            target = mod_path.with_name(name[:-len(".disabled")])
        elif name.lower().endswith(".jar"):
            target = mod_path.with_name(name + ".disabled")
        else:
            return

        if target.exists():
            StyledDialog.show_message(
                self,
                "Файл уже існує",
                f"Не вдалося змінити стан мода: файл «{target.name}» вже є.",
                "warning",
            )
            self.refresh_version_workspace()
            return

        try:
            toggle_mod_state(mod_path)
        except OSError as exc:
            StyledDialog.show_message(
                self,
                "Помилка перемикання мода",
                f"Не вдалося змінити стан мода:\n{exc}",
                "error",
            )
            return

        self.refresh_version_workspace()

    def _open_active_version_subfolder(self, subfolder: str):
        ver_id = self.config.get("version", "").strip()
        if not ver_id:
            StyledDialog.show_message(
                self,
                "Оберіть версію",
                "Спочатку виберіть версію гри на бічній панелі.",
                "info",
            )
            return

        target = get_version_game_dir(ver_id)
        if subfolder:
            target /= subfolder
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            StyledDialog.show_message(
                self,
                "Не вдалося відкрити папку",
                f"Не вдалося створити папку:\n{exc}",
                "error",
            )
            return

        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            StyledDialog.show_message(
                self,
                "Не вдалося відкрити папку",
                f"Не вдалося відкрити:\n{target}",
                "error",
            )

    def _open_workspace_item(self, item: QListWidgetItem):
        item_path = item.data(Qt.UserRole)
        if not item_path:
            return

        target = Path(item_path)
        if not target.exists():
            StyledDialog.show_message(
                self,
                "Файл більше не існує",
                f"Онови список вмісту папки:\n{target}",
                "info",
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            StyledDialog.show_message(
                self,
                "Не вдалося відкрити файл",
                f"Не вдалося відкрити:\n{target}",
                "error",
            )

    def _choose_custom_version_icon(self, ver_id: str):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            f"Оберіть іконку для {ver_id}",
            "",
            "Зображення (*.png *.jpg *.jpeg *.webp)",
        )
        if not file_path:
            return

        ver_dir = GAME_DIR / "versions" / ver_id
        ver_dir.mkdir(parents=True, exist_ok=True)
        dest_icon = ver_dir / "icon.png"

        img = QImage(file_path)
        if not img.isNull():
            scaled = img.scaled(
                128, 128,
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            scaled.save(str(dest_icon), "PNG")
        else:
            shutil.copy2(file_path, dest_icon)

        self._refresh_installed_versions_manager()
        self.refresh_sidebar_versions()

    def _reset_custom_version_icon(self, ver_id: str):
        dest_icon = GAME_DIR / "versions" / ver_id / "icon.png"
        if dest_icon.exists():
            try:
                dest_icon.unlink()
            except Exception:
                pass
        self._refresh_installed_versions_manager()
        self.refresh_sidebar_versions()

    def _on_versions_loaded(self, versions: list, installed: set):
        self.installed_versions = installed
        self.available_mc_versions = [
            ver for ver in versions if re.fullmatch(r"1\.\d+(?:\.\d+)?", ver)
        ]
        self._update_workspace_version_title()
        self._sync_sidebar_version_selection()
        self._refresh_installed_versions_manager()
        self.refresh_sidebar_versions()
        if self.stack.currentIndex() == 5:
            self.refresh_version_workspace()
        self._refresh_servers_list()
        self._sync_installed_mods_ver_combo()

        vanilla_releases = [
            ver
            for ver in versions
            if not any(tag in ver.lower() for tag in ("fabric", "forge", "optifine", "w", "pre", "rc"))
        ]

        if vanilla_releases and hasattr(self, "loader_mc_version_combo"):
            current_loader_ver = self.loader_mc_version_combo.currentText()
            self.loader_mc_version_combo.blockSignals(True)
            self.loader_mc_version_combo.clear()
            self.loader_mc_version_combo.addItems(vanilla_releases[:40])
            l_idx = self.loader_mc_version_combo.findText(current_loader_ver)
            if l_idx >= 0:
                self.loader_mc_version_combo.setCurrentIndex(l_idx)
            self.loader_mc_version_combo.blockSignals(False)
            self._fetch_loader_builds_for_mc(self.loader_mc_version_combo.currentText())

    def _save_current_settings(self):
        self.config["ram_gb"] = self.ram_slider.value()
        save_config(self.config)

    # === ЗАПУСК ТА ЗУПИНКА ГРИ ===

    def _set_game_running_state(self, running: bool):
        self._is_game_running = running
        can_manage_versions = not running and not (
            self.loader_worker is not None and self.loader_worker.isRunning()
        )
        self.sidebar_add_version_btn.setEnabled(can_manage_versions)
        for ver_id, button in self._sidebar_version_buttons.items():
            button.setEnabled(
                not running or ver_id == self.config.get("version", "")
            )

        if running:
            self.play_btn.setObjectName("StopBtn")
            self.play_btn.setText("⏹  ЗУПИНИТИ")
            self._add_glow(self.play_btn, "#ef4444", blur=30)
        else:
            self.play_btn.setObjectName("PlayBtn")
            self.play_btn.setText("▶  ГРАТИ")
            self._add_glow(self.play_btn, "#10b981", blur=30)

        self.play_btn.style().unpolish(self.play_btn)
        self.play_btn.style().polish(self.play_btn)
        self._refresh_installed_versions_manager()

    def _show_engine_splash(self, version_label: str):
        self._close_engine_splash()
        self.splash_window = EngineSplashWindow(self, version_label)
        center_pt = self.frameGeometry().center()
        self.splash_window.move(
            center_pt.x() - self.splash_window.width() // 2,
            center_pt.y() - self.splash_window.height() // 2,
        )
        self.splash_window.show()

    def _close_engine_splash(self):
        if self.splash_window is not None:
            self.splash_window.close()
            self.splash_window.deleteLater()
            self.splash_window = None

    def _on_play_or_stop_clicked(self):
        if self._is_game_running:
            self.status_label.setText("Зупинка процесу Minecraft...")
            self._close_engine_splash()
            if self.launch_worker is not None:
                self.launch_worker.request_stop()
            return

        ver_id = self.config.get("version", "").strip()
        if not ver_id:
            StyledDialog.show_message(
                self,
                "Оберіть версію",
                "Спочатку виберіть або встановіть версію гри на бічній панелі.",
                "info",
            )
            return

        self._save_current_settings()
        self._set_game_running_state(True)
        self.progress_bar.setValue(0)
        self.percent_label.setText("0%")

        display_ver = self._get_version_display_name(ver_id)
        self._show_engine_splash(display_ver)

        self.launch_worker = GameLaunchWorker(
            username=self.config["username"],
            version=ver_id,
            ram_gb=self.config["ram_gb"],
            custom_skin_path=self.config.get("custom_skin_path", ""),
            server_ip="",
            account_type=self.config.get("account_type", "offline"),
            account_uuid=self.config.get("account_uuid", ""),
        )
        self.launch_worker.status_changed.connect(self._on_launch_status)
        self.launch_worker.progress_changed.connect(self._on_progress)
        self.launch_worker.engine_ready.connect(self._on_engine_ready)
        self.launch_worker.game_exited.connect(self._on_game_exited)
        self.launch_worker.start()

    def _on_launch_status(self, text: str):
        self.status_label.setText(text)
        if self.splash_window is not None:
            self.splash_window.update_status(text)

    def _on_progress(self, value: int, maximum: int):
        self.progress_bar.setMaximum(maximum)
        self.progress_bar.setValue(value)
        percent = int((value / max(1, maximum)) * 100)
        self.percent_label.setText(f"{percent}%")
        if self.splash_window is not None:
            self.splash_window.update_progress(value, maximum)

    def _on_engine_ready(self):
        self.percent_label.setText("100%")
        self.progress_bar.setValue(self.progress_bar.maximum())
        self._close_engine_splash()
        self._hide_to_tray_on_launch()

    def _on_game_exited(self, clean_exit: bool, message: str):
        self._close_engine_splash()
        self._set_game_running_state(False)
        self.status_label.setText(message)
        self.launch_worker = None
        self._restore_from_tray()

        if clean_exit:
            self.percent_label.setText("")
            self.progress_bar.setValue(0)
            self._load_versions()
        else:
            self.percent_label.setText("")
            self.progress_bar.setValue(0)
            if "Помилка запуску" in message:
                StyledDialog.show_message(self, "Помилка запуску", message, "error")

    # === АВТООНОВЛЕННЯ ЧЕРЕЗ GITHUB RELEASES ===

    def _check_for_launcher_updates(self, manual: bool = False):
        if self.update_check_worker is not None and self.update_check_worker.isRunning():
            return

        self._manual_update_check = manual
        if hasattr(self, "check_update_btn"):
            self.check_update_btn.setEnabled(False)
        if hasattr(self, "settings_update_status_lbl"):
            self.settings_update_status_lbl.setText("Перевірка оновлень на GitHub...")

        self.update_check_worker = UpdateCheckWorker()
        self.update_check_worker.update_available.connect(self._on_launcher_update_available)
        self.update_check_worker.no_update_available.connect(self._on_no_launcher_update)
        self.update_check_worker.start()

    def _on_no_launcher_update(self, msg: str):
        if hasattr(self, "check_update_btn"):
            self.check_update_btn.setEnabled(True)
        if hasattr(self, "settings_update_status_lbl"):
            self.settings_update_status_lbl.setText(msg)
            self.settings_update_status_lbl.setStyleSheet("color: #7c8ba1; font-size: 12px;")
        if self._manual_update_check:
            StyledDialog.show_message(self, "Оновлення лаунчера", msg, "info")

    def _on_launcher_update_available(self, new_ver: str, download_url: str, asset_name: str, notes: str):
        self._available_update_info = (new_ver, download_url, asset_name, notes)

        if hasattr(self, "check_update_btn"):
            self.check_update_btn.setEnabled(True)
        if hasattr(self, "settings_update_status_lbl"):
            self.settings_update_status_lbl.setText(
                f"Доступна нова версія v{new_ver}! Натисни «Оновити» праворуч."
            )
            self.settings_update_status_lbl.setStyleSheet(
                "color: #10b981; font-size: 12px; font-weight: 700;"
            )
        if hasattr(self, "install_update_btn"):
            self.install_update_btn.setText(f"⬆ Оновити до v{new_ver}")
            self.install_update_btn.setVisible(True)

        notes_block = f"\n\nЩо нового:\n{notes[:300]}" if notes else ""
        dlg = VersionInputDialog(
            self,
            title=f"Доступне оновлення лаунчера v{new_ver}!",
            subtitle=(
                f"Поточна версія: v{APP_VERSION}\n"
                f"Нова версія на GitHub: v{new_ver}{notes_block}\n\n"
                "Завантажити та встановити оновлення зараз?"
            ),
            confirm_only=True,
        )
        for btn in dlg.findChildren(QPushButton):
            if btn.text() == "Видалити":
                btn.setText("Оновити")
                btn.setStyleSheet(
                    "background-color: #10b981; color: #ffffff; border: none; "
                    "border-radius: 9px; padding: 8px 20px; font-weight: 700;"
                )

        if dlg.exec_() == QDialog.Accepted:
            self._start_launcher_update_install()

    def _start_launcher_update_install(self):
        if not self._available_update_info:
            return

        new_ver, download_url, asset_name, _ = self._available_update_info
        if hasattr(self, "install_update_btn"):
            self.install_update_btn.setEnabled(False)
            self.install_update_btn.setText("⏳ Завантаження...")
        if hasattr(self, "settings_update_status_lbl"):
            self.settings_update_status_lbl.setText(f"Завантаження інсталятора v{new_ver}...")

        self.status_label.setText(f"Завантаження оновлення лаунчера v{new_ver}...")
        self.progress_bar.setValue(0)
        self.percent_label.setText("0%")

        self.update_download_worker = UpdateDownloadWorker(download_url, asset_name)
        self.update_download_worker.progress_changed.connect(self._on_progress)
        self.update_download_worker.download_finished.connect(self._on_update_downloaded)
        self.update_download_worker.start()

    def _on_update_downloaded(self, success: bool, result: str):
        if not success:
            if hasattr(self, "install_update_btn"):
                self.install_update_btn.setEnabled(True)
                self.install_update_btn.setText("⬆ Повторити оновлення")
            self.status_label.setText("Помилка завантаження оновлення")
            StyledDialog.show_message(self, "Помилка оновлення", result, "error")
            return

        if hasattr(self, "settings_update_status_lbl"):
            self.settings_update_status_lbl.setText("Інсталятор завантажено. Запуск оновлення...")
        self.status_label.setText("Запуск інсталятора оновлення...")
        run_installer_and_exit(result)
        QApplication.quit()

    def _setup_tray_icon(self):
        self.tray_icon = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        icon_path = resource_path("launcher.ico")
        tray_qicon = QIcon(icon_path) if os.path.exists(icon_path) else self.windowIcon()

        self.tray_icon = QSystemTrayIcon(tray_qicon, self)
        self.tray_icon.setToolTip("Minecraft Launcher")

        tray_menu = QMenu(self)
        tray_menu.setStyleSheet(
            """
            QMenu {
                background-color: #0f1624;
                border: 1px solid #38bdf8;
                border-radius: 8px;
                padding: 4px;
                color: #f8fafc;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 5px;
                font-size: 12px;
            }
            QMenu::item:selected {
                background-color: #0284c7;
            }
            """
        )
        show_action = tray_menu.addAction("Відкрити лаунчер")
        quit_action = tray_menu.addAction("Вийти")

        show_action.triggered.connect(self._restore_from_tray)
        quit_action.triggered.connect(self._quit_from_tray)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._restore_from_tray()

    def _hide_to_tray_on_launch(self):
        self._was_maximized_before_game = None
        if not self.config.get("hide_to_tray_on_launch", True):
            return

        self._was_maximized_before_game = (
            self._is_maximized or self.isMaximized()
        )
        if self.tray_icon is not None and self.tray_icon.isVisible():
            self.hide()
            self.tray_icon.showMessage(
                "Minecraft запущено",
                "Лаунчер згорнуто у фоновий режим (біля годинника).",
                QSystemTrayIcon.Information,
                2500,
            )
        else:
            self.showMinimized()

    def _restore_from_tray(self):
        was_maximized = self._was_maximized_before_game
        if was_maximized is None:
            was_maximized = self._is_maximized or self.isMaximized()

        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self._set_maximized_state(bool(was_maximized))
        self._was_maximized_before_game = None
        self.raise_()
        self.activateWindow()
        self.root_frame.updateGeometry()
        self.updateGeometry()
        QTimer.singleShot(100, self._finish_launcher_restore)

    def _finish_launcher_restore(self):
        if self._is_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self.root_frame.updateGeometry()
        self.updateGeometry()
        self.update()

    def _quit_from_tray(self):
        if self.tray_icon is not None:
            self.tray_icon.hide()
        QApplication.quit()

    def closeEvent(self, event):
        if self.server_ping_worker is not None:
            self.server_ping_worker.cancel()
        if self.modrinth_icon_worker is not None:
            self.modrinth_icon_worker.cancel()
        if self.ms_login_worker is not None:
            self.ms_login_worker.cancel()
        if self.tray_icon is not None:
            self.tray_icon.hide()
        self._close_engine_splash()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    icon = get_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    app.setStyleSheet(STYLESHEET)
    window = LauncherWindow()
    window.show()
    sys.exit(app.exec_())