"""Чистые утилиты кортежа отверстий панели (геометрия, метки стыков и извлечение ручных)."""

from __future__ import annotations


def holes_equal(a: tuple, b: tuple, tol: float = 1e-4) -> bool:
    """Сравнивает два кортежа отверстий `(lx, ly, lz, radius, depth, axis)` с допуском `tol`."""
    if len(a) < 6 or len(b) < 6:
        return False
    if str(a[5]).upper() != str(b[5]).upper():
        return False
    return all(abs(float(a[i]) - float(b[i])) <= tol for i in range(5))


def _contains_hole(holes_list: list[tuple], target: tuple, tol: float = 1e-4) -> bool:
    return any(holes_equal(h, target, tol=tol) for h in holes_list)


def hole_geometry(hole) -> tuple:
    """Первые 6 полей отверстия (lx, ly, lz, radius, depth, axis)."""
    h = tuple(hole)
    if len(h) < 6:
        raise ValueError("hole must have at least 6 fields")
    return (float(h[0]), float(h[1]), float(h[2]), float(h[3]), float(h[4]), str(h[5]))


def hole_joint_uid(hole) -> str:
    """Метка стыка (7-й элемент), если есть; иначе пустая строка.

    Метки ассоциативных ссылок (`a:<uid>`) не считаются joint-метками.
    """
    if hole is None or len(hole) < 7:
        return ""
    raw = str(hole[6] or "").strip()
    if not raw or raw.startswith("a:"):
        return ""
    return raw


def tag_joint_hole(hole, joint_uid: str) -> tuple:
    """Возвращает отверстие с меткой joint_uid (геометрия без изменений)."""
    g = hole_geometry(hole)
    uid = str(joint_uid or "").strip()
    if not uid:
        return g
    # Не допускаем путаницу с assoc-префиксом
    if uid.startswith("a:"):
        uid = uid[2:]
    return g + (uid,)


def extract_manual_holes(panel) -> list[tuple]:
    """Возвращает отверстия, поставленные вручную (не JointRecord и не AssocRef).

    Приоритет: 7-й элемент owner-метки (формат ≥0.0.8).
    Fallback: совпадение координат с ``panel.joint_hole_map`` (legacy ≤0.0.7).
    """
    raw_holes = list(getattr(panel, "holes", []) or [])
    jmap = getattr(panel, "joint_hole_map", None) or {}

    # Стыки, у которых уже есть явно помеченные 7-м элементом отверстия (формат ≥0.0.8),
    # не нуждаются в legacy-fallback по joint_hole_map — иначе совпавшее ручное отверстие
    # может быть ошибочно поглощено записью из карты.
    tagged_joint_uids = {uid for h in raw_holes if (uid := hole_joint_uid(h))}

    remaining_joint_holes: list[tuple] = []
    for juid, hlist in jmap.items():
        if str(juid or "").strip() in tagged_joint_uids:
            continue
        for jh in hlist or []:
            if len(jh) >= 6:
                remaining_joint_holes.append(hole_geometry(jh))

    manual: list[tuple] = []
    for h in raw_holes:
        if len(h) < 6:
            continue
        if hole_joint_uid(h):
            continue
        # Метка ассоциативной ссылки (a:<uid>) — не ручное
        raw_tag = str(h[6] or "").strip() if len(h) >= 7 else ""
        if raw_tag.startswith("a:"):
            continue
        h6 = hole_geometry(h)
        matched_idx = None
        for idx, jh in enumerate(remaining_joint_holes):
            if holes_equal(h6, jh):
                matched_idx = idx
                break
        if matched_idx is not None:
            remaining_joint_holes.pop(matched_idx)
        else:
            # Сохраняем полный кортеж (без метки) как ручное
            manual.append(h6)
    return manual
