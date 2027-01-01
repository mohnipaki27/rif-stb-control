from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)


class FlowLayout(QLayout):
    """Height-for-width wrapping layout so chips, pills, and buttons never clip on small screens."""

    def __init__(
        self,
        parent: QWidget | None = None,
        margin: int = 0,
        h_spacing: int = 6,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        if margin >= 0:
            self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        item = self.takeAt(0)
        while item is not None:
            item = self.takeAt(0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def horizontalSpacing(self) -> int:
        if self._h_space >= 0:
            return self._h_space
        return self._smart_spacing(QStyle.PixelMetric.PM_LayoutHorizontalSpacing)

    def verticalSpacing(self) -> int:
        if self._v_space >= 0:
            return self._v_space
        return self._smart_spacing(QStyle.PixelMetric.PM_LayoutVerticalSpacing)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, max(1, width), 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        # Report natural single-row horizontal width so sibling QHBoxLayouts give enough room
        # for buttons/chips to sit side-by-side instead of collapsing into a 1-column vertical tower.
        # minimumSize() stays compact so small windows still shrink & wrap smoothly.
        total_w = 0
        max_h = 0
        h_sp = max(0, self.horizontalSpacing())
        visible = 0
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            sz = item.sizeHint()
            if visible > 0:
                total_w += h_sp
            total_w += sz.width()
            max_h = max(max_h, sz.height())
            visible += 1
        m = self.contentsMargins()
        return QSize(total_w + m.left() + m.right(), max_h + m.top() + m.bottom())

    def minimumSize(self) -> QSize:
        # Never force parent wider than the widest single item (clamped gently for tiny windows)
        size = QSize(0, 0)
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            isz = item.minimumSize()
            size = size.expandedTo(QSize(min(isz.width(), 200), isz.height()))
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _smart_spacing(self, pm: QStyle.PixelMetric) -> int:
        parent = self.parent()
        if parent is None:
            return -1
        if parent.isWidgetType():
            return parent.style().pixelMetric(pm, None, parent)
        return parent.spacing()

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        h_sp = self.horizontalSpacing()
        v_sp = self.verticalSpacing()
        lines: list[tuple[int, int, list[tuple[object, int, int, int]]]] = []
        cur_line: list[tuple[object, int, int, int]] = []

        for item in self._items:
            wid = item.widget()
            if wid is not None and wid.isHidden():
                continue
            sp_x = h_sp
            if sp_x == -1 and wid is not None:
                sp_x = wid.style().layoutSpacing(
                    QSizePolicy.ControlType.PushButton,
                    QSizePolicy.ControlType.PushButton,
                    Qt.Orientation.Horizontal,
                )
            sp_y = v_sp
            if sp_y == -1 and wid is not None:
                sp_y = wid.style().layoutSpacing(
                    QSizePolicy.ControlType.PushButton,
                    QSizePolicy.ControlType.PushButton,
                    Qt.Orientation.Vertical,
                )
            sz = item.sizeHint()
            item_w = min(sz.width(), max(60, eff.width())) if eff.width() > 0 else sz.width()
            item_h = sz.height()
            next_x = x + item_w + sp_x
            if next_x - sp_x > eff.right() + 1 and line_h > 0:
                lines.append((y, line_h, cur_line))
                cur_line = []
                x = eff.x()
                y = y + line_h + sp_y
                next_x = x + item_w + sp_x
                line_h = 0
            cur_line.append((item, x, item_w, item_h))
            x = next_x
            line_h = max(line_h, item_h)
        if cur_line:
            lines.append((y, line_h, cur_line))

        if not test_only:
            for ly, lh, entries in lines:
                for item, ix, iw, ih in entries:
                    iy = ly + max(0, (lh - ih) // 2)
                    item.setGeometry(QRect(QPoint(ix, iy), QSize(iw, ih)))
        return y + line_h - rect.y() + m.bottom()


BADGE_PALETTES: dict[str, tuple[QColor, QColor, QColor]] = {
    "sky": (QColor(56, 189, 248, 42), QColor(56, 189, 248, 92), QColor("#38bdf8")),
    "emerald": (QColor(16, 185, 129, 42), QColor(16, 185, 129, 92), QColor("#34d399")),
    "amber": (QColor(245, 158, 11, 42), QColor(245, 158, 11, 92), QColor("#fbbf24")),
    "coral": (QColor(244, 63, 94, 42), QColor(244, 63, 94, 92), QColor("#fb7185")),
    "teal": (QColor(20, 184, 166, 42), QColor(20, 184, 166, 92), QColor("#2dd4bf")),
    "blue": (QColor(59, 130, 246, 42), QColor(59, 130, 246, 92), QColor("#60a5fa")),
}


class IconBadge(QWidget):
    """Dead-center colored squircle vector badge (HiDPI crisp on Windows without external icon themes)."""

    def __init__(self, glyph: str, tone: str = "sky", small: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._glyph = glyph
        self._tone = tone
        self._small = small
        sz = 28 if small else 36
        self.setFixedSize(sz, sz)

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.36)
        bg, bd, fg = BADGE_PALETTES.get(self._tone, BADGE_PALETTES["sky"])
        r = 8.0 if self._small else 10.0
        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        p.setBrush(bg)
        p.setPen(QPen(bd, 1.1))
        p.drawRoundedRect(rect, r, r)

        # Draw crisp centered vector glyph inside inner box
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        s = 6.2 if self._small else 8.0
        pen = QPen(fg, 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        g = self._glyph
        if g == "tv":
            p.drawRoundedRect(QRectF(cx - s, cy - s * 0.72, s * 2, s * 1.25), 2.0, 2.0)
            p.drawLine(QPointF(cx - s * 0.45, cy + s * 0.85), QPointF(cx + s * 0.45, cy + s * 0.85))
        elif g == "monitor":
            p.drawRoundedRect(QRectF(cx - s, cy - s * 0.75, s * 2, s * 1.5), 2.0, 2.0)
            p.drawLine(QPointF(cx - s * 0.65, cy + s * 0.15), QPointF(cx - s * 0.25, cy - s * 0.35))
            p.drawLine(QPointF(cx - s * 0.25, cy - s * 0.35), QPointF(cx + s * 0.15, cy + s * 0.25))
            p.drawLine(QPointF(cx + s * 0.15, cy + s * 0.25), QPointF(cx + s * 0.65, cy - s * 0.2))
        elif g == "vol_down":
            p.drawPolygon([QPointF(cx - s * 0.7, cy - s * 0.28), QPointF(cx - s * 0.25, cy - s * 0.28), QPointF(cx + s * 0.2, cy - s * 0.68), QPointF(cx + s * 0.2, cy + s * 0.68), QPointF(cx - s * 0.25, cy + s * 0.28), QPointF(cx - s * 0.7, cy + s * 0.28)])
            p.drawLine(QPointF(cx + s * 0.5, cy), QPointF(cx + s * 0.9, cy))
        elif g == "vol_up":
            p.drawPolygon([QPointF(cx - s * 0.75, cy - s * 0.28), QPointF(cx - s * 0.3, cy - s * 0.28), QPointF(cx + s * 0.12, cy - s * 0.68), QPointF(cx + s * 0.12, cy + s * 0.68), QPointF(cx - s * 0.3, cy + s * 0.28), QPointF(cx - s * 0.75, cy + s * 0.28)])
            p.drawLine(QPointF(cx + s * 0.42, cy), QPointF(cx + s * 0.9, cy))
            p.drawLine(QPointF(cx + s * 0.66, cy - s * 0.24), QPointF(cx + s * 0.66, cy + s * 0.24))
        elif g == "vol_mute":
            p.drawPolygon([QPointF(cx - s * 0.75, cy - s * 0.28), QPointF(cx - s * 0.3, cy - s * 0.28), QPointF(cx + s * 0.12, cy - s * 0.68), QPointF(cx + s * 0.12, cy + s * 0.68), QPointF(cx - s * 0.3, cy + s * 0.28), QPointF(cx - s * 0.75, cy + s * 0.28)])
            p.drawLine(QPointF(cx + s * 0.42, cy - s * 0.26), QPointF(cx + s * 0.88, cy + s * 0.26))
            p.drawLine(QPointF(cx + s * 0.88, cy - s * 0.26), QPointF(cx + s * 0.42, cy + s * 0.26))
        elif g == "camera":
            p.drawRoundedRect(QRectF(cx - s * 0.9, cy - s * 0.55, s * 1.8, s * 1.25), 2.2, 2.2)
            p.drawEllipse(QPointF(cx, cy + s * 0.08), s * 0.35, s * 0.35)
        elif g == "apk":
            p.drawRoundedRect(QRectF(cx - s * 0.78, cy - s * 0.78, s * 1.56, s * 1.56), 2.5, 2.5)
            p.drawLine(QPointF(cx, cy - s * 0.42), QPointF(cx, cy + s * 0.42))
            p.drawLine(QPointF(cx - s * 0.36, cy + s * 0.08), QPointF(cx, cy + s * 0.44))
            p.drawLine(QPointF(cx + s * 0.36, cy + s * 0.08), QPointF(cx, cy + s * 0.44))
        elif g == "apps":
            d = s * 0.45
            for dx in (-d, d):
                for dy in (-d, d):
                    p.drawRoundedRect(QRectF(cx + dx - s * 0.28, cy + dy - s * 0.28, s * 0.56, s * 0.56), 1.4, 1.4)
        elif g == "broom":
            p.drawLine(QPointF(cx - s * 0.6, cy + s * 0.6), QPointF(cx + s * 0.6, cy - s * 0.6))
            p.drawLine(QPointF(cx - s * 0.75, cy + s * 0.25), QPointF(cx - s * 0.25, cy + s * 0.75))
            p.drawEllipse(QPointF(cx + s * 0.48, cy + s * 0.48), s * 0.14, s * 0.14)
        elif g == "upload":
            p.drawLine(QPointF(cx, cy + s * 0.5), QPointF(cx, cy - s * 0.6))
            p.drawLine(QPointF(cx - s * 0.45, cy - s * 0.15), QPointF(cx, cy - s * 0.62))
            p.drawLine(QPointF(cx + s * 0.45, cy - s * 0.15), QPointF(cx, cy - s * 0.62))
            p.drawLine(QPointF(cx - s * 0.72, cy + s * 0.72), QPointF(cx + s * 0.72, cy + s * 0.72))
        elif g == "gear":
            p.drawEllipse(QPointF(cx, cy), s * 0.45, s * 0.45)
            for k in range(6):
                a = math.radians(k * 60)
                p.drawLine(
                    QPointF(cx + s * 0.55 * math.cos(a), cy + s * 0.55 * math.sin(a)),
                    QPointF(cx + s * 0.85 * math.cos(a), cy + s * 0.85 * math.sin(a)),
                )
        elif g == "vpn":
            p.drawEllipse(QPointF(cx, cy), s * 0.78, s * 0.78)
            p.drawLine(QPointF(cx - s * 0.76, cy), QPointF(cx + s * 0.76, cy))
            p.drawEllipse(QPointF(cx, cy), s * 0.36, s * 0.78)
        elif g == "moon":
            p.drawArc(QRectF(cx - s * 0.72, cy - s * 0.72, s * 1.44, s * 1.44), 45 * 16, 250 * 16)
        elif g == "reboot":
            p.drawArc(QRectF(cx - s * 0.72, cy - s * 0.72, s * 1.44, s * 1.44), 130 * 16, 280 * 16)
            p.drawLine(QPointF(cx, cy - s * 0.88), QPointF(cx, cy - s * 0.15))
        elif g == "remote":
            p.drawRoundedRect(QRectF(cx - s * 0.58, cy - s * 0.85, s * 1.16, s * 1.70), 3.0, 3.0)
            p.drawEllipse(QPointF(cx, cy - s * 0.25), s * 0.22, s * 0.22)
        elif g == "keyboard":
            p.drawRoundedRect(QRectF(cx - s * 0.92, cy - s * 0.55, s * 1.84, s * 1.10), 2.2, 2.2)
            p.drawLine(QPointF(cx - s * 0.45, cy + s * 0.2), QPointF(cx + s * 0.45, cy + s * 0.2))
        elif g == "folder":
            path = QPainterPath()
            path.moveTo(cx - s * 0.85, cy - s * 0.62)
            path.lineTo(cx - s * 0.15, cy - s * 0.62)
            path.lineTo(cx + s * 0.05, cy - s * 0.38)
            path.lineTo(cx + s * 0.85, cy - s * 0.38)
            path.lineTo(cx + s * 0.85, cy + s * 0.65)
            path.lineTo(cx - s * 0.85, cy + s * 0.65)
            path.closeSubpath()
            p.drawPath(path)
        elif g == "fleet":
            p.drawRoundedRect(QRectF(cx - s * 0.85, cy - s * 0.75, s * 0.72, s * 0.62), 1.6, 1.6)
            p.drawRoundedRect(QRectF(cx + s * 0.13, cy - s * 0.75, s * 0.72, s * 0.62), 1.6, 1.6)
            p.drawRoundedRect(QRectF(cx - s * 0.36, cy + s * 0.15, s * 0.72, s * 0.62), 1.6, 1.6)
        elif g == "key":
            p.drawEllipse(QPointF(cx - s * 0.35, cy), s * 0.36, s * 0.36)
            p.drawLine(QPointF(cx + s * 0.02, cy), QPointF(cx + s * 0.82, cy))
            p.drawLine(QPointF(cx + s * 0.55, cy), QPointF(cx + s * 0.55, cy + s * 0.32))
        elif g == "warn":
            path = QPainterPath()
            path.moveTo(cx, cy - s * 0.85)
            path.lineTo(cx + s * 0.90, cy + s * 0.72)
            path.lineTo(cx - s * 0.90, cy + s * 0.72)
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(QPointF(cx, cy - s * 0.28), QPointF(cx, cy + s * 0.22))
            p.drawEllipse(QPointF(cx, cy + s * 0.46), 0.9, 0.9)
        else:
            p.drawEllipse(QPointF(cx, cy), s * 0.6, s * 0.6)


def make_status_dot_icon(color_hex: str) -> QIcon:
    """Create a crisp 14x14 glowing colored status dot icon for dropdown items."""
    pm = QPixmap(14, 14)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    base = QColor(color_hex)
    glow = QColor(base.red(), base.green(), base.blue(), 75)
    p.setBrush(glow)
    p.drawEllipse(QRectF(1.0, 1.0, 12.0, 12.0))
    p.setBrush(base)
    p.drawEllipse(QRectF(3.2, 3.2, 7.6, 7.6))
    p.end()
    return QIcon(pm)


class TileButton(QPushButton):
    """Tactile 2-line Control Center button with centered colored IconBadge."""

    def __init__(self, title: str, subtitle: str, glyph: str, tone: str, danger: bool = False) -> None:
        super().__init__()
        self.setProperty("tile", "danger" if danger else "normal")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(46)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(8)
        self._badge = IconBadge(glyph, tone, small=True)
        lay.addWidget(self._badge)

        col = QVBoxLayout()
        col.setSpacing(0)
        col.setContentsMargins(0, 0, 0, 0)
        self._title_lbl = QLabel(title)
        self._title_lbl.setMinimumWidth(0)
        self._sub_lbl = QLabel(subtitle)
        self._sub_lbl.setMinimumWidth(0)
        col.addWidget(self._title_lbl)
        col.addWidget(self._sub_lbl)
        lay.addLayout(col, 1)
        self.setToolTip(f"{title} — {subtitle}")
        self._sync_enabled_style()

    def sizeHint(self) -> QSize:
        return QSize(172, 48)

    def minimumSizeHint(self) -> QSize:
        return QSize(118, 46)

    def _sync_enabled_style(self) -> None:
        if self.isEnabled():
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self._title_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #f1f5f9; background: transparent;")
            self._sub_lbl.setStyleSheet("font-size: 10.5px; color: #7c8ca3; background: transparent;")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self._title_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #475569; background: transparent;")
            self._sub_lbl.setStyleSheet("font-size: 10.5px; color: #334155; background: transparent;")
        self._badge.update()

    def changeEvent(self, ev) -> None:
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.EnabledChange:
            self._sync_enabled_style()


class HeroWaveWidget(QWidget):
    """Ambient animated spotlight + drifting dual sine waves behind Hero content (event-driven: 0% idle CPU)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._phase = 0.0
        self._state = "checking"
        self._frames_left = 0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def set_state(self, state: str) -> None:
        changed = state != self._state
        self._state = state
        if state == "checking":
            self._pulse(30)
        elif changed:
            self._pulse(22)
        self.update()

    def _pulse(self, frames: int = 22) -> None:
        self._frames_left = max(self._frames_left, frames)
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._pulse(22)

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self._frames_left = 0
        self._timer.stop()

    def _tick(self) -> None:
        win = self.window()
        if win is not None and not win.isActiveWindow():
            self._timer.stop()
            return
        if self._state != "checking":
            self._frames_left -= 1
        speed = 0.14 if self._state == "checking" else 0.10
        self._phase = (self._phase + speed) % (math.tau * 4)
        self.update()
        if self._frames_left <= 0 and self._state != "checking":
            self._timer.stop()

    def paintEvent(self, _ev) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self._state == "online":
            c1, c2 = (16, 185, 129), (56, 189, 248)
        elif self._state == "checking":
            c1, c2 = (245, 158, 11), (56, 189, 248)
        else:
            c1, c2 = (244, 63, 94), (100, 116, 139)

        # Rounded clip
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), 17, 17)
        p.setClipPath(clip)

        spot = QRadialGradient(w * 0.82, h * 0.18, max(w * 0.55, 120.0))
        spot.setColorAt(0.0, QColor(*c2, 44))
        spot.setColorAt(0.55, QColor(*c1, 18))
        spot.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, w, h, spot)

        amp_scale = 1.0 if self._state == "online" else (0.65 if self._state == "checking" else 0.22)
        waves = [
            (c2, 42, 1.8, 0.011, 1.0, h * 0.76, 11.0 * amp_scale),
            (c1, 52, 1.5, 0.016, -1.35, h * 0.82, 8.0 * amp_scale),
        ]
        for rgb, alpha, lw, freq, mult, base_y, amp in waves:
            path = QPainterPath()
            step = 10
            for x in range(0, w + step, step):
                fade = min(1.0, max(0.0, (x - w * 0.15) / max(w * 0.45, 1.0)))
                y = base_y + math.sin(x * freq + self._phase * mult) * amp * fade
                if x == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)

            fill_path = QPainterPath(path)
            fill_path.lineTo(w, h)
            fill_path.lineTo(0, h)
            fill_path.closeSubpath()
            fg = QLinearGradient(0, base_y - 14, 0, h)
            fg.setColorAt(0.0, QColor(*rgb, int(alpha * 0.55)))
            fg.setColorAt(1.0, QColor(*rgb, 0))
            p.fillPath(fill_path, fg)

            p.setPen(QPen(QColor(*rgb, min(255, int(alpha * 1.7))), lw))
            p.drawPath(path)


class LiveActivityBarsWidget(QWidget):
    """5-bar animated activity visualizer beside active TV app title."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._phase = 0.0
        self._mode = "offline"
        self.setFixedSize(34, 24)
        self._timer = QTimer(self)
        self._timer.setInterval(110)
        self._timer.timeout.connect(self._tick)

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode == "offline":
            self._timer.stop()
        elif self.isVisible() and not self._timer.isActive():
            self._timer.start()
        self.update()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if self._mode != "offline":
            self._timer.start()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self._timer.stop()

    def _tick(self) -> None:
        win = self.window()
        if win is not None and not win.isActiveWindow():
            return
        if self._mode != "offline":
            self._phase += 0.24 if self._mode == "video" else 0.10
            self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bar_w, gap, count = 3.6, 3.2, 5
        total_w = count * bar_w + (count - 1) * gap
        x0 = (self.width() - total_w) / 2.0

        if self._mode == "video":
            color = QColor(250, 166, 38, 235)
        elif self._mode == "ui":
            color = QColor(41, 204, 143, 235)
        else:
            color = QColor(97, 107, 128, 220)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        for i in range(count):
            if self._mode == "offline":
                frac = 0.22
            elif self._mode == "video":
                frac = 0.28 + 0.68 * abs(math.sin(self._phase + i * 0.95))
            else:
                frac = 0.30 + 0.32 * abs(math.sin(self._phase + i * 0.7))
            bh = max(4.0, (self.height() - 4.0) * frac)
            x = x0 + i * (bar_w + gap)
            y = (self.height() - bh) / 2.0
            p.drawRoundedRect(QRectF(x, y, bar_w, bh), bar_w / 2.0, bar_w / 2.0)


class StudioGaugeWidget(QWidget):
    """60 FPS hardware-studio circular instrument gauge with 24 perimeter ticks."""

    def __init__(
        self,
        title: str,
        color_start: tuple[int, int, int] = (38, 158, 250),
        color_end: tuple[int, int, int] = (16, 199, 158),
        size: int = 136,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.title = title
        self.c_start = QColor(*color_start)
        self.c_end = QColor(*color_end)
        self._current = 0.0
        self._target = 0.0
        self._display_value = "—"
        self._subtitle = "Menunggu"
        self._pref_size = size
        self.setMinimumSize(78, 78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def set_gauge_size(self, size: int) -> None:
        size = max(78, min(144, int(size)))
        if size == self._pref_size:
            return
        self._pref_size = size
        self.setFixedHeight(size)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(self._pref_size, self._pref_size)

    def minimumSizeHint(self) -> QSize:
        return QSize(78, 78)

    def set_colors(self, start: tuple[int, int, int], end: tuple[int, int, int]) -> None:
        self.c_start = QColor(*start)
        self.c_end = QColor(*end)
        self.update()

    def set_value(self, fraction: float, display_value: str, subtitle: str) -> None:
        self._target = max(0.0, min(1.0, fraction))
        self._display_value = display_value
        self._subtitle = subtitle
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _tick(self) -> None:
        diff = self._target - self._current
        if abs(diff) < 0.003:
            self._current = self._target
            self._timer.stop()
        else:
            self._current += diff * 0.14
        self.update()

    def paintEvent(self, _ev) -> None:
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) / 2.0 - 15.0
        if radius < 16:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 24 instrument ticks (135 deg -> 405 deg clockwise in screen coords)
        tick_count = 24
        for i in range(tick_count + 1):
            frac = i / tick_count
            ang = math.radians(135.0 + 270.0 * frac)
            is_major = (i % 6 == 0)
            r_in = radius + 6.0
            r_out = radius + (10.5 if is_major else 8.5)
            lit = frac <= self._current + 0.01 and self._current > 0.01
            if lit:
                col = QColor(self.c_end.red(), self.c_end.green(), self.c_end.blue(), 185 if is_major else 105)
            else:
                col = QColor(255, 255, 255, 42 if is_major else 22)
            p.setPen(QPen(col, 1.6 if is_major else 1.0))
            p.drawLine(
                QPointF(cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)),
                QPointF(cx + r_out * math.cos(ang), cy + r_out * math.sin(ang)),
            )

        arc_rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)

        # Track arc (Qt angles: 0=3 o'clock, positive=CCW; 225 deg -> -270 deg CW)
        p.setPen(QPen(QColor(255, 255, 255, 20), 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(arc_rect, int(225 * 16), int(-270 * 16))

        if self._current > 0.005:
            span = -270.0 * self._current
            grad = QLinearGradient(cx - radius, cy + radius, cx + radius, cy - radius)
            grad.setColorAt(0.0, self.c_start)
            grad.setColorAt(1.0, self.c_end)

            bloom = QLinearGradient(cx - radius, cy + radius, cx + radius, cy - radius)
            bloom.setColorAt(0.0, QColor(self.c_start.red(), self.c_start.green(), self.c_start.blue(), 55))
            bloom.setColorAt(1.0, QColor(self.c_end.red(), self.c_end.green(), self.c_end.blue(), 55))

            p.setPen(QPen(bloom, 13.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc_rect, int(225 * 16), int(span * 16))

            p.setPen(QPen(grad, 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc_rect, int(225 * 16), int(span * 16))

            tip_rad = math.radians(135.0 + 270.0 * self._current)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 240))
            p.drawEllipse(QPointF(cx + radius * math.cos(tip_rad), cy + radius * math.sin(tip_rad)), 2.8, 2.8)

        # Text labels (responsive sizing so 3 gauges never clip on 1366x768 / 125% scaling)
        sc = max(0.76, min(1.05, radius / 48.0))
        bw = max(84.0, radius * 2.15)
        f_top = QFont("Segoe UI", max(7, int(round(7.5 * sc))), QFont.Weight.Bold)
        p.setFont(f_top)
        p.setPen(QColor("#94a3b8"))
        p.drawText(QRectF(cx - bw / 2, cy - 26 * sc, bw, 15 * sc), Qt.AlignmentFlag.AlignCenter, self.title)

        f_val = QFont("Segoe UI", max(11, int(round(14.5 * sc))), QFont.Weight.Bold)
        p.setFont(f_val)
        p.setPen(QColor("#f8fafc"))
        p.drawText(QRectF(cx - bw / 2, cy - 11 * sc, bw, 24 * sc), Qt.AlignmentFlag.AlignCenter, self._display_value)

        f_sub = QFont("Segoe UI", max(7, int(round(7.8 * sc))))
        p.setFont(f_sub)
        p.setPen(QColor("#94a3b8"))
        p.drawText(QRectF(cx - bw / 2, cy + 14 * sc, bw, 15 * sc), Qt.AlignmentFlag.AlignCenter, self._subtitle[:18])


class ModernLoadingSpinnerWidget(QWidget):
    """60 FPS glowing orbital gradient ring spinner (sky -> emerald)."""

    def __init__(self, size: int = 24, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._angle = 0.0
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._timer.start()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self._timer.stop()

    def _tick(self) -> None:
        self._angle = (self._angle + 7.5) % 360.0
        self.update()

    def paintEvent(self, _ev) -> None:
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        r = min(w, h) / 2.0 - 3.0
        if r < 3:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)

        p.setPen(QPen(QColor(148, 163, 184, 46), 2.4))
        p.drawEllipse(rect)

        grad = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
        grad.setColorAt(0.0, QColor("#38bdf8"))
        grad.setColorAt(1.0, QColor("#10b981"))

        start_qt = int(-self._angle * 16)
        span_qt = int(-215 * 16)
        p.setPen(QPen(QColor(56, 189, 248, 62), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, start_qt, span_qt)
        p.setPen(QPen(grad, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, start_qt, span_qt)

        tip_rad = math.radians(self._angle + 215.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(245, 252, 255, 245))
        p.drawEllipse(QPointF(cx + r * math.cos(tip_rad), cy + r * math.sin(tip_rad)), 2.0, 2.0)


class ModernLoadingBarWidget(QWidget):
    """Sleek 4px glowing gradient shimmer progress bar."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pos = -0.35
        self.setFixedHeight(4)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._timer.start()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self._timer.stop()

    def _tick(self) -> None:
        self._pos += 0.042
        if self._pos > 1.35:
            self._pos = -0.35
        self.update()

    def paintEvent(self, _ev) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), h / 2.0, h / 2.0)
        p.setClipPath(clip)

        p.fillRect(0, 0, w, h, QColor(148, 163, 184, 36))
        band_w = max(40.0, w * 0.38)
        cx = self._pos * w
        grad = QLinearGradient(cx - band_w / 2.0, 0, cx + band_w / 2.0, 0)
        grad.setColorAt(0.0, QColor(56, 189, 248, 0))
        grad.setColorAt(0.35, QColor(56, 189, 248, 220))
        grad.setColorAt(0.65, QColor(16, 210, 154, 240))
        grad.setColorAt(1.0, QColor(16, 210, 154, 0))
        p.fillRect(0, 0, w, h, grad)


class ModernLoadingBannerWidget(QFrame):
    """Reusable modern animated loading card with orbital spinner + shimmer bar."""

    def __init__(self, title: str = "Memuat data...", subtitle: str = "Menghubungi STB...", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", "loadingBanner")
        self.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 11, 14, 11)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        self._spinner = ModernLoadingSpinnerWidget(size=24)
        top.addWidget(self._spinner)

        col = QVBoxLayout()
        col.setSpacing(2)
        col.setContentsMargins(0, 0, 0, 0)
        self._title_lbl = QLabel(title)
        self._title_lbl.setProperty("role", "loadingTitle")
        self._sub_lbl = QLabel(subtitle)
        self._sub_lbl.setProperty("role", "loadingSub")
        self._sub_lbl.setWordWrap(True)
        col.addWidget(self._title_lbl)
        col.addWidget(self._sub_lbl)
        top.addLayout(col, 1)
        root.addLayout(top)

        self._bar = ModernLoadingBarWidget()
        root.addWidget(self._bar)

    def set_loading(self, active: bool, title: str | None = None, subtitle: str | None = None) -> None:
        if title is not None:
            self._title_lbl.setText(title)
        if subtitle is not None:
            self._sub_lbl.setText(subtitle)
        self.setVisible(active)


class ScheduleTimelineBarWidget(QWidget):
    """24-hour QPainter visual curfew timeline showing active daytime vs locked night hours."""

    def __init__(self, lock_time: str = "22:00", unlock_time: str = "06:00", enabled: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._lock_min = self._to_minutes(lock_time, 22 * 60)
        self._unlock_min = self._to_minutes(unlock_time, 6 * 60)
        self._enabled = enabled
        self.setFixedHeight(44)

    @staticmethod
    def _to_minutes(hhmm: str, fallback: int) -> int:
        try:
            parts = (hhmm or "").strip().split(":")
            if len(parts) == 2:
                h, m = int(parts[0]), int(parts[1])
                if 0 <= h <= 23 and 0 <= m <= 59:
                    return h * 60 + m
        except ValueError:
            pass
        return fallback

    def set_schedule(self, lock_time: str, unlock_time: str, enabled: bool) -> None:
        self._lock_min = self._to_minutes(lock_time, self._lock_min)
        self._unlock_min = self._to_minutes(unlock_time, self._unlock_min)
        self._enabled = enabled
        self.update()

    def paintEvent(self, _ev) -> None:
        w, h = self.width(), self.height()
        if w < 60:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pad_x = 4.0
        bar_w = w - pad_x * 2
        bar_y = 5.0
        bar_h = 16.0
        bar_rect = QRectF(pad_x, bar_y, bar_w, bar_h)

        path = QPainterPath()
        path.addRoundedRect(bar_rect, 8.0, 8.0)
        p.save()
        p.setClipPath(path)

        if self._enabled:
            grad_day = QLinearGradient(pad_x, 0, pad_x + bar_w, 0)
            grad_day.setColorAt(0.0, QColor(16, 185, 129, 78))
            grad_day.setColorAt(0.5, QColor(56, 189, 248, 88))
            grad_day.setColorAt(1.0, QColor(16, 185, 129, 78))
            p.fillRect(bar_rect, grad_day)
        else:
            p.fillRect(bar_rect, QColor(100, 116, 139, 55))

        total = 1440.0
        x_lock = pad_x + (self._lock_min / total) * bar_w
        x_unlock = pad_x + (self._unlock_min / total) * bar_w
        lock_col = QColor(244, 63, 94, 210) if self._enabled else QColor(244, 63, 94, 100)

        if self._lock_min < self._unlock_min:
            p.fillRect(QRectF(x_lock, bar_y, max(2.0, x_unlock - x_lock), bar_h), lock_col)
        elif self._lock_min > self._unlock_min:
            p.fillRect(QRectF(x_lock, bar_y, max(2.0, pad_x + bar_w - x_lock), bar_h), lock_col)
            p.fillRect(QRectF(pad_x, bar_y, max(2.0, x_unlock - pad_x), bar_h), lock_col)
        p.restore()

        p.setPen(QPen(QColor(148, 163, 184, 70), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(bar_rect, 8.0, 8.0)

        p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        p.setPen(QColor(148, 163, 184, 215))
        for hr in (0, 6, 12, 18, 24):
            tx = pad_x + (hr / 24.0) * bar_w
            lbl = f"{hr:02d}:00"
            if hr == 0:
                rect = QRectF(pad_x, bar_y + bar_h + 3, 44, 16)
                align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            elif hr == 24:
                rect = QRectF(w - pad_x - 44, bar_y + bar_h + 3, 44, 16)
                align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            else:
                rect = QRectF(tx - 22, bar_y + bar_h + 3, 44, 16)
                align = Qt.AlignmentFlag.AlignCenter
            p.drawText(rect, align, lbl)


class AnimatedAppIconWidget(QWidget):
    """Modern animated app icon with smooth glowing halo (real PNG icon or colored monogram)."""

    def __init__(self, size: int = 52, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self._phase = 0.0
        self._mode = "offline"  # ui | video | sleep | offline
        self._monogram = "TV"
        self._bg_color = QColor("#2563eb")
        self._icon_path = ""
        self._pixmap: QPixmap | None = None
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(36)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if self._mode in ("ui", "video"):
            self._timer.start()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self._timer.stop()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode in ("ui", "video"):
            if self.isVisible() and not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def set_app(self, monogram: str, bg_hex: str, icon_path: str = "") -> None:
        self._monogram = (monogram or "TV")[:2].upper()
        self._bg_color = QColor(bg_hex or "#2563eb")
        if icon_path != self._icon_path:
            self._icon_path = icon_path or ""
            self._pixmap = None
            if self._icon_path:
                pm = QPixmap(self._icon_path)
                if not pm.isNull():
                    inner = max(24, self._size - 12)
                    self._pixmap = pm.scaled(
                        inner, inner, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                    )
        self.update()

    def _tick(self) -> None:
        win = self.window()
        if win is not None and not win.isActiveWindow():
            return
        if self._mode in ("ui", "video"):
            self._phase = (self._phase + (0.11 if self._mode == "video" else 0.065)) % math.tau
            self.update()

    def paintEvent(self, _ev) -> None:
        w, h = self.width(), self.height()
        if w <= 8 or h <= 8:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cx, cy = w / 2.0, h / 2.0
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        if self._mode == "video":
            glow = QColor(250, 166, 38)
        elif self._mode == "ui":
            glow = QColor(41, 204, 143)
        elif self._mode == "sleep":
            glow = QColor(245, 158, 11)
        else:
            glow = QColor(115, 133, 163)

        if self._mode in ("ui", "video"):
            rg = QRadialGradient(QPointF(cx, cy), w * 0.52)
            c0 = QColor(glow)
            c0.setAlpha(int((0.24 + 0.18 * pulse) * 255))
            c1 = QColor(glow)
            c1.setAlpha(0)
            rg.setColorAt(0.0, c0)
            rg.setColorAt(1.0, c1)
            p.fillRect(0, 0, w, h, rg)

        pad = 5.0
        rect = QRectF(pad, pad, w - pad * 2, h - pad * 2)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 11.0, 11.0)
        p.save()
        p.setClipPath(clip)
        if self._pixmap is not None:
            p.fillRect(rect, QColor(20, 28, 46, 235))
            px = (w - self._pixmap.width()) / 2.0
            py = (h - self._pixmap.height()) / 2.0
            p.drawPixmap(int(px), int(py), self._pixmap)
        else:
            g = QLinearGradient(rect.topLeft(), rect.bottomRight())
            g.setColorAt(0.0, self._bg_color.lighter(115))
            g.setColorAt(1.0, self._bg_color.darker(115))
            p.fillRect(rect, g)
            p.setPen(QColor(255, 255, 255, 245))
            p.setFont(QFont("Segoe UI", max(10, int(rect.height() * 0.34)), QFont.Weight.Bold))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._monogram)
        p.restore()

        ring = QColor(glow)
        ring.setAlpha(int(((0.45 + 0.45 * pulse) if self._mode in ("ui", "video") else 0.30) * 255))
        p.setPen(QPen(ring, 1.8 if self._mode in ("ui", "video") else 1.1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), 11.5, 11.5)
