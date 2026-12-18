# -*- coding: utf-8 -*-
"""Логотип KeyFlows для окна «Справка».

Устроен как логотип TransFormator (logo.py): живой морф трёх символов по кругу.
Свои символы — по смыслу программы:

    звуковая волна (звук) -> шестерёнка (обработка) -> кинолента (видео)

Windows не умеет анимировать значки на рабочем столе, поэтому «живой» морф
показывается внутри программы, в шапке справки.
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

ACCENT = (232, 128, 42)          # оранжевый, как всё оформление
ACCENT_DARK = (201, 106, 26)
WHITE = (255, 255, 255)
FILM = (201, 106, 26)            # лента чуть темнее, чтобы отличалась в морфе

# высоты полос звуковой волны — как на значке программы
WAVE = (0.18, 0.34, 0.56, 0.74, 0.56, 0.34, 0.18)


# ------------------------------------------------------------- геометрия ---

def gear_polygon(cx: float, cy: float, r: float, teeth: int = 10,
                 phase: float = 0.0) -> list[tuple[float, float]]:
    """Точки контура шестерёнки (зубцы + впадины)."""
    tooth_h = r * 0.20
    step = 2 * math.pi / teeth
    pts: list[tuple[float, float]] = []
    for i in range(teeth):
        a = phase + i * step
        pts.append((cx + (r + tooth_h) * math.cos(a - step * 0.22),
                    cy + (r + tooth_h) * math.sin(a - step * 0.22)))
        pts.append((cx + (r + tooth_h) * math.cos(a + step * 0.22),
                    cy + (r + tooth_h) * math.sin(a + step * 0.22)))
        pts.append((cx + r * 0.93 * math.cos(a + step * 0.36),
                    cy + r * 0.93 * math.sin(a + step * 0.36)))
        pts.append((cx + r * 0.93 * math.cos(a + step * 0.64),
                    cy + r * 0.93 * math.sin(a + step * 0.64)))
    return pts


def draw_gear(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float,
              teeth: int = 10, color=WHITE, width: int = 0,
              hole: float = 0.0, phase: float = 0.0) -> None:
    """Шестерёнка заливкой (width=0) или контуром."""
    pts = gear_polygon(cx, cy, r, teeth, phase)
    if width:
        d.polygon(pts, outline=color, width=width)
    else:
        d.polygon(pts, fill=color)
    if hole:
        h = r * hole
        if width:
            d.ellipse([cx - h, cy - h, cx + h, cy + h], outline=color, width=width)
        else:
            d.ellipse([cx - h, cy - h, cx + h, cy + h], fill=(0, 0, 0, 0))


def draw_wave(d: ImageDraw.ImageDraw, cx: float, cy: float, size: float,
              scale: float = 1.0, color=ACCENT, alpha: int = 255) -> None:
    """Звуковая волна: семь скруглённых полос, как на значке программы."""
    col = tuple(color) + (alpha,) if len(color) == 3 else color
    width = max(2, int(size * 0.075 * scale))
    gap = max(2, int(size * 0.042 * scale))
    total = len(WAVE) * width + (len(WAVE) - 1) * gap
    x0 = cx - total / 2
    for i, k in enumerate(WAVE):
        height = max(3, int(size * 0.62 * k * scale))
        x = x0 + i * (width + gap)
        d.rounded_rectangle([x, cy - height / 2, x + width, cy + height / 2],
                            radius=width / 2, fill=col)


def draw_film(d: ImageDraw.ImageDraw, box, color=FILM, holes=4,
              hole_color=WHITE, radius_ratio: float = 0.10,
              hole_ratio: float = 0.10, frame_line: bool = True) -> None:
    """Кинолента: прямоугольник с дырками по краям и рамкой кадра."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    r = min(w, h) * radius_ratio
    d.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=color)
    hw = max(1, int(w * hole_ratio))
    hh = hw * 1.25
    gap = (h - holes * hh) / (holes + 1)
    for i in range(holes):
        cy = y0 + gap * (i + 1) + hh * i + hh / 2
        for cx in (x0 + hw * 1.1, x1 - hw * 2.1):
            d.rounded_rectangle([cx, cy - hh / 2, cx + hw, cy + hh / 2],
                                radius=hw * 0.35, fill=hole_color)
    if frame_line:
        inset_x = hw * 4.0
        d.rounded_rectangle([x0 + inset_x, y0 + h * 0.12, x1 - inset_x, y1 - h * 0.12],
                            radius=r * 0.7, outline=hole_color,
                            width=max(1, int(w * 0.02)))


# ---------------------------------------------------------------- морф ---

def _shape(kind: str, size: int, k: float) -> Image.Image:
    """Один символ логотипа. k — насколько он «проявлен» (0..1)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    alpha = int(255 * max(0.0, min(1.0, k)))
    if alpha <= 0:
        return img
    scale = 0.82 + 0.18 * min(1.0, k)                  # входящий чуть подрастает
    cx = cy = size / 2
    if kind == "wave":
        draw_wave(d, cx, cy, size * 0.92, scale=scale, color=ACCENT, alpha=alpha)
    elif kind == "gear":
        r = size * 0.30 * scale
        draw_gear(d, cx, cy, r, teeth=10, color=ACCENT + (alpha,),
                  hole=0.42, phase=(1 - k) * math.pi / 8)
    else:                                              # film
        w = size * 0.78 * scale
        h = size * 0.46 * scale
        draw_film(d, [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2],
                  color=FILM + (alpha,), holes=4,
                  hole_color=(255, 255, 255, alpha), hole_ratio=0.085,
                  radius_ratio=0.16)
    return img


SHAPES = ["wave", "gear", "film"]


def morph_frame(t: float, size: int) -> Image.Image:
    """Кадр анимации. t в [0,3): 0-1 волна→шестерёнка, 1-2 →лента, 2-3 →волна."""
    t = t % 3.0
    stage = int(t)
    k = t - stage
    a, b = SHAPES[stage], SHAPES[(stage + 1) % 3]
    img = _shape(a, size, 1 - k)
    img.alpha_composite(_shape(b, size, k))
    return img


def morph_frames(n: int = 28, size: int = 140) -> list[Image.Image]:
    """Все кадры по кругу (безшовно): волна → шестерёнка → кинолента → …"""
    return [morph_frame(i * 3.0 / n, size) for i in range(n)]


def contact_sheet(n: int = 9, size: int = 120) -> Image.Image:
    """Полотно для проверки глазами: n кадров подряд."""
    frames = morph_frames(n, size)
    sheet = Image.new("RGB", (size * n, size), (30, 33, 39))
    for i, f in enumerate(frames):
        sheet.paste(f, (i * size, 0), f)
    return sheet


if __name__ == "__main__":
    from pathlib import Path

    here = Path(__file__).resolve().parent
    contact_sheet(9, 120).save(here / "_shots_morph.png")
    print("готово:", here / "_shots_morph.png")
