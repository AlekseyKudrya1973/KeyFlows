# -*- coding: utf-8 -*-
"""Локальный подбор цвета по эталону с приоритетом человека.

Модуль делает две связанные вещи:

1. анализ ролика/эталонов по трём областям — кожа, человек, фон;
2. подготовка двух ступеней коррекции (фон и человек) и мягкой маски
   человека для локального рендера.

Локальная коррекция в видеопайплайне — дорогая опция: RVM идёт по кадрам.
Поэтому анализ для интерфейса идёт по выборке, а полная маска-дорожка для
итогового рендера строится отдельно и потоково.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import color_auto as caut
import color_grade as cgrade
import color_studio as cstudio
import mask_engines

WEIGHTS = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# RVM при ratio 0.25 на кадре 320×180 выдаёт слишком слабую уверенность
# (максимум около 0.16–0.28): маска не доходит до «человек» и локальная
# ветвь почти не влияет. 0.4 даёт полноценные 0…1 на всех проверенных
# участках ролика; это компромисс между качеством и скоростью покадрового хода.
PERSON_TRACK_RATIO = 0.4


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _luma(rgb: np.ndarray) -> np.ndarray:
    return rgb @ WEIGHTS


def _load_rgb(source, max_side: int = 480) -> np.ndarray:
    if isinstance(source, Image.Image):
        image = source.convert("RGB")
    elif isinstance(source, np.ndarray):
        image = Image.fromarray(source.astype(np.uint8), "RGB")
    else:
        image = Image.open(source).convert("RGB")
    width, height = image.size
    if max(width, height) > max_side:
        scale = max_side / max(width, height)
        image = image.resize((max(1, round(width * scale)),
                              max(1, round(height * scale))),
                             Image.Resampling.LANCZOS)
    return np.asarray(image, dtype=np.float32) / 255.0


def _skin_mask(rgb: np.ndarray, person: np.ndarray,
               upper: float = 1.0) -> np.ndarray:
    r, g, b = rgb[..., 0] * 255, rgb[..., 1] * 255, rgb[..., 2] * 255
    y601 = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b
    maximum = rgb.max(2)
    minimum = rgb.min(2)
    sat = (maximum - minimum) / (maximum + 1e-6)
    skin = ((y601 > 45) & (y601 < 238) & (cb > 77) & (cb < 125)
            & (cr > 135) & (cr < 173) & (r > g) & (g > b * 0.85)
            & (sat > 0.18))
    region = np.ones(person.shape, dtype=bool)
    if upper < 1.0:
        ys, xs = np.where(person > 0.5)
        if len(ys):
            top, bottom = int(ys.min()), int(ys.max())
            region[int(top + upper * (bottom - top)):, :] = False
    m = (skin & (person > 0.5) & region).astype(np.uint8) * 255
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
    return m > 0


def _accumulate(acc: dict, rgb: np.ndarray, mask: np.ndarray) -> None:
    if not mask.any():
        return
    pixels = rgb[mask]
    y = _luma(rgb)[mask]
    if y.size > 120000:
        step = max(1, y.size // 120000)
        y = y[::step]
        pixels = pixels[::step]
    acc["y"].append(y.astype(np.float32, copy=False))
    acc["rgb_sum"] += pixels.sum(axis=0, dtype=np.float64)
    acc["sat"].append(
        ((pixels.max(1) - pixels.min(1)) / (pixels.max(1) + 1e-6)).astype(
            np.float32, copy=False))
    acc["count"] += int(pixels.shape[0])


def _stats(acc: dict) -> dict:
    if not acc["count"] or not acc["y"]:
        return {"p05": 0.0, "p50": 0.0, "p95": 0.0,
                "rgb": [0.0, 0.0, 0.0], "luma": 0.0, "sat": 0.0, "count": 0}
    ys = np.concatenate(acc["y"])
    sats = np.concatenate(acc["sat"])
    rgb = acc["rgb_sum"] / max(acc["count"], 1)
    return {
        "p05": round(float(np.percentile(ys, 5)), 5),
        "p50": round(float(np.percentile(ys, 50)), 5),
        "p95": round(float(np.percentile(ys, 95)), 5),
        "rgb": [round(float(v), 5) for v in rgb],
        "luma": round(float(np.median(ys)), 5),
        "sat": round(float(np.median(sats)), 5),
        "count": int(acc["count"]),
    }


def analyze_images(images, role: str = "target",
                   masker: mask_engines.RVMMasker | None = None) -> dict:
    """Анализ набора кадров/фото по областям.

    role:
      target   — кожа/лицо в верхней части человека (0.72 высоты);
      portrait — эталон лица/кожи (0.45 — отсекает бежевую одежду);
      studio   — эталон студии/фона (кожа не используется).
    """
    own = masker is None
    if masker is None:
        masker = mask_engines.RVMMasker(ratio=0.5)
        masker.open()
    acc = {
        "person": {"y": [], "rgb_sum": np.zeros(3), "sat": [], "count": 0},
        "skin": {"y": [], "rgb_sum": np.zeros(3), "sat": [], "count": 0},
        "background": {"y": [], "rgb_sum": np.zeros(3), "sat": [], "count": 0},
    }
    try:
        for item in images:
            rgb = _load_rgb(item)
            conf = masker.person_confidence((rgb * 255).astype(np.uint8))
            masker.reset()
            if conf.shape != rgb.shape[:2]:
                conf = cv2.resize(conf, (rgb.shape[1], rgb.shape[0]),
                                  interpolation=cv2.INTER_LINEAR)
            conf = np.clip(conf, 0.0, 1.0)
            skin = _skin_mask(rgb, conf, upper=0.72 if role == "target" else 0.45)
            _accumulate(acc["person"], rgb, conf > 0.7)
            _accumulate(acc["skin"], rgb, skin)
            _accumulate(acc["background"], rgb, conf < 0.15)
        result = {
            "frames": len(images),
            "role": role,
            "person": _stats(acc["person"]),
            "skin": _stats(acc["skin"]),
            "background": _stats(acc["background"]),
        }
        person_count = result["person"]["count"]
        result["person_coverage_ok"] = person_count > 0
        return result
    finally:
        if own:
            masker.close()


def analyze_files(paths, role: str = "target") -> dict:
    return analyze_images([Path(path) for path in paths], role=role)


def _region_curve(src: dict, ref: dict, damping: float,
                  highlight_cap: float) -> list[list[float]]:
    points = [[0.0, 0.0]]
    prev_y = 0.0
    for key, x in (("p05", src["p05"]), ("p50", src["p50"]),
                   ("p95", src["p95"])):
        x = _clamp(float(x), 0.0, 1.0)
        target = min(highlight_cap, _clamp(float(ref[key]), 0.0, 1.0))
        y = _clamp(x + (target - x) * damping, 0.0, 1.0)
        y = max(prev_y + 0.0005, y)
        if x <= points[-1][0] + 0.0005:
            points[-1][1] = max(points[-1][1], y)
            prev_y = points[-1][1]
            continue
        points.append([round(x, 5), round(y, 5)])
        prev_y = y
    points.append([1.0, 1.0])
    return cstudio.clean_curve(points)


def _colour_gains(src_rgb, ref_rgb) -> tuple[float, float, float] | None:
    try:
        src = np.asarray([float(v) for v in src_rgb[:3]], dtype=np.float64)
        ref = np.asarray([float(v) for v in ref_rgb[:3]], dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if src.size != 3 or ref.size != 3 or float(src.min()) < 0.02:
        return None
    sy = float(src @ WEIGHTS)
    ry = float(ref @ WEIGHTS)
    if sy < 0.03 or ry < 0.03:
        return None
    gain = np.clip((ref / ry) / (src / sy), 0.75, 1.35)
    gain = gain / float(gain @ WEIGHTS)
    if all(abs(float(v) - 1.0) < 0.006 for v in gain):
        return None
    return tuple(round(float(v), 5) for v in gain)  # type: ignore[return-value]


def _branch_grade(src: dict, ref: dict, *, damping: float,
                  sat_weight: float, highlight_cap: float,
                  colour_rgb=None, colour_sat: float | None = None) -> dict:
    target_rgb = colour_rgb if colour_rgb is not None else ref["rgb"]
    target_sat = float(colour_sat if colour_sat is not None else ref["sat"])
    enhance = {key: 0 for key in cgrade.ENHANCE_PARAMS}
    src_sat = float(src.get("sat") or 0.0)
    if src_sat > 1e-4 and target_sat > 0:
        desired = _clamp(target_sat / src_sat, 0.45, 1.6)
        scale = 1.0 + (desired - 1.0) * sat_weight
        enhance["saturation"] = int(round(_clamp((scale - 1.0) * 100.0,
                                                 -60, 40)))
    studio = cstudio.fresh()
    studio["curves"]["master"] = _region_curve(
        src, ref, damping, highlight_cap)
    return {
        "enhance": enhance,
        "wb_gains": _colour_gains(src["rgb"], target_rgb),
        "studio": cstudio.clean(studio),
    }


def build_local_plan(target: dict, portrait: dict,
                     studio: dict | None = None) -> dict:
    """Две ступени: фон — общий студийный тон; человек — приоритет.

    Свет человека берётся по эталону-портрету; 20 % цветности и
    насыщенности подмешивается от измеренной кожи, чтобы лицо не серело.
    """
    if not target.get("person_coverage_ok"):
        raise RuntimeError("на кадрах ролика не найден человек для локальной коррекции")
    if not portrait or not portrait.get("skin", {}).get("count"):
        raise RuntimeError("на эталоне-портрете не найдена кожа/человек")
    studio_ref = studio if studio and studio.get("background", {}).get("count") else portrait
    src_bg = target["background"]
    ref_bg = studio_ref["background"]
    if not src_bg.get("count") or not ref_bg.get("count"):
        raise RuntimeError("недостаточно данных фона для коррекции")
    base = _branch_grade(
        src_bg, ref_bg, damping=0.68, sat_weight=0.8, highlight_cap=0.97)
    src_person = target["person"]
    ref_person = portrait["person"]
    ref_skin = portrait["skin"]
    colour_rgb = [0.8 * ref_person["rgb"][i] + 0.2 * ref_skin["rgb"][i]
                  for i in range(3)]
    colour_sat = 0.8 * float(ref_person["sat"]) + 0.2 * float(ref_skin["sat"])
    person = _branch_grade(
        src_person, ref_person, damping=0.90, sat_weight=0.45,
        highlight_cap=0.62, colour_rgb=colour_rgb, colour_sat=colour_sat)
    return {
        "version": 1,
        "base": base,
        "person": person,
        "metrics": {
            "target": target,
            "portrait": portrait,
            "studio": studio_ref,
        },
    }


def scale_plan(plan: dict, strength: float) -> dict:
    return {
        "version": plan.get("version", 1),
        "base": caut.scale_grade(plan["base"], strength),
        "person": caut.scale_grade(plan["person"], strength),
        "metrics": plan.get("metrics") or {},
    }


def plan_grade(plan: dict, strength: float = 100.0) -> dict:
    """Готовый объект коррекции для окна/видеоядра: база + ветвь человека."""
    scaled = scale_plan(plan, strength)
    grade = {
        "enhance": dict(scaled["base"]["enhance"]),
        "wb_gains": (tuple(scaled["base"]["wb_gains"])
                     if scaled["base"].get("wb_gains") else None),
        "studio": cstudio.clone(scaled["base"]["studio"]),
    }
    person = scaled.get("person")
    if person and cgrade.has_grading(
            person.get("enhance"), person.get("wb_gains"), person.get("studio")):
        grade["person"] = {
            "enhance": dict(person["enhance"]),
            "wb_gains": (tuple(person["wb_gains"])
                         if person.get("wb_gains") else None),
            "studio": cstudio.clone(person.get("studio")),
        }
    return grade


def describe(plan: dict, lang: str = "ru") -> list[str]:
    metrics = plan.get("metrics") or {}
    target = metrics.get("target") or {}
    portrait = metrics.get("portrait") or {}
    studio = metrics.get("studio") or {}
    src_person = target.get("person") or {}
    src_skin = target.get("skin") or {}
    src_bg = target.get("background") or {}
    ref_person = portrait.get("person") or {}
    ref_skin = portrait.get("skin") or {}
    ref_bg = studio.get("background") or {}
    if lang == "en":
        return [
            (f"Person priority: clip skin luma {float(src_skin.get('luma', 0))*100:.0f}%, "
             f"reference {float(ref_skin.get('luma', 0))*100:.0f}%; "
             f"clip person {float(src_person.get('luma', 0))*100:.0f}% → "
             f"{float(ref_person.get('luma', 0))*100:.0f}%."),
            (f"Background separately: clip median {float(src_bg.get('p50', 0))*100:.0f}% → "
             f"studio reference {float(ref_bg.get('p50', 0))*100:.0f}%; "
             "soft person mask, smooth local grade."),
            ("Skin colour is blended into the person target, tones are protected "
             "from clipping; background does not dictate face colour."),
        ]
    return [
        (f"Человек в приоритете: кожа ролика {float(src_skin.get('luma', 0))*100:.0f}% → "
         f"эталон {float(ref_skin.get('luma', 0))*100:.0f}%; человек "
         f"{float(src_person.get('luma', 0))*100:.0f}% → "
         f"{float(ref_person.get('luma', 0))*100:.0f}%."),
        (f"Фон отдельно: медиана {float(src_bg.get('p50', 0))*100:.0f}% → "
         f"студия {float(ref_bg.get('p50', 0))*100:.0f}%; мягкая маска человека, "
         "гладкая локальная коррекция."),
        ("Цвет кожи подмешан в цель человека (20 %), света защищены; фон не "
         "диктует цвет лица. Сила 0–100 % ослабляет обе ступени."),
    ]


def person_alpha(image, max_side: int = 480) -> np.ndarray:
    """Мягкая альфа человека для одного кадра (для предпросмотра)."""
    if isinstance(image, Image.Image):
        pil = image.convert("RGB")
    elif isinstance(image, np.ndarray):
        pil = Image.fromarray(image.astype(np.uint8), "RGB")
    else:
        pil = Image.open(image).convert("RGB")
    width, height = pil.size
    scale = min(1.0, max_side / max(width, height))
    small = pil if scale >= 1.0 else pil.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))),
        Image.Resampling.LANCZOS)
    arr = np.asarray(small, dtype=np.uint8)
    masker = mask_engines.RVMMasker(ratio=0.5)
    masker.open()
    try:
        conf = masker.person_confidence(arr)
    finally:
        masker.close()
    alpha = cv2.resize(conf.astype(np.float32), (width, height),
                       interpolation=cv2.INTER_LINEAR)
    sigma = max(2.5, width * 0.0035)
    return np.clip(cv2.GaussianBlur(alpha, (0, 0), sigma), 0.0, 1.0)


def _read_exact(stream, size: int) -> bytes:
    chunks: list[bytes] = []
    left = size
    while left > 0:
        part = stream.read(left)
        if not part:
            break
        chunks.append(part)
        left -= len(part)
    return b"".join(chunks)


def build_person_track(source: Path, mask_path: Path, width: int, height: int,
                       fps: float, duration: float, ffmpeg: str, *,
                       log=print, progress=None, cancel=None) -> Path:
    """Потоково превратить видео в беззвучную дорожку мягкой маски человека.

    Маска низкого разрешения (обычно 320×180), FFV1 lossless. Её потом
    поднимает и использует maskedmerge в итоговом рендере. RVM идёт по
    каждому кадру; это заметно дольше обычной глобальной коррекции.
    """
    if width < 16 or height < 16:
        raise ValueError("слишком маленькая маска человека")
    width, height = int(width), int(height)
    try:
        mask_path.unlink(missing_ok=True)
    except OSError:
        pass
    decode = subprocess.Popen(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(source),
         "-vf", f"scale={width}:{height}", "-pix_fmt", "rgb24",
         "-f", "rawvideo", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW)
    encode = subprocess.Popen(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{width}x{height}",
         "-r", f"{fps:.6f}", "-i", "pipe:0", "-c:v", "ffv1", "-level", "3",
         "-pix_fmt", "gray", str(mask_path)],
        stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW)
    masker = mask_engines.RVMMasker(ratio=PERSON_TRACK_RATIO)
    masker.open()
    frame_size = width * height * 3
    total = max(1, int(round(max(duration, 0.1) * max(fps, 1.0))))
    done = 0
    try:
        while True:
            if cancel is not None and cancel():
                raise RuntimeError("остановлено пользователем")
            raw = _read_exact(decode.stdout, frame_size)
            if len(raw) < frame_size:
                break
            rgb = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
            conf = masker.person_confidence(rgb)
            if conf.shape != (height, width):
                conf = cv2.resize(conf, (width, height),
                                  interpolation=cv2.INTER_LINEAR)
            gray = (np.clip(conf, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
            encode.stdin.write(gray.tobytes())
            done += 1
            if progress is not None and done % 3 == 0:
                progress(min(99.0, 100.0 * done / total))
        decode.wait()
        encode.stdin.close()
        code = encode.wait()
        if decode.returncode not in (0, None):
            raise RuntimeError("не удалось прочитать видео для маски человека")
        if code != 0 or not mask_path.exists() or mask_path.stat().st_size <= 0:
            raise RuntimeError("не удалось записать дорожку маски человека")
        if progress is not None:
            progress(100.0)
        log(f"  маска человека: {done} кадров, {width}×{height}")
        return mask_path
    except BaseException:
        for proc in (decode, encode):
            try:
                proc.kill()
            except Exception:                          # noqa: BLE001
                pass
        try:
            encode.stdin.close()
        except Exception:                              # noqa: BLE001
            pass
        try:
            mask_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        try:
            masker.close()
        except Exception:                              # noqa: BLE001
            pass


def selftest() -> str:
    """Без ffmpeg/Tk: проверяем математику областей на синтетике."""
    try:
        h, w = 160, 260
        rgb = np.zeros((h, w, 3), dtype=np.float32)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        rgb[..., 0] = 0.12 + 0.20 * yy / h
        rgb[..., 1] = 0.10 + 0.17 * yy / h
        rgb[..., 2] = 0.09 + 0.15 * yy / h
        rgb[38:105, 90:170] = [0.56, 0.39, 0.33]
        # Готовая маска человека для проверки план-математики (без RVM).
        rgb_im = Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8), "RGB")
        target = {
            "frames": 3, "role": "target", "person_coverage_ok": True,
            "person": {"p05": 0.10, "p50": 0.24, "p95": 0.55,
                       "rgb": [0.30, 0.20, 0.21], "luma": 0.22, "sat": 0.30, "count": 9},
            "skin": {"p05": 0.12, "p50": 0.28, "p95": 0.56,
                     "rgb": [0.48, 0.32, 0.32], "luma": 0.31, "sat": 0.36, "count": 9},
            "background": {"p05": 0.07, "p50": 0.18, "p95": 0.60,
                           "rgb": [0.34, 0.23, 0.22], "luma": 0.25, "sat": 0.38, "count": 9},
        }
        portrait = {
            "frames": 2, "role": "portrait", "person_coverage_ok": True,
            "person": {"p05": 0.15, "p50": 0.48, "p95": 0.68,
                       "rgb": [0.45, 0.39, 0.40], "luma": 0.40, "sat": 0.20, "count": 9},
            "skin": {"p05": 0.22, "p50": 0.43, "p95": 0.55,
                     "rgb": [0.58, 0.40, 0.38], "luma": 0.43, "sat": 0.35, "count": 9},
            "background": {"p05": 0.15, "p50": 0.45, "p95": 0.70,
                           "rgb": [0.42, 0.41, 0.45], "luma": 0.42, "sat": 0.14, "count": 9},
        }
        studio = {
            "frames": 2, "role": "studio", "person_coverage_ok": True,
            "person": portrait["person"], "skin": portrait["skin"],
            "background": {"p05": 0.15, "p50": 0.50, "p95": 0.72,
                           "rgb": [0.48, 0.46, 0.49], "luma": 0.47, "sat": 0.12, "count": 9},
        }
        plan = build_local_plan(target, portrait, studio)
        grade = plan_grade(plan, 100)
        assert grade.get("person")
        assert cgrade.has_grading(grade["enhance"], grade["wb_gains"], grade["studio"])
        assert cgrade.has_grading(grade["person"]["enhance"],
                                  grade["person"]["wb_gains"],
                                  grade["person"]["studio"])
        # Фон должен подниматься/охлаждаться, человек — тоже, но по своим данным.
        assert grade["enhance"]["saturation"] < 0
        assert grade["person"]["enhance"]["saturation"] < 0
        assert grade["person"]["wb_gains"] is not None
        assert len(describe(plan, "ru")) == 3 and len(describe(plan, "en")) == 3
        zero = plan_grade(plan, 0)
        assert not zero.get("person")
        assert not cgrade.has_grading(zero["enhance"], zero["wb_gains"], zero["studio"])
        half = plan["person"]
        scaled = scale_plan(plan, 50)
        # Насыщенность и WB плавно уменьшаются.
        assert abs(scaled["person"]["enhance"]["saturation"]
                   - half["enhance"]["saturation"] / 2) <= 1
        # Проверка, что сам синтетический кадр читается как RGB.
        assert rgb_im.size == (w, h)
        # Ниже 0,35 RVM теряет уверенность маски на 320×180, и локальная
        # ветвь перестаёт влиять на итог. Это уже ловили в 3.35.6.
        assert PERSON_TRACK_RATIO >= 0.35
        return "Автоцвет-человек: кожа/человек/фон, две ступени и сила; ок"
    except Exception as exc:                           # noqa: BLE001
        return f"Автоцвет-человек: ОШИБКА ({exc})"
