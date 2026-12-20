"""Тесты единой рабочей папки пользователя («как в Базисе»), миграции и настроек."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain import ports as domain_ports
from domain.fastener_constructor import load_confirmat_rows, save_confirmat_rows, ConfirmatParams
from domain.joint_schemes import load_joint_scheme_library
from domain.machining_constructor import machining_storage_file
from infra import project_io
from infra.catalog.catalog_service import CatalogService
from infra.workspace import (
    CATALOG_DB_FILENAME,
    ensure_workspace_ready,
    ensure_workspace_structure,
    get_configured_workspace_dir,
    load_app_settings,
    migrate_legacy_user_data,
    resolve_texture_path,
    save_app_settings,
    switch_workspace_dir,
    to_workspace_texture_path,
    workspace_subdir,
)


def test_domain_ports_workspace_provider_and_subdirs(tmp_path: Path) -> None:
    """Порты рабочей папки поддерживают провайдеры, fallback и все разделы."""
    prev_ws = domain_ports._workspace_dir_provider
    try:
        domain_ports.register_workspace_dir_provider(None)
        fallback = domain_ports.get_workspace_dir()
        assert isinstance(fallback, Path)
        assert "NestCraft" in str(fallback)

        custom_ws = tmp_path / "MyWorkspace"
        domain_ports.register_workspace_dir_provider(lambda: custom_ws)
        assert domain_ports.get_workspace_dir() == custom_ws
        assert domain_ports.get_workspace_subdir("database") == custom_ws / "База данных"
        assert domain_ports.get_workspace_subdir("textures") == custom_ws / "Текстуры"
        assert domain_ports.get_workspace_subdir("fasteners") == custom_ws / "Фурнитура"
        assert domain_ports.get_workspace_subdir("libraries") == custom_ws / "Библиотеки"
        assert domain_ports.get_workspace_subdir("projects") == custom_ws / "Проекты"
        assert domain_ports.get_workspace_subdir("documents") == custom_ws / "Документы"

        with pytest.raises(KeyError):
            domain_ports.get_workspace_subdir("unknown_section")
    finally:
        domain_ports.register_workspace_dir_provider(prev_ws)


def test_workspace_settings_and_structure(tmp_path: Path) -> None:
    """Настройки сохраняются в профиле, а рабочая папка создаёт все 6 разделов."""
    profile_dir = tmp_path / "profile"
    ws_root = tmp_path / "Docs" / "NestCraft"

    assert load_app_settings(profile_dir) == {}
    save_app_settings({"workspace_dir": str(ws_root)}, profile_dir)
    assert get_configured_workspace_dir(profile_dir) == ws_root

    created = ensure_workspace_structure(ws_root)
    assert created == ws_root
    for folder in ("База данных", "Текстуры", "Фурнитура", "Библиотеки", "Проекты", "Документы"):
        assert (ws_root / folder).is_dir()


def test_migrate_legacy_user_data_copies_without_overwriting(tmp_path: Path) -> None:
    """Миграция переносит БД и JSON из старого AppData, не затирая существующие файлы."""
    legacy = tmp_path / "legacy_appdata"
    (legacy / "catalog").mkdir(parents=True)
    (legacy / "catalog" / CATALOG_DB_FILENAME).write_bytes(b"legacy-sqlite-bytes")
    (legacy / "fastener_constructor_rows.json").write_text('{"selected": 0, "rows": []}', encoding="utf-8")
    (legacy / "joint_schemes.json").write_text('{"groups": [], "schemes": []}', encoding="utf-8")
    (legacy / "machining_constructor_rows.json").write_text('{"groove": []}', encoding="utf-8")

    ws_root = tmp_path / "workspace"
    migrated = migrate_legacy_user_data(legacy_dir=legacy, target_workspace=ws_root)
    assert len(migrated) == 4
    assert (ws_root / "База данных" / CATALOG_DB_FILENAME).read_bytes() == b"legacy-sqlite-bytes"
    assert (ws_root / "Фурнитура" / "fastener_constructor_rows.json").is_file()
    assert (ws_root / "Фурнитура" / "joint_schemes.json").is_file()
    assert (ws_root / "Библиотеки" / "machining_constructor_rows.json").is_file()
    # Исходные файлы сохраняются как бэкап
    assert (legacy / "catalog" / CATALOG_DB_FILENAME).is_file()

    # Повторный запуск не затирает уже изменённые файлы в рабочей папке
    (ws_root / "Фурнитура" / "joint_schemes.json").write_text('{"custom": true}', encoding="utf-8")
    second = migrate_legacy_user_data(legacy_dir=legacy, target_workspace=ws_root)
    assert second == []
    assert (ws_root / "Фурнитура" / "joint_schemes.json").read_text(encoding="utf-8") == '{"custom": true}'


def test_switch_workspace_dir_move_and_connect(tmp_path: Path) -> None:
    """Смена рабочей папки переносит данные или подключает готовую папку и обновляет settings.json."""
    profile_dir = tmp_path / "profile"
    ws1 = tmp_path / "WS1"
    ws2 = tmp_path / "WS2"
    ws3 = tmp_path / "WS3"

    save_app_settings({"workspace_dir": str(ws1)}, profile_dir)
    ensure_workspace_structure(ws1)
    (ws1 / "База данных" / CATALOG_DB_FILENAME).write_bytes(b"db-1")
    (ws1 / "База данных" / f"{CATALOG_DB_FILENAME}-wal").write_bytes(b"transient-wal")
    (ws1 / "Текстуры" / "Egger").mkdir(parents=True)
    (ws1 / "Текстуры" / "Egger" / "oak.jpg").write_bytes(b"jpg-bytes")
    (ws1 / "Проекты" / "wardrobe.ncs").write_text("{}", encoding="utf-8")

    # В ws2 уже есть собственный проект с тем же именем — не должен быть перезаписан
    ensure_workspace_structure(ws2)
    (ws2 / "Проекты" / "wardrobe.ncs").write_text('{"keep": true}', encoding="utf-8")

    before_calls: list[str] = []
    res_move = switch_workspace_dir(
        ws2,
        mode="move",
        profile_dir=profile_dir,
        before_switch=lambda: before_calls.append("closed"),
    )
    assert before_calls == ["closed"]
    assert res_move.changed is True
    assert res_move.copied_files == 2  # db + oak.jpg (wal пропущен)
    assert res_move.skipped_files == 1  # wardrobe.ncs уже был в ws2
    assert (ws2 / "База данных" / CATALOG_DB_FILENAME).read_bytes() == b"db-1"
    assert not (ws2 / "База данных" / f"{CATALOG_DB_FILENAME}-wal").exists()
    assert (ws2 / "Текстуры" / "Egger" / "oak.jpg").read_bytes() == b"jpg-bytes"
    assert (ws2 / "Проекты" / "wardrobe.ncs").read_text(encoding="utf-8") == '{"keep": true}'
    assert get_configured_workspace_dir(profile_dir) == ws2.resolve()

    # Режим connect: ничего не копирует из ws2, только создаёт структуру в ws3
    res_connect = switch_workspace_dir(ws3, mode="connect", profile_dir=profile_dir)
    assert res_connect.changed is True
    assert res_connect.copied_files == 0
    assert (ws3 / "Текстуры").is_dir()
    assert not (ws3 / "Текстуры" / "Egger" / "oak.jpg").exists()

    # Сброс на путь по умолчанию
    res_default = switch_workspace_dir(None, mode="connect", profile_dir=profile_dir)
    assert res_default.changed is True
    assert load_app_settings(profile_dir).get("workspace_dir") == ""


def test_texture_relative_path_roundtrip(tmp_path: Path) -> None:
    """Пути текстур внутри `Текстуры/` хранятся относительно, внешние остаются абсолютными."""
    ws = ensure_workspace_structure(tmp_path / "WS")
    tex_file = ws / "Текстуры" / "ЛДСП" / "Белый.png"
    tex_file.parent.mkdir(parents=True)
    tex_file.write_bytes(b"png")

    stored_rel = to_workspace_texture_path(tex_file, ws)
    assert stored_rel == "ЛДСП/Белый.png"
    assert resolve_texture_path(stored_rel, ws) == ws / "Текстуры" / "ЛДСП" / "Белый.png"

    other_ws = ensure_workspace_structure(tmp_path / "WS_MOVED")
    assert resolve_texture_path(stored_rel, other_ws) == other_ws / "Текстуры" / "ЛДСП" / "Белый.png"

    outside = (tmp_path / "outside.png").resolve()
    assert to_workspace_texture_path(outside, ws) == str(outside)
    assert resolve_texture_path(outside, ws) == outside
    assert to_workspace_texture_path("", ws) == ""
    assert resolve_texture_path("", ws) is None


def test_domain_storage_uses_workspace_subdirs(tmp_path: Path) -> None:
    """Конструкторы крепежа, схемы и обработки сохраняются в подпапки рабочей папки."""
    prev_ws = domain_ports._workspace_dir_provider
    ws = ensure_workspace_structure(tmp_path / "WS_Domain")
    try:
        domain_ports.register_workspace_dir_provider(lambda: ws)
        save_confirmat_rows([ConfirmatParams("Тест 7×50", 8.0, 5.0, 50.0, 0.0)], 0)
        assert (ws / "Фурнитура" / "fastener_constructor_rows.json").is_file()
        rows, sel = load_confirmat_rows()
        assert sel == 0
        assert rows[0].name == "Тест 7×50"

        lib = load_joint_scheme_library()
        assert len(lib.schemes) > 0
        assert machining_storage_file() == ws / "Библиотеки" / "machining_constructor_rows.json"
    finally:
        domain_ports.register_workspace_dir_provider(prev_ws)


def test_catalog_service_reopen_switches_database(tmp_path: Path) -> None:
    """CatalogService.reopen закрывает старую БД и открывает БД в новой рабочей папке."""
    db1 = tmp_path / "ws1" / "База данных" / CATALOG_DB_FILENAME
    db2 = tmp_path / "ws2" / "База данных" / CATALOG_DB_FILENAME
    svc = CatalogService(db1)
    svc.open()
    try:
        assert svc.db_path == db1
        assert db1.is_file()
        svc.reopen(db2)
        assert svc.db_path == db2
        assert db2.is_file()
        assert len(svc.list_materials(active_only=False)) > 0
    finally:
        svc.close()


def test_suggested_save_filename_respects_default_dir(tmp_path: Path) -> None:
    """По умолчанию новый проект предлагается сохранять в папку проектов, не ломая старый контракт."""
    assert project_io.suggested_save_filename("Новый проект.ncs") == "project.ncs"
    proj_dir = workspace_subdir("projects", tmp_path / "WS")
    assert project_io.suggested_save_filename("Новый проект.ncs", default_dir=proj_dir) == str(
        proj_dir / "project.ncs"
    )
    assert project_io.suggested_save_filename("Шкаф", default_dir=proj_dir) == str(
        proj_dir / "Шкаф.ncs"
    )


def test_ensure_workspace_ready_integrates_profile_and_workspace(tmp_path: Path) -> None:
    """ensure_workspace_ready создаёт подпапки и мигрирует legacy-файлы из указанного профиля."""
    profile = tmp_path / "app_profile"
    ws_target = tmp_path / "docs_ws"
    (profile / "catalog").mkdir(parents=True)
    (profile / "catalog" / CATALOG_DB_FILENAME).write_bytes(b"db-content")
    save_app_settings({"workspace_dir": str(ws_target)}, profile)

    result_dir = ensure_workspace_ready(profile_dir=profile)
    assert result_dir == ws_target
    assert (ws_target / "База данных" / CATALOG_DB_FILENAME).read_bytes() == b"db-content"
    assert (ws_target / "Проекты").is_dir()
    assert (ws_target / "Документы").is_dir()


@pytest.mark.gui
def test_gui_settings_dialog_smoke(qapp, tmp_path: Path, monkeypatch) -> None:
    """Диалог настроек рабочей папки создаётся и корректно меняет путь в изолированном профиле."""
    from ui.settings_dialog import SettingsDialog

    profile = tmp_path / "profile"
    ws1 = tmp_path / "WS1"
    ws2 = tmp_path / "WS2"
    save_app_settings({"workspace_dir": str(ws1)}, profile)
    ensure_workspace_structure(ws1)
    (ws1 / "Проекты" / "sample.ncs").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("ui.settings_dialog.user_data_dir", lambda: profile)
    monkeypatch.setattr("ui.settings_dialog.get_configured_workspace_dir", lambda: get_configured_workspace_dir(profile))
    monkeypatch.setattr(
        "ui.settings_dialog.switch_workspace_dir",
        lambda new_root, mode="move", before_switch=None: switch_workspace_dir(
            new_root, mode=mode, profile_dir=profile, before_switch=before_switch
        ),
    )

    dlg = SettingsDialog()
    assert dlg._path_edit.text() == str(ws1)
    dlg._path_edit.setText(str(ws2))
    dlg._on_accept()
    assert dlg.switch_result is not None
    assert dlg.switch_result.changed is True
    assert (ws2 / "Проекты" / "sample.ncs").is_file()
