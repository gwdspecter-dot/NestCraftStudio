"""Сохранение и загрузка проекта NestCraft (.ncs / .b3d), автосохранение с PID-изоляцией и фасад I/O."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Callable

from infra.logging_setup import get_logger, user_data_dir
from infra.project_migrations import (
    MIGRATION_STEPS,
    _EDGE_SIDES,
    _iter_panel_dicts,
    _migrate_to_0_0_2,
    _migrate_to_0_0_3,
    _migrate_to_0_0_4,
    _migrate_to_0_0_5,
    _migrate_to_0_0_6,
    _migrate_to_0_0_7,
    _migrate_to_0_0_8,
    _migrate_to_0_0_9,
    _migrate_to_0_0_10,
    _migrate_to_0_0_11,
    _migrate_to_0_0_12,
    _migrate_to_0_0_13,
    _migrate_to_0_0_14,
    _migrate_to_0_0_15,
    _migrate_to_0_0_16,
    _migrate_to_0_0_17,
    _migrate_to_0_0_18,
    _parse_version,
    migrate_project_dict,
    version_cmp,
)
from infra.project_serializer import (
    DEFAULT_PROJECT_NAME,
    FILE_FILTER,
    LEGACY_PROJECT_EXTENSIONS,
    OPEN_FILE_FILTER,
    PROJECT_EXTENSION,
    SAVE_FILE_FILTER,
    SUPPORTED_PROJECT_EXTENSIONS,
    ProjectDataSnapshot,
    ProjectLoadResult,
    _atomic_write_text,
    _backup_if_newer_version,
    _block_from_dict,
    _block_to_dict,
    _panel_from_dict,
    _panel_to_dict,
    _serialize_bounding_frame,
    _serialize_room_workspace,
    collect_missing_edges,
    collect_missing_materials,
    extract_loaded_newer_version,
    is_supported_project_path,
    load_project,
    materialize_project_snapshot,
    read_project_snapshot,
    save_project,
    scene_from_dict,
    scene_to_dict,
    should_warn_newer_version_overwrite,
    suggested_save_filename,
)
from infra.recent_files import (
    MAX_RECENT_FILES,
    RecentFileEntry,
    _save_recent_files_list,
    add_recent_file,
    build_recent_file_entries,
    clear_recent_files,
    load_recent_files,
    recent_files_path,
    remove_recent_file,
)
from infra.version import FORMAT_VERSION, MIN_SUPPORTED_VERSION
from models.bounding_frame import BoundingFrame
from models.room_frame import RoomWorkspace

_log = get_logger("project_io")
_AUTOSAVE_GLOBS: tuple[str, ...] = ("autosave_recovery*.ncs", "autosave_recovery*.b3d")
_SELF_PROCESS_START: float = time.time()

__all__ = [
    "DEFAULT_PROJECT_NAME", "FILE_FILTER", "FORMAT_VERSION", "LEGACY_PROJECT_EXTENSIONS",
    "MAX_RECENT_FILES", "MIGRATION_STEPS", "MIN_SUPPORTED_VERSION", "OPEN_FILE_FILTER",
    "PROJECT_EXTENSION", "ProjectDataSnapshot", "ProjectLoadResult", "RecentFileEntry",
    "SAVE_FILE_FILTER", "SUPPORTED_PROJECT_EXTENSIONS", "_AUTOSAVE_GLOBS", "_EDGE_SIDES",
    "_PID_ALIVE_CHECKER", "_PROCESS_START_CHECKER", "_PROCESS_START_TOLERANCE_SEC",
    "_WIN_K32", "_atomic_write_text", "_backup_if_newer_version", "_block_from_dict", "_block_to_dict",
    "_ensure_win_k32", "_filetime_to_unix", "_inspect_autosave_candidate",
    "_iter_autosave_candidates", "_iter_panel_dicts", "_migrate_to_0_0_2",
    "_migrate_to_0_0_3", "_migrate_to_0_0_4", "_migrate_to_0_0_5", "_migrate_to_0_0_6",
    "_migrate_to_0_0_7", "_migrate_to_0_0_8", "_migrate_to_0_0_9", "_migrate_to_0_0_10",
    "_migrate_to_0_0_11", "_migrate_to_0_0_12", "_migrate_to_0_0_13", "_migrate_to_0_0_14",
    "_migrate_to_0_0_15", "_migrate_to_0_0_16", "_migrate_to_0_0_17",
    "_migrate_to_0_0_18", "_panel_from_dict",
    "_panel_to_dict", "_parse_version", "_pid_alive_native", "_save_recent_files_list",
    "_serialize_bounding_frame", "_serialize_room_workspace", "add_recent_file",
    "autosave_file_path", "build_recent_file_entries", "clear_autosave",
    "clear_recent_files", "collect_missing_edges", "collect_missing_materials",
    "create_autosave_snapshot", "extract_autosave_pid", "extract_autosave_process_start",
    "extract_loaded_newer_version", "find_all_recoverable_autosaves", "find_recoverable_autosave", "has_autosave",
    "is_pid_running", "is_same_process",
    "is_supported_project_path", "load_autosave", "load_project", "load_recent_files",
    "materialize_project_snapshot", "migrate_project_dict", "process_start_time",
    "read_project_snapshot", "recent_files_path", "remove_recent_file", "save_project",
    "scene_from_dict", "scene_to_dict", "should_warn_newer_version_overwrite",
    "suggested_save_filename", "version_cmp",
    "write_autosave", "write_autosave_snapshot",
]


# ── Автосохранение и восстановление после сбоя (план §2.8, ревизия 2 п. 1.11 и 2.4) ────

# Позволяет в модульных тестах подменять проверку активности PID
_PID_ALIVE_CHECKER: Callable[[int], bool] | None = None
# Подмена времени старта процесса (тесты / без OS API)
_PROCESS_START_CHECKER: Callable[[int], float | None] | None = None

# Допуск при сравнении create_time (сек) — ревизия 4 §1.3
_PROCESS_START_TOLERANCE_SEC = 2.0

# WinAPI: сигнатуры один раз (HANDLE на x64 — 64 бита)
_WIN_K32 = None


def _ensure_win_k32():
    """Инициализация WinAPI (в т.ч. если тесты подменили sys.platform после импорта)."""
    global _WIN_K32
    if _WIN_K32 is not None:
        return _WIN_K32
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]  # WinDLL есть только на Windows
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    k32.GetProcessTimes.restype = wintypes.BOOL
    _WIN_K32 = k32
    return k32


if sys.platform == "win32":
    _ensure_win_k32()


def _filetime_to_unix(ft) -> float:
    """FILETIME (100-ns с 1601-01-01) → unix time."""
    val = (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)
    return val / 10_000_000.0 - 11_644_473_600.0


def process_start_time(pid: int) -> float | None:
    """Время старта процесса (unix seconds) или None, если недоступно."""
    if _PROCESS_START_CHECKER is not None:
        try:
            return _PROCESS_START_CHECKER(int(pid))
        except Exception:  # noqa: BLE001 — тестовый или платформенный колбэк может бросить любое исключение
            _log.debug("Ошибка в _PROCESS_START_CHECKER для pid=%s", pid, exc_info=True)
            return None
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None

    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = _ensure_win_k32()
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            ctime = wintypes.FILETIME()
            etime = wintypes.FILETIME()
            ktime = wintypes.FILETIME()
            utime = wintypes.FILETIME()
            if not k32.GetProcessTimes(
                handle, ctypes.byref(ctime), ctypes.byref(etime),
                ctypes.byref(ktime), ctypes.byref(utime),
            ):
                return None
            return _filetime_to_unix(ctime)
        finally:
            k32.CloseHandle(handle)

    # Linux: /proc/<pid>/stat field 22 (starttime, ticks since boot) + btime
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/stat", encoding="utf-8") as f:
                btime = None
                for line in f:
                    if line.startswith("btime "):
                        btime = float(line.split()[1])
                        break
            with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                stat = f.read()
            # comm may contain spaces/parens — split after last ')'
            rparen = stat.rfind(")")
            fields = stat[rparen + 2 :].split()
            start_ticks = float(fields[19])  # field 22 → index 19 after comm
            ticks = float(os.sysconf("SC_CLK_TCK") or 100)
            if btime is not None:
                return btime + start_ticks / ticks
        except (OSError, ValueError, IndexError):
            _log.debug("Не удалось прочитать время старта процесса %s из /proc", pid, exc_info=True)
            return None
    if pid == os.getpid():
        return _SELF_PROCESS_START
    return None


def _pid_alive_native(pid: int) -> bool:
    """Проверка «процесс жив» без сигнала, который на Windows убивает цель.

    Linux/macOS: ``os.kill(pid, 0)`` — безопасный probe.
    Windows: ``OpenProcess`` + ``GetExitCodeProcess`` (STILL_ACTIVE=259)
    с объявленными argtypes/restype (ревизия 4 §1.3).
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = _ensure_win_k32()
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return int(code.value) == STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)

    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def is_pid_running(pid: int | None) -> bool:
    """Возвращает True, если процесс с указанным PID существует и активен в ОС."""
    if pid is None:
        return False
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    if _PID_ALIVE_CHECKER is not None:
        return bool(_PID_ALIVE_CHECKER(pid_int))
    if pid_int == os.getpid():
        return True
    return _pid_alive_native(pid_int)


