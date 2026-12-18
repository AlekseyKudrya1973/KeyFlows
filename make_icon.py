"""Значок KeyFlows: оранжевый квадрат с монограммой «KF» и звуковой волной.

Рисуется в 4 раза крупнее и уменьшается — так края получаются гладкими.
Под мелкие размеры рисунок проще, иначе получается «каша»:
    до 32 px  — только «KF» (волну там не видно);
    от 32 px  — «KF» и волна под буквами (программа делает звук и видео).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = 256
OUT = Path(__file__).resolve().parent / "icon.ico"
BARS = (0.22, 0.44, 0.62, 0.44, 0.22)          # высоты полос волны


def _font(pixels: int):
    """Жирный шрифт с буквами «KF»; если такого нет — любой из запасных."""
    names = ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf",
             "DejaVuSans-Bold.ttf", "DejaVuSans.ttf")
    for name in names:
        for folder in (Path("C:/Windows/Fonts"), None):
            try:
                path = name if folder is None else folder / name
                return ImageFont.truetype(str(path), pixels)
            except OSError:
                continue
    return ImageFont.load_default()


def _plate(size: int) -> Image.Image:
    """Оранжевая плашка с градиентом и скруглёнными углами."""
    grad = Image.new("RGBA", (size, size))
    top, bottom = (242, 154, 60), (209, 106, 18)
    for y in range(size):
        t = y / (size - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
        ImageDraw.Draw(grad).line([(0, y), (size, y)], fill=color)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1],
                                           radius=size // 4, fill=255)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    return img


def _text(d: ImageDraw.ImageDraw, box: list[float], text: str, font,
          color=(255, 255, 255, 255)) -> None:
    """Поставить текст по центру указанной рамки."""
    left, top, right, bottom = box
    bounds = d.textbbox((0, 0), text, font=font)
    tw, th = bounds[2] - bounds[0], bounds[3] - bounds[1]
    x = (left + right) / 2 - tw / 2 - bounds[0]
    y = (top + bottom) / 2 - th / 2 - bounds[1]
    d.text((x, y), text, font=font, fill=color)


def _wave(d: ImageDraw.ImageDraw, cx: float, cy: float, size: float,
          width: float, gap: float, color=(255, 255, 255, 255)) -> None:
    """Короткая звуковая волна под буквами: пять скруглённых полос."""
    total = len(BARS) * width + (len(BARS) - 1) * gap
    x0 = cx - total / 2
    for i, k in enumerate(BARS):
        height = size * k
        x = x0 + i * (width + gap)
        d.rounded_rectangle([x, cy - height / 2, x + width, cy + height / 2],
                            radius=width / 2, fill=color)


def make(size: int) -> Image.Image:
    """Значок нужного размера: плашка, «KF» и (крупно) волна."""
    S = 4
    n = size * S
    img = _plate(n)
    d = ImageDraw.Draw(img)
    big = size >= 32

    if big:
        letters_box = [n * 0.05, n * 0.08, n * 0.95, n * 0.64]
        font = _font(int(n * 0.44))
    else:
        letters_box = [n * 0.02, n * 0.02, n * 0.98, n * 0.98]
        font = _font(int(n * 0.60))
    _text(d, letters_box, "KF", font)

    if big:
        _wave(d, n / 2, n * 0.81, n * 0.26,
              width=max(2, n * 0.058), gap=n * 0.042)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    sizes = [16, 24, 32, 48, 64, 128, 256]
    big = make(SIZE)
    big.save(OUT, sizes=[(s, s) for s in sizes])
    big.save(Path(__file__).resolve().parent / "icon.png")
    print("готово:", OUT, OUT.stat().st_size, "Б")
