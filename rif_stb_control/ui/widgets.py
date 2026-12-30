from __future__ import annotations

import math
from typing import Optional

import cairo
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk


class HeroWaveCanvas(Gtk.DrawingArea):
    """Smooth layered ambient signal waveform rendered behind the Hero banner (event-driven: 0% idle CPU)."""

    def __init__(self) -> None:
        super().__init__()
        self._phase = 0.0
        self._state = "checking"  # online | offline | checking
        self._anim_id: Optional[int] = None
        self._frames_left = 0
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._on_draw)
        self.connect("map", self._on_map)
        self.connect("unmap", self._stop_anim)

    def set_state(self, state: str) -> None:
        changed = state != self._state
        self._state = state
        if state == "checking":
            self._pulse(30)
        elif changed:
            self._pulse(22)
        self.queue_draw()

    def _on_map(self, *_) -> None:
        self._pulse(24)

    def _pulse(self, frames: int = 22) -> None:
        self._frames_left = max(self._frames_left, frames)
        if self.get_mapped() and self._anim_id is None:
            self._anim_id = GLib.timeout_add(66, self._tick)

    def _stop_anim(self, *_) -> None:
        self._frames_left = 0
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def _tick(self) -> bool:
        if not self.get_mapped() or self._frames_left <= 0:
            self._anim_id = None
            return False
        root = self.get_root()
        if root is not None and hasattr(root, "is_active") and not root.is_active():
            self._anim_id = None
            return False
        if self._state != "checking":
            self._frames_left -= 1
        speed = 0.14 if self._state == "checking" else 0.10
        self._phase = (self._phase + speed) % (math.tau * 4)
        self.queue_draw()
        if self._frames_left <= 0 and self._state != "checking":
            self._anim_id = None
            return False
        return True

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        if w <= 0 or h <= 0:
            return

        if self._state == "online":
            c1, c2 = (0.06, 0.72, 0.51), (0.22, 0.74, 0.97)
        elif self._state == "checking":
            c1, c2 = (0.96, 0.62, 0.04), (0.22, 0.74, 0.97)
        else:
            c1, c2 = (0.94, 0.27, 0.27), (0.40, 0.45, 0.55)

        spot = cairo.RadialGradient(w * 0.82, h * 0.18, 10, w * 0.82, h * 0.18, w * 0.55)
        spot.add_color_stop_rgba(0.0, *c2, 0.18)
        spot.add_color_stop_rgba(0.55, *c1, 0.07)
        spot.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
        cr.set_source(spot)
        cr.paint()

        amp_scale = 1.0 if self._state == "online" else (0.65 if self._state == "checking" else 0.22)
        waves = [
            (c2, 0.16, 1.8, 0.011, 1.0, h * 0.76, 11.0 * amp_scale),
            (c1, 0.20, 1.5, 0.016, -1.35, h * 0.82, 8.0 * amp_scale),
        ]
        for color, alpha, lw, freq, mult, base_y, amp in waves:
            cr.new_path()
            step = 14
            for x in range(0, w + step, step):
                fade = min(1.0, max(0.0, (x - w * 0.15) / (w * 0.45)))
                y = base_y + math.sin(x * freq + self._phase * mult) * amp * fade
                if x == 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
            cr.line_to(w, h)
            cr.line_to(0, h)
            cr.close_path()
            fill_grad = cairo.LinearGradient(0, base_y - 14, 0, h)
            fill_grad.add_color_stop_rgba(0.0, *color, alpha * 0.55)
            fill_grad.add_color_stop_rgba(1.0, *color, 0.0)
            cr.set_source(fill_grad)
            cr.fill()

            cr.new_path()
            for x in range(0, w + step, step):
                fade = min(1.0, max(0.0, (x - w * 0.15) / (w * 0.45)))
                y = base_y + math.sin(x * freq + self._phase * mult) * amp * fade
                if x == 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
            stroke_grad = cairo.LinearGradient(w * 0.18, 0, w, 0)
            stroke_grad.add_color_stop_rgba(0.0, *color, 0.0)
            stroke_grad.add_color_stop_rgba(0.45, *color, alpha * 1.9)
            stroke_grad.add_color_stop_rgba(1.0, *color, alpha * 0.9)
            cr.set_line_width(lw)
            cr.set_source(stroke_grad)
            cr.stroke()


