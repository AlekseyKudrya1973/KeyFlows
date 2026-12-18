"""Общее управление обработкой: пауза, продолжение, остановка.

Обработка звука и видео запускается в рабочем потоке. Этот модуль хранит
состояние задания и умеет приостанавливать дочерние процессы (ffmpeg,
рабочие процессы маски). Значок в трее и обычная кнопка «Остановить»
пользуются одним и тем же состоянием.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path


class Cancelled(RuntimeError):
    """Пользователь остановил обработку."""


_stopped = threading.Event()
_paused = threading.Event()

_lock = threading.RLock()
_enforcer: threading.Thread | None = None
_enforcer_stop = threading.Event()
_suspended_pids: set[int] = set()
_outputs: set[Path] = set()


# ---------- дочерние процессы Windows ----------

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_SUSPEND_RESUME = 0x0800
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


if sys.platform == "win32":
    _k32 = ctypes.windll.kernel32
    _ntdll = ctypes.windll.ntdll
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE,
                                     ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32FirstW.restype = wintypes.BOOL
    _k32.Process32NextW.argtypes = [wintypes.HANDLE,
                                    ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32NextW.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _ntdll.NtSuspendProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtSuspendProcess.restype = ctypes.c_long
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.restype = ctypes.c_long
else:                                          # на Linux пауза дочерних не нужна
    _k32 = None
    _ntdll = None


def _descendants(root_pid: int) -> list[int]:
    """Все процессы, которые являются потомками текущего."""
    if _k32 is None:
        return []
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        return []
    parents: dict[int, int] = {}
    entry = _PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    try:
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    found: set[int] = set()
    frontier = {root_pid}
    while frontier:
        next_frontier: set[int] = set()
        for pid, ppid in parents.items():
            if ppid in frontier and pid not in found and pid != root_pid:
                found.add(pid)
                next_frontier.add(pid)
        frontier = next_frontier
    return sorted(found)


def _call_process(pid: int, action, access: int = PROCESS_SUSPEND_RESUME):
    if _k32 is None:
        return None
    handle = _k32.OpenProcess(access, False, pid)
    if not handle:
        return None
    try:
        return action(handle)
    finally:
        _k32.CloseHandle(handle)


def _suspend_new() -> None:
    """Приостановить потомков, которых ещё нет в списке приостановленных."""
    for pid in _descendants(os.getpid()):
        with _lock:
            if pid in _suspended_pids:
                continue
        result = _call_process(pid, _ntdll.NtSuspendProcess)
        if result == 0:
            with _lock:
                _suspended_pids.add(pid)


def _resume_all() -> None:
    """Снять приостановку со всех процессов, которые приостанавливали мы."""
    with _lock:
        pids = list(_suspended_pids)
        _suspended_pids.clear()
    for pid in pids:
        _call_process(pid, _ntdll.NtResumeProcess)


def _terminate_descendants() -> None:
    """Завершить все дочерние процессы (ffmpeg, рабочие процессы маски)."""
    if _k32 is None:
        return
    for pid in _descendants(os.getpid()):
        # TerminateProcess не требует PROCESS_SUSPEND_RESUME
        _call_process(pid, lambda handle: _k32.TerminateProcess(handle, 1),
                      access=0x0001)


def _enforcer_loop() -> None:
    while not _enforcer_stop.wait(0.2):
        if not _paused.is_set() or _stopped.is_set():
            return
        _suspend_new()


def _start_enforcer() -> None:
    global _enforcer
    with _lock:
        if _enforcer is not None and _enforcer.is_alive():
            return
        _enforcer_stop.clear()
        _enforcer = threading.Thread(target=_enforcer_loop, daemon=True,
                                     name="KeyFlows-pause")
        _enforcer.start()


def _stop_enforcer() -> None:
    global _enforcer
    _enforcer_stop.set()
    thread = _enforcer
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=1.0)
    _enforcer = None


# ---------- публичное управление ----------

def clear() -> None:
    """Новое задание: снять остановку и паузу, очистить список результатов."""
    _stopped.clear()
    _paused.clear()
    _stop_enforcer()
    if sys.platform == "win32":
        # после прошлой паузы процессы могли остаться в приостановленном виде
        _resume_all()
    with _lock:
        _outputs.clear()


def request_pause() -> None:
    if _stopped.is_set():
        return
    _paused.set()
    if sys.platform == "win32":
        _suspend_new()
        _start_enforcer()


def resume() -> None:
    _paused.clear()
    _stop_enforcer()
    if sys.platform == "win32":
        _resume_all()


def request_stop() -> None:
    """Остановить задание и убрать все его дочерние процессы."""
    _stopped.set()
    _paused.clear()
    _stop_enforcer()
    if sys.platform == "win32":
        _resume_all()
        _terminate_descendants()


def is_paused() -> bool:
    return _paused.is_set() and not _stopped.is_set()


def is_stopped() -> bool:
    return _stopped.is_set()


def check_cancel() -> None:
    if _stopped.is_set():
        raise Cancelled("остановлено пользователем")


def wait_if_paused() -> None:
    while _paused.is_set() and not _stopped.is_set():
        time.sleep(0.05)
    check_cancel()


def checkpoint() -> None:
    """Отметка в длинном цикле: ждём паузу, проверяем остановку."""
    check_cancel()
    wait_if_paused()


# ---------- файлы, созданные заданием ----------

def track_output(path: Path) -> None:
    """Запомнить готовый файл, чтобы удалить его при остановке."""
    try:
        with _lock:
            _outputs.add(Path(path))
    except (OSError, TypeError):
        pass


def cleanup_outputs() -> list[Path]:
    """Удалить файлы, созданные прерванным заданием. Возвращает список."""
    with _lock:
        paths = list(_outputs)
        _outputs.clear()
    removed: list[Path] = []
    for path in paths:
        try:
            if path.exists():
                path.unlink()
                removed.append(path)
        except OSError:
            pass
    return removed


def forget_outputs() -> None:
    """Задание закончилось успешно: его файлы больше не трогаем."""
    with _lock:
        _outputs.clear()
