"""Окно «О видео…»: подробные метаданные и график битрейта."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import i18n
import video_details as vd
from ui_theme import *      # noqa: F401,F403


def fmt_size(size: int | float) -> str:
    value = float(size or 0)
    if value >= 1024 ** 3:
        return i18n.translate(f"{value / 1024 ** 3:.2f} ГБ")
    if value >= 1024 ** 2:
        return i18n.translate(f"{value / 1024 ** 2:.1f} МБ")
    if value >= 1024:
        return i18n.translate(f"{value / 1024:.0f} КБ")
    return i18n.translate(f"{value:.0f} Б")


def fmt_duration(seconds: float | str | None) -> str:
    try:
        value = float(seconds or 0)
    except (TypeError, ValueError):
        return "—"
    if value >= 3600:
        hours, rest = divmod(value, 3600)
        minutes, secs = divmod(rest, 60)
        return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"
    minutes, secs = divmod(value, 60)
    return f"{int(minutes)}:{secs:05.2f}"


def fmt_bitrate(kbps: float | str | None) -> str:
    try:
        value = float(kbps or 0)
    except (TypeError, ValueError):
        return "—"
    if value <= 0:
        return "—"
    if value >= 1000:
        return i18n.translate(f"{value / 1000:.2f} Мбит/с")
    return i18n.translate(f"{value:.0f} кбит/с")


def fmt_fps(value: float) -> str:
    if not value:
        return "—"
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text or "—"


def level_text(codec: str, level: int | str | None) -> str:
    if level in (None, "", 0, "0"):
        return "—"
    try:
        number = int(level)
    except (TypeError, ValueError):
        return str(level)
    codec = (codec or "").lower()
    if codec == "h264":
        return f"{number / 10:.1f} (level {number})"
    if codec in ("hevc", "h265"):
        return f"{number / 30:.1f} (level {number})"
    return str(number)


def frame_mode_text(mode: str) -> str:
    return i18n.translate({
        "cfr": "CFR — постоянная частота",
        "cfr_interlaced": "CFR — постоянная (чересстрочная)",
        "vfr": "VFR — переменная частота",
    }.get(mode, "—"))


def tags_text(tags: dict | None) -> str:
    if not tags:
        return "—"
    return "; ".join(f"{key}={value}" for key, value in tags.items())


def side_data_text(items: list[dict] | None) -> str:
    if not items:
        return "—"
    parts = []
    for item in items:
        name = str(item.get("side_data_type") or "?")
        details = []
        for key in ("max_content", "max_average", "max_luminance",
                    "min_luminance", "dv_profile", "dv_level"):
            if key in item:
                details.append(f"{key}={item[key]}")
        parts.append(name + (f" ({', '.join(details)})" if details else ""))
    return "; ".join(parts)


def disposition_text(stream: dict) -> str:
    data = stream.get("disposition") or {}
    parts = []
    if data.get("default"):
        parts.append(i18n.translate("по умолчанию"))
    if data.get("forced"):
        parts.append(i18n.translate("принудительно"))
    if data.get("attached_pic"):
        parts.append(i18n.translate("обложка"))
    return ", ".join(parts) or "—"


class VideoInfoWindow:
    """Одно окно на файл; глубокий разбор идёт в фоне."""

    def __init__(self, app, path: Path):
        self.app = app
        self.path = path
        self.closed = False
        self.scan: dict | None = None
        self.details = vd.probe_all(path)
        self._scan_queue: queue.Queue = queue.Queue()
        self._scan_worker: threading.Thread | None = None
        self.win, self.body, _footer = app._dialog(
            i18n.translate("О видео — KeyFlows"), 1080, 760,
            resizable=True, modal=False, on_close=self.close,
        )
        self.win.transient(app.root)
        self.win.lift()
        self.win.focus_force()
        self._build_summary()
        self._build_tabs()
        self._render_details()
        self._start_scan()

    # ---------- каркас ----------
    def _build_summary(self) -> None:
        info = self.details
        stream = info["video"][0] if info["video"] else {}
        mode = frame_mode_text(vd.frame_mode(stream).get("mode", "unknown"))
        self.lbl_summary = tk.Label(
            self.body, bg=PANEL, fg=TEXT, anchor="w", justify="left",
            font=("Segoe UI", 10),
            text=(f"{self.path.name} · {fmt_size(self.path.stat().st_size)} · "
                  f"{fmt_duration(info['format'].get('duration'))} · "
                  f"{info['format'].get('format_long_name') or '—'}"),
        )
        self.lbl_summary.pack(fill="x", pady=(0, 3))
        self.lbl_status = tk.Label(
            self.body, bg=PANEL, fg=MUTED, anchor="w",
            font=("Segoe UI", 9),
            text=f"{i18n.translate('Режим кадров')}: {mode} · "
                 f"{i18n.translate('Считаю пакеты…')}",
        )
        self.lbl_status.pack(fill="x", pady=(0, 10))

    def _build_tabs(self) -> None:
        self.tabbar = tk.Frame(self.body, bg=PANEL)
        self.tabbar.pack(fill="x", pady=(0, 8))
        self.tab_buttons = []
        for index, label in enumerate(("Основное", "Битрейт", "GOP")):
            button = tk.Button(
                self.tabbar, text=i18n.translate(label), relief="flat", bd=0,
                bg=PANEL, fg=MUTED, activebackground=PANEL2,
                activeforeground=TEXT, font=("Segoe UI", 10),
                padx=14, pady=7, cursor="hand2",
                command=lambda value=index: self._select_tab(value),
            )
            button.pack(side="left")
            self.tab_buttons.append(button)
        self.pages = []
        for index in range(3):
            page = tk.Frame(self.body, bg=PANEL)
            self.pages.append(page)
            if index == 0:
                self._build_details_page(page)
            elif index == 1:
                self._build_bitrate_page(page)
            else:
                self._build_gop_page(page)
        self._select_tab(0)

    def _select_tab(self, index: int) -> None:
        for position, page in enumerate(self.pages):
            if position == index:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        for position, button in enumerate(self.tab_buttons):
            if position == index:
                button.configure(bg=PANEL2, fg=ACCENT)
            else:
                button.configure(bg=PANEL, fg=MUTED)
        if index == 1 and self.scan is not None:
            self._draw_graph()
        if index == 2 and self.scan is not None:
            self._render_gop()

    def _build_details_page(self, page: tk.Frame) -> None:
        frame = tk.Frame(page, bg=BORDER, padx=1, pady=1)
        frame.pack(fill="both", expand=True)
        self.details_text = tk.Text(
            frame, wrap="word", relief="flat", bd=0, bg="#171a1f", fg=TEXT,
            font=("Segoe UI", 10), padx=14, pady=12, spacing1=2, spacing3=2,
            insertbackground=TEXT, highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.details_text.yview)
        self.details_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.details_text.pack(side="left", fill="both", expand=True)
        self.details_text.tag_configure(
            "h", foreground=ACCENT, font=("Segoe UI", 11, "bold"),
            spacing1=10, spacing3=3,
        )
        self.details_text.tag_configure("k", foreground=MUTED)
        self.details_text.tag_configure("v", foreground=TEXT)
        self.details_text.tag_configure(
            "note", foreground=MUTED, font=("Segoe UI", 9), spacing1=6,
        )
        self.details_text.configure(state="disabled")

    def _build_bitrate_page(self, page: tk.Frame) -> None:
        self.graph = tk.Canvas(page, bg="#171a1f", height=360,
                               highlightthickness=0)
        self.graph.pack(fill="both", expand=True)
        self.graph.bind("<Configure>", lambda _e: self._draw_graph())
        self.lbl_bitrate = tk.Label(page, bg=PANEL, fg=MUTED, anchor="w",
                                    justify="left", font=("Segoe UI", 9),
                                    text=i18n.translate("Считаю пакеты…"))
        self.lbl_bitrate.pack(fill="x", pady=(8, 0))

    def _build_gop_page(self, page: tk.Frame) -> None:
        self.lbl_gop_summary = tk.Label(
            page, bg=PANEL, fg=TEXT, anchor="w", justify="left",
            font=("Segoe UI", 9), text=i18n.translate("Считаю пакеты…"),
        )
        self.lbl_gop_summary.pack(fill="x", pady=(0, 6))
        frame = tk.Frame(page, bg=BORDER, padx=1, pady=1)
        frame.pack(fill="both", expand=True)
        self.gop_text = tk.Text(
            frame, wrap="none", relief="flat", bd=0, bg="#171a1f", fg=TEXT,
            font=("Consolas", 9), padx=10, pady=8,
            insertbackground=TEXT, highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.gop_text.yview)
        self.gop_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.gop_text.pack(side="left", fill="both", expand=True)
        self.gop_text.insert("1.0", i18n.translate("Считаю пакеты…"))
        self.gop_text.configure(state="disabled")

    # ---------- основная вкладка ----------
    def _heading(self, text: str) -> None:
        if getattr(self, "_details_has_heading", False):
            self.details_text.insert("end", "\n", "h")
        self._details_has_heading = True
        self.details_text.insert("end", text + "\n", "h")

    def _kv(self, label: str, value) -> None:
        self.details_text.insert("end", f"{i18n.translate(label)}: ", "k")
        text = str(value)
        if "\\" not in text and "://" not in text:
            text = i18n.translate(text)
        self.details_text.insert("end", text + "\n", "v")

    def _note(self, text: str) -> None:
        self.details_text.insert("end", "\n" + text + "\n", "note")

    def _render_details(self) -> None:
        info = self.details
        fmt = info["format"]
        tags = fmt.get("tags") or {}
        self.details_text.configure(state="normal")
        self.details_text.delete("1.0", "end")
        self._details_has_heading = False
        self._heading(i18n.translate("ФАЙЛ"))
        self._kv("Имя", self.path.name)
        self._kv("Путь", str(self.path))
        self._kv("Размер", fmt_size(self.path.stat().st_size))
        self._kv("Длительность", fmt_duration(fmt.get("duration")))
        self._kv("Общий битрейт", fmt_bitrate(
            float(fmt.get("bit_rate") or 0) / 1000))
        container = fmt.get("format_long_name") or fmt.get("format_name") or "—"
        if fmt.get("format_name"):
            container += f" ({fmt['format_name']})"
        self._kv("Контейнер", container)
        self._kv("Потоков", len(info["streams"]))
        self._kv("Теги контейнера", tags_text(tags))

        for number, stream in enumerate(info["video"]):
            self._heading(f"{i18n.translate('ВИДЕО')} #{number} "
                          f"({i18n.translate('поток')} {stream.get('index')})")
            self._kv("Кодек", f"{stream.get('codec_name') or '—'} "
                              f"({stream.get('codec_long_name') or '—'})")
            self._kv("Профиль", stream.get("profile") or "—")
            self._kv("Уровень", level_text(stream.get("codec_name"), stream.get("level")))
            self._kv("Разрешение", f"{stream.get('width') or '—'}×{stream.get('height') or '—'}")
            self._kv("Соотношение сторон", (
                f"SAR {stream.get('sample_aspect_ratio') or '—'}, "
                f"DAR {stream.get('display_aspect_ratio') or '—'}"))
            mode = vd.frame_mode(stream)
            self._kv("Средняя частота кадров", f"{fmt_fps(mode['avg_rate'])} к/с")
            self._kv("Базовая частота", f"{fmt_fps(mode['r_rate'])} к/с")
            self._kv("Режим кадров", frame_mode_text(mode["mode"]))
            self._kv("Развёртка", vd.field_order_text(mode["field_order"]))
            pixel = vd.pixel_info(stream)
            self._kv("Пиксельный формат", pixel["pix_fmt"])
            self._kv("Битность", f"{pixel['bits']} бит" if pixel["bits"] else "—")
            self._kv("Субдискретизация", pixel["chroma"])
            hdr = vd.hdr_info(stream, info.get("frame_side_data"))
            self._kv("Цвет", (
                f"range={hdr['range'] or '—'}, space={hdr['space'] or '—'}, "
                f"transfer={hdr['transfer'] or '—'}, primaries={hdr['primaries'] or '—'}, "
                f"chroma={hdr['chroma_location'] or '—'}"))
            self._kv("HDR", hdr["label"])
            if hdr["side_data"]:
                self._kv("Метаданные HDR", side_data_text(hdr["side_data"]))
            self._kv("Битрейт потока", fmt_bitrate(
                float(stream.get("bit_rate") or 0) / 1000))
            self._kv("Кадров", stream.get("nb_frames") or "—")
            self._kv("Флаги", disposition_text(stream))
            self._kv("Теги потока", tags_text(stream.get("tags")))

        for number, stream in enumerate(info["audio"]):
            self._heading(f"{i18n.translate('АУДИО')} #{number} "
                          f"({i18n.translate('поток')} {stream.get('index')})")
            self._kv("Кодек", f"{stream.get('codec_name') or '—'} "
                              f"({stream.get('codec_long_name') or '—'})")
            self._kv("Профиль", stream.get("profile") or "—")
            self._kv("Каналы", f"{stream.get('channels') or '—'} "
                               f"({stream.get('channel_layout') or '—'})")
            self._kv("Частота", f"{stream.get('sample_rate') or '—'} Гц")
            self._kv("Битрейт", fmt_bitrate(
                float(stream.get("bit_rate") or 0) / 1000))
            self._kv("Формат сэмплов", stream.get("sample_fmt") or "—")
            self._kv("Биты", stream.get("bits_per_sample") or
                     stream.get("bits_per_raw_sample") or "—")
            self._kv("Язык", (stream.get("tags") or {}).get("language") or "—")
            self._kv("Название", (stream.get("tags") or {}).get("title") or "—")
            self._kv("Флаги", disposition_text(stream))
            self._kv("Теги потока", tags_text(stream.get("tags")))

        for number, stream in enumerate(info["subtitle"]):
            self._heading(f"{i18n.translate('СУБТИТРЫ')} #{number} "
                          f"({i18n.translate('поток')} {stream.get('index')})")
            self._kv("Кодек", f"{stream.get('codec_name') or '—'} "
                              f"({stream.get('codec_long_name') or '—'})")
            self._kv("Язык", (stream.get("tags") or {}).get("language") or "—")
            self._kv("Название", (stream.get("tags") or {}).get("title") or "—")
            self._kv("Флаги", disposition_text(stream))
            self._kv("Теги потока", tags_text(stream.get("tags")))

        if info["other"]:
            self._heading(i18n.translate("ДРУГИЕ ПОТОКИ"))
            for stream in info["other"]:
                self._kv(f"#{stream.get('index')}",
                         f"{stream.get('codec_type') or '—'}: "
                         f"{stream.get('codec_name') or '—'}")

        self._note(i18n.translate(
            "GOP считается по ключевым пакетам; типы I/P/B не декодируются. "
            "CFR/VFR определяется по avg_frame_rate/r_frame_rate и признаку "
            "чересстрочности."))
        self.details_text.configure(state="disabled")

    # ---------- битрейт ----------
    def _start_scan(self) -> None:
        self._scan_worker = threading.Thread(target=self._scan, daemon=True)
        self._scan_worker.start()
        self.win.after(150, self._poll_scan)

    def _scan(self) -> None:
        try:
            duration = float(self.details["format"].get("duration") or 0)
            self._scan_queue.put(("done", vd.scan_packets(self.path, duration)))
        except Exception as exc:                       # noqa: BLE001
            self._scan_queue.put(("error", str(exc)))

    def _poll_scan(self) -> None:
        if self.closed or not self.win.winfo_exists():
            return
        try:
            kind, payload = self._scan_queue.get_nowait()
        except queue.Empty:
            self.win.after(150, self._poll_scan)
            return
        if kind == "done":
            self.scan = payload
            self.lbl_bitrate.configure(text=(
                f"{i18n.translate('Видео')}: "
                f"{i18n.translate('средний')} {fmt_bitrate(payload['avg_video_kbps'])} · "
                f"{i18n.translate('пик')} "
                f"{fmt_bitrate(max(bar['kbps'] for bar in payload['bars']))} · "
                f"{i18n.translate('шаг')} {payload['bin_seconds']} {i18n.translate('с')}"))
            self.lbl_status.configure(text=(
                f"{i18n.translate('Режим кадров')}: "
                f"{frame_mode_text(vd.frame_mode(self.details['video'][0] if self.details['video'] else {}).get('mode', 'unknown'))} · "
                f"{i18n.translate('Пакеты')}: {payload['packets']} · "
                f"{i18n.translate('ключевых кадров')}: {payload['keyframes']}"))
            self._draw_graph()
            self._render_gop()
        else:
            message = f"{i18n.translate('Ошибка анализа')}: {payload}"
            self.lbl_status.configure(text=message)
            self.lbl_bitrate.configure(text=message)
            self.lbl_gop_summary.configure(text=message)

    def _draw_graph(self) -> None:
        canvas = self.graph
        canvas.delete("all")
        if self.scan is None:
            canvas.create_text(20, 20, anchor="nw", fill=MUTED,
                               text=i18n.translate("Считаю пакеты…"))
            return
        width = max(canvas.winfo_width(), 600)
        height = max(canvas.winfo_height(), 260)
        left, right, top, bottom = 74, 18, 18, 34
        plot_w = max(1, width - left - right)
        plot_h = max(1, height - top - bottom)
        bars = self.scan["bars"]
        peak = max((bar["kbps"] for bar in bars), default=0.0) or 1.0
        for index in range(5):
            y = top + plot_h * index / 4
            canvas.create_line(left, y, left + plot_w, y, fill=BORDER)
            canvas.create_text(left - 8, y, anchor="e", fill=MUTED,
                               font=("Segoe UI", 8),
                               text=fmt_bitrate(peak * (4 - index) / 4))
        if bars:
            count = len(bars)
            bar_w = plot_w / count
            for index, bar in enumerate(bars):
                x0 = left + index * bar_w
                x1 = max(x0 + 0.6, x0 + bar_w - 0.6)
                y = top + plot_h - min(1.0, bar["kbps"] / peak) * plot_h
                canvas.create_rectangle(x0, y, x1, top + plot_h,
                                        fill=ACCENT, outline="")
        average = self.scan["avg_video_kbps"]
        y_avg = top + plot_h - min(1.0, average / peak) * plot_h
        canvas.create_line(left, y_avg, left + plot_w, y_avg, fill=BLUE, width=1)
        canvas.create_text(left, height - 8, anchor="w", fill=MUTED,
                           font=("Segoe UI", 8), text="0:00")
        canvas.create_text(left + plot_w / 2, height - 8, anchor="center",
                           fill=MUTED, font=("Segoe UI", 8),
                           text=fmt_duration(self.scan["duration"] / 2))
        canvas.create_text(left + plot_w, height - 8, anchor="e", fill=MUTED,
                           font=("Segoe UI", 8),
                           text=fmt_duration(self.scan["duration"]))

    # ---------- GOP ----------
    def _render_gop(self) -> None:
        if self.scan is None:
            return
        scan = self.scan
        gops = scan["gops"]
        line = (
            f"{i18n.translate('Ключевых кадров')}: {scan['keyframes']} · "
            f"{i18n.translate('Пакетов')}: {scan['packets']} · "
            f"{i18n.translate('Средний GOP')}: "
            f"{scan['gop_duration']['avg']:.3f} с "
            f"({i18n.translate('мин')} {scan['gop_duration']['min']:.3f}, "
            f"{i18n.translate('макс')} {scan['gop_duration']['max']:.3f})"
        )
        line = i18n.translate(line)
        self.lbl_gop_summary.configure(text=line)
        self.gop_text.configure(state="normal")
        self.gop_text.delete("1.0", "end")
        if not gops:
            self.gop_text.insert("1.0", i18n.translate("ключевые кадры не найдены"))
        else:
            self.gop_text.insert(
                "1.0",
                f"{'#':>5}  {i18n.translate('начало'):>9}  "
                f"{i18n.translate('длительность'):>11}  "
                f"{i18n.translate('пакетов'):>8}  "
                f"{i18n.translate('размер'):>10}  {i18n.translate('кбит/с'):>8}\n",
            )
            limit = min(len(gops), 1000)
            for gop in gops[:limit]:
                self.gop_text.insert(
                    "end",
                    f"{gop['index']:>5}  {gop['start']:>9.3f}  "
                    f"{gop['duration']:>11.3f}  {gop['packets']:>8}  "
                    f"{fmt_size(gop['bytes']):>10}  {gop['kbps']:>8.0f}\n",
                )
            if len(gops) > limit:
                self.gop_text.insert(
                    "end",
                    f"\n{i18n.translate('показаны первые')} {limit} "
                    f"{i18n.translate('из')} {len(gops)}\n",
                )
        self.gop_text.configure(state="disabled")

    def retranslate(self) -> None:
        """Перестроить тексты окна после смены языка."""
        self.win.title(i18n.translate("О видео — KeyFlows"))
        for button, label in zip(self.tab_buttons, ("Основное", "Битрейт", "GOP")):
            button.configure(text=i18n.translate(label))
        info = self.details
        fmt = info["format"]
        self.lbl_summary.configure(text=(
            f"{self.path.name} · {fmt_size(self.path.stat().st_size)} · "
            f"{fmt_duration(fmt.get('duration'))} · "
            f"{fmt.get('format_long_name') or '—'}"))
        stream = info["video"][0] if info["video"] else {}
        mode = frame_mode_text(vd.frame_mode(stream).get("mode", "unknown"))
        if self.scan is None:
            self.lbl_status.configure(text=(
                f"{i18n.translate('Режим кадров')}: {mode} · "
                f"{i18n.translate('Считаю пакеты…')}"))
            self.lbl_bitrate.configure(text=i18n.translate("Считаю пакеты…"))
            self.lbl_gop_summary.configure(text=i18n.translate("Считаю пакеты…"))
            self.gop_text.configure(state="normal")
            self.gop_text.delete("1.0", "end")
            self.gop_text.insert("1.0", i18n.translate("Считаю пакеты…"))
            self.gop_text.configure(state="disabled")
        else:
            payload = self.scan
            self.lbl_bitrate.configure(text=(
                f"{i18n.translate('Видео')}: "
                f"{i18n.translate('средний')} {fmt_bitrate(payload['avg_video_kbps'])} · "
                f"{i18n.translate('пик')} "
                f"{fmt_bitrate(max(bar['kbps'] for bar in payload['bars']))} · "
                f"{i18n.translate('шаг')} {payload['bin_seconds']} {i18n.translate('с')}"))
            self.lbl_status.configure(text=(
                f"{i18n.translate('Режим кадров')}: {mode} · "
                f"{i18n.translate('Пакеты')}: {payload['packets']} · "
                f"{i18n.translate('ключевых кадров')}: {payload['keyframes']}"))
            self._draw_graph()
            self._render_gop()
        self._render_details()

    # ---------- закрытие ----------
    def close(self) -> None:
        self.closed = True
        try:
            if self.win.winfo_exists():
                self.win.destroy()
        except tk.TclError:
            pass
