"""Тесты устойчивости запуска: диагностика OpenGL 3.3, ошибка AppContext, уборка main.py и geometry_service."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from ui.gl_diagnostics import (
    MIN_OPENGL_VERSION,
    decode_gl_string,
    format_opengl_init_error,
    is_opengl_version_supported,
    parse_opengl_version,
)

ROOT = Path(__file__).resolve().parent.parent


def test_decode_gl_string_handles_bytes_str_and_none() -> None:
    assert decode_gl_string(None) == ""
    assert decode_gl_string(b"3.3.0 NVIDIA 535.129 ") == "3.3.0 NVIDIA 535.129"
    assert decode_gl_string(bytearray(b"Mesa Intel")) == "Mesa Intel"
    assert decode_gl_string("  4.6 Core  ") == "4.6 Core"


def test_parse_and_check_opengl_version() -> None:
    assert MIN_OPENGL_VERSION == (3, 3)
    assert parse_opengl_version("3.3.0 NVIDIA 535.129") == (3, 3)
    assert parse_opengl_version("4.6 (Core Profile) Mesa 23.2.1") == (4, 6)
    assert parse_opengl_version("2.1 Mesa 21.0") == (2, 1)
    assert parse_opengl_version(None) is None
    assert parse_opengl_version("unknown") is None

    assert is_opengl_version_supported("3.3.0") is True
    assert is_opengl_version_supported("4.5 Core") is True
    assert is_opengl_version_supported("3.2.0") is False
    assert is_opengl_version_supported("2.1 Mesa") is False
    assert is_opengl_version_supported("") is None


def test_format_opengl_init_error_includes_requirements_and_driver_info() -> None:
    msg = format_opengl_init_error(
        gl_version="2.1 Mesa 21.0",
        gl_renderer="llvmpipe",
        gl_vendor="Mesa",
        exc=RuntimeError("Shader compile error: version 330 not supported"),
    )
    assert "OpenGL 3.3 Core" in msg
    assert "обновите драйвер" in msg
    assert "2.1 Mesa 21.0" in msg
    assert "llvmpipe" in msg
    assert "Mesa" in msg
    assert "version 330 not supported" in msg

    minimal = format_opengl_init_error()
    assert "OpenGL 3.3 Core" in minimal
    assert "Технические детали" not in minimal


def test_main_has_no_dead_splash_timer_and_logs_log_path() -> None:
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "lambda: None" not in src
    assert "format_app_context_error" in src
    tree = ast.parse(src, filename="main.py")
    func_names = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert "format_app_context_error" in func_names
    assert "format_build123d_error" in func_names


def test_geometry_service_has_no_shiboken6_branch_and_qt_obj_alive() -> None:
    src = (ROOT / "app" / "geometry_service.py").read_text(encoding="utf-8")
    assert "shiboken6" not in src

    from app.geometry_service import _qt_obj_alive

    assert _qt_obj_alive(None) is False
    assert _qt_obj_alive(object()) is True


@pytest.mark.gui
def test_format_app_context_error_message(tmp_path: Path) -> None:
    pytest.importorskip("PyQt6")
    from main import format_app_context_error

    log_file = tmp_path / "nestcraft.log"
    msg = format_app_context_error(RuntimeError("sqlite locked"), log_file)
    assert "каталог" in msg.lower()
    assert str(log_file) in msg
    assert "sqlite locked" in msg
