"""KeyFlows — обработка звука и видео.

Перетащите файл (или папку) в окно: программа сразу разберёт его и покажет спектр.
Выберите, что сделать, и нажмите «Сделай красиво». Результат ложится рядом с исходником.
"""
from __future__ import annotations

import atexit
import ctypes
import hashlib
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

import audio_core as core
import codecs_kr
import i18n
import job_control
import keyflows_release
import mask_engines
import sysinfo
import color_grade as cgrade
import color_auto as caut
import color_person as cperson
import color_presets as cpresets
import color_scope
import color_studio as cstudio
import upscale_core as upscale_backend
import video_core as vcore
import video_details
# общие части вынесены в модули
from ui_theme import *          # noqa: F401,F403,E402
from ui_widgets import *        # noqa: F401,F403,E402
from ui_widgets import _mmss    # noqa: F401
# панели целиком: звук и видео — отдельные модули
from audio_module import AudioPanelMixin   # noqa: E402
from video_module import VideoPanelMixin   # noqa: E402
from upscale_ui import EnhancerPage         # noqa: E402
from color_window import ColorStudioWindow  # noqa: E402
from video_details_ui import VideoInfoWindow   # noqa: E402
from audio_details_ui import AudioInfoWindow   # noqa: E402


# Название программы. Кнопка главного действия осталась «Сделай красиво».
# Версию пишем тремя числами: 3.16.1, 3.17.0 и так далее
VERSION = "3.35.13"
TITLE = "KeyFlows"
MUTEX_NAME = "Global\\SdelayKrasivo_SingleInstance_1"
MASK_MODE_TITLES = {
    vcore.MASK_BACKGROUND: "Модель фона (выборка кадров)",
    vcore.MASK_HEURISTIC: "Эвристика (цвет)",
    vcore.MASK_MEDIAPIPE: "AI MediaPipe",
    vcore.MASK_RVM: "AI RVM (медленная)",
    vcore.MASK_RVM_RESNET: "AI RVM ResNet50 (максимальное качество)",
}

# перевод интерфейса: русский текст → английский
EN = {
    "Что сделать с видео": "What to do with video",
    "МР4 для монтажа — «АР»": "MP4 for editing — «AR»",
    "MP4 для монтажа — «АР»": "MP4 for editing — «AR»",
    "Видеохостинг, до 5 ГБ — «YT»": "Video hosting, up to 5 GB — «YT»",
    "Мессенджеры, ~500 МБ (макс 1 ГБ) — «ТГ»": "Messengers, ~500 MB (max 1 GB) — «TG»",
    "Свой размер, МБ": "Custom size, MB",
    "Конвертация в другой формат": "Convert to another format",
    "Кто кодирует": "Who encodes",
    "Разрешение": "Resolution",
    "Формат результата": "Result format",
    "Битрейт, кбит/с": "Bitrate, kbps",
    "Авто (исходник)": "Auto (source)",
    "Как в исходнике": "Same as source",
    "Улучшить видео": "Improve video",
    "Сохранить пресет": "Save preset",
    "Без изменений": "No changes",
    "Свои настройки": "Custom settings",
    "Обработать хромакей": "Process chroma key",
    "Динамическая маска": "Dynamic mask",
    "Статическая маска": "Static mask",
    "Проработка:": "Detail:",
    "Обычный": "Normal",
    "Тщательный": "Thorough",
    "Редактировать маску": "Edit mask",
    "Сохранить маску": "Save mask",
    "Пипетка": "Eyedropper",
    "Сброс": "Reset",
    "Настройки изображения": "Image settings",
    "Цвет каналов": "Channel color",
    "Цветокоррекция…": "Color grading…",
    "Маска": "Mask",
    "Яркость": "Brightness",
    "Контраст": "Contrast",
    "Насыщенность": "Saturation",
    "Света": "Highlights",
    "Тени": "Shadows",
    "Красный": "Red",
    "Зелёный": "Green",
    "Синий": "Blue",
    "Растушёвка": "Feather",
    "Граница": "Border",
    "Сделай красиво": "Start processing",
    "Открыть папку": "Open folder",
    "Кодеки…": "Codecs…",
    "Справка": "Help",
    "Остановить": "Stop",
    "Файл": "File",
    "Длина": "Length",
    "Статус": "Status",
    "Убрать из списка": "Remove from list",
    "Анализ": "Analysis",
    "Готово": "Done",
    "Файлов в очереди: 1": "Files in queue: 1",
    "GPU (NVENC) — быстро": "GPU (NVENC) — fast",
    "GPU (NVENC) — качество": "GPU (NVENC) — quality",
    "CPU (x264) — совместимо": "CPU (x264) — compatible",
    "MP4": "MP4",
    "Программа для конвертации звука и видео. А также подготовки хромакея":
        "A program for converting audio and video. Also for chroma key preparation.",
    "○ свободно": "○ idle",
    "● работаю": "● working",
    "● считаю маску": "● computing mask",
}
# обратный перевод собираем по обоим словарям: иначе строки, добавленные
# только в i18n.TABLE, в английском остаются, а обратно не переводятся
EN_BACK = {value: key for key, value in {**i18n.TABLE, **EN}.items()}


PRESETS = {
    "Подкаст (речь, –16 LUFS)": -16.0,
    "Соцсети (громко, –14 LUFS)": -14.0,
    "ТВ (вещание, –23 LUFS)": -23.0,
    "Тише (фон под видео, –20 LUFS)": -20.0,
}
FORMATS = {
    "WAV 24 бит": "wav24",
    "WAV 16 бит": "wav16",
    "FLAC": "flac",
    "MP3 320 кбит": "mp3",
    "M4A (AAC 256)": "m4a",
    "OGG (Vorbis)": "ogg",
    "Opus 160": "opus",
    "AIFF 24 бит": "aiff",
}
STRENGTHS = {"Мягко": 1, "Средне": 2, "Сильно": 3}
SETTINGS = Path.home() / "AppData" / "Roaming" / "СделайКрасиво" / "settings.json"
AUTO_DESKTOP_SHORTCUT = "KeyFlows.lnk"
AUTO_SENDTO_SHORTCUT = "KeyFlows — Автоконвертер.lnk"
AUTO_SHORTCUT_DESCRIPTION = "KeyFlows — автоконвертация брошенных файлов"
AUTO_SHORTCUT_SCRIPT = r"""$ErrorActionPreference = 'Stop'
$exe = $env:KEYFLOWS_EXE
$desktop = $env:KEYFLOWS_DESKTOP
$sendto = $env:KEYFLOWS_SENDTO
$desktopName = $env:KEYFLOWS_DESKTOP_NAME
$sendtoName = $env:KEYFLOWS_SENDTO_NAME
$desc = $env:KEYFLOWS_SHORTCUT_DESC
New-Item -ItemType Directory -Force -Path $desktop | Out-Null
New-Item -ItemType Directory -Force -Path $sendto | Out-Null
$shell = New-Object -ComObject WScript.Shell
$items = @(
    @{ Folder = $desktop; Name = $desktopName },
    @{ Folder = $sendto; Name = $sendtoName }
)
foreach ($item in $items) {
    $path = Join-Path -Path $item.Folder -ChildPath $item.Name
    if (Test-Path -LiteralPath $path) { continue }
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $exe
    $lnk.Arguments = '--auto'
    $lnk.WorkingDirectory = Split-Path -Path $exe -Parent
    $lnk.IconLocation = "$exe,0"
    $lnk.Description = $desc
    $lnk.WindowStyle = 1
    $lnk.Save()
}
"""


def auto_converter_enabled() -> bool:
    """Настройка автоконвертера; без неё первый запуск считается включённым."""
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return bool(data.get("auto_enabled", True)) if isinstance(data, dict) else True


def auto_desktop_dir() -> Path:
    override = os.environ.get("KEYFLOWS_DESKTOP_DIR")
    return Path(override) if override else Path.home() / "Desktop"


def auto_sendto_dir() -> Path:
    override = os.environ.get("KEYFLOWS_SENDTO_DIR")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / "Microsoft" / "Windows" / "SendTo"


def auto_shortcut_paths(desktop: Path | None = None,
                        sendto: Path | None = None) -> list[tuple[str, Path]]:
    desktop = Path(desktop) if desktop is not None else auto_desktop_dir()
    sendto = Path(sendto) if sendto is not None else auto_sendto_dir()
    return [("desktop", desktop / AUTO_DESKTOP_SHORTCUT),
            ("sendto", sendto / AUTO_SENDTO_SHORTCUT)]


def auto_shortcut_backup_root() -> Path:
    return SETTINGS.parent / "shortcuts-disabled"


def _auto_shortcut_exe() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable)
    return Path(__file__).with_name("KeyFlows.exe")


def _create_auto_shortcuts(exe: Path, desktop: Path, sendto: Path) -> bool:
    """Создать недостающие ярлыки через штатный WScript.Shell Windows."""
    script_name = None
    try:
        fd, script_name = tempfile.mkstemp(prefix="keyflows_shortcuts_", suffix=".ps1")
        os.close(fd)
        script = Path(script_name)
        script.write_text(AUTO_SHORTCUT_SCRIPT, encoding="utf-8")
        env = os.environ.copy()
        env.update({
            "KEYFLOWS_EXE": str(Path(exe).resolve()),
            "KEYFLOWS_DESKTOP": str(desktop),
            "KEYFLOWS_SENDTO": str(sendto),
            "KEYFLOWS_DESKTOP_NAME": AUTO_DESKTOP_SHORTCUT,
            "KEYFLOWS_SENDTO_NAME": AUTO_SENDTO_SHORTCUT,
            "KEYFLOWS_SHORTCUT_DESC": AUTO_SHORTCUT_DESCRIPTION,
        })
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-File", str(script)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags, timeout=25, check=False)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        if script_name is not None:
            try:
                Path(script_name).unlink(missing_ok=True)
            except OSError:
                pass


def disable_auto_shortcuts(desktop: Path | None = None,
                           sendto: Path | None = None) -> bool:
    """Убрать ярлыки автоконвертера, сохранив их в резервной папке."""
    if os.name != "nt":
        return False
    backup_root = auto_shortcut_backup_root()
    moved: list[tuple[Path, Path]] = []
    try:
        for role, source in auto_shortcut_paths(desktop, sendto):
            if not source.exists():
                continue
            if not source.is_file():
                raise OSError(f"не файл: {source}")
            backup = backup_root / role / source.name
            backup.parent.mkdir(parents=True, exist_ok=True)
            if backup.exists():
                if backup.read_bytes() == source.read_bytes():
                    source.unlink()
                    continue
                stamp = time.strftime("%Y%m%d-%H%M%S")
                backup = backup.with_name(f"{backup.stem}.bak-{stamp}{backup.suffix}")
                index = 2
                while backup.exists():
                    backup = backup.with_name(
                        f"{backup.stem.split('.bak-')[0]}.bak-{stamp}-{index}{backup.suffix}")
                    index += 1
            shutil.move(str(source), str(backup))
            moved.append((source, backup))
        return True
    except OSError:
        for source, backup in reversed(moved):
            try:
                if backup.exists() and not source.exists():
                    shutil.move(str(backup), str(source))
            except OSError:
                pass
        return False


def enable_auto_shortcuts(desktop: Path | None = None,
                          sendto: Path | None = None) -> bool:
    """Вернуть ярлыки из резерва, а отсутствующие создать заново."""
    if os.name != "nt":
        return False
    backup_root = auto_shortcut_backup_root()
    paths = auto_shortcut_paths(desktop, sendto)
    restored: list[tuple[Path, Path]] = []
    created: list[Path] = []
    try:
        for role, target in paths:
            backup = backup_root / role / target.name
            if backup.is_file() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(backup), str(target))
                restored.append((backup, target))
        missing = [target for _role, target in paths if not target.is_file()]
        if missing:
            exe = _auto_shortcut_exe()
            if not exe.is_file():
                raise OSError("нет KeyFlows.exe для ярлыков")
            desktop_dir = paths[0][1].parent
            sendto_dir = paths[1][1].parent
            if not _create_auto_shortcuts(exe, desktop_dir, sendto_dir):
                raise OSError("PowerShell не создал ярлыки")
            created = [target for target in missing if target.is_file()]
            if len(created) != len(missing):
                raise OSError("ярлыки созданы не все")
        return all(target.is_file() for _role, target in paths)
    except (OSError, subprocess.SubprocessError):
        for target in created:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        for backup, target in reversed(restored):
            try:
                if target.exists() and not backup.exists():
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(target), str(backup))
            except OSError:
                pass
        return False


def apply_auto_shortcuts(enabled: bool) -> bool:
    return enable_auto_shortcuts() if enabled else disable_auto_shortcuts()


def human_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def human_size(size: int) -> str:
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} МБ"
    return f"{size / 1000:.0f} КБ"


def human_clock(seconds: float) -> str:
    """Длительность для таймера: 0:42, 12:05 или 1:05:10."""
    total = max(0, int(round(float(seconds))))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def human_size_short(size: float) -> str:
    """Ориентировочный объём в одной короткой подписи: 950 МБ, 2.9 ГБ."""
    size = max(0.0, float(size))
    if size >= 1_000_000_000:
        return f"{size / 1_000_000_000:.1f} ГБ"
    if size >= 1_000_000:
        return f"{size / 1_000_000:.0f} МБ"
    return f"{size / 1000:.0f} КБ"


def resource_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def already_running() -> bool:
    """Одна копия: второй запуск поднимает уже открытое окно и выходит."""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if kernel32.GetLastError() == 183:      # ERROR_ALREADY_EXISTS
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def callback(hwnd, _param):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if TITLE in buf.value:
                    found.append(hwnd)
            return True

        user32.EnumWindows(callback, 0)
        for hwnd in found:
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        return True
    return False


def auto_files_from_args(argv: list[str]) -> list[Path]:
    """Файлы, переданные ярлыком «Автоконвертер» (KeyFlows.exe --auto ...)."""
    if "--auto" not in argv:
        return []
    found: list[Path] = []
    for arg in argv[1:]:
        if not arg or arg.startswith("-"):
            continue
        try:
            path = Path(arg)
            if path.is_file():
                found.append(path)
        except OSError:
            continue
    return found


class App(AudioPanelMixin, VideoPanelMixin):
    def __init__(self, background: bool = False,
                 auto_files: list[Path] | None = None) -> None:
        self._background = bool(background)
        self._auto_pref = auto_converter_enabled()
        self._auto_sync_guard = False
        self._auto_jobs: list[Path] = [Path(p) for p in (auto_files or [])]
        self._auto_total = 0
        self._auto_index = 0
        self._auto_errors: list[tuple[Path, str]] = []
        self._auto_queue: queue.Queue = queue.Queue()
        self._auto_worker: threading.Thread | None = None
        self._auto_paused = False
        self._auto_state = "idle"
        self._auto_percent = 0.0
        self._auto_current: Path | None = None
        self._auto_exiting = False
        self._auto_ending = False
        self._auto_exit_timer = None
        self._auto_force_timer = None
        self._auto_tick_at = 0.0
        self._auto_tray = None
        self._auto_logs: list[str] = []
        self.root = TkinterDnD.Tk()
        if self._background:
            self.root.withdraw()
        self.presets: dict[str, dict] = dict(vcore.ENHANCE_PRESETS)
        self._load_presets()
        self.mask_polygon: list[tuple[float, float]] | None = None
        self._mask_edit = False
        self._mask_edit_src = None
        self._mask_source = None
        self._live_masks = {}
        self._pending_polygons = {}
        self._result_sources = {}
        self.pick_color = None
        self._mask_points: list[tuple[float, float]] = []
        self._mask_drag_index: int | None = None
        self._preview_box: tuple[float, float, float, float] | None = None
        self.root.title(f"{TITLE} {VERSION}")
        self.root.geometry("1360x960")
        # с вкладками минимальная высота — как у штатного окна: иначе нижний
        # журнал и строка состояния не помещаются
        self.root.minsize(1140, 960)
        self.root.configure(bg=BG)
        try:
            self.root.iconbitmap(str(resource_path("icon.ico")))
        except tk.TclError:
            pass

        self.results: set[Path] = set()      # готовые файлы — их не обрабатываем снова
        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.analysing = False
        self.mode = "audio"
        # У вкладок свои очереди, выбранные файлы и последние результаты.
        self.files_by_mode: dict[str, list[Path]] = {"audio": [], "video": [], "enhance": []}
        self.files: list[Path] = self.files_by_mode[self.mode]
        self._rows: dict[Path, tuple[str, str, str]] = {}
        self._selected_by_mode: dict[str, Path | None] = {"audio": None, "video": None}
        self._tree_rebuilding = False
        self._last_results: dict[str, Path | None] = {"audio": None, "video": None}
        self._last_out_dirs: dict[str, Path | None] = {"audio": None, "video": None}
        self.charts: dict[str, tuple[Path, dict] | None] = {"orig": None, "result": None}
        self.codecs_win: CodecsWindow | None = None
        self.codecs_worker: threading.Thread | None = None
        self.help_win: HelpWindow | None = None
        self._suppress_mask_dialog = False
        # цветокоррекция вкладки «Видео»: множители баланса белого по точке
        self._wb_gains: tuple[float, float, float] | None = None
        self._wb_pick_mode = False
        # Цель по размеру и число проходов помним, даже когда поле показывает
        # «Авто» (ручной битрейт / режим без цели).
        self._vsize_last = "1000"
        self._vpasses_last = "1"
        # Расширенная глобальная коррекция хранится отдельно для каждого
        # ролика. Текущие 12 ползунков и пипетка — её видимая часть.
        self._studio_grade = cstudio.fresh()
        self._person_grade: dict | None = None
        self._grade_by_file: dict[str, dict] = {}
        self._default_grade: dict | None = None
        self.color_presets: dict[str, dict] = {}
        self.color_studio_win: ColorStudioWindow | None = None
        self.mask_mode_win: tk.Toplevel | None = None
        self._mask_dl_running = False
        self._mask_dl_queue: queue.Queue | None = None
        self._mask_dl_apply_after = False
        self._mask_dl_kind = "mediapipe"
        # живой кадр во время обработки видео
        self._live_src: Path | None = None
        self._live_seconds: float | None = None
        self._live_job: threading.Thread | None = None
        self._live_token = 0
        self._live_total: float | None = None
        # предпросмотр: воспроизведение, маркеры и вырез
        self._cuts: dict[Path, list[tuple[float, float]]] = {}
        self._marker1: float | None = None
        self._marker2: float | None = None
        self._video_player = Player()
        self._preview_playing = False
        self._preview_preparing = False
        self._preview_want_play = False
        self._preview_audio_ready = False
        self._preview_audio_path: Path | None = None
        self._preview_audio_cache: dict[Path, Path] = {}
        self._preview_audio_token = 0
        self._preview_audio_thread: threading.Thread | None = None
        self._preview_decode_proc: subprocess.Popen | None = None
        self._preview_decode_thread: threading.Thread | None = None
        self._preview_decode_stop: threading.Event | None = None
        self._preview_decode_token = 0
        self._preview_decode_cond = threading.Condition()
        self._preview_frames: list[tuple[float, bytes]] = []
        self._preview_playback_image = None
        self._preview_play_start = 0.0
        self._preview_play_wall0 = 0.0
        self._preview_play_has_audio = False
        self._preview_play_after = None
        self._preview_ui_at = 0.0
        # Строка информации во время кодирования: будущие параметры файла,
        # прогноз времени и таймер окончания текущего файла.
        self._render_active = False
        self._render_src: Path | None = None
        self._render_started = 0.0
        self._render_base = 0.0
        self._render_span = 100.0
        self._render_progress = 0.0
        self._render_samples: deque[tuple[float, float]] = deque(maxlen=300)
        self._render_info_text = ""
        self._render_clock_job = None

        self._style()
        self._build()
        self._load_settings()
        # при запуске окно во весь экран (автоконвертер работает скрыто)
        if not self._background:
            try:
                self.root.state("zoomed")
            except tk.TclError:
                pass
        self._set_ready(False)
        if not self._background:
            self._sync_auto_shortcuts_initial()
            self.var_auto.trace_add("write", self._on_auto_var_changed)
        for var in (self.var_strength, self.var_eq, self.var_peaknorm):
            var.trace_add("write", lambda *_: self._redraw_analysis())
        if not self._background and len(sys.argv) > 1:
            self.add_files([Path(a) for a in sys.argv[1:] if not a.startswith("-")])
        if (not self._background and "--auto" in sys.argv
                and not self._auto_pref):
            has_files = bool(self.files_by_mode.get("audio")
                             or self.files_by_mode.get("video"))
            msg = ("Автоконвертер выключен — файлы открыты в обычном окне "
                   "для ручной обработки." if has_files else "Автоконвертер выключен.")
            self.log_line(i18n.translate(msg))
            self.status.configure(text=i18n.translate(msg))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if not self._background:
            atexit.register(self._clean_temp)
        if self._background:
            self.root.after(60, self._auto_poll)
            if self._auto_jobs:
                self.root.after(80, self._auto_start)
        else:
            self.root.after(100, self._pump)
            self.load = sysinfo.Load()
            self._gpu_load = None
            threading.Thread(target=self._sysinfo_worker, daemon=True).start()
            self._sys_job = self.root.after(800, self._tick_sysinfo)
            self.root.bind("<KeyPress>", self._on_preview_hotkey)
            self.root.bind("<KeyPress>", self._on_handoff_hotkey, add="+")
            self.root.bind("<Button-1>", self._on_global_click, add="+")
            self.root.bind("<Configure>", lambda _e: self._place_sys_block(), add="+")
            self.topbar.bind("<Configure>", lambda _e: self._place_sys_block(), add="+")
            self.root.after_idle(self._place_sys_block)

    def _sysinfo_worker(self) -> None:
        try:
            self._sys_summary = sysinfo.summary()
        except Exception as exc:                       # noqa: BLE001
            self._sys_summary = f"сведения о компьютере не прочитались: {exc}"

    @property
    def last_result(self) -> Path | None:
        """Последний готовый файл открытой сейчас вкладки."""
        return self._last_results.get(getattr(self, "mode", "audio"))

    @last_result.setter
    def last_result(self, value: Path | None) -> None:
        self._last_results[getattr(self, "mode", "audio")] = value

    @property
    def last_out_dir(self) -> Path | None:
        """Папка последнего результата открытой сейчас вкладки."""
        return self._last_out_dirs.get(getattr(self, "mode", "audio"))

    @last_out_dir.setter
    def last_out_dir(self, value: Path | None) -> None:
        self._last_out_dirs[getattr(self, "mode", "audio")] = value

    def _tick_sysinfo(self) -> None:
        if getattr(self, "_background", False):
            return
        # таймер один: прямой вызов (например при смене языка) отменяет
        # запланированный, а не заводит вторую цепочку
        pending = getattr(self, "_sys_job", None)
        if pending is not None:
            try:
                self.root.after_cancel(pending)
            except tk.TclError:
                pass
            self._sys_job = None
        summary = getattr(self, "_sys_summary", None)
        if summary:
            self.sys_label.configure(text=i18n.translate(summary))
        cpu = self.load.cpu() if getattr(self, "load", None) else 0.0
        gpu = self._gpu_load
        self.cpu_load_label.configure(text=f"{'CPU' if self.lang == 'en' else 'ЦП'} {cpu:.0f}%")
        self.gpu_load_label.configure(
            text=("GPU" if self.lang == "en" else "ГП") + (f" {gpu:.0f}%" if gpu is not None else " —"))
        self._sys_cpu_history.append(cpu)
        self._sys_gpu_history.append(gpu)
        self._sys_cpu_history = self._sys_cpu_history[-60:]
        self._sys_gpu_history = self._sys_gpu_history[-60:]
        self._draw_sys_graph()
        self._place_sys_block()
        if not getattr(self, "_gpu_busy", False):
            self._gpu_busy = True
            threading.Thread(target=self._gpu_worker, daemon=True).start()
        self._sys_job = self.root.after(2000, self._tick_sysinfo)

    def _gpu_worker(self) -> None:
        try:
            value = sysinfo.Load.gpu()
        except Exception:                              # noqa: BLE001
            value = None
        self._gpu_load = value
        self._gpu_busy = False

    def _place_sys_block(self) -> None:
        block = getattr(self, "sys_block", None)
        topbar = getattr(self, "topbar", None)
        if block is None or topbar is None:
            return
        try:
            width = max(block.winfo_reqwidth(), 1)
            right = topbar.winfo_x() - 22
            right = max(right, 170 + width)
            block.place(x=right, y=12, anchor="ne")
        except tk.TclError:
            pass

    def _draw_sys_graph(self) -> None:
        canvas = getattr(self, "sys_graph", None)
        if canvas is None:
            return
        canvas.delete("all")
        width = max(canvas.winfo_width(), 20)
        height = max(canvas.winfo_height(), 8)
        for fraction in (0.25, 0.5, 0.75):
            y = 1 + (height - 2) * (1 - fraction)
            canvas.create_line(0, y, width, y, fill=BORDER)

        def line(values, color: str) -> None:
            points: list[float] = []
            denominator = max(2, len(values) - 1)
            for index, value in enumerate(values):
                if value is None:
                    if len(points) >= 4:
                        canvas.create_line(*points, fill=color, width=2)
                    points = []
                    continue
                x = 1 + (width - 2) * index / denominator
                y = 1 + (height - 2) * (1 - max(0.0, min(100.0, float(value))) / 100.0)
                points.extend((x, y))
            if len(points) >= 4:
                canvas.create_line(*points, fill=color, width=2)

        line(getattr(self, "_sys_cpu_history", []), ACCENT)
        line(getattr(self, "_sys_gpu_history", []), BLUE)

    def _refresh_work_indicator(self) -> None:
        label = getattr(self, "busy_label", None)
        if label is None:
            return
        if getattr(self, "busy", False):
            text, color = "● работаю", GREEN
        elif getattr(self, "_preview_mask_busy", False):
            text, color = "● считаю маску", ACCENT
        else:
            text, color = "○ свободно", MUTED
        try:
            label.configure(text=i18n.translate(text), fg=color)
        except tk.TclError:
            pass

    # ---------- автоконвертация (ярлык / «Отправить») ----------
    def _sync_auto_shortcuts_initial(self) -> None:
        """При включённом автоконвертере ярлыки есть уже при первом запуске."""
        enabled = bool(self.var_auto.get())
        if enabled and all(path.is_file() for _role, path in auto_shortcut_paths()):
            return
        if not apply_auto_shortcuts(enabled):
            self.log_line(i18n.translate(
                "Не удалось изменить ярлыки автоконвертера."))

    def _on_auto_var_changed(self, *_args) -> None:
        """Ручной переключатель: сохранить выбор и сразу убрать/вернуть ярлыки."""
        if getattr(self, "_auto_sync_guard", False):
            return
        enabled = bool(self.var_auto.get())
        if not apply_auto_shortcuts(enabled):
            self._auto_sync_guard = True
            try:
                self.var_auto.set(not enabled)
            finally:
                self._auto_sync_guard = False
            msg = i18n.translate("Не удалось изменить ярлыки автоконвертера.")
            self.log_line(msg)
            self.status.configure(text=msg)
            return
        self._save_settings()
        msg = i18n.translate(
            "Автоконвертер включён — ярлыки на рабочем столе и в «Отправить» возвращены."
            if enabled else
            "Автоконвертер выключен — ярлыки убраны в резерв.")
        self.log_line(msg)
        self.status.configure(text=msg)

    def _auto_start(self) -> None:
        if not self._auto_jobs:
            self.root.after(0, self._auto_exit_now)
            return
        try:
            import tray_icon
            self._auto_tray = tray_icon.TrayIcon(
                on_pause=lambda: self._auto_queue.put(("menu", "pause")),
                on_resume=lambda: self._auto_queue.put(("menu", "resume")),
                on_stop=lambda: self._auto_queue.put(("menu", "stop")),
                on_exit=lambda: self._auto_queue.put(("menu", "exit")),
            )
            self._auto_tray.start()
        except Exception as exc:                       # noqa: BLE001
            messagebox.showerror(TITLE, f"Не удалось показать значок в трее: {exc}")
            self.root.after(0, self._auto_exit_now)
            return
        self._auto_total = len(self._auto_jobs)
        self._auto_index = 0
        self._auto_errors = []
        self._auto_state = "running"
        self._auto_paused = False
        self._auto_percent = 0.0
        self._auto_tray.set_phase("running", 0.0)
        self.root.after(180, self._auto_start_next)

    def _auto_start_next(self) -> None:
        if self._auto_exiting or self._auto_state in ("stopping", "stopped", "done", "error"):
            return
        while self._auto_index < self._auto_total:
            src = self._auto_jobs[self._auto_index]
            kind = core.kind_of(src)
            if kind not in ("audio", "video"):
                self._auto_errors.append((src, "неподходящий формат файла"))
                self._auto_index += 1
                continue
            if not src.exists():
                self._auto_errors.append((src, "файл не найден"))
                self._auto_index += 1
                continue
            try:
                opts = self.opts() if kind == "audio" else self._video_opts()
            except Exception as exc:                   # noqa: BLE001
                self._auto_errors.append((src, f"настройки: {_short_error(exc)}"))
                self._auto_index += 1
                continue
            total = max(self._auto_total, 1)
            base = self._auto_index / total * 100.0
            span = 100.0 / total
            job_control.clear()
            self._auto_current = src
            self._auto_paused = False
            self._auto_state = "running"
            self._auto_percent = base
            if self._auto_tray is not None:
                self._auto_tray.set_phase("running", base)
            worker = threading.Thread(target=self._auto_run_job,
                                      args=(src, kind, opts, base, span),
                                      daemon=True, name="KeyFlows-auto")
            self._auto_worker = worker
            worker.start()
            return
        self._auto_finish_batch()

    def _auto_run_job(self, src: Path, kind: str, opts: dict,
                      base: float, span: float) -> None:
        def progress(value) -> None:
            try:
                current = max(0.0, min(100.0, float(value)))
            except (TypeError, ValueError):
                return
            self._auto_percent = base + span * current / 100.0

        def log(text: str) -> None:
            self._auto_logs.append(str(text))
            if len(self._auto_logs) > 200:
                del self._auto_logs[:-200]

        try:
            if kind == "video":
                result = vcore.process(src, opts, log=log, on_progress=progress)
            else:
                result = core.process(src, opts, log=log, on_progress=progress)
        except vcore.Cancelled:
            self._auto_queue.put(("cancelled", src))
            return
        except BaseException as exc:                   # noqa: BLE001
            if job_control.is_stopped():
                self._auto_queue.put(("cancelled", src))
            else:
                self._auto_queue.put(("job_error", src, _short_error(exc)))
            return
        self._auto_queue.put(("job_done", src, kind, result))

    def _auto_poll(self) -> None:
        if self._auto_ending:
            return
        try:
            while True:
                item = self._auto_queue.get_nowait()
                kind = item[0]
                if kind == "menu":
                    self._auto_action(item[1])
                elif kind == "job_done":
                    self._auto_on_done(*item[1:])
                elif kind == "job_error":
                    self._auto_on_error(*item[1:])
                elif kind == "cancelled":
                    self._auto_on_cancelled(*item[1:])
        except queue.Empty:
            pass
        if self._auto_tray is not None:
            if self._auto_state in ("running", "paused"):
                self._auto_tray.set_progress(self._auto_percent)
                if self._auto_state == "running" and not self._auto_paused:
                    now = time.monotonic()
                    if now >= self._auto_tick_at:
                        self._auto_tick_at = now + 0.09
                        self._auto_tray.tick(True)
        if not self._auto_ending:
            self.root.after(50, self._auto_poll)

    def _auto_action(self, action: str) -> None:
        if action == "pause":
            if self._auto_state == "running" and self._auto_worker is not None:
                job_control.request_pause()
                self._auto_paused = True
                self._auto_state = "paused"
                if self._auto_tray is not None:
                    self._auto_tray.set_phase("paused", self._auto_percent)
        elif action == "resume":
            if self._auto_state == "paused":
                job_control.resume()
                self._auto_paused = False
                self._auto_state = "running"
                if self._auto_tray is not None:
                    self._auto_tray.set_phase("running", self._auto_percent)
        elif action == "stop":
            self._auto_stop()
        elif action == "exit":
            self._auto_request_exit()

    def _auto_stop(self) -> None:
        if self._auto_state not in ("running", "paused"):
            return
        self._auto_index = self._auto_total            # оставшиеся файлы не берём
        self._auto_paused = False
        self._auto_state = "stopping"
        if self._auto_tray is not None:
            self._auto_tray.set_phase("stopping", self._auto_percent)
        job_control.request_stop()
        if self._auto_worker is None:
            self._auto_stop_done()

    def _auto_stop_done(self) -> None:
        self._auto_worker = None
        self._auto_current = None
        self._auto_state = "stopped"
        job_control.cleanup_outputs()
        if self._auto_tray is not None:
            self._auto_tray.set_phase("stopped", self._auto_percent)
        if self._auto_exiting:
            self.root.after(0, self._auto_exit_now)
            return
        if self._auto_tray is not None:
            self._auto_tray.notify("Конвертация остановлена.", TITLE)

    def _auto_on_done(self, src: Path, kind: str, result: dict) -> None:
        self._auto_worker = None
        if self._auto_exiting or self._auto_state == "stopping":
            if self._auto_exiting:
                self.root.after(0, self._auto_exit_now)
            else:
                self._auto_stop_done()
            return
        self._auto_index += 1
        self._auto_percent = self._auto_index / max(self._auto_total, 1) * 100.0
        if self._auto_tray is not None:
            self._auto_tray.set_progress(self._auto_percent)
        if self._auto_index >= self._auto_total:
            self._auto_finish_batch()
        else:
            self.root.after(30, self._auto_start_next)

    def _auto_on_error(self, src: Path, message: str) -> None:
        self._auto_worker = None
        self._auto_errors.append((Path(src), message))
        if self._auto_exiting or self._auto_state == "stopping":
            if self._auto_exiting:
                self.root.after(0, self._auto_exit_now)
            else:
                self._auto_stop_done()
            return
        self._auto_index += 1
        self._auto_percent = self._auto_index / max(self._auto_total, 1) * 100.0
        if self._auto_index >= self._auto_total:
            self._auto_finish_batch()
        else:
            self.root.after(30, self._auto_start_next)

    def _auto_on_cancelled(self, src: Path) -> None:
        self._auto_worker = None
        self._auto_stop_done()

    def _auto_finish_batch(self) -> None:
        if self._auto_exiting:
            self.root.after(0, self._auto_exit_now)
            return
        if self._auto_errors:
            self._auto_state = "error"
            if self._auto_tray is not None:
                self._auto_tray.set_phase("error", self._auto_percent)
                count = len(self._auto_errors)
                total = self._auto_total
                src, text = self._auto_errors[0]
                if count > 1:
                    message = (f"Не получилось: {count} из {total}. "
                               f"Например, {src.name}: {text}")
                else:
                    message = f"Не получилось: {src.name}: {text}"
                self._auto_tray.notify(message[:240], TITLE)
            return
        self._auto_state = "done"
        self._auto_percent = 100.0
        if self._auto_tray is not None:
            self._auto_tray.set_phase("done", 100.0)
            self._auto_tray.notify("Готово! Конвертация выполнена.", TITLE)
        self._auto_exit_timer = self.root.after(4500, self._auto_exit_now)

    def _auto_request_exit(self) -> None:
        if self._auto_exiting:
            return
        self._auto_exiting = True
        if self._auto_exit_timer is not None:
            try:
                self.root.after_cancel(self._auto_exit_timer)
            except tk.TclError:
                pass
            self._auto_exit_timer = None
        if self._auto_worker is not None:
            self._auto_state = "stopping"
            if self._auto_tray is not None:
                self._auto_tray.set_phase("stopping", self._auto_percent)
            job_control.request_stop()
            if self._auto_force_timer is None:
                self._auto_force_timer = self.root.after(5000, self._auto_force_exit)
            return
        self.root.after(0, self._auto_exit_now)

    def _auto_force_exit(self) -> None:
        """Аварийный выход, если обработка не успела остановиться за 5 секунд."""
        job_control.request_stop()
        if self._auto_tray is not None:
            self._auto_tray.stop()
        os._exit(0)

    def _auto_exit_now(self) -> None:
        if self._auto_ending:
            return
        if self._auto_worker is not None and self._auto_worker.is_alive():
            self._auto_request_exit()
            return
        self._auto_ending = True
        for name in ("_auto_exit_timer", "_auto_force_timer"):
            timer = getattr(self, name, None)
            if timer is not None:
                try:
                    self.root.after_cancel(timer)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        if self._auto_tray is not None:
            self._auto_tray.stop()
            self._auto_tray = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ---------- оформление ----------
    def _style(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=PANEL, foreground=TEXT, fieldbackground=PANEL2,
                     bordercolor=BORDER, focuscolor=ACCENT)
        st.configure("TFrame", background=PANEL)
        st.configure("TLabel", background=PANEL, foreground=TEXT, font=("Segoe UI", 10))
        st.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        st.configure("Accent.TLabel", background=PANEL, foreground=ACCENT, font=("Segoe UI", 10, "bold"))
        st.configure("TRadiobutton", background=PANEL, foreground=TEXT, font=("Segoe UI", 9))
        st.map("TRadiobutton", background=[("active", PANEL)],
               foreground=[("disabled", DIM), ("active", ACCENT)])
        st.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2,
                     foreground=TEXT, arrowcolor=TEXT, selectbackground=PANEL2)
        st.map("TCombobox",
               fieldbackground=[("readonly", PANEL2), ("active", PANEL2),
                                ("disabled", "#1b1e24")],
               foreground=[("readonly", TEXT), ("active", TEXT), ("disabled", DIM)],
               selectbackground=[("readonly", PANEL2)],
               selectforeground=[("readonly", TEXT)],
               arrowcolor=[("disabled", DIM)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL2)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#16181c")
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                     rowheight=25, borderwidth=0, font=("Segoe UI", 9),
                     lightcolor=PANEL, darkcolor=PANEL, bordercolor=BORDER,
                     relief="flat")
        st.configure("Treeview.Heading", background=PANEL2, foreground=MUTED,
                     font=("Segoe UI", 9), borderwidth=0)
        st.map("Treeview.Heading", background=[("active", PANEL2), ("pressed", PANEL2)],
               foreground=[("active", TEXT)])
        # выбранная строка — оранжевая полоса, как акцент во всём окне
        st.map("Treeview", background=[("selected", ACCENT)],
               foreground=[("selected", "#16181c")])
        st.configure("Vertical.TScrollbar", background=PANEL2, troughcolor=PANEL,
                     bordercolor=BORDER, arrowcolor=MUTED, lightcolor=PANEL2,
                     darkcolor=PANEL2, borderwidth=0)
        st.map("Vertical.TScrollbar", background=[("active", BORDER)],
               arrowcolor=[("active", TEXT)])
        st.configure("Enh.Horizontal.TScale", background=PANEL, troughcolor=PANEL2,
                     bordercolor=PANEL2, lightcolor=ACCENT, darkcolor=ACCENT,
                     gripcount=0, sliderlength=18)
        st.configure("TCheckbutton", background=PANEL, foreground=TEXT,
                     indicatorcolor=PANEL2, indicatorbackground=PANEL2,
                     indicatorforeground=ACCENT, indicatorrelief="flat",
                     font=("Segoe UI", 9))
        st.map("TCheckbutton",
               background=[("active", PANEL)],
               indicatorcolor=[("selected", ACCENT), ("!selected", PANEL2)],
               indicatorbackground=[("selected", ACCENT), ("!selected", PANEL2)],
               foreground=[("disabled", DIM)])

    def _build(self) -> None:
        # фон с лёгким градиентом
        self.bg = tk.Canvas(self.root, highlightthickness=0, bg=BG_TOP)
        self.bg.place(x=0, y=0, relwidth=1, relheight=1)
        self.bg.bind("<Configure>", self._draw_background)

        # верхняя панель: язык, кодеки, справка — и под ними «Выход»
        self.topbar = tk.Frame(self.root, bg=BG_TOP)
        self.topbar.place(relx=1.0, x=-18, y=16, anchor="ne")
        self.toprow = tk.Frame(self.topbar, bg=BG_TOP)
        self.toprow.pack(side="top", anchor="e")
        self.lang_label = tk.Label(self.toprow, text="Язык:", bg=BG_TOP, fg=MUTED,
                                   font=("Segoe UI", 9))
        self.lang_label.pack(side="left", padx=(0, 6))
        self.var_lang = tk.StringVar(value="Русский")
        self.lang = "ru"
        self.combo_lang = ttk.Combobox(self.toprow, textvariable=self.var_lang,
                                       values=["Русский", "English"],
                                       state="readonly", width=8)
        self.combo_lang.pack(side="left")
        self.combo_lang.bind("<<ComboboxSelected>>", lambda _e: self._set_language())
        Tooltip(self.combo_lang, "Язык интерфейса / Interface language")
        self.btn_codecs = self._outline_button(self.toprow, "Кодеки…", self._show_codecs,
                                               width=92, height=28)
        self.btn_codecs.master.pack(side="left", padx=(16, 0))
        Tooltip(self.btn_codecs, "Что за кодировщики есть и какие использует программа")
        self.btn_downloader = self._outline_button(
            self.toprow, "Скачать видео…", self._show_downloader, width=124, height=28)
        self.btn_downloader.master.pack(side="left", padx=(10, 0))
        Tooltip(self.btn_downloader,
                "Загрузчик видео: YouTube, Rutube, VK Video, Facebook. По умолчанию до 1080p")
        self.btn_help = self._outline_button(self.toprow, "Справка", self._show_help,
                                             width=92, height=28)
        self.btn_help.master.pack(side="left", padx=(10, 0))
        Tooltip(self.btn_help, "Как пользоваться программой")

        # «Выход» — второй строкой, под «Справкой»: сохраняет состояние и закрывает
        self.exitrow = tk.Frame(self.topbar, bg=BG_TOP)
        self.exitrow.pack(side="top", anchor="e", pady=(8, 0))
        self.btn_exit = self._outline_button(self.exitrow, "Выход", self._on_close,
                                             width=84, height=28)
        self.btn_exit.master.pack(side="right")
        Tooltip(self.btn_exit, "Сохранить настройки и закрыть программу")
        self.btn_reset = self._outline_button(self.exitrow, "Сброс", self._reset_all,
                                              width=84, height=28)
        self.btn_reset.master.pack(side="right", padx=(0, 8))
        Tooltip(self.btn_reset, "Вернуть все настройки к заводским")

        # системная информация и графики загрузки — вверху, слева от «Язык»
        self.sys_block = tk.Frame(self.root, bg=BG_TOP)
        self.sys_block.place(x=170, y=12)
        self.sys_label = tk.Label(self.sys_block, text="опрашиваю компьютер…",
                                  bg=BG_TOP, fg=MUTED, font=("Segoe UI", 8),
                                  anchor="w")
        self.sys_label.pack(side="top", anchor="w")
        Tooltip(self.sys_label, "Процессор, число потоков, объём памяти и видеокарта")
        self.sys_row = tk.Frame(self.sys_block, bg=BG_TOP)
        self.sys_row.pack(side="top", anchor="w", pady=(2, 0))
        self.cpu_load_label = tk.Label(self.sys_row, text="ЦП 0%", bg=BG_TOP,
                                       fg=ACCENT, font=("Segoe UI", 8), anchor="w")
        self.cpu_load_label.pack(side="left")
        Tooltip(self.cpu_load_label, "Загрузка процессора прямо сейчас")
        self.gpu_load_label = tk.Label(self.sys_row, text="ГП —", bg=BG_TOP,
                                       fg=BLUE, font=("Segoe UI", 8), anchor="w")
        self.gpu_load_label.pack(side="left", padx=(8, 0))
        Tooltip(self.gpu_load_label,
                "Загрузка видеокарты прямо сейчас (если доступна nvidia-smi)")
        self.sys_graph = tk.Canvas(self.sys_row, width=200, height=24, bg=PANEL2,
                                   highlightthickness=0)
        self.sys_graph.pack(side="left", padx=(10, 0))
        Tooltip(self.sys_graph,
                "График за последние ~2 минуты: оранжевый — процессор, "
                "синий — видеокарта (если доступна nvidia-smi).")
        self.busy_label = tk.Label(self.sys_row, text=i18n.translate("○ свободно"),
                                   bg=BG_TOP, fg=MUTED, font=("Segoe UI", 8))
        self.busy_label.pack(side="left", padx=(10, 0))
        self._sys_cpu_history: list[float] = []
        self._sys_gpu_history: list[float | None] = []
        self._preview_mask_busy = False

        # Вторая строка шапки: автоконвертер, вкладки, «Сброс», «Выход».
        # У вкладок свои очереди, настройки, предпросмотр и результаты.
        self.tabs_bar = tk.Frame(self.exitrow, bg=BG_TOP)
        self.tabs_bar.pack(side="right", padx=(0, 8))
        self.tab_buttons: dict[str, tk.Button] = {}
        for tab_mode, tab_title, tab_tip in (
                ("audio", "Аудио", "Вкладка «Аудио»: своя очередь, настройки и спектр"),
                ("video", "Видео", "Вкладка «Видео»: своя очередь, настройки и предпросмотр"),
                ("enhance", "Улучшение", "Вкладка «Улучшение»: ИИ-улучшайзер видео со шторкой до/после")):
            button = tk.Button(
                self.tabs_bar, text=tab_title,
                command=lambda m=tab_mode: self._on_tab_click(m),
                relief="flat", bd=0, padx=12, pady=4,
                bg=PANEL2, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                font=("Segoe UI", 9, "bold"), cursor="hand2",
                highlightthickness=0, takefocus=0,
            )
            button.pack(side="left", padx=(0, 4))
            self.tab_buttons[tab_mode] = button
            Tooltip(button, tab_tip)
        self.var_auto = tk.BooleanVar(value=bool(self._auto_pref))
        self.auto_toggle = Toggle(self.exitrow, "Автоконвертер", self.var_auto,
                                  width=44, height=24, font_size=9)
        for widget in (self.auto_toggle, self.auto_toggle.canvas,
                       self.auto_toggle.label):
            widget.configure(bg=BG_TOP)
        self.auto_toggle.pack(side="right", padx=(0, 8))
        auto_tip = ("Автоконвертер: включён — файлы с ярлыка превращаются сразу; "
                    "выключен — ярлыки убираются, а файлы открываются в обычном окне")
        Tooltip(self.auto_toggle.canvas, auto_tip)
        Tooltip(self.auto_toggle.label, auto_tip)
        self._update_tabs()

        # верх: слева широкая зона добавления, справа узкий список файлов
        top = tk.Frame(self.root, bg=BG_TOP)
        top.pack(fill="x", padx=18, pady=(88, 10))
        top.columnconfigure(0, weight=3)
        top.columnconfigure(1, weight=2, minsize=380)
        top.rowconfigure(0, weight=1)

        self.drop = tk.Canvas(top, height=124, bg=PANEL, highlightthickness=0,
                              cursor="hand2")
        self.drop.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.drop.bind("<Configure>", self._draw_drop)
        self.drop.bind("<Button-1>", lambda _e: self.choose_files())
        self.drop.drop_target_register(DND_FILES)
        self.drop.dnd_bind("<<Drop>>", self.on_drop)
        Tooltip(self.drop, "Перетащите файлы или папку прямо сюда; клик по рамке — "
                           "выбрать файлы в проводнике")

        # список файлов
        list_card = Card(top)
        list_card.grid(row=0, column=1, sticky="nsew")
        inner = tk.Frame(list_card, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=10, pady=8)
        # кнопка «Убрать из списка» — пакуется ДО таблицы, иначе уедет под неё
        list_buttons = tk.Frame(inner, bg=PANEL)
        list_buttons.pack(side="bottom", fill="x", pady=(6, 0))
        self.btn_remove = tk.Button(list_buttons, text="Убрать из списка", relief="flat",
                                    bd=0, bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                    activeforeground=TEXT, font=("Segoe UI", 8),
                                    padx=8, pady=2, cursor="hand2", state="disabled",
                                    command=self._remove_selected)
        self.btn_remove.pack(side="left")
        cols = ("name", "dur", "status")
        self.tree = ttk.Treeview(inner, columns=cols, show="headings", height=3)
        for col, text, width in (("name", "Файл", 230), ("dur", "Длина", 65),
                                 ("status", "Статус", 75)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="w")
        self.tree.pack(side="left", fill="x", expand=True)
        bar = ttk.Scrollbar(inner, orient="vertical", command=self.tree.yview)
        bar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._selected_file())
        self.tree.bind("<Delete>", lambda _e: self._remove_selected())
        Tooltip(self.tree, "Список файлов в очереди. Выберите файл и нажмите «Убрать "
                           "из списка» или клавишу Delete")
        Tooltip(self.btn_remove, "Убрать выбранный файл из списка — сам файл на диске "
                                 "остаётся нетронутым")

        # настройки: карточка на всё свободное место — внутри две панели
        opts_card = Card(self.root)
        # настройки тянутся на всё свободное место: графику достаётся больше
        opts_card.pack(fill="both", expand=True, padx=18, pady=(0, 8))
        # звук и видео — две панели в одной клетке; показываем одну
        board = tk.Frame(opts_card, bg=PANEL)
        board.pack(fill="both", expand=True, padx=14, pady=12)
        self.opts_board = board
        board.rowconfigure(0, weight=1)
        board.columnconfigure(0, weight=1)
        # каждая панель — свой модуль со своей рамкой: в режиме видео звуковые
        # виджеты не прячутся по одному, а просто не показываются
        self.build_audio_panel(board, FORMATS, STRENGTHS)
        self.build_video_panel(board)
        self.video_board.grid_remove()

        # последовательность обработки
        self.steps_card = Card(self.root)
        self.steps_frame = tk.Frame(self.steps_card, bg=PANEL)
        self.steps_frame.pack(fill="x", padx=12, pady=8)
        # В видео этапы показываются в свободном месте под настройками,
        # а не отдельной строкой над нижней панелью.
        self.video_steps_card = Card(self.video_board)
        self.video_steps_frame = tk.Frame(self.video_steps_card, bg=PANEL)
        self.video_steps_frame.pack(fill="x", padx=12, pady=8)
        self.video_steps_card.grid(row=1, column=0, columnspan=3,
                                   sticky="sew", padx=(0, 18), pady=(0, 8))
        self.video_steps_card.grid_remove()
        self.step_order: list[str] = []
        self.step_labels: dict[str, tk.Label] = {}
        self.steps_card.pack_forget()

        # нижняя панель: кнопки и прогресс одной высоты
        bottom_card = Card(self.root)
        self.bottom_card = bottom_card
        # Кнопка и полоса прогресса не должны менять высоту, когда добавляется
        # файл и вырастает строка плана.
        bottom_card.pack_propagate(False)
        bottom_card.configure(height=72)
        bottom_card.pack(fill="x", padx=18, pady=(0, 8))
        bottom = tk.Frame(bottom_card, bg=PANEL)
        bottom.pack(fill="x", padx=12, pady=12)
        go_width = tkfont.Font(family="Segoe UI", size=12, weight="bold").measure(
            "Сделай красиво") + 48
        go_holder = tk.Frame(bottom, bg=PANEL, height=46, width=go_width)
        go_holder.pack(side="left")
        go_holder.pack_propagate(False)
        self.btn_go = tk.Button(go_holder, text="Сделай красиво", command=self._on_go,
                                bg=ACCENT, fg="#ffffff", activebackground=ACCENT_HOVER,
                                activeforeground="#ffffff", relief="flat", bd=0,
                                font=("Segoe UI", 12, "bold"), padx=24, pady=0,
                                cursor="hand2")
        self.btn_go.pack(fill="both", expand=True)
        Tooltip(self.btn_go, "Начать обработку; пока идёт работа — красная кнопка «Остановить»")
        open_width = tkfont.Font(family="Segoe UI", size=11).measure("Открыть папку") + 32
        open_holder = tk.Frame(bottom, bg=PANEL, height=46, width=open_width)
        open_holder.pack(side="left", padx=(10, 0))
        open_holder.pack_propagate(False)
        self.btn_open = tk.Button(open_holder, text="Открыть папку", command=self.open_folder,
                                  bg=PANEL2, fg=TEXT, activebackground=BORDER,
                                  activeforeground=TEXT, relief="flat", bd=0,
                                  font=("Segoe UI", 11), padx=16, pady=0,
                                  cursor="hand2")
        self.btn_open.pack(fill="both", expand=True)
        self.btn_open.configure(state="disabled")
        Tooltip(self.btn_open, "Показать папку, куда легли готовые файлы")
        self.progress = ProgressBar(bottom, height=46)
        self.progress.pack(side="left", fill="x", expand=True, padx=(14, 0))
        Tooltip(self.progress, "Общий прогресс обработки в процентах")
        handoff_width = tkfont.Font(family="Segoe UI", size=11).measure(
            "В «Улучшение» →") + 32
        self._handoff_holder = tk.Frame(bottom, bg=PANEL, height=46,
                                       width=handoff_width)
        self._handoff_holder.pack_propagate(False)
        self.btn_handoff_enhance = tk.Button(
            self._handoff_holder, text="В «Улучшение» →",
            command=self._handoff_selected_to_enhance,
            bg=PANEL2, fg=TEXT, activebackground=BORDER,
            activeforeground=TEXT, relief="flat", bd=0,
            font=("Segoe UI", 11), padx=14, pady=0, cursor="hand2")
        self.btn_handoff_enhance.pack(fill="both", expand=True)
        self.btn_handoff_enhance.configure(state="disabled")
        Tooltip(self.btn_handoff_enhance,
                "Передать выбранный файл или готовый результат в «Улучшение» "
                "(Ctrl+Shift+E)")

        self.status = tk.Label(self.root, text="Перетащите файл в окно или нажмите на рамку",
                               bg=BG_BOTTOM, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.status.pack(fill="x", padx=20, pady=(0, 4))

        self.log = tk.Text(self.root, height=2, bg=PANEL, fg=MUTED, bd=0, relief="flat",
                           font=("Consolas", 9), state="disabled", wrap="word")
        self.log.pack(fill="x", padx=18, pady=(0, 8))
        Tooltip(self.log, "Журнал: что сделано, что пропущено и почему")
        # Третья вкладка — самостоятельная страница поверх рабочего места.
        # Создаём её последней, чтобы она была выше остальных виджетов и не
        # вмешивалась в очереди «Аудио» и «Видео».
        self.enhance_page = EnhancerPage(self)

    def _outline_button(self, parent: tk.Misc, text: str, command,
                        width: int | None = None,
                        height: int | None = None) -> tk.Button:
        """Кнопка с рамкой в 1 px — как в TransFormator."""
        holder = tk.Frame(parent, bg=BORDER, padx=1, pady=1)
        if width is not None:
            holder.configure(width=width)
        if height is not None:
            holder.configure(height=height)
        if width is not None or height is not None:
            holder.pack_propagate(False)
        button = tk.Button(holder, text=text, command=command, relief="flat", bd=0,
                           bg=BG_TOP, fg=TEXT, activebackground=PANEL2,
                           activeforeground=TEXT, font=("Segoe UI", 9),
                           padx=18, pady=4, cursor="hand2", highlightthickness=0)
        button.pack(fill="both", expand=True)
        return button

    def _canon(self, value: str) -> str:
        """Английское название обратно в русское — для внутренних ключей."""
        if value in EN_BACK:
            return EN_BACK[value]
        for russian, english in i18n.TABLE.items():
            if english == value:
                return russian
        return value

    def _translate(self, widget, table: dict) -> None:
        if self.lang == "en":
            table = {**i18n.TABLE, **table}
        try:
            if isinstance(widget, (tk.Tk, tk.Toplevel)):
                title = widget.title()
                if title in table:
                    widget.title(table[title])
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            try:
                if isinstance(child, (tk.Label, tk.Button, tk.Radiobutton,
                                      ttk.Label, ttk.Radiobutton)):
                    text = child.cget("text")
                    if text in table:
                        child.configure(text=table[text])
                    elif ":" in text:
                        head, tail = text.split(":", 1)
                        if head in table:
                            child.configure(text=f"{table[head]}:{tail}")
                if isinstance(child, ttk.Combobox):
                    values = [table.get(v, v) for v in child.cget("values")]
                    child.configure(values=values)
                    current = child.get()
                    if current in table:
                        child.set(table[current])
                elif isinstance(child, (tk.Entry, tk.Spinbox)):
                    current = child.get()
                    if current in table:
                        variable = str(child.cget("textvariable") or "")
                        if variable:
                            # setvar обновляет и выключенное поле: delete/insert
                            # на disabled-виджете Tk не применяет.
                            child.setvar(variable, table[current])
                        else:
                            state = str(child.cget("state"))
                            if state == "disabled":
                                child.configure(state="normal")
                            child.delete(0, "end")
                            child.insert(0, table[current])
                            if state == "disabled":
                                child.configure(state="disabled")
            except tk.TclError:
                pass
            self._translate(child, table)

    def _set_language(self) -> None:
        english = self.var_lang.get() == "English"
        self.lang = "en" if english else "ru"
        i18n.set_language(self.lang)
        table = EN if english else EN_BACK
        self._translate(self.root, table)
        self._retranslate_fixed()
        for dialog in self.root.winfo_children():
            if isinstance(dialog, tk.Toplevel):
                method = getattr(dialog, "retranslate", None)
                if callable(method):
                    try:
                        method()
                    except tk.TclError:
                        pass
        for name in ("video_info_win", "audio_info_win"):
            wrapper = getattr(self, name, None)
            method = getattr(wrapper, "retranslate", None)
            if callable(method):
                try:
                    method()
                except tk.TclError:
                    pass
        self._retranslate_tree_statuses()
        self._update_mask_mode_ui()
        self._update_video_plan()
        if getattr(self, "mode", "") == "audio" and hasattr(self, "_redraw_analysis"):
            self._redraw_analysis()
        if hasattr(self, "_draw_preview"):
            self._draw_preview()
        if hasattr(self, "enhance_page"):
            self.enhance_page.retranslate()
        if hasattr(self, "btn_go") and not self.busy:
            self.btn_go.configure(text=i18n.translate("Сделай красиво"))

    def _retranslate_tree_statuses(self) -> None:
        """Статусы очереди хранятся по-русски, а показываются на языке окна."""
        if not hasattr(self, "tree"):
            return
        for path, row in getattr(self, "_rows", {}).items():
            try:
                if self.tree.exists(str(path)):
                    self.tree.set(str(path), "status", i18n.translate(row[2]))
            except tk.TclError:
                pass

    def _retranslate_fixed(self) -> None:
        """Заголовки таблицы, холст, sysinfo и индикатор работы переводятся отдельно."""
        for column, title in (("name", "Файл"), ("dur", "Длина"), ("status", "Статус")):
            try:
                self.tree.heading(column, text=i18n.translate(title))
            except tk.TclError:
                pass
        self._draw_background()
        self._draw_drop()
        self._tick_sysinfo()
        self._refresh_work_indicator()
        self._update_tabs()

    def _place_centered(self, win: tk.Toplevel, width: int, height: int) -> None:
        """Поставить окно по центру главного."""
        self.root.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        win.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")

    def _dialog(self, title: str, width: int = 620, height: int = 560, *,
                resizable: bool = False, modal: bool = True, on_close=None):
        """Окно в стиле программы: тёмный фон, рамка, кнопка «Закрыть».

        Возвращает (окно, тело, низ) — свои кнопки кладутся в низ.
        """
        win = tk.Toplevel(self.root)
        win.title(title)
        win.configure(bg=PANEL)
        win.transient(self.root)
        win.resizable(resizable, resizable)
        self._place_centered(win, width, height)
        if modal:
            win.grab_set()
        body, footer = self._dialog_shell(win, title, on_close)
        self._translate_later(win)
        return win, body, footer

    def _translate_later(self, win: tk.Misc) -> None:
        """Перевести уже построенное окно, открытое сразу на английском."""
        def apply() -> None:
            try:
                if win.winfo_exists():
                    self._translate(win, EN if self.lang == "en" else EN_BACK)
            except tk.TclError:
                pass
        try:
            win.after_idle(apply)
        except tk.TclError:
            pass

    def _dialog_shell(self, win: tk.Toplevel, title: str, on_close=None):
        """Заголовок, рамка и низ с кнопкой «Закрыть» внутри готового окна."""
        tk.Label(win, text=title, bg=PANEL, fg=ACCENT,
                 font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=18, pady=(14, 6))
        tk.Frame(win, bg=BORDER, height=1).pack(fill="x", padx=18)
        footer = tk.Frame(win, bg=PANEL)
        footer.pack(side="bottom", fill="x", padx=18, pady=(0, 14))
        body = tk.Frame(win, bg=PANEL)
        body.pack(fill="both", expand=True, padx=18, pady=10)

        def close() -> None:
            if on_close is not None:
                on_close()
            else:
                win.destroy()

        close_holder = self._outline_button(footer, i18n.translate("Закрыть"), close)
        close_holder.master.pack(side="right")
        win.bind("<Escape>", lambda _e: close())
        win.protocol("WM_DELETE_WINDOW", close)
        self._translate_later(win)
        return body, footer

    def _show_codecs(self) -> None:
        """Окно «Кодеки» — как в TransFormator."""
        win = getattr(self, "codecs_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return
        self.codecs_win = CodecsWindow(self)

    def _show_help(self) -> None:
        """Окно «Справка» — как в TransFormator."""
        win = getattr(self, "help_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return
        self.help_win = HelpWindow(self)

    def _show_free_models(self) -> None:
        """Бесплатные открытые модели ИИ: загрузка в «Кодеки → Бесплатные модели ИИ…»."""
        win = getattr(self, "free_models_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        from free_models_ui import FreeModelsDialog
        self.free_models_win = FreeModelsDialog(self)

    def _show_downloader(self) -> None:
        """Окно загрузчика YouTube / Rutube / VK Video / Facebook."""
        win = getattr(self, "downloader_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        from downloader_ui import DownloaderWindow
        self.downloader_win = DownloaderWindow(self)

    def _show_video_info(self) -> None:
        """Окно «О видео…»: метаданные, битрейт и GOP выбранного файла."""
        src = self._current_video_file()
        if src is None:
            messagebox.showinfo(
                TITLE, i18n.translate("Сначала выберите видеофайл."))
            return
        win = getattr(self, "video_info_win", None)
        if win is not None:
            try:
                exists = win.win.winfo_exists()
            except tk.TclError:
                exists = False
            if exists and win.path == src:
                win.win.lift()
                win.win.focus_force()
                return
            if exists:
                win.close()
        try:
            self.video_info_win = VideoInfoWindow(self, src)
        except Exception as exc:                       # noqa: BLE001
            messagebox.showerror(
                TITLE, i18n.translate("Не удалось прочитать метаданные: ")
                + str(exc))

    def _show_audio_info(self) -> None:
        """Окно «Подробнее…»: метаданные и анализ выбранного звука."""
        src = self._selected_path()
        if src is None or core.kind_of(src) != "audio":
            messagebox.showinfo(
                TITLE, i18n.translate("Сначала перетащите звуковой файл в окно."))
            return
        win = getattr(self, "audio_info_win", None)
        if win is not None:
            try:
                exists = win.win.winfo_exists()
            except tk.TclError:
                exists = False
            if exists and win.path == src:
                win.win.lift()
                win.win.focus_force()
                return
            if exists:
                win.close()
        chart = (getattr(self, "charts", {}) or {}).get("orig")
        analysis = chart[1] if chart and chart[0] == src else None
        try:
            self.audio_info_win = AudioInfoWindow(self, src, analysis=analysis)
        except Exception as exc:                       # noqa: BLE001
            messagebox.showerror(
                TITLE, i18n.translate("Не удалось прочитать метаданные: ")
                + str(exc))

    def _draw_background(self, _event=None) -> None:
        c = self.bg
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10 or h < 10:
            return
        top = tuple(int(BG_TOP[i:i + 2], 16) for i in (1, 3, 5))
        bottom = tuple(int(BG_BOTTOM[i:i + 2], 16) for i in (1, 3, 5))
        for y in range(h):
            t = y / max(1, h - 1)
            color = "#%02x%02x%02x" % tuple(
                int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            c.create_line(0, y, w, y, fill=color)
        c.create_text(20, 34, text=i18n.translate(TITLE), anchor="w", fill=TEXT,
                      font=("Segoe UI", 22, "bold"))
        c.create_text(
            20, 68,
            text=i18n.translate(
                "Программа для конвертации звука и видео. А также подготовки хромакея"),
            anchor="w", fill=MUTED, font=("Segoe UI", 9))

    def _draw_drop(self, _event=None) -> None:
        c = self.drop
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        c.create_rectangle(2, 2, w - 2, h - 2, outline=BORDER, dash=(6, 4), width=2)
        c.create_text(w / 2, h / 2 - 10,
                      text=i18n.translate("Перетащите сюда ваши видео или звуковые файлы — "
                                          "или папку с ними"),
                      fill=TEXT, font=("Segoe UI", 12))
        c.create_text(w / 2, h / 2 + 12,
                      text=i18n.translate("Звук: WAV, FLAC, MP3, M4A, OGG · "
                                          "видео: MP4, MOV, QT, MTS, MKV"),
                      fill=MUTED, font=("Segoe UI", 9))

    def _update_audio_info_button(self) -> None:
        """Кнопка «Подробнее…» доступна только для выбранного звукового файла."""
        if getattr(self, "btn_audio_info", None) is None:
            return
        path = self._selected_path()
        available = (bool(getattr(self, "ready", False)) and path is not None
                     and core.kind_of(path) == "audio")
        self.btn_audio_info.configure(state="normal" if available else "disabled")

    def _set_ready(self, ready: bool) -> None:
        """Пока файлов нет — работает только зона перетаскивания, остальное приглушено."""
        self.ready = ready
        if getattr(self, "btn_video_info", None) is not None and not ready:
            self.btn_video_info.configure(state="disabled")
        if getattr(self, "btn_audio_info", None) is not None:
            if ready:
                self._update_audio_info_button()
            else:
                self.btn_audio_info.configure(state="disabled")
        for radio in getattr(self, "video_radios", []):
            radio.configure(state="normal" if ready else "disabled")
        for widget in (getattr(self, "combo_encoder", None),
                       getattr(self, "combo_resolution", None),
                       getattr(self, "combo_venhance", None)):
            if widget is not None:
                widget.configure(state="readonly" if ready else "disabled")
        if getattr(self, "combo_vformat", None) is not None:
            if ready:
                self._on_video_preset()
            else:
                self.combo_vformat.configure(state="disabled")
                if getattr(self, "audio_box", None) is not None:
                    self.audio_box.pack_forget()
        self._sync_video_encoding_controls()
        if getattr(self, "toggle_chroma", None) is not None:
            self.toggle_chroma.set_enabled(ready)
        if ready:
            self._apply_mask_locks()
        else:
            for toggle in (getattr(self, "toggle_dmask", None),
                           getattr(self, "toggle_smask", None)):
                if toggle is not None:
                    toggle.set_enabled(False)
            if getattr(self, "btn_mask", None) is not None:
                self.btn_mask.configure(state="disabled", fg=MUTED)
            for slider in getattr(self, "mask_sliders", {}).values():
                slider.set_enabled(False)
        for slider in getattr(self, "slider_widgets", {}).values():
            slider.set_enabled(ready)
        for spin in getattr(self, "slider_spins", {}).values():
            spin.configure(state="normal" if ready else "disabled")
        if not ready and hasattr(self, "preview_seek"):
            self.preview_seek.set_enabled(False)
        for toggle in getattr(self, "toggles", []):
            toggle.set_enabled(ready)
        for widget in (getattr(self, "combo_eqpreset", None), getattr(self, "combo_format", None)):
            if widget is not None:
                widget.configure(state="readonly" if ready else "disabled")
        for widget in (getattr(self, "toggle_peaknorm", None),
                       getattr(self, "slider_volume", None),
                       getattr(self, "slider_deess", None),
                       getattr(self, "btn_eq_reset", None)):
            if widget is not None:
                widget.set_enabled(ready) if hasattr(widget, "set_enabled") else \
                    widget.configure(state="normal" if ready else "disabled")
        for widget in (getattr(self, "btn_play_before", None),
                       getattr(self, "btn_play_after", None)):
            if widget is not None:
                widget.configure(state="normal" if ready else "disabled")
        for radio in getattr(self, "strength_radios", []):
            radio.configure(state="normal" if ready else "disabled")
        self.btn_go.configure(state="normal" if ready else "disabled")
        self.btn_go.configure(bg=ACCENT if ready else "#54402a",
                              activebackground=ACCENT_HOVER if ready else "#54402a",
                              disabledforeground="#ffffff")
        self.eq.set_enabled(ready)
        self.eq_hint.configure(text="" if ready else "")
        if ready:
            self.drop.configure(cursor="hand2")
            if self.charts.get("orig"):
                self._draw_chart()
        else:
            self._draw_chart()

    # ---------- файлы ----------
    def _tab_label(self, mode: str) -> str:
        if getattr(self, "lang", "ru") == "en":
            return {"audio": "Audio", "video": "Video", "enhance": "Enhance"}.get(mode, mode)
        return {"audio": "Аудио", "video": "Видео", "enhance": "Улучшение"}.get(mode, mode)

    def _update_tabs(self) -> None:
        """Показать активную вкладку и число файлов в очередях."""
        buttons = getattr(self, "tab_buttons", None)
        if not buttons:
            return
        busy = bool(getattr(self, "busy", False))
        active_mode = getattr(self, "mode", "audio")
        for mode, button in buttons.items():
            count = len(self.files_by_mode.get(mode, []))
            title = self._tab_label(mode)
            text = f"{title}  {count}" if count else title
            active = mode == active_mode
            button.configure(
                text=text,
                bg=ACCENT if active else PANEL2,
                fg="#16181c" if active else TEXT,
                activebackground=ACCENT_HOVER if active else BORDER,
                activeforeground="#16181c" if active else TEXT,
                disabledforeground="#16181c" if active else DIM,
                font=("Segoe UI", 9, "bold" if active else "normal"),
                state="disabled" if busy else "normal",
                cursor="arrow" if busy else "hand2",
            )
        self._sync_handoff_controls()

    def _on_tab_click(self, mode: str) -> None:
        """Ручное переключение вкладки; во время обработки оно заблокировано."""
        if mode not in ("audio", "video", "enhance"):
            return
        if getattr(self, "busy", False):
            self.status.configure(text=i18n.translate("Идёт работа — вкладки пока недоступны"))
            return
        if mode == getattr(self, "mode", None):
            self._update_tabs()
            return
        self._set_mode(mode)

    def _refresh_queue_view(self, mode: str) -> None:
        """Перерисовать общий список под очередь выбранной вкладки."""
        if not hasattr(self, "tree"):
            return
        self._tree_rebuilding = True
        try:
            self.tree.delete(*self.tree.get_children())
            for path in self.files_by_mode.get(mode, []):
                meta = self._rows.get(path) or (path.name, "", "готов")
                meta = (meta[0], meta[1], i18n.translate(meta[2]))
                try:
                    self.tree.insert("", "end", iid=str(path), values=meta)
                except tk.TclError:
                    pass
            selected = self._selected_by_mode.get(mode)
            if selected in self.files_by_mode.get(mode, []):
                iid = str(selected)
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
        finally:
            self._tree_rebuilding = False

    def _set_mode(self, mode: str, *, force: bool = False) -> None:
        """Открыть вкладку «Аудио», «Видео» или «Улучшение»."""
        if mode not in ("audio", "video", "enhance"):
            return
        if getattr(self, "busy", False) and getattr(self, "mode", mode) != mode:
            return
        if getattr(self, "mode", None) == mode and not force:
            self._update_tabs()
            return
        previous = getattr(self, "mode", None)
        if previous == "video" and mode != "video":
            self._stop_preview_playback(refresh=False)
        elif previous == "audio" and mode != "audio" and hasattr(self, "player"):
            self._stop_play()
        self.mode = mode
        if mode == "enhance":
            # Улучшайзер — отдельная страница: у неё своя картинка, позиция и
            # прогресс. Прячем рабочие места звука/видео, шапка остаётся общей.
            self.audio_board.grid_remove()
            self.video_board.grid_remove()
            self.enhance_page.show()
            self.files = self.files_by_mode[mode]
            self._update_tabs()
            self._sync_handoff_controls()
            return
        if hasattr(self, "enhance_page"):
            self.enhance_page.hide()
        if mode == "video":
            self.audio_board.grid_remove()
            self.video_board.grid()
        else:
            self.video_board.grid_remove()
            self.audio_board.grid()
        self.files = self.files_by_mode[mode]
        self._refresh_queue_view(mode)
        self._set_ready(bool(self.files))
        self._update_tabs()
        self._sync_handoff_controls()
        if mode == "video":
            self._update_video_plan()
        else:
            self._update_audio_info_button()
            self._redraw_analysis()
            chosen = self._selected_by_mode.get("audio")
            if (chosen in self.files and not getattr(self, "analysing", False)
                    and not getattr(self, "busy", False)):
                orig = self.charts.get("orig")
                if not (orig and orig[0] == chosen):
                    self._start_analysis(chosen)
        if not getattr(self, "busy", False):
            if self.files:
                self.status.configure(
                    text=i18n.translate(f"Файлов в очереди: {len(self.files)}"))
            else:
                self.status.configure(
                    text=i18n.translate("Список пуст — перетащите файл или нажмите на рамку"))

    def _sync_handoff_controls(self) -> None:
        """Кнопка «В Улучшение» видна только на вкладке видео и по выбору."""
        holder = getattr(self, "_handoff_holder", None)
        button = getattr(self, "btn_handoff_enhance", None)
        if holder is None or button is None or not hasattr(self, "progress"):
            return
        mode = getattr(self, "mode", "audio")
        if mode == "video":
            if not holder.winfo_manager():
                holder.pack(side="left", padx=(10, 0), before=self.progress)
            path = self._selected_path()
            available = (not getattr(self, "busy", False)
                         and path is not None
                         and core.kind_of(path) == "video")
            button.configure(state="normal" if available else "disabled")
        elif holder.winfo_manager():
            holder.pack_forget()

    def handoff_video(self, path: Path, target: str) -> bool:
        """Передать видео между вкладками без копирования файла на диск.

        Для готового результата он становится новым исходником: путь
        исключается из множества результатов, чтобы его можно было снова
        обработать в целевой вкладке. Исходный файл и старые результаты
        остаются на месте — это безопасная передача, а не удаление.
        """
        if target not in ("video", "enhance"):
            raise RuntimeError(i18n.translate("Неизвестная вкладка для передачи видео."))
        if (getattr(self, "busy", False)
                or getattr(self.enhance_page, "busy_kind", None)
                or getattr(self.enhance_page, "batch_running", False)):
            raise RuntimeError(i18n.translate(
                "Идёт работа — дождитесь её окончания."))
        path = Path(path)
        if not path.is_file():
            raise RuntimeError(i18n.translate("Файл не найден: ") + str(path))
        if core.kind_of(path) != "video":
            raise RuntimeError(i18n.translate("Это не видеофайл."))

        if target == "enhance":
            if not self.enhance_page.load_source(path, report_error=False):
                raise RuntimeError(i18n.translate("Идёт работа — дождитесь её окончания."))
            self.root.deiconify()
            self._set_mode("enhance", force=True)
            self.root.lift()
            self.log_line(i18n.translate("Передано в «Улучшение»: ") + path.name)
            self._sync_handoff_controls()
            return True

        try:
            info = vcore.probe_video(path)
            duration = float(info.get("duration") or 0.0)
            if duration <= 0 or not info.get("vcodec") or not info.get("width") or not info.get("height"):
                raise ValueError(i18n.translate("Нет читаемого видеопотока"))
        except Exception as exc:                       # noqa: BLE001
            raise RuntimeError(
                i18n.translate("Не удалось прочитать видео: ") + str(exc)) from exc
        self.root.deiconify()
        # Переданный результат снова становится исходником, а не готовым файлом.
        self.results.discard(path)
        self._result_sources.pop(path, None)
        bucket = self.files_by_mode.setdefault("video", [])
        if path not in bucket:
            bucket.append(path)
        self._rows[path] = (path.name, human_duration(duration), "готов")
        self._selected_by_mode["video"] = path
        self._set_mode("video", force=True)
        try:
            self.tree.selection_set(str(path))
            self.tree.focus(str(path))
            self.tree.see(str(path))
        except tk.TclError:
            pass
        self._selected_file()
        self.log_line(i18n.translate("Передано в «Видео»: ") + path.name)
        self._sync_handoff_controls()
        self.root.lift()
        return True

    def _handoff_selected_to_enhance(self) -> None:
        if getattr(self, "mode", "") != "video":
            return
        path = self._selected_path()
        if path is None or core.kind_of(path) != "video":
            messagebox.showinfo(
                TITLE, i18n.translate("Сначала выберите видео в списке."))
            return
        try:
            self.handoff_video(path, "enhance")
        except Exception as exc:                       # noqa: BLE001
            messagebox.showinfo(TITLE, _short_error(exc))

    def _on_handoff_hotkey(self, event):
        """Ctrl+Shift+E — в Улучшение, Ctrl+Shift+V — в Видео."""
        if getattr(self, "_background", False):
            return None
        if not (event.state & 0x4) or not (event.state & 0x1):
            return None
        focus = self.root.focus_get()
        if focus is not None and isinstance(
                focus, (tk.Entry, tk.Text, tk.Spinbox, ttk.Entry,
                        ttk.Combobox)):
            return None
        keysym = (getattr(event, "keysym", "") or "").lower()
        if keysym in ("e", "cyrillic_u") and self.mode == "video":
            self._handoff_selected_to_enhance()
            return "break"
        if keysym in ("v", "cyrillic_em") and self.mode == "enhance":
            self.enhance_page.to_video()
            return "break"
        return None

    def _on_video_preset(self) -> None:
        preset = self.var_vpreset.get()
        if preset == "telegram":
            self.var_resolution.set("720p")
        elif preset in ("hosting", "mp4"):
            self.var_resolution.set(i18n.translate("Как в исходнике"))
        convert = preset == "convert"
        self.combo_vformat.configure(state="readonly" if convert else "disabled")
        if getattr(self, "combo_scan", None) is not None:
            self.combo_scan.configure(
                state="readonly" if preset not in ("mp4", "audio") else "disabled")
        if preset not in ("custom", "convert"):
            self.var_vbitrate.set(i18n.translate("Авто (исходник)"))
        if getattr(self, "audio_box", None) is not None:
            if preset == "audio" and getattr(self, "ready", False):
                if not self.audio_box.winfo_ismapped():
                    self.audio_box.pack(anchor="w", fill="x", pady=(8, 0),
                                        before=getattr(self, "size_row", None))
                self._on_audio_format()
            else:
                self.audio_box.pack_forget()
        self._sync_video_encoding_controls()
        self._update_video_plan()

    def _on_audio_format(self) -> None:
        """Показать/скрыть несовместимые поля при выборе формата звука."""
        if not hasattr(self, "var_audio_format"):
            return
        label = self.var_audio_format.get()
        spec = vcore.AUDIO_FORMATS.get(label) or vcore.AUDIO_FORMATS[
            vcore.AUDIO_DEFAULT_FORMAT]
        lossless_labels = {"Без сжатия", "Lossless"}
        current = str(self.var_audio_bitrate.get())
        if not spec.get("lossy"):
            if current not in lossless_labels:
                self._audio_bitrate_backup = current
            self.var_audio_bitrate.set(i18n.translate("Без сжатия"))
            self.combo_audio_bitrate.configure(state="disabled")
        else:
            if current in lossless_labels:
                self.var_audio_bitrate.set(
                    getattr(self, "_audio_bitrate_backup", vcore.AUDIO_DEFAULT_BITRATE))
            self.combo_audio_bitrate.configure(state="readonly")
        rates = spec.get("rates") or vcore.AUDIO_RATES
        values = [str(value) for value in rates]
        self.combo_audio_rate.configure(values=values)
        if str(self.var_audio_rate.get()) not in values:
            self.var_audio_rate.set(
                "44100" if "44100" in values
                else "48000" if "48000" in values else values[-1])
        self._update_video_plan()

    def _source_bitrate(self) -> int:
        info = getattr(self, "_video_info", None) or {}
        return int(info.get("bitrate") or 0)

    def _manual_bitrate(self) -> int | None:
        return vcore.manual_bitrate(self._canon(self.var_vbitrate.get()))

    def _video_target_size(self, preset: str | None = None) -> float:
        """Цель по размеру для выбранного режима; 0 — размера нет."""
        preset = preset or self.var_vpreset.get()
        if preset == "custom":
            raw = str(self.var_vsize.get()).strip().replace(",", ".")
            try:
                value = float(raw)
            except ValueError:
                return float(self._vsize_last or 1000)
            return value if value > 0 else float(self._vsize_last or 1000)
        if preset in vcore.TARGETS_MB:
            return float(vcore.TARGETS_MB[preset])
        return 0.0

    def _sync_video_encoding_controls(self) -> None:
        """Размер и битрейт взаимоисключающие; лишний параметр показывает «Авто»."""
        if not hasattr(self, "spin_vsize"):
            return
        ready = bool(getattr(self, "ready", False))
        preset = self.var_vpreset.get()
        manual_capable = preset in ("custom", "convert")
        manual = self._manual_bitrate() if manual_capable else None
        if not manual_capable and self._manual_bitrate() is not None:
            self.var_vbitrate.set(i18n.translate("Авто (исходник)"))
        if manual:
            raw_size = str(self.var_vsize.get()).strip().replace(",", ".")
            if raw_size.replace(".", "", 1).isdigit() and float(raw_size) > 0:
                self._vsize_last = raw_size
            self.var_vsize_view.set(i18n.translate("Авто"))
            size_state = "disabled"
        elif preset == "custom":
            self.var_vsize_view.set(str(self.var_vsize.get()).strip())
            size_state = "normal" if ready else "disabled"
        elif preset in vcore.TARGETS_MB:
            self.var_vsize_view.set(f"{vcore.TARGETS_MB[preset]:g}")
            size_state = "disabled"
        else:
            self.var_vsize_view.set(i18n.translate("Авто"))
            size_state = "disabled"
        self.spin_vsize.configure(state=size_state)
        widget_state = "normal" if ready and manual_capable else "disabled"
        for widget in (self.entry_vbitrate, self.btn_br_minus, self.btn_br_plus):
            widget.configure(state=widget_state)
        target = 0.0 if manual else self._video_target_size(preset)
        passes_state = "normal" if ready and target > 0 else "disabled"
        for radio in getattr(self, "radio_vpasses", ()):
            radio.configure(state=passes_state)
        if manual or target <= 0:
            self.var_vpasses.set("1")
        else:
            preferred = self._vpasses_last if self._vpasses_last in ("1", "2") else "1"
            self.var_vpasses.set(preferred)
        # Частота кадров и способ работают, когда файл выбран и это не «звук».
        fps_ready = ready and preset != "audio"
        fps_label = self._canon(self.var_fps.get())
        if getattr(self, "combo_fps", None) is not None:
            self.combo_fps.configure(state="readonly" if fps_ready else "disabled")
        custom_fps = fps_label == vcore.FPS_CUSTOM
        entry = getattr(self, "entry_fps_custom", None)
        if entry is not None:
            if fps_ready and custom_fps:
                if not entry.winfo_manager():
                    entry.pack(side="left", padx=(4, 0), ipady=2)
                entry.configure(state="normal")
            else:
                if entry.winfo_manager():
                    entry.pack_forget()
                entry.configure(state="disabled")
        method_ready = fps_ready and fps_label not in ("", vcore.FPS_SOURCE)
        for radio in getattr(self, "radio_fps_methods", ()):
            radio.configure(state="normal" if method_ready else "disabled")

    def _on_vsize_changed(self) -> None:
        raw = self._canon(str(self.var_vsize_view.get())).strip().replace(",", ".")
        if raw.replace(".", "", 1).isdigit():
            try:
                value = float(raw)
            except ValueError:
                value = 0.0
            if value > 0:
                self.var_vsize.set(raw)
                self._vsize_last = raw
        self._update_video_plan(sync_controls=False)

    def _finish_vsize_edit(self) -> None:
        self._sync_video_encoding_controls()
        self._update_video_plan(sync_controls=False)

    def _on_vbitrate_changed(self) -> None:
        self._update_video_plan()

    def _finish_vbitrate_edit(self) -> None:
        if self.var_vpreset.get() in ("custom", "convert") and self._manual_bitrate() is None:
            self.var_vbitrate.set(i18n.translate("Авто (исходник)"))
        self._update_video_plan()

    def _on_vpasses_changed(self) -> None:
        value = str(self.var_vpasses.get())
        if value in ("1", "2"):
            self._vpasses_last = value
        self._update_video_plan()

    def _on_fps_changed(self) -> None:
        self._update_video_plan()

    def _on_fps_entry_changed(self) -> None:
        self._update_video_plan(sync_controls=False)

    def _step_bitrate(self, direction: str) -> None:
        """Счётчик битрейта: сначала «Авто (исходник)», первое нажатие — битрейт файла."""
        text = str(self.var_vbitrate.get()).strip().replace(",", ".")
        if not text.replace(".", "", 1).isdigit():
            base = self._source_bitrate() or 5000
            base = max(500, int(round(base / 500.0) * 500))
            self.var_vbitrate.set(str(base - 500 if direction == "down" else base))
        else:
            value = int(float(text)) + (500 if direction == "up" else -500)
            if value < 350:
                self.var_vbitrate.set(i18n.translate("Авто (исходник)"))
            else:
                self.var_vbitrate.set(str(min(45000, value)))
        self._update_video_plan()

    def _apply_enhance_preset(self) -> None:
        name = self._canon(self.var_venhance.get())
        if name == "Свои настройки":
            return
        preset = self.presets.get(name, {})
        for key, slider in self.slider_widgets.items():
            slider.set(int(preset.get(key, 0)))
            self._on_slider(key, refresh=False)
        self._update_video_plan()

    def _preset_path(self) -> Path:
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
        return base / "krasivo-presets.json"

    def _load_presets(self) -> None:
        try:
            data = json.loads(self._preset_path().read_text("utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for name, params in data.items():
                if isinstance(params, dict):
                    self.presets[name] = {key: int(params.get(key, 0))
                                          for key in vcore.ENHANCE_PARAMS}

    def _save_current_preset(self) -> None:
        name = simpledialog.askstring("Свой пресет", "Название пресета:",
                                      parent=self.root)
        if not name or not name.strip():
            return
        name = name.strip()
        self.presets[name] = {key: int(slider.get())
                              for key, slider in self.slider_widgets.items()}
        custom = {key: value for key, value in self.presets.items()
                  if key not in vcore.ENHANCE_PRESETS}
        try:
            self._preset_path().write_text(
                json.dumps(custom, ensure_ascii=False, indent=2), "utf-8")
        except OSError as exc:
            self.log_line(f"Не удалось сохранить пресет: {exc}")
        self.combo_venhance.configure(values=list(self.presets) + ["Свои настройки"])
        self.var_venhance.set(name)
        self.log_line(f"Пресет «{name}» сохранён")

    def _on_slider(self, key: str, refresh: bool = True) -> None:
        value = int(self.slider_widgets[key].get())
        title = vcore.ENHANCE_NAMES[vcore.ENHANCE_PARAMS.index(key)]
        self.slider_labels[key].configure(
            text=f"{i18n.translate(title)}:",
            fg=TEXT if value else MUTED)
        if key in getattr(self, "slider_vars", {}):
            self.slider_vars[key].set(str(value))
        if refresh:
            current = {k: int(slider.get()) for k, slider in self.slider_widgets.items()}
            name = self._canon(self.var_venhance.get())
            if name != "Свои настройки" and self.presets.get(name) != current:
                self.var_venhance.set(i18n.translate("Свои настройки"))
            self._update_video_plan()

    def _on_spin(self, key: str) -> None:
        """Точное значение из поля-счётчика; вне диапазона — ограничиваем."""
        var = self.slider_vars.get(key)
        slider = self.slider_widgets.get(key)
        if var is None or slider is None:
            return
        raw = str(var.get()).strip().replace("−", "-").replace(",", ".")
        try:
            value = int(float(raw))
        except ValueError:
            value = int(slider.get())
        value = max(-100, min(100, value))
        slider.set(value)
        self._on_slider(key)

    # ---------- цветокоррекция: текущий ролик и общее окно ----------
    def _current_enhance_params(self) -> dict[str, int]:
        return {key: int(slider.get()) for key, slider in self.slider_widgets.items()}

    def _grade_key(self, src: Path | None) -> str:
        if src is None:
            return ""
        try:
            return str(Path(src).resolve()).casefold()
        except OSError:
            return str(src).casefold()

    def _clean_grade_entry(self, data) -> dict:
        def plain(raw) -> dict:
            if not isinstance(raw, dict):
                raw = {}
            source = raw.get("enhance") if isinstance(raw.get("enhance"), dict) else {}
            enhance = {}
            for key in vcore.ENHANCE_PARAMS:
                try:
                    enhance[key] = max(-100, min(100, int(source.get(key, 0) or 0)))
                except (TypeError, ValueError):
                    enhance[key] = 0
            return {
                "enhance": enhance,
                "wb_gains": cgrade.clean_wb_gains(raw.get("wb_gains")),
                "studio": cstudio.clean(raw.get("studio")),
            }

        result = plain(data)
        if isinstance(data, dict) and isinstance(data.get("person"), dict):
            result["person"] = plain(data["person"])
        return result

    def _copy_grade_entry(self, entry: dict) -> dict:
        cleaned = self._clean_grade_entry(entry)
        result = {
            "enhance": dict(cleaned["enhance"]),
            "wb_gains": (tuple(cleaned["wb_gains"]) if cleaned.get("wb_gains") else None),
            "studio": cstudio.clone(cleaned.get("studio")),
        }
        if isinstance(cleaned.get("person"), dict):
            person = cleaned["person"]
            result["person"] = {
                "enhance": dict(person["enhance"]),
                "wb_gains": (tuple(person["wb_gains"])
                             if person.get("wb_gains") else None),
                "studio": cstudio.clone(person.get("studio")),
            }
        return result

    def _capture_current_grade(self) -> dict:
        """Что сейчас выбрано в панели «Цвет и свет» плюс окно коррекции."""
        result = {
            "enhance": self._current_enhance_params(),
            "wb_gains": (tuple(self._wb_gains) if getattr(self, "_wb_gains", None) else None),
            "studio": cstudio.clone(getattr(self, "_studio_grade", None)),
        }
        if isinstance(getattr(self, "_person_grade", None), dict):
            result["person"] = self._copy_grade_entry(
                {"person": self._person_grade})["person"]
        return result

    def _remember_grade_for(self, src: Path | None) -> None:
        if src is None or self.mode != "video" or core.kind_of(src) != "video":
            return
        if not hasattr(self, "slider_widgets"):
            return
        entry = self._capture_current_grade()
        # Готовый результат не получает лишнюю запись «нейтрально»: его
        # коррекция уже вшита в файл. Если пользователь откроет результат
        # и что-то настроит, ненулевая запись сохранится.
        if (src in getattr(self, "results", set())
                and not cgrade.has_grading(
                    entry["enhance"], entry["wb_gains"], entry["studio"])
                and not entry.get("person")):
            return
        self._grade_by_file[self._grade_key(src)] = entry

    def _remember_current_grade(self) -> None:
        if self.mode != "video":
            return
        src = getattr(self, "_preview_src", None) or self._current_video_file()
        self._remember_grade_for(src)

    def _grade_for_file(self, src: Path | None) -> dict:
        if src is None:
            return self._copy_grade_entry(None)
        key = self._grade_key(src)
        entry = self._grade_by_file.get(key)
        if entry is None:
            default = getattr(self, "_default_grade", None)
            if default is None:
                default = self._capture_current_grade()
                self._default_grade = self._copy_grade_entry(default)
            entry = default
        return self._copy_grade_entry(entry)

    def _apply_grade_entry(self, entry: dict) -> None:
        """Показать сохранённую коррекцию файла в ползунках и пипетке."""
        cleaned = self._copy_grade_entry(entry)
        for key, slider in self.slider_widgets.items():
            slider.set(int(cleaned["enhance"].get(key, 0)))
            self._on_slider(key, refresh=False)
        self._wb_gains = cleaned.get("wb_gains")
        self._wb_pick_mode = False
        self._studio_grade = cstudio.clone(cleaned.get("studio"))
        self._person_grade = (
            self._copy_grade_entry({"person": cleaned["person"]})["person"]
            if isinstance(cleaned.get("person"), dict) else None)
        if hasattr(self, "_refresh_wb_controls"):
            self._refresh_wb_controls()
        self._update_color_studio_button()

    def _update_color_studio_button(self) -> None:
        btn = getattr(self, "btn_color_studio", None)
        if btn is None:
            return
        try:
            params = self._current_enhance_params()
        except Exception:                              # noqa: BLE001
            params = {}
        active = (cgrade.has_grading(params, getattr(self, "_wb_gains", None),
                                     getattr(self, "_studio_grade", None))
                  or bool(getattr(self, "_person_grade", None)))
        current = bool(self._current_video_file()) if self.mode == "video" else False
        try:
            btn.configure(text=i18n.translate("Цветокоррекция…") + ("  ●" if active else ""),
                          state="normal" if current and not self.busy else "disabled")
        except tk.TclError:
            pass

    def _open_color_studio(self) -> None:
        if self.busy:
            return
        src = self._current_video_file()
        if src is None or core.kind_of(src) != "video":
            messagebox.showinfo(TITLE, i18n.translate(
                "Сначала выберите видео — окно цветокоррекции работает с текущим роликом."))
            return
        existing = getattr(self, "color_studio_win", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except tk.TclError:
                pass
            self.color_studio_win = None
        self._remember_grade_for(src)
        self.color_studio_win = ColorStudioWindow(self, src)

    def _commit_color_studio(self, grade: dict) -> None:
        """«Готово» в окне: перенести правку в текущий ролик и перерисовать кадр."""
        self._apply_grade_entry(grade)
        src = getattr(self, "_preview_src", None) or self._current_video_file()
        if src is not None:
            self._remember_grade_for(src)
        self.color_studio_win = None
        self._preview_signature = None
        self._update_video_plan()
        self._refresh_preview_soon()
        self._save_settings()
        if src is not None:
            self.log_line("Цветокоррекция применена к ролику: " + Path(src).name)

    def _open_enhancer_color_studio(self) -> None:
        """То же окно для вкладки «Улучшение»; правка идёт поверх ИИ-кадра."""
        page = getattr(self, "enhance_page", None)
        if page is None or page.source is None:
            messagebox.showinfo(TITLE, i18n.translate(
                "Сначала выберите видео на вкладке «Улучшение»."))
            return
        if page.busy_kind or page.batch_running:
            return
        existing = getattr(self, "color_studio_win", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except tk.TclError:
                pass
            self.color_studio_win = None
        self.color_studio_win = ColorStudioWindow(
            self, page.source, initial_grade=page.color_snapshot(),
            on_commit=page.apply_studio_grade,
            initial_at=float(getattr(page, "position", 0.0) or 0.0))

    def _video_opts(self) -> dict:
        preset = self.var_vpreset.get()
        raw = self._canon(str(self.var_vbitrate.get())).strip().replace(",", ".")
        bitrate = vcore.manual_bitrate(raw) if preset in ("custom", "convert") else None
        target = None
        if not bitrate and preset == "custom":
            target = self._video_target_size(preset)
        passes_target = (0.0 if bitrate else self._video_target_size(preset))
        passes = vcore.normalize_passes(self._vpasses_last, passes_target)
        return {"preset": preset, "target_mb": target,
                "encoder": self._canon(self.var_encoder.get()),
                "resolution": self._canon(self.var_resolution.get()),
                "scan": self._canon(self.var_vscan.get()),
                "fps": self._canon(self.var_fps.get()),
                "fps_custom": str(self.var_fps_custom.get()).strip(),
                "fps_method": self.var_fps_method.get(),
                "format": self.var_vformat.get(),
                "bitrate_kbps": bitrate,
                "passes": passes,
                "enhance_params": self._current_enhance_params(),
                "wb_gains": tuple(self._wb_gains) if self._wb_gains else None,
                "studio_grade": cstudio.clone(self._studio_grade),
                "person_grade": (
                    self._copy_grade_entry({"person": self._person_grade})["person"]
                    if isinstance(getattr(self, "_person_grade", None), dict) else None),
                "chroma": bool(self.var_chroma.get()),
                "dynamic_mask": bool(self.var_dmask.get()),
                "static_mask": bool(self.var_smask.get()),
                "mask_mode": self.var_maskmode.get(),
                "mask_effort": self.var_ai_effort.get(),
                "mask_polygon": self.mask_polygon,
                "fill_color": self.pick_color,
                "mask_feather": self._mask_pixels()[0],
                "mask_border": self._mask_pixels()[1],
                "audio_format": self.var_audio_format.get(),
                "audio_bitrate": self.var_audio_bitrate.get(),
                "audio_rate": self.var_audio_rate.get(),
                "audio_channels": self._canon(self.var_audio_channels.get()),
                "cuts": list(self._cuts.get(self._current_video_file()) or [])}

    def _current_video_file(self) -> Path | None:
        selected = self.tree.selection()
        if selected:
            candidate = Path(selected[0])
            if core.kind_of(candidate) == "video":
                return candidate
        videos = [f for f in self.files if core.kind_of(f) == "video"]
        return videos[-1] if videos else None

    def _video_copy_possible(self, info: dict, options: dict, preset: str) -> bool:
        """Скопирует ли обработка потоки (как в vcore.process) без перекодирования."""
        params = options["enhance_params"]
        try:
            target_fps = vcore.parse_fps(options.get("fps"), options.get("fps_custom"))
        except ValueError:
            return False
        if vcore.fps_changed(info.get("fps") or 0, target_fps):
            return False
        if (options.get("cuts") or options.get("cut")
                or options["chroma"]
                or cgrade.has_grading(params, getattr(self, "_wb_gains", None),
                                      options.get("studio_grade"))
                or options["dynamic_mask"] or options["static_mask"]
                or options["bitrate_kbps"] or options.get("person_grade")):
            return False
        if (info["vcodec"] not in vcore.MP4_SAFE_V
                or info["acodec"] not in vcore.MP4_SAFE_A):
            return False
        # то же условие, что в vcore.process: уменьшение разрешения — перекодирование
        height = vcore.RESOLUTIONS.get(options.get("resolution", "Как в исходнике"), 0)
        if vcore._scale_filter(height, vcore._display_height(info)):
            return False
        if preset == "mp4":
            return True
        target_mb = options["target_mb"] or vcore.TARGETS_MB.get(preset, 0)
        return bool(target_mb and info["size"] <= target_mb * 1024 * 1024 * 0.97)

    def _planned_output_info(self, src: Path, options: dict | None = None) -> str:
        """Будущие параметры готового файла — одной строкой до кодирования.

        Это прогноз: при VBR фактический объём зависит от сцены. Строка
        показывается в существующей подписи под кадром, отдельной карточки
        нет.
        """
        if options is None:
            options = self._video_opts()
        preset = options.get("preset", "mp4")
        if preset == "audio":
            return ""
        try:
            info = vcore.probe_video(src)
            duration = max(float(info.get("duration") or 0.0), 0.1)
            cuts = vcore.normalize_cuts(options.get("cuts"), duration)
            planned = max(0.01, duration - sum(end - start for start, end in cuts))
            try:
                name = vcore.preview_name(src, options)
            except Exception:                              # noqa: BLE001
                name = src.name
            if self._video_copy_possible(info, options, preset):
                return (f"Итог: {name} · копирование потоков без перекодирования · "
                        f"{info.get('vcodec') or '—'}/{info.get('acodec') or '—'} · "
                        f"~{human_size_short(info.get('size') or 0)}")
            container = (vcore.CONTAINERS.get(options.get("format") or "MP4", "mp4")
                         if preset == "convert" else "mp4")
            encoder = vcore.ENCODERS.get(
                options.get("encoder", "GPU (NVENC) — быстро"), "nvenc")
            scan = vcore.SCAN_CODES.get(options.get("scan"), "progressive")
            if scan != "progressive" and encoder == "nvenc":
                encoder = "cpu"
            height = vcore.RESOLUTIONS.get(
                options.get("resolution", "Как в исходнике"), 0)
            width, out_height = vcore._dims(info, height)
            fps = float(info.get("fps") or 0.0)
            fps_text = f"{fps:.2f}".rstrip("0").rstrip(".") or "—"
            try:
                target_fps = vcore.parse_fps(options.get("fps"), options.get("fps_custom"))
            except ValueError:
                target_fps = None
            if (target_fps is not None
                    and vcore.fps_changed(info.get("fps") or 0, target_fps)):
                fps_text = f"{fps_text} → {vcore.fps_text(target_fps)}"
            has_audio = bool(info.get("acodec"))
            if container == "webm":
                video_codec = "VP9"
                audio_codec = "Opus"
                audio_kbps = 128 if has_audio else 0
            else:
                video_codec = ("H.264 (NVENC)" if encoder == "nvenc"
                               else "H.264 (x264)")
                audio_codec = "AAC"
                audio_kbps = vcore.AUDIO_KBPS if has_audio else 0
            manual = vcore.manual_bitrate(options.get("bitrate_kbps"))
            target = 0.0 if manual else float(
                options.get("target_mb") or vcore.TARGETS_MB.get(preset, 0) or 0)
            if manual:
                video_kbps = max(vcore.MIN_VIDEO_KBPS,
                                 min(vcore.MAX_VIDEO_KBPS, int(manual)))
                expected_mb = ((video_kbps + audio_kbps) * planned / 8 / 1024)
            else:
                basis = target if target else max(info.get("size", 0) / 1024 / 1024, 1.0)
                plan = vcore.plan_target(planned, basis, info.get("bitrate", 0))
                video_kbps = int(plan["video_kbps"])
                expected_mb = float(plan["expected_mb"])
            passes = vcore.normalize_passes(options.get("passes"), target)
            passes_text = (f"проходов: до {passes}" if passes > 1
                           else "проходов: 1")
            graded = False
            try:
                graded = (cgrade.has_grading(
                    options.get("enhance_params") or {},
                    options.get("wb_gains"), options.get("studio_grade"))
                    or bool(options.get("person_grade")))
            except Exception:                              # noqa: BLE001
                graded = False
            parts = [
                f"Итог: {name}",
                f"{video_codec}, {width}×{out_height}, {fps_text} к/с",
                f"{video_kbps} кбит/с",
                (f"{audio_codec} {audio_kbps} кбит/с" if has_audio
                 else "без звука"),
                f"~{human_size_short(expected_mb * 1024 * 1024)}",
                passes_text,
            ]
            if graded:
                parts.append("цветокоррекция: человек + фон"
                             if options.get("person_grade") else "цветокоррекция")
            return " · ".join(parts)
        except Exception:                                  # noqa: BLE001
            return "Итог: параметры уточняются после чтения файла…"

    def _render_time_line(self, now: float | None = None,
                          wall_now: datetime | None = None) -> str:
        """Прогноз оставшегося времени и абсолютное время окончания."""
        if now is None:
            now = time.monotonic()
        if wall_now is None:
            wall_now = datetime.now()
        points = [(t, p) for t, p in self._render_samples
                  if now - t <= 30.0]
        if len(points) < 2 or now - points[-1][0] > 8.0:
            return "Время: оцениваю по скорости кодирования…"
        t0, p0 = points[0]
        t1, p1 = points[-1]
        if p1 >= 99.95:
            remaining = 0.0
        else:
            if t1 - t0 < 1.0 or p1 <= p0:
                return "Время: оцениваю по скорости кодирования…"
            rate = (p1 - p0) / (t1 - t0)       # процентов готовности в секунду
            if rate <= 0:
                return "Время: оцениваю по скорости кодирования…"
            remaining = max(0.0, (100.0 - p1) / rate)
        elapsed = max(0.0, now - self._render_started)
        total = elapsed + remaining
        end_at = wall_now + timedelta(seconds=remaining)
        return (f"Время: прошло ~{human_clock(elapsed)} · "
                f"осталось ~{human_clock(remaining)} · "
                f"всего ~{human_clock(total)} · "
                f"окончание в {end_at.strftime('%H:%M:%S')}")

    def _apply_render_info_text(self, now: float | None = None) -> None:
        if not hasattr(self, "video_text"):
            return
        info = getattr(self, "_render_info_text", "") or "Обрабатываю видео…"
        self.video_text.configure(text=info + "\n" + self._render_time_line(now))

    def _begin_render_info(self, src: Path, total: int, index: int,
                           base: float, span: float,
                           options: dict | None = None) -> None:
        """Начать строку информации для очередного кодируемого видео."""
        src = Path(src)
        same = bool(self._render_active and self._render_src == src)
        if not same:
            self._render_src = src
            self._render_started = time.monotonic()
            self._render_progress = 0.0
            self._render_samples.clear()
            self._render_samples.append((self._render_started, 0.0))
            self._render_info_text = self._planned_output_info(src, options)
        self._render_active = True
        self._render_base = float(base)
        self._render_span = max(float(span), 0.01)
        self._render_index = int(index)
        self._render_total_files = int(total)
        self._apply_render_info_text()
        if self._render_clock_job is None:
            self._render_clock_job = self.root.after(500, self._tick_render_clock)

    def _observe_render_progress(self, overall: float) -> None:
        """Перевести общий прогресс партии в проценты текущего файла."""
        if not self._render_active:
            return
        local = (float(overall) - self._render_base) / self._render_span * 100.0
        local = max(0.0, min(100.0, local))
        if local + 0.0001 < self._render_progress:
            return
        if local <= self._render_progress + 0.0001:
            return
        now = time.monotonic()
        self._render_progress = local
        self._render_samples.append((now, local))
        while (len(self._render_samples) > 2
               and now - self._render_samples[0][0] > 30.0):
            self._render_samples.popleft()

    def _tick_render_clock(self) -> None:
        self._render_clock_job = None
        if not self._render_active or not self.busy:
            return
        self._apply_render_info_text()
        self._render_clock_job = self.root.after(500, self._tick_render_clock)

    def _stop_render_info(self) -> None:
        self._render_active = False
        job = self._render_clock_job
        self._render_clock_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass

    def _set_video_text(self, text: str) -> None:
        self.video_text.configure(text=i18n.translate(text))

    def _set_video_summary(self, summary: str, plan: str) -> None:
        """Краткая строка под экраном и строка плана под ней."""
        if getattr(self, "video_info_short", None) is not None:
            self.video_info_short.configure(text=i18n.translate(summary))
        self._set_video_text(plan)

    # ---------- последовательность и предпросмотр ----------
    def _show_steps(self, names: list[str]) -> None:
        for frame in (self.steps_frame, self.video_steps_frame):
            for widget in frame.winfo_children():
                widget.destroy()
        self.step_order = list(names)
        self.step_labels = {}
        active = (self.video_steps_frame if getattr(self, "mode", None) == "video"
                  else self.steps_frame)
        for name in names:
            label = tk.Label(active, text="· " + i18n.translate(name), bg=PANEL, fg=DIM,
                             font=("Segoe UI", 9))
            label.pack(side="left", padx=(0, 18))
            self.step_labels[name] = label
        self.steps_card.pack_forget()
        self.video_steps_card.grid_remove()
        if getattr(self, "mode", None) == "video":
            self.video_steps_card.grid()
        else:
            self.steps_card.pack(fill="x", padx=18, pady=(0, 6),
                                 before=self.bottom_card)

    def _mark_step(self, name: str) -> None:
        # Ядро может уточнить этап: «Кодирую видео · проход 1 из 2».
        base, _, detail = str(name).partition(" · ")
        if not self.step_labels or base not in self.step_order:
            return
        active = self.step_order.index(base)
        for index, key in enumerate(self.step_order):
            label = self.step_labels[key]
            title = i18n.translate(key)
            if index < active:
                label.configure(text="✓ " + title, fg=GREEN)
            elif index == active:
                if detail:
                    title = f"{title} · {i18n.translate(detail)}"
                label.configure(text="● " + title, fg=ACCENT)
            else:
                label.configure(text="· " + title, fg=DIM)

    def _load_preview(self, src: Path) -> None:
        if core.kind_of(src) != "video":
            return
        self._stop_preview_playback(refresh=False)
        try:
            info = vcore.probe_video(src)
            self._video_info = info
            duration = float(info.get("duration") or 0.0)
        except Exception:                              # noqa: BLE001
            self._video_info = None
            duration = 0.0
        self._preview_duration = max(0.0, duration)
        self._preview_at = (min(duration * 0.5, max(duration - 0.05, 0.0))
                            if duration > 0.05 else 0.0)
        if hasattr(self, "preview_seek"):
            self.preview_seek.set_progress(
                self._preview_at / duration if duration > 0 else 0.0)
            self.preview_seek.set_enabled(
                duration > 0.05 and not getattr(self, "busy", False))
        self._restore_preview_audio(src)
        self._update_preview_time()
        self._update_preview_cut_display()
        self._update_preview_controls()
        self._refresh_preview()
        if not getattr(self, "_background", False):
            try:
                self.preview_canvas.focus_set()
            except tk.TclError:
                pass

    def _update_preview_time(self) -> None:
        label = getattr(self, "preview_time", None)
        if label is None:
            return
        total = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        at = float(getattr(self, "_preview_at", 0.0) or 0.0)
        if total > 0:
            label.configure(text=f"{human_duration(at)} / {human_duration(total)}")
        else:
            label.configure(text="0:00 / 0:00")

    def _on_preview_seek(self, fraction: float) -> None:
        if getattr(self, "busy", False):
            return
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if duration <= 0.05:
            return
        self._stop_preview_playback(refresh=False)
        fps = float((getattr(self, "_video_info", None) or {}).get("fps") or 25.0)
        step = 1.0 / max(fps, 1.0)
        at = max(0.0, min(max(0.0, duration - step), float(fraction) * duration))
        at = self._preview_kept_time(at)
        self._preview_at = at
        self._update_preview_time()
        if hasattr(self, "preview_seek"):
            self.preview_seek.set_progress(at / duration if duration > 0 else 0.0)
        self._update_preview_controls()
        self._schedule_preview(delay=120)

    def _finish_steps(self) -> None:
        """Все этапы — галочками, когда работа закончена."""
        for key in self.step_order:
            label = self.step_labels.get(key)
            if label is not None:
                label.configure(text="✓ " + i18n.translate(key), fg=GREEN)

    def _hide_steps(self) -> None:
        self.steps_card.pack_forget()
        self.video_steps_card.grid_remove()

    def _preview_worker(self, src: Path, token: int, filters: str, mask: bool,
                        polygon=None, static: bool = False, fill_color=None,
                        feather: float = 7.0, border: int = 0,
                        mask_mode: str | None = None,
                        at: float | None = None,
                        mask_effort: str | None = None,
                        detect_filters: str = "",
                        person_grade: dict | None = None) -> None:
        base = Path(tempfile.gettempdir()) / f"krasivo-base-{token}.png"
        out = Path(tempfile.gettempdir()) / f"krasivo-preview-{token}.png"
        plain = Path(tempfile.gettempdir()) / f"krasivo-raw-{token}.png"
        person_file = Path(tempfile.gettempdir()) / f"krasivo-person-{token}.png"
        local_ready = False
        try:
            if not vcore.frame(src, base, at=at, filters=filters, width=960):
                return
            if isinstance(person_grade, dict) and not mask:
                # Локальный кадр строится из тех же двух ступеней, что и
                # итоговый рендер: фон — обычными фильтрами, человек —
                # отдельной ветвью по мягкой RVM-маске.
                if not vcore.frame(src, plain, at=at, filters="", width=960):
                    return
                p_filters = vcore.build_filters(
                    detect_filters, person_grade.get("enhance"), False,
                    person_grade.get("wb_gains"), person_grade.get("studio"))
                if vcore.frame(src, person_file, at=at, filters=p_filters,
                               width=960):
                    raw = Image.open(plain).convert("RGB")
                    alpha = cperson.person_alpha(raw)
                    background = Image.open(base).convert("RGB")
                    person = Image.open(person_file).convert("RGB")
                    a = np.clip(alpha, 0.0, 1.0)[..., None]
                    merged = (np.asarray(background, dtype=np.float32)
                              * (1.0 - a) + np.asarray(person, dtype=np.float32)
                              * a)
                    Image.fromarray(
                        np.clip(merged, 0, 255).astype(np.uint8), "RGB"
                    ).save(out)
                    local_ready = True
            if mask:
                # маска ищется по кадру без усиления зелёного — иначе одежда
                # «зеленеет» и под неё заливается фон
                detect = plain if vcore.frame(src, plain, at=at,
                                              filters=detect_filters,
                                              width=960) else None
                vcore.apply_mask_to_png(base, out, polygon, static=static,
                                        fill_color=fill_color, feather=feather,
                                        border=border, detect_png=detect, src=src,
                                        mask_mode=mask_mode, mask_effort=mask_effort)
            elif not local_ready:
                out = base
            if token != getattr(self, "_preview_token", 0):
                return
            # Когда маска фона скрыта, обработчик принимает только base.
            # Локальный кадр тоже показывает готовый результат, поэтому
            # для него base — это уже собранная картинка «человек + фон».
            self.queue.put(("preview_base", out if local_ready else base))
            self.queue.put(("preview", out))
        except Exception:                              # noqa: BLE001
            pass
        finally:
            try:
                person_file.unlink(missing_ok=True)
            except OSError:
                pass
            if token == getattr(self, "_preview_token", 0):
                self.queue.put(("preview_work_done", token))

    def _mask_fast_worker(self, base: Path, token: int, polygon, static: bool = False,
                          fill_color=None, feather: float = 7.0, border: int = 0,
                          mask_mode: str | None = None,
                          mask_effort: str | None = None) -> None:
        out = Path(tempfile.gettempdir()) / f"krasivo-fast-{token}.png"
        plain = Path(tempfile.gettempdir()) / f"krasivo-raw-{token}.png"
        try:
            if vcore.apply_mask_to_png(base, out, polygon, static=static,
                                       fill_color=fill_color, feather=feather,
                                       border=border,
                                       detect_png=plain if plain.exists() else None,
                                       src=getattr(self, "_preview_src", None),
                                       mask_mode=mask_mode, mask_effort=mask_effort):
                if token != getattr(self, "_fast_token", 0):
                    return
                self.queue.put(("preview", out))
        except Exception:                              # noqa: BLE001
            pass

    def _preview_scan(self) -> str:
        """Фильтр развёртки для кадров превью (если файл чересстрочный)."""
        info = getattr(self, "_video_info", None)
        if not info:
            return ""
        options = self._video_opts()
        scan = vcore.SCAN_CODES.get(options.get("scan", vcore.SCANS[0]), "progressive")
        return vcore.scan_filter(info, scan)

    def _preview_filters(self) -> str:
        options = self._video_opts()
        return vcore.build_filters(self._preview_scan(), options["enhance_params"],
                                   options["chroma"], options.get("wb_gains"),
                                   options.get("studio_grade"))

    def _preview_mask_enabled(self) -> bool:
        var = getattr(self, "var_preview_mask", None)
        return True if var is None else bool(var.get())

    def _refresh_preview(self, delay: int = 0) -> None:
        if getattr(self, "_preview_playing", False):
            self._pause_preview_playback(refresh=False)
        src = getattr(self, "_preview_src", None)
        if src is None or core.kind_of(src) != "video":
            return
        self._preview_job = None
        self._preview_token = getattr(self, "_preview_token", 0) + 1
        options = self._video_opts()
        mask = (self._preview_mask_enabled()
                and (bool(options["dynamic_mask"]) or bool(options["static_mask"])))
        self._preview_mask_busy = bool(mask)
        self._refresh_work_indicator()
        polygon = self._mask_points if self._mask_edit and len(self._mask_points) >= 3 \
            else self.mask_polygon
        threading.Thread(target=self._preview_worker,
                         args=(src, self._preview_token, self._preview_filters(),
                               mask,
                               polygon, bool(options["static_mask"]),
                               options.get("fill_color"),
                               options.get("mask_feather", 7.0),
                               options.get("mask_border", 0),
                               options.get("mask_mode"),
                               getattr(self, "_preview_at", None),
                               options.get("mask_effort"),
                               self._preview_scan(),
                               options.get("person_grade")),
                         daemon=True).start()

    def _fast_mask_refresh(self) -> None:
        """Пока тащим узлы маски — пересчёт без ffmpeg, чтобы окно отзывалось сразу."""
        base = getattr(self, "_preview_base", None)
        if not self._preview_mask_enabled() and base and Path(base).exists():
            self._preview_path = base
            self._draw_preview()
            return
        if not base or not Path(base).exists():
            self._schedule_preview()
            return
        self._fast_token = getattr(self, "_fast_token", 0) + 1
        threading.Thread(target=self._mask_fast_worker,
                         args=(Path(base), self._fast_token, list(self._mask_points),
                               bool(self.var_smask.get()), self.pick_color,
                               self._mask_pixels()[0], self._mask_pixels()[1],
                               self.var_maskmode.get(),
                               self.var_ai_effort.get()),
                         daemon=True).start()

    def _schedule_fast_mask(self, delay: int = 120) -> None:
        if getattr(self, "_preview_playing", False):
            self._pause_preview_playback(refresh=False)
        if not self._preview_mask_enabled():
            base = getattr(self, "_preview_base", None)
            if base and Path(base).exists():
                self._preview_path = base
                self._draw_preview()
            return
        job = getattr(self, "_fast_job", None)
        if job:
            self.root.after_cancel(job)
        self._fast_job = self.root.after(delay, self._fast_mask_refresh)

    def _schedule_preview(self, delay: int = 350) -> None:
        if getattr(self, "_preview_playing", False):
            self._pause_preview_playback(refresh=False)
        elif getattr(self, "_preview_preparing", False):
            self._stop_preview_playback(refresh=False)
        job = getattr(self, "_preview_job", None)
        if job:
            self.root.after_cancel(job)
        self._preview_job = self.root.after(delay, self._refresh_preview)

    def _refresh_preview_soon(self) -> None:
        """Пересчитать кадр предпросмотра с учётом новых настроек."""
        self._schedule_preview()

    # ---------- воспроизведение и вырез в предпросмотре ----------
    @staticmethod
    def _preview_time_text(seconds: float) -> str:
        try:
            total = max(0, int(round(float(seconds) * 10)))
        except (TypeError, ValueError):
            total = 0
        minutes, rest = divmod(total, 600)
        return f"{minutes}:{rest // 10:02d}.{rest % 10}"

    def _preview_cuts_for(self, src: Path | None) -> list[tuple[float, float]]:
        if src is None:
            return []
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        return vcore.normalize_cuts(self._cuts.get(Path(src)), duration)

    def _preview_plan_cut_text(self, cuts: list[tuple[float, float]],
                               remains: float) -> str:
        if not cuts:
            return ""
        if len(cuts) == 1:
            return (f" · Вырез: {self._preview_time_text(cuts[0][0])}–"
                    f"{self._preview_time_text(cuts[0][1])}, останется "
                    f"{self._preview_time_text(remains)}")
        removed = sum(end - start for start, end in cuts)
        return (f" · Вырезов: {len(cuts)} ({self._preview_time_text(removed)}), "
                f"останется {self._preview_time_text(remains)}")

    def _preview_kept_ranges(self, src: Path | None = None) -> list[tuple[float, float]]:
        src = src or getattr(self, "_preview_src", None)
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if src is None or duration <= 0:
            return []
        cuts = self._preview_cuts_for(src)
        ranges = []
        for start, length in vcore.kept_chunks(cuts, duration):
            if length > 0.001:
                ranges.append((start, start + length))
        return ranges

    def _preview_kept_time(self, at: float) -> float:
        """Не оставлять позицию внутри вырезанного участка."""
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if duration <= 0:
            return max(0.0, float(at))
        at = max(0.0, min(duration, float(at)))
        if not self._preview_cuts_for(getattr(self, "_preview_src", None)):
            return at
        ranges = self._preview_kept_ranges()
        if not ranges:
            return at
        fps = float((getattr(self, "_video_info", None) or {}).get("fps") or 25.0)
        step = 1.0 / max(fps, 1.0)
        first, last = ranges[0][0], ranges[-1][1]
        for start, end in ranges:
            if start - 0.001 <= at < end - 0.001:
                return at
            if at < start - 0.001:
                return start
        if at >= last - 0.001:
            return max(first, last - step)
        return at

    def _preview_start_position(self, at: float) -> float:
        """С какой секунды начинать воспроизведение (с учётом выреза)."""
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        ranges = self._preview_kept_ranges()
        if not ranges:
            return max(0.0, min(duration, float(at)))
        first, last = ranges[0][0], ranges[-1][1]
        at = max(first, min(last, float(at)))
        for start, end in ranges:
            if start - 0.001 <= at < end - 0.001:
                return at
            if at < start - 0.001:
                return start
        if at >= last - 0.001:
            at = first
        return max(first, at)

    def _preview_step_target(self, current: float, delta: int) -> float:
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        ranges = self._preview_kept_ranges()
        if not ranges:
            return current
        fps = float((getattr(self, "_video_info", None) or {}).get("fps") or 25.0)
        step = 1.0 / max(fps, 1.0)
        first, last = ranges[0][0], ranges[-1][1]
        target = float(current) + delta * step
        if delta > 0:
            if target >= last - 0.001:
                return current
            if target < first:
                return first
            for start, end in ranges:
                if target < start - 0.001:
                    return start
                if start - 0.001 <= target < end - 0.001:
                    return target
            return current
        if target <= first + 0.001:
            return first if current > first + 0.001 else current
        for index, (start, end) in enumerate(ranges):
            if target < start - 0.001:
                if index > 0:
                    prev_start, prev_end = ranges[index - 1]
                    return max(prev_start, prev_end - step)
                return current
            if start - 0.001 <= target < end - 0.001:
                return target
        return target

    def _restore_preview_audio(self, src: Path) -> None:
        self._preview_audio_ready = False
        self._preview_audio_path = None
        self._preview_audio_token += 1
        info = getattr(self, "_video_info", None) or {}
        if not info.get("acodec"):
            self._preview_audio_ready = True
            return
        cached = self._preview_audio_cache.get(Path(src))
        if cached is not None and cached.exists():
            self._preview_audio_ready = True
            self._preview_audio_path = cached

    def _preview_audio_temp(self, src: Path, token: int | None = None) -> Path:
        try:
            stat = src.stat()
            key = hashlib.sha1(
                f"{src.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8")
            ).hexdigest()[:16]
        except OSError:
            key = hashlib.sha1(str(src.resolve()).encode("utf-8")).hexdigest()[:16]
        suffix = f"-{token}" if token is not None else ""
        return Path(tempfile.gettempdir()) / f"krasivo-preview-audio-{key}{suffix}.wav"

    def _preview_audio_worker(self, src: Path, token: int) -> None:
        path = self._preview_audio_temp(src, token)
        try:
            if not (path.exists() and path.stat().st_size > 44):
                cmd = [vcore._ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
                       "-i", str(src), "-vn", "-sn", "-dn", "-map", "0:a:0",
                       "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(path)]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=vcore.CREATE_NO_WINDOW)
            if path.exists() and path.stat().st_size > 44:
                self.queue.put(("preview_audio", (token, src, path, None)))
            else:
                self.queue.put(("preview_audio", (token, src, None,
                                                  "не удалось подготовить звук")))
        except Exception as exc:                       # noqa: BLE001
            self.queue.put(("preview_audio", (token, src, None, str(exc))))

    def _preview_begin_audio_prep(self, src: Path) -> None:
        self._preview_audio_token += 1
        token = self._preview_audio_token
        self._preview_preparing = True
        self._preview_want_play = True
        try:
            self.status.configure(text="Готовлю звук…")
        except tk.TclError:
            pass
        self._preview_audio_thread = threading.Thread(
            target=self._preview_audio_worker, args=(src, token), daemon=True)
        self._preview_audio_thread.start()
        self._update_preview_controls()

    def _on_preview_audio_ready(self, token: int, src: Path,
                                path: Path | None, error: str | None) -> None:
        if token != self._preview_audio_token:
            return
        if src != getattr(self, "_preview_src", None):
            return
        self._preview_preparing = False
        if path is not None and path.exists():
            self._preview_audio_path = path
            self._preview_audio_cache[Path(src)] = path
            self._preview_audio_ready = True
        else:
            self._preview_audio_ready = True
            self._preview_audio_path = None
            if error:
                self.log_line(f"Звук предпросмотра: {error}")
        if self._preview_want_play:
            self._preview_want_play = False
            self._preview_start_playback(src, self._preview_at)
        else:
            self._update_preview_controls()

    def _preview_toggle_play(self) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        src = getattr(self, "_preview_src", None)
        if src is None:
            return
        self._preview_focus()
        if self._preview_playing:
            self._pause_preview_playback(refresh=True)
            return
        if self._preview_preparing:
            return
        info = getattr(self, "_video_info", None) or {}
        if info.get("acodec") and not self._preview_audio_ready:
            self._preview_begin_audio_prep(src)
            return
        self._preview_start_playback(src, self._preview_start_position(self._preview_at))

    def _preview_focus(self) -> None:
        if getattr(self, "_background", False):
            return
        canvas = getattr(self, "preview_canvas", None)
        if canvas is not None:
            try:
                canvas.focus_set()
            except tk.TclError:
                pass

    def _preview_start_playback(self, src: Path, start: float) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        self._stop_preview_transport()
        self._preview_want_play = False
        self._preview_at = max(0.0, float(start))
        self._preview_playing = True
        self._preview_token = getattr(self, "_preview_token", 0) + 1
        job = getattr(self, "_preview_job", None)
        if job:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
            self._preview_job = None
        base = getattr(self, "_preview_base", None)
        self._preview_playback_image = None
        if base and Path(base).exists():
            try:
                self._preview_playback_image = Image.open(base).copy()
            except Exception:                      # noqa: BLE001
                self._preview_playback_image = None
        if not self._start_preview_decoder(src, self._preview_at):
            self._stop_preview_transport()
            self._preview_playing = False
            try:
                self.status.configure(text="Не получилось запустить воспроизведение")
            except tk.TclError:
                pass
            self._update_preview_controls()
            return
        self._preview_play_has_audio = False
        path = self._preview_audio_path
        if self._preview_audio_ready and path is not None and path.exists():
            try:
                self._video_player.play(path, "preview", start=self._preview_at)
                self._preview_play_has_audio = True
            except Exception as exc:               # noqa: BLE001
                self._preview_play_has_audio = False
                try:
                    self._video_player.stop()
                except Exception:                  # noqa: BLE001
                    pass
                self.log_line(f"Звук предпросмотра: {exc}")
        self._preview_play_start = self._preview_at
        self._preview_play_wall0 = time.monotonic()
        self._preview_ui_at = 0.0
        self._update_preview_controls()
        self._draw_preview()
        try:
            self.status.configure(
                text=("Играю (исходник без маски, с пропуском вырезов)"
                      if self._preview_cuts_for(src) else
                      "Играю (исходник без маски)"))
        except tk.TclError:
            pass
        self._preview_play_after = self.root.after(20, self._preview_playback_tick)

    def _start_preview_decoder(self, src: Path, start: float) -> bool:
        info = getattr(self, "_video_info", None)
        if not info:
            try:
                info = vcore.probe_video(src)
            except Exception:                      # noqa: BLE001
                return False
        width = int(info.get("width") or 1920)
        height = int(info.get("height") or 1080)
        target_w = 960
        target_h = max(2, round(height * target_w / max(width, 1) / 2) * 2)
        fps = float(info.get("fps") or 25.0)
        chain = ",".join(
            part for part in ("scale=960:-2", self._preview_filters()) if part)
        cmd = [vcore._ffmpeg(), "-hide_banner", "-loglevel", "error",
               "-ss", f"{max(0.0, float(start)):.3f}", "-i", str(src),
               "-vf", chain, "-an", "-sn", "-dn",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=vcore.CREATE_NO_WINDOW)
        except Exception:                          # noqa: BLE001
            return False
        if proc.stdout is None:
            try:
                proc.kill()
            except Exception:                      # noqa: BLE001
                pass
            return False
        stop = threading.Event()
        self._preview_decode_token += 1
        token = self._preview_decode_token
        with self._preview_decode_cond:
            self._preview_frames.clear()
            self._preview_decode_cond.notify_all()
        self._preview_decode_proc = proc
        self._preview_decode_stop = stop
        self._preview_play_frame_size = (target_w, target_h)
        self._preview_play_fps = fps
        self._preview_decode_thread = threading.Thread(
            target=self._preview_decode_worker,
            args=(proc, target_w * target_h * 3, start, fps, stop, token),
            daemon=True)
        self._preview_decode_thread.start()
        return True

    def _preview_decode_worker(self, proc, frame_size: int, start: float, fps: float,
                               stop: threading.Event, token: int) -> None:
        index = 0
        try:
            while not stop.is_set() and token == self._preview_decode_token:
                data = proc.stdout.read(frame_size)
                if len(data) < frame_size:
                    break
                with self._preview_decode_cond:
                    while (len(self._preview_frames) >= 50 and not stop.is_set()
                           and token == self._preview_decode_token):
                        self._preview_decode_cond.wait(0.1)
                    if stop.is_set() or token != self._preview_decode_token:
                        break
                    self._preview_frames.append((start + index / max(fps, 1.0), data))
                    self._preview_decode_cond.notify_all()
                index += 1
        except Exception:                              # noqa: BLE001
            pass

    def _preview_transport_position(self) -> float:
        if self._preview_play_has_audio:
            try:
                if self._video_player.handle is not None:
                    return float(self._video_player.position())
            except Exception:                          # noqa: BLE001
                pass
        return (self._preview_play_start +
                max(0.0, time.monotonic() - self._preview_play_wall0))

    def _preview_take_frames(self, at: float) -> bytes | None:
        latest = None
        with self._preview_decode_cond:
            while self._preview_frames and self._preview_frames[0][0] <= at + 0.005:
                _pts, data = self._preview_frames.pop(0)
                latest = data
            self._preview_decode_cond.notify_all()
        return latest

    def _preview_show_frame(self, data: bytes) -> None:
        size = getattr(self, "_preview_play_frame_size", None)
        if not size:
            return
        try:
            image = Image.frombytes("RGB", size, data)
        except Exception:                              # noqa: BLE001
            return
        self._preview_playback_image = image
        self._paint_preview_image(image)

    def _preview_playback_tick(self) -> None:
        self._preview_play_after = None
        if not self._preview_playing:
            return
        src = getattr(self, "_preview_src", None)
        if src is None or not Path(src).exists():
            self._stop_preview_playback(refresh=False)
            return
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if duration <= 0:
            self._stop_preview_playback(refresh=False)
            return
        fps = float((getattr(self, "_video_info", None) or {}).get("fps") or 25.0)
        step = 1.0 / max(fps, 1.0)
        now = self._preview_transport_position()
        for cut_start, cut_end in self._preview_cuts_for(src):
            if not (cut_start - 0.005 <= now < cut_end - 0.005):
                continue
            if cut_end < duration - 0.001:
                self._preview_start_playback(src, cut_end)
                return
            at = max(0.0, cut_start - step)
            self._stop_preview_transport()
            self._preview_playing = False
            self._preview_at = at
            self._update_preview_time()
            self._update_preview_controls()
            self._refresh_preview()
            return
        ranges = self._preview_kept_ranges(src)
        end = ranges[-1][1] if ranges else duration
        if now >= end - 0.001:
            at = max(0.0, end - step)
            self._stop_preview_transport()
            self._preview_playing = False
            self._preview_at = at
            self._update_preview_time()
            self._update_preview_controls()
            self._refresh_preview()
            try:
                self.status.configure(text="Воспроизведение окончено")
            except tk.TclError:
                pass
            return
        data = self._preview_take_frames(now)
        if data is not None:
            self._preview_show_frame(data)
        self._preview_at = now
        if now - self._preview_ui_at >= 0.08:
            self._preview_ui_at = now
            self._update_preview_time()
            if hasattr(self, "preview_seek"):
                self.preview_seek.set_progress(now / duration)
        self._preview_play_after = self.root.after(33, self._preview_playback_tick)

    def _stop_preview_decoder(self) -> None:
        proc = self._preview_decode_proc
        stop = self._preview_decode_stop
        thread = self._preview_decode_thread
        self._preview_decode_token += 1
        self._preview_decode_proc = None
        self._preview_decode_thread = None
        self._preview_decode_stop = None
        if stop is not None:
            stop.set()
        with self._preview_decode_cond:
            self._preview_frames.clear()
            self._preview_decode_cond.notify_all()
        if proc is not None:
            try:
                proc.kill()
            except Exception:                      # noqa: BLE001
                pass
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=1.0)
            except Exception:                      # noqa: BLE001
                pass
        if proc is not None:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:                      # noqa: BLE001
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:                      # noqa: BLE001
                pass

    def _stop_preview_transport(self) -> None:
        job = getattr(self, "_preview_play_after", None)
        if job:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
            self._preview_play_after = None
        try:
            self._video_player.stop()
        except Exception:                              # noqa: BLE001
            pass
        self._stop_preview_decoder()
        self._preview_playing = False
        self._preview_play_has_audio = False
        self._preview_playback_image = None

    def _pause_preview_playback(self, refresh: bool = True) -> None:
        if not self._preview_playing:
            return
        at = self._preview_transport_position()
        self._stop_preview_transport()
        self._preview_playing = False
        self._preview_at = self._preview_kept_time(at)
        self._update_preview_time()
        if hasattr(self, "preview_seek"):
            duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
            self.preview_seek.set_progress(self._preview_at / duration if duration else 0.0)
        if refresh:
            self._refresh_preview()
        self._update_preview_controls()
        try:
            self.status.configure(text="Пауза")
        except tk.TclError:
            pass

    def _stop_preview_playback(self, refresh: bool = False) -> None:
        self._preview_want_play = False
        self._preview_preparing = False
        self._preview_audio_token += 1
        self._stop_preview_transport()
        if refresh and getattr(self, "_preview_src", None) is not None:
            self._refresh_preview()
        self._update_preview_controls()

    def _preview_step(self, delta: int) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        if getattr(self, "_preview_src", None) is None:
            return
        if self._preview_playing:
            self._pause_preview_playback(refresh=False)
        elif self._preview_preparing:
            self._stop_preview_playback(refresh=False)
        target = self._preview_step_target(
            float(getattr(self, "_preview_at", 0.0) or 0.0), delta)
        self._preview_at = max(0.0, target)
        self._update_preview_time()
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if hasattr(self, "preview_seek"):
            self.preview_seek.set_progress(self._preview_at / duration if duration else 0.0)
        self._update_preview_controls()
        self._refresh_preview()

    def _preview_step_back(self) -> None:
        self._preview_step(-1)

    def _preview_step_forward(self) -> None:
        self._preview_step(1)

    def _preview_mark(self, which: int) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        if getattr(self, "_preview_src", None) is None:
            return
        paused = self._preview_playing
        if paused:
            self._pause_preview_playback(refresh=False)
        elif self._preview_preparing:
            self._stop_preview_playback(refresh=False)
        at = float(getattr(self, "_preview_at", 0.0) or 0.0)
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        fps = float((getattr(self, "_video_info", None) or {}).get("fps") or 25.0)
        if which == 2 and duration > 0 and at >= duration - 1.2 / max(fps, 1.0):
            at = duration
        if which == 1:
            self._marker1 = at
        else:
            self._marker2 = at
        self._update_preview_cut_display()
        self._update_preview_controls()
        if paused:
            self._refresh_preview()

    def _preview_clear_markers(self) -> None:
        if getattr(self, "mode", "") != "video":
            return
        self._marker1 = None
        self._marker2 = None
        self._update_preview_cut_display()
        self._update_preview_controls()

    def _preview_toggle_mask(self) -> None:
        if getattr(self, "_background", False):
            return
        var = getattr(self, "var_preview_mask", None)
        if var is None:
            return
        var.set(not var.get())
        self._update_preview_mask_button()
        if getattr(self, "mode", "") != "video":
            return
        if getattr(self, "_preview_src", None) is None:
            return
        if self._preview_playing:
            return
        if not var.get():
            self._fast_token = getattr(self, "_fast_token", 0) + 1
            base = getattr(self, "_preview_base", None)
            self._preview_path = base if base and Path(base).exists() else None
            self._draw_preview()
        self._refresh_preview()

    def _update_preview_mask_button(self) -> None:
        button = getattr(self, "btn_preview_mask", None)
        var = getattr(self, "var_preview_mask", None)
        if button is None or var is None:
            return
        on = bool(var.get())
        button.configure(text=i18n.translate("Маска: вкл" if on else "Маска: выкл"),
                         fg=ACCENT if on else MUTED)

    def _preview_cut(self) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        src = getattr(self, "_preview_src", None)
        if src is None:
            return
        if self._marker1 is None or self._marker2 is None:
            try:
                self.status.configure(text="Поставьте оба маркера")
            except tk.TclError:
                pass
            return
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        first, last = sorted((float(self._marker1), float(self._marker2)))
        first = max(0.0, min(duration, first))
        last = max(0.0, min(duration, last))
        if last - first < 0.005:
            try:
                self.status.configure(text="Маркеры стоят на одном месте")
            except tk.TclError:
                pass
            return
        raw = list(self._cuts.get(Path(src)) or [])
        existing = vcore.normalize_cuts(raw, duration)
        candidate = vcore.normalize_cuts(raw + [(first, last)], duration)
        if candidate == existing:
            try:
                self.status.configure(text="Этот участок уже вырезан")
            except tk.TclError:
                pass
            return
        if not vcore.kept_chunks(candidate, duration):
            try:
                self.status.configure(text="Нельзя вырезать весь ролик целиком")
            except tk.TclError:
                pass
            return
        if self._preview_playing:
            self._pause_preview_playback(refresh=False)
        elif self._preview_preparing:
            self._stop_preview_playback(refresh=False)
        self._cuts[Path(src)] = raw + [(first, last)]
        self._marker1 = None
        self._marker2 = None
        self._preview_at = self._preview_kept_time(
            float(getattr(self, "_preview_at", 0.0) or 0.0))
        self._update_preview_cut_display()
        self._update_video_plan()
        self._update_preview_controls()
        self._refresh_preview()
        try:
            self.status.configure(text="Вырез добавлен — применится при обработке")
        except tk.TclError:
            pass

    def _preview_undo_cut(self) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        src = getattr(self, "_preview_src", None)
        if src is None:
            return
        raw = list(self._cuts.get(Path(src)) or [])
        if not raw:
            return
        cut = raw.pop()
        if raw:
            self._cuts[Path(src)] = raw
        else:
            self._cuts.pop(Path(src), None)
        was_playing = self._preview_playing
        if self._preview_playing:
            self._pause_preview_playback(refresh=False)
        elif self._preview_preparing:
            self._stop_preview_playback(refresh=False)
        self._marker1, self._marker2 = cut
        self._update_preview_cut_display()
        self._update_video_plan()
        self._update_preview_controls()
        if was_playing:
            self._refresh_preview()
        try:
            self.status.configure(text="Последний вырез убран")
        except tk.TclError:
            pass

    def _preview_jump(self, end: bool) -> None:
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return
        if getattr(self, "_preview_src", None) is None:
            return
        if self._preview_playing:
            self._pause_preview_playback(refresh=False)
        elif self._preview_preparing:
            self._stop_preview_playback(refresh=False)
        ranges = self._preview_kept_ranges()
        if not ranges:
            return
        if end:
            fps = float((getattr(self, "_video_info", None) or {}).get("fps") or 25.0)
            self._preview_at = max(ranges[0][0], ranges[-1][1] - 1.0 / max(fps, 1.0))
        else:
            self._preview_at = ranges[0][0]
        self._update_preview_time()
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if hasattr(self, "preview_seek"):
            self.preview_seek.set_progress(self._preview_at / duration if duration else 0.0)
        self._update_preview_controls()
        self._refresh_preview()

    def _update_preview_controls(self) -> None:
        self._update_preview_mask_button()
        src = getattr(self, "_preview_src", None)
        can = (src is not None and getattr(self, "mode", "") == "video"
               and not getattr(self, "busy", False))
        cuts = self._preview_cuts_for(src) if src is not None else []
        markers = self._marker1 is not None and self._marker2 is not None
        has_marker = self._marker1 is not None or self._marker2 is not None
        play = getattr(self, "btn_preview_play", None)
        if play is not None:
            play.configure(
                state="normal" if can else "disabled",
                text="⏸" if self._preview_playing else ("…" if self._preview_preparing else "▶"))
        for name in ("btn_preview_back", "btn_preview_forward"):
            button = getattr(self, name, None)
            if button is not None:
                button.configure(state="normal" if can else "disabled")
        for name in ("btn_preview_mark1", "btn_preview_mark2"):
            button = getattr(self, name, None)
            if button is not None:
                button.configure(state="normal" if can else "disabled")
        for name in ("btn_preview_cut",):
            button = getattr(self, name, None)
            if button is not None:
                button.configure(state="normal" if (can and markers) else "disabled")
        undo = getattr(self, "btn_preview_undo", None)
        if undo is not None:
            undo.configure(state="normal" if (can and cuts) else "disabled")
        clear = getattr(self, "btn_preview_clear", None)
        if clear is not None:
            clear.configure(state="normal" if (can and has_marker) else "disabled")

    def _update_preview_cut_display(self) -> None:
        label = getattr(self, "preview_cut", None)
        seek = getattr(self, "preview_seek", None)
        if label is None or seek is None:
            return
        src = getattr(self, "_preview_src", None)
        duration = float(getattr(self, "_preview_duration", 0.0) or 0.0)
        if src is None or duration <= 0:
            seek.set_markers(None, None)
            seek.set_cuts([])
            label.configure(text="")
            return
        cuts = self._preview_cuts_for(src)
        seek.set_cuts([(start / duration, end / duration) for start, end in cuts])
        first = self._marker1
        second = self._marker2
        seek.set_markers(
            None if first is None else first / duration,
            None if second is None else second / duration)
        if first is not None or second is not None:
            left = "—" if first is None else self._preview_time_text(first)
            right = "—" if second is None else self._preview_time_text(second)
            text = f"Маркер 1: {left} · Маркер 2: {right}"
            if cuts:
                text += f" · вырезов: {len(cuts)}"
            label.configure(text=text)
            return
        if not cuts:
            label.configure(text="")
            return
        left = duration - sum(end - start for start, end in cuts)
        if len(cuts) == 1:
            text = (f"Вырез: {self._preview_time_text(cuts[0][0])}–"
                    f"{self._preview_time_text(cuts[0][1])} · останется "
                    f"{self._preview_time_text(left)}")
        elif len(cuts) == 2:
            parts = ", ".join(
                f"{self._preview_time_text(start)}–{self._preview_time_text(end)}"
                for start, end in cuts)
            text = f"Вырезы: {parts} · останется {self._preview_time_text(left)}"
        else:
            text = (f"Вырезы: {len(cuts)} шт. · останется "
                    f"{self._preview_time_text(left)}")
        label.configure(text=text)

    def _preview_input_widgets(self):
        return (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox,
                tk.Spinbox, ttk.Spinbox, tk.Scale, ttk.Scale,
                ttk.Treeview, tk.Listbox)

    def _on_global_click(self, event) -> None:
        """Клик по кнопке не должен отбирать у окна просмотра клавиши."""
        if getattr(self, "_background", False) or getattr(self, "mode", "") != "video":
            return
        if isinstance(event.widget, self._preview_input_widgets()):
            return
        self._preview_focus()

    def _on_preview_hotkey(self, event):
        if getattr(self, "_background", False):
            return None
        if getattr(self, "busy", False) or getattr(self, "mode", "") != "video":
            return None
        if getattr(self, "_preview_src", None) is None:
            return None
        focus = self.root.focus_get()
        if focus is not None and isinstance(focus, self._preview_input_widgets()):
            return None
        keysym = (getattr(event, "keysym", "") or "").lower()
        char = getattr(event, "char", "") or ""
        control = bool(event.state & 0x4)
        alt = bool(event.state & 0x20000)
        if control:
            if keysym in ("z", "cyrillic_ya") or char == "\x1a":
                self._preview_undo_cut()
                return "break"
            return None
        if alt:
            return None
        if keysym == "space":
            if isinstance(focus, (tk.Button, ttk.Button, tk.Checkbutton,
                                  ttk.Checkbutton, tk.Radiobutton, ttk.Radiobutton)):
                return None
            self._preview_toggle_play()
            return "break"
        if keysym == "left":
            self._preview_step_back()
            return "break"
        if keysym == "right":
            self._preview_step_forward()
            return "break"
        if keysym == "home":
            self._preview_jump(False)
            return "break"
        if keysym == "end":
            self._preview_jump(True)
            return "break"
        if keysym == "escape":
            self._preview_clear_markers()
            return "break"
        if char in ("[", "х", "Х") or keysym in ("bracketleft", "cyrillic_ha"):
            self._preview_mark(1)
            return "break"
        if char in ("]", "ъ", "Ъ") or keysym in ("bracketright", "cyrillic_hardsign"):
            self._preview_mark(2)
            return "break"
        if char in ("x", "X", "ч", "Ч") or keysym in ("x", "cyrillic_che"):
            self._preview_cut()
            return "break"
        return None

    def _draw_preview(self) -> None:
        c = self.preview_canvas
        c.delete("all")
        w, h = max(c.winfo_width(), 120), max(c.winfo_height(), 80)
        if getattr(self, "_preview_playing", False):
            image = getattr(self, "_preview_playback_image", None)
            if image is not None:
                self._paint_preview_image(image)
            else:
                c.create_text(w / 2, h / 2,
                              text=i18n.translate("запускаю воспроизведение…"),
                              fill=MUTED, font=("Segoe UI", 9))
            return
        path = getattr(self, "_preview_path", None)
        if not path or not Path(path).exists():
            placeholder = i18n.translate(
                "готовлю кадр…"
                if getattr(self, "_preview_src", None) is not None
                else "кадр появится после выбора видео")
            c.create_text(w / 2, h / 2, text=placeholder,
                          fill=MUTED, font=("Segoe UI", 9))
            return
        self._paint_preview_image(Image.open(path))

    def _paint_preview_image(self, image) -> None:
        c = self.preview_canvas
        c.delete("all")
        w, h = max(c.winfo_width(), 120), max(c.winfo_height(), 80)
        iw, ih = image.size
        scale = min(w / iw, h / ih)
        dw, dh = max(1, int(iw * scale)), max(1, int(ih * scale))
        ox, oy = (w - dw) / 2, (h - dh) / 2
        self._preview_box = (ox, oy, dw, dh)
        image = image.resize((dw, dh), Image.LANCZOS)
        self._preview_photo = ImageTk.PhotoImage(image)
        c.create_image(w / 2, h / 2, image=self._preview_photo)
        if not getattr(self, "_preview_playing", False):
            self._draw_contour()

    def _draw_contour(self) -> None:
        # после сохранения маски границы не показываем — видно только результат
        if not self._mask_edit:
            return
        box = self._current_box() or getattr(self, "_preview_box", None)
        points = self._mask_points
        if not box or len(points) < 2:
            return
        ox, oy, dw, dh = box
        coords = [(ox + x * dw, oy + y * dh) for x, y in points]
        colour = ACCENT if self._mask_edit else "#7a8697"
        closed = len(points) >= 3
        sequence = coords + ([coords[0]] if closed else [])
        flat = [value for point in sequence for value in point]
        if len(flat) >= 4:
            self.preview_canvas.create_line(*flat, fill=colour, width=2)
        if self._mask_edit:
            for x, y in coords:
                self.preview_canvas.create_oval(x - 6, y - 6, x + 6, y + 6,
                                               fill=ACCENT, outline="#16181c")

    # ---------- контур маски ----------
    def _mask_path(self, src: Path) -> Path:
        """Контур живёт во временной папке и удаляется при закрытии программы."""
        folder = Path(tempfile.gettempdir()) / "krasivo-masks"
        folder.mkdir(exist_ok=True)
        key = hashlib.sha1(str(src.resolve()).encode("utf-8")).hexdigest()[:16]
        return folder / f"{key}.json"

    def _saved_polygon(self, src: Path):
        # В пределах окна свежая правка важнее временной копии на диске.
        current = vars(self).get("_pending_polygons", {}).get(src)
        if current is not None:
            return list(current)
        try:
            data = json.loads(self._mask_path(src).read_text("utf-8"))
            points = data.get("polygon") if isinstance(data, dict) else None
            if isinstance(points, list) and len(points) >= 3:
                polygon = [(float(x), float(y)) for x, y in points]
                if all(0 <= x <= 1 and 0 <= y <= 1 for x, y in polygon):
                    return polygon
        except (OSError, TypeError, ValueError, OverflowError):
            pass
        return None

    def _load_mask_polygon(self, src: Path) -> None:
        self._mask_source = src
        self.mask_polygon = self._saved_polygon(src)
        self._mask_points = list(self.mask_polygon or [])
        self._fast_token = getattr(self, "_fast_token", 0) + 1

    def _save_mask_polygon(self, src: Path) -> bool:
        if not self.mask_polygon:
            return False
        self._mask_source = src
        pending = vars(self).setdefault("_pending_polygons", {})
        pending[src] = list(self.mask_polygon)
        try:
            self._mask_path(src).write_text(
                json.dumps({"polygon": self.mask_polygon}, ensure_ascii=False), "utf-8")
        except OSError as exc:
            self.log_line(i18n.translate("Не удалось сохранить контур. Правка осталась в памяти окна") + f" — {exc}")
            return False
        pending.pop(src, None)
        return True

    def _polygon_owner(self):
        # Показанный результат принадлежит исходнику, даже если выделена другая строка.
        shown = getattr(self, "_preview_src", None)
        src = vars(self).get("_result_sources", {}).get(shown, shown)
        if src in self.files and src not in self.results:
            return src
        return next((f for f in reversed(self.files)
                     if f not in self.results and core.kind_of(f) == "video"), None)

    def _clean_temp(self) -> None:
        """Убирает временные файлы масок и кадров — при закрытии программы."""
        folder = Path(tempfile.gettempdir())
        for pattern in ("krasivo-mask-*", "krasivo-preview-*", "krasivo-base-*",
                        "krasivo-fast-*", "krasivo-contour-*", "krasivo-raw-*",
                        "krasivo-preview-audio-*", "krasivo-colorgrade-*"):
            for path in folder.glob(pattern):
                try:
                    path.unlink()
                except OSError:
                    pass
        for path in folder.glob("krasivo-colorgrade-*"):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
        masks = folder / "krasivo-masks"
        if masks.exists():
            for path in masks.glob("*.json"):
                try:
                    path.unlink()
                except OSError:
                    pass
            try:
                masks.rmdir()
            except OSError:
                pass

    def _on_close(self) -> None:
        self._stop_preview_playback(refresh=False)
        downloader = getattr(self, "downloader_win", None)
        if downloader is not None:
            try:
                downloader.shutdown()
            except tk.TclError:
                pass
        if hasattr(self, "enhance_page"):
            self.enhance_page.shutdown()
        self._save_settings()
        try:
            self._clean_temp()
        finally:
            self.root.destroy()

    def _reset_all(self) -> None:
        """«Сброс»: все настройки как при первом запуске.

        Файлы в списке и язык интерфейса не трогаем — только настройки.
        """
        if not messagebox.askyesno(TITLE, i18n.translate("Сбросить все настройки?")):
            return
        # звук
        self.var_peaknorm.set(True)
        self.slider_volume.set(0)
        self._on_volume()
        self.var_eqpreset.set(i18n.translate("Плоско"))
        self._set_eq([0.0] * len(core.EQ_BANDS))
        self.var_strength.set("Средне")
        self.var_format.set(i18n.translate(list(FORMATS)[0]))
        for var in (self.var_denoise, self.var_deess, self.var_parasites,
                    self.var_stereo):
            var.set(True)
        self.var_eq.set(False)
        # видео
        self.var_vpreset.set("mp4")
        self.var_vsize.set("1000")
        self._vsize_last = "1000"
        self._vpasses_last = "1"
        self.var_vpasses.set("1")
        self.var_encoder.set(i18n.translate(list(vcore.ENCODERS)[0]))
        self.var_vscan.set(i18n.translate(vcore.SCANS[0]))
        self.var_fps.set(vcore.FPS_SOURCE)
        self.var_fps_custom.set("")
        self.var_fps_method.set(vcore.FPS_METHOD_DEFAULT)
        self.var_vformat.set("MP4")
        self.var_vbitrate.set(i18n.translate("Авто (исходник)"))
        self.var_audio_format.set(vcore.AUDIO_DEFAULT_FORMAT)
        self.var_audio_bitrate.set(vcore.AUDIO_DEFAULT_BITRATE)
        self.var_audio_rate.set(vcore.AUDIO_DEFAULT_RATE)
        self.var_audio_channels.set(i18n.translate(vcore.AUDIO_DEFAULT_CHANNELS))
        self._audio_bitrate_backup = vcore.AUDIO_DEFAULT_BITRATE
        for key, slider in self.slider_widgets.items():
            slider.set(0)
            self._on_slider(key, refresh=False)
        self._reset_wb(silent=True)
        self._studio_grade = cstudio.fresh()
        self._person_grade = None
        self._grade_by_file = {}
        self._default_grade = self._copy_grade_entry(self._capture_current_grade())
        self._update_color_studio_button()
        # хромакей и маски: выключение сбрасывает контур и цвет с пипетки
        self.var_chroma.set(False)
        self.var_dmask.set(False)
        self.var_smask.set(False)
        self.var_maskmode.set(vcore.MASK_BACKGROUND)
        self.mask_polygon = None
        self.pick_color = None
        for key, value in (("feather", 25), ("border", 0)):
            if key in self.mask_sliders:
                self.mask_sliders[key].set(value)
                self._on_mask_slider(key, refresh=False)
        self._on_video_preset()
        self._apply_mask_locks()
        self._update_mask_mode_ui()
        self._update_video_plan()
        self.enhance_page.reset_defaults()
        downloader = getattr(self, "downloader_win", None)
        if downloader is not None:
            try:
                downloader.reset_defaults()
            except tk.TclError:
                pass
        self._downloader_prefs = {}
        self._redraw_analysis()
        self._refresh_preview_soon()
        if not self.var_auto.get():
            self.var_auto.set(True)
        elif not apply_auto_shortcuts(True):
            self.log_line(i18n.translate(
                "Не удалось изменить ярлыки автоконвертера."))
        self.log_line("Настройки сброшены к заводским.")

    def _toggle_mask_edit(self) -> None:
        if self._mask_edit:
            self._finish_mask_edit()
            return
        src = self._current_video_file()
        if src is None:
            messagebox.showinfo(TITLE, i18n.translate("Сначала выберите видеофайл."))
            return
        src = self._polygon_owner()
        if src is None:
            return
        if vars(self).get("_mask_source") != src:
            self._load_mask_polygon(src)
        if src != getattr(self, "_preview_src", None):
            # Редактировать только поверх своего кадра, не поверх результата.
            self.tree.selection_set(str(src))
            self._update_video_plan()
        self._mask_edit_src = src
        self._mask_edit = True
        self._mask_points = list(self.mask_polygon or [])
        if len(self._mask_points) < 3:
            self.hint_mask.configure(text=i18n.translate("ищу экран…"))
            self.root.update_idletasks()
            try:
                found = vcore.screen_contour(src, filters=self._preview_filters())
            except Exception:                          # noqa: BLE001
                found = []
            if found:
                self._mask_points = found
        self._mask_drag_index = None
        self.btn_mask.configure(text=i18n.translate("Сохранить маску"))
        self.hint_mask.configure(text=i18n.translate(
            "Кликайте по краю экрана, ПКМ — убрать точку"))
        if self._mask_points:
            self._fast_mask_refresh()
        else:
            self._draw_preview()

    def _current_box(self) -> tuple[float, float, float, float] | None:
        """Рамка картинки в координатах холста — всегда по текущему размеру."""
        c = self.preview_canvas
        path = getattr(self, "_preview_path", None)
        if not path or not Path(path).exists():
            return self._preview_box
        try:
            with Image.open(path) as image:
                iw, ih = image.size
        except OSError:
            return self._preview_box
        w, h = max(c.winfo_width(), 60), max(c.winfo_height(), 40)
        scale = min(w / iw, h / ih)
        dw, dh = max(1, int(iw * scale)), max(1, int(ih * scale))
        return (w - dw) / 2, (h - dh) / 2, dw, dh

    def _canvas_point(self, event) -> tuple[float, float] | None:
        box = self._current_box()
        if not box:
            return None
        ox, oy, dw, dh = box
        nx = (event.x - ox) / max(dw, 1)
        ny = (event.y - oy) / max(dh, 1)
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def _mask_click(self, event) -> None:
        if getattr(self, "_wb_pick_mode", False):
            self._pick_white_balance(event)
            return
        if getattr(self, "_pick_mode", False):
            self._pick_click(event)
            return
        if not self._mask_edit:
            return
        point = self._canvas_point(event)
        if point is None:
            return
        box = self._current_box()
        ox, oy, dw, dh = box
        for index, (px, py) in enumerate(self._mask_points):
            if abs(ox + px * dw - event.x) < 12 and abs(oy + py * dh - event.y) < 12:
                self._mask_drag_index = index
                return
        # клик рядом с линией — вставляем новый узел в это место
        if len(self._mask_points) >= 3:
            nodes = [(ox + x * dw, oy + y * dh) for x, y in self._mask_points]
            for index in range(len(nodes)):
                x1, y1 = nodes[index]
                x2, y2 = nodes[(index + 1) % len(nodes)]
                dx, dy = x2 - x1, y2 - y1
                length2 = dx * dx + dy * dy
                if length2 <= 0:
                    continue
                t = max(0.0, min(1.0, ((event.x - x1) * dx + (event.y - y1) * dy) / length2))
                if math.hypot(event.x - (x1 + t * dx), event.y - (y1 + t * dy)) < 10:
                    self._mask_points.insert(index + 1, point)
                    self._draw_preview()
                    self._schedule_fast_mask()
                    return
        self._mask_points.append(point)
        self._draw_preview()
        self._schedule_fast_mask()

    def _mask_drag(self, event) -> None:
        if not self._mask_edit or self._mask_drag_index is None:
            return
        point = self._canvas_point(event)
        if point is None:
            return
        self._mask_points[self._mask_drag_index] = point
        self._draw_preview()
        self._schedule_fast_mask()

    def _mask_release(self, _event) -> None:
        self._mask_drag_index = None

    def _mask_right_click(self, event) -> None:
        if not self._mask_edit or not self._mask_points:
            return
        box = self._current_box()
        if not box:
            return
        ox, oy, dw, dh = box
        best, distance = None, 18.0
        for index, (px, py) in enumerate(self._mask_points):
            dx, dy = ox + px * dw - event.x, oy + py * dh - event.y
            length = math.hypot(dx, dy)
            if length < distance:
                best, distance = index, length
        if best is not None:
            self._mask_points.pop(best)
            self._draw_preview()
            self._schedule_fast_mask()

    def _on_dmask_change(self) -> None:
        if self.var_dmask.get() and not self.var_chroma.get():
            self.var_dmask.set(False)
            self._update_video_plan()
            return
        if self.var_dmask.get() and self.var_smask.get():
            self.var_smask.set(False)
        self._finish_mask_edit()
        self._apply_mask_locks()
        self._update_video_plan()
        self._refresh_preview_soon()
        if self.var_dmask.get() and not getattr(self, "_suppress_mask_dialog", False):
            self._open_mask_mode_dialog()

    def _on_smask_change(self) -> None:
        if self.var_smask.get():
            if not self.var_chroma.get():
                self.var_smask.set(False)
                self._update_video_plan()
                return
            if self.var_dmask.get():
                self.var_dmask.set(False)
            src = self._polygon_owner()
            if src is not None:
                self._load_mask_polygon(src)
                if not self.mask_polygon:
                    self.mask_polygon = self._default_polygon()
                    self._save_mask_polygon(src)
            self.log_line(i18n.translate("Статическая маска включена."))
        else:
            self._finish_mask_edit()
            self.mask_polygon = None
        self._apply_mask_locks()
        self._update_video_plan()
        self._refresh_preview_soon()

    @staticmethod
    def _default_polygon() -> list[tuple[float, float]]:
        """Маска по умолчанию — прямоугольник с отступом 5 % от края."""
        return [(0.05, 0.05), (0.95, 0.05), (0.95, 0.95), (0.05, 0.95)]

    def _on_mask_slider(self, key: str, refresh: bool = True) -> None:
        value = int(self.mask_sliders[key].get())
        if key == "feather":
            self.mask_labels[key].configure(
                text=f"Растушёвка: {value / 100 * 30:g} px",
                fg=TEXT if value else MUTED)
        else:
            self.mask_labels[key].configure(
                text=f"Граница: {value:+d}" if value else "Граница: 0",
                fg=TEXT if value else MUTED)
        if refresh:
            self._update_video_plan()
            self._schedule_fast_mask(80)

    def _mask_pixels(self) -> tuple[float, int]:
        """Значения ползунков в пикселях для обработчика."""
        feather = int(self.mask_sliders["feather"].get()) / 100 * 30
        border = int(self.mask_sliders["border"].get())
        return round(feather, 1), border

    def _reset_pick(self) -> None:
        """Сброс цвета, взятого пипеткой — снова средний по экрану."""
        self.pick_color = None
        self.swatch.configure(bg=PANEL2)
        self.log_line("Цвет пипетки сброшен — беру средний цвет экрана.")
        self._schedule_fast_mask(60)

    def _toggle_pick(self) -> None:
        """Пипетка: следующий клик по кадру берёт цвет заливки."""
        if not self.var_chroma.get():
            return
        if getattr(self, "_wb_pick_mode", False):
            self._wb_pick_mode = False
            self._refresh_wb_controls()
        self._pick_mode = not getattr(self, "_pick_mode", False)
        self.btn_pick.configure(image=(self._pipette_active if self._pick_mode
                                       else self._pipette_normal),
                                bg=ACCENT if self._pick_mode else PANEL2,
                                fg="#16181c" if self._pick_mode else TEXT)

    def _pick_click(self, event) -> None:
        point = self._canvas_point(event)
        base = getattr(self, "_preview_base", None) or getattr(self, "_preview_path", None)
        if point is None or not base or not Path(base).exists():
            return
        try:
            with Image.open(base) as image:
                width, height = image.size
                px = min(width - 1, max(0, int(point[0] * (width - 1))))
                py = min(height - 1, max(0, int(point[1] * (height - 1))))
                red, green, blue = image.convert("RGB").getpixel((px, py))
        except OSError:
            return
        self.pick_color = (red, green, blue)
        self._pick_mode = False
        self.btn_pick.configure(image=self._pipette_normal, bg=PANEL2, fg=TEXT)
        self.swatch.configure(bg="#%02x%02x%02x" % (red, green, blue))
        self.log_line(f"Цвет заливки: R{red} G{green} B{blue}")
        self._schedule_fast_mask(60)

    def _refresh_wb_controls(self) -> None:
        """Показывает, активна ли пипетка баланса белого и есть ли поправка."""
        btn = getattr(self, "btn_wb", None)
        if btn is None:
            return
        picking = bool(getattr(self, "_wb_pick_mode", False))
        active = bool(getattr(self, "_wb_gains", None))
        btn.configure(image=(self._pipette_active if picking else self._pipette_normal),
                      bg=ACCENT if picking else PANEL2)
        reset = getattr(self, "btn_wb_reset", None)
        if reset is not None:
            reset.configure(state="normal" if active else "disabled",
                            fg=ACCENT_HOVER if active else MUTED)
        state = getattr(self, "lbl_wb_state", None)
        if state is not None:
            if picking:
                state.configure(text=i18n.translate("Кликните по серому или белому участку кадра"),
                                fg=ACCENT_HOVER)
            elif active:
                g = self._wb_gains or (1.0, 1.0, 1.0)
                state.configure(text=i18n.translate(
                                    f"по точке · множители {g[0]:.2f} / {g[1]:.2f} / {g[2]:.2f}"),
                                fg=GREEN)
            else:
                state.configure(text=i18n.translate("нейтрально · можно выбрать точку"),
                                fg=MUTED)

    def _toggle_wb_pick(self) -> None:
        """Пипетка баланса белого: следующий клик по кадру берёт нейтраль."""
        if not getattr(self, "_preview_path", None) and not getattr(self, "_preview_src", None):
            messagebox.showinfo(TITLE, i18n.translate(
                "Сначала выберите видео — появится кадр для выбора точки."))
            return
        if not getattr(self, "_wb_pick_mode", False) and getattr(self, "_pick_mode", False):
            self._pick_mode = False
            if hasattr(self, "btn_pick"):
                self.btn_pick.configure(image=self._pipette_normal, bg=PANEL2, fg=TEXT)
        self._wb_pick_mode = not getattr(self, "_wb_pick_mode", False)
        self._refresh_wb_controls()
        if self._wb_pick_mode:
            self.log_line("Баланс белого: кликните по нейтральному серому или белому участку кадра.")

    def _reset_wb(self, silent: bool = False) -> None:
        had = bool(getattr(self, "_wb_gains", None)) or bool(getattr(self, "_wb_pick_mode", False))
        self._wb_gains = None
        self._wb_pick_mode = False
        self._refresh_wb_controls()
        if hasattr(self, "_update_color_studio_button"):
            self._update_color_studio_button()
        if not silent:
            if had:
                self.log_line("Баланс белого сброшен — цвет как у исходника.")
            if getattr(self, "mode", "") == "video":
                self._update_video_plan()

    def _pick_white_balance(self, event) -> None:
        point = self._canvas_point(event)
        src = getattr(self, "_preview_src", None)
        if point is None or src is None:
            return
        raw = Path(tempfile.gettempdir()) / f"krasivo-wb-{os.getpid()}.png"
        try:
            if not vcore.frame(src, raw, at=getattr(self, "_preview_at", None),
                               filters="", width=960):
                raise RuntimeError("кадр не прочитан")
            with Image.open(raw) as image:
                width, height = image.size
                px = min(width - 1, max(0, int(point[0] * (width - 1))))
                py = min(height - 1, max(0, int(point[1] * (height - 1))))
                rgb = image.convert("RGB").getpixel((px, py))
            gains = cgrade.white_balance_gains(rgb)
        except Exception as exc:                        # noqa: BLE001
            self.log_line(f"Баланс белого: не удалось прочитать точку ({exc}).")
            return
        if gains is None:
            self.log_line("Баланс белого: точка слишком тёмная — выберите более светлый серый или белый участок.")
            self.root.bell()
            return
        self._wb_gains = gains
        self._wb_pick_mode = False
        self._refresh_wb_controls()
        if hasattr(self, "_update_color_studio_button"):
            self._update_color_studio_button()
        self.log_line(
            "Баланс белого по точке: R{r} G{g} B{b} → множители {gr:.2f} / {gg:.2f} / {gb:.2f}".format(
                r=rgb[0], g=rgb[1], b=rgb[2], gr=gains[0], gg=gains[1], gb=gains[2]))
        self._update_video_plan()

    def _on_chroma_change(self) -> None:
        """Выключили хромакей — маски и цвет сбрасываются."""
        if not self.var_chroma.get():
            self.var_dmask.set(False)
            self.var_smask.set(False)
            self.mask_polygon = None
            self.pick_color = None
            self._finish_mask_edit()
            self.log_line("Хромакей выключен — маски сброшены.")
        self._apply_mask_locks()
        self._update_video_plan()
        self._refresh_preview_soon()

    def _apply_mask_locks(self) -> None:
        """Маски доступны только при включённом хромакее."""
        chroma = bool(self.var_chroma.get())
        for toggle in (self.toggle_dmask, self.toggle_smask):
            toggle.set_enabled(chroma)
        can_edit = chroma and bool(self.var_smask.get())
        masks_on = chroma and (bool(self.var_dmask.get()) or bool(self.var_smask.get()))
        for slider in getattr(self, "mask_sliders", {}).values():
            slider.set_enabled(masks_on)
        for label in getattr(self, "mask_labels", {}).values():
            label.configure(fg=TEXT if masks_on else MUTED)
        if hasattr(self, "btn_mask"):
            self.btn_mask.configure(state="normal" if can_edit else "disabled",
                                    fg=TEXT if can_edit else MUTED)
        if hasattr(self, "btn_pick"):
            self.btn_pick.configure(state="normal" if chroma else "disabled",
                                    fg=TEXT if chroma else MUTED,
                                    image=(self._pipette_off if not chroma else
                                           (self._pipette_active
                                            if getattr(self, "_pick_mode", False)
                                            else self._pipette_normal)))
        if hasattr(self, "btn_mask_mode"):
            self.btn_mask_mode.configure(state="normal" if chroma else "disabled",
                                         fg=TEXT if chroma else MUTED)
        self._update_ai_effort_ui()

    def _mask_mode_title(self, mode: str) -> str:
        title = MASK_MODE_TITLES.get(mode, MASK_MODE_TITLES[vcore.MASK_BACKGROUND])
        return i18n.translate(title)

    def _update_mask_mode_ui(self) -> None:
        mode = self.var_maskmode.get()
        if mode not in vcore.MASK_MODES:
            mode = vcore.MASK_BACKGROUND
            self.var_maskmode.set(mode)
        if hasattr(self, "btn_mask_mode"):
            self.btn_mask_mode.configure(text=self._mask_mode_title(mode))
        self._update_ai_effort_ui()

    def _on_ai_effort(self) -> None:
        self._refresh_preview_soon()

    def _update_ai_effort_ui(self) -> None:
        active = (bool(self.var_chroma.get())
                  and self.var_maskmode.get() == vcore.MASK_MEDIAPIPE)
        state = "normal" if active else "disabled"
        for name in ("radio_ai_normal", "radio_ai_thorough"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.configure(state=state)

    def _set_mask_mode(self, mode: str) -> None:
        if mode not in vcore.MASK_MODES:
            return
        self.var_maskmode.set(mode)
        self._update_mask_mode_ui()
        self._update_video_plan()
        self._refresh_preview_soon()

    @staticmethod
    def _ai_status_text(code: str) -> str:
        return {
            "ready": "✓ AI готов: модель на месте",
            "no_model": "⚠ Нужна модель (~244 КБ) — нажмите «Скачать модель»",
            "no_lib": "✗ Модуль MediaPipe не найден в этой сборке",
            "corrupt": "⚠ Файл модели повреждён — нажмите «Перекачать модель»",
            "error": "⚠ Ошибка проверки AI",
        }.get(code, "⚠ AI недоступен")

    @staticmethod
    def _rvm_status_text(code: str) -> str:
        return {
            "ready": "✓ RVM готов: модель на месте",
            "no_model": "⚠ Нужна модель RVM (~15 МБ) — нажмите «Скачать модель»",
            "no_lib": "✗ Модуль OpenCV DNN не найден в этой сборке",
            "corrupt": "⚠ Файл модели RVM повреждён — нажмите «Перекачать модель»",
            "error": "⚠ Ошибка проверки RVM",
        }.get(code, "⚠ RVM недоступен")

    @staticmethod
    def _rvm_resnet_status_text(code: str) -> str:
        return {
            "ready": "✓ RVM ResNet50 готов: модель на месте",
            "no_model": "⚠ Нужна модель RVM ResNet50 (~108 МБ) — нажмите «Скачать модель»",
            "no_lib": "✗ Модуль OpenCV DNN не найден в этой сборке",
            "corrupt": "⚠ Файл модели RVM ResNet50 повреждён — нажмите «Перекачать модель»",
            "error": "⚠ Ошибка проверки RVM ResNet50",
        }.get(code, "⚠ RVM ResNet50 недоступен")

    def _refresh_ai_status(self) -> None:
        win = getattr(self, "mask_mode_win", None)
        if win is None or not win.winfo_exists():
            return
        label = getattr(self, "_mask_ai_status", None)
        if label is None or not label.winfo_exists():
            return
        state = mask_engines.status()
        kind = getattr(self, "_mask_dl_kind", "mediapipe")
        if self._mask_dl_running and kind == "mediapipe":
            label.configure(text=i18n.translate("Скачиваю модель…"), fg=BLUE)
        else:
            label.configure(text=i18n.translate(self._ai_status_text(state["code"])),
                            fg=GREEN if state["ready"] else ORANGE)
        path_label = getattr(self, "_mask_ai_path", None)
        if path_label is not None and path_label.winfo_exists():
            parts = [f"{i18n.translate('Модель:')} {state['path']}"]
            if state["code"] in ("no_lib", "error") and state["detail"]:
                parts.append(state["detail"][:300])
            path_label.configure(text="\n".join(parts))
        download = getattr(self, "_mask_ai_download_btn", None)
        if download is not None and download.winfo_exists():
            if state["runtime"] and not self._mask_dl_running:
                if state["code"] == "ready":
                    download.configure(state="disabled",
                                       text=i18n.translate("Модель уже есть"))
                elif state["code"] == "corrupt":
                    download.configure(state="normal",
                                       text=i18n.translate("Перекачать модель"))
                elif state["code"] == "no_model":
                    download.configure(state="normal",
                                       text=i18n.translate("Скачать модель"))
                else:
                    download.configure(state="disabled",
                                       text=i18n.translate("Скачать модель"))
            else:
                download.configure(state="disabled",
                                   text=i18n.translate("Скачать модель"))
        check = getattr(self, "_mask_ai_check_btn", None)
        if check is not None and check.winfo_exists():
            check.configure(state="disabled" if self._mask_dl_running else "normal")
        apply_btn = getattr(self, "_mask_ai_apply_btn", None)
        if apply_btn is not None and apply_btn.winfo_exists():
            apply_btn.configure(state="disabled" if self._mask_dl_running else "normal")
        self._refresh_rvm_status()
        self._refresh_rvm_resnet_status()

    def _refresh_rvm_status(self) -> None:
        win = getattr(self, "mask_mode_win", None)
        if win is None or not win.winfo_exists():
            return
        label = getattr(self, "_mask_rvm_status", None)
        if label is None or not label.winfo_exists():
            return
        state = mask_engines.rvm_status()
        kind = getattr(self, "_mask_dl_kind", "mediapipe")
        if self._mask_dl_running and kind == "rvm":
            label.configure(text=i18n.translate("Скачиваю модель…"), fg=BLUE)
        else:
            label.configure(text=i18n.translate(self._rvm_status_text(state["code"])),
                            fg=GREEN if state["ready"] else ORANGE)
        path_label = getattr(self, "_mask_rvm_path", None)
        if path_label is not None and path_label.winfo_exists():
            parts = [f"{i18n.translate('Модель:')} {state['path']}"]
            if state["code"] in ("no_lib", "error") and state["detail"]:
                parts.append(state["detail"][:300])
            path_label.configure(text="\n".join(parts))
        download = getattr(self, "_mask_rvm_download_btn", None)
        if download is not None and download.winfo_exists():
            if state["runtime"] and not self._mask_dl_running:
                if state["code"] == "ready":
                    download.configure(state="disabled",
                                       text=i18n.translate("Модель уже есть"))
                elif state["code"] == "corrupt":
                    download.configure(state="normal",
                                       text=i18n.translate("Перекачать модель"))
                elif state["code"] == "no_model":
                    download.configure(state="normal",
                                       text=i18n.translate("Скачать модель"))
                else:
                    download.configure(state="disabled",
                                       text=i18n.translate("Скачать модель"))
            else:
                download.configure(state="disabled",
                                   text=i18n.translate("Скачать модель"))
        check = getattr(self, "_mask_rvm_check_btn", None)
        if check is not None and check.winfo_exists():
            check.configure(state="disabled" if self._mask_dl_running else "normal")

    def _refresh_rvm_resnet_status(self) -> None:
        win = getattr(self, "mask_mode_win", None)
        if win is None or not win.winfo_exists():
            return
        label = getattr(self, "_mask_rvm_resnet_status", None)
        if label is None or not label.winfo_exists():
            return
        state = mask_engines.rvm_resnet_status()
        kind = getattr(self, "_mask_dl_kind", "mediapipe")
        if self._mask_dl_running and kind == "rvm_resnet":
            label.configure(text=i18n.translate("Скачиваю модель…"), fg=BLUE)
        else:
            label.configure(
                text=i18n.translate(self._rvm_resnet_status_text(state["code"])),
                fg=GREEN if state["ready"] else ORANGE)
        path_label = getattr(self, "_mask_rvm_resnet_path", None)
        if path_label is not None and path_label.winfo_exists():
            parts = [f"{i18n.translate('Модель:')} {state['path']}"]
            if state["code"] in ("no_lib", "error") and state["detail"]:
                parts.append(state["detail"][:300])
            path_label.configure(text="\n".join(parts))
        download = getattr(self, "_mask_rvm_resnet_download_btn", None)
        if download is not None and download.winfo_exists():
            if state["runtime"] and not self._mask_dl_running:
                if state["code"] == "ready":
                    download.configure(state="disabled",
                                       text=i18n.translate("Модель уже есть"))
                elif state["code"] == "corrupt":
                    download.configure(state="normal",
                                       text=i18n.translate("Перекачать модель"))
                elif state["code"] == "no_model":
                    download.configure(state="normal",
                                       text=i18n.translate("Скачать модель"))
                else:
                    download.configure(state="disabled",
                                       text=i18n.translate("Скачать модель"))
            else:
                download.configure(state="disabled",
                                   text=i18n.translate("Скачать модель"))
        check = getattr(self, "_mask_rvm_resnet_check_btn", None)
        if check is not None and check.winfo_exists():
            check.configure(state="disabled" if self._mask_dl_running else "normal")

    def _mask_mode_dialog_closed(self) -> None:
        win = getattr(self, "mask_mode_win", None)
        self.mask_mode_win = None
        self._mask_dl_apply_after = False
        if win is not None:
            try:
                if win.winfo_exists():
                    win.destroy()
            except tk.TclError:
                pass

    def _open_mask_mode_dialog(self) -> None:
        win = getattr(self, "mask_mode_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        title = i18n.translate("Способ маски")
        self.mask_mode_win = None
        win, body, footer = self._dialog(title, 700, 940, modal=True,
                                         on_close=self._mask_mode_dialog_closed)
        self.mask_mode_win = win
        self._mask_dialog_choice = tk.StringVar(value=self.var_maskmode.get())
        intro = tk.Label(
            body,
            text=i18n.translate(
                "Как программа будет искать человека на кадре. Способ влияет только "
                "на динамическую маску; выбор запоминается."),
            bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left", wraplength=630)
        intro.pack(anchor="w", pady=(0, 12))
        modes = (
            (vcore.MASK_HEURISTIC,
             "Быстро, без обучения: экран ищется по зелёному. Может ошибаться на "
             "зелёной одежде и в тенях."),
            (vcore.MASK_BACKGROUND,
             "Строит модель фона по кадрам и ищет человека по движению. Лучше при "
             "неровном свете; стартует несколько секунд."),
            (vcore.MASK_MEDIAPIPE,
             "Нейросеть находит человека по кадру. Не зависит от цвета экрана и "
             "теней. Модель (~244 КБ) скачивается один раз."),
            (vcore.MASK_RVM,
             "Медленная нейросеть RVM лучше держит кисти и руки; кадры считает "
             "последовательно. Модель (~15 МБ) скачивается один раз."),
            (vcore.MASK_RVM_RESNET,
             "Та же RVM, но ResNet50: максимальное качество и ещё медленнее. "
             "Модель (~108 МБ) скачивается один раз."),
        )
        for mode, description in modes:
            row = tk.Frame(body, bg=PANEL)
            row.pack(fill="x", pady=(0, 8))
            tk.Radiobutton(
                row, text=self._mask_mode_title(mode), variable=self._mask_dialog_choice,
                value=mode, bg=PANEL, fg=TEXT, activebackground=PANEL,
                activeforeground=TEXT, selectcolor=PANEL2, highlightthickness=0, bd=0,
                font=("Segoe UI", 10, "bold"), anchor="w", justify="left",
                padx=0).pack(anchor="w")
            tk.Label(row, text=i18n.translate(description), bg=PANEL, fg=MUTED,
                     font=("Segoe UI", 9), justify="left", wraplength=620).pack(
                         anchor="w", padx=(22, 0))
        ai_box = tk.Frame(body, bg=PANEL2, padx=12, pady=10)
        ai_box.pack(fill="x", pady=(6, 0))
        tk.Label(ai_box, text="AI MediaPipe", bg=PANEL2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self._mask_ai_status = tk.Label(
            ai_box, text=i18n.translate("Проверяю AI…"), bg=PANEL2, fg=MUTED,
            font=("Segoe UI", 9), justify="left", wraplength=610)
        self._mask_ai_status.pack(anchor="w", pady=(4, 0))
        self._mask_ai_path = tk.Label(
            ai_box, text="", bg=PANEL2, fg=DIM, font=("Segoe UI", 8),
            justify="left", wraplength=610)
        self._mask_ai_path.pack(anchor="w", pady=(2, 0))
        ai_buttons = tk.Frame(ai_box, bg=PANEL2)
        ai_buttons.pack(anchor="w", pady=(7, 0))
        self._mask_ai_check_btn = tk.Button(
            ai_buttons, text=i18n.translate("Проверить"), relief="flat", bd=0,
            bg=PANEL, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=10, pady=2, cursor="hand2",
            command=self._refresh_ai_status)
        self._mask_ai_check_btn.pack(side="left")
        self._mask_ai_download_btn = tk.Button(
            ai_buttons, text=i18n.translate("Скачать модель"), relief="flat", bd=0,
            bg=PANEL, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=10, pady=2, cursor="hand2",
            command=lambda: self._start_ai_download(apply_after=False))
        self._mask_ai_download_btn.pack(side="left", padx=(8, 0))
        tk.Label(
            ai_box,
            text=i18n.translate("В этом окне доступ к сети нужен по кнопке "
                                "«Скачать модель»; модель проверяется по SHA-256."),
            bg=PANEL2, fg=DIM, font=("Segoe UI", 8), justify="left",
            wraplength=610).pack(anchor="w", pady=(6, 0))
        rvm_box = tk.Frame(body, bg=PANEL2, padx=12, pady=10)
        rvm_box.pack(fill="x", pady=(8, 0))
        tk.Label(rvm_box, text="AI RVM (медленная)", bg=PANEL2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self._mask_rvm_status = tk.Label(
            rvm_box, text=i18n.translate("Проверяю RVM…"), bg=PANEL2, fg=MUTED,
            font=("Segoe UI", 9), justify="left", wraplength=610)
        self._mask_rvm_status.pack(anchor="w", pady=(4, 0))
        self._mask_rvm_path = tk.Label(
            rvm_box, text="", bg=PANEL2, fg=DIM, font=("Segoe UI", 8),
            justify="left", wraplength=610)
        self._mask_rvm_path.pack(anchor="w", pady=(2, 0))
        rvm_buttons = tk.Frame(rvm_box, bg=PANEL2)
        rvm_buttons.pack(anchor="w", pady=(7, 0))
        self._mask_rvm_check_btn = tk.Button(
            rvm_buttons, text=i18n.translate("Проверить"), relief="flat", bd=0,
            bg=PANEL, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=10, pady=2, cursor="hand2",
            command=self._refresh_ai_status)
        self._mask_rvm_check_btn.pack(side="left")
        self._mask_rvm_download_btn = tk.Button(
            rvm_buttons, text=i18n.translate("Скачать модель"), relief="flat", bd=0,
            bg=PANEL, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=10, pady=2, cursor="hand2",
            command=lambda: self._start_rvm_download(apply_after=False))
        self._mask_rvm_download_btn.pack(side="left", padx=(8, 0))
        tk.Label(
            rvm_box,
            text=i18n.translate("RVM считает кадры последовательно и медленнее "
                                "MediaPipe; зато лучше держит руки."),
            bg=PANEL2, fg=DIM, font=("Segoe UI", 8), justify="left",
            wraplength=610).pack(anchor="w", pady=(6, 0))
        rn_box = tk.Frame(body, bg=PANEL2, padx=12, pady=10)
        rn_box.pack(fill="x", pady=(8, 0))
        tk.Label(rn_box, text="AI RVM ResNet50 (максимальное качество)",
                 bg=PANEL2, fg=ACCENT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self._mask_rvm_resnet_status = tk.Label(
            rn_box, text=i18n.translate("Проверяю RVM ResNet50…"), bg=PANEL2,
            fg=MUTED, font=("Segoe UI", 9), justify="left", wraplength=610)
        self._mask_rvm_resnet_status.pack(anchor="w", pady=(4, 0))
        self._mask_rvm_resnet_path = tk.Label(
            rn_box, text="", bg=PANEL2, fg=DIM, font=("Segoe UI", 8),
            justify="left", wraplength=610)
        self._mask_rvm_resnet_path.pack(anchor="w", pady=(2, 0))
        rn_buttons = tk.Frame(rn_box, bg=PANEL2)
        rn_buttons.pack(anchor="w", pady=(7, 0))
        self._mask_rvm_resnet_check_btn = tk.Button(
            rn_buttons, text=i18n.translate("Проверить"), relief="flat", bd=0,
            bg=PANEL, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=10, pady=2, cursor="hand2",
            command=self._refresh_ai_status)
        self._mask_rvm_resnet_check_btn.pack(side="left")
        self._mask_rvm_resnet_download_btn = tk.Button(
            rn_buttons, text=i18n.translate("Скачать модель"), relief="flat", bd=0,
            bg=PANEL, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            font=("Segoe UI", 8), padx=10, pady=2, cursor="hand2",
            command=lambda: self._start_rvm_resnet_download(apply_after=False))
        self._mask_rvm_resnet_download_btn.pack(side="left", padx=(8, 0))
        tk.Label(
            rn_box,
            text=i18n.translate("ResNet50 — та же RVM, но тяжелее и примерно "
                                "в 2,4 раза медленнее MobileNetV3; модель ~108 МБ."),
            bg=PANEL2, fg=DIM, font=("Segoe UI", 8), justify="left",
            wraplength=610).pack(anchor="w", pady=(6, 0))
        self._mask_ai_apply_btn = self._outline_button(
            footer, i18n.translate("Применить"), self._mask_mode_apply)
        self._mask_ai_apply_btn.master.pack(side="right", padx=(0, 8))
        win.after(20, self._refresh_ai_status)

    def _mask_mode_apply(self) -> None:
        choice = self._mask_dialog_choice.get()
        if choice not in vcore.MASK_MODES:
            choice = vcore.MASK_BACKGROUND
        if choice == vcore.MASK_MEDIAPIPE:
            state = mask_engines.status()
            if not state["runtime"]:
                messagebox.showwarning(
                    TITLE, i18n.translate(
                        "В этой сборке нет модуля MediaPipe — AI-режим недоступен."))
                self._refresh_ai_status()
                return
            if not state["ready"]:
                if state["code"] == "corrupt":
                    question = "Файл модели AI MediaPipe повреждён. Перекачать сейчас?"
                elif state["code"] == "no_model":
                    question = ("Модель AI MediaPipe не скачана (~244 КБ). "
                                "Скачать сейчас?")
                else:
                    messagebox.showwarning(
                        TITLE, i18n.translate(self._ai_status_text(state["code"])))
                    self._refresh_ai_status()
                    return
                if not messagebox.askyesno(TITLE, i18n.translate(question)):
                    self._refresh_ai_status()
                    return
                self._start_ai_download(apply_after=True)
                return
        if choice == vcore.MASK_RVM:
            state = mask_engines.rvm_status()
            if not state["runtime"]:
                messagebox.showwarning(
                    TITLE, i18n.translate(
                        "В этой сборке нет модуля OpenCV DNN — AI RVM недоступен."))
                self._refresh_ai_status()
                return
            if not state["ready"]:
                if state["code"] == "corrupt":
                    question = "Файл модели AI RVM повреждён. Перекачать сейчас?"
                elif state["code"] == "no_model":
                    question = ("Модель AI RVM не скачана (~15 МБ). "
                                "Скачать сейчас?")
                else:
                    messagebox.showwarning(
                        TITLE, i18n.translate(self._rvm_status_text(state["code"])))
                    self._refresh_ai_status()
                    return
                if not messagebox.askyesno(TITLE, i18n.translate(question)):
                    self._refresh_ai_status()
                    return
                self._start_rvm_download(apply_after=True)
                return
        if choice == vcore.MASK_RVM_RESNET:
            state = mask_engines.rvm_resnet_status()
            if not state["runtime"]:
                messagebox.showwarning(
                    TITLE, i18n.translate(
                        "В этой сборке нет модуля OpenCV DNN — AI RVM недоступен."))
                self._refresh_ai_status()
                return
            if not state["ready"]:
                if state["code"] == "corrupt":
                    question = "Файл модели AI RVM ResNet50 повреждён. Перекачать сейчас?"
                elif state["code"] == "no_model":
                    question = ("Модель AI RVM ResNet50 не скачана (~108 МБ). "
                                "Скачать сейчас?")
                else:
                    messagebox.showwarning(
                        TITLE,
                        i18n.translate(self._rvm_resnet_status_text(state["code"])))
                    self._refresh_ai_status()
                    return
                if not messagebox.askyesno(TITLE, i18n.translate(question)):
                    self._refresh_ai_status()
                    return
                self._start_rvm_resnet_download(apply_after=True)
                return
        self._set_mask_mode(choice)
        self._mask_mode_dialog_closed()

    def _start_ai_download(self, apply_after: bool = False) -> None:
        if getattr(self, "_mask_dl_running", False):
            return
        win = getattr(self, "mask_mode_win", None)
        if win is None or not win.winfo_exists():
            return
        runtime_ok, _runtime_error = mask_engines.runtime_status()
        if not runtime_ok:
            self._refresh_ai_status()
            return
        self._mask_dl_running = True
        self._mask_dl_apply_after = apply_after
        self._mask_dl_kind = "mediapipe"
        self._mask_dl_queue = queue.Queue()
        q = self._mask_dl_queue
        self._refresh_ai_status()

        def worker() -> None:
            try:
                mask_engines.download_model(
                    progress=lambda done, total: q.put(("progress", done, total)))
                q.put(("done", None))
            except Exception as exc:                  # noqa: BLE001
                q.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self._mask_download_poll)

    def _start_rvm_download(self, apply_after: bool = False) -> None:
        if getattr(self, "_mask_dl_running", False):
            return
        win = getattr(self, "mask_mode_win", None)
        if win is None or not win.winfo_exists():
            return
        runtime_ok, _runtime_error = mask_engines.rvm_runtime_status()
        if not runtime_ok:
            self._refresh_ai_status()
            return
        self._mask_dl_running = True
        self._mask_dl_apply_after = apply_after
        self._mask_dl_kind = "rvm"
        self._mask_dl_queue = queue.Queue()
        q = self._mask_dl_queue
        self._refresh_ai_status()

        def worker() -> None:
            try:
                mask_engines.download_rvm_model(
                    progress=lambda done, total: q.put(("progress", done, total)))
                q.put(("done", None))
            except Exception as exc:                  # noqa: BLE001
                q.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self._mask_download_poll)

    def _start_rvm_resnet_download(self, apply_after: bool = False) -> None:
        if getattr(self, "_mask_dl_running", False):
            return
        win = getattr(self, "mask_mode_win", None)
        if win is None or not win.winfo_exists():
            return
        runtime_ok, _runtime_error = mask_engines.rvm_runtime_status()
        if not runtime_ok:
            self._refresh_ai_status()
            return
        self._mask_dl_running = True
        self._mask_dl_apply_after = apply_after
        self._mask_dl_kind = "rvm_resnet"
        self._mask_dl_queue = queue.Queue()
        q = self._mask_dl_queue
        self._refresh_ai_status()

        def worker() -> None:
            try:
                mask_engines.download_rvm_resnet_model(
                    progress=lambda done, total: q.put(("progress", done, total)))
                q.put(("done", None))
            except Exception as exc:                  # noqa: BLE001
                q.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self._mask_download_poll)

    def _mask_download_poll(self) -> None:
        q = getattr(self, "_mask_dl_queue", None)
        if q is None:
            return
        final = None
        while True:
            try:
                item = q.get_nowait()
            except queue.Empty:
                break
            if item[0] == "progress":
                _, done, total = item
                win = getattr(self, "mask_mode_win", None)
                kind = getattr(self, "_mask_dl_kind", "mediapipe")
                label_name = {"mediapipe": "_mask_ai_status",
                              "rvm": "_mask_rvm_status",
                              "rvm_resnet": "_mask_rvm_resnet_status"}.get(
                                  kind, "_mask_ai_status")
                label = getattr(self, label_name, None)
                if (win is not None and win.winfo_exists() and label is not None
                        and label.winfo_exists()):
                    percent = int(done * 100 / total) if total else 0
                    label.configure(
                        text=i18n.translate("Скачиваю модель…") + f" {percent} %",
                        fg=BLUE)
            else:
                final = item
        if final is None:
            self.root.after(100, self._mask_download_poll)
            return
        self._mask_dl_running = False
        self._mask_dl_queue = None
        kind, payload = final
        win = getattr(self, "mask_mode_win", None)
        win_ok = win is not None and win.winfo_exists()
        if kind == "error":
            self._mask_dl_apply_after = False
            if win_ok:
                self._refresh_ai_status()
                messagebox.showerror(
                    TITLE, i18n.translate("Не удалось скачать модель:") + "\n" +
                    str(payload))
            return
        if win_ok:
            self._refresh_ai_status()
            choice = self._mask_dialog_choice.get()
            kind = getattr(self, "_mask_dl_kind", "mediapipe")
            if self._mask_dl_apply_after:
                if kind == "mediapipe" and choice == vcore.MASK_MEDIAPIPE:
                    self._set_mask_mode(vcore.MASK_MEDIAPIPE)
                    self._mask_mode_dialog_closed()
                elif kind == "rvm" and choice == vcore.MASK_RVM:
                    self._set_mask_mode(vcore.MASK_RVM)
                    self._mask_mode_dialog_closed()
                elif kind == "rvm_resnet" and choice == vcore.MASK_RVM_RESNET:
                    self._set_mask_mode(vcore.MASK_RVM_RESNET)
                    self._mask_mode_dialog_closed()
        self._mask_dl_apply_after = False

    def _finish_mask_edit(self, *, refresh=True) -> None:
        if not self._mask_edit:
            return
        self._mask_edit = False
        self._mask_drag_index = None
        self.btn_mask.configure(text=i18n.translate("Редактировать маску"))
        self.hint_mask.configure(text="")
        src = getattr(self, "_mask_edit_src", None) or self._current_video_file()
        self._mask_edit_src = None
        if src is not None and len(self._mask_points) >= 3:
            self.mask_polygon = list(self._mask_points)
            if self._save_mask_polygon(src):
                self.log_line(i18n.translate("Контур маски сохранён"))
            if self.var_chroma.get() and not self.var_smask.get():
                self.var_dmask.set(True)
        if refresh:
            self._draw_preview()
            self._update_video_plan()

    def _fit_preview(self, _event=None) -> None:
        """Высота окна просмотра — под кадр 16:9, чтобы не было полей по краям."""
        c = self.preview_canvas
        width = c.winfo_width()
        if width > 60:
            target = max(200, min(480, round(width * 9 / 16)))
            if int(c.cget("height")) != target:
                c.configure(height=target)
        self._draw_preview()

    def _update_video_plan(self, sync_controls: bool = True) -> None:
        if getattr(self, "mode", "") != "video":
            return
        if getattr(self, "btn_video_info", None) is not None:
            self.btn_video_info.configure(
                state="normal" if self._current_video_file() else "disabled")
        if sync_controls:
            self._sync_video_encoding_controls()
        src = self._current_video_file()
        if src is None:
            self._update_color_studio_button()
            return
        if getattr(self, "_preview_src", None) != src:
            if getattr(self, "_mask_edit", False) and self._mask_edit_src != src:
                self._finish_mask_edit(refresh=False)
            if getattr(self, "_preview_src", None) is not None:
                self._remember_grade_for(self._preview_src)
            self._marker1 = None
            self._marker2 = None
            self._preview_playback_image = None
            self._stop_preview_playback(refresh=False)
            self._preview_src = src
            self._preview_path = None
            self._apply_grade_entry(self._grade_for_file(src))
            owner = vars(self).get("_result_sources", {}).get(src, src)
            self._load_mask_polygon(owner)
            self.hint_mask.configure(text="")
            if self.mask_polygon:
                self.hint_mask.configure(text=i18n.translate("контур задан"))
            self._draw_preview()
            self._load_preview(src)
        self._update_color_studio_button()
        self._update_preview_cut_display()
        self._update_preview_controls()
        try:
            info = vcore.probe_video(src)
        except Exception as exc:                       # noqa: BLE001
            self._set_video_summary("Не удалось прочитать видео", str(exc))
            return
        self._video_info = info
        preset = self.var_vpreset.get()
        options = self._video_opts()
        cuts_for_plan = vcore.normalize_cuts(options.get("cuts"), info["duration"])
        planned_duration = info["duration"] - sum(
            end - start for start, end in cuts_for_plan)
        target = options["target_mb"] or vcore.TARGETS_MB.get(preset, 1000.0)
        copy_possible = self._video_copy_possible(info, options, preset)
        if getattr(self, "combo_scan", None) is not None:
            self.combo_scan.configure(
                state="readonly" if (not copy_possible and preset != "audio")
                else "disabled")
        info_line = (
            f"{src.name} · {human_size(info['size'])} · {info['width']}×{info['height']} · "
            f"{info['fps']:.0f} к/с · {info['vcodec']}/{info['acodec'] or '—'} · "
            f"{human_duration(info['duration'])} · {info['bitrate']} кбит/с"
        )
        if preset == "audio":
            if not info["acodec"]:
                plan_line = "План: в этом видео нет звуковой дорожки."
            else:
                bitrate = options["audio_bitrate"]
                bitrate_text = ("без сжатия" if bitrate in ("Без сжатия", "Lossless")
                                else f"{bitrate} кбит/с")
                chans = ("моно" if options["audio_channels"] in ("Моно", "Mono")
                         else "стерео")
                plan_line = (f"План: сохранить звук — {options['audio_format']}, "
                             f"{bitrate_text}, {options['audio_rate']} Гц, {chans}.")
            plan_line += self._preview_plan_cut_text(cuts_for_plan, planned_duration)
            try:
                plan_line += f" · Файл: {vcore.preview_name(src, options)}"
            except Exception:                          # noqa: BLE001
                pass
            self._set_video_summary(info_line, plan_line)
            return
        if copy_possible:
            plan_line = ("План: копирую потоки — быстро, без потерь. "
                         "Развёртка: как в источнике.")
        elif preset == "mp4":
            plan_line = ("План: перекодирую под MP4 — копирование недоступно "
                         "(улучшения, маски, вырезка, уменьшение разрешения "
                         "или другой кодек).")
        elif preset == "convert":
            fmt = vcore.CONTAINERS.get(options["format"], "mp4").upper()
            plan_line = f"План: конвертирую в {fmt}."
            if options["bitrate_kbps"]:
                plan_line += f" · ручной битрейт {options['bitrate_kbps']} кбит/с, один проход."
        else:
            if options["bitrate_kbps"]:
                plan_line = (f"План: битрейт задан вручную — {options['bitrate_kbps']} "
                             f"кбит/с · размер: Авто · один проход.")
            else:
                plan = vcore.plan_target(planned_duration, target, info["bitrate"])
                plan_line = (f"План: ≤{target:.0f} МБ → {plan['video_kbps']} кбит/с, "
                             f"звук {plan['audio_kbps']}, ~{plan['expected_mb']:.0f} МБ · "
                             f"проходов: до {options['passes']}")
        numeric = sum(1 for value in options["enhance_params"].values() if value)
        masks = []
        if options["chroma"]:
            masks.append("хромакей")
        if options["dynamic_mask"]:
            masks.append("динамическая маска")
        if options["static_mask"]:
            masks.append("статическая маска")
        if numeric and masks:
            improvements = f"{numeric} + " + ", ".join(masks)
        elif masks:
            improvements = ", ".join(masks)
        else:
            improvements = str(numeric) if numeric else ""
        if cstudio.has_grade(getattr(self, "_studio_grade", None)):
            improvements = (improvements + ", " if improvements else "") + "цветокоррекция"
        if improvements:
            plan_line += " · Улучшения: " + improvements
        plan_line += self._preview_plan_cut_text(cuts_for_plan, planned_duration)
        scan_label = options["scan"]
        if not copy_possible:
            if (preset == "convert" and options["format"] == "WebM"
                    and scan_label != vcore.SCANS[0]):
                plan_line += (" · Развёртка: " + scan_label.lower()
                              + " (WebM не поддерживает чересстрочную)")
            else:
                plan_line += " · Развёртка: " + scan_label.lower()
                if scan_label != vcore.SCANS[0] and "GPU" in options["encoder"]:
                    plan_line += " (CPU x264: NVENC не умеет)"
        try:
            fps_target = vcore.parse_fps(options.get("fps"), options.get("fps_custom"))
            fps_error = ""
        except ValueError as exc:
            fps_target, fps_error = None, str(exc)
        if not copy_possible:
            if fps_error:
                plan_line += " · " + fps_error
            elif (fps_target is not None
                  and vcore.fps_changed(info.get("fps") or 0, fps_target)):
                source_fps = float(info.get("fps") or 0.0)
                fps_mode = vcore.fps_description(
                    source_fps or 25.0, fps_target,
                    options.get("fps_method") or vcore.FPS_METHOD_DEFAULT)
                source_text = vcore.fps_text(source_fps) if source_fps > 0 else "?"
                plan_line += (f" · Частота кадров: {source_text} → "
                              f"{vcore.fps_text(fps_target)} к/с ({fps_mode})")
                if scan_label != vcore.SCANS[0]:
                    plan_line += " — нужна прогрессивная развёртка"
        try:
            plan_line += f" · Файл: {vcore.preview_name(src, options)}"
        except Exception:                              # noqa: BLE001
            pass
        self._set_video_summary(info_line, plan_line)
        values = [
            f"{name}: {int(options['enhance_params'][key]):+d}"
            if options["enhance_params"][key] else f"{name}: 0"
            for key, name in zip(vcore.ENHANCE_PARAMS, vcore.ENHANCE_NAMES)
        ]
        tooltip = getattr(self, "_video_tooltip", None)
        if tooltip is not None:
            tooltip.text = (
                "Параметры исходника и план: битрейт, ожидаемый размер, "
                "как будет называться готовый файл\n"
                "Цвет — " + " · ".join(values[:3]) + "\n"
                "Освещение — " + " · ".join(values[3:9]) + "\n"
                "Каналы — " + " · ".join(values[9:])
            )

        signature = (tuple(options["enhance_params"].values()), options["chroma"],
                     options.get("wb_gains"),
                     json.dumps(cstudio.clean(options.get("studio_grade")),
                                ensure_ascii=False, sort_keys=True),
                     options["dynamic_mask"], options["mask_mode"],
                     options.get("mask_effort"),
                     tuple(options["mask_polygon"] or ()))
        if getattr(self, "_preview_signature", None) != signature:
            self._preview_signature = signature
            self._schedule_preview()

    def choose_files(self) -> None:
        audio_globs = " ".join("*" + ext for ext in sorted(core.AUDIO_EXT))
        video_globs = " ".join("*" + ext for ext in sorted(core.VIDEO_EXT))
        paths = filedialog.askopenfilenames(
            title="Выберите файлы",
            filetypes=[("Звук и видео", audio_globs + " " + video_globs),
                       ("Звук", audio_globs),
                       ("Видео", video_globs),
                       ("Все файлы", "*.*")])
        if paths:
            self.add_files([Path(p) for p in paths])

    def on_drop(self, event) -> None:
        self.add_files([Path(p) for p in self.root.tk.splitlist(event.data)])

    def add_files(self, paths: list[Path]) -> None:
        if getattr(self, "busy", False):
            self.log_line("Идёт работа — новые файлы пока не добавляю.")
            return
        expanded: list[Path] = []
        for p in paths:
            if p.is_dir():
                expanded += [f for f in sorted(p.iterdir())
                             if f.is_file() and core.kind_of(f) != "unknown"]
            else:
                expanded.append(p)
        added: list[Path] = []
        added_by_mode: dict[str, list[Path]] = {"audio": [], "video": []}
        for p in expanded:
            kind = core.kind_of(p)
            if kind not in added_by_mode:
                self.log_line(f"{p.name}: тип файла не поддерживается")
                continue
            bucket = self.files_by_mode[kind]
            if p in bucket:
                continue
            bucket.append(p)
            added.append(p)
            added_by_mode[kind].append(p)
            if kind == "video":
                try:
                    vinfo = vcore.probe_video(p)
                except Exception as exc:                  # noqa: BLE001
                    self.log_line(f"{p.name}: не читается ({exc})")
                    bucket.remove(p)
                    added.remove(p)
                    added_by_mode[kind].remove(p)
                    continue
                duration = vinfo["duration"]
            else:
                try:
                    info = core.probe(p)
                except Exception as exc:                  # noqa: BLE001
                    self.log_line(f"{p.name}: не читается ({exc})")
                    bucket.remove(p)
                    added.remove(p)
                    added_by_mode[kind].remove(p)
                    continue
                duration = info["duration"]
            self._rows[p] = (p.name, human_duration(duration), "готов")
        if added:
            self._hide_steps()
            for kind, items in added_by_mode.items():
                if items:
                    self._selected_by_mode[kind] = items[-1]
            # Вкладка выбирает тип сама; при броске файла другого типа
            # открываем подходящую вкладку, чтобы файл не потерялся.
            target_mode = core.kind_of(added[-1])
            if target_mode not in self.files_by_mode:
                target_mode = self.mode
            self._set_mode(target_mode, force=True)

    def _selected_file(self) -> None:
        if getattr(self, "_tree_rebuilding", False):
            return
        selected = self.tree.selection()
        if getattr(self, "btn_remove", None) is not None:
            self.btn_remove.configure(
                state="normal" if selected and not self.busy else "disabled")
        if selected:
            chosen = Path(selected[0])
            self._selected_by_mode[self.mode] = chosen
            if core.kind_of(chosen) == "audio":
                self._start_analysis(chosen)
            else:
                self._update_video_plan()
            self._update_audio_info_button()
            self._sync_handoff_controls()

    def _remove_selected(self) -> None:
        """Убрать выбранные файлы из списка. Сами файлы на диске остаются."""
        if self.busy:
            self.status.configure(text="Идёт работа — список пока менять нельзя")
            return
        selected = list(self.tree.selection())
        if not selected:
            self.status.configure(text="Выберите файл в списке и нажмите «Убрать из списка»")
            return
        removed = []
        for iid in selected:
            path = Path(iid)
            removed.append(path.name)
            if path in self.files:
                self.files.remove(path)
            self.results.discard(path)
            self._result_sources.pop(path, None)
            self._cuts.pop(path, None)
            self._rows.pop(path, None)
            if self._selected_by_mode.get(self.mode) == path:
                self._selected_by_mode[self.mode] = None
            try:
                self.tree.delete(iid)
            except tk.TclError:
                pass
        self.log_line("Убрано из списка: " + ", ".join(removed))
        self.btn_remove.configure(state="disabled")
        self._update_tabs()
        if self.files:
            self.status.configure(
                text=i18n.translate(f"Файлов в очереди: {len(self.files)}"))
            last = self.tree.get_children()[-1]
            self._selected_by_mode[self.mode] = Path(last)
            self._refresh_queue_view(self.mode)
            self._set_ready(True)
            self._update_tabs()
            self._selected_file()
            return
        # Опустела только очередь этой вкладки; вторая остаётся как была.
        if self.mode == "video":
            self._stop_preview_playback(refresh=False)
            self._preview_src = None
            self._marker1 = None
            self._marker2 = None
            self.live_label.configure(text="")
            self._set_video_summary(
                "Видео не выбрано",
                "Перетащите видеофайл — покажу параметры и план сжатия.")
            self._update_preview_cut_display()
            self._update_preview_controls()
        else:
            if hasattr(self, "player"):
                self._stop_play()
            self.eq_hint.configure(text="")
            self.charts = {"orig": None, "result": None}
        self._set_ready(False)
        self.status.configure(text="Список пуст — перетащите файл или нажмите на рамку")
        self._hide_steps()
        self._update_tabs()

    # ---------- анализ ----------
    def analyse_selected(self) -> None:
        audio = [f for f in self.files if core.kind_of(f) == "audio"]
        if not audio:
            messagebox.showinfo(TITLE, i18n.translate(
                "Сначала перетащите звуковой файл в окно."))
            return
        target = audio[-1]
        selected = self.tree.selection()
        if selected:
            target = Path(selected[0])
        self._start_analysis(target)

    def _start_analysis(self, src: Path, role: str = "orig") -> None:
        if self.analysing or core.kind_of(src) != "audio":
            return
        self.analysing = True
        self.analysis_bar.set(0)
        self.status.configure(text=f"Анализирую: {src.name}…")
        if role == "orig":
            self.eq_hint.configure(text="анализирую…")
            self.eq.start_animation()
        threading.Thread(target=self._analysis_worker, args=(src, role), daemon=True).start()

    def _analysis_worker(self, src: Path, role: str) -> None:
        data: dict = {}
        try:
            data = core.analysis(src, progress=lambda v: self.queue.put(("analysis_progress", v)))
        except Exception as exc:                       # noqa: BLE001
            self.queue.put(("error", (src, f"анализ: {exc}")))
        self.queue.put(("analysis_done", (src, data, role)))

    def _planned_db(self, data: dict) -> np.ndarray | None:
        """Зелёная кривая: как будет выглядеть спектр после обработки."""
        if "freqs" not in data:
            return None
        # кривая «как будет»: нормализация поднимает пик, ползунок громкости
        # сдвигает всё целиком — показываем этот сдвиг
        gain = float(self._volume_db())
        gain = max(-40.0, min(40.0, gain))
        plan = np.asarray(data["power_db"], dtype=float) + gain
        bands = self.eq.get_values()
        if any(abs(value) >= 0.05 for value in bands):
            plan = plan + core.graphic_eq_response_db(bands, data["freqs"])
        return plan

    def _eq_levels(self, data: dict) -> list[float] | None:
        """Уровни полос эквалайзера: 0…1, где 1 — самая громкая полоса записи."""
        if not data or "freqs" not in data:
            return None
        freqs, db = data["freqs"], data["power_db"]
        values = []
        for band in EQ_BANDS:
            mask = (freqs >= band / 2 ** 0.5) & (freqs < band * 2 ** 0.5)
            values.append(float(db[mask].mean()) if mask.any() else float(db.min()))
        floor, peak = min(values), max(values)
        span = max(peak - floor, 1e-6)
        return [0.06 + (value - floor) / span * 0.94 for value in values]

    @staticmethod
    def _curve(db: np.ndarray) -> np.ndarray:
        return np.convolve(db, np.ones(9) / 9, mode="same")

    def _draw_chart(self) -> None:
        c = self.analysis_canvas
        c.delete("all")
        w = max(c.winfo_width(), 220)
        h = max(c.winfo_height(), 120)
        plot_h = h - 16
        orig = self.charts.get("orig")
        if not orig or "freqs" not in (orig[1] or {}):
            c.create_text(w / 2, h / 2, text="Перетащите файл — здесь появится спектр",
                          fill=MUTED, font=("Segoe UI", 9))
            return
        data = orig[1]
        freqs = data["freqs"]
        curves: list[tuple[np.ndarray, str, str, str]] = [
            (self._curve(np.asarray(data["power_db"])), BLUE, "#12202e", "#1f4a70")]
        plan = self._planned_db(data)
        if plan is not None:
            curves.append((self._curve(plan), GREEN, "#12241a", "#1d5330"))
        result = self.charts.get("result")
        if result and "freqs" in (result[1] or {}):
            curves.append((self._curve(np.asarray(result[1]["power_db"])), ORANGE,
                           "#2a1d0f", "#5f3d13"))

        top = max(float(s.max()) for s, *_ in curves)
        drawn: list[tuple[list[float], str, str]] = []
        for smooth, color, fill, glow in curves:
            points = []
            for x in range(w):
                freq = 20.0 * (20000.0 / 20.0) ** (x / (w - 1))
                idx = int(np.searchsorted(freqs, freq))
                value = float(smooth[min(idx, len(smooth) - 1)])
                y = int((top - value) / 70.0 * plot_h)
                points += [x, max(0, min(plot_h, y))]
            if len(points) >= 4:
                c.create_polygon(*points, w - 1, plot_h, 0, plot_h, fill=fill, outline="")
                drawn.append((points, color, glow))

        for f0, label in ((50, "50"), (100, "100"), (200, "200"), (500, "500"),
                          (1000, "1к"), (2000, "2к"), (5000, "5к"), (10000, "10к")):
            x = int(math.log(f0 / 20.0) / math.log(20000.0 / 20.0) * (w - 1))
            c.create_line(x, 0, x, plot_h, fill=BORDER)
            c.create_text(x + 2, h - 7, text=i18n.translate(label), anchor="w",
                          fill=MUTED, font=("Segoe UI", 7))

        for mark in (0, -20, -40, -60):
            y = int((-mark) / 70.0 * plot_h)
            c.create_line(0, y, w, y, fill=BORDER, dash=(2, 6))
            c.create_text(3, max(8, y - 6), text=f"{mark}", anchor="w", fill=MUTED,
                          font=("Segoe UI", 7))

        for points, color, glow in drawn:
            c.create_line(*points, fill=glow, width=5, smooth=True)
            c.create_line(*points, fill=color, width=2, smooth=True)

        # легенда — прямо на поле графика, в левом верхнем углу
        label_x = 46
        for color, text in ((BLUE, "исходник"), (GREEN, "план"), (ORANGE, "результат")):
            c.create_line(label_x, 11, label_x + 14, 11, fill=color, width=3)
            c.create_text(label_x + 19, 11, text=i18n.translate(text), anchor="w", fill=MUTED,
                          font=("Segoe UI", 7))
            label_x += 19 + 6 * len(i18n.translate(text)) + 16
        self._set_analysis_text(self._analysis_summary(data))

    def _redraw_analysis(self, _event=None) -> None:
        if getattr(self, "_in_redraw", False):
            return
        self._in_redraw = True
        try:
            self._draw_chart()
        finally:
            self._in_redraw = False

    def _analysis_summary(self, d: dict) -> str:
        """Две строки: первая — параметры файла, вторая — что будет сделано."""
        first = (
            f"{d['lufs']:+.1f} LUFS · {i18n.translate('речь')} {d['speech_db']:.0f} дБ · "
            f"{i18n.translate('фон')} {d['noise_floor_db']:.0f} дБ · "
            f"{i18n.translate('низ')} {d['rumble_pct']:.1f}% · "
            f"{i18n.translate('0,5–3 кГц')} {d['mid_pct']:.1f}% · "
            f"{i18n.translate('3–6 кГц')} {d['presence_pct']:.1f}%")
        first = i18n.translate(first)
        todo = []
        if self.var_denoise.get():
            todo.append(i18n.translate("шумодав"))
        if self.var_deess.get():
            todo.append(i18n.translate("де-эссер"))
        if self.var_parasites.get():
            todo.append(i18n.translate("вдохи"))
        if d["rumble_pct"] > 6:
            todo.append(i18n.translate("срез гула"))
        if d["sibilance_pct"] > 4:
            todo.append(i18n.translate("де-эссер"))
        if d["speech_db"] - d["noise_floor_db"] < 30:
            todo.append(i18n.translate("шумодав сильнее"))
        if self.var_stereo.get():
            todo.append(i18n.translate("стерео"))
        if self.var_peaknorm.get():
            todo.append(i18n.translate("норма −1 дБ"))
        else:
            todo.append(i18n.translate("без нормализации"))
        volume = self._volume_db()
        if abs(volume) >= 0.05:
            todo.append(i18n.translate(f"громк. {volume:+.1f} дБ"))
        bands_active = sum(1 for value in self.eq.get_values() if abs(value) >= 0.05)
        if bands_active:
            todo.append(i18n.translate(f"экв. {bands_active} полос"))
        second = i18n.translate("Сделаю:") + " " + " · ".join(todo)
        return first + "\n" + second

    def _set_analysis_text(self, text: str) -> None:
        # первая строка — краткая информация (рядом с кнопкой «Подробнее…»),
        # вторая — план обработки
        first, sep, rest = text.partition("\n")
        if getattr(self, "audio_info_short", None) is not None:
            self.audio_info_short.configure(text=first, fg=TEXT)
            self.analysis_text.configure(text=rest if sep else "")
        else:
            self.analysis_text.configure(text=text)

    # ---------- настройки ----------
    # ---------- громкость и эквалайзер ----------
    def _volume_db(self) -> float:
        """Ползунок даёт −12…+12 дБ."""
        return round(self.slider_volume.get() * 0.12, 1)

    def _on_volume(self) -> None:
        value = self._volume_db()
        self.volume_label.configure(text=f"{value:+.1f} дБ" if value else "0 дБ")
        self.player.volume = min(4.0, 10 ** (value / 20))
        self._redraw_analysis()

    def _apply_eq_preset(self) -> None:
        gains = core.EQ_PRESETS.get(self._canon(self.var_eqpreset.get()))
        if gains:
            self._set_eq(list(gains))

    def _set_eq(self, gains: list[float]) -> None:
        self.eq.set_values(gains)
        self.eq_hint.configure(text="")

    def _on_eq_change(self) -> None:
        values = self.eq.get_values()
        active = any(abs(value) >= 0.05 for value in values)
        if active and self._canon(self.var_eqpreset.get()) not in core.EQ_PRESETS:
            self.eq_hint.configure(text="")
        self.eq_hint.configure(
            text=i18n.translate("свои настройки") if active else "")

    def _on_deess(self) -> None:
        value = int(self.slider_deess.get())
        self.deess_label.configure(text=f"{value} %")
        self.slider_deess.set_enabled(bool(self.var_deess.get()))
        self._redraw_analysis()

    # ---------- прослушивание ----------
    def _selected_path(self) -> Path | None:
        selected = self.tree.selection()
        if selected:
            return Path(selected[0])
        return self.files[-1] if self.files else None

    def _play_before(self) -> None:
        path = self._selected_path()
        if path is None or core.kind_of(path) != "audio":
            self.status.configure(text="Выберите звуковой файл в списке")
            return
        self._start_player(path, "before")

    def _play_after(self) -> None:
        path = self._selected_path()
        if path is None or core.kind_of(path) != "audio":
            self.status.configure(text="Выберите звуковой файл в списке")
            return
        result = self._result_for(path)
        if result is None:
            self.status.configure(text=f"Готового файла ещё нет: {path.stem} (1)")
            return
        self._start_player(result, "after")

    def _add_result(self, path: Path) -> None:
        """Готовый файл сразу появляется в списке отдельной строкой."""
        if not path.exists():
            return
        kind = core.kind_of(path)
        bucket = self.files_by_mode.get(kind)
        if bucket is None:
            return
        self.results.add(path)
        if path in bucket:
            return
        bucket.append(path)
        try:
            duration = float(core.probe(path).get("duration") or 0)
            self._rows[path] = (path.name, human_duration(duration), "готово")
            if kind == self.mode:
                row = self._rows[path]
                self.tree.insert("", "end", iid=str(path),
                                 values=(row[0], row[1], i18n.translate(row[2])))
        except (tk.TclError, OSError, ValueError):
            self._update_tabs()
            return
        if kind == self.mode:
            self.status.configure(
                text=i18n.translate(f"Файлов в очереди: {len(self.files)}"))
        self._update_tabs()

    def _result_for(self, src: Path) -> Path | None:
        """Последний готовый файл рядом с исходником — «имя (N).ext»."""
        if (self.last_result is not None and self.last_result.exists()
                and self.last_result.stem.startswith(src.stem + " (")):
            return self.last_result
        ext, _ = core.FORMATS.get(FORMATS.get(self._canon(self.var_format.get())),
                                  core.FORMATS["wav24"])
        best: Path | None = None
        number = 1
        while True:
            candidate = src.with_name(f"{src.stem} ({number}){ext}")
            if not candidate.exists():
                break
            best = candidate
            number += 1
        return best

    def _start_player(self, path: Path, channel: str) -> None:
        try:
            self.player.play(path, channel)
        except Exception as exc:                       # noqa: BLE001
            self.status.configure(text=f"Не получилось включить: {exc}")
            return
        self.btn_pause.configure(text="II")
        self._sync_player_ui()
        self.status.configure(
            text=f"{'Слушаю исходник' if channel == 'before' else 'Слушаю результат'}: "
                 f"{path.name}")
        self._tick_meter()

    def _stop_play(self) -> None:
        self.player.stop()
        self.meter.reset()
        self.btn_pause.configure(text="II")
        self.seek.set_progress(0.0)
        self.time_label.configure(text="0:00 / 0:00")

    def _skip(self, delta: float) -> None:
        if self.player.handle is None:
            return
        self.player.skip(delta)
        self._sync_player_ui()

    def _toggle_pause(self) -> None:
        if self.player.handle is None:
            return
        if self.player.playing():
            self.player.pause()
            self.btn_pause.configure(text="▶")
            self.status.configure(text="Пауза")
        else:
            self.player.resume()
            self.btn_pause.configure(text="II")
            self.status.configure(text="Продолжаю")
            self._tick_meter()

    def _seek_to(self, fraction: float) -> None:
        if self.player.handle is None:
            return
        self.player.seek(fraction * self.player.duration)
        self._sync_player_ui()

    def _sync_player_ui(self) -> None:
        duration = self.player.duration
        position = self.player.position()
        self.seek.set_progress(position / duration if duration else 0.0)
        self.time_label.configure(text=f"{_mmss(position)} / {_mmss(duration)}")

    def _tick_meter(self) -> None:
        self.meter.set_levels(self.player.level_l, self.player.level_r)
        if self.player.handle is not None:
            self._sync_player_ui()
        if self.player.playing():
            self.root.after(60, self._tick_meter)
        elif self.player.paused:
            self.status.configure(text="Пауза")
        else:
            self.btn_pause.configure(text="II")
            self.status.configure(text="Прослушивание остановлено")

    # ---------- спектрограмма ----------
    def draw_spectrogram(self, path: Path, label: str) -> None:
        """Картинка спектрограммы всего файла: вход или результат."""
        try:
            image = self._spectrogram_image(path)
        except Exception as exc:                       # noqa: BLE001
            self.spec_hint.configure(text=f"не построить: {exc}")
            return
        if image is None:
            return
        try:
            duration = float(core.probe(path).get("duration") or 0)
        except Exception:                              # noqa: BLE001
            duration = 0.0
        width = max(self.spec_canvas.winfo_width(), 400)
        height = max(self.spec_canvas.winfo_height(), 90)
        picture_height = max(height - 20, 60)
        self._spec_photo = ImageTk.PhotoImage(
            image.resize((width, picture_height), Image.LANCZOS))
        self.spec_canvas.delete("all")
        self.spec_canvas.create_image(0, 0, anchor="nw", image=self._spec_photo)
        self._spec_time_labels(width, height, duration)
        self.spec_hint.configure(text=i18n.translate(label))

    def _spec_time_labels(self, width: int, height: int, duration: float) -> None:
        """Деления и подписи времени под спектрограммой: 0:00 … конец файла."""
        if duration <= 0:
            return
        steps = (5, 10, 15, 30, 60, 120, 180, 300, 600, 900, 1800)
        ideal = duration / 8.0
        step = min(steps, key=lambda value: abs(value - ideal))
        bottom = height - 6
        self.spec_canvas.create_line(0, height - 19, width, height - 19, fill="#2b3038")
        second = 0
        while second <= duration + 0.5:
            x = width * second / duration
            self.spec_canvas.create_line(x, height - 19, x, height - 15, fill="#4a525c")
            anchor = "w" if second == 0 else ("e" if x > width - 34 else "center")
            shift = 3 if anchor == "w" else (-3 if anchor == "e" else 0)
            self.spec_canvas.create_text(
                x + shift, bottom, text=_mmss(second), anchor=anchor,
                fill=MUTED, font=("Segoe UI", 7))
            second += step
        # конец файла подписываем всегда, если до него осталось место
        if duration - (second - step) > step * 0.5:
            self.spec_canvas.create_line(width - 2, height - 19, width - 2,
                                         height - 15, fill="#4a525c")
            self.spec_canvas.create_text(
                width - 3, bottom, text=_mmss(duration), anchor="e",
                fill=MUTED, font=("Segoe UI", 7))

    def _spectrogram_image(self, path: Path, columns: int = 1100, rows: int = 120):
        """Спектрограмма ВСЕГО файла: окна через весь файл, частота по логарифму."""
        import soundfile

        with soundfile.SoundFile(str(path)) as handle:
            total = handle.frames
            rate = handle.samplerate or 48000
            if total < 8192:
                return None
            block = 2048
            step = max(block, total // columns)
            count = max(2, total // step)
            window = np.hanning(block).astype(np.float32)
            magnitude = np.zeros((count, block // 2 + 1), dtype=np.float32)
            for index in range(count):
                handle.seek(index * step)
                data = handle.read(block, dtype="float32", always_2d=True)
                mono = np.zeros(block, dtype=np.float32)
                if len(data):
                    mono[:len(data)] = data.mean(axis=1)[:block]
                magnitude[index] = np.abs(np.fft.rfft(mono * window))

        db = 20 * np.log10(magnitude + 1e-7)
        db -= float(db.max())
        freqs = np.fft.rfftfreq(block, 1 / max(rate, 1))
        edges = np.geomspace(20.0, max(40.0, min(20000.0, rate / 2)), rows + 1)
        picture = np.zeros((rows, count), dtype=np.float32)
        for row in range(rows):
            mask = (freqs >= edges[row]) & (freqs < edges[row + 1])
            if mask.any():
                picture[row] = db[:, mask].max(axis=1)
            else:
                nearest = int(np.argmin(np.abs(freqs - edges[row])))
                picture[row] = db[:, nearest]
        picture = np.clip((picture + 80) / 80, 0.0, 1.0)[::-1]
        gray = Image.fromarray((picture * 255).astype(np.uint8), mode="L")
        stops = [(0.0, (10, 8, 20)), (0.35, (60, 20, 90)), (0.6, (170, 40, 60)),
                 (0.8, (240, 140, 40)), (1.0, (255, 245, 190))]
        lut = []
        for channel in range(3):
            values = []
            for position in range(256):
                ratio = position / 255
                for (start, colour), (end, colour2) in zip(stops, stops[1:]):
                    if start <= ratio <= end:
                        part = (ratio - start) / max(end - start, 1e-6)
                        values.append(int(colour[channel] + (colour2[channel] - colour[channel]) * part))
                        break
            lut += values
        return gray.convert("RGB").point(lut)

    def opts(self) -> dict:
        return {
            "lufs": -16.0,
            "peak": -1.0 if self.var_peaknorm.get() else None,
            "volume": self._volume_db(),
            "eq_bands": self.eq.get_values(),
            "strength": STRENGTHS[self.var_strength.get()],
            "format": FORMATS[self._canon(self.var_format.get())],
            "denoise": self.var_denoise.get(),
            "deess": self.var_deess.get(),
            "deess_amount": int(self.slider_deess.get()),
            "eq": self.var_eq.get(),
            "parasites": self.var_parasites.get(),
            "stereo": self.var_stereo.get(),
        }

    def _save_settings(self) -> None:
        if getattr(self, "_background", False):
            return
        try:
            self._remember_current_grade()
        except Exception:                              # noqa: BLE001
            pass
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            data = {
                # звук
                "peak_norm": bool(self.var_peaknorm.get()),
                "volume": int(self.slider_volume.get()),
                "eq_bands": self.eq.get_values(),
                "eq_preset": self._canon(self.var_eqpreset.get()),
                "strength": self.var_strength.get(),
                "format": self._canon(self.var_format.get()),
                "denoise": self.var_denoise.get(),
                "deess": self.var_deess.get(),
                "deess_amount": int(self.slider_deess.get()),
                "eq": self.var_eq.get(), "parasites": self.var_parasites.get(),
                "stereo": self.var_stereo.get(),
                # общее
                "lang": self.var_lang.get(),
                "mode": getattr(self, "mode", "audio"),
                "auto_enabled": bool(self.var_auto.get()),
                "geometry": (None if self.root.state() == "zoomed"
                             else self.root.geometry()),
                # видео
                "video": {
                    "preset": self.var_vpreset.get(),
                    "size": self.var_vsize.get(),
                    "encoder": self._canon(self.var_encoder.get()),
                    "resolution": self._canon(self.var_resolution.get()),
                    "scan": self._canon(self.var_vscan.get()),
                    "fps": self._canon(self.var_fps.get()),
                    "fps_custom": str(self.var_fps_custom.get()).strip(),
                    "fps_method": self.var_fps_method.get(),
                    "format": self.var_vformat.get(),
                    "bitrate": self._canon(str(self.var_vbitrate.get())),
                    "passes": self._vpasses_last,
                    "audio_format": self.var_audio_format.get(),
                    "audio_bitrate": (
                        getattr(self, "_audio_bitrate_backup",
                                vcore.AUDIO_DEFAULT_BITRATE)
                        if self.var_audio_bitrate.get() in ("Без сжатия", "Lossless")
                        else self.var_audio_bitrate.get()),
                    "audio_rate": self.var_audio_rate.get(),
                    "audio_channels": self._canon(self.var_audio_channels.get()),
                    "chroma": bool(self.var_chroma.get()),
                    "dynamic_mask": bool(self.var_dmask.get()),
                    "static_mask": bool(self.var_smask.get()),
                    "mask_mode": self.var_maskmode.get(),
                    "mask_effort": self.var_ai_effort.get(),
                    "enhance": {key: int(slider.get())
                                for key, slider in self.slider_widgets.items()},
                    "wb_gains": list(self._wb_gains) if self._wb_gains else None,
                    "studio": cstudio.clone(self._studio_grade),
                    "grades": {
                        key: self._copy_grade_entry(entry)
                        for key, entry in self._grade_by_file.items()
                    },
                    "color_presets": {
                        name: self._copy_grade_entry(entry)
                        for name, entry in self.color_presets.items()
                        if isinstance(entry, dict)
                    },
                    "feather": int(self.mask_sliders["feather"].get()),
                    "border": int(self.mask_sliders["border"].get()),
                },
                # улучшайзер видео (Topaz): выбранная модель
                "enhancer": self.enhance_page.settings(),
                # загрузчик с сайтов: качество, папка, cookies
                "downloader": self._saved_downloader_settings(),
            }
            SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        except OSError:
            pass

    def _load_settings(self) -> None:
        try:
            data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self._downloader_prefs = data.get("downloader") if isinstance(data.get("downloader"), dict) else {}
        if data.get("geometry"):
            try:
                self.root.geometry(data["geometry"])
            except tk.TclError:
                pass
        if data.get("mode") in ("audio", "video", "enhance"):
            try:
                self._set_mode(data["mode"])
            except Exception:                          # noqa: BLE001
                pass
        self._load_video_settings(data.get("video") or {})
        self.enhance_page.load_settings(data.get("enhancer") or {})
        if data.get("lang") in ("Русский", "English"):
            self.var_lang.set(data["lang"])
            self.lang = "en" if data["lang"] == "English" else "ru"
            i18n.set_language(self.lang)
            # полную перерисовку текстов делаем после запуска окна: иначе
            # она задевает ещё не созданные части (загрузку, GPU)
            self.root.after(0, self._set_language)
        if "peak_norm" in data:
            self.var_peaknorm.set(bool(data["peak_norm"]))
        if isinstance(data.get("volume"), (int, float)):
            self.slider_volume.set(int(data["volume"]))
            self._on_volume()
        if isinstance(data.get("eq_bands"), list) and data["eq_bands"]:
            self.eq.set_values([float(v) for v in data["eq_bands"]])
        if data.get("eq_preset"):
            self.var_eqpreset.set(str(data["eq_preset"]))
        if data.get("strength") in STRENGTHS:
            self.var_strength.set(data["strength"])
        if data.get("format") in FORMATS:
            self.var_format.set(data["format"])
        for key, var in (("denoise", self.var_denoise), ("deess", self.var_deess),
                         ("eq", self.var_eq),
                         ("parasites", self.var_parasites), ("stereo", self.var_stereo)):
            if key in data:
                var.set(bool(data[key]))
        if isinstance(data.get("deess_amount"), (int, float)):
            self.slider_deess.set(int(data["deess_amount"]))
        self._on_deess()

    def _saved_downloader_settings(self) -> dict:
        win = getattr(self, "downloader_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    return win.settings()
            except tk.TclError:
                pass
        return getattr(self, "_downloader_prefs", {}) or {}

    def _load_video_settings(self, video: dict) -> None:
        """Возвращает настройки видео и масок из сохранённого состояния."""
        if not hasattr(self, "var_vpreset") or not isinstance(video, dict):
            return
        suppress = getattr(self, "_suppress_mask_dialog", False)
        self._suppress_mask_dialog = True
        try:
            if video.get("preset") in vcore.PRESETS:
                self.var_vpreset.set(video["preset"])
            if video.get("size"):
                raw_size = str(video["size"]).strip().replace(",", ".")
                try:
                    size_number = float(raw_size)
                except ValueError:
                    size_number = 0.0
                if size_number > 0:
                    self.var_vsize.set(raw_size)
                    self._vsize_last = raw_size
            if video.get("encoder") in vcore.ENCODERS:
                self.var_encoder.set(video["encoder"])
            if video.get("resolution") in vcore.RESOLUTIONS:
                self.var_resolution.set(video["resolution"])
            saved_scan = self._canon(str(video.get("scan")))
            if saved_scan in vcore.SCANS:
                self.var_vscan.set(saved_scan)
            saved_fps = self._canon(str(video.get("fps", vcore.FPS_SOURCE)))
            if saved_fps in vcore.FPS_CHOICES:
                self.var_fps.set(saved_fps)
            if video.get("fps_custom") is not None:
                self.var_fps_custom.set(str(video.get("fps_custom")))
            if video.get("fps_method") in vcore.FPS_METHODS:
                self.var_fps_method.set(video["fps_method"])
            if video.get("format") in vcore.CONTAINERS:
                self.var_vformat.set(video["format"])
            if video.get("bitrate"):
                self.var_vbitrate.set(str(video["bitrate"]))
            if str(video.get("passes")) in ("1", "2"):
                self.var_vpasses.set(str(video["passes"]))
                self._vpasses_last = str(video["passes"])
            else:
                self.var_vpasses.set("1")
                self._vpasses_last = "1"
            if video.get("audio_format") in vcore.AUDIO_FORMATS:
                self.var_audio_format.set(video["audio_format"])
            if video.get("audio_bitrate"):
                self.var_audio_bitrate.set(str(video["audio_bitrate"]))
            if video.get("audio_rate"):
                self.var_audio_rate.set(str(video["audio_rate"]))
            saved_channels = self._canon(str(video.get("audio_channels")))
            if saved_channels in ("Стерео", "Моно"):
                self.var_audio_channels.set(saved_channels)
            for key, slider in (video.get("enhance") or {}).items():
                if key in self.slider_widgets:
                    self.slider_widgets[key].set(int(slider))
                    self._on_slider(key, refresh=False)
            self._wb_gains = cgrade.clean_wb_gains(video.get("wb_gains"))
            self._wb_pick_mode = False
            self._studio_grade = cstudio.clean(video.get("studio"))
            self._grade_by_file = {}
            raw_grades = video.get("grades")
            if isinstance(raw_grades, dict):
                for key, entry in raw_grades.items():
                    if isinstance(entry, dict):
                        self._grade_by_file[str(key)] = self._clean_grade_entry(entry)
            self.color_presets = {}
            raw_presets = video.get("color_presets")
            if isinstance(raw_presets, dict):
                for name, entry in raw_presets.items():
                    if isinstance(entry, dict):
                        cleaned = self._copy_grade_entry(entry)
                        if cgrade.has_grading(cleaned["enhance"], cleaned["wb_gains"],
                                              cleaned["studio"]):
                            self.color_presets[str(name)] = cleaned
            self._default_grade = self._copy_grade_entry(self._capture_current_grade())
            self._refresh_wb_controls()
            for key in ("feather", "border"):
                if key in video and key in self.mask_sliders:
                    self.mask_sliders[key].set(int(video[key]))
                    self._on_mask_slider(key)
            self.var_chroma.set(bool(video.get("chroma")))
            self.var_dmask.set(bool(video.get("dynamic_mask")))
            self.var_smask.set(bool(video.get("static_mask")))
            mode = video.get("mask_mode")
            if mode in vcore.MASK_MODES:
                self.var_maskmode.set(mode)
            effort = video.get("mask_effort")
            if effort in vcore.MASK_EFFORTS:
                self.var_ai_effort.set(effort)
        except (tk.TclError, ValueError):
            pass
        finally:
            self._suppress_mask_dialog = suppress
        self._on_audio_format()
        if getattr(self, "ready", False):
            self._on_video_preset()
        self._update_mask_mode_ui()

    # ---------- запуск ----------
    def start(self) -> None:
        if self.busy:
            return
        vcore.clear_stop()
        self._stopped = False
        if self._mask_edit:
            self._finish_mask_edit()
        video_mode = getattr(self, "mode", "audio") == "video"
        audio_only = video_mode and self.var_vpreset.get() == "audio"
        self._last_was_audio = False
        if video_mode:
            items = [(f, "video") for f in self.files
                     if core.kind_of(f) == "video" and f not in self.results]
            empty_msg = "Сначала перетащите видеофайл в окно."
        else:
            items = [(f, "audio") for f in self.files
                     if core.kind_of(f) == "audio" and f not in self.results]
            empty_msg = "Сначала перетащите звуковой файл в окно."
        if not items:
            messagebox.showinfo(TITLE, i18n.translate(empty_msg))
            return
        self._stop_preview_playback(refresh=False)
        self._save_settings()
        video_opts = self._video_opts()
        masks = {}
        if video_mode and not audio_only:
            for path, _ in items:
                points = (self.mask_polygon if path == vars(self).get("_mask_source")
                          and self.mask_polygon else self._saved_polygon(path))
                if video_opts.get("static_mask") and not points:
                    messagebox.showwarning(TITLE, i18n.translate("Задайте контур для файла") + " — " + path.name)
                    return
                masks[path] = list(points) if points else None
        self._live_masks = masks
        if video_mode:
            self._remember_current_grade()
            current_src = getattr(self, "_preview_src", None)
            color_by_file = {}
            for item_path, item_kind in items:
                if item_kind != "video" or core.kind_of(item_path) != "video":
                    continue
                if current_src is not None and self._grade_key(item_path) == self._grade_key(current_src):
                    color_by_file[str(item_path)] = self._capture_current_grade()
                else:
                    color_by_file[str(item_path)] = self._grade_for_file(item_path)
            video_opts["_color_by_file"] = color_by_file
        self.busy = True
        self._job_mode = self.mode
        self._update_tabs()
        self._refresh_work_indicator()
        if hasattr(self, "preview_seek"):
            self.preview_seek.set_enabled(False)
        self._update_preview_controls()
        self._job_total = len(items)
        self._job_errors = 0
        self.btn_go.configure(state="normal", text=i18n.translate("Остановить"),
                              bg=STOP_COLOR, activebackground=STOP_HOVER)
        if getattr(self, "btn_remove", None) is not None:
            self.btn_remove.configure(state="disabled")
        self.progress.label = ""
        self.progress.set(0)
        if video_mode:
            if audio_only:
                self._set_video_text("Сохраняю звук…")
            else:
                first_video = next((path for path, kind in items
                                    if kind == "video"), None)
                if first_video is not None:
                    self._begin_render_info(
                        first_video, len(items), 1, 0.0, 100.0 / max(len(items), 1),
                        options=video_opts)
                else:
                    self._set_video_text("Обрабатываю видео…")
            self._show_steps(vcore.AUDIO_STAGES if audio_only else vcore.STAGES)
        else:
            self.charts["result"] = None
            self.eq_hint.configure(text="обрабатываю…")
            self.eq.start_animation()
            self._draw_chart()
            self._show_steps(core.STAGES)
        threading.Thread(target=self._worker,
                         args=(items, self.opts(), video_opts, dict(self._cuts), masks),
                         daemon=True).start()
        if video_mode and not audio_only:
            self.root.after(900, self._live_poll)

    # ---------- живой кадр во время обработки ----------
    def _live_tick(self, seconds: float) -> None:
        """Сообщение от ffmpeg: какая секунда сейчас кодируется."""
        self._live_seconds = seconds

    def _live_poll(self) -> None:
        """Раз в ~1,5 с обновляет предпросмотр кадром, который сейчас обрабатывается."""
        if not self.busy or self._live_src is None:
            return
        seconds = self._live_seconds
        if seconds is None or (self._live_job is not None and self._live_job.is_alive()):
            self.root.after(700, self._live_poll)
            return
        options = self._video_opts()
        if self._live_src in self._live_masks:
            options["mask_polygon"] = self._live_masks[self._live_src]
        if self._live_total is None:
            try:
                self._live_total = vcore.probe_video(self._live_src)["duration"]
            except Exception:                          # noqa: BLE001
                self._live_total = 0.0
        self._live_token += 1
        preview_mask = self._preview_mask_enabled()
        self._live_job = threading.Thread(
            target=self._live_worker,
            args=(self._live_src, seconds, self._live_token, options, self._live_total,
                  self._preview_filters(), preview_mask),
            daemon=True)
        self._live_job.start()
        self.root.after(1400, self._live_poll)

    def _live_worker(self, src: Path, at: float, token: int, options: dict,
                     total: float | None, filters: str,
                     preview_mask: bool = True) -> None:
        base = Path(tempfile.gettempdir()) / f"krasivo-live-base-{token}.png"
        out = Path(tempfile.gettempdir()) / f"krasivo-live-{token}.png"
        plain = Path(tempfile.gettempdir()) / f"krasivo-live-raw-{token}.png"
        person_file = (Path(tempfile.gettempdir())
                       / f"krasivo-live-person-{token}.png")
        local_ready = False
        try:
            if not vcore.frame(src, base, at=at, filters=filters, width=960):
                return
            use_bg_mask = (preview_mask and options["chroma"]
                           and (options["dynamic_mask"]
                                or options["static_mask"]))
            person_grade = options.get("person_grade")
            if isinstance(person_grade, dict) and not use_bg_mask:
                if vcore.frame(src, plain, at=at, filters="", width=960):
                    p_filters = vcore.build_filters(
                        self._preview_scan(), person_grade.get("enhance"),
                        False, person_grade.get("wb_gains"),
                        person_grade.get("studio"))
                    if vcore.frame(src, person_file, at=at, filters=p_filters,
                                   width=960):
                        raw = Image.open(plain).convert("RGB")
                        alpha = cperson.person_alpha(raw)
                        background = Image.open(base).convert("RGB")
                        person = Image.open(person_file).convert("RGB")
                        a = np.clip(alpha, 0.0, 1.0)[..., None]
                        merged = (np.asarray(background, dtype=np.float32)
                                  * (1.0 - a)
                                  + np.asarray(person, dtype=np.float32) * a)
                        Image.fromarray(
                            np.clip(merged, 0, 255).astype(np.uint8), "RGB"
                        ).save(out)
                        local_ready = True
            masked = False
            if use_bg_mask:
                detect = plain if vcore.frame(src, plain, at=at, filters="",
                                              width=960) else None
                masked = vcore.apply_mask_to_png(
                    base, out, options["mask_polygon"],
                    static=bool(options["static_mask"]),
                    fill_color=options["fill_color"],
                    feather=float(options["mask_feather"]),
                    border=int(options["mask_border"]),
                    detect_png=detect, src=src,
                    mask_mode=options.get("mask_mode"),
                    mask_effort=options.get("mask_effort"))
            if not masked and not local_ready:
                out = base
            self.queue.put(("preview", out))
            text = f"сейчас {human_duration(at)}"
            if total:
                text += f" из {human_duration(total)}"
            self.queue.put(("live_time", text))
        except Exception:                              # noqa: BLE001
            pass
        finally:
            try:
                person_file.unlink(missing_ok=True)
            except OSError:
                pass

    def _on_go(self) -> None:
        """Кнопка работает как Вкл/Выкл: во время работы — останавливает."""
        if self.busy:
            vcore.request_stop()
            self.btn_go.configure(text=i18n.translate("Останавливаю…"), state="disabled")
            self.status.configure(text=i18n.translate("Останавливаю обработку…"))
            return
        self.start()

    def _worker(self, items: list[tuple[Path, str]], audio_opts: dict, video_opts: dict,
                cuts: dict[Path, list[tuple[float, float]]],
                masks: dict | None = None) -> None:
        total = len(items)
        for index, (src, kind) in enumerate(items, start=1):
            base = (index - 1) / total * 100.0
            span = 100.0 / total

            def report(value: float, base: float = base, span: float = span) -> None:
                self.queue.put(("progress", base + span * value / 100.0))

            self.queue.put(("log", f"[{index}/{total}] {src.name}"))
            self.queue.put(("status", f"Обрабатываю {src.name}… ({index} из {total})"))
            self.queue.put(("job_file", (src, kind, index, total, base, span)))
            self.last_out_dir = src.parent
            try:
                if kind == "video":
                    self._live_src = src
                    self._live_seconds = None
                    self._live_total = None
                    effective = dict(video_opts)
                    if masks is not None and masks.get(src):
                        effective["mask_polygon"] = list(masks[src])
                    elif masks is not None and effective.get("static_mask") and effective.get("preset") != "audio":
                        raise ValueError(i18n.translate("Задайте контур для файла") + " — " + src.name)
                    entry = (video_opts.get("_color_by_file") or {}).get(str(src))
                    if entry is not None:
                        effective["enhance_params"] = dict(entry.get("enhance") or {})
                        effective["wb_gains"] = (tuple(entry["wb_gains"])
                                                 if entry.get("wb_gains") else None)
                        effective["studio_grade"] = cstudio.clone(entry.get("studio"))
                        effective["person_grade"] = (
                            self._copy_grade_entry(entry).get("person")
                            if isinstance(entry.get("person"), dict) else None)
                    result = vcore.process(src, dict(effective, cuts=cuts.get(src),
                                                     on_time=self._live_tick),
                                           log=lambda text: self.queue.put(("log", text)),
                                           on_progress=report,
                                           on_stage=lambda name: self.queue.put(("stage", name)))
                    self._live_src = None
                else:
                    result = core.process(src, audio_opts,
                                          log=lambda text: self.queue.put(("log", text)),
                                          on_progress=report,
                                          on_stage=lambda name: self.queue.put(("stage", name)))
                self.queue.put(("done", (src, result, kind)))
            except vcore.Cancelled:
                self.queue.put(("log", "Остановлено пользователем"))
                self.queue.put(("cancelled", None))
                break
            except Exception as exc:                       # noqa: BLE001
                self.queue.put(("error", (src, str(exc))))
        # задание закончено: снять общий флаг остановки, иначе после «Стопа»
        # предпросмотр и анализ (они идут через тот же job_control) получают
        # Cancelled до следующего запуска обработки
        job_control.clear()
        self.queue.put(("finish", None))

    def _pump(self) -> None:
        """Разбор очереди сообщений от рабочих потоков.

        Повторный запуск — единственный и в finally: ошибка в обработчике
        одного сообщения больше не останавливает приём всех следующих.
        """
        try:
            self._pump_messages()
        except Exception as exc:                           # noqa: BLE001
            try:
                self.log_line(f"Ошибка интерфейса: {exc}")
            except Exception:                              # noqa: BLE001
                pass
        finally:
            self.root.after(80, self._pump)

    def _pump_messages(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "log":
                    self.log_line(payload)
                elif kind == "status":
                    self.status.configure(text=i18n.translate(payload))
                elif kind == "progress":
                    self.progress.set(payload)
                    self._observe_render_progress(payload)
                elif kind == "job_file":
                    src, file_kind, index, total, base, span = payload
                    if (file_kind == "video"
                            and getattr(self, "var_vpreset", None) is not None
                            and self.var_vpreset.get() != "audio"):
                        self._begin_render_info(src, total, index, base, span)
                elif kind == "stage":
                    self._mark_step(payload)
                elif kind == "preview":
                    if getattr(self, "_preview_playing", False):
                        continue
                    mask_var = getattr(self, "var_preview_mask", None)
                    if mask_var is not None and not mask_var.get():
                        path = Path(payload)
                        base = getattr(self, "_preview_base", None)
                        if path.name.startswith("krasivo-fast-"):
                            continue
                        if (not path.name.startswith("krasivo-live-")
                                and (base is None or Path(base) != path)):
                            continue
                    self._preview_path = payload
                    self._draw_preview()
                elif kind == "preview_base":
                    self._preview_base = payload
                elif kind == "preview_work_done":
                    if payload == getattr(self, "_preview_token", 0):
                        self._preview_mask_busy = False
                        self._refresh_work_indicator()
                elif kind == "preview_audio":
                    token, src, path, error = payload
                    self._on_preview_audio_ready(token, src, path, error)
                elif kind == "live_time":
                    if self.busy:
                        self.live_label.configure(text=payload)
                        if hasattr(self, "preview_time"):
                            self.preview_time.configure(text=payload)
                elif kind == "analysis_progress":
                    self.analysis_bar.set(payload)
                elif kind == "analysis_done":
                    src, data, role = payload
                    self.analysing = False
                    if src not in self.files_by_mode.get("audio", []):
                        # файл успели убрать из аудио-очереди
                        continue
                    self.analysis_bar.set(100 if data else 0)
                    if data:
                        self.charts[role] = (src, data)
                        self._draw_chart()
                        levels = self._eq_levels(data)
                        if levels:
                            self.eq.stop_animation()
                            self.eq.set_levels(levels)
                            self.eq_hint.configure(
                                text=i18n.translate(
                                    "после обработки" if role == "result" else "до обработки"))
                    if getattr(self, "mode", "") == "audio":
                        self.status.configure(
                            text=i18n.translate(
                                f"Готово: {src.name} — оранжевая кривая, как стало"
                                if role == "result" else f"Анализ готов: {src.name}"))
                    else:
                        self._refresh_work_indicator()
                    if data:
                        self.draw_spectrogram(src, "вход")
                    elif getattr(self, "mode", "") == "audio":
                        self.status.configure(
                            text=i18n.translate(f"Не удалось разобрать: {src.name}"))
                elif kind == "done":
                    src, rep, file_kind = payload
                    if file_kind == "video":
                        self._stop_render_info()
                    self.last_result = rep["result"]
                    self.btn_open.configure(state="normal")
                    if src in self._rows:
                        row_name, row_dur, _ = self._rows[src]
                        self._rows[src] = (row_name, row_dur, "готово")
                    try:
                        self.tree.set(str(src), "status", i18n.translate("готово"))
                    except tk.TclError:
                        pass                    # строки нет (файл не прошёл проверку при добавлении)
                    self._add_result(rep["result"])
                    if file_kind == "audio":
                        self.draw_spectrogram(rep["result"], "выход")
                    if file_kind == "video":
                        self._last_was_audio = rep.get("mode") == "audio"
                        if self._last_was_audio:
                            self.log_line(
                                f"    {human_size(rep['size'])}, "
                                f"{human_duration(rep['duration'])}: {rep['result'].name} "
                                f"(звук)")
                            self._set_video_summary(
                                f"Готово: {rep['result'].name} · {human_size(rep['size'])}",
                                "Звук сохранён рядом с исходником.")
                        else:
                            mode = ("потоки скопированы" if rep.get("mode") == "copy"
                                    else "перекодировано")
                            self.log_line(
                                f"    {human_size(rep['size'])}, "
                                f"{human_duration(rep['duration'])}: {rep['result'].name} "
                                f"({mode})")
                            if getattr(self, "mode", "") == "video":
                                try:
                                    out_info = vcore.probe_video(rep["result"])
                                    summary = (f"{out_info['width']}×{out_info['height']} · "
                                               f"{out_info['fps']:.0f} к/с · "
                                               f"{out_info['vcodec']}/"
                                               f"{out_info['acodec'] or '—'} · "
                                               f"{human_duration(out_info['duration'])} · "
                                               f"{rep.get('bitrate', 0)} кбит/с")
                                except Exception:              # noqa: BLE001
                                    summary = f"{human_duration(rep['duration'])} · " \
                                              f"{rep.get('bitrate', 0)} кбит/с"
                                self._set_video_summary(
                                    f"Готово: {rep['result'].name} · "
                                    f"{human_size(rep['size'])}",
                                    f"План: {mode} · {summary}")
                                # Результат уже содержит цветокоррекцию. Не
                                # применяем к нему чужие настройки повторно:
                                # показываем с нейтральными ползунками, а при
                                # желании его можно править как новый исходник.
                                vars(self).setdefault("_result_sources", {})[rep["result"]] = src
                                # Не подменять кадр и контур выбранного А результатом Б.
                                selection = self.tree.selection()
                                if not selection or Path(selection[0]) == src:
                                    old_preview = getattr(self, "_preview_src", None)
                                    if old_preview is not None and old_preview != rep["result"]:
                                        self._remember_grade_for(old_preview)
                                    self._preview_src = rep["result"]
                                    self._load_mask_polygon(src)
                                    result_key = self._grade_key(rep["result"])
                                    if result_key in self._grade_by_file:
                                        self._apply_grade_entry(self._grade_for_file(rep["result"]))
                                    else:
                                        self._apply_grade_entry({
                                            "enhance": {k: 0 for k in vcore.ENHANCE_PARAMS},
                                            "wb_gains": None,
                                            "studio": cstudio.fresh(),
                                        })
                                    self._load_preview(rep["result"])
                    else:
                        kbps = int(rep["size"] * 8 / max(rep.get("duration", 1) or 1, 1) / 1000)
                        self.log_line(f"    {rep['before_lufs']:+.1f} LUFS → "
                                      f"{rep['after_lufs']:+.1f} LUFS, "
                                      f"{human_size(rep['size'])}, {kbps} кбит/с: "
                                      f"{rep['result'].name}")
                elif kind == "error":
                    src, msg = payload
                    self._stop_render_info()
                    self._job_errors = getattr(self, "_job_errors", 0) + 1
                    if src in self._rows:
                        row_name, row_dur, _ = self._rows[src]
                        self._rows[src] = (row_name, row_dur, "ошибка")
                    try:
                        self.tree.set(str(src), "status", i18n.translate("ошибка"))
                    except tk.TclError:
                        pass
                    self.log_line(f"    ОШИБКА {src.name}: {msg}")
                    if getattr(self, "mode", "") == "video":
                        self._set_video_summary(f"Не получилось: {src.name}", msg)
                elif kind == "cancelled":
                    self._stopped = True
                elif kind == "finish":
                    self.busy = False
                    self._stop_render_info()
                    self._update_tabs()
                    # «Стоп», нажатый между концом рабочего потока и этим сообщением,
                    # снова поднял общий флаг — снять его здесь, в потоке окна,
                    # до анализа результата и до разблокировки предпросмотра
                    job_control.clear()
                    self._refresh_work_indicator()
                    if hasattr(self, "preview_seek"):
                        self.preview_seek.set_enabled(
                            bool(getattr(self, "_preview_src", None)) and
                            float(getattr(self, "_preview_duration", 0.0) or 0.0) > 0.05)
                    self._update_preview_controls()
                    self._update_preview_time()
                    if getattr(self, "btn_remove", None) is not None:
                        self.btn_remove.configure(
                            state="normal" if self.tree.selection() else "disabled")
                    self.btn_go.configure(state="normal",
                                          text=i18n.translate("Сделай красиво"),
                                          bg=ACCENT, activebackground=ACCENT_HOVER)
                    stopped = getattr(self, "_stopped", False)
                    self._stopped = False
                    self.eq.stop_animation()
                    self.live_label.configure(text="")
                    if stopped:
                        self.progress.label = ""
                        self.progress.set(0)
                        if getattr(self, "mode", "") == "video":
                            self._update_video_plan()
                        self.status.configure(text=i18n.translate("Остановлено"))
                        return
                    self._finish_steps()
                    self.progress.set(100)
                    if not getattr(self, "_job_errors", 0):
                        self.progress.done_label()
                    errors = getattr(self, "_job_errors", 0)
                    total = getattr(self, "_job_total", 0)
                    if errors:
                        self.status.configure(
                            text=i18n.translate(
                                f"Готово с ошибками: {errors} из {total} — подробности в журнале"))
                    elif getattr(self, "mode", "") == "video":
                        self.status.configure(
                            text=i18n.translate(
                                "Готово. Звук лежит рядом с исходником."
                                if getattr(self, "_last_was_audio", False)
                                else "Готово. Видео лежит рядом с исходником."))
                    else:
                        self.status.configure(text=i18n.translate(
                            "Готово. Результат лежит рядом с исходником, "
                            "строю кривую результата…"))
                        if self.last_result:
                            self._start_analysis(self.last_result, role="result")
        except queue.Empty:
            pass

    def log_line(self, text: str) -> None:
        text = i18n.translate(text)
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def open_folder(self) -> None:
        if self.last_out_dir and self.last_out_dir.exists():
            os.startfile(self.last_out_dir)  # noqa: S606
        else:
            messagebox.showinfo(TITLE, i18n.translate(
                "Пока нечего открывать — сначала обработайте файл."))

    def run(self) -> None:
        self.root.mainloop()


def _short_error(exc: BaseException) -> str:
    """Короткий текст ошибки для строки состояния."""
    text = str(exc).strip() or exc.__class__.__name__
    return text if len(text) <= 300 else text[:300] + "…"


class CodecsWindow(tk.Toplevel):
    """«Кодеки»: что есть и чего нет; обновление ffmpeg — только по кнопке.

    Устроено как в TransFormator: таблица «Компонент / Есть / Версия / Для чего»,
    полоса загрузки и кнопки «Проверить версию FFmpeg», «Обновить ffmpeg»,
    «Вернуть встроенный», «Отмена», «Закрыть».
    """

    def __init__(self, app: App) -> None:
        super().__init__(app.root)
        self.app = app
        self.title(i18n.translate("Кодеки — KeyFlows"))
        self.configure(bg=PANEL)
        self.transient(app.root)
        self.resizable(True, True)
        self.minsize(620, 440)
        app._place_centered(self, 800, 620)
        self.body, self.footer = app._dialog_shell(
            self, i18n.translate("Кодеки"), self.close)

        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.worker: threading.Thread | None = None
        previous = getattr(app, "codecs_worker", None)
        self._previous_worker = previous if previous is not None and previous.is_alive() else None

        top = tk.Frame(self.body, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=i18n.translate("Что умеет эта копия программы"), bg=PANEL,
                 fg=TEXT, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        if codecs_kr.UPDATER_OK:
            intro = ("Обновление FFmpeg использует сайт "
                     "gyan.dev, проверка SHA-256. Встроенный ffmpeg остаётся запасным.")
        else:
            intro = ("Обновление ffmpeg — только в Windows. Здесь работает "
                     "встроенный ffmpeg или ffmpeg из системы.")
        tk.Label(top, text=i18n.translate(intro), bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 9), wraplength=730, justify="left").pack(
                     anchor="w", pady=(4, 0))

        table = tk.Frame(self.body, bg=PANEL)
        cols = ("state", "ver", "why")
        self.tree = ttk.Treeview(table, columns=cols, show="tree headings", height=16)
        self.tree.heading("#0", text=i18n.translate("Компонент"))
        self.tree.heading("state", text=i18n.translate("Есть"))
        self.tree.heading("ver", text=i18n.translate("Версия"))
        self.tree.heading("why", text=i18n.translate("Для чего"))
        self.tree.column("#0", width=200)
        self.tree.column("state", width=50, anchor="center")
        self.tree.column("ver", width=190)
        self.tree.column("why", width=300)
        sb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("no", foreground="#c25b5b")

        self.lbl = tk.Label(self.body, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9),
                            wraplength=730, justify="left", anchor="w")
        ttk.Style(self).configure("Codecs.Horizontal.TProgressbar", background=ACCENT,
                                  troughcolor=PANEL2, bordercolor=BORDER,
                                  lightcolor=ACCENT, darkcolor=ACCENT)
        self.bar = ttk.Progressbar(self.body, mode="determinate", maximum=100,
                                   style="Codecs.Horizontal.TProgressbar")
        # низ окна занимают статус и полоса загрузки, таблица получает остаток
        self.bar.pack(side="bottom", fill="x", pady=(6, 0))
        self.lbl.pack(side="bottom", fill="x", pady=(8, 0))
        table.pack(fill="both", expand=True, pady=(10, 0))

        self.btn_free_models = app._outline_button(
            self.footer, i18n.translate("Бесплатные модели ИИ…"), app._show_free_models)
        self.btn_free_models.master.pack(side="left", padx=(0, 8))
        self.btn_check = app._outline_button(
            self.footer, i18n.translate("Проверить версию FFmpeg"), self.check)
        self.btn_update = app._outline_button(
            self.footer, i18n.translate("Обновить ffmpeg"), self.update_ff)
        self.btn_back = app._outline_button(
            self.footer, i18n.translate("Вернуть встроенный"), self.back)
        self.btn_cancel = app._outline_button(
            self.footer, i18n.translate("Отмена"), lambda: self.stop.set())
        self._update_buttons = (self.btn_check, self.btn_update, self.btn_back)
        if codecs_kr.UPDATER_OK:                       # кнопки обновления — только Windows
            self.btn_check.master.pack(side="left")
            self.btn_update.master.pack(side="left", padx=(8, 0))
            self.btn_back.master.pack(side="left", padx=(8, 0))
            self.btn_cancel.master.pack(side="left", padx=(8, 0))
            self.btn_cancel.configure(state="disabled")
        self.fill()
        self._poll_job = self.after(150, self._poll)

    def fill(self) -> None:
        """Перечитать таблицу и состояние кнопок."""
        self.tree.delete(*self.tree.get_children())
        for name, ok, ver, why in codecs_kr.inventory():
            self.tree.insert("", "end", text=i18n.translate(name),
                             values=("✓" if ok else "✗", i18n.translate(str(ver)),
                                     i18n.translate(why)),
                             tags=() if ok else ("no",))
        busy = self.worker is not None and self.worker.is_alive()
        has = codecs_kr.active_ffmpeg() or codecs_kr.has_leftovers()
        self.btn_back.configure(state="normal" if has and not busy else "disabled")

    def retranslate(self) -> None:
        self.title(i18n.translate("Кодеки — KeyFlows"))
        for column, text in (("#0", "Компонент"), ("state", "Есть"),
                             ("ver", "Версия"), ("why", "Для чего")):
            self.tree.heading(column, text=i18n.translate(text))
        self.fill()

    def _run(self, label: str, job) -> None:
        """Долгая операция — в отдельном потоке, окно продолжает работать."""
        if self.worker is not None:
            return
        worker = getattr(self.app, "codecs_worker", None)
        if worker is not None and worker.is_alive():
            self.lbl.configure(text=i18n.translate(
                "Не получилось: с кодеками уже идёт другая операция — дождитесь её конца"))
            return
        self.stop.clear()
        self.lbl.configure(text=label)
        self.bar.configure(value=0)
        for button in self._update_buttons:
            button.configure(state="disabled")
        self.btn_cancel.configure(state="normal")

        def body() -> None:
            try:
                self.q.put(("done", job()))
            except Exception as exc:                   # noqa: BLE001
                self.q.put(("fail", _short_error(exc)))

        self.worker = threading.Thread(target=body, daemon=True)
        self.app.codecs_worker = self.worker           # переживает закрытие окна
        self.worker.start()

    def check(self) -> None:
        """Спросить gyan.dev, какой выпуск последний."""
        def job() -> str:
            remote = codecs_kr.latest_version()
            local = codecs_kr.probe(codecs_kr.ffmpeg_path())["version"]
            if codecs_kr.is_newer(remote, local):
                return (f"Есть новее: ffmpeg {remote} (сейчас "
                        f"{codecs_kr.short_version(local) or '—'}). "
                        f"Нажмите «Обновить ffmpeg».")
            return (f"Обновлять не нужно: ffmpeg {codecs_kr.short_version(local)} — "
                    f"последний выпуск ({remote}).")

        self._run(i18n.translate("Спрашиваю gyan.dev, какой выпуск последний…"), job)

    def update_ff(self) -> None:
        """Скачать и включить свежий ffmpeg (около 100 МБ)."""
        def progress(got: int, total: int) -> None:
            self.q.put(("progress", (got, total)))

        def job() -> str:
            path = codecs_kr.update_ffmpeg(progress=progress, stop=self.stop)
            core.set_ffmpeg(path)                      # программа сразу берёт новый
            ver = codecs_kr.short_version(codecs_kr.probe(path)["version"])
            return f"Готово: включён ffmpeg {ver}. Встроенный остаётся запасным."

        self._run(i18n.translate("Скачиваю ffmpeg с gyan.dev (около 100 МБ)…"), job)

    def back(self) -> None:
        """Выключить скачанный ffmpeg, снова работать встроенным."""
        try:
            state = codecs_kr.use_bundled()
        except codecs_kr.Busy as exc:
            self.lbl.configure(text=i18n.translate("Не получилось: " + str(exc)))
            return
        core.set_ffmpeg()                              # ищем встроенный заново
        if state == "clean":
            text = "Скачанный ffmpeg удалён, работает встроенный."
        elif state == "pending":
            text = ("Работает встроенный ffmpeg; часть скачанных файлов занята "
                    "и будет удалена при следующем нажатии.")
        elif codecs_kr.active_ffmpeg():
            text = ("Скачанный ffmpeg занят и остаётся включённым. Закройте "
                    "программы, которые его используют, и нажмите ещё раз.")
        else:
            text = "Не удалось удалить active.json. Работает встроенный ffmpeg."
        self.lbl.configure(text=i18n.translate(text))
        self.fill()

    def _poll(self) -> None:
        """Забирать из очереди прогресс и итог работы, пока окно живо."""
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "progress":
                    got, total = val
                    if total:
                        self.bar.configure(value=got * 100 / total)
                    self.lbl.configure(text=i18n.translate(
                        f"Скачано {human_size(got)} из "
                        f"{human_size(total) if total else '?'}"))
                    continue
                self.worker = None
                self.btn_cancel.configure(state="disabled")
                for button in (self.btn_check, self.btn_update):
                    button.configure(state="normal")
                self.bar.configure(value=100 if kind == "done" else 0)
                self.lbl.configure(text=i18n.translate(
                    val if kind == "done" else "Не получилось: " + str(val)))
                self.fill()
        except queue.Empty:
            pass
        if self.winfo_exists():
            if self._previous_worker is not None and not self._previous_worker.is_alive():
                self._previous_worker = None
                self.fill()
            self._poll_job = self.after(150, self._poll)

    def close(self) -> None:
        """Закрыть окно; начатая загрузка отменяется."""
        self.after_cancel(self._poll_job)
        self.stop.set()
        self.app.codecs_win = None
        self.destroy()


HELP_TEXT = """\
ЧТО ЭТО

KeyFlows обрабатывает звук и видео: из «как записалось» делает
«как для подкаста». Главное действие — кнопка «Сделай красиво».
Вверху справа, рядом со «Сброс» и «Выход», — три вкладки: «Аудио»,
«Видео» и «Улучшение». Вкладка задаёт рабочее место: у каждой свой список
файлов, свои настройки и результаты. Рядом — переключатель
«Автоконвертер». В верхней строке есть «Кодеки…», «Скачать видео…» и
«Справка».

«Аудио» и «Видео» чистят, нормализуют, кодируют и делают хромакей.
«Улучшение» — отдельная страница локального ИИ-улучшайзера кадров:
модели Topaz Video (устанавливаются отдельно) и бесплатные Real-ESRGAN,
которые скачиваются в «Кодеках». Кнопка «Скачать видео…» открывает
загрузчик с сайтов YouTube, Rutube, VK Video, Facebook, X (Twitter),
Reddit, TikTok и Instagram; это отдельное окно и отдельная задача.

Между «Видео» и «Улучшением» видео можно передавать. На «Видео» под списком
есть кнопка «В “Улучшение” →» для выбранного файла или готового результата,
а у готового результата «Улучшения» — «В “Видео” →». В загрузчике есть обе
кнопки для скачанного файла. Файл не копируется на диск: он появляется в
очереди другой вкладки, а исходная запись остаётся на месте. Готовый
результат становится новым исходником без старых настроек, чтобы коррекция
не применилась дважды. Горячие клавиши в главном окне и загрузчике:
Ctrl+Shift+E — в «Улучшение», Ctrl+Shift+V — в «Видео».

Всё считается на этом компьютере, аудио и видео никуда не отправляются.
Кнопка «Обновить KeyFlows…» в справке сверяет версию на GitHub. Если есть новый выпуск, программа предложит открыть его в браузере. Автоматической установки нет.\nСам KeyFlows ничего не устанавливает и не скачивает без вашего действия.
Интернет нужен по явному нажатию: «Обновить KeyFlows…» в справке, «Проверить версию FFmpeg» или
«Обновить ffmpeg» в «Кодеках», «Скачать» в окне бесплатных моделей ИИ,
«Скачать» в загрузчике видео (туда уходит только вставленная ссылка).
Topaz Video и его модели KeyFlows не ставит и не загружает: это делает
пользователь самостоятельно в Topaz.

Видео принимается в MP4, MOV, QuickTime QT, MKV, AVI, WebM, M4V, WMV,
MPG/MPEG, TS/MTS/M2TS/M2T, MXF и 3GP. Файл .qt переименовывать не нужно:
он читается как QuickTime-контейнер. Результат так же ложится рядом
с исходником; исходный .qt не меняется.

Вверху окна, слева от «Язык», — сведения о компьютере, мини-графики за
последние две минуты и загрузка: «ЦП 12%» оранжевым, «ГП 30%» синим. Под названием KeyFlows
написано, для чего программа. Рядом с ними — индикатор: «● работаю» во время
обработки файла, «● считаю маску» при расчёте маски для просмотра,
«○ свободно» в ожидании. Прогресс-бар внизу двигается и во время расчёта маски.

Исходный файл никогда не меняется. Результат ложится РЯДОМ с исходником.
Звук получает номер в имени: «Запись (1).wav», «Запись (2).wav» и так далее.
У видео своя пометка: «(АР)», «(YT)», «(ТГ)», а если такой файл уже есть,
к имени добавляется номер: «исходник (АР) (1).mp4», затем (2) и так далее.


КАК ПОЛЬЗОВАТЬСЯ

1. Вверху справа выберите вкладку «Аудио», «Видео» или «Улучшение».
   Щелчок по вкладке переключает только рабочее место — очереди и
   настройки не теряются. Для аудио и видео очередь общая с перетаскиванием;
   у «Улучшения» своя страница и своя пакетная очередь.
2. Перетащите файл или папку в окно программы — или нажмите на рамку
   и выберите файлы. Файл попадёт в очередь своей вкладки. Если открыта
   другая вкладка, окно само откроет подходящую: для видео появятся
   кадр-предпросмотр и план сжатия, для звука — спектр.
3. Слева — «Что сделать», в середине — настройки, справа — анализ
   или предпросмотр кадра с полосой перемотки и двумя строками описания.
4. Нажмите «Сделай красиво». Обработается только очередь открытой вкладки.
   Пока идёт работа, вкладки недоступны, а кнопка красная
   «Остановить»: нажатие останавливает обработку, уже сделанное остаётся.
5. Готовый файл ляжет рядом с исходником, «Открыть папку» покажет место,
   журнал внизу расскажет, что сделано.

Файлов можно перетащить сразу много — программа обработает их по очереди.
Звук и видео можно смешивать: каждый файл попадёт в очередь своей вкладки.
Очереди, выбранные файлы и настройки у «Аудио» и «Видео» разные; на вкладках
видно число файлов в очереди. Переключение вкладки не запускает обработку.

Файл, который уже не нужен, уберите из списка: выберите его и нажмите
«Убрать из списка» (или клавишу Delete). Сам файл на диске остаётся целым —
изменения касаются только очереди.


ЗВУК — ЧТО ДЕЛАЕТ

• «Убрать шум» — шумоподавление (afftdn): уходят гул, ветер и шипение
  в паузах.
• «Убрать шипящие (де-эссер)» — смягчает резкие «с», «з», «ц», «ш», «щ»,
  не трогая остальной спектр: голос остаётся живым, свист не режет слух.
• «Приглушить вдохи и чмоки» — всё, что тише речи, плавно приглушается
  на 8–20 дБ. Длительность файла не меняется ни на один сэмпл.
• «Сделать стерео» — моно дублируется в оба канала.
• «Нормализация по пику» — запись поднимается целиком так, чтобы самый
  громкий пик встал на –1 дБ. Усиление одно на весь файл, поэтому форма
  записи (громкие и тихие места) сохраняется. Пик не выше –1 дБ.
• «Громкость (после нормализации)» — ползунок –12…+12 дБ. Это второе
  усиление, уже поверх нормализации: вверх — громче, вниз — тише.
  Пики держит мягкий лимитер: если ему приходится срезать больше
  трёх децибел, программа пишет об этом в журнал.
• «Эквалайзер» — 20 полос от 31 Гц до 22 кГц, ±15 дБ. Тяните ползунки
  мышью, двойной клик по полосе — сброс. Пресеты: Речь, Подкаст, Яснее,
  Мягкий верх, Теплее, Телефон, Плоско.
• Плеер: «▶ До» / «▶ После» — прослушивание исходника и готового файла,
  индикатор рядом показывает уровень L и R по 1 дБ со шкалой и пиком,
  «II» — пауза и продолжение, «◀ −5 с» и «+5 с ▶» — перемотка,
  «■» — стоп. Полоса под кнопками показывает место в файле: её можно
  тянуть мышью. Рядом — уровень сигнала и время «0:12 / 17:24».
• Спектрограмма (под графиком) — картинка частот: ярче — громче.
  Показывается вход или результат и всегда весь файл целиком; внизу
  подписано время — от 0:00 до конца записи.
• «Сила де-эссера» — ползунок под его переключателем: 0 % не трогает
  шипящие, 100 % режет смело.
• «Сила обработки» — Мягко / Средне / Сильно: насколько смело действовать.

Порядок обработки:
1) замер громкости, 2) стерео, 3) нормализация по пику и громкость,
4) шумодав, 5) де-эссер, 6) вдохи и чмоки, 7) эквалайзер,
8) финальная нормализация пика к −1 дБ, 9) замер результата.
Каждый этап виден в списке этапов и в журнале.

Любой переключатель можно выключить — этот шаг программа пропустит.

Форматы результата: WAV 24 бита (по умолчанию), WAV 16 бит, FLAC,
MP3 320 кбит, M4A (AAC 256), OGG (Vorbis), Opus 160, AIFF 24 бита.
Номер в имени результата (1), (2)… не зависит от формата.


АНАЛИЗ — СПРАВА В ОКНЕ

Делается сам при загрузке: полоса прогресса, затем спектр и разбор —
сколько энергии в низе, в «гулкости» голоса, в разборчивости, в шипящих,
и что программа сделает. Клик по файлу в списке пересчитывает анализ.

На графике три кривые (легенда под ним):
• голубая — исходник, как записано;
• зелёная — план: как будет после обработки с выбранными настройками;
• оранжевая — результат: спектр готового файла, строится после обработки.

Эквалайзер под настройками показывает одну запись: до обработки или после.
Пока идёт работа, полосы пляшут.


ВИДЕО — ЧТО ДЕЛАЕТ

Перетащите видеофайл — программа покажет разрешение, длительность, размер
и план сжатия (битрейт и ожидаемый размер). Справа — кадр, он сразу
показывает, как сработают ползунки улучшений и хромакей; окно просмотра
прижато к правому краю. Под кадром —
полоса перемотки: тяните её, чтобы посмотреть любой участок видео, а ниже
идёт одна строка с параметрами файла и вторая с планом обработки.

Во время кодирования в той же второй строке показываются будущие параметры
готового файла: имя, кодек и кодировщик, разрешение, частота кадров,
битрейт, звук, ориентировочный размер, число проходов и наличие
цветокоррекции. Отдельной карточки нет. Под ними обновляется таймер:
«Время: прошло ~… · осталось ~… · всего ~… · окончание в ЧЧ:ММ:СС». Прогноз
строится по реальной скорости кодирования: первые секунды вместо времени
стоит «оцениваю…», затем оценка уточняется. Если разрешены два прохода, прогноз
до проверки размера исходит из двух; когда первый уложился, обработка
завершается без второго прохода. Для ручного битрейта размер — ориентир:
фактический объём VBR зависит от сюжета.

Под кадром есть кнопки просмотра: «Маска: вкл/выкл», ▶/⏸, «−1 кадр»,
«+1 кадр», «Маркер 1», «Маркер 2», «✂ X», «↶» и «×». Клавиши: Пробел —
играть/пауза, стрелки влево/вправо — по одному кадру, [ и ] — маркеры 1 и 2,
X — вырезать,
Ctrl+Z — убрать последний вырез, Esc — снять маркеры, Home/End — начало/конец.
На русской раскладке [ и ] — это «х» и «ъ», а X — «ч»; они тоже работают.
Клавиши действуют, когда фокус в окне просмотра; в полях ввода и списках
не перехватываются. Клик по кадру или кнопке возвращает фокус в окно.

Во время воспроизведения показывается исходник с текущим цветом и
развёрткой, но без маски; на паузе и при покадровом шаге — полный
предпросмотр с маской (если кнопка «Маска: вкл»). Звук при первом нажатии
готовится один раз (распаковка дорожки во временный WAV), затем играет.

Кнопка «Маска: вкл/выкл» — первая в ряду, перед ▶ — показывает или убирает маску
только в окне просмотра. Выключено — кадр считается без маски (модель для
предпросмотра не запускается, в том числе при перемотке и движении по кадру),
включено — с маской. Настройки маски и обработка файла при этом не меняются;
при следующем запуске переключатель снова включён.

Вырезов можно сделать несколько: поставили два маркера — X, затем перемотка
или шаг, снова два маркера — X, и так сколько нужно. Маркер 1 — начало,
маркер 2 — конец; X удаляет участок между ними. Исходник не меняется; вырезы
применяются при нажатии «Сделай красиво». На шкале видны все вырезы и текущие
маркеры, вырезанные участки закрашены. После X маркеры снимаются, Ctrl+Z
убирает последний вырез и возвращает его маркеры. Копирование потоков при
вырезах отключается: файл перекодируется, длительность и целевой
размер/битрейт пересчитываются. Маркеры и вырезы помнятся только в текущем
сеансе; при смене файла маркеры сбрасываются, у каждого файла свой список
вырезов.

• «MP4 для монтажа — АР»: если внутри H.264, потоки копируются в MP4
  (секунды, без потери качества), иначе перекодирование.
• «Видеохостинг, до 5 ГБ — YT»: H.264 + AAC, битрейт считается под 5 ГБ.
• «Мессенджеры, ~500 МБ — ТГ»: то же под 500 МБ, разрешение само ставится 720p.
• «Свой размер, МБ»: любое число мегабайт, например 950.
• «Конвертация в другой формат»: MP4, MOV, MKV, AVI, WebM (для WebM —
  VP9 и звук Opus).
• «Сохранить звук»: достать звуковую дорожку из видео. Формат — MP3
  (по умолчанию), M4A (AAC), WAV, FLAC, OGG (Vorbis), Opus или AIFF;
  рядом выбираются битрейт (по умолчанию 192 кбит/с), частота (44100 Гц)
  и каналы (стерео/моно). Для WAV, FLAC и AIFF битрейт не нужен.

Как называется готовый файл:
• пресеты «монтаж», «видеохостинг», «Мессенджеры» — суффикс АР, YT или ТГ;
• конвертация в другой формат — имя не меняется, меняется расширение;
• сохранение звука — имя видео с новым расширением; занятое имя получает
  номер (1), (2)…;
• «свой размер»: если формат тот же, в конце добавляются фактические
  параметры — исходник (720p 1681к).mp4; сменился формат — без добавок.

Дополнительно:
• «Кто кодирует» — GPU (NVENC) быстро или CPU (x264) качественнее;
• «Разрешение» — как в исходнике, 2160p (4K UHD), 1440p (2K QHD), 1080p,
  720p или 480p. Выбранная высота — цель: если она больше или меньше
  исходника, кадр масштабируется Lanczos. 4K и 2K тяжелее для процессора
  и кодека; увеличение не добавляет деталей, но сохраняет выбранный размер;
• «Частота кадров» — как в исходнике (по умолчанию), 24, 25, 30, 50, 60 к/с
  или своё число от 1 до 240 («Своя…»). Длительность и звук не меняются:
  скорость ролика та же, кадров становится больше или меньше. «Повторы
  кадров» — быстро, но новых положений движения не появляется. «Интерполяция
  движения» — плавнее, но в разы медленнее и может ошибаться на тексте,
  мелких деталях и перекрытиях; применяется только при повышении частоты.
  При понижении частоты лишние кадры отбрасываются. Выбор частоты отключает
  копирование потоков. С маской частота меняется после наложения маски;
  нужна прогрессивная развёртка. Если частота совпадает с исходной, всё
  работает как раньше;
• «Формат результата», «Битрейт, кбит/с» и «Размер, МБ»: режимы размера и
  ручного битрейта взаимоисключающие. Введено число в поле битрейта — поле
  размера показывает «Авто» и не используется: один проход с заданным
  битрейтом, без проверки размера и повторного пережима. Очистили ручной
  битрейт — поле показывает «Авто (исходник)», возвращается размер, и только
  тогда параметры подбираются под цель.
• «Проходов под размер: 1 или 2» — сколько полных проходов разрешено при
  подборе под размер. «2» — второй проход только если после первого файл
  больше цели; третий не делается. При ручном битрейте выбор заблокирован:
  всегда один проход.

В режиме «MP4 для монтажа» и при извлечении звука используется основная
аудиодорожка, если она отмечена, иначе первая. В результате одна дорожка.
В MP4 и MOV без вырезки переносятся субтитры mov_text. Субтитры PGS
в MP4 не переносятся. Проверьте язык и субтитры в готовом видео.
При подборе под размер после каждого прохода файл проверяется. В прогрессе
видны подписи «Кодирую видео · проход 1 из 2» и при необходимости «Кодирую
видео · проход 2 из 2», между ними — «Проверяю размер». При ручном битрейте
размер не ограничение: фактический объём файла может отличаться от
битрейт × длительность, а проверки размера и пережима нет.


О ВИДЕО…

Крупная кнопка «О видео…» под предпросмотром, в одной строке с краткой
информацией о файле, открывает подробную карточку выбранного видео.
Вкладка «Основное» показывает контейнер, все потоки,
кодек с профилем и уровнем, разрешение и соотношение сторон, точную
частоту кадров, CFR/VFR, развёртку (progressive/top first/bottom first),
пиксельный формат, битность и субдискретизацию, цвет и HDR, битрейт,
аудио- и субтитровые дорожки с языком, названием, каналами и частотами,
а также теги файла.

«Битрейт» — график изменения видеопотока по времени: средний, пик и шаг
графика. «GOP» — таблица групп по ключевым кадрам: начало, длительность,
число пакетов, размер и битрейт. Глубокий разбор читает контейнер и пакеты
(видео не декодируется), поэтому идёт в фоне и не мешает окну.

Типы кадров I/P/B отдельно не считаются: для этого пришлось бы декодировать
весь фильм (на 12-минутном MTS это минуты). CFR/VFR определяется по
avg_frame_rate/r_frame_rate и признаку чересстрочности; для чересстрочного
1080i50 это CFR, а не VFR.


ПОДРОБНЕЕ… — О ЗВУКЕ

В звуковой панели в конце строки краткой информации есть кнопка
«Подробнее…». Она открывает карточку выбранного файла: контейнер, теги,
все аудиопотоки (кодек, профиль, каналы, частота, битрейт, формат сэмплов,
биты, язык, название, флаги и теги), обложку, если она есть, и подробный
анализ: громкость LUFS, речь, фон, низ, 0,5–3 и 3–6 кГц, сибилянты и ВЧ.
Анализ считается по первым 120 секундам или по всему файлу, если он короче.


ЦВЕТОКОРРЕКЦИЯ — КОЛЁСА И КРИВЫЕ

На вкладке «Видео» рядом с заголовком «Цвет и свет» есть кнопка
«Цветокоррекция…», а на вкладке «Улучшение» — такая же кнопка в ряду
основных действий. Она открывает отдельное окно для выбранного ролика.
Пока ролик не выбран, кнопка неактивна. Ручные колёса, кривые и HSL меняют
весь кадр. По эталону во вкладке «АВТО» есть локальная коррекция с RVM-маской
человека и отдельным фоном (см. ниже); это не свободные маски-области и не
трекинг.

Слева — кадр «до/после». Оранжевая шторка тянется мышью: слева исходник,
справа результат. Полоса над кадром перематывает по времени; проверяйте
светлые, тёмные сцены и кожу.

«Колёса»: Тени (Lift), Средние тона (Gamma), Света (Gain), Смещение
(Offset). Маркер внутри колеса задаёт оттенок диапазона: вправо — теплее,
влево — холоднее, вверх — зеленее, вниз — пурпурнее. Дорожка «Яркость» под
колесом усиливает или ослабляет этот диапазон. Двойной щелчок по колесу
или дорожке возвращает нейтраль. Под колесом — три поля R/G/B: их можно
вводить вручную (точка или запятая, до сотых) или менять стрелками ↑/↓
с шагом 0,01; Enter или щелчок вне поля фиксируют, Esc возвращает. Ввод
R/G/B двигает маркер колеса и «Яркость», а движение колеса обновляет числа.
Один шаг отменяется Ctrl+Z.

«Кривые»: общая кривая яркости и отдельные кривые R, G, B. Клик по полю
добавляет точку, перетаскивание её двигает, правая кнопка мыши или двойной
щелчок удаляет. Крайние точки по горизонтали закреплены. Общая кривая
применяется ко всем каналам, затем своя кривая канала.

«HSL»: шесть цветовых диапазонов — красные, жёлтые, зелёные, голубые,
синие и пурпурные. Для каждого отдельно правятся оттенок (−180…+180°),
насыщенность и светлота (−100…+100). Двойной щелчок по строке сбрасывает
её в ноль. HSL применяется после колёс и кривых; тот же фильтр получают
предпросмотр и итоговый файл.

«АВТО»: автоматический анализ и стартовая коррекция. Нажмите «Анализ и авто» —
программа берёт несколько кадров по всему ролику, смотрит медиану яркости,
тёмные и светлые участки, пересветы, средний цвет/баланс белого,
насыщенность и тёплые/кожные тона. В той же вкладке показывается разбор и
рекомендация. Доступны профили «Авто (по анализу)», «Техническая
нормализация», «Студийный светлый портрет», «Тёплый разговор» и
«Кинематографично». «Студийный светлый портрет» поднимает ровный свет,
сдерживает пересветы, охлаждает паразитный тёплый/оранжевый оттенок,
приглушает кислотные цвета фона и оставляет кожу естественной.
«Сила автокоррекции» — крупный ползунок 0…100 % с оранжевой ручкой и
оранжевой заливкой; «0» возвращает нейтраль. Его можно тянуть мышью,
щёлкать по дорожке или менять стрелками ←/→ (1 %, PageUp/PageDown — 10 %,
Home/End — края). Профиль и силу можно менять после анализа, предпросмотр
сразу обновляется. «Готово»
переносит результат в ручную панель «Основное», колёса, кривые и HSL — потом
всё можно доработать вручную, отменить или сбросить. Автоматика — стартовая
точка, а не замена колористу.

«Портрет / кожа…» и «Студия / фон…»: два слота эталона. В портретный
попадает фото диктора — с него берутся кожа/лицо и свет человека. В студийный
— кадр с нужным фоном. Если студия не выбрана, используется портрет. Выбор
сразу запускает анализ. При наличии портретного эталона KeyFlows строит
RVM-маску человека по кадрам и ведёт две ступени: фон отдельно, человек
отдельно. В цель человека подмешивается 20 % оттенка кожи; мягкая маска
человека используется и в предпросмотре, и в итоговом рендере. Сила 0…100 %
ослабляет обе ступени. В меню профиля появляются «По эталону» и «Убрать
эталон». Это локальная коррекция по образцу, а не изменение физического
света: сильная цветная подсветка лица уменьшается, но может остаться.
Локальный рендер заметно дольше обычного — маска считается по каждому кадру.
Обрезка, динамическая/статическая маска фона и чересстрочная развёртка с ним
пока несовместимы. Ручные правки после локального подбора применяются к обеим
ступеням вместе. После «Готово» результат оказывается в обычных настройках.

Ctrl+Z в окне отменяет ровно один последний шаг — включая авто-профиль,
смену профиля/силы и подбор по эталону; Ctrl+Y повторяет. История до 50
шагов. В главном окне Ctrl+Z по-прежнему отменяет последний вырез ролика.

Справа контрольные графики по кадру ПОСЛЕ коррекции:
• гистограмма RGB — частота уровней каждого канала;
• RGB Parade — уровни R/G/B по ширине кадра;
• яркостная волна;
• вектоскоп — облако цвета, кольца насыщенности, метки 75 % R/Y/G/C/B/M и
  линия кожи.
Под гистограммой — медиана яркости, доли чёрного/белого клиппинга и
насыщенность; под вектоскопом — доля тёплых/кожных, оттенок кожи и средний
баланс RGB. Это разные измерения одного кадра, а не одно число.

Слева от графиков — «Основное»: все 12 быстрых ползунков и пипетка баланса
белого. Она берёт точку с исходного кадра, а не с уже покрашенного.
«Отменить» / «Повторить» (Ctrl+Z / Ctrl+Y) ходят по истории правок;
«Сброс» возвращает всю коррекцию к нейтрали и тоже отменяется. «Отмена»
или Esc закрывает окно без применения, «Готово» переносит правку в KeyFlows.
При закрытии с несохранёнными изменениями программа спросит подтверждение.

Меню «Пресеты ▾» вверху окна содержит восемь готовых пресетов:
«Естественный портрет», «Тёплое кино», «Холодный триллер», «Яркий для
YouTube», «Мягкий плёночный», «Ретро-плёнка», «Ч/Б контраст» и «Тёплый
закат». Готовый пресет применяется одним нажатием. Там же можно сохранить
свою настройку под именем, применить её, переименовать или удалить.
Пресет включает быстрые ползунки, баланс белого, колёса, кривые и HSL;
свои пресеты хранятся в settings.json. При английском языке KeyFlows окно
и готовые пресеты показываются по-английски.

Коррекция хранится отдельно для каждого ролика и возвращается при выборе
файла; новый ролик начинает с текущих базовых настроек. При обработке
партии каждый файл получает свою коррекцию. Правка встраивается в итоговый
рендер до кодирования; из-за неё копирование потоков отключается. Исходник
не изменяется. На вкладке «Улучшение» правка ложится на улучшенный кадр и
уходит в рендер Topaz/Starlight/Real-ESRGAN.

Если исходник HDR/HLG/PQ, 10-битный или с нетипичной цветопередачей, окно
показывает предупреждение: KeyFlows выводит SDR/8-битный H.264, поэтому
точная цветопередача для HDR, 10-бит и LOG не гарантируется. Локальные
маски, трекинг и нодовый граф в это окно не входят.


УЛУЧШИТЬ ВИДЕО

• Блок «Цвет и свет» содержит девять ползунков −100…+100: Температура,
  Оттенок, Насыщенность; Экспозиция, Контрастность, Подсветка, Тени,
  Белые, Чёрные. Рядом с каждым есть поле со счётчиком: введите точное
  значение и нажмите Enter (или уйдите из поля). Отдельно сохранены
  ручные каналы «Цвет каналов» — Красный, Зелёный, Синий. Наведите мышь
  на строку плана — подсказка покажет текущие значения.
• Прежний ползунок «Яркость» теперь называется «Экспозиция» и считает
  шаги экспозиции. Температура и Оттенок правят баланс белого, а
  «Насыщенность» — насыщенность цвета. Рядом есть пипетка баланса белого:
  нажмите её и кликните по нейтральному серому/белому на кадре; «Сброс»
  пипетки убирает поправку. Подробнее — в разделе «ЦВЕТ И СВЕТ».
• «Подсветка» и «Тени» работают по кривой: «Тени +20» поднимает тёмные
  места, «Подсветка −20» приглушает пересветы. «Белые» и «Чёрные»
  управляют краями светлого и тёмного диапазона, «Контрастность» — общей
  S-кривой. Значения те же, что и в панели «Цвет и свет» на «Улучшении».
• Пресеты-заготовки: «Чуть сочнее», «Контрастнее», «Кинематографично»,
  «Мягкий свет для монтажа» — расставляют ползунки, дальше их можно крутить.
• Как только двигаете ползунок, пресет переключается на «Свои настройки»;
  «Сохранить пресет» запоминает текущие значения под именем. Пресеты
  хранятся в krasivo-presets.json рядом с программой.
• Улучшения работают при перекодировании. Если потоки копируются
  (MTS → MP4 копией), картинка не меняется — так и задумано.


ХРОМАКЕЙ И МАСКИ

Порядок всегда один: сначала улучшения, потом хромакей, потом маска.
Её задача — сделать зелёный фон ровным, а не убрать его: кеинг остаётся
за монтажной программой.

• Хромакей картинку не красит: он НЕ усиливает зелень и не подмешивает
  цвет. Он только заливает фон одним ровным зелёным — и всё.
• Маски доступны ТОЛЬКО при включённом хромакее. Выключили хромакей —
  маски сбрасываются, остаются только настройки изображения.
• «Способ:» — как программа ищет человека. Когда включаете «Динамическую
  маску», окно выбора открывается само; потом его можно открыть этой кнопкой.
  Выбор запоминается.
  • «Эвристика (цвет)» — быстро, по зелёному: человеком считается всё
    не-зелёное внутри оболочки экрана. Может ошибаться на зелёной одежде и
    в тенях.
  • «Модель фона (выборка кадров)» — запоминает неподвижный фон ролика и
    ищет то, что с ним не совпадает. Хорошо работает с комнатой вокруг
    экрана, но стартует несколько секунд.
  • «AI MediaPipe» — нейросеть находит человека в каждом кадре и не зависит
    от цвета экрана. Модель (~244 КБ) скачивается один раз по кнопке в окне
    способа и проверяется по SHA-256. Если на быстром движении сеть потеряет
    руку или кисть, они подхватываются по зелёному экрану. Куски рамы, стенда
    и стены у краёв экрана, которые сеть приняла за человека, убираются
    по модели фона.
  • «AI RVM (медленная)» — нейросеть Robust Video Matting. Лучше держит
    кисти и руки, но считает кадры последовательно и медленнее MediaPipe.
    Модель (~15 МБ) скачивается один раз по кнопке в окне способа и
    проверяется по SHA-256. Комнату вокруг экрана убирает сама, без модели
    фона.
  • «AI RVM ResNet50 (максимальное качество)» — та же RVM, но тяжёлый вариант
    ResNet50. Модель (~108 МБ) скачивается один раз; работает медленнее
    MobileNetV3 примерно в 2,4 раза. На пробе `00003` заметного выигрыша
    против MobileNetV3 не было — включать, если где-то не хватает его качества.
  • «Проработка:» — только для AI MediaPipe. «Обычный» — один проход сети;
    «Тщательный» — два прохода (кадр и зеркальный), вероятности усредняются.
    Тщательный медленнее, но реже ошибается на краях и мелких деталях.
• «Динамическая маска» — считается сама для каждого кадра: весь фон,
  то есть экран вместе с комнатой, заливается одним ровным зелёным,
  а человек остаётся как снят. Градиент экрана, тёмные края и швы
  при этом исчезают. Как именно искать человека — задаёт «Способ:»:
  по умолчанию это модель фона, но можно выбрать эвристику, AI MediaPipe,
  AI RVM или AI RVM ResNet50.
• «Статическая маска» — контур задаётся один раз. По умолчанию это
  прямоугольник с отступом 5 %; кнопка «Редактировать маску» (она видна
  только при статической) открывает редактор узлов. Заливается всё,
  что снаружи контура, поэтому обводите то, что должно остаться.
• Одновременно работает только один режим маски.
• «Растушёвка» (0…30 px, по умолчанию 7,5) смягчает край, её значение
  в px видно рядом с ползунком; «Граница»
  (−100…+100) сдвигает маску внутрь или наружу.
• «Пипетка» берёт цвет заливки прямо с кадра и помнит его до конца
  сеанса, «Сброс» возвращает средний цвет экрана.
• Цвет заливки — медиана зелёных пикселей в центральной части кадра.
  Маска ищется по исходным цветам, а не по кадру с улучшениями: иначе
  усиление зелёного принимает тёмную одежду за экран.

Контуры масок лежат во временной папке и удаляются при закрытии программы.


АВТОКОНВЕРТЕР — ФАЙЛ НА ЯРЛЫК

Переключатель «Автоконвертер» — вверху справа, слева от вкладок.
Оранжевый — включён, серый — выключен. При первом запуске он включён.
Включённый автоконвертер держит на рабочем столе и в «Отправить» ярлыки
«KeyFlows — Автоконвертер». Выключили — ярлыки убираются в резервную папку
в настройках программы. Бросок файла на такой ярлык при выключенном
переключателе не запускает скрытую обработку: файл открывается в обычном
окне KeyFlows с сообщением, что автоконвертер выключен, и его можно
обработать вручную. Включили — ярлыки возвращаются из резерва.

На рабочем столе и в меню «Отправить» есть ярлык «KeyFlows — Автоконвертер».
Перетащите на него звуковой или видеофайл — программа запустится без окна
и обработает файл по сохранённым настройкам. Звук — по настройкам звука,
видео — по настройкам видео. Результат ляжет рядом с исходником.

В трее появится чёрный квадратик с оранжевой вращающейся шестерёнкой.
При наведении мыши подсказка покажет: «Идет конвертация: выполнено - 42%».
Правая кнопка мыши открывает меню:
• «Пауза» — приостановить обработку;
• «Продолжить» — вернуться к работе;
• «Остановить» — отменить конвертацию и убрать недоделанный файл;
• «Выйти» — закрыть программу.

После «Остановить» значок остаётся в трее — закройте его через «Выйти».

Когда всё готово, из трея выйдет сообщение «Готово! Конвертация выполнена.»,
и программа закроется. Если файл не получилось обработать, появится
сообщение с причиной, а значок останется в трее до нажатия «Выйти».

Можно бросить сразу несколько файлов — они обработаются по очереди.


ОКНО «КОДЕКИ…»

Кнопка сверху справа открывает окно (перенесено из TransFormator):
• таблица «Компонент / Есть / Версия / Для чего»: галочка — есть,
  красный крестик — нет;
• «Проверить версию FFmpeg» — спросить gyan.dev, какой выпуск ffmpeg последний;
• «Обновить ffmpeg» — скачать около 120 МБ, сверить контрольную сумму,
  проверить пробной сборкой и включить; встроенный ffmpeg остаётся запасным;
• «Вернуть встроенный» — удалить скачанный и снова работать штатным;
• «Отмена» — прервать загрузку (окно можно закрыть, загрузка продолжится).

Проверка KeyFlows в справке выполняется отдельно от проверки FFmpeg. После обновления новый ffmpeg работает
сразу, перезапускать программу не нужно.


ЕСЛИ ЧТО-ТО НЕ ТАК

• «Маски не нажимаются» — включите «Обработать хромакей»: без него масок нет.
• «Маска съедает лишнее» — сдвиньте «Границу» в минус (заливка отступит
  от человека) или уменьшите «Растушёвку».
• «AI MediaPipe недоступен» — откройте «Способ:», проверьте статус модуля и
  скачайте модель (~244 КБ) кнопкой «Скачать модель»; путь показан там же.
• «AI RVM недоступен» — откройте «Способ:», проверьте статус OpenCV DNN и
  скачайте модель (~15 МБ) кнопкой «Скачать модель»; путь показан там же.
• «Зелёный стал другим» — заливка берёт цвет с кадра; нажмите «Сброс»,
  чтобы вернуть средний цвет экрана.
• «Улучшения не сработали» — при копировании потоков картинка не меняется.
  Выберите пресет с перекодированием (сжатие или конвертацию).
• «Пропал звук или субтитры» — сверьте основную дорожку в исходнике.
  При вырезке субтитры не переносятся. Для MP4 без вырезки нужен mov_text.
• «Во время воспроизведения нет маски» — так задумано: в движении показывается
  исходник с цветом; маска возвращается на паузе и при покадровом шаге.
• «В просмотре нет маски» — проверьте кнопку «Маска: вкл/выкл» рядом с ▶;
  при выключенной маске модель для предпросмотра не считается.
• «Звук в предпросмотре появился не сразу» — первый запуск один раз
  распаковывает дорожку; дальше звук играет сразу.
• «Вырез не попал в файл» — после X в строке плана должно появиться «Вырез»
  или «Вырезов: N»; при вырезах копирование потоков отключается, файл
  перекодируется.
• «Видео обрабатывается долго» — динамическая маска считается по кадрам:
  на длинном файле это минуты. «Остановить» прервёт работу.
• «Чересстрочное видео» — при развёртке «Прогрессивная» программа
  разворачивает его сама (bwdif). В колонке параметров можно выбрать
  «Верхнее поле первым» или «Нижнее поле первым» — при кодировании
  сохраняется/создаётся чересстрочная развёртка; копирование потоков
  развёртку не меняет.
• Проверка программы без окна: KeyFlows.exe --selftest, отчёт
  krasivo-selftest.txt появится в папке временных файлов.


УЛУЧШАЙЗЕР ВИДЕО — МОДЕЛИ, ЦВЕТ, ОТРЕЗОК, ОЧЕРЕДЬ

Третья вкладка «Улучшение» расположена рядом с «Видео». Вверху справа в
одну строку стоят два независимых списка моделей. Оранжевая точка и слово
«выбрана» показывают, какой список сейчас работает.

• Верхний список — модели Topaz Video. KeyFlows не устанавливает Topaz и
  не скачивает его модели. Если Topaz Video не найден, список серый, а
  подсказка объясняет, что установить его нужно самостоятельно. Если Topaz
  уже установлен, откройте менеджер моделей Topaz Video, загрузите нужные
  модели и нажмите «Проверить». Кнопка «Как установить» открывает справку.
  Iris Medium рекомендуется по умолчанию; Starlight Precise 2.6 остаётся
  последним пунктом с предупреждением «ОЧЕНЬ МЕДЛЕННО».
• Нижний — бесплатные открытые модели Real-ESRGAN. Они не требуют Topaz.
  Нажмите «Кодеки → модели…» (или в окне «Кодеки» — «Бесплатные модели ИИ…»).
  Там три варианта: Real-ESRGAN General для реального видео, Real-ESRGAN
  Anime для рисунков 2D и более быстрая Real-ESRGAN Anime Video x2 для
  аниме-видео. Последние две не предназначены для живого человека.
  Веса не входят в KeyFlows.exe: кнопка «Скачать выбранную» берёт архив
  (около 45 МБ) из официального релиза Real-ESRGAN на GitHub, проверяет
  SHA-256 и кладёт веса в папку пользователя. Повторные модели берутся из
  уже скачанного архива. Движок ncnn-Vulkan (BSD-3-Clause) встроен.
  Это медленный покадровый расчёт: на RTX 3060 General обрабатывает один
  кадр 1080p примерно за 18 секунд. Он может перерисовывать мелкие буквы,
  текст на майке и детали лица. Поэтому проба бесплатной модели — один кадр,
  а перед полным рендером показывается оценка времени и предупреждение.
• Модель и настройки «Цвет и свет» общие для всех режимов. Смена модели
  сбрасывает старый предпросмотр.

ЦВЕТ И СВЕТ

Кнопка «Цвет и свет ▸» раскрывает справа панель с девятью ползунками
от −100 до +100: Температура, Оттенок, Насыщенность; Экспозиция,
Контрастность, Подсветка, Тени, Белые, Чёрные. Ноль — нейтрально.
В балансе белого нажмите пипетку и кликните по серому или белому участку
оригинала: KeyFlows подберёт множители R/G/B, чтобы точка стала нейтральной.
Слишком тёмная точка отклоняется. «Убрать» очищает баланс, «Сбросить» —
все поправки панели. Слева всегда неизменённый оригинал, справа —
улучшенный кадр с цветокоррекцией; он обновляется сразу после ползунка.
Цвет встраивается в итоговый рендер. Те же девять настроек и пипетка есть
во вкладке «Видео»; там дополнительно сохранены ручные каналы R/G/B.

ОТРЕЗОК И СОХРАНЕНИЕ ПРИ ОСТАНОВКЕ

Под картинкой строка «Рендер:». Выберите «весь ролик» или «отрезок».
Для отрезка введите начало и конец как мм:сс или чч:мм:сс, например
00:00 и 00:30; можно указать первую или конкретную часть ролика.
Строка под полями показывает длительность и число кадров. «Улучшить
отрезок» после успешной пробы создаёт отдельный файл …_улучшено_фрагмент.mp4
со звуком только этого отрезка. Оригинал не меняется.

Во время полного рендера или рендера отрезка доступны две кнопки:
«Остановить и сохранить» — ffmpeg штатно закрывает MP4, а Starlight и
бесплатная модель собирают уже готовые кадры в проигрываемый фрагмент.
Сохранённое время показывается в строке состояния. Если рендерился весь
ролик, файл получает имя …_улучшено_фрагмент.mp4, а не имя полного итога.
«Отменить без сохранения» удаляет недописанный результат. Если ни один кадр
ещё не готов, сохранять нечего. Остановленный фрагмент — самостоятельный
клип; полный рендер после проверки запускается заново.

ПАКЕТНАЯ ОЧЕРЕДЬ

Кнопка «Пакетная очередь…» открывает окно очереди. Добавьте туда несколько
видео кнопкой «Добавить видео…» или перетащите сразу несколько файлов
(либо папку) в основную область «Улучшения». Один файл открывается как
раньше; несколько — в окне очереди. Модель, «Цвет и свет» и весь ролик
целиком выбираются одни для всей очереди и фиксируются при старте.
Файлы обрабатываются последовательно на одной видеокарте. У каждого свой
статус: ожидает, улучшается, готово, фрагмент сохранён, ошибка, остановлено.
Ошибка одного файла не прекращает остальные. В конце — сводка, кнопки
«Повторить неготовые» и «Убрать готовые». Уже готовые файлы не переделываются.
«Остановить и сохранить» сохраняет готовую часть текущего файла и снимает
остальные как не начатые. «После текущего» даёт доделать текущий файл
целиком и затем останавливает очередь. «Отменить без сохранения» удаляет
текущий результат, остальные не запускаются. Перед стартом показывается
подтверждение с числом файлов и оценкой времени для медленных моделей.
Список очереди хранится до закрытия KeyFlows.

СКАЧАТЬ ВИДЕО С САЙТОВ

В верхней строке справа, между «Кодеки…» и «Справка», есть кнопка
«Скачать видео…». Она открывает отдельное окно; звук, видео и улучшайзер
менять не нужно. Окно умеет скачивать публичные ролики YouTube, Rutube,
VK Video, Facebook, X (Twitter), Reddit, TikTok и Instagram через открытый
yt-dlp. Reddit часто требует авторизацию — для него понадобится свой
cookies.txt. «Одноклассники» из списка убраны. Вставьте полную ссылку http или https в поле «Ссылка на видео»:
работает обычное Ctrl+V, когда курсор в поле, и даже когда фокус на кнопке
окна — тогда ссылка сама попадёт в поле. Есть также кнопка «Вставить».
Это ссылка на один ролик; плейлист целиком не скачивается.

«Качество» по умолчанию — 1080p. Значение — наибольшая высота загрузки, а не
апскейл: если 1080p у ролика есть, предпочтение отдаётся H.264/AVC в MP4 со
звуком AAC; для портретного или квадратного видео предел считается и по
ширине. Если нужной высоты нет, скачается лучшее доступное более низкое
качество. В списке также 2160p (4K UHD), 1440p (2K QHD), 720p, 480p и
«Оригинал — как у источника (размер и ориентация)» без ограничения: этот
вариант сохраняет исходные отображаемые ширину, высоту и поворот. Видео и
звук при необходимости берутся раздельно и объединяются встроенным ffmpeg
в один MP4.

«Куда сохранять» по умолчанию указывает на папку «Загрузки» пользователя.
Путь можно изменить в поле или кнопкой «Обзор…». Имя файла — название
ролика и [идентификатор], например «Название [id].mp4»; недопустимые в
Windows символы заменяются. Фактическая папка последнего готового видео
сразу запоминается и подставляется при следующем запуске.
Во время загрузки показываются этап (видео, затем звук), проценты,
скачанные и общие байты, скорость и ориентировочное оставшееся время.
«Отменить загрузку» останавливает только текущую загрузку и удаляет её
временные файлы .part; ранее готовые файлы остаются. После финиша кнопки
«Открыть видео», «Открыть папку», «В “Улучшение” →» и «В “Видео” →» — две
последние передают скачанный файл на нужную вкладку (Ctrl+Shift+E или
Ctrl+Shift+V). Качество, папка и путь cookies запоминаются.

Совместимость видео. Если сайт отдаёт видео в HEVC/H.265 (так бывает у
TikTok), VP9 или AV1 (так бывает у Facebook), KeyFlows после загрузки
автоматически перекодирует его в H.264
High с yuv420p и AAC. Иначе на Windows плеер может показать чёрный экран при
работающем звуке. В строке состояния на время перекодирования пишется
«Перекодирую в H.264…»; разрешение и длительность сохраняются, звук
становится AAC 192 кбит/с. Исходные отображаемые размеры и ориентация
сохраняются: ffmpeg сам поворачивает кадр по матрице поворота исходника и
записывает H.264 уже в правильной ориентации; частота кадров передаётся без
изменения. Например, телефонный ролик 576×1024 с поворотом 90° стал
1024×576 без метаданных поворота — на экране он выглядит так же, как исходник.
При отмене во время этого шага недописанный файл
удаляется. Эта же проверка работает для уже скачанного файла, выбранного
в вопросе о дубликате: «Открыть существующий» или «Переименовать» при
несовместимом HEVC/H.265/VP9/AV1 сначала исправят его в H.264.

В список также добавлен TikTok. Встроенный yt-dlp содержит его экстрактор,
однако TikTok может ограничивать загрузку по IP или требовать cookies;
если сервер отвечает «IP address is blocked», это ограничение TikTok, а не
ошибка ввода ссылки. Тем не менее TikTok может быть доступен с вашей сети.
Instagram тоже добавлен в список: поддерживаются публичные посты, ролики и
Reels (ссылки instagram.com/p/…, /reel/…, /tv/…). Instagram часто требует
входа даже для публичных роликов; выберите браузер, где вы вошли в Instagram,
или укажите cookies.txt. Закрытые аккаунты и Stories без ваших cookies
недоступны. Если Instagram отвечает, что нужно войти, обратите внимание на
подсказку в окне загрузчика.
«Одноклассники» по решению пользователя из списка источников убраны;
ссылки ok.ru/clip/ по-прежнему получают понятное объяснение о
неподдерживаемом формате.

Если ролик с таким идентификатором уже лежит в выбранной папке, до начала
скачивания появляется вопрос «Это видео уже скачано». Выборы:
«Открыть существующий» — ничего не скачивать и показать готовый файл;
«Скачать копию» — загрузить ещё раз и сохранить рядом с именем
«(копия).mp4» (следующие — «(копия 2).mp4» и т. д.);
«Переименовать…» — переименовать уже существующий файл, не скачивая его
повторно; «Отмена» — не менять файлы. Существующий файл без вашего выбора
не перезаписывается и не удаляется.

Некоторые ролики требуют входа или подтверждения возраста. Для этого есть
два способа использовать ваши собственные cookies.

Способ 1 — войти через браузер. В поле «Войти через браузер, где вы уже
вошли в нужный сайт» выберите установленный Chrome, Edge, Firefox, Opera,
Brave, Vivaldi или Chromium. Войдите на нужный сайт (YouTube, Instagram и др.)
в этом браузере заранее.
Cookies из выбранного браузера читаются локально только при нажатии
«Скачать» и передаются только сайту этого видео; KeyFlows их не показывает
и не сохраняет в настройках — запоминается лишь название браузера. Профиль
yt-dlp выбирает сам (самый свежий). Если браузер не читается, закройте его
и повторите либо выберите другой браузер.

Способ 2 — экспортировать cookies.txt. У Chrome (иногда и у Edge) встроенное
чтение может закончиться ошибкой «Failed to decrypt with DPAPI»: браузер
защищает свои cookies. Это не значит, что вы не вошли в YouTube. Тогда
экспортируйте cookies в файл:
1. Установите в Chrome расширение «Get cookies.txt LOCALLY» со страницы:
   https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc
   Расширение отдельное, в KeyFlows не входит.
2. Откройте нужный сайт (например, youtube.com или instagram.com) под своим
   аккаунтом и обновите страницу.
3. Нажмите значок пазла «Расширения» справа вверху и выберите
   «Get cookies.txt LOCALLY».
4. Экспортируйте в формате Netscape cookies.txt, не JSON. Chrome обычно
   сохраняет файл в C:\\Users\\Имя\\Downloads\\cookies.txt.
5. В KeyFlows в строке Cookies.txt нажмите «Выбрать…» и укажите этот файл.
   Поле браузера само переключится на «Не использовать».
6. Нажмите «Скачать». Имя файла может быть любым, в том числе
   «cookies (1).txt»; важен формат Netscape.

Файл cookies.txt KeyFlows сам не создаёт: поле пустое, пока вы его не
выберете. Cookies действуют как пароль от аккаунта: не пересылайте файл
и после успешной загрузки удалите его. Пароли аккаунта KeyFlows не читает,
DRM и платный доступ не обходит. Скачивайте только доступный вам контент
с соблюдением авторских прав и правил сайта. Сообщение YouTube «Sign in to
confirm you're not a bot» — проверка входа, а не обязательно приватность:
права менеджера канала её не отменяют. Ошибки сайта, отсутствие
интернета, недоступность или необходимость cookies показываются в окне
загрузчика с подсказкой. Встроенный Node.js и официальный yt-dlp-ejs
используются для JavaScript-проверки YouTube; версии yt-dlp 2026.12.12 и
yt-dlp-ejs 0.9.0 входят в сборку. Интернет используется только для вашей
загрузки; если сайт изменил защиту, поддержка может потребовать более
нового yt-dlp.


ОБЩЕЕ

• «Остановить» останавливает работу; уже сделанные файлы остаются.
• Журнал внизу рассказывает, что сделано и что пропущено.
• «Открыть папку» показывает папку с результатом.
• Язык (Русский / English) — сверху справа. Настройки и пресеты
  запоминаются до следующего запуска.
• Обычный запуск — одно окно: второй запуск поднимает уже открытое.
  Автоконвертер с ярлыка (когда переключатель включён) работает отдельной
  скрытой копией и окна не показывает.
• Подсказка появляется, если задержать мышь на любом элементе управления:
  кнопке, ползунке, списке, переключателе или строке файла.


АВТОРЫ

Идея, реализация — Алексей Кудря (Alex A. Lex), Илья Белых (Mrak).
Программирование — AI DeepSeek (агент lead).
Собрано на Python: tkinter, Pillow, OpenCV, NumPy, MediaPipe, ffmpeg внутри exe.

Версия %VERSION% · 29.12.2026
""".replace("%VERSION%", VERSION)

# заголовки разделов справки — их подсвечиваем оранжевым
HELP_HEADERS = (
    "ЧТО ЭТО",
    "КАК ПОЛЬЗОВАТЬСЯ",
    "ЗВУК — ЧТО ДЕЛАЕТ",
    "АНАЛИЗ — СПРАВА В ОКНЕ",
    "ВИДЕО — ЧТО ДЕЛАЕТ",
    "О ВИДЕО…",
    "ПОДРОБНЕЕ… — О ЗВУКЕ",
    "ЦВЕТОКОРРЕКЦИЯ — КОЛЁСА И КРИВЫЕ",
    "УЛУЧШИТЬ ВИДЕО",
    "ХРОМАКЕЙ И МАСКИ",
    "АВТОКОНВЕРТЕР — ФАЙЛ НА ЯРЛЫК",
    "ОКНО «КОДЕКИ…»",
    "УЛУЧШАЙЗЕР ВИДЕО — МОДЕЛИ, ЦВЕТ, ОТРЕЗОК, ОЧЕРЕДЬ",
    "ЦВЕТ И СВЕТ",
    "ОТРЕЗОК И СОХРАНЕНИЕ ПРИ ОСТАНОВКЕ",
    "ПАКЕТНАЯ ОЧЕРЕДЬ",
    "СКАЧАТЬ ВИДЕО С САЙТОВ",
    "ЕСЛИ ЧТО-ТО НЕ ТАК",
    "ОБЩЕЕ",
    "АВТОРЫ",
)


def help_text() -> str:
    """Краткая английская справка и полная русская версия."""
    if i18n.LANG == "en":
        return f"""KEYFLOWS {VERSION}

QUICK START

Drop a file into the main window or click the drop area. Choose a tab, check your settings and click Start processing. Results are saved beside the original with a new name. Check the result before sharing it.

AUDIO

Use Before and After to compare a short sample. Choose noise reduction, de-essing, normalization, EQ and the output format. These tools process sound. They do not transcribe or translate speech.

VIDEO

Choose an editing preset, a size target, conversion or audio extraction. A selected height can enlarge or reduce a video. Choose Same as source to keep its height. Set the two markers to edit a range. Use Color grading for corrections and scopes. Draw a separate static mask for each source before processing a batch.

Frame rate can stay as the source (default), or be set to 24, 25, 30, 50, 60 fps or a custom value from 1 to 240. Duration and audio do not change. Frame duplication is fast; motion interpolation is smoother but much slower and may show artifacts. Interpolation applies only when raising the frame rate. Changing the rate turns off stream copy. With a mask, the rate changes after the mask is applied. Progressive scan is required.

Check the audio language before exporting. Editing and extraction use the default audio track, or the first if none is marked. MP4 text subtitles (mov_text) are retained on uncut MP4/MOV exports. Cuts drop subtitles. Check the output, especially with multiple tracks.

ENHANCE

Use Ctrl+Shift+E on the Video tab to send the selection to Enhance. Use Ctrl+Shift+V to send the result back. Compare a short preview before rendering. Topaz is optional and installed separately. Free models can be downloaded from Codecs.

DOWNLOAD VIDEO

Paste a single public video URL, choose a quality limit and a folder, then click Download. YouTube, Rutube, VK Video, Facebook, X (Twitter), Reddit, TikTok and Instagram are supported. Instagram posts, Reels and videos may require sign-in even when public; choose a signed-in browser or cookies.txt if asked. Use only content you have permission to download. Do not share sign-in files.

UPDATES

Check for KeyFlows updates contacts GitHub only when clicked. Confirm to open the release page in your browser. Nothing is installed automatically. Check FFmpeg version under Codecs checks the media tool separately.

The complete Russian manual is available in Russian mode. Open README for release notes."""

    return HELP_TEXT


class HelpWindow(tk.Toplevel):
    """«Справка» — как в TransFormator: живой логотип и описание работы.

    Слева в шапке идёт анимация «волна → шестерёнка → кинолента», рядом
    название и подпись; ниже — текст справки с оранжевыми заголовками;
    внизу — «Открыть README» и «Закрыть».
    """

    _frames_cache: list | None = None

    def __init__(self, app: "App") -> None:
        super().__init__(app.root)
        self.app = app
        self.title(i18n.translate("Справка — KeyFlows"))
        self.configure(bg=PANEL)
        self.transient(app.root)
        self.resizable(True, True)
        self.minsize(620, 480)
        app._place_centered(self, 820, 680)
        self._anim_job = None
        self._idx = 0

        head = tk.Frame(self, bg=PANEL2)
        head.pack(fill="x")
        self.canvas = tk.Canvas(head, width=150, height=110, bg=PANEL2,
                                highlightthickness=0)
        self.canvas.pack(side="left", padx=(14, 10), pady=10)
        self._qr_images: list[ImageTk.PhotoImage] = []
        self._qr_labels: list[tk.Label] = []
        self._build_donate(head)
        titles = tk.Frame(head, bg=PANEL2)
        titles.pack(side="left", fill="x", expand=True)
        self.lbl_title = tk.Label(titles, text=i18n.translate(TITLE), bg=PANEL2,
                                  fg=TEXT, font=("Segoe UI", 18, "bold"), anchor="w")
        self.lbl_title.pack(fill="x", pady=(16, 0))
        self.lbl_sub = tk.Label(
            titles,
            text=i18n.translate("звук → шестерёнка → кинолента: обработка звука и видео"),
            bg=PANEL2, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_sub.pack(fill="x")

        # низ занимает строка кнопок, текст получает остаток места
        foot = tk.Frame(self, bg=PANEL)
        foot.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        readme = app._outline_button(foot, i18n.translate("Открыть README"),
                                     self.open_readme)
        readme.master.pack(side="left")
        self.check_button = app._outline_button(
            foot, i18n.translate("Обновить KeyFlows…"), self.check_release)
        self.check_button.master.pack(side="left", padx=8)
        self._release_job = None
        close_btn = app._outline_button(foot, i18n.translate("Закрыть"), self.close)
        close_btn.master.pack(side="right")

        body = tk.Frame(self, bg=PANEL)
        body.pack(fill="both", expand=True, padx=14, pady=12)
        frame = tk.Frame(body, bg=BORDER, padx=1, pady=1)
        frame.pack(fill="both", expand=True)
        self.text = tk.Text(frame, wrap="word", relief="flat", bd=0, bg="#171a1f",
                            fg=TEXT, font=("Segoe UI", 10), padx=14, pady=12,
                            spacing1=2, spacing3=2, insertbackground=TEXT,
                            highlightthickness=0)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("h", font=("Segoe UI", 10, "bold"),
                                foreground=ACCENT, spacing1=10, spacing3=2)
        self.text.tag_configure("k", font=("Consolas", 9), background=PANEL2)
        self._insert_help()
        self.text.configure(state="disabled")

        self._start_anim()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())

    def retranslate(self):
        self.title(i18n.translate("Справка — KeyFlows"))
        for lbl, label in self._qr_labels:
            lbl.configure(text=i18n.translate(label))
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self._insert_help()
        self.text.configure(state="disabled")

    def _insert_help(self):
        for line in help_text().splitlines():
            heading = line.strip() in HELP_HEADERS or (i18n.LANG == "en" and line.isupper())
            self.text.insert("end", line + "\n", ("h",) if heading else ())

    def check_release(self) -> None:
        """Сеть работает в отдельном потоке, Tk — только в основном."""
        if self._release_job is not None:
            return
        self.check_button.configure(state="disabled", text=i18n.translate("Проверяю…"))
        results = queue.SimpleQueue()

        def worker():
            try:
                results.put(keyflows_release.latest())
            except Exception:
                results.put(None)

        def poll():
            try:
                tag = results.get_nowait()
            except queue.Empty:
                self._release_job = self.after(120, poll)
                return
            self._release_job = None
            self.check_button.configure(state="normal", text=i18n.translate("Обновить KeyFlows…"))
            if tag is None:
                messagebox.showwarning(TITLE, i18n.translate("Не удалось проверить обновления KeyFlows. Повторите позже."), parent=self)
            elif keyflows_release.version(tag) <= keyflows_release.version(VERSION):
                messagebox.showinfo(TITLE, i18n.translate("Новых версий нет.") + f" KeyFlows {VERSION}", parent=self)
            else:
                msg = f"KeyFlows {VERSION} → {tag}\n" + i18n.translate("Открыть официальный выпуск на GitHub для скачивания?")
                if messagebox.askyesno(TITLE, msg, parent=self):
                    import webbrowser
                    url = keyflows_release.release_url(tag)
                    try:
                        opened = webbrowser.open(url)
                    except (OSError, webbrowser.Error):
                        opened = False
                    if not opened:
                        messagebox.showinfo(TITLE, url, parent=self)

        threading.Thread(target=worker, daemon=True).start()
        self._release_job = self.after(120, poll)

    # --- шапка: QR-коды справа ----------------------------------------------
    def _build_donate(self, parent: tk.Frame) -> None:
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        box = tk.Frame(parent, bg=PANEL2)
        box.pack(side="right", padx=(6, 16), pady=(8, 8))
        for label, filename in (("Boosty", "qr_boosty.png"),
                                ("Сбер", "qr_sber.png")):
            path = base / filename
            if not path.exists():
                continue
            try:
                im = Image.open(path).convert("RGBA")
                im.thumbnail((80, 80), Image.LANCZOS)
                photo = ImageTk.PhotoImage(im)
            except Exception:                          # noqa: BLE001
                continue
            self._qr_images.append(photo)
            block = tk.Frame(box, bg=PANEL2)
            block.pack(side="left", padx=(0, 12))
            lbl = tk.Label(block, text=i18n.translate(label), bg=PANEL2, fg=ACCENT,
                           font=("Segoe UI", 9, "bold"))
            lbl.pack()
            self._qr_labels.append((lbl, label))
            tk.Label(block, image=photo, bg=PANEL2, bd=0).pack(pady=(2, 0))

    # --- анимация ------------------------------------------------------------
    def _photos(self) -> list:
        if HelpWindow._frames_cache:
            return HelpWindow._frames_cache
        from PIL import ImageTk

        import logo_kr

        photos = [ImageTk.PhotoImage(im) for im in logo_kr.morph_frames(28, 140)]
        HelpWindow._frames_cache = photos
        return photos

    def _start_anim(self) -> None:
        try:
            self._photos_list = self._photos()
        except Exception:                              # noqa: BLE001
            self._photos_list = []
        self._tick()

    def _tick(self) -> None:
        if not self.winfo_exists():
            return
        if self._photos_list:
            self._idx = (self._idx + 1) % len(self._photos_list)
            try:
                self.canvas.delete("all")
                self.canvas.create_image(75, 55, image=self._photos_list[self._idx])
            except tk.TclError:
                return
        try:
            self._anim_job = self.after(70, self._tick)
        except tk.TclError:
            pass

    # --- прочее --------------------------------------------------------------
    def open_readme(self) -> None:
        """Открыть README рядом с программой (или вложенный в сборку)."""
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        candidates = [Path(sys.executable).parent / "README.md"]
        if not getattr(sys, "frozen", False):
            candidates.append(Path(__file__).resolve().parent / "README.md")
        candidates += [base / "README.md", Path(sys.executable).parent / "README.txt"]
        for path in candidates:
            if path.exists():
                try:
                    os.startfile(path)                  # noqa: S606
                except OSError as exc:
                    messagebox.showerror(
                        TITLE, i18n.translate(f"Не удалось открыть файл: {exc}"))
                return
        messagebox.showinfo(
            TITLE, i18n.translate("Файл README.md не найден рядом с программой."))

    def close(self) -> None:
        if self._anim_job:
            try:
                self.after_cancel(self._anim_job)
            except tk.TclError:
                pass
        if self._release_job is not None:
            self.after_cancel(self._release_job)
            self._release_job = None
        self.app.help_win = None
        self.destroy()


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    if "--selftest" in sys.argv:
        ok, text = core.selftest()
        try:
            text += "\n" + vcore.selftest_mask()
        except Exception as exc:                       # noqa: BLE001
            text += f"\nмаска: ОШИБКА ({exc})"
            ok = False
        try:
            report = vcore.selftest_resolution()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nразрешения: ОШИБКА ({exc})"
            ok = False
        try:
            text += "\n" + vcore.selftest_fps()
        except Exception as exc:                       # noqa: BLE001
            text += f"\nчастота кадров: ОШИБКА ({exc})"
            ok = False
        try:
            text += "\n" + vcore.selftest_cut()
        except Exception as exc:                       # noqa: BLE001
            text += f"\nвырез: ОШИБКА ({exc})"
            ok = False
        try:
            text += "\n" + video_details.selftest()
        except Exception as exc:                       # noqa: BLE001
            text += f"\nметаданные: ОШИБКА ({exc})"
            ok = False
        try:
            text += "\n" + mask_engines.selftest()
        except Exception as exc:                       # noqa: BLE001
            text += f"\nAI: ОШИБКА ({exc})"
            ok = False
        try:
            report = cgrade.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nЦветокоррекция: ОШИБКА ({exc})"
            ok = False
        try:
            report = cstudio.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nЦветокоррекция+: ОШИБКА ({exc})"
            ok = False
        try:
            report = color_scope.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nЦветоскопы: ОШИБКА ({exc})"
            ok = False
        try:
            report = cpresets.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nГотовые пресеты: ОШИБКА ({exc})"
            ok = False
        try:
            report = caut.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nАвтоцвет: ОШИБКА ({exc})"
            ok = False
        try:
            report = cperson.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nАвтоцвет-человек: ОШИБКА ({exc})"
            ok = False
        try:
            import free_models as _free_models
            report = _free_models.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nБесплатные ИИ-модели: ОШИБКА ({exc})"
            ok = False
        try:
            import downloader_core as _downloader_core
            report = _downloader_core.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nЗагрузчик видео: ОШИБКА ({exc})"
            ok = False
        try:
            report = upscale_backend.selftest()
            text += "\n" + report
            if "ОШИБКА" in report:
                ok = False
        except Exception as exc:                       # noqa: BLE001
            text += f"\nУлучшайзер: ОШИБКА ({exc})"
            ok = False
        try:
            import sounddevice as sd

            device = sd.query_devices(sd.default.device[1])
            text += f"\nплеер: вывод «{device['name']}» на месте, "
            text += f"{int(device['max_output_channels'])} канала"
        except Exception as exc:                       # noqa: BLE001
            text += f"\nплеер: ОШИБКА ({exc})"
            ok = False
        (Path(tempfile.gettempdir()) / "krasivo-selftest.txt").write_text(text + "\n", encoding="utf-8")
        sys.exit(0 if ok else 1)
    auto_files = auto_files_from_args(sys.argv)
    auto_requested = "--auto" in sys.argv
    auto_on = auto_converter_enabled()
    if auto_files and auto_on:
        # Автоконвертер не показывает окно и не конфликтует с открытым KeyFlows:
        # он работает отдельной скрытой копией.
        App(background=True, auto_files=auto_files).run()
        sys.exit(0)
    if auto_requested and not auto_on:
        # Выключенный автоконвертер не конвертирует тайно: файлы из --auto
        # открываются в обычном окне, чтобы их можно было обработать вручную.
        App().run()
        sys.exit(0)
    if already_running():
        sys.exit(0)
    App().run()
