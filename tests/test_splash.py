"""GUI-тесты экрана загрузки SplashScreen в стиле NestCraft Studio."""

from __future__ import annotations

from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QWidget
import pytest

from infra.version import APP_VERSION
from ui.splash import BG, BLUE, ORANGE, SPLASH_H, SPLASH_W, SplashScreen, run_with_splash


@pytest.mark.gui
def test_splash_screen_render_progress_and_cache(qapp) -> None:
    """SplashScreen кэширует статичный фон, обновляет прогресс и рисует двухцветную полосу."""
    splash = SplashScreen(version=APP_VERSION)
    assert splash.width() == SPLASH_W
    assert splash.height() == SPLASH_H
    assert splash._version == f"v{APP_VERSION}"

    bg1 = splash._ensure_static_bg()
    bg2 = splash._ensure_static_bg()
    assert bg1 is bg2

    for pct, msg in ((0, "Инициализация…"), (40, "Загрузка каталога…"), (85, "Готово почти")):
        splash.set_progress(pct, msg)
        assert splash._progress == pct
        assert splash._status == msg

        pm = QPixmap(SPLASH_W, SPLASH_H)
        splash.render(pm)
        img = pm.toImage()
        # В свободной точке фона цвет совпадает с однотонным BG (без сетки и свечения)
        assert img.pixelColor(20, 20) == BG
        if pct == 40:
            # До 58% прогресс-бар оранжевый
            assert img.pixelColor(80, 351) == ORANGE
        elif pct == 85:
            # После 58% появляется синяя секция прогресс-бара
            bar_w = SPLASH_W - 84
            assert img.pixelColor(42 + int(bar_w * 0.7), 351) == BLUE

    splash.set_progress(150, "Сверху")
    assert splash._progress == 100
    splash.set_progress(-10, "Снизу")
    assert splash._progress == 0
    splash.close()


@pytest.mark.gui
def test_run_with_splash_completes_and_finishes(qapp) -> None:
    """run_with_splash передаёт splash в загрузчик и доводит прогресс до 100%."""
    seen: list[tuple[int, str]] = []
    dummy_window = QWidget()

    def _loader(sp: SplashScreen) -> QWidget:
        sp.show_message("Шаг 1", 30)
        seen.append((sp._progress, sp._status))
        sp.show_message("Шаг 2", 75)
        seen.append((sp._progress, sp._status))
        return dummy_window

    res = run_with_splash(_loader, version=APP_VERSION)
    assert res is dummy_window
    assert seen == [(30, "Шаг 1"), (75, "Шаг 2")]
    dummy_window.close()


def test_splash_uses_exact_github_repo_url() -> None:
    """Ссылка репозитория на splash и в splash.svg ведёт на gwdspecter-dot/NestCraftStudio без дефиса."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    splash_src = (root / "ui" / "splash.py").read_text(encoding="utf-8")
    assert "github.com/gwdspecter-dot/NestCraftStudio" in splash_src
    assert "NestCraft-Studio" not in splash_src
    svg_src = (root / "ui" / "icons" / "splash.svg").read_text(encoding="utf-8")
    assert "NestCraft-Studio" not in svg_src
