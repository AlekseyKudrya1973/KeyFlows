# -*- coding: utf-8 -*-
"""Загрузчик видео с YouTube, Rutube, VK Video и Facebook через yt-dlp.

yt-dlp и официальный yt-dlp-ejs поставляются отдельными wheel-архивами в
каталоге vendor и импортируются прямо из них. Для YouTube-задач подписи
используется официальный yt-dlp-ejs и встроенный Node.js. Видео скачивается
локально; пароли, cookies браузера и DRM KeyFlows не обходит. Приватным или
возрастным роликам может понадобиться собственный Netscape cookies.txt.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

YTDLP_VERSION = "2026.12.12"
EJS_VERSION = "0.9.0"
DEFAULT_HEIGHT = 1080
# (подпись в списке, ограничение по высоте; None — лучшее доступное)
QUALITIES: tuple[tuple[str, int | None], ...] = (
    ("1080p — рекомендуется (Full HD)", 1080),
    ("720p — легче и меньше", 720),
    ("480p — компактно", 480),
    ("Оригинал — как у источника (размер и ориентация)", None),
)
LEGACY_QUALITY_LABELS = {"Лучшее доступное — без ограничения": None}
SUPPORTED_NAMES = "YouTube · Rutube · VK Video · Facebook · X (Twitter) · Reddit · TikTok"
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class DownloadCancelled(RuntimeError):
    pass


class DuplicateCancelled(RuntimeError):
    """Ролик уже есть; пользователь выбрал «Отмена» в вопросе о копии."""


def vendor_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "vendor"
    return Path(__file__).resolve().parent / "vendor"


def _ensure_ytdlp_path() -> None:
    for name in (f"yt_dlp-{YTDLP_VERSION}-py3-none-any.whl",
                 f"yt_dlp_ejs-{EJS_VERSION}-py3-none-any.whl"):
        folder = vendor_dir()
        if not (folder / name).is_file():
            folder = Path(__file__).resolve().parent / "vendor"
        path = str(folder / name)
        if path not in sys.path:
            sys.path.insert(0, path)


def _ytdlp():
    _ensure_ytdlp_path()
    import yt_dlp
    return yt_dlp


def node_path() -> Path | None:
    """Сначала встроенный Node.js, затем системный из PATH."""
    for folder in (vendor_dir(), Path(__file__).resolve().parent / "vendor"):
        candidate = folder / "runtime" / "node.exe"
        if candidate.is_file():
            return candidate
    found = shutil.which("node")
    return Path(found) if found else None


def ffmpeg_dir() -> Path:
    try:
        import video_core as vcore
        return Path(vcore._ffmpeg()).resolve().parent
    except Exception:                                  # noqa: BLE001
        return Path(__file__).resolve().parent


def default_download_dir() -> Path:
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.home()


def format_selector(max_height: int | None = DEFAULT_HEIGHT) -> str:
    """Лучший MP4/H.264 до нужной высоты; запасные варианты для HLS и портрета."""
    if max_height is None:
        return ("bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]/"
                "bestvideo+bestaudio/best")
    h = int(max_height)
    return (
        f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[ext=m4a]/"
        f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/"
        f"bestvideo[width<={h}]+bestaudio/best[width<={h}]/best"
    )


def quality_height(label: str) -> int | None:
    if label in LEGACY_QUALITY_LABELS:
        return LEGACY_QUALITY_LABELS[label]
    for title, value in QUALITIES:
        if title == label:
            return value
    return DEFAULT_HEIGHT


def normalize_quality_label(label: str | None) -> str:
    if label in LEGACY_QUALITY_LABELS:
        return QUALITIES[-1][0]
    if label in [q[0] for q in QUALITIES]:
        return str(label)
    return QUALITIES[0][0]


def _clean_error(exc: BaseException) -> str:
    text = _ANSI.sub("", str(exc)).strip()
    text = re.sub(r"^ERROR:\s*", "", text)
    text = re.sub(r"\s*\(caused by .*\)\s*$", "", text, flags=re.S)
    if len(text) > 700:
        text = text[:700].rstrip() + "…"
    low = text.lower()
    if any(k in low for k in ("sign in", "login", "log in", "cookies", "not available in your country",
                              "age-restricted", "age restricted", "confirm you’re not a bot",
                              "confirm you're not a bot", "not a robot")):
        text += ("\nПодсказка: ролик может требовать вход, возрастное подтверждение или "
                 "регион. Укажите свой cookies.txt (кнопка «Cookies…») или проверьте ссылку в браузере. "
                 "Приватные видео, платные материалы и DRM KeyFlows не обходит.")
    elif "unsupported url" in low:
        text += (f"\nПодсказка: нужна ссылка на публичный ролик {SUPPORTED_NAMES}.")
    elif "video unavailable" in low or "this video is unavailable" in low:
        text += "\nПодсказка: видео удалено, приватное или недоступно в вашем регионе."
    elif "http error 403" in low or "forbidden" in low:
        text += "\nПодсказка: сайт отклонил доступ. Ссылка может устареть, требовать входа или ограничена регионом."
    return text


class _Logger:
    def __init__(self, emit) -> None:
        self.emit = emit

    def debug(self, msg) -> None:
        pass

    def warning(self, msg) -> None:
        text = _ANSI.sub("", str(msg)).strip()
        if text and self.emit is not None:
            self.emit({"type": "warning", "text": text[:500]})

    def error(self, msg) -> None:
        pass


def _primary_info(info):
    if isinstance(info, dict) and info.get("_type") in ("playlist", "multi_video"):
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise RuntimeError("В плейлисте не найдено доступных видео.")
        return entries[0]
    return info


def find_existing(destination: Path, info: dict) -> list[Path]:
    """Найти в папке уже готовые файлы этого ролика по [id] в имени."""
    vid = str(info.get("id") or "").strip()
    if not vid:
        return []
    marker = f"[{vid}]"
    try:
        found = [p for p in destination.iterdir()
                 if p.is_file() and marker in p.name
                 and p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov", ".m4v")
                 and ".part" not in p.name.lower()]
    except OSError:
        return []
    # Основной файл — обычно самый короткий; копии с «(копия)» идут после.
    return sorted(found, key=lambda p: (" (копия" in p.stem, len(p.name), p.name.lower()))


def _make_result(final: Path, info: dict, *, existing: bool = False, renamed: bool = False) -> dict:
    return {"path": final, "title": info.get("title") or final.stem,
            "extractor": info.get("extractor_key") or info.get("extractor") or "",
            "duration": float(info.get("duration") or 0), "width": info.get("width"),
            "height": info.get("height"), "format_id": info.get("format_id") or "",
            "size": final.stat().st_size, "existing": bool(existing), "renamed": bool(renamed)}


def _video_codec(ffprobe: Path, path: Path) -> str:
    try:
        done = subprocess.run(
            [str(ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.stdout.strip().splitlines()[0].lower() if done.stdout.strip() else ""
    except Exception:                                  # noqa: BLE001
        return ""


def _transcode_h264(ffmpeg: Path, source: Path, cancel_event, emit) -> None:
    """VP9/AV1 внутри MP4 на Windows часто показывает чёрный экран. Перекодируем в H.264/AAC."""
    temp = source.with_name(source.stem + ".h264.tmp.mp4")
    err = temp.with_suffix(".log")
    temp.unlink(missing_ok=True)
    cmd = [str(ffmpeg), "-hide_banner", "-nostats", "-y", "-loglevel", "error",
           "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
           "-map_metadata", "0", "-map_chapters", "0", "-fps_mode", "passthrough",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", str(temp)]
    if emit is not None:
        emit({"type": "transcode", "text": "Видео было в несовместимом HEVC/H.265, VP9 или AV1 — перекодирую в H.264 для Windows…"})
    try:
        with open(err, "wb") as error_file:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=error_file,
                                    stdin=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            while proc.poll() is None:
                if cancel_event.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:                  # noqa: BLE001
                        try:
                            proc.kill()
                        except OSError:
                            pass
                    raise DownloadCancelled("Загрузка отменена во время перекодирования")
                time.sleep(0.15)
        if proc.returncode != 0 or not temp.is_file() or temp.stat().st_size == 0:
            detail = ""
            try:
                detail = err.read_text(encoding="utf-8", errors="replace").strip()[-500:]
            except OSError:
                pass
            raise RuntimeError("Не удалось перекодировать видео в совместимый H.264: " + (detail or f"код ffmpeg {proc.returncode}"))
        os.replace(temp, source)
    finally:
        temp.unlink(missing_ok=True)
        try:
            err.unlink(missing_ok=True)
        except OSError:
            pass


def _copy_stem(existing: Path) -> str:
    base = re.sub(r" \(копия(?: \d+)?\)$", "", existing.stem)
    candidate = base + " (копия)"
    n = 2
    trial = existing.with_name(candidate + ".mp4")
    while trial.exists():
        candidate = f"{base} (копия {n})"
        trial = existing.with_name(candidate + ".mp4")
        n += 1
    return candidate


def download(url: str, destination: Path, height: int | None = DEFAULT_HEIGHT, *,
             cancel_event: threading.Event | None = None, emit=None,
             cookiefile: str | Path | None = None, on_duplicate=None) -> dict:
    """Скачать один публичный ролик. Возвращает сведения о готовом файле.

    emit(event: dict): progress / warning / merge. Отмена — установить cancel_event.
    """
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Вставьте полную ссылку http:// или https:// на видео.")
    if (parsed.hostname or "").lower().endswith(("ok.ru", "odnoklassniki.ru")) and "/clip/" in parsed.path:
        raise RuntimeError(
            "Клипы «Одноклассников» (ссылки ok.ru/clip/…) встроенный yt-dlp пока не поддерживает: "
            "для анонимного доступа сервер перенаправляет такую ссылку на страницу входа. "
            "Обычные видео ok.ru/video/… скачиваются. Для клипа можно открыть его в браузере и сохранить "
            "доступным для вас способом либо запросить поддержку /clip/ в yt-dlp.")
    if cancel_event is None:
        cancel_event = threading.Event()
    dest = Path(destination).expanduser()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Не удалось создать папку загрузки: {exc}") from None
    if not os.access(dest, os.W_OK):
        raise RuntimeError(f"Нет доступа на запись в папку {dest}")
    yt_dlp = _ytdlp()
    node = node_path()
    # yt-dlp ищет ffprobe по PATH. Рядом с нашим ffmpeg он лежит в подпапке
    # ffprobe (и в исходниках, и внутри распакованного однофайлового exe).
    ffdir = ffmpeg_dir()
    probe_dir = ffdir / "ffprobe"
    extra = [str(ffdir)]
    if (probe_dir / "ffprobe.exe").is_file():
        extra.insert(0, str(probe_dir))
    current_path = os.environ.get("PATH") or ""
    parts = current_path.split(os.pathsep) if current_path else []
    if any(part not in parts for part in extra):
        os.environ["PATH"] = os.pathsep.join(extra + parts)
    temps: set[str] = set()
    state = {"finished_components": 0}

    def send(event: dict) -> None:
        if emit is not None:
            try:
                emit(event)
            except Exception:                          # noqa: BLE001
                pass

    def progress_hook(d: dict) -> None:
        if cancel_event.is_set():
            raise DownloadCancelled("Загрузка отменена")
        for key in ("tmpfilename", "filename"):
            if d.get(key):
                temps.add(str(d[key]))
        info = d.get("info_dict") or {}
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            percent = (downloaded * 100.0 / total) if total else None
            is_audio = info.get("vcodec") == "none"
            send({"type": "progress", "status": status,
                  "stage": "audio" if is_audio else "video", "percent": percent,
                  "downloaded": downloaded, "total": total,
                  "speed": d.get("speed"), "eta": d.get("eta"),
                  "title": info.get("title") or ""})
        elif status == "finished":
            state["finished_components"] += 1
            send({"type": "progress", "status": "component_finished",
                  "stage": "finished", "percent": 100.0,
                  "downloaded": d.get("downloaded_bytes") or 0,
                  "total": d.get("total_bytes") or d.get("total_bytes_or_estimate") or 0,
                  "title": info.get("title") or ""})
        elif status == "error":
            send({"type": "warning", "text": "Один из потоков завершился ошибкой, yt-dlp попробует запасной вариант."})

    def postproc_hook(d: dict) -> None:
        if cancel_event.is_set():
            raise DownloadCancelled("Загрузка отменена")
        if d.get("status") == "started" and d.get("postprocessor") in ("Merger", "FFmpegMerger"):
            send({"type": "merge", "text": "Видео и звук загружены — собираю MP4…"})

    opts = {
        "format": format_selector(height),
        "noplaylist": True,
        "playlist_items": "1",
        "outtmpl": str(dest / "%(title).160B [%(id)s].%(ext)s"),
        "merge_output_format": "mp4",
        "windowsfilenames": True,
        "restrictfilenames": False,
        "continuedl": True,
        "overwrites": False,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "concurrent_fragment_downloads": 4,
        "quiet": True,
        "no_warnings": False,
        "logger": _Logger(send),
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [postproc_hook],
        "ffmpeg_location": str(ffdir),
        "js_runtimes": ({"node": {"path": str(node)}} if node is not None else {}),
    }
    if cookiefile:
        cookie_path = Path(cookiefile)
        if not cookie_path.is_file():
            raise RuntimeError(f"Файл cookies не найден: {cookie_path}")
        opts["cookiefile"] = str(cookie_path)

    def existing_result(path: Path, *, renamed: bool = False) -> dict:
        """Готовый старый файл тоже чиним, если он HEVC/VP9/AV1 и не играет в Windows."""
        codec = _video_codec(probe_dir / "ffprobe.exe", path)
        if path.suffix.lower() != ".mp4" or (codec and codec != "h264"):
            _transcode_h264(ffdir / "ffmpeg.exe", path, cancel_event, emit)
            codec = "h264"
        res = _make_result(path, prelim, existing=True, renamed=renamed)
        res["video_codec"] = codec or "h264"
        return res

    send({"type": "stage", "text": "Получаю сведения о ролике и выбираю формат…"})
    info = None
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            # Сначала только сведения: так мы до байтов загрузки знаем id,
            # название и окончательное имя и можем проверить дубликат.
            prelim = _primary_info(ydl.extract_info(url, download=False))
            if not isinstance(prelim, dict):
                raise RuntimeError("Сайт не вернул сведения о видео.")
            if cancel_event.is_set():
                raise DownloadCancelled("Загрузка отменена")
            existing = find_existing(dest, prelim)
            if existing:
                action = ("open",) if on_duplicate is None else on_duplicate(existing, prelim)
                if cancel_event.is_set():
                    raise DownloadCancelled("Загрузка отменена")
                if isinstance(action, (tuple, list)) and action and action[0] == "rename":
                    old = existing[0]
                    new = Path(action[1]).expanduser()
                    if new.parent.resolve() != dest.resolve():
                        new = dest / new.name
                    if new == old:
                        return existing_result(old)
                    if new.exists():
                        raise RuntimeError(f"Файл с именем «{new.name}» уже есть — выберите другое имя.")
                    os.replace(old, new)
                    return existing_result(new, renamed=True)
                if isinstance(action, (tuple, list)):
                    action = action[0] if action else None
                if action in ("open", "existing"):
                    return existing_result(existing[0])
                if action == "cancel" or action is None:
                    raise DuplicateCancelled("Видео уже скачано — загрузка не начата.")
                if action == "copy":
                    new_stem = _copy_stem(existing[0])
                    escaped = new_stem.replace("%", "%%")
                    template = str(dest / (escaped + ".%(ext)s"))
                    opts["outtmpl"] = template
                    # Внутри YoutubeDL строка outtmpl уже преобразована в словарь.
                    ydl.params["outtmpl"] = {"default": template}
                else:
                    raise DuplicateCancelled("Видео уже скачано — загрузка не начата.")
            send({"type": "stage", "text": "Скачиваю выбранный формат…"})
            info = _primary_info(ydl.extract_info(url, download=True))
    except DuplicateCancelled:
        raise
    except BaseException as exc:                       # noqa: BLE001
        if cancel_event.is_set() or isinstance(exc, DownloadCancelled):
            _cleanup_temps(temps, dest)
            raise DownloadCancelled("Загрузка отменена") from None
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        raise RuntimeError(_clean_error(exc)) from None
    if cancel_event.is_set():
        _cleanup_temps(temps, dest)
        raise DownloadCancelled("Загрузка отменена")
    if not isinstance(info, dict):
        raise RuntimeError("Сайт не вернул сведения о видео.")
    candidates: list[Path] = []
    for rd in info.get("requested_downloads") or []:
        for key in ("filepath", "_filename", "filename"):
            if rd.get(key):
                candidates.append(Path(rd[key]))
    for key in ("filepath", "_filename"):
        if info.get(key):
            candidates.append(Path(info[key]))
    final = next((p for p in candidates if p.is_file() and p.stat().st_size > 0), None)
    if final is None:
        for p in candidates:
            for ext in (".mp4", ".mkv", ".webm", ".mov"):
                q = p.with_suffix(ext)
                if q.is_file() and q.stat().st_size > 0:
                    final = q
                    break
            if final is not None:
                break
    if final is None:
        raise RuntimeError("Загрузка завершилась, но готовый видеофайл не найден в папке назначения.")
    ffprobe = probe_dir / "ffprobe.exe"
    codec = _video_codec(ffprobe, final)
    if final.suffix.lower() != ".mp4" or (codec and codec != "h264"):
        try:
            _transcode_h264(ffdir / "ffmpeg.exe", final, cancel_event, emit)
        except DownloadCancelled:
            final.unlink(missing_ok=True)
            raise
        codec = "h264"
    result = _make_result(final, info)
    result["video_codec"] = codec or "h264"
    return result


def _cleanup_temps(temps: set[str], destination: Path) -> None:
    for raw in temps:
        p = Path(raw)
        try:
            # Только временные файлы этой загрузки. Готовый .mp4 здесь не
            # трогаем: отмена после успешной сборки не должна его удалять.
            if (".part" in p.name.lower() or p.suffix.lower() in (".ytdl", ".temp")) and p.is_file():
                p.unlink(missing_ok=True)
        except OSError:
            pass


def _is_recent(path: Path, seconds: int = 3600) -> bool:
    try:
        import time
        return time.time() - path.stat().st_mtime < seconds
    except OSError:
        return False


def selftest() -> str:
    yt_dlp = _ytdlp()
    version = yt_dlp.version.__version__
    try:
        import yt_dlp_ejs
        ejs = str(yt_dlp_ejs.version)
    except Exception:                                  # noqa: BLE001
        ejs = "нет"
    node = node_path()
    if node is None:
        node_info = "нет (YouTube может быть ограничен)"
    else:
        try:
            result = subprocess.run([str(node), "--version"], capture_output=True, text=True,
                                    timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            node_info = result.stdout.strip() or "на месте"
            if result.returncode != 0:
                raise RuntimeError("node не запустился")
        except Exception as exc:                       # noqa: BLE001
            node_info = "ошибка: " + str(exc)
    from yt_dlp.extractor import gen_extractor_classes
    keys = {e.ie_key() for e in gen_extractor_classes()}
    need = ("Youtube", "Rutube", "VK", "Facebook", "Twitter", "Reddit", "TikTok")
    missing = [k for k in need if k not in keys]
    if missing:
        raise RuntimeError("нет экстракторов: " + ", ".join(missing))
    return (f"Загрузчик: yt-dlp {version}, yt-dlp-ejs {ejs}, Node.js {node_info}; "
            f"YouTube/Rutube/VK/Facebook/X (Twitter)/Reddit/TikTok на месте; по умолчанию до 1080p; ок")
