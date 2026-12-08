import json
import re
import shutil
import ssl
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
import minecraft_launcher_lib
from PyQt5.QtCore import QThread, pyqtSignal
from core.config import GAME_DIR, get_version_game_dir

MODRINTH_API = "https://api.modrinth.com/v2"
USER_AGENT = "CustomMinecraftLauncher/2.0 (python-urllib)"


def _build_ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx


SSL_CONTEXT = _build_ssl_context()


def _api_get_json(url: str, timeout: float = 10.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dest: Path, timeout: float = 30.0) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def _download_bytes(url: str, timeout: float = 10.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
        return resp.read()


def _sanitize_profile_name(raw_name: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|]+', "", raw_name).strip()
    return clean[:48] or "Custom-Modpack"


class ModrinthIconFetchWorker(QThread):
    """Асинхронно завантажує іконки проєктів з Modrinth для карток каталогу."""

    icon_loaded = pyqtSignal(str, bytes)  # project_id, image_bytes

    def __init__(self, items: list[tuple[str, str]]):
        super().__init__()
        self.items = items  # [(project_id, icon_url), ...]
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        for pid, url in self.items:
            if self._cancelled:
                break
            if not pid or not url:
                continue
            try:
                data = _download_bytes(url, timeout=8.0)
                if data and not self._cancelled:
                    self.icon_loaded.emit(pid, data)
            except Exception:
                continue


class ModrinthSearchWorker(QThread):
    """Пошук модів або цілих збірок (modpacks) у каталозі Modrinth."""

    results_ready = pyqtSignal(list, str)

    def __init__(
        self,
        query: str = "",
        project_type: str = "modpack",
        mc_version: str = "",
        loader: str = "",
        limit: int = 24,
    ):
        super().__init__()
        self.query = query.strip()
        self.project_type = project_type
        self.mc_version = mc_version.strip()
        self.loader = loader.strip().lower()
        self.limit = limit

    def run(self):
        try:
            facets = [[f"project_type:{self.project_type}"]]
            if self.mc_version and self.mc_version != "Усі версії":
                facets.append([f"versions:{self.mc_version}"])
            if self.loader and self.loader not in ("усі ядра", ""):
                facets.append([f"categories:{self.loader}"])

            params = {
                "query": self.query,
                "facets": json.dumps(facets),
                "limit": str(self.limit),
                "index": "relevance" if self.query else "downloads",
            }
            url = f"{MODRINTH_API}/search?{urllib.parse.urlencode(params)}"
            data = _api_get_json(url)
            hits = data.get("hits", [])
            self.results_ready.emit(hits, "")
        except Exception as exc:
            self.results_ready.emit([], f"Помилка пошуку Modrinth: {exc}")


class ModrinthProjectVersionsWorker(QThread):
    """Отримує список доступних збірок/файлів для вибраного мода або модпаку."""

    versions_ready = pyqtSignal(str, list, str)

    def __init__(self, project_id: str, mc_version: str = "", loader: str = ""):
        super().__init__()
        self.project_id = project_id
        self.mc_version = mc_version.strip()
        self.loader = loader.strip().lower()

    def run(self):
        try:
            params = {}
            if self.mc_version and self.mc_version != "Усі версії":
                params["game_versions"] = json.dumps([self.mc_version])
            if self.loader and self.loader not in ("усі ядра", ""):
                params["loaders"] = json.dumps([self.loader])

            qs = f"?{urllib.parse.urlencode(params)}" if params else ""
            url = f"{MODRINTH_API}/project/{self.project_id}/version{qs}"
            versions = _api_get_json(url)
            self.versions_ready.emit(self.project_id, versions, "")
        except Exception as exc:
            self.versions_ready.emit(self.project_id, [], f"Не вдалося отримати версії: {exc}")


class ModpackOrModInstallWorker(QThread):
    """
    Суцільний інсталятор:
    - modpack: завантажує .mrpack, ставить версію MC + ядро, усі моди збірки, конфіги та зберігає icon.png.
    - mod: встановлює сам мод і рекурсивно завантажує всі його обов'язкові залежності.
    """

    status_changed = pyqtSignal(str)
    progress_changed = pyqtSignal(int, int)
    finished_install = pyqtSignal(bool, str, str, str)

    def __init__(
        self,
        project_title: str,
        project_type: str,
        version_obj: dict,
        target_version_id: str = "",
        preferred_mc_ver: str = "",
        preferred_loader: str = "",
        icon_url: str = "",
    ):
        super().__init__()
        self.project_title = project_title.strip()
        self.project_type = project_type
        self.version_obj = version_obj
        self.target_version_id = target_version_id.strip()
        self.preferred_mc_ver = preferred_mc_ver.strip()
        self.preferred_loader = preferred_loader.strip().lower()
        self.icon_url = icon_url.strip()
        self._max_progress = 100

    def _cb_status(self, text: str):
        self.status_changed.emit(text)

    def _cb_progress(self, val: int):
        self.progress_changed.emit(val, self._max_progress)

    def _cb_max(self, val: int):
        self._max_progress = max(1, val)

    def _save_profile_icon(self, profile_id: str, fallback_extract_dir: Path | None = None):
        """Зберігає іконку збірки в versions/<profile_id>/icon.png."""
        dest_icon = GAME_DIR / "versions" / profile_id / "icon.png"
        dest_icon.parent.mkdir(parents=True, exist_ok=True)

        if self.icon_url:
            try:
                _download_file(self.icon_url, dest_icon, timeout=10.0)
                if dest_icon.exists() and dest_icon.stat().st_size > 0:
                    return
            except Exception:
                pass

        # Якщо завантажити з URL не вдалося — шукаємо icon.png всередині розпакованого .mrpack
        if fallback_extract_dir is not None:
            for candidate in (
                fallback_extract_dir / "icon.png",
                fallback_extract_dir / "overrides" / "icon.png",
                fallback_extract_dir / "client-overrides" / "icon.png",
            ):
                if candidate.exists() and candidate.is_file():
                    shutil.copy2(candidate, dest_icon)
                    return

    def _install_loader_instance(self, mc_ver: str, loader_name: str, exact_loader_ver: str = "") -> str:
        GAME_DIR.mkdir(parents=True, exist_ok=True)
        callback = {
            "setStatus": self._cb_status,
            "setProgress": self._cb_progress,
            "setMax": self._cb_max,
        }

        before_ids = {
            v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
        }

        l_low = loader_name.lower()
        if "fabric" in l_low or "quilt" in l_low:
            self.status_changed.emit(f"Встановлення ядра Fabric для Minecraft {mc_ver}...")
            if exact_loader_ver:
                minecraft_launcher_lib.fabric.install_fabric(
                    mc_ver, str(GAME_DIR), loader_version=exact_loader_ver, callback=callback
                )
            else:
                minecraft_launcher_lib.fabric.install_fabric(
                    mc_ver, str(GAME_DIR), callback=callback
                )
        elif "forge" in l_low:
            self.status_changed.emit(f"Пошук та встановлення ядра Forge для Minecraft {mc_ver}...")
            forge_ver = ""
            if exact_loader_ver:
                candidate = f"{mc_ver}-{exact_loader_ver}" if not exact_loader_ver.startswith(mc_ver) else exact_loader_ver
                forge_ver = candidate
            if not forge_ver:
                forge_ver = minecraft_launcher_lib.forge.find_forge_version(mc_ver)
            if not forge_ver:
                raise RuntimeError(f"Не знайдено сумісний білд Forge для {mc_ver}")
            minecraft_launcher_lib.forge.install_forge_version(
                forge_ver, str(GAME_DIR), callback=callback
            )
        else:
            self.status_changed.emit(f"Встановлення базової версії Minecraft {mc_ver}...")
            minecraft_launcher_lib.install.install_minecraft_version(
                mc_ver, str(GAME_DIR), callback=callback
            )

        after_ids = {
            v["id"] for v in minecraft_launcher_lib.utils.get_installed_versions(str(GAME_DIR))
        }
        diff = list(after_ids - before_ids)
        if diff:
            return diff[0]

        for vid in sorted(after_ids, reverse=True):
            if mc_ver in vid and (
                ("fabric" in l_low and "fabric" in vid.lower())
                or ("forge" in l_low and "forge" in vid.lower())
            ):
                return vid
        return mc_ver

    @staticmethod
    def _pick_primary_file(files_list: list[dict], ext: str) -> dict | None:
        if not files_list:
            return None
        for f in files_list:
            if f.get("primary") and f.get("filename", "").lower().endswith(ext):
                return f
        for f in files_list:
            if f.get("filename", "").lower().endswith(ext):
                return f
        return files_list[0]

    @staticmethod
    def _detect_target_mc_and_loader(ver_id: str, fallback_mc: str, fallback_loader: str) -> tuple[str, str]:
        meta_path = GAME_DIR / "versions" / ver_id / f"{ver_id}.json"
        mc_ver = fallback_mc
        loader = fallback_loader

        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                mc_ver = (meta.get("inheritsFrom") or meta.get("clientVersion") or mc_ver).strip()
                main_cls = (meta.get("mainClass") or "").lower()
                lib_names = " ".join((lib.get("name") or "").lower() for lib in meta.get("libraries", []))
                if "neoforge" in lib_names or "neoforged" in lib_names:
                    loader = "neoforge"
                elif "fabric" in main_cls or "net.fabricmc" in lib_names:
                    loader = "fabric"
                elif "quilt" in main_cls or "org.quiltmc" in lib_names:
                    loader = "quilt"
                elif "forge" in main_cls or "net.minecraftforge" in lib_names:
                    loader = "forge"
            except Exception:
                pass

        return mc_ver, loader

    def _resolve_required_dependencies(
        self,
        root_version_obj: dict,
        mc_ver: str,
        loader: str,
    ) -> list[tuple[str, dict]]:
        visited_projects: set[str] = set()
        root_pid = root_version_obj.get("project_id", "")
        if root_pid:
            visited_projects.add(root_pid)

        resolved: list[tuple[str, dict]] = []
        queue = list(root_version_obj.get("dependencies", []))

        while queue:
            dep = queue.pop(0)
            if dep.get("dependency_type") != "required":
                continue

            dep_pid = (dep.get("project_id") or "").strip()
            dep_vid = (dep.get("version_id") or "").strip()

            if dep_pid and dep_pid in visited_projects:
                continue

            dep_ver_obj = None
            try:
                if dep_vid:
                    dep_ver_obj = _api_get_json(f"{MODRINTH_API}/version/{dep_vid}")
                    if not dep_pid:
                        dep_pid = (dep_ver_obj.get("project_id") or "").strip()
                elif dep_pid:
                    params = {}
                    if mc_ver:
                        params["game_versions"] = json.dumps([mc_ver])
                    if loader and loader != "vanilla":
                        params["loaders"] = json.dumps([loader])
                    qs = f"?{urllib.parse.urlencode(params)}" if params else ""
                    ver_list = _api_get_json(f"{MODRINTH_API}/project/{dep_pid}/version{qs}")
                    if ver_list:
                        dep_ver_obj = ver_list[0]
            except Exception:
                dep_ver_obj = None

            if not dep_ver_obj:
                continue

            if dep_pid:
                if dep_pid in visited_projects:
                    continue
                visited_projects.add(dep_pid)

            dep_title = dep_pid or dep_ver_obj.get("name", "Бібліотека")
            if dep_pid:
                try:
                    proj_info = _api_get_json(f"{MODRINTH_API}/project/{dep_pid}")
                    dep_title = proj_info.get("title") or dep_title
                except Exception:
                    pass

            resolved.append((dep_title, dep_ver_obj))

            for sub_dep in dep_ver_obj.get("dependencies", []):
                if sub_dep.get("dependency_type") == "required":
                    queue.append(sub_dep)

        return resolved

    def run(self):
        try:
            if self.project_type == "modpack":
                self._install_full_modpack()
            else:
                self._install_single_mod()
        except Exception as exc:
            self.finished_install.emit(False, f"Помилка встановлення: {exc}", "", "")

    def _install_full_modpack(self):
        files = self.version_obj.get("files", [])
        mrpack_file = self._pick_primary_file(files, ".mrpack")
        if not mrpack_file or not mrpack_file.get("url"):
            self.finished_install.emit(False, "У цій версії збірки відсутній файл .mrpack.", "", "")
            return

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            archive_path = tmp_path / mrpack_file["filename"]

            self.status_changed.emit(f"Завантаження архіву збірки {self.project_title}...")
            self.progress_changed.emit(5, 100)
            _download_file(mrpack_file["url"], archive_path)

            extract_dir = tmp_path / "unpacked"
            with zipfile.ZipFile(archive_path, "r") as zf:
                zf.extractall(extract_dir)

            index_file = extract_dir / "modrinth.index.json"
            if not index_file.exists():
                self.finished_install.emit(False, "Некоректний .mrpack: відсутній modrinth.index.json.", "", "")
                return

            index_data = json.loads(index_file.read_text(encoding="utf-8"))
            deps = index_data.get("dependencies", {})
            mc_ver = deps.get("minecraft") or self.preferred_mc_ver
            if not mc_ver:
                game_vers = self.version_obj.get("game_versions", [])
                mc_ver = game_vers[0] if game_vers else "1.20.1"

            loader_name = "vanilla"
            exact_loader_ver = ""
            if "fabric-loader" in deps:
                loader_name = "fabric"
                exact_loader_ver = deps["fabric-loader"]
            elif "quilt-loader" in deps:
                loader_name = "fabric"
            elif "forge" in deps:
                loader_name = "forge"
                exact_loader_ver = deps["forge"]
            elif "neoforge" in deps:
                loader_name = "forge"

            base_ver_id = self._install_loader_instance(mc_ver, loader_name, exact_loader_ver)

            pack_ver_name = self.version_obj.get("version_number", "")
            alias_label = f"{self.project_title} ({mc_ver})"
            profile_id = _sanitize_profile_name(f"{self.project_title}-{mc_ver}")

            src_ver_dir = GAME_DIR / "versions" / base_ver_id
            dst_ver_dir = GAME_DIR / "versions" / profile_id

            if src_ver_dir.exists() and profile_id != base_ver_id:
                dst_ver_dir.mkdir(parents=True, exist_ok=True)
                src_json = src_ver_dir / f"{base_ver_id}.json"
                dst_json = dst_ver_dir / f"{profile_id}.json"
                if src_json.exists():
                    ver_meta = json.loads(src_json.read_text(encoding="utf-8"))
                    ver_meta["id"] = profile_id
                    dst_json.write_text(json.dumps(ver_meta, indent=2), encoding="utf-8")

                src_jar = src_ver_dir / f"{base_ver_id}.jar"
                dst_jar = dst_ver_dir / f"{profile_id}.jar"
                if src_jar.exists() and not dst_jar.exists():
                    shutil.copy2(src_jar, dst_jar)
            else:
                profile_id = base_ver_id

            self._save_profile_icon(profile_id, fallback_extract_dir=extract_dir)

            instance_dir = get_version_game_dir(profile_id)
            instance_dir.mkdir(parents=True, exist_ok=True)

            pack_files = index_data.get("files", [])
            total_files = max(1, len(pack_files))
            for idx, entry in enumerate(pack_files, start=1):
                env = entry.get("env", {})
                if env.get("client") == "unsupported":
                    continue

                rel_path = entry.get("path", "").lstrip("/\\")
                downloads = entry.get("downloads", [])
                if not rel_path or not downloads:
                    continue

                dest_file = instance_dir / rel_path
                if instance_dir.resolve() not in dest_file.resolve().parents and dest_file.resolve() != instance_dir.resolve():
                    continue

                self.status_changed.emit(f"Завантаження модів збірки ({idx}/{total_files}): {dest_file.name}")
                self.progress_changed.emit(idx, total_files)

                for dl_url in downloads:
                    try:
                        _download_file(dl_url, dest_file)
                        break
                    except Exception:
                        continue

            for override_folder in ("overrides", "client-overrides"):
                ov_path = extract_dir / override_folder
                if ov_path.exists() and ov_path.is_dir():
                    self.status_changed.emit(f"Застосування конфігів збірки ({override_folder})...")
                    for src_item in ov_path.rglob("*"):
                        if src_item.is_file():
                            rel = src_item.relative_to(ov_path)
                            target_item = instance_dir / rel
                            target_item.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(src_item, target_item)

            ver_suffix = f" v{pack_ver_name}" if pack_ver_name else ""
            self.finished_install.emit(
                True,
                f"Збірку «{self.project_title}{ver_suffix}» повністю встановлено ({len(pack_files)} файлів)!",
                profile_id,
                alias_label,
            )

    def _install_single_mod(self):
        files = self.version_obj.get("files", [])
        jar_file = self._pick_primary_file(files, ".jar")
        if not jar_file or not jar_file.get("url"):
            self.finished_install.emit(False, "Не знайдено .jar файл для цього мода.", "", "")
            return

        game_vers = self.version_obj.get("game_versions", [])
        loaders = [l.lower() for l in self.version_obj.get("loaders", [])]

        if self.preferred_mc_ver and self.preferred_mc_ver in game_vers:
            mc_ver = self.preferred_mc_ver
        else:
            mc_ver = game_vers[0] if game_vers else "1.20.4"

        if self.preferred_loader in loaders:
            chosen_loader = self.preferred_loader
        elif "fabric" in loaders:
            chosen_loader = "fabric"
        elif "forge" in loaders:
            chosen_loader = "forge"
        elif "neoforge" in loaders:
            chosen_loader = "neoforge"
        elif "quilt" in loaders:
            chosen_loader = "fabric"
        else:
            chosen_loader = "fabric"

        target_ver = self.target_version_id
        alias_name = ""

        if not target_ver:
            target_ver = self._install_loader_instance(mc_ver, chosen_loader)
            alias_name = f"{chosen_loader.capitalize()} {mc_ver} ({self.project_title})"
            self._save_profile_icon(target_ver)
        else:
            mc_ver, chosen_loader = self._detect_target_mc_and_loader(target_ver, mc_ver, chosen_loader)

        mods_dir = get_version_game_dir(target_ver) / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)

        self.status_changed.emit(f"Перевірка обов'язкових залежностей для «{self.project_title}»...")
        self.progress_changed.emit(10, 100)
        required_deps = self._resolve_required_dependencies(self.version_obj, mc_ver, chosen_loader)

        download_queue: list[tuple[str, dict]] = [(self.project_title, jar_file)]
        installed_dep_names: list[str] = []

        for dep_title, dep_ver_obj in required_deps:
            dep_jar = self._pick_primary_file(dep_ver_obj.get("files", []), ".jar")
            if dep_jar and dep_jar.get("url"):
                download_queue.append((dep_title, dep_jar))
                installed_dep_names.append(dep_title)

        total_items = len(download_queue)
        for idx, (item_title, item_jar) in enumerate(download_queue, start=1):
            dest_jar = mods_dir / item_jar["filename"]
            if idx > 1 and dest_jar.exists():
                continue
            self.status_changed.emit(
                f"Завантаження ({idx}/{total_items}): {item_title} ({item_jar['filename']})..."
            )
            self.progress_changed.emit(int((idx / total_items) * 100), 100)
            _download_file(item_jar["url"], dest_jar)

        if installed_dep_names:
            deps_str = ", ".join(installed_dep_names)
            result_msg = (
                f"Мод «{self.project_title}» встановлено у «{target_ver}»!\n"
                f"Автоматично доставлено обов'язкові моди: {deps_str}."
            )
        else:
            result_msg = f"Мод «{self.project_title}» встановлено у збірку «{target_ver}»!"

        self.finished_install.emit(True, result_msg, target_ver, alias_name)