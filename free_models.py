# -*- coding: utf-8 -*-
"""Бесплатные открытые ИИ-модели Real-ESRGAN: каталог, загрузка и локальный рендер.

KeyFlows поставляет только небольшой открытый движок ncnn-Vulkan. Веса моделей
не входят в exe: пользователь скачивает их из официального релиза Real-ESRGAN
через окно «Кодеки → Бесплатные модели ИИ…». Архив проверяется по SHA-256.

Рендер покадровый: OpenCV читает кадр → realesrgan-ncnn-vulkan делает 2× →
OpenCV возвращает исходное разрешение → ffmpeg собирает H.264 и добавляет
звук исходника. Это медленно и может перерисовывать мелкие буквы; интерфейс
обязан предупреждать об этом до полного рендера.
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import color_grade as cgrade

ARCHIVE_URL = ("https://github.com/xinntao/Real-ESRGAN/releases/download/"
               "v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip")
ARCHIVE_NAME = "realesrgan-ncnn-vulkan-20220424-windows.zip"
ARCHIVE_SHA256 = "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d"
ARCHIVE_BYTES = 45_474_481
LICENSE = "BSD-3-Clause"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


@dataclass(frozen=True)
class FreeModel:
    key: str
    model_name: str
    title_ru: str
    title_en: str
    purpose_ru: str
    purpose_en: str
    seconds_per_frame: float
    weights: tuple[str, ...]
    weight_bytes: int
    scale: int = 4
    tile: int = 256
    backend: str = "free"
    very_slow: bool = True
    preview_seconds: float = 0.0001

    @property
    def name(self) -> str:
        return self.title_ru

    def title(self, lang: str) -> str:
        return self.title_en if lang == "en" else self.title_ru

    @property
    def download_mb(self) -> float:
        return self.weight_bytes / (1024 * 1024)


MODELS: tuple[FreeModel, ...] = (
    FreeModel(
        "realesrgan_x4plus", "realesrgan-x4plus",
        "Real-ESRGAN General — универсальная", "Real-ESRGAN General — universal",
        "Реальное видео: детали, шум; может менять буквы",
        "Real footage: detail, noise; may redraw text",
        18.1, ("realesrgan-x4plus.bin", "realesrgan-x4plus.param"), 33_540_549,
        scale=4, tile=256),
    FreeModel(
        "realesrgan_x4plus_anime", "realesrgan-x4plus-anime",
        "Real-ESRGAN Anime — рисунки 2D", "Real-ESRGAN Anime — 2D artwork",
        "Только рисованная анимация 2D; не для камеры",
        "Drawn 2D animation only; not for camera footage",
        6.6, ("realesrgan-x4plus-anime.bin", "realesrgan-x4plus-anime.param"), 8_972_790,
        scale=4, tile=128),
    FreeModel(
        "realesr_animevideov3_x2", "realesr-animevideov3",
        "Real-ESRGAN Anime Video x2 — быстрая", "Real-ESRGAN Anime Video x2 — fast",
        "Быстрая для аниме-видео 2D; не для людей",
        "Fast 2D anime video; not for live-action people",
        2.5, ("realesr-animevideov3-x2.bin", "realesr-animevideov3-x2.param"), 1_251_541,
        scale=2, tile=128),
)
MODELS_BY_KEY = {m.key: m for m in MODELS}
DEFAULT_MODEL_KEY = MODELS[0].key


def get_model(key: str) -> FreeModel:
    return MODELS_BY_KEY.get(key, MODELS[0])


class DownloadCancelled(RuntimeError):
    pass


def store_dir() -> Path:
    for var in ("LOCALAPPDATA", "APPDATA"):
        value = os.getenv(var)
        if value:
            return Path(value) / "KeyFlows" / "free_models"
    return Path(tempfile.gettempdir()) / "KeyFlows" / "free_models"


def _weights_dir() -> Path:
    return store_dir() / "models"


def archive_cache() -> Path:
    return store_dir() / "downloads" / ARCHIVE_NAME


def runtime_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "free_runtime"
    return Path(__file__).resolve().parent / "free_runtime"


def runtime_exe() -> Path | None:
    exe = runtime_dir() / "realesrgan-ncnn-vulkan.exe"
    return exe if exe.is_file() and (runtime_dir() / "vcomp140.dll").is_file() else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def installed_keys() -> list[str]:
    folder = _weights_dir()
    return [m.key for m in MODELS
            if all((folder / name).is_file() and (folder / name).stat().st_size > 0
                   for name in m.weights)]


def is_installed(entry: FreeModel) -> bool:
    folder = _weights_dir()
    return all((folder / name).is_file() and (folder / name).stat().st_size > 0
               for name in entry.weights)


def _check_archive(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size == ARCHIVE_BYTES and _sha256(path) == ARCHIVE_SHA256
    except OSError:
        return False


def download_archive(progress=None, stop=None) -> Path:
    """Скачать официальный архив с проверкой размера и SHA-256."""
    cache = archive_cache()
    if _check_archive(cache):
        if progress is not None:
            progress(ARCHIVE_BYTES, ARCHIVE_BYTES)
        return cache
    cache.parent.mkdir(parents=True, exist_ok=True)
    part = cache.with_suffix(".zip.part")
    part.unlink(missing_ok=True)
    req = urllib.request.Request(ARCHIVE_URL, headers={"User-Agent": "KeyFlows/3.28 (+free-ai-models)"})
    got = 0
    try:
        with urllib.request.urlopen(req, timeout=45) as response, open(part, "wb") as f:
            total = int(response.headers.get("Content-Length") or ARCHIVE_BYTES)
            while True:
                if stop is not None and stop.is_set():
                    raise DownloadCancelled("Загрузка отменена")
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > ARCHIVE_BYTES + 1024 * 1024:
                    raise RuntimeError("архив больше ожидаемого размера")
                f.write(chunk)
                if progress is not None:
                    progress(got, total)
        if stop is not None and stop.is_set():
            raise DownloadCancelled("Загрузка отменена")
        if got != ARCHIVE_BYTES or _sha256(part) != ARCHIVE_SHA256:
            raise RuntimeError("архив не совпал с контрольной суммой SHA-256 — ничего не установлено")
        os.replace(part, cache)
        return cache
    finally:
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass


def install_model(key: str, progress=None, stop=None) -> str:
    """Установить веса одной модели из проверенного архива в папку пользователя."""
    entry = get_model(key)
    if runtime_exe() is None:
        raise RuntimeError("не найден встроенный движок Real-ESRGAN; переустановите KeyFlows")
    archive = download_archive(progress=progress, stop=stop)
    with zipfile.ZipFile(archive) as zf:
        names = {name.replace("\\", "/") for name in zf.namelist()}
        for filename in entry.weights:
            member = "models/" + filename
            if member not in names:
                raise RuntimeError(f"в официальном архиве нет {filename}")
            info = zf.getinfo(member)
            if not (0 < info.file_size <= ARCHIVE_BYTES):
                raise RuntimeError(f"неожиданный размер {filename}")
        if stop is not None and stop.is_set():
            raise DownloadCancelled("Установка отменена")
        folder = _weights_dir()
        folder.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="krasivo-free-model-", dir=str(folder)))
        try:
            for filename in entry.weights:
                with zf.open("models/" + filename) as src, open(tmp / filename, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
            for filename in entry.weights:
                os.replace(tmp / filename, folder / filename)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return entry.title_ru


def delete_model(key: str) -> bool:
    entry = MODELS_BY_KEY.get(key)
    if entry is None:
        return False
    folder = _weights_dir()
    removed = False
    for filename in entry.weights:
        try:
            (folder / filename).unlink()
            removed = True
        except FileNotFoundError:
            pass
    if not installed_keys():
        try:
            archive_cache().unlink()
        except FileNotFoundError:
            pass
    return removed


def build_encode_command(ffmpeg: str, frame_pattern: str, dst: Path, fps: float,
                         total_frames: int, *, src: Path | None = None,
                         audio_start: float = 0.0, with_audio: bool = False,
                         color_params: dict | None = None, wb_gains=None,
                         studio_grade: dict | None = None) -> list[str]:
    """H.264 NVENC из готовых PNG; без -nostdin, чтобы Stop мог послать ffmpeg 'q'."""
    args = [str(ffmpeg), "-hide_banner", "-y", "-nostats", "-loglevel", "warning",
            "-framerate", f"{float(fps):.6f}", "-start_number", "1",
            "-i", str(frame_pattern)]
    if with_audio and src is not None:
        args += ["-ss", f"{max(0.0, audio_start):.6f}",
                 "-t", f"{total_frames / float(fps):.6f}", "-i", str(src)]
    grade = cgrade.build_color_filters(color_params, wb_gains, studio_grade)
    if grade:
        args += ["-vf", grade]
    args += ["-map", "0:v:0"]
    if with_audio and src is not None:
        args += ["-map", "1:a:0?", "-map_metadata", "1"]
    args += ["-frames:v", str(total_frames), "-c:v", "h264_nvenc", "-pix_fmt", "yuv420p",
             "-profile:v", "high", "-g", "30", "-preset", "p7", "-tune", "hq",
             "-rc", "constqp", "-qp", "18", "-rc-lookahead", "20", "-spatial-aq", "1",
             "-aq-strength", "15", "-b:v", "0", "-bf", "0"]
    args += ["-c:a", "copy"] if with_audio and src is not None else ["-an"]
    args += ["-t", f"{total_frames / float(fps):.6f}", "-movflags", "+faststart", str(dst)]
    return args


class FreeModelJob:
    """Покадровый Real-ESRGAN с тем же интерфейсом, что RenderJob/StarlightJob."""

    def __init__(self, ffmpeg: str, entry: FreeModel, src: Path, dst: Path,
                 width: int, height: int, fps: float, start_frame: int, total_frames: int,
                 *, with_audio: bool, color_params: dict | None = None, wb_gains=None,
                 studio_grade: dict | None = None,
                 work_root: Path | None = None) -> None:
        exe = runtime_exe()
        if exe is None:
            raise RuntimeError("не найден встроенный движок Real-ESRGAN")
        if not is_installed(entry):
            raise RuntimeError(f"бесплатная модель «{entry.title_ru}» не скачана — откройте Кодеки → Бесплатные модели ИИ…")
        self.ffmpeg = str(ffmpeg)
        self.entry = entry
        self.src = Path(src)
        self.dst = Path(dst)
        self.width, self.height = int(width), int(height)
        self.fps = float(fps) or 25.0
        self.start_frame = max(0, int(start_frame))
        self.total_frames = max(1, int(total_frames))
        self.with_audio = bool(with_audio)
        self.color_params = dict(color_params or {})
        self.wb_gains = tuple(wb_gains) if wb_gains else None
        self.studio_grade = copy.deepcopy(studio_grade) if studio_grade else None
        self.cancel_event = threading.Event()
        self.save_requested = False
        self._final_rc: int | None = None
        self._started = 0.0
        self._frame_proc: subprocess.Popen | None = None
        self._encoder: subprocess.Popen | None = None
        self._err = tempfile.TemporaryFile()
        self._tail: deque[str] = deque(maxlen=10)
        self.completed = 0
        self.saved_partial = False
        parent = str(work_root) if work_root is not None else None
        self.work_dir = Path(tempfile.mkdtemp(prefix="krasivo-free-", dir=parent))
        self.in_dir, self.out_dir = self.work_dir / "in", self.work_dir / "out"
        self.in_dir.mkdir(); self.out_dir.mkdir()
        self.in_path = self.in_dir / "frame.png"
        self.up_path = self.work_dir / "upscaled.png"
        self.frame_pattern = str(self.out_dir / "%06d.png")
        self._exe = exe
        self._weights = _weights_dir()

    def start(self) -> None:
        self._started = time.monotonic()

    @staticmethod
    def _kill(proc: subprocess.Popen | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10, creationflags=NO_WINDOW, check=False)
            else:
                proc.terminate()
        except (OSError, subprocess.SubprocessError):
            try:
                proc.terminate()
            except OSError:
                pass

    def request_stop(self, save: bool = True) -> None:
        self.cancel_event.set()
        self.save_requested = bool(save)
        enc = self._encoder
        if enc is not None and enc.poll() is None:
            if save and enc.stdin is not None:
                try:
                    enc.stdin.write(b"q\n")
                    enc.stdin.flush()
                except (OSError, ValueError):
                    pass
            elif not save:
                self._kill(enc)
        else:
            # Текущий кадр не сохраняем: считаем только полностью готовые PNG.
            self._kill(self._frame_proc)

    def cancel(self) -> None:
        self.cancel_event.set()
        self.save_requested = False
        self._kill(self._frame_proc)
        self._kill(self._encoder)

    def progress(self):
        import cv2

        rc = 1
        cap = cv2.VideoCapture(str(self.src))
        try:
            if not cap.isOpened():
                self._tail.append("не удалось открыть исходное видео")
                return
            if self.start_frame > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, self.start_frame)
            for i in range(1, self.total_frames + 1):
                if self.cancel_event.is_set():
                    break
                ok, frame = cap.read()
                if not ok or frame is None:
                    self._tail.append(f"не удалось прочитать кадр {self.start_frame + i - 1}")
                    break
                if not cv2.imwrite(str(self.in_path), frame):
                    self._tail.append("не удалось записать входной PNG")
                    break
                self.up_path.unlink(missing_ok=True)
                cmd = [str(self._exe), "-i", str(self.in_path), "-o", str(self.up_path),
                       "-n", self.entry.model_name, "-s", str(self.entry.scale), "-t", str(self.entry.tile),
                       "-g", "0", "-j", "1:1:1", "-m", str(self._weights)]
                self._frame_proc = subprocess.Popen(
                    cmd, cwd=str(self._exe.parent), stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    creationflags=NO_WINDOW)
                proc = self._frame_proc
                assert proc.stdout is not None
                for raw in iter(proc.stdout.readline, b""):
                    line = raw.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*%", line)
                    if match:
                        frac = max(0.0, min(99.5, float(match.group(1).replace(",", ".")))) / 100.0
                        elapsed = max(0.001, time.monotonic() - self._started)
                        yield {"frame": i - 1,
                               "fps": (i - 1 + frac) / elapsed,
                               "_percent": min(99.0, 100.0 * (i - 1 + frac) / self.total_frames)}
                    elif len(self._tail) == self._tail.maxlen:
                        self._tail.popleft()
                        self._tail.append(line)
                    else:
                        self._tail.append(line)
                proc.stdout.close()
                frame_rc = proc.wait()
                self._frame_proc = None
                if self.cancel_event.is_set():
                    break
                if frame_rc != 0 or not self.up_path.is_file():
                    self._tail.append(f"Real-ESRGAN не обработал кадр {i} (код {frame_rc})")
                    break
                up = cv2.imread(str(self.up_path), cv2.IMREAD_COLOR)
                self.up_path.unlink(missing_ok=True)
                if up is None:
                    self._tail.append("Real-ESRGAN записал нечитаемый PNG")
                    break
                if up.shape[1] != self.width or up.shape[0] != self.height:
                    up = cv2.resize(up, (self.width, self.height), interpolation=cv2.INTER_AREA)
                out_path = self.out_dir / f"{i:06d}.png"
                if not cv2.imwrite(str(out_path), up):
                    self._tail.append("не удалось записать готовый PNG")
                    break
                self.completed = i
                elapsed = max(0.001, time.monotonic() - self._started)
                yield {"frame": i, "fps": i / elapsed,
                       "_percent": min(99.0, 100.0 * i / self.total_frames)}
            if self.cancel_event.is_set() and not self.save_requested:
                return
            if self.completed == 0:
                if not self._tail:
                    self._tail.append("не успел обработать ни одного кадра — сохранять нечего")
                return
            if self.completed < self.total_frames and not self.save_requested:
                self._tail.append(f"обработано только {self.completed} из {self.total_frames} кадров")
                return
            yield {"frame": self.completed, "fps": 0.0, "_percent": 99.0, "_stage": "encode"}
            cmd = build_encode_command(
                self.ffmpeg, self.frame_pattern, self.dst, self.fps, self.completed,
                src=self.src, audio_start=self.start_frame / self.fps,
                with_audio=self.with_audio, color_params=self.color_params,
                wb_gains=self.wb_gains, studio_grade=self.studio_grade)
            self._encoder = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self._err,
                creationflags=NO_WINDOW)
            final = self._encoder.wait()
            if self.cancel_event.is_set() and not self.save_requested:
                return
            if final == 0 and self.dst.is_file() and self.dst.stat().st_size > 0:
                self.saved_partial = bool(self.with_audio and self.completed < self.total_frames)
                rc = 0
            else:
                self._tail.append(f"ffmpeg не собрал готовый MP4 (код {final})")
        finally:
            cap.release()
            self._final_rc = rc

    def wait(self) -> int:
        return self._final_rc if self._final_rc is not None else -1

    def error_tail(self, lines: int = 5) -> str:
        try:
            self._err.flush()
            self._err.seek(0)
            text = self._err.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            text = ""
        parts = [line.strip() for line in (text.splitlines() + list(self._tail))
                 if line.strip()]
        return " | ".join(parts[-lines:]) if parts else "Real-ESRGAN завершился с ошибкой"

    def close(self) -> None:
        for stream in (getattr(self._frame_proc, "stdout", None),
                       getattr(self._encoder, "stdin", None)):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        try:
            self._err.close()
        except OSError:
            pass
        shutil.rmtree(self.work_dir, ignore_errors=True)


def selftest() -> str:
    exe = runtime_exe()
    if exe is None:
        raise RuntimeError("встроенный Real-ESRGAN ncnn-Vulkan не найден")
    installed = installed_keys()
    return (f"Бесплатные ИИ-модели: движок Real-ESRGAN ncnn-Vulkan на месте, "
            f"в каталоге {len(MODELS)} моделей, скачано {len(installed)}; ок")
