"""Ядро обработки видео для KeyFlows.

Задачи:
- MTS/M2TS и прочее → MP4 для монтажа (по возможности без перекодирования);
- готовый файл → файл не больше заданного размера (видеохостинг ≤ 5 ГБ, мессенджеры ~500 МБ);
- конвертация в другой формат (MP4, MOV, MKV, AVI, WebM);
- улучшения картинки: насыщенность, контраст, «кинематографично», выравнивание фона;
- ускорение через NVENC (GPU), если доступно, иначе libx264 (CPU).
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import job_control
import color_grade
import i18n

# Ширина, в которой считается маска: чем мельче, тем грубее её край.
MASK_WIDTH = 720
"""Ширина служебной маски фона."""

# Локальной коррекции не нужна точная альфа: RVM даёт мягкий силуэт,
# которого достаточно для плавного перехода цвета. 320×180 считается в
# несколько раз быстрее полноразмерной маски и потом поднимается bilinear.
PERSON_MASK_WIDTH = 320
SEGMENT_SECONDS = 120.0

# Способы динамической маски. background — модель фона (по выборке кадров),
# heuristic — цветовая эвристика, mediapipe — быстрая нейросеть,
# rvm — медленная рекуррентная нейросеть (Robust Video Matting).
MASK_BACKGROUND = "background"
MASK_HEURISTIC = "heuristic"
MASK_MEDIAPIPE = "mediapipe"
MASK_RVM = "rvm"
MASK_RVM_RESNET = "rvm_resnet"
MASK_MODES = (MASK_BACKGROUND, MASK_HEURISTIC, MASK_MEDIAPIPE, MASK_RVM,
              MASK_RVM_RESNET)
MASK_EFFORT_NORMAL = "normal"
MASK_EFFORT_THOROUGH = "thorough"
MASK_EFFORTS = (MASK_EFFORT_NORMAL, MASK_EFFORT_THOROUGH)

# Маска по движению: кадр сравнивается с моделью фона (что стоит на месте
# весь ролик). Модель строится по выборке кадров, разбросанных по всему файлу.
BG_SAMPLES = 96       # сколько кадров берём для модели фона
BG_READY = 0.15       # доля кадров с зелёным, при которой пиксель — экран
BG_DIFF = 60          # порог «это человек» по максимуму расхождения каналов
BG_MIN_PERSON = 0.004  # меньше этого — человека на кадре не нашли
BG_STILL = 14         # разброс цвета по кадрам: меньше — это неподвижный предмет
BG_CHROMA = 16.0      # порог отличия цветности от фона (не зависит от яркости)
BG_CACHE_VERSION = 5  # менять при смене классификатора зелёного/модели фона

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

VIDEO_EXT = {".mts", ".m2ts", ".m2t", ".mp4", ".mkv", ".mov", ".qt", ".avi", ".webm", ".m4v", ".wmv"}
MP4_SAFE_V = {"h264", "hevc"}
MP4_SAFE_A = {"aac", "mp3", "ac3", "eac3", "alac"}

PRESETS = {
    "mp4": "MP4 для монтажа — «АР»",
    "hosting": "Видеохостинг, до 5 ГБ — «YT»",
    "telegram": "Мессенджеры, ~500 МБ (макс 1 ГБ) — «ТГ»",
    "custom": "Свой размер, МБ",
    "convert": "Конвертация в другой формат",
    "audio": "Сохранить звук",
}
TARGETS_MB = {"hosting": 5 * 1024.0, "telegram": 500.0}
SUFFIXES = {"mp4": "АР", "hosting": "YT", "telegram": "ТГ"}

RESOLUTIONS = {
    "Как в исходнике": 0,
    "2160p (4K UHD)": 2160,
    "1440p (2K QHD)": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}
ENCODERS = {"GPU (NVENC) — быстро": "nvenc", "CPU (x264) — качественнее": "cpu"}
CONTAINERS = {"MP4": "mp4", "MOV": "mov", "MKV": "mkv", "AVI": "avi", "WebM": "webm"}
SCANS = ("Прогрессивная", "Верхнее поле первым", "Нижнее поле первым")
SCAN_CODES = {"Прогрессивная": "progressive",
              "Верхнее поле первым": "tff",
              "Нижнее поле первым": "bff"}

# Частота кадров результата. «Как в исходнике» — поведение как раньше.
FPS_SOURCE = "Как в исходнике"
FPS_CUSTOM = "Своя…"
FPS_PRESETS = ("24 к/с", "25 к/с", "30 к/с", "50 к/с", "60 к/с")
FPS_CHOICES = (FPS_SOURCE, *FPS_PRESETS, FPS_CUSTOM)
FPS_METHOD_INTERP = "interp"
FPS_METHOD_DUP = "dup"
FPS_METHODS = (FPS_METHOD_INTERP, FPS_METHOD_DUP)
FPS_METHOD_DEFAULT = FPS_METHOD_INTERP
FPS_MIN = 1.0
FPS_MAX = 240.0


def parse_fps(label, custom=None) -> float | None:
    """Целевая частота кадров из выбора в окне; None — как в исходнике."""
    text = str(label or "").strip()
    if text in ("", FPS_SOURCE, "Same as source"):
        return None
    if text in (FPS_CUSTOM, "Custom…"):
        raw = str(custom if custom is not None else "").strip().replace(",", ".")
        if not re.fullmatch(r"\d+(?:\.\d+)?", raw):
            raise ValueError(
                "Частота кадров: укажите число от 1 до 240, например 30 или 29.97.")
        value = float(raw)
    else:
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:к/с|fps)", text)
        if not match:
            raise ValueError(
                "Частота кадров: не распознан выбор. Выберите значение из списка.")
        value = float(match.group(1).replace(",", "."))
    if not (FPS_MIN <= value <= FPS_MAX):
        raise ValueError("Частота кадров: допустимо от 1 до 240 к/с.")
    return round(value, 3)


def fps_changed(source_fps, target_fps) -> bool:
    """Нужно ли менять частоту: совпадение с исходной — не изменение."""
    if target_fps is None:
        return False
    try:
        source = float(source_fps or 0.0)
    except (TypeError, ValueError):
        source = 0.0
    if source <= 0:
        return True
    return abs(source - float(target_fps)) > 0.01


def fps_method_used(source_fps, target_fps, method=FPS_METHOD_DEFAULT) -> str:
    """Интерполяция — только при повышении частоты; иначе кадры повторяются/отбираются."""
    if (method == FPS_METHOD_INTERP
            and float(target_fps or 0.0) > float(source_fps or 0.0) + 0.01):
        return FPS_METHOD_INTERP
    return FPS_METHOD_DUP


def frame_rate_filter(source_fps, target_fps, method=FPS_METHOD_DEFAULT) -> str:
    """Фильтр ffmpeg для целевой частоты: minterpolate или fps.

    Скорость воспроизведения и длительность не меняются. fps при повышении
    повторяет кадры, при понижении отбрасывает лишние; minterpolate
    дорисовывает промежуточные кадры и применяется только при повышении.
    """
    if target_fps is None:
        return ""
    target = f"{float(target_fps):g}"
    if fps_method_used(source_fps, target_fps, method) == FPS_METHOD_INTERP:
        return (f"minterpolate=fps={target}:mi_mode=mci:mc_mode=aobmc:"
                f"me_mode=bidir:vsbmc=1")
    return f"fps={target}"


def fps_description(source_fps, target_fps, method=FPS_METHOD_DEFAULT) -> str:
    """Короткое описание способа для плана и журнала."""
    if fps_method_used(source_fps, target_fps, method) == FPS_METHOD_INTERP:
        return "интерполяция движения"
    try:
        source = float(source_fps or 0.0)
    except (TypeError, ValueError):
        source = 0.0
    if source > 0 and float(target_fps or 0.0) < source - 0.01:
        return "отбор кадров"
    return "повторы кадров"


def fps_text(value: float) -> str:
    """Число к/с без лишних нулей: 30, 29.97."""
    return f"{float(value):g}"

# «Сохранить звук»: популярные форматы и параметры по умолчанию.
# Набор частот у форматов разный: libvorbis и libopus не принимают все ставки.
AUDIO_RATES = (22050, 32000, 44100, 48000, 96000)
AUDIO_OPUS_RATES = (8000, 16000, 48000)
AUDIO_FORMATS = {
    "MP3": {"ext": "mp3", "codec": "libmp3lame", "lossy": True,
            "rates": (22050, 32000, 44100, 48000)},
    "M4A (AAC)": {"ext": "m4a", "codec": "aac", "lossy": True,
                  "rates": AUDIO_RATES},
    "WAV": {"ext": "wav", "codec": "pcm_s16le", "lossy": False,
            "rates": AUDIO_RATES},
    "FLAC": {"ext": "flac", "codec": "flac", "lossy": False,
             "rates": AUDIO_RATES},
    "OGG (Vorbis)": {"ext": "ogg", "codec": "libvorbis", "lossy": True,
                     "rates": (44100, 48000)},
    "Opus": {"ext": "opus", "codec": "libopus", "lossy": True,
             "rates": AUDIO_OPUS_RATES},
    "AIFF": {"ext": "aiff", "codec": "pcm_s16be", "lossy": False,
             "rates": AUDIO_RATES},
}
AUDIO_BITRATES = (64, 96, 128, 160, 192, 256, 320)
AUDIO_CHANNELS = ("Стерео", "Моно")
AUDIO_DEFAULT_FORMAT = "MP3"
AUDIO_DEFAULT_BITRATE = "192"
AUDIO_DEFAULT_RATE = "44100"
AUDIO_DEFAULT_CHANNELS = "Стерео"

ENHANCE_PARAMS = color_grade.ENHANCE_PARAMS
ENHANCE_NAMES = color_grade.ENHANCE_NAMES

# пресеты лишь заполняют ползунки, дальше их можно крутить вручную
ENHANCE_PRESETS = {
    "Без изменений": {},
    "Чуть сочнее": {"brightness": 0, "contrast": 5, "saturation": 15,
                    "highlights": 0, "shadows": 0},
    "Контрастнее": {"brightness": 0, "contrast": 20, "saturation": 8,
                    "highlights": 0, "shadows": 0},
    "Кинематографично": {"brightness": -3, "contrast": 18, "saturation": -10,
                         "highlights": -6, "shadows": 12},
    "Мягкий свет для монтажа": {"brightness": 4, "contrast": -4, "saturation": 4,
                                "highlights": -18, "shadows": 18},
}

MIN_VIDEO_KBPS = 350
MAX_VIDEO_KBPS = 45000
AUDIO_KBPS = 192

STAGES = ["Читаю файл", "Считаю маску", "Кодирую видео", "Проверяю размер"]
AUDIO_STAGES = ["Читаю файл", "Извлекаю звук", "Проверяю размер"]


def _ffmpeg() -> str:
    import audio_core

    return audio_core.FFMPEG


Cancelled = job_control.Cancelled


def request_stop() -> None:
    """Просьба остановить обработку: текущий ffmpeg прибивается."""
    job_control.request_stop()


def clear_stop() -> None:
    job_control.clear()


def _check_cancel() -> None:
    job_control.check_cancel()


def _run(args: list[str]) -> bytes:
    job_control.checkpoint()
    p = subprocess.Popen([_ffmpeg(), "-hide_banner", "-loglevel", "error", *args],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=CREATE_NO_WINDOW)
    while True:
        try:
            out, err = p.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if job_control.is_stopped():
                p.kill()
                p.communicate()
                raise Cancelled("остановлено пользователем")
    job_control.check_cancel()
    if p.returncode != 0:
        raise RuntimeError(err.decode("utf-8", "replace").strip() or "ffmpeg завершился с ошибкой")
    return out


def _run_with_progress(args: list[str], total: float, report, scale: float = 1.0,
                       on_time=None) -> None:
    job_control.checkpoint()
    cmd = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *args,
           "-progress", "pipe:1", "-stats_period", "0.2", "-nostats"]
    errors = tempfile.TemporaryFile()
    p = None
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors,
                             creationflags=CREATE_NO_WINDOW)
        span = max(total, 0.1)
        last_reported = -1.0
        for line in p.stdout:
            if job_control.is_stopped():
                p.kill()
                p.wait()
                raise Cancelled("остановлено пользователем")
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("out_time_ms="):
                continue
            try:
                seconds = int(text.split("=", 1)[1]) / 1_000_000
            except ValueError:
                continue
            if on_time is not None:
                on_time(seconds)
            value = min(scale, seconds / span * scale)
            if value > last_reported:
                last_reported = value
                report(value)
        p.wait()
        _check_cancel()
        if p.returncode != 0:
            errors.seek(0)
            tail = errors.read().decode("utf-8", "replace").strip().splitlines()
            reason = " | ".join(tail[-3:]) if tail else "ffmpeg завершился с ошибкой"
            raise RuntimeError(reason)
    finally:
        errors.close()
        if p is not None:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()


def kind_of(path: Path) -> str:
    return "video" if path.suffix.lower() in VIDEO_EXT else "unknown"


def _combing_score(path: Path, duration: float) -> float:
    """Насколько кадр «расчёсан»: у настоящего чересстрочного видео перепад строк большой."""
    import numpy as np

    moment = max(0.5, duration * 0.5)
    cmd = [_ffmpeg(), "-v", "error", "-ss", f"{moment:.2f}", "-i", str(path),
           "-frames:v", "1", "-vf", "scale=480:-2,format=gray", "-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    if res.returncode != 0 or not res.stdout:
        return 0.0
    data = np.frombuffer(res.stdout, np.uint8)
    height = len(data) // 480
    if height < 8:
        return 0.0
    frame = data[: height * 480].reshape(height, 480).astype(np.int16)
    return float(np.abs(frame[:-1] - frame[1:]).mean())


def _idet_interlaced(path: Path, duration: float) -> bool:
    """Чересстрочность по FFmpeg idet: несколько коротких проб, а не один кадр."""
    if duration >= 4.0:
        moments = [duration * 0.33, duration * 0.67]
    else:
        moments = [0.0]
    tff = bff = progressive = undetermined = 0
    for moment in moments:
        cmd = [_ffmpeg(), "-hide_banner", "-ss", f"{moment:.2f}", "-t", "2",
               "-i", str(path), "-vf", "idet", "-an", "-f", "null", "-"]
        res = subprocess.run(cmd, capture_output=True,
                             creationflags=CREATE_NO_WINDOW)
        text = res.stderr.decode("utf-8", "replace")
        matches = re.findall(
            r"Multi frame detection:\s*TFF:\s*(\d+)\s*BFF:\s*(\d+)\s*"
            r"Progressive:\s*(\d+)\s*Undetermined:\s*(\d+)", text)
        if matches:
            a, b, c, d = (int(value) for value in matches[-1])
            tff += a
            bff += b
            progressive += c
            undetermined += d
    if tff + bff + progressive + undetermined == 0:
        return _combing_score(path, duration) > 6.0
    if progressive > (tff + bff) and progressive >= undetermined:
        return False
    if (tff + bff) > undetermined:
        return True
    return _combing_score(path, duration) > 6.0


_PROBE_CACHE: dict[tuple[str, int, int], dict] = {}


def probe_video(path: Path) -> dict:
    """Длительность, размер кадра, к/с, кодеки, битрейт."""
    try:
        stat = path.stat()
    except OSError:
        stat = None
    key = None
    if stat is not None:
        try:
            key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
        except OSError:
            key = None
        if key is not None and key in _PROBE_CACHE:
            return dict(_PROBE_CACHE[key])
    out = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(path)],
                         capture_output=True, creationflags=CREATE_NO_WINDOW)
    text = out.stderr.decode("utf-8", "replace")
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0,
            "vcodec": "", "acodec": "", "bitrate": 0, "size": path.stat().st_size,
            "interlaced": False, "field_order": "progressive", "rotation": 0}
    in_video = in_side = False      # строки под первым видеопотоком / в его «Side data»
    for line in text.split("\n"):   # не splitlines(): U+2028 в тегах дал бы ложную строку потока
        line = line.strip()
        if line.startswith("Stream #"):
            in_video = "Video:" in line and not info["vcodec"]
            in_side = False
        elif in_video:
            # только строка служебных данных потока целиком, а не ключ тега с похожим текстом
            if line in ("Side data:", "Metadata:"):
                in_side = line == "Side data:"
            elif in_side:
                turn = re.fullmatch(r"display ?matrix: rotation of (-?\d+(?:\.\d+)?) degrees",
                                    line, re.I)
                if turn:
                    info["rotation"] = int(round(float(turn.group(1)))) % 360
        if line.startswith("Duration:"):
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            info["duration"] = int(h) * 3600 + int(m) * 60 + float(s)
        if line.startswith("Stream #") and "Video:" in line and not info["vcodec"]:
            body = line.split("Video:", 1)[1]
            if "top first" in body:
                info["interlaced"] = True
                info["field_order"] = "tff"
            elif "bottom first" in body:
                info["interlaced"] = True
                info["field_order"] = "bff"
            info["vcodec"] = body.split(",")[0].strip().split()[0]
            for part in (x.strip() for x in body.split(",")):
                if " kb/s" in part:
                    try:
                        info["bitrate"] = int(float(part.split()[0]))
                    except ValueError:
                        pass
                if " fps" in part:
                    try:
                        info["fps"] = float(part.split()[0].split("(")[0])
                    except ValueError:
                        pass
                if "x" in part and part.split("x")[0].isdigit():
                    w, _, h = part.split()[0].partition("x")
                    if h.isdigit():
                        info["width"], info["height"] = int(w), int(h)
        if line.startswith("Stream #") and "Audio:" in line and not info["acodec"]:
            info["acodec"] = line.split("Audio:", 1)[1].split(",")[0].strip().split()[0]
    if not info["bitrate"] and info["duration"] > 0:
        info["bitrate"] = int(info["size"] * 8 / info["duration"] / 1000)
    if info["interlaced"]:
        # камера часто ставит метку «top first» на прогрессивный материал —
        # проверяем кадры через idet, а не по одному серединному кадру
        info["interlaced"] = _idet_interlaced(path, info["duration"])
    if key is not None:
        if len(_PROBE_CACHE) >= 128:
            _PROBE_CACHE.clear()
        _PROBE_CACHE[key] = dict(info)
    return info


def plan_target(duration: float, target_mb: float, source_kbps: int = 0) -> dict:
    """Считает битрейт под целевой размер (с запасом 6 %)."""
    audio_kbps = AUDIO_KBPS
    total_kbps = target_mb * 8 * 1024 / max(duration, 1.0) * 0.94
    video_kbps = total_kbps - audio_kbps
    if source_kbps:
        video_kbps = min(video_kbps, source_kbps * 1.05)
    video_kbps = max(MIN_VIDEO_KBPS, min(MAX_VIDEO_KBPS, video_kbps))
    expected_mb = (video_kbps + audio_kbps) * max(duration, 1.0) / 8 / 1024
    return {"video_kbps": int(video_kbps), "audio_kbps": audio_kbps,
            "expected_mb": expected_mb, "target_mb": target_mb}


def normalize_passes(value, target_mb: float = 0) -> int:
    """Сколько полных проходов разрешено при подборе под размер.

    Ровно 1 или 2. Без цели по размеру (в том числе при ручном битрейте)
    повторять кодирование незачем — всегда один проход.
    """
    if not target_mb:
        return 1
    try:
        number = int(value or 1)
    except (TypeError, ValueError):
        number = 1
    return 2 if number >= 2 else 1


def encoding_stage(passes: int, index: int) -> str:
    """Подпись этапа кодирования с видимым номером прохода."""
    return (f"{STAGES[2]} · проход {index} из {passes}"
            if passes > 1 else STAGES[2])


def manual_bitrate(value) -> int | None:
    """Ручной битрейт из настроек или None, если поле означает «Авто»."""
    raw = str(value if value is not None else "").strip().replace(",", ".")
    if not raw.replace(".", "", 1).isdigit():
        return None
    try:
        number = int(float(raw))
    except ValueError:
        return None
    return number if number > 0 else None


def normalize_cut(cut, duration: float) -> tuple[float, float] | None:
    """Границы выреза из настроек: (начало, конец) в секундах или None."""
    if not cut:
        return None
    try:
        start, end = float(cut[0]), float(cut[1])
    except (TypeError, ValueError, IndexError):
        return None
    start, end = sorted((start, end))
    start = max(0.0, min(float(duration), start))
    end = max(0.0, min(float(duration), end))
    if end - start < 0.005:
        return None
    return start, end


def normalize_cuts(cuts, duration: float) -> list[tuple[float, float]]:
    """Список вырезов: отсортированный, без пересечений и стыков."""
    if not cuts:
        return []
    if (isinstance(cuts, (tuple, list)) and len(cuts) == 2
            and all(isinstance(value, (int, float)) for value in cuts)):
        raw = [cuts]
    else:
        raw = list(cuts)
    ranges = []
    for cut in raw:
        single = normalize_cut(cut, duration)
        if single:
            ranges.append(single)
    if not ranges:
        return []
    ranges.sort()
    merged = [ranges[0]]
    for start, end in ranges[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end + 0.001:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def _opts_cuts(opts: dict, duration: float) -> list[tuple[float, float]]:
    """Вырезы из опций: новые «cuts» или старый одиночный «cut»."""
    raw = opts.get("cuts")
    if raw is None:
        raw = opts.get("cut")
    return normalize_cuts(raw, duration)


def kept_chunks(cut, duration: float) -> list[tuple[float, float]]:
    """Оставшиеся части ролика как (начало, длина) — для -ss/-t."""
    ranges = normalize_cuts(cut, duration)
    if not ranges:
        return [(0.0, float(duration))]
    chunks: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in ranges:
        if start > cursor + 0.001:
            chunks.append((cursor, start - cursor))
        cursor = max(cursor, end)
    if cursor < float(duration) - 0.001:
        chunks.append((cursor, float(duration) - cursor))
    return chunks


def _scale_filter(height: int, src_height: int) -> str:
    if not height or height == src_height:
        return ""
    return f"scale=-2:{height}:flags=lanczos"


def _display_height(info: dict) -> int:
    """Высота кадра на экране: при повороте на 90/270° ffmpeg кодирует уже
    повёрнутый кадр, и его высота — хранимая ширина."""
    if int(info.get("rotation") or 0) % 180 == 90:
        return int(info.get("width") or 0)
    return int(info.get("height") or 0)


def _dims(info: dict, height: int) -> tuple[int, int]:
    width, src_height = info["width"], info["height"]
    if height and height != src_height:
        return max(2, round(width * height / src_height / 2) * 2), height
    return width, src_height


def _render_dims(info: dict, height: int) -> tuple[int, int]:
    """Размер кадра после масштаба с учётом поворота телефона.

    FFmpeg по умолчанию сам поворачивает кадр по метаданным, поэтому для
    маски и финального scales нужна именно отображаемая ширина/высота.
    """
    width, src_height = info["width"], info["height"]
    if int(info.get("rotation") or 0) % 180 == 90:
        width, src_height = src_height, width
    if height and height != src_height:
        return max(2, round(width * height / src_height / 2) * 2), height
    return width, src_height


def _fill_holes(screen, cv2, np):
    """Вернуть (экран с заделанными дырками, сами дырки).

    Дырка — то, что окружено экраном: перед экраном стоит человек, его
    заливать нельзя.
    """
    inv = cv2.bitwise_not(screen)
    padded = cv2.copyMakeBorder(inv, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=255)
    flood = padded.copy()
    ff_mask = np.zeros((padded.shape[0] + 2, padded.shape[1] + 2), np.uint8)
    cv2.floodFill(flood, ff_mask, (0, 0), 0)
    reachable = ((padded > 0) & (flood == 0))[1:-1, 1:-1].astype(np.uint8) * 255
    holes = cv2.bitwise_and(inv, cv2.bitwise_not(reachable))
    return cv2.bitwise_or(screen, holes), holes


def _person_blob(frame, green, cv2, np):
    """Человек: крупный не-зелёный объект в середине кадра вместе с его частями.

    Печать на одежде, ремень, тёмные и светлые куски делят человека на
    отдельные пятна — поэтому берём не только самое крупное, но и всё, что
    попало в его прямоугольник (руки, грудь, голова). Человек может касаться
    нижнего края кадра — это нормально, его снимают по пояс.
    """
    h, w = frame.shape[:2]
    non_green = cv2.bitwise_not(green)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(non_green, 8)
    best, best_area = 0, 0.0
    floor = 0.03 * w * h
    for i in range(1, count):
        x, _y, bw, bh, area = stats[i]
        if area < floor or area > 0.75 * w * h:
            continue
        if bw >= 0.90 * w:                        # это фон во весь кадр
            continue
        centre = (x + bw / 2.0) / w
        # человек может стоять у самого края кадра (входит/выходит) — берём
        # любой крупный кусок, а не только центральный
        if 0.05 <= centre <= 0.95 and area > best_area:
            best, best_area = i, area
    if not best:
        return None
    bx, by, bw, bh, _area = stats[best]
    left, top = bx + bw * 0.12, by + bh * 0.02
    right, bottom = bx + bw * 0.88, by + bh * 0.98
    body = (labels == best).astype(np.uint8)
    body_area = best_area
    # куски, чей центр попал в прямоугольник человека, и куски, которые просто
    # с ним соприкасаются (рука, вышедшая за край экрана, часто отдельным пятном)
    grown = cv2.dilate(body * 255, np.ones((9, 9), np.uint8)) > 0
    for i in range(1, count):
        if i == best:
            continue
        x, y, cw, ch, area = stats[i]
        if area < 0.002 * w * h or area > 0.6 * body_area:
            continue
        cx, cy = x + cw / 2.0, y + ch / 2.0
        inside_box = left <= cx <= right and top <= cy <= bottom
        touches = bool((labels[y:y + ch, x:x + cw] == i)[grown[y:y + ch, x:x + cw]].any())
        if inside_box or touches:
            body[labels == i] = 1
    return body * 255


def _screen_mask_rgb(rgb, cv2, np) -> "np.ndarray":
    """Зелёный экран: HSV + доминирование зелёного над красным и синим.

    Одного HSV мало: диапазон H 30–100 захватывал сине-бирюзовые оттенки,
    и тёмно-синие джинсы в модели фона становились «экраном». Поэтому
    требуем, чтобы зелёный был заметно больше и красного, и синего.
    """
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    green = cv2.inRange(hsv, (35, 90, 30), (85, 255, 255))
    r = rgb[..., 0].astype(np.float32)
    g = rgb[..., 1].astype(np.float32)
    b = rgb[..., 2].astype(np.float32)
    dominance = (g > r * 1.10 + 3) & (g > b * 1.10 + 3)
    green[~dominance] = 0
    k5 = np.ones((5, 5), np.uint8)
    green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, k5, iterations=3)
    green = cv2.morphologyEx(green, cv2.MORPH_OPEN, k5, iterations=1)
    return green


def _screen_mask(frame, cv2, np) -> "np.ndarray":
    """Зелёный экран на кадре."""
    return _screen_mask_rgb(frame, cv2, np)


def _screen_mask_hsv(hsv, cv2, np) -> "np.ndarray":
    """Совместимость: только HSV-диапазон, без проверки доминирования.

    Для маски экрана используйте _screen_mask_rgb(): здесь не проверяется,
    что зелёный заметно больше красного и синего, поэтому синие оттенки
    снова могут принять за экран.
    """
    green = cv2.inRange(hsv, (35, 90, 30), (85, 255, 255))
    k5 = np.ones((5, 5), np.uint8)
    green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, k5, iterations=3)
    green = cv2.morphologyEx(green, cv2.MORPH_OPEN, k5, iterations=1)
    return green


def _apply_border(outside, border: int, cv2) -> "np.ndarray":
    """Сдвиг края заполнения: border > 0 расширяет заливку, < 0 сужает."""
    if border:
        size = abs(int(border)) * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        outside = (cv2.dilate(outside, kernel, iterations=1) if border > 0
                   else cv2.erode(outside, kernel, iterations=1))
    return outside


def _finish_person(person, frame, cv2, np, border: int = 0, hsv=None,
                   grow: int = 0) -> "np.ndarray":
    """Общая чистка силуэта и превращение его в маску заливки (всё, кроме него)."""
    h, w = frame.shape[:2]
    if not person.any():
        return np.zeros((h, w), np.uint8)
    if hsv is None:
        hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    # узкие просветы внутри силуэта (между рукой и лицом, рукой и телом)
    # закрываем: иначе там остаётся зелёная щель, и это видно
    gap = max(5, round(w * 0.016) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (gap, gap))
    person = cv2.morphologyEx(person, cv2.MORPH_CLOSE, kernel, iterations=2)
    # тёмные куски у самого края кадра (стойка, штора, угол комнаты),
    # прилипшие к человеку, — это фон, а не человек: их заливаем
    band = max(6, int(w * 0.06))
    edged = np.zeros(person.shape, bool)
    edged[:, :band] = True
    edged[:, -band:] = True
    person[edged & (hsv[..., 2] < 45)] = 0
    # (пробовали убирать тёмно-зелёную кайму по «зеленоватости» — оказалось
    # хуже: зелёный свет на футболке даёт дырки и светлую обводку. Откатили.)
    # силуэт чуть расширяем, чтобы заливка не подъедала человека
    if grow > 0:
        size = 2 * int(grow) + 1
        person = cv2.dilate(person, cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                                               (size, size)))
    outside = cv2.bitwise_not(person)
    return _apply_border(outside, border, cv2)


def _mask_frame(frame, cv2, np, polygon=None, border: int = 0, model=None) -> "np.ndarray":
    """Что залить: весь фон одним цветом, кроме человека.

    Человек ищется по движению: кадр сравнивается с моделью фона (что стоит
    на месте весь ролик), отличие — это человек. Прежняя эвристика «крупнейшее
    не-зелёное пятно» ломалась, когда руки упирались в оба края кадра: силуэт
    и комната становились одним пятном, и кадр не заливался вовсе.

    Если модели нет — работает прежняя эвристика по зелёному.
    """
    if model is None:
        return _mask_frame_green(frame, cv2, np, polygon, border)
    h, w = frame.shape[:2]
    bg = model["bg"]
    if bg.shape[0] != h or bg.shape[1] != w:
        bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR)
        quiet = cv2.resize(model["quiet"].astype(np.uint8) * 255, (w, h),
                           interpolation=cv2.INTER_NEAREST) > 0
        still = cv2.resize(model.get("still", np.zeros((1, 1), bool)).astype(np.uint8) * 255,
                           (w, h), interpolation=cv2.INTER_NEAREST) > 0
    else:
        quiet = model["quiet"]
        still = model.get("still", np.zeros((h, w), bool))
    # Пиксель, который сейчас зелёный, — это экран, даже если он отличается
    # от медианы фона из-за тени или смены освещения: такие «пятна» заливаем.
    green_now = _screen_mask_rgb(frame, cv2, np) > 0
    # Сравниваем цветность, а не яркость: тень на экране и тёмные джинсы могут
    # иметь близкие значения каналов, но цветность у них разная. Абсолютный
    # порог по каналам оставлял на джинсах дырки, когда разница была < 60.
    f_norm = frame.astype(np.float32) / np.maximum(
        frame.astype(np.float32).sum(axis=2, keepdims=True), 1.0)
    b_norm = bg.astype(np.float32) / np.maximum(
        bg.astype(np.float32).sum(axis=2, keepdims=True), 1.0)
    chroma = np.abs(f_norm - b_norm).max(axis=2) * 255.0
    person = ((chroma > BG_CHROMA) & ~green_now).astype(np.uint8) * 255
    if quiet.any():
        # Пиксели, где экран есть, а зелёного почти не бывало: там стоит
        # что-то неподвижное (например, торс человека) — это не фон.
        # Если сейчас там зелёный экран, защищать нечего.
        person[quiet & ~green_now] = 255
    count, labels, stats, _ = cv2.connectedComponentsWithStats(person, 8)
    if count > 1:
        floor = BG_MIN_PERSON * w * h
        kept = np.zeros_like(person)
        for index in range(1, count):
            if stats[index, cv2.CC_STAT_AREA] >= floor:
                kept[labels == index] = 255
        person = kept
    # Неподвижный «предмет» из модели фона, который вплотную примыкает к
    # человеку, скорее всего часть его одежды (например, штанина). Мелкий
    # предмет в стороне (стенд, лампа) к человеку не примыкает и остаётся
    # фоном. Без этой проверки тёмные штанины получались дыркой.
    if still.any() and person.any():
        still_now = still & ~green_now
        if still_now.any():
            near = cv2.dilate(person, np.ones((5, 5), np.uint8))
            count_s, labels_s, stats_s, _ = cv2.connectedComponentsWithStats(
                still_now.astype(np.uint8), 8)
            for index_s in range(1, count_s):
                component = labels_s == index_s
                if (near & component).any():
                    person[component] = 255
    if (person > 0).mean() < BG_MIN_PERSON:
        # человека на кадре нет (или модель фона его «съела») — не заливаем
        # ничего: лучше пропустить кадр, чем закрасить человека целиком
        return np.zeros((h, w), np.uint8)
    return _finish_person(person, frame, cv2, np, border)


def _mask_frame_green(frame, cv2, np, polygon=None, border: int = 0) -> "np.ndarray":
    """Маска по зелёному: человек = всё не-зелёное внутри оболочки экрана.

    Экран и комната заливаются одинаково — фон получается ровным, без
    градиента экрана, тёмных краёв и швов. Раньше брали одно крупнейшее
    не-зелёное пятно, но в кадре с двумя людьми и клетчатой рубашкой оно
    оставляло одного человека целиком внутри заливки. Поэтому берём
    выпуклую оболочку зелёного экрана и сохраняем всё не-зелёное в ней.
    """
    h, w = frame.shape[:2]
    green = _screen_mask(frame, cv2, np)
    points = cv2.findNonZero(green)
    if points is None or len(points) < 3:
        return np.zeros((h, w), np.uint8)
    hull = np.zeros((h, w), np.uint8)
    cv2.fillPoly(hull, [cv2.convexHull(points)], 255)
    person = cv2.bitwise_and(cv2.bitwise_not(green), hull)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(person, 8)
    if count > 1:
        floor = BG_MIN_PERSON * w * h
        kept = np.zeros_like(person)
        for index in range(1, count):
            if stats[index, cv2.CC_STAT_AREA] >= floor:
                kept[labels == index] = 255
        person = kept
    if (person > 0).mean() < BG_MIN_PERSON:
        # человека не нашли (например, он входит в кадр у самого края) —
        # лучше не заливать ничего, чем залить его самого
        return np.zeros((h, w), np.uint8)
    return _finish_person(person, frame, cv2, np, border)


def _screen_person(frame, cv2, np) -> "np.ndarray":
    """Быстрый кандидат «человек» по зелёному экрану для страховки AI.

    Не-зелёное внутри выпуклой оболочки экрана. Без чистки `_finish_person`
    и без area-фильтра: для подстраховки AI нужны просто компоненты, которые
    пересекаются с уже найденным человеком. Оболочка считается по внешним
    контурам, а не по всем зелёным пикселям (это в разы быстрее).
    """
    green = _screen_mask(frame, cv2, np)
    # Подстраховка нужна только когда на кадре действительно виден
    # зелёный экран. Иначе случайные зелёные пятна на не-зелёном фоне
    # могли бы дать оболочку на весь кадр и «съесть» всю заливку.
    if float((green > 0).mean()) < 0.10:
        return np.zeros(green.shape, np.uint8)
    contours, _ = cv2.findContours(green, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return np.zeros(green.shape, np.uint8)
    points = np.vstack([contour.reshape(-1, 2) for contour in contours])
    if len(points) < 3:
        return np.zeros(green.shape, np.uint8)
    hull = np.zeros(green.shape, np.uint8)
    cv2.fillPoly(hull, [cv2.convexHull(points)], 255)
    return cv2.bitwise_and(cv2.bitwise_not(green), hull)


def _mask_frame_mediapipe(frame, cv2, np, masker, border: int = 0,
                          model=None, thorough: bool = False) -> "np.ndarray":
    """Маска по нейросети: человек = то, что нашла MediaPipe.

    Заливаем всё остальное. Если человека на кадре не нашли — не заливаем
    ничего (лучше пропустить кадр, чем закрасить человека целиком).

    MediaPipe иногда теряет быстро движущиеся руки и кисти: на соседних
    кадрах рука есть, а маска сети её уже не содержит. Поэтому к маске сети
    добавляем куски цветовой маски по зелёному экрану, которые пересекаются
    с уже найденным человеком. На не-зелёном фоне цветовая маска пустая —
    поведение остаётся прежним.

    По краям экрана сеть иногда принимает за человека раму, стенд или стену:
    это неподвижный фон. Если передана модель фона, такие пиксели вне
    настоящего экрана убираются из маски — по цвету они совпадают с фоном.

    thorough — тщательный режим: сеть смотрит кадр дважды, как есть и
    зеркально, вероятности усредняются. Это чуть надёжнее на краях и мелких
    деталях, но вдвое больше работы сети.
    """
    h, w = frame.shape[:2]
    if thorough:
        first = masker.person_confidence(frame)
        second = masker.person_confidence(cv2.flip(frame, 1))
        second = cv2.flip(second, 1)
        person = ((first + second) * 0.5) > 0.5
    else:
        person = masker.person_mask(frame)
    if not person.any():
        return np.zeros((h, w), np.uint8)
    # Страховка по хромакею: подхватываем пропавшие рукава/кисти.
    # Если зелёного экрана нет, кандидат пустой — ничего не добавляем.
    by_screen = _screen_person(frame, cv2, np)
    if by_screen.any():
        count_h, labels_h, _stats_h, _ = cv2.connectedComponentsWithStats(
            by_screen, 8)
        radius = max(3, round(w * 0.02))
        near_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                                (radius * 2 + 1, radius * 2 + 1))
        # два шага, чтобы подхватить и оторванный смазом палец рядом с кистью
        for _pass in range(2):
            if not person.any():
                break
            near = cv2.dilate(person.astype(np.uint8), near_kernel) > 0
            added = False
            for index_h in range(1, count_h):
                component = labels_h == index_h
                if (person & component).any():
                    continue
                if (near & component).any():
                    person |= component
                    added = True
            if not added:
                break
    # Убираем куски статического фона за пределами экрана. Выпуклая оболочка
    # экрана захватывает углы с рамой/комнатой; сеть и страховка могут принять
    # их за человека. Внутри экрана не трогаем — там может быть зелёная одежда.
    if model is not None:
        screen = model.get("screen")
        if screen is not None:
            bg = model["bg"]
            quiet = model.get("quiet")
            still = model.get("still")
            if bg.shape[:2] != (h, w):
                bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR)
            if screen.shape[:2] != (h, w):
                screen = cv2.resize(screen.astype(np.uint8) * 255, (w, h),
                                    interpolation=cv2.INTER_NEAREST) > 0
            if quiet is not None and quiet.shape[:2] != (h, w):
                quiet = cv2.resize(quiet.astype(np.uint8) * 255, (w, h),
                                   interpolation=cv2.INTER_NEAREST) > 0
            if still is not None and still.shape[:2] != (h, w):
                still = cv2.resize(still.astype(np.uint8) * 255, (w, h),
                                   interpolation=cv2.INTER_NEAREST) > 0
            green_now = _screen_mask_rgb(frame, cv2, np) > 0
            f_norm = frame.astype(np.float32) / np.maximum(
                frame.astype(np.float32).sum(axis=2, keepdims=True), 1.0)
            b_norm = bg.astype(np.float32) / np.maximum(
                bg.astype(np.float32).sum(axis=2, keepdims=True), 1.0)
            chroma = np.abs(f_norm - b_norm).max(axis=2) * 255.0
            static_bg = (chroma <= BG_CHROMA) & ~green_now & ~screen
            # Не трогаем участки, которые модель считает неподвижным
            # человеком/одеждой: иначе на видео с двумя людьми вырезаются
            # целые куски одежды. Рамка/стенд при этом не защищены.
            if quiet is not None:
                static_bg &= ~quiet
            if still is not None:
                static_bg &= ~still
            person &= ~static_bg
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        person.astype(np.uint8), 8)
    if count > 1:
        floor = BG_MIN_PERSON * w * h
        big = np.zeros((h, w), bool)
        for index in range(1, count):
            if stats[index, cv2.CC_STAT_AREA] >= floor:
                big |= labels == index
        kept = big.copy()
        if big.any():
            radius = max(2, round(w * 0.015))
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                              (radius * 2 + 1, radius * 2 + 1))
            near = cv2.dilate(big.astype(np.uint8), kernel) > 0
            for index in range(1, count):
                if stats[index, cv2.CC_STAT_AREA] >= floor:
                    continue
                component = labels == index
                if (near & component).any():
                    kept |= component
        person = kept
    if person.mean() < BG_MIN_PERSON:
        return np.zeros((h, w), np.uint8)
    outside = cv2.bitwise_not(person.astype(np.uint8) * 255)
    return _apply_border(outside, border, cv2)


def _mask_frame_rvm(frame, cv2, np, masker, border: int = 0) -> "np.ndarray":
    """Маска RVM: возвращает заливку фона (255 — залить, 0 — человек).

    RVM отдаёт вероятность человека 0…1. Для мягкого края сохраняем её
    как полупрозрачность: фон = 1 − вероятность. Если человека нет совсем,
    кадр не трогаем — лучше пропустить, чем залить всё зелёным.
    """
    alpha = masker.person_confidence(frame)
    if float(alpha.max()) < 0.1:
        return np.zeros(alpha.shape, np.uint8)
    outside = np.clip((1.0 - alpha) * 255.0, 0, 255).astype(np.uint8)
    return _apply_border(outside, border, cv2)


def _bg_job(job) -> tuple[int, str]:
    """Один поток модели фона: берёт свой кусок ролика и оставляет выборку кадров."""
    src, mh, start, length, step, out_path, deinterlace = job
    vf = ",".join(part for part in (deinterlace, f"scale={MASK_WIDTH}:{mh}") if part)
    cmd = [_ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
           "-i", str(src), "-vf", vf,
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=CREATE_NO_WINDOW)
    size = MASK_WIDTH * mh * 3
    index = 0
    kept = 0
    with open(out_path, "wb") as fh:
        while True:
            job_control.checkpoint()
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            if index % step == 0:
                fh.write(buf)
                kept += 1
            index += 1
    proc.stdout.close()
    proc.wait()
    job_control.checkpoint()
    return kept, out_path


def _median_stack(stack, np) -> "np.ndarray":
    """Медиана по кадрам для каждого пикселя (блоками строк, чтобы не жрать память)."""
    out = np.empty(stack.shape[1:], np.uint8)
    height = stack.shape[1]
    block = 64
    for y in range(0, height, block):
        part = stack[:, y:y + block]
        out[y:y + block] = np.median(part.astype(np.uint8), axis=0).astype(np.uint8)
    return out


def _masked_median(stack, mask, np) -> "np.ndarray":
    """Медиана только по тем кадрам, где пиксель зелёный (для цвета экрана)."""
    count = mask.sum(axis=0)
    out = np.zeros(stack.shape[1:], np.uint8)
    total = stack.shape[0]
    height = stack.shape[1]
    block = 64
    for y in range(0, height, block):
        part = stack[:, y:y + block]
        where = mask[:, y:y + block]
        cnt = np.clip(count[y:y + block] // 2, 0, total - 1)
        for channel in range(3):
            # «нет образца» отправляем в самый конец сортировки
            values = np.where(where, part[..., channel], np.int16(300)).astype(np.int16)
            values.sort(axis=0)
            pick = np.take_along_axis(values, cnt[None], axis=0)[0]
            out[y:y + block, :, channel] = np.where(count[y:y + block] > 0,
                                                    np.minimum(pick, 255), 0)
    return out


def _spread_stack(stack, np) -> "np.ndarray":
    """Насколько цвет пикселя гуляет по кадрам (p90−p10, без выбросов).

    Максимум-минимум не годится: единичные битые кадры от поиска по файлу
    дают разброс в 150 единиц даже на ровном экране.
    """
    out = np.zeros(stack.shape[1:3], np.uint8)
    height = stack.shape[1]
    block = 64
    for y in range(0, height, block):
        part = stack[:, y:y + block].astype(np.int16)
        high = np.percentile(part, 90, axis=0)
        low = np.percentile(part, 10, axis=0)
        out[y:y + block] = (high - low).max(axis=2).astype(np.uint8)
    return out


def _screen_from_frac(frac, cv2, np) -> "np.ndarray":
    """Сам экран (без выпуклой оболочки) по доле кадров с зелёным.

    Оболочка нужна, чтобы не потерять человека: она закрывает место, где он
    стоит. Для чистки краёв, наоборот, нужна настоящая форма экрана — в углах
    оболочки стоят рама и комната, и их нельзя считать человеком.
    """
    screen = (frac >= BG_READY).astype(np.uint8) * 255
    k5 = np.ones((5, 5), np.uint8)
    screen = cv2.morphologyEx(screen, cv2.MORPH_CLOSE, k5, iterations=2)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(screen, 8)
    if count > 1:
        biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        screen = (labels == biggest).astype(np.uint8) * 255
    screen, _holes = _fill_holes(screen, cv2, np)
    return screen


def build_background(src: Path, mh: int, fps: float, duration: float,
                     log=print, samples: int = BG_SAMPLES,
                     deinterlace: str = "", report=None):
    """Модель фона: что стоит на месте весь ролик.

    По всему файлу разбросаны окна (по числу потоков), в каждом берётся
    каждый step-й кадр — так модель собирается за пару секунд, а не за
    полный второй проход по видео. Для каждого пикселя запоминаем:
    долю кадров, где он зелёный (экран), медиану цвета зелёных образцов
    (цвет экрана) и медиану всех образцов (цвет комнаты).
    """
    import cv2
    import numpy as np

    total = max(1, int(round(duration * max(fps, 1.0))))
    workers = max(1, min(8, (os.cpu_count() or 2) - 1))
    windows = max(1, min(workers, total // 8))
    # окна короткие: модель нужна по всему ролику, но декодировать всё видео
    # ради неё незачем — 8 окон по 15 с дают ту же картину за пару секунд
    length = min(15.0, duration / windows)
    per_window = max(1, samples // windows)
    step = max(1, int(round(length * max(fps, 1.0) / per_window)))
    folder = Path(tempfile.mkdtemp(prefix="krasivo-bg-"))
    jobs = [(str(src), mh, (duration - length) * index / max(windows - 1, 1),
             length, step, str(folder / f"b{index}.raw"), deinterlace)
            for index in range(windows)]

    results: list[tuple[int, str]] = []
    if windows > 1:
        try:
            from concurrent.futures import as_completed

            with ProcessPoolExecutor(max_workers=windows) as pool:
                futures = [pool.submit(_bg_job, job) for job in jobs]
                for done, future in enumerate(as_completed(futures), start=1):
                    results.append(future.result())
                    if report:
                        report(min(99.0, done / max(windows, 1) * 100.0))
        except Exception as exc:                       # noqa: BLE001
            if job_control.is_stopped():
                raise
            log(f"    окна фона не завелись ({exc}) — беру в один поток")
            results = []
    if not results:
        job_control.checkpoint()
        results = []
        for index, job in enumerate(jobs, start=1):
            results.append(_bg_job(job))
            if report:
                report(min(99.0, index / max(windows, 1) * 100.0))

    frame_bytes = MASK_WIDTH * mh * 3
    frames = []
    for _kept, path in results:
        data = Path(path).read_bytes()
        count = len(data) // frame_bytes
        for index in range(count):
            chunk = data[index * frame_bytes:(index + 1) * frame_bytes]
            frames.append(np.frombuffer(chunk, np.uint8).reshape(mh, MASK_WIDTH, 3))
        try:
            Path(path).unlink()
        except OSError:
            pass
    try:
        folder.rmdir()
    except OSError:
        pass
    if len(frames) < 4:
        return None

    stack = np.stack(frames)
    del frames
    greens = np.stack([_screen_mask(frame, cv2, np) > 0 for frame in stack])
    frac = greens.mean(axis=0).astype(np.float32)
    has_green = greens.any(axis=0)
    colour_all = _median_stack(stack, np)
    colour_green = _masked_median(stack, greens, np)
    spread = _spread_stack(stack, np)
    del stack, greens

    # большой экран (мелкие зелёные пятна в комнате — не экран)
    screen = _screen_from_frac(frac, cv2, np)

    # Выпуклая оболочка экрана: она закрывает и место, где стоит человек.
    # Иначе неподвижный торс «прилипает» к фону: в выборке он на одних и тех
    # же пикселях, зелёного там нет, и цветом фона становится футболка.
    footprint = np.zeros((mh, MASK_WIDTH), bool)
    points = cv2.findNonZero(screen)
    if points is not None and len(points) >= 3:
        hull = np.zeros((mh, MASK_WIDTH), np.uint8)
        cv2.fillPoly(hull, [cv2.convexHull(points)], 255)
        footprint = hull > 0
    if footprint.mean() < 0.05:
        # зелёного экрана в кадре нет — по движению тут нечего заливать,
        # пусть работает прежняя маска (она в таком случае ничего не заливает)
        log("    экрана в кадре не нашлось — модель фона не нужна")
        return None

    # цвет экрана в местах, закрытых человеком, продолжаем от соседних
    # пикселей: экран ровный, а футболка на его фоне — не фон
    field = colour_green
    if has_green.any() and not has_green.all():
        known = np.where(has_green[..., None], colour_green, 0).astype(np.uint8)
        field = cv2.inpaint(known, (has_green == 0).astype(np.uint8) * 255, 7,
                            cv2.INPAINT_TELEA)
    background = np.where(has_green[..., None], colour_green, colour_all)
    cover = footprint & ~has_green
    # жёсткий предмет (стенд, лампа, рама) стоит на месте и не меняет цвет —
    # это фон, его заливаем; человек меняет позу, у него разброс большой
    still = cover & (spread <= BG_STILL)
    # но если «неподвижная» область большая — это скорее сам человек, который
    # в коротком ролике просто не сдвинулся: его не трогаем
    count_s, labels_s, stats_s, _ = cv2.connectedComponentsWithStats(
        still.astype(np.uint8), 8)
    if count_s > 1:
        small = np.zeros((mh, MASK_WIDTH), bool)
        limit = 0.03 * mh * MASK_WIDTH
        for index in range(1, count_s):
            if stats_s[index, cv2.CC_STAT_AREA] < limit:
                small[labels_s == index] = True
        still = small
    background = np.where((cover & ~still)[..., None], field, background)

    # экран есть, а зелёный там почти не показывался — стоит что-то неподвижное
    quiet = footprint & (frac < BG_READY) & ~still
    return {"bg": background.astype(np.uint8), "footprint": footprint,
            "screen": screen > 0,
            "quiet": quiet, "still": still, "frac": frac, "spread": spread,
            "sample": len(results)}


def _bg_cache(src: Path, mh: int) -> Path:
    """Файл модели в %TEMP%: один и тот же ролик не пересчитываем заново."""
    stat = src.stat()
    key = f"{src.resolve()}|{stat.st_size}|{int(stat.st_mtime)}|{mh}|v{BG_CACHE_VERSION}"
    name = hashlib.md5(key.encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"krasivo-bg-{name}.npz"


def background_model(src: Path, mh: int | None = None, log=print, report=None):
    """Модель фона файла (с кэшем на диске). None — если не получилась."""
    import numpy as np

    info = probe_video(src)
    deinterlace = deinterlace_filter(info)
    if mh is None:
        mh = max(2, round(MASK_WIDTH * info["height"] / max(info["width"], 1) / 2) * 2)
    path = _bg_cache(src, mh)
    if path.exists():
        try:
            with np.load(path) as data:
                model = {"bg": data["bg"].copy(),
                         "footprint": data["footprint"].copy() > 0,
                         "quiet": data["quiet"].copy() > 0,
                         "still": (data["still"].copy() > 0
                                   if "still" in data.files
                                   else np.zeros(data["bg"].shape[:2], bool)),
                         "frac": data["frac"].copy(),
                         "spread": data["spread"].copy(),
                         "sample": int(data["sample"])}
                if "screen" in data.files:
                    model["screen"] = data["screen"].copy() > 0
                else:
                    import cv2
                    model["screen"] = _screen_from_frac(
                        model["frac"], cv2, np) > 0
            if model["bg"].shape[:2] == (mh, MASK_WIDTH):
                log("  модель фона: из кэша")
                if report:
                    report(100.0)
                return model
        except Exception:                              # noqa: BLE001
            log("    модель фона в кэше не читается — пересчитаю")
    model = build_background(src, mh, info["fps"] or 25.0,
                             max(info["duration"], 0.1), log=log,
                             deinterlace=deinterlace, report=report)
    if report:
        report(100.0)
    if model is None:
        return None
    try:
        np.savez(path, bg=model["bg"], footprint=model["footprint"],
                 quiet=model["quiet"], still=model["still"],
                 frac=model["frac"], spread=model["spread"],
                 sample=model["sample"],
                 screen=model["screen"].astype(np.uint8) * 255)
    except OSError:
        pass
    log(f"  модель фона: {model['sample']} окон, экран "
        f"{model['footprint'].mean() * 100:.0f} % кадра")
    return model


def _mask_job(job) -> tuple[int, str]:
    """Один поток: свой кусок видео → свой кусок маски."""
    src, chain, deinterlace, mh, start, count, out_path, polygon, border, model = job
    import cv2
    import numpy as np

    # сначала уменьшаем кадр, потом цветокоррекция — так в разы дешевле
    vf = ",".join(part for part in (deinterlace, f"scale={MASK_WIDTH}:{mh}", chain)
                  if part)
    cmd = [_ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-i", str(src),
           "-frames:v", str(count), "-vf", vf,
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=CREATE_NO_WINDOW)
    size = MASK_WIDTH * mh * 3
    frames = 0
    with open(out_path, "wb") as fh:
        while True:
            job_control.checkpoint()
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            frame = np.frombuffer(buf, np.uint8).reshape(mh, MASK_WIDTH, 3)
            fh.write(_mask_frame(frame, cv2, np, polygon, border, model).tobytes())
            frames += 1
            if frames >= count:
                break
    proc.wait()
    job_control.checkpoint()
    if frames == 0 and proc.returncode != 0:
        raise RuntimeError(f"ffmpeg не отдал ни одного кадра для маски (код {proc.returncode})")
    return frames, out_path


def _mask_workers(expected: int) -> int:
    cpu = os.cpu_count() or 2
    return max(1, min(cpu - 1, 8, max(1, expected // 150)))


def _build_mask_parallel(src: Path, chain: str, fps: float, duration: float,
                         out_path: Path, mh: int, polygon=None,
                         log=print, report=None, workers: int | None = None,
                         offset: float = 0.0, border: int = 0, model=None,
                         deinterlace: str = "") -> bool:
    """Считает маску кусками в несколько процессов и склеивает в один raw."""
    expected = max(1, int(round(duration * max(fps, 1.0))))
    workers = workers or _mask_workers(expected)
    workers = max(1, min(int(workers), expected))
    per_chunk = -(-expected // workers)
    folder = Path(tempfile.mkdtemp(prefix="krasivo-mask-"))
    jobs = []
    for index in range(workers):
        first = index * per_chunk
        count = min(per_chunk, expected - first)
        if count <= 0:
            break
        jobs.append((str(src), chain, deinterlace, mh,
                     offset + first / max(fps, 1e-3), count,
                     str(folder / f"m{index}.raw"), polygon, border, model))
    results: list[tuple[int, str]] = []
    done = 0
    try:
        if workers > 1:
            try:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    for frames, path in pool.map(_mask_job, jobs):
                        results.append((frames, path))
                        done += frames
                        if report:
                            report(min(99.0, done / max(expected, 1) * 100.0))
            except Exception as exc:                   # noqa: BLE001
                if job_control.is_stopped():
                    raise
                log(f"    потоки не завелись ({exc}) — считаю в один поток")
                results = []
                done = 0
        if not results:
            job_control.checkpoint()
            results = [_mask_job(job) for job in jobs]
            done = sum(frames for frames, _path in results)
    except BaseException:
        # сбой или остановка: куски, что успели посчитаться, не оставлять во TEMP
        shutil.rmtree(folder, ignore_errors=True)
        raise
    if report:
        report(100.0)
    if done == 0:
        # ни одного кадра — это сбой чтения, а не «пустая маска»
        for _frames, path in results:
            Path(path).unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass
        log("    маска: ffmpeg не отдал ни одного кадра")
        return False
    if done < expected * 0.9:
        log(f"    маска: получено {done} кадров из {expected} — недостающие повторяют последний")

    frame_bytes = MASK_WIDTH * mh
    written = 0
    last = b"\x00" * frame_bytes
    with open(out_path, "wb") as out:
        for index, (frames, path) in enumerate(results):
            count = jobs[index][5]
            if frames <= 0:
                out.write(last * count)
                written += count
                continue
            data = Path(path).read_bytes()
            have = min(len(data) // frame_bytes, count)
            out.write(data[: have * frame_bytes])
            last = data[(have - 1) * frame_bytes: have * frame_bytes]
            written += have
            if have < count:                      # кусок короче — добиваем последним кадром
                out.write(last * (count - have))
                written += count - have
        while written < expected:
            out.write(last)
            written += 1
    for frames, path in results:
        try:
            Path(path).unlink()
        except OSError:
            pass
    try:
        folder.rmdir()
    except OSError:
        pass
    log(f"  маска: {written} кадров, потоков: {workers}")
    return written > 0


def _build_mask_mediapipe(src: Path, fps: float, duration: float, out_path: Path,
                          mh: int, offset: float = 0.0, border: int = 0,
                          log=print, report=None, model=None,
                          thorough: bool = False, deinterlace: str = "") -> bool:
    """Маска MediaPipe для куска видео; считается в одном процессе."""
    import cv2
    import numpy as np
    from mask_engines import MediaPipeMasker

    expected = max(1, int(round(duration * max(fps, 1.0))))
    frame_bytes = MASK_WIDTH * mh
    vf = ",".join(part for part in (deinterlace, f"scale={MASK_WIDTH}:{mh}") if part)
    cmd = [_ffmpeg(), "-v", "error", "-ss", f"{offset:.3f}", "-i", str(src),
           "-frames:v", str(expected), "-vf", vf,
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    frames = 0
    last = b"\x00" * frame_bytes
    with MediaPipeMasker() as masker, open(out_path, "wb") as fh:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=CREATE_NO_WINDOW)
        try:
            while True:
                job_control.checkpoint()
                buf = proc.stdout.read(MASK_WIDTH * mh * 3)
                if len(buf) < MASK_WIDTH * mh * 3:
                    break
                frame = np.frombuffer(buf, np.uint8).reshape(mh, MASK_WIDTH, 3)
                mask = _mask_frame_mediapipe(frame, cv2, np, masker, border,
                                             model=model, thorough=thorough)
                data = mask.tobytes()
                fh.write(data)
                last = data
                frames += 1
                if report and frames % 10 == 0:
                    report(min(99.0, frames / max(expected, 1) * 100.0))
                if frames >= expected:
                    break
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
        if frames == 0:
            return False
        while frames < expected:
            fh.write(last)
            frames += 1
    job_control.checkpoint()
    if report:
        report(100.0)
    log(f"  маска MediaPipe: {frames} кадров")
    return frames > 0


def _build_mask_rvm(src: Path, fps: float, duration: float, out_path: Path,
                    mh: int, offset: float = 0.0, border: int = 0,
                    log=print, report=None, deinterlace: str = "",
                    variant: str = "mobilenetv3") -> bool:
    """Маска RVM для куска видео: кадры идут последовательно (рекуррентность)."""
    import cv2
    import numpy as np
    from mask_engines import RVMMasker

    expected = max(1, int(round(duration * max(fps, 1.0))))
    vf = ",".join(part for part in (deinterlace, f"scale={MASK_WIDTH}:{mh}") if part)
    cmd = [_ffmpeg(), "-v", "error", "-ss", f"{offset:.3f}", "-i", str(src),
           "-frames:v", str(expected), "-vf", vf,
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    frames = 0
    last = b"\x00" * (MASK_WIDTH * mh)
    with RVMMasker(ratio=0.4, variant=variant) as masker, open(out_path, "wb") as fh:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,
                                creationflags=CREATE_NO_WINDOW)
        try:
            while True:
                job_control.checkpoint()
                buf = proc.stdout.read(MASK_WIDTH * mh * 3)
                if len(buf) < MASK_WIDTH * mh * 3:
                    break
                frame = np.frombuffer(buf, np.uint8).reshape(mh, MASK_WIDTH, 3)
                mask = _mask_frame_rvm(frame, cv2, np, masker, border)
                data = mask.tobytes()
                fh.write(data)
                last = data
                frames += 1
                if report and frames % 10 == 0:
                    report(min(99.0, frames / max(expected, 1) * 100.0))
                if frames >= expected:
                    break
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
        if frames == 0:
            return False
        while frames < expected:
            fh.write(last)
            frames += 1
    job_control.checkpoint()
    if report:
        report(100.0)
    log(f"  маска RVM: {frames} кадров")
    return frames > 0


def _spread_fill(frame, green, cv2, np) -> "np.ndarray":
    """Цвет заливки: цвета экрана, продолженные наружу и размытые.

    Рядом с экраном заливка совпадает с ним по цвету (шва не видно),
    далеко — плавно сходится к среднему зелёному.
    """
    mask = (green > 0).astype(np.float32)
    if float(mask.sum()) < 500:
        return np.full_like(frame, (60, 160, 80))
    sigma = max(6.0, frame.shape[1] * 0.05)
    weight = cv2.GaussianBlur(mask, (0, 0), sigma)
    value = cv2.GaussianBlur(frame.astype(np.float32) * mask[..., None], (0, 0), sigma)
    plate = value / np.maximum(weight, 1e-3)[..., None]
    mean = np.median(frame[mask > 0].reshape(-1, 3), axis=0).astype(np.float32)
    trust = np.clip(weight / 40.0, 0.0, 1.0)[..., None]
    plate = plate * trust + mean.reshape(1, 1, 3) * (1.0 - trust)
    return np.clip(plate, 0, 255).astype(np.uint8)


def _build_fill_image(src: Path, chain: str, out_png: Path, width: int = 640,
                      size: tuple[int, int] | None = None, color=None,
                      flat: bool = False):
    """Цвет заливки.

    flat — один ровный цвет (весь фон заливается им, шва быть не может).
    Иначе цвет продолжается от экрана наружу и сходится к среднему — для
    статической маски, где заливается только то, что вокруг контура.

    Возвращает цвет (кортеж) или None, если картинку построить не удалось.
    """
    import cv2
    import numpy as np

    if color and size:
        # цвет задан вручную — кадр исходника не нужен
        colour = tuple(int(c) for c in color)
        plate = np.zeros((size[1], size[0], 3), np.uint8)
        plate[:, :] = colour
        if not cv2.imwrite(str(out_png), cv2.cvtColor(plate, cv2.COLOR_RGB2BGR)):
            return None
        return colour

    vf = ",".join(part for part in (chain, f"scale={width}:-2") if part)
    data = None
    # кадр с 1-й секунды; ролик короче секунды — с начала
    for moment in ("1", "0"):
        cmd = [_ffmpeg(), "-v", "error", "-ss", moment, "-i", str(src), "-frames:v", "1",
               "-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
        res = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
        if res.returncode == 0 and len(res.stdout) >= width * 3 * 8:
            data = np.frombuffer(res.stdout, np.uint8)
            break
    if data is None:
        return None
    height = len(data) // (width * 3)
    frame = data[: height * width * 3].reshape(height, width, 3)
    target = size or (width, height)
    if color:
        colour = tuple(int(c) for c in color)
        plate = np.zeros((target[1], target[0], 3), np.uint8)
        plate[:, :] = colour
    elif flat:
        colour = _average_green(frame, cv2, np)
        plate = np.zeros((target[1], target[0], 3), np.uint8)
        plate[:, :] = colour
    else:
        colour = _average_green(frame, cv2, np)
        green = _green_mask(frame, cv2, np)
        plate = _spread_fill(frame, green, cv2, np)
        if (target[0], target[1]) != (plate.shape[1], plate.shape[0]):
            plate = cv2.resize(plate, (target[0], target[1]), interpolation=cv2.INTER_LINEAR)
    if not cv2.imwrite(str(out_png), cv2.cvtColor(plate, cv2.COLOR_RGB2BGR)):
        return None
    return tuple(int(c) for c in colour)


def _filters(scale: str, enhance: str) -> str:
    return ",".join(part for part in (scale, enhance) if part)


def build_filters(scale: str, params: dict | None, chroma: bool = False,
                  wb_gains=None, studio: dict | None = None) -> str:
    """Масштаб + общая цветокоррекция (цвет, свет, каналы, баланс белого).

    Сама математика живёт в color_grade.py — один и тот же фильтр получают
    вкладка «Видео» и улучшайзер, чтобы предпросмотр совпадал с результатом.
    """
    parts: list[str] = []
    if scale:
        parts.append(scale)
    color = color_grade.build_color_filters(params, wb_gains, studio)
    if color:
        parts.append(color)
    return ",".join(parts)


def _label(height: int, src_height: int) -> str:
    return f"{height}p" if height else f"{src_height}p"


def _suffix(src: Path, preset: str, container: str, height: int, src_height: int,
            kbps: int) -> str:
    if preset in SUFFIXES:
        return f" ({i18n.translate(SUFFIXES[preset])})"
    if preset in ("convert", "custom"):
        if container != src.suffix.lower().lstrip("."):
            return ""                       # формат сменился — ничего не добавляем
        return i18n.translate(f" ({_label(height, src_height)} {kbps}к)")
    return f" ({i18n.translate('красиво')})"


def preview_name(src: Path, opts: dict) -> str:
    """Как будет называться готовый файл (без запуска кодирования)."""
    preset = opts.get("preset", "hosting")
    container = CONTAINERS.get(opts.get("format") or "MP4", "mp4") if preset == "convert" else "mp4"
    height = RESOLUTIONS.get(opts.get("resolution", "Как в исходнике"), 0)
    info = probe_video(src)
    duration = max(info["duration"], 0.1)
    if preset == "audio":
        label = opts.get("audio_format") or AUDIO_DEFAULT_FORMAT
        spec = AUDIO_FORMATS.get(label) or AUDIO_FORMATS[AUDIO_DEFAULT_FORMAT]
        return unique_output(src.with_name(src.stem + "." + spec["ext"])).name
    manual = manual_bitrate(opts.get("bitrate_kbps"))
    target = 0.0 if manual else float(
        opts.get("target_mb") or TARGETS_MB.get(preset, 0) or 0)
    cuts = _opts_cuts(opts, duration)
    planned = duration - sum(end - start for start, end in cuts)
    if manual:
        kbps = manual
    elif target:
        kbps = plan_target(planned, target, info["bitrate"])["video_kbps"]
    else:
        kbps = plan_target(planned, max(info["size"] / 1024 / 1024, 1.0),
                           info["bitrate"])["video_kbps"]
    name = src.stem + _suffix(src, preset, container, height, info["height"], kbps) + "." + container
    return unique_output(src.with_name(name)).name


def unique_output(path: Path) -> Path:
    """Свободное имя результата: «имя (1).ext», «имя (2).ext» и так далее."""
    if not path.exists():
        return path
    number = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        if not candidate.exists():
            return candidate
        number += 1


def frame(src: Path, dst_png: Path, at: float | None = None, filters: str = "",
          width: int = 480) -> bool:
    """Кадр для предпросмотра: по умолчанию — примерно с середины записи."""
    info = probe_video(src)
    moment = at if at is not None else max(1.0, info["duration"] * 0.5)
    chain = ",".join(part for part in (f"scale={width}:-2", filters) if part)
    try:
        _run(["-ss", f"{moment:.2f}", "-i", str(src), "-frames:v", "1",
              "-vf", chain, "-y", str(dst_png)])
    except RuntimeError:
        return False
    return dst_png.exists()


def _green_mask(rgb, cv2, np):
    """Зелёный экран (современный классификатор, см. _screen_mask_rgb)."""
    return _screen_mask_rgb(rgb, cv2, np) > 0


def _average_green(rgb, cv2, np, green=None) -> tuple[int, int, int]:
    """Цвет заливки: медиана зелёных пикселей в центральной части экрана."""
    if green is None:
        green = _green_mask(rgb, cv2, np)
    h, w = rgb.shape[:2]
    cx0, cx1 = int(w * 0.25), int(w * 0.75)
    cy0, cy1 = int(h * 0.2), int(h * 0.8)
    region = green[cy0:cy1, cx0:cx1]
    block = rgb[cy0:cy1, cx0:cx1]
    if region.sum() >= 500:
        colour = np.median(block[region].reshape(-1, 3), axis=0)
    elif green.sum() >= 500:
        colour = np.median(rgb[green].reshape(-1, 3), axis=0)
    else:
        colour = np.array([60, 160, 80])
    return tuple(int(c) for c in np.clip(colour, 0, 255))


def _static_mask(polygon, w: int, h: int, cv2, np, border: int = 0) -> "np.ndarray":
    """Маска по нарисованному контуру: заливаем всё, что снаружи."""
    screen = np.zeros((h, w), np.uint8)
    pts = np.array([[int(float(x) * (w - 1)), int(float(y) * (h - 1))]
                    for x, y in polygon], np.int32)
    cv2.fillPoly(screen, [pts], 255)
    outside = cv2.bitwise_not(screen)
    if border:
        size = abs(int(border)) * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        outside = (cv2.dilate(outside, kernel, iterations=1) if border > 0
                   else cv2.erode(outside, kernel, iterations=1))
    return outside


def _build_static_mask(polygon, mh: int, frames: int, out_path: Path,
                       border: int = 0) -> bool:
    """Одна маска на весь файл — быстро, без разбора кадров."""
    import cv2
    import numpy as np

    if not polygon or len(polygon) < 3 or frames <= 0:
        return False
    data = _static_mask(polygon, MASK_WIDTH, mh, cv2, np, border).tobytes()
    with open(out_path, "wb") as fh:
        for _ in range(frames):
            fh.write(data)
    return True


def apply_mask_to_png(base_png: Path, dst_png: Path, polygon=None,
                      static: bool = False, fill_color=None,
                      feather: float = 7.0, border: int = 0,
                      detect_png: Path | None = None, model=None,
                      src: Path | None = None, mask_mode: str | None = None,
                      mask_effort: str | None = None) -> bool:
    """Заливает всё за маской ровным зелёным (цвет берётся с самого экрана).

    detect_png — кадр без улучшений, по нему ищется маска: усиление зелёного
    (хромакей) красит тёмную одежду, и маска ошибается.
    model — модель фона; если её нет, а src известен, считается один раз
    и кладётся в кэш (для предпросмотра это несколько секунд на файл).
    """
    import cv2
    import numpy as np

    img = cv2.imread(str(base_png))
    if img is None:
        return False
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    look = rgb
    if detect_png is not None:
        raw = cv2.imread(str(detect_png))
        if raw is not None:
            plain = cv2.cvtColor(raw, cv2.COLOR_BGR2RGB)
            if plain.shape[:2] != rgb.shape[:2]:
                plain = cv2.resize(plain, (rgb.shape[1], rgb.shape[0]),
                                   interpolation=cv2.INTER_AREA)
            look = plain
    scale = rgb.shape[1] / float(MASK_WIDTH)
    border_px = int(round(border / 100.0 * 20 * scale))
    mode = mask_mode or MASK_BACKGROUND
    if mode not in MASK_MODES:
        mode = MASK_BACKGROUND
    if (mode in (MASK_BACKGROUND, MASK_MEDIAPIPE) and model is None
            and not static and src is not None):
        try:
            model = background_model(Path(src), log=lambda _text: None)
        except Exception:                              # noqa: BLE001
            model = None
    if static and polygon:
        mask = _static_mask(polygon, rgb.shape[1], rgb.shape[0], cv2, np, border_px)
    elif mode == MASK_MEDIAPIPE:
        from mask_engines import MediaPipeMasker
        with MediaPipeMasker() as masker:
            mask = _mask_frame_mediapipe(look, cv2, np, masker, border_px,
                                         model=model,
                                         thorough=(mask_effort == MASK_EFFORT_THOROUGH))
    elif mode in (MASK_RVM, MASK_RVM_RESNET):
        from mask_engines import RVMMasker
        # В предпросмотре кадр бывает 480–960 px; держим вход RVM около 360 px.
        ratio = max(0.25, min(1.0, 360.0 / max(rgb.shape[1], 1)))
        variant = "resnet50" if mode == MASK_RVM_RESNET else "mobilenetv3"
        with RVMMasker(ratio=ratio, variant=variant) as masker:
            mask = _mask_frame_rvm(look, cv2, np, masker, border_px)
    elif mode == MASK_HEURISTIC:
        mask = _mask_frame_green(look, cv2, np, polygon, border_px)
    else:
        mask = _mask_frame(look, cv2, np, polygon, border_px, model)
    if not mask.any():
        cv2.imwrite(str(dst_png), img)
        return True
    if fill_color:
        plate = np.zeros(rgb.shape, np.float32)
        plate[:, :] = tuple(fill_color)
    elif not static:
        # весь фон одним цветом — ровно, без градиента экрана
        plate = np.zeros(rgb.shape, np.float32)
        plate[:, :] = _average_green(look, cv2, np)
    else:
        plate = _spread_fill(rgb, _green_mask(look, cv2, np), cv2, np).astype(np.float32)
    # мягкий край — только если задана растушёвка; при 0 край не размываем
    sigma = feather * rgb.shape[1] / 1920
    if sigma > 0:
        mask = cv2.GaussianBlur(mask, (0, 0), sigma)
    alpha = (mask.astype(np.float32) / 255.0)[..., None]
    out = (rgb.astype(np.float32) * (1.0 - alpha) + plate * alpha).astype(np.uint8)
    cv2.imwrite(str(dst_png), cv2.cvtColor(out, cv2.COLOR_RGB2BGR))
    return True


def preview_frame(src: Path, dst_png: Path, filters: str = "",
                  dynamic_mask: bool = False, polygon=None, static: bool = False,
                  fill_color=None, feather: float = 7.0, border: int = 0,
                  model=None, mask_mode: str | None = None,
                  mask_effort: str | None = None) -> bool:
    """Кадр для предпросмотра; при включённой маске сразу заливает фон."""
    if not frame(src, dst_png, filters=filters):
        return False
    if not dynamic_mask:
        return True
    try:
        return apply_mask_to_png(dst_png, dst_png, polygon, static=static,
                                 fill_color=fill_color, feather=feather, border=border,
                                 model=model, src=src, mask_mode=mask_mode,
                                 mask_effort=mask_effort)
    except Exception:                                  # noqa: BLE001
        return True


def screen_contour(src: Path, filters: str = "", points: int = 22) -> list[tuple[float, float]]:
    """Контур экрана, который нашёл OpenCV, — в долях кадра (для редактора маски)."""
    import cv2
    import numpy as np

    folder = Path(tempfile.gettempdir())
    shot = folder / f"krasivo-contour-{os.getpid()}.png"
    if not frame(src, shot, filters=filters):
        return []
    img = cv2.imread(str(shot))
    if img is None:
        return []
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    green = cv2.inRange(hsv, (35, 45, 25), (95, 255, 255))
    green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=2)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(green, 8)
    if count <= 1:
        return []
    screen_label = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    screen = np.where(labels == screen_label, 255, 0).astype(np.uint8)
    contours, _ = cv2.findContours(screen, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    biggest = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(biggest)
    approx = cv2.approxPolyDP(hull, 0.01 * cv2.arcLength(hull, True), True)
    while len(approx) > points:
        approx = cv2.approxPolyDP(approx, 0.02 * cv2.arcLength(approx, True), True)
    return [(float(x) / max(w - 1, 1), float(y) / max(h - 1, 1)) for x, y in approx.reshape(-1, 2)]


def _encoder_args(encoder: str, kbps: int, container: str,
                  scan: str = "progressive") -> list[str]:
    """Параметры H.264/VP9 с выбранной развёрткой."""
    if scan in ("tff", "bff"):
        if container == "webm":
            raise RuntimeError(
                "WebM не поддерживает чересстрочную развёртку — "
                "выберите прогрессивную.")
        flags = ["-flags", "+ildct+ilme"]
    else:
        scan = "progressive"
        flags = ["-flags", "-ildct"]
    if container == "webm":
        return ["-c:v", "libvpx-vp9", *flags, "-b:v", f"{kbps}k", "-row-mt", "1",
                "-cpu-used", "5", "-deadline", "realtime"]
    if encoder == "nvenc":
        return ["-c:v", "h264_nvenc", *flags, "-preset", "p5", "-rc", "vbr",
                "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.15)}k",
                "-bufsize", f"{int(kbps * 2)}k", "-profile:v", "high"]
    order = "tff=1" if scan == "tff" else "bff=1" if scan == "bff" else ""
    extra = ["-x264-params", order] if order else []
    return ["-c:v", "libx264", *flags, *extra, "-preset", "medium",
            "-b:v", f"{kbps}k",
            "-maxrate", f"{int(kbps * 1.15)}k", "-bufsize", f"{int(kbps * 2)}k",
            "-profile:v", "high"]


def deinterlace_filter(info: dict) -> str:
    """Чересстрочный источник разворачиваем в прогрессив."""
    if not info.get("interlaced"):
        return ""
    return "bwdif=mode=send_frame:parity=auto:deint=interlaced"


def scan_filter(info: dict, scan: str = "progressive") -> str:
    """Фильтр развёртки: прогрессивная или сохранение/создание полей."""
    if scan == "progressive":
        return deinterlace_filter(info)
    if scan not in ("tff", "bff"):
        return deinterlace_filter(info)
    source_order = info.get("field_order") or "progressive"
    if source_order in ("tff", "bff"):
        # поля уже размечены; при смене порядка меняем их местами
        return "" if source_order == scan else "il=luma_swap=1:chroma_swap=1"
    # прогрессивный источник: делаем чересстрочный кадр из двух соседних
    step = "tinterlace=mergex2"
    if scan == "bff":
        step += ",il=luma_swap=1:chroma_swap=1"
    return step


def _audio_args(container: str) -> list[str]:
    if container == "webm":
        return ["-c:a", "libopus", "-b:a", "128k"]
    return ["-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k"]


def _process_segmented(src: Path, dst: Path, info: dict, duration: float, kbps: int,
                       encoder: str, container: str, height: int, params: dict,
                       chroma: bool, polygon, static_mask: bool, target_mb: float,
                       log=print, report=None, stage=None, fill_color=None,
                       feather: float = 7.0, border: int = 0,
                       mask_mode: str | None = None,
                       mask_effort: str | None = None,
                       scan: str = "progressive",
                       chunks: list[tuple[float, float]] | None = None,
                       audio_ranges: list[tuple[float, float]] | None = None,
                       masked: bool = True,
                       wb_gains=None, studio: dict | None = None,
                       passes: int = 1, fps_step: str = "") -> dict:
    """Куски по 2 минуты: маска следующего считается, пока кодируется текущий."""
    from concurrent.futures import ThreadPoolExecutor

    report = report or (lambda _v: None)
    stage = stage or (lambda _n: None)
    passes = normalize_passes(passes, target_mb)
    fps = info["fps"] or 25.0
    target_w, target_h = _dims(info, height)
    mask_h = max(2, round(MASK_WIDTH * info["height"] / max(info["width"], 1) / 2) * 2)
    chain = build_filters(
        ",".join(x for x in (scan_filter(info, scan),
                             _scale_filter(height, info["height"])) if x),
        params, chroma, wb_gains, studio)
    plain_chain = ",".join(x for x in (chain, fps_step) if x)
    deint = deinterlace_filter(info) if scan == "progressive" else ""
    # цвет заливки берём с кадра после улучшений (как его увидит зритель),
    # а маску считаем по исходным цветам: усиление зелёного красит футболку
    paint_chain = build_filters("", params, chroma, wb_gains, studio)
    border_msk = int(round(border / 100.0 * 20))

    folder = Path(tempfile.mkdtemp(prefix="krasivo-seg-"))
    fill = folder / "fill.png"
    if masked and not _build_fill_image(src, paint_chain, fill, size=(target_w, target_h),
                                        color=fill_color, flat=True):
        raise RuntimeError("не удалось построить заливку")

    custom_chunks = chunks is not None
    if chunks is None:
        count = max(1, math.ceil(duration / SEGMENT_SECONDS))
        step = duration / count
        chunks = [(index * step, min(step, duration - index * step))
                  for index in range(count)]
    else:
        count = len(chunks)
    model = None
    mode = mask_mode or MASK_BACKGROUND
    thorough = mask_effort == MASK_EFFORT_THOROUGH
    if mode not in MASK_MODES:
        mode = MASK_BACKGROUND
    need_model = (masked and not static_mask
                  and mode in (MASK_BACKGROUND, MASK_MEDIAPIPE))

    # Общий прогресс: подготовка модели, кадры маски и кодирование кусков.
    # Маска следующего куска считается одновременно с кодированием текущего,
    # поэтому считаем сделанные единицы работы, а не номер куска.
    progress_lock = threading.Lock()
    total_units = ((1.0 if need_model else 0.0)
                   + (2.0 * count if masked else float(count)))
    setup_done = 0.0
    mask_done = [0.0] * count if masked else []
    encode_done = [0.0] * count
    last_progress = -1.0
    pass_base = 0.0
    pass_span = 100.0

    def emit_progress() -> None:
        nonlocal last_progress
        with progress_lock:
            done = setup_done + sum(mask_done) + sum(encode_done)
            value = min(99.0, done / max(total_units, 1.0) * 100.0)
            value = pass_base + value * pass_span / 100.0
            if value <= last_progress:
                return
            last_progress = value
            report(value)

    def setup_report(value: float) -> None:
        nonlocal setup_done
        with progress_lock:
            setup_done = max(setup_done, min(1.0, float(value) / 100.0))
        emit_progress()

    def mask_report(index: int):
        def callback(value: float) -> None:
            with progress_lock:
                mask_done[index] = max(
                    mask_done[index], min(1.0, float(value) / 100.0))
            emit_progress()
        return callback

    def encode_report(index: int):
        def callback(value: float) -> None:
            with progress_lock:
                encode_done[index] = max(
                    encode_done[index], min(1.0, float(value) / 100.0))
            emit_progress()
        return callback

    if masked:
        stage(STAGES[1])
    if need_model:
        log("  фон ролика: что стоит на месте всё время…")
        model = background_model(src, mask_h, log=log, report=setup_report)
        if model is None:
            if mode == MASK_BACKGROUND:
                log("    модель фона не получилась — работаю по зелёному")
            else:
                log("    модель фона не получилась — края не чищу")
        with progress_lock:
            setup_done = max(setup_done, 1.0)
        emit_progress()

    def build_mask(index: int) -> Path | None:
        start, length = chunks[index]
        path = folder / f"mask{index}.raw"
        if static_mask:
            ok = _build_static_mask(polygon, mask_h,
                                    max(1, int(round(length * fps))), path,
                                    border=border_msk)
        elif mode == MASK_MEDIAPIPE:
            ok = _build_mask_mediapipe(src, fps, length, path, mask_h,
                                       offset=start, border=border_msk, log=log,
                                       report=mask_report(index),
                                       model=model, thorough=thorough,
                                       deinterlace=deint)
        elif mode in (MASK_RVM, MASK_RVM_RESNET):
            variant = "resnet50" if mode == MASK_RVM_RESNET else "mobilenetv3"
            ok = _build_mask_rvm(src, fps, length, path, mask_h,
                                 offset=start, border=border_msk, log=log,
                                 report=mask_report(index), deinterlace=deint,
                                 variant=variant)
        elif mode == MASK_HEURISTIC:
            ok = _build_mask_parallel(src, "", fps, length, path, mask_h,
                                      polygon=polygon, offset=start, log=log,
                                      report=mask_report(index),
                                      border=border_msk, model=None,
                                      deinterlace=deint)
        else:
            ok = _build_mask_parallel(src, "", fps, length, path, mask_h,
                                      polygon=polygon, offset=start, log=log,
                                      report=mask_report(index),
                                      border=border_msk, model=model,
                                      deinterlace=deint)
        if ok:
            with progress_lock:
                mask_done[index] = 1.0
            emit_progress()
        return path if ok else None

    current = kbps
    for attempt in range(1, passes + 1):
        pass_base = 100.0 * (attempt - 1) / passes
        pass_span = 100.0 / passes
        pass_label = encoding_stage(passes, attempt)
        if masked:
            mask_done = [0.0] * count
        encode_done = [0.0] * count
        job_control.checkpoint()
        parts: list[Path] = []
        if custom_chunks:
            log(f"  вырезка: {count} частей, {current} кбит/с")
        else:
            log(f"  конвейер: {count} кусков по {step / 60:.1f} мин, {current} кбит/с")
        if masked:
            stage(STAGES[1])
            with ThreadPoolExecutor(max_workers=2) as pool:
                future = pool.submit(build_mask, 0)
                for index, (start, length) in enumerate(chunks):
                    job_control.checkpoint()
                    mask_path = future.result()
                    if index + 1 < count:
                        future = pool.submit(build_mask, index + 1)
                    if mask_path is None:
                        raise RuntimeError("маска не построилась")
                    stage(pass_label)
                    part = folder / f"part{index}.{container}"
                    _encode_segment(src, part, start, length, target_w, target_h, mask_path,
                                    mask_h, fill, fps, encoder, current, container, chain,
                                    feather=feather, scan=scan,
                                    report=encode_report(index), fps_step=fps_step)
                    parts.append(part)
                    with progress_lock:
                        encode_done[index] = 1.0
                    emit_progress()
        else:
            for index, (start, length) in enumerate(chunks):
                job_control.checkpoint()
                stage(pass_label)
                part = folder / f"part{index}.{container}"
                _encode_plain_segment(src, part, start, length, target_w, target_h,
                                      encoder, current, container, plain_chain, scan,
                                      report=encode_report(index))
                parts.append(part)
                with progress_lock:
                    encode_done[index] = 1.0
                emit_progress()
        video_only = folder / f"video.{container}"
        _concat_video(parts, video_only)
        if audio_ranges is not None:
            if info.get("acodec"):
                _mux_audio_cut(video_only, src, dst, container, audio_ranges, info.get("audio_index", 0))
            else:
                _remux_video(video_only, dst, container)
        else:
            _mux_audio(video_only, src, dst, container, info.get("audio_index", 0), info.get("subtitle_args", []))
        for part in parts:
            part.unlink(missing_ok=True)
        video_only.unlink(missing_ok=True)
        size = dst.stat().st_size
        if target_mb:
            report(pass_base + pass_span)
            stage(STAGES[3])
        if (not target_mb or size <= target_mb * 1024 * 1024 * 0.98
                or attempt >= passes):
            break
        over = size / (target_mb * 1024 * 1024)
        log(f"    вышло {size / 1024 / 1024:.0f} МБ — многовато, "
            f"запускаю проход {attempt + 1} из {passes}…")
        current = int(current / over * 0.95)
    for leftover in folder.glob("*"):
        leftover.unlink(missing_ok=True)
    try:
        folder.rmdir()
    except OSError:
        pass
    report(100.0)
    actual = int(dst.stat().st_size * 8 / duration / 1000)
    return {"source": src, "result": dst, "size": dst.stat().st_size,
            "duration": duration, "mode": "encode", "bitrate": actual,
            "expected_mb": plan_mb(duration, target_mb)}


def plan_mb(duration: float, target_mb: float) -> float | None:
    return target_mb or None


def _stream_plan(src, info, container, cuts, log):
    """Выбор звука в ветках с явным -map. Номера относительны к типу потока."""
    import video_details
    try:
        streams = video_details.streams_for_export(src)
    except (OSError, RuntimeError, KeyError) as exc:
        log(f"⚠ ffprobe: {exc}. Проверьте звук и субтитры результата.")
        return 0, []
    videos = [s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    if videos:
        # При явном добавлении субтитров не подменять основное видео обложкой.
        best = max(videos, key=lambda s: (s.get("disposition", {}).get("default", 0),
                                          s.get("width", 0) * s.get("height", 0)))
        info["video_map"] = "0:" + str(int(best["index"]))
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    index = next((i for i, s in enumerate(audio) if s.get("disposition", {}).get("default")), 0)
    if audio:
        selected = audio[index]
        info["acodec"] = selected.get("codec_name") or info.get("acodec", "")
        if len(audio) > 1:
            language = selected.get("tags", {}).get("language", "und")
            log(f"⚠ Основной звук {index+1}/{len(audio)} ({language}). В результате одна дорожка.")
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    mapping = []
    if container in ("mp4", "mov") and not cuts:
        for i, sub in enumerate(subs):
            if sub.get("codec_name") == "mov_text":
                mapping.extend(["-map", f"0:s:{i}"])
    if subs and (cuts or container in ("mp4", "mov")) and len(mapping) // 2 < len(subs):
        log("⚠ Часть субтитров не будет перенесена. Проверьте формат и вырезки.")
    return index, mapping + (["-c:s", "copy"] if mapping else [])


def _process_impl(src: Path, opts: dict, log=print, on_progress=None, on_stage=None) -> dict:
    """Обработка одного видеофайла. Результат — рядом с исходником."""
    raw_report = on_progress or (lambda _v: None)
    last_percent = -1.0

    def report(value: float) -> None:
        nonlocal last_percent
        value = float(value)
        if value > last_percent:
            last_percent = value
            raw_report(value)

    stage = on_stage or (lambda _name: None)
    job_control.checkpoint()
    stage(STAGES[0])

    preset = opts.get("preset", "hosting")
    params = opts.get("enhance_params") or {}
    wb_gains = opts.get("wb_gains")
    studio = opts.get("studio_grade") or opts.get("studio")
    chroma = bool(opts.get("chroma"))
    has_enhance = (chroma or color_grade.has_grading(params, wb_gains, studio))
    container = CONTAINERS.get(opts.get("format") or "MP4", "mp4") if preset == "convert" else "mp4"
    height = RESOLUTIONS.get(opts.get("resolution", "Как в исходнике"), 0)
    encoder = ENCODERS.get(opts.get("encoder", "GPU (NVENC) — быстро"), "nvenc")
    scan = SCAN_CODES.get(opts.get("scan", SCANS[0]), "progressive")
    manual = manual_bitrate(opts.get("bitrate_kbps"))

    info = dict(probe_video(src))
    duration = max(float(info["duration"]), 0.1)
    # Ручной битрейт и цель по размеру — взаимоисключающие режимы.
    # При ручном битрейте размер всегда «Авто»: цель не берём ни из полей,
    # ни из пресета, повторных проходов под размер нет.
    target_mb = 0.0 if manual else float(
        opts.get("target_mb") or TARGETS_MB.get(preset, 0) or 0)
    passes = normalize_passes(opts.get("passes"), target_mb)
    cuts = _opts_cuts(opts, duration)
    chunks = kept_chunks(cuts, duration)
    out_duration = max(0.01, sum(length for _start, length in chunks))
    if cuts and not chunks:
        raise RuntimeError("нельзя вырезать весь ролик целиком")

    ai, subtitle_args = _stream_plan(src, info, container if preset != "audio" else "", cuts, log)
    info["audio_index"] = ai
    info["subtitle_args"] = subtitle_args
    if preset == "audio":
        if not info["acodec"]:
            raise RuntimeError("в видео нет звуковой дорожки")
        label = opts.get("audio_format") or AUDIO_DEFAULT_FORMAT
        spec = AUDIO_FORMATS.get(label) or AUDIO_FORMATS[AUDIO_DEFAULT_FORMAT]
        dst = unique_output(src.with_name(src.stem + "." + spec["ext"]))
        job_control.track_output(dst)
        raw_bitrate = str(opts.get("audio_bitrate") or AUDIO_DEFAULT_BITRATE)
        bitrate = int(raw_bitrate) if raw_bitrate.isdigit() else int(AUDIO_DEFAULT_BITRATE)
        raw_rate = str(opts.get("audio_rate") or AUDIO_DEFAULT_RATE)
        try:
            rate = int(raw_rate)
        except ValueError:
            rate = int(AUDIO_DEFAULT_RATE)
        allowed_rates = spec.get("rates") or AUDIO_RATES
        if rate not in allowed_rates:
            rate = (44100 if 44100 in allowed_rates
                    else 48000 if 48000 in allowed_rates else allowed_rates[0])
        channel_label = str(opts.get("audio_channels") or AUDIO_DEFAULT_CHANNELS).lower()
        channels = 1 if channel_label in ("моно", "mono", "1") else 2
        if cuts:
            args = ["-y"]
            for start, length in chunks:
                args += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
            labels = "".join(f"[{index}:a:{ai}]" for index in range(len(chunks)))
            args += ["-filter_complex",
                     f"{labels}concat=n={len(chunks)}:v=0:a=1[a]",
                     "-map", "[a]", "-c:a", spec["codec"]]
        else:
            args = ["-i", str(src), "-vn", "-map", f"0:a:{ai}", "-c:a", spec["codec"]]
        if spec["lossy"]:
            args += ["-b:a", f"{bitrate}k"]
        args += ["-ar", str(rate), "-ac", str(channels)]
        if cuts:
            args += ["-t", f"{out_duration:.3f}"]
        if spec["ext"] == "m4a":
            args += ["-movflags", "+faststart"]
        args += [str(dst)]
        stage(AUDIO_STAGES[1])
        _run_with_progress(args, out_duration, report, 100.0)
        stage(AUDIO_STAGES[2])
        report(100.0)
        actual = int(dst.stat().st_size * 8 / out_duration / 1000)
        return {
            "source": src, "result": dst, "size": dst.stat().st_size,
            "duration": out_duration, "mode": "audio", "bitrate": actual,
            "audio_format": label, "audio_bitrate": bitrate,
            "sample_rate": rate, "channels": channels,
        }

    # Частота кадров: при копировании потоков её не изменить — нужен фильтр.
    fps_method = (opts.get("fps_method")
                  if opts.get("fps_method") in FPS_METHODS else FPS_METHOD_DEFAULT)
    target_fps = parse_fps(opts.get("fps"), opts.get("fps_custom"))
    source_fps = float(info["fps"] or 0.0)
    fps_change = fps_changed(source_fps, target_fps)
    if fps_change and scan != "progressive":
        raise RuntimeError(
            "Смена частоты кадров работает только с прогрессивной развёрткой. "
            "Выберите «Прогрессивная».")
    fps_step = (frame_rate_filter(source_fps or 25.0, target_fps, fps_method)
                if fps_change else "")
    fps_mode = (fps_description(float(source_fps or 25.0), target_fps, fps_method)
                if fps_change else "")

    plan = None
    if manual:
        kbps = max(MIN_VIDEO_KBPS, min(MAX_VIDEO_KBPS, manual))
    elif target_mb:
        plan = plan_target(out_duration, target_mb, info["bitrate"])
        kbps = plan["video_kbps"]
    else:
        plan = plan_target(out_duration, max(info["size"] / 1024 / 1024, 1.0),
                           info["bitrate"])
        kbps = plan["video_kbps"]

    suffix = _suffix(src, preset, container, height, info["height"], kbps)
    dst = unique_output(src.with_name(src.stem + suffix + "." + container))
    job_control.track_output(dst)
    audio_supported = container in ("mp4", "mov", "mkv", "avi")
    static_mask = bool(opts.get("static_mask")) and bool(opts.get("mask_polygon"))
    dynamic_mask = bool(opts.get("dynamic_mask")) or static_mask
    mask_mode = opts.get("mask_mode") or MASK_BACKGROUND
    if mask_mode not in MASK_MODES:
        mask_mode = MASK_BACKGROUND
    mask_effort = opts.get("mask_effort") or MASK_EFFORT_NORMAL
    if mask_effort not in MASK_EFFORTS:
        mask_effort = MASK_EFFORT_NORMAL
    person_grade = (opts.get("person_grade")
                    if isinstance(opts.get("person_grade"), dict) else None)
    if person_grade and not color_grade.has_grading(
            person_grade.get("enhance"), person_grade.get("wb_gains"),
            person_grade.get("studio")):
        person_grade = None
    if person_grade and cuts:
        raise RuntimeError(
            "Локальная коррекция по эталону пока не поддерживает обрезку "
            "фрагментов. Уберите вырезку или выключите локальную коррекцию.")
    if person_grade and dynamic_mask:
        raise RuntimeError(
            "Локальная коррекция по эталону пока несовместима с динамической "
            "или статической маской фона. Выключите одну из функций.")
    if person_grade and scan != "progressive":
        raise RuntimeError(
            "Локальная коррекция по эталону пока работает только с "
            "прогрессивной развёрткой. Выберите «Прогрессивная».")
    # копировать нельзя, если выбрано другое разрешение (высота — как на
    # экране: повёрнутое видео с телефона ffmpeg кодирует уже повёрнутым).
    # Масштаб теперь работает в обе стороны, включая 2K/4K-апскейл.
    needs_scale = bool(_scale_filter(height, _display_height(info)))
    copy_ok = (not has_enhance and not person_grade and not dynamic_mask
               and not manual and not cuts
               and not fps_change
               and info["vcodec"] in MP4_SAFE_V
               and info["acodec"] in MP4_SAFE_A and audio_supported
               and (preset == "mp4" or bool(target_mb and
                                            info["size"] <= target_mb * 1024 * 1024 * 0.97)))
    can_copy = copy_ok and not needs_scale
    # 3.24.5 скопировал бы этот файл, а теперь он кодируется ради смены
    # разрешения: берём те же дорожки, что взяло бы копирование
    copy_streams = copy_ok and needs_scale

    # 1. Копия потоков: монтаж или файл уже укладывается в цель
    if can_copy:
        audio = (["-c:a", "copy"] if info["acodec"] == "aac"
                 else ["-c:a", "aac", "-b:a", "256k"])
        log("  копирую видео и звук без перекодирования…" if info["acodec"] == "aac"
            else "  копирую видео без перекодирования, звук — в AAC…")
        stage(STAGES[1])
        _run_with_progress(["-i", str(src), "-map", "0:v:0?", "-map", f"0:a:{ai}?",
                            "-c:v", "copy", *audio, *subtitle_args, "-movflags", "+faststart", str(dst)],
                           duration, report, 100.0)
        report(100.0)
        return {"source": src, "result": dst, "size": dst.stat().st_size,
                "duration": duration, "mode": "copy",
                "bitrate": int(dst.stat().st_size * 8 / duration / 1000)}

    if scan != "progressive" and container == "webm":
        raise RuntimeError(
            "WebM не поддерживает чересстрочную развёртку — "
            "выберите прогрессивную.")

    if scan != "progressive" and encoder == "nvenc":
        log("  NVENC не умеет чересстрочную развёртку — кодирую CPU (x264)")
        encoder = "cpu"

    # 2. Кодирование
    # файл кодируется ради смены разрешения — масштаб от той же высоты на
    # экране, по которой это решено; прочие кодирования — как в 3.24.5
    scale = _scale_filter(height, _display_height(info) if copy_streams else info["height"])
    scan_step = scan_filter(info, scan)
    filters = build_filters(",".join(x for x in (scan_step, scale) if x), params, chroma,
                            wb_gains, studio)
    plain_filters = ",".join(x for x in (filters, fps_step) if x)
    if fps_change:
        source_text = (fps_text(source_fps) if source_fps > 0
                       else "неизвестна")
        log(f"  частота кадров: {source_text} → {fps_text(target_fps)} к/с "
            f"({fps_mode})")
    if cuts:
        if len(cuts) == 1:
            log(f"  вырезка {cuts[0][0]:.2f}–{cuts[0][1]:.2f} с, "
                f"останется {out_duration:.2f} с")
        else:
            log(f"  вырезка: {len(cuts)} участков, останется {out_duration:.2f} с")
        return _process_segmented(
            src, dst, info, out_duration, kbps, encoder, container,
            height, params, chroma,
            opts.get("mask_polygon") or None, static_mask, target_mb,
            log=log, report=report, stage=stage,
            fill_color=opts.get("fill_color"),
            feather=max(0.0, float(opts.get("mask_feather", 7) or 0)),
            border=int(opts.get("mask_border", 0) or 0),
            mask_mode=mask_mode, mask_effort=mask_effort, scan=scan,
            chunks=chunks, audio_ranges=chunks, masked=dynamic_mask,
            wb_gains=wb_gains, studio=studio, passes=passes, fps_step=fps_step)
    if dynamic_mask and opts.get("pipeline") and duration > SEGMENT_SECONDS * 1.4:
        log("  длинное видео — запускаю конвейер по кускам…")
        return _process_segmented(src, dst, info, duration, kbps, encoder, container,
                                  height, params, chroma,
                                  opts.get("mask_polygon") or None, static_mask,
                                  target_mb, log=log, report=report, stage=stage,
                                  fill_color=opts.get("fill_color"),
                                  feather=max(0.0, float(opts.get("mask_feather", 7) or 0)),
                                  border=int(opts.get("mask_border", 0) or 0),
                                  mask_mode=mask_mode, mask_effort=mask_effort,
                                  scan=scan, wb_gains=wb_gains, studio=studio,
                                  passes=passes, fps_step=fps_step)
    mask_report = report
    background_report = report
    if dynamic_mask:
        need_model = (not static_mask
                      and mask_mode in (MASK_BACKGROUND, MASK_MEDIAPIPE))
        if need_model:
            def background_report(value: float) -> None:
                report(10.0 * float(value) / 100.0)

            mask_lo, mask_hi = 10.0, 50.0
        else:
            mask_lo, mask_hi = 0.0, 50.0

        def mask_report(value: float) -> None:
            report(mask_lo + (mask_hi - mask_lo) * float(value) / 100.0)

    mask_raw = None
    fill_png = None
    mask_h = 0
    job_control.checkpoint()
    if dynamic_mask:
        mask_h = max(2, round(MASK_WIDTH * info["height"] / max(info["width"], 1) / 2) * 2)
        stem = f"krasivo-mask-{abs(hash(str(src))) % 100000}"
        mask_raw = Path(tempfile.gettempdir()) / f"{stem}.raw"
        fill_png = Path(tempfile.gettempdir()) / f"{stem}-fill.png"
        # динамическая маска считается сама, контур нужен только статической
        polygon = (opts.get("mask_polygon") or None) if static_mask else None
        stage(STAGES[1])
        feather = max(0.0, float(opts.get("mask_feather", 7) or 0))
        border = int(round(int(opts.get("mask_border", 0) or 0) / 100.0 * 20))
        deint = deinterlace_filter(info) if scan == "progressive" else ""
        if static_mask:
            log("  статическая маска по контуру…")
            ok = _build_static_mask(polygon, mask_h,
                                    max(1, int(round(duration * (info["fps"] or 25.0)))),
                                    mask_raw, border=border)
            mask_report(100.0)
        elif mask_mode == MASK_MEDIAPIPE:
            log("  считаю нейросетевую маску MediaPipe…")
            model = background_model(src, mask_h, log=log, report=background_report)
            if model is None:
                log("    модель фона не получилась — края не чищу")
            ok = _build_mask_mediapipe(src, info["fps"] or 25.0, duration,
                                       mask_raw, mask_h, border=border, log=log,
                                       report=mask_report, model=model,
                                       thorough=(mask_effort == MASK_EFFORT_THOROUGH),
                                       deinterlace=deint)
        elif mask_mode in (MASK_RVM, MASK_RVM_RESNET):
            title = "RVM ResNet50" if mask_mode == MASK_RVM_RESNET else "RVM"
            log(f"  считаю нейросетевую маску {title} (медленно, последовательно)…")
            variant = "resnet50" if mask_mode == MASK_RVM_RESNET else "mobilenetv3"
            ok = _build_mask_rvm(src, info["fps"] or 25.0, duration,
                                 mask_raw, mask_h, border=border, log=log,
                                 report=mask_report, deinterlace=deint,
                                 variant=variant)
        elif mask_mode == MASK_HEURISTIC:
            log("  считаю динамическую маску по зелёному…")
            ok = _build_mask_parallel(src, "",
                                      info["fps"] or 25.0, duration, mask_raw, mask_h,
                                      polygon=polygon, log=log, report=mask_report,
                                      border=border, model=None, deinterlace=deint)
        else:
            log("  фон ролика: что стоит на месте всё время…")
            model = background_model(src, mask_h, log=log, report=background_report)
            if model is None:
                log("    модель фона не получилась — работаю по зелёному")
            log("  считаю динамическую маску по кадрам…")
            ok = _build_mask_parallel(src, "",
                                      info["fps"] or 25.0, duration, mask_raw, mask_h,
                                      polygon=polygon, log=log, report=mask_report,
                                      border=border, model=model, deinterlace=deint)
        target_w, target_h = _dims(info, height)
        mask_built = bool(ok)
        if ok and not _build_fill_image(src, build_filters("", params, chroma, wb_gains, studio), fill_png,
                                        size=(target_w, target_h),
                                        color=opts.get("fill_color"),
                                        flat=True):
            ok = False
        if not ok:
            # маску заказали — молча выдавать результат без неё нельзя.
            # Удаляется только то, что этот запуск успел построить: маска — если
            # сборщик сообщил успех (сбой заливки), заливка не пишется при сбое вовсе.
            if mask_built and mask_raw is not None:
                mask_raw.unlink(missing_ok=True)
            raise RuntimeError("маску или заливку построить не удалось")
    person_mask_path = None
    person_mask_span = 22.0
    render_w, render_h = _render_dims(info, height)
    try:
        if person_grade:
            import color_person as cperson

            mask_h = max(16, round(PERSON_MASK_WIDTH * render_h
                                   / max(render_w, 1) / 2) * 2)
            fd, name = tempfile.mkstemp(prefix="krasivo-person-", suffix=".mkv")
            os.close(fd)
            person_mask_path = Path(name)
            stage(STAGES[1])
            log("  считаю маску человека RVM по кадрам "
                "(локальная коррекция идёт дольше)…")

            def person_mask_report(value: float) -> None:
                report(person_mask_span * max(0.0, min(100.0, float(value))) / 100.0)

            cperson.build_person_track(
                src, person_mask_path, PERSON_MASK_WIDTH, mask_h,
                info["fps"] or 25.0, duration, _ffmpeg(), log=log,
                progress=person_mask_report, cancel=job_control.is_stopped)
            job_control.checkpoint()
            report(person_mask_span)
        encode_start = (person_mask_span if person_grade
                        else 50.0 if dynamic_mask else 0.0)
        encode_span = (100.0 - encode_start) / passes
        for attempt in range(1, passes + 1):
            job_control.checkpoint()
            # kbps уже пересчитан после прошлого прохода (с запасом 0.95)
            current = kbps
            pass_base = encode_start + (attempt - 1) * encode_span
            pass_label = encoding_stage(passes, attempt)
            stage(pass_label)

            def pass_report(value: float, base: float = pass_base,
                            span: float = encode_span) -> None:
                report(base + span * float(value) / 100.0)

            if person_grade and person_mask_path is not None:
                w, h = _render_dims(info, height)
                fps = info["fps"] or 25.0
                chain = ",".join(x for x in (scan_step, scale) if x)
                background_color = build_filters(
                    "", params, chroma, wb_gains, studio)
                p_params = person_grade.get("enhance") or {}
                p_color = build_filters(
                    "", p_params, False, person_grade.get("wb_gains"),
                    person_grade.get("studio"))
                prefix = f"{chain}," if chain else ""
                bg_part = (f"{background_color},format=gbrp"
                           if background_color else "format=gbrp")
                p_part = f"{p_color},format=gbrp" if p_color else "format=gbrp"
                # maskedmerge работает корректно только с одинаковым форматом
                # всех трёх входов. После выхода возвращаем обычный RGB:
                # иначе итоговый кадр может получиться серым.
                merge_tail = f",{fps_step}" if fps_step else ""
                graph = (
                    f"[0:v]{prefix}format=gbrp,split=2[b][p];"
                    f"[b]{bg_part}[bg];"
                    f"[p]{p_part}[pp];"
                    f"[1:v]format=gray,scale={w}:{h}:flags=bilinear,"
                    f"format=gbrp[m];"
                    f"[bg][pp][m]maskedmerge,format=rgb24{merge_tail}[v]"
                )
                args = ["-i", str(src), "-i", str(person_mask_path),
                        "-filter_complex", graph,
                        "-map", "[v]", "-map", f"0:a:{ai}?"]
                args += _encoder_args(encoder, current, container, scan)
                args += _audio_args(container)
                args += ["-t", f"{duration:.3f}"]
            elif mask_raw is not None:
                w, h = _dims(info, height)
                fps = info["fps"] or 25.0
                chain = filters or "null"
                overlay_tail = f",{fps_step}" if fps_step else ""
                mask_chain = f"scale={w}:{h}:flags=bilinear"
                if feather > 0:
                    mask_chain += f",gblur=sigma={feather * h / 1080:.2f}"
                args = ["-i", str(src),
                        "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{MASK_WIDTH}x{mask_h}",
                        "-r", f"{fps}", "-i", str(mask_raw),
                        "-loop", "1", "-framerate", f"{fps}", "-i", str(fill_png),
                        "-filter_complex",
                        f"[1:v]{mask_chain},format=gray[m];"
                        f"[2:v]format=rgba[g];"
                        f"[g][m]alphamerge[ga];[0:v]{chain}[base];"
                        f"[base][ga]overlay=0:0:format=auto:shortest=1{overlay_tail}[v]",
                        "-map", "[v]", "-map", f"0:a:{ai}?"]
                args += _encoder_args(encoder, current, container, scan)
                args += _audio_args(container)
                args += ["-t", f"{duration:.3f}"]
            else:
                args = ["-i", str(src)]
                if copy_streams:
                    # те же дорожки, что у копирования (первое видео и основной звук), а не
                    # выбор ffmpeg «по умолчанию»; прочие перекодирования — как раньше
                    args += ["-map", "0:v:0", "-map", f"0:a:{ai}?"]
                if plain_filters:
                    args += ["-vf", plain_filters]
                args += _encoder_args(encoder, current, container, scan)
                args += _audio_args(container)
            if subtitle_args:
                if "-map" not in args:
                    args += ["-map", info.get("video_map", "0:V:0?"), "-map", f"0:a:{ai}?"]
                args += subtitle_args
            if container in ("mp4", "mov"):
                args += ["-movflags", "+faststart"]
            args += ["-pix_fmt", "yuv420p", str(dst)]
            log(f"  кодирую ({'GPU' if encoder == 'nvenc' else 'CPU'}, {container.upper()}): "
                f"{current} кбит/с, {_label(height, info['height'])}, "
                f"проход {attempt} из {passes}…")
            _run_with_progress(args, duration, pass_report, 100.0,
                               on_time=opts.get("on_time"))
            report(pass_base + encode_span)
            if target_mb:
                stage(STAGES[3])
            size = dst.stat().st_size
            if (not target_mb or size <= target_mb * 1024 * 1024 * 0.98
                    or attempt >= passes):
                break
            over = size / (target_mb * 1024 * 1024)
            log(f"    вышло {size / 1024 / 1024:.0f} МБ — многовато, "
                f"запускаю проход {attempt + 1} из {passes}…")
            kbps = int(current / over * 0.95)
        report(100.0)
    finally:
        for temp in (mask_raw, fill_png, person_mask_path):
            if temp is None:
                continue
            try:
                temp.unlink()
            except OSError:
                pass
    actual = int(dst.stat().st_size * 8 / duration / 1000)
    # «свой размер» и конвертация: в имени — фактический битрейт, а не заданный
    if preset in ("convert", "custom") and src.suffix.lower().lstrip(".") == container:
        better = src.with_name(f"{src.stem} ({_label(height, info['height'])} {actual}к)."
                               f"{container}")
        if better != dst:
            better = unique_output(better)
            if better != dst:
                dst.rename(better)
                job_control.track_output(better)
                dst = better
    return {"source": src, "result": dst, "size": dst.stat().st_size,
            "duration": duration, "mode": "encode",
            "bitrate": actual,
            "expected_mb": plan["expected_mb"] if plan else None}


def process(src: Path, opts: dict, log=print, on_progress=None, on_stage=None) -> dict:
    """Обработка видео с общей остановкой и уборкой после ошибки."""
    try:
        result = _process_impl(src, opts, log=log, on_progress=on_progress,
                               on_stage=on_stage)
    except BaseException:
        job_control.cleanup_outputs()
        if job_control.is_stopped():
            raise job_control.Cancelled("остановлено пользователем")
        raise
    job_control.forget_outputs()
    return result


def _encode_segment(src: Path, dst: Path, start: float, length: float, w: int, h: int,
                    mask_path: Path, mask_h: int, fill: Path, fps: float,
                    encoder: str, kbps: int, container: str, chain: str = "",
                    feather: float = 7.0, scan: str = "progressive",
                    report=None, fps_step: str = "") -> None:
    """Кодирует один кусок с маской (без звука) — звук добавим один раз в конце."""
    mask_chain = f"scale={w}:{h}:flags=bilinear"
    if feather > 0:
        mask_chain += f",gblur=sigma={feather * h / 1080:.2f}"
    overlay_tail = f",{fps_step}" if fps_step else ""
    graph = (
        f"[1:v]{mask_chain},format=gray[m];"
        f"[2:v]format=rgba[g];"
        f"[g][m]alphamerge[ga];"
        f"[0:v]{chain or 'null'}[base];"
        f"[base][ga]overlay=0:0:format=auto:shortest=1{overlay_tail}[v]"
    )
    args = ["-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src),
            "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{MASK_WIDTH}x{mask_h}",
            "-r", f"{fps}", "-i", str(mask_path),
            "-loop", "1", "-framerate", f"{fps}", "-i", str(fill),
            "-filter_complex", graph, "-map", "[v]", "-an",
            *_encoder_args(encoder, kbps, container, scan),
            "-pix_fmt", "yuv420p", "-t", f"{length:.3f}", str(dst)]
    if report is None:
        _run(args)
    else:
        _run_with_progress(args, length, report, 100.0)


def _encode_plain_segment(src: Path, dst: Path, start: float, length: float,
                          w: int, h: int, encoder: str, kbps: int, container: str,
                          chain: str = "", scan: str = "progressive",
                          report=None) -> None:
    """Кусок без маски (без звука) — для вырезки, когда маска выключена."""
    args = ["-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
    if chain:
        args += ["-vf", chain]
    args += ["-an", *_encoder_args(encoder, kbps, container, scan),
             "-pix_fmt", "yuv420p", "-t", f"{length:.3f}", str(dst)]
    if report is None:
        _run(args)
    else:
        _run_with_progress(args, length, report, 100.0)


def _concat_video(parts: list[Path], out_path: Path) -> None:
    list_file = out_path.with_suffix(".txt")
    list_file.write_text("\n".join(f"file '{part.as_posix()}'" for part in parts), "utf-8")
    _run(["-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy",
          str(out_path)])


def _mux_audio(video: Path, src: Path, dst: Path, container: str,
               ai: int = 0, subtitle_args=()) -> None:
    args = ["-y", "-i", str(video), "-i", str(src), "-map", "0:v:0", "-map", f"1:a:{ai}?",
            "-c:v", "copy"]
    args += [arg.replace("0:s:", "1:s:") for arg in subtitle_args]
    args += (["-c:a", "libopus", "-b:a", "128k"] if container == "webm"
             else ["-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k"])
    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    if not subtitle_args:
        args.append("-shortest")
    _run(args + [str(dst)])


def _mux_audio_cut(video: Path, src: Path, dst: Path, container: str,
                   chunks: list[tuple[float, float]], ai: int = 0) -> None:
    """Добавить звук только с оставшихся частей ролика (-ss/-t, как у видео)."""
    args = ["-y", "-i", str(video)]
    for start, length in chunks:
        args += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
    if len(chunks) == 1:
        args += ["-map", "0:v:0", "-map", f"1:a:{ai}", "-c:v", "copy"]
    else:
        labels = "".join(f"[{index}:a:{ai}]" for index in range(1, len(chunks) + 1))
        graph = f"{labels}concat=n={len(chunks)}:v=0:a=1[a]"
        args += ["-filter_complex", graph, "-map", "0:v:0", "-map", "[a]",
                 "-c:v", "copy"]
    args += _audio_args(container)
    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    args += ["-shortest", str(dst)]
    _run(args)


def _remux_video(video: Path, dst: Path, container: str) -> None:
    """Итог без звука: переложить готовое видео в нужный контейнер."""
    args = ["-y", "-i", str(video), "-map", "0:v:0", "-c:v", "copy"]
    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    args += [str(dst)]
    _run(args)


def selftest_mask() -> str:
    """Проверка маски в собранном exe: движущийся предмет над зелёным фоном."""
    import time as _time

    import cv2
    import numpy as np

    folder = Path(tempfile.gettempdir()) / "krasivo-selftest"
    folder.mkdir(exist_ok=True)
    clip = folder / "маска.mp4"
    raw = folder / "маска.raw"
    shot = folder / "маска-кадр.raw"
    # чёрный квадрат прыгает по кадру раз в 0,4 с: у модели фона он «движется»,
    # значит его место — человек, а не фон. (drawbox с x='40+160*t' не рисует:
    # в выражении t — это толщина рамки, а не время.)
    boxes = [(30, "0"), (150, "0.4"), (270, "0.8"), (390, "1.2"), (470, "1.6")]
    chain = ",".join(
        f"drawbox=x={x}:y=110:w=140:h=140:color=black@1:t=fill:"
        f"enable='gte(t,{at})*lt(t,{float(at) + 0.4})'" for x, at in boxes)
    _run(["-y", "-f", "lavfi", "-i", "color=c=0x22aa44:s=640x360:r=25:d=2",
          "-vf", chain,
          "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(clip)])
    cache = _bg_cache(clip, 180)
    started = _time.time()
    try:
        model = background_model(clip, 180, log=lambda _t: None)
        ok = model is not None and _build_mask_parallel(
            clip, "", 25.0, 2.0, raw, 180, workers=2, model=model,
            log=lambda _t: None)
        if not ok:
            raise RuntimeError("маска не построилась")
        data = raw.read_bytes()
        frame_bytes = MASK_WIDTH * 180
        count = len(data) // frame_bytes
        index = max(1, count // 2)
        mask = np.frombuffer(data[index * frame_bytes:(index + 1) * frame_bytes],
                             np.uint8).reshape(180, MASK_WIDTH)
        _run(["-ss", f"{index / 25.0:.3f}", "-i", str(clip), "-frames:v", "1",
              "-vf", f"scale={MASK_WIDTH}:180", "-pix_fmt", "rgb24",
              "-f", "rawvideo", "-y", str(shot)])
        frame = np.frombuffer(shot.read_bytes(), np.uint8).reshape(180, MASK_WIDTH, 3)
        dark = frame.max(axis=2) < 80            # чёрный квадрат
        if not dark.any():
            raise RuntimeError("тестовый квадрат не нашёлся в кадре")
        ys, xs = np.nonzero(dark)
        kept = int(mask[ys[len(ys) // 2], xs[len(xs) // 2]])
        filled = int(mask[10, 10])
    finally:
        clip.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)
        shot.unlink(missing_ok=True)
        cache.unlink(missing_ok=True)
    elapsed = _time.time() - started
    if filled < 200:
        raise RuntimeError(f"маска не заливает фон (угол {filled})")
    if kept > 40:
        raise RuntimeError(f"маска заливает движущийся предмет ({kept})")
    return f"маска: {count} кадров за {elapsed:.1f} с, фон залит, предмет цел — OK"


def selftest_resolution() -> str:
    """Проверка новых пресетов 2K/4K и масштабирования в обе стороны."""
    try:
        assert RESOLUTIONS["2160p (4K UHD)"] == 2160
        assert RESOLUTIONS["1440p (2K QHD)"] == 1440
        assert _scale_filter(2160, 720) == "scale=-2:2160:flags=lanczos"
        assert _scale_filter(720, 2160) == "scale=-2:720:flags=lanczos"
        assert _dims({"width": 1280, "height": 720}, 1440) == (2560, 1440)
        assert _dims({"width": 1280, "height": 720}, 2160) == (3840, 2160)
        return "разрешения: 1440p (2K QHD), 2160p (4K UHD), Lanczos вверх/вниз — ок"
    except Exception as exc:                           # noqa: BLE001
        return f"разрешения: ОШИБКА ({exc})"


def selftest_cut() -> str:
    """Проверка двух вырезов в собранном exe: 4-секундный ролик → 3 секунды."""
    folder = Path(tempfile.mkdtemp(prefix="krasivo-cut-selftest-"))
    clip = folder / "вырез.mp4"
    try:
        _run(["-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=4",
              "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
              "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "96k", "-shortest", str(clip)])
        opts = {
            "preset": "mp4", "target_mb": None,
            "encoder": "CPU (x264) — качественнее",
            "resolution": "Как в исходнике", "scan": SCANS[0], "format": "MP4",
            "bitrate_kbps": None, "enhance_params": {}, "chroma": False,
            "dynamic_mask": False, "static_mask": False,
            "mask_mode": MASK_BACKGROUND, "mask_effort": MASK_EFFORT_NORMAL,
            "mask_polygon": None, "fill_color": None, "mask_feather": 0.0,
            "mask_border": 0, "audio_format": AUDIO_DEFAULT_FORMAT,
            "audio_bitrate": AUDIO_DEFAULT_BITRATE, "audio_rate": AUDIO_DEFAULT_RATE,
            "audio_channels": AUDIO_DEFAULT_CHANNELS,
            "cuts": [(1.0, 1.5), (2.5, 3.0)],
        }
        result = process(clip, opts, log=lambda _text: None)
        info = probe_video(result["result"])
        if abs(info["duration"] - 3.0) > 0.3:
            raise RuntimeError(f"ожидалось 3 с, вышло {info['duration']:.2f} с")
        if not info["acodec"]:
            raise RuntimeError("звук после вырезки пропал")
        return (f"вырез: 2 участка, 4.0 → {info['duration']:.2f} с, "
                f"звук {info['acodec']} — OK")
    finally:
        for path in folder.glob("*"):
            try:
                path.unlink()
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass


def selftest_fps() -> str:
    """Проверка частоты кадров в собранном exe: 25 → 30 повторами и интерполяцией."""
    folder = Path(tempfile.mkdtemp(prefix="krasivo-fps-selftest-"))
    try:
        clip = folder / "fps.mp4"
        _run(["-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2",
              "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
              str(clip)])
        for method in (FPS_METHOD_DUP, FPS_METHOD_INTERP):
            dst = folder / f"{method}.mp4"
            _run(["-y", "-i", str(clip), "-an", "-vf",
                  frame_rate_filter(25.0, 30.0, method),
                  "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                  str(dst)])
            info = probe_video(dst)
            if abs(info["fps"] - 30.0) > 0.05:
                raise RuntimeError(
                    f"{method}: частота {info['fps']}, ожидалось 30")
            if abs(info["duration"] - 2.0) > 0.25:
                raise RuntimeError(
                    f"{method}: длительность {info['duration']:.2f} с, ожидалось 2 с")
        return "частота кадров: 25 → 30 к/с повторами и интерполяцией — ок"
    finally:
        for path in folder.glob("*"):
            try:
                path.unlink()
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass
