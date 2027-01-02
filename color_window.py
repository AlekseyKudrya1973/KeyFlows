# -*- coding: utf-8 -*-
"""Окно глобальной цветокоррекции KeyFlows.

Показывает крупный кадр «до/после», четыре колеса, кривые, контрольные
графики и быстрые ползунки. Правки живут в этом окне до нажатия «Готово»:
«Отмена» не меняет ролик, «Готово» переносит коррекцию в KeyFlows и
сохраняет её для текущего файла. Исходник на диске никогда не меняется.
"""
from __future__ import annotations

import copy
import math
import queue
import shutil
import subprocess
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk

import color_grade as cgrade
import color_auto as caut
import color_person as cperson
import color_presets as cpresets
import color_scope
import color_studio as cstudio
import video_core as vcore
import video_details
from ui_theme import (
    ACCENT, ACCENT_HOVER, BG, BG_BOTTOM, BG_TOP, BLUE, BORDER, DIM,
    GREEN, MUTED, ORANGE, PANEL, PANEL2, TEXT,
)

RED = "#ff6569"

PREVIEW_W, PREVIEW_H = 940, 529
SCOPE_W, SCOPE_H = 420, 850
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WHEEL_TITLES_EN = {
    "lift": ("SHADOWS", "LIFT"),
    "gamma": ("MIDTONES", "GAMMA"),
    "gain": ("HIGHLIGHTS", "GAIN"),
    "offset": ("OFFSET", "OFFSET"),
}
CURVE_TITLES_EN = {
    "master": ("MASTER CURVE", "LUMA"),
    "r": ("RED", "R"),
    "g": ("GREEN", "G"),
    "b": ("BLUE", "B"),
}
ENHANCE_LABELS_EN = {
    "temperature": "Temperature", "tint": "Tint", "saturation": "Saturation",
    "brightness": "Exposure", "contrast": "Contrast", "highlights": "Highlights",
    "shadows": "Shadows", "whites": "Whites", "blacks": "Blacks",
    "red": "Red", "green": "Green", "blue": "Blue",
}


def _clone_plain_grade(grade: dict) -> dict:
    return {
        "enhance": {key: int(grade.get("enhance", {}).get(key, 0) or 0)
                    for key in cgrade.ENHANCE_PARAMS},
        "wb_gains": (tuple(grade["wb_gains"]) if grade.get("wb_gains") else None),
        "studio": cstudio.clone(grade.get("studio")),
    }


def _clone_grade(grade: dict) -> dict:
    result = _clone_plain_grade(grade)
    person = grade.get("person") if isinstance(grade, dict) else None
    if isinstance(person, dict):
        result["person"] = _clone_plain_grade(person)
    return result


def _time_text(seconds: float) -> str:
    try:
        total = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return "00:00"
    minutes = int(total // 60)
    secs = int(total % 60)
    if minutes >= 60:
        return f"{minutes // 60}:{minutes % 60:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@lru_cache(maxsize=12)
def _wheel_base(diameter: int) -> Image.Image:
    """Кольцо оттенков и тёмная середина; без маркера, его рисует Canvas."""
    scale = 4
    n = diameter * scale
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    c = (n - 1) / 2.0
    dx, dy = xx - c, yy - c
    radius = n / 2.0 - 2 * scale
    rr = np.sqrt(dx * dx + dy * dy) / radius
    rgba = np.zeros((n, n, 4), dtype=np.float32)
    angle = (np.degrees(np.arctan2(dx, -dy)) + 360.0) % 360.0
    hue = (1.0 - angle / 360.0) % 1.0
    i = np.floor(hue * 6.0).astype(int) % 6
    f = hue * 6.0 - np.floor(hue * 6.0)
    saturation = 0.84
    value = (1.0 - np.clip((rr - 0.86) / 0.14, 0, 1) * 0.22) * 0.96
    p = value * (1.0 - saturation)
    q = value * (1.0 - f * saturation)
    t = value * (1.0 - (1.0 - f) * saturation)
    r = np.choose(i, [value, q, p, p, t, value])
    g = np.choose(i, [t, value, value, q, p, p])
    b = np.choose(i, [p, p, t, value, value, q])
    ring = (rr >= 0.800) & (rr <= 1.0)
    rgba[..., 0][ring], rgba[..., 1][ring], rgba[..., 2][ring] = r[ring], g[ring], b[ring]
    rgba[..., 3][ring] = 1.0
    inside = rr < 0.790
    light = (1.0 - np.clip(rr / 0.79, 0.0, 1.0)) ** 1.5
    rgba[..., 0][inside] = (0.045 + 0.07 * light)[inside]
    rgba[..., 1][inside] = (0.065 + 0.09 * light)[inside]
    rgba[..., 2][inside] = (0.090 + 0.115 * light)[inside]
    rgba[..., 3][inside] = 1.0
    line = (rr >= 0.790) & (rr < 0.800)
    rgba[..., 0][line], rgba[..., 1][line], rgba[..., 2][line] = 0.035, 0.045, 0.06
    rgba[..., 3][line] = 1.0
    img = Image.fromarray((np.clip(rgba, 0, 1) * 255.0 + 0.5).astype(np.uint8), "RGBA")
    img = img.resize((diameter, diameter), Image.Resampling.LANCZOS)
    over = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    cc = diameter / 2.0
    for fraction in (0.25, 0.50):
        rad = diameter * 0.5 * 0.79 * fraction
        od.ellipse((cc - rad, cc - rad, cc + rad, cc + rad),
                   outline=(165, 190, 215, 34), width=1)
    od.line((cc - 3, cc, cc + 3, cc), fill=(170, 195, 220, 85), width=1)
    od.line((cc, cc - 3, cc, cc + 3), fill=(170, 195, 220, 85), width=1)
    return Image.alpha_composite(img, over)


class _Button(tk.Button):
    def __init__(self, parent, text, command, *, primary=False, small=False, **kw):
        if primary:
            bg, fg, active_bg, active_fg = ACCENT, "#17130e", ACCENT_HOVER, "#17130e"
        else:
            bg, fg, active_bg, active_fg = "#202833", TEXT, "#2a3440", TEXT
        super().__init__(
            parent, text=text, command=command, relief="flat", bd=0,
            bg=bg, fg=fg, activebackground=active_bg, activeforeground=active_fg,
            disabledforeground=DIM, font=("Segoe UI", 9 if small else 10, "bold"),
            padx=(8 if small else 14), pady=(4 if small else 8),
            cursor="hand2", highlightthickness=0, **kw)


class _TabButton(tk.Button):
    def __init__(self, parent, text, command):
        super().__init__(
            parent, text=text, command=command, relief="flat", bd=0,
            bg=PANEL, fg=MUTED, activebackground=PANEL, activeforeground=ACCENT_HOVER,
            font=("Segoe UI", 10, "bold"), padx=10, pady=3, cursor="hand2",
            highlightthickness=0)

    def set_active(self, active: bool) -> None:
        self.configure(fg=ACCENT_HOVER if active else MUTED)


class TimelineBar(tk.Canvas):
    """Горизонтальная шкала времени с заметной оранжевой ручкой."""

    def __init__(self, parent, on_change):
        super().__init__(parent, height=24, bg=PANEL, highlightthickness=0, bd=0)
        self.on_change = on_change
        self.minimum = 0.0
        self.maximum = 1.0
        self.value = 0.0
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)

    def set_range(self, maximum: float):
        self.maximum = max(0.1, float(maximum or 0.0))
        self._draw()

    def set_value(self, value: float):
        self.value = max(self.minimum, min(self.maximum, float(value or 0.0)))
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 40 or h < 8:
            return
        x0, x1, y = 8, w - 8, h / 2
        self.create_line(x0, y, x1, y, fill="#333d4a", width=4, capstyle="round")
        for i in range(1, 4):
            tx = x0 + (x1 - x0) * i / 4
            self.create_line(tx, y - 5, tx, y + 5, fill="#4a5767", width=1)
        ratio = ((self.value - self.minimum) / max(self.maximum - self.minimum, 1e-9))
        x = x0 + (x1 - x0) * ratio
        self.create_line(x0, y, x, y, fill=ACCENT, width=4, capstyle="round")
        self.create_oval(x - 6, y - 6, x + 6, y + 6, fill=ACCENT_HOVER,
                         outline="#ffe0b8", width=1)

    def _press(self, event):
        self._set_from_x(event.x)

    def _drag(self, event):
        self._set_from_x(event.x)

    def _set_from_x(self, x):
        x0, x1 = 8, max(self.winfo_width() - 8, 20)
        ratio = max(0.0, min(1.0, (x - x0) / max(x1 - x0, 1)))
        value = self.minimum + ratio * (self.maximum - self.minimum)
        if abs(value - self.value) < 1e-4:
            return
        self.value = value
        self._draw()
        self.on_change(value)


class ParamSlider(tk.Canvas):
    """Компактный ползунок быстрой панели с числом справа."""

    def __init__(self, parent, key: str, label: str, value: int,
                 on_change, on_commit):
        super().__init__(parent, height=40, bg=PANEL, highlightthickness=0, bd=0)
        self.key = key
        self.label = label
        self.value = max(-100, min(100, int(value)))
        self.on_change = on_change
        self.on_commit = on_commit
        self.enabled = True
        self._font_label = ("Segoe UI", 9)
        self._font_value = ("Segoe UI", 9, "bold")
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)

    def set_value(self, value: int) -> None:
        self.value = max(-100, min(100, int(value)))
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self._draw()

    def _value_text(self) -> str:
        if self.key == "brightness":
            if not self.value:
                return "0"
            return f"{self.value / 100.0 * 2.0:+.2f} EV"
        return f"{self.value:+d}" if self.value else "0"

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 40 or h < 20:
            return
        self.create_text(6, 10, text=self.label, anchor="w",
                         font=self._font_label, fill=TEXT if self.enabled else DIM)
        self.create_text(w - 6, 10, text=self._value_text(), anchor="e",
                         font=self._font_value,
                         fill=(BLUE if self.key == "temperature" and self.value < 0
                               else ACCENT_HOVER if self.enabled else DIM)
                         if self.value or self.key == "brightness" else MUTED)
        x0, x1, y = 8, w - 8, 29
        self.create_line(x0, y, x1, y, fill="#333d4a", width=4, capstyle="round")
        center = (x0 + x1) / 2.0
        self.create_line(center, y - 4, center, y + 4, fill=BORDER, width=1)
        x = center + (x1 - x0) / 2.0 * (self.value / 100.0)
        if self.value:
            col = (BLUE if self.key == "temperature" and self.value < 0 else ACCENT)
            self.create_line(min(center, x), y, max(center, x), y,
                             fill=col if self.enabled else "#5a4a3a", width=4,
                             capstyle="round")
        self.create_oval(x - 5, y - 5, x + 5, y + 5,
                         fill="#ffffff" if self.enabled else DIM, outline="")

    def _from_event(self, event) -> int:
        x0, x1 = 8, max(self.winfo_width() - 8, 20)
        ratio = (event.x - x0) / max(x1 - x0, 1)
        return max(-100, min(100, round((ratio * 2.0 - 1.0) * 100)))

    def _press(self, event):
        if not self.enabled:
            return
        self._drag(event)

    def _drag(self, event):
        if not self.enabled:
            return
        value = self._from_event(event)
        if value != self.value:
            self.value = value
            self._draw()
            self.on_change(self.key, value)

    def _release(self, _event):
        if self.enabled:
            self.on_commit()


