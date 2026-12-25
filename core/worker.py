import base64
import hashlib
import json
import re
import socket
import struct
import subprocess
import threading
import time
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import minecraft_launcher_lib
from PyQt5.QtCore import QThread, Qt, pyqtSignal
from PyQt5.QtGui import QImage, QPainter, QPixmap
from core.config import GAME_DIR, TOOLS_DIR, get_version_game_dir
from core.ms_auth import refresh_ms_session


def offline_uuid(username: str) -> str:
    return str(uuid.uuid3(uuid.NAMESPACE_DNS, f"OfflinePlayer:{username}"))


def offline_uuid_nodash(username: str) -> str:
    return offline_uuid(username).replace("-", "")


class LocalSkinServer:
    """Локальний Yggdrasil-сервер для authlib-injector, щоб скін відображався у грі та на серверах."""

    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        self.skin_bytes: bytes = b""
        self.username: str = "Player"
        self.server = None
        self.port: int = 0

    @classmethod
    def get_instance(cls) -> "LocalSkinServer":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
                cls._instance._start()
            return cls._instance

    def configure(self, username: str, custom_skin_path: str = ""):
        self.username = username.strip() or "Player"
        self.skin_bytes = b""

        if custom_skin_path and Path(custom_skin_path).exists():
            try:
                self.skin_bytes = Path(custom_skin_path).read_bytes()
                return
            except Exception:
                pass

        for url in (
            f"https://minotar.net/skin/{self.username}",
            f"https://mc-heads.net/skin/{self.username}",
        ):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MinecraftLauncher/1.0"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = resp.read()
                if data and data.startswith(b"\x89PNG"):
                    self.skin_bytes = data
                    return
            except Exception:
                continue

    def _start(self):
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def _send_json(self, payload: dict, status: int = 200):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path = self.path.split("?")[0]

                if path in ("/", "/api"):
                    self._send_json(
                        {
                            "meta": {
                                "serverName": "CustomMCLauncher SkinAuth",
                                "implementationName": "custom-mc-yggdrasil",
                                "implementationVersion": "1.0.0",
                            },
                            "skinDomains": ["127.0.0.1", "localhost"],
                        }
                    )
                    return

                if path.startswith("/sessionserver/session/minecraft/profile/"):
                    uid = path.rsplit("/", 1)[-1]
                    props = []
                    if parent.skin_bytes:
                        skin_hash = hashlib.sha256(parent.skin_bytes).hexdigest()
                        tex_payload = {
                            "timestamp": int(time.time() * 1000),
                            "profileId": uid,
                            "profileName": parent.username,
                            "textures": {
                                "SKIN": {
                                    "url": f"http://127.0.0.1:{parent.port}/textures/{skin_hash}.png"
                                }
                            },
                        }
                        b64_val = base64.b64encode(
                            json.dumps(tex_payload).encode("utf-8")
                        ).decode("ascii")
                        props.append({"name": "textures", "value": b64_val})

                    self._send_json(
                        {
                            "id": uid,
                            "name": parent.username,
                            "properties": props,
                        }
                    )
                    return

                if path.startswith("/textures/") and parent.skin_bytes:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(parent.skin_bytes)))
                    self.end_headers()
                    self.wfile.write(parent.skin_bytes)
                    return

                self.send_response(204)
                self.end_headers()

            def do_POST(self):
                path = self.path.split("?")[0]
                if path == "/sessionserver/session/minecraft/join":
                    self.send_response(204)
                    self.end_headers()
                    return

                if path == "/api/profiles/minecraft":
                    uid = offline_uuid_nodash(parent.username)
                    self._send_json([{"id": uid, "name": parent.username}])
                    return

                self.send_response(204)
                self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()


