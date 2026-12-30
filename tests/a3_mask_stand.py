"""Задача А3 (контур маски у каждого видео): 17 проверок на поддельном self.

Запуск: python -I a3_mask_stand.py <папка с krasivo.py> <рабочая папка>

Для версии 3.35.8 имитация окна учитывает флаг перестройки списка.
"""
import json
import queue
import sys
import types
from pathlib import Path
from unittest import mock


def check(results, name, ok, detail):
    results.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")


class Timers:
    """Учёт запланированных root.after: id → функция."""

    def __init__(self):
        self.active = {}
        self.n = 0

    def after(self, _ms, fn=None, *args):
        self.n += 1
        key = f"after#{self.n}"
        self.active[key] = getattr(fn, "__name__", str(fn))
        return key

    def after_cancel(self, key):
        self.active.pop(key, None)

    def count(self, name):
        return sum(1 for v in self.active.values() if v == name)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    code = Path(sys.argv[1]).resolve()
    work = Path(sys.argv[2]).resolve()
    work.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(code))
    stub = types.ModuleType("tkinterdnd2")
    stub.DND_FILES = "DND_Files"
    stub.TkinterDnD = types.SimpleNamespace(Tk=object)
    sys.modules["tkinterdnd2"] = stub
    import job_control
    import krasivo

    App = krasivo.App
    results = []

    # Тесты контура маски (А3) — для будущей переделки хранения контура.
    # На KeyFlows 3.24.5 с этими правками они КРАСНЫЕ: это описание задачи, а не проверка правки.
    # --- А3: у каждого видео свой контур ---
    a, b = work / "a.mp4", work / "b.mp4"
    poly_a = [(0.1, 0.1), (0.3, 0.1), (0.3, 0.3)]
    poly_cur = [(0.6, 0.6), (0.9, 0.6), (0.9, 0.9)]
    seen = {}

    def fake_process(src, opts, **_k):
        seen[Path(src).name] = opts.get("mask_polygon")
        return {"result": src, "mode": "encode"}

    fake5 = mock.MagicMock()
    fake5.queue = queue.Queue()
    with mock.patch.object(krasivo.vcore, "process", side_effect=fake_process):
        try:
            App._worker(fake5, [(a, "video"), (b, "video")], {},
                        {"mask_polygon": poly_cur}, {}, {a: poly_a, b: None})
            note = ""
        except TypeError as exc:
            App._worker(fake5, [(a, "video"), (b, "video")], {},
                        {"mask_polygon": poly_cur}, {})
            note = f" (рабочий поток не принимает контуры: {exc})"
    job_control.clear()
    ok = seen.get("a.mp4") == poly_a and seen.get("b.mp4") == poly_cur
    check(results, "А3 контур: A — свой, B без своего — текущий", ok, f"получено {seen}{note}")

    # --- А3: чтение сохранённого контура не трогает окно ---
    if hasattr(App, "_saved_polygon"):
        saved = work / "saved.json"
        saved.write_text(json.dumps({"polygon": poly_a}), encoding="utf-8")
        fake6 = mock.MagicMock()
        fake6._mask_path.return_value = saved
        fake6.mask_polygon = poly_cur
        got = App._saved_polygon(fake6, a)
        check(results, "А3 _saved_polygon читает и не меняет окно",
              got == poly_a and fake6.mask_polygon == poly_cur, f"получено {got}")
    else:
        check(results, "А3 _saved_polygon читает и не меняет окно", False, "функции нет")

    # test_switch_during_edit — А3 смена файла посреди правки контура (круг 2 astra, §1.3)
    va, vb = work / "va.mp4", work / "vb.mp4"
    a_old = [(0.1, 0.1), (0.2, 0.1), (0.2, 0.2)]
    a_edit = [(0.1, 0.1), (0.4, 0.1), (0.4, 0.4)]
    b_old = [(0.6, 0.6), (0.8, 0.6), (0.8, 0.8)]
    store = work / "polys"
    store.mkdir(exist_ok=True)
    for f, poly in ((va, a_old), (vb, b_old)):
        (store / f"{f.stem}.json").write_text(json.dumps({"polygon": poly}), encoding="utf-8")
    fake9 = mock.MagicMock()
    fake9.mode = "video"
    fake9.files = [va, vb]
    fake9.results = {}
    fake9._cuts = {}
    fake9.busy = False
    fake9.queue = queue.Queue()
    fake9._preview_src = va
    fake9.mask_polygon = list(a_old)
    fake9._mask_edit = True
    fake9._mask_edit_src = va
    fake9._mask_points = list(a_edit)
    selection = [str(va)]
    fake9.tree.selection.side_effect = lambda: list(selection)
    fake9._mask_path.side_effect = lambda f: store / f"{Path(f).stem}.json"
    for name in ("_current_video_file", "_update_video_plan", "_finish_mask_edit",
                 "_save_mask_polygon", "_saved_polygon", "_load_mask_polygon", "start",
                 "_worker"):
        if hasattr(App, name):
            setattr(fake9, name, getattr(App, name).__get__(fake9))
    fake9.opts.side_effect = lambda: {}
    fake9._video_opts.side_effect = lambda: {"mask_polygon": fake9.mask_polygon}
    captured = {}

    class CaptureThread:
        def __init__(self, target=None, args=(), **_k):
            captured["target"], captured["args"] = target, args

        def start(self):
            pass

    processed = {}
    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")), \
            mock.patch.object(krasivo.threading, "Thread", CaptureThread), \
            mock.patch.object(krasivo.vcore, "process",
                              side_effect=lambda src, opts, **_k:
                              processed.__setitem__(Path(src).stem, opts.get("mask_polygon"))
                              or {"result": src, "mode": "encode", "size": 1, "duration": 1.0}):
        selection[:] = [str(vb)]            # пользователь выбрал B, не сохранив правку A
        fake9._update_video_plan()
        fake9.start()
        if captured.get("target"):
            captured["target"](*captured["args"])
    job_control.clear()

    def saved(f):
        return [tuple(p) for p in json.loads((store / f"{f.stem}.json").read_text("utf-8"))["polygon"]]

    got = {"сохранён A": saved(va), "сохранён B": saved(vb),
           "обработан A": processed.get("va"), "обработан B": processed.get("vb")}
    ok = (got["сохранён A"] == a_edit and got["сохранён B"] == b_old
          and got["обработан A"] == a_edit and got["обработан B"] == b_old)
    check(results, "А3 смена файла посреди правки контура", ok, f"{got}")

    # ===== Тесты круга 3 astra (keyflows-fixes-r3) =====
    def editor_app(store_dir, logs):
        """Поддельный self с настоящими методами выбора, правки, плана, запуска и потока."""
        fake = mock.MagicMock()
        fake._tree_rebuilding = False
        fake.mode = "video"
        fake.files = [va, vb]
        fake.results = set()
        fake._cuts = {}
        fake.busy = False
        fake.queue = queue.Queue()
        fake._preview_src = None
        fake.mask_polygon = None
        fake._mask_edit = False
        fake._mask_edit_src = None
        fake._mask_points = []
        fake.__dict__["_pending_polygons"] = {}
        sel = []
        fake.tree.selection.side_effect = lambda: list(sel)
        fake._mask_path.side_effect = lambda f: store_dir / f"{Path(f).stem}.json"
        fake.log_line.side_effect = lambda text: logs.append(text)
        for name in ("_current_video_file", "_update_video_plan", "_finish_mask_edit",
                     "_toggle_mask_edit", "_selected_file", "_save_mask_polygon",
                     "_saved_polygon", "_load_mask_polygon", "start", "_worker",
                     "_polygon_owner", "_add_result", "_pump_messages", "_on_smask_change"):
            if hasattr(App, name):
                setattr(fake, name, getattr(App, name).__get__(fake))
        fake._default_polygon = App._default_polygon        # статический метод — как есть
        fake.opts.side_effect = lambda: {}
        fake._video_opts.side_effect = lambda: {"mask_polygon": fake.mask_polygon}
        return fake, sel

    def run_batch(fake):
        captured, processed = {}, {}

        class CaptureThread:
            def __init__(self, target=None, args=(), **_k):
                captured["target"], captured["args"] = target, args

            def start(self):
                pass

        with mock.patch.object(krasivo.threading, "Thread", CaptureThread), \
                mock.patch.object(krasivo.vcore, "process",
                                  side_effect=lambda src, opts, **_k:
                                  processed.__setitem__(Path(src).stem, opts.get("mask_polygon"))
                                  or {"result": src, "mode": "encode", "size": 1,
                                      "duration": 1.0}):
            fake.start()
            if captured.get("target"):
                captured["target"](*captured["args"])
        job_control.clear()
        return processed

    def fresh_store(name):
        d = work / name
        d.mkdir(exist_ok=True)
        for f, poly in ((va, a_old), (vb, b_old)):
            (d / f"{f.stem}.json").write_text(json.dumps({"polygon": poly}), encoding="utf-8")
        return d

    def saved_in(d, f):
        return [tuple(p) for p in json.loads((d / f"{f.stem}.json").read_text("utf-8"))["polygon"]]

    # test_edit_after_deselect — выбор снят, на экране A: правится контур A
    store1 = fresh_store("deselect")
    logs1 = []
    fake10, sel10 = editor_app(store1, logs1)
    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
        sel10[:] = [str(va)]
        fake10._selected_file()             # выбрали A: на экране A
        sel10[:] = []
        fake10._selected_file()             # Ctrl-клик снял выбор: на экране всё ещё A
        fake10._toggle_mask_edit()          # начали правку видимого контура
        owner = fake10._mask_edit_src
        fake10._mask_points = list(a_edit)
        sel10[:] = [str(va)]
        fake10._selected_file()             # снова выбрали A
        processed10 = run_batch(fake10)
    got = {"владелец правки": Path(owner).stem if owner else None,
           "сохранён A": saved_in(store1, va), "сохранён B": saved_in(store1, vb),
           "обработан A": processed10.get("va"), "обработан B": processed10.get("vb")}
    ok = (got["владелец правки"] == "va" and got["сохранён A"] == a_edit
          and got["сохранён B"] == b_old and got["обработан A"] == a_edit
          and got["обработан B"] == b_old)
    check(results, "А3 правка после снятия выбора", ok, f"{got}")

    # test_switch_save_failure — запись контура A не удалась: правка не теряется
    store2 = fresh_store("savefail")
    logs2 = []
    fake11, sel11 = editor_app(store2, logs2)
    a_json = store2 / f"{va.stem}.json"
    real_write = Path.write_text

    def deny_a(self, *a, **k):
        if Path(self) == a_json:
            raise PermissionError("файл занят")
        return real_write(self, *a, **k)

    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")), \
            mock.patch.object(Path, "write_text", deny_a):
        sel11[:] = [str(va)]
        fake11._selected_file()
        fake11._toggle_mask_edit()
        fake11._mask_points = list(a_edit)
        sel11[:] = [str(vb)]
        fake11._selected_file()             # переключение сохраняет правку A — запись падает
        sel11[:] = [str(va)]
        fake11._selected_file()             # вернулись к A
        processed11 = run_batch(fake11)
    fail_at = next((i for i, t in enumerate(logs2) if "Не удалось сохранить контур" in t), None)
    false_ok = fail_at is not None and any("Контур маски сохранён" in t for t in logs2[fail_at:])
    got = {"обработан A": processed11.get("va"), "обработан B": processed11.get("vb"),
           "на диске A": saved_in(store2, va), "сбой записан в журнал": fail_at is not None,
           "после сбоя «сохранён»": false_ok}
    ok = (got["обработан A"] == a_edit and got["обработан B"] == b_old
          and got["на диске A"] == a_old and fail_at is not None and not false_ok)
    check(results, "А3 сбой записи контура не теряет правку", ok, f"{got}")

    # test_fast_preview_after_switch — после переключения A→B быстрый просмотр берёт контур B
    store3 = fresh_store("fastprev")
    fake12, sel12 = editor_app(store3, [])
    base = work / "preview-base.png"
    base.write_bytes(b"png")
    fake12._preview_base = base
    fake12._preview_mask_enabled.side_effect = lambda: True
    fake12._fast_mask_refresh = App._fast_mask_refresh.__get__(fake12)
    fast_args = {}

    class CaptureFast:
        def __init__(self, target=None, args=(), **_k):
            fast_args["points"] = [tuple(p) for p in args[2]]

        def start(self):
            pass

    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
        sel12[:] = [str(va)]
        fake12._selected_file()
        fake12._toggle_mask_edit()
        fake12._mask_points = list(a_edit)
        sel12[:] = [str(vb)]
        fake12._selected_file()             # переключились на B
        with mock.patch.object(krasivo.threading, "Thread", CaptureFast):
            fake12._fast_mask_refresh()     # движение растушёвки у B
    job_control.clear()
    check(results, "А3 быстрый просмотр после переключения", fast_args.get("points") == b_old,
          f"точки быстрого просмотра {fast_args.get('points')}, контур B {b_old}")

    # ===== Тесты круга 4 astra (keyflows-fixes-r4) =====
    def deliver_done(fake, src, result):
        """Настоящий обработчик «done» (через _pump_messages) и _add_result."""
        result.write_bytes(b"result")
        rep = {"result": result, "mode": "encode", "size": 1, "duration": 1.0, "bitrate": 1}
        fake.queue.put(("done", (src, rep, "video")))
        fake._pump_messages()

    def saved_or_none(d, f):
        p = d / f"{f.stem}.json"
        return saved_in(d, f) if p.exists() else None

    # test_edit_result_then_rerun — один файл: обработали A, на экране результат R,
    # правим контур, снова «Старт» — правка принадлежит A
    store4 = fresh_store("result1")
    fake13, sel13 = editor_app(store4, [])
    fake13.files = [va]
    ra = work / "va_done.mp4"
    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
        sel13[:] = [str(va)]
        fake13._selected_file()
        deliver_done(fake13, va, ra)
        shown13 = fake13._preview_src
        fake13._toggle_mask_edit()
        owner13 = fake13._mask_edit_src
        fake13._mask_points = list(a_edit)
        processed13 = run_batch(fake13)
    got = {"показан": Path(shown13).stem if shown13 else None,
           "владелец": Path(owner13).stem if owner13 else None,
           "сохранён A": saved_in(store4, va), "сохранён R": saved_or_none(store4, ra),
           "обработан A": processed13.get("va"), "обработано": sorted(processed13)}
    ok = (got["показан"] == "va_done" and got["владелец"] == "va"
          and got["сохранён A"] == a_edit and got["сохранён R"] is None
          and got["обработан A"] == a_edit and got["обработано"] == ["va"])
    check(results, "А3 правка при показанном результате (один файл)", ok, f"{got}")

    # то же с двумя файлами: выбран A, последним приходит результат B
    store5 = fresh_store("result2")
    fake14, sel14 = editor_app(store5, [])
    rb = work / "vb_done.mp4"
    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
        sel14[:] = [str(va)]
        fake14._selected_file()
        deliver_done(fake14, vb, rb)
        fake14._toggle_mask_edit()
        owner14 = fake14._mask_edit_src
        fake14._mask_points = list(a_edit)
        processed14 = run_batch(fake14)
    got = {"владелец": Path(owner14).stem if owner14 else None,
           "сохранён A": saved_in(store5, va), "сохранён B": saved_in(store5, vb),
           "сохранён RB": saved_or_none(store5, rb),
           "обработан A": processed14.get("va"), "обработан B": processed14.get("vb")}
    ok = (got["владелец"] == "va" and got["сохранён A"] == a_edit
          and got["сохранён B"] == b_old and got["сохранён RB"] is None
          and got["обработан A"] == a_edit and got["обработан B"] == b_old)
    check(results, "А3 правка при показанном результате (два файла)", ok, f"{got}")

    # test_enable_static_after_deselect — включили «Статическую маску» после снятия
    # выбора: контур B не затирается контуром A (на диске, в памяти, в обработке)
    def static_case(name, pending_b):
        store = fresh_store(name)
        fake, sel = editor_app(store, [])
        fake.var_chroma.get.return_value = True
        fake.var_smask.get.return_value = True
        fake.var_dmask.get.return_value = False
        b_json = store / f"{vb.stem}.json"
        real_write = Path.write_text

        def deny_b(self, *a, **k):
            if pending_b and Path(self) == b_json:
                raise PermissionError("файл занят")
            return real_write(self, *a, **k)

        if pending_b:
            fake.__dict__["_pending_polygons"][vb] = list(pending_b)
        with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")), \
                mock.patch.object(Path, "write_text", deny_b):
            sel[:] = [str(va)]
            fake._selected_file()
            sel[:] = []
            fake._selected_file()            # Ctrl-клик снял выбор, на экране контур A
            fake._on_smask_change()          # включили «Статическую маску»
            processed = run_batch(fake)
        pend = fake.__dict__.get("_pending_polygons", {}).get(vb)
        return {"сохранён A": saved_in(store, va), "сохранён B": saved_in(store, vb),
                "в памяти B": [tuple(p) for p in pend] if pend else None,
                "обработан A": processed.get("va"), "обработан B": processed.get("vb")}

    got = static_case("static1", None)
    ok = (got["сохранён A"] == a_old and got["сохранён B"] == b_old
          and got["обработан A"] == a_old and got["обработан B"] == b_old)
    check(results, "А3 статическая маска после снятия выбора", ok, f"{got}")
    b_pending = [(0.5, 0.5), (0.9, 0.5), (0.9, 0.9)]
    got = static_case("static2", b_pending)
    ok = (got["сохранён B"] == b_old and got["в памяти B"] == b_pending
          and got["обработан A"] == a_old and got["обработан B"] == b_pending)
    check(results, "А3 статическая маска не затирает несохранённый контур B", ok, f"{got}")

    # ===== Тесты круга 5 astra (keyflows-fixes-r5) =====
    b_pending = [(0.5, 0.5), (0.9, 0.5), (0.9, 0.9)]

    def capture_snapshot(fake):
        """Запуск с перехватом потока: словарь контуров, который получит _worker."""
        captured = {}

        class CaptureThread:
            def __init__(self, target=None, args=(), **_k):
                captured["args"] = args

            def start(self):
                pass

        with mock.patch.object(krasivo.threading, "Thread", CaptureThread):
            fake.start()
        job_control.clear()
        fake.busy = False                     # поток не запускался — окно снова свободно
        args = captured.get("args") or ()
        polys = args[4] if len(args) > 4 else {}
        return {Path(k).stem: ([tuple(p) for p in v] if v else None) for k, v in polys.items()}

    def pending_of(fake, f):
        v = fake.__dict__.get("_pending_polygons", {}).get(f)
        return [tuple(p) for p in v] if v else None

    # test_removed_owner_result_then_deselect — владелец контура (A) убран из
    # очереди, на экране результат, B добавлен снова, выбор снят: B получает свой
    def removed_owner_case(name, pending_b):
        store = fresh_store(name)
        fake, sel = editor_app(store, [])
        fake.files = [va]                     # B раньше убрали из очереди
        if pending_b:
            fake.__dict__["_pending_polygons"][vb] = list(pending_b)
        r = work / f"va_{name}.mp4"
        with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
            sel[:] = [str(va)]
            fake._selected_file()             # контур A на экране
            deliver_done(fake, va, r)         # результат R, показан R
            fake.files.remove(va)             # убрали A (строку списка не трогаем)
            sel[:] = [str(r)]
            fake._selected_file()             # выбран R; R уже показан — контур не грузится
            fake.files.append(vb)             # B снова в очереди
            sel[:] = []
            fake._selected_file()             # Ctrl-клик снял выбор
            snap = capture_snapshot(fake)
            processed = run_batch(fake)
        return {"снимок B": snap.get("vb"), "обработан B": processed.get("vb"),
                "сохранён B": saved_in(store, vb), "в памяти B": pending_of(fake, vb)}

    got = removed_owner_case("removed1", None)
    ok = got["снимок B"] == b_old and got["обработан B"] == b_old and got["сохранён B"] == b_old
    check(results, "А3 владелец убран из очереди: B получает свой контур", ok, f"{got}")
    got = removed_owner_case("removed2", b_pending)
    ok = (got["снимок B"] == b_pending and got["обработан B"] == b_pending
          and got["в памяти B"] == b_pending)
    check(results, "А3 владелец убран из очереди: несохранённый контур B цел", ok, f"{got}")

    # test_static_cycle_after_done_no_selection — после обработки «Статическую
    # маску» выключили и включили: свой контур файла не затирается рамкой
    def static_cycle_case(name, selected, pending_fail):
        store = fresh_store(name)
        fake, sel = editor_app(store, [])
        fake.files = [va]
        fake.var_chroma.get.return_value = True
        fake.var_dmask.get.return_value = False
        a_json = store / f"{va.stem}.json"
        real_write = Path.write_text

        def deny_a(self, *a, **k):
            if pending_fail and Path(self) == a_json:
                raise PermissionError("файл занят")
            return real_write(self, *a, **k)

        r = work / f"va_{name}.mp4"
        with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")), \
                mock.patch.object(Path, "write_text", deny_a):
            sel[:] = [str(va)] if selected else []
            fake._update_video_plan()         # контур A на экране (выбран или нет)
            fake._toggle_mask_edit()
            fake._mask_points = list(a_edit)
            fake._finish_mask_edit()          # правка A сохранена (или осталась в памяти)
            deliver_done(fake, va, r)         # показан результат R
            fake.var_smask.get.return_value = False
            fake._on_smask_change()           # маску выключили
            fake.var_smask.get.return_value = True
            fake._on_smask_change()           # и включили
            points = [tuple(p) for p in fake._mask_points]
            processed = run_batch(fake)
        return {"сохранён A": saved_in(store, va), "в памяти A": pending_of(fake, va),
                "точки": points, "обработан A": processed.get("va")}

    for name, selected, pending_fail in (("cycle1", False, False), ("cycle2", True, False),
                                         ("cycle3", False, True)):
        got = static_cycle_case(name, selected, pending_fail)
        ok = got["обработан A"] == a_edit and got["точки"] == a_edit and (
            got["в памяти A"] == a_edit if pending_fail else got["сохранён A"] == a_edit)
        label = ("выбран" if selected else "не выбран") + (", запись падает" if pending_fail else "")
        check(results, f"А3 маска выкл/вкл после обработки ({label})", ok, f"{got}")

    # вариант посреди правки: выбор с A снят, маску выключили (правка A
    # завершается и грузит B), затем включили — контур B не затирается
    store6 = fresh_store("cycle4")
    fake15, sel15 = editor_app(store6, [])
    fake15.var_chroma.get.return_value = True
    fake15.var_dmask.get.return_value = False
    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
        sel15[:] = [str(va)]
        fake15._selected_file()
        fake15._toggle_mask_edit()
        fake15._mask_points = list(a_edit)
        sel15[:] = []
        fake15._selected_file()
        fake15.var_smask.get.return_value = False
        fake15._on_smask_change()
        fake15.var_smask.get.return_value = True
        fake15._on_smask_change()
        processed15 = run_batch(fake15)
    got = {"сохранён A": saved_in(store6, va), "сохранён B": saved_in(store6, vb),
           "обработан A": processed15.get("va"), "обработан B": processed15.get("vb")}
    ok = (got["сохранён A"] == a_edit and got["сохранён B"] == b_old
          and got["обработан A"] == a_edit and got["обработан B"] == b_old)
    check(results, "А3 маска выкл/вкл посреди правки после снятия выбора", ok, f"{got}")

    # test_start_snapshot_loaded_owner — снимок при запуске: контур на экране
    # получает его владелец A, даже когда выбор снят и JSON A не читается
    store7 = fresh_store("snapshot")
    fake16, sel16 = editor_app(store7, [])
    a_json7 = store7 / f"{va.stem}.json"
    real_read = Path.read_text

    def deny_read_a(self, *a, **k):
        if Path(self) == a_json7:
            raise PermissionError("файл занят")
        return real_read(self, *a, **k)

    with mock.patch.object(krasivo.vcore, "probe_video", side_effect=OSError("нет файла")):
        sel16[:] = [str(va)]
        fake16._selected_file()               # контур A на экране
        sel16[:] = []
        fake16._selected_file()               # выбор снят, последний файл — B
        with mock.patch.object(Path, "read_text", deny_read_a):
            snap16 = capture_snapshot(fake16)
    ok = snap16.get("va") == a_old and snap16.get("vb") == b_old
    check(results, "А3 снимок при запуске: контур на экране — владельцу", ok, f"{snap16}")

    print(f"ИТОГ: {sum(ok for _, ok in results)}/{len(results)} PASS")
    sys.exit(0 if all(ok for _, ok in results) else 1)


if __name__ == "__main__":
    main()
