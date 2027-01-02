# -*- coding: utf-8 -*-
"""Проверка английского интерфейса KeyFlows на всех экранах.

Открывает главное окно и диалоги во временном профиле, собирает видимые
русские надписи при английском языке и отдельно проверяет смену языка
при уже открытых окнах. Также статически проверяет подсказки и сообщения.
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import types
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 and Path(sys.argv[1]).is_dir() \
    else Path(__file__).resolve().parents[1]
base = Path(tempfile.mkdtemp(prefix="kf-en-check-"))
for key in ("APPDATA", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP", "HOME"):
    os.environ[key] = str(base)
tempfile.tempdir = str(base)
sys.path.insert(0, str(ROOT))

import tkinter as tk
from tkinter import ttk

sys.modules["tkinterdnd2"] = types.SimpleNamespace(
    DND_FILES="DND_Files", TkinterDnD=types.SimpleNamespace(Tk=tk.Tk))
import i18n
import krasivo as k
import video_core as vc

# Приложение строится по-русски — как у владельца до переключения языка.
i18n.set_language("ru")
k.SETTINGS = base / "test-profile.json"

video = base / "clip25.mp4"
audio = base / "tone.wav"
ff = vc._ffmpeg()
subprocess.run([ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                "testsrc2=size=640x360:rate=25:duration=3", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=3", "-c:v", "libx264", "-preset",
                "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                "-shortest", str(video)], check=True)
subprocess.run([ff, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=3", "-c:a", "pcm_s16le", str(audio)],
               check=True)

CYR = re.compile("[\u0400-\u04FF]")
findings: dict[str, dict[str, str]] = defaultdict(dict)
errors: list[str] = []


def ignored(text: str) -> bool:
    # Путь к папке данных программы и имя модели — данные, а не подписи интерфейса.
    return "\\СделайКрасиво\\" in text or (
        text.startswith("Model: ") and ("\\" in text or "/" in text))


def add(source: str, text, where: str) -> None:
    if not isinstance(text, str):
        return
    text = text.strip()
    if text and CYR.search(text) and not ignored(text):
        findings[source].setdefault(text, where)


def collect(root_widget, source: str, visible_only: bool = False) -> None:
    def walk(w) -> None:
        if visible_only and not w.winfo_viewable():
            return
        cls = w.winfo_class()
        if isinstance(w, (tk.Toplevel, tk.Tk)):
            try:
                add(source, w.title(), cls + ".title")
            except tk.TclError:
                pass
        try:
            text = w.cget("text")
            if isinstance(text, str):
                add(source, text, cls)
        except tk.TclError:
            pass
        if isinstance(w, (tk.Entry, ttk.Entry, tk.Spinbox, ttk.Spinbox, ttk.Combobox)):
            try:
                value = w.get()
                if isinstance(value, str):
                    add(source, value, cls + ".value")
            except tk.TclError:
                pass
        if isinstance(w, ttk.Combobox):
            try:
                for value in w.cget("values") or ():
                    add(source, str(value), cls + ".list")
            except tk.TclError:
                pass
        if isinstance(w, tk.Text):
            try:
                for line in w.get("1.0", "end-1c").splitlines():
                    add(source, line, "Text")
            except tk.TclError:
                pass
        if isinstance(w, ttk.Treeview):
            try:
                for column in w.cget("columns"):
                    add(source, w.heading(column, "text"), "Treeview.heading")
                for item in w.get_children():
                    add(source, w.item(item, "text"), "Treeview.text")
                    for value in w.item(item, "values") or ():
                        add(source, str(value), "Treeview.cell")
            except tk.TclError:
                pass
        if isinstance(w, tk.Canvas):
            try:
                for item in w.find_all():
                    if w.type(item) == "text":
                        add(source, w.itemcget(item, "text"), "Canvas.text")
            except tk.TclError:
                pass
        for child in w.winfo_children():
            walk(child)
    walk(root_widget)


def pump(app, seconds: float = 0.4) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            app.root.update()
        except tk.TclError:
            break
        time.sleep(0.02)


def close_attr(app, attr: str, win) -> None:
    if win is None:
        return
    try:
        if hasattr(win, "_close"):
            win._close(cleanup=True)
        elif hasattr(win, "close"):
            win.close()
        elif hasattr(win, "destroy"):
            win.destroy()
    except Exception:
        traceback.print_exc()
    if getattr(app, attr, None) is win:
        setattr(app, attr, None)


def open_screen(app, source, opener, getter, closer, wait=0.6):
    try:
        opener()
        pump(app, wait)
        widget = getter()
        if widget is None:
            errors.append(f"{source}: окно не создано")
            return
        collect(widget, source)
        closer()
        pump(app, 0.15)
    except Exception as exc:                           # noqa: BLE001
        errors.append(f"{source}: {exc}")
        traceback.print_exc()


def switch_screen(app, source, opener, getter, closer, wait=0.6):
    """Открыть по-русски, переключить на английский и проверить окно."""
    try:
        app.var_lang.set("Русский")
        app._set_language()
        pump(app, 0.25)
        opener()
        pump(app, wait)
        widget = getter()
        if widget is None:
            errors.append(f"{source}: окно не создано при переключении")
            closer()
            return
        app.var_lang.set("English")
        app._set_language()
        pump(app, 0.6)
        fresh = getter()
        collect(fresh or widget, source + ":switched")
        closer()
        pump(app, 0.2)
        app.var_lang.set("English")
        app._set_language()
        pump(app, 0.2)
    except Exception as exc:                           # noqa: BLE001
        errors.append(f"{source}: переключение — {exc}")
        traceback.print_exc()


def static_missing() -> list[tuple[str, int, str]]:
    """Подсказки и messagebox с русским текстом без перевода."""
    missing: list[tuple[str, int, str]] = []
    for path in sorted(ROOT.glob("*.py")):
        if path.name.startswith("test_"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else (
                node.func.attr if isinstance(node.func, ast.Attribute) else "")
            arg = None
            if name == "Tooltip" and len(node.args) >= 2:
                arg = node.args[1]
            elif name in ("showinfo", "showwarning", "showerror", "askyesno",
                          "askokcancel", "askquestion") and isinstance(node.func, ast.Attribute):
                if len(node.args) >= 2:
                    arg = node.args[1]
            elif name == "askstring" and len(node.args) >= 3:
                arg = node.args[2]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if CYR.search(arg.value) and CYR.search(i18n.translate(arg.value)):
                    missing.append((path.name, node.lineno, arg.value))
    return missing


with patch.object(tk.Misc, "drop_target_register", create=True), \
     patch.object(tk.Misc, "dnd_bind", create=True), \
     patch.object(k.App, "_auto_poll"), \
     patch.object(k.App, "_sync_auto_shortcuts_initial"), \
     patch.object(k.App, "_clean_temp"), \
     patch.object(k.App, "_sysinfo_worker"), \
     patch.object(k.App, "_preset_path", lambda self: base / "presets.json"):
    app = k.App(background=True)
    try:
        app.root.deiconify()
        app.root.geometry("1360x960+20+20")
        app.var_lang.set("Русский")
        app._set_language()
        pump(app, 0.3)
        app.add_files([video, audio])
        app.root.after(100, app._pump)
        pump(app, 1.0)
        # Переключаем язык при уже загруженных файлах.
        app.var_lang.set("English")
        app._set_language()
        pump(app, 0.8)

        for mode in ("audio", "video", "enhance"):
            app._set_mode(mode, force=True)
            pump(app, 0.5)
            collect(app.root, f"main:{mode}", visible_only=True)

        open_screen(app, "help", app._show_help, lambda: getattr(app, "help_win", None),
                    lambda: close_attr(app, "help_win", getattr(app, "help_win", None)))
        open_screen(app, "downloader", app._show_downloader,
                    lambda: getattr(app, "downloader_win", None),
                    lambda: close_attr(app, "downloader_win",
                                       getattr(app, "downloader_win", None)), 0.8)
        try:
            from downloader_ui import DuplicateDialog
            dlg = DuplicateDialog(app.root, video)
            pump(app, 0.3)
            collect(dlg, "duplicate_dialog")
            dlg.destroy()
            pump(app, 0.2)
        except Exception as exc:                       # noqa: BLE001
            errors.append(f"duplicate_dialog: {exc}")
        open_screen(app, "codecs", app._show_codecs, lambda: getattr(app, "codecs_win", None),
                    lambda: close_attr(app, "codecs_win", getattr(app, "codecs_win", None)), 1.0)
        open_screen(app, "free_models", app._show_free_models,
                    lambda: getattr(app, "free_models_win", None),
                    lambda: close_attr(app, "free_models_win",
                                       getattr(app, "free_models_win", None)), 1.0)

        app._set_mode("video", force=True)
        pump(app, 0.4)
        open_screen(app, "video_info", app._show_video_info,
                    lambda: getattr(getattr(app, "video_info_win", None), "win", None),
                    lambda: close_attr(app, "video_info_win",
                                       getattr(app, "video_info_win", None)), 1.2)
        open_screen(app, "mask_mode_dialog", app._open_mask_mode_dialog,
                    lambda: getattr(app, "mask_mode_win", None),
                    lambda: close_attr(app, "mask_mode_win",
                                       getattr(app, "mask_mode_win", None)), 0.8)
        open_screen(app, "color_studio", app._open_color_studio,
                    lambda: getattr(app, "color_studio_win", None),
                    lambda: close_attr(app, "color_studio_win",
                                       getattr(app, "color_studio_win", None)), 1.2)

        app._set_mode("audio", force=True)
        pump(app, 0.3)
        end_wait = time.monotonic() + 8.0
        while time.monotonic() < end_wait:
            app.root.update()
            if (getattr(app, "charts", {}) or {}).get("orig"):
                break
            time.sleep(0.05)
        pump(app, 0.5)
        open_screen(app, "audio_info", app._show_audio_info,
                    lambda: getattr(getattr(app, "audio_info_win", None), "win", None),
                    lambda: close_attr(app, "audio_info_win",
                                       getattr(app, "audio_info_win", None)), 1.0)
        app._set_mode("enhance", force=True)
        pump(app, 0.4)
        open_screen(app, "enhancer_batch", app.enhance_page._show_batch,
                    lambda: getattr(app.enhance_page, "batch_window", None),
                    lambda: close_attr(app, "batch_window",
                                       getattr(app.enhance_page, "batch_window", None)), 0.8)

        # Окна, открытые до смены языка, тоже должны стать английскими.
        app._set_mode("video", force=True)
        pump(app, 0.4)
        switch_screen(app, "help", app._show_help, lambda: getattr(app, "help_win", None),
                      lambda: close_attr(app, "help_win", getattr(app, "help_win", None)))
        switch_screen(app, "downloader", app._show_downloader,
                      lambda: getattr(app, "downloader_win", None),
                      lambda: close_attr(app, "downloader_win",
                                         getattr(app, "downloader_win", None)), 0.8)
        switch_screen(app, "codecs", app._show_codecs,
                      lambda: getattr(app, "codecs_win", None),
                      lambda: close_attr(app, "codecs_win",
                                         getattr(app, "codecs_win", None)), 1.0)
        switch_screen(app, "free_models", app._show_free_models,
                      lambda: getattr(app, "free_models_win", None),
                      lambda: close_attr(app, "free_models_win",
                                         getattr(app, "free_models_win", None)), 1.0)
        switch_screen(app, "video_info", app._show_video_info,
                      lambda: getattr(getattr(app, "video_info_win", None), "win", None),
                      lambda: close_attr(app, "video_info_win",
                                         getattr(app, "video_info_win", None)), 1.0)
        switch_screen(app, "mask_mode_dialog", app._open_mask_mode_dialog,
                      lambda: getattr(app, "mask_mode_win", None),
                      lambda: close_attr(app, "mask_mode_win",
                                         getattr(app, "mask_mode_win", None)), 0.8)
        app._set_mode("audio", force=True)
        pump(app, 0.4)
        switch_screen(app, "audio_info", app._show_audio_info,
                      lambda: getattr(getattr(app, "audio_info_win", None), "win", None),
                      lambda: close_attr(app, "audio_info_win",
                                         getattr(app, "audio_info_win", None)), 1.0)
        app._set_mode("video", force=True)
        pump(app, 0.4)
        switch_screen(app, "color_studio", app._open_color_studio,
                      lambda: getattr(app, "color_studio_win", None),
                      lambda: close_attr(app, "color_studio_win",
                                         getattr(app, "color_studio_win", None)), 1.2)
        app._set_mode("enhance", force=True)
        pump(app, 0.4)
        switch_screen(app, "enhancer_batch", app.enhance_page._show_batch,
                      lambda: getattr(app.enhance_page, "batch_window", None),
                      lambda: close_attr(app, "batch_window",
                                         getattr(app.enhance_page, "batch_window", None)), 0.8)

        # Экран после настоящей обработки: статус, итог и строка плана.
        app._set_mode("video", force=True)
        pump(app, 0.4)
        app.btn_go.invoke()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            app.root.update()
            if getattr(app, "last_result", None) and not getattr(app, "busy", True):
                break
            time.sleep(0.05)
        pump(app, 0.6)
        if not getattr(app, "last_result", None):
            errors.append("обработка видео не дала результат")
        collect(app.root, "main:video:done", visible_only=True)
    finally:
        try:
            app.root.destroy()
        except tk.TclError:
            pass

missing_static = static_missing()
total = sum(len(v) for v in findings.values())
print(f"ЭКРАНОВ С НАХОДКАМИ: {len(findings)}; строк: {total}")
for source in sorted(findings):
    print(f"  [{source}]")
    for text, where in sorted(findings[source].items()):
        print(f"    {where}: {text.replace(chr(10), ' | ')}")
print(f"НЕПЕРЕВЕДЁННЫХ ПОДСКАЗОК/СООБЩЕНИЙ: {len(missing_static)}")
for name, line, text in missing_static:
    print(f"  {name}:{line}: {text}")
for error in errors:
    print("  ОШИБКА:", error)

ok = total == 0 and not missing_static and not errors
print("ИТОГ:", "OK — английский интерфейс проверен" if ok else "FAIL")
shutil.rmtree(base, ignore_errors=True)
raise SystemExit(0 if ok else 1)