class LiveActivityBars(Gtk.DrawingArea):
    """Sleek animated 5-bar activity visualizer beside the active TV app."""

    def __init__(self) -> None:
        super().__init__()
        self._phase = 0.0
        self._mode = "offline"  # video | ui | offline
        self._anim_id: Optional[int] = None
        self.set_content_width(34)
        self.set_content_height(24)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._on_draw)
        self.connect("map", self._start)
        self.connect("unmap", self._stop)

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode == "offline":
            self._stop()
        elif self.get_mapped():
            self._start()
        self.queue_draw()

    def _start(self, *_) -> None:
        if self._mode != "offline" and self._anim_id is None:
            self._anim_id = GLib.timeout_add(110, self._tick)

    def _stop(self, *_) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def _tick(self) -> bool:
        if not self.get_mapped():
            return True
        root = self.get_root()
        if root is not None and hasattr(root, "is_active") and not root.is_active():
            return True
        if self._mode != "offline":
            self._phase += 0.24 if self._mode == "video" else 0.10
            self.queue_draw()
        return True

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        bar_w = 3.6
        gap = 3.2
        count = 5
        total_w = count * bar_w + (count - 1) * gap
        x0 = (w - total_w) / 2.0

        if self._mode == "video":
            color = (0.98, 0.65, 0.15)
        elif self._mode == "ui":
            color = (0.16, 0.80, 0.56)
        else:
            color = (0.38, 0.42, 0.50)

        for i in range(count):
            if self._mode == "offline":
                frac = 0.22
            elif self._mode == "video":
                frac = 0.28 + 0.68 * abs(math.sin(self._phase + i * 0.95))
            else:
                frac = 0.30 + 0.32 * abs(math.sin(self._phase + i * 0.7))

            bh = max(4.0, (h - 4.0) * frac)
            x = x0 + i * (bar_w + gap)
            y = (h - bh) / 2.0
            r = bar_w / 2.0
            cr.set_source_rgba(*color, 0.92)
            cr.new_sub_path()
            cr.arc(x + r, y + r, r, math.pi, 0)
            cr.arc(x + r, y + bh - r, r, 0, math.pi)
            cr.close_path()
            cr.fill()


