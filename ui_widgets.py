"""Общие элементы интерфейса KeyFlows: карточки, переключатели, ползунки,
плеер, индикатор уровня и графический эквалайзер.

Все они не знают, звук это или видео — просто рисуются.
"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

import audio_core as core
import i18n
from ui_theme import *          # noqa: F401,F403
from ui_theme import rgba       # noqa: F401


def round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
               radius: float, **kwargs) -> int:
    points = [x1 + radius, y1, x2 - radius, y1, x2, y1 + radius, x2, y2 - radius,
              x2 - radius, y2, x1 + radius, y2, x1, y2 - radius, x1, y1 + radius]
    return canvas.create_polygon(points, smooth=True, **kwargs)


def chamfer_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                 radius: float, **kwargs) -> int:
    """Прямоугольник со срезанными углами — одинаковый при любой ширине (без сглаживания)."""
    r = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
    points = [x1 + r, y1, x2 - r, y1, x2, y1 + r, x2, y2 - r,
              x2 - r, y2, x1 + r, y2, x1, y2 - r, x1, y1 + r]
    return canvas.create_polygon(points, smooth=False, **kwargs)


def rounded_photo(width: int, height: int, radius: float, color: str,
                  scale: int = 3) -> ImageTk.PhotoImage:
    """Скруглённый прямоугольник, сглаженный через Pillow (Tk сам не сглаживает)."""
    width, height = max(1, int(width)), max(1, int(height))
    img = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, width * scale - 1, height * scale - 1],
                           radius=radius * scale, fill=color)
    return ImageTk.PhotoImage(img.resize((width, height), Image.LANCZOS))


def pipette_icon(color: str, drop: str, size: int = 18) -> ImageTk.PhotoImage:
    """Маленькая пипетка для кнопки выбора цвета — без подписи."""
    scale = 4
    canvas = size * scale
    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def xy(x: float, y: float) -> tuple[float, float]:
        return x / 64 * canvas, y / 64 * canvas

    def box(x1: float, y1: float, x2: float, y2: float):
        return (*xy(x1, y1), *xy(x2, y2))

    draw.ellipse(box(44, 6, 60, 22), fill=color)
    draw.line([xy(50, 16), xy(38, 28)], fill=color, width=int(8 / 64 * canvas))
    draw.ellipse(box(40, 20, 50, 30), fill=color)
    draw.line([xy(39, 28), xy(22, 45)], fill=color, width=int(4 / 64 * canvas))
    draw.polygon([xy(22, 41), xy(28, 47), xy(10, 58), xy(7, 55)], fill=color)
    draw.ellipse(box(5, 55, 15, 62), fill=drop)
    return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))



class ProgressBar(tk.Canvas):
    """Полоса прогресса с процентами внутри — той же высоты, что и кнопки."""

    def __init__(self, parent: tk.Misc, height: int = 46, show_text: bool = True,
                 bg: str = PANEL) -> None:
        super().__init__(parent, height=height, bg=bg, highlightthickness=0)
        self.value = 0.0
        self.target = 0.0
        self.label = ""
        self._animating = False
        self.show_text = show_text
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value: float) -> None:
        self.target = max(0.0, min(100.0, value))
        if self.target < self.value:
            self.value = self.target
        if not self._animating:
            self._animating = True
            self.after(25, self._animate)

    def _animate(self) -> None:
        if abs(self.target - self.value) < 0.05:
            self.value = self.target
            self._animating = False
            self._draw()
            return
        step = (self.target - self.value) * 0.35
        if abs(step) < 0.25:
            step = 0.25 if step > 0 else -0.25
        self.value += step
        if abs(self.target - self.value) < 0.3:
            self.value = self.target
        self._draw()
        self.after(45, self._animate)

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        filled = max(0, min(w, int(w * self.value / 100.0)))
        track = getattr(self, "_track_img", None)
        if track is None or track[0] != (w, h):
            track = ((w, h), rounded_photo(w, h, 3, "#2c323c"))
            self._track_img = track
        self.create_image(0, 0, anchor="nw", image=track[1])
        if filled > 1:
            fill = getattr(self, "_fill_img", None)
            if fill is None or fill[0] != (filled, h):
                fill = ((filled, h), rounded_photo(filled, h, 3, ACCENT))
                self._fill_img = fill
            self.create_image(0, 0, anchor="nw", image=fill[1])
        if self.show_text:
            text = self.label if (self.label and self.value >= 99.95) \
                else f"{self.value:.0f} %"
            self.create_text(w / 2, h / 2, text=text, anchor="center",
                             fill="#ffffff", font=("Segoe UI", 11, "bold"))

    def done_label(self, text: str = "Готово") -> None:
        """Когда всё готово — вместо 100 % пишем слово."""
        self.label = text
        self._draw()


class Toggle(tk.Frame):
    """Переключатель как в Clavdius preme: оранжевый — включено."""

    def __init__(self, parent: tk.Misc, text: str, variable: tk.BooleanVar,
                 width: int = 56, height: int = 30, font_size: int = 10) -> None:
        super().__init__(parent, bg=PANEL)
        self.var = variable
        self.enabled = True
        self.switch_width = width
        self.switch_height = height
        self.canvas = tk.Canvas(self, width=width, height=height, bg=PANEL,
                                highlightthickness=0,
                                cursor="hand2")
        self.canvas.pack(side="left")
        self.label = tk.Label(self, text=text, bg=PANEL, fg=TEXT,
                              font=("Segoe UI", font_size),
                              cursor="hand2")
        self.label.pack(side="left", padx=(6 if width < 56 else 8, 0))
        for widget in (self.canvas, self.label):
            widget.bind("<Button-1>", self._toggle)
        self._images: dict[tuple[bool, bool], ImageTk.PhotoImage] = {}
        self.var.trace_add("write", lambda *_: self._draw())
        self._draw()

    def _toggle(self, _event=None) -> None:
        if not self.enabled:
            return
        self.var.set(not self.var.get())

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.label.configure(fg=TEXT if enabled else DIM, cursor="hand2" if enabled else "arrow")
        self.canvas.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def _draw(self) -> None:
        c = self.canvas
        c.delete("all")
        on = self.var.get()
        key = (on, self.enabled)
        image = self._images.get(key)
        if image is None:
            image = self._render(on, self.enabled)
            self._images[key] = image
        c.create_image(0, 0, anchor="nw", image=image)

    def _render(self, on: bool, enabled: bool) -> ImageTk.PhotoImage:
        scale = 4
        width, height = self.switch_width, self.switch_height
        color = "#2b3038" if not enabled else (ACCENT if on else BORDER)
        img = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        radius = height // 2
        draw.rounded_rectangle([0, 0, width * scale - 1, height * scale - 1],
                               radius=radius * scale, fill=color)
        knob_size = height - 8
        x = width - knob_size - 4 if on else 4
        knob_color = "#ffffff" if enabled else "#5a616b"
        draw.ellipse([x * scale, 4 * scale, (x + knob_size) * scale,
                      (height - 4) * scale], fill=knob_color)
        return ImageTk.PhotoImage(img.resize((width, height), Image.LANCZOS))


class Slider(tk.Canvas):
    """Ползунок −100…+100: заполнение от центра, белая ручка, перетаскивание мышью."""

    def __init__(self, parent: tk.Misc, width: int = 150, height: int = 20,
                 command=None, signed: bool = True) -> None:
        super().__init__(parent, width=width, height=height, bg=PANEL,
                         highlightthickness=0, bd=0)
        self.command = command
        self.signed = signed
        self.value = 0
        self.enabled = True
        self._width = width
        self.bind("<Button-1>", self._move)
        self.bind("<B1-Motion>", self._move)
        self.bind("<Configure>", lambda _e: self._draw())

    def get(self) -> int:
        return self.value

    def set(self, value: int) -> None:
        low = -100 if self.signed else 0
        self.value = max(low, min(100, int(value)))
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self._draw()

    def _move(self, event) -> None:
        if not self.enabled:
            return
        width = max(self.winfo_width() - 12, 20)
        if self.signed:
            center = self.winfo_width() / 2
            ratio = (event.x - center) / (width / 2)
            self.value = max(-100, min(100, round(ratio * 100)))
        else:
            ratio = (event.x - 6) / width
            self.value = max(0, min(100, round(ratio * 100)))
        self._draw()
        if self.command:
            self.command(self.value)

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 6:
            return
        mid, bar = h / 2, 6
        span = max(w / 2 - 8, 10)
        if self.signed:
            x = w / 2 + span * self.value / 100
            start_x = w / 2
        else:
            x = 6 + max(w - 12, 10) * self.value / 100
            start_x = 6
        chamfer_rect(self, 2, mid - bar / 2, w - 2, mid + bar / 2, 3,
                     fill="#2b3038" if self.enabled else "#242830", outline="")
        if self.signed:
            self.create_line(w / 2, mid - bar / 2 - 2, w / 2, mid + bar / 2 + 2,
                             fill=BORDER, width=1)
        if self.value:
            left, right = sorted((start_x, x))
            self.create_rectangle(left, mid - bar / 2 + 1, right, mid + bar / 2 - 1,
                                  fill=ORANGE if self.enabled else "#5a4a3a", outline="")
        self.create_oval(x - 6, mid - 6, x + 6, mid + 6,
                         fill="#ffffff" if self.enabled else "#5a616b", outline="")


class Player:
    """Прослушивание файла: до обработки и после. Потоком с диска."""

    def __init__(self) -> None:
        self.channel: str | None = None
        self.path: Path | None = None
        self.handle = None
        self.stream = None
        self.level = 0.0            # пик последнего блока, 0…1
        self.level_l = 0.0
        self.level_r = 0.0
        self.volume = 1.0           # громкость прослушивания
        self.paused = False
        self.duration = 0.0

    def playing(self) -> bool:
        if self.stream is None:
            return False
        try:
            return bool(self.stream.active)
        except Exception:                              # noqa: BLE001
            return False

    def play(self, path: Path, channel: str, start: float = 0.0) -> None:
        """channel — «before» (исходник) или «after» (результат)."""
        self.stop()
        import soundfile

        self.handle = soundfile.SoundFile(str(path))
        self.path = path
        self.channel = channel
        self.duration = len(self.handle) / max(self.handle.samplerate, 1)
        if start > 0:
            self.handle.seek(int(min(float(start), self.duration) * self.handle.samplerate))
        self.paused = False
        self._start_stream()

    def _start_stream(self) -> None:
        import sounddevice as sd

        blocksize = 2048
        self.stream = sd.OutputStream(samplerate=self.handle.samplerate,
                                      channels=self.handle.channels,
                                      blocksize=blocksize,
                                      callback=self._callback)
        self.stream.start()

    # --- перемотка и пауза ------------------------------------------------
    def position(self) -> float:
        if self.handle is None:
            return 0.0
        try:
            return self.handle.tell() / max(self.handle.samplerate, 1)
        except Exception:                              # noqa: BLE001
            return 0.0

    def seek(self, seconds: float) -> None:
        if self.handle is None:
            return
        seconds = max(0.0, min(self.duration, float(seconds)))
        try:
            self.handle.seek(int(seconds * self.handle.samplerate))
        except Exception:                              # noqa: BLE001
            return
        self.level = 0.0

    def skip(self, delta: float) -> None:
        self.seek(self.position() + delta)

    def pause(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:                          # noqa: BLE001
                pass
            self.stream = None
        self.paused = self.handle is not None
        self.level = 0.0

    def resume(self) -> None:
        if self.handle is None or self.playing():
            return
        self.paused = False
        self.level = 0.0
        self._start_stream()

    def _callback(self, outdata, frames, _time, _status) -> None:
        data = self.handle.read(frames, dtype="float32", always_2d=True)
        if len(data) < frames:                      # файл кончился
            outdata[:len(data)] = data * self.volume
            outdata[len(data):] = 0
            self._remember(data)
            import sounddevice as sd

            raise sd.CallbackStop
        outdata[:] = data * self.volume
        self._remember(data)

    def _remember(self, data) -> None:
        """Запоминает уровни L и R последнего блока — их рисует индикатор."""
        if len(data) == 0:
            self.level = self.level_l = self.level_r = 0.0
            return
        channels = np.abs(data).max(axis=0)
        if len(channels) == 1:
            self.level_l = self.level_r = float(channels[0])
        else:
            self.level_l, self.level_r = float(channels[0]), float(channels[1])
        self.level = max(self.level_l, self.level_r)

    def stop(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:                      # noqa: BLE001
                pass
            self.stream = None
        if self.handle is not None:
            try:
                self.handle.close()
            except Exception:                      # noqa: BLE001
                pass
            self.handle = None
        self.channel = None
        self.level = 0.0
        self.paused = False
        self.duration = 0.0


class SeekBar(tk.Canvas):
    """Полоса перемотки: заполнение показывает позицию, тянется мышью."""

    def __init__(self, parent: tk.Misc, width: int = 260, height: int = 16,
                 on_seek=None) -> None:
        super().__init__(parent, width=width, height=height, bg=PANEL,
                         highlightthickness=0, bd=0)
        self.progress = 0.0
        self.dragging = False
        self.on_seek = on_seek
        self.enabled = True
        self.markers: tuple[float | None, float | None] = (None, None)
        self.cuts: list[tuple[float, float]] = []
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Configure>", lambda _e: self._draw())

    def set_progress(self, value: float) -> None:
        if self.dragging:
            return
        self.progress = max(0.0, min(1.0, value))
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self._draw()

    def set_markers(self, first: float | None, second: float | None) -> None:
        def clamp(value):
            return None if value is None else max(0.0, min(1.0, float(value)))

        self.markers = (clamp(first), clamp(second))
        self._draw()

    def set_cuts(self, cuts) -> None:
        self.cuts = []
        for cut in cuts or []:
            start, end = sorted((float(cut[0]), float(cut[1])))
            start = max(0.0, min(1.0, start))
            end = max(0.0, min(1.0, end))
            if end - start > 0.000001:
                self.cuts.append((start, end))
        self._draw()

    def set_cut(self, cut: tuple[float, float] | None) -> None:
        """Совместимость со старым одиночным вырезом."""
        self.set_cuts([] if cut is None else [cut])

    def _fraction(self, x: float) -> float:
        width = max(self.winfo_width(), 20)
        return max(0.0, min(1.0, (x - 6) / (width - 12)))

    def _press(self, event) -> None:
        if not self.enabled:
            return
        self.dragging = True
        self.progress = self._fraction(event.x)
        self._draw()
        if self.on_seek:
            self.on_seek(self.progress)

    def _motion(self, event) -> None:
        if not self.dragging:
            return
        self.progress = self._fraction(event.x)
        self._draw()
        if self.on_seek:
            self.on_seek(self.progress)

    def _release(self, _event) -> None:
        if not self.dragging:
            return
        self.dragging = False
        if self.on_seek:
            self.on_seek(self.progress)

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 30:
            return
        middle = height / 2
        # Дорожка и бегунок растут вместе с высотой, но у старой маленькой
        # полосы (16 px, аудио) остаются прежними.
        track_half = max(3, min(6, round(height * 0.19)))
        knob = max(5, min(9, round(height * 0.30)))
        self.create_rectangle(6, middle - track_half, width - 6, middle + track_half,
                              fill="#2b3038",
                              outline=BORDER)
        x = 6 + (width - 12) * self.progress
        if self.progress > 0:
            self.create_rectangle(6, middle - track_half, x, middle + track_half,
                                  fill=ACCENT if self.enabled else "#5a4a3a", outline="")
        for cut_start, cut_end in self.cuts:
            cut_a = 6 + (width - 12) * cut_start
            cut_b = 6 + (width - 12) * cut_end
            self.create_rectangle(cut_a, middle - track_half - 1,
                                  cut_b, middle + track_half + 1,
                                  fill="#7f2f2f", outline="#d9534f")
        for value, label in ((self.markers[0], "1"), (self.markers[1], "2")):
            if value is None:
                continue
            mark_x = 6 + (width - 12) * value
            self.create_line(mark_x, 1, mark_x, height - 1,
                             fill=ORANGE, width=2)
            self.create_text(mark_x, 3, text=label, anchor="n", fill=ORANGE,
                             font=("Segoe UI", 7, "bold"))
        self.create_oval(x - knob, middle - knob, x + knob, middle + knob,
                         fill="#ffffff" if self.enabled else "#5a616b", outline="")


class LevelMeter(tk.Canvas):
    """Уровень L и R с делениями и шкалой в дБ — как в аудиоредакторах."""

    MIN_DB = -30.0
    MAX_DB = 4.0
    SCALE = (-20, -15, -10, -6, -3, 0, 2, 4)

    def __init__(self, parent: tk.Misc, width: int = 380, height: int = 84) -> None:
        super().__init__(parent, width=width, height=height, bg=PANEL,
                         highlightthickness=0, bd=0)
        self.levels = [0.0, 0.0]
        self.peaks = [0.0, 0.0]
        self.bind("<Configure>", lambda _e: self._draw())

    def set_levels(self, left: float, right: float) -> None:
        self.levels = [max(0.0, min(1.0, left)), max(0.0, min(1.0, right))]
        for index in range(2):
            if self.levels[index] >= self.peaks[index]:
                self.peaks[index] = self.levels[index]
            else:
                self.peaks[index] = max(0.0, self.peaks[index] - 0.015)
        self._draw()

    def reset(self) -> None:
        self.levels = [0.0, 0.0]
        self.peaks = [0.0, 0.0]
        self._draw()

    # --- геометрия --------------------------------------------------------
    def _left(self) -> float:
        return 22.0

    def _right(self) -> float:
        return max(self.winfo_width() - 8.0, 60.0)

    def _x(self, db: float) -> float:
        span = self.MAX_DB - self.MIN_DB
        ratio = (max(self.MIN_DB, min(self.MAX_DB, db)) - self.MIN_DB) / span
        return self._left() + ratio * (self._right() - self._left())

    @staticmethod
    def _to_db(value: float) -> float:
        return 20 * math.log10(max(value, 1e-6))

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 80:
            return
        green, red = "#8bd450", "#ff2b1c"
        dark, dark_red = "#23262c", "#3b1c19"
        fonts = ("Segoe UI", 7)
        self.create_rectangle(0, 0, width, height, fill="#14161a", outline="")
        bars = ((12.0, 34.0), (54.0, 76.0))       # L и R

        for index, (top, bottom) in enumerate(bars):
            self.create_text(10, (top + bottom) / 2, text=("L", "R")[index],
                             fill=MUTED, font=("Segoe UI", 8, "bold"))
            level = self._to_db(self.levels[index])
            peak = self._to_db(self.peaks[index])
            db = self.MIN_DB
            while db < self.MAX_DB:
                x1, x2 = self._x(db) + 1, self._x(db + 1) - 2
                if x2 - x1 < 1:
                    db += 1
                    continue
                colour = green if db < 0 else red
                if level >= db + 1:
                    self.create_rectangle(x1, top, x2, bottom, fill=colour, outline="")
                elif level > db:
                    part = self._x(level)
                    self.create_rectangle(x1, top, max(x1 + 1, part), bottom,
                                          fill=colour, outline="")
                    self.create_rectangle(max(x1 + 1, part), top, x2, bottom,
                                          fill=dark, outline="")
                else:
                    self.create_rectangle(x1, top, x2, bottom,
                                          fill=dark_red if db >= 0 else dark, outline="")
                db += 1
            if peak > self.MIN_DB:
                marker = self._x(peak)
                self.create_line(marker, top - 2, marker, bottom + 2, fill="#ffffff")

        # деления сверху и снизу + шкала посередине
        for db in range(int(self.MIN_DB), int(self.MAX_DB) + 1):
            x = self._x(db)
            colour = "#6f7a86" if db < 0 else "#8a3a33"
            length = 8 if db % 5 == 0 else 5
            self.create_line(x, 4, x, 4 + length, fill=colour)
            self.create_line(x, self.winfo_height() - 4 - length, x,
                             self.winfo_height() - 4, fill=colour)

        for db in self.SCALE:
            colour = green if db < 0 else (green if db == 0 else red)
            x = self._x(db)
            self.create_text(x, 43, text=f"{db:+d}" if db > 0 else str(db),
                             fill=colour, font=fonts)
        self.create_text(8, 43, text="dB", fill=MUTED, font=fonts)


def _mmss(seconds: float) -> str:
    """Секунды в «м:сс»."""
    seconds = max(0.0, float(seconds))
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


class GraphicEq(tk.Canvas):
    """Графический эквалайзер: 20 полос, −15…+15 дБ, тянется мышью."""

    def __init__(self, parent: tk.Misc, height: int = 150, on_change=None) -> None:
        super().__init__(parent, height=height, bg=PANEL, highlightthickness=0)
        self.values = [0.0] * (len(core.EQ_BANDS) if hasattr(core, "EQ_BANDS") else 20)
        self.on_change = on_change
        self.enabled = True
        self._drag: int | None = None
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", lambda _e: self._release())
        self.bind("<Double-Button-1>", lambda _e: self.set_all(0.0))
        self.bind("<Configure>", lambda _e: self._draw())

    # --- значения ---------------------------------------------------------
    def get_values(self) -> list[float]:
        return list(self.values)

    def set_values(self, values: list[float]) -> None:
        bands = len(self.values)
        cleaned = [max(-15.0, min(15.0, float(v))) for v in list(values)[:bands]]
        cleaned += [0.0] * (bands - len(cleaned))
        self.values = cleaned
        self._draw()

    def set_all(self, value: float) -> None:
        self.values = [max(-15.0, min(15.0, float(value)))] * len(self.values)
        self._draw()
        if self.on_change:
            self.on_change()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self._draw()

    # старый «индикаторный» эквалайзер умел это — оставлено, чтобы не ломать вызовы
    def start_animation(self) -> None:
        pass

    def stop_animation(self) -> None:
        pass

    def set_levels(self, _levels) -> None:
        pass

    # --- мышь -------------------------------------------------------------
    def _geometry(self) -> tuple[float, float, float]:
        width = max(self.winfo_width(), 200)
        height = max(self.winfo_height(), 80)
        step = (width - 16) / max(len(self.values), 1)
        return step, 16.0, height - 30.0

    def _index_at(self, x: float) -> int:
        step, left, _bottom = self._geometry()
        return int(max(0, min(len(self.values) - 1, (x - left) // step)))

    def _value_at(self, y: float) -> float:
        _step, top, bottom = self._geometry()
        ratio = (bottom - y) / max(bottom - top, 1)
        return max(-15.0, min(15.0, ratio * 30.0 - 15.0))

    def _press(self, event) -> None:
        if not self.enabled:
            return
        self._drag = self._index_at(event.x)
        self._motion(event)

    def _motion(self, event) -> None:
        if self._drag is None or not self.enabled:
            return
        value = self._value_at(event.y)
        self.values[self._drag] = round(value * 2) / 2       # шаг 0,5 дБ
        self._draw()
        if self.on_change:
            self.on_change()

    def _release(self) -> None:
        self._drag = None
        if self.on_change:
            self.on_change()

    # --- рисование --------------------------------------------------------
    def _draw(self) -> None:
        self.delete("all")
        width = self.winfo_width()
        if width < 60:
            return
        step, top, bottom = self._geometry()
        middle = (top + bottom) / 2
        colour = ACCENT if self.enabled else "#4a4f57"
        for index, value in enumerate(self.values):
            x = 16 + step * (index + 0.5)
            self.create_line(x, top, x, bottom, fill="#2b3038", width=2)
            y = middle - (value / 15.0) * (middle - top)
            self.create_line(x, middle, x, y, fill=colour, width=3)
            self.create_oval(x - 5, y - 5, x + 5, y + 5,
                             fill="#ffffff" if self.enabled else "#5a616b",
                             outline="")
            text = f"{value:+.1f}".replace("+0.0", "0").replace("-0.0", "0")
            self.create_text(x, bottom + 10, text=text,
                             fill=TEXT if value else MUTED, font=("Segoe UI", 7))
            label = f"{core.EQ_BANDS[index]:g}" if core.EQ_BANDS[index] < 1000 \
                else f"{core.EQ_BANDS[index] / 1000:g}к"
            self.create_text(x, top - 7, text=i18n.translate(label), fill=MUTED,
                             font=("Segoe UI", 7))


class Tooltip:
    """Всплывающая подсказка при наведении."""

    def __init__(self, widget: tk.Misc, text: str, delay: int = 450) -> None:
        self.widget = widget
        self.text = text
        self.delay = delay
        self.tip: tk.Toplevel | None = None
        self._after: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None) -> None:
        self._hide()
        self._after = self.widget.after(self.delay, self._show)

    def _show(self) -> None:
        if self.tip is not None or not self.text:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        # подсказка должна быть поверх окна программы
        self.tip.wm_attributes("-topmost", True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=i18n.translate(self.text), bg="#2b3038", fg=TEXT, bd=0,
                 font=("Segoe UI", 8), padx=8, pady=4).pack()
        self.tip.update_idletasks()
        self.tip.lift()

    def _hide(self, _event=None) -> None:
        if self._after:
            self.widget.after_cancel(self._after)
            self._after = None
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class Card(tk.Frame):
    """Панель-карточка с тонкой рамкой."""

    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        super().__init__(parent, bg=PANEL, highlightbackground=BORDER,
                         highlightthickness=1, bd=0, **kwargs)


class Equalizer(tk.Canvas):
    """LED-эквалайзер: показывает одну запись — до обработки или после."""

    ROWS = 16

    def __init__(self, parent: tk.Misc, height: int = 124) -> None:
        super().__init__(parent, height=height, bg="#1a1d23", highlightthickness=0)
        self.levels: list[float] | None = None
        self.enabled = True
        self._animating = False
        self._phase = 0.0
        self.bind("<Configure>", lambda _e: self._draw())

    def set_levels(self, fractions: list[float] | None) -> None:
        self.levels = fractions
        self._draw()

    def start_animation(self) -> None:
        if self._animating:
            return
        self._animating = True
        self._tick()

    def stop_animation(self) -> None:
        self._animating = False

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self._animating = False
            self.levels = None
        self._draw()

    def _tick(self) -> None:
        if not self._animating:
            return
        self._phase += 0.42
        values = []
        for i in range(len(EQ_BANDS)):
            wave = 0.46 + 0.30 * math.sin(self._phase + i * 0.45)
            jitter = 0.14 * math.sin(self._phase * 2.3 + i * 1.7)
            values.append(max(0.06, min(1.0, wave + jitter)))
        self.levels = values
        self._draw()
        self.after(80, self._tick)

    def _draw(self) -> None:
        c = self
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 60 or h < 40:
            return
        left, right, top, bottom = 8, 8, 8, 16
        plot_w, plot_h = w - left - right, h - top - bottom
        bands, rows = len(EQ_BANDS), self.ROWS
        cell_w = max(6, plot_w // bands)
        cell_h = max(3, plot_h // rows)
        x_start = left + (plot_w - cell_w * bands) // 2
        y_start = top + (plot_h - cell_h * rows)
        gap = 1
        sub_w = max(2, (cell_w - 3) // 2)

        # фон — матрица одинаковых клеток
        for i in range(bands):
            x0 = x_start + i * cell_w
            for row in range(rows):
                y0 = y_start + (rows - row - 1) * cell_h
                c.create_rectangle(x0 + gap, y0 + gap, x0 + cell_w - gap - 1,
                                   y0 + cell_h - gap - 1, fill="#252a32", outline="")

        if not self.levels:
            c.create_text(left + plot_w / 2, top + plot_h / 2,
                          text="эквалайзер появится после загрузки файла",
                          fill=DIM, font=("Segoe UI", 9))
            return
        for i in range(bands):
            x0 = x_start + i * cell_w
            level = max(1, min(rows, round(self.levels[i] * rows)))
            self._column(c, x0 + 1, cell_w - 3, y_start, cell_h, rows, level,
                         dim=not self.enabled)

        for freq in (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000):
            x = x_start + (math.log2(freq / 25.0) * 4 + 0.5) * cell_w
            label = f"{freq // 1000}K" if freq >= 1000 else f"{freq}"
            c.create_text(x, h - 8, text=label, fill=MUTED, font=("Segoe UI", 7))

    def _column(self, c: tk.Canvas, x0: int, width: int, y_start: int, cell_h: int,
                rows: int, level: int, dim: bool) -> None:
        for row in range(level):
            y0 = y_start + (rows - row - 1) * cell_h
            color = self._dim(ORANGE) if dim else ORANGE
            c.create_rectangle(x0 + 1, y0 + 1, x0 + width, y0 + cell_h - 2,
                               fill=color, outline="")

    @staticmethod
    def _dim(color: str) -> str:
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        return "#%02x%02x%02x" % (int(r * 0.45), int(g * 0.45), int(b * 0.45))
