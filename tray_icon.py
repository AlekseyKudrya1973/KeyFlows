"""Значок KeyFlows в трее для автоконвертации.

Показывает вращающуюся оранжевую шестерёнку на чёрном квадратике,
подсказку с процентом и меню «Пауза / Продолжить / Остановить / Выйти».
"""
from __future__ import annotations

import math
import threading

from PIL import Image, ImageDraw

try:
    import pystray
except Exception:                                  # noqa: BLE001
    pystray = None


ACCENT = (232, 128, 30, 255)
FRAMES = 12


def _draw_gear(size: int, phase: float) -> Image.Image:
    """Один кадр: чёрный квадратик и оранжевая шестерёнка."""
    scale = 4
    n = size * scale
    image = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius = max(4, int(n * 0.13))
    draw.rounded_rectangle([0, 0, n - 1, n - 1], radius=radius, fill=(0, 0, 0, 255))
    cx = cy = n / 2
    outer = n * 0.33
    root = n * 0.24
    teeth = 8
    draw.ellipse([cx - root, cy - root, cx + root, cy + root], fill=ACCENT)
    for index in range(teeth):
        angle = phase + index * 2 * math.pi / teeth
        points = [
            (cx + root * 0.96 * math.cos(angle - 0.17),
             cy + root * 0.96 * math.sin(angle - 0.17)),
            (cx + root * 0.96 * math.cos(angle + 0.17),
             cy + root * 0.96 * math.sin(angle + 0.17)),
            (cx + outer * math.cos(angle + 0.10),
             cy + outer * math.sin(angle + 0.10)),
            (cx + outer * math.cos(angle - 0.10),
             cy + outer * math.sin(angle - 0.10)),
        ]
        draw.polygon(points, fill=ACCENT)
    hole = n * 0.075
    draw.ellipse([cx - hole, cy - hole, cx + hole, cy + hole], fill=(0, 0, 0, 255))
    return image.resize((size, size), Image.LANCZOS)


def gear_frames(size: int = 32, count: int = FRAMES) -> list[Image.Image]:
    return [_draw_gear(size, 2 * math.pi * index / count) for index in range(count)]


class TrayIcon:
    """Тонкая обёртка над pystray: окно не нужно, только значок в трее."""

    def __init__(self, on_pause=None, on_resume=None, on_stop=None, on_exit=None):
        if pystray is None:
            raise RuntimeError("нет библиотеки pystray — значок в трее недоступен")
        self.on_pause = on_pause
        self.on_resume = on_resume
        self.on_stop = on_stop
        self.on_exit = on_exit
        self._lock = threading.RLock()
        self._phase = "running"
        self._percent = 0.0
        self._frames = gear_frames()
        self._frame_index = 0
        self._icon = None
        self._menu = None

    # ---------- состояние ----------
    def _running(self) -> bool:
        with self._lock:
            return self._phase in ("running", "paused")

    def _can_pause(self) -> bool:
        with self._lock:
            return self._phase == "running"

    def _can_resume(self) -> bool:
        with self._lock:
            return self._phase == "paused"

    def _can_stop(self) -> bool:
        return self._running()

    def _action(self, callback) -> None:
        if callback is not None:
            callback()

    def _build_menu(self):
        return pystray.Menu(
            pystray.MenuItem("Пауза", lambda icon, item: self._action(self.on_pause),
                             enabled=lambda item: self._can_pause()),
            pystray.MenuItem("Продолжить",
                             lambda icon, item: self._action(self.on_resume),
                             enabled=lambda item: self._can_resume()),
            pystray.MenuItem("Остановить",
                             lambda icon, item: self._action(self.on_stop),
                             enabled=lambda item: self._can_stop()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выйти", lambda icon, item: self._action(self.on_exit)),
        )

    def start(self) -> None:
        self._menu = self._build_menu()
        self._icon = pystray.Icon("KeyFlowsAuto", self._frames[0],
                                  "KeyFlows", self._menu)
        self._icon.run_detached()
        self._refresh_tooltip()

    # ---------- подсказка и анимация ----------
    def _tooltip(self) -> str:
        with self._lock:
            phase, percent = self._phase, self._percent
        value = int(round(percent))
        if phase == "paused":
            return f"Конвертация на паузе: выполнено - {value}%"
        if phase == "stopping":
            return "Останавливаю конвертацию…"
        if phase == "stopped":
            return "Конвертация остановлена"
        if phase == "error":
            return "Ошибка конвертации — подробности в уведомлении"
        if phase == "done":
            return "Готово! Конвертация выполнена."
        return f"Идет конвертация: выполнено - {value}%"

    def _refresh_tooltip(self) -> None:
        if self._icon is None:
            return
        try:
            self._icon.title = self._tooltip()
        except Exception:                          # noqa: BLE001
            pass

    def _refresh_menu(self) -> None:
        if self._icon is None:
            return
        try:
            self._icon.update_menu()
        except Exception:                          # noqa: BLE001
            pass

    def set_progress(self, percent: float) -> None:
        value = max(0.0, min(100.0, float(percent)))
        with self._lock:
            if int(round(value)) == int(round(self._percent)):
                return
            self._percent = value
        self._refresh_tooltip()

    def set_phase(self, phase: str, percent: float | None = None) -> None:
        with self._lock:
            self._phase = phase
            if percent is not None:
                self._percent = max(0.0, min(100.0, float(percent)))
        self._refresh_tooltip()
        self._refresh_menu()

    def tick(self, running: bool) -> None:
        """Следующий кадр вращения (вызывается по таймеру)."""
        if not running or self._icon is None:
            return
        self._frame_index = (self._frame_index + 1) % len(self._frames)
        try:
            self._icon.icon = self._frames[self._frame_index]
        except Exception:                          # noqa: BLE001
            pass

    def notify(self, message: str, title: str = "KeyFlows") -> None:
        if self._icon is None:
            return
        try:
            self._icon.notify(message, title)
        except Exception:                          # noqa: BLE001
            pass

    def stop(self) -> None:
        icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()
            except Exception:                      # noqa: BLE001
                pass
