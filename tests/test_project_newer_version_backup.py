"""Тесты защиты файлов проекта, созданных более новой версией формата (T1)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from infra.project_io import (
    ProjectLoadResult,
    extract_loaded_newer_version,
    load_project,
    save_project,
    should_warn_newer_version_overwrite,
)
from infra.version import FORMAT_VERSION

FUTURE_VERSION = "99.0.0"


def _write_newer_version_file(path: Path, version: str = FUTURE_VERSION, marker: str = "v1") -> None:
    save_project(path, [], "demo")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    data["future_feature"] = {"important": [1, 2, 3], "marker": marker}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_save_over_newer_version_creates_backup_preserving_future_fields(tmp_path: Path) -> None:
    proj = tmp_path / "a.ncs"
    _write_newer_version_file(proj, version=FUTURE_VERSION, marker="orig")

    loaded = load_project(proj)
    assert loaded.version == FUTURE_VERSION
    assert loaded.warnings

    save_project(proj, loaded.blocks, loaded.name)

    backups = sorted(tmp_path.glob(f"a.ncs.v{FUTURE_VERSION}.bak*"))
    assert len(backups) == 1
    assert backups[0].name == f"a.ncs.v{FUTURE_VERSION}.bak"

    backup_data = json.loads(backups[0].read_text(encoding="utf-8"))
    assert backup_data["version"] == FUTURE_VERSION
    assert backup_data["future_feature"] == {"important": [1, 2, 3], "marker": "orig"}

    saved_data = json.loads(proj.read_text(encoding="utf-8"))
    assert saved_data["version"] == FORMAT_VERSION


def test_repeated_save_over_newer_version_does_not_overwrite_existing_backup(tmp_path: Path) -> None:
    proj = tmp_path / "a.ncs"
    _write_newer_version_file(proj, version=FUTURE_VERSION, marker="first")
    save_project(proj, [], "demo")

    # Снова подменяем основной файл более новой версией с другими данными
    _write_newer_version_file(proj, version=FUTURE_VERSION, marker="second")
    save_project(proj, [], "demo")

    first_bak = tmp_path / f"a.ncs.v{FUTURE_VERSION}.bak"
    second_bak = tmp_path / f"a.ncs.v{FUTURE_VERSION}.bak.1"
    assert first_bak.is_file()
    assert second_bak.is_file()

    assert json.loads(first_bak.read_text(encoding="utf-8"))["future_feature"]["marker"] == "first"
    assert json.loads(second_bak.read_text(encoding="utf-8"))["future_feature"]["marker"] == "second"


def test_save_over_current_or_older_version_creates_no_backup(tmp_path: Path) -> None:
    proj = tmp_path / "normal.ncs"
    save_project(proj, [], "demo")
    save_project(proj, [], "demo_updated")
    assert list(tmp_path.glob("*.bak*")) == []

    # Более старая версия также не должна создавать .bak
    data = json.loads(proj.read_text(encoding="utf-8"))
    data["version"] = "0.0.1"
    proj.write_text(json.dumps(data), encoding="utf-8")
    save_project(proj, [], "demo_migrated")
    assert list(tmp_path.glob("*.bak*")) == []


def test_save_over_corrupted_json_or_missing_version_succeeds_without_backup(tmp_path: Path) -> None:
    broken = tmp_path / "broken.ncs"
    broken.write_text("{not valid json", encoding="utf-8")
    save_project(broken, [], "recovered")
    assert json.loads(broken.read_text(encoding="utf-8"))["version"] == FORMAT_VERSION
    assert list(tmp_path.glob("broken.ncs*.bak*")) == []

    no_ver = tmp_path / "no_version.ncs"
    no_ver.write_text(json.dumps({"format": "NestCraft", "blocks": []}), encoding="utf-8")
    save_project(no_ver, [], "recovered2")
    assert json.loads(no_ver.read_text(encoding="utf-8"))["version"] == FORMAT_VERSION
    assert list(tmp_path.glob("no_version.ncs*.bak*")) == []

    list_json = tmp_path / "list.ncs"
    list_json.write_text("[1, 2, 3]", encoding="utf-8")
    save_project(list_json, [], "recovered3")
    assert json.loads(list_json.read_text(encoding="utf-8"))["version"] == FORMAT_VERSION
    assert list(tmp_path.glob("list.ncs*.bak*")) == []


def test_backup_copy_failure_aborts_save_and_keeps_original_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "protected.ncs"
    _write_newer_version_file(proj, version=FUTURE_VERSION, marker="keep_me")

    def _fail_copy2(*_args, **_kwargs):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(shutil, "copy2", _fail_copy2)

    with pytest.raises(OSError, match="резервную копию"):
        save_project(proj, [], "overwrite_attempt")

    # Исходный файл более новой версии остался нетронутым
    after = json.loads(proj.read_text(encoding="utf-8"))
    assert after["version"] == FUTURE_VERSION
    assert after["future_feature"]["marker"] == "keep_me"


def test_extract_loaded_newer_version_and_warn_predicate(tmp_path: Path) -> None:
    newer_res = ProjectLoadResult("demo", [], version=FUTURE_VERSION)
    current_res = ProjectLoadResult("demo", [], version=FORMAT_VERSION)
    older_res = ProjectLoadResult("demo", [], version="0.0.1")
    legacy_tuple = ("demo", [])

    assert extract_loaded_newer_version(newer_res) == FUTURE_VERSION
    assert extract_loaded_newer_version(current_res) is None
    assert extract_loaded_newer_version(older_res) is None
    assert extract_loaded_newer_version(legacy_tuple) is None

    existing = tmp_path / "exists.ncs"
    existing.write_text("{}", encoding="utf-8")
    missing = tmp_path / "missing.ncs"

    assert should_warn_newer_version_overwrite(FUTURE_VERSION, existing) is True
    assert should_warn_newer_version_overwrite(FUTURE_VERSION, missing) is False
    assert should_warn_newer_version_overwrite(FORMAT_VERSION, existing) is False
    assert should_warn_newer_version_overwrite(None, existing) is False
    assert should_warn_newer_version_overwrite(FUTURE_VERSION, None) is False


@pytest.mark.gui
def test_save_project_action_prompts_on_newer_version_and_respects_choice(tmp_path: Path) -> None:
    pytest.importorskip("PyQt6")
    from ui.main_window_core.project_io_actions import MainWindowProjectIOMixin

    proj = tmp_path / "future.ncs"
    _write_newer_version_file(proj, version=FUTURE_VERSION)

    class _DummyWorkspace:
        def current_viewport(self):
            return object()

    class _DummyWindow(MainWindowProjectIOMixin):
        def __init__(self, choice: str) -> None:
            self.workspace = _DummyWorkspace()
            self.project_path: str | None = str(proj)
            self._loaded_from_newer_version: str | None = FUTURE_VERSION
            self._choice = choice
            self.prompted_versions: list[str] = []
            self.written_paths: list[str] = []
            self.save_as_called = 0

        def _confirm_newer_version_overwrite(self, file_version: str) -> str:
            self.prompted_versions.append(file_version)
            return self._choice

        def _write_project(self, path: str) -> None:
            self.written_paths.append(path)
            self._loaded_from_newer_version = None

        def save_project_as(self) -> None:
            self.save_as_called += 1

    win_cancel = _DummyWindow("cancel")
    win_cancel.save_project_action()
    assert win_cancel.prompted_versions == [FUTURE_VERSION]
    assert win_cancel.written_paths == []
    assert win_cancel.save_as_called == 0

    win_save_as = _DummyWindow("save_as")
    win_save_as.save_project_action()
    assert win_save_as.prompted_versions == [FUTURE_VERSION]
    assert win_save_as.written_paths == []
    assert win_save_as.save_as_called == 1

    win_overwrite = _DummyWindow("overwrite")
    win_overwrite.save_project_action()
    assert win_overwrite.prompted_versions == [FUTURE_VERSION]
    assert win_overwrite.written_paths == [str(proj)]
    assert win_overwrite.save_as_called == 0
    # Повторное сохранение после сброса флага не показывает диалог
    win_overwrite.save_project_action()
    assert win_overwrite.prompted_versions == [FUTURE_VERSION]
    assert len(win_overwrite.written_paths) == 2
