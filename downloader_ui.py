# -*- coding: utf-8 -*-
"""Окно «Скачать видео»: YouTube, Rutube, VK Video, Facebook, X, Reddit,
TikTok, Instagram — по умолчанию 1080p."""
from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import downloader_core as dc
import i18n
from ui_theme import (ACCENT, ACCENT_HOVER, BORDER, DIM, GREEN, MUTED, ORANGE, PANEL,
                      PANEL2, STOP_COLOR, STOP_HOVER, TEXT)
from ui_widgets import ProgressBar


def _bytes(n) -> str:
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return "—"
    if n < 1024:
        return f"{int(n)} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} КБ"
    if n < 1024 ** 3:
        return f"{n / (1024 * 1024):.1f} МБ"
    return f"{n / (1024 ** 3):.2f} ГБ"


def _seconds(sec) -> str:
    try:
        sec = max(0, int(float(sec)))
    except (TypeError, ValueError):
        return "…"
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class DuplicateDialog(tk.Toplevel):
    """Четыре понятных выбора, когда ролик с таким id уже лежит в папке."""

    def __init__(self, owner: tk.Misc, existing: Path) -> None:
        super().__init__(owner)
        self.choice = "cancel"
        self.title(i18n.translate("Видео уже скачано"))
        self.configure(bg=PANEL)
        self.transient(owner)
        self.resizable(False, False)
        geometry_owner = getattr(owner, "app", None)
        if geometry_owner is not None:
            geometry_owner._place_centered(self, 640, 300)
        tk.Label(self, text=i18n.translate("Это видео уже скачано"), bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 13, "bold"), anchor="w").pack(fill="x", padx=22, pady=(18, 5))
        tk.Label(self, text=existing.name, bg=PANEL, fg=TEXT, font=("Segoe UI", 10),
                 anchor="w", justify="left", wraplength=590).pack(fill="x", padx=22)
        tk.Label(self, text=i18n.translate(
                     "\nЧто сделать? Новая загрузка без вашего выбора не начнётся."),
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                 justify="left").pack(fill="x", padx=22)
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=22, pady=(16, 18))
        specs = ((i18n.translate("Открыть существующий"), "open", ACCENT, "#17191d"),
                 (i18n.translate("Скачать копию"), "copy", PANEL2, TEXT),
                 (i18n.translate("Переименовать…"), "rename", PANEL2, TEXT),
                 (i18n.translate("Отмена"), "cancel", PANEL2, MUTED))
        for text, action, bg, fg in specs:
            tk.Button(row, text=text, command=lambda a=action: self._pick(a), bg=bg, fg=fg,
                      activebackground=ACCENT_HOVER if action == "open" else BORDER,
                      activeforeground="#17191d" if action == "open" else TEXT,
                      relief="flat", bd=0, font=("Segoe UI", 9, "bold" if action == "open" else "normal"),
                      padx=13, pady=8, cursor="hand2", highlightthickness=0).pack(side="left", padx=(0, 8))
        self.protocol("WM_DELETE_WINDOW", lambda: self._pick("cancel"))
        self.bind("<Escape>", lambda _e: self._pick("cancel"))
        self.update_idletasks()
        self.lift()
        self.grab_set()
        self.focus_force()

    def _pick(self, action: str) -> None:
        self.choice = action
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class DownloaderWindow(tk.Toplevel):
    def __init__(self, app) -> None:
        super().__init__(app.root)
        self.app = app
        self.title("Скачать видео — KeyFlows")
        self.configure(bg=PANEL)
        self.transient(app.root)
        self.resizable(True, True)
        self.minsize(900, 640)
        app._place_centered(self, 1080, 720)
        self.events: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker: threading.Thread | None = None
        self._poll_id = None
        self._closing = False
        self._finished_ok = False
        self.result: dict | None = None
        self._last_emit = 0.0

        prefs = getattr(app, "_downloader_prefs", {}) or {}
        saved_quality = dc.normalize_quality_label(prefs.get("quality") if isinstance(prefs, dict) else None)
        dest = prefs.get("destination") if isinstance(prefs, dict) else None
        cookies = prefs.get("cookies") if isinstance(prefs, dict) else ""
        saved_browser = (prefs.get("cookies_browser")
                         if isinstance(prefs, dict) else "") or dc.BROWSER_NONE
        self.browser_choices = [dc.BROWSER_NONE] + dc.available_browser_choices()
        if saved_browser not in self.browser_choices:
            saved_browser = dc.BROWSER_NONE
        self.url_var = tk.StringVar()
        self.quality_var = tk.StringVar(value=saved_quality)
        self.dest_var = tk.StringVar(value=str(dest or dc.default_download_dir()))
        self.cookie_var = tk.StringVar(value=str(cookies or ""))
        self.browser_var = tk.StringVar(value=saved_browser)

        self.body, self.footer = app._dialog_shell(self, "Скачать видео", self.close)
        tk.Label(self.body, text=dc.SUPPORTED_NAMES + "  ·  по умолчанию 1080p",
                 bg=PANEL, fg=ACCENT, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        tk.Label(self.body,
                 text="Вставьте ссылку на один публичный ролик. Плейлисты не скачиваются. "
                      "Видео сохраняется локально с лучшим доступным качеством до выбранного предела; "
                      "если 1080p у ролика нет — будет выбрано лучшее, что есть.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=1030).pack(fill="x", pady=(3, 13))

        tk.Label(self.body, text="Ссылка на видео", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
        url_row = tk.Frame(self.body, bg=PANEL)
        url_row.pack(fill="x", pady=(3, 11))
        self.entry_url = tk.Entry(url_row, textvariable=self.url_var, bg=PANEL2, fg=TEXT,
                                  insertbackground=TEXT, relief="flat", bd=3,
                                  font=("Segoe UI", 11))
        self.entry_url.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry_url.bind("<Return>", lambda _e: self.start())
        self.btn_paste = self._small(url_row, "Вставить", self.paste_url)
        self.btn_paste.pack(side="left", padx=(8, 0))
        self.btn_clear_url = self._small(url_row, "Очистить", self.clear_url)
        self.btn_clear_url.pack(side="left", padx=(6, 0))
        tk.Label(self.body,
                 text="Например: https://www.youtube.com/watch?v=…  ·  https://rutube.ru/video/…  ·  "
                      "https://vk.com/video…  ·  https://www.facebook.com/…/videos/…  ·  https://x.com/…/status/…  ·  "
                      "https://www.reddit.com/…  ·  https://www.instagram.com/reel/…",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                 wraplength=1030).pack(fill="x", pady=(0, 12))

        opts = tk.Frame(self.body, bg=PANEL)
        opts.pack(fill="x", pady=(0, 11))
        opts.columnconfigure(0, weight=0)
        opts.columnconfigure(1, weight=1)
        tk.Label(opts, text="Качество", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 18))
        tk.Label(opts, text="Куда сохранять", bg=PANEL, fg=TEXT,
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=1, sticky="w")
        self.combo_quality = ttk.Combobox(opts, textvariable=self.quality_var, state="readonly",
                                         values=[q[0] for q in dc.QUALITIES], width=34,
                                         font=("Segoe UI", 10))
        self.combo_quality.grid(row=1, column=0, sticky="w", padx=(0, 18), pady=(3, 0))
        dest_row = tk.Frame(opts, bg=PANEL)
        dest_row.grid(row=1, column=1, sticky="ew", pady=(3, 0))
        self.entry_dest = tk.Entry(dest_row, textvariable=self.dest_var, bg=PANEL2, fg=TEXT,
                                   insertbackground=TEXT, relief="flat", bd=3,
                                   font=("Segoe UI", 9))
        self.entry_dest.pack(side="left", fill="x", expand=True, ipady=4)
        self.btn_browse = self._small(dest_row, "Обзор…", self.choose_folder)
        self.btn_browse.pack(side="left", padx=(8, 0))
        tk.Label(opts, text="Если у ролика нет выбранного качества, скачается лучшее доступное, но не выше предела.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).grid(row=2, column=0, columnspan=2,
                                                               sticky="w", pady=(5, 0))

        cookie_row = tk.Frame(self.body, bg=PANEL)
        cookie_row.pack(fill="x", pady=(0, 12))
        tk.Label(cookie_row, text="Cookies.txt (необязательно, если сайт требует вход):",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="left")
        self.btn_cookie = self._small(cookie_row, "Выбрать…", self.choose_cookies)
        self.btn_cookie.pack(side="right")
        self.btn_cookie_clear = self._small(cookie_row, "×", self.clear_cookies)
        self.btn_cookie_clear.pack(side="right", padx=(0, 5))
        self.entry_cookie = tk.Entry(cookie_row, textvariable=self.cookie_var, bg=PANEL2, fg=TEXT,
                                     insertbackground=TEXT, relief="flat", bd=2,
                                     font=("Segoe UI", 8), width=40)
        self.entry_cookie.pack(side="right", padx=(8, 6))

        browser_row = tk.Frame(self.body, bg=PANEL)
        browser_row.pack(fill="x", pady=(0, 5))
        tk.Label(browser_row, text="Войти через браузер, где вы уже вошли в нужный сайт:",
                 bg=PANEL, fg=TEXT, font=("Segoe UI", 9)).pack(side="left")
        self.combo_browser = ttk.Combobox(
            browser_row, textvariable=self.browser_var, state="readonly",
            values=self.browser_choices, width=20, font=("Segoe UI", 9))
        self.combo_browser.pack(side="left", padx=(9, 0))
        self.lbl_browser_hint = tk.Label(
            self.body,
            text="Cookies читаются локально при нажатии «Скачать» и передаются только сайту этого видео; "
                 "войдите на нужный сайт (YouTube, Instagram и др.) в выбранном браузере. "
                 "Профиль yt-dlp выбирает автоматически.",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
            wraplength=1030)
        self.lbl_browser_hint.pack(fill="x", pady=(0, 12))

        self.lbl_state = tk.Label(self.body, text="Вставьте ссылку и нажмите «Скачать».",
                                  bg=PANEL, fg=TEXT, font=("Segoe UI", 10, "bold"),
                                  anchor="w", justify="left", wraplength=1020)
        self.lbl_state.pack(fill="x", pady=(2, 4))
        self.progress = ProgressBar(self.body, height=38, bg=PANEL)
        self.progress.pack(fill="x", pady=(2, 3))
        self.lbl_detail = tk.Label(self.body, text="", bg=PANEL, fg=MUTED,
                                   font=("Segoe UI", 9), anchor="w", justify="left")
        self.lbl_detail.pack(fill="x")
        self.lbl_result = tk.Label(self.body, text="", bg=PANEL, fg=TEXT,
                                   font=("Segoe UI", 10), anchor="w", justify="left",
                                   wraplength=1020)
        self.lbl_result.pack(fill="x", pady=(7, 0))
        self.note = tk.Label(self.body,
                             text="KeyFlows использует официальный yt-dlp с открытым кодом. "
                                  "Приватные видео и платный контент без ваших cookies не обходятся; DRM не поддерживается.",
                             bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w",
                             justify="left", wraplength=1020)
        self.note.pack(side="bottom", fill="x", pady=(8, 0))

        self.btn_download = self._action(self.footer, "Скачать", self.start, primary=True)
        self.btn_download.pack(side="left")
        self.btn_cancel = self._action(self.footer, "Отменить загрузку", self.cancel)
        self.btn_cancel.pack(side="left", padx=(8, 0))
        self.btn_open_video = app._outline_button(self.footer, "Открыть видео", self.open_video)
        self.btn_open_video.master.pack(side="left", padx=(16, 0))
        self.btn_open_folder = app._outline_button(self.footer, "Открыть папку", self.open_folder)
        self.btn_open_folder.master.pack(side="left", padx=(8, 0))
        self.btn_to_enhance = app._outline_button(self.footer, "В «Улучшение» →", self.to_enhance)
        self.btn_to_enhance.master.pack(side="left", padx=(8, 0))
        self.btn_to_video = app._outline_button(self.footer, "В «Видео» →", self.to_video)
        self.btn_to_video.master.pack(side="left", padx=(8, 0))
        # На Windows Tk превращает Ctrl+V в виртуальное событие <<Paste>>.
        # Дополнительно ловим обычное Control-KeyPress по VK_V (код 86), чтобы
        # вставка работала и в русской раскладке, и при фокусе вне поля.
        for sequence in ("<<Paste>>", "<Control-KeyPress>"):
            self.entry_url.bind(sequence, self._paste_url_event)
            self.bind(sequence, self._window_paste_event)
        self.bind("<KeyPress>", self._on_handoff_hotkey, add="+")
        self.combo_quality.bind("<<ComboboxSelected>>", lambda _e: self._persist_settings())
        self.combo_browser.bind("<<ComboboxSelected>>", self._browser_selected)
        self.retranslate()
        self._install_paste_bindings(self)

        self._set_busy(False)
        self._poll_id = self.after(100, self._poll)
        self.after(80, self._focus_url_if_empty)

    def retranslate(self):
        self.title(i18n.translate("Скачать видео — KeyFlows"))
        self.app._translate(self, i18n.TABLE if self.app.lang == "en" else
                            {v: k for k, v in i18n.TABLE.items()})
        suffix = "  ·  default 1080p" if self.app.lang == "en" else "  ·  по умолчанию 1080p"
        for label in self.body.winfo_children():
            if isinstance(label, tk.Label) and label.cget("text").startswith(dc.SUPPORTED_NAMES):
                label.configure(text=dc.SUPPORTED_NAMES + suffix)

    def _install_paste_bindings(self, parent) -> None:
        """Ctrl+V на любой кнопке/подписи окна тоже вставляет ссылку в поле URL."""
        for child in parent.winfo_children():
            if isinstance(child, tk.Toplevel):
                continue
            if child not in (self.entry_url, self.entry_dest, self.entry_cookie):
                for sequence in ("<<Paste>>", "<Control-KeyPress>"):
                    child.bind(sequence, self._window_paste_event, add="+")
            self._install_paste_bindings(child)

    def _focus_url_if_empty(self) -> None:
        """Чтобы Ctrl+V сразу после открытия окна попадал в поле ссылки."""
        try:
            if not self._closing and not self._busy() and not self.url_var.get().strip():
                self.entry_url.focus_set()
        except tk.TclError:
            pass

    @staticmethod
    def _small(parent, text, command) -> tk.Button:
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         bg=PANEL2, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                         disabledforeground=DIM, font=("Segoe UI", 9), padx=12, pady=5,
                         cursor="hand2", highlightthickness=0, takefocus=0)

    @staticmethod
    def _action(parent, text, command, primary: bool = False) -> tk.Button:
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         bg=ACCENT if primary else STOP_COLOR,
                         fg="#17191d" if primary else "#ffffff",
                         activebackground=ACCENT_HOVER if primary else STOP_HOVER,
                         activeforeground="#17191d" if primary else "#ffffff",
                         disabledforeground="#8f806d", font=("Segoe UI", 10, "bold"),
                         padx=22, pady=9, cursor="hand2", highlightthickness=0, takefocus=0)

    def settings(self) -> dict:
        canon = getattr(self.app, "_canon", lambda value: value)
        return {"quality": canon(self.quality_var.get()),
                "destination": self.dest_var.get(),
                "cookies": self.cookie_var.get(),
                "cookies_browser": canon(self.browser_var.get())}

    def _remember(self) -> None:
        try:
            self.app._downloader_prefs = self.settings()
        except (AttributeError, tk.TclError):
            pass

    def _persist_settings(self) -> None:
        """Сразу сохранить папку/качество, не дожидаясь закрытия KeyFlows."""
        self._remember()
        try:
            self.app._save_settings()
        except Exception:                              # noqa: BLE001
            pass

    def reset_defaults(self) -> None:
        if self._busy():
            return
        self.quality_var.set(i18n.translate(dc.QUALITIES[0][0]))
        self.dest_var.set(str(dc.default_download_dir()))
        self.cookie_var.set("")
        self.browser_var.set(i18n.translate(dc.BROWSER_NONE))

    def _busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def _set_state(self, text: str, color: str = TEXT) -> None:
        try:
            self.lbl_state.configure(text=i18n.translate(text), fg=color)
        except tk.TclError:
            pass

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for widget in (self.entry_url, self.entry_dest, self.entry_cookie,
                       self.btn_paste, self.btn_clear_url, self.btn_browse,
                       self.btn_cookie, self.btn_cookie_clear):
            widget.configure(state=state)
        self.combo_quality.configure(state="disabled" if busy else "readonly")
        self.combo_browser.configure(state="disabled" if busy else "readonly")
        self.btn_download.configure(state="disabled" if busy else "normal",
                                   bg="#4a3928" if busy else ACCENT,
                                   cursor="arrow" if busy else "hand2")
        self.btn_cancel.configure(state="normal" if busy else "disabled",
                                  bg=STOP_COLOR if busy else PANEL2,
                                  fg="#ffffff" if busy else DIM,
                                  cursor="hand2" if busy else "arrow")
        ready = (not busy) and self.result is not None and Path(self.result["path"]).is_file()
        for button in (self.btn_open_video, self.btn_open_folder,
                       self.btn_to_enhance, self.btn_to_video):
            button.configure(state="normal" if ready else "disabled")

    def paste_url(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            self._set_state("Буфер обмена пуст или недоступен.", ORANGE)
            return
        self.url_var.set(text)
        self.entry_url.icursor("end")

    @staticmethod
    def _is_paste_key(event) -> bool:
        """Ctrl+V в любой раскладке. На Windows виртуальный код клавиши V — 86."""
        if event is None or getattr(event, "type", "") == "VirtualEvent":
            return True
        if not (int(getattr(event, "state", 0)) & 0x4):
            return False
        keysym = str(getattr(event, "keysym", "")).lower()
        return int(getattr(event, "keycode", 0) or 0) == 86 or keysym in (
            "v", "??", "cyrillic_em", "latin_small_letter_v", "latin-1")

    def _paste_url_event(self, event=None):
        # Виджетная привязка Entry срабатывает раньше классовой, поэтому
        # обычная вставка Tk не успевает вставить текст второй раз.
        if not self._is_paste_key(event):
            return None
        if not self._busy():
            self.paste_url()
        return "break"

    def _window_paste_event(self, event=None):
        if not self._is_paste_key(event):
            return None
        if self._busy():
            return "break"
        focus = self.focus_get()
        if focus in (self.entry_dest, self.entry_cookie):
            return None                                # обычная вставка Tk Entry
        self.paste_url()
        return "break"

    def clear_url(self) -> None:
        if not self._busy():
            self.url_var.set("")
            self.entry_url.focus_set()

    def choose_folder(self) -> None:
        start = self.dest_var.get().strip() or str(dc.default_download_dir())
        chosen = filedialog.askdirectory(parent=self, initialdir=start,
                                         title="Куда сохранять скачанные видео")
        if chosen:
            self.dest_var.set(chosen)
            self._persist_settings()

    def choose_cookies(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Файл cookies.txt в формате Netscape",
                                          filetypes=[("Cookies Netscape", "*.txt"), ("Все файлы", "*.*")])
        if path:
            self.cookie_var.set(path)
            self.browser_var.set(dc.BROWSER_NONE)
            self._persist_settings()

    def clear_cookies(self) -> None:
        if not self._busy():
            self.cookie_var.set("")
            self._persist_settings()

    def _browser_selected(self, _event=None) -> None:
        """Выбор браузера заменяет отдельный cookies.txt, чтобы не смешивать входы."""
        if self._busy():
            return
        canon = getattr(self.app, "_canon", lambda value: value)
        if canon(self.browser_var.get()) != dc.BROWSER_NONE:
            self.cookie_var.set("")
        self._persist_settings()

    def start(self) -> None:
        if self._busy():
            return
        url = self.url_var.get().strip()
        if not url:
            self._set_state("Вставьте ссылку на видео.", "#ff8a80")
            self.entry_url.focus_set()
            return
        dest_text = self.dest_var.get().strip()
        if not dest_text:
            self._set_state("Укажите папку, куда сохранять видео.", "#ff8a80")
            return
        dest = Path(dest_text).expanduser()
        cookie = self.cookie_var.get().strip() or None
        canon = getattr(self.app, "_canon", lambda value: value)
        browser_label = canon(self.browser_var.get().strip()) or dc.BROWSER_NONE
        browser = dc.browser_cookie_id(browser_label)
        if browser_label != dc.BROWSER_NONE and browser is None:
            self._set_state("Неизвестный браузер. Выберите установленный браузер или «Не использовать».", "#ff8a80")
            return
        if browser and browser_label not in dc.available_browser_choices():
            self._set_state(f"Браузер {browser_label} не найден. Выберите установленный браузер или укажите cookies.txt.", "#ff8a80")
            return
        if browser and cookie:
            self._set_state("Выберите один способ входа: браузер или cookies.txt. "
                            "Очистите файл cookies или поставьте браузер «Не использовать».", "#ff8a80")
            return
        if browser:
            cookie = None
        elif cookie and not Path(cookie).expanduser().is_file():
            self._set_state("Файл cookies не найден. Выберите его кнопкой «Выбрать…» или очистите поле.", "#ff8a80")
            return
        height = dc.quality_height(self.quality_var.get())
        self.cancel_event.clear()
        self._closing = False
        self._finished_ok = False
        self.result = None
        self._last_emit = 0.0
        self._last_stage = None
        self.progress.value = 0.0
        self.progress.target = 0.0
        self.progress.label = ""
        self.progress._draw()
        self.lbl_result.configure(text="")
        self.lbl_detail.configure(text="")
        self._set_state("Готовлю загрузку…", ACCENT)
        self._set_busy(True)

        def ask_duplicate(existing, preliminary):
            """Вызывается из рабочего потока; вопрос задаёт главный поток."""
            done = threading.Event()
            box: dict = {}
            self.events.put(("duplicate", (existing, preliminary, done, box)))
            while not done.wait(0.1):
                if self.cancel_event.is_set() or self._closing:
                    return ("cancel",)
            return box.get("action", ("cancel",))

        def body() -> None:
            try:
                result = dc.download(url, dest, height, cancel_event=self.cancel_event,
                                     emit=lambda event: self.events.put(("event", event)),
                                     cookiefile=cookie, cookies_browser=browser,
                                     on_duplicate=ask_duplicate)
                self.events.put(("done", result))
            except dc.DuplicateCancelled:
                self.events.put(("duplicate_cancelled", None))
            except dc.DownloadCancelled:
                self.events.put(("cancelled", None))
            except Exception as exc:                   # noqa: BLE001
                self.events.put(("failed", str(exc)))

        self.worker = threading.Thread(target=body, daemon=True)
        self.worker.start()

    def cancel(self) -> None:
        if not self._busy():
            return
        self.cancel_event.set()
        self._set_state("Отменяю загрузку и удаляю временные файлы…", ORANGE)
        self.btn_cancel.configure(state="disabled", bg=PANEL2, fg=DIM, cursor="arrow")
        self.worker_alive_at_cancel = True

    def _handle_event(self, e: dict) -> None:
        kind = e.get("type")
        if kind == "stage":
            self._set_state(e.get("text") or "Получаю сведения…", ACCENT)
            self.progress.set(0)
        elif kind == "merge":
            self._set_state(e.get("text") or "Собираю MP4…", ACCENT)
            self.progress.set(100)
            self.lbl_detail.configure(text="Загрузка потоков завершена, ffmpeg объединяет видео и звук.")
        elif kind == "transcode":
            self.progress.value = self.progress.target = 0.0
            self.progress.label = ""
            self.progress._draw()
            self._set_state(e.get("text") or "Перекодирую видео в H.264…", ORANGE)
            self.lbl_detail.configure(text="Это может занять некоторое время; звук и разрешение сохраняются.")
        elif kind == "warning":
            text = e.get("text") or ""
            low = text.lower()
            if "ffprobe not found" in low or "metadata" in low:
                return
            self._set_state("Замечание: " + text[:360], ORANGE)
        elif kind == "progress":
            status = e.get("status")
            if status == "downloading":
                percent = e.get("percent")
                if percent is not None:
                    self.progress.set(percent)
                stage = "звук" if e.get("stage") == "audio" else "видео"
                pct = f"{percent:.0f}%" if percent is not None else "…"
                self._set_state(f"Скачиваю {stage} · {pct}", ACCENT)
                total = e.get("total") or 0
                size = _bytes(e.get("downloaded"))
                if total:
                    size += " из " + _bytes(total)
                speed = _bytes(e.get("speed")) + "/с" if e.get("speed") else "скорость считается…"
                eta = _seconds(e.get("eta")) if e.get("eta") is not None else "…"
                self.lbl_detail.configure(text=f"{size}  ·  {speed}  ·  осталось {eta}")
            elif status == "component_finished":
                was_audio = getattr(self, "_last_stage", None) == "audio"
                self.lbl_detail.configure(text="Звук загружен." if was_audio else "Видео загружено.")
            self._last_stage = e.get("stage")

    def _ask_duplicate(self, existing, preliminary):
        """Вопрос о дубликате. Вынесен отдельно, чтобы его можно было проверить стендом."""
        dialog = DuplicateDialog(self, existing[0])
        self.wait_window(dialog)
        action = dialog.choice
        if action != "rename":
            return (action or "cancel",)
        original = existing[0]
        while True:
            name = simpledialog.askstring(
                "Переименовать видео", "Новое имя файла (без расширения):",
                initialvalue=original.stem, parent=self)
            if name is None:
                return ("cancel",)
            name = name.strip().rstrip(". ")
            if not name:
                messagebox.showerror("Переименовать видео", "Имя не может быть пустым.", parent=self)
                continue
            if any(ch in name for ch in '<>:"/\\|?*'):
                messagebox.showerror("Переименовать видео",
                                     'В имени нельзя использовать символы < > : " / \\ | ? *', parent=self)
                continue
            new_path = original.with_name(name + original.suffix)
            if new_path == original:
                return ("open",)
            if new_path.exists():
                messagebox.showerror("Переименовать видео",
                                     f"Файл «{new_path.name}» уже есть. Выберите другое имя.", parent=self)
                continue
            return ("rename", new_path)

    def _handle_duplicate(self, payload) -> None:
        existing, preliminary, done, box = payload
        try:
            if self._closing or self.cancel_event.is_set():
                action = ("cancel",)
            else:
                self._set_state("Видео уже скачано — жду ваш выбор.", ORANGE)
                action = self._ask_duplicate(existing, preliminary)
        except Exception:                              # noqa: BLE001
            action = ("cancel",)
        box["action"] = action
        done.set()

    def _poll(self) -> None:
        self._poll_id = None
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "event":
                    self._handle_event(payload)
                elif kind == "duplicate":
                    self._handle_duplicate(payload)
                elif kind == "done":
                    self.worker = None
                    self._finished_ok = True
                    self.result = payload
                    path = Path(payload["path"])
                    self.cancel_event.clear()
                    # Запоминаем фактическую папку последнего готового видео.
                    self.dest_var.set(str(path.parent))
                    self.progress.set(100)
                    w, h = payload.get("width"), payload.get("height")
                    dims = f"{w}×{h}" if w and h else "размеры не указаны"
                    dur = _seconds(payload.get("duration") or 0)
                    self.lbl_detail.configure(text=f"{payload.get('extractor') or 'сайт'}  ·  {dims}  ·  "
                                                    f"{dur}  ·  {_bytes(payload.get('size'))}")
                    if payload.get("renamed"):
                        self.progress.done_label("Переименовано")
                        self._set_state("Переименовано: " + path.name, GREEN)
                        self.lbl_result.configure(text=f"Файл уже был скачан. Новое имя:\n{path}", fg=GREEN)
                    elif payload.get("existing"):
                        self.progress.done_label("Уже есть")
                        self._set_state("Уже скачано: " + path.name, GREEN)
                        self.lbl_result.configure(text=f"Файл уже был скачан — повторно не загружался:\n{path}",
                                                  fg=GREEN)
                    else:
                        self.progress.done_label("Готово")
                        self._set_state("Готово: " + path.name, GREEN)
                        self.lbl_result.configure(text=f"Файл сохранён:\n{path}", fg=GREEN)
                    self._persist_settings()
                    self._set_busy(False)
                    if self._closing:
                        self._destroy_window()
                        return
                elif kind == "duplicate_cancelled":
                    self.worker = None
                    self.progress.value = self.progress.target = 0.0
                    self.progress.label = ""
                    self.progress._draw()
                    self.lbl_detail.configure(text="Можно скачать копию, переименовать существующий файл или выбрать другую папку.")
                    self._set_state("Видео уже скачано — новая загрузка не начата.", ORANGE)
                    self._set_busy(False)
                    if self._closing:
                        self._destroy_window()
                        return
                elif kind == "cancelled":
                    self.worker = None
                    self.progress.value = self.progress.target = 0.0
                    self.progress.label = ""
                    self.progress._draw()
                    self.lbl_detail.configure(text="Временные файлы этой загрузки удалены.")
                    self._set_state("Загрузка отменена. Файл не сохранён.", ORANGE)
                    self._set_busy(False)
                    if self._closing:
                        self._destroy_window()
                        return
                elif kind == "failed":
                    self.worker = None
                    self.progress.value = self.progress.target = 0.0
                    self.progress.label = ""
                    self.progress._draw()
                    self.lbl_detail.configure(text="")
                    self._set_state("Не удалось скачать:\n" + str(payload), "#ff8a80")
                    self._set_busy(False)
                    if self._closing:
                        self._destroy_window()
                        return
        except queue.Empty:
            pass
        if self.winfo_exists():
            self._poll_id = self.after(100, self._poll)

    def open_video(self) -> None:
        if self.result and Path(self.result["path"]).is_file():
            try:
                os.startfile(str(self.result["path"]))
            except OSError as exc:
                self._set_state("Не удалось открыть видео: " + str(exc), "#ff8a80")

    def open_folder(self) -> None:
        if self.result and Path(self.result["path"]).is_file():
            try:
                os.startfile(str(Path(self.result["path"]).parent))
            except OSError as exc:
                self._set_state("Не удалось открыть папку: " + str(exc), "#ff8a80")

    def to_enhance(self) -> None:
        self._handoff_to("enhance")

    def to_video(self) -> None:
        self._handoff_to("video")

    def _on_handoff_hotkey(self, event):
        if not (event.state & 0x4) or not (event.state & 0x1):
            return None
        focus = self.focus_get()
        if isinstance(focus, (tk.Entry, tk.Text, ttk.Combobox)):
            return None
        keysym = (getattr(event, "keysym", "") or "").lower()
        if keysym in ("e", "cyrillic_u"):
            self.to_enhance()
            return "break"
        if keysym in ("v", "cyrillic_em"):
            self.to_video()
            return "break"
        return None

    def _handoff_to(self, target: str) -> None:
        if not (self.result and Path(self.result["path"]).is_file()):
            return
        if getattr(self.app, "busy", False) or getattr(self.app.enhance_page, "busy_kind", None) or getattr(self.app.enhance_page, "batch_running", False):
            messagebox.showinfo("Идёт работа", "Дождитесь завершения текущей обработки KeyFlows.", parent=self)
            return
        path = Path(self.result["path"])
        try:
            self.app.handoff_video(path, target)
            self.close()
        except Exception as exc:                       # noqa: BLE001
            where = "«Улучшение»" if target == "enhance" else "«Видео»"
            self._set_state(f"Не удалось передать видео в {where}: {exc}", "#ff8a80")

    def _destroy_window(self) -> None:
        self._persist_settings()
        self._closing = True
        try:
            self.app.downloader_win = None
        except AttributeError:
            pass
        self.destroy()

    def close(self) -> None:
        if self._busy():
            if self._closing:
                return
            if not messagebox.askyesno("Идёт загрузка", "Отменить загрузку и закрыть окно?",
                                       parent=self):
                return
            self._closing = True
            self.cancel()
            # Окно закроется, когда рабочий поток удалит временные файлы.
            return
        self._destroy_window()

    def shutdown(self) -> None:
        self._closing = True
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:
                pass
        self._poll_id = None
        if self._busy():
            self.cancel_event.set()
            worker = self.worker
            if worker is not None:
                worker.join(timeout=5.0)
        self._remember()
        try:
            self.destroy()
        except tk.TclError:
            pass