def is_same_process(pid: int | None, expected_start: float | None) -> bool:
    """True, если PID жив и (если задано) время старта совпадает с expected_start.

    Защита от переиспользования PID (ревизия 4 §1.3): чужой процесс с тем же PID
    не блокирует восстановление autosave.
    """
    if pid is None or not is_pid_running(pid):
        return False
    if expected_start is None:
        return True  # старые файлы без process_start — только PID
    actual = process_start_time(int(pid))
    if actual is None:
        # Не удалось прочитать start time — консервативно считаем «тот же»
        return True
    return abs(float(actual) - float(expected_start)) <= _PROCESS_START_TOLERANCE_SEC


def extract_autosave_pid(path: Path, raw_data: dict | None = None) -> int | None:
    """Извлекает PID владельца из `autosave_meta.pid` или из имени `autosave_recovery_<pid>[_<tab_id>].ncs` / `.b3d`."""
    if isinstance(raw_data, dict):
        meta = raw_data.get("autosave_meta")
        if isinstance(meta, dict) and meta.get("pid") is not None:
            try:
                return int(meta["pid"])
            except (TypeError, ValueError):
                _log.debug("Invalid pid in autosave_meta of %s", path)
    stem = path.stem  # например, autosave_recovery_12345 или autosave_recovery_12345_abc123
    prefix = "autosave_recovery_"
    if stem.startswith(prefix):
        tail = stem[len(prefix):]
        pid_part = tail.split("_", 1)[0]
        if pid_part.isdigit():
            return int(pid_part)
    return None


