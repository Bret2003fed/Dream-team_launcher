import math
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTransform,
)
from PyQt5.QtWidgets import QWidget


def _solve_3x3(m: list[list[float]], b: list[float]) -> list[float] | None:
    """Розв'язує систему 3x3 методом Гауса для побудови афінного перетворення трикутника."""
    a = [row[:] + [b[i]] for i, row in enumerate(m)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-8:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        div = a[col][col]
        for j in range(col, 4):
            a[col][j] /= div
        for r in range(3):
            if r != col:
                factor = a[r][col]
                for j in range(col, 4):
                    a[r][j] -= factor * a[col][j]
    return [a[0][3], a[1][3], a[2][3]]


def _triangle_transform(src: list[QPointF], dst: list[QPointF]) -> QTransform | None:
    """Обчислює QTransform, який переводить 3 точки текстури src у 3 екранні точки dst."""
    m = [
        [src[0].x(), src[0].y(), 1.0],
        [src[1].x(), src[1].y(), 1.0],
        [src[2].x(), src[2].y(), 1.0],
    ]
    tx = _solve_3x3(m, [dst[0].x(), dst[1].x(), dst[2].x()])
    ty = _solve_3x3(m, [dst[0].y(), dst[1].y(), dst[2].y()])
    if tx is None or ty is None:
        return None
    return QTransform(tx[0], ty[0], tx[1], ty[1], tx[2], ty[2])


def _expand_triangle(pts: list[QPointF], margin: float = 0.45) -> list[QPointF]:
    """Трохи розширює трикутник від центру мас, щоб прибрати мікрощілину на діагоналі грані."""
    cx = (pts[0].x() + pts[1].x() + pts[2].x()) / 3.0
    cy = (pts[0].y() + pts[1].y() + pts[2].y()) / 3.0
    expanded = []
    for p in pts:
        dx = p.x() - cx
        dy = p.y() - cy
        length = math.hypot(dx, dy)
        if length > 1e-5:
            scale = (length + margin) / length
            expanded.append(QPointF(cx + dx * scale, cy + dy * scale))
        else:
            expanded.append(p)
    return expanded


class Skin3DViewer(QWidget):
    """Інтерактивний 3D-рендерер скіна Minecraft (обертання на 360° мишкою)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.OpenHandCursor)
        self.setMinimumHeight(235)
        self._skin = QImage()
        self._is_slim = False
        self._yaw = -0.38
        self._pitch = 0.14
        self._dragging = False
        self._last_pos = QPointF()

    def set_skin_image(self, skin_img: QImage):
        if skin_img is None or skin_img.isNull():
            self._skin = QImage()
            self.update()
            return

        if skin_img.height() == 32 and skin_img.width() == 64:
            upgraded = QImage(64, 64, QImage.Format_ARGB32)
            upgraded.fill(Qt.transparent)
            p = QPainter(upgraded)
            p.drawImage(0, 0, skin_img)
            p.drawImage(QRectF(16, 48, 16, 16), skin_img, QRectF(0, 16, 16, 16))
            p.drawImage(QRectF(32, 48, 16, 16), skin_img, QRectF(40, 16, 16, 16))
            p.end()
            self._skin = upgraded
        else:
            self._skin = skin_img.convertToFormat(QImage.Format_ARGB32)

        self._sanitize_overlay_transparency()
        self._is_slim = self._detect_slim_arms(self._skin)
        self.update()

    def set_slim(self, slim: bool):
        self._is_slim = bool(slim)
        self.update()

    def _sanitize_overlay_transparency(self):
        """Очищає суцільну заливку другого шару, якщо скін збережений без прозорості."""
        if self._skin.width() < 64 or self._skin.height() < 64:
            return

        # Перевіряємо кутові порожні пікселі текстури, які в нормальному скіні завжди прозорі
        corner_samples = [
            self._skin.pixelColor(0, 0),
            self._skin.pixelColor(32, 0),
            self._skin.pixelColor(56, 0),
        ]
        # Якщо альфа-канал скрізь 255 (немає прозорості взагалі) — прибираємо фоновий колір у зонах оверлею
        has_any_alpha = False
        for y in range(64):
            for x in range(64):
                if self._skin.pixelColor(x, y).alpha() < 255:
                    has_any_alpha = True
                    break
            if has_any_alpha:
                break

        if has_any_alpha:
            return

        bg = corner_samples[0]
        overlay_rects = [
            QRectF(32, 0, 32, 16),   # Hat
            QRectF(0, 32, 56, 16),   # Jacket + Right Sleeve + Right Pants
            QRectF(0, 48, 16, 16),   # Left Pants
            QRectF(48, 48, 16, 16),  # Left Sleeve
        ]
        for rect in overlay_rects:
            for y in range(int(rect.top()), int(rect.bottom())):
                for x in range(int(rect.left()), int(rect.right())):
                    c = self._skin.pixelColor(x, y)
                    if c == bg or (c.red() == 0 and c.green() == 0 and c.blue() == 0):
                        self._skin.setPixelColor(x, y, QColor(0, 0, 0, 0))

    @staticmethod
    def _detect_slim_arms(img: QImage) -> bool:
        """Автовизначення тонких рук Alex (3px) проти класичних Steve (4px)."""
        if img.width() < 64 or img.height() < 64:
            return False
        for y in range(20, 32):
            if QColor.fromRgba(img.pixel(54, y)).alpha() > 0 or QColor.fromRgba(img.pixel(55, y)).alpha() > 0:
                return False
        return True

    def reset_view(self):
        self._yaw = -0.38
        self._pitch = 0.14
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._last_pos = event.localPos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            delta = event.localPos() - self._last_pos
            self._last_pos = event.localPos()
            self._yaw += delta.x() * 0.013
            self._pitch = max(-1.15, min(1.15, self._pitch + delta.y() * 0.011))
            self.update()
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.reset_view()
            event.accept()

    def _project(self, x: float, y: float, z: float, cx: float, cy: float, scale: float) -> tuple[QPointF, float]:
        # +Z спрямовано до камери (обличчя спереду), -Z — у глибину екрана (спина)
        cos_y, sin_y = math.cos(self._yaw), math.sin(self._yaw)
        x1 = x * cos_y + z * sin_y
        z1 = -x * sin_y + z * cos_y

        cos_p, sin_p = math.cos(self._pitch), math.sin(self._pitch)
        y2 = y * cos_p - z1 * sin_p
        z2 = y * sin_p + z1 * cos_p

        dist = 82.0
        persp = dist / (dist - z2)
        return QPointF(cx + x1 * scale * persp, cy + y2 * scale * persp), z2

    def _crop_uv(self, u: int, v: int, w: int, h: int, flip_x: bool = False) -> QImage:
        part = self._skin.copy(u, v, w, h)
        if flip_x:
            part = part.mirrored(True, False)
        return part

    def _draw_textured_quad(self, painter: QPainter, quad: list[QPointF], tex: QImage, shade: float):
        if tex.isNull() or tex.width() == 0 or tex.height() == 0:
            return

        w, h = float(tex.width()), float(tex.height())
        src1 = [QPointF(0, 0), QPointF(w, 0), QPointF(w, h)]
        dst1 = [quad[0], quad[1], quad[2]]

        src2 = [QPointF(0, 0), QPointF(w, h), QPointF(0, h)]
        dst2 = [quad[0], quad[2], quad[3]]

        for src, dst in ((src1, dst1), (src2, dst2)):
            tf = _triangle_transform(src, dst)
            if tf is None:
                continue
            clip_poly = QPolygonF(_expand_triangle(dst, margin=0.45))
            clip_path = QPainterPath()
            clip_path.addPolygon(clip_poly)

            painter.save()
            painter.setClipPath(clip_path)
            painter.setTransform(tf, True)
            painter.drawImage(QPointF(0, 0), tex)
            if shade < 0.99:
                alpha = int(min(180, max(0, (1.0 - shade) * 255)))
                painter.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, alpha))
            painter.restore()

    def _build_box_faces(
        self,
        center: tuple[float, float, float],
        size: tuple[float, float, float],
        uv_map: dict[str, tuple[int, int, int, int]],
        is_overlay: bool,
        cx: float,
        cy: float,
        scale: float,
    ) -> list[tuple[float, list[QPointF], QImage, float]]:
        ox, oy, oz = center
        sx, sy, sz = size
        hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0

        # 8 вершин паралелепіпеда (+Y вниз, +Z до глядача)
        verts_3d = [
            (ox - hx, oy - hy, oz + hz),  # 0: front-top-left
            (ox + hx, oy - hy, oz + hz),  # 1: front-top-right
            (ox + hx, oy + hy, oz + hz),  # 2: front-bot-right
            (ox - hx, oy + hy, oz + hz),  # 3: front-bot-left
            (ox + hx, oy - hy, oz - hz),  # 4: back-top-right
            (ox - hx, oy - hy, oz - hz),  # 5: back-top-left
            (ox - hx, oy + hy, oz - hz),  # 6: back-bot-left
            (ox + hx, oy + hy, oz - hz),  # 7: back-bot-right
        ]

        proj = [self._project(vx, vy, vz, cx, cy, scale) for vx, vy, vz in verts_3d]

        face_defs = [
            ("front", (0, 1, 2, 3), 1.00),
            ("back", (4, 5, 6, 7), 0.78),
            ("left", (5, 0, 3, 6), 0.88),
            ("right", (1, 4, 7, 2), 0.88),
            ("top", (5, 4, 1, 0), 1.00),
            ("bottom", (3, 2, 7, 6), 0.68),
        ]

        faces = []
        for fname, indices, shade in face_defs:
            if fname not in uv_map:
                continue
            pts = [proj[i][0] for i in indices]
            avg_z = sum(proj[i][1] for i in indices) / 4.0

            # Відсікаємо тильні грані (на екрані вони закручені проти годинникової стрілки)
            cross = (pts[1].x() - pts[0].x()) * (pts[2].y() - pts[0].y()) - (
                pts[1].y() - pts[0].y()
            ) * (pts[2].x() - pts[0].x())
            if cross <= 0:
                continue

            # Більший Z = ближче до камери; другий шар одягу має +0.25 до Z
            z_bias = 0.25 if is_overlay else 0.0
            u, v, uw, uh = uv_map[fname]
            tex = self._crop_uv(u, v, uw, uh)
            faces.append((avg_z + z_bias, pts, tex, shade))

        return faces

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)

        w, h = self.width(), self.height()
        cx = w / 2.0
        cy = h * 0.47
        scale = min(w / 22.0, h / 35.0)

        # М'яка тінь під ногами персонажа
        foot_pt, _ = self._project(0.0, 16.5, 0.0, cx, cy, scale)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 75))
        painter.drawEllipse(QPointF(foot_pt.x(), foot_pt.y() + 2), scale * 7.2, scale * 2.1)

        if self._skin.isNull():
            painter.setPen(QPen(QColor("#64748b"), 1))
            painter.drawText(self.rect(), Qt.AlignCenter, "Завантаження 3D...")
            return

        arm_w = 3.0 if self._is_slim else 4.0
        arm_u_w = 3 if self._is_slim else 4
        arm_x = 4.0 + arm_w / 2.0

        parts = [
            # Голова + шолом/волосся (2-й шар)
            ((0.0, -12.0, 0.0), (8.0, 8.0, 8.0), {
                "top": (8, 0, 8, 8), "bottom": (16, 0, 8, 8),
                "left": (0, 8, 8, 8), "front": (8, 8, 8, 8),
                "right": (16, 8, 8, 8), "back": (24, 8, 8, 8),
            }, False),
            ((0.0, -12.0, 0.0), (8.7, 8.7, 8.7), {
                "top": (40, 0, 8, 8), "bottom": (48, 0, 8, 8),
                "left": (32, 8, 8, 8), "front": (40, 8, 8, 8),
                "right": (48, 8, 8, 8), "back": (56, 8, 8, 8),
            }, True),

            # Тулуб + куртка
            ((0.0, -2.0, 0.0), (8.0, 12.0, 4.0), {
                "top": (20, 16, 8, 4), "bottom": (28, 16, 8, 4),
                "left": (16, 20, 4, 12), "front": (20, 20, 8, 12),
                "right": (28, 20, 4, 12), "back": (32, 20, 8, 12),
            }, False),
            ((0.0, -2.0, 0.0), (8.45, 12.45, 4.45), {
                "top": (20, 32, 8, 4), "bottom": (28, 32, 8, 4),
                "left": (16, 36, 4, 12), "front": (20, 36, 8, 12),
                "right": (28, 36, 4, 12), "back": (32, 36, 8, 12),
            }, True),

            # Права рука персонажа (на екрані ліворуч, X < 0)
            ((-arm_x, -2.0, 0.0), (arm_w, 12.0, 4.0), {
                "top": (44, 16, arm_u_w, 4), "bottom": (44 + arm_u_w, 16, arm_u_w, 4),
                "left": (40, 20, 4, 12), "front": (44, 20, arm_u_w, 12),
                "right": (44 + arm_u_w, 20, 4, 12), "back": (48 + arm_u_w, 20, arm_u_w, 12),
            }, False),
            ((-arm_x, -2.0, 0.0), (arm_w + 0.42, 12.42, 4.42), {
                "top": (44, 32, arm_u_w, 4), "bottom": (44 + arm_u_w, 32, arm_u_w, 4),
                "left": (40, 36, 4, 12), "front": (44, 36, arm_u_w, 12),
                "right": (44 + arm_u_w, 36, 4, 12), "back": (48 + arm_u_w, 36, arm_u_w, 12),
            }, True),

            # Ліва рука персонажа (на екрані праворуч, X > 0)
            ((arm_x, -2.0, 0.0), (arm_w, 12.0, 4.0), {
                "top": (36, 48, arm_u_w, 4), "bottom": (36 + arm_u_w, 48, arm_u_w, 4),
                "left": (32, 52, 4, 12), "front": (36, 52, arm_u_w, 12),
                "right": (36 + arm_u_w, 52, 4, 12), "back": (40 + arm_u_w, 52, arm_u_w, 12),
            }, False),
            ((arm_x, -2.0, 0.0), (arm_w + 0.42, 12.42, 4.42), {
                "top": (52, 48, arm_u_w, 4), "bottom": (52 + arm_u_w, 48, arm_u_w, 4),
                "left": (48, 52, 4, 12), "front": (52, 52, arm_u_w, 12),
                "right": (52 + arm_u_w, 52, 4, 12), "back": (56 + arm_u_w, 52, arm_u_w, 12),
            }, True),

            # Права нога персонажа (на екрані ліворуч, X = -2)
            ((-2.0, 10.0, 0.0), (4.0, 12.0, 4.0), {
                "top": (4, 16, 4, 4), "bottom": (8, 16, 4, 4),
                "left": (0, 20, 4, 12), "front": (4, 20, 4, 12),
                "right": (8, 20, 4, 12), "back": (12, 20, 4, 12),
            }, False),
            ((-2.0, 10.0, 0.0), (4.42, 12.42, 4.42), {
                "top": (4, 32, 4, 4), "bottom": (8, 32, 4, 4),
                "left": (0, 36, 4, 12), "front": (4, 36, 4, 12),
                "right": (8, 36, 4, 12), "back": (12, 36, 4, 12),
            }, True),

            # Ліва нога персонажа (на екрані праворуч, X = +2)
            ((2.0, 10.0, 0.0), (4.0, 12.0, 4.0), {
                "top": (20, 48, 4, 4), "bottom": (24, 48, 4, 4),
                "left": (16, 52, 4, 12), "front": (20, 52, 4, 12),
                "right": (24, 52, 4, 12), "back": (28, 52, 4, 12),
            }, False),
            ((2.0, 10.0, 0.0), (4.42, 12.42, 4.42), {
                "top": (4, 48, 4, 4), "bottom": (8, 48, 4, 4),
                "left": (0, 52, 4, 12), "front": (4, 52, 4, 12),
                "right": (8, 52, 4, 12), "back": (12, 52, 4, 12),
            }, True),
        ]

        all_faces = []
        for center, size, uv_map, is_overlay in parts:
            all_faces.extend(self._build_box_faces(center, size, uv_map, is_overlay, cx, cy, scale))

        # Сортуємо від далеких граней (менший Z) до ближніх (більший Z)
        all_faces.sort(key=lambda item: item[0])

        for _, quad, tex, shade in all_faces:
            self._draw_textured_quad(painter, quad, tex, shade)