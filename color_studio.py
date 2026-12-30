# -*- coding: utf-8 -*-
"""Расширенная глобальная цветокоррекция KeyFlows.

Модуль не зависит от Tk и ffmpeg. Он хранит и проверяет параметры четырёх
цветовых колёс (тени, средние тона, света, смещение) и пользовательских
кривых, а затем превращает их в один фильтр кривых ffmpeg. Этот же фильтр
используется в предпросмотре и итоговом рендере, поэтому картинка не может
разойтись из-за двух разных формул.

Базовые двенадцать параметров и пипетка остаются в color_grade.py. Они
применяются первыми, расширенная ступень — сразу после них.
"""
from __future__ import annotations

import bisect
import copy
import math


WHEEL_KEYS = ("lift", "gamma", "gain", "offset")
WHEEL_TITLES = {
    "lift": ("ТЕНИ", "LIFT"),
    "gamma": ("СРЕДНИЕ ТОНА", "GAMMA"),
    "gain": ("СВЕТА", "GAIN"),
    "offset": ("СМЕЩЕНИЕ", "OFFSET"),
}
WHEEL_COLOUR_STRENGTH = 0.25
CURVE_KEYS = ("master", "r", "g", "b")
CURVE_TITLES = {
    "master": ("ОСНОВНАЯ КРИВАЯ", "ЯРКОСТЬ"),
    "r": ("КРАСНЫЙ", "R"),
    "g": ("ЗЕЛЁНЫЙ", "G"),
    "b": ("СИНИЙ", "B"),
}
CURVE_COLOURS = {
    "master": "#eef3fb",
    "r": "#ff7377",
    "g": "#54db8c",
    "b": "#63b8ff",
}
HSL_KEYS = ("red", "yellow", "green", "cyan", "blue", "magenta")
HSL_FLAGS = {
    "red": "r", "yellow": "y", "green": "g",
    "cyan": "c", "blue": "b", "magenta": "m",
}
HSL_TITLES = {
    "red": ("КРАСНЫЕ", "REDS"),
    "yellow": ("ЖЁЛТЫЕ", "YELLOWS"),
    "green": ("ЗЕЛЁНЫЕ", "GREENS"),
    "cyan": ("ГОЛУБЫЕ", "CYANS"),
    "blue": ("СИНИЕ", "BLUES"),
    "magenta": ("ПУРПУРНЫЕ", "MAGENTAS"),
}
HSL_COLOURS = {
    "red": "#ff6b6b", "yellow": "#e7d350", "green": "#57d47c",
    "cyan": "#4ccbd5", "blue": "#659fff", "magenta": "#d578ff",
}
FFMPEG_CURVE_POINTS = 65
MAX_CURVE_POINTS = 16


def default_curve() -> list[list[float]]:
    return [[0.0, 0.0], [1.0, 1.0]]


def fresh() -> dict:
    """Нейтральное состояние расширенной коррекции."""
    return {
        "wheels": {key: {"x": 0.0, "y": 0.0, "master": 0.0}
                   for key in WHEEL_KEYS},
        "curves": {key: default_curve() for key in CURVE_KEYS},
        "hsl": {key: {"hue": 0, "saturation": 0, "lightness": 0}
                for key in HSL_KEYS},
    }


def clone(grade: dict | None) -> dict:
    return copy.deepcopy(clean(grade))


