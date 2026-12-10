from PIL import Image, ImageDraw


def create_base_tile(size: int = 256) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    radius = int(size * 0.22)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(11, 17, 30, 255),
        outline=(56, 189, 248, 255),
        width=max(2, size // 32),
    )
    return img, draw


def make_launcher_icon(filename: str = "launcher.ico"):
    size = 256
    img, draw = create_base_tile(size)
    cx, cy = size // 2, size // 2
    r = int(size * 0.28)

    # Ізометричний 3D-куб
    top_poly = [(cx, cy - r), (cx + r, cy - r // 2), (cx, cy), (cx - r, cy - r // 2)]
    left_poly = [(cx - r, cy - r // 2), (cx, cy), (cx, cy + r), (cx - r, cy + r // 2)]
    right_poly = [(cx, cy), (cx + r, cy - r // 2), (cx + r, cy + r // 2), (cx, cy + r)]

    draw.polygon(top_poly, fill=(52, 211, 153, 255))
    draw.polygon(left_poly, fill=(14, 165, 233, 255))
    draw.polygon(right_poly, fill=(2, 132, 199, 255))

    img.save(
        filename,
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Створено: {filename}")


def make_installer_icon(filename: str = "installer.ico"):
    size = 256
    img, draw = create_base_tile(size)
    cx = size // 2

    # Стрілка завантаження вниз
    shaft_w = int(size * 0.14)
    draw.rounded_rectangle(
        [cx - shaft_w // 2, int(size * 0.24), cx + shaft_w // 2, int(size * 0.56)],
        radius=8,
        fill=(56, 189, 248, 255),
    )
    arrow_head = [
        (cx - int(size * 0.20), int(size * 0.50)),
        (cx + int(size * 0.20), int(size * 0.50)),
        (cx, int(size * 0.72)),
    ]
    draw.polygon(arrow_head, fill=(16, 185, 129, 255))

    # Нижня платформа
    draw.rounded_rectangle(
        [int(size * 0.26), int(size * 0.75), int(size * 0.74), int(size * 0.81)],
        radius=6,
        fill=(226, 232, 240, 255),
    )

    img.save(
        filename,
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Створено: {filename}")


if __name__ == "__main__":
    make_launcher_icon()
    make_installer_icon()