class StudioGauge(Gtk.DrawingArea):
    """Hardware-studio 60 FPS Cairo circular instrument gauge with precision perimeter ticks."""

    def __init__(
        self,
        title: str,
        color_start: tuple[float, float, float] = (0.15, 0.62, 0.98),
        color_end: tuple[float, float, float] = (0.06, 0.78, 0.62),
        size: int = 132,
    ) -> None:
        super().__init__()
        self.title = title
        self.color_start = color_start
        self.color_end = color_end
        self._current = 0.0
        self._target = 0.0
        self._display_value = "—"
        self._subtitle = "Menunggu"
        self._anim_id: Optional[int] = None

        self.set_content_width(size)
        self.set_content_height(size)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)

    def set_gauge_size(self, size: int) -> None:
        size = max(84, min(144, int(size)))
        self.set_content_width(size)
        self.set_content_height(size)
        self.queue_resize()
        self.queue_draw()

    def set_colors(self, start: tuple[float, float, float], end: tuple[float, float, float]) -> None:
        self.color_start = start
        self.color_end = end
        self.queue_draw()

    def set_value(self, fraction: float, display_value: str, subtitle: str) -> None:
        self._target = max(0.0, min(1.0, fraction))
        self._display_value = display_value
        self._subtitle = subtitle
        if self._anim_id is None:
            self._anim_id = GLib.timeout_add(16, self._tick_animation)
        self.queue_draw()

    def _tick_animation(self) -> bool:
        diff = self._target - self._current
        if abs(diff) < 0.003:
            self._current = self._target
            self._anim_id = None
            self.queue_draw()
            return False
        self._current += diff * 0.14
        self.queue_draw()
        return True

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        cx = width / 2.0
        cy = height / 2.0
        radius = min(width, height) / 2.0 - 13.0
        if radius < 12:
            return

        start_angle = math.radians(135)
        sweep_total = math.radians(270)
        end_bg = start_angle + sweep_total

        tick_count = 24
        for i in range(tick_count + 1):
            frac = i / tick_count
            ang = start_angle + sweep_total * frac
            is_major = (i % 6 == 0)
            r_in = radius + 6.0
            r_out = radius + (10.5 if is_major else 8.5)
            lit = frac <= self._current + 0.01 and self._current > 0.01
            if lit:
                cr.set_source_rgba(*self.color_end, 0.72 if is_major else 0.40)
            else:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.16 if is_major else 0.08)
            cr.set_line_width(1.6 if is_major else 1.0)
            cr.move_to(cx + r_in * math.cos(ang), cy + r_in * math.sin(ang))
            cr.line_to(cx + r_out * math.cos(ang), cy + r_out * math.sin(ang))
            cr.stroke()

        cr.set_line_cap(cairo.LINE_CAP_ROUND)

        cr.set_line_width(7.5)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.07)
        cr.arc(cx, cy, radius, start_angle, end_bg)
        cr.stroke()

        if self._current > 0.005:
            active_end = start_angle + sweep_total * self._current
            grad = cairo.LinearGradient(cx - radius, cy + radius, cx + radius, cy - radius)
            grad.add_color_stop_rgba(0.0, *self.color_start, 1.0)
            grad.add_color_stop_rgba(1.0, *self.color_end, 1.0)

            bloom = cairo.LinearGradient(cx - radius, cy + radius, cx + radius, cy - radius)
            bloom.add_color_stop_rgba(0.0, *self.color_start, 0.22)
            bloom.add_color_stop_rgba(1.0, *self.color_end, 0.22)
            cr.set_line_width(13.0)
            cr.set_source(bloom)
            cr.arc(cx, cy, radius, start_angle, active_end)
            cr.stroke()

            cr.set_line_width(7.5)
            cr.set_source(grad)
            cr.arc(cx, cy, radius, start_angle, active_end)
            cr.stroke()

            dx = cx + radius * math.cos(active_end)
            dy = cy + radius * math.sin(active_end)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.95)
            cr.arc(dx, dy, 2.8, 0, math.tau)
            cr.fill()

        sc = max(0.72, min(1.05, radius / 52.0))
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(max(7.2, 9.0 * sc))
        t_ext = cr.text_extents(self.title)
        cr.set_source_rgba(0.58, 0.64, 0.74, 1.0)
        cr.move_to(cx - t_ext.width / 2.0 - t_ext.x_bearing, cy - 19.0 * sc)
        cr.show_text(self.title)

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(max(13.0, 19.5 * sc))
        ext = cr.text_extents(self._display_value)
        cr.set_source_rgba(0.96, 0.98, 1.0, 1.0)
        cr.move_to(cx - ext.width / 2.0 - ext.x_bearing, cy + 3.0 * sc)
        cr.show_text(self._display_value)

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(max(7.5, 10.0 * sc))
        sub = self._subtitle[:20]
        s_ext = cr.text_extents(sub)
        cr.set_source_rgba(0.60, 0.67, 0.78, 1.0)
        cr.move_to(cx - s_ext.width / 2.0 - s_ext.x_bearing, cy + 23.0 * sc)
        cr.show_text(sub)


