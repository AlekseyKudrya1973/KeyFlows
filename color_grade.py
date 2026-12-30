"""Общая цветокоррекция для вкладок «Видео» и «Улучшение».

Только стандартная библиотека: этот модуль используют и обычный конвейер
video_core, и ускоритель upscale_core. Ползунки целые, от −100 до +100,
нейтраль — ноль. Белый баланс по пипетке хранится отдельно как три
множителя каналов (около 1.0), чтобы его можно было совместить с ручными
поправками.
"""
from __future__ import annotations

import color_studio as cstudio


# Порядок важен для старых пресетов и сохранённых настроек: первые восемь
# ключей существовали в KeyFlows 3.25. Яркость внутри так и называется
# brightness, но на экране это «Экспозиция».
ENHANCE_PARAMS = (
    "temperature", "tint", "saturation",
    "brightness", "contrast", "highlights", "shadows", "whites", "blacks",
    "red", "green", "blue",
)
ENHANCE_NAMES = (
    "Температура", "Оттенок", "Насыщенность",
    "Экспозиция", "Контрастность", "Подсветка", "Тени", "Белые", "Чёрные",
    "Красный", "Зелёный", "Синий",
)
ENHANCE_TITLES = dict(zip(ENHANCE_PARAMS, ENHANCE_NAMES))
COLOR_GROUP = ("temperature", "tint", "saturation")
LIGHT_GROUP = ("brightness", "contrast", "highlights", "shadows", "whites", "blacks")
CHANNEL_GROUP = ("red", "green", "blue")

# Подсказки — короткие, чтобы их можно было показать над ползунком.
ENHANCE_HINTS = {
    "temperature": "Температура: − холоднее (синее), + теплее (оранжевее).",
    "tint": "Оттенок: − зеленее, + пурпурнее. Обычно нужны единицы, не десятки.",
    "saturation": "Насыщенность: − спокойнее цвета, + сочнее.",
    "brightness": "Экспозиция: − темнее, + светлее. Шаг 1 ≈ 0,02 ступени.",
    "contrast": "Контрастность: − мягче, + резче разделяет свет и тени.",
    "highlights": "Подсветка: − вернуть детали в светлом, + усилить свет.",
    "shadows": "Тени: − глубже, + вытянуть детали из тёмного.",
    "whites": "Белые: − приглушить самые яркие участки, + сделать их чище.",
    "blacks": "Чёрные: − глубже тёмные, + чуть приподнять чёрный уровень.",
    "red": "Красный канал: − убрать, + добавить.",
    "green": "Зелёный канал: − убрать, + добавить.",
    "blue": "Синий канал: − убрать, + добавить.",
}


