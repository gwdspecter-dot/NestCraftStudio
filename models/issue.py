"""Базовая модель замечания проверки геометрии и технологичности."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Issue:
    """Замечание проверки модели / технологичности."""

    severity: str  # "warning" | "error"
    panel_uid: str
    code: str
    message: str

    def format_line(self) -> str:
        prefix = "[Ошибка]" if self.severity == "error" else "[Предупреждение]"
        return f"{prefix} {self.message}"
