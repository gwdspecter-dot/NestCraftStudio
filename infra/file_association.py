"""Регистрация ассоциации файлов `.ncs` и иконки расширения в ОС (Windows, Linux, macOS)."""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from infra.project_io import PROJECT_EXTENSION, is_supported_project_path

_log = logging.getLogger(__name__)

NCS_EXTENSION = PROJECT_EXTENSION
NCS_PROG_ID = "NestCraftStudio.Project"
NCS_MIME_TYPE = "application/x-nestcraft-project"
NCS_MIME_ICON_NAME = "application-x-nestcraft-project"
NCS_DESCRIPTION = "Проект NestCraft Studio"

# Константы WinAPI SHChangeNotify для обновления кэша иконок Проводника Windows
_SHCNE_ASSOCCHANGED = 0x08000000
_SHCNF_IDLIST = 0x0000


@dataclass(frozen=True)
class IconAssets:
    """Пути к файлам иконки расширения `.ncs` в дистрибутиве."""

    ico: Path
    svg: Path
    png: Path


@dataclass(frozen=True)
class FileAssociationResult:
    """Результат регистрации или удаления ассоциации `.ncs` в ОС."""

    success: bool
    platform: str
    message: str
    details: list[str] = field(default_factory=list)


def default_project_root() -> Path:
    """Корневой каталог исходников или распакованного приложения NestCraft Studio."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def ncs_icon_assets(project_root: str | Path | None = None) -> IconAssets:
    """Возвращает пути к векторной и растровым иконкам файла `.ncs`."""
    root = Path(project_root) if project_root is not None else default_project_root()
    icons_dir = root / "ui" / "icons"
    return IconAssets(
        ico=icons_dir / "ncs_file.ico",
        svg=icons_dir / "ncs_file.svg",
        png=icons_dir / "ncs_file.png",
    )


def extract_startup_project_path(argv: Sequence[str] | None = None) -> Path | None:
    """Возвращает путь к первому существующему файлу проекта (`.ncs`/`.b3d`/`.json`) из аргументов запуска."""
    args = list(sys.argv[1:] if argv is None else argv)
    for raw in args:
        text = str(raw or "").strip()
        if not text or text.startswith("-"):
            continue
        candidate = Path(text)
        if is_supported_project_path(candidate) and candidate.is_file():
            return candidate.resolve()
    return None


def _resolve_windows_python_gui_executable(python_exe: Path) -> Path:
    """Для Windows предпочитает `pythonw.exe` рядом с `python.exe`, чтобы не открывать консоль."""
    if python_exe.name.lower() == "python.exe":
        pythonw = python_exe.with_name("pythonw.exe")
        if pythonw.is_file():
            return pythonw
    return python_exe


def build_launch_command(
    *,
    platform_name: str | None = None,
    python_exe: str | Path | None = None,
    entry_script: str | Path | None = None,
    frozen: bool | None = None,
) -> str:
    """Формирует команду запуска NestCraft Studio для открытия файла `.ncs` по двойному клику."""
    plat = platform_name or sys.platform
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    exe = Path(python_exe) if python_exe is not None else Path(sys.executable).resolve()
    placeholder = "%1" if plat == "win32" else "%f"

    if is_frozen:
        return f'"{exe}" "{placeholder}"'

    script = (
        Path(entry_script).resolve()
        if entry_script is not None
        else (default_project_root() / "main.py").resolve()
    )
    if plat == "win32":
        exe = _resolve_windows_python_gui_executable(exe)
    return f'"{exe}" "{script}" "{placeholder}"'


def build_windows_registry_plan(
    *,
    ico_path: str | Path,
    launch_command: str,
) -> list[tuple[str, str, str]]:
    """Формирует список записей `(subkey, value_name, value_data)` для `HKCU\\Software\\Classes`."""
    ico_str = str(Path(ico_path).resolve())
    return [
        (NCS_EXTENSION, "", NCS_PROG_ID),
        (NCS_EXTENSION, "Content Type", NCS_MIME_TYPE),
        (NCS_EXTENSION, "PerceivedType", "document"),
        (NCS_PROG_ID, "", NCS_DESCRIPTION),
        (f"{NCS_PROG_ID}\\DefaultIcon", "", f'"{ico_str}",0'),
        (f"{NCS_PROG_ID}\\shell\\open\\command", "", launch_command),
    ]


def notify_windows_shell_assoc_changed() -> bool:
    """Уведомляет Проводник Windows об обновлении ассоциаций и иконок (`SHChangeNotify`)."""
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        fn = shell32.SHChangeNotify
        fn.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        fn.restype = None
        fn(_SHCNE_ASSOCCHANGED, _SHCNF_IDLIST, None, None)
        return True
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        # Граница WinAPI: сбой уведомления не критичен, реестр уже обновлён
        _log.exception("Не удалось вызвать SHChangeNotify")
        return False


def register_windows_file_association(
    *,
    project_root: str | Path | None = None,
    python_exe: str | Path | None = None,
    entry_script: str | Path | None = None,
    frozen: bool | None = None,
    winreg_module: Any = None,
    notify_fn: Callable[[], bool] | None = None,
) -> FileAssociationResult:
    """Регистрирует расширение `.ncs` и иконку `ncs_file.ico` в `HKCU\\Software\\Classes` (без прав администратора)."""
    assets = ncs_icon_assets(project_root)
    if not assets.ico.is_file():
        return FileAssociationResult(
            success=False,
            platform="win32",
            message=f"Не найден файл иконки Windows: {assets.ico}",
        )

    wr = winreg_module
    if wr is None:
        try:
            import winreg as _winreg

            wr = _winreg
        except ImportError as exc:
            return FileAssociationResult(
                success=False,
                platform="win32",
                message=f"Модуль winreg недоступен на этой платформе: {exc}",
            )

    launch_cmd = build_launch_command(
        platform_name="win32",
        python_exe=python_exe,
        entry_script=entry_script,
        frozen=frozen,
    )
    plan = build_windows_registry_plan(ico_path=assets.ico, launch_command=launch_cmd)
    details: list[str] = []

    try:
        for subkey, value_name, value_data in plan:
            full_key = f"Software\\Classes\\{subkey}"
            with wr.CreateKey(wr.HKEY_CURRENT_USER, full_key) as key:
                wr.SetValueEx(key, value_name, 0, wr.REG_SZ, value_data)
            details.append(f"HKCU\\{full_key}[{value_name or '(Default)'}] = {value_data}")
    except OSError as exc:
        _log.exception("Ошибка записи ассоциации .ncs в реестр Windows")
        return FileAssociationResult(
            success=False,
            platform="win32",
            message=f"Не удалось записать ассоциацию в реестр Windows: {exc}",
            details=details,
        )

    notified = (notify_fn or notify_windows_shell_assoc_changed)()
    if notified:
        details.append("SHChangeNotify(SHCNE_ASSOCCHANGED) выполнен")

    return FileAssociationResult(
        success=True,
        platform="win32",
        message="Расширение .ncs и иконка успешно зарегистрированы для текущего пользователя Windows.",
        details=details,
    )


def _delete_winreg_tree(wr: Any, root_key: Any, subkey: str) -> None:
    """Рекурсивно удаляет ветку реестра Windows (игнорируя отсутствующие ключи)."""
    children: list[str] = []
    try:
        with wr.OpenKey(root_key, subkey, 0, wr.KEY_READ | wr.KEY_WRITE) as key:
            idx = 0
            while True:
                try:
                    children.append(wr.EnumKey(key, idx))
                    idx += 1
                except OSError:
                    break
    except FileNotFoundError:
        _log.debug("Ключ реестра %s уже отсутствует", subkey)
        return

    for child in children:
        _delete_winreg_tree(wr, root_key, f"{subkey}\\{child}")
    try:
        wr.DeleteKey(root_key, subkey)
    except FileNotFoundError:
        _log.debug("Ключ реестра %s уже удалён", subkey)


def unregister_windows_file_association(
    *,
    winreg_module: Any = None,
    notify_fn: Callable[[], bool] | None = None,
) -> FileAssociationResult:
    """Удаляет пользовательскую регистрацию `.ncs` из `HKCU\\Software\\Classes`."""
    wr = winreg_module
    if wr is None:
        try:
            import winreg as _winreg

            wr = _winreg
        except ImportError as exc:
            return FileAssociationResult(
                success=False,
                platform="win32",
                message=f"Модуль winreg недоступен: {exc}",
            )

    try:
        _delete_winreg_tree(wr, wr.HKEY_CURRENT_USER, f"Software\\Classes\\{NCS_EXTENSION}")
        _delete_winreg_tree(wr, wr.HKEY_CURRENT_USER, f"Software\\Classes\\{NCS_PROG_ID}")
    except OSError as exc:
        _log.exception("Ошибка удаления ассоциации .ncs из реестра Windows")
        return FileAssociationResult(
            success=False,
            platform="win32",
            message=f"Не удалось удалить ассоциацию из реестра Windows: {exc}",
        )

    (notify_fn or notify_windows_shell_assoc_changed)()
    return FileAssociationResult(
        success=True,
        platform="win32",
        message="Ассоциация .ncs удалена из реестра текущего пользователя.",
    )


def build_linux_mime_xml() -> str:
    """Возвращает XML-определение MIME-типа `application/x-nestcraft-project` для freedesktop.org."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">\n'
        f'  <mime-type type="{NCS_MIME_TYPE}">\n'
        f"    <comment>{NCS_DESCRIPTION}</comment>\n"
        '    <comment xml:lang="en">NestCraft Studio Project</comment>\n'
        '    <sub-class-of type="application/json"/>\n'
        f'    <glob pattern="*{NCS_EXTENSION}"/>\n'
        f'    <icon name="{NCS_MIME_ICON_NAME}"/>\n'
        "  </mime-type>\n"
        "</mime-info>\n"
    )