def ensure_authlib_injector() -> Path | None:
    """Завантажує authlib-injector.jar для ін'єкції локального скіна у клієнт Minecraft."""
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    jar_path = TOOLS_DIR / "authlib-injector.jar"
    if jar_path.exists() and jar_path.stat().st_size > 100_000:
        return jar_path

    try:
        meta_url = "https://authlib-injector.yushi.moe/artifact/latest.json"
        req = urllib.request.Request(meta_url, headers={"User-Agent": "MinecraftLauncher/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        download_url = meta.get("download_url")
        if download_url:
            urllib.request.urlretrieve(download_url, str(jar_path))
            if jar_path.exists() and jar_path.stat().st_size > 100_000:
                return jar_path
    except Exception:
        pass
    return None


def render_minecraft_skin_preview(skin_img: QImage) -> QPixmap:
    if skin_img.isNull() or skin_img.width() < 64 or skin_img.height() < 32:
        return QPixmap()

    is_modern = skin_img.height() >= 64
    scale = skin_img.width() // 64

    def crop(x: int, y: int, w: int, h: int) -> QImage:
        return skin_img.copy(x * scale, y * scale, w * scale, h * scale)

    canvas = QImage(16 * scale, 32 * scale, QImage.Format_ARGB32)
    canvas.fill(Qt.transparent)

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, False)

    painter.drawImage(4 * scale, 0, crop(8, 8, 8, 8))
    painter.drawImage(4 * scale, 0, crop(40, 8, 8, 8))

    painter.drawImage(4 * scale, 8 * scale, crop(20, 20, 8, 12))
    if is_modern:
        painter.drawImage(4 * scale, 8 * scale, crop(20, 36, 8, 12))

    painter.drawImage(0, 8 * scale, crop(44, 20, 4, 12))
    if is_modern:
        painter.drawImage(0, 8 * scale, crop(44, 36, 4, 12))

    if is_modern:
        painter.drawImage(12 * scale, 8 * scale, crop(36, 52, 4, 12))
        painter.drawImage(12 * scale, 8 * scale, crop(52, 52, 4, 12))
    else:
        arm_mirrored = crop(44, 20, 4, 12).mirrored(True, False)
        painter.drawImage(12 * scale, 8 * scale, arm_mirrored)

    painter.drawImage(4 * scale, 20 * scale, crop(4, 20, 4, 12))
    if is_modern:
        painter.drawImage(4 * scale, 20 * scale, crop(4, 36, 4, 12))

    if is_modern:
        painter.drawImage(8 * scale, 20 * scale, crop(20, 52, 4, 12))
        painter.drawImage(8 * scale, 20 * scale, crop(4, 52, 4, 12))
    else:
        leg_mirrored = crop(4, 20, 4, 12).mirrored(True, False)
        painter.drawImage(8 * scale, 20 * scale, leg_mirrored)

    painter.end()
    return QPixmap.fromImage(canvas).scaled(
        136, 272, Qt.KeepAspectRatio, Qt.FastTransformation
    )


class SkinFetchWorker(QThread):
    """Завантажує розгортку текстури скіна та генерує як 2D прев'ю, так і сирий QImage для 3D."""

    skin_loaded = pyqtSignal(QPixmap, str)
    skin_texture_loaded = pyqtSignal(QImage, str)

    def __init__(self, username: str, custom_skin_path: str = ""):
        super().__init__()
        self.username = username.strip() or "Steve"
        self.custom_skin_path = custom_skin_path.strip()

    def _emit_from_image(self, img: QImage, label: str):
        pixmap = render_minecraft_skin_preview(img)
        self.skin_loaded.emit(pixmap, label)
        self.skin_texture_loaded.emit(img, label)

    def run(self):
        if self.custom_skin_path and Path(self.custom_skin_path).exists():
            img = QImage(self.custom_skin_path)
            if not img.isNull():
                self._emit_from_image(img, "Власний локальний скін")
                return

        urls = [
            (f"https://minotar.net/skin/{self.username}", "Скін за нікнеймом"),
            (f"https://mc-heads.net/skin/{self.username}", "Скін за нікнеймом"),
            ("https://minotar.net/skin/Steve", "Стандартний скін (Steve)"),
        ]

        for url, label in urls:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MinecraftLauncher/1.0"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    data = resp.read()
                img = QImage()
                if img.loadFromData(data) and not img.isNull():
                    self._emit_from_image(img, label)
                    return
            except Exception:
                continue

        self.skin_loaded.emit(QPixmap(), "Офлайн-режим (без мережі)")
        self.skin_texture_loaded.emit(QImage(), "Офлайн-режим (без мережі)")


class VersionFetchWorker(QThread):
    versions_loaded = pyqtSignal(list, set)

    def __init__(self, include_snapshots: bool = False):
        super().__init__()
        self.include_snapshots = include_snapshots

    def run(self):
        installed = set()
        try:
            installed = {
                v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
            }
        except Exception:
            pass

        versions = []
        try:
            manifest = minecraft_launcher_lib.utils.get_version_list()
            for v in manifest:
                if v["type"] == "release" or (self.include_snapshots and v["type"] == "snapshot"):
                    versions.append(v["id"])
        except Exception:
            versions = sorted(list(installed), reverse=True) or ["1.20.4", "1.20.1", "1.19.4", "1.16.5", "1.12.2"]

        for inst in sorted(installed, reverse=True):
            if inst not in versions:
                versions.insert(0, inst)

        self.versions_loaded.emit(versions, installed)


class LoaderVersionsFetchWorker(QThread):
    """Завантажує список конкретних версій білдів Fabric Loader та Forge для вибраної версії MC."""

    loaders_fetched = pyqtSignal(str, list, list)

    def __init__(self, mc_version: str):
        super().__init__()
        self.mc_version = mc_version.strip()

    def run(self):
        fabric_versions = self._fetch_fabric_loaders(self.mc_version)
        forge_versions = self._fetch_forge_versions(self.mc_version)
        self.loaders_fetched.emit(self.mc_version, fabric_versions, forge_versions)

    @staticmethod
    def _fetch_fabric_loaders(mc_ver: str) -> list[str]:
        try:
            url = f"https://meta.fabricmc.net/v2/versions/loader/{mc_ver}"
            req = urllib.request.Request(url, headers={"User-Agent": "MinecraftLauncher/1.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            result = []
            for entry in data:
                loader_obj = entry.get("loader", {})
                ver = loader_obj.get("version")
                if ver:
                    stable_mark = " (стабільна)" if loader_obj.get("stable") else ""
                    result.append(f"{ver}{stable_mark}")
            return result
        except Exception:
            return []

    @staticmethod
    def _fetch_forge_versions(mc_ver: str, allow_fallback: bool = True) -> list[str]:
        found = []
        try:
            xml_url = "https://maven.minecraftforge.net/net/minecraftforge/forge/maven-metadata.xml"
            req = urllib.request.Request(xml_url, headers={"User-Agent": "MinecraftLauncher/1.0"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            prefix = f"{mc_ver}-"
            for ver_node in root.findall("./versioning/versions/version"):
                full_ver = (ver_node.text or "").strip()
                if full_ver.startswith(prefix):
                    found.append(full_ver)
            found.reverse()
        except Exception:
            pass

        if not found and allow_fallback:
            try:
                rec = minecraft_launcher_lib.forge.find_forge_version(mc_ver)
                if rec:
                    found.append(rec)
            except Exception:
                pass

        return found


class LoaderVersionOptionsWorker(QThread):
    """Fetches available builds for one loader and Minecraft version."""

    versions_loaded = pyqtSignal(str, str, list, str)

    def __init__(self, loader_type: str, mc_version: str, parent=None):
        super().__init__(parent)
        self.loader_type = loader_type.lower()
        self.mc_version = mc_version.strip()

    def run(self):
        try:
            if self.loader_type == "fabric":
                versions = LoaderVersionsFetchWorker._fetch_fabric_loaders(self.mc_version)
            elif self.loader_type == "forge":
                versions = LoaderVersionsFetchWorker._fetch_forge_versions(
                    self.mc_version,
                    allow_fallback=False,
                )
            elif self.loader_type == "quilt":
                url = f"https://meta.quiltmc.org/v3/versions/loader/{self.mc_version}"
                request = urllib.request.Request(
                    url,
                    headers={"User-Agent": "MinecraftLauncher/1.0"},
                )
                with urllib.request.urlopen(request, timeout=8) as response:
                    data = json.loads(response.read().decode("utf-8"))
                versions = [
                    str(item["loader"]["version"])
                    for item in data
                    if item.get("loader", {}).get("version")
                ]
            else:
                raise ValueError(f"Непідтримуваний модлоадер: {self.loader_type}")

            error = "" if versions else "Сумісні версії модлоадера не знайдено."
        except Exception as exc:
            versions = []
            error = f"Не вдалося завантажити список версій: {exc}"

        self.versions_loaded.emit(self.loader_type, self.mc_version, versions, error)


class ModLoaderInstallWorker(QThread):
    status_changed = pyqtSignal(str)
    progress_changed = pyqtSignal(int, int)
    install_finished = pyqtSignal(bool, str, str)

    def __init__(self, loader_type: str, mc_version: str, loader_version: str = ""):
        super().__init__()
        self.loader_type = loader_type.lower()
        self.mc_version = mc_version
        self.loader_version = loader_version.strip()
        self._max_progress = 100

    def _set_status(self, text: str):
        self.status_changed.emit(text)

    def _set_progress(self, value: int):
        self.progress_changed.emit(value, self._max_progress)

    def _set_max(self, value: int):
        self._max_progress = max(1, value)

    def _create_isolated_instance_folders(self, version_id: str) -> Path:
        instance_dir = GAME_DIR / "versions" / version_id
        (instance_dir / "mods").mkdir(parents=True, exist_ok=True)
        return instance_dir

    def run(self):
        GAME_DIR.mkdir(parents=True, exist_ok=True)
        callback = {
            "setStatus": self._set_status,
            "setProgress": self._set_progress,
            "setMax": self._set_max,
        }

        try:
            before_ids = {
                v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
            }

            if self.loader_type == "vanilla":
                self.status_changed.emit(f"Встановлення Minecraft {self.mc_version}...")
                minecraft_launcher_lib.install.install_minecraft_version(
                    self.mc_version,
                    str(GAME_DIR),
                    callback=callback,
                )
                self._create_isolated_instance_folders(self.mc_version)
                self.install_finished.emit(
                    True,
                    f"Minecraft {self.mc_version} встановлено.",
                    self.mc_version,
                )
                return

            elif self.loader_type == "fabric":
                clean_loader = self.loader_version.replace("(стабільна)", "").strip()
                if clean_loader and clean_loader != "Автоматично (остання)":
                    self.status_changed.emit(
                        f"Встановлення Fabric {clean_loader} для {self.mc_version}..."
                    )
                    minecraft_launcher_lib.fabric.install_fabric(
                        self.mc_version,
                        str(GAME_DIR),
                        loader_version=clean_loader,
                        callback=callback,
                    )
                else:
                    self.status_changed.emit(f"Встановлення останнього Fabric для {self.mc_version}...")
                    minecraft_launcher_lib.fabric.install_fabric(
                        self.mc_version, str(GAME_DIR), callback=callback
                    )

            elif self.loader_type == "forge":
                forge_ver = self.loader_version
                if not forge_ver or forge_ver == "Автоматично (рекомендована)":
                    self.status_changed.emit(f"Пошук версії Forge для {self.mc_version}...")
                    forge_ver = minecraft_launcher_lib.forge.find_forge_version(self.mc_version)
                if not forge_ver:
                    self.install_finished.emit(
                        False, f"Forge для версії {self.mc_version} не знайдено.", ""
                    )
                    return
                self.status_changed.emit(f"Встановлення Forge ({forge_ver})...")
                minecraft_launcher_lib.forge.install_forge_version(
                    forge_ver, str(GAME_DIR), callback=callback
                )

            elif self.loader_type == "quilt":
                quilt_version = self.loader_version or None
                version_text = f" {self.loader_version}" if self.loader_version else ""
                self.status_changed.emit(
                    f"Встановлення Quilt{version_text} для {self.mc_version}..."
                )
                minecraft_launcher_lib.quilt.install_quilt(
                    self.mc_version,
                    str(GAME_DIR),
                    loader_version=quilt_version,
                    callback=callback,
                )

            elif self.loader_type == "optifine":
                installed_id = self._install_optifine_via_fabric(callback)
                self._create_isolated_instance_folders(installed_id)
                self.install_finished.emit(
                    True,
                    f"OptiFine (OptiFabric) для {self.mc_version} встановлено в окрему збірку!",
                    installed_id,
                )
                return
            else:
                self.install_finished.emit(
                    False,
                    f"Непідтримуване ядро: {self.loader_type}.",
                    "",
                )
                return

            after_ids = {
                v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
            }
            new_ids = list(after_ids - before_ids)
            installed_id = new_ids[0] if new_ids else ""

            if installed_id:
                self._create_isolated_instance_folders(installed_id)

            self.install_finished.emit(
                True,
                f"{self.loader_type.capitalize()} для {self.mc_version} встановлено з власною папкою mods!",
                installed_id,
            )
        except Exception as exc:
            self.install_finished.emit(False, f"Помилка встановлення: {exc}", "")

    def _install_optifine_via_fabric(self, callback: dict) -> str:
        self.status_changed.emit(f"Підготовка бази Fabric для OptiFine ({self.mc_version})...")
        before_ids = {
            v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
        }
        minecraft_launcher_lib.fabric.install_fabric(
            self.mc_version, str(GAME_DIR), callback=callback
        )
        after_ids = {
            v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
        }
        new_ids = list(after_ids - before_ids)
        installed_id = new_ids[0] if new_ids else f"fabric-loader-{self.mc_version}"
        return installed_id


class GameLaunchWorker(QThread):
    status_changed = pyqtSignal(str)
    progress_changed = pyqtSignal(int, int)
    process_started = pyqtSignal(object)
    engine_ready = pyqtSignal()
    game_exited = pyqtSignal(bool, str)

    def __init__(
        self,
        username: str,
        version: str,
        ram_gb: int,
        custom_skin_path: str = "",
        server_ip: str = "",
        account_type: str = "offline",
        account_uuid: str = "",
    ):
        super().__init__()
        self.username = username.strip() or "Player"
        self.version = version
        self.ram_gb = ram_gb
        self.custom_skin_path = custom_skin_path.strip()
        self.server_ip = server_ip.strip()
        self.account_type = account_type.strip().lower() or "offline"
        self.account_uuid = account_uuid.strip()
        self._max_progress = 100
        self._stop_requested = False
        self.process = None

    def request_stop(self):
        self._stop_requested = True
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
            except Exception:
                pass

    def _set_status(self, text: str):
        if not self._stop_requested:
            self.status_changed.emit(text)

    def _set_progress(self, value: int):
        if not self._stop_requested:
            self.progress_changed.emit(value, self._max_progress)

    def _set_max(self, value: int):
        self._max_progress = max(1, value)

    def run(self):
        try:
            GAME_DIR.mkdir(parents=True, exist_ok=True)
            instance_game_dir = get_version_game_dir(self.version)
            instance_game_dir.mkdir(parents=True, exist_ok=True)

            callback = {
                "setStatus": self._set_status,
                "setProgress": self._set_progress,
                "setMax": self._set_max,
            }

            self.status_changed.emit(f"Перевірка та завантаження файлів {self.version}...")
            minecraft_launcher_lib.install.install_minecraft_version(
                self.version, str(GAME_DIR), callback=callback
            )

            if self._stop_requested:
                self.game_exited.emit(False, "Запуск скасовано користувачем.")
                return

            jvm_args = [f"-Xmx{self.ram_gb}G", f"-Xms1G"]

            if self.account_type == "microsoft" and self.account_uuid:
                self.status_changed.emit("Перевірка та оновлення сесії Microsoft...")
                ms_data = refresh_ms_session(self.account_uuid)
                options = {
                    "username": ms_data["name"],
                    "uuid": ms_data["id"],
                    "token": ms_data["access_token"],
                    "gameDirectory": str(instance_game_dir),
                    "jvmArguments": jvm_args,
                }
            else:
                self.status_changed.emit("Налаштування профілю та скіна гравця...")
                skin_server = LocalSkinServer.get_instance()
                skin_server.configure(self.username, self.custom_skin_path)
                injector_jar = ensure_authlib_injector()

                if injector_jar is not None:
                    jvm_args.append(
                        f"-javaagent:{injector_jar}=http://127.0.0.1:{skin_server.port}"
                    )

                options = {
                    "username": self.username,
                    "uuid": self.account_uuid or offline_uuid(self.username),
                    "token": "0",
                    "gameDirectory": str(instance_game_dir),
                    "jvmArguments": jvm_args,
                }

            if self.server_ip:
                host_parts = self.server_ip.split(":")
                options["server"] = host_parts[0]
                if len(host_parts) > 1:
                    options["port"] = host_parts[1]

            self.status_changed.emit("Ініціалізація JVM та графічного рушія...")
            command = minecraft_launcher_lib.command.get_minecraft_command(
                self.version, str(GAME_DIR), options
            )

            if self._stop_requested:
                self.game_exited.emit(False, "Запуск скасовано користувачем.")
                return

            creation_flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
            self.process = subprocess.Popen(
                command,
                cwd=str(instance_game_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags,
            )
            self.process_started.emit(self.process)
            self.status_changed.emit(f"Ініціалізація графічного рушія LWJGL ({self.version})...")

            engine_signaled = False
            start_ts = time.monotonic()
            engine_markers = (
                "lwjgl",
                "opengl",
                "backend library",
                "setting user:",
                "narrator library",
                "openal initialized",
                "created:",
            )

            if self.process.stdout:
                for line in self.process.stdout:
                    if self._stop_requested:
                        break
                    low = line.lower()
                    if not engine_signaled and (
                        any(m in low for m in engine_markers) or (time.monotonic() - start_ts) > 14.0
                    ):
                        engine_signaled = True
                        self.engine_ready.emit()
                        self.status_changed.emit(f"Minecraft {self.version} запущено і працює!")

            if not engine_signaled and not self._stop_requested:
                self.engine_ready.emit()

            return_code = self.process.wait()

            if self._stop_requested:
                self.game_exited.emit(False, f"Гру {self.version} зупинено.")
            elif return_code == 0:
                self.game_exited.emit(True, f"Сесію Minecraft {self.version} завершено.")
            else:
                self.game_exited.emit(False, f"Гру завершено з кодом {return_code}.")
        except Exception as exc:
            self.engine_ready.emit()
            self.game_exited.emit(False, f"Помилка запуску: {exc}")


# === МОНІТОРИНГ СТАТУСУ ТА ПІНГУ СЕРВЕРІВ MINECRAFT (SLP) ===


def _pack_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        out.append(byte | (0x80 if val > 0 else 0))
        if val == 0:
            break
    return bytes(out)


def _read_varint_from_socket(sock: socket.socket) -> int:
    num = 0
    for i in range(5):
        raw = sock.recv(1)
        if not raw:
            raise ConnectionError("З'єднання закрито")
        b = raw[0]
        num |= (b & 0x7F) << (7 * i)
        if not (b & 0x80):
            return num
    raise ValueError("Некоректний VarInt")


def _recv_exact(sock: socket.socket, length: int) -> bytes:
    buf = bytearray()
    while len(buf) < length:
        chunk = sock.recv(length - len(buf))
        if not chunk:
            raise ConnectionError("Неповний пакет")
        buf.extend(chunk)
    return bytes(buf)


def _resolve_minecraft_srv(host: str, port: int) -> tuple[str, int]:
    if port != 25565:
        return host, port
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        proc = subprocess.run(
            ["nslookup", "-type=SRV", f"_minecraft._tcp.{host}"],
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=flags,
        )
        out = proc.stdout
        port_m = re.search(r"port\s*=\s*(\d+)", out, re.IGNORECASE)
        host_m = re.search(r"svr hostname\s*=\s*([^\s]+)", out, re.IGNORECASE)
        if port_m and host_m:
            return host_m.group(1).rstrip("."), int(port_m.group(1))
    except Exception:
        pass
    return host, port


def ping_minecraft_server(address: str, timeout: float = 3.0) -> dict:
    clean = address.strip()
    if ":" in clean:
        host_part, port_str = clean.rsplit(":", 1)
        try:
            port = int(port_str)
        except ValueError:
            host_part, port = clean, 25565
    else:
        host_part, port = clean, 25565

    target_host, target_port = _resolve_minecraft_srv(host_part, port)

    try:
        with socket.create_connection((target_host, target_port), timeout=timeout) as sock:
            sock.settimeout(timeout)

            host_bytes = target_host.encode("utf-8")
            handshake_data = (
                b"\x00"
                + _pack_varint(765)
                + _pack_varint(len(host_bytes))
                + host_bytes
                + struct.pack(">H", target_port)
                + b"\x01"
            )
            sock.sendall(_pack_varint(len(handshake_data)) + handshake_data)
            sock.sendall(b"\x01\x00")

            _pkt_len = _read_varint_from_socket(sock)
            pkt_id = _read_varint_from_socket(sock)
            if pkt_id != 0:
                return {"online": False}

            json_len = _read_varint_from_socket(sock)
            json_raw = _recv_exact(sock, json_len).decode("utf-8", errors="replace")
            status_obj = json.loads(json_raw)

            t0 = time.monotonic()
            ping_payload = struct.pack(">q", int(time.time() * 1000))
            sock.sendall(b"\x09\x01" + ping_payload)
            try:
                _pong_len = _read_varint_from_socket(sock)
                _pong_id = _read_varint_from_socket(sock)
                _ = _recv_exact(sock, 8)
                ping_ms = max(1, int((time.monotonic() - t0) * 1000))
            except Exception:
                ping_ms = max(1, int((time.monotonic() - t0) * 1000))

            players = status_obj.get("players", {})
            online_cnt = players.get("online", 0)
            max_cnt = players.get("max", 0)
            favicon_str = status_obj.get("favicon", "")
            favicon_bytes = b""
            if isinstance(favicon_str, str) and "base64," in favicon_str:
                try:
                    favicon_bytes = base64.b64decode(favicon_str.split("base64,", 1)[1])
                except Exception:
                    favicon_bytes = b""

            return {
                "online": True,
                "ping_ms": ping_ms,
                "players_online": online_cnt,
                "players_max": max_cnt,
                "favicon_bytes": favicon_bytes,
            }
    except Exception:
        return {"online": False}


class ServerStatusPingWorker(QThread):
    """Фоновий потік опитування статусу та пінгу всіх серверів зі списку."""

    server_pinged = pyqtSignal(str, dict)

    def __init__(self, server_ips: list[str]):
        super().__init__()
        self.server_ips = list(dict.fromkeys(server_ips))
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        for ip in self.server_ips:
            if self._cancelled:
                break
            res = ping_minecraft_server(ip)
            if not self._cancelled:
                self.server_pinged.emit(ip, res)