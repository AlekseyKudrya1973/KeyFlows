"""Видео-панель KeyFlows — вся целиком, одной рамкой.

Зачем модуль: панель видео и панель звука теперь две разные рамки. Окно
показывает одну и убирает другую (`_set_mode`), поэтому в режиме видео на
экране нет ни плеера, ни перемотки, ни индикатора уровня — их попросту
не показывают.

Виджеты по-прежнему становятся свойствами окна (`self.preview_canvas`,
`self.combo_encoder`, …): обработчики живут в `krasivo.py`.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import video_core as vcore
import color_grade as cgrade
from ui_theme import *      # noqa: F401,F403
from ui_widgets import *    # noqa: F401,F403


class VideoPanelMixin:
    """Собирает видео-панель: своя рамка, четыре колонки."""

    def build_video_panel(self, parent: tk.Misc) -> tk.Frame:
        board = tk.Frame(parent, bg=PANEL)
        self.video_board = board
        board.grid(row=0, column=0, sticky="nsew")
        board.columnconfigure(0, weight=0, minsize=280)
        board.columnconfigure(1, weight=0, minsize=300)
        board.columnconfigure(2, weight=0, minsize=240)
        board.columnconfigure(3, weight=1, minsize=500)
        board.rowconfigure(0, weight=0)
        # свободная высота уходит вниз: панель улучшений подрастает вместе с экраном
        board.rowconfigure(1, weight=1)

        # ---------- колонка 4: экран предпросмотра и план ----------
        video_right = tk.Frame(board, bg=PANEL)
        video_right.grid(row=0, column=3, rowspan=2, sticky="nsew")
        self.video_right = video_right
        self.video_area = tk.Frame(video_right, bg=PANEL)
        self.video_area.pack(fill="both", expand=True)
        head_row = tk.Frame(self.video_area, bg=PANEL)
        head_row.pack(fill="x")
        self.hint_mask = tk.Label(head_row, text="", bg=PANEL, fg=MUTED,
                                  font=("Segoe UI", 8))
        self.hint_mask.pack(side="right", pady=(4, 0))
        # экран, перемотка и две строки описания — одним блоком справа
        self.preview_block = tk.Frame(self.video_area, bg=PANEL)
        self.preview_block.pack(anchor="e")
        self.preview_canvas = tk.Canvas(self.preview_block, width=880, height=520,
                                        bg=PANEL2, highlightthickness=0)
        self.preview_canvas.pack(anchor="w", pady=(4, 2))
        Tooltip(self.preview_canvas, "Кадр из видео; при включённой маске — как будет залит "
                                     "фон. Клик по краю добавляет узел контура")
        self.preview_canvas.bind("<Configure>", self._fit_preview)
        self.preview_canvas.bind("<Button-1>", self._mask_click)
        self.preview_canvas.bind("<B1-Motion>", self._mask_drag)
        self.preview_canvas.bind("<ButtonRelease-1>", self._mask_release)
        self.preview_canvas.bind("<Button-3>", self._mask_right_click)
        self.preview_canvas.bind("<Double-Button-1>", lambda _e: self._finish_mask_edit())
        self.preview_transport = tk.Frame(self.preview_block, bg=PANEL)
        self.preview_transport.pack(fill="x", pady=(2, 0))
        self.var_preview_mask = tk.BooleanVar(value=True)

        def transport_button(text, command, tooltip, width=0):
            button = tk.Button(
                self.preview_transport, text=text, command=command,
                relief="flat", bd=0, bg=PANEL2, fg=TEXT, activebackground=BORDER,
                activeforeground=TEXT, font=("Segoe UI", 8), padx=6, pady=2,
                cursor="hand2", takefocus=0, width=width,
            )
            button.pack(side="left", padx=(0, 4))
            Tooltip(button, tooltip)
            return button

        # Строка под кадром: «О видео» слева, кнопки управления по центру,
        # время справа. Всё одной высоты.
        self.btn_video_info = tk.Button(
            self.preview_transport, text="О видео…", command=self._show_video_info,
            relief="flat", bd=0, bg=PANEL2, fg=TEXT, activebackground=BORDER,
            activeforeground=TEXT, font=("Segoe UI", 8, "bold"),
            padx=10, pady=3, cursor="hand2", state="disabled",
            highlightthickness=0,
        )
        self.btn_video_info.pack(side="left", padx=(0, 10))
        Tooltip(self.btn_video_info,
                "Подробные метаданные: контейнер, профиль, кадры, битрейт, "
                "GOP, HDR и все дорожки")
        self.preview_time = tk.Label(self.preview_transport, text="0:00 / 0:00",
                                     bg=PANEL, fg=MUTED, font=("Segoe UI", 8),
                                     anchor="e")
        self.preview_time.pack(side="right", padx=(10, 20), pady=1)

        self.btn_preview_mask = transport_button(
            "Маска: вкл", self._preview_toggle_mask,
            "Показывать маску в окне просмотра. На обработку файла и настройки "
            "маски не влияет.")
        self.btn_preview_mask.configure(fg=ACCENT)
        self.btn_preview_play = transport_button(
            "▶", self._preview_toggle_play,
            "Играть/пауза (Пробел). Во время воспроизведения показываю исходник "
            "с текущим цветом, без маски; на паузе — с маской.")
        self.btn_preview_back = transport_button(
            "−1 кадр", self._preview_step_back,
            "Назад на один кадр (стрелка влево)")
        self.btn_preview_forward = transport_button(
            "+1 кадр", self._preview_step_forward,
            "Вперёд на один кадр (стрелка вправо)")
        self.btn_preview_mark1 = transport_button(
            "Маркер 1", lambda: self._preview_mark(1),
            "Маркер 1 — начало очередного выреза (клавиша [)")
        self.btn_preview_mark2 = transport_button(
            "Маркер 2", lambda: self._preview_mark(2),
            "Маркер 2 — конец очередного выреза (клавиша ])")
        self.btn_preview_cut = transport_button(
            "✂ X", self._preview_cut,
            "Вырезать участок между маркерами (клавиша X). "
            "Можно так же добавить следующие вырезы. "
            "Исходный файл не меняется — вырезы применятся при обработке.")
        self.btn_preview_undo = transport_button(
            "↶", self._preview_undo_cut,
            "Убрать последний вырез (Ctrl+Z)")
        self.btn_preview_clear = transport_button(
            "×", self._preview_clear_markers,
            "Снять маркеры (Esc)")
        self.transport_buttons = (
            self.btn_preview_mask, self.btn_preview_play, self.btn_preview_back,
            self.btn_preview_forward, self.btn_preview_mark1, self.btn_preview_mark2,
            self.btn_preview_cut, self.btn_preview_undo, self.btn_preview_clear,
        )
        for button in self.transport_buttons[1:]:
            button.configure(state="disabled")
        self._transport_compact = None
        self.preview_transport.bind("<Configure>",
                                    lambda event: self._fit_transport(event.width))
        self.preview_controls = tk.Frame(self.preview_block, bg=PANEL)
        self.preview_controls.pack(fill="x", pady=(2, 4))
        self.preview_seek = SeekBar(self.preview_controls, width=540, height=32,
                                    on_seek=self._on_preview_seek)
        self.preview_seek.pack(side="top", fill="x")
        self.preview_seek.set_enabled(False)
        Tooltip(self.preview_seek, "Перемотка предпросмотра: тяните по полосе")
        self.preview_cut = tk.Label(
            self.preview_block, text="", bg=PANEL, fg=MUTED,
            font=("Segoe UI", 8), anchor="e",
        )
        self.preview_cut.pack(fill="x", pady=(0, 2))
        # live_label остаётся для совместимости, но в раскладку не попадает:
        # под кадром теперь только перемотка и две строки описания.
        self.live_label = tk.Label(self.video_area, text="", bg=PANEL, fg=MUTED,
                                   font=("Segoe UI", 9))
        self.video_info_row = tk.Frame(self.preview_block, bg=PANEL)
        self.video_info_row.pack(fill="x", pady=(2, 0), before=self.preview_cut)
        self.video_info_short = tk.Label(
            self.video_info_row, text=i18n.translate("Видео не выбрано"),
            bg=PANEL, fg=TEXT, font=("Segoe UI", 8), anchor="w",
        )
        self.video_info_short.pack(side="left", fill="x", expand=True)
        Tooltip(self.video_info_short,
                "Краткие параметры выбранного видео")
        self.video_text = tk.Label(self.preview_block, bg=PANEL, fg=TEXT, bd=0,
                                   font=("Segoe UI", 8), justify="left", anchor="nw",
                                   wraplength=520, text="Перетащите видеофайл — покажу параметры "
                                                        "и план сжатия.")
        self.video_text.pack(fill="x", pady=(0, 0))
        self._video_tooltip = Tooltip(
            self.video_text, "Параметры исходника и план: битрейт, ожидаемый размер, "
                             "как будет называться готовый файл")
        self.video_text.bind("<Configure>",
                             lambda e: self.video_text.configure(wraplength=max(e.width - 4, 200)))

        # ---------- колонка 1: что сделать с видео ----------
        self.video_left = tk.Frame(board, bg=PANEL)
        self.video_left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        tk.Label(self.video_left, text="Что сделать с видео", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 8))
        self.var_vpreset = tk.StringVar(value="mp4")
        self.video_radios = []
        preset_hints = {
            "mp4": "Контейнер MP4 для монтажа: если внутри H.264, потоки копируются "
                   "без перекодирования — быстро и без потери качества",
            "hosting": "Сжать под видеохостинг до 5 ГБ: H.264 + AAC, битрейт под размер",
            "telegram": "Сжать для мессенджеров под 500 МБ, разрешение само станет 720p",
            "custom": "Свой размер в мегабайтах — битрейт посчитается под него",
            "convert": "Перевести в другой формат: MP4, MOV, MKV, AVI, WebM",
        }
        for key, label in vcore.PRESETS.items():
            radio = ttk.Radiobutton(self.video_left, text=label, value=key,
                                    variable=self.var_vpreset, command=self._on_video_preset)
            radio.pack(anchor="w", pady=2)
            self.video_radios.append(radio)
            Tooltip(radio, preset_hints.get(key, label))

        # «Сохранить звук»: поля появляются только для этого режима.
        self.audio_box = tk.Frame(self.video_left, bg=PANEL)
        audio_grid = tk.Frame(self.audio_box, bg=PANEL)
        audio_grid.pack(fill="x")
        audio_grid.columnconfigure(1, weight=1)
        self.var_audio_format = tk.StringVar(value=vcore.AUDIO_DEFAULT_FORMAT)
        self.var_audio_bitrate = tk.StringVar(value=vcore.AUDIO_DEFAULT_BITRATE)
        self.var_audio_rate = tk.StringVar(value=vcore.AUDIO_DEFAULT_RATE)
        self.var_audio_channels = tk.StringVar(value=vcore.AUDIO_DEFAULT_CHANNELS)
        audio_rows = (
            ("Формат:", self.var_audio_format, list(vcore.AUDIO_FORMATS),
             "Формат звука: MP3, M4A (AAC), WAV, FLAC, OGG, Opus или AIFF"),
            ("Битрейт:", self.var_audio_bitrate,
             [str(value) for value in vcore.AUDIO_BITRATES],
             "Битрейт звука для сжатых форматов; у WAV, FLAC и AIFF не используется"),
            ("Частота:", self.var_audio_rate,
             [str(value) for value in
              vcore.AUDIO_FORMATS[vcore.AUDIO_DEFAULT_FORMAT]["rates"]],
             "Частота дискретизации, Гц; для Opus — 8–48 кГц"),
            ("Каналы:", self.var_audio_channels, list(vcore.AUDIO_CHANNELS),
             "Стерео (2 канала) или моно (1 канал)"),
        )
        self.audio_combos = []
        for row, (title, var, values, hint) in enumerate(audio_rows):
            label = tk.Label(audio_grid, text=title, bg=PANEL, fg=MUTED,
                             font=("Segoe UI", 9), anchor="w", width=9)
            label.grid(row=row, column=0, sticky="w", pady=2)
            combo = ttk.Combobox(audio_grid, textvariable=var, values=values,
                                 state="readonly", width=17)
            combo.grid(row=row, column=1, sticky="ew", pady=2, padx=(4, 0))
            if row == 0:
                self.combo_audio_format = combo
                combo.bind("<<ComboboxSelected>>", lambda _e: self._on_audio_format())
            elif row == 1:
                self.combo_audio_bitrate = combo
            elif row == 2:
                self.combo_audio_rate = combo
            else:
                self.combo_audio_channels = combo
            self.audio_combos.append(combo)
            Tooltip(combo, hint)

        self.size_row = tk.Frame(self.video_left, bg=PANEL)
        size_row = self.size_row
        size_row.pack(anchor="w", pady=(8, 0))
        tk.Label(size_row, text="Размер, МБ:", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left")
        # var_vsize — само число цели (его сохраняем в настройках). На экран
        # выводится var_vsize_view: при ручном битрейте там честное «Авто».
        self.var_vsize = tk.StringVar(value="1000")
        self.var_vsize_view = tk.StringVar(value="1000")
        self.spin_vsize = tk.Spinbox(size_row, from_=10, to=10240, increment=50, width=8,
                                     textvariable=self.var_vsize_view, bg=PANEL2, fg=TEXT,
                                     buttonbackground=PANEL2, insertbackground=TEXT,
                                     relief="flat", bd=0, font=("Segoe UI", 9),
                                     command=self._on_vsize_changed)
        self.spin_vsize.pack(side="left", padx=(6, 0))
        Tooltip(self.spin_vsize, "Целевой размер готового файла в мегабайтах (для «своего размера»)")

        tk.Label(self.video_left, text="Улучшить видео", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 4))
        self.var_venhance = tk.StringVar(value="Без изменений")
        self.combo_venhance = ttk.Combobox(self.video_left, textvariable=self.var_venhance,
                                           values=list(self.presets) + ["Свои настройки"],
                                           state="readonly", width=26)
        self.combo_venhance.pack(anchor="w")
        self.combo_venhance.bind("<<ComboboxSelected>>", lambda _e: self._apply_enhance_preset())
        self.btn_save_preset = tk.Button(self.video_left, text="Сохранить пресет", relief="flat",
                                         bd=0, bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                         activeforeground=TEXT, font=("Segoe UI", 8),
                                         padx=8, pady=2, cursor="hand2",
                                         command=self._save_current_preset)
        self.btn_save_preset.pack(anchor="w", pady=(4, 0))

        self.var_chroma = tk.BooleanVar(value=False)
        self.toggle_chroma = Toggle(self.video_left, "Обработать хромакей", self.var_chroma)
        self.toggle_chroma.pack(anchor="w", pady=(10, 0))
        self.var_chroma.trace_add("write", lambda *_: self._on_chroma_change())

        self.var_dmask = tk.BooleanVar(value=False)
        self.toggle_dmask = Toggle(self.video_left, "Динамическая маска", self.var_dmask)
        self.toggle_dmask.pack(anchor="w", pady=(6, 0))
        self.var_dmask.trace_add("write", lambda *_: self._on_dmask_change())

        self.var_maskmode = tk.StringVar(value=vcore.MASK_BACKGROUND)
        mode_row = tk.Frame(self.video_left, bg=PANEL)
        mode_row.pack(anchor="w", pady=(4, 0))
        tk.Label(mode_row, text="Способ:", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(side="left")
        self.btn_mask_mode = tk.Button(mode_row, text="Модель фона (выборка кадров)",
                                       relief="flat", bd=0, bg=PANEL2, fg=TEXT,
                                       activebackground=BORDER, activeforeground=TEXT,
                                       font=("Segoe UI", 8), padx=8, pady=2,
                                       cursor="hand2", command=self._open_mask_mode_dialog)
        self.btn_mask_mode.pack(side="left", padx=(6, 0))
        Tooltip(self.btn_mask_mode,
                "Как искать человека на кадре: эвристика, модель фона, "
                "AI MediaPipe или RVM")

        self.var_ai_effort = tk.StringVar(value=vcore.MASK_EFFORT_NORMAL)
        effort_row = tk.Frame(self.video_left, bg=PANEL)
        effort_row.pack(anchor="w", pady=(4, 0))
        tk.Label(effort_row, text="Проработка:", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(side="left")
        self.radio_ai_normal = ttk.Radiobutton(
            effort_row, text="Обычный", value=vcore.MASK_EFFORT_NORMAL,
            variable=self.var_ai_effort, command=self._on_ai_effort)
        self.radio_ai_normal.pack(side="left", padx=(6, 0))
        self.radio_ai_thorough = ttk.Radiobutton(
            effort_row, text="Тщательный", value=vcore.MASK_EFFORT_THOROUGH,
            variable=self.var_ai_effort, command=self._on_ai_effort)
        self.radio_ai_thorough.pack(side="left", padx=(4, 0))
        self.radio_ai_normal.configure(state="disabled")
        self.radio_ai_thorough.configure(state="disabled")
        Tooltip(self.radio_ai_normal,
                "AI MediaPipe: один проход сети на кадр — быстрее")
        Tooltip(self.radio_ai_thorough,
                "AI MediaPipe: два прохода сети — кадр и зеркальный, "
                "результаты усредняются; медленнее, но реже провалы на краях")

        self.var_smask = tk.BooleanVar(value=False)
        self.toggle_smask = Toggle(self.video_left, "Статическая маска", self.var_smask)
        self.toggle_smask.pack(anchor="w", pady=(6, 0))
        self.var_smask.trace_add("write", lambda *_: self._on_smask_change())

        self.btn_mask = tk.Button(self.video_left, text="Редактировать маску", relief="flat",
                                  bd=0, bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                  activeforeground=TEXT, font=("Segoe UI", 8),
                                  padx=8, pady=3, cursor="hand2",
                                  command=self._toggle_mask_edit)
        self.btn_mask.pack(anchor="w", pady=(8, 0))

        pick_row = tk.Frame(self.video_left, bg=PANEL)
        pick_row.pack(anchor="w", pady=(6, 0))
        self._pipette_normal = pipette_icon(TEXT, ACCENT)
        self._pipette_off = pipette_icon(MUTED, DIM)
        self._pipette_active = pipette_icon("#16181c", "#16181c")
        self.btn_pick = tk.Button(pick_row, image=self._pipette_normal, relief="flat", bd=0,
                                  bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                  activeforeground=TEXT, font=("Segoe UI", 8),
                                  width=26, height=21, padx=5, pady=1, cursor="hand2",
                                  command=self._toggle_pick)
        self.btn_pick.pack(side="left")
        self.swatch = tk.Frame(pick_row, bg=PANEL2, width=18, height=18,
                               highlightthickness=1, highlightbackground=BORDER)
        self.swatch.pack(side="left", padx=(8, 0))
        self.btn_pick_reset = tk.Button(pick_row, text="Сброс", relief="flat", bd=0,
                                        bg=PANEL, fg=MUTED, activebackground=BORDER,
                                        activeforeground=TEXT, font=("Segoe UI", 8),
                                        padx=6, pady=2, cursor="hand2",
                                        command=self._reset_pick)
        self.btn_pick_reset.pack(side="left", padx=(8, 0))
        Tooltip(self.btn_mask, "Обвести экран вручную: узлы тянутся мышью, "
                               "клик по линии добавит точку, ПКМ удаляет")
        Tooltip(self.btn_pick, "Взять цвет заливки прямо с кадра")
        Tooltip(self.btn_pick_reset, "Вернуть средний цвет экрана")
        Tooltip(self.toggle_chroma, "Привести зелёный фон к ровному цвету; без него маски недоступны")
        Tooltip(self.toggle_dmask, "Маска считается автоматически для каждого кадра (OpenCV)")
        Tooltip(self.toggle_smask, "Маска задаётся один раз и не меняется: прямоугольник по умолчанию")
        Tooltip(self.combo_venhance, "Готовые наборы яркости, контраста, насыщенности, светов и теней")
        Tooltip(self.btn_save_preset, "Сохранить текущие настройки изображения как свой пресет")

        # ---------- колонка 2: кодировщик, разрешение, маска ----------
        self.video_middle = tk.Frame(board, bg=PANEL)
        self.video_middle.grid(row=0, column=1, sticky="nsew", padx=(0, 18))
        tk.Label(self.video_middle, text="Кто кодирует", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.var_encoder = tk.StringVar(value=list(vcore.ENCODERS)[0])
        self.combo_encoder = ttk.Combobox(self.video_middle, textvariable=self.var_encoder,
                                          values=list(vcore.ENCODERS), state="readonly", width=28)
        self.combo_encoder.pack(anchor="w", pady=(0, 4))
        Tooltip(self.combo_encoder, "GPU — быстрее (NVENC), CPU — качественнее, но медленнее (x264)")
        tk.Label(self.video_middle, text="Разрешение", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.var_resolution = tk.StringVar(value="Как в исходнике")
        self.combo_resolution = ttk.Combobox(self.video_middle, textvariable=self.var_resolution,
                                             values=list(vcore.RESOLUTIONS), state="readonly",
                                             width=28)
        self.combo_resolution.pack(anchor="w", pady=(0, 4))
        self.combo_resolution.bind("<<ComboboxSelected>>", lambda _e: self._update_video_plan())
        Tooltip(self.combo_resolution,
                "Целевая высота кадра. Больше или меньше исходника — "
                "масштабирование Lanczos; 2160p — 4K UHD, 1440p — 2K QHD.")
        self.spin_vsize.bind("<KeyRelease>", lambda _e: self._on_vsize_changed())
        self.spin_vsize.bind("<FocusOut>", lambda _e: self._finish_vsize_edit())

        # Частота кадров: заголовок отдельной строкой, список — под ним.
        tk.Label(self.video_middle, text="Частота кадров", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 2))
        fps_row = tk.Frame(self.video_middle, bg=PANEL)
        fps_row.pack(anchor="w", pady=(0, 3))
        self.var_fps = tk.StringVar(value=vcore.FPS_SOURCE)
        self.combo_fps = ttk.Combobox(fps_row, textvariable=self.var_fps,
                                      values=list(vcore.FPS_CHOICES), state="readonly",
                                      width=15)
        self.combo_fps.pack(side="left")
        self.combo_fps.bind("<<ComboboxSelected>>", lambda _e: self._on_fps_changed())
        Tooltip(self.combo_fps,
                "Частота кадров результата: «Как в исходнике» — без изменений; "
                "24, 25, 30, 50, 60 к/с или своё число от 1 до 240. "
                "Длительность и звук не меняются.")
        self.var_fps_custom = tk.StringVar(value="")
        self.entry_fps_custom = tk.Entry(fps_row, textvariable=self.var_fps_custom,
                                         width=5, bg=PANEL2, fg=TEXT,
                                         insertbackground=TEXT, relief="flat", bd=0,
                                         font=("Segoe UI", 9), state="disabled",
                                         disabledbackground=PANEL2,
                                         disabledforeground=DIM)
        self.entry_fps_custom.bind("<KeyRelease>",
                                   lambda _e: self._on_fps_entry_changed())
        self.entry_fps_custom.bind("<FocusOut>",
                                   lambda _e: self._on_fps_entry_changed())
        Tooltip(self.entry_fps_custom,
                "Своя частота кадров, к/с: число от 1 до 240, целое или дробное "
                "(например, 48 или 29.97).")
        fps_method_row = tk.Frame(self.video_middle, bg=PANEL)
        fps_method_row.pack(anchor="w", pady=(0, 4))
        self.var_fps_method = tk.StringVar(value=vcore.FPS_METHOD_DEFAULT)
        self.radio_fps_dup = ttk.Radiobutton(
            fps_method_row, text="Повторы кадров", value=vcore.FPS_METHOD_DUP,
            variable=self.var_fps_method, command=self._on_fps_changed)
        self.radio_fps_dup.pack(side="left")
        self.radio_fps_interp = ttk.Radiobutton(
            fps_method_row, text="Интерполяция движения",
            value=vcore.FPS_METHOD_INTERP, variable=self.var_fps_method,
            command=self._on_fps_changed)
        self.radio_fps_interp.pack(side="left", padx=(4, 0))
        self.radio_fps_methods = (self.radio_fps_dup, self.radio_fps_interp)
        Tooltip(self.radio_fps_dup,
                "Быстро: недостающие кадры повторяются, новых положений движения "
                "не появляется. Лишние кадры при понижении частоты отбрасываются.")
        Tooltip(self.radio_fps_interp,
                "Плавно: ffmpeg дорисовывает промежуточные кадры (minterpolate). "
                "В разы медленнее; возможны артефакты на тексте, мелких деталях "
                "и перекрытиях. Применяется только при повышении частоты.")

        tk.Label(self.video_middle, text="Развёртка", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.var_vscan = tk.StringVar(value=vcore.SCANS[0])
        self.combo_scan = ttk.Combobox(self.video_middle, textvariable=self.var_vscan,
                                       values=list(vcore.SCANS), state="readonly",
                                       width=28)
        self.combo_scan.pack(anchor="w", pady=(0, 4))
        self.combo_scan.bind("<<ComboboxSelected>>",
                             lambda _e: (self._update_video_plan(),
                                         self._refresh_preview_soon()))
        Tooltip(self.combo_scan,
                "При кодировании: прогрессивная убирает чересстрочность; "
                "верхнее/нижнее поле сохраняют развёртку. При копировании "
                "потоков развёртка остаётся как в источнике")

        tk.Label(self.video_middle, text="Формат результата", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.var_vformat = tk.StringVar(value="MP4")
        self.combo_vformat = ttk.Combobox(self.video_middle, textvariable=self.var_vformat,
                                          values=list(vcore.CONTAINERS), state="disabled",
                                          width=10)
        self.combo_vformat.pack(anchor="w", pady=(0, 4))
        Tooltip(self.combo_vformat, "Формат файла при конвертации: MP4, MOV, MKV, AVI, WebM")

        tk.Label(self.video_middle, text="Битрейт, кбит/с", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 2))
        bitrate_row = tk.Frame(self.video_middle, bg=PANEL)
        bitrate_row.pack(anchor="w", pady=(0, 4))
        self.var_vbitrate = tk.StringVar(value="Авто (исходник)")
        self.entry_vbitrate = tk.Entry(bitrate_row, textvariable=self.var_vbitrate, width=15,
                                       bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat",
                                       bd=0, font=("Segoe UI", 9), state="disabled",
                                       disabledbackground=PANEL2, disabledforeground=MUTED)
        self.entry_vbitrate.pack(side="left", ipady=3)
        self.entry_vbitrate.bind("<KeyRelease>", lambda _e: self._on_vbitrate_changed())
        self.entry_vbitrate.bind("<FocusOut>", lambda _e: self._finish_vbitrate_edit())
        Tooltip(self.entry_vbitrate,
                "«Авто» — подбор под размер. Введите число — размер станет «Авто», "
                "кодирование пойдёт одним проходом с этим битрейтом.")
        self.btn_br_minus = tk.Button(bitrate_row, text="−", width=2, relief="flat", bd=0,
                                      bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                      activeforeground=TEXT, font=("Segoe UI", 9),
                                      command=lambda: self._step_bitrate("down"))
        self.btn_br_minus.pack(side="left", padx=(6, 0))
        Tooltip(self.btn_br_minus, "Уменьшить битрейт на 500 кбит/с")
        self.btn_br_plus = tk.Button(bitrate_row, text="+", width=2, relief="flat", bd=0,
                                     bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                     activeforeground=TEXT, font=("Segoe UI", 9),
                                     command=lambda: self._step_bitrate("up"))
        self.btn_br_plus.pack(side="left", padx=(2, 0))
        Tooltip(self.btn_br_plus, "Увеличить битрейт на 500 кбит/с")

        # Число проходов имеет смысл только при подборе под размер.
        self.var_vpasses = tk.StringVar(value="1")
        passes_row = tk.Frame(self.video_middle, bg=PANEL)
        passes_row.pack(anchor="w", pady=(0, 8))
        tk.Label(passes_row, text="Проходов под размер:", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left")
        self.radio_vpasses1 = ttk.Radiobutton(
            passes_row, text="1", value="1", variable=self.var_vpasses,
            command=self._on_vpasses_changed)
        self.radio_vpasses1.pack(side="left", padx=(6, 0))
        self.radio_vpasses2 = ttk.Radiobutton(
            passes_row, text="2", value="2", variable=self.var_vpasses,
            command=self._on_vpasses_changed)
        self.radio_vpasses2.pack(side="left", padx=(2, 0))
        self.radio_vpasses = (self.radio_vpasses1, self.radio_vpasses2)
        Tooltip(
            self.radio_vpasses1,
            "1 — один проход. Если файл не уложится в размер, повтора не будет.")
        Tooltip(
            self.radio_vpasses2,
            "До 2 проходов, чтобы уложиться в размер. Если после первого файл "
            "больше цели, будет второй проход с меньшим битрейтом. При ручном "
            "битрейте всегда один проход.")

        pairs = list(zip(vcore.ENHANCE_PARAMS, vcore.ENHANCE_NAMES))
        # цвет каналов — прямо под битрейтом
        tk.Label(self.video_middle, text="Цвет каналов", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(2, 1))
        self.slider_labels: dict[str, tk.Label] = {}
        self.slider_widgets: dict[str, tk.Scale] = {}
        self.slider_spins: dict[str, tk.Spinbox] = {}
        self.slider_vars: dict[str, tk.StringVar] = {}
        for key, title in pairs:
            if key not in cgrade.CHANNEL_GROUP:
                continue
            line = tk.Frame(self.video_middle, bg=PANEL)
            line.pack(fill="x", pady=(0, 2))
            label = tk.Label(line, text=f"{title}:", bg=PANEL, fg=MUTED,
                             font=("Segoe UI", 8), width=9, anchor="w")
            label.pack(side="left")
            slider = Slider(line, width=110, command=lambda _v, k=key: self._on_slider(k))
            slider.pack(side="left", fill="x", expand=True, padx=(6, 0))
            var = tk.StringVar(value="0")
            spin = tk.Spinbox(
                line, from_=-100, to=100, increment=1, width=4, textvariable=var,
                bg=PANEL2, fg=TEXT, buttonbackground=PANEL2, insertbackground=TEXT,
                relief="flat", bd=0, font=("Segoe UI", 8), state="disabled",
                disabledbackground=PANEL2, disabledforeground=MUTED, justify="center",
                command=lambda k=key: self._on_spin(k))
            spin.pack(side="left", padx=(4, 0))
            spin.bind("<Return>", lambda _e, k=key: self._on_spin(k))
            spin.bind("<FocusOut>", lambda _e, k=key: self._on_spin(k))
            Tooltip(spin, f"{title}: точное значение, −100…+100")
            self.slider_labels[key] = label
            self.slider_widgets[key] = slider
            self.slider_vars[key] = var
            self.slider_spins[key] = spin
            Tooltip(slider, f"{title}: −100…+100, 0 — как записано")

        # параметры маски — работают, только когда включена одна из масок
        tk.Label(self.video_middle, text="Маска", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 1))
        self.mask_labels: dict[str, tk.Label] = {}
        self.mask_sliders: dict[str, tk.Scale] = {}
        for key, title, signed in (("feather", "Растушёвка", False),
                                   ("border", "Граница", True)):
            line = tk.Frame(self.video_middle, bg=PANEL)
            line.pack(fill="x", pady=(0, 2))
            label = tk.Label(line, text=f"{title}: 0", bg=PANEL, fg=MUTED,
                             font=("Segoe UI", 8), width=19, anchor="w")
            label.pack(side="left")
            slider = Slider(line, width=110, signed=signed,
                            command=lambda _v, k=key: self._on_mask_slider(k))
            slider.pack(side="left", fill="x", expand=True, padx=(6, 0))
            self.mask_labels[key] = label
            self.mask_sliders[key] = slider
            Tooltip(slider, ("Растушёвка: смягчает край маски, 0…30 px"
                             if key == "feather" else
                             "Граница: сдвигает маску внутрь (−) или наружу (+)"))
        self.mask_sliders["feather"].set(25)
        self._on_mask_slider("feather", refresh=False)

        # ---------- колонка 3: цвет и свет ----------
        self.enhance_frame = tk.Frame(board, bg=PANEL)
        self.enhance_frame.grid(row=0, column=2, rowspan=2, sticky="nsew", padx=(0, 18))
        ehead = tk.Frame(self.enhance_frame, bg=PANEL)
        ehead.pack(fill="x")
        tk.Label(ehead, text="Цвет и свет", bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(side="left")
        self.btn_color_studio = tk.Button(
            ehead, text="Цветокоррекция…", relief="flat", bd=0, bg=PANEL2, fg=ACCENT_HOVER,
            activebackground=ACCENT, activeforeground="#16181c",
            font=("Segoe UI", 8, "bold"), padx=7, pady=2, cursor="hand2",
            command=self._open_color_studio)
        self.btn_color_studio.pack(side="right")
        Tooltip(self.btn_color_studio,
                "Открыть окно глобальной цветокоррекции: колёса, кривые, scopes "
                "и живой предпросмотр «до/после» для выбранного видео")
        sliders = tk.Frame(self.enhance_frame, bg=PANEL)
        sliders.pack(fill="x", pady=(4, 0))
        # Баланс белого: глаз-пипетка берёт нейтральную точку на кадре и
        # подбирает множители каналов. Температуру и оттенок можно крутить
        # поверх этого — как в привычных цветокорректорах.
        wb_row = tk.Frame(sliders, bg=PANEL)
        wb_row.pack(fill="x", pady=(0, 6))
        tk.Label(wb_row, text="Баланс белого", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 8)).pack(side="left")
        self.btn_wb_reset = tk.Button(
            wb_row, text="Сброс", relief="flat", bd=0, bg=PANEL, fg=MUTED,
            activebackground=BORDER, activeforeground=TEXT, font=("Segoe UI", 7),
            padx=4, pady=1, cursor="hand2", command=self._reset_wb)
        self.btn_wb_reset.pack(side="right")
        self.btn_wb = tk.Button(
            wb_row, image=self._pipette_normal, relief="flat", bd=0, bg=PANEL2,
            activebackground=BORDER, cursor="hand2", width=24, height=20,
            padx=4, pady=1, command=self._toggle_wb_pick)
        self.btn_wb.pack(side="right", padx=(0, 4))
        Tooltip(self.btn_wb, "Баланс белого: нажмите, затем кликните по серому или "
                              "белому участку кадра — его цвет станет нейтральным")
        Tooltip(self.btn_wb_reset, "Убрать поправку баланса белого по точке")
        self.lbl_wb_state = tk.Label(sliders, text="нейтрально · можно выбрать точку",
                                     bg=PANEL, fg=MUTED, font=("Segoe UI", 7), anchor="w")
        self.lbl_wb_state.pack(fill="x", pady=(0, 3))
        for group_title, keys in (("Цвет", cgrade.COLOR_GROUP),
                                  ("Освещение", cgrade.LIGHT_GROUP)):
            tk.Label(sliders, text=group_title, bg=PANEL, fg=ACCENT_HOVER,
                     font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(2, 3))
            for key in keys:
                title = cgrade.ENHANCE_TITLES[key]
                self._build_color_control(sliders, key, title)
        self._refresh_wb_controls()

        return board

    def _build_color_control(self, sliders: tk.Frame, key: str, title: str) -> None:
        """Один компактный ползунок с полем точного значения для Video."""
        box = tk.Frame(sliders, bg=PANEL)
        box.pack(fill="x", pady=(0, 5))
        head = tk.Frame(box, bg=PANEL)
        head.pack(fill="x")
        label = tk.Label(head, text=f"{title}:", bg=PANEL, fg=MUTED,
                         font=("Segoe UI", 8), anchor="w")
        label.pack(side="left")
        var = tk.StringVar(value="0")
        spin = tk.Spinbox(
            head, from_=-100, to=100, increment=1, width=4, textvariable=var,
            bg=PANEL2, fg=TEXT, buttonbackground=PANEL2, insertbackground=TEXT,
            relief="flat", bd=0, font=("Segoe UI", 8), state="disabled",
            disabledbackground=PANEL2, disabledforeground=MUTED, justify="center",
            command=lambda k=key: self._on_spin(k))
        spin.pack(side="right", padx=(4, 0))
        spin.bind("<Return>", lambda _e, k=key: self._on_spin(k))
        spin.bind("<FocusOut>", lambda _e, k=key: self._on_spin(k))
        slider = Slider(box, width=80, command=lambda _v, k=key: self._on_slider(k))
        slider.pack(fill="x", pady=(2, 0))
        self.slider_labels[key] = label
        self.slider_widgets[key] = slider
        self.slider_vars[key] = var
        self.slider_spins[key] = spin
        Tooltip(slider, cgrade.ENHANCE_HINTS.get(
            key, f"{title}: −100…+100, 0 — как записано"))
        Tooltip(spin, f"{title}: точное значение, −100…+100")

    def _fit_transport(self, width: int) -> None:
        """На узком окне кнопки управления становятся компактнее."""
        compact = width < 660
        if compact == getattr(self, "_transport_compact", None):
            return
        self._transport_compact = compact
        size = 7 if compact else 8
        for button in self.transport_buttons:
            button.configure(font=("Segoe UI", size),
                             padx=2 if compact else 6)
            button.pack_configure(padx=(0, 1 if compact else 4))
        self.btn_video_info.configure(font=("Segoe UI", size, "bold"),
                                     padx=4 if compact else 10)
        self.btn_video_info.pack_configure(padx=(0, 4 if compact else 10))
        self.preview_time.configure(font=("Segoe UI", size))
        self.preview_time.pack_configure(
            padx=(4, 4) if compact else (10, 20))
