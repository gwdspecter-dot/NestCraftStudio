import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QSurfaceFormat, QIcon
from PyQt6.QtCore import QTimer

from infra.file_association import extract_startup_project_path
from infra.version import APP_VERSION, MIN_BUILD123D_VERSION
from ui.splash import SplashScreen, run_with_splash

_ROOT = Path(__file__).resolve().parent
_LOGO = _ROOT / "ui" / "icons" / "logo.svg"


def format_build123d_error(exc: BaseException | None = None) -> str:
    """Формирует понятное сообщение при отсутствии или устаревшей версии build123d (п. 1.5)."""
    msg = (
        f"Установите build123d версии >= {MIN_BUILD123D_VERSION}:\n"
        f"pip install \"build123d>={MIN_BUILD123D_VERSION}\""
    )
    if exc is not None:
        msg = f"{msg}\n\nДетали ошибки: {exc}"
    return msg


def format_app_context_error(
    exc: BaseException | None = None,
    log_path: Path | str | None = None,
) -> str:
    """Формирует понятное сообщение при ошибке инициализации AppContext и каталога."""
    lines = [
        "Не удалось инициализировать рабочие сервисы приложения "
        "(каталог материалов и контроллер сцены).",
        "Проверьте права доступа к папке данных пользователя и перезапустите программу.",
    ]
    if log_path:
        lines.append(f"\nЛог-файл: {log_path}")
    if exc is not None:
        lines.append(f"\nДетали ошибки: {exc}")
    return "\n".join(lines)


def _open_startup_project(window: object, target: str) -> None:
    """Проверяет автосохранение до открытия файла из аргументов запуска, чтобы не стереть копию."""
    timer = getattr(window, "_autosave_recovery_timer", None)
    if timer is not None:
        timer.stop()
    if not window._check_autosave_recovery():  # type: ignore[attr-defined]
        window.open_project_from_path(target, confirm_discard=False)  # type: ignore[attr-defined]


def main():
    # OpenGL Core Profile 3.3+ до создания QApplication/виджетов
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setDepthBufferSize(24)
    fmt.setStencilBufferSize(8)
    fmt.setSamples(4)
    QSurfaceFormat.setDefaultFormat(fmt)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("NestCraft Studio")
    app.setOrganizationName("NestCraft")
    app.setApplicationVersion(APP_VERSION)
    # Тема: VS Code-like, светлая/тёмная или системная (по умолчанию)
    from infra.app_settings import get_theme_mode
    from ui.theme import apply_theme_mode, install_system_theme_watcher
    apply_theme_mode(get_theme_mode(), app)
    install_system_theme_watcher(app)
    if _LOGO.is_file():
        app.setWindowIcon(QIcon(str(_LOGO)))

    # Логирование после имён приложения (AppDataLocation) — план §2.1
    from infra.logging_setup import setup_logging, install_excepthook, get_logger
    from infra.workspace import ensure_workspace_ready
    log_path = setup_logging()
    install_excepthook(show_dialog=True)
    log = get_logger("main")
    log.info("NestCraft Studio %s starting", APP_VERSION)
    log.info("Лог-файл: %s", log_path)
    try:
        ws_dir = ensure_workspace_ready()
        log.info("Рабочая папка: %s", ws_dir)
    except OSError:
        log.exception("Не удалось инициализировать рабочую папку")

    def _boot(splash: SplashScreen):
        splash.show_message("Инициализация OpenGL…", 12)
        splash.show_message("Загрузка ядра CAD…", 22)

        try:
            from cad.cad_kernel import CADKernel
        except ImportError as exc:
            err_text = format_build123d_error(exc)
            log.critical("Missing or incompatible build123d: %s", exc)
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(
                None,
                "NestCraft Studio — не найден пакет build123d",
                err_text,
            )
            raise SystemExit(1) from exc

        # Тяжёлые импорты после проверки CAD-ядра и показа splash
        from app.context import AppContext
        from ui.main_window import MainWindow

        splash.show_message("Подготовка каталога материалов…", 38)
        try:
            app_ctx = AppContext.create_default()  # прогрев SQLite + SceneController + сервисы
            app.aboutToQuit.connect(app_ctx.shutdown)
        except Exception as exc:  # noqa: BLE001 — граница запуска: ошибка каталога SQLite / сервисов AppContext
            get_logger("catalog").exception("AppContext init failed")
            splash.close()
            from PyQt6.QtWidgets import QMessageBox

            QMessageBox.critical(
                None,
                "NestCraft Studio — ошибка инициализации",
                format_app_context_error(exc, log_path),
            )
            raise SystemExit(1) from exc

        splash.show_message("Прогрев ядра B-Rep (build123d)…", 55)
        try:
            CADKernel.warmup()
        except Exception:  # noqa: BLE001 — прогрев build123d не блокирует открытие окна
            get_logger("cad_kernel").exception("CADKernel warmup failed")

        splash.show_message("Создание главного окна…", 70)

        window = MainWindow(context=app_ctx)

        splash.show_message("Подключение панелей и вьюпорта…", 88)
        window.show()
        splash.show_message("Готово", 100)
        return window

    startup_project = extract_startup_project_path(sys.argv[1:])
    window = run_with_splash(_boot, version=APP_VERSION)
    if startup_project is not None and window is not None:
        QTimer.singleShot(
            0,
            lambda win=window, target=str(startup_project): _open_startup_project(win, target),
        )

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