def _sanitize_tab_id(tab_id: str | None) -> str:
    """Оставляет в идентификаторе вкладки только безопасные для имени файла символы."""
    if not tab_id:
        return ""
    return "".join(ch for ch in str(tab_id) if ch.isalnum() or ch in ("-", "_"))[:32]


def extract_autosave_process_start(raw_data: dict | None) -> float | None:
    """Время старта владельца из autosave_meta.process_start (unix sec)."""
    if not isinstance(raw_data, dict):
        return None
    meta = raw_data.get("autosave_meta")
    if not isinstance(meta, dict) or meta.get("process_start") is None:
        return None
    try:
        return float(meta["process_start"])
    except (TypeError, ValueError):
        return None


def autosave_file_path(
    base_dir: str | Path | None = None,
    *,
    pid: int | None = None,
    tab_id: str | None = None,
) -> Path:
    """Путь к временному файлу автосохранения текущего процесса (с PID и опциональным tab_id)."""
    root = Path(base_dir) if base_dir is not None else (user_data_dir() / "autosave")
    actual_pid = int(pid) if pid is not None else os.getpid()
    safe_tab = _sanitize_tab_id(tab_id)
    suffix = f"_{safe_tab}" if safe_tab else ""
    return root / f"autosave_recovery_{actual_pid}{suffix}{PROJECT_EXTENSION}"


