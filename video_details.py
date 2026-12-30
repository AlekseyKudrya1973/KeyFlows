"""Подробные метаданные видео: ffprobe + разбор пакетов.

Короткая карточка под видео строится по выводу ffmpeg (video_core.probe_video).
Этот модуль даёт то, что нужно для окна «О видео…»: контейнер, все потоки,
профиль/уровень, точные частоты, цвет и HDR, а по пакетам — битрейт по времени
и GOP по ключевым кадрам. Глубокий разбор не декодирует картинку: ffprobe
читает только контейнер и пакеты, поэтому 12-минутный MTS разбирается за пару
секунд.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def ffprobe_path() -> str | None:
    """ffprobe рядом с программой/в комплекте или в PATH."""
    here = Path(__file__).resolve().parent
    base = Path(getattr(sys, "_MEIPASS", here))
    candidates = [
        base / "ffprobe" / "ffprobe.exe",
        base / "ffprobe.exe",
        here / "ffprobe" / "ffprobe.exe",
        here / "ffprobe.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("ffprobe")


def _run_json(args: list[str]) -> dict:
    exe = ffprobe_path()
    if not exe:
        raise RuntimeError("ffprobe.exe не найден")
    # Windows-сборки ffprobe с узким argv искажают пути вне кодовой страницы.
    # fd: получает обычный открытый файл с возможностью перемотки, без копии.
    path = args[-1]
    if sys.platform == "win32" and not path.isascii():
        with open(path, "rb") as source:
            proc = subprocess.run(
                [exe, "-v", "error", "-print_format", "json", *args[:-1], "fd:"],
                stdin=source, capture_output=True, creationflags=CREATE_NO_WINDOW,
            )
    else:
        proc = subprocess.run(
            [exe, "-v", "error", "-print_format", "json", *args],
            capture_output=True, creationflags=CREATE_NO_WINDOW,
        )
    if proc.returncode != 0:
        reason = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(reason or "ffprobe завершился с ошибкой")
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
        if data.get("format", {}).get("filename") == "fd:":
            data["format"]["filename"] = path
        return data
    except ValueError as exc:
        raise RuntimeError(f"ffprobe вернул непонятный ответ: {exc}") from exc


def streams_for_export(path: Path) -> list[dict]:
    """Только параметры выбора дорожек, без анализа кадров и пакетов."""
    return _run_json([
        "-show_streams", "-show_entries",
        "stream=index,codec_type,codec_name,width,height:stream_disposition=default,attached_pic:stream_tags=language",
        str(path),
    ])["streams"]


def probe_all(path: Path) -> dict:
    """Формат и все потоки файла (без глубокого анализа пакетов)."""
    data = _run_json(["-show_format", "-show_streams", str(path)])
    streams = data.get("streams") or []
    video = [s for s in streams if s.get("codec_type") == "video"]
    return {
        "format": data.get("format") or {},
        "streams": streams,
        "video": video,
        "audio": [s for s in streams if s.get("codec_type") == "audio"],
        "subtitle": [s for s in streams if s.get("codec_type") == "subtitle"],
        "other": [s for s in streams
                  if s.get("codec_type") not in ("video", "audio", "subtitle")],
        "frame_side_data": _probe_hdr_side_data(path) if video else [],
    }


def _probe_hdr_side_data(path: Path) -> list[dict]:
    """HDR-метаданные из первых кадров: mastering display, content light, DOVI.

    В ffprobe они лежат не в потоке, а в side_data первого кадра (SEI).
    Читаем только первую секунду, чтобы не декодировать весь фильм.
    """
    try:
        data = _run_json([
            "-select_streams", "v:0", "-show_frames",
            "-read_intervals", "%+1",
            "-show_entries", "frame=side_data_list", str(path),
        ])
    except Exception:                                  # noqa: BLE001
        return []
    found: list[dict] = []
    seen: set[str] = set()
    for frame in data.get("frames") or []:
        for item in frame.get("side_data_list") or []:
            key = repr(item)
            if key not in seen:
                seen.add(key)
                found.append(item)
    return found


def rate_value(value: str | None) -> float:
    """'30000/1001' → 29.97; None/мусор → 0."""
    if not value:
        return 0.0
    try:
        number = float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        try:
            number = float(str(value))
        except ValueError:
            return 0.0
    return number if math.isfinite(number) and number > 0 else 0.0


def frame_mode(stream: dict) -> dict:
    """CFR/VFR по r_frame_rate, avg_frame_rate и признаку чересстрочности.

    Для чересстрочного 1080i50 r_frame_rate = 50 (поля), avg_frame_rate = 25
    (кадры) — это CFR, а не VFR. Поэтому сравниваем r с удвоенным avg.
    """
    r_rate = rate_value(stream.get("r_frame_rate"))
    avg = rate_value(stream.get("avg_frame_rate"))
    order = str(stream.get("field_order") or "")
    interlaced = order in ("tt", "bb", "tb", "bt")
    mode = "unknown"
    if r_rate and avg:
        if math.isclose(r_rate, avg, rel_tol=0.005, abs_tol=0.001):
            mode = "cfr"
        elif (interlaced and math.isclose(r_rate, avg * 2.0,
                                          rel_tol=0.02, abs_tol=0.02)):
            mode = "cfr_interlaced"
        else:
            mode = "vfr"
    return {
        "mode": mode, "r_rate": r_rate, "avg_rate": avg,
        "interlaced": interlaced, "field_order": order,
    }


FIELD_ORDER_TEXT = {
    "progressive": "прогрессивная",
    "tt": "чересстрочная, top first (tt)",
    "bb": "чересстрочная, bottom first (bb)",
    "tb": "чересстрочная, top first (tb)",
    "bt": "чересстрочная, bottom first (bt)",
}


def field_order_text(order: str) -> str:
    if not order:
        return "—"
    return FIELD_ORDER_TEXT.get(order, order)


def chroma_text(pix_fmt: str) -> str:
    p = (pix_fmt or "").lower()
    if not p:
        return "—"
    if p.startswith("gray"):
        return "4:0:0 (без цветности)"
    if p.startswith(("rgb", "bgr", "gbr", "argb", "rgba", "bgra", "abgr")):
        return "RGB (без субдискретизации)"
    if "444" in p or p.startswith(("nv24", "nv42", "p410", "p416")):
        return "4:4:4"
    if "422" in p or p.startswith(("nv16", "p210", "p216")):
        return "4:2:2"
    if "420" in p or p.startswith(("nv12", "nv21", "p010", "p016")):
        return "4:2:0"
    if "411" in p:
        return "4:1:1"
    if "440" in p:
        return "4:4:0"
    return "—"


def pixel_bits(stream: dict) -> int:
    raw = str(stream.get("bits_per_raw_sample") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    p = str(stream.get("pix_fmt") or "").lower()
    if not p:
        return 0
    if p.startswith(("rgb24", "bgr24", "gbr24")):
        return 8
    if p.startswith(("rgb48", "bgr48", "gbr48")):
        return 16
    if p.startswith(("rgba64", "bgra64", "abgr64")):
        return 16
    if p.startswith("p") and len(p) >= 4 and p[1:4].isdigit():
        # p010le, p016le, p210le, p410le — последние две цифры и есть битность
        return int(p[1:4][1:])
    match = re.search(r"(\d{2})(?:le|be)?$", p)
    if match:
        bits = int(match.group(1))
        if bits in (9, 10, 12, 14, 16):
            return bits
    return 8


def pixel_info(stream: dict) -> dict:
    pix_fmt = str(stream.get("pix_fmt") or "")
    return {
        "pix_fmt": pix_fmt or "—",
        "bits": pixel_bits(stream),
        "chroma": chroma_text(pix_fmt),
    }


def hdr_info(stream: dict, frame_side_data: list[dict] | None = None) -> dict:
    transfer = str(stream.get("color_transfer") or "")
    primaries = str(stream.get("color_primaries") or "")
    space = str(stream.get("color_space") or "")
    side = list(stream.get("side_data_list") or [])
    for item in frame_side_data or []:
        if item not in side:
            side.append(item)
    side_types = " ".join(str(item.get("side_data_type") or "") for item in side)
    upper = side_types.upper()
    if "DOVI" in upper or "DOLBY VISION" in upper:
        label = "Dolby Vision"
    elif "HDR10+" in upper or "HDR10 PLUS" in upper:
        label = "HDR10+"
    elif transfer == "smpte2084":
        label = "HDR10 (PQ)"
    elif transfer == "arib-std-b67":
        label = "HLG"
    elif transfer in ("smpte428",):
        label = "HDR (ST 428)"
    elif primaries == "bt2020" and transfer in ("bt2020-10", "bt2020-12"):
        label = "HDR (BT.2020)"
    else:
        label = "SDR"
    return {
        "label": label, "transfer": transfer, "primaries": primaries,
        "space": space, "range": str(stream.get("color_range") or ""),
        "chroma_location": str(stream.get("chroma_location") or ""),
        "side_data": side,
    }


def choose_bin(duration: float) -> float:
    """Шаг графика: примерно 200–300 столбиков на любую длину."""
    if duration <= 0:
        return 1.0
    target = duration / 240.0
    choices = (0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0,
               60.0, 120.0, 300.0, 600.0)
    return min(choices, key=lambda value: abs(value - target))


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    index = min(len(sorted_values) - 1, max(0, round((len(sorted_values) - 1) * fraction)))
    return sorted_values[index]


def scan_packets(path: Path, duration: float = 0.0) -> dict:
    """Видеопакеты: битрейт по времени и GOP по ключевым кадрам.

    Картинка не декодируется. Для длинного фильма это секунды, а не минуты.
    """
    data = _run_json([
        "-select_streams", "v:0", "-show_packets",
        "-show_entries", "packet=pts_time,dts_time,duration_time,size,flags",
        str(path),
    ])
    raw_packets = data.get("packets") or []
    packets: list[tuple[float, int, bool]] = []
    for packet in raw_packets:
        text = packet.get("pts_time")
        if text in (None, "", "N/A"):
            text = packet.get("dts_time")
        try:
            moment = float(text)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(moment):
            continue
        try:
            size = int(packet.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        flags = str(packet.get("flags") or "")
        packets.append((moment, size, "K" in flags))
    if not packets:
        raise RuntimeError("в видео нет пакетов для анализа")
    packets.sort(key=lambda item: item[0])

    first = packets[0][0]
    last = packets[-1][0]
    span = max(last - first, 0.0)
    total_seconds = max(float(duration or 0.0), last, span, 0.1)
    total_bytes = sum(size for _time, size, _key in packets)
    intervals = [b[0] - a[0] for a, b in zip(packets, packets[1:]) if b[0] > a[0]]
    interval_median = statistics.median(intervals) if intervals else 0.0
    sorted_intervals = sorted(intervals)
    p05 = _percentile(sorted_intervals, 0.05)
    p95 = _percentile(sorted_intervals, 0.95)
    packet_mode = "unknown"
    if interval_median > 0 and len(sorted_intervals) > 4:
        spread = (p95 - p05) / interval_median
        packet_mode = "cfr" if spread <= 0.15 else "vfr"

    key_indices = [index for index, packet in enumerate(packets) if packet[2]]
    gops: list[dict] = []
    for index, key_index in enumerate(key_indices):
        start = packets[key_index][0]
        end_index = (key_indices[index + 1] if index + 1 < len(key_indices)
                     else len(packets))
        gop_slice = packets[key_index:end_index]
        end = (packets[end_index][0] if end_index < len(packets)
               else total_seconds)
        gop_packets = [(t, s) for t, s, _k in gop_slice]
        gop_bytes = sum(size for _t, size in gop_packets)
        gop_duration = max(end - start, interval_median, 0.001)
        gops.append({
            "index": index + 1, "start": start, "duration": gop_duration,
            "packets": len(gop_packets), "bytes": gop_bytes,
            "kbps": gop_bytes * 8 / gop_duration / 1000,
        })

    bin_seconds = choose_bin(total_seconds)
    bin_count = max(1, int(math.ceil(total_seconds / bin_seconds)))
    bins = [0] * bin_count
    for moment, size, _key in packets:
        index = min(bin_count - 1, max(0, int(moment / bin_seconds)))
        bins[index] += size
    bars = [
        {"start": index * bin_seconds,
         "kbps": bins[index] * 8 / bin_seconds / 1000}
        for index in range(bin_count)
    ]

    def stats(values: list[float]) -> dict:
        if not values:
            return {"avg": 0.0, "min": 0.0, "max": 0.0}
        return {"avg": sum(values) / len(values),
                "min": min(values), "max": max(values)}

    gop_durations = [gop["duration"] for gop in gops]
    gop_packets = [float(gop["packets"]) for gop in gops]
    return {
        "packets": len(packets), "bytes": total_bytes,
        "first": first, "last": last, "span": span,
        "avg_video_kbps": total_bytes * 8 / max(span or total_seconds, 0.1) / 1000,
        "interval_median": interval_median,
        "packet_mode": packet_mode,
        "keyframes": len(key_indices),
        "keyframe_times": [packets[index][0] for index in key_indices],
        "gops": gops,
        "gop_duration": stats(gop_durations),
        "gop_packets": stats(gop_packets),
        "bin_seconds": bin_seconds,
        "bars": bars,
        "duration": total_seconds,
    }


def selftest() -> str:
    """Проверка из собранного exe: ffprobe читает формат, потоки и пакеты."""
    import tempfile

    import audio_core

    folder = Path(tempfile.gettempdir()) / "krasivo-selftest"
    folder.mkdir(exist_ok=True)
    clip = folder / "метаданные.mp4"
    subprocess.run([
        audio_core.FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(clip),
    ], check=True, creationflags=CREATE_NO_WINDOW)
    details = probe_all(clip)
    scan = scan_packets(clip, 1.0)
    ok = (bool(details["video"]) and bool(details["audio"])
          and scan["packets"] >= 5 and scan["keyframes"] >= 1)
    if not ok:
        raise RuntimeError("ffprobe вернул неполные данные")
    return (f"метаданные: ffprobe {os.path.basename(ffprobe_path() or '—')} — "
            f"потоков {len(details['streams'])}, пакетов {scan['packets']}, "
            f"GOP {scan['keyframes']} — OK")
