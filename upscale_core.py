"""Локальное улучшение видео моделями Topaz без облака.

Обычные 16 моделей идут через штатный фильтр tvai_up установленного ffmpeg
Topaz. Отдельная тяжёлая Starlight Precise 2.6 идёт через локальный
neuroserver: он пишет PNG-кадры, а встроенный ffmpeg собирает из них H.264.
Обе ветки понимают общую цветокоррекцию из color_grade.py. Видео не покидает
компьютер; готовый файл получает звук исходника без перекодирования, а
оригинал никогда не изменяется.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import color_grade as cgrade

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_MODEL_KEY = "iris_medium"
OUTPUT_SUFFIX = "_улучшено"
STARLIGHT_MODEL_KEY = "starlight_precise26"


@dataclass(frozen=True)
class Model:
    key: str
    model_id: str
    scale: int
    name: str
    title_ru: str
    title_en: str
    hint_ru: str
    hint_en: str
    extra: str = ""
    backend: str = "tvai"
    very_slow: bool = False
    preview_seconds: float = 5.0


# Список — только модели, реально запущенные локально на этой машине.
# scale — родное увеличение tvai_up. Для 1080p при scale=4 кадр сначала
# уменьшается до 480x270 (как в Topaz Preview/Export), затем восстанавливается
# до 1920x1080. Для scale=2 исходные 960x540; Nyx работает в родном 1x.
MODELS: tuple[Model, ...] = (
    Model("iris_medium", "iris-2", 4, "Iris Medium",
          "Iris Medium — рекомендуется",
          "Iris Medium — recommended",
          "Лучший баланс для лица и речи: глаза, очки, волосы и кожа становятся заметно чётче, без сильной переработки.",
          "Best balance for faces and speech: eyes, glasses, hair and skin are noticeably clearer without heavy processing."),
    Model("iris_low", "iris-3", 4, "Iris Low",
          "Iris Low — сильнее для плохого исходника",
          "Iris Low — stronger for poor footage",
          "Для сильно сжатого или старого видео. Может переусердствовать с мелкими деталями.",
          "For heavily compressed or old footage. Can over-process fine detail."),
    Model("proteus_auto", "prob-4", 4, "Proteus Auto",
          "Proteus Auto — быстро и универсально",
          "Proteus Auto — fast all-rounder",
          "Общее повышение резкости и чистоты кадра. Мягче Iris; хороший быстрый вариант для первой пробы.",
          "General sharpening and cleanup. Softer than Iris; a good fast first try.",
          ":preblur=0:noise=-0.22:details=-0.29:halo=0:blur=0.32:compression=0.45:estimate=8"),
    Model("proteus_natural", "pnat-1", 2, "Proteus Natural",
          "Proteus Natural — мягче и естественнее",
          "Proteus Natural — softer and more natural",
          "Бережный вариант Proteus с меньшей резкостью. Для крупных планов, где важна естественная кожа.",
          "A gentler Proteus with less sharpening. For close-ups where natural skin matters."),
    Model("nyx", "nyx-3", 1, "Nyx",
          "Nyx — шумоподавление",
          "Nyx — denoise",
          "Убирает шум и зерно, сохраняя детали. Почти не добавляет резкости; заметно медленнее Iris.",
          "Removes noise and grain while preserving detail. Adds little sharpness; noticeably slower than Iris."),
    Model("nyx_fast", "nxf-1", 1, "Nyx Fast",
          "Nyx Fast — быстрое шумоподавление",
          "Nyx Fast — faster denoise",
          "Более быстрый Nyx для очистки шумного исходника. Резкость лица не усиливает.",
          "A faster Nyx for cleaning noisy footage. Does not sharpen faces."),
    Model("nyx_xl", "nxl-1", 1, "Nyx XL",
          "Nyx XL — максимальное шумоподавление",
          "Nyx XL — strongest denoise",
          "Максимальная очистка от шума. Самый медленный из вариантов Nyx.",
          "Maximum noise reduction. The slowest Nyx variant."),
    Model("rhea", "rhea-1", 4, "Rhea",
          "Rhea — мелкие детали",
          "Rhea — fine detail",
          "Раскрывает мелкие детали фактуры и предметов. Может быть медленнее Iris; лица пробуй отдельно.",
          "Brings out fine textures and small details. May be slower than Iris; check faces separately."),
    Model("artemis_hq", "ahq-12", 4, "Artemis HQ",
          "Artemis HQ — для качественного исходника",
          "Artemis HQ — for higher-quality sources",
          "Универсальное усиление деталей для чистого исходника. Может подчёркивать шум и сжатие.",
          "General detail enhancement for cleaner sources. Can emphasize noise and compression."),
    Model("artemis_mq", "amq-13", 4, "Artemis MQ",
          "Artemis MQ — для среднего исходника",
          "Artemis MQ — for medium-quality sources",
          "Универсальное усиление для сжатого видео среднего качества. Хорошая альтернатива Iris, если лицо и так крупное.",
          "General enhancement for medium-quality compressed video. A good alternative to Iris when faces are already large."),
    Model("artemis_lq", "alq-13", 4, "Artemis LQ",
          "Artemis LQ — для слабого исходника",
          "Artemis LQ — for low-quality sources",
          "Рассчитана на низкое качество исходника: сглаживает и восстанавливает детали сильнее.",
          "Designed for lower-quality sources: stronger smoothing and detail recovery."),
    Model("gaia_hq", "ghq-5", 4, "Gaia HQ",
          "Gaia HQ — анимация и графика",
          "Gaia HQ — animation and graphics",
          "Предназначена для аниме, мультфильмов и графики. Для обычного видео с лицом обычно не лучший выбор.",
          "Designed for anime, cartoons and graphics. Usually not the best choice for ordinary live-action faces."),
    Model("gaia_cg", "gcg-5", 4, "Gaia CG",
          "Gaia CG — компьютерная графика",
          "Gaia CG — computer-generated images",
          "Для игровых роликов, 3D-графики и искусственных изображений.",
          "For game footage, 3D graphics and synthetic imagery."),
    Model("gaia_animation", "ganim-1", 2, "Gaia Animation",
          "Gaia Animation — рисованная анимация",
          "Gaia Animation — drawn animation",
          "Для 2D-анимации с контурами и плоскими заливками. Не для обычного видео с камеры.",
          "For 2D animation with line art and flat colours. Not for ordinary camera footage."),
    Model("theia_detail", "thd-3", 4, "Theia Detail",
          "Theia Detail — аккуратная детализация",
          "Theia Detail — careful detail",
          "Добавляет детали и микрорезкость мягче, чем Iris. Обычно не перерисовывает лица так сильно.",
          "Adds detail and micro-contrast more gently than Iris. Usually does not redraw faces as strongly."),
    Model("theia_fidelity", "thf-4", 4, "Theia Fidelity",
          "Theia Fidelity — естественная детализация",
          "Theia Fidelity — natural detail",
          "Самый сдержанный вариант Theia: сохраняет характер исходника, добавляет меньше резкости.",
          "The most restrained Theia: stays close to the source look and adds less sharpening."),
    Model(STARLIGHT_MODEL_KEY, "slp-26", 1, "Starlight Precise 2.6",
          "Starlight Precise 2.6 — ОЧЕНЬ МЕДЛЕННО ⚠",
          "Starlight Precise 2.6 — VERY SLOW ⚠",
          "⚠ Максимальное качество и очень долгая работа. На этой RTX 3060 одна секунда ролика ≈ 5 минут: проба 1 с ≈ 5–6 мин, весь «Штерн» ≈ 2–3 суток. "
          "Тяжёлая отдельная модель Topaz neuroserver; обычные задачи быстрее и разумнее делать на Iris Medium. Запускай только если готов ждать.",
          "⚠ Maximum quality and extremely slow. On this RTX 3060 one second of footage takes about 5 minutes: a 1 s sample about 5–6 min, the full 13 min clip about 2–3 days. "
          "A heavy separate Topaz neuroserver model; for everyday work Iris Medium is far faster and more practical. Run only if you are ready to wait.",
          backend="starlight", very_slow=True, preview_seconds=1.0),
)
MODELS_BY_KEY = {model.key: model for model in MODELS}


def get_model(key: str) -> Model:
    return MODELS_BY_KEY.get(key, MODELS_BY_KEY[DEFAULT_MODEL_KEY])


def model_title(model: Model, lang: str = "ru") -> str:
    return model.title_en if lang == "en" else model.title_ru


def model_hint(model: Model, lang: str = "ru") -> str:
    return model.hint_en if lang == "en" else model.hint_ru


def _program_data() -> Path:
    return Path(os.environ.get("ProgramData") or r"C:\ProgramData")


def _program_files() -> Path:
    return Path(os.environ.get("ProgramFiles") or r"C:\Program Files")


def topaz_install(*, validate=False) -> tuple[Path, Path] | None:
    """Вернуть (ffmpeg.exe Topaz, папка моделей) или None, если движок не найден."""
    ff_candidates: list[Path] = []
    custom = os.environ.get("KEYFLOWS_TOPAZ_FFMPEG")
    if custom:
        ff_candidates.append(Path(custom))
    ff_candidates.append(_program_files() / "Topaz Labs LLC" / "Topaz Video" / "ffmpeg.exe")
    for pf in ("ProgramW6432", "ProgramFiles(x86)"):
        if os.environ.get(pf):
            ff_candidates.append(Path(os.environ[pf]) / "Topaz Labs LLC" / "Topaz Video" / "ffmpeg.exe")
    model_candidates: list[Path] = []
    if os.environ.get("KEYFLOWS_TOPAZ_MODELS"):
        model_candidates.append(Path(os.environ["KEYFLOWS_TOPAZ_MODELS"]))
    model_candidates.append(_program_data() / "Topaz Labs LLC" / "Topaz Video" / "models")
    for ff in ff_candidates:
        if not ff.is_file():
            continue
        for models in model_candidates:
            if (models / "iris-2.json").is_file():
                return ff, models
        if validate:
            raise RuntimeError("Topaz Video найден, но нет каталога моделей с iris-2.json")
    if validate and custom:
        raise RuntimeError("Проверьте путь к указанному FFmpeg Topaz")
    return None


def engine_env(models_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["TVAI_MODEL_DIR"] = str(models_dir).rstrip("\\/") + "\\"
    return env


def starlight_install() -> Path | None:
    """Путь к локальному neuroserver.exe модели Starlight Precise 2.6."""
    found = topaz_install()
    if not found:
        return None
    ffmpeg, _models = found
    candidates: list[Path] = []
    custom = os.environ.get("KEYFLOWS_TOPAZ_NEUROSERVER")
    if custom:
        candidates.append(Path(custom))
    candidates.append(ffmpeg.parent / "neuroserver" / "neuroserver.exe")
    for path in candidates:
        if path.is_file():
            return path
    return None


def neuroserver_env(models_dir: Path, neuroserver: Path | None = None) -> dict[str, str]:
    """Окружение, которое просит локальный сервис Topaz neuroserver."""
    env = engine_env(models_dir)
    ns = neuroserver or starlight_install()
    install = ns.parent.parent if ns is not None else None
    if install is not None:
        env["PATH"] = str(install) + os.pathsep + str(ns.parent) + os.pathsep + env.get("PATH", "")
    env["TOPAZ_MODEL_STORE"] = str(models_dir / "models")
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def model_available(model: Model) -> bool:
    """Есть ли файлы именно этой модели (tvai или neuroserver)."""
    if model.backend == "starlight":
        return starlight_install() is not None
    found = topaz_install()
    return bool(found and (found[1] / f"{model.model_id}.json").is_file())


def tvai_filter(model: Model, width: int, color_chain: str = "") -> str:
    """Построить цепочку для исходной ширины width, сохраняя её разрешение."""
    extra = ""
    if model.scale > 1:
        pre_width = max(32, int(round(width / model.scale)))
        extra = f"format=rgb48le,scale={pre_width}:-2,"
    else:
        extra = "format=rgb48le,"
    scale_part = f":scale={model.scale}" if model.scale != 1 else ""
    chain = (extra + f"tvai_up=model={model.model_id}{scale_part}{model.extra}"
             ":device=0:vram=1:instances=1")
    return chain + ("," + color_chain if color_chain else "")


def build_command(ffmpeg: Path, src: Path, dst: Path, model: Model, width: int,
                  *, start: float | None = None, duration: float | None = None,
                  with_audio: bool = True,
                  color_params: dict | None = None, wb_gains=None,
                  studio_grade: dict | None = None) -> list[str]:
    """Команда ffmpeg: Topaz tvai_up + цветокоррекция + NVENC H.264, QP 18."""
    args: list[str] = [str(ffmpeg), "-hide_banner", "-y", "-nostats",
                       "-loglevel", "warning", "-progress", "pipe:1",
                       "-stats_period", "0.5"]
    if duration is not None:
        args += ["-t", f"{duration:.6f}"]
    if start is not None:
        args += ["-ss", f"{start:.6f}"]
    grade = cgrade.build_color_filters(color_params, wb_gains, studio_grade)
    args += ["-hwaccel", "cuda", "-hwaccel_output_format", "nv12", "-i", str(src),
             "-sws_flags", "spline+accurate_rnd+full_chroma_int",
             "-filter_complex",
             "[0:v:0]" + tvai_filter(model, width, grade) + "[vout]",
             "-map", "[vout]", "-map", "0:a:0?", "-map_metadata", "0",
             "-c:v", "h264_nvenc", "-pix_fmt", "yuv420p", "-profile:v", "high",
             "-g", "30", "-preset", "p7", "-tune", "hq", "-rc", "constqp",
             "-qp", "18", "-rc-lookahead", "20", "-spatial_aq", "1",
             "-aq-strength", "15", "-b:v", "0", "-bf", "0"]
    args += ["-c:a", "copy"] if with_audio else ["-an"]
    args += ["-movflags", "+faststart", str(dst)]
    return args


def output_path_for(src: Path, fragment: bool = False) -> Path:
    """Уникальное имя рядом с исходником; существующие файлы не трогаем."""
    suffix = OUTPUT_SUFFIX + ("_фрагмент" if fragment else "")
    dst = src.with_name(src.stem + suffix + ".mp4")
    number = 2
    while dst.exists():
        dst = src.with_name(f"{src.stem}{suffix} ({number}).mp4")
        number += 1
    return dst


def preview_temp_path() -> Path:
    fd, name = tempfile.mkstemp(prefix="krasivo-enhancer-", suffix=".mp4")
    os.close(fd)
    return Path(name)


def build_starlight_command(neuroserver: Path, src: Path, frame_pattern: str,
                            model: Model, width: int, height: int,
                            start_frame: int, total_frames: int) -> list[str]:
    """Запуск отдельного локального сервиса Topaz для Starlight Precise 2.6."""
    end_frame = start_frame + max(1, total_frames) - 1
    filters = json.dumps([{"model": model.model_id, "softness": 1}], separators=(",", ":"))
    return [str(neuroserver), "--once", "--input-path", str(src),
            "--output-path", str(frame_pattern), "--output-codec", "png",
            "--start-frame-idx", str(start_frame), "--end-frame-idx", str(end_frame),
            "--max-gpu-mem", "12", "--filters", filters,
            "--output-width", str(width), "--output-height", str(height),
            "--upscale-factor", "1"]


def build_starlight_encode_command(ffmpeg: Path, frame_pattern: str, dst: Path,
                                   fps: float, total_frames: int, *,
                                   src: Path | None = None, start: float = 0.0,
                                   with_audio: bool = False,
                                   color_params: dict | None = None,
                                   wb_gains=None,
                                   studio_grade: dict | None = None) -> list[str]:
    """Сборка готового H.264 из PNG-кадров Starlight (+ звук исходника)."""
    args = [str(ffmpeg), "-hide_banner", "-y", "-nostats",
            "-loglevel", "warning", "-framerate", f"{fps:.6f}",
            "-start_number", "1", "-i", str(frame_pattern)]
    if with_audio and src is not None:
        args += ["-ss", f"{max(0.0, float(start)):.6f}",
                 "-t", f"{total_frames / fps:.6f}", "-i", str(src)]
    grade = cgrade.build_color_filters(color_params, wb_gains, studio_grade)
    if grade:
        args += ["-vf", grade]
    args += ["-map", "0:v:0"]
    if with_audio and src is not None:
        args += ["-map", "1:a:0?", "-map_metadata", "1"]
    args += ["-frames:v", str(total_frames),
             "-c:v", "h264_nvenc", "-pix_fmt", "yuv420p", "-profile:v", "high",
             "-g", "30", "-preset", "p7", "-tune", "hq", "-rc", "constqp",
             "-qp", "18", "-rc-lookahead", "20", "-spatial_aq", "1",
             "-aq-strength", "15", "-b:v", "0", "-bf", "0"]
    if with_audio and src is not None:
        args += ["-c:a", "copy"]
    else:
        args += ["-an"]
    args += ["-t", f"{total_frames / fps:.6f}", "-movflags", "+faststart", str(dst)]
    return args


class StarlightJob:
    """Двухфазная задача Starlight: neuroserver → PNG-кадры → ffmpeg H.264.

    Интерфейс совпадает с RenderJob: start/progress/wait/cancel/error_tail/close.
    Тяжёлый neuroserver пишет кадры во временную папку; после сборки MP4 или
    отмены она удаляется. Это не облако: всё считается на локальной видеокарте.
    """

    def __init__(self, ffmpeg: Path, neuroserver: Path, models_dir: Path, src: Path,
                 dst: Path, model: Model, width: int, height: int, fps: float,
                 start_frame: int, total_frames: int, *, with_audio: bool,
                 color_params: dict | None = None, wb_gains=None,
                 studio_grade: dict | None = None,
                 work_root: Path | None = None) -> None:
        self.ffmpeg = ffmpeg
        self.neuroserver = neuroserver
        self.src = src
        self.dst = dst
        self.fps = float(fps) or 25.0
        self.total_frames = max(1, int(total_frames))
        self.start_frame = max(0, int(start_frame))
        self.color_params = dict(color_params or {})
        self.wb_gains = tuple(wb_gains) if wb_gains else None
        self.studio_grade = copy.deepcopy(studio_grade) if studio_grade else None
        self.with_audio = with_audio
        self.cancel_event = threading.Event()
        self.save_requested = False
        self.completed = self.total_frames
        self.saved_partial = False
        self.env = neuroserver_env(models_dir, neuroserver)
        parent = str(work_root) if work_root is not None else None
        self.work_dir = Path(tempfile.mkdtemp(prefix="krasivo-starlight-", dir=parent))
        self.frames_dir = self.work_dir / "frames"
        self.frames_dir.mkdir(exist_ok=True)
        self.frame_pattern = str(self.frames_dir / "%06d.png")
        self.command = build_starlight_command(
            neuroserver, src, self.frame_pattern, model, width, height,
            start_frame, self.total_frames)
        self.encode_command = build_starlight_encode_command(
            ffmpeg, self.frame_pattern, dst, self.fps, self.total_frames,
            src=src, start=start_frame / self.fps, with_audio=with_audio,
            color_params=color_params, wb_gains=wb_gains,
            studio_grade=studio_grade)
        self.proc: subprocess.Popen | None = None
        self._encoder: subprocess.Popen | None = None
        self._err = tempfile.TemporaryFile()
        self._tail: deque[str] = deque(maxlen=14)
        self._encoder_err: str = ""
        self._final_rc: int | None = None
        self._started = 0.0

    def start(self) -> None:
        self._started = time.monotonic()
        self.proc = subprocess.Popen(
            self.command, cwd=str(self.neuroserver.parent),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=self.env, creationflags=CREATE_NO_WINDOW)

    def progress(self):
        """События прогресса: кадры neuroserver, затем короткая сборка MP4."""
        if self.proc is None or self.proc.stdout is None:
            return
        last = None
        while True:
            raw = self.proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            if len(self._tail) == self._tail.maxlen:
                self._tail.popleft()
            self._tail.append(line)
            match = re.search(r"\{.*\}", line)
            if not match:
                continue
            try:
                data = json.loads(match.group(0))
                if isinstance(data, dict) and isinstance(data.get("message"), dict):
                    data = data["message"]
            except (ValueError, TypeError):
                continue
            if not isinstance(data, dict) or data.get("status") != "RUNNING":
                continue
            if "frame" not in data or "progress" not in data:
                continue
            try:
                frame = max(0, int(data["frame"]))
                percent = max(0.0, min(99.5, float(data["progress"])))
            except (TypeError, ValueError):
                continue
            state = (frame, round(percent, 2))
            if state == last:
                continue
            last = state
            elapsed = max(0.001, time.monotonic() - self._started)
            # «Кадр» neuroserver показывает не все промежуточные стадии, а
            # процент растёт постепенно. Для оценки темпа берём процент от
            # общего числа кадров за прошедшее время — так ETA не растёт от
            # того, что счётчик кадров на время остановился на модели.
            speed = (max(0.0, percent) / 100.0 * self.total_frames / elapsed
                     if percent > 0 else 0.0)
            yield {"frame": frame, "fps": speed, "_percent": percent}
        self._final_rc = self.proc.wait()
        if self.cancel_event.is_set() and not self.save_requested:
            self._final_rc = 1
            return
        stopped_for_save = self.cancel_event.is_set() and self.save_requested
        if self._final_rc != 0 and not stopped_for_save:
            return
        available = 0
        for i in range(1, self.total_frames + 1):
            path = self.frames_dir / f"{i:06d}.png"
            try:
                with open(path, "rb") as handle:
                    handle.seek(-8, 2)
                    complete = handle.read(8) == b"\x49\x45\x4e\x44\xae\x42\x60\x82" and path.stat().st_size > 100
            except (OSError, ValueError):
                complete = False
            if not complete:
                break
            available = i
        if available == 0:
            self._tail.append("Starlight ещё не сохранил ни одного готового кадра — фрагмент не создан")
            self._final_rc = 1
            return
        if stopped_for_save:
            # Не даём недописанному PNG попасть в готовый фрагмент.
            for i in range(available + 1, self.total_frames + 1):
                (self.frames_dir / f"{i:06d}.png").unlink(missing_ok=True)
        elif available < self.total_frames:
            self._tail.append(f"Starlight не создал кадры: готово {available} из {self.total_frames}")
            self._final_rc = 1
            return
        self.completed = available
        self.saved_partial = bool(self.with_audio and available < self.total_frames)
        encode_available = build_starlight_encode_command(
            self.ffmpeg, self.frame_pattern, self.dst, self.fps, available,
            src=self.src, start=self.start_frame / self.fps, with_audio=self.with_audio,
            color_params=self.color_params, wb_gains=self.wb_gains,
            studio_grade=self.studio_grade)
        yield {"frame": available, "fps": 0.0, "_percent": 99.0,
               "_stage": "encode"}
        self._encoder = subprocess.Popen(
            encode_available, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=self._err, creationflags=CREATE_NO_WINDOW)
        self._final_rc = self._encoder.wait()
        if self.cancel_event.is_set() and not self.save_requested:
            self._final_rc = 1

    def wait(self) -> int:
        if self._final_rc is not None:
            return self._final_rc
        if self.proc is not None:
            return self.proc.wait()
        return -1

    @staticmethod
    def _kill(proc: subprocess.Popen | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10, creationflags=CREATE_NO_WINDOW,
                               check=False)
            else:
                proc.terminate()
        except (OSError, subprocess.SubprocessError):
            try:
                proc.terminate()
            except OSError:
                pass

    def request_stop(self, save: bool = True) -> None:
        """Остановить. save=True — собрать из уже готовых PNG сохраняемый фрагмент."""
        self.save_requested = bool(save)
        self.cancel_event.set()
        enc = self._encoder
        if save and enc is not None and enc.poll() is None:
            if enc.stdin is not None:
                try:
                    enc.stdin.write(b"q\n")
                    enc.stdin.flush()
                except (OSError, ValueError):
                    pass
            return
        self._kill(self.proc)
        if not save:
            self._kill(enc)

    def cancel(self) -> None:
        self.request_stop(save=False)

    def error_tail(self, lines: int = 5) -> str:
        try:
            self._err.flush()
            self._err.seek(0)
            self._encoder_err = self._err.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            pass
        raw_parts = self._encoder_err.splitlines() if self._encoder_err.strip() else list(self._tail)
        parts = [line.strip() for line in raw_parts
                 if line.strip() and "License" not in line and "AIE-RLM" not in line]
        return " | ".join(parts[-lines:]) if parts else "Starlight завершился с ошибкой"

    def close(self) -> None:
        try:
            if self.proc is not None and self.proc.stdout is not None:
                self.proc.stdout.close()
        except OSError:
            pass
        try:
            self._err.close()
        except OSError:
            pass
        try:
            if self._encoder is not None and self._encoder.stdin is not None:
                self._encoder.stdin.close()
        except OSError:
            pass
        shutil.rmtree(self.work_dir, ignore_errors=True)


class RenderJob:
    """Один дочерний ffmpeg с чтением прогресса из stdout и безопасной отменой."""

    def __init__(self, command: list[str], env: dict[str, str]) -> None:
        self.command = command
        self.env = env
        self.proc: subprocess.Popen | None = None
        self._err = tempfile.TemporaryFile()
        self.cancel_event = threading.Event()
        self.save_requested = False
        self._stop_guard: threading.Thread | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self._err,
                                     env=self.env, creationflags=CREATE_NO_WINDOW)

    def progress(self):
        """Отдавать словари ffmpeg -progress по завершении каждого блока."""
        if self.proc is None or self.proc.stdout is None:
            return
        block: dict[str, str] = {}
        while True:
            raw = self.proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            block[key] = value
            if key == "progress":
                yield block
                block = {}

    def wait(self) -> int:
        return self.proc.wait() if self.proc is not None else -1

    def cancel(self) -> None:
        self.cancel_event.set()
        self.save_requested = False
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def request_stop(self, save: bool = True) -> None:
        """Штатно попросить ffmpeg закрыть MP4; при save=False — жёсткая отмена."""
        if not save:
            self.cancel()
            return
        self.save_requested = True
        self.cancel_event.set()
        proc = self.proc
        if proc is not None and proc.poll() is None and proc.stdin is not None:
            try:
                proc.stdin.write(b"q\n")
                proc.stdin.flush()
            except (OSError, ValueError):
                pass

        def guard() -> None:
            # Обычно ffmpeg закрывается по 'q' меньше чем за секунду. Если
            # конвейер завис, не держим окно бесконечно.
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                if proc is None or proc.poll() is not None:
                    return
                time.sleep(0.2)
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
        if proc is not None and proc.poll() is None:
            self._stop_guard = threading.Thread(target=guard, daemon=True)
            self._stop_guard.start()

    def error_tail(self, lines: int = 5) -> str:
        try:
            self._err.flush()
            self._err.seek(0)
            text = self._err.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            return "ffmpeg завершился с ошибкой"
        parts = [line.strip() for line in text.splitlines()
                 if line.strip() and "License" not in line and "AIE-RLM" not in line]
        return " | ".join(parts[-lines:]) if parts else "ffmpeg завершился с ошибкой"

    def close(self) -> None:
        try:
            if self.proc is not None:
                if self.proc.stdout is not None:
                    self.proc.stdout.close()
                if self.proc.stdin is not None:
                    self.proc.stdin.close()
        except OSError:
            pass
        try:
            self._err.close()
        except OSError:
            pass


def _frame_at(cap, index: int, sequential: bool = False):
    """Прочитать кадр по номеру; для выходного ролика — последовательно."""
    import cv2

    if sequential:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        frame = None
        for _ in range(index + 1):
            ok, frame = cap.read()
            if not ok:
                break
        return frame
    cap.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, frame = cap.read()
    return frame if ok else None


def matching_frames(source: Path, preview: Path, start_frame: int):
    """Вернуть (оригинал, улучшенный) BGR-кадры одного и того же момента.

    Кадр из результата сравнивается с кадрами исходника около ожидаемой
    позиции (±3). Лучшее совпадение по низкочастотной яркости выбирается, чтобы
    на движущемся лице граница шторки приходилась на один и тот же кадр.
    """
    import cv2
    import numpy as np

    cap_out = cv2.VideoCapture(str(preview))
    try:
        total = int(cap_out.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total <= 0:
            total = 1
        index = max(0, min(total - 1, int(round(total * 0.4))))
        enhanced = _frame_at(cap_out, index, sequential=True)
    finally:
        cap_out.release()
    if enhanced is None:
        raise RuntimeError("не удалось прочитать пробный кадр после улучшения")

    def fingerprint(bgr):
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (480, 270), interpolation=cv2.INTER_AREA).astype(np.float32)
        return cv2.GaussianBlur(small, (0, 0), 2.0)

    ref = fingerprint(enhanced)
    ref_zero = ref - float(ref.mean())
    ref_norm = float(np.sqrt(np.sum(ref_zero * ref_zero))) or 1.0
    cap_src = cv2.VideoCapture(str(source))
    best = None
    best_score = -2.0
    try:
        for offset in (-3, -2, -1, 0, 1, 2, 3):
            frame = _frame_at(cap_src, max(0, start_frame + index + offset))
            if frame is None:
                continue
            f = fingerprint(frame)
            fz = f - float(f.mean())
            score = float(np.sum(ref_zero * fz)) / (ref_norm * (float(np.sqrt(np.sum(fz * fz))) or 1.0))
            if score > best_score:
                best_score, best = score, frame
    finally:
        cap_src.release()
    if best is None:
        raise RuntimeError("не удалось прочитать исходный кадр для сравнения")
    return best, enhanced


def selftest() -> str:
    """Быстрая проверка без запуска GPU: движок, фильтр, модели, команда."""
    found = topaz_install(validate=True)
    if not found:
        return "Topaz Video: пропущено — установка с локальными моделями не обнаружена"
    ffmpeg, models_dir = found
    tvai_models = [m for m in MODELS if m.backend == "tvai"]
    if not all((models_dir / f"{m.model_id}.json").is_file() for m in tvai_models):
        missing = [m.model_id for m in tvai_models
                   if not (models_dir / f"{m.model_id}.json").is_file()]
        return "Улучшайзер: ОШИБКА — нет файлов моделей: " + ", ".join(missing)
    neuroserver = starlight_install()
    if neuroserver is None:
        return "Улучшайзер: ОШИБКА — не найден neuroserver.exe для Starlight Precise 2.6"
    try:
        r = subprocess.run([str(ffmpeg), "-hide_banner", "-h", "filter=tvai_up"],
                           capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW)
        ok_filter = r.returncode == 0 and b"tvai_up" in r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError):
        ok_filter = False
    if not ok_filter:
        return "Улучшайзер: ОШИБКА — в ffmpeg Topaz нет фильтра tvai_up"
    cmd = build_command(ffmpeg, Path("in.mp4"), Path("out.mp4"), get_model(DEFAULT_MODEL_KEY), 1920)
    joined = " ".join(cmd)
    chained = "tvai_up=model=iris-2:scale=4:device=0:vram=1:instances=1" in joined
    audio = "-c:a copy" in joined and "+faststart" in joined
    colored = build_command(ffmpeg, Path("in.mp4"), Path("out.mp4"), get_model(DEFAULT_MODEL_KEY), 1920,
                            color_params={"temperature": 20, "brightness": 10, "shadows": 10})
    grade_ok = ("colorchannelmixer=" in " ".join(colored) and "exposure=" in " ".join(colored)
                and "curves=" in " ".join(colored))
    star = get_model(STARLIGHT_MODEL_KEY)
    star_cmd = build_starlight_command(neuroserver, Path("in.mp4"), "frame%06d.png", star,
                                       1920, 1080, 8640, 31)
    star_ok = ("slp-26" in " ".join(star_cmd) and "--end-frame-idx" in star_cmd
               and star_cmd[star_cmd.index("--end-frame-idx") + 1] == "8670")
    return (f"Улучшайзер: движок {ffmpeg.parent.name}, фильтр tvai_up на месте, "
            f"моделей в меню: {len(MODELS)} (Iris Medium по умолчанию + Starlight Precise 2.6 с предупреждением), "
            f"neuroserver: {'на месте' if neuroserver.is_file() else 'нет'}, "
            f"цветокоррекция: {'ок' if grade_ok else 'ОШИБКА'}, "
            f"команда: {'ок' if chained and audio and star_ok else 'ОШИБКА'}")
