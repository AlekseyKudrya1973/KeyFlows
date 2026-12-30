# -*- coding: utf-8 -*-
"""Готовые цветовые пресеты KeyFlows.

Каждый пресет — полная настройка: 12 быстрых параметров, колёса, кривые и
HSL. Значения подобраны как отправная точка для обычного SDR-видео Rec.709.
"""
from __future__ import annotations

import color_grade as cgrade
import color_studio as cstudio


def _look(*, basic=None, wheels=None, curves=None, hsl=None) -> dict:
    params = {key: 0 for key in cgrade.ENHANCE_PARAMS}
    params.update(basic or {})
    studio = cstudio.fresh()
    for key, values in (wheels or {}).items():
        studio["wheels"][key].update(values)
    for key, points in (curves or {}).items():
        studio["curves"][key] = [list(p) for p in points]
    for key, values in (hsl or {}).items():
        studio["hsl"][key].update(values)
    return {
        "enhance": params,
        "wb_gains": None,
        "studio": cstudio.clean(studio),
    }


BUILTIN_PRESETS: dict[str, dict] = {
    "Естественный портрет": _look(
        basic={"temperature": -6, "tint": 2, "saturation": 3, "brightness": 8,
               "contrast": 3, "highlights": -2, "shadows": 4},
        wheels={
            "lift": {"x": -0.08, "y": 0.04, "master": 0.02},
            "gamma": {"x": 0.04, "y": -0.01, "master": 0.06},
            "gain": {"x": -0.02, "y": 0.01, "master": -0.01},
        },
        curves={
            "master": [[0.0, 0.0], [0.2, 0.21], [0.5, 0.55],
                       [0.8, 0.84], [1.0, 1.0]],
            "b": [[0.0, 0.01], [0.25, 0.26], [0.75, 0.75], [1.0, 1.0]],
        },
        hsl={"green": {"hue": -6, "saturation": -8, "lightness": 0}},
    ),
    "Тёплое кино": _look(
        basic={"temperature": 10, "tint": 1, "saturation": 6, "brightness": 4,
               "contrast": 12, "highlights": -6, "shadows": -3,
               "whites": 3, "blacks": -8},
        wheels={
            "lift": {"x": -0.12, "y": 0.06, "master": -0.02},
            "gamma": {"x": 0.10, "y": -0.04, "master": 0.04},
            "gain": {"x": 0.12, "y": -0.02, "master": 0.02},
            "offset": {"x": 0.03, "y": -0.01, "master": 0.0},
        },
        curves={
            "master": [[0.0, 0.0], [0.18, 0.16], [0.5, 0.52],
                       [0.82, 0.88], [1.0, 1.0]],
            "b": [[0.0, 0.01], [0.3, 0.27], [0.7, 0.72], [1.0, 0.98]],
        },
        hsl={
            "red": {"hue": -3, "saturation": 4, "lightness": 2},
            "blue": {"hue": -10, "saturation": -12, "lightness": -5},
            "green": {"hue": -12, "saturation": -18, "lightness": 0},
        },
    ),
    "Холодный триллер": _look(
        basic={"temperature": -14, "tint": -1, "saturation": -6, "brightness": 2,
               "contrast": 15, "highlights": -4, "shadows": -6, "blacks": -10},
        wheels={
            "lift": {"x": -0.15, "y": 0.10, "master": -0.03},
            "gamma": {"x": -0.05, "y": 0.02, "master": 0.02},
            "gain": {"x": -0.06, "y": 0.04, "master": 0.0},
        },
        curves={
            "master": [[0.0, 0.0], [0.16, 0.13], [0.5, 0.51],
                       [0.82, 0.89], [1.0, 1.0]],
            "r": [[0.0, 0.0], [0.4, 0.37], [0.75, 0.77], [1.0, 1.0]],
        },
        hsl={
            "blue": {"hue": -8, "saturation": -8, "lightness": -4},
            "cyan": {"hue": -10, "saturation": -10, "lightness": 0},
            "yellow": {"hue": 6, "saturation": -18, "lightness": 0},
        },
    ),
    "Яркий для YouTube": _look(
        basic={"temperature": 0, "tint": 0, "saturation": 12, "brightness": 11,
               "contrast": 5, "highlights": -4, "shadows": 8, "whites": 2,
               "blacks": 1},
        wheels={
            "lift": {"x": 0.0, "y": 0.0, "master": 0.05},
            "gamma": {"x": 0.01, "y": 0.01, "master": 0.10},
            "gain": {"x": 0.0, "y": 0.0, "master": 0.02},
        },
        curves={
            "master": [[0.0, 0.0], [0.22, 0.24], [0.5, 0.57],
                       [0.8, 0.86], [1.0, 1.0]],
        },
    ),
    "Мягкий плёночный": _look(
        basic={"temperature": 6, "tint": 1, "saturation": -3, "brightness": 3,
               "contrast": -10, "highlights": -6, "shadows": 10, "whites": -3,
               "blacks": 12},
        wheels={
            "lift": {"x": 0.06, "y": -0.02, "master": 0.08},
            "gamma": {"x": 0.03, "y": -0.01, "master": 0.02},
            "gain": {"x": 0.02, "y": 0.0, "master": -0.04},
        },
        curves={
            "master": [[0.0, 0.05], [0.2, 0.22], [0.5, 0.53],
                       [0.8, 0.80], [1.0, 0.96]],
            "b": [[0.0, 0.04], [0.3, 0.30], [0.8, 0.77], [1.0, 0.97]],
        },
        hsl={
            "yellow": {"hue": -4, "saturation": -8, "lightness": 0},
            "blue": {"hue": -2, "saturation": -10, "lightness": -2},
        },
    ),
    "Ретро-плёнка": _look(
        basic={"temperature": 13, "tint": 3, "saturation": -2, "brightness": 3,
               "contrast": 4, "highlights": -4, "shadows": 7, "whites": -2,
               "blacks": 9, "red": 3, "blue": -4},
        wheels={
            "lift": {"x": 0.05, "y": -0.02, "master": 0.05},
            "gamma": {"x": 0.06, "y": 0.01, "master": 0.03},
            "gain": {"x": 0.05, "y": -0.01, "master": -0.02},
        },
        curves={
            "master": [[0.0, 0.04], [0.2, 0.23], [0.5, 0.54],
                       [0.82, 0.82], [1.0, 0.97]],
            "r": [[0.0, 0.03], [0.5, 0.52], [1.0, 1.0]],
            "b": [[0.0, 0.01], [0.4, 0.37], [1.0, 0.95]],
        },
        hsl={
            "yellow": {"hue": -6, "saturation": 8, "lightness": 3},
            "green": {"hue": -12, "saturation": -18, "lightness": 0},
            "blue": {"hue": -8, "saturation": -15, "lightness": -3},
        },
    ),
    "Ч/Б контраст": _look(
        basic={"saturation": -100, "brightness": 2, "contrast": 14,
               "highlights": -2, "shadows": 3, "blacks": -6},
        wheels={
            "lift": {"x": 0.0, "y": 0.0, "master": -0.02},
            "gamma": {"x": 0.0, "y": 0.0, "master": 0.08},
        },
        curves={
            "master": [[0.0, 0.0], [0.18, 0.14], [0.5, 0.52],
                       [0.82, 0.90], [1.0, 1.0]],
        },
    ),
    "Тёплый закат": _look(
        basic={"temperature": 18, "tint": 4, "saturation": 10, "brightness": 5,
               "contrast": 8, "highlights": -5, "shadows": -2, "whites": 2,
               "blacks": -4},
        wheels={
            "lift": {"x": 0.05, "y": 0.0, "master": 0.02},
            "gamma": {"x": 0.12, "y": -0.05, "master": 0.04},
            "gain": {"x": 0.15, "y": -0.04, "master": 0.0},
        },
        curves={
            "master": [[0.0, 0.0], [0.2, 0.19], [0.5, 0.54],
                       [0.8, 0.86], [1.0, 1.0]],
        },
        hsl={
            "red": {"hue": 4, "saturation": 8, "lightness": 2},
            "yellow": {"hue": -6, "saturation": 10, "lightness": 3},
            "blue": {"hue": -8, "saturation": -10, "lightness": -3},
        },
    ),
}

