# -*- coding: utf-8 -*-
"""Кодеки: что есть, чего нет, обновление ffmpeg по кнопке.

Перенесено из TransFormator (codecs_tf.py) один в один:
* inventory()        — таблица для окна «Кодеки…»: ffmpeg и его кодировщики,
                       декодеры, OpenCV, Pillow, NumPy, перетаскивание.
* update_ffmpeg()    — скачать свежий ffmpeg с gyan.dev ТОЛЬКО по кнопке, проверить
                       SHA-256, проверить пробной сборкой видео и включить. Встроенный
                       ffmpeg остаётся запасным: «Вернуть встроенный» отключает новый.
* active_ffmpeg()    — какой ffmpeg включён сейчас (скачанный, если он цел).

В интернет программа ходит только из update_ffmpeg() / latest_version() — их зовёт
окно «Кодеки…» по нажатию кнопки.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

# ---------------------------------------------------------------- откуда качать ---
GYAN_BASE = "https://www.gyan.dev/ffmpeg/builds/"
VERSION_URL = GYAN_BASE + "release-version"
ZIP_URL = GYAN_BASE + "ffmpeg-release-essentials.zip"
SHA_URL = ZIP_URL + ".sha256"
MAX_DOWNLOAD = 400 * 1024 * 1024               # больше — точно что-то не то
USER_AGENT = "KeyFlows/3.9 (+ffmpeg update)"

# кодировщики, которыми пишет эта программа: (имя в ffmpeg, для чего)
APP_ENCODERS = (
    ("h264_nvenc", "видео: MP4, MOV, MKV через видеокарту"),
    ("libx264", "видео: MP4, MOV, MKV на процессоре"),
    ("libvpx-vp9", "видео: WebM"),
    ("aac", "звук: MP4, MOV, MKV"),
    ("libopus", "звук: WebM"),
    ("libmp3lame", "звук: MP3"),
    ("libvorbis", "звук: OGG"),
    ("flac", "звук: FLAC"),
    ("pcm_s24le", "звук: WAV 24 бита"),
    ("pcm_s16le", "звук: WAV 16 бит"),
    ("pcm_s24be", "звук: AIFF 24 бита"),
)

# декодеры, которыми программа читает исходники: (имя в ffmpeg, для чего)
APP_DECODERS = (
    ("h264", "чтение: H.264 (MP4, MTS)"),
    ("hevc", "чтение: H.265 (MP4, MTS)"),
    ("mpeg4", "чтение: MPEG-4 (AVI)"),
    ("ac3", "чтение: AC-3 (MTS)"),
    ("eac3", "чтение: E-AC-3 (MTS)"),
    ("pcm_bluray", "чтение: PCM Blu-ray (MTS)"),
)

# пробная сборка после скачивания: формат результата → кодировщик видео
SMOKE_VIDEO = (("mp4", "libx264"), ("webm", "libvpx-vp9"), ("mov", "libx264"))
# и звук: формат → кодировщик
SMOKE_AUDIO = (("m4a", "aac"), ("mp3", "libmp3lame"), ("ogg", "libvorbis"),
               ("opus", "libopus"), ("flac", "flac"), ("wav", "pcm_s24le"))

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

# Обновление ffmpeg (сборки gyan.dev для Windows) работает только в Windows.
UPDATER_OK = os.name == "nt"


# ------------------------------------------------------------- где что лежит ---

def store_dir() -> Path:
    """%LOCALAPPDATA%\\KeyFlows\\codecs — сюда кладётся скачанный ffmpeg."""
    for var in ("LOCALAPPDATA", "APPDATA"):
        val = os.getenv(var)
        if val:
            return Path(val) / "KeyFlows" / "codecs"
    return Path(tempfile.gettempdir()) / "KeyFlows" / "codecs"


def _active_file() -> Path:
    return store_dir() / "active.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _installed_path(value: str) -> Path | None:
    exe = Path(value)
    root = store_dir().resolve()
    if (not exe.is_absolute() or exe.name.lower() != "ffmpeg.exe"
            or not re.fullmatch(r"ffmpeg-[0-9]+(?:\.[0-9]+){0,3}(?:-[0-9]+)?", exe.parent.name)
            or exe.parent.parent != store_dir() or exe.resolve() != root / exe.parent.name / exe.name):
        return None
    return exe


# уже проверенный скачанный ffmpeg: (ключ файлов, путь); чтобы не считать SHA-256
# по сто мегабайт на каждый вызов
_active_cache: dict = {}


def _read_active() -> str | None:
    try:
        data = json.loads(_active_file().read_text(encoding="utf-8"))
        exe = _installed_path(data["path"])
        digest = data["sha256"]
        if exe and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
            return str(exe) if _sha256(exe) == digest else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def active_ffmpeg() -> str | None:
    """Скачанный ffmpeg, если он включён и не подменён (сверка SHA-256)."""
    if not UPDATER_OK:
        return None
    try:
        record = _active_file().stat()
        data = json.loads(_active_file().read_text(encoding="utf-8"))
        exe = Path(str(data.get("path", "")))
        st = exe.stat()
        key = (record.st_mtime_ns, record.st_size, st.st_size, st.st_mtime_ns)
    except (OSError, ValueError, TypeError):
        return None
    if _active_cache.get("key") == key:
        return _active_cache.get("path")
    path = _read_active()
    _active_cache["key"], _active_cache["path"] = key, path
    return path


# все операции с хранилищем по очереди: обновление, установка, «Вернуть встроенный»
_OP_LOCK = threading.RLock()


class Busy(RuntimeError):
    """С кодеками уже идёт другая операция."""

    def __init__(self) -> None:
        super().__init__("с кодеками уже идёт другая операция — дождитесь её конца")


def _take_lock() -> None:
    if not _OP_LOCK.acquire(blocking=False):
        raise Busy()


def use_bundled() -> str:
    """Выключить скачанный ffmpeg и удалить его — снова работает встроенный.

    "clean" — встроенный работает, скачанного не осталось; "pending" — встроенный
    работает, но часть файлов занята; "active" — запись о скачанном убрать не удалось.
    """
    _take_lock()
    try:
        try:
            _active_file().unlink(missing_ok=True)
        except OSError:
            return "active"
        _active_cache.clear()
        _probe_cache.clear()
        return "clean" if _remove_versions(keep=None) else "pending"
    finally:
        _OP_LOCK.release()


def has_leftovers() -> bool:
    """Остались ли в хранилище скачанные файлы (включённые или нет)."""
    try:
        return any(d.name == "active.json" or _managed(d.name) for d in store_dir().iterdir())
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _managed(name: str) -> bool:
    if name == "active.tmp":
        return True
    return bool(re.fullmatch(r"ffmpeg-[0-9]+(?:\.[0-9]+){0,3}(?:-[0-9]+)?|\.staging-.*|"
                             r"\.old-.*|\.download-.*", name))


def _remove_versions(keep: Path | None) -> bool:
    """Удалить скачанные версии ffmpeg (кроме keep) и остатки установок.

    Ссылки и точки соединения не открываются. True — ничего лишнего не осталось.
    """
    clean = True
    try:
        entries = list(store_dir().iterdir())
    except FileNotFoundError:
        return True
    except OSError:
        return False
    for d in entries:
        if keep is not None and d.name == keep.name:
            continue
        if not _managed(d.name):
            continue
        if d.is_symlink() or getattr(d, "is_junction", lambda: False)():
            continue
        if d.name == "active.tmp" or (d.is_file() and d.name.startswith(".download-")):
            try:
                d.unlink()
            except OSError:
                clean = False
            continue
        if not d.is_dir():
            continue
        shutil.rmtree(d, ignore_errors=True)
        clean = clean and not d.exists()
    return clean


# ------------------------------------------------------------- что умеет ffmpeg ---

_probe_cache: dict[tuple, dict] = {}


def _run(args: list[str], timeout: float = 20) -> str:
    out = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    return (out.stdout + out.stderr).decode("utf-8", "replace")


def probe(ff: str | None) -> dict:
    """Версия ffmpeg, его кодировщики и декодеры (кэш на время работы программы)."""
    if not ff:
        return {"version": "", "encoders": set(), "decoders": set()}
    try:
        st = Path(ff).stat()
        key = (ff, st.st_size, st.st_mtime_ns)
    except OSError:
        key = (ff, 0, 0)
    if key in _probe_cache:
        return _probe_cache[key]
    info = {"version": "", "encoders": set(), "decoders": set()}
    try:
        m = re.search(r"ffmpeg version (\S+)", _run([ff, "-hide_banner", "-version"]))
        info["version"] = m.group(1) if m else ""
        for kind in ("encoders", "decoders"):
            text = _run([ff, "-hide_banner", f"-{kind}"])
            info[kind] = set(re.findall(r"^\s*[VAS][\w.]{5}\s+(\S+)", text, re.M))
    except (OSError, subprocess.SubprocessError):
        pass
    _probe_cache[key] = info
    return info


def short_version(full: str) -> str:
    """«9.0.2-essentials_build-www.gyan.dev» → «9.0.2»."""
    m = re.match(r"n?(\d+(?:\.\d+)*)", full or "")
    return m.group(1) if m else (full or "")


def _vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def ffmpeg_path() -> str | None:
    """Действующий ffmpeg этой программы (скачанный или встроенный)."""
    import audio_core

    try:
        return audio_core.find_ffmpeg()
    except FileNotFoundError:
        return None


def inventory() -> list[tuple[str, bool, str, str]]:
    """Строки окна «Кодеки…»: (компонент, есть ли, версия/подробности, для чего)."""
    rows: list[tuple[str, bool, str, str]] = []

    try:
        import tkinterdnd2
        dnd_ver = getattr(tkinterdnd2, "__version__", "") or ""
        dnd_ok = True
    except Exception:                                  # noqa: BLE001
        dnd_ver, dnd_ok = "", False
    rows.append(("tkinterdnd2", dnd_ok, dnd_ver, "перетаскивание файлов в окно"))

    try:
        import numpy
        np_ver = numpy.__version__
    except Exception:                                  # noqa: BLE001
        np_ver = ""
    rows.append(("NumPy", bool(np_ver), np_ver, "расчёт маски и обработка звука"))

    try:
        import PIL
        pil_ver = PIL.__version__
    except Exception:                                  # noqa: BLE001
        pil_ver = ""
    rows.append(("Pillow", bool(pil_ver), pil_ver, "предпросмотр кадра, заливка маски"))

    try:
        import cv2
        cv_ver = cv2.__version__
        cv_ok = True
    except Exception:                                  # noqa: BLE001
        cv_ver, cv_ok = "", False
    rows.append(("OpenCV", cv_ok, cv_ver, "динамическая маска по кадрам"))

    ff = ffmpeg_path()
    info = probe(ff)
    source = "скачанный" if ff and ff == active_ffmpeg() else "встроенный"
    rows.append(("ffmpeg", bool(info["version"]),
                 f"{short_version(info['version'])} · {source}" if info["version"] else "не найден",
                 "видео и звук: чтение и запись"))
    for enc, why in APP_ENCODERS:
        rows.append((f"  {enc}", enc in info["encoders"], "", why))
    for dec, why in APP_DECODERS:
        rows.append((f"  {dec}", dec in info["decoders"], "", why))
    return rows


# ----------------------------------------------------------------- обновление ---

def _gyan_url(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and parts.netloc.lower() in ("www.gyan.dev", "gyan.dev")


class _GyanRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _gyan_url(newurl):
            raise RuntimeError("сервер перенаправил на небезопасный адрес")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url: str, timeout: float = 30):
    if not _gyan_url(url):
        raise ValueError("expected https://www.gyan.dev")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.build_opener(_GyanRedirect()).open(req, timeout=timeout)


def latest_version(timeout: float = 20) -> str:
    """Номер последнего выпуска ffmpeg на gyan.dev (например, «9.1»)."""
    with _get(VERSION_URL, timeout) as resp:
        text = resp.read(64).decode("ascii", "replace").strip()
    if not re.fullmatch(r"\d+(\.\d+){0,3}", text):
        raise RuntimeError(f"непонятный ответ сервера: {text[:40]}")
    return text


def is_newer(remote: str, local_full: str) -> bool:
    return _vtuple(remote) > _vtuple(short_version(local_full))


def _encode_video(ff: str, out: Path, encoder: str) -> None:
    """Пробная сборка видео: 5 кадров 64×48 через нужный кодировщик."""
    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "64x48", "-r", "25", "-i", "-",
           "-c:v", encoder, "-pix_fmt", "yuv420p"]
    if encoder == "libvpx-vp9":
        cmd += ["-deadline", "realtime", "-cpu-used", "5", "-row-mt", "1"]
    elif encoder == "libx264":
        cmd += ["-preset", "veryfast"]
    cmd.append(str(out))
    proc = subprocess.run(cmd, input=b"\x80" * (64 * 48 * 3 * 5), capture_output=True,
                          timeout=180, creationflags=_NO_WINDOW)
    if proc.returncode != 0 or not out.exists() or out.stat().st_size < 200:
        raise RuntimeError(f"новый ffmpeg не прошёл проверку (нет: {out.suffix.lstrip('.')})")


def _encode_audio(ff: str, out: Path, encoder: str) -> None:
    """Пробная сборка звука: 0,2 с тишины через нужный кодировщик."""
    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.2",
           "-c:a", encoder, str(out)]
    proc = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=_NO_WINDOW)
    if proc.returncode != 0 or not out.exists() or out.stat().st_size < 100:
        raise RuntimeError(f"новый ffmpeg не прошёл проверку (нет: {out.suffix.lstrip('.')})")


def _smoke(ff: str) -> None:
    """Новый ffmpeg должен собрать маленькое видео и звук всеми нашими кодировщиками."""
    info = probe(ff)
    missing = sorted({name for name, _why in APP_ENCODERS if name not in info["encoders"]})
    if not info["version"] or missing:
        raise RuntimeError("новый ffmpeg не прошёл проверку (нет: "
                           + (", ".join(missing) or "version") + ")")
    with tempfile.TemporaryDirectory(prefix="krasivo_ff_") as tmp:
        folder = Path(tmp)
        for fmt, encoder in SMOKE_VIDEO:
            _encode_video(ff, folder / f"t.{fmt}", encoder)
        for fmt, encoder in SMOKE_AUDIO:
            _encode_audio(ff, folder / f"t.{fmt}", encoder)


def install_ffmpeg(zip_path: Path, version: str, expected_sha: str, stop=None) -> str:
    """Проверить архив по SHA-256, достать bin/ffmpeg.exe, проверить и включить."""
    _take_lock()
    try:
        return _install(zip_path, version, expected_sha, stop)
    finally:
        _OP_LOCK.release()


def _install(zip_path: Path, version: str, expected_sha: str, stop) -> str:
    expected_sha = (expected_sha or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise RuntimeError("контрольная сумма с сервера не похожа на SHA-256")
    if _sha256(zip_path) != expected_sha:
        raise RuntimeError("архив не совпал с контрольной суммой — он повреждён или подменён; "
                           "ничего не установлено")
    with zipfile.ZipFile(zip_path) as zf:
        names = []
        for item in zf.infolist():
            parts = item.filename.replace("\\", "/").lower().split("/")
            if parts[-2:] == ["bin", "ffmpeg.exe"]:
                if (len(parts) not in (2, 3) or any(p in ("", ".", "..") or ":" in p for p in parts)
                        or not 0 < item.file_size <= MAX_DOWNLOAD):
                    raise RuntimeError("в архиве не найден bin/ffmpeg.exe")
                names.append(item)
        if len(names) != 1:
            raise RuntimeError("в архиве не найден bin/ffmpeg.exe")
        if not re.fullmatch(r"[0-9]+(\.[0-9]+){0,3}", version):
            raise RuntimeError(f"непонятный ответ сервера: {version[:40]}")
        store_dir().mkdir(parents=True, exist_ok=True)
        # всё готовится в своей временной папке; включённый ffmpeg не трогается,
        # пока новый не прошёл проверку
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=store_dir()))
        try:
            with zf.open(names[0]) as src, open(staging / "ffmpeg.exe", "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            _smoke(str(staging / "ffmpeg.exe"))
            if stop is not None and stop.is_set():
                raise InterruptedError("загрузка отменена")
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    # включённая версия не трогается: новая ложится в свою папку, а переключает
    # их одна замена active.json; до неё сбой оставляет всё как было
    folder = store_dir() / f"ffmpeg-{version}"
    n = 1
    while folder.exists():                             # та же версия ещё раз
        n += 1
        folder = store_dir() / f"ffmpeg-{version}-{n}"
    try:
        os.replace(staging, folder)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    exe = folder / "ffmpeg.exe"
    tmp = _active_file().with_suffix(".tmp")
    try:
        data = {"path": str(exe), "version": probe(str(exe))["version"], "sha256": _sha256(exe),
                "installed": time.strftime("%Y-%m-%d %H:%M"), "source": ZIP_URL}
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if stop is not None and stop.is_set():
            raise InterruptedError("загрузка отменена")
        os.replace(tmp, _active_file())
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        shutil.rmtree(folder, ignore_errors=True)
        raise
    _probe_cache.clear()
    _active_cache.clear()
    _remove_versions(keep=folder)                      # прошлые версии больше не нужны
    return str(exe)


def update_ffmpeg(progress=None, stop=None) -> str:
    """Скачать последний ffmpeg (essentials) с gyan.dev, проверить и включить.

    progress(получено_байт, всего_байт). stop — threading.Event для отмены.
    Возвращает путь к новому ffmpeg.exe. Ошибка — исключение, старый ffmpeg не тронут.
    """
    _take_lock()
    try:
        return _update(progress, stop)
    finally:
        _OP_LOCK.release()


def _update(progress, stop) -> str:
    version = latest_version()
    with _get(SHA_URL) as resp:
        fields = resp.read(200).decode("ascii", "replace").split()
        expected = fields[0] if fields else ""
        if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
            raise RuntimeError("контрольная сумма с сервера не похожа на SHA-256")
    store_dir().mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".download-", suffix=".zip.part", dir=store_dir())
    os.close(fd)
    zip_path = Path(name)
    try:
        with _get(ZIP_URL, timeout=60) as resp, open(zip_path, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            if total > MAX_DOWNLOAD:
                raise RuntimeError("архив подозрительно большой — загрузка остановлена")
            got = 0
            while True:
                if stop is not None and stop.is_set():
                    raise InterruptedError("загрузка отменена")
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_DOWNLOAD:
                    raise RuntimeError("архив подозрительно большой — загрузка остановлена")
                out.write(chunk)
                if progress:
                    progress(got, total)
        if stop is not None and stop.is_set():
            raise InterruptedError("загрузка отменена")
        return install_ffmpeg(zip_path, version, expected, stop=stop)
    finally:
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