class ModernLoadingSpinner(Gtk.DrawingArea):
    """60 FPS glowing orbital gradient ring spinner (sky -> emerald)."""

    def __init__(self, size: int = 24) -> None:
        super().__init__()
        self._angle = 0.0
        self._anim_id: Optional[int] = None
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._on_draw)
        self.connect("map", self._sync_anim)
        self.connect("unmap", self._stop)
        self.connect("notify::visible", self._sync_anim)

    def _sync_anim(self, *_) -> None:
        if self.get_mapped() and self.get_visible():
            self._start()
        else:
            self._stop()

    def _start(self, *_) -> None:
        if self._anim_id is None:
            self._anim_id = GLib.timeout_add(33, self._tick)

    def _stop(self, *_) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def _tick(self) -> bool:
        if not self.get_mapped() or not self.get_visible():
            self._anim_id = None
            return False
        self._angle = (self._angle + 0.24) % math.tau
        self.queue_draw()
        return True

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cx, cy = w / 2.0, h / 2.0
        r = min(w, h) / 2.0 - 3.0
        if r < 3:
            return
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        # Track ring
        cr.set_line_width(2.4)
        cr.set_source_rgba(0.58, 0.64, 0.74, 0.18)
        cr.arc(cx, cy, r, 0, math.tau)
        cr.stroke()
        # Outer bloom arc
        start = self._angle
        end = start + math.pi * 1.18
        grad = cairo.LinearGradient(cx - r, cy - r, cx + r, cy + r)
        grad.add_color_stop_rgba(0.0, 0.22, 0.74, 0.97, 1.0)
        grad.add_color_stop_rgba(1.0, 0.06, 0.78, 0.56, 1.0)
        cr.set_line_width(5.0)
        cr.set_source_rgba(0.22, 0.74, 0.97, 0.24)
        cr.arc(cx, cy, r, start, end)
        cr.stroke()
        cr.set_line_width(2.6)
        cr.set_source(grad)
        cr.arc(cx, cy, r, start, end)
        cr.stroke()
        # Bright comet tip
        tx = cx + r * math.cos(end)
        ty = cy + r * math.sin(end)
        cr.set_source_rgba(0.95, 0.99, 1.0, 0.96)
        cr.arc(tx, ty, 2.0, 0, math.tau)
        cr.fill()


class ModernLoadingBar(Gtk.DrawingArea):
    """Sleek 4px animated gradient sweep shimmer bar."""

    def __init__(self) -> None:
        super().__init__()
        self._pos = -0.35
        self._anim_id: Optional[int] = None
        self.set_content_height(4)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)
        self.connect("map", self._sync_anim)
        self.connect("unmap", self._stop)
        self.connect("notify::visible", self._sync_anim)

    def _sync_anim(self, *_) -> None:
        if self.get_mapped() and self.get_visible():
            self._start()
        else:
            self._stop()

    def _start(self, *_) -> None:
        if self._anim_id is None:
            self._anim_id = GLib.timeout_add(33, self._tick)

    def _stop(self, *_) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def _tick(self) -> bool:
        if not self.get_mapped() or not self.get_visible():
            self._anim_id = None
            return False
        self._pos += 0.042
        if self._pos > 1.35:
            self._pos = -0.35
        self.queue_draw()
        return True

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        if w <= 0 or h <= 0:
            return
        r = h / 2.0
        # Rounded clip
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, math.pi / 2)
        cr.arc(r, r, r, math.pi / 2, 3 * math.pi / 2)
        cr.close_path()
        cr.clip()

        cr.set_source_rgba(0.58, 0.64, 0.74, 0.14)
        cr.paint()

        band_w = w * 0.38
        cx = self._pos * w
        grad = cairo.LinearGradient(cx - band_w / 2.0, 0, cx + band_w / 2.0, 0)
        grad.add_color_stop_rgba(0.0, 0.22, 0.74, 0.97, 0.0)
        grad.add_color_stop_rgba(0.35, 0.22, 0.74, 0.97, 0.85)
        grad.add_color_stop_rgba(0.65, 0.06, 0.82, 0.60, 0.95)
        grad.add_color_stop_rgba(1.0, 0.06, 0.82, 0.60, 0.0)
        cr.set_source(grad)
        cr.paint()


class ModernLoadingBanner(Gtk.Box):
    """Reusable modern animated loading card with orbital spinner + shimmer strip."""

    def __init__(self, title: str = "Memuat data...", subtitle: str = "Menghubungi STB...") -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("loading-banner")
        self.set_visible(False)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._spinner = ModernLoadingSpinner(size=24)
        top.append(self._spinner)

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col.set_hexpand(True)
        self._title_lbl = Gtk.Label(label=title, xalign=0)
        self._title_lbl.add_css_class("loading-title")
        self._sub_lbl = Gtk.Label(label=subtitle, xalign=0, wrap=True)
        self._sub_lbl.add_css_class("loading-sub")
        col.append(self._title_lbl)
        col.append(self._sub_lbl)
        top.append(col)
        self.append(top)

        self._bar = ModernLoadingBar()
        self.append(self._bar)

    def set_loading(self, active: bool, title: Optional[str] = None, subtitle: Optional[str] = None) -> None:
        if title is not None:
            self._title_lbl.set_label(title)
        if subtitle is not None:
            self._sub_lbl.set_label(subtitle)
        self.set_visible(active)