def build_linux_desktop_entry(
    *,
    exec_command: str,
    app_icon: str | Path,
) -> str:
    """Возвращает содержимое `.desktop`-файла NestCraft Studio для Linux."""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=NestCraft Studio\n"
        "Comment=Параметрическая САПР корпусной мебели\n"
        f"Exec={exec_command}\n"
        f"Icon={app_icon}\n"
        "Terminal=false\n"
        "Categories=Graphics;3DGraphics;Engineering;\n"
        f"MimeType={NCS_MIME_TYPE};\n"
    )


def register_linux_file_association(
    *,
    data_home: str | Path | None = None,
    project_root: str | Path | None = None,
    python_exe: str | Path | None = None,
    entry_script: str | Path | None = None,
    frozen: bool | None = None,
    run_system_tools: bool = True,
) -> FileAssociationResult:
    """Регистрирует MIME-тип `.ncs`, SVG/PNG-иконку и `.desktop`-файл в `~/.local/share` (XDG)."""
    assets = ncs_icon_assets(project_root)
    if not assets.svg.is_file() and not assets.png.is_file():
        return FileAssociationResult(
            success=False,
            platform="linux",
            message=f"Не найдены файлы иконки `.ncs` в {assets.svg.parent}",
        )

    xdg_root = (
        Path(data_home)
        if data_home is not None
        else Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    )
    mime_packages = xdg_root / "mime" / "packages"
    icons_scalable = xdg_root / "icons" / "hicolor" / "scalable" / "mimetypes"
    icons_256 = xdg_root / "icons" / "hicolor" / "256x256" / "mimetypes"
    apps_dir = xdg_root / "applications"

    details: list[str] = []
    try:
        mime_packages.mkdir(parents=True, exist_ok=True)
        mime_xml_path = mime_packages / "nestcraft-ncs.xml"
        mime_xml_path.write_text(build_linux_mime_xml(), encoding="utf-8")
        details.append(str(mime_xml_path))

        if assets.svg.is_file():
            icons_scalable.mkdir(parents=True, exist_ok=True)
            dst_svg = icons_scalable / f"{NCS_MIME_ICON_NAME}.svg"
            shutil.copy2(assets.svg, dst_svg)
            details.append(str(dst_svg))

        if assets.png.is_file():
            icons_256.mkdir(parents=True, exist_ok=True)
            dst_png = icons_256 / f"{NCS_MIME_ICON_NAME}.png"
            shutil.copy2(assets.png, dst_png)
            details.append(str(dst_png))

        apps_dir.mkdir(parents=True, exist_ok=True)
        logo_svg = assets.svg.parent / "logo.svg"
        exec_cmd = build_launch_command(
            platform_name="linux",
            python_exe=python_exe,
            entry_script=entry_script,
            frozen=frozen,
        )
        desktop_path = apps_dir / "nestcraft-studio.desktop"
        desktop_path.write_text(
            build_linux_desktop_entry(
                exec_command=exec_cmd,
                app_icon=logo_svg if logo_svg.is_file() else assets.svg,
            ),
            encoding="utf-8",
        )
        details.append(str(desktop_path))
    except OSError as exc:
        _log.exception("Ошибка записи XDG-файлов ассоциации .ncs")
        return FileAssociationResult(
            success=False,
            platform="linux",
            message=f"Не удалось зарегистрировать .ncs в XDG: {exc}",
            details=details,
        )

    if run_system_tools:
        tool_cmds: list[list[str]] = [
            ["update-mime-database", str(xdg_root / "mime")],
            ["update-desktop-database", str(apps_dir)],
            ["gtk-update-icon-cache", "-f", "-t", str(xdg_root / "icons" / "hicolor")],
        ]
        for cmd in tool_cmds:
            if shutil.which(cmd[0]) is None:
                continue
            try:
                subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                details.append(f"Выполнено: {' '.join(cmd)}")
            except OSError:
                _log.debug("Утилита %s не выполнилась", cmd[0], exc_info=True)

    return FileAssociationResult(
        success=True,
        platform="linux",
        message="Формат .ncs и иконка зарегистрированы в пользовательском каталоге XDG.",
        details=details,
    )


