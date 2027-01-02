"""Вкладка «Улучшение»: одна картинка со шторкой «до/после» и один запуск.

Здесь только интерфейс. Всю работу с Topaz tvai_up и прогрессом берёт на себя
upscale_core.py. Страница лежит поверх основного рабочего места KeyFlows и
показывает его снова при переключении вкладки.
"""
from __future__ import annotations

import os
import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2
from PIL import Image, ImageTk
from tkinterdnd2 import DND_FILES

import audio_core as core
import color_grade as cgrade
import color_studio as cstudio
import free_models as fm
import upscale_core as uc
import video_core as vcore
from ui_theme import (BG, BG_BOTTOM, BG_TOP, PANEL, PANEL2, TEXT, MUTED, ACCENT,
                      ACCENT_HOVER, BORDER, BLUE, GREEN, ORANGE, DIM, STOP_COLOR,
                      STOP_HOVER)
from ui_widgets import Card, ProgressBar, Slider, Tooltip, pipette_icon

VIEW_BG = "#0b0d12"
COLOR_NAMES_EN = {
    "temperature": "Temperature", "tint": "Tint", "saturation": "Saturation",
    "brightness": "Exposure", "contrast": "Contrast", "highlights": "Highlights",
    "shadows": "Shadows", "whites": "Whites", "blacks": "Blacks",
    "red": "Red", "green": "Green", "blue": "Blue",
}