def _unit(value) -> float:
    """Целое значение ползунка в диапазоне —100…+100 → −1…+1."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 0
    number = max(-100, min(100, number))
    return number / 100.0


def _values(params: dict | None) -> dict[str, int]:
    source = params or {}
    result: dict[str, int] = {}
    for key in ENHANCE_PARAMS:
        try:
            result[key] = max(-100, min(100, int(source.get(key, 0) or 0)))
        except (TypeError, ValueError):
            result[key] = 0
    return result


def has_grading(params: dict | None, wb_gains=None, studio: dict | None = None) -> bool:
    values = _values(params)
    if any(values.values()):
        return True
    if bool(wb_gains and any(abs(float(g) - 1.0) > 0.0005 for g in wb_gains)):
        return True
    return cstudio.has_grade(studio)


def tone_points(params: dict | None) -> list[tuple[float, float]]:
    """Семь опорных точек общей кривой свет/тени/белые/чёрные.

    Кривая строится в диапазоне 0…1 и всегда строго возрастает: крайние
    сочетания ползунков не могут «сложить» её или перевернуть.
    """
    v = _values(params)
    shadows, highlights = _unit(v["shadows"]), _unit(v["highlights"])
    whites, blacks = _unit(v["whites"]), _unit(v["blacks"])
    contrast = _unit(v["contrast"])
    xs = (0.0, 0.125, 0.25, 0.5, 0.75, 0.875, 1.0)
    # Веса подобраны так, чтобы «Тени» и «Чёрные» работали внизу, а
    # «Подсветка» и «Белые» — ближе к верхнему концу. Суммарный подъём
    # оставляет запас до 1.0, поэтому светлые участки не сливаются заранее.
    ws = (0.55, 0.90, 1.00, 0.35, 0.00, 0.00, 0.00)
    wb = (1.00, 0.45, 0.12, 0.00, 0.00, 0.00, 0.00)
    wh = (0.00, 0.00, 0.00, 0.20, 0.80, 0.90, 0.45)
    ww = (0.00, 0.00, 0.00, 0.00, 0.25, 0.65, 1.00)
    ys: list[float] = []
    for i, x in enumerate(xs):
        y = (x + shadows * 0.110 * ws[i] + blacks * 0.070 * wb[i]
             + highlights * 0.075 * wh[i] + whites * 0.070 * ww[i])
        # Контрастность — плавная S-образная кривая с неподвижными 0 и 1.
        # Так она совместима с Topaz ffmpeg (там нет фильтра eq) и не
        # зажимает белое/чёрное раньше времени. k<0 мягче, k>0 контрастнее.
        k = 0.8 * contrast if contrast >= 0 else 1.2 * contrast
        y = y + k * y * (1.0 - y) * (2.0 * y - 1.0)
        y = max(0.0, min(1.0, y))
        if i:
            y = max(y, ys[-1] + 0.0005)
        ys.append(min(y, 1.0))
    # Последняя точка обязана остаться правее предпоследней.
    if ys[-1] <= ys[-2]:
        ys[-1] = min(1.0, ys[-2] + 0.0005)
    return list(zip(xs, ys))


def _tone_curve(params: dict | None) -> str:
    points = " ".join(f"{x:.3f}/{y:.3f}" for x, y in tone_points(params))
    return f"curves=all='{points}'"


def white_balance_gains(rgb) -> tuple[float, float, float] | None:
    """Подбирает множители, чтобы выбранная точка стала нейтральной.

    Яркость выбранного цвета сохраняется (веса Rec.709). Совсем тёмный
    пиксель нейтрализовать ненадёжно — в этом случае возвращается None.
    """
    try:
        r, g, b = (float(c) for c in rgb[:3])
    except (TypeError, ValueError):
        return None
    if r < 8.0 or g < 8.0 or b < 8.0:
        return None
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if y < 12.0:
        return None
    gains = tuple(max(0.35, min(2.0, y / c)) for c in (r, g, b))
    return gains  # type: ignore[return-value]


def clean_wb_gains(wb_gains) -> tuple[float, float, float] | None:
    if not wb_gains:
        return None
    try:
        values = tuple(float(v) for v in wb_gains[:3])
    except (TypeError, ValueError):
        return None
    if len(values) != 3 or any(v <= 0.05 or v > 4.0 for v in values):
        return None
    if all(abs(v - 1.0) < 0.0005 for v in values):
        return None
    return values  # type: ignore[return-value]


def build_color_filters(params: dict | None, wb_gains=None,
                        studio: dict | None = None) -> str:
    """Цепочка ffmpeg для цвета и света. Без изменений — пустая строка.

    Порядок: каналы/баланс белого → экспозиция → контраст и насыщенность →
    кривая светов/теней/белых/чёрных. Тот же порядок используется и в
    обычном Video-конвейере, и после tvai_up / Starlight.
    """
    v = _values(params)
    parts: list[str] = []
    wb = clean_wb_gains(wb_gains) or (1.0, 1.0, 1.0)
    temperature = _unit(v["temperature"])
    tint = _unit(v["tint"])
    r_gain = ((1.0 + v["red"] / 200.0) * (1.0 + 0.25 * temperature) * wb[0])
    g_gain = ((1.0 + v["green"] / 200.0) * (1.0 - 0.20 * tint) * wb[1])
    b_gain = ((1.0 + v["blue"] / 200.0) * (1.0 - 0.25 * temperature) * wb[2])
    # colorchannelmixer принимает коэффициенты только до 2.0.
    r_gain, g_gain, b_gain = (max(0.02, min(1.999, c))
                              for c in (r_gain, g_gain, b_gain))
    if any(abs(c - 1.0) > 0.0004 for c in (r_gain, g_gain, b_gain)):
        parts.append(f"colorchannelmixer=rr={r_gain:.4f}:gg={g_gain:.4f}:bb={b_gain:.4f}")

    if v["brightness"]:
        ev = v["brightness"] / 100.0 * 2.0
        parts.append(f"exposure=exposure={ev:.3f}:black=0")

    saturation = v["saturation"] / 100.0
    # Topaz ffmpeg не содержит eq, зато умеет huesaturation. Сдвиг −1…+1:
    # −1 убирает цвет, +1 усиливает насыщенность вдвое.
    if v["saturation"]:
        # strength=100 обязателен: по умолчанию ffmpeg берёт strength=1,
        # то есть действует лишь малая доля поправки (ползунок почти не работал).
        parts.append(f"huesaturation=saturation={saturation:.3f}:strength=100")

    if any(v[key] for key in ("contrast", "shadows", "highlights", "whites", "blacks")):
        parts.append(_tone_curve(v))
    advanced = cstudio.curve_filter(studio)
    if advanced:
        parts.append(advanced)
    return ",".join(parts)


def filter_summary(params: dict | None, wb_gains=None,
                   studio: dict | None = None) -> list[str]:
    """Короткие подписи включённых поправок — для строки состояния."""
    v = _values(params)
    names = []
    for key in ENHANCE_PARAMS:
        if v[key]:
            names.append(f"{ENHANCE_TITLES[key].lower()} {v[key]:+d}")
    if clean_wb_gains(wb_gains):
        names.append("баланс белого по точке")
    names.extend(cstudio.summary(studio))
    return names


def selftest() -> str:
    """Проверка математики без запуска ffmpeg."""
    try:
        neutral = build_color_filters({})
        assert neutral == "", neutral
        extreme = {key: 100 for key in ENHANCE_PARAMS}
        low = {key: -100 for key in ENHANCE_PARAMS}
        for sample in (extreme, low,
                       {"temperature": 100, "tint": -100, "brightness": 20,
                        "shadows": 15, "blacks": -10}):
            points = tone_points(sample)
            assert all(0.0 <= y <= 1.0 for _, y in points)
            assert all(points[i + 1][1] > points[i][1] for i in range(len(points) - 1))
            chain = build_color_filters(sample)
        assert "colorchannelmixer=" in chain and "curves=" in chain and "eq=" not in chain
        white = white_balance_gains((220, 180, 140))
        assert white and abs(white[0] - white[2]) > 0.01
        chain = build_color_filters({"temperature": 20, "brightness": 15, "whites": 25},
                                    white)
        assert "exposure=" in chain and "curves=" in chain
        for bad in ({}, None, (1, 0, 1)):
            assert clean_wb_gains(bad) is None
        return "Цветокоррекция: 12 параметров, кривая светов монотонна, баланс белого считается; ок"
    except Exception as exc:                            # noqa: BLE001
        return f"Цветокоррекция: ОШИБКА ({exc})"