class AutoStrengthSlider(tk.Canvas):
    """Заметный ползунок силы авто: толстая дорожка и оранжевая ручка.

    Обычный tk.Scale на тёмной панели рисует ручку почти цвета фона, поэтому
    ей было неочевидно, что это вообще можно тянуть. Здесь ручка всегда
    оранжевая, крупная, а пройденная часть дорожки залита тем же цветом.
    """

    HEIGHT = 60
    MARGIN = 24
    KNOB_RADIUS = 17
    TRACK_WIDTH = 14

    def __init__(self, parent, value: int, on_change, on_commit):
        super().__init__(parent, height=self.HEIGHT, bg=PANEL,
                         highlightthickness=0, bd=0, takefocus=1,
                         cursor="hand2")
        self.value = max(0, min(100, int(value)))
        self.on_change = on_change
        self.on_commit = on_commit
        self._drag = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        self.bind("<Left>", lambda _e: self._nudge(-1))
        self.bind("<Right>", lambda _e: self._nudge(1))
        self.bind("<Prior>", lambda _e: self._nudge(10))
        self.bind("<Next>", lambda _e: self._nudge(-10))
        self.bind("<Home>", lambda _e: self._nudge(-self.value))
        self.bind("<End>", lambda _e: self._nudge(100 - self.value))

    def set(self, value) -> None:
        """Программно поставить значение, не вызывая обработчик изменения."""
        value = max(0, min(100, int(round(float(value)))))
        if value != self.value:
            self.value = value
            self._draw()

    def get(self) -> int:
        return self.value

    def _bounds(self, width: float) -> tuple[float, float, float]:
        return (self.MARGIN, max(self.MARGIN + 20, width - self.MARGIN),
                self.HEIGHT * 0.40)

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 90 or h < 30:
            return
        x0, x1, y = self._bounds(w)
        ratio = self.value / 100.0
        x = x0 + (x1 - x0) * ratio
        focused = self.focus_get() is self
        if focused:
            self.create_line(x0, y, x1, y, fill="#5b4024",
                             width=self.TRACK_WIDTH + 8, capstyle="round")
        self.create_line(x0, y, x1, y, fill="#303a47",
                         width=self.TRACK_WIDTH, capstyle="round")
        self.create_line(x0, y - 3, x1, y - 3, fill="#3e4a59",
                         width=2, capstyle="round")
        if self.value:
            self.create_line(x0, y, x, y, fill=ACCENT,
                             width=self.TRACK_WIDTH, capstyle="round",
                             tags="fill")
            self.create_line(x0, y - 3, x, y - 3, fill=ACCENT_HOVER,
                             width=2, capstyle="round")
        # Тень и крупная ручка. Она всегда оранжевая, даже при 0 %.
        r = self.KNOB_RADIUS
        self.create_oval(x - r - 2, y - r - 1, x + r + 2, y + r + 3,
                         fill="#080b10", outline="")
        self.create_oval(x - r, y - r, x + r, y + r,
                         fill=ACCENT, outline="#ffe0b8", width=2,
                         tags="thumb")
        self.create_oval(x - 2.5, y - 2.5, x + 2.5, y + 2.5,
                         fill="#ffd3a1", outline="")
        # Крайние подписи помогают понять диапазон шкалы.
        self.create_text(x0, h - 8, text="0", anchor="w",
                         font=("Segoe UI", 7), fill=MUTED)
        self.create_text(x1, h - 8, text="100", anchor="e",
                         font=("Segoe UI", 7), fill=MUTED)

    def _from_x(self, x: float) -> int:
        x0, x1, _y = self._bounds(max(self.winfo_width(), 90))
        ratio = (float(x) - x0) / max(x1 - x0, 1.0)
        return max(0, min(100, int(round(ratio * 100))))

    def _apply(self, value: int, commit: bool = False) -> None:
        value = max(0, min(100, int(value)))
        changed = value != self.value
        if changed:
            self.value = value
            self._draw()
            self.on_change(value)
        if commit and (changed or self._drag):
            self.on_commit()

    def _press(self, event):
        self.focus_set()
        self._drag = True
        self._apply(self._from_x(event.x))

    def _drag_move(self, event):
        if not self._drag:
            return
        self._apply(self._from_x(event.x))

    def _release(self, _event):
        if not self._drag:
            return
        self._drag = False
        self.on_commit()

    def _nudge(self, delta: int) -> str:
        self._apply(self.value + int(delta), commit=True)
        return "break"


class WheelWidget(tk.Canvas):
    """Цветовое колесо с отдельной дорожкой яркости."""

    DIAMETER = 122

    def __init__(self, parent, window, key: str):
        super().__init__(parent, bg=PANEL, highlightbackground=BORDER,
                         highlightthickness=1, highlightcolor=BORDER, bd=0)
        self.window = window
        self.key = key
        self.wheel = {"x": 0.0, "y": 0.0, "master": 0.0}
        self._ring_photo = ImageTk.PhotoImage(_wheel_base(self.DIAMETER))
        self._drag = None
        self._cx = 0
        self._cy = 0
        self._master_y = 0
        self._channel_vars: dict[str, tk.StringVar] = {}
        self._channel_entries: dict[str, tk.Entry] = {}
        channel_colours = {"r": RED, "g": "#55d98d", "b": "#62b6ff"}
        for channel, colour in channel_colours.items():
            variable = tk.StringVar(value="+0.00")
            entry = tk.Entry(
                self, textvariable=variable, width=5, justify="center",
                bg="#222b36", fg=colour, insertbackground=colour,
                relief="flat", bd=0, highlightthickness=1,
                highlightbackground=BORDER, highlightcolor=ACCENT,
                font=("Consolas", 9), selectbackground="#3b4b60",
                selectforeground="#ffffff")
            entry.bind("<Return>",
                       lambda _e, name=channel: self._commit_channel(name))
            entry.bind("<KP_Enter>",
                       lambda _e, name=channel: self._commit_channel(name))
            entry.bind("<FocusOut>",
                       lambda _e, name=channel: self._commit_channel(name))
            entry.bind("<Escape>",
                       lambda _e, name=channel: self._cancel_channel(name))
            entry.bind("<Up>",
                       lambda _e, name=channel: self._step_channel(name, 0.01))
            entry.bind("<Down>",
                       lambda _e, name=channel: self._step_channel(name, -0.01))
            entry.bind("<FocusIn>",
                       lambda _e, widget=entry: widget.select_range(0, "end"))
            entry.bind("<Control-z>", lambda _e: self.window._undo())
            entry.bind("<Control-y>", lambda _e: self.window._redo())
            self._channel_vars[channel] = variable
            self._channel_entries[channel] = entry
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._double)

    def set_model(self, wheel: dict) -> None:
        source = wheel if isinstance(wheel, dict) else {}
        self.wheel = {"x": float(source.get("x", 0.0)),
                      "y": float(source.get("y", 0.0)),
                      "master": float(source.get("master", 0.0))}
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = max(self.winfo_width(), 210), max(self.winfo_height(), 210)
        if self.window._lang == "en":
            title, latin = WHEEL_TITLES_EN.get(self.key, (self.key, ""))
        else:
            title, latin = cstudio.WHEEL_TITLES.get(self.key, (self.key, ""))
        self.create_text(w / 2, 14, text=f"{title}  ·  {latin}", anchor="center",
                         font=("Segoe UI", 9, "bold"), fill="#afbdd0")
        self._cx = w / 2
        self._cy = 92
        diameter = self.DIAMETER
        self.create_image(self._cx, self._cy, image=self._ring_photo)
        # Маркер колеса.
        px = self._cx + self.wheel["x"] * diameter * 0.32
        py = self._cy + self.wheel["y"] * diameter * 0.32
        self.create_oval(px - 6, py - 6, px + 6, py + 6, fill=ACCENT_HOVER,
                         outline="#151009", width=2)
        self.create_oval(px - 1.6, py - 1.6, px + 1.6, py + 1.6,
                         fill="#ffe0b8", outline="")
        # Значения каналов: это настоящие поля ввода, а не подписи.
        red, green, blue = cstudio.wheel_rgb(self.wheel)
        parts = (("r", "R", red, RED), ("g", "G", green, "#55d98d"),
                 ("b", "B", blue, "#62b6ff"))
        xstart = w / 2 - 96
        for key, channel, value, colour in parts:
            self.create_text(xstart, 169, text=channel, anchor="w",
                             font=("Segoe UI", 8, "bold"), fill=colour)
            variable = self._channel_vars.get(key)
            entry = self._channel_entries.get(key)
            if variable is not None and entry is not None:
                variable.set(self._format_channel(value))
                entry.configure(fg=colour)
                self.create_window(xstart + 13, 169, window=entry,
                                   anchor="w", height=22)
            xstart += 64
        # Дорожка яркости колеса.
        self._master_y = 204
        master = self.wheel.get("master", 0.0)
        self.create_text(12, 190, text=self.window._t("Яркость", "Brightness"), anchor="w",
                         font=("Segoe UI", 8), fill=MUTED)
        self.create_text(w - 12, 190, text=f"{round(master * 100):+d}" if abs(master) > 1e-5 else "0",
                         anchor="e", font=("Segoe UI", 8, "bold"),
                         fill=ACCENT_HOVER if abs(master) > 1e-5 else MUTED)
        tx0, tx1 = 12, w - 12
        self.create_line(tx0, self._master_y, tx1, self._master_y,
                         fill="#333d4a", width=3, capstyle="round")
        mid = (tx0 + tx1) / 2
        mx = mid + (tx1 - tx0) / 2 * master
        self.create_line(min(mid, mx), self._master_y, max(mid, mx), self._master_y,
                         fill=ACCENT, width=3, capstyle="round")
        self.create_oval(mx - 4, self._master_y - 4, mx + 4, self._master_y + 4,
                         fill="#fff", outline="")
        self._text_bottom(w, h)

    def _text_bottom(self, w, h):
        # Резерв под подсказку снизу не нужен, но полезно знать высоту.
        pass

    @staticmethod
    def _format_channel(value: float) -> str:
        if abs(value) < 0.005:
            value = 0.0
        return f"{value:+.2f}"

    @staticmethod
    def _parse_channel(text) -> float | None:
        raw = str(text or "").strip().replace(",", ".")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _refresh_channels(self) -> None:
        values = cstudio.wheel_rgb(self.wheel)
        for channel, value in zip(("r", "g", "b"), values):
            variable = self._channel_vars.get(channel)
            if variable is not None:
                variable.set(self._format_channel(value))

    def _commit_channel(self, channel: str):
        """Ввод R/G/B: пересчитать колесо, как будто ручку передвинули."""
        if self.window._syncing:
            self._refresh_channels()
            return "break"
        entry = self._channel_entries.get(channel)
        if entry is None:
            return "break"
        value = self._parse_channel(entry.get())
        if value is None:
            self._refresh_channels()
            try:
                entry.bell()
            except tk.TclError:
                pass
            return "break"
        index = {"r": 0, "g": 1, "b": 2}[channel]
        before = dict(self.wheel)
        rgb = list(cstudio.wheel_rgb(self.wheel))
        rgb[index] = value
        converted = cstudio.wheel_from_rgb(*rgb)
        self.wheel = {key: round(float(converted[key]), 4)
                      for key in ("x", "y", "master")}
        changed = self.wheel != before
        self._draw()
        if changed:
            self.window._on_wheel_changed(self.key, dict(self.wheel))
            self.window._commit_history()
        return "break"

    def _step_channel(self, channel: str, delta: float):
        entry = self._channel_entries.get(channel)
        if entry is None:
            return "break"
        current = self._parse_channel(entry.get())
        if current is None:
            current = cstudio.wheel_rgb(self.wheel)[{"r": 0, "g": 1, "b": 2}[channel]]
        self._channel_vars[channel].set(self._format_channel(current + delta))
        return self._commit_channel(channel)

    def _cancel_channel(self, channel: str):
        entry = self._channel_entries.get(channel)
        self._refresh_channels()
        if entry is not None:
            entry.select_range(0, "end")
            entry.icursor("end")
        return "break"

    def _is_master(self, event) -> bool:
        return (abs(event.y - self._master_y) <= 13 and
                12 <= event.x <= self.winfo_width() - 12)

    def _press(self, event):
        w = self.winfo_width()
        if self._is_master(event):
            self._drag = "master"
            self._move_master(event.x)
            return
        dx, dy = event.x - self._cx, event.y - self._cy
        if dx * dx + dy * dy <= (self.DIAMETER / 2 + 6) ** 2:
            self._drag = "colour"
            self._move_colour(event.x, event.y)

    def _drag_move(self, event):
        if self._drag == "master":
            self._move_master(event.x)
        elif self._drag == "colour":
            self._move_colour(event.x, event.y)

    def _release(self, _event):
        if self._drag is not None:
            self._drag = None
            self.window._commit_history()

    def _double(self, event):
        if self._is_master(event):
            self.wheel["master"] = 0.0
        else:
            self.wheel["x"] = 0.0
            self.wheel["y"] = 0.0
        self._emit()
        self.window._commit_history()

    def _move_master(self, x):
        w = max(self.winfo_width(), 100)
        mid = w / 2
        half = max((w - 24) / 2, 10)
        self.wheel["master"] = round(max(-1.0, min(1.0, (x - mid) / half)), 4)
        self._emit()

    def _move_colour(self, x, y):
        span = self.DIAMETER * 0.32
        dx = (x - self._cx) / span
        dy = (y - self._cy) / span
        length = math.hypot(dx, dy)
        if length > 1.0:
            dx, dy = dx / length, dy / length
        self.wheel["x"] = round(max(-1.0, min(1.0, dx)), 4)
        self.wheel["y"] = round(max(-1.0, min(1.0, dy)), 4)
        self._emit()

    def _emit(self):
        self._draw()
        self.window._on_wheel_changed(self.key, dict(self.wheel))


