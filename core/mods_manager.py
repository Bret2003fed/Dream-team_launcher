import json
import re
import shutil
import zipfile
from pathlib import Path
from core.config import get_version_game_dir


def get_mods_dir(version_id: str) -> Path:
    """Повертає ізольовану папку mods для конкретної версії Minecraft."""
    mods_dir = get_version_game_dir(version_id) / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    return mods_dir


def _extract_jar_metadata(jar_path: Path) -> dict:
    """Зчитує метадані й іконку мода з маніфесту JAR."""
    meta = {
        "name": jar_path.name.replace(".jar.disabled", "").replace(".jar", ""),
        "mod_version": "",
        "description": "",
        "loader": "JAR",
        "icon_bytes": b"",
    }

    try:
        with zipfile.ZipFile(jar_path, "r") as zf:
            names = set(zf.namelist())
            icon_internal_path = ""

            # 1. Fabric / Quilt (fabric.mod.json)
            if "fabric.mod.json" in names:
                raw = zf.read("fabric.mod.json").decode("utf-8", errors="replace")
                data = json.loads(raw, strict=False)
                meta["loader"] = "FABRIC"
                if data.get("name"):
                    meta["name"] = str(data["name"]).strip()
                if data.get("version"):
                    meta["mod_version"] = str(data["version"]).strip()
                if data.get("description"):
                    meta["description"] = str(data["description"]).strip().replace("\n", " ")
                icon_val = data.get("icon")
                if isinstance(icon_val, str):
                    icon_internal_path = icon_val.lstrip("/")
                elif isinstance(icon_val, dict) and icon_val:
                    best_key = sorted(icon_val.keys(), key=lambda k: int(k) if str(k).isdigit() else 0)[-1]
                    icon_internal_path = str(icon_val[best_key]).lstrip("/")

            elif "quilt.mod.json" in names:
                data = json.loads(zf.read("quilt.mod.json").decode("utf-8", errors="replace"))
                loader_data = data.get("quilt_loader", {})
                metadata = loader_data.get("metadata", {})
                meta["loader"] = "QUILT"
                if metadata.get("name"):
                    meta["name"] = str(metadata["name"]).strip()
                if loader_data.get("version"):
                    meta["mod_version"] = str(loader_data["version"]).strip()
                if metadata.get("description"):
                    meta["description"] = (
                        str(metadata["description"]).strip().replace("\n", " ")
                    )
                icon_val = metadata.get("icon")
                if isinstance(icon_val, str):
                    icon_internal_path = icon_val.lstrip("/")
                elif isinstance(icon_val, dict) and icon_val:
                    best_key = sorted(
                        icon_val.keys(),
                        key=lambda key: int(key) if str(key).isdigit() else 0,
                    )[-1]
                    icon_internal_path = str(icon_val[best_key]).lstrip("/")

            # 2. Modern Forge / NeoForge (META-INF/mods.toml або neoforge.mods.toml)
            elif "META-INF/mods.toml" in names or "META-INF/neoforge.mods.toml" in names:
                toml_name = (
                    "META-INF/neoforge.mods.toml"
                    if "META-INF/neoforge.mods.toml" in names
                    else "META-INF/mods.toml"
                )
                raw = zf.read(toml_name).decode("utf-8", errors="replace")
                meta["loader"] = "FORGE"

                dn_m = re.search(r'displayName\s*=\s*["\']([^"\']+)["\']', raw)
                ver_m = re.search(r'version\s*=\s*["\']([^"\']+)["\']', raw)
                logo_m = re.search(r'logoFile\s*=\s*["\']([^"\']+)["\']', raw)
                desc_m = re.search(r'description\s*=\s*(?:"""(.*?)"""|\'\'\'(.*?)\'\'\'|["\']([^"\']+)["\'])', raw, re.DOTALL)

                if dn_m:
                    meta["name"] = dn_m.group(1).strip()
                if ver_m and "${" not in ver_m.group(1):
                    meta["mod_version"] = ver_m.group(1).strip()
                if logo_m:
                    icon_internal_path = logo_m.group(1).lstrip("/")
                if desc_m:
                    raw_desc = desc_m.group(1) or desc_m.group(2) or desc_m.group(3) or ""
                    meta["description"] = " ".join(raw_desc.split())

            # 3. Legacy Forge 1.12.2 і старіші (mcmod.info)
            elif "mcmod.info" in names:
                raw = zf.read("mcmod.info").decode("utf-8", errors="replace")
                parsed = json.loads(raw, strict=False)
                entry = parsed[0] if isinstance(parsed, list) and parsed else (
                    parsed.get("modList", [{}])[0] if isinstance(parsed, dict) else {}
                )
                meta["loader"] = "FORGE"
                if entry.get("name"):
                    meta["name"] = str(entry["name"]).strip()
                if entry.get("version"):
                    meta["mod_version"] = str(entry["version"]).strip()
                if entry.get("description"):
                    meta["description"] = str(entry["description"]).strip().replace("\n", " ")
                if entry.get("logoFile"):
                    icon_internal_path = str(entry["logoFile"]).lstrip("/")

            if icon_internal_path and icon_internal_path in names:
                meta["icon_bytes"] = zf.read(icon_internal_path)
    except Exception:
        pass

    return meta


def list_mods_for_version(version_id: str) -> list[dict]:
    """Повертає відсортований список усіх активних (.jar) та вимкнених (.jar.disabled) модів."""
    mods_dir = get_mods_dir(version_id)
    mods = []

    for item in mods_dir.iterdir():
        if not item.is_file():
            continue
        low = item.name.lower()
        if low.endswith(".jar"):
            enabled = True
        elif low.endswith(".jar.disabled"):
            enabled = False
        else:
            continue

        meta = _extract_jar_metadata(item)
        size_kb = max(1, item.stat().st_size // 1024)
        mods.append(
            {
                "filename": item.name,
                "path": item,
                "enabled": enabled,
                "name": meta["name"],
                "mod_version": meta["mod_version"],
                "description": meta["description"],
                "loader": meta["loader"],
                "icon_bytes": meta["icon_bytes"],
                "size_kb": size_kb,
            }
        )

    mods.sort(key=lambda m: (not m["enabled"], m["name"].lower()))
    return mods


def toggle_mod_state(mod_path: Path) -> Path:
    """Перемикає мод між .jar (увімкнено) та .jar.disabled (вимкнено)."""
    if not mod_path.exists():
        return mod_path

    name = mod_path.name
    if name.lower().endswith(".jar.disabled"):
        new_name = name[: -len(".disabled")]
    elif name.lower().endswith(".jar"):
        new_name = name + ".disabled"
    else:
        return mod_path

    target = mod_path.with_name(new_name)
    if target.exists():
        target.unlink()
    mod_path.rename(target)
    return target


def add_mod_files_to_version(version_id: str, file_paths: list[str]) -> int:
    """Копіює вибрані .jar файли у папку mods обраної версії."""
    mods_dir = get_mods_dir(version_id)
    copied = 0
    for fp in file_paths:
        src = Path(fp)
        if src.exists() and src.is_file() and src.name.lower().endswith((".jar", ".jar.disabled")):
            dest = mods_dir / src.name
            shutil.copy2(src, dest)
            copied += 1
    return copied


def delete_mod_file(mod_path: Path) -> bool:
    """Видаляє файл мода з папки mods."""
    try:
        if mod_path.exists() and mod_path.is_file():
            mod_path.unlink()
            return True
    except Exception:
        pass
    return False