def _iter_autosave_candidates(root: Path) -> list[Path]:
    """Возвращает все файлы автосохранения (`.ncs` и устаревшие `.b3d`) в каталоге."""
    seen: set[Path] = set()
    found: list[Path] = []
    for pattern in _AUTOSAVE_GLOBS:
        for cand in root.glob(pattern):
            if cand not in seen:
                seen.add(cand)
                found.append(cand)
    return found


def create_autosave_snapshot(
    blocks: list,
    project_name: str = DEFAULT_PROJECT_NAME,
    original_path: str | Path | None = None,
    *,
    order_number: str = "",
    bounding_frame: BoundingFrame | dict | None = None,
    workspace_mode: str = "product",
    room_workspace: RoomWorkspace | dict | None = None,
    guides: list | None = None,
    guide_plane_visibility: dict[str, bool] | None = None,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    pid: int | None = None,
    tab_id: str | None = None,
) -> dict:
    """Формирует в памяти чистый словарь-снимок сцены для последующей записи в `QRunnable` (п. 2.4)."""
    actual_pid = int(pid) if pid is not None else os.getpid()
    target = (
        Path(autosave_path)
        if autosave_path is not None
        else autosave_file_path(base_dir, pid=actual_pid, tab_id=tab_id)
    )
    data = scene_to_dict(
        blocks,
        project_name,
        order_number=order_number,
        bounding_frame=bounding_frame,
        workspace_mode=workspace_mode,
        room_workspace=room_workspace,
        guides=guides,
        guide_plane_visibility=guide_plane_visibility,
    )
    start = process_start_time(actual_pid)
    if start is None:
        # fallback для ОС без API времени старта процесса: фиксированный якорь старта модуля
        start = _SELF_PROCESS_START
    data["autosave_meta"] = {
        "original_path": os.path.abspath(str(original_path)) if original_path else "",
        "project_name": str(project_name or DEFAULT_PROJECT_NAME),
        "order_number": str(order_number or "").strip(),
        "timestamp": time.time(),
        "pid": actual_pid,
        "process_start": float(start),
        "tab_id": _sanitize_tab_id(tab_id),
        "target_path": str(target),
    }
    return data


def write_autosave_snapshot(
    snapshot: dict,
    *,
    autosave_path: str | Path | None = None,
) -> Path:
    """Атомарно записывает готовый словарь-снимок автосохранения на диск (безопасно в `QRunnable`)."""
    raw_meta = snapshot.get("autosave_meta")
    meta: dict = raw_meta if isinstance(raw_meta, dict) else {}
    target_str = str(autosave_path or meta.get("target_path") or "")
    target = Path(target_str) if target_str else autosave_file_path(pid=meta.get("pid"))
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2)
    _atomic_write_text(target, payload)
    return target


def write_autosave(
    blocks: list,
    project_name: str = DEFAULT_PROJECT_NAME,
    original_path: str | Path | None = None,
    *,
    order_number: str = "",
    bounding_frame: BoundingFrame | dict | None = None,
    workspace_mode: str = "product",
    room_workspace: RoomWorkspace | dict | None = None,
    guides: list | None = None,
    guide_plane_visibility: dict[str, bool] | None = None,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    pid: int | None = None,
    tab_id: str | None = None,
) -> Path:
    """Атомарно записывает снимок текущего несохранённого проекта во временный файл."""
    snapshot = create_autosave_snapshot(
        blocks,
        project_name=project_name,
        original_path=original_path,
        order_number=order_number,
        bounding_frame=bounding_frame,
        workspace_mode=workspace_mode,
        room_workspace=room_workspace,
        guides=guides,
        guide_plane_visibility=guide_plane_visibility,
        autosave_path=autosave_path,
        base_dir=base_dir,
        pid=pid,
        tab_id=tab_id,
    )
    return write_autosave_snapshot(snapshot, autosave_path=autosave_path)


