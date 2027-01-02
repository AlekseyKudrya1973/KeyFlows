# -*- coding: utf-8 -*-
"""Окно «Кодеки → Бесплатные модели ИИ…»: загрузка и удаление Real-ESRGAN."""
from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import free_models as fm
import i18n
from ui_theme import ACCENT, BORDER, MUTED, PANEL, PANEL2, TEXT


def human_size(n: float) -> str:
    n = float(n or 0)
    if n < 1024 * 1024:
        return i18n.translate(f"{max(1, round(n / 1024))} КБ")
    return i18n.translate(f"{n / (1024 * 1024):.1f} МБ")


class FreeModelsDialog(tk.Toplevel):
    def __init__(self, app) -> None:
        super().__init__(app.root)
        self.app = app
        self.title(i18n.translate("Бесплатные модели ИИ — KeyFlows"))
        self.configure(bg=PANEL)
        self.transient(app.root)
        self.resizable(True, True)
        self.minsize(860, 540)
        app._place_centered(self, 1080, 650)
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.worker: threading.Thread | None = None
        self._poll_id = None
        self._closing = False
        self.body, self.footer = app._dialog_shell(
            self, "Бесплатные открытые модели ИИ", self.close)

        tk.Label(
            self.body,
            text=("Real-ESRGAN работает локально и НЕ требует Topaz Video. "
                  "Это медленные покадровые модели; они могут менять мелкие буквы и узоры. "
                  "Сначала посмотрите пробу или короткий отрезок."),
            bg=PANEL, fg=TEXT, font=("Segoe UI", 10, "bold"),
            justify="left", anchor="w", wraplength=1010).pack(fill="x")
        tk.Label(
            self.body,
            text=("Веса не входят в KeyFlows.exe. Нажмите «Скачать выбранную» — архив "
                  f"({fm.ARCHIVE_BYTES / 1048576:.1f} МБ) загрузится с официального релиза "
                  "Real-ESRGAN на GitHub и будет проверен по SHA-256. Повторные модели "
                  "берутся из уже скачанного архива."),
            bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left",
            anchor="w", wraplength=1010).pack(fill="x", pady=(5, 9))

        table = tk.Frame(self.body, bg=PANEL)
        self.tree = ttk.Treeview(
            table, columns=("state", "size", "purpose", "license"),
            show="tree headings", height=5, selectmode="browse")
        self.tree.heading("#0", text=i18n.translate("Модель"))
        self.tree.heading("state", text=i18n.translate("Состояние"))
        self.tree.heading("size", text=i18n.translate("Веса"))
        self.tree.heading("purpose", text=i18n.translate("Для чего"))
        self.tree.heading("license", text=i18n.translate("Лицензия"))
        self.tree.column("#0", width=310)
        self.tree.column("state", width=110, anchor="center")
        self.tree.column("size", width=75, anchor="center")
        self.tree.column("purpose", width=380)
        self.tree.column("license", width=90, anchor="center")
        sb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("no", foreground=MUTED)
        self.tree.tag_configure("yes", foreground="#7bd88f")
        self.tree.pack_configure(pady=(0, 0))
        table.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())

        self.lbl = tk.Label(self.body, text="", bg=PANEL, fg=MUTED,
                            font=("Segoe UI", 9), justify="left", anchor="w",
                            wraplength=1010)
        self.lbl.pack(fill="x", pady=(8, 3))
        ttk.Style(self).configure("FreeModels.Horizontal.TProgressbar", background=ACCENT,
                                  troughcolor=PANEL2, bordercolor=BORDER,
                                  lightcolor=ACCENT, darkcolor=ACCENT)
        self.bar = ttk.Progressbar(self.body, mode="determinate", maximum=100,
                                   style="FreeModels.Horizontal.TProgressbar")
        self.bar.pack(fill="x", pady=(2, 0))

        self.btn_install = app._outline_button(
            self.footer, "Скачать выбранную", self.download_selected)
        self.btn_all = app._outline_button(
            self.footer, "Скачать все", self.download_all)
        self.btn_delete = app._outline_button(
            self.footer, "Удалить выбранную", self.delete_selected)
        self.btn_folder = app._outline_button(
            self.footer, "Открыть папку", self.open_folder)
        for button in (self.btn_install, self.btn_all, self.btn_delete, self.btn_folder):
            button.master.pack(side="left", padx=(0, 8))
        tk.Label(self.body, text="Лицензия Real-ESRGAN: BSD-3-Clause · движок ncnn-Vulkan, "
                                 "авторы Xintao Wang и сообщество Real-ESRGAN",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w").pack(
                     fill="x", pady=(6, 0))
        self.refresh()
        self._poll_id = self.after(120, self._poll)

    def selected_key(self) -> str | None:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def refresh(self, keep: str | None = None) -> None:
        if not self.winfo_exists():
            return
        keep = keep or self.selected_key() or fm.DEFAULT_MODEL_KEY
        installed = fm.installed_keys()
        lang = getattr(self.app, "lang", "ru")
        self.tree.delete(*self.tree.get_children())
        for entry in fm.MODELS:
            ok = entry.key in installed and fm.runtime_exe() is not None
            self.tree.insert(
                "", "end", iid=entry.key, text=entry.title(lang),
                values=(i18n.translate("✓ установлена" if ok else "не скачана"),
                        human_size(entry.download_mb * 1024 * 1024),
                        entry.purpose_en if lang == "en" else entry.purpose_ru, "BSD-3"),
                tags=("yes",) if ok else ("no",))
        if self.tree.exists(keep):
            self.tree.selection_set(keep)
            self.tree.focus(keep)
        self._update_buttons()

    def retranslate(self) -> None:
        self.title(i18n.translate("Бесплатные модели ИИ — KeyFlows"))
        for column, text in (("#0", "Модель"), ("state", "Состояние"),
                             ("size", "Веса"), ("purpose", "Для чего"),
                             ("license", "Лицензия")):
            self.tree.heading(column, text=i18n.translate(text))
        self.refresh()

    def _busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def _update_buttons(self) -> None:
        if not self.winfo_exists():
            return
        busy = self._busy()
        key = self.selected_key()
        installed = fm.installed_keys()
        engine = fm.runtime_exe() is not None
        self.btn_install.configure(state="normal" if key and not busy and engine and key not in installed
                                   else "disabled")
        self.btn_all.configure(state="normal" if engine and not busy
                               and len(installed) < len(fm.MODELS) else "disabled")
        self.btn_delete.configure(state="normal" if key in installed and not busy else "disabled")
        self.btn_folder.configure(state="normal" if not busy else "disabled")

    def _notify_page(self) -> None:
        try:
            page = getattr(self.app, "enhance_page", None)
            if page is not None:
                page._refresh_free_models()
        except (AttributeError, tk.TclError):
            pass

    def _run(self, keys: list[str]) -> None:
        if self._busy() or not keys:
            return
        self.stop.clear()
        self.bar.configure(value=0)
        self.lbl.configure(text="Готовлю загрузку с официального GitHub…", fg=MUTED)
        names = ", ".join(fm.get_model(k).title_ru for k in keys)
        self.lbl.configure(text="Скачиваю официальный архив Real-ESRGAN… · " + names)
        self._update_buttons()

        def body() -> None:
            done: list[str] = []
            try:
                for key in keys:
                    if self.stop.is_set():
                        raise fm.DownloadCancelled("Установка отменена")

                    def progress(got: int, total: int, key: str = key) -> None:
                        self.q.put(("progress", (key, got, total)))

                    free_models_install = fm.install_model
                    free_models_install(key, progress=progress, stop=self.stop)
                    done.append(key)
                    self.q.put(("installed", key))
                self.q.put(("done", "Готово: установлено — " + ", ".join(
                    fm.get_model(k).title_ru for k in done)))
            except fm.DownloadCancelled as exc:
                self.q.put(("cancelled", str(exc)))
            except Exception as exc:                   # noqa: BLE001
                self.q.put(("error", str(exc)))

        self.worker = threading.Thread(target=body, daemon=True)
        self.worker.start()

    def download_selected(self) -> None:
        key = self.selected_key()
        if key:
            self._run([key])

    def download_all(self) -> None:
        installed = set(fm.installed_keys())
        self._run([m.key for m in fm.MODELS if m.key not in installed])

    def delete_selected(self) -> None:
        key = self.selected_key()
        if not key or self._busy():
            return
        entry = fm.get_model(key)
        if not messagebox.askyesno(
                "Удалить модель", f"Удалить веса «{entry.title_ru}» из папки KeyFlows?\n"
                "Скачанный архив тоже удалится, если других моделей нет.", parent=self):
            return
        try:
            fm.delete_model(key)
            self.lbl.configure(text=f"Удалено: {entry.title_ru}", fg=TEXT)
            self.bar.configure(value=0)
            self.refresh(key)
            self._notify_page()
        except Exception as exc:                       # noqa: BLE001
            self.lbl.configure(text="Не удалось удалить: " + str(exc), fg="#ff8a80")

    def open_folder(self) -> None:
        try:
            dest = fm.store_dir()
            dest.mkdir(parents=True, exist_ok=True)
            os.startfile(str(dest))
        except OSError as exc:
            self.lbl.configure(text=str(exc), fg="#ff8a80")

    def _poll(self) -> None:
        self._poll_id = None
        if self._closing or not self.winfo_exists():
            return
        finished = None
        try:
            while True:
                kind, value = self.q.get_nowait()
                if kind == "progress":
                    key, got, total = value
                    if total:
                        self.bar.configure(value=min(100.0, got * 100.0 / total))
                    self.lbl.configure(
                        text=f"Скачано {human_size(got)} из {human_size(total)} · "
                             f"{fm.get_model(key).title_ru}", fg=MUTED)
                elif kind == "installed":
                    self.refresh(value)
                    self._notify_page()
                elif kind in ("done", "error", "cancelled"):
                    finished = (kind, value)
        except queue.Empty:
            pass
        if finished is not None:
            kind, value = finished
            self.worker = None
            color = {"done": "#7bd88f", "error": "#ff8a80", "cancelled": MUTED}[kind]
            text = value if kind == "done" else ("Не получилось: " + value if kind == "error" else value)
            self.lbl.configure(text=text, fg=color)
            if kind == "done":
                self.bar.configure(value=100)
            self.refresh()
            self._update_buttons()
            self._notify_page()
        if self.winfo_exists():
            self._poll_id = self.after(120, self._poll)

    def close(self) -> None:
        if self._busy():
            if not messagebox.askyesno(
                    "Идёт загрузка", "Отменить загрузку модели и закрыть окно?", parent=self):
                return
            self.stop.set()
        self._closing = True
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:
                pass
        self.app.free_models_win = None
        self._notify_page()
        self.destroy()
