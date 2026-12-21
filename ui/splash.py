"""Splash / loading screen для NestCraft Studio в стиле превью-макета.

Однотонный тёмный фон, трёхцветный логотип-заголовок, краткое описание,
стек технологий, эмблема ``logo.svg``, живой статус загрузки, версия и
скруглённый оранжево-синий прогресс-бар.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QApplication, QWidget

from infra.version import APP_VERSION

_ICONS = Path(__file__).resolve().parent / "icons"
_LOGO_SVG = _ICONS / "logo.svg"

# Фирменная палитра splash-экрана (однотонный тёмный фон без сетки и свечения)
BG = QColor("#181c20")
BORDER = QColor("#2a3038")
DIVIDER = QColor("#262c34")
ORANGE = QColor("#f9984f")
BLUE = QColor("#0070f3")
BLUE_DARK = QColor("#004bd0")
WHITE = QColor("#ffffff")
TEXT_BODY = QColor("#b8c0ca")
TEXT_MUTED = QColor("#8b949e")
CHIP_BG = QColor("#20262d")
CHIP_BORDER = QColor("#323a45")
CHIP_TEXT = QColor("#d0d7de")
MIT_BG = QColor("#24201c")
MIT_BORDER = QColor("#7c4a24")
BAR_TRACK = QColor("#2a313a")

SPLASH_W = 760
SPLASH_H = 410
_MARGIN_X = 42

_TECH_BADGES: tuple[tuple[str, bool], ...] = (
    ("Python 3.11+", False),
    ("PyQt6 · OpenGL 3.3", False),
    ("build123d (B-Rep)", False),
    ("MIT License", True),
)


def _try_svg_pixmap(path: Path, size: QSize, dpr: float = 2.0) -> QPixmap | None:
    """Рендер SVG в HiDPI QPixmap, если доступен QtSvg."""
    if not path.is_file():
        return None
    try:
        from PyQt6.QtSvg import QSvgRenderer
    except ImportError:
        return None
    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        return None
    scale = max(1.0, float(dpr))
    pm = QPixmap(int(round(size.width() * scale)), int(round(size.height() * scale)))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(p, QRectF(0.0, 0.0, float(size.width()), float(size.height())))
    p.end()
    return pm


class SplashScreen(QWidget):
    """Бесрамочный экран загрузки с прогресс-баром, статусом и стеком технологий."""

    def __init__(self, version: str = APP_VERSION, parent=None):
        super().__init__(parent)
        self._version = version if version.startswith("v") else f"v{version}"
        self._progress = 0  # 0..100
        self._status = "Инициализация…"
        self._logo_pm: QPixmap | None = None
        self._bg_cache: QPixmap | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.SplashScreen
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFixedSize(SPLASH_W, SPLASH_H)
        self.setObjectName("NestCraftSplash")

        # Пропорции logo.svg: 735.05 × 825.38 → 186 × 209
        dpr = max(1.0, float(self.devicePixelRatioF()))
        self._logo_pm = _try_svg_pixmap(_LOGO_SVG, QSize(186, 209), dpr=max(2.0, dpr))

        self._center_on_screen()

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(
            geo.center().x() - self.width() // 2,
            geo.center().y() - self.height() // 2,
        )

    def set_progress(self, value: int, status: str | None = None) -> None:
        self._progress = max(0, min(100, int(value)))
        if status is not None:
            self._status = status
        self.update()
        QApplication.processEvents()

    def show_message(self, message: str, progress: int | None = None) -> None:
        if progress is not None:
            self._progress = max(0, min(100, int(progress)))
        self._status = message
        self.update()
        QApplication.processEvents()

    def finish(self, main_window: QWidget | None = None) -> None:
        self.set_progress(100, "Готово")
        QTimer.singleShot(180, self.close)
        if main_window is not None:
            main_window.raise_()
            main_window.activateWindow()

    def _ensure_static_bg(self) -> QPixmap:
        """Кэширует статичный фон, логотип, заголовки и бейджи на HiDPI QPixmap."""
        dpr = max(1.0, float(self.devicePixelRatioF()))
        target_w = int(round(SPLASH_W * dpr))
        target_h = int(round(SPLASH_H * dpr))
        if (
            self._bg_cache is not None
            and self._bg_cache.width() == target_w
            and self._bg_cache.height() == target_h
        ):
            return self._bg_cache

        pm = QPixmap(target_w, target_h)
        pm.setDevicePixelRatio(dpr)
        pm.fill(BG)

        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        self._paint_static_content(p)
        p.end()
        self._bg_cache = pm
        return pm

    def _paint_static_content(self, p: QPainter) -> None:
        # Тонкая рамка окна
        p.setPen(QPen(BORDER, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(0, 0, SPLASH_W - 1, SPLASH_H - 1)

        # Эмблема справа
        logo_w = 186
        logo_x = SPLASH_W - _MARGIN_X - logo_w
        logo_y = 52
        if self._logo_pm is not None and not self._logo_pm.isNull():
            p.drawPixmap(logo_x, logo_y, self._logo_pm)
        else:
            self._paint_simple_mark(p, logo_x + 4, logo_y + 10)

        # Надзаголовок
        eyebrow_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        eyebrow_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
        p.setFont(eyebrow_font)
        p.setPen(ORANGE)
        p.drawText(_MARGIN_X, 64, "ОТКРЫТАЯ 3D-САПР ДЛЯ МЕБЕЛИ")

        # Главный трёхцветный заголовок: NestCraft Studio
        title_font = QFont("Segoe UI", 31, QFont.Weight.Bold)
        p.setFont(title_font)
        fm_title = QFontMetrics(title_font)
        tx = _MARGIN_X
        ty = 116
        p.setPen(ORANGE)
        p.drawText(tx, ty, "Nest")
        tx += fm_title.horizontalAdvance("Nest")
        p.setPen(BLUE)
        p.drawText(tx, ty, "Craft")
        tx += fm_title.horizontalAdvance("Craft")
        p.setPen(WHITE)
        p.drawText(tx, ty, " Studio")

        # Подзаголовок и описание
        sub_font = QFont("Segoe UI", 12, QFont.Weight.DemiBold)
        p.setFont(sub_font)
        p.setPen(WHITE)
        p.drawText(_MARGIN_X, 150, "Параметрическая 3D-САПР корпусной мебели")

        desc_font = QFont("Segoe UI", 10)
        p.setFont(desc_font)
        p.setPen(TEXT_BODY)
        desc_rect = QRectF(_MARGIN_X, 168, logo_x - _MARGIN_X - 28, 48)
        p.drawText(
            desc_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            "Твердотельное ядро B-Rep, параметрическая присадка,\n"
            "кромкооблицовка, обработки и 3D-планировщик.",
        )

        # Ряд бейджей стека технологий
        chip_font = QFont("Consolas", 9)
        chip_font.setStyleHint(QFont.StyleHint.Monospace)
        p.setFont(chip_font)
        fm_chip = QFontMetrics(chip_font)
        cx = float(_MARGIN_X)
        cy = 236.0
        chip_h = 26.0
        for label, is_accent in _TECH_BADGES:
            cw = float(fm_chip.horizontalAdvance(label) + 22)
            rect = QRectF(cx, cy, cw, chip_h)
            p.setBrush(MIT_BG if is_accent else CHIP_BG)
            p.setPen(QPen(MIT_BORDER if is_accent else CHIP_BORDER, 1))
            p.drawRoundedRect(rect, 6.0, 6.0)
            p.setPen(ORANGE if is_accent else CHIP_TEXT)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
            cx += cw + 8.0

        # Разделитель перед нижней панелью загрузки
        p.setPen(QPen(DIVIDER, 1))
        p.drawLine(_MARGIN_X, 296, SPLASH_W - _MARGIN_X, 296)

        # Нижняя подпись репозитория и лицензии
        foot_font = QFont("Segoe UI", 8)
        p.setFont(foot_font)
        p.setPen(TEXT_MUTED)
        repo_text = "github.com/gwdspecter-dot/NestCraftStudio"
        lic_text = "Свободно для личного и коммерческого использования"
        fm_foot = QFontMetrics(foot_font)
        p.drawText(_MARGIN_X, SPLASH_H - 20, repo_text)
        p.drawText(SPLASH_W - _MARGIN_X - fm_foot.horizontalAdvance(lic_text), SPLASH_H - 20, lic_text)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        p.drawPixmap(0, 0, self._ensure_static_bg())
        self._paint_progress_area(p)
        p.end()

    def _paint_simple_mark(self, p: QPainter, x: int, y: int) -> None:
        p.save()
        p.translate(x, y)
        p.scale(0.47, 0.47)
        path = QPainterPath()
        path.moveTo(200, 0)
        path.lineTo(0, 110)
        path.lineTo(200, 220)
        path.lineTo(400, 110)
        path.closeSubpath()
        p.setBrush(ORANGE)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(path)
        p.setBrush(BLUE_DARK)
        path2 = QPainterPath()
        path2.moveTo(200, 220)
        path2.lineTo(400, 110)
        path2.lineTo(400, 280)
        path2.lineTo(200, 390)
        path2.closeSubpath()
        p.drawPath(path2)
        p.setBrush(BLUE)
        path3 = QPainterPath()
        path3.moveTo(200, 220)
        path3.lineTo(200, 390)
        path3.lineTo(0, 280)
        path3.lineTo(0, 110)
        path3.closeSubpath()
        p.drawPath(path3)
        p.restore()

    def _paint_progress_area(self, p: QPainter) -> None:
        bar_h = 6
        bar_y = 348
        bar_w = SPLASH_W - _MARGIN_X * 2

        status_font = QFont("Segoe UI", 10)
        p.setFont(status_font)
        fm = QFontMetrics(status_font)

        ver_font = QFont("Consolas", 9)
        ver_font.setStyleHint(QFont.StyleHint.Monospace)
        fm_ver = QFontMetrics(ver_font)
        ver_w = fm_ver.horizontalAdvance(self._version)

        status = self._status
        max_status_w = bar_w - ver_w - 24
        if fm.horizontalAdvance(status) > max_status_w:
            status = fm.elidedText(status, Qt.TextElideMode.ElideRight, max_status_w)

        p.setPen(WHITE)
        p.drawText(_MARGIN_X, bar_y - 14, status)

        p.setFont(ver_font)
        p.setPen(TEXT_MUTED)
        p.drawText(SPLASH_W - _MARGIN_X - ver_w, bar_y - 14, self._version)

        track_rect = QRectF(_MARGIN_X, bar_y, bar_w, bar_h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(BAR_TRACK)
        p.drawRoundedRect(track_rect, 3.0, 3.0)

        fill_w = bar_w * (self._progress / 100.0)
        if fill_w > 0.5:
            # Резкий двухцветный стык оранжевого и синего (без размытия в серый)
            split_x = float(_MARGIN_X) + bar_w * 0.58
            fill_path = QPainterPath()
            fill_path.addRoundedRect(QRectF(_MARGIN_X, bar_y, fill_w, bar_h), 3.0, 3.0)
            p.save()
            p.setClipPath(fill_path)
            p.setBrush(ORANGE)
            p.drawRect(QRectF(_MARGIN_X, bar_y, split_x - _MARGIN_X, bar_h))
            end_x = float(_MARGIN_X) + fill_w
            if end_x > split_x:
                p.setBrush(BLUE)
                p.drawRect(QRectF(split_x, bar_y, end_x - split_x, bar_h))
            p.restore()


def run_with_splash(load_callable, version: str = APP_VERSION):
    """Показать splash, выполнить load_callable(splash) → main_window, закрыть splash."""
    splash = SplashScreen(version=version)
    splash.show()
    splash.show_message("Запуск NestCraft Studio…", 5)
    QApplication.processEvents()

    window = load_callable(splash)

    splash.finish(window)
    return window
