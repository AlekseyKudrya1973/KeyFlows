"""Регрессии к пакету KeyFlows 3.35.8. Нужна полная копия исходников."""
import hashlib
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch, MagicMock

import numpy as np

if __name__ != "__main__":
    raise unittest.SkipTest("Запустите как отдельный сценарий на копии проекта")
if len(sys.argv) < 2:
    raise SystemExit("Укажите папку с полным исходным кодом после применения правок")
src = Path(sys.argv.pop(1)).resolve()
gui = "--gui" in sys.argv
if gui:
    sys.argv.remove("--gui")
if not (src / "keyflows_release.py").is_file():
    raise SystemExit("В указанной папке нет модуля keyflows_release.py")
sys.path.insert(0, str(src))
workspace = tempfile.TemporaryDirectory(prefix="kf-regression-")
base = Path(workspace.name)
for key in ("APPDATA", "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP", "HOME"):
    os.environ[key] = str(base)
tempfile.tempdir = str(base)
import tkinter as tk
sys.modules["tkinterdnd2"] = types.SimpleNamespace(DND_FILES="DND_Files", TkinterDnD=types.SimpleNamespace(Tk=tk.Tk))
import krasivo as k
import video_core as vc
import video_details as details
import keyflows_release as releases
import upscale_core
import i18n

k.SETTINGS = base / "test-profile.json"
cpu = next(key for key, value in vc.ENCODERS.items() if value == "cpu")


def ff(*args):
    return subprocess.check_output([vc._ffmpeg(), "-nostdin", "-v", "error", "-n", *map(str, args)])


def frequency(path):
    pcm = ff("-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le", "-")
    samples = np.frombuffer(pcm, "<f4")[:16000]
    return round(int(np.argmax(abs(np.fft.rfft(samples)))) * 16000 / len(samples))


