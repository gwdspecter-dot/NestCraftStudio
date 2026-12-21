"""Тесты перехода формата проекта на `.ncs`, совместимости с `.b3d`, иконки и ассоциации в ОС."""

from __future__ import annotations

import ast
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from infra import file_association as fa
from infra import project_io
from infra.version import APP_VERSION, FORMAT_VERSION
from models.panel import Block, Panel

ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = ROOT / "ui" / "icons"


# ── 1. Расширение `.ncs`, фильтры диалогов и совместимость с `.b3d` ──────────


def test_file_filters_and_extension_constants() -> None:
    assert project_io.PROJECT_EXTENSION == ".ncs"
    assert ".b3d" in project_io.LEGACY_PROJECT_EXTENSIONS
    assert project_io.DEFAULT_PROJECT_NAME == "Новый проект.ncs"
    assert "*.ncs" in project_io.OPEN_FILE_FILTER
    assert "*.b3d" in project_io.OPEN_FILE_FILTER
    assert "*.ncs" in project_io.SAVE_FILE_FILTER
    assert "*.b3d" not in project_io.SAVE_FILE_FILTER
    assert project_io.FILE_FILTER == project_io.OPEN_FILE_FILTER


def test_is_supported_project_path_and_suggested_save_filename(tmp_path: Path) -> None:
    assert project_io.is_supported_project_path("kitchen.ncs")
    assert project_io.is_supported_project_path("LEGACY.B3D")
    assert project_io.is_supported_project_path("export.json")
    assert not project_io.is_supported_project_path("readme.txt")

    assert project_io.suggested_save_filename("Новый проект.ncs") == "project.ncs"
    assert project_io.suggested_save_filename("Новый проект.b3d") == "project.ncs"
    assert project_io.suggested_save_filename("Тумба 600") == "Тумба 600.ncs"
    assert project_io.suggested_save_filename("old_wardrobe.b3d") == "old_wardrobe.ncs"
    assert project_io.suggested_save_filename("new_wardrobe.ncs") == "new_wardrobe.ncs"
    assert project_io.suggested_save_filename("dump.json") == "dump.json"

    legacy_file = tmp_path / "old_wardrobe.b3d"
    assert project_io.suggested_save_filename("old_wardrobe.b3d", legacy_file) == str(
        tmp_path / "old_wardrobe.ncs"
    )


def test_ncs_save_load_roundtrip_and_legacy_b3d_compatibility(tmp_path: Path) -> None:
    """Новый `.ncs` сохраняется/открывается, и старый `.b3d` (включая старые версии схемы) открывается."""
    b = Block("Тумба 600")
    p = Panel("Боковина левая", 0, 0, 0, 16, 720, 560, rebuild=False)
    p.holes.append((8.0, 100.0, 50.0, 5.0, 12.0, "X"))
    b.add_panel(p)

    ncs_path = tmp_path / "kitchen_module.ncs"
    project_io.save_project(ncs_path, [b], "Тумба 600", order_number="ЗАК-42")
    assert ncs_path.is_file()

    loaded_ncs = project_io.load_project(ncs_path)
    assert loaded_ncs.name == "Тумба 600"
    assert loaded_ncs.order_number == "ЗАК-42"
    assert loaded_ncs.version == FORMAT_VERSION
    assert len(loaded_ncs.blocks) == 1
    assert len(loaded_ncs.blocks[0].panels) == 1
    assert loaded_ncs.blocks[0].panels[0].uid == p.uid
    assert len(loaded_ncs.blocks[0].panels[0].holes) == 1

    # Старый файл .b3d v0.0.10 должен открываться и мигрироваться без ошибок
    legacy_b3d = tmp_path / "legacy_order.b3d"
    legacy_payload = {
        "format": "NestCraft",
        "version": "0.0.10",
        "name": "Старый шкаф",
        "blocks": [
            {
                "type": "block",
                "uid": "blk-legacy-1",
                "name": "Корпус старый",
                "joints": [],
                "assoc_refs": [],
                "panels": [
                    {
                        "uid": "pnl-legacy-1",
                        "name": "Полка",
                        "x": 16,
                        "y": 300,
                        "z": 0,
                        "rx": 0.0,
                        "ry": 0.0,
                        "rz": 0.0,
                        "width": 568,
                        "height": 16,
                        "depth": 500,
                        "thickness_axis": 1,
                        "edges": {"top": "", "bottom": "", "left": "", "right": ""},
                        "grooves": [],
                        "holes": [],
                    }
                ],
            }
        ],
    }
    legacy_b3d.write_text(json.dumps(legacy_payload, ensure_ascii=False), encoding="utf-8")

    loaded_legacy = project_io.load_project(legacy_b3d)
    assert loaded_legacy.name == "Старый шкаф"
    assert loaded_legacy.blocks[0].uid == "blk-legacy-1"
    assert loaded_legacy.blocks[0].panels[0].uid == "pnl-legacy-1"
    assert "0.0.10 -> 0.0.11" in loaded_legacy.migrations


