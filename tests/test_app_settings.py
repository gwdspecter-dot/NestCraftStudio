"""Тесты настроек приложения (тема, горячие клавиши) и Backup в рабочей папке."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain import ports as domain_ports
from infra.app_settings import (
    BACKUP_FORMAT_KIND,
    DEFAULT_BACKUP_FILENAME,
    default_settings_backup_path,
    export_settings_backup,
    get_shortcut_overrides,
    get_theme_mode,
    import_settings_backup,
    normalize_theme_mode,
    set_shortcut_overrides,
    set_theme_mode,
)
from infra.workspace import load_app_settings, save_app_settings


def test_backup_subdir_registered() -> None:
    assert domain_ports.WORKSPACE_SUBDIRS["backup"] == "Backup"
    assert domain_ports.get_workspace_subdir("backup").name == "Backup"


def test_theme_mode_roundtrip_and_validation(tmp_path: Path) -> None:
    assert get_theme_mode(tmp_path) == "system"
    assert normalize_theme_mode("DARK") == "dark"
    assert normalize_theme_mode("light") == "light"
    assert normalize_theme_mode("unknown") == "system"

    assert set_theme_mode("dark", tmp_path) == "dark"
    assert get_theme_mode(tmp_path) == "dark"

    assert set_theme_mode("invalid", tmp_path) == "system"
    assert get_theme_mode(tmp_path) == "system"


def test_shortcut_overrides_roundtrip(tmp_path: Path) -> None:
    assert get_shortcut_overrides(tmp_path) == {}
    saved = set_shortcut_overrides(
        {"edit.duplicate": "Ctrl+Shift+D", " ": "X", "bad_val": 123},  # type: ignore[dict-item]
        tmp_path,
    )
    assert saved == {"edit.duplicate": "Ctrl+Shift+D"}
    assert get_shortcut_overrides(tmp_path) == {"edit.duplicate": "Ctrl+Shift+D"}

    assert set_shortcut_overrides({}, tmp_path) == {}
    assert "shortcuts" not in load_app_settings(tmp_path)


def test_export_and_import_settings_backup_in_workspace(tmp_path: Path) -> None:
    src_profile = tmp_path / "profile_src"
    dst_profile = tmp_path / "profile_dst"
    ws_root = tmp_path / "workspace"

    save_app_settings(
        {
            "workspace_dir": str(ws_root),
            "theme_mode": "dark",
            "shortcuts": {"view.iso": "Ctrl+5", "tools.measure": "R"},
        },
        src_profile,
    )
    save_app_settings({"workspace_dir": str(tmp_path / "other_ws")}, dst_profile)

    backup_path = export_settings_backup(
        profile_dir=src_profile,
        workspace_root=ws_root,
    )
    assert backup_path == default_settings_backup_path(ws_root)
    assert backup_path == ws_root / "Backup" / DEFAULT_BACKUP_FILENAME
    payload = json.loads(backup_path.read_text(encoding="utf-8"))
    assert payload["format"] == BACKUP_FORMAT_KIND
    assert payload["settings"]["theme_mode"] == "dark"

    merged = import_settings_backup(backup_path, profile_dir=dst_profile)
    assert merged["theme_mode"] == "dark"
    assert merged["shortcuts"] == {"view.iso": "Ctrl+5", "tools.measure": "R"}
    # По умолчанию текущий workspace_dir целевой машины не перезаписывается
    assert merged["workspace_dir"] == str(tmp_path / "other_ws")


def test_import_backup_rejects_invalid_structure(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps({"format": BACKUP_FORMAT_KIND, "settings": "nope"}), encoding="utf-8")
    with pytest.raises(ValueError):
        import_settings_backup(bad_file, profile_dir=tmp_path / "profile")

    missing = tmp_path / "missing.json"
    with pytest.raises(FileNotFoundError):
        import_settings_backup(missing, profile_dir=tmp_path / "profile")
