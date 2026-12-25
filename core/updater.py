import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from PyQt5.QtCore import QThread, pyqtSignal

APP_VERSION = "1.0.2"
GITHUB_REPO = "Bret2003fed/Dream-team_launcher"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def _parse_version(ver_str: str) -> tuple[int, ...]:
    """Перетворює 'v1.0.2' або '1.0.2' у кортеж (1, 0, 2) для точного порівняння."""
    clean = ver_str.strip().lstrip("vV")
    parts = []
    for p in clean.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer_version(remote_tag: str, current_ver: str = APP_VERSION) -> bool:
    return _parse_version(remote_tag) > _parse_version(current_ver)


def _find_setup_asset(assets: list[dict]) -> tuple[str, str] | None:
    for asset in assets:
        name = asset.get("name", "")
        download_url = asset.get("browser_download_url", "")
        if (
            isinstance(name, str)
            and name.lower().startswith("minecraftlauncher_setup")
            and name.lower().endswith(".exe")
            and isinstance(download_url, str)
            and download_url
        ):
            return download_url, name
    return None


class UpdateCheckWorker(QThread):
    """Фонова перевірка останнього релізу на GitHub."""

    update_available = pyqtSignal(str, str, str, str)  # new_ver, download_url, asset_name, release_notes
    no_update_available = pyqtSignal(str)

    def run(self):
        try:
            req = urllib.request.Request(
                LATEST_RELEASE_API,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "Dream-team-launcher-updater",
                },
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            tag_name = (data.get("tag_name") or "").strip()
            if not tag_name or not is_newer_version(tag_name, APP_VERSION):
                self.no_update_available.emit(f"Встановлено найновішу версію (v{APP_VERSION}).")
                return

            assets = data.get("assets", [])
            setup_asset = _find_setup_asset(assets)

            if setup_asset:
                exe_url, exe_name = setup_asset
                notes = (data.get("body") or "").strip()
                self.update_available.emit(
                    tag_name.lstrip("vV"),
                    exe_url,
                    exe_name,
                    notes,
                )
            else:
                self.no_update_available.emit(
                    "Новий реліз знайдено, але інсталятор MinecraftLauncher_Setup_*.exe ще не прикріплено."
                )
        except Exception:
            self.no_update_available.emit(
                "Не вдалося перевірити оновлення (перевір з'єднання з GitHub)."
            )


class UpdateDownloadWorker(QThread):
    """Завантаження нового інсталятора з GitHub Releases."""

    progress_changed = pyqtSignal(int, int)
    status_changed = pyqtSignal(str)
    download_finished = pyqtSignal(bool, str)  # success, local_exe_path or error

    def __init__(self, download_url: str, filename: str):
        super().__init__()
        self.download_url = download_url
        self.filename = filename or "MinecraftLauncher_Setup_Update.exe"
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            temp_dir = Path(tempfile.gettempdir()) / "DreamTeamLauncherUpdate"
            temp_dir.mkdir(parents=True, exist_ok=True)
            dest_path = temp_dir / self.filename

            req = urllib.request.Request(
                self.download_url,
                headers={"User-Agent": "Dream-team-launcher-updater"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                total_size = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 65536

                with open(dest_path, "wb") as f:
                    while not self._cancelled:
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total_size > 0:
                            self.progress_changed.emit(downloaded, total_size)

            if self._cancelled:
                self.download_finished.emit(False, "Завантаження оновлення скасовано.")
                return

            self.download_finished.emit(True, str(dest_path))
        except Exception as exc:
            self.download_finished.emit(False, f"Не вдалося завантажити оновлення:\n{exc}")


def run_installer_and_exit(installer_path: str):
    """Запускає тихий інсталятор поверх поточної версії та закриває лаунчер."""
    subprocess.Popen(
        [installer_path, "/SILENT", "/CLOSEAPPLICATIONS"],
        creationflags=subprocess.DETACHED_PROCESS if os.name == "nt" else 0,
    )