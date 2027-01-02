"""Проверка смены частоты кадров в KeyFlows (25 → 30, «Своя…», маски, вырезка).

Запуск:  python -I -B -X utf8 tests\\check_fps.py [. --gui]
Без --gui проверяется обработка (ffmpeg), с --gui — ещё и настоящие виджеты Tk
во временном профиле.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

workspace = tempfile.TemporaryDirectory(prefix="kf-fps-")
BASE = Path(workspace.name)
for _key in ("APPDATA", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP", "HOME"):
    os.environ[_key] = str(BASE)
tempfile.tempdir = str(BASE)

import numpy as np  # noqa: E402

import video_core as vc  # noqa: E402

CPU = "cpu"
ERRORS: list[str] = []


def ok(name: str, condition: bool, detail: str = "") -> None:
    print(("PASS " if condition else "FAIL ") + name + (f" — {detail}" if detail else ""))
    if not condition:
        ERRORS.append(name)


def ff(*args) -> bytes:
    proc = subprocess.run([vc._ffmpeg(), "-nostdin", "-v", "error", "-y", *map(str, args)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-900:])
    return proc.stdout


def make_clip(path: Path, fps: int = 25, seconds: float = 3.0, audio: bool = True) -> None:
    args = ["-f", "lavfi", "-i", f"testsrc2=size=320x180:rate={fps}:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-b:a", "96k", "-shortest"]
    ff(*args, path)


def make_green_clip(path: Path, seconds: float = 3.0) -> None:
    ff("-f", "lavfi", "-i", f"color=c=0x22aa44:size=320x180:rate=25:duration={seconds}",
       "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
       "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "96k", "-shortest", path)


def frame_stats(path: Path) -> tuple[int, int]:
    raw = ff("-i", path, "-map", "0:v:0", "-vf", "scale=64:36,format=gray",
             "-f", "rawvideo", "-")
    frames = np.frombuffer(raw, np.uint8).reshape(-1, 36, 64).astype(np.int16)
    # Кодирование может чуть изменить пиксели повтора: считаем повтором
    # соседние кадры, которые отличаются меньше чем на 0,05 уровня яркости.
    diffs = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    duplicate = int((diffs < 0.05).sum())
    return len(frames), duplicate


def render(src: Path, **opts) -> dict:
    options = {"preset": "mp4", "encoder": CPU, **opts}
    logs: list[str] = []
    result = vc.process(src, options, log=logs.append)
    result["logs"] = logs
    return result


def frame_rgb(path: Path) -> np.ndarray:
    raw = ff("-i", path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
    return np.frombuffer(raw, np.uint8).reshape(180, 320, 3)


def core_checks() -> None:
    # --- разбор выбора и фильтры ---
    ok("как в исходнике — без смены", vc.parse_fps(vc.FPS_SOURCE) is None)
    ok("30 к/с распознано", vc.parse_fps("30 к/с") == 30.0)
    ok("своя дробная частота", vc.parse_fps(vc.FPS_CUSTOM, "29,97") == 29.97)
    for bad in ("", "0", "241", "abc"):
        try:
            vc.parse_fps(vc.FPS_CUSTOM, bad)
            ok(f"своя частота {bad!r} отклонена", False)
        except ValueError:
            ok(f"своя частота {bad!r} отклонена", True)
    ok("интерполяция: фильтр minterpolate",
       vc.frame_rate_filter(25, 30, vc.FPS_METHOD_INTERP).startswith("minterpolate=fps=30"))
    ok("повторы: фильтр fps",
       vc.frame_rate_filter(25, 30, vc.FPS_METHOD_DUP) == "fps=30")
    ok("при понижении интерполяция не используется",
       vc.frame_rate_filter(30, 24, vc.FPS_METHOD_INTERP) == "fps=24")
    ok("способ «отбор кадров»",
       vc.fps_description(30, 24, vc.FPS_METHOD_INTERP) == "отбор кадров")

    # --- исходники ---
    src = BASE / "source25.mp4"
    make_clip(src, 25, 3.0)
    src_hash = src.read_bytes()

    # --- 25 → 30: повторы и интерполяция ---
    stats = {}
    for method in (vc.FPS_METHOD_DUP, vc.FPS_METHOD_INTERP):
        started = time.time()
        res = render(src, fps="30 к/с", fps_method=method)
        info = vc.probe_video(res["result"])
        frames, duplicated = frame_stats(res["result"])
        stats[method] = (frames, duplicated)
        ok(f"25→30 {method}: перекодирование", res["mode"] == "encode")
        ok(f"25→30 {method}: 30 к/с", abs(info["fps"] - 30.0) < 0.05,
           f"fps={info['fps']}")
        ok(f"25→30 {method}: длительность и звук",
           abs(info["duration"] - 3.0) < 0.2 and info["acodec"] == "aac",
           f"duration={info['duration']:.2f}, audio={info['acodec']}")
        ok(f"25→30 {method}: ~90 кадров", 88 <= frames <= 91, f"frames={frames}")
        print(f"     {method}: {frames} кадров, повторов {duplicated}, "
              f"{time.time() - started:.1f} с")
    ok("повторы действительно повторяют кадры",
       stats[vc.FPS_METHOD_DUP][1] >= 10,
       f"дублей {stats[vc.FPS_METHOD_DUP][1]}")
    ok("интерполяция не повторяет кадры",
       stats[vc.FPS_METHOD_INTERP][1] <= 2,
       f"дублей {stats[vc.FPS_METHOD_INTERP][1]}")
    ok("интерполяция плавнее повторов",
       stats[vc.FPS_METHOD_DUP][1] > stats[vc.FPS_METHOD_INTERP][1] + 8)

    # --- «как в исходнике» и совпадение с исходником: потоки копируются ---
    same = render(src, fps="25 к/с", fps_method=vc.FPS_METHOD_DUP)
    same_info = vc.probe_video(same["result"])
    ok("25 → 25: копирование потоков", same["mode"] == "copy", same["mode"])
    ok("25 → 25: частота прежняя", abs(same_info["fps"] - 25.0) < 0.05)
    plain = render(src)
    ok("по умолчанию — как раньше", plain["mode"] == "copy")

    # --- «Своя…» ---
    custom = render(src, fps=vc.FPS_CUSTOM, fps_custom="48", fps_method=vc.FPS_METHOD_DUP)
    custom_info = vc.probe_video(custom["result"])
    ok("своя 48 к/с получена", abs(custom_info["fps"] - 48.0) < 0.1,
       f"fps={custom_info['fps']}")
    ok("своя 48: длительность и звук",
       abs(custom_info["duration"] - 3.0) < 0.2 and custom_info["acodec"] == "aac")
    try:
        render(src, fps=vc.FPS_CUSTOM, fps_custom="0")
        ok("неверная своя частота — ошибка", False)
    except ValueError as exc:
        ok("неверная своя частота — ошибка", "1 до 240" in str(exc), str(exc))

    # --- понижение частоты ---
    lower = render(src, fps="24 к/с", fps_method=vc.FPS_METHOD_INTERP)
    lower_info = vc.probe_video(lower["result"])
    ok("25 → 24: отбор кадров", abs(lower_info["fps"] - 24.0) < 0.05,
       f"fps={lower_info['fps']}")
    ok("25 → 24: длительность и звук",
       abs(lower_info["duration"] - 3.0) < 0.2 and lower_info["acodec"] == "aac")
    ok("25 → 24: в журнале отбор кадров",
       any("отбор кадров" in line for line in lower["logs"]),
       " | ".join(lower["logs"]))

    # --- вырезка: куски складываются с новой частотой ---
    cut = render(src, fps="30 к/с", fps_method=vc.FPS_METHOD_DUP, cuts=[(0.5, 1.0)])
    cut_info = vc.probe_video(cut["result"])
    ok("вырезка + 30 к/с: частота", abs(cut_info["fps"] - 30.0) < 0.05,
       f"fps={cut_info['fps']}")
    ok("вырезка + 30 к/с: длительность 2.5 с и звук",
       abs(cut_info["duration"] - 2.5) < 0.25 and cut_info["acodec"] == "aac",
       f"duration={cut_info['duration']:.2f}, audio={cut_info['acodec']}")
    cut_interp = render(src, fps="30 к/с", fps_method=vc.FPS_METHOD_INTERP,
                        cuts=[(0.5, 1.0)])
    cut_interp_info = vc.probe_video(cut_interp["result"])
    ok("вырезка + 30 к/с интерполяцией: частота и длительность",
       abs(cut_interp_info["fps"] - 30.0) < 0.05
       and abs(cut_interp_info["duration"] - 2.5) < 0.3
       and cut_interp_info["acodec"] == "aac",
       f"fps={cut_interp_info['fps']}, duration={cut_interp_info['duration']:.2f}")

    # --- маски: частота меняется после наложения маски ---
    green = BASE / "green25.mp4"
    make_green_clip(green, 3.0)
    mask_opts = dict(fps="30 к/с", fps_method=vc.FPS_METHOD_DUP,
                     static_mask=True, dynamic_mask=True,
                     mask_polygon=[(0.05, 0.1), (0.45, 0.1), (0.45, 0.9), (0.05, 0.9)],
                     fill_color=(255, 0, 255), mask_feather=0, mask_border=0)
    mask = render(green, **mask_opts)
    mask_info = vc.probe_video(mask["result"])
    rgb = frame_rgb(mask["result"])
    left = rgb[90, 60]
    right = rgb[90, 250]
    ok("маска без вырезки + 30 к/с: частота",
       abs(mask_info["fps"] - 30.0) < 0.05, f"fps={mask_info['fps']}")
    ok("маска без вырезки + 30 к/с: маска применена",
       int(left[1]) > 100 and int(right[0]) > 150 and int(right[2]) > 150,
       f"left={tuple(int(v) for v in left)}, right={tuple(int(v) for v in right)}")
    ok("маска без вырезки: длительность и звук",
       abs(mask_info["duration"] - 3.0) < 0.25 and mask_info["acodec"] == "aac")

    mask_cut = render(green, cuts=[(0.5, 1.0)], **mask_opts)
    mask_cut_info = vc.probe_video(mask_cut["result"])
    ok("маска с вырезкой + 30 к/с: частота",
       abs(mask_cut_info["fps"] - 30.0) < 0.05, f"fps={mask_cut_info['fps']}")
    ok("маска с вырезкой: длительность 2.5 с и звук",
       abs(mask_cut_info["duration"] - 2.5) < 0.3
       and mask_cut_info["acodec"] == "aac",
       f"duration={mask_cut_info['duration']:.2f}, audio={mask_cut_info['acodec']}")
    rgb_cut = frame_rgb(mask_cut["result"])
    ok("маска с вырезкой: заливка на месте",
       int(rgb_cut[90, 60][1]) > 100 and int(rgb_cut[90, 250][0]) > 150
       and int(rgb_cut[90, 250][2]) > 150)

    ok("исходник не изменён", src.read_bytes() == src_hash)


def gui_checks() -> None:
    import tkinter as tk
    from unittest.mock import patch

    sys.modules["tkinterdnd2"] = types.SimpleNamespace(
        DND_FILES="DND_Files",
        TkinterDnD=types.SimpleNamespace(Tk=tk.Tk))
    import i18n
    import krasivo as k

    k.SETTINGS = BASE / "test-profile.json"
    sample = BASE / "gui25.mp4"
    make_clip(sample, 25, 2.0)
    with patch.object(tk.Misc, "drop_target_register", create=True), \
         patch.object(tk.Misc, "dnd_bind", create=True), \
         patch.object(k.App, "_auto_poll"), \
         patch.object(k.App, "_sync_auto_shortcuts_initial"), \
         patch.object(k.App, "_clean_temp"), \
         patch.object(k.App, "_sysinfo_worker"):
        app = k.App(background=True)
        try:
            app._set_mode("video", force=True)
            app.add_files([sample])
            app.root.update()
            ok("GUI: по умолчанию «Как в исходнике»",
               app.var_fps.get() == vc.FPS_SOURCE, app.var_fps.get())
            ok("GUI: частота 30 отсутствует в исходнике",
               app.var_fps.get() != "30 к/с")
            ok("GUI: combo_fps доступно",
               str(app.combo_fps.cget("state")) == "readonly")
            ok("GUI: способ заблокирован до выбора частоты",
               all(str(radio.cget("state")) == "disabled"
                   for radio in app.radio_fps_methods))
            ok("GUI: поле «Своя…» скрыто",
               app.entry_fps_custom.winfo_manager() == "")

            app.var_fps.set("30 к/с")
            app._on_fps_changed()
            app.root.update()
            plan = app.video_text.cget("text")
            print("     ПЛАН:", plan)
            ok("GUI: способ включён", all(
                str(radio.cget("state")) == "normal" for radio in app.radio_fps_methods))
            ok("GUI: по умолчанию интерполяция",
               app.var_fps_method.get() == vc.FPS_METHOD_INTERP)
            ok("GUI: план показывает 25 → 30 и интерполяцию",
               "Частота кадров: 25 → 30 к/с (интерполяция движения)" in plan, plan)
            ok("GUI: копирование отключено",
               not app._video_copy_possible(app._video_info, app._video_opts(), "mp4"))
            ok("GUI: опции содержат 30 к/с", app._video_opts()["fps"] == "30 к/с")
            width = app.video_middle.winfo_width()
            print(f"     ширина колонки {width}, "
                  f"радиокнопки {[radio.winfo_reqwidth() for radio in app.radio_fps_methods]}, "
                  f"строка частоты {app.combo_fps.master.winfo_reqwidth()}")

            app.var_fps_method.set(vc.FPS_METHOD_DUP)
            app._on_fps_changed()
            app.root.update()
            plan = app.video_text.cget("text")
            ok("GUI: план показывает повторы кадров",
               "Частота кадров: 25 → 30 к/с (повторы кадров)" in plan, plan)

            app.var_fps.set(vc.FPS_CUSTOM)
            app._on_fps_changed()
            app.root.update()
            ok("GUI: поле «Своя…» появилось",
               bool(app.entry_fps_custom.winfo_manager())
               and str(app.entry_fps_custom.cget("state")) == "normal")
            app.var_fps_custom.set("48")
            app._on_fps_entry_changed()
            app.root.update()
            plan = app.video_text.cget("text")
            ok("GUI: своя 48 к/с в плане",
               "Частота кадров: 25 → 48 к/с (повторы кадров)" in plan, plan)
            app.var_fps_custom.set("999")
            app._on_fps_entry_changed()
            app.root.update()
            plan = app.video_text.cget("text")
            ok("GUI: неверная своя частота видна в плане",
               "допустимо от 1 до 240" in plan, plan)
            app.var_fps_custom.set("48")
            app._on_fps_entry_changed()

            app.var_fps.set("30 к/с")
            app._on_fps_changed()
            app.var_vpreset.set("audio")
            app._on_video_preset()
            app.root.update()
            ok("GUI: для звука частота заблокирована",
               str(app.combo_fps.cget("state")) == "disabled")
            ok("GUI: для звука способ заблокирован", all(
                str(radio.cget("state")) == "disabled" for radio in app.radio_fps_methods))
            ok("GUI: для звука поле «Своя…» скрыто",
               app.entry_fps_custom.winfo_manager() == "")

            app.var_vpreset.set("mp4")
            app._on_video_preset()
            app.var_fps_method.set(vc.FPS_METHOD_INTERP)
            app._on_fps_changed()
            app.root.update()
            ok("GUI: после возврата частота доступна",
               str(app.combo_fps.cget("state")) == "readonly")

            app.var_lang.set("English")
            app._set_language()
            app._update_video_plan()
            app.root.update()
            ok("GUI: English — выбор частоты переведён",
               app.var_fps.get() == "30 fps", app.var_fps.get())
            ok("GUI: English — опции остаются русскими ключами",
               app._video_opts()["fps"] == "30 к/с", app._video_opts()["fps"])
            ok("GUI: English — радиокнопки переведены",
               app.radio_fps_dup.cget("text") == "Frame duplication")
            plan = app.video_text.cget("text")
            print("     ПЛАН EN:", plan)
            ok("GUI: English — план переведён",
               "Frame rate: 25 → 30 fps (motion interpolation)" in plan, plan)
            ok("GUI: English — суффикс имени файла латиницей",
               "(AR).mp4" in plan and "(АР)" not in plan, plan)
            app.var_lang.set("Русский")
            app._set_language()
            app._update_video_plan()
            ok("GUI: обратно по-русски", app.var_fps.get() == "30 к/с",
               app.var_fps.get())
            i18n.set_language("ru")
        finally:
            try:
                app.root.destroy()
            except tk.TclError:
                pass


def main() -> int:
    started = time.time()
    try:
        core_checks()
        if "--gui" in sys.argv:
            gui_checks()
        print(f"ИТОГ: {'FAIL ' + str(len(ERRORS)) if ERRORS else 'OK'} — "
              f"{time.time() - started:.1f} с")
        return 1 if ERRORS else 0
    finally:
        tempfile.tempdir = None
        shutil.rmtree(BASE, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