def _inspect_autosave_candidate(
    candidate: Path,
    *,
    current_pid: int | None = None,
    check_foreign_pid: bool = True,
) -> dict | None:
    """Возвращает распарсенный словарь автосохранения, если файл валиден и не занят живым чужим процессом."""
    if not candidate.is_file():
        return None
    try:
        if candidate.stat().st_size <= 2:
            return None
        raw = json.loads(candidate.read_text(encoding="utf-8"))
        if not (isinstance(raw, dict) and isinstance(raw.get("blocks"), list)):
            return None
        if check_foreign_pid:
            cur_pid = int(current_pid) if current_pid is not None else os.getpid()
            owner_pid = extract_autosave_pid(candidate, raw)
            owner_start = extract_autosave_process_start(raw)
            # Чужой ЖИВОЙ экземпляр (тот же PID+start) — не трогаем.
            # Переиспользованный PID (start не совпал) — можно предлагать восстановление.
            if (
                owner_pid is not None
                and owner_pid != cur_pid
                and is_same_process(owner_pid, owner_start)
            ):
                return None
        return raw
    except Exception:
        _log.debug("Invalid or unreadable autosave candidate %s", candidate, exc_info=True)
        return None


def find_all_recoverable_autosaves(
    *,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    current_pid: int | None = None,
) -> list[Path]:
    """Возвращает все валидные файлы автосохранения для восстановления (от самых свежих к старым)."""
    if autosave_path is not None:
        target = Path(autosave_path)
        raw = _inspect_autosave_candidate(
            target,
            current_pid=current_pid,
            check_foreign_pid=(current_pid is not None),
        )
        return [target] if raw is not None else []

    root = Path(base_dir) if base_dir is not None else (user_data_dir() / "autosave")
    if not root.is_dir():
        return []

    candidates = sorted(
        _iter_autosave_candidates(root),
        key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
        reverse=True,
    )
    return [
        cand
        for cand in candidates
        if _inspect_autosave_candidate(cand, current_pid=current_pid, check_foreign_pid=True) is not None
    ]


def find_recoverable_autosave(
    *,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    current_pid: int | None = None,
) -> Path | None:
    """Находит самый свежий файл автосохранения для восстановления, игнорируя файлы живых параллельных процессов."""
    found = find_all_recoverable_autosaves(
        autosave_path=autosave_path,
        base_dir=base_dir,
        current_pid=current_pid,
    )
    return found[0] if found else None


def has_autosave(
    *,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    current_pid: int | None = None,
) -> bool:
    """True, если существует непустой и валидный файл автосохранения (не занятый другим живым PID)."""
    return (
        find_recoverable_autosave(
            autosave_path=autosave_path,
            base_dir=base_dir,
            current_pid=current_pid,
        )
        is not None
    )


def load_autosave(
    *,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    current_pid: int | None = None,
) -> tuple[ProjectLoadResult, dict]:
    """Загружает проект из файла автосохранения и возвращает (ProjectLoadResult, autosave_meta)."""
    target = find_recoverable_autosave(
        autosave_path=autosave_path,
        base_dir=base_dir,
        current_pid=current_pid,
    )
    if target is None:
        fallback = Path(autosave_path) if autosave_path is not None else autosave_file_path(base_dir, pid=current_pid)
        raise FileNotFoundError(f"Файл автосохранения не найден: {fallback}")
    raw = json.loads(target.read_text(encoding="utf-8"))
    raw_meta = raw.get("autosave_meta") if isinstance(raw, dict) else None
    meta: dict = raw_meta if isinstance(raw_meta, dict) else {}
    meta_out = dict(meta)
    meta_out["autosave_file"] = str(target)
    res = load_project(target)
    return res, meta_out


