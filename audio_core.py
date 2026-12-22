"""Ядро обработки звука для KeyFlows.

Никакого интерфейса: только разбор файла, замеры, анализ спектра и обработка.
Всё делается через ffmpeg, анализ и приглушение «паразитных» звуков — на numpy.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

import job_control

SR = 48000
STAGES = ["Замер громкости", "Стерео", "Нормализация и громкость",
          "Шумодав", "Де-эссер", "Вдохи и чмоки", "Эквалайзер",
          "Финальная нормализация", "Замер результата"]
AUDIO_EXT = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".aif", ".wma"}
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".qt", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".ts",
             ".mts", ".m2ts", ".m2t", ".mxf", ".3gp", ".wmv"}

# формат: (расширение, аргументы кодека)
FORMATS: dict[str, tuple[str, list[str]]] = {
    "wav24": (".wav", ["-c:a", "pcm_s24le"]),
    "wav16": (".wav", ["-c:a", "pcm_s16le"]),
    "flac": (".flac", ["-c:a", "flac", "-sample_fmt", "s16"]),
    "mp3": (".mp3", ["-c:a", "libmp3lame", "-b:a", "320k"]),
    "m4a": (".m4a", ["-c:a", "aac", "-b:a", "256k"]),
    "ogg": (".ogg", ["-c:a", "libvorbis", "-q:a", "6"]),
    "opus": (".opus", ["-c:a", "libopus", "-b:a", "160k"]),
    "aiff": (".aiff", ["-c:a", "pcm_s24be"]),
}


def find_ffmpeg() -> str:
    """Ищем ffmpeg: скачанный в «Кодеки…» → рядом с программой → в образце → в PATH."""
    try:
        import codecs_kr
        fresh = codecs_kr.active_ffmpeg()          # прошёл проверку при установке
    except Exception:                              # noqa: BLE001
        fresh = None
    if fresh:
        return fresh
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        packed = Path(meipass) / "ffmpeg.exe"
        if packed.exists():
            return str(packed)
    here = Path(__file__).resolve().parent
    for name in ("ffmpeg.exe", "ffmpeg"):
        for folder in (here, here / "bin"):
            cand = folder / name
            if cand.exists():
                return str(cand)
    sample = Path(r"D:\DeepSeek\Проекты\TransFormator\ffmpeg.exe")
    if sample.exists():
        return str(sample)
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise FileNotFoundError("ffmpeg не найден рядом с программой и в PATH")


FFMPEG = find_ffmpeg()


def set_ffmpeg(path: str | None = None) -> str:
    """Запомнить действующий ffmpeg (после обновления или возврата встроенного)."""
    global FFMPEG
    FFMPEG = str(path or find_ffmpeg())
    return FFMPEG


def _input_format(path: Path) -> list[str]:
    """Для .wav явно задаём демультиплексор: ffmpeg 9.0.2 может принять
    такой WAV за mpegts (ложное срабатывание пробы по звуковым данным)."""
    return ["-f", "wav"] if str(path).lower().endswith(".wav") else []

# чтобы при обработке не мигали чёрные окна консоли
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def selftest() -> tuple[bool, str]:
    """Самопроверка собранного exe: ffmpeg на месте и обработка работает."""
    lines = [f"ffmpeg: {FFMPEG}"]
    try:
        version = subprocess.run([FFMPEG, "-version"], capture_output=True)
        first = version.stdout.decode("utf-8", "replace").splitlines()
        lines.append(first[0] if first else "версия не прочитана")
        encoders = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True,
                                  creationflags=CREATE_NO_WINDOW)
        table = encoders.stdout.decode("utf-8", "replace")
        lines.append("видео: " + ("NVENC (GPU) есть" if "h264_nvenc" in table
                                  else "NVENC нет — будет x264 (CPU)"))
        try:
            import cv2

            lines.append(f"маска: OpenCV {cv2.__version__} на месте")
        except Exception as exc:                       # noqa: BLE001
            lines.append(f"маска: OpenCV НЕ загрузился ({exc})")

        folder = Path(tempfile.gettempdir()) / "krasivo-selftest"
        folder.mkdir(exist_ok=True)
        src = folder / "проверка.wav"
        samples = (0.2 * np.sin(2 * np.pi * 440 * np.arange(SR) / SR)).astype(np.float32)
        write_wav(samples, src, 1, 24)
        report = process(src, {"lufs": -16, "strength": 2, "format": "mp3",
                               "denoise": True, "eq": True, "parasites": True,
                               "stereo": True}, log=lambda _t: None)
        info = probe(report["result"])
        ok = report["result"].exists() and abs(info["duration"] - 1.0) < 0.2
        lines.append(f"результат: {report['result'].name}, {report['size']} Б, "
                     f"{info['duration']:.2f} с, {report['after_lufs']:+.1f} LUFS")
        lines.append("OK" if ok else "ОШИБКА: результат неверный")
        return ok, "\n".join(lines)
    except Exception as exc:                           # noqa: BLE001
        lines.append(f"ОШИБКА: {exc}")
        return False, "\n".join(lines)


def _run(args: list[str], data: bytes | None = None) -> bytes:
    job_control.checkpoint()
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", *args],
                       input=data, capture_output=True, creationflags=CREATE_NO_WINDOW)
    job_control.check_cancel()
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace").strip() or "ffmpeg завершился с ошибкой")
    return p.stdout


def _run_with_progress(args: list[str], total: float, report, lo: float, hi: float) -> None:
    """Запускает ffmpeg и отдаёт проценты внутри отрезка [lo, hi] по времени обработки."""
    job_control.checkpoint()
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args,
           "-progress", "pipe:1", "-stats_period", "0.1", "-nostats"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         creationflags=CREATE_NO_WINDOW)
    span = max(total, 0.1)
    try:
        for line in p.stdout:
            job_control.check_cancel()
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("out_time_ms="):
                continue
            try:
                seconds = int(text.split("=", 1)[1]) / 1_000_000
            except ValueError:
                continue
            # кодеры с задержкой (Opus) сообщают сперва отрицательное время
            report(lo + min(1.0, max(0.0, seconds) / span) * (hi - lo))
    except BaseException:
        # остановка или ошибка: дождаться конца ffmpeg, иначе Windows не даст
        # удалить его недописанный файл во временной папке
        p.kill()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise
    p.wait()
    job_control.check_cancel()
    if p.returncode != 0:
        raise RuntimeError("ffmpeg завершился с ошибкой")


def kind_of(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in AUDIO_EXT:
        return "audio"
    if ext in VIDEO_EXT:
        return "video"
    return "unknown"


def probe(path: Path) -> dict:
    """Длительность, каналы, частота, кодек — из вывода ffmpeg."""
    p = subprocess.run([FFMPEG, "-hide_banner", *_input_format(path), "-i", str(path)],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
    text = p.stderr.decode("utf-8", "replace")
    info: dict = {"duration": 0.0, "channels": 0, "sample_rate": 0, "codec": "", "bit_depth": 0,
                  "layout": ""}
    # строки — только по настоящему переводу строки: splitlines() режет ещё и по
    # U+2028 и др. внутри метаданных, и «Stream #…» из тега выглядел бы потоком
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("Duration:"):
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            info["duration"] = int(h) * 3600 + int(m) * 60 + float(s)
        # строка потока начинается с «Stream #»; тот же текст внутри метаданных
        # («comment : Stream #0:0: Audio: …») потоком не считается
        if line.lstrip().startswith("Stream #") and "Audio:" in line:
            # первая звуковая дорожка, как и раньше; обработка на этапе 2 всё
            # равно берёт ту, что выберет ffmpeg, и считает каналы по рабочему файлу
            info.update(_parse_audio_stream(line.split("Audio:", 1)[1]))
            break
    return info


_NAMED_LAYOUTS = {"mono": 1, "stereo": 2, "downmix": 2, "2.1": 3, "3.0": 3, "3.1": 4,
                  "quad": 4, "4.0": 4, "4.1": 5, "5.0": 5, "5.1": 6, "6.0": 6,
                  "hexagonal": 6, "6.1": 7, "7.0": 7, "7.1": 8, "octagonal": 8}


def _parse_audio_stream(body: str) -> dict:
    """Кодек, частота, каналы и разрядность из строки «Audio: …» вывода ffmpeg."""
    stream = {"codec": body.split(",")[0].strip(), "sample_rate": 0, "channels": 0,
              "bit_depth": 0, "layout": ""}
    for part in (x.strip() for x in body.split(",")):
        if part.endswith("Hz"):
            try:
                stream["sample_rate"] = int(part.split()[0])
            except ValueError:
                pass
        named = re.match(r"([a-z0-9.]+)(\(.*\))?$", part)
        if named and named.group(1) in _NAMED_LAYOUTS:
            stream["channels"] = _NAMED_LAYOUTS[named.group(1)]
            stream["layout"] = part
        else:
            # раскладки без имени: «1 channels (FL)», «6 channels» …
            found = re.match(r"(\d+) channels\b", part)
            if found:
                stream["channels"] = int(found.group(1))
                stream["layout"] = part
    if "24 bit" in body:
        stream["bit_depth"] = 24
    elif "16 bit" in body:
        stream["bit_depth"] = 16
    elif "s32" in body or "32 bit" in body:
        stream["bit_depth"] = 32
    return stream


def measure_lufs(path: Path, strict: bool = False) -> dict:
    """Замер громкости по EBU R128: integrated, true peak, диапазон.

    strict — для анализа: ffmpeg, завершившийся с ошибкой (в том числе убитый
    «Стопом»), — ошибка, даже если какой-то отчёт он успел напечатать. Обработка
    зовёт без strict, как в 3.24.5: её останавливает флаг, который до конца
    задания не снимается."""
    job_control.checkpoint()
    # strict: без видео (-vn) — битая обложка MP3 не должна ронять замер целого звука
    p = subprocess.run([FFMPEG, "-hide_banner", "-nostats", *_input_format(path), "-i", str(path),
                        *(["-vn"] if strict else []), "-af",
                        "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
    job_control.check_cancel()
    if strict and p.returncode != 0:
        raise RuntimeError("замер громкости не завершился")
    text = p.stderr.decode("utf-8", "replace")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        return {}
    return json.loads(text[start:end + 1])


def measure_peak(path: Path) -> float:
    """Настоящий пик по сэмплам (дБ), без пересчёта через моно-микс."""
    job_control.checkpoint()
    p = subprocess.run([FFMPEG, "-hide_banner", "-nostats", *_input_format(path), "-i", str(path),
                        "-af", "astats=metadata=1:reset=0", "-f", "null", "-"],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
    job_control.check_cancel()
    text = p.stderr.decode("utf-8", "replace")
    block = text[text.rfind("Overall"):] if "Overall" in text else text
    matches = re.findall(r"Peak level dB:\s*(-?[\d.]+|inf|-inf)", block)
    if not matches:
        return 0.0
    values = []
    for value in matches:
        if value in ("inf", "-inf"):
            values.append(-120.0 if value == "-inf" else 0.0)
        else:
            values.append(float(value))
    return max(values)


def decode(path: Path, channels: int = 1, limit: float | None = None,
           offset: float = 0.0) -> np.ndarray:
    args = [*_input_format(path), "-i", str(path)]
    if offset:
        args[:0] = ["-ss", f"{offset:.2f}"]
    if limit is not None:
        args[:0] = ["-t", f"{limit:.1f}"]
    out = _run([*args, "-ac", str(channels), "-ar", str(SR), "-f", "f32le", "-"])
    return np.frombuffer(out, dtype="<f4").astype(np.float32)


def write_wav(samples: np.ndarray, path: Path, channels: int = 1, bits: int = 24) -> None:
    codec = {16: "pcm_s16le", 24: "pcm_s24le", 32: "pcm_f32le"}.get(bits, "pcm_s24le")
    _run(["-y", "-f", "f32le", "-ar", str(SR), "-ac", str(channels), "-i", "-",
          "-c:a", codec, str(path)], data=samples.astype("<f4").tobytes())


def _frame_db(x: np.ndarray, frame: int, hop: int) -> np.ndarray:
    """Уровень (дБ) окон длиной frame с шагом hop.

    Считается через энергию блоков по hop сэмплов: окно — сумма frame/hop
    соседних блоков. Без двумерного массива индексов (на часе звука тот занимал
    гигабайты) и без накопленной суммы по всей записи (в ней тихие окна после
    громких теряли точность). Вход короче окна даёт одно значение по тому, что есть.
    """
    n = len(x)
    if n < frame:
        energy = float(np.dot(x.astype(np.float64), x.astype(np.float64))) if n else 0.0
        rms = np.sqrt(np.array([energy / frame]))
        return 20 * np.log10(np.maximum(rms, 1e-9))
    count = 1 + (n - frame) // hop
    if frame % hop:
        # общий случай (в программе не используется): окна-представления без копий
        windows = np.lib.stride_tricks.sliding_window_view(x, frame)[::hop][:count]
        energy = np.einsum("ij,ij->i", windows, windows).astype(np.float64)
    else:
        per = frame // hop
        blocks = count + per - 1
        block_energy = np.empty(blocks, np.float64)
        chunk = max(1, (1 << 20) // hop)           # ~1 млн сэмплов за раз: ~8 МБ памяти
        for first in range(0, blocks, chunk):
            last = min(blocks, first + chunk)
            seg = x[first * hop:last * hop].astype(np.float64).reshape(last - first, hop)
            block_energy[first:last] = np.einsum("ij,ij->i", seg, seg)
        energy = block_energy[:count].copy()
        for k in range(1, per):
            energy += block_energy[k:k + count]
    rms = np.sqrt(np.maximum(energy, 0.0) / frame)
    return 20 * np.log10(np.maximum(rms, 1e-9))


def _smooth(values: np.ndarray, up: float, down: float) -> np.ndarray:
    """Однополюсное сглаживание: up — быстро вверх (атака), down — медленно вниз."""
    out = np.empty_like(values)
    acc = values[0]
    for i, v in enumerate(values):
        if i % 8192 == 0:
            job_control.checkpoint()
        acc += (v - acc) * (up if v > acc else down)
        out[i] = acc
    return out


def eq_params(strength: int) -> list[tuple[str, float, float, float]]:
    """Полосы выравнивания: (тип, частота, добротность, усиление дБ)."""
    if strength >= 3:
        return [("hp", 90, 0.707, 0.0), ("peak", 250, 1.0, -2.5),
                ("peak", 3000, 1.2, 2.5), ("peak", 9000, 1.5, -1.5)]
    if strength <= 1:
        return [("hp", 70, 0.707, 0.0), ("peak", 250, 1.0, -1.0),
                ("peak", 3000, 1.2, 1.0)]
    return [("hp", 80, 0.707, 0.0), ("peak", 250, 1.0, -1.5),
            ("peak", 3000, 1.2, 1.5), ("peak", 9000, 1.5, -1.0)]


def eq_chain(strength: int) -> str:
    """Выравнивание частот для голоса: убрать гул, грязь, добавить разборчивость."""
    parts = []
    for kind, f0, q, gain in eq_params(strength):
        if kind == "hp":
            parts.append(f"highpass=f={f0:.0f}")
        else:
            parts.append(f"equalizer=f={f0:.0f}:width_type=q:width={q}:g={gain}")
    return ",".join(parts)


# ---------- графический эквалайзер (20 полос, как в Audition) ----------

EQ_BANDS = [31.5, 44, 63, 88, 125, 180, 250, 355, 500, 710,
            1000, 1400, 2000, 2800, 4000, 5600, 8000, 11300, 16000, 22000]


def graphic_eq_chain(gains: list[float]) -> str:
    """Цепочка ffmpeg по 20 полосам: крайние — полочные, середина — пиковые."""
    parts = []
    for index, (band, gain) in enumerate(zip(EQ_BANDS, gains)):
        gain = max(-15.0, min(15.0, float(gain)))
        if abs(gain) < 0.05:
            continue
        if index == 0:
            parts.append(f"lowshelf=f={band:.0f}:g={gain:.2f}")
        elif index == len(EQ_BANDS) - 1:
            parts.append(f"highshelf=f={band:.0f}:g={gain:.2f}")
        else:
            parts.append(f"equalizer=f={band:.0f}:width_type=q:width=4.3:g={gain:.2f}")
    return ",".join(parts) or "anull"


def graphic_eq_response_db(gains: list[float], freqs) -> np.ndarray:
    """Примерная АЧХ графического эквалайзера — для зелёной кривой «как будет»."""
    values = np.asarray(freqs, dtype=float)
    total = np.zeros_like(values)
    for band, gain in zip(EQ_BANDS, gains):
        gain = float(gain)
        if abs(gain) < 0.05:
            continue
        ratio = np.log2(np.maximum(values, 1e-6) / band)
        total += gain * np.exp(-(ratio ** 2) / (2 * 0.22 ** 2))
    return total


EQ_PRESETS: dict[str, list[float]] = {
    "Плоско": [0.0] * 20,
    "Речь": [0, 0, -1, -1, 0, 0, 0, 0, 1, 1, 1.5, 1.5, 1, 0.5, 0, -0.5, -1, -1, -1, 0],
    "Подкаст": [-6, -4, -2, -1, 0, 0.5, 1, 1, 1, 1.5, 1.5, 1, 0.5, 0, 0, -0.5, -1, -1.5, -2, 0],
    "Яснее": [0, 0, 0, 0, 0, 0, 0, 0.5, 1, 1.5, 2, 2.5, 2.5, 2, 1.5, 1, 0, 0, 0, 0],
    "Мягкий верх": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, -1, -2, -3, -4, -4.5, -5, -5, 0],
    "Теплее": [2, 2, 1.5, 1, 0.5, 0, 0, -0.5, -0.5, 0, 0, 0.5, 0.5, 0, -0.5, -1, -1, -1, -1, 0],
    "Телефон": [-15, -15, -12, -8, -4, 0, 2, 3, 3, 2, 1, 0, -1, -2, -3, -4, -6, -9, -12, -15],
}


def _biquad_db(b: list[float], a: list[float], freqs: np.ndarray) -> np.ndarray:
    z = np.exp(-1j * 2 * np.pi * freqs / SR)
    num = b[0] + b[1] * z + b[2] * z * z
    den = a[0] + a[1] * z + a[2] * z * z
    return 20 * np.log10(np.abs(num / den) + 1e-12)


def eq_response_db(strength: int, freqs: np.ndarray) -> np.ndarray:
    """Расчётная кривая эквалайзера по dB — для «плана» на графике."""
    total = np.zeros_like(freqs, dtype=float)
    for kind, f0, q, gain in eq_params(strength):
        w0 = 2 * np.pi * f0 / SR
        alpha = np.sin(w0) / (2 * q)
        c = np.cos(w0)
        if kind == "hp":
            b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
            a = [1 + alpha, -2 * c, 1 - alpha]
        else:
            amp = 10 ** (gain / 40)
            b = [1 + alpha * amp, -2 * c, 1 - alpha * amp]
            a = [1 + alpha / amp, -2 * c, 1 - alpha / amp]
        total += _biquad_db(b, a, freqs)
    return total


def denoise(src: Path, dst: Path, strength: int, eq: bool = True,
            total: float = 0.0, report=None, lo: float = 0.0, hi: float = 1.0) -> None:
    """Только шумодав. Де-эсс и выравнивание частот — отдельными шагами."""
    nr = {1: 6, 2: 12, 3: 20}.get(strength, 12)
    chain = f"afftdn=nr={nr}:nf=-50"
    if eq:
        chain += "," + eq_chain(strength)
    args = [*_input_format(src), "-i", str(src), "-af", chain, "-ar", str(SR),
            "-c:a", "pcm_f32le", str(dst)]
    if report is not None and total > 0:
        _run_with_progress(args, total, report, lo, hi)
    else:
        _run(["-y", *args])


def deesser(src: Path, dst: Path, amount: float = 50.0,
            total: float = 0.0, report=None, lo: float = 0.0, hi: float = 1.0) -> None:
    """Де-эссер: смягчает «с», «з», «ц», «ш», «щ», не трогая остальной спектр.

    amount — сила в процентах (0…100): 0 не трогает, 100 режет смело.
    Порог у фильтра нелинейный (до половины он молчит), поэтому
    процент переводится корнем: 50 % даёт уже слышимое смягчение.
    """
    ratio = max(0.0, min(1.0, float(amount) / 100.0))
    intensity = max(0.02, ratio ** 0.6)
    # m=1.0 у ffmpeg-де-эссера выключает обработку, поэтому держим 0.5
    chain = f"deesser=i={intensity:.3f}:m=0.5:f=0.5"
    args = [*_input_format(src), "-i", str(src), "-af", chain, "-ar", str(SR),
            "-c:a", "pcm_f32le", str(dst)]
    if report is not None and total > 0:
        _run_with_progress(args, total, report, lo, hi)
    else:
        _run(["-y", *args])


def suppress_parasites(x: np.ndarray, strength: int) -> tuple[np.ndarray, dict]:
    """Приглушает всё, что тише речи: вдохи, чмоки, шорохи. Длину не меняет."""
    gain_samples, meta = _parasite_gain(x, strength)
    return x * gain_samples, meta


def _parasite_gain(x: np.ndarray, strength: int) -> tuple[np.ndarray, dict]:
    """Коэффициент приглушения для каждого сэмпла (огибающая по x)."""
    frame, hop = 480, 240                     # 10 мс окно, 5 мс шаг
    db = _frame_db(x, frame, hop)
    speech = float(np.percentile(db, 90))
    depth_db = {1: 8.0, 2: 14.0, 3: 20.0}.get(strength, 14.0)
    below = {1: 16.0, 2: 14.0, 3: 12.0}.get(strength, 14.0)
    threshold = speech - below

    over = np.clip((threshold - db) / 6.0, 0.0, 1.0)
    gain = np.power(10.0, (-depth_db * over) / 20.0)
    gain = _smooth(gain, up=0.5, down=0.04)

    centers = np.arange(len(gain)) * hop + frame / 2
    gain_samples = np.interp(np.arange(len(x)), centers, gain).astype(np.float32)
    return gain_samples, {"speech_db": speech, "threshold_db": threshold,
                          "depth_db": depth_db}


def suppress_parasites_stereo(data: np.ndarray, strength: int):
    """То же приглушение, но для стерео: огибающая считается по сумме каналов.

    Коэффициент берётся прямо из расчёта огибающей, а не восстанавливается
    делением результата на моно-микс (там, где микс около нуля, деление давало 1
    — одиночные неприглушённые сэмплы в паузах).
    """
    mono = data.mean(axis=1)
    gain, meta = _parasite_gain(mono, strength)
    return data * gain[:, None], meta


def _decode_with_progress(path: Path, limit: float, total: float, progress) -> np.ndarray:
    """Декодирует первые limit секунд, сообщая процент прочитанного."""
    tmp = Path(tempfile.gettempdir()) / f"krasivo-analysis-{path.stem[:8]}.raw"
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *_input_format(path), "-i", str(path),
           "-t", f"{limit:.2f}", "-ac", "1", "-ar", str(SR), "-f", "f32le",
           "-progress", "pipe:1", "-stats_period", "0.1", str(tmp)]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         creationflags=CREATE_NO_WINDOW)
    span = min(limit, total) if total else limit
    for line in p.stdout:
        text = line.decode("utf-8", "replace").strip()
        if text.startswith("out_time_ms=") and span > 0:
            try:
                seconds = int(text.split("=", 1)[1]) / 1_000_000
            except ValueError:
                continue
            progress(min(60.0, seconds / span * 60.0))
    p.wait()
    if p.returncode != 0:
        # декодер прерван («Стоп») или упал: часть записи — не анализ всей записи
        tmp.unlink(missing_ok=True)
        raise RuntimeError("чтение записи для анализа не завершилось")
    data = np.fromfile(tmp, dtype="<f4")
    tmp.unlink(missing_ok=True)
    return data


def analysis(path: Path, seconds: float = 120.0, progress=None) -> dict:
    """Спектр и показатели записи: по ним видно, чего в звуке много или мало."""
    report = progress or (lambda _value: None)
    info = probe(path)
    total = float(info.get("duration") or 0)
    limit = min(seconds, total) if total else seconds
    report(2.0)
    x = _decode_with_progress(path, limit, total, report)
    if not len(x):
        return {}
    report(62.0)
    frame, hop = 2048, 1024
    count = 1 + max(0, (len(x) - frame) // hop)
    idx = np.arange(frame)[None, :] + hop * np.arange(count)[:, None]
    seg = x[idx] * np.hanning(frame)[None, :]
    mag = np.abs(np.fft.rfft(seg, axis=1))
    power = (mag ** 2).mean(axis=0)
    freqs = np.fft.rfftfreq(frame, 1 / SR)
    report(80.0)

    db = _frame_db(x, 2400, 2400)
    floor = float(np.percentile(db, 15))
    speech_db = float(np.percentile(db, 90))
    report(88.0)

    def share(lo: float, hi: float) -> float:
        band = (freqs >= lo) & (freqs < hi)
        return float(power[band].sum() / max(power.sum(), 1e-20) * 100)

    lufs = float(measure_lufs(path, strict=True).get("input_i", 0) or 0)
    report(100.0)
    return {
        "freqs": freqs,
        "power_db": 10 * np.log10(power + 1e-20),
        "noise_floor_db": floor,
        "speech_db": speech_db,
        "rumble_pct": share(20, 120),
        "low_mid_pct": share(120, 500),
        "mid_pct": share(500, 3000),
        "presence_pct": share(3000, 6000),
        "sibilance_pct": share(5000, 10000),
        "high_pct": share(10000, 20000),
        "lufs": lufs,
        "duration": total,
    }


def encode(src_wav: Path, dst: Path, fmt: str, lufs: float,
           total: float = 0.0, report=None, lo: float = 0.0, hi: float = 1.0,
           peak_db: float | None = None, volume_db: float = 0.0) -> dict:
    """Громкость — одним усилением на весь файл, пики — мягким лимитером.

    Так сохраняется форма записи: раньше `loudnorm` в один проход подтягивал
    каждый кусок к целевой громкости, и волна превращалась в ровную стену.
    Здесь усиление постоянное, а лимитер трогает только пики выше −1,5 дБ.
    Проход повторяется (до трёх раз), пока громкость не встанет точно в цель.
    """
    ext, codec_args = FORMATS.get(fmt, FORMATS["wav24"])
    target = float(lufs)
    ceiling_db = float(peak_db) if peak_db is not None else -1.5
    ceiling = 10 ** (ceiling_db / 20)            # пик, ниже которого не пускаем
    measured = measure_lufs(src_wav)
    before_i = float(measured.get("input_i", target) or target)
    if peak_db is None:
        gain = max(-40.0, min(60.0, target - before_i))
    else:
        # режим «по пику»: громкость не выравниваем, поднимаем так, чтобы
        # самый громкий пик встал на заданный уровень — динамика сохраняется
        before_peak = measure_peak(src_wav)
        gain = max(-40.0, min(60.0, float(peak_db) - before_peak))
    gain = max(-40.0, min(60.0, gain + float(volume_db)))

    work = src_wav.with_name(src_wav.stem + ".__gain.wav")
    got = before_i
    for _attempt in range(3):
        # alimiter с level=false отдаёт на 3,01 дБ тише указанного потолка —
        # возвращаем эти 3,01 дБ обратно, иначе файл выходит тише обещанного
        chain = (f"volume={gain:.2f}dB,"
                 f"alimiter=limit={ceiling:.5f}:attack=5:release=120:level=false,"
                 f"volume=3.01dB,aformat=channel_layouts=stereo")
        _run(["-y", *_input_format(src_wav), "-i", str(src_wav), "-af", chain, "-ar", str(SR),
              "-c:a", "pcm_f32le", str(work)])
        now = measure_lufs(work)
        got = float(now.get("input_i", 0) or 0)
        if peak_db is not None:
            break                               # цель по пику — одного прохода хватает
        if abs(got - target) <= 0.25:
            break
        gain = max(-40.0, min(60.0, gain + (target - got)))

    args = [*_input_format(work), "-i", str(work), "-ar", str(SR), *codec_args, str(dst)]
    if report is not None and total > 0:
        _run_with_progress(args, total, report, lo, hi)
    else:
        _run(["-y", *args])
    work.unlink(missing_ok=True)
    return {"gain_db": gain, "before_i": before_i, "after_i": got,
            "limited_db": max(0.0, (before_i + gain) - got)}


def out_path(src: Path, fmt: str) -> Path:
    """Имя результата: «Запись (1).wav», а если такое уже есть — (2), (3) и так далее."""
    ext, _ = FORMATS.get(fmt, FORMATS["wav24"])
    number = 1
    while True:
        candidate = src.with_name(f"{src.stem} ({number}){ext}")
        if not candidate.exists():
            return candidate
        number += 1


def _apply(src: Path, dst: Path, chain: str, total: float = 0.0,
           report=None, lo: float = 0.0, hi: float = 1.0,
           extra: tuple = ("-c:a", "pcm_f32le")) -> None:
    """Прогоняет фильтр цепочкой и пишет промежуточный файл."""
    args = [*_input_format(src), "-i", str(src), "-af", chain, "-ar", str(SR), *extra, str(dst)]
    if report is not None and total > 0:
        _run_with_progress(args, total, report, lo, hi)
    else:
        _run(["-y", *args])


def limit_to_ceiling(src: Path, dst: Path, ceiling_db: float, total: float = 0.0,
                     report=None, lo: float = 0.0, hi: float = 1.0) -> float:
    """Прижимает только пики выше потолка; потолок соблюдается точно.

    Возвращает, на сколько дБ сигнал был выше потолка (0 — лимитер не нужен).
    """
    peak = measure_peak(src)
    if peak <= ceiling_db + 0.05:
        _apply(src, dst, "anull", total, report, lo, hi)
        return 0.0
    limit = 10 ** (ceiling_db / 20)
    mid = (lo + hi) / 2                      # два прохода делят отрезок: прогресс не идёт назад
    work = dst.with_name(dst.stem + ".__lim.wav")
    # latency=1 — компенсация упреждения: без неё пик в последних миллисекундах
    # выпадал из результата, и поправка ниже поднимала всю запись к потолку
    _apply(src, work,
           f"alimiter=limit={limit:.5f}:attack=5:release=120:level=false:latency=1",
           total, report, lo, mid)
    after = measure_peak(work)
    # поправка — только вниз или чуть вверх (недолёт лимитера до потолка);
    # большой подъём значил бы нормализацию, которую никто не заказывал
    delta = min(ceiling_db - after, 0.5)
    if abs(delta) < 0.05:
        shutil.move(str(work), str(dst))
        if report is not None:
            report(hi)
    else:
        _apply(work, dst, f"volume={delta:.2f}dB", total, report, mid, hi)
        work.unlink(missing_ok=True)
    return max(0.0, peak - ceiling_db)


def _process_impl(src: Path, opts: dict, work: Path, log=print, on_progress=None,
                  on_stage=None) -> dict:
    """Полная обработка одного файла, восемь этапов по порядку.

    work — своя временная папка задания: все промежуточные файлы только там.
    """
    job_control.checkpoint()
    report_percent = on_progress or (lambda _value: None)
    notify_stage = on_stage or (lambda _name: None)
    total = float(probe(src).get("duration") or 0)

    def stage(fraction: float) -> None:
        report_percent(max(0.0, min(1.0, fraction)) * 100.0)

    def announce(name: str) -> None:
        notify_stage(name)

    # «peak» — пик, к которому выравниваем. Ключа нет — по умолчанию −1 дБ;
    # явное None — нормализация выключена (переключатель «По пику»).
    # Потолок лимитера-страховки остаётся −1 дБ в любом случае.
    raw_peak = opts.get("peak", -1.0)
    normalize = raw_peak is not None
    peak_db = -1.0 if raw_peak is None else float(raw_peak)
    volume_db = float(opts.get("volume", 0.0) or 0.0)
    strength = int(opts.get("strength", 2))
    fmt = opts.get("format", "wav24")
    dst = out_path(src, fmt)
    job_control.track_output(dst)

    tmp = {name: work / f"{name}.wav" for name in
           ("native", "stereo", "gain", "norm", "denoise", "deess", "clean", "eq", "eq2",
            "gain2", "final")}

    # ---- 1. Замер ----
    announce(STAGES[0])
    stage(0.0)
    before = measure_lufs(src)
    before_peak = measure_peak(src)
    log(f"  было: {float(before.get('input_i', 0) or 0):.1f} LUFS, "
        f"пик {before_peak:.1f} дБ")
    stage(0.03)

    step = Path(src)

    # ---- 2. Стерео ----
    announce(STAGES[1])
    # Рабочий файл всегда делается здесь, из той дорожки, которую выбирает
    # сам ffmpeg (её же слушают анализ и замеры «до»), и всегда в стандартной
    # раскладке: 2 канала stereo или 1 канал mono. Иначе многоканальный файл
    # или «2 channels (FC+BC)» сводились бы кодером уже после лимитера,
    # и пик уходил выше потолка. Моно на выходе — только если выбранная
    # дорожка моно и «Стерео» выключено.
    if opts.get("stereo", True):
        log("  привожу к стерео…")
        _apply(step, tmp["stereo"], "anull", total, stage, 0.03, 0.08,
               extra=("-ac", "2", "-c:a", "pcm_f32le"))
        step = tmp["stereo"]
        out_channels = 2
    else:
        # теги исходника доезжают и сюда; probe() читает только настоящие
        # строки потока (перевод строки \n, начало «Stream #»), теги их не подделают
        _apply(step, tmp["native"], "anull", total, stage, 0.03, 0.055,
               extra=("-c:a", "pcm_f32le"))
        native = probe(tmp["native"])
        if not native.get("codec"):
            # описание не прочиталось — это не «неизвестная раскладка»:
            # гадать о каналах нельзя (моно ушло бы в стерео)
            raise RuntimeError("не удалось прочитать рабочий файл звука")
        out_channels = 1 if int(native.get("channels") or 0) == 1 else 2
        wanted = "mono" if out_channels == 1 else "stereo"
        if native.get("layout") != wanted:
            log(f"  привожу раскладку «{native.get('layout') or '?'}» к {wanted}…")
            _apply(tmp["native"], tmp["stereo"], "anull", total, stage, 0.055, 0.08,
                   extra=("-ac", str(out_channels), "-c:a", "pcm_f32le"))
            try:
                tmp["native"].unlink(missing_ok=True)
            except OSError:
                pass                    # занят — уберёт уборка папки задания
            step = tmp["stereo"]
        else:
            log("  стерео выключено — каналы как в исходнике"
                if out_channels == 2 else "  стерео выключено — оставляю моно")
            step = tmp["native"]
        stage(0.08)

    # ---- 3. Нормализация (громкость пользователя — в конце, этап 8) ----
    announce(STAGES[2])
    if normalize:
        gain = max(-40.0, min(60.0, peak_db - measure_peak(step)))
        log(f"  усиление {gain:+.1f} дБ, пик станет {peak_db:+.1f} дБ…")
        _apply(step, tmp["gain"], f"volume={gain:.2f}dB", total, stage, 0.08, 0.16)
        limited = limit_to_ceiling(tmp["gain"], tmp["norm"], peak_db, total, stage,
                                   0.16, 0.24)
        log(f"    лимитер срезал {limited:.1f} дБ" if limited else "    пики не вышли за потолок")
        step = tmp["norm"]
    else:
        gain = 0.0
        limited = 0.0
        log("  нормализация по пику выключена — уровень не трогаю")
        stage(0.24)

    # ---- 4. Шумодав ----
    announce(STAGES[3])
    if opts.get("denoise", True):
        log("  убираю шум…")
        denoise(step, tmp["denoise"], strength, eq=False, total=total, report=stage,
                lo=0.24, hi=0.42)
        step = tmp["denoise"]
    else:
        log("  шумодав выключен")
        stage(0.42)

    # ---- 5. Де-эссер ----
    announce(STAGES[4])
    if opts.get("deess", True):
        raw = opts.get("deess_amount", 30.0)
        amount = 30.0 if raw is None else float(raw)
        log(f"  смягчаю «с» и «ш» ({amount:.0f} %)…")
        deesser(step, tmp["deess"], amount, total=total, report=stage, lo=0.42, hi=0.50)
        step = tmp["deess"]
    else:
        log("  де-эссер выключен")
        stage(0.50)

    # ---- 6. Вдохи и чмоки ----
    announce(STAGES[5])
    if opts.get("parasites", True):
        log("  приглушаю вдохи, чмоки и шорохи…")
        job_control.checkpoint()
        if out_channels == 1:
            data, meta = suppress_parasites(decode(step, 1), strength)
        else:
            data, meta = suppress_parasites_stereo(decode(step, 2).reshape(-1, 2), strength)
        job_control.checkpoint()
        log(f"    речь {meta['speech_db']:.0f} дБ, порог {meta['threshold_db']:.0f} дБ, "
            f"приглушение до {meta['depth_db']:.0f} дБ")
        write_wav(data.ravel(), tmp["clean"], out_channels, 32)
        step = tmp["clean"]
    else:
        log("  вдохи не трогаю")
    stage(0.60)

    # ---- 7. Эквалайзер ----
    announce(STAGES[6])
    bands = [float(value) for value in (opts.get("eq_bands") or [])]
    if len(bands) == len(EQ_BANDS) and any(abs(value) >= 0.05 for value in bands):
        log("  графический эквалайзер…")
        _apply(step, tmp["eq"], graphic_eq_chain(bands), total, stage, 0.60, 0.70)
        guard = limit_to_ceiling(tmp["eq"], tmp["eq2"], peak_db, total, stage,
                                 0.70, 0.76)
        if guard:
            log(f"    страховка: EQ поднял пик на {guard:.1f} дБ, прижал обратно")
        step = tmp["eq2"]
    else:
        log("  эквалайзер ровный — шаг пропущен")
        stage(0.76)

    # ---- 8. Финальная нормализация ----
    announce(STAGES[7])
    # Сначала пик к цели (если нормализация включена), затем громкость
    # пользователя: она должна дожить до результата. Лимитер держит потолок.
    if normalize:
        current = measure_peak(step)
        gain2 = max(-40.0, min(60.0, peak_db - current + volume_db))
        log(f"  выравниваю пик к {peak_db:+.1f} дБ"
            + (f", громкость {volume_db:+.1f} дБ" if abs(volume_db) > 0.05 else "")
            + f" (усиление {gain2:+.1f} дБ)…")
    else:
        gain2 = max(-40.0, min(60.0, volume_db))
        if abs(gain2) > 0.05:
            log(f"  громкость {gain2:+.1f} дБ…")
    if abs(gain2) > 0.005:
        _apply(step, tmp["gain2"], f"volume={gain2:.2f}dB", total, stage, 0.76, 0.77)
        step = tmp["gain2"]
    # step здесь всегда рабочий файл 48 кГц (этап 2 делает его всегда),
    # поэтому пик меряется на той частоте, на которой будет записан результат
    limited2 = limit_to_ceiling(step, tmp["final"], peak_db, total, stage,
                                0.77, 0.78)
    if limited2:
        log(f"    лимитер срезал {limited2:.1f} дБ")
    step = tmp["final"]

    # ---- 9. Замер и запись ----
    announce(STAGES[8])
    ext, codec_args = FORMATS.get(fmt, FORMATS["wav24"])
    _apply(step, dst, "anull", total, stage, 0.78, 0.98, extra=tuple(codec_args))
    after = measure_lufs(dst)
    after_peak = measure_peak(dst)
    log(f"  стало: {float(after.get('input_i', 0) or 0):.1f} LUFS, "
        f"пик {after_peak:.1f} дБ, {fmt}")
    stage(1.0)

    return {
        "source": src,
        "result": dst,
        "before_lufs": float(before.get("input_i", 0) or 0),
        "before_tp": before_peak,
        "after_lufs": float(after.get("input_i", 0) or 0),
        "after_tp": after_peak,
        "gain_db": gain,
        "limited_db": limited,
        "duration": total,
        "size": dst.stat().st_size,
    }


def process(src: Path, opts: dict, log=print, on_progress=None, on_stage=None) -> dict:
    """Обработка файла с общей остановкой и уборкой после ошибки.

    Промежуточные файлы живут в своей временной папке задания и удаляются
    вместе с ней — рядом с исходником ничего не создаётся и не удаляется.
    """
    work = Path(tempfile.mkdtemp(prefix="keyflows-audio-"))
    try:
        try:
            result = _process_impl(src, opts, work, log=log, on_progress=on_progress,
                                   on_stage=on_stage)
        except BaseException:
            job_control.cleanup_outputs()
            if job_control.is_stopped():
                raise job_control.Cancelled("остановлено пользователем")
            raise
        job_control.forget_outputs()
        return result
    finally:
        _remove_workdir(work, log)


def _remove_workdir(work: Path, log=print) -> None:
    """Удаляет временную папку задания; Windows может держать файл ещё мгновение."""
    for attempt in range(10):
        shutil.rmtree(work, ignore_errors=True)
        if not work.exists():
            return
        time.sleep(0.2 * (attempt + 1))
    log(f"  не удалось удалить временную папку {work}")