def _clock(seconds: float, tenths: bool = False) -> str:
    seconds = max(0.0, float(seconds))
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if tenths:
        return f"{h}:{m:02d}:{s:02d}.{int((seconds - total) * 10)}" if h else \
            f"{m:02d}:{s:02d}.{int((seconds - total) * 10)}"
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _eta_text(seconds: float) -> str:
    if seconds is None or seconds < 0 or seconds != seconds:
        return "…"
    if seconds < 60:
        return f"{max(1, int(round(seconds)))} с"
    if seconds < 3600:
        return f"{max(1, int(round(seconds / 60)))} мин"
    hours = int(seconds // 3600)
    minutes = int(round((seconds - hours * 3600) / 60))
    return f"{hours} ч {minutes} мин"


class EnhancerPage:
    PREVIEW_SECONDS = 5.0

    def __init__(self, app) -> None:
        self.app = app
        self.source: Path | None = None
        self.info: dict | None = None
        self.model_key: str = uc.DEFAULT_MODEL_KEY
        self.model_var = tk.StringVar(value="")
        self.model_source: str = "topaz"       # topaz | free
        self.free_key: str = fm.DEFAULT_MODEL_KEY
        self.free_var = tk.StringVar(value="")
        self._free_map: dict[str, str] = {}
        self._topaz_ok: bool = False
        self._topaz_found: tuple[Path, Path] | None = None
        self._topaz_missing: set[str] = set()
        self._free_ready: bool = False
        self.range_mode = tk.StringVar(value="full")
        self.range_start_var = tk.StringVar(value="00:00")
        self.range_end_var = tk.StringVar(value="")
        self.position = 0.0
        self.preview_span = self.PREVIEW_SECONDS
        self.preview_frames = 1
        self.total_frames = 1
        self.preview_valid = False
        self.original_pil: Image.Image | None = None
        self.enhanced_pil: Image.Image | None = None
        # Сырой кадр после ИИ остаётся в enhanced_pil; здесь — он же после
        # цветокоррекции, которую показывает правая часть шторки.
        self._display_enhanced_pil: Image.Image | None = None
        self.split = 0.5
        self.result_path: Path | None = None
        self.color_params: dict[str, int] = {key: 0 for key in cgrade.ENHANCE_PARAMS}
        self.wb_gains: tuple[float, float, float] | None = None
        self.studio_grade = cstudio.fresh()
        self._color_programmatic = False
        self._color_pick_mode = False
        self._color_open = False
        self._color_sliders: dict[str, Slider] = {}
        self._color_values: dict[str, tk.Label] = {}
        self._color_names: dict[str, tk.Label] = {}
        self._color_groups: list[tk.Label] = []
        self._grade_timer = None
        self._grade_token = 0
        self._grade_pending = False
        self._grade_thread: threading.Thread | None = None

        self.busy_kind: str | None = None
        self._job: uc.RenderJob | None = None
        self._job_meta: dict | None = None
        self._job_thread: threading.Thread | None = None
        self._worker_done = False
        self._stop_requested = False
        self.batch_items: list[dict] = []
        self.batch_running = False
        self.batch_stop_requested = False
        self.batch_stop_after_current = False
        self.batch_index = 0
        self.batch_settings: dict | None = None
        self.batch_window = None
        self.events: queue.Queue = queue.Queue()
        self._poll_id = None
        self._refresh_timer = None
        self._configure_timer = None
        self._alive = True
        self._programmatic = False
        self._dragging = False
        self._model_map: dict[str, str] = {}
        self._display_cache = None
        self._display_images = None
        self._view_rect: tuple[int, int, int, int] | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._font_title = ("Segoe UI", 20, "bold")
        self._font_big = ("Segoe UI", 12, "bold")
        self._font_btn = ("Segoe UI", 10, "bold")
        self._build()
        self._refresh_model_availability()
        self._bind_dnd()
        self.retranslate()
        self._update_controls()
        self._draw_file_bar()

    # ------------------------------------------------------------------ язык
    def _t(self, ru: str, en: str) -> str:
        return en if getattr(self.app, "lang", "ru") == "en" else ru

    def retranslate(self) -> None:
        self.lbl_title.configure(text=self._t("Улучшайзер видео", "Video enhancer"))
        self.lbl_subtitle.configure(text=self._t(
            "Локальное улучшение деталей. Оригинал не меняется — результат сохраняется рядом.",
            "Local detail enhancement. The original stays untouched — the result is saved next to it."))
        self.lbl_model.configure(text=self._t("TOPAZ VIDEO", "TOPAZ VIDEO"))
        self.lbl_free_model.configure(text=self._t("БЕСПЛАТНЫЕ · REAL-ESRGAN", "FREE · REAL-ESRGAN"))
        self.btn_topaz_help.configure(text=self._t("Как установить", "How to install"))
        self.btn_topaz_recheck.configure(text=self._t("Проверить", "Check"))
        self.btn_free_manage.configure(text=self._t(
            "Кодеки → модели…", "Codecs → models…"))
        self.lbl_range.configure(text=self._t("Рендер:", "Render:"))
        self.radio_full.configure(text=self._t("весь ролик", "whole video"))
        self.radio_part.configure(text=self._t("отрезок:", "range:"))
        self.lbl_range_from.configure(text=self._t("с", "from"))
        self.lbl_range_to.configure(text=self._t("по", "to"))
        self._fill_models()
        self._fill_free_models()
        self._update_model_visuals()
        self.btn_choose.configure(text=self._t("Выбрать видео", "Choose video"))
        self.btn_batch.configure(text=self._t("Пакетная очередь…", "Batch queue…"))
        self.lbl_position.configure(text=self._t("Момент для сравнения", "Compare at"))
        self.lbl_color_title.configure(text=self._t("Цвет и свет", "Colour & light"))
        self.btn_color_reset.configure(text=self._t("Сбросить", "Reset"))
        if hasattr(self, "btn_color_studio"):
            self.btn_color_studio.configure(text=self._t("Цветокоррекция…", "Color grading…"))
        self.lbl_color_sub.configure(text=self._t(
            "Слева оригинал не меняется. Поправки применяются к улучшенному кадру справа и ко всему видео.",
            "The original on the left stays untouched. Corrections apply to the enhanced frame on the right and to the whole video."))
        self.lbl_color_wb.configure(text=self._t("Баланс белого", "White balance"))
        self.btn_color_wb_reset.configure(text=self._t("Убрать", "Clear"))
        for heading, title in zip(self._color_groups,
                                  (self._t("Цвет", "Colour"), self._t("Освещение", "Light"))):
            heading.configure(text=title)
        lang = getattr(self.app, "lang", "ru")
        for key, label in self._color_names.items():
            label.configure(text=COLOR_NAMES_EN.get(key, key) if lang == "en"
                            else cgrade.ENHANCE_TITLES[key])
        self._refresh_color_button()
        self._refresh_color_controls()
        self._update_controls()
        self._update_position_label()
        self._draw_file_bar()
        self._redraw_view()

    # ------------------------------------------------------------- построение
    def _button(self, parent, text: str, command, kind: str = "secondary") -> tk.Button:
        bg = ACCENT if kind == "primary" else (STOP_COLOR if kind == "danger" else PANEL2)
        active = ACCENT_HOVER if kind == "primary" else (STOP_HOVER if kind == "danger" else BORDER)
        fg = "#17191d" if kind == "primary" else "#ffffff" if kind == "danger" else TEXT
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         bg=bg, fg=fg, activebackground=active, activeforeground=fg,
                         disabledforeground="#8f806d", font=("Segoe UI", 10, "bold"),
                         padx=20, pady=10, cursor="hand2", highlightthickness=0,
                         takefocus=0)

    def _build(self) -> None:
        self.frame = tk.Frame(self.app.root, bg=BG)
        # Верхняя строка: название слева, выбор модели справа.
        head = tk.Frame(self.frame, bg=BG)
        head.pack(fill="x", padx=28, pady=(12, 6))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self.lbl_title = tk.Label(left, text="Улучшайзер видео", bg=BG, fg=TEXT,
                                  font=self._font_title, anchor="w")
        self.lbl_title.pack(anchor="w")
        self.lbl_subtitle = tk.Label(left, text="", bg=BG, fg=MUTED,
                                     font=("Segoe UI", 10), anchor="w", justify="left")
        self.lbl_subtitle.pack(anchor="w", pady=(3, 0))
        right = tk.Frame(head, bg=BG)
        right.pack(side="right", anchor="ne", padx=(18, 0))
        cols = tk.Frame(right, bg=BG)
        cols.pack(fill="x")
        self._top_col = tk.Frame(cols, bg=BG)
        self._top_col.pack(side="left", anchor="n")
        topbar = tk.Frame(self._top_col, bg=BG)
        topbar.pack(fill="x")
        self.lbl_model = tk.Label(topbar, text="TOPAZ VIDEO", bg=BG, fg=ACCENT,
                                  font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_model.pack(side="left")
        self.btn_topaz_help = tk.Button(
            topbar, text="Как установить", relief="flat", bd=0, bg=BG, fg=MUTED,
            activebackground=BG, activeforeground=ACCENT_HOVER, cursor="hand2",
            font=("Segoe UI", 8), padx=5, pady=0, command=lambda: self.app._show_help())
        self.btn_topaz_help.pack(side="right")
        self.btn_topaz_recheck = tk.Button(
            topbar, text="Проверить", relief="flat", bd=0, bg=BG, fg=MUTED,
            activebackground=BG, activeforeground=ACCENT_HOVER, cursor="hand2",
            font=("Segoe UI", 8), padx=5, pady=0, command=self._refresh_model_availability)
        self.btn_topaz_recheck.pack(side="right")
        self.combo_model = ttk.Combobox(self._top_col, textvariable=self.model_var, state="readonly",
                                        width=42, font=("Segoe UI", 10))
        self.combo_model.pack(fill="x", pady=(2, 1))
        self.combo_model.bind("<<ComboboxSelected>>", self._on_model_selected)
        self.lbl_model_hint = tk.Label(self._top_col, text="", bg=BG, fg=MUTED,
                                       font=("Segoe UI", 9), anchor="w", justify="left",
                                       wraplength=340)
        self.lbl_model_hint.pack(anchor="w", pady=(1, 0))
        self._free_col = tk.Frame(cols, bg=BG)
        self._free_col.pack(side="left", anchor="n", padx=(18, 0))
        freebar = tk.Frame(self._free_col, bg=BG)
        freebar.pack(fill="x")
        self.lbl_free_model = tk.Label(freebar, text="БЕСПЛАТНЫЕ · REAL-ESRGAN", bg=BG,
                                       fg=BLUE, font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_free_model.pack(side="left")
        self.btn_free_manage = tk.Button(
            freebar, text="Кодеки → модели…", relief="flat", bd=0, bg=BG, fg=MUTED,
            activebackground=BG, activeforeground=ACCENT_HOVER, cursor="hand2",
            font=("Segoe UI", 8), padx=5, pady=0, command=self._show_free_manager)
        self.btn_free_manage.pack(side="right")
        self.combo_free = ttk.Combobox(self._free_col, textvariable=self.free_var, state="readonly",
                                       width=42, font=("Segoe UI", 10))
        self.combo_free.pack(fill="x", pady=(2, 1))
        self.combo_free.bind("<<ComboboxSelected>>", self._on_free_model_selected)
        self.lbl_free_hint = tk.Label(self._free_col, text="", bg=BG, fg=MUTED,
                                      font=("Segoe UI", 9), anchor="w", justify="left",
                                      wraplength=340)
        self.lbl_free_hint.pack(anchor="w", pady=(1, 0))
        self._tooltip_topaz_combo = Tooltip(self.combo_model, self._t(
            "Локальные модели улучшения из установленного Topaz Video. Iris Medium выбран по умолчанию.",
            "Local enhancement models from the installed Topaz Video. Iris Medium is the default."))
        self._tooltip_free_combo = Tooltip(self.combo_free, self._t(
            "Бесплатные открытые модели Real-ESRGAN. Работают без Topaz, но медленно и могут менять мелкий текст.",
            "Free open Real-ESRGAN models. They work without Topaz, but are slow and may redraw small text."))

        # Строка выбранного файла / область перетаскивания.
        self.file_card = Card(self.frame)
        self.file_card.pack(fill="x", padx=28, pady=(2, 8))
        self.file_canvas = tk.Canvas(self.file_card, height=58, bg=PANEL,
                                     highlightthickness=0, cursor="hand2")
        self.file_canvas.pack(side="left", fill="x", expand=True, padx=(14, 4), pady=4)
        self.file_canvas.bind("<Configure>", lambda _e: self._draw_file_bar())
        self.file_canvas.bind("<Button-1>", lambda _e: self._choose_file())
        self.btn_choose = self._button(self.file_card, "Выбрать видео", self._choose_file)
        self.btn_choose.pack(side="right", padx=(4, 12), pady=8)

        # Большая картинка: оригинал слева, улучшенный кадр справа, граница двигается.
        self.viewer_card = Card(self.frame)
        self.viewer_card.pack(fill="both", expand=True, padx=28, pady=(0, 8))
        self.canvas = tk.Canvas(self.viewer_card, bg=VIEW_BG, highlightthickness=0,
                                bd=0, cursor="arrow")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Button-1>", self._on_picture_down)
        self.canvas.bind("<B1-Motion>", self._on_picture_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_picture_up)
        self.canvas.bind("<Motion>", self._on_picture_hover)

        posbar = tk.Frame(self.viewer_card, bg=PANEL)
        posbar.pack(fill="x", padx=16, pady=(2, 7))
        self.lbl_position = tk.Label(posbar, text="Момент для сравнения", bg=PANEL,
                                     fg=MUTED, font=("Segoe UI", 9))
        self.lbl_position.pack(side="left")
        self.scale_pos = tk.Scale(posbar, from_=0.0, to=0.0, orient="horizontal",
                                  showvalue=False, resolution=0.1, command=self._on_position_change,
                                  bg=ACCENT, activebackground=ACCENT_HOVER, troughcolor=PANEL2,
                                  highlightthickness=0, bd=0, relief="flat", sliderrelief="flat",
                                  sliderlength=22, width=14, takefocus=0, cursor="hand2")
        self.scale_pos.pack(side="left", fill="x", expand=True, padx=(10, 10))
        self.lbl_moment = tk.Label(posbar, text="", bg=PANEL, fg=TEXT,
                                   font=("Segoe UI", 9, "bold"), width=14, anchor="e")
        self.lbl_moment.pack(side="right")
        self._tooltip_pos = Tooltip(self.scale_pos, self._t(
            "Выберите любой момент ролика. Для пробы будет улучшено 5 секунд от этой точки.",
            "Pick any point in the video. A five-second sample starting there will be enhanced."))

        rangebar = tk.Frame(self.viewer_card, bg=PANEL)
        rangebar.pack(fill="x", padx=16, pady=(0, 6))
        self.lbl_range = tk.Label(rangebar, text="Рендер:", bg=PANEL, fg=MUTED,
                                  font=("Segoe UI", 9, "bold"))
        self.lbl_range.pack(side="left")
        self.radio_full = tk.Radiobutton(
            rangebar, text="весь ролик", variable=self.range_mode, value="full",
            command=self._on_range_change, bg=PANEL, fg=TEXT, activebackground=PANEL,
            activeforeground=ACCENT, selectcolor=PANEL2, highlightthickness=0,
            font=("Segoe UI", 9), bd=0, padx=2, cursor="hand2")
        self.radio_full.pack(side="left", padx=(5, 4))
        self.radio_part = tk.Radiobutton(
            rangebar, text="отрезок:", variable=self.range_mode, value="part",
            command=self._on_range_change, bg=PANEL, fg=TEXT, activebackground=PANEL,
            activeforeground=ACCENT, selectcolor=PANEL2, highlightthickness=0,
            font=("Segoe UI", 9), bd=0, padx=2, cursor="hand2")
        self.radio_part.pack(side="left", padx=(0, 4))
        self.lbl_range_from = tk.Label(rangebar, text="с", bg=PANEL, fg=MUTED,
                                       font=("Segoe UI", 9))
        self.lbl_range_from.pack(side="left")
        self.entry_range_start = tk.Entry(
            rangebar, textvariable=self.range_start_var, width=8, justify="center",
            bg=PANEL2, fg=TEXT, disabledbackground=PANEL, disabledforeground=DIM,
            insertbackground=TEXT, relief="flat", bd=2, font=("Consolas", 9))
        self.entry_range_start.pack(side="left", padx=(3, 6))
        self.lbl_range_to = tk.Label(rangebar, text="по", bg=PANEL, fg=MUTED,
                                     font=("Segoe UI", 9))
        self.lbl_range_to.pack(side="left")
        self.entry_range_end = tk.Entry(
            rangebar, textvariable=self.range_end_var, width=8, justify="center",
            bg=PANEL2, fg=TEXT, disabledbackground=PANEL, disabledforeground=DIM,
            insertbackground=TEXT, relief="flat", bd=2, font=("Consolas", 9))
        self.entry_range_end.pack(side="left", padx=(3, 8))
        self.lbl_range_info = tk.Label(rangebar, text="", bg=PANEL, fg=MUTED,
                                       font=("Segoe UI", 8), anchor="w")
        self.lbl_range_info.pack(side="left")
        Tooltip(self.radio_part, self._t(
            "Отрендерить только выбранный отрезок: например, с 00:00 по 00:30. Удобно проверить движение и звук перед полным роликом.",
            "Render only the selected range, for example 00:00 to 00:30, to inspect motion and audio before the full video."))

        # Нижняя панель: статус, прогресс, кнопки действий.
        actions = tk.Frame(self.frame, bg=BG)
        # Панель действий резервирует место у нижней границы раньше, чем
        # растягивающаяся картинка. Иначе при маленьком окне кнопки уезжают
        # за нижний край.
        actions.pack(side="bottom", fill="x", padx=28, pady=(0, 10),
                     before=self.viewer_card)
        self.status = tk.Label(actions, text="", bg=BG, fg=MUTED,
                               font=("Segoe UI", 10), anchor="w", justify="left")
        self.status.pack(fill="x")
        self.progress = ProgressBar(actions, height=30, bg=BG)
        self.progress.pack(fill="x", pady=(6, 8))
        btns = tk.Frame(actions, bg=BG)
        btns.pack(fill="x")
        self.btn_preview = self._button(btns, "Показать до/после", self._start_preview)
        self.btn_preview.pack(side="left")
        self.btn_full = self._button(btns, "Улучшить всё видео", self._start_full)
        self.btn_full.pack(side="left", padx=(10, 0))
        self.btn_color = self._button(btns, "Цвет и свет ▸", self._toggle_color_panel)
        self.btn_color.pack(side="left", padx=(10, 0))
        self.btn_color_studio = self._button(btns, "Цветокоррекция…", self._open_color_studio)
        self.btn_color_studio.pack(side="left", padx=(10, 0))
        self.btn_batch = self._button(btns, "Пакетная очередь…", self._show_batch)
        self.btn_batch.pack(side="left", padx=(10, 0))
        Tooltip(self.btn_preview, self._t(
            "Улучшить короткий фрагмент и показать кадр до и после.",
            "Enhance a short sample and compare the same frame before and after."))
        Tooltip(self.btn_full, self._t(
            "Обработать весь ролик выбранной моделью. Звук берётся из оригинала.",
            "Process the whole video with the selected model. Audio is copied from the source."))
        Tooltip(self.btn_color, self._t(
            "Открыть поправки цвета и света: температура, оттенок, насыщенность, экспозиция, контраст, света, тени, белые, чёрные и баланс белого по точке.",
            "Open colour and light corrections: temperature, tint, saturation, exposure, contrast, highlights, shadows, whites, blacks and click white balance."))
        Tooltip(self.btn_color_studio, self._t(
            "Открыть большое окно цветокоррекции: колёса, кривые, HSL, scopes и кадр «до/после».",
            "Open the full color grading window: wheels, curves, HSL, scopes and before/after."))
        self.btn_stop = self._button(btns, "Остановить", self._cancel_job, "danger")
        self.btn_discard = self._button(btns, "Отменить без сохранения", self._discard_job)
        self.btn_open_video = self._button(btns, "Открыть видео", self._open_result)
        self.btn_open_folder = self._button(btns, "Открыть папку", self._open_folder)
        self.btn_to_video = self._button(btns, self._t("В «Видео» →", "To Video →"),
                                         self.to_video)
        self._open_shown = False
        self._stop_shown = False
        self._build_color_drawer()

    def _build_color_drawer(self) -> None:
        """Боковая панель «как в цветокорректоре»: раскрывается кнопкой."""
        self.color_drawer = tk.Frame(self.frame, bg=PANEL, width=336,
                                     highlightthickness=1, highlightbackground=BORDER)
        self.color_drawer.pack_propagate(False)
        head = tk.Frame(self.color_drawer, bg=PANEL)
        head.pack(fill="x", padx=14, pady=(11, 2))
        self.lbl_color_title = tk.Label(head, text="Цвет и свет", bg=PANEL, fg=ACCENT,
                                         font=("Segoe UI", 12, "bold"))
        self.lbl_color_title.pack(side="left")
        self.btn_color_reset = tk.Button(
            head, text="Сбросить", relief="flat", bd=0, bg=PANEL, fg=MUTED,
            activebackground=BORDER, activeforeground=TEXT, font=("Segoe UI", 8),
            cursor="hand2", padx=4, pady=1, command=self._reset_color)
        self.btn_color_reset.pack(side="right")
        self.lbl_color_sub = tk.Label(
            self.color_drawer, text="Слева оригинал не меняется. Поправки применяются к улучшенному кадру справа и ко всему видео.",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 8), justify="left", wraplength=308)
        self.lbl_color_sub.pack(fill="x", padx=14, pady=(0, 7))

        wb_row = tk.Frame(self.color_drawer, bg=PANEL)
        wb_row.pack(fill="x", padx=14, pady=(0, 1))
        self.lbl_color_wb = tk.Label(wb_row, text="Баланс белого", bg=PANEL, fg=TEXT,
                                      font=("Segoe UI", 9, "bold"))
        self.lbl_color_wb.pack(side="left")
        self.btn_color_wb_reset = tk.Button(
            wb_row, text="Убрать", relief="flat", bd=0, bg=PANEL, fg=MUTED,
            activebackground=BORDER, activeforeground=TEXT, font=("Segoe UI", 8),
            cursor="hand2", padx=5, pady=1, command=self._reset_color_wb,
            state="disabled")
        self.btn_color_wb_reset.pack(side="right")
        self._color_pipette_normal = pipette_icon(TEXT, ACCENT)
        self._color_pipette_active = pipette_icon("#16181c", "#16181c")
        self.btn_color_wb = tk.Button(
            wb_row, image=self._color_pipette_normal, relief="flat", bd=0,
            bg=PANEL2, activebackground=BORDER, cursor="hand2", width=26, height=22,
            padx=4, pady=1, command=self._toggle_color_wb)
        self.btn_color_wb.pack(side="right")
        Tooltip(self.btn_color_wb, self._t(
            "Кликните по серому или белому участку оригинала: его цвет станет нейтральным.",
            "Click a grey or white area of the original to neutralise its colour."))
        self.lbl_color_wb_state = tk.Label(
            self.color_drawer, text="нейтрально · можно выбрать точку на кадре",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w")
        self.lbl_color_wb_state.pack(fill="x", padx=14, pady=(0, 6))

        for group_title, keys in (("Цвет", cgrade.COLOR_GROUP),
                                  ("Освещение", cgrade.LIGHT_GROUP)):
            heading = tk.Label(self.color_drawer, text=group_title, bg=PANEL,
                               fg=ACCENT_HOVER, font=("Segoe UI", 9, "bold"), anchor="w")
            heading.pack(fill="x", padx=14, pady=(4, 2))
            self._color_groups.append(heading)
            for key in keys:
                row = tk.Frame(self.color_drawer, bg=PANEL)
                row.pack(fill="x", padx=14, pady=(0, 2))
                name = tk.Label(row, text=cgrade.ENHANCE_TITLES[key], bg=PANEL, fg=TEXT,
                                font=("Segoe UI", 9), width=13, anchor="w")
                name.pack(side="left")
                value = tk.Label(row, text="0", bg=PANEL, fg=MUTED, width=5,
                                 font=("Segoe UI", 9, "bold"), anchor="e")
                value.pack(side="right")
                slider = Slider(row, width=130, height=18,
                                command=lambda v, k=key: self._on_color_slider(k, v))
                slider.pack(side="left", fill="x", expand=True, padx=(6, 6))
                self._color_sliders[key] = slider
                self._color_values[key] = value
                self._color_names[key] = name
                Tooltip(name, cgrade.ENHANCE_HINTS.get(key, ""))
                Tooltip(slider, cgrade.ENHANCE_HINTS.get(key, ""))
        self._refresh_color_controls()

    def _bind_dnd(self) -> None:
        for widget in (self.frame, self.file_card, self.file_canvas, self.viewer_card,
                       self.canvas):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            except (tk.TclError, AttributeError):
                pass

    # -------------------------------------------------------------- настройки
    def _topaz_display(self, model: uc.Model) -> str:
        lang = getattr(self.app, "lang", "ru")
        title = uc.model_title(model, lang)
        if model.key in self._topaz_missing:
            title += self._t(" — модель не загружена", " — model not downloaded")
        return title

    def _fill_models(self) -> None:
        lang = getattr(self.app, "lang", "ru")
        if self._topaz_ok:
            self._model_map = {self._topaz_display(m): m.key for m in uc.MODELS}
            self.model_var.set(self._topaz_display(uc.get_model(self.model_key)))
            self.combo_model.configure(values=list(self._model_map))
        else:
            self._model_map = {}
            self.model_var.set(self._t("— Topaz Video не установлен —",
                                       "— Topaz Video is not installed —"))
            self.combo_model.configure(values=[])

    def _fill_free_models(self) -> None:
        lang = getattr(self.app, "lang", "ru")
        installed = fm.installed_keys() if fm.runtime_exe() is not None else []
        available = [m for m in fm.MODELS if m.key in installed]
        if not available:
            self._free_map = {}
            self.free_var.set(self._t("— бесплатные модели ещё не скачаны —",
                                      "— no free models downloaded yet —"))
            self.combo_free.configure(values=[])
            return
        if self.free_key not in installed:
            self.free_key = available[0].key
        self._free_map = {m.title(lang): m.key for m in available}
        self.free_var.set(fm.get_model(self.free_key).title(lang))
        self.combo_free.configure(values=list(self._free_map))

    def _refresh_model_availability(self) -> None:
        """Перепроверить Topaz, neuroserver, модели Topaz и скачанные свободные веса."""
        if self.busy_kind or self.batch_running:
            return
        try:
            found = uc.topaz_install()
        except Exception:                              # noqa: BLE001
            found = None
        self._topaz_found = found
        self._topaz_ok = found is not None
        self._topaz_missing = set()
        if found is not None:
            for m in uc.MODELS:
                try:
                    ok = uc.model_available(m)
                except Exception:                      # noqa: BLE001
                    ok = False
                if not ok or (m.backend == "starlight" and uc.starlight_install() is None):
                    self._topaz_missing.add(m.key)
        free_installed = fm.installed_keys() if fm.runtime_exe() is not None else []
        self._free_ready = fm.runtime_exe() is not None and bool(free_installed)
        if self.model_source == "topaz" and not self._topaz_ok and self._free_ready:
            self.model_source = "free"
        if self.model_source == "free" and not self._free_ready:
            if self._topaz_ok and self.model_key not in self._topaz_missing:
                self.model_source = "topaz"
        self._fill_models()
        self._fill_free_models()
        if self.model_source == "topaz" and not self._topaz_ok and self._free_ready:
            self.model_source = "free"
        self._update_model_visuals()
        self._update_controls()

    def _refresh_free_models(self) -> None:
        self._refresh_model_availability()

    def _show_free_manager(self) -> None:
        if self.busy_kind or self.batch_running:
            return
        try:
            self.app._show_codecs()
            self.app._show_free_models()
        except (AttributeError, tk.TclError):
            pass

    def _active_model(self):
        if self.model_source == "free":
            return fm.get_model(self.free_key)
        return uc.get_model(self.model_key)

    def _active_model_usable(self) -> bool:
        if self.model_source == "free":
            return fm.runtime_exe() is not None and fm.is_installed(fm.get_model(self.free_key))
        return self._topaz_ok and self.model_key not in self._topaz_missing

    def _model_choice_error(self) -> str:
        if self.model_source == "free":
            return self._t(
                "Бесплатная модель ещё не скачана. Откройте «Кодеки → бесплатные модели…» и скачайте нужную.",
                "The free model has not been downloaded. Open Codecs → free models and download one.")
        if not self._topaz_ok:
            return self._t(
                "Topaz Video не найден. KeyFlows не устанавливает его. Если хотите использовать модели Topaz, установите Topaz Video самостоятельно, откройте его менеджер моделей и загрузите нужные модели. Затем нажмите «Проверить».",
                "Topaz Video was not found. KeyFlows does not install it. To use Topaz models, install Topaz Video separately, open its model manager and download the models you need. Then press Check again.")
        return self._t(
            "Topaz Video найден, но эта модель не загружена. Откройте менеджер моделей Topaz Video, загрузите нужную модель и нажмите «Проверить».",
            "Topaz Video is installed, but this model is not downloaded. Open the Topaz Video model manager, download it and press Check again.")

    def settings(self) -> dict:
        return {"model": self.model_key,
                "source": self.model_source,
                "free_model": self.free_key,
                "color": {key: int(self.color_params.get(key, 0)) for key in cgrade.ENHANCE_PARAMS},
                "wb_gains": list(self.wb_gains) if self.wb_gains else None,
                "studio": cstudio.clone(self.studio_grade),
                "color_open": bool(self._color_open)}

    def load_settings(self, data: dict) -> None:
        if not isinstance(data, dict):
            return
        key = data.get("model")
        if key in uc.MODELS_BY_KEY:
            self.model_key = key
        if data.get("free_model") in fm.MODELS_BY_KEY:
            self.free_key = data.get("free_model")
        if data.get("source") in ("topaz", "free"):
            self.model_source = data.get("source")
        color = data.get("color")
        if isinstance(color, dict):
            for k in cgrade.ENHANCE_PARAMS:
                try:
                    self.color_params[k] = max(-100, min(100, int(color.get(k, 0) or 0)))
                except (TypeError, ValueError):
                    self.color_params[k] = 0
        self.wb_gains = cgrade.clean_wb_gains(data.get("wb_gains"))
        self.studio_grade = cstudio.clean(data.get("studio"))
        self._color_pick_mode = False
        self._refresh_color_controls()
        self._refresh_model_availability()
        if data.get("color_open"):
            self._set_color_open(True)

    def reset_defaults(self) -> None:
        if self.busy_kind:
            return
        desired_source = "topaz" if self._topaz_ok and uc.DEFAULT_MODEL_KEY not in self._topaz_missing else "free"
        need_change = (self.model_source != desired_source
                       or (desired_source == "topaz" and self.model_key != uc.DEFAULT_MODEL_KEY)
                       or (desired_source == "free" and self.free_key != fm.DEFAULT_MODEL_KEY))
        if need_change:
            self.model_source = desired_source
            if desired_source == "topaz":
                self.model_key = uc.DEFAULT_MODEL_KEY
            else:
                self.free_key = fm.DEFAULT_MODEL_KEY
            self._fill_models()
            self._fill_free_models()
            self._invalidate_preview()
        self.range_mode.set("full")
        if self.info:
            self.range_start_var.set("00:00")
            self.range_end_var.set(_clock(float(self.info["duration"]) + 0.999))
        self._on_range_change()
        if self.info:
            fps = float(self.info.get("fps") or 0) or 25.0
            seconds = self._active_model().preview_seconds
            self.preview_frames = min(max(1, int(round(seconds * fps))), self.total_frames)
            self.preview_span = self.preview_frames / fps
            self._sync_position_scale()
        self._update_model_visuals()
        if self.info:
            self._draw_original_at(self.position + self.preview_span / 2)
            self._redraw_view()
        self.color_params = {key: 0 for key in cgrade.ENHANCE_PARAMS}
        self.wb_gains = None
        self.studio_grade = cstudio.fresh()
        self._color_pick_mode = False
        self._refresh_color_controls()
        self._refresh_color_button()
        self._schedule_color_grade(0)

    # ------------------------------------------------------- цвет и свет
    def _refresh_color_button(self) -> None:
        if not hasattr(self, "btn_color"):
            return
        active = cgrade.has_grading(self.color_params, self.wb_gains, self.studio_grade)
        arrow = "▾" if self._color_open else "▸"
        dot = "  ●" if active else ""
        self.btn_color.configure(text=self._t("Цвет и свет", "Colour & light") + f" {arrow}{dot}")

    def _refresh_color_controls(self) -> None:
        if not hasattr(self, "_color_sliders"):
            return
        busy = self.busy_kind is not None or self.batch_running
        for key, slider in self._color_sliders.items():
            value = int(self.color_params.get(key, 0))
            slider.set(value)
            slider.set_enabled(not busy)
            label = self._color_values[key]
            label.configure(text=f"{value:+d}" if value else "0",
                            fg=ACCENT_HOVER if value else MUTED)
            self._color_names[key].configure(fg=TEXT if not busy else DIM)
        active = self.wb_gains is not None
        picking = self._color_pick_mode
        if hasattr(self, "btn_color_wb"):
            self.btn_color_wb.configure(
                image=self._color_pipette_active if picking else self._color_pipette_normal,
                bg=ACCENT if picking else PANEL2,
                state="normal" if not busy and self.original_pil is not None else "disabled")
            self.btn_color_wb_reset.configure(
                state="normal" if active and not busy else "disabled",
                fg=ACCENT_HOVER if active else MUTED)
            self.btn_color_reset.configure(
                state="normal" if not busy and (active or cgrade.has_grading(
                    self.color_params, None, self.studio_grade)) else "disabled",
                fg=TEXT if (active or cgrade.has_grading(
                    self.color_params, None, self.studio_grade)) and not busy else MUTED)
            if hasattr(self, "btn_color_studio"):
                self.btn_color_studio.configure(
                    state="normal" if not busy and self.source is not None else "disabled",
                    bg=ACCENT_HOVER if active else PANEL2,
                    fg="#17191d" if active else ACCENT_HOVER)
            self.btn_color.configure(state="disabled" if busy else "normal",
                                     cursor="arrow" if busy else "hand2")
            if picking:
                self.lbl_color_wb_state.configure(text=self._t(
                    "Кликните по серому или белому участку оригинала",
                    "Click a grey or white area of the original"), fg=ACCENT_HOVER)
            elif active:
                g = self.wb_gains or (1.0, 1.0, 1.0)
                self.lbl_color_wb_state.configure(text=self._t(
                    f"по точке · множители {g[0]:.2f} / {g[1]:.2f} / {g[2]:.2f}",
                    f"from a point · gains {g[0]:.2f} / {g[1]:.2f} / {g[2]:.2f}"), fg=GREEN)
            else:
                self.lbl_color_wb_state.configure(text=self._t(
                    "нейтрально · можно выбрать точку на кадре",
                    "neutral · you can pick a point on the picture"), fg=MUTED)

    def _set_color_open(self, opened: bool) -> None:
        self._color_open = bool(opened)
        if self._color_open:
            if not self.color_drawer.winfo_ismapped():
                self.color_drawer.pack(side="right", fill="y", padx=(0, 8),
                                       pady=(0, 8), before=self.viewer_card)
        else:
            self.color_drawer.pack_forget()
        self._refresh_color_button()
        self._refresh_color_controls()
        if self._alive:
            self.frame.after_idle(self._redraw_view)

    def _toggle_color_panel(self) -> None:
        if self.busy_kind:
            return
        self._set_color_open(not self._color_open)
        if self._color_open and not cgrade.has_grading(self.color_params, self.wb_gains, self.studio_grade):
            self._set_status(self._t(
                "Цвет и свет: двигайте ползунки — улучшенный кадр справа обновится сразу. Оригинал слева не меняется.",
                "Colour & light: move the sliders and the enhanced frame on the right updates live. The original stays untouched."), TEXT)

    # --------------------------------------------------- окно цветокоррекции
    def color_snapshot(self) -> dict:
        """Полная текущая коррекция «Улучшения» для отдельного окна."""
        return {
            "enhance": {key: int(self.color_params.get(key, 0))
                        for key in cgrade.ENHANCE_PARAMS},
            "wb_gains": (tuple(self.wb_gains) if self.wb_gains else None),
            "studio": cstudio.clone(self.studio_grade),
        }

    def apply_studio_grade(self, grade: dict) -> None:
        """«Готово» из окна цветокоррекции для вкладки «Улучшение»."""
        if self.busy_kind or self.batch_running or not isinstance(grade, dict):
            return
        source = grade.get("enhance") if isinstance(grade.get("enhance"), dict) else {}
        for key in cgrade.ENHANCE_PARAMS:
            try:
                self.color_params[key] = max(-100, min(100, int(source.get(key, 0) or 0)))
            except (TypeError, ValueError):
                self.color_params[key] = 0
        self.wb_gains = cgrade.clean_wb_gains(grade.get("wb_gains"))
        self.studio_grade = cstudio.clean(grade.get("studio"))
        self._color_pick_mode = False
        self._refresh_color_controls()
        self._refresh_color_button()
        self._schedule_color_grade(0)
        self._set_status(self._t(
            "Цветокоррекция применена к улучшенному кадру. «Сделай красиво» и рендер используют её же.",
            "Color grading applied to the enhanced frame. Make it beautiful and the render use the same grade."), GREEN)

    def _open_color_studio(self) -> None:
        if self.busy_kind or self.batch_running:
            return
        if self.source is None:
            self._set_status(self._t("Сначала выберите видео.",
                                     "Choose a video first."), ORANGE)
            return
        self.app._open_enhancer_color_studio()

    def _on_color_slider(self, key: str, value: int) -> None:
        if self._color_programmatic or self.busy_kind:
            return
        self.color_params[key] = max(-100, min(100, int(value)))
        self._refresh_color_controls()
        self._refresh_color_button()
        if self.preview_valid:
            self._set_status(self._t("Применяю цвет и свет к улучшенному кадру…",
                                     "Applying colour and light to the enhanced frame…"), ACCENT)
        self._schedule_color_grade(180)

    def _reset_color(self) -> None:
        if self.busy_kind:
            return
        self.color_params = {key: 0 for key in cgrade.ENHANCE_PARAMS}
        self.wb_gains = None
        self.studio_grade = cstudio.fresh()
        self._color_pick_mode = False
        self._refresh_color_controls()
        self._refresh_color_button()
        self._schedule_color_grade(0)
        if self.preview_valid:
            self._set_status(self._t(
                "Цвет и свет сброшены. Сравнение снова показывает чистый результат улучшения.",
                "Colour and light reset. The comparison shows the plain enhancement again."), TEXT)

    def _toggle_color_wb(self) -> None:
        if self.busy_kind or self.original_pil is None:
            self._set_status(self._t("Сначала загрузите видео и дождитесь кадра.",
                                     "Load a video and wait for its frame first."), MUTED)
            return
        self._color_pick_mode = not self._color_pick_mode
        self._refresh_color_controls()
        if self._color_pick_mode:
            self._set_status(self._t(
                "Баланс белого: кликните по нейтральному серому или белому участку ОРИГИНАЛА слева.",
                "White balance: click a neutral grey or white area of the ORIGINAL on the left."), ACCENT)

    def _reset_color_wb(self) -> None:
        if self.busy_kind:
            return
        self.wb_gains = None
        self._color_pick_mode = False
        self._refresh_color_controls()
        self._schedule_color_grade(180)
        if self.preview_valid:
            self._set_status(self._t("Баланс белого по точке убран.",
                                     "Click white balance removed."), TEXT)

    def _pick_color_wb_at(self, event) -> None:
        if self.original_pil is None or not self._view_rect:
            return
        ox, oy, dw, dh = self._view_rect
        if not (ox <= event.x <= ox + dw and oy <= event.y <= oy + dh):
            return
        nx = max(0.0, min(0.9999, (event.x - ox) / max(1, dw)))
        ny = max(0.0, min(0.9999, (event.y - oy) / max(1, dh)))
        px = min(self.original_pil.width - 1, int(nx * self.original_pil.width))
        py = min(self.original_pil.height - 1, int(ny * self.original_pil.height))
        rgb = self.original_pil.convert("RGB").getpixel((px, py))
        gains = cgrade.white_balance_gains(rgb)
        if gains is None:
            self._set_status(self._t(
                "Точка слишком тёмная. Выберите более светлый серый или белый участок оригинала.",
                "That point is too dark. Choose a lighter grey or white area of the original."), ORANGE)
            self.root_bell()
            return
        self.wb_gains = gains
        self._color_pick_mode = False
        self._refresh_color_controls()
        self._refresh_color_button()
        self._set_status(self._t(
            f"Баланс белого по точке R{rgb[0]} G{rgb[1]} B{rgb[2]} · множители {gains[0]:.2f} / {gains[1]:.2f} / {gains[2]:.2f}",
            f"White balance from R{rgb[0]} G{rgb[1]} B{rgb[2]} · gains {gains[0]:.2f} / {gains[1]:.2f} / {gains[2]:.2f}"), GREEN)
        self._schedule_color_grade(0)

    def root_bell(self) -> None:
        try:
            self.app.root.bell()
        except tk.TclError:
            pass

    def _cancel_color_grade(self) -> None:
        self._grade_token += 1
        self._grade_timer = self._cancel_after(self._grade_timer)
        self._grade_pending = False

    def _schedule_color_grade(self, delay: int = 180) -> None:
        self._grade_token += 1
        token = self._grade_token
        self._grade_timer = self._cancel_after(self._grade_timer)
        self._grade_pending = False
        if not self.preview_valid or self.enhanced_pil is None:
            self._display_enhanced_pil = None
            self._display_cache = None
            self._display_images = None
            return
        if not cgrade.has_grading(self.color_params, self.wb_gains, self.studio_grade):
            self._display_enhanced_pil = None
            self._display_cache = None
            self._display_images = None
            if not self.busy_kind:
                self._redraw_view()
            return
        self._grade_pending = True
        if self._alive:
            self._grade_timer = self.frame.after(
                max(0, int(delay)), lambda t=token: self._start_color_grade(t))

    def _start_color_grade(self, token: int) -> None:
        self._grade_timer = None
        if token != self._grade_token or not self._grade_pending or self.enhanced_pil is None:
            return
        raw = self.enhanced_pil.copy()
        params = dict(self.color_params)
        wb = self.wb_gains
        studio = cstudio.clone(self.studio_grade)
        self._grade_thread = threading.Thread(
            target=self._color_grade_worker, args=(token, raw, params, wb, studio),
            daemon=True)
        self._grade_thread.start()
        self._ensure_poll()

    def _color_grade_worker(self, token: int, raw: Image.Image,
                            params: dict[str, int], wb, studio=None) -> None:
        in_path = Path(tempfile.gettempdir()) / f"krasivo-colorgrade-in-{os.getpid()}-{token}.png"
        out_path = Path(tempfile.gettempdir()) / f"krasivo-colorgrade-out-{os.getpid()}-{token}.png"
        try:
            raw.save(in_path, format="PNG", compress_level=1)
            grade = cgrade.build_color_filters(params, wb, studio)
            cmd = [vcore._ffmpeg(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                   "-i", str(in_path)]
            if grade:
                cmd += ["-vf", grade]
            cmd += ["-frames:v", "1", str(out_path)]
            done = subprocess.run(cmd, capture_output=True, timeout=60,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode != 0:
                raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[-260:])
            with Image.open(out_path) as image:
                graded = image.convert("RGB").copy()
            self.events.put(("graded", token, graded))
        except Exception as exc:                        # noqa: BLE001
            self.events.put(("grade_failed", token, str(exc)))
        finally:
            for path in (in_path, out_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _on_graded(self, token: int, image: Image.Image) -> None:
        if token != self._grade_token or not self._alive:
            return
        self._display_enhanced_pil = image
        self._grade_pending = False
        self._grade_thread = None
        self._display_cache = None
        self._display_images = None
        if self.preview_valid and not self.busy_kind:
            self._redraw_view()
            self._set_status(self._t(
                "Сравнение готово. Цвет и свет применены к улучшенному кадру справа; шторку можно тянуть мышкой.",
                "Comparison ready. Colour and light are applied to the enhanced frame on the right; drag the curtain."), GREEN)

    def _on_grade_failed(self, token: int, error: str) -> None:
        if token != self._grade_token or not self._alive:
            return
        self._grade_pending = False
        self._grade_thread = None
        self._display_enhanced_pil = None
        self._display_cache = None
        self._display_images = None
        self._redraw_view()
        self._set_status(self._t("Не удалось показать цветокоррекцию: ", "Could not preview colour grading: ") + error[-200:], "#ff8a80")

    # ---------------------------------------------------------- показ / скрытие
    def show(self) -> None:
        self.frame.place(x=0, y=84, relwidth=1.0, relheight=1.0, height=-84)
        self.frame.lift()
        self.frame.after_idle(self._redraw_view)

    def hide(self) -> None:
        self.frame.place_forget()

    # ---------------------------------------------------------------- файл
    def _on_drop(self, event):
        if self.busy_kind or self.batch_running:
            return None
        try:
            paths = [Path(p) for p in self.app.root.tk.splitlist(event.data)]
        except tk.TclError:
            return None
        if len(paths) == 1 and paths[0].is_file() and core.kind_of(paths[0]) == "video":
            self.load_source(paths[0])
        elif paths:
            # Несколько файлов или папка — открываем пакетную очередь.
            self._show_batch(paths)
        else:
            self._set_status(self._t("Перетащите видеофайл (MP4, MOV, MKV и т. п.).",
                                     "Drop a video file (MP4, MOV, MKV, etc.)."), "#ff8a80")
        return None

    def _choose_file(self) -> None:
        if self.busy_kind:
            return
        globs = " ".join("*" + ext for ext in sorted(core.VIDEO_EXT))
        path = filedialog.askopenfilename(
            title=self._t("Выберите видео для улучшения", "Choose a video to enhance"),
            filetypes=[(self._t("Видео", "Video"), globs), (self._t("Все файлы", "All files"), "*.*")])
        if path:
            self.load_source(Path(path))

    def load_source(self, path: Path, *, report_error=True) -> bool:
        if self.busy_kind or self.batch_running:
            return False
        try:
            path = Path(path)
            if not path.is_file():
                raise RuntimeError(self._t("файл не найден", "file not found"))
            if core.kind_of(path) != "video":
                raise RuntimeError(self._t("это не видеофайл", "not a video file"))
            info = vcore.probe_video(path)
            if float(info.get("duration") or 0) <= 0 or int(info.get("width") or 0) < 16:
                raise RuntimeError(self._t("не удалось прочитать параметры видео", "cannot read video info"))
        except Exception as exc:                       # noqa: BLE001
            if not report_error:
                raise
            messagebox.showerror(uc_messages_title(self), self._t("Не удалось открыть видео: ", "Could not open the video: ") + str(exc))
            return False
        self.source = path
        self.info = info
        fps = float(info.get("fps") or 0)
        if fps <= 0:
            fps = 25.0
        duration = float(info["duration"])
        self.total_frames = max(1, int(round(duration * fps)))
        model = self._active_model()
        self.preview_frames = min(max(1, int(round(model.preview_seconds * fps))), self.total_frames)
        self.preview_span = self.preview_frames / fps
        self.range_mode.set("full")
        self.range_start_var.set("00:00")
        self.range_end_var.set(_clock(duration + 0.999))
        self._on_range_change()
        self.preview_valid = False
        self.original_pil = None
        self.enhanced_pil = None
        self.result_path = None
        self.split = 0.5
        self._display_cache = None
        self._display_images = None
        self._refresh_timer = self._cancel_after(self._refresh_timer)
        posmax = max(0.0, duration - self.preview_span)
        # По умолчанию — середина первой трети, а не пустой начальный кадр.
        default_center = duration * 0.35
        pos = max(0.0, min(posmax, default_center - self.preview_span / 2))
        pos = min(posmax, round(pos * fps) / fps)
        self.position = pos
        self._sync_position_scale()
        self._update_model_visuals()
        self.progress.label = ""
        self.progress.set(0.0)
        self.app.files_by_mode.setdefault("enhance", [])[:] = [path]
        self._draw_file_bar()
        self._update_controls()
        self._draw_original_at(self.position + self.preview_span / 2)
        self._redraw_view()
        self._set_status(self._t(
            "Видео загружено. Нажмите «Показать до/после» — улучшу короткий фрагмент.",
            "Video loaded. Click “Show before/after” to enhance a short sample."), TEXT)
        try:
            self.app._update_tabs()
        except (AttributeError, tk.TclError):
            pass

        return True

    def _sync_position_scale(self) -> None:
        if self.info is None:
            return
        posmax = max(0.0, float(self.info["duration"]) - self.preview_span)
        self.position = max(0.0, min(posmax, self.position))
        self._programmatic = True
        try:
            # Сначала включаем шкалу: у отключённого tk.Scale.set() может не
            # сработать, и ползунок остался бы в нуле, а кадр — в середине.
            self.scale_pos.configure(state="normal")
            self.scale_pos.configure(from_=0.0, to=posmax, resolution=0.1)
            self.scale_pos.set(self.position)
        except tk.TclError:
            pass
        self._programmatic = False
        self._update_position_label()

    def _update_model_visuals(self) -> None:
        lang = getattr(self.app, "lang", "ru")
        top_active = self.model_source == "topaz" and self._topaz_ok
        free_active = self.model_source == "free" and self._free_ready
        self.lbl_model.configure(
            text=self._t("● TOPAZ VIDEO", "● TOPAZ VIDEO") if top_active else "TOPAZ VIDEO",
            fg=ACCENT if top_active else MUTED)
        self.lbl_free_model.configure(
            text=self._t("● БЕСПЛАТНЫЕ · REAL-ESRGAN", "● FREE · REAL-ESRGAN") if free_active
                 else self._t("БЕСПЛАТНЫЕ · REAL-ESRGAN", "FREE · REAL-ESRGAN"),
            fg=ACCENT if free_active else MUTED)
        if not self._topaz_ok:
            top_text = self._t(
                "Topaz Video не найден. Он устанавливается отдельно. Если уже установили — загрузите модели в его менеджере моделей и нажмите «Проверить».",
                "Topaz Video was not found. It is installed separately. If already installed, download models in its model manager and press Check again.")
            self.lbl_model_hint.configure(text=top_text, fg="#ff8a80")
        else:
            mism = len(self._topaz_missing)
            extra = self._t(f" Не загружено моделей: {mism}. Откройте менеджер моделей Topaz Video.",
                            f" Models not downloaded: {mism}. Open the Topaz Video model manager.") if mism else ""
            self.lbl_model_hint.configure(
                text=uc.model_hint(uc.get_model(self.model_key), lang) + extra,
                fg=ORANGE if uc.get_model(self.model_key).very_slow else MUTED)
        installed = fm.installed_keys() if fm.runtime_exe() is not None else []
        if not installed:
            free_text = self._t(
                "Ещё не скачаны. Нажмите «Кодеки → бесплатные модели…». Открытые модели бесплатны и не требуют Topaz.",
                "None downloaded yet. Use “Codecs → free models…”. Open models are free and need no Topaz.")
            self.lbl_free_hint.configure(text=free_text, fg=MUTED)
        else:
            entry = fm.get_model(self.free_key)
            est = max(1, round(entry.seconds_per_frame))
            active = self.model_source == "free"
            free_text = (entry.purpose_ru if lang != "en" else entry.purpose_en).rstrip(".") + "."
            free_text += self._t(
                f" Проба — 1 кадр, ≈{est} с; полный рендер очень долгий. Работает без Topaz.",
                f" Sample — 1 frame, ≈{est} s; a full render is very long. No Topaz required.")
            self.lbl_free_hint.configure(text=free_text, fg=ORANGE if active else MUTED)
        self._tooltip_free_combo.text = self._t(
            "Бесплатные открытые модели Real-ESRGAN: скачиваются в Кодеках, работают без Topaz. Медленно, могут перерисовывать буквы.",
            "Free open Real-ESRGAN models: download in Codecs, need no Topaz. Slow; may redraw lettering.")
        try:
            self._tooltip_pos.text = self._t(
                "Выберите любой момент ролика. Проба зависит от модели; остановка полного рендера сохраняет готовый фрагмент.",
                "Pick any point. Sample length depends on the model; stopping a full render saves the completed fragment.")
        except AttributeError:
            pass

    def _draw_frame_at(self, seconds: float):
        """Прочитать кадр исходника для текущей позиции шкалы."""
        if self.source is None or self.info is None:
            return None
        fps = float(self.info.get("fps") or 0) or 25.0
        index = max(0, min(self.total_frames - 1, int(round(seconds * fps))))
        cap = cv2.VideoCapture(str(self.source))
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = cap.read()
        finally:
            cap.release()
        if not ok or frame is None:
            return None
        return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

    def _draw_original_at(self, seconds: float) -> bool:
        try:
            pic = self._draw_frame_at(seconds)
        except Exception:                              # noqa: BLE001
            pic = None
        if pic is None:
            self.original_pil = None
            self._set_status(self._t("Не удалось показать кадр этого момента — попробуйте другую позицию.",
                                     "Could not read this frame — try another position."), "#ff8a80")
            return False
        self.original_pil = pic
        self._display_cache = None
        self._display_images = None
        return True

    def _on_position_change(self, value) -> None:
        if self._programmatic or self.busy_kind or self.info is None:
            return
        try:
            new = float(value)
        except ValueError:
            return
        if abs(new - self.position) < 0.051:
            return
        self.position = new
        self._update_position_label()
        self._invalidate_preview()
        self._set_status(self._t(
            "Момент изменён. Нажмите «Показать до/после», чтобы сравнить новый кадр.",
            "Position changed. Click “Show before/after” to compare the new frame."), MUTED)
        self._refresh_timer = self._cancel_after(self._refresh_timer)
        if self._alive:
            self._refresh_timer = self.frame.after(160, self._finish_position_move)

    def _finish_position_move(self) -> None:
        self._refresh_timer = None
        if self.busy_kind or self.info is None:
            return
        self._draw_original_at(self.position + self.preview_span / 2)
        self._redraw_view()

    # ------------------------------------------------- выбранный объём рендера
    @staticmethod
    def _parse_clock(text: str) -> float:
        value = str(text).strip().replace(",", ".")
        if not value:
            raise ValueError("пустое время")
        parts = value.split(":")
        if len(parts) > 3:
            raise ValueError("слишком много двоеточий")
        result = 0.0
        for part in parts:
            if not part.strip():
                raise ValueError("пустая часть времени")
            number = float(part)
            if number < 0:
                raise ValueError("отрицательное время")
            result = result * 60.0 + number
        return result

    def _selected_range(self, show_error: bool = False) -> tuple[int, int] | None:
        if self.info is None:
            return None
        if self.range_mode.get() != "part":
            return 0, self.total_frames
        try:
            start = self._parse_clock(self.range_start_var.get())
            end = self._parse_clock(self.range_end_var.get())
        except (ValueError, tk.TclError):
            if show_error:
                messagebox.showerror(self._t("Не понятно время", "Invalid time"),
                                     self._t("Введите начало и конец отрезка как мм:сс или чч:мм:сс, например 00:00 и 00:30.",
                                             "Enter the range start and end as mm:ss or hh:mm:ss, for example 00:00 and 00:30."),
                                     parent=self.app.root)
            return None
        fps = float(self.info.get("fps") or 0) or 25.0
        a = max(0, min(self.total_frames - 1, int(round(start * fps))))
        b = max(0, min(self.total_frames, int(round(end * fps))))
        if b <= a:
            if show_error:
                messagebox.showerror(self._t("Неверный отрезок", "Invalid range"),
                                     self._t("Конец отрезка должен быть позже начала, но не дальше конца ролика.",
                                             "The range end must be later than its start and not beyond the video."),
                                     parent=self.app.root)
            return None
        return a, b

    def _refresh_range_widgets(self) -> None:
        if not hasattr(self, "entry_range_start"):
            return
        disabled = self.busy_kind is not None or self.batch_running or self.info is None
        part = self.range_mode.get() == "part"
        for widget in (self.entry_range_start, self.entry_range_end):
            widget.configure(state="normal" if part and not disabled else "disabled")
        for widget in (self.radio_full, self.radio_part):
            widget.configure(state="disabled" if disabled else "normal")
        self.radio_full.configure(fg=TEXT if not disabled else DIM)
        self.radio_part.configure(fg=TEXT if not disabled else DIM)
        selected = None
        if self.info is None:
            text = ""
        else:
            selected = self._selected_range(False)
            if selected is None:
                text = self._t("проверьте время: мм:сс или чч:мм:сс", "check time: mm:ss or hh:mm:ss")
            else:
                a, b = selected
                fps = float(self.info.get("fps") or 0) or 25.0
                seconds = (b - a) / fps
                text = self._t(f"будет улучшено {_clock(seconds)} · {b - a} кадров",
                               f"will enhance {_clock(seconds)} · {b - a} frames")
        self.lbl_range_info.configure(text=text, fg=MUTED if selected is not None else "#ff8a80")

    def _on_range_change(self, _event=None) -> None:
        if self.busy_kind or self.batch_running:
            return
        self._refresh_range_widgets()
        self._update_controls()

    def _on_model_selected(self, _event=None) -> None:
        if self.busy_kind or self.batch_running or not self._topaz_ok:
            return
        selected = self._model_map.get(self.model_var.get(), self.model_key)
        if not selected:
            return
        if selected == self.model_key and self.model_source == "topaz":
            return
        self.model_key = selected
        self.model_source = "topaz"
        self._changed_model_selection()

    def _on_free_model_selected(self, _event=None) -> None:
        if self.busy_kind or self.batch_running:
            return
        selected = self._free_map.get(self.free_var.get(), self.free_key)
        if not selected or not fm.is_installed(fm.get_model(selected)):
            return
        if selected == self.free_key and self.model_source == "free":
            return
        self.free_key = selected
        self.model_source = "free"
        self._changed_model_selection()

    def _changed_model_selection(self) -> None:
        fps = (float(self.info.get("fps") or 0) or 25.0) if self.info else 25.0
        seconds = self._active_model().preview_seconds
        self.preview_frames = min(max(1, int(round(seconds * fps))), self.total_frames)
        self.preview_span = self.preview_frames / fps
        self._sync_position_scale()
        self._update_model_visuals()
        self._invalidate_preview()
        if self.info:
            self._draw_original_at(self.position + self.preview_span / 2)
        self._redraw_view()
        if not self._active_model_usable():
            self._set_status(self._model_choice_error(), "#ff8a80")
        elif self.model_source == "free":
            entry = fm.get_model(self.free_key)
            self._set_status(self._t(
                f"Выбрана бесплатная модель {entry.title_ru}. Она работает без Topaz, медленно и может менять мелкие буквы. Нажмите «Показать до/после».",
                f"Free model {entry.title_en} selected. It needs no Topaz, is slow and may redraw small lettering. Click Show before/after."), TEXT)
        else:
            self._set_status(self._t(
                "Модель изменена. Нажмите «Показать до/после», чтобы проверить её на этом же кадре.",
                "Model changed. Click “Show before/after” to try it on the same frame."), TEXT)

    # ------------------------------------------------------------- рисование
    def _draw_file_bar(self) -> None:
        c = self.file_canvas
        if not c.winfo_exists():
            return
        c.delete("all")
        w, h = max(c.winfo_width(), 240), max(c.winfo_height(), 58)
        if self.source is None or self.info is None:
            c.create_rectangle(5, 5, w - 5, h - 5, outline=ACCENT if not self.busy_kind else DIM,
                               dash=(7, 5), width=1)
            text = self._t("＋  Перетащите видео сюда или нажмите, чтобы выбрать",
                           "＋  Drop a video here or click to choose")
            c.create_text(w / 2, h / 2, text=text, fill=TEXT if not self.busy_kind else DIM,
                          font=("Segoe UI", 11, "bold"))
            return
        info = self.info
        fps = float(info.get("fps") or 0)
        fps_text = f"{fps:.2f}".rstrip("0").rstrip(".") + self._t(" к/с", " fps") if fps > 0 else ""
        details = f"{info.get('width', 0)}×{info.get('height', 0)}  ·  {fps_text}  ·  {_clock(info.get('duration', 0))}"
        # Название файла с многоточием, чтобы не наезжало на кнопку.
        font = ("Segoe UI", 11, "bold")
        maxw = max(120, w - 28)
        try:
            from tkinter import font as tkfont
            measure = tkfont.Font(family="Segoe UI", size=11, weight="bold").measure
        except tk.TclError:
            measure = lambda s: len(s) * 7  # noqa: E731
        name = self.source.name
        if measure(name) > maxw:
            while len(name) > 4 and measure(name + "…") > maxw:
                name = name[:-2]
            name = name.rstrip() + "…"
        c.create_text(14, h // 2 - 11, text=name, fill=TEXT, font=font, anchor="w")
        c.create_text(14, h // 2 + 12, text=details, fill=MUTED,
                      font=("Segoe UI", 9), anchor="w")
        c.configure(cursor="hand2" if not self.busy_kind else "arrow")

    def _on_canvas_configure(self, _event=None) -> None:
        if self._configure_timer is not None:
            try:
                self.frame.after_cancel(self._configure_timer)
            except tk.TclError:
                pass
        if self._alive:
            self._configure_timer = self.frame.after(50, self._after_canvas_configure)

    def _after_canvas_configure(self) -> None:
        self._configure_timer = None
        self._redraw_view()

    def _ensure_display_images(self, cw: int, ch: int):
        if self.original_pil is None:
            return None
        shown_enh = self._display_enhanced_pil or self.enhanced_pil
        key = (cw, ch, id(self.original_pil), id(shown_enh) if shown_enh else None)
        if self._display_cache == key and self._display_images is not None:
            return self._display_images
        ow, oh = self.original_pil.size
        scale = min(cw / ow, ch / oh)
        dw, dh = max(1, int(round(ow * scale))), max(1, int(round(oh * scale)))
        resample = getattr(Image, "Resampling", Image).LANCZOS
        orig = self.original_pil.resize((dw, dh), resample)
        enh = shown_enh.resize((dw, dh), resample) if shown_enh is not None else None
        ox, oy = (cw - dw) // 2, (ch - dh) // 2
        self._display_cache = key
        self._display_images = (orig, enh, ox, oy, dw, dh)
        return self._display_images

    def _badge(self, x: int, y: int, text: str, color: str, anchor: str = "nw") -> None:
        # Тексты рисуем с тёмной подложкой, чтобы читались на любом кадре.
        if anchor == "nw":
            self.canvas.create_rectangle(x, y, x + max(52, len(text) * 8 + 20), y + 24,
                                         fill="#11151b", outline="", width=0)
            self.canvas.create_text(x + 10, y + 12, text=text, fill=color, anchor="w",
                                    font=("Segoe UI", 9, "bold"))
        else:
            w = max(52, len(text) * 8 + 20)
            self.canvas.create_rectangle(x - w, y, x, y + 24, fill="#11151b", outline="", width=0)
            self.canvas.create_text(x - 10, y + 12, text=text, fill=color, anchor="e",
                                    font=("Segoe UI", 9, "bold"))

    def _redraw_view(self) -> None:
        if not getattr(self, "canvas", None) or not self.canvas.winfo_exists():
            return
        c = self.canvas
        cw, ch = c.winfo_width(), c.winfo_height()
        if cw < 4 or ch < 4:
            return
        c.delete("all")
        self._view_rect = None
        if self.original_pil is None:
            self._photo = None
            if self.busy_kind == "preview":
                msg = self._t("Готовлю улучшенный кадр…", "Preparing the enhanced frame…")
            elif self.source is None:
                msg = self._t("Здесь появится сравнение «до и после»", "Your before / after view will appear here")
            else:
                msg = self._t("Загружаю кадр…", "Loading frame…")
            c.create_text(cw / 2, ch / 2 - 12, text=msg, fill=TEXT,
                          font=("Segoe UI", 14, "bold"))
            if self.source is None:
                c.create_text(cw / 2, ch / 2 + 24, text=self._t(
                    "Улучшение идёт локально на вашей видеокарте · оригинал не изменяется",
                    "Enhancement runs locally on your GPU · the original is never modified"),
                    fill=MUTED, font=("Segoe UI", 10))
            return

        images = self._ensure_display_images(cw, ch)
        if images is None:
            return
        orig, enh, ox, oy, dw, dh = images
        self._view_rect = (ox, oy, dw, dh)
        show_after = self.preview_valid and enh is not None
        if show_after:
            split_px = max(0, min(dw, int(round(dw * self.split))))
            comp = enh.copy()
            if split_px > 0:
                comp.paste(orig.crop((0, 0, split_px, dh)), (0, 0))
            self._photo = ImageTk.PhotoImage(comp)
            c.create_image(ox, oy, image=self._photo, anchor="nw")
            # Ярлыки стоят в углах кадра, а не поверх перекрывающихся частей.
            self._badge(ox + 12, oy + 12, self._t("ДО", "BEFORE"), TEXT)
            active_model = self._active_model()
            model_name = ("REAL-ESRGAN" if getattr(active_model, "backend", "") == "free"
                          else active_model.name).upper()
            self._badge(ox + dw - 12, oy + 12, "ПОСЛЕ · " + model_name, ACCENT_HOVER, "ne")
            # Вертикальная шторка поверх картинки.
            x = ox + split_px
            c.create_line(x, oy, x, oy + dh, fill="#101319", width=6)
            c.create_line(x, oy, x, oy + dh, fill=ACCENT_HOVER, width=3)
            cy = oy + dh // 2
            r = max(18, min(23, dh // 24))
            c.create_oval(x - r - 2, cy - r + 1, x + r + 2, cy + r + 5, fill="#0b0d12", outline="")
            c.create_oval(x - r, cy - r, x + r, cy + r, fill=PANEL2, outline=ACCENT_HOVER, width=3)
            a = max(6, r // 3)
            # Две стрелки внутри ручки: ← →
            c.create_polygon(x - a - 4, cy, x - 3, cy - a + 2, x - 3, cy + a - 2,
                             fill=TEXT, outline="")
            c.create_polygon(x + a + 4, cy, x + 3, cy - a + 2, x + 3, cy + a - 2,
                             fill=TEXT, outline="")
            c.configure(cursor="sb_h_double_arrow")
        else:
            self._photo = ImageTk.PhotoImage(orig)
            c.create_image(ox, oy, image=self._photo, anchor="nw")
            self._badge(ox + 12, oy + 12, self._t("ДО · ОРИГИНАЛ", "BEFORE · ORIGINAL"), TEXT)
            hint = self._t("Нажмите «Показать до/после» — улучшенный кадр появится прямо здесь",
                           "Click “Show before/after” — the enhanced frame will appear here")
            # Подсказка внизу по центру, с плашкой.
            approx = len(hint) * 7 + 38
            bx1, bx2 = ox + dw // 2 - approx // 2, ox + dw // 2 + approx // 2
            by = oy + dh - 42
            if bx1 < ox:
                bx1, bx2 = ox + 10, ox + dw - 10
            c.create_rectangle(bx1, by, bx2, by + 28, fill="#11151b", outline=BORDER)
            c.create_text((bx1 + bx2) // 2, by + 14, text=hint, fill=TEXT,
                          font=("Segoe UI", 9))
            c.configure(cursor="arrow")

    def _set_split_from_x(self, x: int) -> None:
        if not self._view_rect or not self.preview_valid or self.enhanced_pil is None:
            return
        ox, oy, dw, dh = self._view_rect
        if dw <= 0:
            return
        value = max(0.02, min(0.98, (x - ox) / dw))
        if abs(value - self.split) > 0.0008:
            self.split = value
            self._redraw_view()

    def _on_picture_hover(self, event) -> None:
        if self.preview_valid and self.enhanced_pil is not None and self._view_rect:
            self.canvas.configure(cursor="sb_h_double_arrow")
        elif self.original_pil is not None:
            self.canvas.configure(cursor="arrow")

    def _on_picture_down(self, event) -> None:
        if getattr(self, "_color_pick_mode", False):
            self._pick_color_wb_at(event)
            return
        if not (self.preview_valid and self.enhanced_pil is not None) or self.busy_kind:
            return
        if self._view_rect is None:
            return
        ox, oy, dw, dh = self._view_rect
        # Клик по картинке тоже переставляет шторку — удобно без точного попадания в ручку.
        if ox <= event.x <= ox + dw and oy <= event.y <= oy + dh:
            self._dragging = True
            self._set_split_from_x(event.x)

    def _on_picture_drag(self, event) -> None:
        if self._dragging and self.preview_valid and not self.busy_kind:
            self._set_split_from_x(event.x)

    def _on_picture_up(self, _event) -> None:
        self._dragging = False

    # ------------------------------------------------------------- управление
    def _cancel_after(self, job_id):
        if job_id is not None:
            try:
                self.frame.after_cancel(job_id)
            except tk.TclError:
                pass
        return None

    def _invalidate_preview(self) -> None:
        self._cancel_color_grade()
        self.preview_valid = False
        self.enhanced_pil = None
        self._display_enhanced_pil = None
        self._display_cache = None
        self._display_images = None
        self.progress.label = ""
        self.progress.set(0.0)
        self._update_controls()

    def _update_position_label(self) -> None:
        if self.info is None:
            self.lbl_moment.configure(text="")
            return
        moment = min(float(self.info["duration"]), self.position + self.preview_span / 2)
        self.lbl_moment.configure(text=_clock(moment, tenths=False))

    def _primary_bg(self, enabled: bool) -> tuple[str, str]:
        return ("normal", ACCENT) if enabled else ("disabled", "#4a3928")

    def _set_button_enabled(self, button: tk.Button, enabled: bool, *, primary: bool = False,
                            danger: bool = False) -> None:
        if enabled:
            bg = ACCENT if primary else (STOP_COLOR if danger else PANEL2)
            fg = "#17191d" if primary else "#ffffff" if danger else TEXT
            active = ACCENT_HOVER if primary else (STOP_HOVER if danger else BORDER)
            button.configure(state="normal", bg=bg, fg=fg, activebackground=active,
                             cursor="hand2")
        else:
            bg = "#4a3928" if primary else (PANEL if not danger else "#5a2d2d")
            button.configure(state="disabled", bg=bg, fg="#8f806d",
                             disabledforeground="#8f806d", cursor="arrow")

    def _update_controls(self) -> None:
        busy = self.busy_kind is not None or self.batch_running
        has_source = self.source is not None
        usable = self._active_model_usable()
        self.btn_choose.configure(state="disabled" if busy else "normal")
        self.btn_choose.configure(cursor="arrow" if busy else "hand2")
        self.combo_model.configure(state="readonly" if self._topaz_ok and not busy else "disabled")
        self.combo_free.configure(state="readonly" if self._free_ready and not busy else "disabled")
        for button in (self.btn_topaz_recheck, self.btn_free_manage):
            button.configure(state="disabled" if busy else "normal",
                             cursor="arrow" if busy else "hand2")
        try:
            self.scale_pos.configure(state="normal" if has_source and not busy else "disabled")
        except tk.TclError:
            pass
        preview_enabled = has_source and not busy and usable
        self._set_button_enabled(self.btn_preview, preview_enabled,
                                 primary=preview_enabled and not self.preview_valid)
        full_enabled = has_source and self.preview_valid and not busy and usable
        fragment_mode = self.range_mode.get() == "part"
        if fragment_mode:
            self.btn_full.configure(text=self._t("Улучшить отрезок", "Enhance range"))
        else:
            self.btn_full.configure(text=self._t("Улучшить ещё раз", "Enhance again") if self.result_path
                                    else self._t("Улучшить всё видео", "Enhance whole video"))
        self._set_button_enabled(self.btn_full, full_enabled, primary=True)
        self._set_button_enabled(self.btn_batch, not busy)
        self.btn_preview.configure(text=self._t(
            "Показать до/после" if not self.preview_valid else "Обновить сравнение",
            "Show before/after" if not self.preview_valid else "Refresh comparison"))
        if busy:
            if not self._stop_shown:
                self.btn_stop.pack(side="right")
                self.btn_discard.pack(side="right", padx=(0, 8))
                self._stop_shown = True
            self._set_button_enabled(self.btn_stop, not self._stop_requested and self.busy_kind is not None,
                                     danger=True)
            self._set_button_enabled(self.btn_discard, not self._stop_requested and self.busy_kind is not None)
            self.btn_stop.configure(text=self._t("Остановить и сохранить", "Stop and save")
                                    if self.busy_kind == "full" else self._t("Остановить", "Stop"))
            self.btn_discard.configure(text=self._t("Отменить без сохранения", "Discard"))
        elif self._stop_shown:
            self.btn_stop.pack_forget()
            self.btn_discard.pack_forget()
            self._stop_shown = False
        show_open = (not busy) and self.result_path is not None and self.result_path.is_file()
        if show_open and not self._open_shown:
            # Сначала упаковываем «Открыть папку» правее, затем видео левее неё.
            self.btn_to_video.pack(side="right")
            self.btn_open_folder.pack(side="right")
            self.btn_open_folder.pack_configure(padx=(0, 8))
            self.btn_open_video.pack(side="right", padx=(0, 8))
            self._open_shown = True
        elif not show_open and self._open_shown:
            self.btn_open_video.pack_forget()
            self.btn_open_folder.pack_forget()
            self.btn_to_video.pack_forget()
            self._open_shown = False
        if show_open:
            self._set_button_enabled(self.btn_open_video, True, primary=True)
            self._set_button_enabled(self.btn_open_folder, True)
            self._set_button_enabled(self.btn_to_video, True)
            self.btn_open_video.configure(text=self._t("Открыть видео", "Open video"))
            self.btn_open_folder.configure(text=self._t("Открыть папку", "Open folder"))
            self.btn_to_video.configure(
                text=self._t("В «Видео» →", "To Video →"))
        self._refresh_color_controls()
        self._refresh_color_button()
        self._refresh_range_widgets()
        self._draw_file_bar()

    def _set_status(self, text: str, color: str = MUTED) -> None:
        try:
            self.status.configure(text=text, fg=color)
        except tk.TclError:
            pass

    def _refresh_app_busy(self) -> None:
        self.app.busy = self.busy_kind is not None or self.batch_running
        try:
            self.app._update_tabs()
        except (AttributeError, tk.TclError):
            pass
        try:
            self.app._refresh_work_indicator()
        except (AttributeError, tk.TclError):
            pass

    # ------------------------------------------------------------- задания
    def _missing_model_notice(self) -> None:
        msg = self._model_choice_error()
        self._set_status(msg, "#ff8a80")
        messagebox.showinfo(self._t("Модель ещё не готова", "Model is not ready"),
                            msg, parent=self.app.root)

    def _make_render(self, model, src: Path, info: dict, output: Path,
                     start_frame: int, total_frames: int, *, kind: str,
                     color: dict, wb, studio=None, batch: bool = False, fragment: bool = False):
        """Собрать задачу для Topaz tvai_up, Starlight или бесплатной Real-ESRGAN."""
        fps = float(info.get("fps") or 0) or 25.0
        width, height = int(info["width"]), int(info["height"])
        job = None
        env: dict[str, str] = {}
        backend = getattr(model, "backend", "tvai")
        if backend in ("tvai", "starlight"):
            found = uc.topaz_install()
            if not found:
                raise RuntimeError(self._model_choice_error())
            ffmpeg, models_dir = found
            env = uc.engine_env(models_dir)
            if backend == "starlight":
                neuro = uc.starlight_install()
                if neuro is None:
                    raise RuntimeError(self._model_choice_error())
                job = uc.StarlightJob(
                    ffmpeg, neuro, models_dir, src, output, model, width, height, fps,
                    start_frame, total_frames, with_audio=(kind == "full"), color_params=color,
                    wb_gains=wb, studio_grade=studio,
                    work_root=(output.parent if kind == "full" else None))
            else:
                job = uc.build_command(
                    ffmpeg, src, output, model, width, start=start_frame / fps,
                    duration=total_frames / fps,
                    with_audio=(kind == "full"), color_params=color, wb_gains=wb,
                    studio_grade=studio)
        elif backend == "free":
            if fm.runtime_exe() is None or not fm.is_installed(model):
                raise RuntimeError(self._model_choice_error())
            job = fm.FreeModelJob(
                str(vcore._ffmpeg()), model, src, output, width, height, fps,
                start_frame, total_frames, with_audio=(kind == "full"), color_params=color,
                wb_gains=wb, studio_grade=studio,
                work_root=(output.parent if kind == "full" else None))
        else:
            raise RuntimeError(self._t("неизвестный тип модели: ", "unknown model backend: ") + str(backend))
        meta = {"kind": kind, "output": output, "model_key": model.key, "model_name": model.name,
                "model_source": ("free" if backend == "free" else "topaz"),
                "backend": backend, "start_frame": int(start_frame),
                "total_frames": int(total_frames), "duration": total_frames / fps,
                "fps": fps, "cancel": False, "starlight": backend == "starlight",
                "free": backend == "free", "batch": bool(batch), "fragment": bool(fragment),
                "src": src, "width": width, "height": height,
                "src_duration": float(info.get("duration") or 0)}
        return job, env, meta

    def _start_preview(self) -> None:
        if self.busy_kind or self.batch_running or self.source is None or self.info is None:
            return
        if not self._active_model_usable():
            self._missing_model_notice()
            return
        model = self._active_model()
        if not self._confirm_starlight(model, "preview"):
            return
        fps = float(self.info.get("fps") or 0) or 25.0
        start_frame = max(0, min(self.total_frames - 1, int(round(self.position * fps))))
        frames = min(self.preview_frames, max(1, self.total_frames - start_frame))
        temp = uc.preview_temp_path()
        try:
            job, env, meta = self._make_render(
                model, self.source, self.info, temp, start_frame, frames, kind="preview",
                color=dict(self.color_params), wb=self.wb_gains,
                studio=cstudio.clone(self.studio_grade))
        except Exception as exc:                       # noqa: BLE001
            temp.unlink(missing_ok=True)
            messagebox.showerror(uc_messages_title(self), str(exc), parent=self.app.root)
            return
        self.preview_valid = False
        self.enhanced_pil = None
        self._display_enhanced_pil = None
        self._cancel_color_grade()
        self._color_pick_mode = False
        self._display_cache = None
        self._display_images = None
        self.progress.label = ""
        self.progress.set(0.0)
        self._redraw_view()
        if model.backend == "starlight":
            self._set_status(self._t(
                "Starlight Precise 2.6: загружаю тяжёлую модель… Первый прогресс появится после загрузки.",
                "Starlight Precise 2.6: loading the heavy model… The first progress will appear after it loads."), ORANGE)
        elif model.backend == "free":
            self._set_status(self._t(
                f"Real-ESRGAN: обрабатываю один пробный кадр… На RTX 3060 это около {max(1, round(model.seconds_per_frame))} с.",
                f"Real-ESRGAN: enhancing one sample frame… On RTX 3060 this takes about {max(1, round(model.seconds_per_frame))} s."), ORANGE)
        else:
            self._set_status(self._t("Готовлю пробный кадр…", "Preparing a sample frame…"), ACCENT)
        self._launch(job, env, meta)

    def _start_full(self) -> None:
        if self.busy_kind or self.batch_running or self.source is None or self.info is None or not self.preview_valid:
            return
        if not self._active_model_usable():
            self._missing_model_notice()
            return
        selected = self._selected_range(True)
        if selected is None:
            return
        a, b = selected
        model = self._active_model()
        fps = float(self.info.get("fps") or 0) or 25.0
        seconds = (b - a) / fps
        if not self._confirm_starlight(model, "full", seconds=seconds):
            return
        if model.backend == "free" and not self._confirm_free(model, seconds, b - a):
            return
        fragment = a > 0 or b < self.total_frames
        try:
            output = uc.output_path_for(self.source, fragment=fragment)
            job, env, meta = self._make_render(
                model, self.source, self.info, output, a, b - a, kind="full",
                color=dict(self.color_params), wb=self.wb_gains,
                studio=cstudio.clone(self.studio_grade), fragment=fragment)
        except OSError as exc:
            messagebox.showerror(uc_messages_title(self), str(exc), parent=self.app.root)
            return
        except Exception as exc:                       # noqa: BLE001
            messagebox.showerror(uc_messages_title(self), str(exc), parent=self.app.root)
            return
        self.progress.label = ""
        self.progress.set(0.0)
        if model.backend == "starlight":
            self._set_status(self._t(
                "Starlight Precise 2.6: начинаю очень долгий расчёт. «Остановить и сохранить» соберёт уже готовые кадры в короткий фрагмент.",
                "Starlight Precise 2.6: starting the very long render. Stop and save will assemble completed frames into a short fragment."), ORANGE)
        elif model.backend == "free":
            self._set_status(self._t(
                "Real-ESRGAN: начинаю покадровый рендер. «Остановить и сохранить» оставит уже готовый фрагмент.",
                "Real-ESRGAN: starting the per-frame render. Stop and save keeps the completed fragment."), ORANGE)
        else:
            self._set_status(self._t(
                "Начинаю улучшение выбранного отрезка…" if fragment else "Начинаю улучшение всего видео…",
                "Starting the selected range…" if fragment else "Starting full video enhancement…"), ACCENT)
        self._launch(job, env, meta)

    @staticmethod
    def _long_estimate(seconds: float) -> str:
        seconds = max(0.0, float(seconds))
        if seconds < 60:
            return f"≈ {max(1, round(seconds))} с"
        if seconds < 3600:
            return f"≈ {max(1, round(seconds / 60))} мин"
        if seconds < 86400:
            text = f"≈ {seconds / 3600:.1f} ч"
            return text.replace(".0 ч", " ч")
        return f"≈ {seconds / 86400:.1f} суток ({seconds / 3600:.0f} ч)"

    def _confirm_starlight(self, model, kind: str, *, seconds: float | None = None) -> bool:
        """Явное предупреждение перед каждой пробой/рендером Starlight."""
        if getattr(model, "backend", "tvai") != "starlight":
            return True
        fps = float(self.info.get("fps") or 0) or 25.0 if self.info else 25.0
        if seconds is None:
            seconds = (self.preview_frames / fps) if kind == "preview" else float(self.info.get("duration") or 0)
        # Измерено на этой RTX 3060: 31 кадр (1,033 с) за 318,5 с → ~5,1 мин на секунду.
        minutes = seconds * 5.1
        if minutes < 60:
            estimate = f"≈ {max(1, round(minutes))} мин"
        elif minutes < 24 * 60:
            estimate = f"≈ {minutes / 60:.1f} ч"
        else:
            estimate = f"≈ {minutes / 1440:.1f} суток ({minutes / 60:.0f} ч)"
        if kind == "preview":
            head = self._t(
                "Starlight Precise 2.6 — очень медленная модель.\n\n"
                f"На этой RTX 3060 проба {seconds:g} с займёт {estimate}. Обычно первая загрузка модели занимает несколько минут; прогресс появится не сразу.\n\n"
                "Продолжить пробу?",
                "Starlight Precise 2.6 is a very slow model.\n\n"
                f"On this RTX 3060 a {seconds:g} s sample will take {estimate}. The first model load takes several minutes; progress will not appear immediately.\n\n"
                "Continue with the sample?")
        else:
            head = self._t(
                "Starlight Precise 2.6 — очень долгий полный рендер.\n\n"
                f"Оценка для выбранного объёма: {estimate} непрерывной работы видеокарты. «Остановить и сохранить» соберёт уже готовые кадры в короткий фрагмент. Закрытие KeyFlows прервёт расчёт без сохранения результата.\n\n"
                "Начинать расчёт на Starlight?",
                "Starlight Precise 2.6 is an extremely long full render.\n\n"
                f"Estimate for the selected amount: {estimate} of continuous GPU work. Stop and save will assemble completed frames into a short fragment. Closing KeyFlows stops without saving a result.\n\n"
                "Start the render with Starlight?")
        return bool(messagebox.askyesno(self._t("Очень медленная модель", "Very slow model"),
                                        head, icon="warning", parent=self.app.root))

    def _confirm_free(self, model, seconds: float, frames: int) -> bool:
        estimate = self._long_estimate(seconds * model.seconds_per_frame)
        per_frame = max(0.1, model.seconds_per_frame)
        head = self._t(
            f"Бесплатная открытая модель: {model.title_ru}.\n\n"
            f"На RTX 3060 один кадр 1080p занимает около {per_frame:g} с. Для выбранного объёма ({_clock(seconds)}, {frames} кадров) ориентир: {estimate}.\n\n"
            "Это покадровый Real-ESRGAN: он может перерисовывать мелкие буквы, текст на майке и детали лица. Работает без Topaz Video. «Остановить и сохранить» оставит уже готовый фрагмент.\n\nПродолжить?",
            f"Free open model: {model.title_en}.\n\n"
            f"On an RTX 3060 one 1080p frame takes about {per_frame:g} s. For the selected amount ({_clock(seconds)}, {frames} frames) the estimate is {estimate}.\n\n"
            "This is frame-by-frame Real-ESRGAN: it may redraw small letters, shirt text and facial detail. It needs no Topaz Video. Stop and save keeps the completed fragment.\n\nContinue?")
        return bool(messagebox.askyesno(self._t("Бесплатная модель — медленно", "Free model — slow"),
                                        head, icon="warning", parent=self.app.root))

    def _engine_missing(self, starlight: bool = False) -> None:
        if starlight:
            msg = self._t(
                "Для Starlight Precise 2.6 не найден локальный neuroserver.exe. Он входит в установленный Topaz Video; "
                "проверьте папку neuroserver рядом с ffmpeg.exe или задайте KEYFLOWS_TOPAZ_NEUROSERVER.",
                "The local neuroserver.exe for Starlight Precise 2.6 was not found. It ships inside Topaz Video; "
                "check the neuroserver folder next to ffmpeg.exe or set KEYFLOWS_TOPAZ_NEUROSERVER.")
        else:
            msg = self._t(
                "Не найден локальный движок Topaz Video. Нужна установленная программа Topaz Video с моделями. "
                "Проверьте установку или задайте путь в переменной KEYFLOWS_TOPAZ_FFMPEG.",
                "The local Topaz Video engine was not found. Install Topaz Video with its models, "
                "or set KEYFLOWS_TOPAZ_FFMPEG to its ffmpeg.exe.")
        self._set_status(msg, "#ff8a80")
        messagebox.showerror(uc_messages_title(self), msg)

    def _launch(self, cmd, env: dict[str, str], meta: dict) -> None:
        job = uc.RenderJob(cmd, env) if isinstance(cmd, (list, tuple)) else cmd
        self._job = job
        self._job_meta = meta
        self.busy_kind = meta["kind"]
        self._worker_done = False
        self._stop_requested = False
        self._update_controls()
        self._refresh_app_busy()
        self.events = queue.Queue()
        self._job_thread = threading.Thread(target=self._worker, args=(job, meta), daemon=True)
        self._job_thread.start()
        self._ensure_poll()

    def _ensure_poll(self) -> None:
        if self._poll_id is None and self._alive:
            self._poll_id = self.frame.after(80, self._poll_events)

    def _worker(self, job, meta: dict) -> None:
        rc = -1
        out = meta["output"]
        try:
            job.start()
            if job.cancel_event.is_set():
                job.cancel()
            for block in job.progress():
                self.events.put(("progress", block))
            rc = job.wait()
            discard = job.cancel_event.is_set() and not getattr(job, "save_requested", False)
            if discard:
                out.unlink(missing_ok=True)
                self.events.put(("cancelled", meta))
                return
            saved_ok = rc == 0 and out.is_file() and out.stat().st_size > 0
            if not saved_ok and getattr(job, "save_requested", False) and out.is_file() and out.stat().st_size > 0:
                # Некоторые сборки ffmpeg после 'q' возвращают ненулевой код,
                # но уже успевают записать корректный закрытый MP4.
                try:
                    saved_ok = float(vcore.probe_video(out).get("duration") or 0) > 0
                except Exception:                      # noqa: BLE001
                    saved_ok = False
            if not saved_ok:
                err = job.error_tail()
                out.unlink(missing_ok=True)
                if getattr(job, "save_requested", False):
                    err = self._t("Не удалось сохранить фрагмент: ", "Could not save the fragment: ") + err
                self.events.put(("failed", meta, err))
                return
            if meta["kind"] == "preview":
                try:
                    original, enhanced = uc.matching_frames(
                        meta["src"], out, meta["start_frame"])
                    out.unlink(missing_ok=True)
                    self.events.put(("preview_done", original, enhanced, meta))
                except Exception as exc:               # noqa: BLE001
                    out.unlink(missing_ok=True)
                    self.events.put(("failed", meta, str(exc)))
                return
            # MP4 закрыт (обычно штатно). Измеряем фактически сохранённое время.
            try:
                saved_duration = float(vcore.probe_video(out).get("duration") or 0)
            except Exception:                          # noqa: BLE001
                saved_duration = float(meta["duration"])
            target = float(meta["duration"])
            tolerance = max(0.10, 1.5 / max(1.0, float(meta["fps"])))
            stopped_early = bool(getattr(job, "save_requested", False) and saved_duration < target - tolerance)
            if getattr(job, "saved_partial", False):
                stopped_early = True
            if stopped_early and not meta.get("fragment"):
                try:
                    partial_path = uc.output_path_for(meta["src"], fragment=True)
                    os.replace(out, partial_path)
                    out = partial_path
                    meta["output"] = out
                except OSError:
                    pass
            meta["stopped_early"] = stopped_early
            meta["saved_duration"] = saved_duration
            meta["partial"] = bool(meta.get("fragment") or stopped_early)
            self.events.put(("full_done", meta))
        except Exception as exc:                       # noqa: BLE001
            if rc == -1 and out.exists():
                out.unlink(missing_ok=True)
            self.events.put(("failed", meta, str(exc)))
        finally:
            job.close()

    def _cancel_job(self) -> None:
        job = self._job
        if job is None or self.busy_kind is None:
            return
        if self._job_meta is not None:
            self._job_meta["cancel"] = True
        self._stop_requested = True
        if self.batch_running:
            self.batch_stop_requested = True
        if self.busy_kind == "full" and hasattr(job, "request_stop"):
            job.request_stop(save=True)
            self._set_status(self._t("Останавливаю и сохраняю готовый фрагмент…",
                                     "Stopping and saving the completed fragment…"), ORANGE)
        else:
            job.cancel()
            self._set_status(self._t("Останавливаю…", "Stopping…"), ORANGE)
        self.btn_stop.configure(state="disabled", cursor="arrow")
        self.btn_discard.configure(state="disabled", cursor="arrow")

    def _discard_job(self) -> None:
        job = self._job
        if job is None or self.busy_kind is None or self._stop_requested:
            return
        if self._job_meta is not None:
            self._job_meta["cancel"] = True
        self._stop_requested = True
        if self.batch_running:
            self.batch_stop_requested = True
        job.cancel()
        self._set_status(self._t("Отменяю без сохранения…", "Discarding without saving…"), ORANGE)
        self.btn_stop.configure(state="disabled", cursor="arrow")
        self.btn_discard.configure(state="disabled", cursor="arrow")

    def _poll_events(self) -> None:
        self._poll_id = None
        if not self._alive:
            return
        try:
            while True:
                item = self.events.get_nowait()
                kind = item[0]
                if kind == "progress":
                    self._on_progress(item[1])
                elif kind == "preview_done":
                    self._on_preview_done(item[1], item[2], item[3])
                elif kind == "full_done":
                    self._on_full_done(item[1])
                elif kind == "failed":
                    self._on_failed(item[1], item[2])
                elif kind == "cancelled":
                    self._on_cancelled(item[1])
                elif kind == "graded":
                    self._on_graded(item[1], item[2])
                elif kind == "grade_failed":
                    self._on_grade_failed(item[1], item[2])
        except queue.Empty:
            pass
        if (self._grade_pending or self.busy_kind is not None or not self.events.empty()
                or self._job_thread is not None and self._job_thread.is_alive()):
            self._ensure_poll()

    def _on_progress(self, block: dict) -> None:
        meta = self._job_meta
        if meta is None or self.busy_kind is None:
            return
        total = max(0.001, float(meta.get("duration") or 1.0))
        if "_percent" in block:
            try:
                percent = max(0.0, min(99.9, float(block["_percent"])))
            except (TypeError, ValueError):
                percent = 0.0
        else:
            try:
                raw = block.get("out_time_us") or block.get("out_time_ms") or "0"
                seconds = int(raw) / 1_000_000.0
            except (TypeError, ValueError):
                seconds = 0.0
            percent = max(0.0, min(99.9, seconds / total * 100.0))
        self.progress.set(percent)
        total_frames = int(meta.get("total_frames") or 0)
        try:
            frame = int(block.get("frame") or 0)
            fps = float(block.get("fps") or 0)
        except (TypeError, ValueError):
            frame, fps = 0, 0.0
        eta = (max(0, total_frames - frame) / fps) if fps > 0 and total_frames else None
        eta_text = _eta_text(eta) if eta is not None else "…"
        self._batch_live(percent, frame, total_frames)
        if meta.get("starlight"):
            if block.get("_stage") == "encode":
                self._set_status(self._t(
                    "Starlight: кадры готовы, собираю готовый MP4…",
                    "Starlight: frames are ready, assembling the MP4…"), ORANGE)
                return
            if meta["kind"] == "preview":
                self._set_status(self._t(
                    f"Starlight Precise 2.6 · проба · {percent:.0f}% · кадр {frame} из {total_frames} · осталось ~{eta_text}",
                    f"Starlight Precise 2.6 · sample · {percent:.0f}% · frame {frame} of {total_frames} · about {eta_text} left"), ORANGE)
            else:
                self._set_status(self._t(
                    f"Starlight · всё видео · {percent:.0f}% · кадр {frame} из {total_frames} · осталось ~{eta_text}",
                    f"Starlight · full video · {percent:.0f}% · frame {frame} of {total_frames} · about {eta_text} left"), ORANGE)
            return
        if meta.get("free"):
            if block.get("_stage") == "encode":
                self._set_status(self._t(
                    "Real-ESRGAN: кадры готовы, собираю MP4…",
                    "Real-ESRGAN: frames are ready, assembling the MP4…"), ORANGE)
            elif meta["kind"] == "preview":
                self._set_status(self._t(
                    f"Real-ESRGAN · пробный кадр · {percent:.0f}%",
                    f"Real-ESRGAN · sample frame · {percent:.0f}%"), ORANGE)
            else:
                self._set_status(self._t(
                    f"Real-ESRGAN · кадр {frame} из {total_frames} · {percent:.0f}% · осталось ~{eta_text}",
                    f"Real-ESRGAN · frame {frame} of {total_frames} · {percent:.0f}% · about {eta_text} left"), ORANGE)
            self._batch_live(percent, frame, total_frames)
            return
        if meta["kind"] == "preview":
            self._set_status(self._t(
                f"Пробный фрагмент · {percent:.0f}% · осталось ~{eta_text}",
                f"Sample clip · {percent:.0f}% · about {eta_text} left"), ACCENT)
        else:
            self._set_status(self._t(
                f"Улучшаю всё видео · {percent:.0f}% · кадр {frame} из {total_frames} · осталось ~{eta_text}",
                f"Enhancing full video · {percent:.0f}% · frame {frame} of {total_frames} · about {eta_text} left"), ACCENT)
        self._batch_live(percent, frame, total_frames)

    def _finish_busy(self) -> None:
        self.busy_kind = None
        self._job = None
        self._job_meta = None
        self._worker_done = True
        self._stop_requested = False
        self._update_controls()
        self._refresh_app_busy()

    def _on_preview_done(self, original, enhanced, meta: dict) -> None:
        self.original_pil = Image.fromarray(cv2.cvtColor(original, cv2.COLOR_BGR2RGB))
        self.enhanced_pil = Image.fromarray(cv2.cvtColor(enhanced, cv2.COLOR_BGR2RGB))
        self._display_enhanced_pil = None
        self.preview_valid = True
        self.split = 0.5
        self._display_cache = None
        self._display_images = None
        self._finish_busy()
        self.progress.set(100.0)
        self.progress.done_label(self._t("Готово", "Done"))
        self._redraw_view()
        self._set_status(self._t(
            "Сравнение готово. Потяните оранжевый ползунок на картинке, затем можно улучшить всё видео.",
            "Comparison ready. Drag the orange handle on the picture; then you can enhance the whole video."),
            GREEN)
        self._schedule_color_grade(0)

    def _on_full_done(self, meta: dict) -> None:
        if meta.get("batch"):
            self._finish_busy()
            self.progress.label = ""
            self.progress.set(0.0)
            self._batch_after_item(True, meta=meta)
            return
        self.result_path = meta["output"]
        self._finish_busy()
        self.progress.set(100.0)
        label = self._t("Фрагмент", "Fragment") if meta.get("partial") else self._t("Готово", "Done")
        self.progress.done_label(label)
        duration = float(meta.get("saved_duration") or meta.get("duration") or 0)
        if meta.get("stopped_early"):
            self._set_status(self._t(
                f"Остановлено — сохранён фрагмент {_clock(duration)}: {meta['output'].name}  ·  {meta['output'].parent}",
                f"Stopped — saved {_clock(duration)} fragment: {meta['output'].name}  ·  {meta['output'].parent}"), GREEN)
        elif meta.get("fragment"):
            self._set_status(self._t(
                f"Готов выбранный фрагмент {_clock(duration)}: {meta['output'].name}  ·  {meta['output'].parent}",
                f"Selected {_clock(duration)} fragment is ready: {meta['output'].name}  ·  {meta['output'].parent}"), GREEN)
        else:
            self._set_status(self._t(
                f"Готово: {meta['output'].name}  ·  {meta['output'].parent}",
                f"Done: {meta['output'].name}  ·  {meta['output'].parent}"), GREEN)
        try:
            prefix = self._t("Улучшайзер: сохранён фрагмент — ", "Enhancer: fragment saved — ") if meta.get("partial") else self._t("Улучшайзер: готово — ", "Enhancer: done — ")
            self.app.log_line(prefix + str(meta["output"]))
        except (AttributeError, tk.TclError):
            pass

    def _on_failed(self, meta: dict, error: str) -> None:
        if meta.get("batch"):
            self._finish_busy()
            self.progress.label = ""
            self.progress.set(0.0)
            self._batch_after_item(False, str(error))
            return
        # Остаточный файл уже удалён рабочим потоком; на всякий случай проверяем.
        out = meta.get("output")
        if isinstance(out, Path) and out.exists() and meta["kind"] == "preview":
            try:
                out.unlink()
            except OSError:
                pass
        self._finish_busy()
        self.progress.set(0.0)
        short = str(error).splitlines()[-1][:300] if str(error).strip() else "неизвестная ошибка"
        self._set_status(self._t("Ошибка улучшения: ", "Enhancement error: ") + short, "#ff8a80")
        if meta["kind"] == "preview":
            self._redraw_view()
        try:
            self.app.log_line("Улучшайзер: " + short)
        except (AttributeError, tk.TclError):
            pass

    def _on_cancelled(self, meta: dict) -> None:
        if meta.get("batch"):
            self._finish_busy()
            self.progress.label = ""
            self.progress.set(0.0)
            self._batch_after_item(False)
            return
        self._finish_busy()
        self.progress.label = ""
        self.progress.set(0.0)
        self._set_status(self._t("Остановлено. Файл не сохранён.",
                                 "Stopped. The file was not saved."), MUTED)
        self._redraw_view()

    # ------------------------------------------------------ пакетная очередь
    def _show_batch(self, paths=None) -> None:
        if self.busy_kind:
            return
        win = self.batch_window
        try:
            alive = win is not None and win.winfo_exists()
        except (AttributeError, tk.TclError):
            alive = False
        if not alive:
            self.batch_window = EnhancerBatchWindow(self)
            win = self.batch_window
        else:
            win.lift()
        if paths:
            self._batch_add_paths(paths)
        win.refresh()

    def _batch_add_paths(self, paths) -> None:
        if self.batch_running:
            return
        expanded: list[Path] = []
        for raw in paths:
            p = Path(raw)
            if p.is_dir():
                try:
                    expanded += [f for f in sorted(p.iterdir()) if f.is_file()]
                except OSError:
                    pass
            else:
                expanded.append(p)
        existing = {item["path"].resolve() for item in self.batch_items}
        for p in expanded:
            try:
                resolved = p.resolve()
            except OSError:
                resolved = p
            if resolved in existing:
                continue
            item = {"path": p, "name": p.name, "status": "ожидает", "info": None,
                    "duration": 0.0, "output": None, "error": "", "saved_duration": 0.0}
            try:
                if not p.is_file():
                    raise RuntimeError("файл не найден")
                if core.kind_of(p) != "video":
                    raise RuntimeError("это не видеофайл")
                info = vcore.probe_video(p)
                if float(info.get("duration") or 0) <= 0 or int(info.get("width") or 0) < 16:
                    raise RuntimeError("не удалось прочитать параметры видео")
                item["info"] = info
                item["duration"] = float(info["duration"])
            except Exception as exc:                   # noqa: BLE001
                item["status"] = "не читается"
                item["error"] = str(exc)
            self.batch_items.append(item)
            existing.add(resolved)
        if self.batch_window is not None:
            try:
                self.batch_window.refresh()
            except tk.TclError:
                pass

    def _batch_remove(self, indices: list[int]) -> None:
        if self.batch_running:
            return
        for i in sorted(set(indices), reverse=True):
            if 0 <= i < len(self.batch_items):
                self.batch_items.pop(i)
        if self.batch_window is not None:
            try:
                self.batch_window.refresh()
            except tk.TclError:
                pass

    def _batch_clear_finished(self) -> None:
        if self.batch_running:
            return
        self.batch_items = [it for it in self.batch_items if it["status"] not in ("готово", "фрагмент")]
        if self.batch_window is not None:
            self.batch_window.refresh()

    def _batch_retry_unfinished(self) -> None:
        if self.batch_running:
            return
        for it in self.batch_items:
            if it["status"] in ("ошибка", "остановлено", "отменено") and it.get("info") is not None:
                it["status"] = "ожидает"
                it["error"] = ""
                it["output"] = None
        if self.batch_window is not None:
            self.batch_window.refresh()

    def _batch_start(self) -> None:
        if self.batch_running or self.busy_kind or not self.batch_items:
            return
        pending = [it for it in self.batch_items if it["status"] == "ожидает" and it.get("info")]
        if not pending:
            if self.batch_window is not None:
                self.batch_window.note("Нет файлов со статусом «ожидает». Добавьте видео или нажмите «Повторить неготовые».")
            return
        if not self._active_model_usable():
            self._missing_model_notice()
            return
        model = self._active_model()
        total_seconds = sum(max(1, round(it["duration"] * (float(it["info"].get("fps") or 0) or 25.0)))
                            / (float(it["info"].get("fps") or 0) or 25.0) for it in pending)
        lines = [self._t(f"В очереди файлов: {len(pending)}. Каждый будет обработан целиком, по очереди.",
                         f"Files in the queue: {len(pending)}. Each will be processed completely, one at a time."),
                 self._t("Модель и настройки цвета — общие для всей очереди. Уже готовые файлы повторно не трогаются.",
                         "The model and colour settings are shared. Completed files are never redone.")]
        slow = getattr(model, "backend", "tvai")
        if slow == "free":
            estimate = sum(it["duration"] for it in pending) * model.seconds_per_frame
            lines += ["", self._t(
                f"Бесплатная модель {model.title_ru}. На RTX 3060 суммарная оценка: {self._long_estimate(estimate)}. Real-ESRGAN может перерисовывать буквы, текст на одежде и мелкие детали лица.",
                f"Free model {model.title_en}. On RTX 3060 the combined estimate is {self._long_estimate(estimate)}. Real-ESRGAN may redraw letters, clothing text and facial detail.")]
        elif slow == "starlight":
            estimate = total_seconds * 5.1 * 60.0
            lines += ["", self._t(
                f"Starlight Precise 2.6 — очень медленно. Суммарная оценка: {self._long_estimate(estimate)} непрерывной работы GPU.",
                f"Starlight Precise 2.6 is very slow. Combined estimate: {self._long_estimate(estimate)} of continuous GPU work.")]
        lines += ["", self._t(
            "«Остановить и сохранить» остановит очередь после сборки уже готового фрагмента текущего файла. Остальные останутся не начатыми.",
            "Stop and save stops the queue after assembling the completed fragment of the current file. The rest stay unstarted."),
            "", self._t("Запустить очередь?", "Start the queue?")]
        if not messagebox.askyesno(self._t("Пакетная очередь улучшения", "Enhancement batch queue"),
                                   "\n".join(lines),
                                   icon=("warning" if slow in ("free", "starlight") else "question"),
                                   parent=self.app.root):
            return
        self.batch_settings = {"model": model, "color": dict(self.color_params),
                               "wb": self.wb_gains, "studio": cstudio.clone(self.studio_grade),
                               "source": self.model_source}
        self.batch_running = True
        self.batch_stop_requested = False
        self.batch_stop_after_current = False
        self.batch_index = 0
        self.result_path = None
        self._stop_requested = False
        self._update_controls()
        self._refresh_app_busy()
        self._batch_start_next()

    def _batch_start_next(self) -> None:
        if not self.batch_running or self.batch_settings is None:
            return
        try:
            while self.batch_index < len(self.batch_items):
                item = self.batch_items[self.batch_index]
                if item["status"] != "ожидает" or not item.get("info"):
                    self.batch_index += 1
                    continue
                path = item["path"]
                info = item["info"]
                fps = float(info.get("fps") or 0) or 25.0
                total = max(1, int(round(float(info["duration"]) * fps)))
                try:
                    output = uc.output_path_for(path, fragment=False)
                    job, env, meta = self._make_render(
                        self.batch_settings["model"], path, info, output, 0, total,
                        kind="full", color=dict(self.batch_settings["color"]),
                        wb=self.batch_settings["wb"],
                        studio=self.batch_settings.get("studio"), batch=True)
                except Exception as exc:               # noqa: BLE001
                    item["status"] = "ошибка"
                    item["error"] = str(exc)
                    self.batch_index += 1
                    continue
                item["status"] = "улучшается"
                item["output"] = output
                item["error"] = ""
                self._batch_refresh_window()
                self._launch(job, env, meta)
                return
            self._batch_finish()
        except Exception as exc:                       # noqa: BLE001
            self._batch_finish(str(exc))

    def _batch_live(self, percent: float, frame: int, total_frames: int) -> None:
        if not self.batch_running or self.batch_window is None:
            return
        try:
            if self.batch_window.winfo_exists():
                self.batch_window.set_live(percent, frame, total_frames)
        except (AttributeError, tk.TclError):
            pass

    def _batch_refresh_window(self) -> None:
        if self.batch_window is None:
            return
        try:
            if self.batch_window.winfo_exists():
                self.batch_window.refresh()
        except (AttributeError, tk.TclError):
            pass

    def _batch_after_item(self, success: bool, error: str | None = None, meta: dict | None = None) -> None:
        if not self.batch_running or not (0 <= self.batch_index < len(self.batch_items)):
            return
        item = self.batch_items[self.batch_index]
        if success and meta is not None:
            item["status"] = "фрагмент" if meta.get("partial") else "готово"
            item["output"] = meta.get("output")
            item["saved_duration"] = meta.get("saved_duration", 0.0)
            item["error"] = ""
        elif error is not None:
            item["status"] = "ошибка"
            item["error"] = str(error).splitlines()[-1][:360] if str(error).strip() else "неизвестная ошибка"
            item["output"] = None
        else:
            item["status"] = "отменено"
            item["output"] = None
        self._batch_refresh_window()
        if self.batch_stop_requested or self.batch_stop_after_current:
            for it in self.batch_items[self.batch_index + 1:]:
                if it["status"] == "ожидает":
                    it["status"] = "остановлено"
            self._batch_finish()
            return
        self.batch_index += 1
        if self._alive:
            self.frame.after(160, self._batch_start_next)

    def _batch_stop_after_current(self) -> None:
        if not self.batch_running:
            return
        self.batch_stop_after_current = True
        if self.batch_window is not None:
            try:
                self.batch_window.note(self._t(
                    "Текущий файл будет доделан полностью, следующие останутся не начатыми.",
                    "The current file will finish completely; the following files stay unstarted."))
            except tk.TclError:
                pass

    def _batch_finish(self, error: str = "") -> None:
        if not self.batch_running:
            return
        self.batch_running = False
        pending_stop = self.batch_stop_requested or self.batch_stop_after_current
        self.batch_settings = None
        self.batch_stop_requested = False
        self.batch_stop_after_current = False
        counts = {key: sum(1 for it in self.batch_items if it["status"] == key)
                  for key in ("готово", "фрагмент", "ошибка", "отменено", "остановлено", "ожидает")}
        if error:
            self._set_status(self._t("Ошибка очереди: ", "Queue error: ") + error, "#ff8a80")
            summary = "Ошибка очереди: " + error
        else:
            parts = [self._t(f"готово {counts['готово']}", f"done {counts['готово']}")]
            if counts["фрагмент"]:
                parts.append(self._t(f"фрагментов {counts['фрагмент']}", f"fragments {counts['фрагмент']}"))
            if counts["ошибка"]:
                parts.append(self._t(f"ошибок {counts['ошибка']}", f"errors {counts['ошибка']}"))
            if counts["остановлено"] or counts["отменено"]:
                parts.append(self._t(f"не завершено {counts['остановлено'] + counts['отменено']}", f"not completed {counts['остановлено'] + counts['отменено']}"))
            summary = (self._t("Очередь остановлена: ", "Queue stopped: ") if pending_stop
                       else self._t("Очередь завершена: ", "Queue finished: ")) + " · ".join(parts)
            color = ORANGE if pending_stop else (GREEN if not counts["ошибка"] else "#ffb74d")
            self._set_status(summary, color)
            try:
                self.app.log_line("Улучшайзер: " + summary)
            except (AttributeError, tk.TclError):
                pass
        for it in reversed(self.batch_items):
            if it["status"] in ("готово", "фрагмент") and isinstance(it.get("output"), Path) and it["output"].is_file():
                self.result_path = it["output"]
                break
        self._update_controls()
        self._refresh_app_busy()
        self._batch_refresh_window()
        if self.batch_window is not None:
            try:
                self.batch_window.refresh(summary=summary)
            except tk.TclError:
                pass

    # ---------------------------------------------------------- результат
    def _open_result(self) -> None:
        if self.result_path is not None and self.result_path.is_file():
            try:
                os.startfile(str(self.result_path))
            except OSError as exc:
                self._set_status(str(exc), "#ff8a80")

    def _open_folder(self) -> None:
        if self.result_path is not None and self.result_path.is_file():
            try:
                os.startfile(str(self.result_path.parent))
            except OSError as exc:
                self._set_status(str(exc), "#ff8a80")

    def to_video(self) -> None:
        """Передать готовый результат улучшения на вкладку «Видео»."""
        if not (self.result_path is not None and self.result_path.is_file()):
            self._set_status(self._t(
                "Сначала улучшите видео — готового результата ещё нет.",
                "Enhance a video first — there is no finished result yet."),
                "#ff8a80")
            return
        try:
            self.app.handoff_video(self.result_path, "video")
        except Exception as exc:                       # noqa: BLE001
            self._set_status(self._t(
                "Не удалось передать видео в «Видео»: ",
                "Could not hand off to Video: ") + str(exc), "#ff8a80")

    def shutdown(self) -> None:
        self._alive = False
        self.batch_running = False
        self.batch_stop_requested = True
        self._cancel_color_grade()
        self._refresh_timer = self._cancel_after(self._refresh_timer)
        self._configure_timer = self._cancel_after(self._configure_timer)
        self._poll_id = self._cancel_after(self._poll_id)
        job = self._job
        meta = self._job_meta
        if job is not None:
            job.cancel()
            t = self._job_thread
            if t is not None and t.is_alive():
                # У Starlight после остановки удаляются тысячи PNG-кадров.
                # Даём рабочему потоку время домыть временную папку до выхода.
                t.join(timeout=(30.0 if meta and meta.get("starlight") else 3.0))
            if meta is not None and self.busy_kind is not None:
                out = meta.get("output")
                if isinstance(out, Path) and out.exists():
                    try:
                        out.unlink()
                    except OSError:
                        pass
        self.busy_kind = None
        self._job = None


class EnhancerBatchWindow(tk.Toplevel):
    """Очередь файлов для «Улучшения». Управляет ею EnhancerPage (один GPU-поток)."""

    def __init__(self, page: EnhancerPage) -> None:
        super().__init__(page.app.root)
        self.page = page
        self.app = page.app
        self.configure(bg=PANEL)
        self.transient(page.app.root)
        self.resizable(True, True)
        self.minsize(930, 560)
        page.app._place_centered(self, 1180, 700)
        self.title(page._t("Пакетная очередь улучшения — KeyFlows",
                           "Enhancement batch queue — KeyFlows"))
        self.body, self.footer = page.app._dialog_shell(
            self, page._t("Пакетная очередь улучшения", "Enhancement batch queue"), self.close)
        self.lbl_summary = tk.Label(self.body, text="", bg=PANEL, fg=TEXT,
                                    font=("Segoe UI", 10, "bold"), justify="left", anchor="w")
        self.lbl_summary.pack(fill="x")
        self.lbl_intro = tk.Label(self.body, text=page._t(
            "Файлы обрабатываются последовательно на одной видеокарте. Модель и «Цвет и свет» одинаковы для всей очереди. "
            "Остановка сохраняет уже готовый фрагмент текущего файла. Каждый файл здесь рендерится целиком.",
            "Files run sequentially on one GPU. The model and colour settings are shared. Stopping saves the completed fragment of the current file. Each file here renders in full."),
            bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left", anchor="w",
            wraplength=1120)
        self.lbl_intro.pack(fill="x", pady=(3, 8))
        table = tk.Frame(self.body, bg=PANEL)
        self.tree = ttk.Treeview(table, columns=("dur", "status", "result"),
                                 show="tree headings", height=11, selectmode="extended")
        self.tree.heading("#0", text=page._t("Файл", "File"))
        self.tree.heading("dur", text=page._t("Длина", "Length"))
        self.tree.heading("status", text=page._t("Статус", "Status"))
        self.tree.heading("result", text=page._t("Результат / причина", "Result / reason"))
        self.tree.column("#0", width=330)
        self.tree.column("dur", width=80, anchor="center")
        self.tree.column("status", width=150)
        self.tree.column("result", width=540)
        sb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for tag, color in (("ok", "#7bd88f"), ("bad", "#ff8a80"), ("work", ACCENT_HOVER),
                           ("wait", TEXT), ("stop", MUTED)):
            self.tree.tag_configure(tag, foreground=color)
        table.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())

        self.lbl_live = tk.Label(self.body, text="", bg=PANEL, fg=ORANGE,
                                 font=("Segoe UI", 9), anchor="w", justify="left")
        self.lbl_live.pack(fill="x", pady=(8, 2))
        self.bar = ProgressBar(self.body, height=26, bg=PANEL)
        self.bar.pack(fill="x", pady=(2, 4))
        self.lbl_note = tk.Label(self.body, text="", bg=PANEL, fg=MUTED,
                                 font=("Segoe UI", 9), anchor="w", justify="left")
        self.lbl_note.pack(fill="x", pady=(2, 3))
        controls = tk.Frame(self.body, bg=PANEL)
        controls.pack(fill="x", pady=(5, 0))
        self.btn_stop = page._button(controls, page._t("Остановить и сохранить", "Stop and save"),
                                     page._cancel_job, "danger")
        self.btn_stop.pack(side="right")
        self.btn_discard = page._button(controls, page._t("Отменить без сохранения", "Discard"),
                                        page._discard_job)
        self.btn_discard.pack(side="right", padx=(0, 8))
        self.btn_after = page._button(controls, page._t("После текущего", "After current"),
                                      self.after_current)
        self.btn_after.pack(side="right", padx=(0, 8))

        self.btn_add = page.app._outline_button(self.footer, page._t("Добавить видео…", "Add videos…"), self.add_files)
        self.btn_remove = page.app._outline_button(self.footer, page._t("Убрать выбранные", "Remove selected"), self.remove_selected)
        self.btn_retry = page.app._outline_button(self.footer, page._t("Повторить неготовые", "Retry unfinished"), self.retry_unfinished)
        self.btn_clear = page.app._outline_button(self.footer, page._t("Убрать готовые", "Clear finished"), self.clear_finished)
        self.btn_start = page.app._outline_button(self.footer, page._t("Старт очереди", "Start queue"), self.start)
        for btn in (self.btn_add, self.btn_remove, self.btn_retry, self.btn_clear, self.btn_start):
            btn.master.pack(side="left", padx=(0, 7))
        self.refresh()

    def retranslate(self) -> None:
        p = self.page
        self.title(p._t("Пакетная очередь улучшения — KeyFlows",
                        "Enhancement batch queue — KeyFlows"))
        self.lbl_intro.configure(text=p._t(
            "Файлы обрабатываются последовательно на одной видеокарте. Модель и «Цвет и свет» одинаковы для всей очереди. "
            "Остановка сохраняет уже готовый фрагмент текущего файла. Каждый файл здесь рендерится целиком.",
            "Files run sequentially on one GPU. The model and colour settings are shared. Stopping saves the completed fragment of the current file. Each file here renders in full."))
        for column, ru, en in (("#0", "Файл", "File"), ("dur", "Длина", "Length"),
                               ("status", "Статус", "Status"),
                               ("result", "Результат / причина", "Result / reason")):
            self.tree.heading(column, text=p._t(ru, en))
        for button, ru, en in (
                (self.btn_stop, "Остановить и сохранить", "Stop and save"),
                (self.btn_discard, "Отменить без сохранения", "Discard"),
                (self.btn_after, "После текущего", "After current"),
                (self.btn_add, "Добавить видео…", "Add videos…"),
                (self.btn_remove, "Убрать выбранные", "Remove selected"),
                (self.btn_retry, "Повторить неготовые", "Retry unfinished"),
                (self.btn_clear, "Убрать готовые", "Clear finished"),
                (self.btn_start, "Старт очереди", "Start queue")):
            button.configure(text=p._t(ru, en))
        self.refresh()

    def _active_summary(self) -> str:
        p = self.page
        model = p._active_model()
        if getattr(model, "backend", "") == "free":
            model_title = model.title(getattr(self.app, "lang", "ru"))
            kind = p._t("бесплатная открытая · без Topaz",
                        "free open model · no Topaz")
        else:
            model_title = uc.model_title(model, getattr(self.app, "lang", "ru"))
            kind = "Topaz Video"
        active_colors = cgrade.has_grading(p.color_params, p.wb_gains, p.studio_grade)
        color_text = (p._t("свои настройки «Цвет и свет»",
                           "custom Color and light settings")
                      if active_colors else p._t("цвет нейтральный", "neutral color"))
        return (p._t("Модель: ", "Model: ")
                + f"{model_title}  ·  {kind}  ·  {color_text}  ·  "
                + p._t("каждый файл целиком", "each file in full"))

    def refresh(self, summary: str | None = None) -> None:
        if not self.winfo_exists():
            return
        p = self.page
        if p.batch_running and p.batch_settings is not None:
            model = p.batch_settings["model"]
            title = (model.title(getattr(self.app, "lang", "ru"))
                     if getattr(model, "backend", "") == "free"
                     else uc.model_title(model, getattr(self.app, "lang", "ru")))
            self.lbl_summary.configure(text=p._t(
                f"Идёт очередь · модель: {title} · каждый файл целиком",
                f"Queue running · model: {title} · each file in full"))
        else:
            self.lbl_summary.configure(text=self._active_summary())
        selected_ids = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        labels = {
            "ожидает": p._t("○ ожидает", "○ waiting"),
            "улучшается": p._t("● улучшается", "● enhancing"),
            "готово": p._t("✓ готово", "✓ done"),
            "фрагмент": p._t("✓ фрагмент сохранён", "✓ fragment saved"),
            "ошибка": p._t("✗ ошибка", "✗ error"),
            "не читается": p._t("✗ не читается", "✗ unreadable"),
            "остановлено": p._t("■ остановлено, не начато", "■ stopped, not started"),
            "отменено": p._t("■ отменено без файла", "■ cancelled, no file"),
        }
        for i, it in enumerate(p.batch_items):
            status = it["status"]
            if status in ("готово", "фрагмент"):
                out = it.get("output")
                result = out.name if isinstance(out, Path) else ""
                if status == "фрагмент" and it.get("saved_duration"):
                    result += f" · {_clock(float(it['saved_duration']))}"
                tag = "ok"
            elif status in ("ошибка", "не читается"):
                result = it.get("error") or ""
                tag = "bad"
            elif status == "улучшается":
                result = it["output"].name if isinstance(it.get("output"), Path) else str(it.get("output") or "")
                tag = "work"
            else:
                result = it.get("error") or ""
                tag = "stop" if status in ("остановлено", "отменено") else "wait"
            dur = _clock(float(it.get("duration") or 0)) if it.get("duration") else "—"
            self.tree.insert("", "end", iid=str(i), text=it["name"],
                             values=(dur, labels.get(status, status), result), tags=(tag,))
            if str(i) in selected_ids:
                self.tree.selection_add(str(i))
        if summary is not None:
            self.lbl_note.configure(text=summary, fg=ORANGE if p.batch_stop_requested else TEXT)
        if not p.batch_running:
            self.lbl_live.configure(text="")
            self.lbl_note.configure(text=summary or self.lbl_note.cget("text"))
        self._update_buttons()

    def _update_buttons(self) -> None:
        if not self.winfo_exists():
            return
        p = self.page
        running = p.batch_running
        busy_other = p.busy_kind is not None and not running
        pending = any(it["status"] == "ожидает" and it.get("info") for it in p.batch_items)
        retryable = any(it["status"] in ("ошибка", "остановлено", "отменено") and it.get("info") for it in p.batch_items)
        finished = any(it["status"] in ("готово", "фрагмент") for it in p.batch_items)
        for btn, enabled in ((self.btn_add, not running and not busy_other),
                             (self.btn_remove, not running and not busy_other and bool(p.batch_items)),
                             (self.btn_retry, not running and not busy_other and retryable),
                             (self.btn_clear, not running and not busy_other and finished),
                             (self.btn_start, not running and not busy_other and pending and p._active_model_usable())):
            btn.configure(state="normal" if enabled else "disabled")
        self.btn_stop.configure(state="normal" if running and p.busy_kind == "full" and not p._stop_requested else "disabled")
        self.btn_discard.configure(state="normal" if running and p.busy_kind == "full" and not p._stop_requested else "disabled")
        self.btn_after.configure(state="normal" if running and p.busy_kind == "full" and not p._stop_requested and not p.batch_stop_after_current else "disabled")

    def set_live(self, percent: float, frame: int, total_frames: int) -> None:
        p = self.page
        if not p.batch_items or not (0 <= p.batch_index < len(p.batch_items)):
            return
        item = p.batch_items[p.batch_index]
        self.bar.set(max(0.0, min(100.0, percent)))
        self.lbl_live.configure(text=p._t(
            f"Файл {p.batch_index + 1} из {len(p.batch_items)} · {item['name']} · {percent:.0f}% · кадр {frame} из {total_frames}",
            f"File {p.batch_index + 1} of {len(p.batch_items)} · {item['name']} · {percent:.0f}% · frame {frame} of {total_frames}"))
        self._update_buttons()

    def note(self, text: str) -> None:
        self.lbl_note.configure(text=text, fg=ORANGE)

    def add_files(self) -> None:
        globs = " ".join("*" + ext for ext in sorted(core.VIDEO_EXT))
        paths = filedialog.askopenfilenames(
            parent=self, title=self.page._t("Добавить видео в очередь", "Add videos to the queue"),
            filetypes=[(self.page._t("Видео", "Video"), globs), (self.page._t("Все файлы", "All files"), "*.*")])
        if paths:
            self.page._batch_add_paths(paths)
            self.refresh()

    def remove_selected(self) -> None:
        try:
            indices = [int(i) for i in self.tree.selection()]
        except ValueError:
            return
        self.page._batch_remove(indices)

    def retry_unfinished(self) -> None:
        self.page._batch_retry_unfinished()

    def clear_finished(self) -> None:
        self.page._batch_clear_finished()

    def start(self) -> None:
        self.page._batch_start()
        self.refresh()

    def after_current(self) -> None:
        self.page._batch_stop_after_current()
        self.refresh()

    def close(self) -> None:
        if self.page.batch_running:
            messagebox.showinfo(
                self.page._t("Идёт очередь", "Queue is running"),
                self.page._t("Очередь ещё идёт. Остановите её кнопкой «Остановить и сохранить» или дождитесь конца.",
                             "The queue is still running. Stop it with Stop and save or wait for it to finish."),
                parent=self)
            return
        self.page.batch_window = None
        self.destroy()


def uc_messages_title(page: EnhancerPage) -> str:
    return page._t("Улучшайзер видео", "Video enhancer")