def quarantine_autosave(autosave_path: str | Path) -> str | None:
    """Переименовывает повреждённый файл автосохранения в `.broken` вместо удаления.

    Возвращает путь к сохранённому карантинному файлу или `None`, если исходный файл
    отсутствует либо переименование не удалось.
    """
    src = Path(autosave_path)
    if not src.exists():
        return None
    base_dst = Path(f"{src}.broken")
    dst = base_dst
    idx = 1
    while dst.exists():
        dst = Path(f"{src}.broken.{idx}")
        idx += 1
    try:
        os.replace(src, dst)
        _log.warning("Damaged autosave quarantined: %s -> %s", src, dst)
        return str(dst)
    except OSError:
        _log.exception("Failed to quarantine autosave file %s", src)
        return None


def quarantine_broken_autosaves(
    *,
    base_dir: str | Path | None = None,
    current_pid: int | None = None,
) -> list[str]:
    """Переносит повреждённые (невалидный JSON / структура) файлы автосохранения в `.broken`.

    Файлы, принадлежащие другому живому процессу (по PID из имени файла), не трогаются.
    """
    root = Path(base_dir) if base_dir is not None else (user_data_dir() / "autosave")
    if not root.is_dir():
        return []
    cur_pid = int(current_pid) if current_pid is not None else os.getpid()
    quarantined: list[str] = []
    for cand in _iter_autosave_candidates(root):
        try:
            raw = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("blocks"), list):
                continue
        except Exception:
            _log.debug("Detected unreadable autosave file %s", cand, exc_info=True)
        owner_pid = extract_autosave_pid(cand)
        if owner_pid is not None and owner_pid != cur_pid and is_pid_running(owner_pid):
            continue
        dst = quarantine_autosave(cand)
        if dst:
            quarantined.append(dst)
    return quarantined


def clear_autosave(
    *,
    autosave_path: str | Path | None = None,
    base_dir: str | Path | None = None,
    pid: int | None = None,
    tab_id: str | None = None,
    clear_orphaned: bool = True,
) -> None:
    """Удаляет временный файл автосохранения вкладки или всего текущего процесса."""
    if autosave_path is not None:
        target = Path(autosave_path)
        try:
            if target.exists():
                target.unlink()
        except OSError:
            _log.exception("Failed to remove autosave file %s", target)
        return

    cur_pid = int(pid) if pid is not None else os.getpid()
    root = Path(base_dir) if base_dir is not None else (user_data_dir() / "autosave")
    if tab_id is not None:
        safe_tab = _sanitize_tab_id(tab_id)
        if safe_tab:
            tab_target = autosave_file_path(base_dir, pid=cur_pid, tab_id=safe_tab)
            try:
                if tab_target.exists():
                    tab_target.unlink()
            except OSError:
                _log.exception("Failed to remove tab autosave file %s", tab_target)
        return

    own_targets = [
        autosave_file_path(base_dir, pid=cur_pid),
        *(root / f"autosave_recovery_{cur_pid}{ext}" for ext in LEGACY_PROJECT_EXTENSIONS),
    ]
    if root.is_dir():
        for ext in (PROJECT_EXTENSION, *LEGACY_PROJECT_EXTENSIONS):
            own_targets.extend(root.glob(f"autosave_recovery_{cur_pid}_*{ext}"))
    for own_target in own_targets:
        try:
            if own_target.exists():
                own_target.unlink()
        except OSError:
            _log.exception("Failed to remove autosave file %s", own_target)

    if clear_orphaned:
        if root.is_dir():
            for cand in _iter_autosave_candidates(root):
                owner_pid = extract_autosave_pid(cand)
                owner_start = None
                try:
                    raw = json.loads(cand.read_text(encoding="utf-8"))
                    owner_start = extract_autosave_process_start(raw)
                    if owner_pid is None:
                        owner_pid = extract_autosave_pid(cand, raw)
                except Exception:
                    _log.debug("Could not read autosave meta for %s", cand, exc_info=True)
                if (
                    owner_pid is not None
                    and owner_pid != cur_pid
                    and is_same_process(owner_pid, owner_start)
                ):
                    # Файл принадлежит другому запущенному экземпляру — не удаляем!
                    continue
                try:
                    if cand.exists():
                        cand.unlink()
                except OSError:
                    _log.debug("Failed to remove orphaned autosave file %s", cand, exc_info=True)