class ScheduleTimelineBar(Gtk.DrawingArea):
    """24-hour Cairo visual curfew timeline showing active daytime vs locked night hours."""

    def __init__(self, lock_time: str = "22:00", unlock_time: str = "06:00", enabled: bool = False) -> None:
        super().__init__()
        self._lock_min = self._to_minutes(lock_time, 22 * 60)
        self._unlock_min = self._to_minutes(unlock_time, 6 * 60)
        self._enabled = enabled
        self.set_content_height(46)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)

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
        self.queue_draw()

    @staticmethod
    def _round_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
        if w <= 0 or h <= 0:
            return
        r = min(r, w / 2.0, h / 2.0)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        if w < 60:
            return
        pad_x = 6.0
        bar_w = w - pad_x * 2
        bar_y = 6.0
        bar_h = 16.0

        # Base active daytime bar
        self._round_rect(cr, pad_x, bar_y, bar_w, bar_h, 8.0)
        cr.save()
        cr.clip()

        if self._enabled:
            grad_day = cairo.LinearGradient(pad_x, 0, pad_x + bar_w, 0)
            grad_day.add_color_stop_rgba(0.0, 0.06, 0.72, 0.51, 0.30)
            grad_day.add_color_stop_rgba(0.5, 0.22, 0.74, 0.97, 0.34)
            grad_day.add_color_stop_rgba(1.0, 0.06, 0.72, 0.51, 0.30)
            cr.set_source(grad_day)
        else:
            cr.set_source_rgba(0.39, 0.45, 0.55, 0.22)
        cr.paint()

        # Locked curfew segment(s)
        total = 1440.0
        x_lock = pad_x + (self._lock_min / total) * bar_w
        x_unlock = pad_x + (self._unlock_min / total) * bar_w

        if self._enabled:
            cr.set_source_rgba(0.95, 0.25, 0.37, 0.82)
        else:
            cr.set_source_rgba(0.95, 0.25, 0.37, 0.38)

        if self._lock_min < self._unlock_min:
            cr.rectangle(x_lock, bar_y, max(2.0, x_unlock - x_lock), bar_h)
            cr.fill()
        elif self._lock_min > self._unlock_min:
            cr.rectangle(x_lock, bar_y, max(2.0, pad_x + bar_w - x_lock), bar_h)
            cr.rectangle(pad_x, bar_y, max(2.0, x_unlock - pad_x), bar_h)
            cr.fill()

        cr.restore()

        # Crisp border
        self._round_rect(cr, pad_x, bar_y, bar_w, bar_h, 8.0)
        cr.set_source_rgba(0.58, 0.64, 0.74, 0.26)
        cr.set_line_width(1.0)
        cr.stroke()

        # Hour labels (00, 06, 12, 18, 24)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(9.5)
        cr.set_source_rgba(0.58, 0.64, 0.74, 0.85)
        for hr in (0, 6, 12, 18, 24):
            tx = pad_x + (hr / 24.0) * bar_w
            lbl = f"{hr:02d}:00"
            ext = cr.text_extents(lbl)
            draw_x = max(pad_x, min(w - pad_x - ext.width, tx - ext.width / 2.0))
            cr.move_to(draw_x, bar_y + bar_h + 15.0)
            cr.show_text(lbl)


