# -*- coding: utf-8 -*-
"""Контрольные графики цветокоррекции.

Гистограмма RGB, RGB Parade, яркостная волна, вектоскоп с целями 75 % и
линией кожи, плюс числовая сводка. Картинка строится по тому же кадру,
который показан в окне справа от шторки «до/после». Никакой отдельной
шкалы или «красивого» источника нет: это измерение реального результата.
"""
from __future__ import annotations

import math
import colorsys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


PANEL = "#171c24"
CARD = "#121821"
BORDER = "#2d3744"
TEXT = "#e8edf4"
SOFT = "#a9b9cd"
MUTED = "#8491a2"
DIM = "#5f6c7c"
ACCENT = "#e8801e"
FONT_DIR = Path(r"C:\Windows\Fonts")


@lru_cache(maxsize=24)
def _font(name: str, size: int):
    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        return ImageFont.load_default()


def _text(draw, xy, value, face, fill, anchor="la"):
    draw.text(xy, str(value), font=face, fill=fill, anchor=anchor)


def trace_image(values: np.ndarray, width: int, height: int,
                colour: tuple[int, int, int]) -> Image.Image:
    """Облако уровней по столбцам кадра — как след настоящего scope."""
    buckets = np.linspace(0, values.shape[1], width + 1).astype(int)
    density = np.zeros((height, width), dtype=np.float32)
    for i in range(width):
        start = buckets[i]
        stop = max(buckets[i + 1], start + 1)
        column = values[:, start:stop].reshape(-1)
        bins = np.clip(np.round(column / 255.0 * (height - 1)).astype(int),
                       0, height - 1)
        counts = np.bincount(bins, minlength=height).astype(np.float32)
        density[:, i] = counts[::-1]
    positive = density[density > 0]
    if not positive.size:
        return Image.new("RGBA", (width, height), (0, 0, 0, 0))
    norm = max(float(np.percentile(positive, 97)), 1.0)
    normed = np.log1p(density) / math.log1p(norm)
    normed = np.clip(normed, 0.0, 1.0) ** 0.72
    alpha_image = Image.fromarray((normed * 255.0).astype(np.uint8), "L")
    alpha_image = alpha_image.filter(ImageFilter.GaussianBlur(0.5))
    alpha = np.asarray(alpha_image, dtype=np.float32) / 255.0
    layer = np.zeros((height, width, 4), dtype=np.uint8)
    layer[..., 0], layer[..., 1], layer[..., 2] = colour
    layer[..., 3] = np.clip(alpha * 240.0, 0, 240).astype(np.uint8)
    return Image.fromarray(layer, "RGBA")


def _draw_dashed_line(draw, start, end, fill, width=1, dash=5, gap=5):
    x0, y0 = start
    x1, y1 = end
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist <= 0:
        return
    ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
    pos = 0.0
    while pos < dist:
        end_pos = min(pos + dash, dist)
        draw.line((x0 + ux * pos, y0 + uy * pos, x0 + ux * end_pos, y0 + uy * end_pos),
                  fill=fill, width=width)
        pos += dash + gap


def _scope_metrics(image: Image.Image) -> dict:
    """Числовая сводка по кадру: проценты яркости, клиппинг, насыщенность."""
    try:
        import color_auto as caut
        small = image.convert("RGB")
        if small.width > 480:
            small = small.resize(
                (480, max(1, round(small.height * 480 / small.width))),
                Image.Resampling.BILINEAR)
        return caut.analyze_frames([small])
    except Exception:                                  # noqa: BLE001
        return {}


