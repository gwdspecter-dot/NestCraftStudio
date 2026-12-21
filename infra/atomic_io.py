"""Атомарная запись текстовых файлов без частичной перезаписи и потери прав."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from infra.logging_setup import get_logger

_log = get_logger("atomic_io")


def _atomic_write_text(path: Path, payload: str) -> None:
    """Атомарная запись текста через временный файл в той же директории с сохранением прав."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        try:
            if path.exists():
                shutil.copymode(path, tmp_name)
            else:
                um = os.umask(0)
                os.umask(um)
                os.chmod(tmp_name, 0o666 & ~um)
        except OSError:
            _log.debug("Could not apply file permissions on %s", tmp_name, exc_info=True)
        os.replace(tmp_name, path)
    except Exception:  # noqa: BLE001 — убираем временный файл при любой ошибке записи и пробрасываем исключение
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            _log.debug("Could not remove temporary file %s after failure", tmp_name, exc_info=True)
        raise
