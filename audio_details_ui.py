"""Окно «Подробнее…»: метаданные и анализ аудиофайла."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

import i18n
import video_details as vd
from ui_theme import *      # noqa: F401,F403
from video_details_ui import (disposition_text, fmt_bitrate, fmt_duration,
                              fmt_size, tags_text)


class AudioInfoWindow:
    """Карточка выбранного звукового файла в стиле «О видео…»."""

    def __init__(self, app, path: Path, analysis: dict | None = None):
        self.app = app
        self.path = path
        self.analysis = analysis or {}
        self.details = vd.probe_all(path)
        self.win, self.body, _footer = app._dialog(
            i18n.translate("Подробнее — KeyFlows"), 940, 700,
            resizable=True, modal=False, on_close=self.close,
        )
        self.win.transient(app.root)
        self.win.lift()
        self.win.focus_force()
        self._build_summary()
        self._build_text()
        self._render_details()

    def close(self) -> None:
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    # ---------- каркас ----------
    def _build_summary(self) -> None:
        info = self.details
        fmt = info["format"]
        stream = info["audio"][0] if info["audio"] else {}
        container = fmt.get("format_long_name") or fmt.get("format_name") or "—"
        self.lbl_summary = tk.Label(
            self.body, bg=PANEL, fg=TEXT, anchor="w", justify="left",
            font=("Segoe UI", 10),
            text=(f"{self.path.name} · {fmt_size(self.path.stat().st_size)} · "
                  f"{fmt_duration(fmt.get('duration'))} · {container}"),
        )
        self.lbl_summary.pack(fill="x", pady=(0, 3))
        if stream:
            status = (
                f"{stream.get('codec_name') or '—'} · "
                f"{stream.get('sample_rate') or '—'} Гц · "
                f"{stream.get('channels') or '—'} кан. · "
                f"{fmt_bitrate(float(stream.get('bit_rate') or 0) / 1000)}"
            )
        else:
            status = "—"
        self.lbl_status = tk.Label(
            self.body, bg=PANEL, fg=MUTED, anchor="w", font=("Segoe UI", 9),
            text=i18n.translate(status),
        )
        self.lbl_status.pack(fill="x", pady=(0, 10))

    def _build_text(self) -> None:
        frame = tk.Frame(self.body, bg=BORDER, padx=1, pady=1)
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

    # ---------- строки ----------
    def _heading(self, text: str) -> None:
        if getattr(self, "_has_heading", False):
            self.details_text.insert("end", "\n", "h")
        self._has_heading = True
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
        self.details_text.configure(state="normal")
        self.details_text.delete("1.0", "end")
        self._has_heading = False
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
        self._kv("Теги контейнера", tags_text(fmt.get("tags")))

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

        for number, stream in enumerate(info["video"]):
            # у MP3/FLAC бывает обложка — показываем её отдельным потоком
            self._heading(f"{i18n.translate('ОБЛОЖКА')} #{number} "
                          f"({i18n.translate('поток')} {stream.get('index')})")
            self._kv("Кодек", stream.get("codec_name") or "—")
            self._kv("Разрешение", f"{stream.get('width') or '—'}×"
                                    f"{stream.get('height') or '—'}")
            self._kv("Флаги", disposition_text(stream))
            self._kv("Теги потока", tags_text(stream.get("tags")))

        for number, stream in enumerate(info["subtitle"]):
            self._heading(f"{i18n.translate('СУБТИТРЫ')} #{number} "
                          f"({i18n.translate('поток')} {stream.get('index')})")
            self._kv("Кодек", stream.get("codec_name") or "—")
            self._kv("Язык", (stream.get("tags") or {}).get("language") or "—")
            self._kv("Флаги", disposition_text(stream))
            self._kv("Теги потока", tags_text(stream.get("tags")))

        if info["other"]:
            self._heading(i18n.translate("ДРУГИЕ ПОТОКИ"))
            for stream in info["other"]:
                self._kv(f"#{stream.get('index')}",
                         f"{stream.get('codec_type') or '—'}: "
                         f"{stream.get('codec_name') or '—'}")

        self._heading(i18n.translate("АНАЛИЗ"))
        if self.analysis:
            self._kv("Громкость", f"{float(self.analysis.get('lufs') or 0):+.1f} LUFS")
            self._kv("Речь", f"{float(self.analysis.get('speech_db') or 0):.0f} дБ")
            self._kv("Фон", f"{float(self.analysis.get('noise_floor_db') or 0):.0f} дБ")
            self._kv("Низ (20–120 Гц)",
                     f"{float(self.analysis.get('rumble_pct') or 0):.1f}%")
            self._kv("0,5–3 кГц",
                     f"{float(self.analysis.get('mid_pct') or 0):.1f}%")
            self._kv("3–6 кГц",
                     f"{float(self.analysis.get('presence_pct') or 0):.1f}%")
            self._kv("Сибилянты",
                     f"{float(self.analysis.get('sibilance_pct') or 0):.1f}%")
            self._kv("ВЧ",
                     f"{float(self.analysis.get('high_pct') or 0):.1f}%")
            self._note(i18n.translate(
                "Анализ считается по первым 120 с или по всему файлу, если он короче."))
        else:
            self._note(i18n.translate("Анализ ещё не готов."))
        self.details_text.configure(state="disabled")

    def retranslate(self) -> None:
        """Перестроить тексты окна после смены языка."""
        self.win.title(i18n.translate("Подробнее — KeyFlows"))
        info = self.details
        fmt = info["format"]
        stream = info["audio"][0] if info["audio"] else {}
        container = fmt.get("format_long_name") or fmt.get("format_name") or "—"
        self.lbl_summary.configure(text=(
            f"{self.path.name} · {fmt_size(self.path.stat().st_size)} · "
            f"{fmt_duration(fmt.get('duration'))} · {container}"))
        if stream:
            status = (
                f"{stream.get('codec_name') or '—'} · "
                f"{stream.get('sample_rate') or '—'} Гц · "
                f"{stream.get('channels') or '—'} кан. · "
                f"{fmt_bitrate(float(stream.get('bit_rate') or 0) / 1000)}")
        else:
            status = "—"
        self.lbl_status.configure(text=i18n.translate(status))
        self._render_details()