def _number(value, default=0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _curve_is_diagonal(points) -> bool:
    if len(points) == 2 and all(abs(points[i][0] - points[i][1]) < 1e-6 for i in (0, 1)):
        return True
    coeffs = _curve_coeffs(points)
    return all(abs(eval_curve(points, x, coeffs) - x) < 8e-4
               for x in (0.125, 0.25, 0.5, 0.75, 0.875))


def clean_curve(points) -> list[list[float]]:
    """Проверяет точки кривой: x растёт, концы закреплены на 0 и 1."""
    raw = []
    if isinstance(points, (list, tuple)):
        for item in points:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            x, y = _number(item[0], math.nan), _number(item[1], math.nan)
            if not math.isfinite(x) or not math.isfinite(y):
                continue
            raw.append([_clamp(x, 0.0, 1.0), _clamp(y, 0.0, 1.0)])
    if len(raw) < 2:
        return default_curve()
    raw.sort(key=lambda p: p[0])
    unique: list[list[float]] = []
    for point in raw:
        if unique and abs(point[0] - unique[-1][0]) < 1e-5:
            unique[-1] = point
        else:
            unique.append(point)
    if len(unique) < 2:
        return default_curve()
    if unique[0][0] > 1e-4:
        unique.insert(0, [0.0, 0.0])
    else:
        unique[0][0] = 0.0
    if unique[-1][0] < 1.0 - 1e-4:
        unique.append([1.0, 1.0])
    else:
        unique[-1][0] = 1.0
    if len(unique) > MAX_CURVE_POINTS:
        # Сохраняем концы и равномерно прореживаем середину.
        inner = unique[1:-1]
        wanted = MAX_CURVE_POINTS - 2
        picked = []
        for i in range(wanted):
            index = int(round(i * (len(inner) - 1) / max(wanted - 1, 1)))
            candidate = inner[index]
            if candidate not in picked:
                picked.append(candidate)
        unique = [unique[0]] + picked + [unique[-1]]
        unique = unique[:MAX_CURVE_POINTS]
    return unique


def clean(data) -> dict:
    """Безопасно приводит сохранённые данные к актуальной структуре."""
    if not isinstance(data, dict):
        return fresh()
    out = fresh()
    wheels = data.get("wheels")
    if isinstance(wheels, dict):
        for key in WHEEL_KEYS:
            source = wheels.get(key)
            if isinstance(source, dict):
                out["wheels"][key] = {
                    "x": round(_clamp(_number(source.get("x")), -1.0, 1.0), 4),
                    "y": round(_clamp(_number(source.get("y")), -1.0, 1.0), 4),
                    "master": round(_clamp(_number(source.get("master")), -1.0, 1.0), 4),
                }
    curves = data.get("curves")
    if isinstance(curves, dict):
        for key in CURVE_KEYS:
            if key in curves:
                out["curves"][key] = clean_curve(curves.get(key))
    hsl = data.get("hsl")
    if isinstance(hsl, dict):
        for key in HSL_KEYS:
            source = hsl.get(key)
            if isinstance(source, dict):
                out["hsl"][key] = {
                    "hue": int(round(_clamp(_number(source.get("hue")), -180.0, 180.0))),
                    "saturation": int(round(_clamp(_number(source.get("saturation")), -100.0, 100.0))),
                    "lightness": int(round(_clamp(_number(source.get("lightness")), -100.0, 100.0))),
                }
    return out


def wheel_rgb(wheel: dict | None) -> tuple[float, float, float]:
    """Сколько добавить красному, зелёному и синему на этом колесе.

    Вправо — теплее (R растёт, B падает), вверх — зеленее (G растёт,
    R и B падают), вниз — пурпурнее. Яркость колеса добавляет поровну
    всем каналам. Сумма цветовых сдвигов равна нулю — яркость не уезжает.
    """
    source = wheel if isinstance(wheel, dict) else {}
    x = _clamp(_number(source.get("x")), -1.0, 1.0)
    y = _clamp(_number(source.get("y")), -1.0, 1.0)
    master = _clamp(_number(source.get("master")), -1.0, 1.0)
    s = WHEEL_COLOUR_STRENGTH
    red = s * (x - 0.5 * y + master)
    green = s * (y + master)
    blue = s * (-x - 0.5 * y + master)
    return red, green, blue


def wheel_from_rgb(red: float, green: float, blue: float) -> dict:
    """Обратный пересчёт колеса из трёх значений R/G/B.

    Модель колеса хранит x, y и master; три канала дают три уравнения.
    Преобразование линейное и обратимое, поэтому ввод чисел под колесом
    переводит ручку и яркость в то же самое положение. Значения за
    пределами модели обрезаются по x/y/master, а интерфейс затем показывает
    реально получившиеся R/G/B.
    """
    s = WHEEL_COLOUR_STRENGTH
    r = _number(red)
    g = _number(green)
    b = _number(blue)
    master = (r + g + b) / (3.0 * s)
    y = g / s - master
    x = r / s + 0.5 * y - master
    return {
        "x": _clamp(x, -1.0, 1.0),
        "y": _clamp(y, -1.0, 1.0),
        "master": _clamp(master, -1.0, 1.0),
    }


def _tone_weight(key: str, value: float) -> float:
    if key == "lift":
        return (1.0 - value) ** 2
    if key == "gamma":
        return 4.0 * value * (1.0 - value)
    if key == "gain":
        return value * value
    return 1.0


def apply_wheels_channel(value: float, channel: int, wheels: dict) -> float:
    """Провести один канал через четыре колеса."""
    v = _clamp(value, 0.0, 1.0)
    for key in WHEEL_KEYS:
        delta = wheel_rgb(wheels.get(key))[channel]
        weight = _tone_weight(key, v)
        v = _clamp(v + delta * weight, 0.0, 1.0)
    return v


def _curve_coeffs(points) -> list[float]:
    """Наклоны монотонного кубического сплайна (Fritsch–Carlson)."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    n = len(points)
    widths = [xs[i + 1] - xs[i] for i in range(n - 1)]
    slopes = []
    for i in range(n - 1):
        delta = (ys[i + 1] - ys[i]) / max(widths[i], 1e-12)
        slopes.append(delta)
    tangents = [0.0] * n
    tangents[0] = slopes[0]
    tangents[-1] = slopes[-1]
    for i in range(1, n - 1):
        if slopes[i - 1] * slopes[i] <= 0.0:
            tangents[i] = 0.0
        else:
            w1 = 2.0 * widths[i] + widths[i - 1]
            w2 = widths[i] + 2.0 * widths[i - 1]
            tangents[i] = (w1 + w2) / (w1 / slopes[i - 1] + w2 / slopes[i])
    return tangents


def eval_curve(points, x: float, coeffs=None) -> float:
    """Значение плавной кривой в точке x (0…1)."""
    points = clean_curve(points) if not isinstance(points, list) else points
    if len(points) == 2 and abs(points[0][1] - points[0][0]) < 1e-9 \
            and abs(points[1][1] - points[1][0]) < 1e-9:
        return _clamp(x, 0.0, 1.0)
    x = _clamp(x, 0.0, 1.0)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    tangents = coeffs if coeffs is not None else _curve_coeffs(points)
    idx = bisect.bisect_right(xs, x) - 1
    idx = max(0, min(idx, len(xs) - 2))
    h = xs[idx + 1] - xs[idx]
    if h <= 1e-12:
        return _clamp(ys[idx + 1], 0.0, 1.0)
    t = (x - xs[idx]) / h
    t2, t3 = t * t, t * t * t
    h00 = 2 * t3 - 3 * t2 + 1
    h10 = t3 - 2 * t2 + t
    h01 = -2 * t3 + 3 * t2
    h11 = t3 - t2
    value = (h00 * ys[idx] + h10 * h * tangents[idx]
             + h01 * ys[idx + 1] + h11 * h * tangents[idx + 1])
    return _clamp(value, 0.0, 1.0)


def build_tables(studio: dict | None) -> list[list[float]]:
    """Три таблицы значений (R, G, B) в общих точках 0…1."""
    grade = clean(studio)
    master = grade["curves"]["master"]
    master_coeffs = _curve_coeffs(master)
    channel_coeffs = {key: _curve_coeffs(grade["curves"][key]) for key in ("r", "g", "b")}
    tables: list[list[float]] = []
    for channel, key in enumerate(("r", "g", "b")):
        curve = grade["curves"][key]
        values = []
        for sample in range(FFMPEG_CURVE_POINTS):
            x = sample / (FFMPEG_CURVE_POINTS - 1)
            value = apply_wheels_channel(x, channel, grade["wheels"])
            value = eval_curve(master, value, master_coeffs)
            value = eval_curve(curve, value, channel_coeffs[key])
            values.append(_clamp(value, 0.0, 1.0))
        tables.append(values)
    return tables


def has_grade(studio: dict | None) -> bool:
    grade = clean(studio)
    for key in WHEEL_KEYS:
        wheel = grade["wheels"][key]
        if abs(wheel["x"]) > 1e-5 or abs(wheel["y"]) > 1e-5 or abs(wheel["master"]) > 1e-5:
            return True
    if any(not _curve_is_diagonal(grade["curves"][key]) for key in CURVE_KEYS):
        return True
    return any(any(abs(int(value)) > 0 for value in grade["hsl"][key].values())
               for key in HSL_KEYS)


def _curves_active(grade: dict) -> bool:
    for key in WHEEL_KEYS:
        wheel = grade["wheels"][key]
        if abs(wheel["x"]) > 1e-5 or abs(wheel["y"]) > 1e-5 or abs(wheel["master"]) > 1e-5:
            return True
    return any(not _curve_is_diagonal(grade["curves"][key]) for key in CURVE_KEYS)


def hsl_filter(studio: dict | None) -> str:
    """Поканальные HSL-поправки по шести диапазонам оттенка.

    Используется встроенный huesaturation ffmpeg: один проход на диапазон.
    У ffmpeg шесть групп: красные, жёлтые, зелёные, голубые, синие,
    пурпурные; к ним и привязаны ползунки.
    """
    grade = clean(studio)
    parts = []
    for key in HSL_KEYS:
        values = grade["hsl"][key]
        if not any(int(values[k]) for k in ("hue", "saturation", "lightness")):
            continue
        flags = HSL_FLAGS[key]
        parts.append(
            "huesaturation=colors=%s:hue=%.3f:saturation=%.4f:intensity=%.4f"
            % (flags, float(values["hue"]), values["saturation"] / 100.0,
               values["lightness"] / 100.0))
    return ",".join(parts)


def curve_filter(studio: dict | None) -> str:
    """Фильтр ffmpeg для расширенной ступени; пусто — ступень нейтральна.

    Сначала идут колёса и кривые (если они не нейтральны), затем HSL по
    цветовым диапазонам. Имя функции сохранено для совместимости с
    прежними сохранёнными настройками.
    """
    if not has_grade(studio):
        return ""
    grade = clean(studio)
    parts = []
    if _curves_active(grade):
        tables = build_tables(grade)
        curve_parts = []
        for key, values in zip(("r", "g", "b"), tables):
            samples = " ".join(
                f"{i / (FFMPEG_CURVE_POINTS - 1):.5f}/{value:.5f}"
                for i, value in enumerate(values))
            curve_parts.append(f"{key}='{samples}'")
        parts.append("curves=" + ":".join(curve_parts))
    hsl = hsl_filter(grade)
    if hsl:
        parts.append(hsl)
    return ",".join(parts)


def summary(studio: dict | None) -> list[str]:
    """Короткие подписи для строки плана/подсказки."""
    grade = clean(studio)
    items = []
    names = {"lift": "тени", "gamma": "средние тона",
             "gain": "света", "offset": "смещение"}
    for key in WHEEL_KEYS:
        wheel = grade["wheels"][key]
        if any(abs(wheel[x]) > 1e-5 for x in ("x", "y", "master")):
            items.append("колесо «%s»" % names[key])
    if any(not _curve_is_diagonal(grade["curves"][key]) for key in CURVE_KEYS):
        items.append("кривые")
    hsl_names = []
    for key in HSL_KEYS:
        values = grade["hsl"][key]
        if any(int(values[k]) for k in ("hue", "saturation", "lightness")):
            hsl_names.append(HSL_TITLES[key][0].lower())
    if hsl_names:
        items.append("HSL: " + ", ".join(hsl_names))
    return items


def reset_wheel(grade: dict, key: str) -> None:
    grade["wheels"][key] = {"x": 0.0, "y": 0.0, "master": 0.0}


def selftest() -> str:
    """Проверка математики без запуска ffmpeg и без файлов."""
    try:
        empty = fresh()
        assert not has_grade(empty)
        assert curve_filter(empty) == ""
        # Нейтральные колёса не меняют ни один канал.
        for channel in range(3):
            for x in (0.0, 0.25, 0.5, 0.75, 1.0):
                assert abs(apply_wheels_channel(x, channel, empty["wheels"]) - x) < 1e-9
        # Яркость «Тени» поднимает тёмное заметнее светлого.
        grade = fresh()
        grade["wheels"]["lift"]["master"] = 0.8
        assert apply_wheels_channel(0.1, 0, grade["wheels"]) > 0.1
        assert apply_wheels_channel(0.9, 0, grade["wheels"]) - 0.9 < 0.1
        # Цветовой пак не меняет общую яркость в средней точке.
        grade = fresh()
        grade["wheels"]["gamma"] = {"x": 0.4, "y": -0.3, "master": 0.0}
        delta = wheel_rgb(grade["wheels"]["gamma"])
        assert abs(sum(delta)) < 1e-9
        # R/G/B под колесом — полноценный обратный ввод в x/y/master.
        for probe in (
                {"x": 0.0, "y": 0.0, "master": 0.0},
                {"x": 0.4, "y": -0.3, "master": 0.0},
                {"x": -0.25, "y": 0.6, "master": -0.15}):
            back = wheel_from_rgb(*wheel_rgb(probe))
            assert all(abs(back[key] - probe[key]) < 1e-6 for key in probe), (probe, back)
        assert wheel_from_rgb(9.0, 0.0, -9.0)["master"] <= 1.0
        assert wheel_from_rgb(9.0, 0.0, -9.0)["master"] >= -1.0
        # Кривая поднимает средние тона, фильтр приобретает три канала.
        grade = fresh()
        grade["curves"]["master"] = [[0.0, 0.0], [0.5, 0.65], [1.0, 1.0]]
        assert eval_curve(grade["curves"]["master"], 0.5) > 0.64
        assert has_grade(grade)
        f = curve_filter(grade)
        assert f.startswith("curves=r='") and ":g='" in f and ":b='" in f
        tables = build_tables(grade)
        assert len(tables) == 3 and all(len(t) == FFMPEG_CURVE_POINTS for t in tables)
        assert all(0.0 <= v <= 1.0 for t in tables for v in t)
        # Очистка кривой: концы закрепляются, мусор не ломает программу.
        fixed = clean({"curves": {"master": [[0.2, 0.3], [0.7, 0.9]]}})
        pts = fixed["curves"]["master"]
        assert pts[0][0] == 0.0 and pts[-1][0] == 1.0 and len(pts) == 4
        assert not has_grade(clean(None))
        assert clone(grade) == clean(grade) and clone(grade) is not grade
        # HSL по диапазонам: включается и строит отдельный фильтр, не трогая кривые.
        hsl_only = fresh()
        hsl_only["hsl"]["green"] = {"hue": -12, "saturation": -20, "lightness": 5}
        assert has_grade(hsl_only) and _curves_active(hsl_only) is False
        hsl_f = curve_filter(hsl_only)
        assert hsl_f.startswith("huesaturation=colors=g:") and "curves=" not in hsl_f
        assert "hue=-12.000" in hsl_f and "saturation=-0.2000" in hsl_f
        combined = fresh()
        combined["curves"]["master"] = [[0.0, 0.0], [0.5, 0.58], [1.0, 1.0]]
        combined["hsl"]["blue"] = {"hue": 10, "saturation": 15, "lightness": -5}
        combined_f = curve_filter(combined)
        assert "curves=" in combined_f and combined_f.rstrip().endswith("intensity=-0.0500")
        assert clean({"hsl": {"red": {"hue": 999, "saturation": -999, "lightness": 999}}} )["hsl"]["red"] == {
            "hue": 180, "saturation": -100, "lightness": 100}
        return ("Цветокоррекция+: 4 колеса, 4 кривые, HSL по 6 диапазонам, "
                "фильтр ffmpeg строится; ок")
    except Exception as exc:                           # noqa: BLE001
        return f"Цветокоррекция+: ОШИБКА ({exc})"
