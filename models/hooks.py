"""Лёгкие точки расширения (инверсия зависимостей) для чистых моделей сцены.

Слой `models/` не импортирует `domain/` и `app/`. Верхние слои один раз
регистрируют здесь свои обработчики при импорте, сохраняя чистый DAG
зависимостей (`models` ← `cad` ← `domain` ← `infra` ← `app` ← `ui`).
"""

from __future__ import annotations

from typing import Any, Callable

_controller_factory: Callable[[], Any] | None = None

_joint_coerce_fn: Callable[[Any], Any] | None = None
_joint_apply_fn: Callable[[Any], Any] | None = None
_manual_holes_fn: Callable[[Any], list[tuple]] | None = None

_assoc_coerce_fn: Callable[[Any], Any] | None = None
_assoc_apply_fn: Callable[[Any], Any] | None = None


def register_controller_factory(factory: Callable[[], Any] | None) -> None:
    """Регистрирует фабрику контроллера сцены (вызывается слоем app/)."""
    global _controller_factory
    _controller_factory = factory


def get_controller_factory() -> Callable[[], Any] | None:
    """Возвращает зарегистрированную фабрику контроллера сцены или None."""
    return _controller_factory


def register_joint_hooks(
    *,
    coerce_record: Callable[[Any], Any] | None,
    apply_joints: Callable[[Any], Any] | None,
    extract_manual_holes: Callable[[Any], list[tuple]] | None,
) -> None:
    """Регистрирует обработчики стыков и извлечения ручных отверстий (вызывается слоем domain/)."""
    global _joint_coerce_fn, _joint_apply_fn, _manual_holes_fn
    _joint_coerce_fn = coerce_record
    _joint_apply_fn = apply_joints
    _manual_holes_fn = extract_manual_holes


def register_assoc_hooks(
    *,
    coerce_record: Callable[[Any], Any] | None,
    apply_assoc_refs: Callable[[Any], Any] | None,
) -> None:
    """Регистрирует обработчики ассоциативных ссылок (вызывается слоем domain/)."""
    global _assoc_coerce_fn, _assoc_apply_fn
    _assoc_coerce_fn = coerce_record
    _assoc_apply_fn = apply_assoc_refs


def coerce_joint_record(record: Any) -> Any:
    """Приводит словарь/объект к JointRecord через зарегистрированный хук домена."""
    if _joint_coerce_fn is not None:
        return _joint_coerce_fn(record)
    return record


def apply_block_joints(block: Any) -> Any:
    """Пересчитывает присадку стыков блока через зарегистрированный хук домена."""
    if _joint_apply_fn is not None:
        return _joint_apply_fn(block)
    return None


def extract_panel_manual_holes(panel: Any) -> list[tuple]:
    """Возвращает только ручные отверстия панели (без меток стыков и ассоциаций)."""
    if _manual_holes_fn is not None:
        return _manual_holes_fn(panel)
    # Изолированный fallback без домена: отсекаем отверстия с 7-м элементом-меткой
    out: list[tuple] = []
    for h in list(getattr(panel, "holes", None) or []):
        if len(h) < 6:
            continue
        tag = str(h[6] or "").strip() if len(h) >= 7 else ""
        if tag:
            continue
        out.append(tuple(h))
    return out


def coerce_assoc_record(record: Any) -> Any:
    """Приводит словарь/объект к AssocRef через зарегистрированный хук домена."""
    if _assoc_coerce_fn is not None:
        return _assoc_coerce_fn(record)
    return record


def apply_block_assoc_refs(block: Any) -> Any:
    """Пересчитывает ассоциативные ссылки блока через зарегистрированный хук домена."""
    if _assoc_apply_fn is not None:
        return _assoc_apply_fn(block)
    return None