BUILTIN_PRESET_LABELS_EN = {
    "Естественный портрет": "Natural portrait",
    "Тёплое кино": "Warm cinema",
    "Холодный триллер": "Cold thriller",
    "Яркий для YouTube": "Bright YouTube",
    "Мягкий плёночный": "Soft film",
    "Ретро-плёнка": "Retro film",
    "Ч/Б контраст": "B&W contrast",
    "Тёплый закат": "Warm sunset",
}


def preset_names(lang: str = "ru") -> list[str]:
    if lang == "en":
        return [BUILTIN_PRESET_LABELS_EN.get(name, name) for name in BUILTIN_PRESETS]
    return list(BUILTIN_PRESETS)


def resolve(name: str) -> tuple[str, dict] | None:
    """Найти готовый пресет по русскому или английскому названию."""
    if name in BUILTIN_PRESETS:
        return name, BUILTIN_PRESETS[name]
    for key, label in BUILTIN_PRESET_LABELS_EN.items():
        if name == label:
            return key, BUILTIN_PRESETS[key]
    return None


def selftest() -> str:
    try:
        seen = set()
        for name, grade in BUILTIN_PRESETS.items():
            assert name not in seen
            seen.add(name)
            assert cgrade.has_grading(grade["enhance"], grade["wb_gains"], grade["studio"])
            assert grade["enhance"]["temperature"] >= -100
            f = cgrade.build_color_filters(grade["enhance"], grade["wb_gains"], grade["studio"])
            assert f and ("curves=" in f or "huesaturation=" in f)
            assert cstudio.has_grade(grade["studio"])
        assert len(BUILTIN_PRESETS) >= 8
        assert resolve("Warm cinema") and resolve("Warm cinema")[0] == "Тёплое кино"
        return f"Готовые пресеты: {len(BUILTIN_PRESETS)} шт., все строят фильтр; ок"
    except Exception as exc:                           # noqa: BLE001
        return f"Готовые пресеты: ОШИБКА ({exc})"
