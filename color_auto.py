# -*- coding: utf-8 -*-
"""Автоматический анализ цвета и светa для KeyFlows.

Модуль не зависит от Tk. Он принимает несколько кадров (PIL/numpy), считает
устойчивые показатели по кадру и возвращает готовую оценку для существующей
модели цветокоррекции: 12 быстрых параметров, множители баланса белого,
кривые/колёса/HSL. Автоматика — это стартовая точка, а не «истина»:
пользователь может изменить силу, профиль и затем править руками.

Профили подобраны по референсам светлого студийного интервью: светлые
нейтральные стены, ровные средние тона, естественная тёплая кожа, мягкие
света, спокойные тени и умеренная насыщенность. Это модель вкуса, а не
универсальный закон для любого материала.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image

import color_grade as cgrade
import color_studio as cstudio


PROFILE_ORDER = ("auto", "technical", "studio", "warm", "cinematic")

PROFILES = {
    "technical": {
        "ru": "Техническая нормализация",
        "en": "Technical normalization",
        "skin_target": 0.48, "luma_target": 0.40, "sat_target": 0.24,
        "spread_target": 0.60, "contrast_bias": 0.0,
        "temp": 0, "tint": 0, "wb_amount": 0.55,
        "max_brightness": 23, "highlights": -18, "shadows": 3,
        "whites": -6, "blacks": 0,
        "hl_extra": 30.0, "whites_extra": 15.0,
        "hsl": {},
    },
    "studio": {
        "ru": "Студийный светлый портрет",
        "en": "Bright studio portrait",
        "skin_target": 0.52, "luma_target": 0.43, "sat_target": 0.205,
        "spread_target": 0.60, "contrast_bias": 4.0,
        "temp": 1, "tint": 0, "wb_amount": 0.65,
        "max_brightness": 26, "highlights": -30, "shadows": 7,
        "whites": -10, "blacks": 0,
        "hl_extra": 30.0, "whites_extra": 15.0,
        "master": [[0.0, 0.01], [0.20, 0.205], [0.50, 0.53],
                   [0.80, 0.835], [1.0, 0.992]],
        "hsl": {
            "yellow": {"hue": -2, "saturation": -7, "lightness": 0},
            "green": {"hue": -4, "saturation": -10, "lightness": 0},
            "cyan": {"hue": 0, "saturation": -6, "lightness": 0},
            "blue": {"hue": 0, "saturation": -6, "lightness": 0},
            "magenta": {"hue": 0, "saturation": -15, "lightness": 0},
        },
    },
    "warm": {
        "ru": "Тёплый разговор",
        "en": "Warm conversation",
        "skin_target": 0.52, "luma_target": 0.42, "sat_target": 0.23,
        "spread_target": 0.60, "contrast_bias": 2.0,
        "temp": 6, "tint": 1, "wb_amount": 0.40,
        "max_brightness": 26, "highlights": -24, "shadows": 5,
        "whites": -8, "blacks": 0,
        "hl_extra": 30.0, "whites_extra": 15.0,
        "master": [[0.0, 0.008], [0.20, 0.21], [0.50, 0.53],
                   [0.80, 0.835], [1.0, 0.992]],
        "hsl": {
            "yellow": {"hue": -3, "saturation": -4, "lightness": 1},
            "green": {"hue": -5, "saturation": -8, "lightness": 0},
            "blue": {"hue": -3, "saturation": -8, "lightness": -2},
        },
    },
    "cinematic": {
        "ru": "Кинематографично",
        "en": "Cinematic",
        "skin_target": 0.50, "luma_target": 0.38, "sat_target": 0.215,
        "spread_target": 0.65, "contrast_bias": 6.0,
        "temp": -1, "tint": 0, "wb_amount": 0.60,
        "max_brightness": 20, "highlights": -28, "shadows": 2,
        "whites": -10, "blacks": -3,
        "hl_extra": 30.0, "whites_extra": 15.0,
        "master": [[0.0, 0.004], [0.16, 0.145], [0.50, 0.525],
                   [0.82, 0.865], [1.0, 1.0]],
        "hsl": {
            "yellow": {"hue": -3, "saturation": -8, "lightness": 0},
            "green": {"hue": -5, "saturation": -12, "lightness": 0},
            "cyan": {"hue": -2, "saturation": -8, "lightness": 0},
            "blue": {"hue": 0, "saturation": -10, "lightness": -2},
        },
    },
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _frame_array(frame) -> np.ndarray:
    if isinstance(frame, Image.Image):
        image = frame.convert("RGB")
    elif isinstance(frame, np.ndarray):
        image = Image.fromarray(frame.astype(np.uint8), "RGB")
    else:
        image = Image.open(frame).convert("RGB")
    arr = np.asarray(image, dtype=np.float32) / 255.0
    # Для статистики хватает длинной стороны 480 px; это ускоряет анализ
    # и почти не меняет проценты/цвета.
    h, w = arr.shape[:2]
    if max(h, w) > 480:
        scale = 480.0 / max(h, w)
        image = image.resize((max(1, round(w * scale)),
                              max(1, round(h * scale))), Image.Resampling.LANCZOS)
        arr = np.asarray(image, dtype=np.float32) / 255.0
    return arr


def _rgb_gains(mean_rgb, amount: float) -> tuple[float, float, float] | None:
    """Множители, нейтрализующие средний цвет; сила ограничена."""
    try:
        r, g, b = (float(value) for value in mean_rgb)
    except (TypeError, ValueError):
        return None
    if min(r, g, b) < 0.03:
        return None
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if luma < 0.04:
        return None
    gains = []
    for channel in (r, g, b):
        raw = _clamp(luma / channel, 0.78, 1.26)
        gains.append(1.0 + (raw - 1.0) * _clamp(amount, 0.0, 1.0))
    if all(abs(value - 1.0) < 0.01 for value in gains):
        return None
    return tuple(round(value, 5) for value in gains)  # type: ignore[return-value]


def analyze_frames(frames: list) -> dict:
    """Посчитать показатели по выборке кадров.

    Возвращает только простые числа/строки — результат можно хранить и
    передавать между потоками без numpy-массивов.
    """
    arrays = [_frame_array(frame) for frame in frames]
    if not arrays:
        raise ValueError("нет кадров для анализа цвета")
    lumas: list[np.ndarray] = []
    sats: list[np.ndarray] = []
    frame_luma: list[float] = []
    frame_sat: list[float] = []
    mid_rgb_acc = np.zeros(3, dtype=np.float64)
    mid_count = 0
    skin_rgb_acc = np.zeros(3, dtype=np.float64)
    skin_count = 0
    skin_y: list[float] = []
    skin_cbcr: list[float] = []
    clip_hi_frames: list[float] = []
    clip_lo_frames: list[float] = []
    for arr in arrays:
        r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b
        maximum = arr.max(axis=2)
        minimum = arr.min(axis=2)
        sat = (maximum - minimum) / (maximum + 1e-6)
        mid = (y > 0.05) & (y < 0.95)
        lumas.append(y.reshape(-1))
        sats.append(sat[mid])
        frame_luma.append(float(np.median(y)))
        frame_sat.append(float(np.median(sat[mid])) if mid.any() else 0.0)
        clip_hi_frames.append(float((y > 0.985).mean()))
        clip_lo_frames.append(float((y < 0.015).mean()))
        # Средний цвет средних тонов: основа серого мира. Исключаем
        # почти чёрные/белые и самые «кислотные» пиксели.
        wb_mask = mid & (sat < 0.80)
        if wb_mask.any():
            mid_rgb_acc += arr[wb_mask].sum(axis=0)
            mid_count += int(wb_mask.sum())
        # Кожа/тёплые объекты в YCbCr: только как ориентир по экспозиции
        # и оттенку, не как точная биометрия и не как маска для рендера.
        r8, g8, b8 = r * 255.0, g * 255.0, b * 255.0
        y601 = 0.299 * r8 + 0.587 * g8 + 0.114 * b8
        cb = 128.0 - 0.168736 * r8 - 0.331264 * g8 + 0.5 * b8
        cr = 128.0 + 0.5 * r8 - 0.418688 * g8 - 0.081312 * b8
        skin = ((y601 > 45.0) & (y601 < 235.0) & (cb > 77.0) & (cb < 127.0)
                & (cr > 133.0) & (cr < 173.0) & (r8 > g8)
                & (g8 > b8 * 0.85))
        if skin.any():
            skin_rgb_acc += arr[skin].sum(axis=0)
            skin_count += int(skin.sum())
            skin_y.extend(_sample_values(y601[skin] / 255.0))
            skin_cbcr.extend(_sample_values((cb[skin] + cr[skin]) / 2.0))
    y_all = np.concatenate(lumas)
    percentiles = np.percentile(y_all, [1, 5, 25, 50, 75, 95, 99]).tolist()
    sat_all = (np.concatenate(sats) if any(part.size for part in sats)
               else np.array([0.0], dtype=np.float32))
    sat_median = float(np.median(sat_all))
    mean_rgb = ((mid_rgb_acc / mid_count) if mid_count
                else np.asarray([0.0, 0.0, 0.0]))
    skin_fraction = skin_count / max(1, sum(arr.shape[0] * arr.shape[1] for arr in arrays))
    skin = {
        "fraction": round(float(skin_fraction), 5),
        "luma": round(float(np.median(skin_y)) if skin_y else 0.0, 4),
        "cbcr": round(float(np.median(skin_cbcr)) if skin_cbcr else 0.0, 2),
        "rgb": [round(float(v), 4) for v in
                ((skin_rgb_acc / skin_count) if skin_count else np.zeros(3))],
    }
    analysis = {
        "frames": len(arrays),
        "size": [int(arrays[0].shape[1]), int(arrays[0].shape[0])],
        "y_p01": round(float(percentiles[0]), 4),
        "y_p05": round(float(percentiles[1]), 4),
        "y_p25": round(float(percentiles[2]), 4),
        "y_p50": round(float(percentiles[3]), 4),
        "y_p75": round(float(percentiles[4]), 4),
        "y_p95": round(float(percentiles[5]), 4),
        "y_p99": round(float(percentiles[6]), 4),
        "clip_high": round(float(np.mean(clip_hi_frames)), 5),
        "clip_low": round(float(np.mean(clip_lo_frames)), 5),
        "saturation": round(sat_median, 4),
        "frame_luma_spread": round(float(np.std(frame_luma)), 4),
        "frame_sat_spread": round(float(np.std(frame_sat)), 4),
        "wb_rgb": [round(float(v), 4) for v in mean_rgb],
        "skin": skin,
    }
    analysis["recommended"] = recommend_profile(analysis)
    analysis["summary"] = describe(analysis, "ru")
    return analysis


def _sample_values(values: np.ndarray, limit: int = 12000) -> list[float]:
    flat = np.asarray(values, dtype=np.float32).reshape(-1)
    if flat.size > limit:
        step = max(1, flat.size // limit)
        flat = flat[::step][:limit]
    return [float(value) for value in flat]


def analyze_files(paths) -> dict:
    return analyze_frames([Path(path) for path in paths])


def profile_title(key: str, lang: str = "ru") -> str:
    if key == "reference":
        return "По эталону" if lang != "en" else "Match reference"
    if key == "auto":
        return "Авто (по анализу)" if lang != "en" else "Auto (from analysis)"
    profile = PROFILES.get(key) or PROFILES["studio"]
    return str(profile["en"] if lang == "en" else profile["ru"])


def resolve_profile(analysis: dict, key: str) -> str:
    if key in PROFILES:
        return key
    recommended = str((analysis or {}).get("recommended") or "studio")
    return recommended if recommended in PROFILES else "studio"


def recommend_profile(analysis: dict) -> str:
    skin = analysis.get("skin") or {}
    fraction = float(skin.get("fraction") or 0.0)
    luma = float(skin.get("luma") or 0.0)
    # Портретный материал (есть тёплые/кожные тона) ведём в светлый
    # студийный профиль; без них — только техническая нормализация.
    if fraction >= 0.004 and 0.08 <= luma <= 0.88:
        return "studio"
    return "technical"


def _base_grade(analysis: dict, key: str) -> dict:
    profile = PROFILES[key]
    p = dict(profile)
    skin = analysis.get("skin") or {}
    fraction = float(skin.get("fraction") or 0.0)
    skin_y = float(skin.get("luma") or 0.0)
    median = float(analysis.get("y_p50") or 0.0)
    p1 = float(analysis.get("y_p01") or 0.0)
    p5 = float(analysis.get("y_p05") or 0.0)
    p95 = float(analysis.get("y_p95") or 0.0)
    p99 = float(analysis.get("y_p99") or 0.0)
    clip_hi = float(analysis.get("clip_high") or 0.0)
    clip_lo = float(analysis.get("clip_low") or 0.0)
    saturation = float(analysis.get("saturation") or 0.0)
    spread = max(0.01, p95 - p5)

    # Экспозиция: по коже/тёплым тонам, если они есть, иначе по медиане.
    if fraction >= 0.004 and skin_y > 0.05:
        current = skin_y
        target = float(p["skin_target"])
    else:
        current = max(0.05, median)
        target = float(p["luma_target"])
    ev = math.log2(max(0.08, target) / max(0.04, current))
    ev = _clamp(ev, -0.45, 0.90)
    if clip_hi > 0.03:
        ev = min(ev, 0.08)
    brightness = int(round(_clamp(ev / 2.0 * 100.0, -30,
                                  float(p.get("max_brightness", 28)))))
    # Запас по светам: нельзя «вытянуть» лица ценой сожжённых стен и окон.
    highlight_cap = _clamp((0.93 - p95) * 100.0, -10.0, 30.0)
    if brightness > 0:
        brightness = min(brightness, int(round(highlight_cap)))

    contrast = (float(p["contrast_bias"])
                + (float(p["spread_target"]) - spread) * 35.0)
    contrast = int(round(_clamp(contrast, -16, 20)))

    highlight_risk = _clamp((p99 - 0.83) / 0.06, 0.0, 1.0)
    highlights = (float(p["highlights"])
                  - highlight_risk * float(p.get("hl_extra", 0.0))
                  - min(10.0, clip_hi * 100.0 * 2.0))
    highlights = int(round(_clamp(highlights, -55, 6)))

    shadows = float(p["shadows"])
    if p1 < 0.055:
        shadows += min(5.0, (0.055 - p1) * 150.0)
    if p5 > 0.16:
        shadows -= min(8.0, (p5 - 0.16) * 80.0)
    shadows = int(round(_clamp(shadows, 0, 32)))

    whites = (float(p["whites"])
              - highlight_risk * float(p.get("whites_extra", 0.0))
              - min(4.0, clip_hi * 100.0))
    whites = int(round(_clamp(whites, -25, 4)))

    blacks = float(p["blacks"])
    if clip_lo > 0.012:
        blacks += min(6.0, clip_lo * 100.0 * 2.0)
    if p5 > 0.17:
        blacks -= min(3.0, (p5 - 0.17) * 60.0)
    blacks = int(round(_clamp(blacks, -10, 8)))

    # Насыщенность: к спокойной студийной палитре, без «пластика».
    saturation_shift = (float(p["sat_target"]) - saturation) * 80.0
    saturation_shift = int(round(_clamp(saturation_shift, -16, 10)))

    gains = _rgb_gains(analysis.get("wb_rgb") or (), float(p["wb_amount"]))
    enhance = {key_name: 0 for key_name in cgrade.ENHANCE_PARAMS}
    enhance.update({
        "temperature": int(p["temp"]),
        "tint": int(p["tint"]),
        "saturation": saturation_shift,
        "brightness": brightness,
        "contrast": contrast,
        "highlights": highlights,
        "shadows": shadows,
        "whites": whites,
        "blacks": blacks,
    })
    studio = cstudio.fresh()
    if p.get("master"):
        studio["curves"]["master"] = [list(point) for point in p["master"]]
    for range_key, values in (p.get("hsl") or {}).items():
        studio["hsl"][range_key].update(values)
    return {
        "enhance": enhance,
        "wb_gains": gains,
        "studio": cstudio.clean(studio),
    }


def scale_grade(grade: dict, strength: float) -> dict:
    """Плавно ослабить готовую коррекцию до strength 0–100 %."""
    s = _clamp(float(strength) / 100.0, 0.0, 1.0)
    enhance = {key: int(round(int(grade.get("enhance", {}).get(key, 0) or 0) * s))
               for key in cgrade.ENHANCE_PARAMS}
    wb = grade.get("wb_gains")
    if wb:
        wb = tuple(round(1.0 + (float(value) - 1.0) * s, 5) for value in wb[:3])
        if all(abs(value - 1.0) < 0.0005 for value in wb):
            wb = None
    source = cstudio.clean(grade.get("studio"))
    studio = cstudio.fresh()
    for key in cstudio.WHEEL_KEYS:
        for channel in ("x", "y", "master"):
            studio["wheels"][key][channel] = round(
                float(source["wheels"][key][channel]) * s, 4)
    for key in cstudio.CURVE_KEYS:
        points = source["curves"][key]
        studio["curves"][key] = [
            [float(x), round(float(x) + (float(y) - float(x)) * s, 6)]
            for x, y in points
        ]
    for key in cstudio.HSL_KEYS:
        for field in ("hue", "saturation", "lightness"):
            studio["hsl"][key][field] = int(round(
                int(source["hsl"][key][field]) * s))
    return {
        "enhance": enhance,
        "wb_gains": wb,
        "studio": cstudio.clean(studio),
    }


def build_grade(analysis: dict, profile: str = "auto",
                strength: float = 100.0) -> dict:
    """Собрать коррекцию из анализа и выбранного профиля."""
    key = resolve_profile(analysis, profile)
    return scale_grade(_base_grade(analysis, key), strength)


def describe(analysis: dict, lang: str = "ru") -> list[str]:
    """Короткий разбор для панели «Авто» (русский/English)."""
    en = lang == "en"
    frames = int(analysis.get("frames") or 0)
    p50 = float(analysis.get("y_p50") or 0.0)
    p5 = float(analysis.get("y_p05") or 0.0)
    p95 = float(analysis.get("y_p95") or 0.0)
    clip_hi = float(analysis.get("clip_high") or 0.0)
    sat = float(analysis.get("saturation") or 0.0)
    rgb = analysis.get("wb_rgb") or [1.0, 1.0, 1.0]
    r, g, b = [float(v) for v in rgb]
    if r > g * 1.045 and r > b * 1.045:
        cast_ru, cast_en = "тёплый/оранжевый", "warm/orange"
    elif b > r * 1.045 and b > g * 1.03:
        cast_ru, cast_en = "холодный/синий", "cool/blue"
    elif g > max(r, b) * 1.035:
        cast_ru, cast_en = "зелёный", "green"
    elif r > g * 1.03 and b > g * 1.03:
        cast_ru, cast_en = "пурпурный", "magenta"
    else:
        cast_ru, cast_en = "близок к нейтральному", "near neutral"
    sat_ru = ("высокая" if sat > 0.34 else "спокойная" if sat > 0.18
              else "низкая")
    sat_en = ("high" if sat > 0.34 else "calm" if sat > 0.18 else "low")
    skin = analysis.get("skin") or {}
    fraction = float(skin.get("fraction") or 0.0)
    skin_y = float(skin.get("luma") or 0.0)
    lines = [
        (f"Кадров в анализе: {frames} · яркость: медиана {p50 * 100:.0f}%, "
         f"тёмные {p5 * 100:.0f}%, светлые {p95 * 100:.0f}% · "
         f"пересветы {clip_hi * 100:.1f}%."
         if not en else
         f"Frames analysed: {frames} · brightness: median {p50 * 100:.0f}%, "
         f"shadows {p5 * 100:.0f}%, highlights {p95 * 100:.0f}% · "
         f"clipping {clip_hi * 100:.1f}%."),
        (f"Цвет: средние тона — {cast_ru}; насыщенность {sat_ru}. "
         f"Тёплые/кожные тона: {fraction * 100:.1f}% кадра, яркость "
         f"{skin_y * 100:.0f}%."
         if not en else
         f"Colour: midtones are {cast_en}; saturation {sat_en}. "
         f"Warm/skin tones: {fraction * 100:.1f}% of frame, luma "
         f"{skin_y * 100:.0f}%."),
    ]
    rec = str(analysis.get("recommended") or "studio")
    lines.append((f"Рекомендация: {profile_title(rec, 'ru')}. "
                  "Можно выбрать другой профиль и силу, затем править руками."
                  if not en else
                  f"Recommendation: {profile_title(rec, 'en')}. "
                  "Choose another profile and strength, then refine manually."))
    return lines


def _normalized_colour(rgb) -> np.ndarray | None:
    try:
        values = np.asarray([float(v) for v in rgb[:3]], dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if values.size != 3 or float(values.min()) < 0.02:
        return None
    luma = 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]
    if luma < 0.03:
        return None
    return values / luma


def _reference_gains(source: dict, reference: dict) -> tuple[float, float, float] | None:
    """Множители, ведущие средний цвет ролика к среднему цвету эталона.

    Сначала сопоставляются средние тона, затем (если в обоих кадрах есть
    кожа/тёплые тона) 35 % поправки приходятся на их относительный цвет.
    Яркость отдельно ведёт тональная кривая, поэтому множители
    нормируются на единичную светлоту.
    """
    src = _normalized_colour(source.get("wb_rgb") or ())
    ref = _normalized_colour(reference.get("wb_rgb") or ())
    if src is None or ref is None:
        return None
    desired = np.clip(ref / src, 0.80, 1.30)
    s_skin = source.get("skin") or {}
    r_skin = reference.get("skin") or {}
    if (float(s_skin.get("fraction") or 0) >= 0.004
            and float(r_skin.get("fraction") or 0) >= 0.004):
        src_skin = _normalized_colour(s_skin.get("rgb") or ())
        ref_skin = _normalized_colour(r_skin.get("rgb") or ())
        if src_skin is not None and ref_skin is not None:
            skin_desired = np.clip(ref_skin / src_skin, 0.80, 1.30)
            desired = desired * 0.65 + skin_desired * 0.35
    # Небольшая демпфирующая поправка: эталон — ориентир, а не приказ
    # в точности повторить чужую экспозицию/цвет.
    desired = 1.0 + (desired - 1.0) * 0.35
    luma = 0.2126 * desired[0] + 0.7152 * desired[1] + 0.0722 * desired[2]
    if luma > 1e-6:
        desired = desired / luma
    desired = np.clip(desired, 0.80, 1.30)
    # Голубая подсветка стен на эталоне не должна превращать кожу в
    # пурпурную: зелёный канал держим не ниже синего (с небольшим запасом).
    if desired[2] > desired[1]:
        desired[1] = min(1.30, desired[2] * 0.985)
    if all(abs(float(v) - 1.0) < 0.006 for v in desired):
        return None
    return tuple(round(float(v), 5) for v in desired)  # type: ignore[return-value]


def _reference_tone_curve(source: dict, reference: dict,
                          damping: float = 0.72) -> list[list[float]]:
    """Кривая, которая ведёт тональный рисунок ролика к эталону.

    Семь опорных персентилей яркости дают плавное отображение тёмных,
    средних и светлых участков. Света эталона ограничены 0,975 и сжаты
    демпфером, чтобы не копировать пересветы и не «сжечь» кожу.
    """
    fields = ("y_p01", "y_p05", "y_p25", "y_p50", "y_p75", "y_p95", "y_p99")
    points: list[list[float]] = [[0.0, 0.0]]
    previous_y = 0.0
    for field in fields:
        x = _clamp(float(source.get(field) or 0.0), 0.0, 1.0)
        target = min(0.975, _clamp(float(reference.get(field) or 0.0), 0.0, 1.0))
        y = _clamp(x + (target - x) * damping, 0.0, 1.0)
        y = max(previous_y + 0.0005, y)
        y = min(y, 0.999)
        if points and x <= points[-1][0] + 0.0005:
            # Совпадающие персентили (например, много чисто чёрного) —
            # удерживаем последнюю точку, не ломая монотонность.
            points[-1][1] = max(points[-1][1], y)
            previous_y = points[-1][1]
            continue
        if x >= 0.9995:
            continue
        points.append([round(x, 5), round(y, 5)])
        previous_y = y
    # Верхняя точка: не выше 1.0 и правее предыдущей.
    points.append([1.0, 1.0])
    cleaned = cstudio.clean_curve(points)
    # clean_curve может отбросить внутренние точки при совпадении x;
    # результат всё равно монотонен и закреплён на 0/1.
    if len(cleaned) < 2:
        return [[0.0, 0.0], [1.0, 1.0]]
    return cleaned


def build_reference_grade(source: dict, reference: dict,
                          strength: float = 100.0) -> dict:
    """Коррекция ролика по эталонному фото/кадру (глобальный цвет и свет)."""
    enhance = {key: 0 for key in cgrade.ENHANCE_PARAMS}
    src_sat = float(source.get("saturation") or 0.0)
    ref_sat = float(reference.get("saturation") or 0.0)
    if ref_sat < 0.03:
        enhance["saturation"] = -100
    else:
        shift = (ref_sat - src_sat) * 80.0
        enhance["saturation"] = int(round(_clamp(shift, -25, 18)))
    studio = cstudio.fresh()
    studio["curves"]["master"] = _reference_tone_curve(source, reference)
    grade = {
        "enhance": enhance,
        "wb_gains": _reference_gains(source, reference),
        "studio": cstudio.clean(studio),
    }
    return scale_grade(grade, strength)


def describe_reference(source: dict, reference: dict,
                       lang: str = "ru") -> list[str]:
    """Короткое сравнение ролика и эталона для вкладки «АВТО»."""
    en = lang == "en"

    def tone_line(label_ru: str, label_en: str, item: dict) -> str:
        median = float(item.get("y_p50") or 0.0) * 100
        lo = float(item.get("y_p05") or 0.0) * 100
        hi = float(item.get("y_p95") or 0.0) * 100
        sat = float(item.get("saturation") or 0.0)
        if en:
            return (f"{label_en}: median {median:.0f}%, shadows {lo:.0f}%, "
                    f"highlights {hi:.0f}%, saturation {sat:.2f}.")
        return (f"{label_ru}: медиана {median:.0f}%, тени {lo:.0f}%, "
                f"светлые {hi:.0f}%, насыщенность {sat:.2f}.")

    src = tone_line("Ролик", "Clip", source)
    ref = tone_line("Эталон", "Reference", reference)
    ref_skin = reference.get("skin") or {}
    src_skin = source.get("skin") or {}
    skin_ref = float(ref_skin.get("fraction") or 0.0) * 100
    skin_src = float(src_skin.get("fraction") or 0.0) * 100
    if en:
        skin = (f"Warm/skin tones: clip {skin_src:.1f}%, reference {skin_ref:.1f}%. "
                "Tone curve, grey-world balance, skin-aware tint and saturation "
                "are matched globally. Adjust strength or refine manually.")
    else:
        skin = (f"Тёплые/кожные тона: ролик {skin_src:.1f}%, эталон {skin_ref:.1f}%. "
                "Тон, баланс белого, оттенок кожи и насыщенность подобраны "
                "глобально. Меняйте силу или доработайте руками.")
    return [ref, src, skin]


def selftest() -> str:
    try:
        h, w = 120, 200
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        gradient = 0.16 + 0.34 * yy / h
        dark_warm = np.zeros((h, w, 3), dtype=np.float32)
        dark_warm[..., 0] = gradient * 1.18
        dark_warm[..., 1] = gradient * 0.84
        dark_warm[..., 2] = gradient * 0.70
        # Тёплый «портретный» блок в центре.
        dark_warm[35:85, 70:130] = [0.55, 0.39, 0.32]
        analysis = analyze_frames([Image.fromarray(
            (np.clip(dark_warm, 0, 1) * 255).astype(np.uint8), "RGB")])
        assert analysis["frames"] == 1
        assert analysis["recommended"] in PROFILES
        assert analysis["y_p50"] < 0.45
        grade = build_grade(analysis, "auto", 100)
        assert cgrade.has_grading(grade["enhance"], grade["wb_gains"], grade["studio"])
        assert grade["enhance"]["brightness"] > 0, grade["enhance"]
        assert grade["wb_gains"] is not None
        assert grade["enhance"]["saturation"] < 0, grade["enhance"]
        zero = build_grade(analysis, "studio", 0)
        assert not cgrade.has_grading(zero["enhance"], zero["wb_gains"], zero["studio"])
        half = build_grade(analysis, "studio", 50)
        full = build_grade(analysis, "studio", 100)
        assert abs(half["enhance"]["brightness"] - full["enhance"]["brightness"] / 2) <= 1
        assert len(describe(analysis, "ru")) == 3
        assert len(describe(analysis, "en")) == 3
        for key in PROFILES:
            sample = build_grade(analysis, key, 100)
            chain = cgrade.build_color_filters(
                sample["enhance"], sample["wb_gains"], sample["studio"])
            assert chain, key
        reference = dict(analysis)
        reference.update({
            "y_p01": 0.09, "y_p05": 0.16, "y_p25": 0.31, "y_p50": 0.49,
            "y_p75": 0.64, "y_p95": 0.78, "y_p99": 0.88,
            "wb_rgb": [0.48, 0.46, 0.48], "saturation": 0.18,
            "skin": {"fraction": 0.2, "luma": 0.5, "rgb": [0.56, 0.45, 0.40]},
        })
        matched = build_reference_grade(analysis, reference, 100)
        assert cgrade.has_grading(matched["enhance"], matched["wb_gains"],
                                  matched["studio"])
        assert matched["wb_gains"] is not None
        assert matched["enhance"]["saturation"] < 0
        master = matched["studio"]["curves"]["master"]
        assert len(master) >= 5 and master[0][0] == 0 and master[-1][0] == 1
        assert any(abs(y - x) > 0.02 for x, y in master)
        matched_zero = build_reference_grade(analysis, reference, 0)
        assert not cgrade.has_grading(matched_zero["enhance"],
                                      matched_zero["wb_gains"],
                                      matched_zero["studio"])
        assert len(describe_reference(analysis, reference, "ru")) == 3
        assert len(describe_reference(analysis, reference, "en")) == 3
        return (f"Автоцвет: анализ {analysis['y_p50']:.2f}, "
                f"рекомендован «{profile_title(analysis['recommended'])}», "
                f"профилей {len(PROFILES)}; ок")
    except Exception as exc:                           # noqa: BLE001
        return f"Автоцвет: ОШИБКА ({exc})"