def macos_info_plist_fragment() -> str:
    """Возвращает фрагмент `Info.plist` для регистрации `.ncs` и иконки при сборке `.app` на macOS."""
    return (
        "<key>CFBundleDocumentTypes</key>\n"
        "<array>\n"
        "  <dict>\n"
        f"    <key>CFBundleTypeName</key><string>{NCS_DESCRIPTION}</string>\n"
        "    <key>CFBundleTypeRole</key><string>Editor</string>\n"
        "    <key>CFBundleTypeIconFile</key><string>ncs_file</string>\n"
        "    <key>LSHandlerRank</key><string>Owner</string>\n"
        "    <key>LSItemContentTypes</key>\n"
        "    <array><string>com.nestcraft.project</string></array>\n"
        "  </dict>\n"
        "</array>\n"
        "<key>UTExportedTypeDeclarations</key>\n"
        "<array>\n"
        "  <dict>\n"
        "    <key>UTTypeIdentifier</key><string>com.nestcraft.project</string>\n"
        f"    <key>UTTypeDescription</key><string>{NCS_DESCRIPTION}</string>\n"
        "    <key>UTTypeConformsTo</key><array><string>public.json</string></array>\n"
        "    <key>UTTypeTagSpecification</key>\n"
        "    <dict>\n"
        "      <key>public.filename-extension</key><array><string>ncs</string></array>\n"
        f"      <key>public.mime-type</key><array><string>{NCS_MIME_TYPE}</string></array>\n"
        "    </dict>\n"
        "  </dict>\n"
        "</array>\n"
    )


def register_file_association(
    *,
    project_root: str | Path | None = None,
) -> FileAssociationResult:
    """Регистрирует расширение `.ncs` и его иконку в текущей ОС."""
    if sys.platform == "win32":
        return register_windows_file_association(project_root=project_root)
    if sys.platform.startswith("linux"):
        return register_linux_file_association(project_root=project_root)
    if sys.platform == "darwin":
        assets = ncs_icon_assets(project_root)
        return FileAssociationResult(
            success=False,
            platform="darwin",
            message=(
                "На macOS ассоциация `.ncs` и иконка регистрируются внутри пакета `.app` "
                "(Info.plist: CFBundleDocumentTypes / UTExportedTypeDeclarations)."
            ),
            details=[str(assets.png), str(assets.svg)],
        )
    return FileAssociationResult(
        success=False,
        platform=sys.platform,
        message=f"Автоматическая регистрация ассоциации не поддерживается на платформе {sys.platform}.",
    )


def _cli(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--unregister" in args and sys.platform == "win32":
        res = unregister_windows_file_association()
    else:
        res = register_file_association()
    sys.stdout.write(f"{res.message}\n")
    for line in res.details:
        sys.stdout.write(f"  - {line}\n")
    return 0 if res.success else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
