import json
import os
import uuid
from pathlib import Path

LAUNCHER_DIR = Path(os.getenv("APPDATA", Path.home())) / ".custom_minecraft_launcher"
GAME_DIR = LAUNCHER_DIR / "minecraft"
INSTANCES_DIR = GAME_DIR / "instances"
SKINS_DIR = LAUNCHER_DIR / "skins"
TOOLS_DIR = LAUNCHER_DIR / "tools"
CONFIG_FILE = LAUNCHER_DIR / "config.json"


def get_system_ram_gb() -> int:
    """Повертає загальний обсяг ОЗУ в ГБ."""
    try:
        if os.name == "nt":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(stat)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            return max(2, int(stat.ullTotalPhys // (1024 ** 3)))
        else:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            return max(2, int((pages * page_size) // (1024 ** 3)))
    except Exception:
        return 8


def make_offline_account(username: str, skin_path: str = "") -> dict:
    """Створює запис офлайн-профілю зі стабільним UUID."""
    offline_uuid = str(uuid.uuid3(uuid.NAMESPACE_DNS, f"OfflinePlayer:{username}"))
    return {
        "username": username,
        "uuid": offline_uuid,
        "type": "offline",
        "skin_path": skin_path,
        "skin_model": "classic",
    }


def get_version_game_dir(version_id: str) -> Path:
    """Повертає ізольовану робочу папку для конкретної збірки або версії."""
    clean = "".join(c if c.isalnum() or c in "._- " else "_" for c in (version_id or "default")).strip()
    if not clean:
        clean = "default"
    return INSTANCES_DIR / clean


def load_config() -> dict:
    default_acc = make_offline_account("Player")
    default_config = {
        "username": default_acc["username"],
        "account_type": "offline",
        "account_uuid": default_acc["uuid"],
        "version": "1.20.4",
        "ram_gb": min(4, get_system_ram_gb()),
        "custom_skin_path": "",
        "version_aliases": {},
        "accounts": [default_acc],
    }

    if not CONFIG_FILE.exists():
        return default_config

    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        merged = {**default_config, **data}

        if not isinstance(merged.get("accounts"), list) or len(merged["accounts"]) == 0:
            merged["accounts"] = [
                make_offline_account(
                    merged.get("username", "Player"),
                    merged.get("custom_skin_path", ""),
                )
            ]

        for acc in merged["accounts"]:
            acc.setdefault("type", "offline")
            acc.setdefault("skin_path", "")
            acc.setdefault("skin_model", "classic")

        active_name = merged.get("username", "")
        active_acc = next(
            (a for a in merged["accounts"] if a.get("username") == active_name),
            merged["accounts"][0],
        )
        merged["username"] = active_acc["username"]
        merged["account_type"] = active_acc.get("type", "offline")
        merged["account_uuid"] = active_acc.get("uuid", "")
        merged["custom_skin_path"] = active_acc.get("skin_path", "")

        return merged
    except Exception:
        return default_config


def save_config(config: dict) -> None:
    LAUNCHER_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")