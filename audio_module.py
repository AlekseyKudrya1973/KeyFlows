"""Звуковая панель KeyFlows — вся целиком, одной рамкой.

Зачем модуль: панель звука и панель видео теперь две разные рамки. Окно
показывает одну и убирает другую (`_set_mode`), поэтому звуковые виджеты
физически не могут остаться на экране в режиме видео.

Виджеты по-прежнему становятся свойствами окна (`self.meter`, `self.seek`, …):
обработчики живут в `krasivo.py`, и так они видят свои кнопки без переписывания.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import audio_core as core
import i18n
from ui_theme import *      # noqa: F401,F403
from ui_widgets import *    # noqa: F401,F403


class AudioPanelMixin:
    """Собирает звуковую панель: своя рамка, три колонки, два ряда."""

    def build_audio_panel(self, parent: tk.Misc, formats: dict[str, str],
                          strengths: dict[str, int]) -> tk.Frame:
        board = tk.Frame(parent, bg=PANEL)
        self.audio_board = board
        board.grid(row=0, column=0, sticky="nsew")
        board.columnconfigure(0, weight=0, minsize=280)
        board.columnconfigure(1, weight=0, minsize=300)
        board.columnconfigure(2, weight=1, minsize=500)
        board.rowconfigure(0, weight=0)
        # свободная высота уходит вниз: эквалайзер подрастает, а график — вместе с ним
        board.rowconfigure(1, weight=1)

        # ---------- колонка 1: что сделать ----------
        left = tk.Frame(board, bg=PANEL)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        self.audio_left = left
        tk.Label(left, text="Что сделать", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 8))
        self.var_denoise = tk.BooleanVar(value=True)
        self.var_eq = tk.BooleanVar(value=False)     # выравнивание частот убрано — есть эквалайзер
        self.var_deess = tk.BooleanVar(value=True)
        self.var_parasites = tk.BooleanVar(value=True)
        self.var_stereo = tk.BooleanVar(value=True)
        self.toggles = []
        for text, var in (("Убрать шум (De-Noise)", self.var_denoise),
                          ("Приглушить вдохи и чмоки", self.var_parasites),
                          ("Сделать стерео", self.var_stereo),
                          ("Убрать шипящие (De-Esser)", self.var_deess)):
            toggle = Toggle(left, text, var)
            toggle.pack(anchor="w", pady=4)
            self.toggles.append(toggle)
        # сила де-эссера — сразу под его переключателем
        self.deess_dec = tk.StringVar(value="30")
        deess_row = tk.Frame(left, bg=PANEL)
        deess_row.pack(anchor="w", padx=(0, 0), pady=(0, 4))
        self.slider_deess = Slider(deess_row, width=150, signed=False,
                                   command=lambda _value: self._on_deess())
        self.slider_deess.set(30)
        self.slider_deess.pack(side="left")
        self.deess_label = tk.Label(deess_row, text="30 %", bg=PANEL, fg=MUTED,
                                    font=("Segoe UI", 8), width=6, anchor="w")
        self.deess_label.pack(side="left", padx=(6, 0))
        Tooltip(self.slider_deess, "Сила де-эссера: сколько снимать с резких «с» и «ш». "
                                   "0 % — не трогать, 100 % — резать смело")
        self.var_deess.trace_add("write", lambda *_: self._on_deess())
        for toggle, hint in zip(self.toggles, (
                "Шумоподавление: уходят гул, ветер и шипение в паузах",
                "Всё, что тише речи, плавно приглушается (вдохи, чмоки). Длина файла не меняется",
                "Моно дублируется в оба канала; стерео остаётся стерео",
                "Де-эссер смягчает резкие «с», «з», «ц» и «ш», «щ», не трогая остальной "
                "спектр: голос остаётся живым, но свист не режет слух")):
            Tooltip(toggle, hint)

        # ---------- колонка 2: нормализация и формат ----------
        middle = tk.Frame(board, bg=PANEL)
        middle.grid(row=0, column=1, sticky="nsew", padx=(0, 18))
        self.audio_middle = middle
        tk.Label(middle, text="Нормализация", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.var_peaknorm = tk.BooleanVar(value=True)
        self.toggle_peaknorm = Toggle(middle, "По пику (−1 дБ)", self.var_peaknorm)
        self.toggle_peaknorm.pack(anchor="w")
        Tooltip(self.toggle_peaknorm, "Поднимает запись так, чтобы самый громкий пик встал "
                                      "на −1 дБ: динамика сохраняется целиком")
        tk.Label(middle, text="Громкость (после нормализации)", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 2))
        vol_row = tk.Frame(middle, bg=PANEL)
        vol_row.pack(anchor="w", pady=(0, 10))
        self.slider_volume = Slider(vol_row, width=180, signed=True,
                                    command=lambda _value: self._on_volume())
        self.slider_volume.pack(side="left")
        self.volume_label = tk.Label(vol_row, text="0 дБ", bg=PANEL, fg=MUTED,
                                     font=("Segoe UI", 8), width=8, anchor="w")
        self.volume_label.pack(side="left", padx=(6, 0))
        Tooltip(self.slider_volume, "Громкость уже после нормализации: 0 — как есть, "
                                    "вверх — громче (пики держит лимитер), вниз — тише")
        tk.Label(middle, text="Сила обработки", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.var_strength = tk.StringVar(value="Средне")
        strength_row = tk.Frame(middle, bg=PANEL)
        strength_row.pack(anchor="w", pady=(0, 14))
        self.strength_radios = []
        for name in strengths:
            radio = ttk.Radiobutton(strength_row, text=name, value=name,
                                    variable=self.var_strength)
            radio.pack(side="left", padx=(0, 10))
            self.strength_radios.append(radio)
            Tooltip(radio, "Насколько смело действовать: сила шумодава, эквалайзера "
                           "и приглушения вдохов")
        tk.Label(middle, text="Формат результата", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.var_format = tk.StringVar(value=list(formats)[0])
        self.combo_format = ttk.Combobox(middle, textvariable=self.var_format,
                                         values=list(formats), state="readonly", width=30)
        self.combo_format.pack(anchor="w")
        Tooltip(self.combo_format, "В каком формате сохранить результат: WAV 24 и 16 бит, FLAC, "
                                   "MP3 320, M4A 256, OGG, Opus 160, AIFF 24")

        # ---------- колонка 3: прослушивание, перемотка, спектр ----------
        right = tk.Frame(board, bg=PANEL)
        right.grid(row=0, column=2, rowspan=2, sticky="nsew")
        self.audio_right = right
        # прослушивание: до обработки и после, с уровнем сигнала
        player_row = tk.Frame(right, bg=PANEL)
        self.player_row = player_row
        player_row.pack(fill="x", pady=(0, 4))
        self.player = Player()
        self.btn_play_before = tk.Button(player_row, text="▶ До", relief="flat", bd=0,
                                         bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                         activeforeground=TEXT, font=("Segoe UI", 8),
                                         padx=10, pady=2, cursor="hand2",
                                         command=self._play_before)
        self.btn_play_before.pack(side="left")
        self.btn_play_after = tk.Button(player_row, text="▶ После", relief="flat", bd=0,
                                        bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                        activeforeground=TEXT, font=("Segoe UI", 8),
                                        padx=10, pady=2, cursor="hand2",
                                        command=self._play_after)
        self.btn_play_after.pack(side="left", padx=(6, 0))
        self.btn_stop_play = tk.Button(player_row, text="■", relief="flat", bd=0,
                                       bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                       activeforeground=TEXT, font=("Segoe UI", 8),
                                       padx=10, pady=2, cursor="hand2",
                                       command=self._stop_play)
        self.btn_stop_play.pack(side="left", padx=(6, 8))
        self.meter = LevelMeter(player_row, width=340, height=86)
        self.meter.pack(side="left", fill="x", expand=True)
        Tooltip(self.btn_play_before, "Слушать исходный файл")
        Tooltip(self.btn_play_after, "Слушать готовый файл (после обработки)")
        Tooltip(self.btn_stop_play, "Остановить прослушивание")
        Tooltip(self.meter, "Уровень сигнала при прослушивании: белая черта — пик")
        # перемотка: назад, пауза, вперёд, полоса по файлу
        seek_row = tk.Frame(right, bg=PANEL)
        self.seek_row = seek_row
        seek_row.pack(fill="x", pady=(0, 4))
        self.btn_back = tk.Button(seek_row, text="◀ −5 с", relief="flat", bd=0,
                                  bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                  activeforeground=TEXT, font=("Segoe UI", 8),
                                  padx=8, pady=2, cursor="hand2",
                                  command=lambda: self._skip(-5.0))
        self.btn_back.pack(side="left")
        self.btn_pause = tk.Button(seek_row, text="II", relief="flat", bd=0,
                                   bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                   activeforeground=TEXT, font=("Segoe UI", 9),
                                   padx=10, pady=2, cursor="hand2",
                                   command=self._toggle_pause)
        self.btn_pause.pack(side="left", padx=(6, 0))
        self.btn_forward = tk.Button(seek_row, text="+5 с ▶", relief="flat", bd=0,
                                     bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                     activeforeground=TEXT, font=("Segoe UI", 8),
                                     padx=8, pady=2, cursor="hand2",
                                     command=lambda: self._skip(5.0))
        self.btn_forward.pack(side="left", padx=(6, 8))
        self.seek = SeekBar(seek_row, width=300, height=16, on_seek=self._seek_to)
        self.seek.pack(side="left", fill="x", expand=True)
        self.time_label = tk.Label(seek_row, text="0:00 / 0:00", bg=PANEL, fg=MUTED,
                                   font=("Segoe UI", 8), width=14, anchor="w")
        self.time_label.pack(side="left", padx=(6, 0))
        Tooltip(self.btn_back, "Назад на 5 секунд")
        Tooltip(self.btn_pause, "Пауза и продолжение")
        Tooltip(self.btn_forward, "Вперёд на 5 секунд")
        Tooltip(self.seek, "Перемотка: тяните мышью по полосе")
        self.analysis_bar = ProgressBar(right, height=24)
        self.analysis_bar.pack(fill="x", pady=(8, 8))
        self.chart_area = tk.Frame(right, bg=PANEL)
        self.chart_area.pack(fill="both", expand=True)
        self.analysis_canvas = tk.Canvas(self.chart_area, height=140, bg=PANEL2,
                                         highlightthickness=0)
        self.analysis_canvas.pack(fill="both", expand=True)
        self.analysis_canvas.bind("<Configure>", self._redraw_analysis)
        Tooltip(self.analysis_canvas, "Спектр: голубая кривая — исходник, зелёная — как будет "
                                      "после обработки, оранжевая — готовый файл")
        Tooltip(self.analysis_bar, "Анализ файла: чем дальше полоса, тем ближе разбор")
        # спектрограмма: подпись «вход / выход» больше не показываем
        self.spec_hint = tk.Label(right, text="", bg=PANEL, fg=MUTED,
                                  font=("Segoe UI", 8))
        self.spec_canvas = tk.Canvas(right, height=142, bg=PANEL2,
                                     highlightthickness=0)
        self.spec_canvas.pack(fill="x", pady=(4, 0))
        Tooltip(self.spec_canvas, "Частоты по вертикали, время по горизонтали: "
                                  "ярче — громче. Показывается вход или результат")

        # ---------- нижний ряд: параметры файла и эквалайзер ----------
        eq_frame = tk.Frame(board, bg=PANEL)
        eq_frame.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(10, 0))
        self.eq_frame = eq_frame
        # свободная высота — над текстом, чтобы «параметры и план» стояли
        # вплотную к эквалайзеру, а не висели посередине
        spacer = tk.Frame(eq_frame, bg=PANEL)
        spacer.pack(fill="both", expand=True)
        self.audio_info_row = tk.Frame(eq_frame, bg=PANEL)
        self.audio_info_row.pack(fill="x", pady=(0, 2))
        self.btn_audio_info = tk.Button(
            self.audio_info_row, text="Подробнее…", command=self._show_audio_info,
            relief="flat", bd=0, bg=PANEL2, fg=TEXT, activebackground=BORDER,
            activeforeground=TEXT, font=("Segoe UI", 10, "bold"),
            padx=16, pady=5, cursor="hand2", state="disabled",
            highlightthickness=0,
        )
        self.btn_audio_info.pack(side="right", padx=(10, 0))
        self.audio_info_short = tk.Label(
            self.audio_info_row, text=i18n.translate("Аудиофайл не выбран"),
            bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left", anchor="w")
        self.audio_info_short.pack(side="left", fill="x", expand=True)
        Tooltip(self.btn_audio_info,
                "Метаданные звука: контейнер, кодек, частота, каналы, биты, "
                "теги и подробный анализ файла")
        Tooltip(self.audio_info_short, "Краткая информация и анализ выбранного звука")
        self.analysis_text = tk.Label(
            eq_frame, text="Перетащите файл — здесь появятся параметры и план.",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left", anchor="nw",
            wraplength=560)
        self.analysis_text.pack(fill="x", pady=(0, 6))
        self.analysis_text.bind(
            "<Configure>",
            lambda event: self.analysis_text.configure(wraplength=max(event.width - 4, 200)))
        eq_head = tk.Frame(eq_frame, bg=PANEL)
        eq_head.pack(fill="x")
        tk.Label(eq_head, text="Эквалайзер", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(side="left")
        self.var_eqpreset = tk.StringVar(value="Плоско")
        self.combo_eqpreset = ttk.Combobox(eq_head, textvariable=self.var_eqpreset,
                                           values=list(core.EQ_PRESETS),
                                           state="readonly", width=14)
        self.combo_eqpreset.pack(side="left", padx=(10, 6))
        self.combo_eqpreset.bind("<<ComboboxSelected>>",
                                 lambda _e: self._apply_eq_preset())
        self.btn_eq_reset = tk.Button(eq_head, text="Сброс", relief="flat", bd=0,
                                      bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                      activeforeground=TEXT, font=("Segoe UI", 8),
                                      padx=8, pady=1, cursor="hand2",
                                      command=lambda: self._set_eq([0.0] * 20))
        self.btn_eq_reset.pack(side="left")
        self.eq_hint = tk.Label(eq_head, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 8))
        Tooltip(self.combo_eqpreset, "Готовые наборы: Речь, Подкаст, Яснее, Мягкий верх, "
                                     "Телерее, Телефон")
        self.eq = GraphicEq(eq_frame, height=150, on_change=self._on_eq_change)
        self.eq.pack(fill="x", pady=(6, 0))
        Tooltip(self.eq, "Тяните ползунки мышью (±15 дБ), двойной клик — сбросить полосу")

        return board