def render_scope_board(image: Image.Image, width: int = 420, height: int = 850) -> Image.Image:
    """Гистограмма RGB, Parade, яркостная волна, вектоскоп и сводка чисел."""
    base = Image.new("RGBA", (width, height), (23, 28, 36, 255))
    draw = ImageDraw.Draw(base)
    arr = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0

    title = _font("seguisb.ttf", 12)
    small = _font("segoeui.ttf", 11)
    axis = _font("consola.ttf", 9)
    foot = _font("segoeui.ttf", 9)
    tag = _font("segoeui.ttf", 8)
    metrics = _scope_metrics(image)
    median = float(metrics.get("y_p50") or 0.0) * 100.0
    clip_low = float(metrics.get("clip_low") or 0.0) * 100.0
    clip_high = float(metrics.get("clip_high") or 0.0) * 100.0
    saturation = float(metrics.get("saturation") or 0.0)
    if not math.isfinite(saturation):
        saturation = 0.0
    wb = metrics.get("wb_rgb") or [0.0, 0.0, 0.0]
    skin = metrics.get("skin") or {}
    skin_fraction = float(skin.get("fraction") or 0.0) * 100.0
    skin_rgb = list(skin.get("rgb") or [0.0, 0.0, 0.0])
    skin_hue = None
    if skin_fraction >= 0.05:
        try:
            skin_hue = colorsys.rgb_to_hsv(*(max(0.0, min(1.0, float(v)))
                                            for v in skin_rgb[:3]))[0] * 360.0
        except (TypeError, ValueError):
            skin_hue = None

    # ── ГИСТОГРАММА RGB ─────────────────────────────────────────────
    h_top0, h_bottom0 = 0, 188
    draw.rounded_rectangle((0, h_top0, width, h_bottom0), radius=12,
                           fill=CARD, outline=BORDER, width=1)
    _text(draw, (16, h_top0 + 14), "ГИСТОГРАММА RGB", title, SOFT)
    _text(draw, (width - 16, h_top0 + 15), "частота уровней", small, MUTED, "ra")
    h_left, h_right = 44, width - 16
    h_top, h_bottom = h_top0 + 40, h_top0 + 136
    h_width, h_height = h_right - h_left, h_bottom - h_top
    for i in range(1, 4):
        yy = h_top + h_height * i / 4.0
        draw.line((h_left, yy, h_right, yy), fill=(39, 49, 61, 255), width=1)
    bins = max(32, min(160, h_width))
    peaks = {}
    for index in range(3):
        histogram, _edges = np.histogram(
            arr[:, :, index] * 255.0, bins=bins, range=(0.0, 255.0))
        positive = histogram[histogram > 0]
        peaks[index] = max(float(np.percentile(positive, 99.5)), 1.0) if positive.size else 1.0
    for index, colour in (
            (0, (255, 100, 104)),
            (1, (70, 220, 138)),
            (2, (89, 180, 255))):
        histogram, _edges = np.histogram(
            arr[:, :, index] * 255.0, bins=bins, range=(0.0, 255.0))
        values = np.sqrt(np.clip(histogram / peaks[index], 0.0, 1.0))
        xs = np.linspace(0.0, float(h_width - 1), bins)
        ys = h_height - values * (h_height - 1.0)
        layer = Image.new("RGBA", (h_width, h_height), (0, 0, 0, 0))
        layer_draw = ImageDraw.Draw(layer)
        points = [(float(x), float(y)) for x, y in zip(xs, ys)]
        layer_draw.polygon(
            [(0.0, float(h_height - 1))] + points + [(float(h_width - 1), float(h_height - 1))],
            fill=(colour[0], colour[1], colour[2], 34))
        layer_draw.line(points, fill=(colour[0], colour[1], colour[2], 225), width=1)
        base.alpha_composite(layer, (h_left, h_top))
    _text(draw, (h_left, h_bottom + 4), "0", axis, DIM, "la")
    _text(draw, (h_right, h_bottom + 4), "255", axis, DIM, "ra")
    _text(draw, (16, h_bottom0 - 22),
          (f"медиана {median:.0f}% · тени {clip_low:.1f}% · света {clip_high:.1f}% · "
           f"насыщ. {saturation:.2f}"), foot, MUTED, "la")

    # ── RGB PARADE ──────────────────────────────────────────────────
    p_top0, p_bottom0 = 196, 390
    draw.rounded_rectangle((0, p_top0, width, p_bottom0), radius=12,
                           fill=CARD, outline=BORDER, width=1)
    _text(draw, (16, p_top0 + 14), "RGB PARADE", title, SOFT)
    _text(draw, (width - 16, p_top0 + 15), "8 бит · Rec.709", small, MUTED, "ra")
    p_left, p_right, p_top, p_bottom = 44, width - 16, p_top0 + 40, p_bottom0 - 38
    p_width, p_height = p_right - p_left, p_bottom - p_top
    for i in range(5):
        yy = p_top + p_height * i / 4
        draw.line((p_left, yy, p_right, yy), fill=(39, 49, 61, 255), width=1)
        _text(draw, (p_left - 8, yy - 1), round(255 * (1 - i / 4)), axis, DIM, "rm")
    gap = 8
    channel_width = (p_width - gap * 2) // 3
    for index, colour, name, text_colour in (
            (0, (255, 100, 104), "R", "#ff7377"),
            (1, (70, 220, 138), "G", "#54db8c"),
            (2, (89, 180, 255), "B", "#63b8ff")):
        cx0 = p_left + index * (channel_width + gap)
        trace = trace_image(arr[:, :, index] * 255.0, channel_width, p_height, colour)
        base.alpha_composite(trace, (cx0, p_top))
        _text(draw, (cx0 + channel_width / 2, p_bottom + 18), name,
              _font("seguisb.ttf", 11), text_colour, "mm")
    draw.line((p_left, p_top, p_right, p_top), fill=(255, 105, 105, 78), width=1)
    draw.line((p_left, p_bottom - 1, p_right, p_bottom - 1), fill=(120, 155, 195, 55), width=1)

    # ── ЯРКОСТНАЯ ВОЛНА ─────────────────────────────────────────────
    w_top0, w_bottom0 = 398, 592
    draw.rounded_rectangle((0, w_top0, width, w_bottom0), radius=12,
                           fill=CARD, outline=BORDER, width=1)
    _text(draw, (16, w_top0 + 14), "ЯРКОСТНАЯ ВОЛНА", title, SOFT)
    _text(draw, (width - 16, w_top0 + 15), "Rec.709", small, MUTED, "ra")
    w_left, w_right = 44, width - 16
    w_top, w_bottom = w_top0 + 40, w_bottom0 - 26
    w_width, w_height = w_right - w_left, w_bottom - w_top
    for i in range(5):
        yy = w_top + w_height * i / 4
        draw.line((w_left, yy, w_right, yy), fill=(39, 49, 61, 255), width=1)
        _text(draw, (w_left - 8, yy - 1), round(255 * (1 - i / 4)), axis, DIM, "rm")
    luma = (arr @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)) * 255.0
    trace = trace_image(luma, w_width, w_height, (205, 219, 236))
    base.alpha_composite(trace, (w_left, w_top))
    draw.line((w_left, w_top, w_right, w_top), fill=(255, 105, 105, 60), width=1)

    # ── ВЕКТОСКОП ───────────────────────────────────────────────────
    v_top0 = 600
    draw.rounded_rectangle((0, v_top0, width, height), radius=12,
                           fill=CARD, outline=BORDER, width=1)
    _text(draw, (16, v_top0 + 14), "ВЕКТОСКОП", title, SOFT)
    _text(draw, (width - 16, v_top0 + 15), "насыщенность · оттенок", small, MUTED, "ra")
    vcx, vcy, vrad = width // 2, v_top0 + 128, 78
    draw.ellipse((vcx - vrad, vcy - vrad, vcx + vrad, vcy + vrad),
                 fill=(8, 12, 18, 255))
    for fraction in (0.25, 0.5, 0.75, 1.0):
        rad = vrad * fraction
        draw.ellipse((vcx - rad, vcy - rad, vcx + rad, vcy + rad),
                     outline=(145, 175, 205, 44 if fraction < 1 else 75), width=1)
    draw.line((vcx - vrad, vcy, vcx + vrad, vcy), fill=(140, 170, 200, 42), width=1)
    draw.line((vcx, vcy - vrad, vcx, vcy + vrad), fill=(140, 170, 200, 42), width=1)

    luma_ = arr @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    cb = (arr[:, :, 2] - luma_) / 1.8556
    cr = (arr[:, :, 0] - luma_) / 1.5748
    scale = vrad * 2.15
    size = vrad * 2 + 1
    gx = np.clip(np.round(cb * scale + vrad).astype(int), 0, size - 1)
    gy = np.clip(np.round(-cr * scale + vrad).astype(int), 0, size - 1)
    counts = np.zeros((size, size), dtype=np.float32)
    np.add.at(counts, (gy[::2, ::2].ravel(), gx[::2, ::2].ravel()), 1.0)
    positive = counts[counts > 0]
    if positive.size:
        norm = max(float(np.percentile(positive, 98)), 1.0)
        counts = np.sqrt(np.clip(counts / norm, 0.0, 1.0))
        density = Image.fromarray((counts * 255.0).astype(np.uint8), "L")
        density = density.filter(ImageFilter.GaussianBlur(1.0))
        alpha = np.asarray(density, dtype=np.float32) / 255.0
        cloud = np.zeros((size, size, 4), dtype=np.uint8)
        cloud[..., 0], cloud[..., 1], cloud[..., 2] = 174, 210, 255
        cloud[..., 3] = np.clip(alpha * 255.0, 0, 232).astype(np.uint8)
        base.alpha_composite(Image.fromarray(cloud, "RGBA"),
                             (int(vcx - vrad), int(vcy - vrad)))

    # Цели 75 % для основных цветов и линия кожи.
    for name, (rr, gg, bb) in (
            ("R", (0.75, 0.0, 0.0)), ("Y", (0.75, 0.75, 0.0)),
            ("G", (0.0, 0.75, 0.0)), ("C", (0.0, 0.75, 0.75)),
            ("B", (0.0, 0.0, 0.75)), ("M", (0.75, 0.0, 0.75))):
        yy_ = 0.2126 * rr + 0.7152 * gg + 0.0722 * bb
        cb_ = (bb - yy_) / 1.8556
        cr_ = (rr - yy_) / 1.5748
        px = vcx + cb_ * scale
        py = vcy - cr_ * scale
        draw.rectangle((px - 3, py - 3, px + 3, py + 3),
                       outline=(int(rr * 255), int(gg * 255), int(bb * 255), 190),
                       width=1)
        _text(draw, (px + 5, py - 4), name, tag, DIM, "la")
    angle = math.radians(123)
    sx = vcx + math.cos(angle) * vrad * 0.90
    sy = vcy - math.sin(angle) * vrad * 0.90
    _draw_dashed_line(draw, (vcx, vcy), (sx, sy), (255, 176, 111, 170), width=1)
    _text(draw, (sx - 10, sy - 12), "кожа", small, "#d99a66", "rm")
    _text(draw, (vcx, v_top0 + 38), "Cr", axis, DIM, "ma")
    _text(draw, (vcx + vrad + 7, vcy), "Cb", axis, DIM, "lm")
    hue_text = f"{skin_hue:.0f}°" if skin_hue is not None else "—"
    _text(draw, (16, height - 15),
          (f"тёплые/кожные {skin_fraction:.0f}% · тон {hue_text} · "
           f"RGB {wb[0] * 100:.0f}/{wb[1] * 100:.0f}/{wb[2] * 100:.0f}%"),
          foot, MUTED, "la")

    return base.convert("RGB")


def selftest() -> str:
    """Быстрая проверка, что графики строятся по кадру без исключений."""
    try:
        frame = Image.new("RGB", (160, 90), (40, 80, 130))
        board = render_scope_board(frame, 420, 850)
        assert board.size == (420, 850)
        return ("Цветоскопы: гистограмма RGB, Parade, волна, "
                "вектоскоп и сводка строятся; ок")
    except Exception as exc:                           # noqa: BLE001
        return f"Цветоскопы: ОШИБКА ({exc})"
