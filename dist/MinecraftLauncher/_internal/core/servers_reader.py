import base64
import struct
from pathlib import Path
from core.config import GAME_DIR, get_version_game_dir


class _NBTReader:
    """Мінімальний бінарний читач несжатого NBT (формат servers.dat у Minecraft)."""

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def read_byte(self) -> int:
        val = self.data[self.pos]
        self.pos += 1
        return val

    def read_short(self) -> int:
        val = struct.unpack(">h", self.data[self.pos : self.pos + 2])[0]
        self.pos += 2
        return val

    def read_ushort(self) -> int:
        val = struct.unpack(">H", self.data[self.pos : self.pos + 2])[0]
        self.pos += 2
        return val

    def read_int(self) -> int:
        val = struct.unpack(">i", self.data[self.pos : self.pos + 4])[0]
        self.pos += 4
        return val

    def read_string(self) -> str:
        length = self.read_ushort()
        raw = self.data[self.pos : self.pos + length]
        self.pos += length
        return raw.decode("utf-8", errors="replace")

    def skip_payload(self, tag_type: int):
        if tag_type == 1:  # Byte
            self.pos += 1
        elif tag_type == 2:  # Short
            self.pos += 2
        elif tag_type in (3, 5):  # Int, Float
            self.pos += 4
        elif tag_type in (4, 6):  # Long, Double
            self.pos += 8
        elif tag_type == 7:  # Byte_Array
            n = self.read_int()
            self.pos += n
        elif tag_type == 8:  # String
            self.read_string()
        elif tag_type == 9:  # List
            elem_type = self.read_byte()
            count = self.read_int()
            for _ in range(count):
                self.skip_payload(elem_type)
        elif tag_type == 10:  # Compound
            while self.pos < len(self.data):
                t = self.read_byte()
                if t == 0:
                    break
                self.read_string()
                self.skip_payload(t)
        elif tag_type == 11:  # Int_Array
            n = self.read_int()
            self.pos += n * 4
        elif tag_type == 12:  # Long_Array
            n = self.read_int()
            self.pos += n * 8


def _pack_nbt_string(name: str, value: str) -> bytes:
    name_b = name.encode("utf-8")
    val_b = value.encode("utf-8")
    return (
        b"\x08"
        + struct.pack(">H", len(name_b))
        + name_b
        + struct.pack(">H", len(val_b))
        + val_b
    )


def parse_servers_dat(file_path: Path) -> list[dict]:
    """Повертає список словників {'name': str, 'ip': str, 'icon_b64': str, 'icon_bytes': bytes}."""
    if not file_path.exists() or not file_path.is_file():
        return []

    try:
        raw = file_path.read_bytes()
        reader = _NBTReader(raw)
        root_type = reader.read_byte()
        if root_type != 10:
            return []
        reader.read_string()

        servers = []
        while reader.pos < len(raw):
            tag_type = reader.read_byte()
            if tag_type == 0:
                break
            tag_name = reader.read_string()
            if tag_type == 9 and tag_name == "servers":
                elem_type = reader.read_byte()
                count = reader.read_int()
                for _ in range(count):
                    if elem_type != 10:
                        reader.skip_payload(elem_type)
                        continue
                    srv = {"name": "Сервер Minecraft", "ip": "", "icon_b64": "", "icon_bytes": b""}
                    while reader.pos < len(raw):
                        sub_type = reader.read_byte()
                        if sub_type == 0:
                            break
                        sub_name = reader.read_string()
                        if sub_type == 8 and sub_name == "name":
                            srv["name"] = reader.read_string()
                        elif sub_type == 8 and sub_name == "ip":
                            srv["ip"] = reader.read_string()
                        elif sub_type == 8 and sub_name == "icon":
                            b64_icon = reader.read_string()
                            srv["icon_b64"] = b64_icon
                            try:
                                srv["icon_bytes"] = base64.b64decode(b64_icon)
                            except Exception:
                                srv["icon_bytes"] = b""
                        else:
                            reader.skip_payload(sub_type)
                    if srv["ip"]:
                        servers.append(srv)
            else:
                reader.skip_payload(tag_type)
        return servers
    except Exception:
        return []


def write_servers_dat(file_path: Path, servers: list[dict]) -> None:
    """Записує список серверів у бінарний формат NBT servers.dat для Minecraft."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    buf = bytearray()
    # Root TAG_Compound (type 10, empty name "")
    buf.append(0x0A)
    buf.extend(struct.pack(">H", 0))

    # TAG_List "servers" (type 9), element type TAG_Compound (10)
    list_name = b"servers"
    buf.append(0x09)
    buf.extend(struct.pack(">H", len(list_name)))
    buf.extend(list_name)
    buf.append(0x0A)
    buf.extend(struct.pack(">i", len(servers)))

    for srv in servers:
        buf.extend(_pack_nbt_string("name", srv.get("name", "Сервер Minecraft")))
        buf.extend(_pack_nbt_string("ip", srv.get("ip", "")))
        if srv.get("icon_b64"):
            buf.extend(_pack_nbt_string("icon", srv["icon_b64"]))
        buf.append(0x00)  # TAG_End для Compound елемента

    buf.append(0x00)  # TAG_End для Root Compound
    file_path.write_bytes(bytes(buf))


def get_target_servers_file(version_id: str) -> Path:
    """Повертає шлях до servers.dat конкретної збірки."""
    instance_dir = get_version_game_dir(version_id)
    return instance_dir / "servers.dat"


def get_servers_for_version(version_id: str) -> tuple[list[dict], Path]:
    """Зчитує сервери з директорії обраної версії; якщо там ще немає servers.dat — бере з головної .minecraft."""
    instance_file = get_target_servers_file(version_id)
    if instance_file.exists():
        return parse_servers_dat(instance_file), instance_file

    root_file = GAME_DIR / "servers.dat"
    return parse_servers_dat(root_file), root_file


def add_server_to_version(version_id: str, name: str, ip: str) -> None:
    """Додає новий сервер у servers.dat обраної збірки, щоб він з'явився і в лаунчері, і в грі."""
    target_file = get_target_servers_file(version_id)
    existing, _ = get_servers_for_version(version_id)
    clean_name = name.strip() or "Сервер Minecraft"
    clean_ip = ip.strip()
    existing.append({"name": clean_name, "ip": clean_ip, "icon_b64": "", "icon_bytes": b""})
    write_servers_dat(target_file, existing)


def remove_server_from_version(version_id: str, ip: str, name: str) -> None:
    """Видаляє сервер зі списку servers.dat обраної збірки."""
    target_file = get_target_servers_file(version_id)
    existing, _ = get_servers_for_version(version_id)
    updated = [
        s for s in existing if not (s.get("ip") == ip and s.get("name") == name)
    ]
    write_servers_dat(target_file, updated)