class CurveWidget(tk.Canvas):
    """Редактируемая кривая: клик добавляет точку, тянуть — двигать, ПКМ удаляет."""

    def __init__(self, parent, window, key: str):
        super().__init__(parent, bg=PANEL, highlightbackground=BORDER,
                         highlightthickness=1, highlightcolor=BORDER, bd=0)
        self.window = window
        self.key = key
        self.points = cstudio.default_curve()
        self.selected = None
        self._drag = None
        self._plot = (20, 38, 100, 100)
        self._coords = []
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Button-3>", self._right_click)
        self.bind("<Double-Button-1>", self._double_click)

    def set_model(self, points) -> None:
        self.points = [list(p) for p in (points or cstudio.default_curve())]
        self.selected = None
        self._draw()

    def _plot_rect(self):
        w, h = max(self.winfo_width(), 150), max(self.winfo_height(), 160)
        return 18, 36, w - 18, h - 32

    def _to_canvas(self, x, y):
        x0, y0, x1, y1 = self._plot
        return x0 + x * (x1 - x0), y1 - y * (y1 - y0)

    def _from_canvas(self, cx, cy):
        x0, y0, x1, y1 = self._plot
        return ((cx - x0) / max(x1 - x0, 1), (y1 - cy) / max(y1 - y0, 1))

    def _draw(self) -> None:
        self.delete("all")
        w, h = max(self.winfo_width(), 150), max(self.winfo_height(), 160)
        self._plot = self._plot_rect()
        x0, y0, x1, y1 = self._plot
        if self.window._lang == "en":
            title, right = CURVE_TITLES_EN.get(self.key, (self.key, ""))
        else:
            title, right = cstudio.CURVE_TITLES.get(self.key, (self.key, ""))
        colour = cstudio.CURVE_COLOURS.get(self.key, TEXT)
        self.create_text(14, 15, text=title, anchor="w",
                         font=("Segoe UI", 9, "bold"), fill="#afbdd0")
        if self.key == "master":
            self.create_text(w - 14, 15, text=right, anchor="e",
                             font=("Segoe UI", 8), fill=MUTED)
        else:
            self.create_text(w - 14, 15, text=right, anchor="e",
                             font=("Segoe UI", 9, "bold"), fill=colour)
        for i in range(5):
            gx = x0 + (x1 - x0) * i / 4
            gy = y0 + (y1 - y0) * i / 4
            self.create_line(gx, y0, gx, y1, fill="#293442")
            self.create_line(x0, gy, x1, gy, fill="#293442")
        self._dashed((x0, y1), (x1, y0), "#69798c")
        coeffs = cstudio._curve_coeffs(self.points)
        xy = []
        for i in range(161):
            px = i / 160.0
            py = cstudio.eval_curve(self.points, px, coeffs)
            cx, cy = self._to_canvas(px, py)
            xy.extend((cx, cy))
        if self.key == "master":
            self.create_line(*xy, fill="#0a0f15", width=5, smooth=True)
        self.create_line(*xy, fill=colour, width=3 if self.key == "master" else 2,
                         smooth=True)
        self._coords = []
        for index, (px, py) in enumerate(self.points):
            cx, cy = self._to_canvas(px, py)
            self._coords.append((cx, cy))
            active = (index == self.selected)
            radius = 6 if self.key == "master" else 5
            self.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                             fill=ACCENT if active else PANEL,
                             outline="#ffe0b8" if active else colour, width=2)
        if self.selected is not None and self.selected < len(self.points):
            px, py = self.points[self.selected]
            label = f"{px:.2f} → {py:.2f}"
            self.create_text(w / 2, h - 14,
                             text=self.window._t("вход → выход   ", "input → output   ") + label,
                             anchor="center", font=("Consolas", 8), fill=MUTED)
        else:
            if self.window._lang == "en":
                label = (f"{len(self.points)} point" if len(self.points) == 1
                         else f"{len(self.points)} points")
            else:
                label = ("5 точек" if self.key == "master" and len(self.points) == 5
                         else f"{len(self.points)} точек")
            if self.key == "master":
                self.create_text(14, h - 14, text=self.window._t("вход → выход", "input → output"), anchor="w",
                                 font=("Consolas", 8), fill=MUTED)
                self.create_text(w - 14, h - 14, text=label, anchor="e",
                                 font=("Segoe UI", 8), fill=DIM)
            else:
                self.create_text(w / 2, h - 14, text=self.window._t("вход → выход", "input → output"),
                                 anchor="center", font=("Consolas", 8), fill=DIM)

    def _dashed(self, start, end, fill, dash=5, gap=5):
        x0, y0 = start
        x1, y1 = end
        dist = math.hypot(x1 - x0, y1 - y0)
        if dist <= 0:
            return
        ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
        pos = 0.0
        while pos < dist:
            e = min(pos + dash, dist)
            self.create_line(x0 + ux * pos, y0 + uy * pos, x0 + ux * e, y0 + uy * e,
                             fill=fill)
            pos += dash + gap

    def _nearest(self, cx, cy):
        best, best_dist = None, 12.0
        for index, (px, py) in enumerate(self._coords):
            d = math.hypot(cx - px, cy - py)
            if d < best_dist:
                best, best_dist = index, d
        return best

    def _press(self, event):
        x0, y0, x1, y1 = self._plot
        found = self._nearest(event.x, event.y)
        if found is not None:
            self.selected = found
            self._drag = found
            self._draw()
            return
        if not (x0 - 3 <= event.x <= x1 + 3 and y0 - 3 <= event.y <= y1 + 3):
            return
        nx, ny = self._from_canvas(event.x, event.y)
        nx = max(0.015, min(0.985, nx))
        ny = max(0.0, min(1.0, ny))
        if len(self.points) >= cstudio.MAX_CURVE_POINTS:
            self.window._show_status(self.window._t(
                "На кривой уже максимум точек — удалите лишнюю правой кнопкой.",
                "The curve has reached its maximum number of points — remove one with the right mouse button."), ACCENT)
            return
        if any(abs(px - nx) < 0.01 for px, _py in self.points):
            return
        self.points.append([nx, ny])
        self.points.sort(key=lambda p: p[0])
        self.selected = next(i for i, p in enumerate(self.points)
                             if abs(p[0] - nx) < 1e-9)
        self._drag = self.selected
        self._draw()
        self._emit()

    def _drag_move(self, event):
        if self._drag is None:
            return
        idx = self._drag
        if idx >= len(self.points):
            return
        nx, ny = self._from_canvas(event.x, event.y)
        ny = max(0.0, min(1.0, ny))
        if idx == 0:
            nx = 0.0
        elif idx == len(self.points) - 1:
            nx = 1.0
        else:
            left = self.points[idx - 1][0] + 0.004
            right = self.points[idx + 1][0] - 0.004
            nx = max(left, min(right, nx))
        if nx == self.points[idx][0] and ny == self.points[idx][1]:
            return
        self.points[idx] = [nx, ny]
        self._draw()
        self._emit()

    def _release(self, _event):
        if self._drag is not None:
            self._drag = None
            self.window._commit_history()

    def _right_click(self, event):
        found = self._nearest(event.x, event.y)
        if found is None or found in (0, len(self.points) - 1):
            return
        self.points.pop(found)
        self.selected = None
        self._draw()
        self._emit()
        self.window._commit_history()

    def _double_click(self, event):
        found = self._nearest(event.x, event.y)
        if found is None or found in (0, len(self.points) - 1):
            return
        self.points.pop(found)
        self.selected = None
        self._draw()
        self._emit()
        self.window._commit_history()

    def _emit(self):
        self.window._on_curve_changed(self.key, [list(p) for p in self.points])


class HslRangeWidget(tk.Canvas):
    """Один цветовой диапазон HSL: оттенок, насыщенность, светлота."""

    ROWS = (
        ("hue", -180, 180, "Оттенок", "Hue"),
        ("saturation", -100, 100, "Насыщенность", "Saturation"),
        ("lightness", -100, 100, "Светлота", "Lightness"),
    )

    def __init__(self, parent, window, key: str):
        super().__init__(parent, bg="#1a2029", highlightbackground=BORDER,
                         highlightthickness=1, highlightcolor=BORDER, bd=0)
        self.window = window
        self.key = key
        self.values = {"hue": 0, "saturation": 0, "lightness": 0}
        self._drag = None
        self._rows = []
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._double)

    def set_model(self, values: dict) -> None:
        source = values if isinstance(values, dict) else {}
        self.values = {}
        for channel, low, high, _ru, _en in self.ROWS:
            try:
                number = int(source.get(channel, 0) or 0)
            except (TypeError, ValueError):
                number = 0
            self.values[channel] = max(low, min(high, number))
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 220), max(self.winfo_height(), 92)
        colour = cstudio.HSL_COLOURS.get(self.key, ACCENT)
        title = cstudio.HSL_TITLES.get(self.key, (self.key, self.key))
        title = title[1] if self.window._lang == "en" else title[0]
        self.create_oval(10, 10, 20, 20, fill=colour, outline="")
        self.create_text(28, 15, text=title, anchor="w",
                         font=("Segoe UI", 9, "bold"), fill="#afbdd0")
        self._rows = []
        top = 28.0
        row_h = max(22.0, (h - top - 2.0) / 3.0)
        for index, (channel, low, high, ru, en) in enumerate(self.ROWS):
            label_y = top + row_h * index + 4
            track_y = label_y + 14
            self.create_text(10, label_y, text=self.window._t(ru, en), anchor="w",
                             font=("Segoe UI", 8), fill=MUTED)
            value = int(self.values.get(channel, 0))
            if channel == "hue":
                label = f"{value:+d}°" if value else "0°"
            else:
                label = f"{value:+d}" if value else "0"
            self.create_text(w - 10, label_y, text=label, anchor="e",
                             font=("Segoe UI", 8, "bold"),
                             fill=ACCENT_HOVER if value else MUTED)
            x0, x1 = 10, w - 10
            self.create_line(x0, track_y, x1, track_y, fill="#333d4a", width=3,
                             capstyle="round")
            center = (x0 + x1) / 2
            self.create_line(center, track_y - 4, center, track_y + 4,
                             fill=BORDER, width=1)
            ratio = value / max(abs(low), abs(high), 1)
            x = center + (x1 - x0) / 2 * ratio
            if value:
                self.create_line(min(center, x), track_y, max(center, x), track_y,
                                 fill=colour, width=3, capstyle="round")
            self.create_oval(x - 4.5, track_y - 4.5, x + 4.5, track_y + 4.5,
                             fill="#ffffff", outline="")
            self._rows.append((label_y - 7, track_y + 7, channel, low, high))

    def _row_at(self, y):
        for index, (top, bottom, channel, low, high) in enumerate(self._rows):
            if top <= y <= bottom:
                return index
        return None

    def _press(self, event):
        index = self._row_at(event.y)
        if index is None:
            return
        self._drag = index
        self._move(event.x, index)

    def _drag_move(self, event):
        if self._drag is None:
            return
        self._move(event.x, self._drag)

    def _release(self, _event):
        if self._drag is not None:
            self._drag = None
            self.window._commit_history()

    def _double(self, event):
        index = self._row_at(event.y)
        if index is None:
            return
        channel = self._rows[index][2]
        if self.values.get(channel, 0):
            self.values[channel] = 0
            self._draw()
            self._emit()
            self.window._commit_history()

    def _move(self, x, index):
        _top, _bottom, channel, low, high = self._rows[index]
        w = max(self.winfo_width(), 100)
        x0, x1 = 10, w - 10
        ratio = max(0.0, min(1.0, (x - x0) / max(x1 - x0, 1)))
        value = int(round(low + (high - low) * ratio))
        value = max(low, min(high, value))
        if value == self.values.get(channel, 0):
            return
        self.values[channel] = value
        self._draw()
        self._emit()

    def _emit(self):
        self.window._on_hsl_changed(self.key, dict(self.values))