def test_autosave_uses_ncs_and_recovers_legacy_b3d(tmp_path: Path, monkeypatch) -> None:
    """Новые автосохранения пишутся в `.ncs`, а старые `.b3d` корректно находятся и очищаются."""
    monkeypatch.setattr(project_io, "_PID_ALIVE_CHECKER", lambda _pid: False)

    target = project_io.autosave_file_path(tmp_path, pid=4242)
    assert target.name == "autosave_recovery_4242.ncs"

    # Создаём устаревший файл автосохранения .b3d от старой версии программы
    legacy_auto = tmp_path / "autosave_recovery_3131.b3d"
    legacy_auto.write_text(
        json.dumps(
            {
                "format": "NestCraft",
                "version": FORMAT_VERSION,
                "name": "После сбоя .b3d",
                "blocks": [],
                "autosave_meta": {
                    "pid": 3131,
                    "project_name": "old.b3d",
                    "original_path": "",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    found = project_io.find_recoverable_autosave(base_dir=tmp_path, current_pid=9999)
    assert found == legacy_auto
    res, meta = project_io.load_autosave(base_dir=tmp_path, current_pid=9999)
    assert res.name == "После сбоя .b3d"
    assert meta["project_name"] == "old.b3d"

    # Очистка осиротевших файлов удаляет и старый `.b3d`, и новый `.ncs`
    project_io.write_autosave([Block("Новый")], base_dir=tmp_path, pid=4242)
    assert target.is_file()
    project_io.clear_autosave(base_dir=tmp_path, pid=9999, clear_orphaned=True)
    assert not legacy_auto.exists()
    assert not target.exists()


# ── 2. Иконки расширения `.ncs` (SVG, PNG, multi-res ICO) ────────────────────


def test_ncs_icon_svg_png_and_ico_assets_are_valid() -> None:
    assets = fa.ncs_icon_assets(ROOT)
    assert assets.svg == ICONS_DIR / "ncs_file.svg"
    assert assets.png == ICONS_DIR / "ncs_file.png"
    assert assets.ico == ICONS_DIR / "ncs_file.ico"
    assert assets.svg.is_file()
    assert assets.png.is_file()
    assert assets.ico.is_file()

    # SVG: валидный XML, viewBox 256x256, фирменные цвета logo.svg и отсутствие <text>
    svg_raw = assets.svg.read_text(encoding="utf-8")
    svg_root = ET.fromstring(svg_raw)
    assert svg_root.tag.endswith("svg")
    assert svg_root.attrib.get("viewBox") == "0 0 256 256"
    assert "#f9984f" in svg_raw.lower()
    assert "#004bd0" in svg_raw.lower()
    assert "<text" not in svg_raw.lower(), "Надпись NCS должна быть векторным path без зависимости от шрифтов"

    # PNG: валидная сигнатура и размер 256x256
    png_bytes = assets.png.read_bytes()
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", png_bytes[16:24])
    assert (w, h) == (256, 256)

    # ICO: валидный заголовок и все стандартные размеры Windows (16..256)
    ico_bytes = assets.ico.read_bytes()
    reserved, ico_type, count = struct.unpack("<HHH", ico_bytes[:6])
    assert reserved == 0 and ico_type == 1
    assert count >= 7

    found_sizes: set[tuple[int, int]] = set()
    for i in range(count):
        entry = ico_bytes[6 + i * 16 : 6 + (i + 1) * 16]
        ew, eh = entry[0] or 256, entry[1] or 256
        found_sizes.add((ew, eh))
    for expected in (16, 24, 32, 48, 64, 128, 256):
        assert (expected, expected) in found_sizes, f"В ncs_file.ico отсутствует размер {expected}x{expected}"


# ── 3. Аргументы запуска и регистрация ассоциации в ОС ───────────────────────


def test_extract_startup_project_path(tmp_path: Path) -> None:
    ncs_file = tmp_path / "order_1.ncs"
    b3d_file = tmp_path / "legacy_1.b3d"
    txt_file = tmp_path / "notes.txt"
    for f in (ncs_file, b3d_file, txt_file):
        f.write_text("{}", encoding="utf-8")

    assert fa.extract_startup_project_path(["--flag", str(txt_file), str(ncs_file)]) == ncs_file.resolve()
    assert fa.extract_startup_project_path([str(b3d_file)]) == b3d_file.resolve()
    assert fa.extract_startup_project_path([str(tmp_path / "missing.ncs")]) is None
    assert fa.extract_startup_project_path([]) is None


def test_windows_file_association_registry_write_and_unregister(tmp_path: Path) -> None:
    store: dict[str, dict[str, str]] = {}

    class _FakeKey:
        def __init__(self, path: str) -> None:
            self.path = path

        def __enter__(self) -> _FakeKey:
            return self

        def __exit__(self, *_a) -> None:
            return None

    class _FakeWinreg:
        HKEY_CURRENT_USER = "HKCU"
        REG_SZ = 1
        KEY_READ = 1
        KEY_WRITE = 2

        @staticmethod
        def CreateKey(_root: str, subkey: str) -> _FakeKey:
            parts = subkey.split("\\")
            for end in range(1, len(parts) + 1):
                store.setdefault("\\".join(parts[:end]), {})
            return _FakeKey(subkey)

        @staticmethod
        def SetValueEx(key: _FakeKey, name: str, _res: int, _typ: int, val: str) -> None:
            store[key.path][name] = val

        @staticmethod
        def OpenKey(_root: str, subkey: str, _res: int, _sam: int) -> _FakeKey:
            if subkey not in store:
                raise FileNotFoundError(subkey)
            return _FakeKey(subkey)

        @staticmethod
        def EnumKey(key: _FakeKey, idx: int) -> str:
            prefix = key.path + "\\"
            children = sorted(
                {k[len(prefix) :].split("\\", 1)[0] for k in store if k.startswith(prefix)}
            )
            if idx >= len(children):
                raise OSError("no more items")
            return children[idx]

        @staticmethod
        def DeleteKey(_root: str, subkey: str) -> None:
            store.pop(subkey, None)

    notified_calls: list[bool] = []
    res = fa.register_windows_file_association(
        project_root=ROOT,
        python_exe=tmp_path / "python.exe",
        entry_script=ROOT / "main.py",
        frozen=False,
        winreg_module=_FakeWinreg,
        notify_fn=lambda: (notified_calls.append(True) or True),
    )
    assert res.success is True
    assert notified_calls == [True]
    assert store["Software\\Classes\\.ncs"][""] == fa.NCS_PROG_ID
    assert store["Software\\Classes\\NestCraftStudio.Project\\DefaultIcon"][""].endswith(
        'ncs_file.ico",0'
    )
    assert '"%1"' in store["Software\\Classes\\NestCraftStudio.Project\\shell\\open\\command"][""]

    unreg = fa.unregister_windows_file_association(
        winreg_module=_FakeWinreg,
        notify_fn=lambda: (notified_calls.append(False) or True),
    )
    assert unreg.success is True
    assert "Software\\Classes\\.ncs" not in store
    assert "Software\\Classes\\NestCraftStudio.Project" not in store
    assert "Software\\Classes\\NestCraftStudio.Project\\shell\\open\\command" not in store


def test_delete_winreg_tree_terminates_when_child_cannot_be_opened() -> None:
    """Регрессия: `_delete_winreg_tree` не зацикливается, если дочерний ключ исчез между EnumKey и OpenKey."""
    deleted: list[str] = []

    class _FlakyKey:
        def __init__(self, path: str) -> None:
            self.path = path

        def __enter__(self) -> _FlakyKey:
            return self

        def __exit__(self, *_a) -> None:
            return None

    class _FlakyWinreg:
        HKEY_CURRENT_USER = "HKCU"
        KEY_READ = 1
        KEY_WRITE = 2

        @staticmethod
        def OpenKey(_root: str, subkey: str, _res: int, _sam: int) -> _FlakyKey:
            if subkey.endswith("\\ghost"):
                raise FileNotFoundError(subkey)
            return _FlakyKey(subkey)

        @staticmethod
        def EnumKey(key: _FlakyKey, idx: int) -> str:
            if key.path == "root" and idx == 0:
                return "ghost"
            raise OSError("no more items")

        @staticmethod
        def DeleteKey(_root: str, subkey: str) -> None:
            deleted.append(subkey)

    fa._delete_winreg_tree(_FlakyWinreg, _FlakyWinreg.HKEY_CURRENT_USER, "root")
    assert deleted == ["root"]


def test_linux_file_association_writes_xdg_mime_icons_and_desktop(tmp_path: Path) -> None:
    res = fa.register_linux_file_association(
        data_home=tmp_path,
        project_root=ROOT,
        python_exe="/usr/bin/python3",
        entry_script=ROOT / "main.py",
        frozen=False,
        run_system_tools=False,
    )
    assert res.success is True

    mime_xml = tmp_path / "mime" / "packages" / "nestcraft-ncs.xml"
    svg_icon = tmp_path / "icons" / "hicolor" / "scalable" / "mimetypes" / f"{fa.NCS_MIME_ICON_NAME}.svg"
    png_icon = tmp_path / "icons" / "hicolor" / "256x256" / "mimetypes" / f"{fa.NCS_MIME_ICON_NAME}.png"
    desktop = tmp_path / "applications" / "nestcraft-studio.desktop"

    assert mime_xml.is_file()
    assert svg_icon.is_file()
    assert png_icon.is_file()
    assert desktop.is_file()

    xml_root = ET.fromstring(mime_xml.read_text(encoding="utf-8"))
    assert "*.ncs" in mime_xml.read_text(encoding="utf-8")
    assert xml_root.tag.endswith("mime-info")
    assert fa.NCS_MIME_TYPE in desktop.read_text(encoding="utf-8")


def test_macos_plist_fragment_declares_ncs() -> None:
    frag = fa.macos_info_plist_fragment()
    assert "<string>ncs</string>" in frag
    assert fa.NCS_MIME_TYPE in frag
    assert "<string>ncs_file</string>" in frag


def test_main_window_wires_ncs_filters_and_association_action_ast() -> None:
    mw_files = [ROOT / "ui" / "main_window.py"] + sorted((ROOT / "ui" / "main_window_core").glob("*.py"))
    src = "\n".join(f.read_text(encoding="utf-8") for f in mw_files)
    methods: set[str] = set()
    for mf in mw_files:
        tree = ast.parse(mf.read_text(encoding="utf-8"), filename=str(mf))
        for n in tree.body:
            if isinstance(n, ast.ClassDef) and (n.name == "MainWindow" or n.name.startswith("MainWindow")):
                methods.update(m.name for m in n.body if isinstance(m, ast.FunctionDef))
    assert "register_ncs_file_association_action" in methods
    assert "dragEnterEvent" in methods
    assert "dropEvent" in methods
    assert "OPEN_FILE_FILTER" in src
    assert "SAVE_FILE_FILTER" in src


def test_docs_versions_match_infra_version() -> None:
    """Версии приложения и формата .ncs в README.md и docs/NCS_FORMAT.md совпадают с infra/version.py."""
    ncs_doc = (ROOT / "docs" / "NCS_FORMAT.md").read_text(encoding="utf-8")
    assert f"`FORMAT_VERSION`**: `{FORMAT_VERSION}`" in ncs_doc
    assert f"Ключевые поля схемы `{FORMAT_VERSION}`" in ncs_doc
    assert f"→ {FORMAT_VERSION}" in ncs_doc

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"Текущая версия приложения: **`{APP_VERSION}`**" in readme
    assert f"Версия формата проекта `.ncs` (совместим с `.b3d`): **`{FORMAT_VERSION}`**" in readme
    assert f"текущая версия формата **`{FORMAT_VERSION}`**" in readme
    assert f'"version": "{FORMAT_VERSION}"' in readme