class AnimatedAppIcon(Gtk.DrawingArea):
    """Modern animated app icon with smooth glowing orbital halo (displays real PNG icon or colored monogram)."""

    def __init__(self, size: int = 52) -> None:
        super().__init__()
        self._size = size
        self._phase = 0.0
        self._mode = "offline"  # ui | video | sleep | offline
        self._monogram = "TV"
        self._bg_rgb = (0.14, 0.39, 0.92)
        self._icon_path = ""
        self._pixbuf = None
        self._anim_id: Optional[int] = None
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._on_draw)
        self.connect("map", self._start)
        self.connect("unmap", self._stop)

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode in ("ui", "video"):
            if self.get_mapped():
                self._start()
        else:
            self._stop()
        self.queue_draw()

    def set_app(self, monogram: str, bg_hex: str, icon_path: str = "") -> None:
        self._monogram = (monogram or "TV")[:2].upper()
        hx = (bg_hex or "#2563eb").lstrip("#")
        if len(hx) == 6:
            try:
                self._bg_rgb = (int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0)
            except ValueError:
                pass
        if icon_path != self._icon_path:
            self._icon_path = icon_path or ""
            self._pixbuf = None
            if self._icon_path:
                try:
                    from gi.repository import GdkPixbuf
                    inner = max(24, self._size - 12)
                    self._pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(self._icon_path, inner, inner, True)
                except Exception:
                    self._pixbuf = None
        self.queue_draw()

    def _start(self, *_) -> None:
        if self._mode in ("ui", "video") and self._anim_id is None:
            self._anim_id = GLib.timeout_add(120, self._tick)

    def _stop(self, *_) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def _tick(self) -> bool:
        if not self.get_mapped():
            return True
        root = self.get_root()
        if root is not None and hasattr(root, "is_active") and not root.is_active():
            return True
        if self._mode in ("ui", "video"):
            self._phase = (self._phase + (0.11 if self._mode == "video" else 0.065)) % math.tau
            self.queue_draw()
        return True

    @staticmethod
    def _round_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        if w <= 8 or h <= 8:
            return
        cx, cy = w / 2.0, h / 2.0
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        if self._mode == "video":
            glow = (0.98, 0.65, 0.15)
        elif self._mode == "ui":
            glow = (0.16, 0.80, 0.56)
        elif self._mode == "sleep":
            glow = (0.96, 0.62, 0.04)
        else:
            glow = (0.45, 0.52, 0.64)

        # Soft animated breathing halo behind icon
        if self._mode in ("ui", "video"):
            rg = cairo.RadialGradient(cx, cy, w * 0.22, cx, cy, w * 0.52)
            rg.add_color_stop_rgba(0.0, *glow, 0.26 + 0.18 * pulse)
            rg.add_color_stop_rgba(1.0, *glow, 0.0)
            cr.set_source(rg)
            cr.paint()

        pad = 5.0
        box_w = w - pad * 2
        box_h = h - pad * 2
        self._round_rect(cr, pad, pad, box_w, box_h, 12.0)

        if self._pixbuf is not None:
            from gi.repository import Gdk
            cr.save()
            cr.clip()
            cr.set_source_rgba(0.08, 0.11, 0.18, 0.92)
            cr.paint()
            pw = self._pixbuf.get_width()
            ph = self._pixbuf.get_height()
            Gdk.cairo_set_source_pixbuf(cr, self._pixbuf, (w - pw) / 2.0, (h - ph) / 2.0)
            cr.paint()
            cr.restore()
        else:
            r, g, b = self._bg_rgb
            grad = cairo.LinearGradient(pad, pad, pad + box_w, pad + box_h)
            grad.add_color_stop_rgba(0.0, min(1.0, r + 0.12), min(1.0, g + 0.12), min(1.0, b + 0.12), 0.95)
            grad.add_color_stop_rgba(1.0, max(0.0, r - 0.10), max(0.0, g - 0.10), max(0.0, b - 0.10), 0.95)
            cr.set_source(grad)
            cr.fill()
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(box_h * 0.40)
            ext = cr.text_extents(self._monogram)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.96)
            cr.move_to(cx - ext.width / 2.0 - ext.x_bearing, cy - ext.height / 2.0 - ext.y_bearing)
            cr.show_text(self._monogram)

        # Animated luminous ring border
        self._round_rect(cr, pad - 0.5, pad - 0.5, box_w + 1.0, box_h + 1.0, 12.5)
        alpha = (0.45 + 0.45 * pulse) if self._mode in ("ui", "video") else 0.30
        cr.set_source_rgba(*glow, alpha)
        cr.set_line_width(1.8 if self._mode in ("ui", "video") else 1.1)
        cr.stroke()