class ColorStudioWindow(tk.Toplevel):
    def __init__(self, app, source: Path, initial_grade: dict | None = None,
                 on_commit=None, initial_at: float | None = None):
        super().__init__(app.root)
        self.app = app
        self.source = Path(source)
        self._on_commit = on_commit
        self._lang = "en" if getattr(app, "lang", "ru") == "en" else "ru"
        self._closed = False
        self._syncing = False
        self._wb_pick = False
        self._drag_split = False
        self._split = 0.52
        self._raw_disp: Image.Image | None = None
        self._graded_disp: Image.Image | None = None
        self._raw_tmp: Image.Image | None = None
        self._preview_photo = None
        self._scope_photo = None
        self._render_job = None
        self._render_running = False
        self._render_token = 0
        self._pending_render = False
        self._raw_ready_at: float | None = None
        self._result_queue: queue.Queue = queue.Queue()
        self._auto_queue: queue.Queue = queue.Queue()
        self._auto_analysis: dict | None = None
        self._auto_reference_paths: list[Path] = []
        self._auto_studio_refs: list[Path] = []
        self._auto_reference_analysis: dict | None = None
        self._auto_person_analysis: dict | None = None
        self._auto_studio_analysis: dict | None = None
        self._auto_local_plan: dict | None = None
        self._auto_local_error = ""
        self._auto_reference_mode = False
        self._auto_local_mode = False
        self._auto_profile = "auto"
        self._auto_strength = 100
        self._auto_running = False
        self._auto_token = 0
        self._poll_job = None
        self._temp_dir = Path(tempfile.mkdtemp(prefix="krasivo-colorgrade-"))
        self._auto_dir = self._temp_dir / "auto-frames"
        self._auto_dir.mkdir(parents=True, exist_ok=True)
        self._raw_path = self._temp_dir / "raw.png"
        self._graded_path = self._temp_dir / "graded.png"
        self._person_graded_path = self._temp_dir / "person-graded.png"
        self._person_alpha_path = self._temp_dir / "person-alpha.png"
        self._person_alpha_at: float | None = None
        self._info = {}
        self._profile_short = ""
        self._profile_warning = ""
        self._duration = 0.0
        self._fps = 25.0
        try:
            self._info = vcore.probe_video(self.source)
            self._duration = max(0.0, float(self._info.get("duration") or 0.0))
            self._fps = float(self._info.get("fps") or 25.0)
        except Exception:                              # noqa: BLE001
            self._duration = 0.0
        self._inspect_profile()
        if initial_at is None:
            try:
                initial_at = float(getattr(app, "_preview_at", 0.0) or 0.0)
            except (TypeError, ValueError):
                initial_at = 0.0
        try:
            initial_at = float(initial_at or 0.0)
        except (TypeError, ValueError):
            initial_at = 0.0
        if self._duration > 0:
            self._at = max(0.0, min(initial_at, max(0.0, self._duration - 0.05)))
        else:
            self._at = 0.0
        base_grade = app._capture_current_grade() if initial_grade is None else initial_grade
        self.grade = _clone_grade(base_grade)
        self._original_grade = _clone_grade(self.grade)
        self._history = [_clone_grade(self.grade)]
        self._strength_history = [self._auto_strength]
        self._hist_index = 0
        self.title(self._t("Цветокоррекция — KeyFlows", "Color grading — KeyFlows"))
        self.configure(bg=BG)
        self.geometry("1720x960")
        self.resizable(False, False)
        self._center_window()
        self._font_title = ("Segoe UI", 14, "bold")
        self._font_sub = ("Segoe UI", 9)
        self._build()
        self._bind_shortcuts()
        self._sync_all()
        self._update_history_buttons()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.transient(app.root)
        self.after(40, self._take_grab)
        self._poll_job = self.after(25, self._poll_results)
        self._schedule_render(0)

    def _inspect_profile(self):
        """Не выдавать HDR/10-бит/LOG за обычный SDR: показываем честную рамку."""
        try:
            data = video_details.probe_all(self.source)
            streams = data.get("video") or []
            if not streams:
                return
            stream = streams[0]
            pixels = video_details.pixel_info(stream)
            hdr = video_details.hdr_info(stream, data.get("frame_side_data") or [])
            bits = int(pixels.get("bits") or 8)
            label = str(hdr.get("label") or "SDR")
            transfer = str(hdr.get("transfer") or "").lower()
            primaries = str(hdr.get("primaries") or "").lower()
            space = str(hdr.get("space") or "").lower()
            unusual = (bits > 8 or label != "SDR"
                       or ("log" in transfer)
                       or (transfer and transfer not in (
                           "bt709", "bt601", "smpte170m", "smpte240m",
                           "smpte2084", "arib-std-b67", "bt2020-10", "bt2020-12"))
                       or (primaries and primaries not in (
                           "bt709", "bt470m", "bt470bg", "smpte170m", "smpte240m",
                           "bt2020", "smpte432"))
                       or (space and space not in (
                           "bt709", "fcc", "bt470bg", "smpte170m", "smpte240m",
                           "bt2020nc", "bt2020c", "rgb")))
            if not unusual:
                return
            self._profile_short = f"{label} · {bits} бит"
            self._profile_warning = self._t(
                f"Источник: {label}, {bits} бит. Окно и итоговый файл работают в SDR/8-битном H.264 — "
                "для HDR, 10-бит и LOG точная цветопередача не гарантируется.",
                f"Source: {label}, {bits}-bit. The window and output file use SDR/8-bit H.264 — "
                "exact color reproduction is not guaranteed for HDR, 10-bit or LOG.")
        except Exception:                              # noqa: BLE001
            pass

    def retranslate(self) -> None:
        """Язык сменился при открытом окне: переоткрыть его с той же правкой."""
        if self._closed:
            return
        grade = _clone_grade(self.grade)
        original = _clone_grade(self._original_grade)
        history = [_clone_grade(item) for item in self._history]
        index = self._hist_index
        at = self._at
        on_commit = self._on_commit
        strength_history = list(getattr(self, "_strength_history", []))
        auto_strength = getattr(self, "_auto_strength", 100)
        source = self.source
        app = self.app
        self._close(cleanup=True)
        new = ColorStudioWindow(app, source, initial_grade=grade,
                                on_commit=on_commit, initial_at=at)
        new._original_grade = original
        new._history = history or [grade]
        new._hist_index = min(max(0, index), len(new._history) - 1)
        new._strength_history = strength_history or [auto_strength]
        new._auto_strength = auto_strength
        new._update_history_buttons()
        app.color_studio_win = new

    def _t(self, ru: str, en: str) -> str:
        return en if self._lang == "en" else ru

    # ------------------------------------------------------------------ окно
    def _center_window(self):
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = 1720, 960
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 12)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _take_grab(self):
        if self._closed:
            return
        try:
            self.lift()
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass

    def _bind_shortcuts(self):
        # Ctrl+Z отменяет последний шаг (включая авто/эталон), Ctrl+Y
        # повторяет. Регистр клавиши не дублируем: для повтора есть Ctrl+Y.
        self.bind("<Control-z>", lambda _e: self._undo())
        self.bind("<Control-y>", lambda _e: self._redo())
        self.bind("<Escape>", lambda _e: self._cancel())

    def _build(self):
        # ── шапка ──────────────────────────────────────────────────
        header = tk.Frame(self, bg=BG_TOP, height=64)
        header.pack(fill="x")
        header.pack_propagate(False)
        logo = tk.Label(header, text="KF", bg=ACCENT, fg="#14171c",
                        font=("Segoe UI", 15, "bold"), width=3, height=1)
        logo.pack(side="left", padx=(14, 10), pady=10)
        titles = tk.Frame(header, bg=BG_TOP)
        titles.pack(side="left", pady=8)
        tk.Label(titles, text=self._t("Цветокоррекция", "Color grading"), bg=BG_TOP, fg=TEXT,
                 font=self._font_title).pack(anchor="w")
        tk.Label(titles, text=self._t("KeyFlows  ·  глобальная правка всего ролика",
                                      "KeyFlows  ·  global grade for the whole clip"),
                 bg=BG_TOP, fg=MUTED, font=self._font_sub).pack(anchor="w")
        file_title = self.source.name + (("  ·  " + self._profile_short)
                                         if self._profile_short else "")
        self.file_label = tk.Label(header, text=file_title, bg="#131922",
                                   fg="#b8c4d2", font=("Segoe UI", 9),
                                   padx=14, pady=7)
        self.file_label.pack(side="left", padx=(22, 0))
        _Button(header, self._t("Готово", "Done"), self._done, primary=True).pack(
            side="right", padx=(8, 14), pady=11)
        _Button(header, self._t("Отмена", "Cancel"), self._cancel).pack(side="right", padx=8, pady=11)
        _Button(header, self._t("Сброс", "Reset"), self._reset_grade).pack(side="right", padx=8, pady=11)
        self.btn_presets = tk.Menubutton(
            header, text=self._t("Пресеты ▾", "Presets ▾"), relief="flat", bd=0, bg="#202833", fg=TEXT,
            activebackground="#2a3440", activeforeground=TEXT,
            font=("Segoe UI", 10, "bold"), padx=12, pady=7, cursor="hand2",
            highlightthickness=0)
        self.presets_menu = tk.Menu(
            self.btn_presets, tearoff=False, bg="#1b222c", fg=TEXT,
            activebackground=ACCENT, activeforeground="#17130e",
            font=("Segoe UI", 9), bd=0)
        self.btn_presets.configure(menu=self.presets_menu)
        self.btn_presets.pack(side="right", padx=8, pady=11)
        self._refresh_presets_menu()

        # ── тело ───────────────────────────────────────────────────
        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=14, pady=(6, 2))
        main.grid_columnconfigure(0, weight=1)
        main.grid_columnconfigure(1, minsize=260)
        main.grid_columnconfigure(2, minsize=420)
        main.grid_rowconfigure(0, weight=1)

        left = tk.Frame(main, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        quick = tk.Frame(main, bg=PANEL, highlightbackground=BORDER,
                         highlightthickness=1, width=260)
        quick.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        quick.pack_propagate(False)
        scope = tk.Frame(main, bg=PANEL, width=420)
        scope.grid(row=0, column=2, sticky="nsew")
        scope.pack_propagate(False)

        # ── предпросмотр ───────────────────────────────────────────
        preview_card = tk.Frame(left, bg=PANEL, highlightbackground=BORDER,
                                highlightthickness=1)
        preview_card.pack(fill="x")
        phead = tk.Frame(preview_card, bg=PANEL)
        phead.pack(fill="x", padx=10, pady=(5, 2))
        tk.Label(phead, text=self._t("ПРОСМОТР", "VIEW"), bg=PANEL, fg="#9fb0c4",
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        self.time_label = tk.Label(phead, text="", bg=PANEL, fg=MUTED,
                                   font=("Segoe UI", 8))
        self.time_label.pack(side="right")
        self.timeline = TimelineBar(phead, self._on_timeline)
        self.timeline.pack(side="left", fill="x", expand=True, padx=(18, 12))
        self.timeline.set_range(self._duration)
        self.timeline.set_value(self._at)
        self.canvas = tk.Canvas(preview_card, width=PREVIEW_W, height=PREVIEW_H,
                                bg="#0b1017", highlightthickness=0, bd=0)
        self.canvas.pack(padx=8, pady=(0, 7))
        self.canvas.bind("<Button-1>", self._preview_press)
        self.canvas.bind("<B1-Motion>", self._preview_drag)
        self.canvas.bind("<ButtonRelease-1>", self._preview_release)
        self.canvas.create_text(PREVIEW_W / 2, PREVIEW_H / 2,
                                text=self._t("готовлю кадр…", "preparing frame…"), fill=MUTED,
                                font=("Segoe UI", 10))

        # ── инструменты под просмотром ─────────────────────────────
        tools = tk.Frame(left, bg=PANEL, highlightbackground=BORDER,
                         highlightthickness=1)
        tools.pack(fill="both", expand=True, pady=(10, 0))
        bar = tk.Frame(tools, bg=PANEL)
        bar.pack(fill="x", padx=10, pady=(5, 3))
        self.tab_wheels = _TabButton(bar, self._t("КОЛЁСА", "WHEELS"),
                                     lambda: self._set_tab("wheels"))
        self.tab_wheels.pack(side="left")
        self.tab_curves = _TabButton(bar, self._t("КРИВЫЕ", "CURVES"),
                                     lambda: self._set_tab("curves"))
        self.tab_curves.pack(side="left")
        self.tab_hsl = _TabButton(bar, "HSL", lambda: self._set_tab("hsl"))
        self.tab_hsl.pack(side="left")
        self.tab_auto = _TabButton(bar, self._t("АВТО", "AUTO"),
                                   lambda: self._set_tab("auto"))
        self.tab_auto.pack(side="left")
        self.btn_redo = _Button(bar, self._t("Повторить", "Redo"), self._redo, small=True)
        self.btn_redo.pack(side="right", padx=(4, 0))
        self.btn_undo = _Button(bar, self._t("Отменить", "Undo"), self._undo, small=True)
        self.btn_undo.pack(side="right", padx=(4, 0))
        self.hint = tk.Label(bar, text="", bg=PANEL, fg=DIM,
                             font=("Segoe UI", 8))
        self.hint.pack(side="left", padx=(16, 0))
        self.content = tk.Frame(tools, bg=PANEL)
        self.content.pack(fill="both", expand=True, padx=8, pady=(0, 7))
        self.wheels_frame = tk.Frame(self.content, bg=PANEL)
        self.curves_frame = tk.Frame(self.content, bg=PANEL)
        self.hsl_frame = tk.Frame(self.content, bg=PANEL)
        self.auto_frame = tk.Frame(self.content, bg=PANEL)
        self.wheel_widgets: dict[str, WheelWidget] = {}
        for index, key in enumerate(cstudio.WHEEL_KEYS):
            widget = WheelWidget(self.wheels_frame, self, key)
            widget.grid(row=0, column=index, sticky="nsew",
                        padx=(0 if index == 0 else 4, 0 if index == 3 else 4))
            self.wheels_frame.grid_columnconfigure(index, weight=1, uniform="wheel")
            self.wheel_widgets[key] = widget
        self.wheels_frame.grid_rowconfigure(0, weight=1)
        self.curve_widgets: dict[str, CurveWidget] = {}
        for index, key in enumerate(cstudio.CURVE_KEYS):
            widget = CurveWidget(self.curves_frame, self, key)
            widget.grid(row=0, column=index, sticky="nsew", padx=(0, 6 if index < 3 else 0))
            self.curves_frame.grid_columnconfigure(index, weight=3 if key == "master" else 2,
                                                   uniform="curve")
            self.curve_widgets[key] = widget
        self.curves_frame.grid_rowconfigure(0, weight=1)
        self.hsl_widgets: dict[str, HslRangeWidget] = {}
        for index, key in enumerate(cstudio.HSL_KEYS):
            row, col = divmod(index, 3)
            widget = HslRangeWidget(self.hsl_frame, self, key)
            widget.grid(row=row, column=col, sticky="nsew",
                        padx=(0 if col == 0 else 4, 0 if col == 2 else 4),
                        pady=(0 if row == 0 else 4, 0 if row == 1 else 4))
            self.hsl_frame.grid_rowconfigure(row, weight=1, uniform="hslrow")
            self.hsl_frame.grid_columnconfigure(col, weight=1, uniform="hslcol")
            self.hsl_widgets[key] = widget
        self.wheels_frame.pack(fill="both", expand=True)
        self._build_auto_panel(self.auto_frame)
        self._tab = "wheels"
        self._set_tab("wheels", focus_preview=False)

        # ── быстрые настройки ─────────────────────────────────────
        self._build_quick_panel(quick)

        # ── scopes ────────────────────────────────────────────────
        self.scope_label = tk.Label(scope, bg=PANEL, bd=0, highlightthickness=0)
        self.scope_label.pack(anchor="n", pady=(1, 0))

        # ── строка состояния ─────────────────────────────────────
        self.status_label = tk.Label(
            self, text=self._t(
                "Цветокоррекция применяется ко всему ролику. Оригинал не изменяется.",
                "Color grading applies to the whole clip. The original is never modified."),
            bg=BG, fg=MUTED, font=("Segoe UI", 8), anchor="w")
        self.status_label.pack(fill="x", padx=16, pady=(1, 4))

    def _build_quick_panel(self, parent):
        tk.Label(parent, text=self._t("ОСНОВНОЕ", "PRIMARY"), bg=PANEL, fg="#9fb0c4",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=14, pady=(10, 0))
        tk.Label(parent, text=self._t("быстрые поправки", "quick corrections"), bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(anchor="w", padx=14, pady=(0, 3))
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=14, pady=(0, 3))
        self.param_sliders: dict[str, ParamSlider] = {}
        sections = (
            (self._t("ЦВЕТ", "COLOR"), ("temperature", "tint", "saturation")),
            (self._t("СВЕТ", "LIGHT"), ("brightness", "contrast")),
            (self._t("ТОНАЛЬНЫЕ ДИАПАЗОНЫ", "TONAL RANGES"),
             ("highlights", "shadows", "whites", "blacks")),
            (self._t("КАНАЛЫ", "CHANNELS"), ("red", "green", "blue")),
        )
        for title, keys in sections:
            tk.Label(parent, text=title, bg=PANEL, fg=ACCENT_HOVER,
                     font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=14,
                                                         pady=(3, 0))
            for key in keys:
                label = (ENHANCE_LABELS_EN.get(key, key) if self._lang == "en"
                         else cgrade.ENHANCE_TITLES[key])
                widget = ParamSlider(parent, key, label,
                                     self.grade["enhance"].get(key, 0),
                                     self._on_param_changed, self._commit_history)
                widget.pack(fill="x", padx=8, pady=(0, 1))
                self.param_sliders[key] = widget
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=14, pady=(4, 3))
        tk.Label(parent, text=self._t("БАЛАНС БЕЛОГО", "WHITE BALANCE"), bg=PANEL, fg=ACCENT_HOVER,
                 font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=14)
        wb_row = tk.Frame(parent, bg=PANEL)
        wb_row.pack(fill="x", padx=12, pady=(3, 0))
        self.btn_wb = tk.Button(
            wb_row, text=self._t("Пипетка: выбрать точку", "Eyedropper: pick a point"),
            command=self._toggle_wb_pick,
            relief="flat", bd=0, bg="#222b36", fg=ACCENT_HOVER,
            activebackground=ACCENT, activeforeground="#16181c",
            font=("Segoe UI", 8, "bold"), padx=6, pady=5, cursor="hand2")
        self.btn_wb.pack(side="left", fill="x", expand=True)
        self.btn_wb_reset = tk.Button(
            wb_row, text=self._t("Убрать", "Clear"), command=self._reset_wb, relief="flat", bd=0,
            bg=PANEL, fg=MUTED, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=5, pady=5, cursor="hand2")
        self.btn_wb_reset.pack(side="left", padx=(4, 0))
        self.lbl_wb_state = tk.Label(parent, text=self._t("нейтрально", "neutral"), bg=PANEL, fg=MUTED,
                                     font=("Segoe UI", 8), anchor="w")
        self.lbl_wb_state.pack(anchor="w", padx=14, pady=(2, 3))
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=14, pady=(3, 4))
        tk.Label(
            parent, text=(self._t(
                "Тяните шторку в кадре — сравните «до» и «после».\n"
                "Колесо: тянуть мышью, двойной щелчок — нейтраль.\n"
                "Кривая: клик — точка, ПКМ — удалить.",
                "Drag the curtain in the frame to compare before/after.\n"
                "Wheel: drag with mouse, double-click resets.\n"
                "Curve: click adds a point, right-click removes.")),
            bg=PANEL, fg=DIM, font=("Segoe UI", 8), justify="left", wraplength=232,
            anchor="w").pack(anchor="w", padx=14, pady=(0, 4))

    # ------------------------------------------------------------------ авто
    def _build_auto_panel(self, parent):
        top = tk.Frame(parent, bg=PANEL)
        top.pack(fill="x", padx=6, pady=(4, 0))
        tk.Label(top, text=self._t("ПРОФИЛЬ", "PROFILE"), bg=PANEL, fg="#9fb0c4",
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        self._auto_profile_var = tk.StringVar(
            value=caut.profile_title(self._auto_profile, self._lang))
        self.btn_auto_profile = tk.Menubutton(
            top, textvariable=self._auto_profile_var, relief="flat", bd=0,
            bg="#202833", fg=TEXT, activebackground="#2a3440", activeforeground=TEXT,
            font=("Segoe UI", 9, "bold"), padx=10, pady=5, cursor="hand2",
            highlightthickness=0)
        self.auto_profile_menu = tk.Menu(
            self.btn_auto_profile, tearoff=False, bg="#1b222c", fg=TEXT,
            activebackground=ACCENT, activeforeground="#17130e",
            font=("Segoe UI", 9), bd=0)
        self.btn_auto_profile.configure(menu=self.auto_profile_menu)
        self.btn_auto_profile.pack(side="left", padx=(8, 0))
        self._refresh_auto_profile_menu()
        self.btn_auto = _Button(
            top, self._t("Анализ и авто", "Analyse and auto-grade"),
            self._run_auto_analysis, primary=True, small=True)
        self.btn_auto.pack(side="left", padx=(10, 0))
        self.auto_busy = tk.Label(top, text="", bg=PANEL, fg=ACCENT_HOVER,
                                  font=("Segoe UI", 8))
        self.auto_busy.pack(side="left", padx=(10, 0))

        ref_row = tk.Frame(parent, bg=PANEL)
        ref_row.pack(fill="x", padx=6, pady=(5, 0))
        tk.Label(ref_row, text=self._t("ЭТАЛОН", "REFERENCE"), bg=PANEL,
                 fg="#9fb0c4", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.btn_auto_reference = _Button(
            ref_row, self._t("Портрет / кожа…", "Portrait / skin…"),
            self._choose_auto_reference, small=True)
        self.btn_auto_reference.pack(side="left", padx=(8, 0))
        self.auto_ref_label = tk.Label(
            ref_row, text="", bg=PANEL, fg=ACCENT_HOVER, font=("Segoe UI", 8))
        self.auto_ref_label.pack(side="left", padx=(6, 0))
        self.btn_auto_studio = _Button(
            ref_row, self._t("Студия / фон…", "Studio / background…"),
            self._choose_auto_studio, small=True)
        self.btn_auto_studio.pack(side="left", padx=(12, 0))
        self.auto_studio_label = tk.Label(
            ref_row, text="", bg=PANEL, fg=ACCENT_HOVER, font=("Segoe UI", 8))
        self.auto_studio_label.pack(side="left", padx=(6, 0))
        self.btn_auto_ref_clear = _Button(
            ref_row, self._t("Убрать", "Clear"), self._clear_auto_reference,
            small=True)
        self._update_auto_ref_controls()

        strength_row = tk.Frame(parent, bg=PANEL)
        strength_row.pack(fill="x", padx=6, pady=(4, 0))
        tk.Label(strength_row, text=self._t("СИЛА АВТОКОРРЕКЦИИ",
                                            "AUTO STRENGTH"),
                 bg=PANEL, fg="#9fb0c4",
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        self.auto_strength_label = tk.Label(
            strength_row, text=f"{self._auto_strength} %", width=5, anchor="e",
            bg=PANEL, fg=ACCENT_HOVER, font=("Segoe UI", 9, "bold"))
        self.auto_strength_label.pack(side="right", padx=(0, 8))
        self.auto_scale = AutoStrengthSlider(
            strength_row, self._auto_strength,
            on_change=self._on_auto_strength_change,
            on_commit=self._commit_history)
        self.auto_scale.pack(side="left", fill="x", expand=True,
                             padx=(10, 4), pady=(2, 0))
        self.auto_scale.set(self._auto_strength)
        self.auto_summary = tk.Label(
            parent,
            text=self._t(
                "Нажмите «Анализ и авто»: программа посмотрит несколько кадров "
                "ролика, подберёт свет и цвет и предложит готовую коррекцию. "
                "Это безопасная стартовая точка — сила и профиль меняются, "
                "после применения всё можно править руками.",
                "Press “Analyse and auto-grade”: KeyFlows samples several frames, "
                "balances light and colour and proposes a grade. This is a safe "
                "starting point — strength and profile are adjustable, and after "
                "applying you can refine everything manually."),
            bg=PANEL, fg=MUTED, font=("Segoe UI", 8), justify="left", anchor="nw",
            wraplength=900)
        self.auto_summary.pack(fill="both", expand=True, padx=6, pady=(6, 0))

    def _refresh_auto_profile_menu(self):
        menu = self.auto_profile_menu
        menu.delete(0, "end")
        has_refs = bool(getattr(self, "_auto_reference_paths", None)
                        or getattr(self, "_auto_studio_refs", None))
        if has_refs:
            menu.add_command(
                label=caut.profile_title("reference", self._lang),
                command=self._select_reference_mode)
            menu.add_separator()
        for key in caut.PROFILE_ORDER:
            menu.add_command(
                label=caut.profile_title(key, self._lang),
                command=lambda name=key: self._select_auto_profile(name))
        if has_refs:
            menu.add_separator()
            menu.add_command(
                label=self._t("Убрать эталон", "Clear reference"),
                command=self._clear_auto_reference)

    def _update_auto_ref_controls(self):
        if not hasattr(self, "auto_ref_label"):
            return
        person_paths = list(getattr(self, "_auto_reference_paths", []))
        studio_paths = list(getattr(self, "_auto_studio_refs", []))

        def names(paths):
            text = ", ".join(path.name for path in paths[:2])
            if len(paths) > 2:
                text += f" +{len(paths) - 2}"
            return text

        try:
            self.auto_ref_label.configure(
                text=names(person_paths) if person_paths else self._t(
                    "не выбран", "not selected"),
                fg=ACCENT_HOVER if person_paths else MUTED)
            if studio_paths:
                studio_text = names(studio_paths)
                studio_colour = ACCENT_HOVER
            elif person_paths:
                studio_text = self._t("как портрет", "same as portrait")
                studio_colour = MUTED
            else:
                studio_text = self._t("не выбран", "not selected")
                studio_colour = MUTED
            self.auto_studio_label.configure(text=studio_text, fg=studio_colour)
            if person_paths or studio_paths:
                if not self.btn_auto_ref_clear.winfo_manager():
                    self.btn_auto_ref_clear.pack(side="left", padx=(4, 0))
            else:
                if self.btn_auto_ref_clear.winfo_manager():
                    self.btn_auto_ref_clear.pack_forget()
        except tk.TclError:
            pass

    def _select_reference_mode(self):
        if not (self._auto_reference_paths or self._auto_studio_refs):
            return
        self._auto_reference_mode = True
        self._auto_profile_var.set(caut.profile_title("reference", self._lang))
        if (self._auto_analysis is not None
                and (self._auto_local_plan is not None
                     or self._auto_reference_analysis is not None)):
            self._apply_auto_grade(commit=True)
            self._show_status(self._t(
                f"Коррекция по эталону, сила {self._auto_strength} %. "
                "Можно доработать руками.",
                f"Reference match, strength {self._auto_strength} %. "
                "You can refine it manually."), GREEN)
        else:
            self._show_status(self._t(
                "Эталон выбран. Нажмите «Анализ и авто».",
                "Reference selected. Press “Analyse and auto-grade”."),
                ACCENT_HOVER)

    def _choose_auto_reference(self):
        if self._closed or self._auto_running:
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title=self._t("Выберите фото диктора/портрет: кожа и свет лица",
                          "Choose a presenter portrait: skin and face light"),
            filetypes=[
                (self._t("Изображения", "Images"),
                 "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"),
                (self._t("Все файлы", "All files"), "*.*"),
            ])
        if not paths:
            return
        self._set_auto_reference_paths([Path(path) for path in paths])

    def _set_auto_reference_paths(self, paths):
        if self._closed or self._auto_running:
            return
        files = [Path(path) for path in paths if Path(path).is_file()]
        if not files:
            self._show_status(self._t("Файл эталона не найден.",
                                      "Reference file not found."), RED)
            return
        self._auto_reference_paths = files
        self._auto_reference_analysis = None
        self._auto_person_analysis = None
        self._auto_local_plan = None
        self._auto_local_error = ""
        self._auto_reference_mode = True
        self._auto_profile_var.set(caut.profile_title("reference", self._lang))
        self._refresh_auto_profile_menu()
        self._update_auto_ref_controls()
        self._show_status(self._t(
            "Эталон человека выбран. Сравниваю кожу, человека и фон…",
            "Presenter reference selected. Comparing skin, person and background…"),
            ACCENT_HOVER)
        self._run_auto_analysis()

    def _choose_auto_studio(self):
        if self._closed or self._auto_running:
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title=self._t("Выберите фото студии/фона",
                          "Choose a studio/background reference"),
            filetypes=[
                (self._t("Изображения", "Images"),
                 "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"),
                (self._t("Все файлы", "All files"), "*.*"),
            ])
        if paths:
            self._set_auto_studio_paths([Path(path) for path in paths])

    def _set_auto_studio_paths(self, paths):
        if self._closed or self._auto_running:
            return
        files = [Path(path) for path in paths if Path(path).is_file()]
        if not files:
            self._show_status(self._t("Файл эталона не найден.",
                                      "Reference file not found."), RED)
            return
        self._auto_studio_refs = files
        self._auto_reference_analysis = None
        self._auto_studio_analysis = None
        self._auto_local_plan = None
        self._auto_local_error = ""
        self._auto_reference_mode = True
        self._auto_profile_var.set(caut.profile_title("reference", self._lang))
        self._refresh_auto_profile_menu()
        self._update_auto_ref_controls()
        self._show_status(self._t(
            "Эталон студии/фона выбран. Сравниваю фон, человека и кожу…",
            "Studio/background reference selected. Comparing background, person and skin…"),
            ACCENT_HOVER)
        self._run_auto_analysis()

    def _clear_auto_reference(self):
        if self._auto_running:
            self._show_status(self._t(
                "Идёт анализ — дождитесь его окончания.",
                "Analysis is running — wait for it to finish."), ORANGE)
            return
        self._auto_reference_paths = []
        self._auto_studio_refs = []
        self._auto_reference_analysis = None
        self._auto_person_analysis = None
        self._auto_studio_analysis = None
        self._auto_local_plan = None
        self._auto_local_error = ""
        self._auto_reference_mode = False
        self._auto_local_mode = False
        self._auto_profile = "auto"
        self._auto_profile_var.set(caut.profile_title("auto", self._lang))
        self._refresh_auto_profile_menu()
        self._update_auto_ref_controls()
        if self._auto_analysis is not None:
            self._apply_auto_grade(commit=True)
        else:
            self._show_auto_summary()
        self._show_status(self._t(
            "Эталон убран — доступны обычные профили.",
            "Reference cleared — normal profiles are available."), MUTED)

    def _select_auto_profile(self, key: str):
        if key not in caut.PROFILE_ORDER:
            return
        self._auto_reference_mode = False
        self._auto_local_mode = False
        self._auto_profile = key
        self._auto_profile_var.set(caut.profile_title(key, self._lang))
        if self._auto_analysis is None:
            self._show_status(self._t(
                "Профиль выбран. Нажмите «Анализ и авто», чтобы применить его.",
                "Profile selected. Press “Analyse and auto-grade” to apply it."),
                ACCENT_HOVER)
            return
        self._apply_auto_grade(commit=True)
        self._show_status(self._t(
            f"Автокоррекция: {caut.profile_title(key, self._lang)}, "
            f"сила {self._auto_strength} %. Дальше можно править руками.",
            f"Auto-grade: {caut.profile_title(key, self._lang)}, "
            f"strength {self._auto_strength} %. You can refine it manually."),
            GREEN)

    def _on_auto_strength_change(self, value):
        try:
            self._auto_strength = max(0, min(100, int(round(float(value)))))
        except (TypeError, ValueError, tk.TclError):
            self._auto_strength = 100
        if hasattr(self, "auto_scale") and hasattr(self.auto_scale, "get"):
            try:
                if self.auto_scale.get() != self._auto_strength:
                    self.auto_scale.set(self._auto_strength)
            except (TypeError, tk.TclError):
                pass
        if hasattr(self, "auto_strength_label"):
            try:
                self.auto_strength_label.configure(text=f"{self._auto_strength} %")
            except tk.TclError:
                pass
        if self._auto_analysis is not None and not self._syncing:
            self._apply_auto_grade(commit=False)

    def _show_strength_state(self):
        """Показать силу в ползунке, числе и разборе (после отмены/повтора)."""
        if hasattr(self, "auto_scale"):
            try:
                self.auto_scale.set(self._auto_strength)
            except tk.TclError:
                pass
        if hasattr(self, "auto_strength_label"):
            try:
                self.auto_strength_label.configure(
                    text=f"{self._auto_strength} %")
            except tk.TclError:
                pass
        self._show_auto_summary()

    def _auto_summary_text(self) -> str:
        if self._auto_analysis is None:
            return ""
        if (self._auto_reference_mode and self._auto_local_mode
                and self._auto_local_plan is not None):
            lines = list(cperson.describe(self._auto_local_plan, self._lang))
            key = "reference"
            if self._lang == "en":
                lines.append(
                    "Local render is slower: the person mask is built frame by "
                    "frame. Cuts and the background mask are not supported yet.")
            else:
                lines.append(
                    "Локальный рендер дольше: маска человека считается по кадрам. "
                    "Обрезка и маска фона пока не поддерживаются.")
        elif (self._auto_reference_mode
                and self._auto_reference_analysis is not None):
            lines = list(caut.describe_reference(
                self._auto_analysis, self._auto_reference_analysis, self._lang))
            key = "reference"
        else:
            lines = list(caut.describe(self._auto_analysis, self._lang))
            key = caut.resolve_profile(self._auto_analysis, self._auto_profile)
        if (self._auto_reference_mode and not self._auto_local_mode
                and self._auto_local_error):
            if self._lang == "en":
                lines.append("Local person-priority match: "
                             + self._auto_local_error)
            else:
                lines.append("Локальная коррекция недоступна: "
                             + self._auto_local_error)
        if self._lang == "en":
            lines.append(f"Selected: {caut.profile_title(key, 'en')} · "
                         f"strength {self._auto_strength} %.")
        else:
            lines.append(f"Выбрано: {caut.profile_title(key, 'ru')} · "
                         f"сила {self._auto_strength} %.")
        return "\n".join(lines)

    def _show_auto_summary(self):
        if not hasattr(self, "auto_summary"):
            return
        try:
            self.auto_summary.configure(
                text=self._auto_summary_text() or self._t(
                    "Анализ не запущен.", "Analysis has not been run."),
                fg=TEXT if self._auto_analysis is not None else MUTED)
        except tk.TclError:
            pass

    def _run_auto_analysis(self):
        if self._closed or self._auto_running:
            return
        self._auto_running = True
        self._auto_token += 1
        token = self._auto_token
        refs = list(self._auto_reference_paths)
        studio_refs = list(self._auto_studio_refs)
        use_reference = bool(self._auto_reference_mode and (refs or studio_refs))
        if use_reference:
            self._auto_profile_var.set(caut.profile_title("reference", self._lang))
        else:
            self._auto_reference_mode = False
            self._auto_profile = "auto"
            self._auto_profile_var.set(caut.profile_title("auto", self._lang))
        try:
            self.btn_auto.configure(state="disabled")
            self.btn_auto_reference.configure(state="disabled")
            self.btn_auto_studio.configure(state="disabled")
            if self._auto_reference_paths or self._auto_studio_refs:
                self.btn_auto_ref_clear.configure(state="disabled")
            self.auto_busy.configure(text=self._t("анализирую кадры…",
                                                  "analysing frames…"))
            self.auto_summary.configure(
                text=self._t(
                    "Смотрю несколько кадров по всему ролику: свет, тени, "
                    "пересветы, баланс белого, кожу и насыщенность…",
                    "Sampling frames across the clip: light, shadows, clipping, "
                    "white balance, skin tones and saturation…"),
                fg=ACCENT_HOVER)
        except tk.TclError:
            return
        threading.Thread(target=self._auto_worker,
                         args=(token, refs, studio_refs, use_reference),
                         daemon=True).start()

    def _auto_worker(self, token: int, refs, studio_refs, use_reference: bool):
        try:
            duration = max(0.0, float(self._duration or 0.0))
            count = 7 if duration >= 7.0 else max(1, int(math.ceil(duration)))
            if duration <= 0.05:
                times = [0.0]
            else:
                times = [duration * (index + 0.5) / count
                         for index in range(count)]
            folder = self._auto_dir
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob("sample-*.png"):
                try:
                    old.unlink()
                except OSError:
                    pass
            paths: list[Path] = []
            for index, at in enumerate(times):
                if self._closed:
                    return
                path = folder / f"sample-{index:02d}.png"
                if vcore.frame(self.source, path, at=at, filters="", width=480):
                    paths.append(path)
            if not paths:
                raise RuntimeError(self._t("не удалось прочитать ни одного кадра",
                                           "could not read any frame"))
            analysis = caut.analyze_files(paths)
            all_refs = list(refs) + [p for p in studio_refs if p not in refs]
            reference = caut.analyze_files(all_refs) if all_refs else None
            person_analysis = None
            studio_analysis = None
            local_plan = None
            local_error = ""
            if refs:
                try:
                    target_regions = cperson.analyze_files(paths, role="target")
                    person_analysis = cperson.analyze_files(refs, role="portrait")
                    if studio_refs:
                        studio_analysis = cperson.analyze_files(
                            studio_refs, role="studio")
                    local_plan = cperson.build_local_plan(
                        target_regions, person_analysis, studio_analysis)
                except Exception as exc:                   # noqa: BLE001
                    local_error = str(exc)
            elif studio_refs:
                try:
                    studio_analysis = cperson.analyze_files(
                        studio_refs, role="studio")
                except Exception as exc:                   # noqa: BLE001
                    local_error = str(exc)
                if not local_error:
                    local_error = self._t(
                        "для локального режима выберите эталон "
                        "«Портрет / кожа»",
                        "choose a “Portrait / skin” reference for local mode")
            self._auto_queue.put({"ok": True, "token": token,
                                  "analysis": analysis, "reference": reference,
                                  "use_reference": use_reference,
                                  "person_analysis": person_analysis,
                                  "studio_analysis": studio_analysis,
                                  "local_plan": local_plan,
                                  "local_error": local_error})
        except Exception as exc:                           # noqa: BLE001
            try:
                self._auto_queue.put({"ok": False, "token": token,
                                      "error": str(exc)})
            except Exception:                              # noqa: BLE001
                pass

    def _handle_auto_result(self, result: dict):
        if self._closed or result.get("token") != self._auto_token:
            return
        self._auto_running = False
        try:
            self.btn_auto.configure(state="normal")
            self.btn_auto_reference.configure(state="normal")
            self.btn_auto_studio.configure(state="normal")
            if self._auto_reference_paths or self._auto_studio_refs:
                self.btn_auto_ref_clear.configure(state="normal")
            self.auto_busy.configure(text="")
        except tk.TclError:
            return
        if not result.get("ok"):
            self._auto_analysis = None
            self.auto_summary.configure(
                text=self._t("Не удалось выполнить автоанализ: ",
                             "Automatic analysis failed: ")
                + str(result.get("error") or "")[-240:], fg=RED)
            self._show_status(self._t("Автоанализ не удался.",
                                      "Automatic analysis failed."), RED)
            return
        self._auto_analysis = result["analysis"]
        self._auto_reference_analysis = result.get("reference")
        self._auto_person_analysis = result.get("person_analysis")
        self._auto_studio_analysis = result.get("studio_analysis")
        self._auto_local_plan = result.get("local_plan")
        self._auto_local_error = str(result.get("local_error") or "")
        has_refs = bool(self._auto_reference_paths or self._auto_studio_refs)
        if (result.get("use_reference") and self._auto_local_plan is not None
                and self._auto_reference_paths):
            self._auto_reference_mode = True
            self._auto_local_mode = True
            self._auto_profile_var.set(caut.profile_title("reference", self._lang))
        elif (result.get("use_reference")
                and self._auto_reference_analysis is not None and has_refs):
            self._auto_reference_mode = True
            self._auto_local_mode = False
            self._auto_profile_var.set(caut.profile_title("reference", self._lang))
        else:
            self._auto_reference_mode = False
            self._auto_local_mode = False
            self._auto_profile = "auto"
            self._auto_profile_var.set(caut.profile_title("auto", self._lang))
        self._refresh_auto_profile_menu()
        self._update_auto_ref_controls()
        self._apply_auto_grade(commit=True)
        if self._auto_local_mode:
            self._show_status(self._t(
                "Подбор с приоритетом человека готов: кожа/человек и фон "
                "ведутся отдельно. Силу можно изменить, затем доработать руками.",
                "Person-priority reference match is ready: skin/person and "
                "background are graded separately. Adjust strength, then refine."),
                GREEN)
        elif self._auto_reference_mode:
            self._show_status(self._t(
                "Подбор по эталону готов: цвет и свет применены. Силу можно "
                "изменить, затем доработать руками.",
                "Reference match is ready: colour and light are applied. Adjust "
                "strength, then refine manually."), GREEN)
        else:
            self._show_status(self._t(
                "Автоанализ готов: коррекция применена. Силу и профиль можно "
                "изменить, затем доработать руками.",
                "Automatic analysis is ready: the grade is applied. Adjust strength "
                "or profile, then refine manually."), GREEN)

    def _apply_auto_grade(self, commit: bool = False):
        if self._auto_analysis is None:
            return
        if (self._auto_reference_mode and self._auto_local_mode
                and self._auto_local_plan is not None):
            grade = cperson.plan_grade(
                self._auto_local_plan, self._auto_strength)
        elif (self._auto_reference_mode
                and self._auto_reference_analysis is not None):
            grade = caut.build_reference_grade(
                self._auto_analysis, self._auto_reference_analysis,
                self._auto_strength)
        else:
            grade = caut.build_grade(self._auto_analysis, self._auto_profile,
                                     self._auto_strength)
        self.grade = _clone_grade(grade)
        self._sync_all()
        self._show_auto_summary()
        self._schedule_render()
        if commit:
            self._commit_history()

    # ------------------------------------------------------------------ язык
    def _show_status(self, text: str, colour=MUTED):
        if self._closed:
            return
        try:
            self.status_label.configure(text=text, fg=colour)
        except tk.TclError:
            pass

    def _set_tab(self, tab: str, focus_preview: bool = True):
        if self._closed:
            return
        self._tab = tab
        self.wheels_frame.pack_forget()
        self.curves_frame.pack_forget()
        self.hsl_frame.pack_forget()
        self.auto_frame.pack_forget()
        if tab == "wheels":
            self.wheels_frame.pack(fill="both", expand=True)
            self.hint.configure(text=self._t(
                "Колесо — тянуть · R/G/B — вводить · двойной щелчок — нейтраль",
                "Drag the wheel · type R/G/B · double-click to reset"))
        elif tab == "curves":
            self.curves_frame.pack(fill="both", expand=True)
            self.hint.configure(text=self._t("Клик — точка · ПКМ — удалить",
                                             "Click — point · right-click — remove"))
        elif tab == "hsl":
            self.hsl_frame.pack(fill="both", expand=True)
            self.hint.configure(text=self._t(
                "HSL: правка выбранных цветовых диапазонов",
                "HSL: adjust the selected colour ranges"))
        else:
            self.auto_frame.pack(fill="both", expand=True)
            self.hint.configure(text=self._t(
                "АВТО: анализ света и цвета → профиль → ручная доводка",
                "AUTO: analyse light and colour → profile → manual refinement"))
        self.tab_wheels.set_active(tab == "wheels")
        self.tab_curves.set_active(tab == "curves")
        self.tab_hsl.set_active(tab == "hsl")
        self.tab_auto.set_active(tab == "auto")

    def _update_time_labels(self):
        frame = int(round(self._at * self._fps)) + 1
        total = int(round(self._duration * self._fps))
        self.time_label.configure(
            text=self._t(
                f"кадр {frame} из {max(total, 1)}  ·  {_time_text(self._at)} / {_time_text(self._duration)}",
                f"frame {frame} of {max(total, 1)}  ·  {_time_text(self._at)} / {_time_text(self._duration)}"))
        self.file_label.configure(text=f"{self.source.name}  ·  {_time_text(self._at)}")

    def _hint(self, text: str, colour=ACCENT_HOVER):
        self._show_status(text, colour)

    # ------------------------------------------------------------------ состояние
    def _mirror_person(self, change) -> None:
        """Ручная правка после локального подбора действует на обе ступени.

        Иначе ползунок яркости менял бы только фон, а лицо оставалось бы
        прежним — это выглядело бы как поломка. Локальная разница между
        ветвями сохраняется, пока пользователь сам не тронет параметр.
        """
        person = self.grade.get("person")
        if not isinstance(person, dict):
            return
        try:
            change(person)
        except (KeyError, TypeError):
            pass

    def _sync_all(self):
        self._syncing = True
        try:
            for key, widget in self.param_sliders.items():
                widget.set_value(self.grade["enhance"].get(key, 0))
            for key, widget in self.wheel_widgets.items():
                widget.set_model(self.grade["studio"]["wheels"].get(key, {}))
            for key, widget in self.curve_widgets.items():
                widget.set_model(self.grade["studio"]["curves"].get(key))
            for key, widget in self.hsl_widgets.items():
                widget.set_model(self.grade["studio"].get("hsl", {}).get(key))
            self._refresh_wb()
            self._update_time_labels()
        finally:
            self._syncing = False

    def _on_param_changed(self, key: str, value: int):
        if self._syncing:
            return
        self.grade["enhance"][key] = max(-100, min(100, int(value)))
        self._mirror_person(
            lambda person: person["enhance"].__setitem__(
                key, max(-100, min(100, int(value)))))
        self._schedule_render()

    def _on_wheel_changed(self, key: str, values: dict):
        if self._syncing:
            return
        target = self.grade["studio"]["wheels"].setdefault(
            key, {"x": 0.0, "y": 0.0, "master": 0.0})
        target.update(values)
        self._mirror_person(
            lambda person: person["studio"]["wheels"].setdefault(
                key, {"x": 0.0, "y": 0.0, "master": 0.0}).update(values))
        self._schedule_render()

    def _on_curve_changed(self, key: str, points):
        if self._syncing:
            return
        self.grade["studio"]["curves"][key] = [[float(x), float(y)] for x, y in points]
        self._mirror_person(
            lambda person: person["studio"]["curves"].__setitem__(
                key, [[float(x), float(y)] for x, y in points]))
        self._schedule_render()

    def _on_hsl_changed(self, key: str, values: dict):
        if self._syncing:
            return
        target = self.grade["studio"]["hsl"].setdefault(
            key, {"hue": 0, "saturation": 0, "lightness": 0})
        target.update(values)
        self._mirror_person(
            lambda person: person["studio"]["hsl"].setdefault(
                key, {"hue": 0, "saturation": 0, "lightness": 0}).update(values))
        self._schedule_render()

    def _refresh_wb(self):
        self._syncing = True
        try:
            gains = self.grade.get("wb_gains")
            picking = self._wb_pick
            self.btn_wb.configure(
                text=(self._t("Кликните по кадру…", "Click the frame…") if picking
                      else self._t("Пипетка: выбрать точку", "Eyedropper: pick a point")),
                bg=ACCENT if picking else "#222b36",
                fg="#16181c" if picking else ACCENT_HOVER)
            self.btn_wb_reset.configure(state="normal" if gains else "disabled",
                                        fg=ACCENT_HOVER if gains else DIM)
            if picking:
                self.lbl_wb_state.configure(
                    text=self._t("кликните по серому или белому на кадре",
                                 "click a grey or white area in the frame"),
                    fg=ACCENT_HOVER)
            elif gains:
                self.lbl_wb_state.configure(
                    text=self._t(
                        f"по точке · множители {gains[0]:.2f} / {gains[1]:.2f} / {gains[2]:.2f}",
                        f"from point · gains {gains[0]:.2f} / {gains[1]:.2f} / {gains[2]:.2f}"),
                    fg=GREEN)
            else:
                self.lbl_wb_state.configure(text=self._t("нейтрально", "neutral"), fg=MUTED)
        finally:
            self._syncing = False

    def _toggle_wb_pick(self):
        if self._raw_disp is None:
            self._show_status(self._t(
                "Кадр ещё готовится — выберите точку после его появления.",
                "The frame is still being prepared — pick a point after it appears."), ACCENT)
            return
        self._wb_pick = not self._wb_pick
        self._refresh_wb()
        if self._wb_pick:
            self._show_status(self._t(
                "Баланс белого: кликните по нейтральному серому или белому участку кадра.",
                "White balance: click a neutral grey or white area in the frame."), ACCENT_HOVER)

    def _reset_wb(self):
        if not self.grade.get("wb_gains"):
            return
        self.grade["wb_gains"] = None
        self._mirror_person(lambda person: person.__setitem__("wb_gains", None))
        self._wb_pick = False
        self._refresh_wb()
        self._schedule_render()
        self._commit_history()
        self._show_status(self._t("Баланс белого по точке убран.",
                                  "Click white balance cleared."), TEXT)

    def _pick_white_balance_at(self, event):
        if self._raw_disp is None:
            return
        x = max(0, min(PREVIEW_W - 1, int(event.x)))
        y = max(0, min(PREVIEW_H - 1, int(event.y)))
        rgb = self._raw_disp.getpixel((x, y))
        gains = cgrade.white_balance_gains(rgb)
        self._wb_pick = False
        if gains is None:
            self._refresh_wb()
            self._show_status(self._t(
                "Точка слишком тёмная — выберите более светлый серый или белый участок.",
                "That point is too dark — choose a lighter grey or white area."), ORANGE)
            try:
                self.bell()
            except tk.TclError:
                pass
            return
        self.grade["wb_gains"] = gains
        self._mirror_person(lambda person: person.__setitem__("wb_gains", gains))
        self._refresh_wb()
        self._schedule_render()
        self._commit_history()
        self._show_status(
            self._t(
                f"Баланс белого по точке: R{rgb[0]} G{rgb[1]} B{rgb[2]}  ·  множители "
                f"{gains[0]:.2f} / {gains[1]:.2f} / {gains[2]:.2f}",
                f"White balance from point: R{rgb[0]} G{rgb[1]} B{rgb[2]}  ·  gains "
                f"{gains[0]:.2f} / {gains[1]:.2f} / {gains[2]:.2f}"), GREEN)

    # ------------------------------------------------------------------ история
    def _commit_history(self):
        if self._closed or self._syncing:
            return
        current = _clone_grade(self.grade)
        if (self._history
                and current == self._history[self._hist_index]
                and self._auto_strength == self._strength_history[self._hist_index]):
            return
        self._history = self._history[:self._hist_index + 1]
        self._strength_history = self._strength_history[:self._hist_index + 1]
        self._history.append(current)
        self._strength_history.append(self._auto_strength)
        if len(self._history) > 50:
            self._history = self._history[-50:]
            self._strength_history = self._strength_history[-50:]
        self._hist_index = len(self._history) - 1
        self._update_history_buttons()

    def _update_history_buttons(self):
        if not hasattr(self, "btn_undo"):
            return
        self.btn_undo.configure(state="normal" if self._hist_index > 0 else "disabled")
        self.btn_redo.configure(
            state="normal" if self._hist_index < len(self._history) - 1 else "disabled")

    def _undo(self):
        if self._hist_index <= 0:
            return "break"
        self._hist_index -= 1
        self.grade = _clone_grade(self._history[self._hist_index])
        self._auto_strength = self._strength_history[self._hist_index]
        self._sync_all()
        self._show_strength_state()
        self._update_history_buttons()
        self._schedule_render()
        self._show_status(self._t("Шаг отменён.", "Undone."), MUTED)
        return "break"

    def _redo(self):
        if self._hist_index >= len(self._history) - 1:
            return "break"
        self._hist_index += 1
        self.grade = _clone_grade(self._history[self._hist_index])
        self._auto_strength = self._strength_history[self._hist_index]
        self._sync_all()
        self._show_strength_state()
        self._update_history_buttons()
        self._schedule_render()
        self._show_status(self._t("Шаг повторён.", "Redone."), MUTED)
        return "break"

    def _reset_grade(self):
        neutral = {
            "enhance": {key: 0 for key in cgrade.ENHANCE_PARAMS},
            "wb_gains": None,
            "studio": cstudio.fresh(),
        }
        self.grade = neutral
        self._sync_all()
        self._schedule_render()
        self._commit_history()
        self._show_status(self._t(
            "Все настройки цветокоррекции сброшены — исходный кадр.",
            "All color settings reset — the original frame."), MUTED)

    # ------------------------------------------------------------------ пресеты
    def _refresh_presets_menu(self):
        menu = self.presets_menu
        menu.delete(0, "end")
        menu.add_command(label=self._t("Сохранить текущий пресет…", "Save current preset…"),
                         command=self._ask_save_preset)
        menu.add_separator()
        menu.add_command(label=self._t("— ГОТОВЫЕ —", "— BUILT-IN —"), state="disabled")
        for key in cpresets.BUILTIN_PRESETS:
            label = (cpresets.BUILTIN_PRESET_LABELS_EN.get(key, key)
                     if self._lang == "en" else key)
            menu.add_command(label=label,
                             command=lambda n=key: self._apply_color_preset(n))
        custom = sorted(getattr(self.app, "color_presets", {}) or {})
        if custom:
            menu.add_separator()
            menu.add_command(label=self._t("— СВОИ —", "— CUSTOM —"), state="disabled")
            for name in custom:
                menu.add_command(label=name,
                                 command=lambda n=name: self._apply_color_preset(n))
            manager = tk.Menu(menu, tearoff=False, bg="#1b222c", fg=TEXT,
                              activebackground=ACCENT, activeforeground="#17130e",
                              font=("Segoe UI", 9), bd=0)
            for name in custom:
                submenu = tk.Menu(manager, tearoff=False, bg="#1b222c", fg=TEXT,
                                  activebackground=ACCENT, activeforeground="#17130e",
                                  font=("Segoe UI", 9), bd=0)
                submenu.add_command(label=self._t("Переименовать…", "Rename…"),
                                    command=lambda n=name: self._rename_custom_preset(n))
                submenu.add_command(label=self._t("Удалить", "Delete"),
                                    command=lambda n=name: self._delete_custom_preset(n))
                manager.add_cascade(label=name, menu=submenu)
            menu.add_separator()
            menu.add_cascade(label=self._t("Изменить свой пресет…", "Manage custom presets…"),
                             menu=manager)
            self._manage_presets_menu = manager

    @staticmethod
    def _persist_presets(app) -> None:
        try:
            app._save_settings()
        except Exception:                              # noqa: BLE001
            pass

    def _ask_save_preset(self):
        if self._closed:
            return
        name = simpledialog.askstring(
            self._t("Пресет цветокоррекции", "Color preset"),
            self._t("Название пресета:", "Preset name:"), parent=self)
        if name is None:
            return
        name = name.strip()
        if not name:
            return
        if cpresets.resolve(name) is not None:
            self._show_status(self._t(
                "Это название готового пресета — выберите другое имя.",
                "That is a built-in preset name — choose another name."), ORANGE)
            return
        presets = self.app.color_presets
        if not isinstance(presets, dict):
            presets = {}
            self.app.color_presets = presets
        if name in presets:
            try:
                if not messagebox.askyesno(
                        self._t("Пресет уже есть", "Preset already exists"),
                        self._t(f"Заменить пресет «{name}»?",
                                f"Replace preset “{name}”?"), parent=self):
                    return
            except tk.TclError:
                return
        presets[name] = _clone_grade(self.grade)
        self._refresh_presets_menu()
        self._persist_presets(self.app)
        self._show_status(self._t(
            f"Пресет «{name}» сохранён. Он доступен в меню «Пресеты ▾».",
            f"Preset “{name}” saved. It is available in the Presets menu."), GREEN)

    def _apply_color_preset(self, name: str):
        if self._closed:
            return
        builtin = cpresets.resolve(name)
        if builtin is not None:
            key, source = builtin
            display = (cpresets.BUILTIN_PRESET_LABELS_EN.get(key, key)
                       if self._lang == "en" else key)
        else:
            key = name
            source = (getattr(self.app, "color_presets", {}) or {}).get(name)
            display = name
        if not isinstance(source, dict):
            self._show_status(self._t("Пресет не найден.", "Preset not found."), ORANGE)
            return
        self.grade = _clone_grade(source)
        self._wb_pick = False
        self._sync_all()
        self._schedule_render(0)
        self._commit_history()
        self._show_status(self._t(
            f"Пресет «{display}» применён. Нажмите «Готово», чтобы оставить изменения.",
            f"Preset “{display}” applied. Press Done to keep the change."), ACCENT_HOVER)

    def _rename_custom_preset(self, name: str):
        if self._closed:
            return
        presets = getattr(self.app, "color_presets", {}) or {}
        if name not in presets:
            return
        new_name = simpledialog.askstring(
            self._t("Переименовать пресет", "Rename preset"),
            self._t("Новое название:", "New name:"), initialvalue=name, parent=self)
        if new_name is None:
            return
        new_name = new_name.strip()
        if not new_name or new_name == name:
            return
        if cpresets.resolve(new_name) is not None or new_name in presets:
            self._show_status(self._t(
                "Такое имя уже занято — выберите другое.",
                "That name is already taken — choose another one."), ORANGE)
            return
        presets[new_name] = presets.pop(name)
        self._refresh_presets_menu()
        self._persist_presets(self.app)
        self._show_status(self._t(f"Пресет переименован в «{new_name}».",
                                  f"Preset renamed to “{new_name}”."), GREEN)

    def _delete_custom_preset(self, name: str):
        if self._closed:
            return
        presets = getattr(self.app, "color_presets", {}) or {}
        if name not in presets:
            return
        try:
            if not messagebox.askyesno(
                    self._t("Удалить пресет", "Delete preset"),
                    self._t(f"Удалить пресет «{name}»?", f"Delete preset “{name}”?"),
                    parent=self):
                return
        except tk.TclError:
            return
        presets.pop(name, None)
        self._refresh_presets_menu()
        self._persist_presets(self.app)
        self._show_status(self._t(f"Пресет «{name}» удалён.",
                                  f"Preset “{name}” deleted."), MUTED)

    # ------------------------------------------------------------------ предпросмотр
    def _schedule_render(self, delay: int = 70):
        if self._closed:
            return
        self._render_token += 1
        if self._render_job is not None:
            try:
                self.after_cancel(self._render_job)
            except tk.TclError:
                pass
        self._render_job = self.after(max(0, int(delay)), self._kick_render)
        self._show_status(self._t("Обновляю предпросмотр…", "Updating preview…"), ACCENT_HOVER)

    def _kick_render(self):
        self._render_job = None
        if self._closed:
            return
        if self._render_running:
            self._pending_render = True
            return
        self._render_running = True
        self._pending_render = False
        token = self._render_token
        at = self._at
        need_raw = (self._raw_ready_at != at) or not self._raw_path.exists()
        params = {key: int(self.grade["enhance"].get(key, 0)) for key in cgrade.ENHANCE_PARAMS}
        wb = tuple(self.grade["wb_gains"]) if self.grade.get("wb_gains") else None
        studio = cstudio.clone(self.grade["studio"])
        person_raw = self.grade.get("person") if isinstance(self.grade.get("person"), dict) else None
        person = _clone_plain_grade(person_raw) if person_raw else None
        need_mask = bool(
            person and (self._person_alpha_at != at
                        or not self._person_alpha_path.exists()))
        threading.Thread(
            target=self._render_worker,
            args=(token, at, need_raw, params, wb, studio, person, need_mask),
            daemon=True).start()

    def _run_ffmpeg(self, args):
        done = subprocess.run(
            [str(vcore._ffmpeg()), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
             *args],
            capture_output=True, timeout=90, creationflags=CREATE_NO_WINDOW)
        if done.returncode != 0:
            text = done.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError(text[-280:] if text else self._t(
                "ffmpeg завершился с ошибкой", "ffmpeg finished with an error"))

    def _render_worker(self, token, at, need_raw, params, wb, studio,
                       person=None, need_mask=False):
        try:
            if need_raw or not self._raw_path.exists():
                self._run_ffmpeg(["-ss", f"{at:.6f}", "-i", str(self.source),
                                  "-frames:v", "1", "-vf", "scale=1120:-2",
                                  str(self._raw_path)])
            raw = Image.open(self._raw_path).convert("RGB").copy()
            if person and (need_mask or not self._person_alpha_path.exists()):
                alpha = cperson.person_alpha(raw)
                Image.fromarray(
                    (np.clip(alpha, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8),
                    "L").save(self._person_alpha_path)
            filters = cgrade.build_color_filters(params, wb, studio)
            if person:
                if filters:
                    self._run_ffmpeg(["-i", str(self._raw_path), "-vf", filters,
                                      "-frames:v", "1", str(self._graded_path)])
                    background = Image.open(self._graded_path).convert("RGB").copy()
                else:
                    background = raw.copy()
                p_params = {key: int(person["enhance"].get(key, 0))
                            for key in cgrade.ENHANCE_PARAMS}
                p_filters = cgrade.build_color_filters(
                    p_params, person.get("wb_gains"), person.get("studio"))
                if p_filters:
                    self._run_ffmpeg(["-i", str(self._raw_path), "-vf", p_filters,
                                      "-frames:v", "1",
                                      str(self._person_graded_path)])
                    person_img = Image.open(self._person_graded_path).convert("RGB").copy()
                else:
                    person_img = raw.copy()
                alpha_img = Image.open(self._person_alpha_path).convert("L").resize(
                    raw.size, Image.Resampling.BILINEAR)
                a = np.asarray(alpha_img, dtype=np.float32)[..., None] / 255.0
                b = np.asarray(background, dtype=np.float32)
                p = np.asarray(person_img, dtype=np.float32)
                graded = Image.fromarray(
                    np.clip(b * (1.0 - a) + p * a, 0, 255).astype(np.uint8), "RGB")
            else:
                if filters:
                    self._run_ffmpeg(["-i", str(self._raw_path), "-vf", filters,
                                      "-frames:v", "1", str(self._graded_path)])
                    graded = Image.open(self._graded_path).convert("RGB").copy()
                else:
                    graded = raw.copy()
            board = color_scope.render_scope_board(graded, SCOPE_W, SCOPE_H)
            self._result_queue.put({
                "ok": True, "token": token, "at": at,
                "raw": raw, "graded": graded, "board": board,
                "mask_at": at if person else None,
            })
        except Exception as exc:                       # noqa: BLE001
            self._result_queue.put({"ok": False, "token": token, "at": at,
                                    "error": str(exc)})

    def _poll_results(self):
        if self._closed:
            return
        try:
            while True:
                self._handle_result(self._result_queue.get_nowait())
        except queue.Empty:
            pass
        except Exception:                              # noqa: BLE001
            pass
        try:
            while True:
                self._handle_auto_result(self._auto_queue.get_nowait())
        except queue.Empty:
            pass
        except Exception:                              # noqa: BLE001
            pass
        if not self._closed:
            self._poll_job = self.after(25, self._poll_results)

    def _handle_result(self, result: dict):
        self._render_running = False
        token = result.get("token")
        ok = bool(result.get("ok"))
        at = result.get("at")
        if ok and at == self._at:
            try:
                self._raw_ready_at = at
                self._raw_tmp = result["raw"]
                if result.get("mask_at") is not None:
                    self._person_alpha_at = result["mask_at"]
            except Exception:                          # noqa: BLE001
                pass
        if token == self._render_token:
            if ok:
                self._accept_result(result)
            else:
                self._show_status(self._t("Не удалось обновить кадр: ",
                                          "Could not update the frame: ")
                                  + str(result.get("error") or "")[-180:], RED)
                self._pending_render = False
        elif self._closed:
            return
        if not self._closed and self._pending_render:
            self._pending_render = False
            self._kick_render()
        elif not self._closed and token != self._render_token and self._render_job is None:
            self._kick_render()

    def _accept_result(self, result: dict):
        raw = result.get("raw")
        graded = result.get("graded")
        board = result.get("board")
        if raw is None or graded is None:
            return
        raw_d = raw.resize((PREVIEW_W, PREVIEW_H), Image.Resampling.LANCZOS)
        graded_d = graded.resize((PREVIEW_W, PREVIEW_H), Image.Resampling.LANCZOS)
        self._raw_disp = raw_d
        self._graded_disp = graded_d
        if board is not None:
            self._scope_photo = ImageTk.PhotoImage(board)
            self.scope_label.configure(image=self._scope_photo)
        self._redraw_preview()
        if self._wb_pick:
            self._show_status(self._t(
                "Баланс белого: кликните по нейтральному серому или белому участку кадра.",
                "White balance: click a neutral grey or white area in the frame."), ACCENT_HOVER)
        else:
            if self._profile_warning:
                self._show_status(self._profile_warning, ORANGE)
            else:
                self._show_status(self._t(
                    "Предпросмотр обновлён. «Готово» применит коррекцию к ролику.",
                    "Preview updated. Done applies the grade to the clip."), GREEN)

    def _redraw_preview(self):
        if self._closed or self._graded_disp is None:
            return
        combo = self._graded_disp.copy()
        split_px = int(round(PREVIEW_W * self._split))
        if self._raw_disp is not None and split_px > 0:
            combo.paste(self._raw_disp.crop((0, 0, split_px, PREVIEW_H)), (0, 0))
        self._preview_photo = ImageTk.PhotoImage(combo)
        c = self.canvas
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._preview_photo)
        # Ярлыки «ДО / ПОСЛЕ».
        c.create_rectangle(16, 16, 56, 40, fill="#080c12", outline="#46566a")
        c.create_text(36, 28, text=self._t("ДО", "BEFORE"), fill="#f0f4f9",
                      font=("Segoe UI", 8, "bold"))
        c.create_rectangle(PREVIEW_W - 78, 16, PREVIEW_W - 16, 40,
                           fill="#080c12", outline="#46566a")
        c.create_text(PREVIEW_W - 47, 28, text=self._t("ПОСЛЕ", "AFTER"), fill="#f0f4f9",
                      font=("Segoe UI", 8, "bold"))
        # Тёмная фаска и оранжевая шторка.
        c.create_line(split_px - 2, 0, split_px - 2, PREVIEW_H,
                      fill="#070b10", width=5)
        c.create_line(split_px, 0, split_px, PREVIEW_H, fill=ACCENT_HOVER, width=1)
        hy = PREVIEW_H // 2
        c.create_oval(split_px - 14, hy - 14, split_px + 14, hy + 14,
                      fill="#151b24", outline=ACCENT, width=2)
        c.create_text(split_px - 5, hy, text="◀", fill=ACCENT_HOVER,
                      font=("Segoe UI", 7, "bold"))
        c.create_text(split_px + 5, hy, text="▶", fill=ACCENT_HOVER,
                      font=("Segoe UI", 7, "bold"))

    def _preview_press(self, event):
        if self._wb_pick:
            self._pick_white_balance_at(event)
            return
        self._drag_split = True
        self._move_split(event.x)

    def _preview_drag(self, event):
        if self._drag_split:
            self._move_split(event.x)

    def _preview_release(self, _event):
        self._drag_split = False

    def _move_split(self, x):
        self._split = max(0.0, min(1.0, x / PREVIEW_W))
        self._redraw_preview()

    def _on_timeline(self, raw_value):
        if self._syncing or self._closed:
            return
        try:
            value = max(0.0, min(self._duration, float(raw_value)))
        except (TypeError, ValueError):
            return
        if abs(value - self._at) < 1e-4:
            return
        self._at = value
        self._raw_ready_at = None
        self._raw_disp = None
        self._update_time_labels()
        self._schedule_render(90)

    # ------------------------------------------------------------------ закрытие
    def _done(self):
        if self._closed:
            return
        grade = _clone_grade(self.grade)
        self._close(cleanup=True)
        self.app.color_studio_win = None
        if self._on_commit is not None:
            self._on_commit(grade)
        else:
            self.app._commit_color_studio(grade)

    def _cancel(self):
        if self._closed:
            return
        if _clone_grade(self.grade) != self._original_grade:
            try:
                if not messagebox.askyesno(
                        "KeyFlows", self._t(
                            "Закрыть окно без применения цветокоррекции?",
                            "Close the window without applying the color grade?"),
                        parent=self):
                    return
            except tk.TclError:
                pass
        self.app.color_studio_win = None
        self._close(cleanup=True)

    def _close(self, cleanup=False):
        if self._closed:
            return
        self._closed = True
        self._render_token += 1
        for name in ("_render_job", "_poll_job"):
            job = getattr(self, name, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        if cleanup:
            # Временные кадры небольшие; если рабочий поток ещё пишет,
            # повторная уборка произойдёт при закрытии KeyFlows.
            shutil.rmtree(self._temp_dir, ignore_errors=True)


def selftest() -> str:
    """Проверка без создания окна: модель, математика и построение скрипта."""
    try:
        report = cstudio.selftest()
        if "ОШИБКА" in report:
            return report
        report2 = color_scope.selftest()
        if "ОШИБКА" in report2:
            return report2
        report3 = caut.selftest()
        if "ОШИБКА" in report3:
            return report3
        report4 = cperson.selftest()
        if "ОШИБКА" in report4:
            return report4
        grade = _clone_grade({"enhance": {}, "wb_gains": None, "studio": cstudio.fresh()})
        assert not cgrade.has_grading(grade["enhance"], grade["wb_gains"], grade["studio"])
        assert AutoStrengthSlider.HEIGHT >= 56
        assert AutoStrengthSlider.KNOB_RADIUS >= 15
        return ("Окно цветокоррекции: модель, scopes, человек, поля R/G/B "
                "и разбор состояния готовы; ок")
    except Exception as exc:                           # noqa: BLE001
        return f"Окно цветокоррекции: ОШИБКА ({exc})"