def movie(path, reverse=False):
    sub = base / "test.srt"
    sub.write_text("1\n00:00:00,100 --> 00:00:01,300\nHello world\n", encoding="utf-8")
    order = ("2:a", "1:a") if reverse else ("1:a", "2:a")
    en = int(not reverse)
    ff("-f", "lavfi", "-i", "color=green:size=320x180:rate=12:duration=3",
       "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
       "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
       "-i", sub, "-map", "0:v", "-map", order[0], "-map", order[1], "-map", "3:s",
       "-metadata:s:a:"+str(en), "language=eng", "-metadata:s:a:"+str(1-en), "language=rus",
       "-disposition:a:"+str(en), "default", "-disposition:a:"+str(1-en), "0",
       "-metadata:s:s:0", "language=eng", "-c:v", "libx264", "-c:a", "aac", "-c:s", "mov_text", path)


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = base / "two.mp4"
        movie(cls.src)
        cls.digest = hashlib.sha256(cls.src.read_bytes()).digest()

    def tearDown(self):
        self.assertEqual(self.digest, hashlib.sha256(self.src.read_bytes()).digest())

    def render(self, preset, **extra):
        return vc.process(self.src, {"preset": preset, "encoder": cpu, **extra},
                          log=lambda _: None)["result"]

    def test_release(self):
        self.assertGreater(releases.version("3.35.10"), releases.version("3.35.8"))
        for invalid in ("3.35", "3.35.9-beta", "3.35.9/other", "x"):
            with self.assertRaises(ValueError):
                releases.version(invalid)
        with patch.object(releases, "urlopen") as get:
            response = get.return_value.__enter__.return_value
            response.geturl.return_value = releases.RELEASES + "/tag/v3.35.10"
            self.assertEqual(releases.latest(), "3.35.10")
            response.geturl.return_value = "https://example.org/tag/v3.35.10"
            with self.assertRaises(ValueError):
                releases.latest()

    def test_paths(self):
        for name in ["media.mp4", "метаданные.mp4", "Türkçe.mp4", "путь/file.mp4"]:
            f = base / name
            f.parent.mkdir(exist_ok=True)
            shutil.copyfile(self.src, f)
            data = details.probe_all(f)
            self.assertEqual(data["format"]["filename"].replace("\\", "/"), f.as_posix())
            self.assertEqual(len(data["audio"]), 2)
            self.assertGreater(details.scan_packets(f, 3)["packets"], 5)

    def test_uncut(self):
        for preset, opts in [("mp4", {}), ("mp4", {"resolution": "480p"}),
                             ("convert", {"format": "MP4"}), ("convert", {"format": "MOV"})]:
            with self.subTest(preset=preset, opts=opts):
                result = self.render(preset, **opts)
                meta = details.probe_all(result)
                self.assertAlmostEqual(frequency(result), 880, delta=2)
                self.assertEqual(meta["subtitle"][0]["codec_name"], "mov_text")
                self.assertIn(b"Hello world", ff("-i", result, "-map", "0:s:0", "-f", "srt", "-"))

    def test_extract_and_cut(self):
        for preset in ("mp4", "audio"):
            result = self.render(preset, cuts=[(1, 1.5)])
            self.assertAlmostEqual(frequency(result), 880, delta=2)
            self.assertFalse(details.probe_all(result)["subtitle"])
        self.assertAlmostEqual(frequency(self.render("audio")), 880, delta=2)

    def test_reverse(self):
        rev = base / "reverse.mp4"
        movie(rev, reverse=True)
        result = vc.process(rev, {"preset": "mp4", "encoder": cpu}, log=lambda _: None)
        self.assertAlmostEqual(frequency(result["result"]), 880, delta=2)

    def test_masks(self):
        other = base / "right.mp4"
        shutil.copyfile(self.src, other)
        app = k.App.__new__(k.App)
        app.mode = "video"
        app._last_out_dirs = {}
        app.queue = queue.Queue()
        masks = {}
        for path, x in [(self.src, .05), (other, .55)]:
            app.mask_polygon = [(x, .1), (x+.4, .1), (x+.4, .9), (x, .9)]
            self.assertTrue(app._save_mask_polygon(path))
            masks[path] = app._saved_polygon(path)
        opts = dict(preset="mp4", encoder=cpu, static_mask=True, mask_polygon=app.mask_polygon,
                    fill_color=(255, 0, 255), mask_feather=0, mask_border=0)
        app._worker([(other, "video"), (self.src, "video")], {}, opts, {}, masks)
        done = {}
        for key, value in app.queue.queue:
            if key == "error":
                self.fail(str(value))
            if key != "done":
                continue
            path, rep, _ = value
            raw = ff("-i", rep["result"], "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
            frame = np.frombuffer(raw, np.uint8).reshape(180, 320, 3)
            done[path] = tuple(int(frame[90, col, 1]) > 60 for col in (80, 240))
            self.assertAlmostEqual(frequency(rep["result"]), 880, delta=2)
        self.assertEqual(done, {self.src: (True, False), other: (False, True)})

    def test_topaz_optional(self):
        with patch.object(upscale_core, "topaz_install", return_value=None):
            self.assertIn("пропущено", upscale_core.selftest())

    @unittest.skipUnless(gui, "Добавьте --gui для проверки скрытых окон Tk")
    def test_window(self):
        with patch.object(tk.Misc, "drop_target_register", create=True), \
             patch.object(tk.Misc, "dnd_bind", create=True), \
             patch.object(k.App, "_auto_poll"), patch.object(k.App, "_sync_auto_shortcuts_initial"), \
             patch.object(k.App, "_clean_temp"), patch.object(k.App, "_sysinfo_worker"):
            app = k.App(background=True)
            self.addCleanup(app.root.destroy)
            app._set_mode("video")
            app.var_encoder.set(cpu)
            app.var_lang.set("English")
            app._set_language()
            app._show_help()
            app._show_downloader()
            help_window = app.help_win
            self.assertEqual(app._video_opts()["encoder"], cpu)
            self.assertEqual(app.downloader_win.title(), "Download video — KeyFlows")
            self.assertIn("QUICK START", k.help_text())
            app.var_vpreset.set("mp4")
            app._on_video_preset()
            self.assertEqual(app.var_resolution.get(), "Same as source")
            with patch.object(app.root, "deiconify"), patch.object(app.root, "lift"):
                self.assertTrue(app.handoff_video(self.src, "enhance"))
                bad = base / "bad.mp4"
                bad.write_bytes(b"not a movie")
                for target in ("enhance", "video"):
                    with self.assertRaises(RuntimeError):
                        app.handoff_video(bad, target)
                self.assertEqual(app.enhance_page.source, self.src)
                self.assertNotIn(bad, app.files_by_mode["video"])
            older = "3.35.8"
            newer_parts = [int(part) for part in k.VERSION.split(".")]
            newer_parts[-1] += 1
            newer = ".".join(map(str, newer_parts))
            for tag, consent, opens in [(older, False, False), (newer, False, False),
                                        (newer, True, True), (None, False, False)]:
                with patch.object(releases, "latest", return_value=tag,
                                  side_effect=None if tag else TimeoutError), \
                     patch.object(k.messagebox, "showinfo") as info, \
                     patch.object(k.messagebox, "showwarning") as warning, \
                     patch.object(k.messagebox, "askyesno", return_value=consent) as ask, \
                     patch("webbrowser.open") as browser:
                    help_window.check_release()
                    deadline = time.monotonic() + 5
                    while help_window._release_job is not None and time.monotonic() < deadline:
                        app.root.update()
                        time.sleep(.02)
                    self.assertIsNone(help_window._release_job)
                    self.assertEqual(info.called, tag == older)
                    self.assertEqual(warning.called, tag is None)
                    self.assertEqual(ask.called, tag == newer)
                    self.assertEqual(browser.called, opens)
                    if opens:
                        browser.assert_called_once_with(releases.RELEASES + "/tag/v" + newer)
            app.var_lang.set("Русский")
            app._set_language()
            self.assertIn("ЧТО ЭТО", k.help_text())
            self.assertEqual(app.downloader_win.title(), "Скачать видео — KeyFlows")
            self.assertEqual(app.var_encoder.get(), cpu)
            i18n.set_language("ru")


try:
    unittest.main(verbosity=2)
finally:
    workspace.cleanup()
