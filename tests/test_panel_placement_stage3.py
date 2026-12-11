"""Unit-тесты Этапа 3 интерактивной постановки панелей (прямой ввод с клавиатуры и равное деление проёма)."""

from __future__ import annotations

import math

from domain.panel_niche import (
    PanelBounds,
    find_niche_by_ray,
    solve_niche_placement,
)
from domain.panel_placement import (
    MAX_NICHE_COUNT,
    PanelPlacementConfig,
    normalize_niche_count,
)
from domain.panel_placement_input import (
    apply_typed_dims_stamp,
    apply_typed_dims_two_point,
    compose_two_step_dims_spec,
    parse_placement_input,
    parse_single_dim_input,
)


def _carcass_open_front() -> list[PanelBounds]:
    """Открытый корпус 600×720×560 мм (левый бок, правый бок, дно, крышка; без задней стенки)."""
    return [
        PanelBounds("u-l", "Бок Л", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0),
        PanelBounds("u-r", "Бок П", 584.0, 0.0, 0.0, 600.0, 720.0, 560.0),
        PanelBounds("u-b", "Дно", 16.0, 0.0, 0.0, 584.0, 16.0, 560.0),
        PanelBounds("u-t", "Крышка", 16.0, 704.0, 0.0, 584.0, 720.0, 560.0),
    ]


# ---------------------------------------------------------------------------
# 1. Конфигурация niche_count
# ---------------------------------------------------------------------------


def test_niche_count_normalization_and_clone() -> None:
    assert normalize_niche_count(1) == 1
    assert normalize_niche_count(0) == 1
    assert normalize_niche_count(-5) == 1
    assert normalize_niche_count(99) == MAX_NICHE_COUNT
    assert normalize_niche_count("4") == 4
    assert normalize_niche_count("bad") == 1

    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", niche_count=4)
    assert cfg.niche_count == 4
    cloned = cfg.clone()
    assert cloned.niche_count == 4
    cloned.niche_count = 2
    assert cfg.niche_count == 4


# ---------------------------------------------------------------------------
# 2. Парсинг прямого клавиатурного ввода (domain/panel_placement_input.py)
# ---------------------------------------------------------------------------


def test_parse_empty_input() -> None:
    spec = parse_placement_input("   ", "two_point", "vertical")
    assert spec.kind == "empty"
    assert not spec.is_valid


def test_parse_dims_two_point_and_stamp_separators_and_formulas() -> None:
    # Латинская 'x', русская 'х', '×', ';', пробел, десятичная запятая
    for raw in ("720x560", "720х560", "720×560", "720;560", "720 560", "720*560"):
        spec = parse_placement_input(raw, "two_point", "vertical")
        assert spec.kind == "dims", raw
        assert spec.is_valid
        assert math.isclose(spec.dim1_mm or 0.0, 720.0, abs_tol=1e-6)
        assert math.isclose(spec.dim2_mm or 0.0, 560.0, abs_tol=1e-6)

    # Десятичная запятая и арифметические выражения
    spec_f = parse_placement_input("600-32 x 560,5-20,5", "stamp", "horizontal")
    assert spec_f.kind == "dims"
    assert math.isclose(spec_f.dim1_mm or 0.0, 568.0, abs_tol=1e-6)
    assert math.isclose(spec_f.dim2_mm or 0.0, 540.0, abs_tol=1e-6)

    # Одно число / формула -> только dim1_mm
    spec_one = parse_placement_input("720/2", "two_point", "vertical")
    assert spec_one.kind == "dims"
    assert math.isclose(spec_one.dim1_mm or 0.0, 360.0, abs_tol=1e-6)
    assert spec_one.dim2_mm is None


def test_parse_dims_invalid_cases() -> None:
    for bad in ("0x500", "-10x500", "abc", "100x200x300", "999999"):
        spec = parse_placement_input(bad, "two_point", "vertical")
        assert spec.kind == "invalid", bad
        assert not spec.is_valid
        assert spec.error


def test_parse_niche_division_and_offsets() -> None:
    # Деление проёма на N: /3, *4, 3x, 3х, ×2
    for raw, expected in (("/3", 3), ("*4", 4), ("3x", 3), ("3х", 3), ("5×", 5), ("/1", 1)):
        spec = parse_placement_input(raw, "niche", "horizontal")
        assert spec.kind == "niche_count", raw
        assert spec.niche_count == expected

    # Вне допустимого диапазона N
    for bad in ("/0", f"/{MAX_NICHE_COUNT + 1}", "0x"):
        spec = parse_placement_input(bad, "niche", "horizontal")
        assert spec.kind == "invalid", bad

    # При уже включённом делении N >= 2 простое число 1..20 меняет количество полок
    spec_n = parse_placement_input("4", "niche", "horizontal", current_niche_count=3)
    assert spec_n.kind == "niche_count"
    assert spec_n.niche_count == 4

    # Положительный отступ снизу (полка) / слева (перегородка)
    spec_low = parse_placement_input("250+50", "niche", "horizontal")
    assert spec_low.kind == "offset"
    assert spec_low.offset_from_high is False
    assert math.isclose(spec_low.offset_mm or 0.0, 300.0, abs_tol=1e-6)
    assert "снизу" in spec_low.hint

    # Отрицательный отступ сверху / справа
    spec_high = parse_placement_input("-250", "niche", "vertical")
    assert spec_high.kind == "offset"
    assert spec_high.offset_from_high is True
    assert math.isclose(spec_high.offset_mm or 0.0, 250.0, abs_tol=1e-6)
    assert "справа" in spec_high.hint

    # Одиночный минус — незавершённый ввод
    spec_dash = parse_placement_input("-", "niche", "horizontal")
    assert spec_dash.kind == "invalid"


def test_parse_niche_frontal_clearance() -> None:
    spec_ok = parse_placement_input("1,5", "niche", "frontal")
    assert spec_ok.kind == "clearance"
    assert math.isclose(spec_ok.offset_mm or 0.0, 1.5, abs_tol=1e-6)

    spec_zero = parse_placement_input("0", "niche", "frontal")
    assert spec_zero.kind == "clearance"
    assert math.isclose(spec_zero.offset_mm or 0.0, 0.0, abs_tol=1e-6)

    for bad in ("-2", "/3", "600"):
        spec_bad = parse_placement_input(bad, "niche", "frontal")
        assert spec_bad.kind == "invalid", bad


# ---------------------------------------------------------------------------
# 3. Применение введённых размеров к боксам («По 2 точкам» и «Штамп»)
# ---------------------------------------------------------------------------


def test_apply_typed_dims_two_point_respects_cursor_direction() -> None:
    cfg = PanelPlacementConfig(panel_type="vertical", mode="two_point", thickness_mm=16.0, thickness_side="positive")
    spec = parse_placement_input("720x560", "two_point", "vertical")

    # Курсор в положительном направлении (+Y, +Z) от p1=(100, 100, 100)
    box_pos = apply_typed_dims_two_point((100.0, 100.0, 100.0), (100.0, 250.0, 300.0), cfg, spec)
    assert box_pos.valid
    assert math.isclose(box_pos.x, 100.0, abs_tol=1e-6)
    assert math.isclose(box_pos.y, 100.0, abs_tol=1e-6)
    assert math.isclose(box_pos.z, 100.0, abs_tol=1e-6)
    assert math.isclose(box_pos.width, 16.0, abs_tol=1e-6)
    assert math.isclose(box_pos.height, 720.0, abs_tol=1e-6)
    assert math.isclose(box_pos.depth, 560.0, abs_tol=1e-6)

    # Курсор в отрицательном направлении (-Y, -Z) от p1=(100, 800, 600)
    box_neg = apply_typed_dims_two_point((100.0, 800.0, 600.0), (100.0, 500.0, 200.0), cfg, spec)
    assert box_neg.valid
    assert math.isclose(box_neg.y, 80.0, abs_tol=1e-6)
    assert math.isclose(box_neg.z, 40.0, abs_tol=1e-6)
    assert math.isclose(box_neg.height, 720.0, abs_tol=1e-6)
    assert math.isclose(box_neg.depth, 560.0, abs_tol=1e-6)


def test_apply_typed_dims_two_point_single_dim_keeps_second_from_cursor() -> None:
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="two_point", thickness_mm=16.0)
    spec = parse_placement_input("568", "two_point", "horizontal")
    box = apply_typed_dims_two_point((16.0, 300.0, 0.0), (200.0, 300.0, 520.0), cfg, spec)
    assert box.valid
    assert math.isclose(box.width, 568.0, abs_tol=1e-6)
    assert math.isclose(box.depth, 520.0, abs_tol=1e-6)
    assert math.isclose(box.height, 16.0, abs_tol=1e-6)


def test_apply_typed_dims_stamp_does_not_mutate_config() -> None:
    cfg = PanelPlacementConfig(
        panel_type="horizontal",
        mode="stamp",
        thickness_mm=16.0,
        stamp_dim1_mm=600.0,
        stamp_dim2_mm=500.0,
        stamp_anchor="center",
    )
    spec = parse_placement_input("400x300", "stamp", "horizontal")
    box = apply_typed_dims_stamp((300.0, 350.0, 250.0), cfg, spec)
    assert box.valid
    assert math.isclose(box.width, 400.0, abs_tol=1e-6)
    assert math.isclose(box.depth, 300.0, abs_tol=1e-6)
    assert math.isclose(box.x, 100.0, abs_tol=1e-6)
    assert math.isclose(box.z, 100.0, abs_tol=1e-6)
    # Исходная конфигурация не мутирована
    assert math.isclose(cfg.stamp_dim1_mm, 600.0, abs_tol=1e-6)
    assert math.isclose(cfg.stamp_dim2_mm, 500.0, abs_tol=1e-6)


def test_two_step_enter_input_parse_and_compose() -> None:
    """Пошаговый ввод: размер 1 → Enter → размер 2 → Enter для режимов «По 2 точкам» и «Штамп»."""
    # Шаг 1: 1-й размер
    s1 = parse_single_dim_input("600-32", "horizontal", dim_index=1)
    assert s1.is_valid
    assert math.isclose(s1.dim1_mm or 0.0, 568.0, abs_tol=1e-6)
    assert s1.dim2_mm is None
    assert "Ширина" in s1.hint

    # Шаг 2: 2-й размер при зафиксированном dim1=568
    s2 = parse_single_dim_input("560-40", "horizontal", dim_index=2)
    assert s2.is_valid
    assert s2.dim1_mm is None
    assert math.isclose(s2.dim2_mm or 0.0, 520.0, abs_tol=1e-6)
    assert "Глубина" in s2.hint

    composed = compose_two_step_dims_spec(s1.dim1_mm, s2)
    assert composed is not None and composed.is_valid
    assert math.isclose(composed.dim1_mm or 0.0, 568.0, abs_tol=1e-6)
    assert math.isclose(composed.dim2_mm or 0.0, 520.0, abs_tol=1e-6)

    # При пустом буфере на шаге 2 фиксируется только 1-й размер, 2-й следует за курсором
    only_d1 = compose_two_step_dims_spec(568.0, None)
    assert only_d1 is not None and only_d1.is_valid
    assert math.isclose(only_d1.dim1_mm or 0.0, 568.0, abs_tol=1e-6)
    assert only_d1.dim2_mm is None

    # Без фиксации 1-го размера возвращается исходный spec без изменений
    assert compose_two_step_dims_spec(None, s1) is s1

    # Применение собранного spec в «По 2 точкам» и «Штамп»
    cfg_tp = PanelPlacementConfig(panel_type="horizontal", mode="two_point", thickness_mm=16.0)
    b_tp = apply_typed_dims_two_point((16.0, 300.0, 0.0), (100.0, 300.0, 100.0), cfg_tp, composed)
    assert b_tp.valid
    assert math.isclose(b_tp.width, 568.0, abs_tol=1e-6)
    assert math.isclose(b_tp.depth, 520.0, abs_tol=1e-6)

    cfg_st = PanelPlacementConfig(panel_type="horizontal", mode="stamp", thickness_mm=16.0, stamp_anchor="max_min")
    b_st = apply_typed_dims_stamp((584.0, 300.0, 0.0), cfg_st, composed)
    assert b_st.valid
    assert math.isclose(b_st.x, 16.0, abs_tol=1e-6)
    assert math.isclose(b_st.z, 0.0, abs_tol=1e-6)
    assert math.isclose(b_st.width, 568.0, abs_tol=1e-6)
    assert math.isclose(b_st.depth, 520.0, abs_tol=1e-6)

    # Некорректные значения на шаге 2 отклоняются
    assert parse_single_dim_input("", "vertical", dim_index=2).kind == "empty"
    assert parse_single_dim_input("0", "vertical", dim_index=2).kind == "invalid"
    assert parse_single_dim_input("abc", "vertical", dim_index=2).kind == "invalid"


# ---------------------------------------------------------------------------
# 4. Равное деление проёма на N панелей (domain/panel_niche.py)
# ---------------------------------------------------------------------------


def test_niche_equal_division_horizontal_shelves() -> None:
    panels = _carcass_open_front()
    # Внутренний просвет по Y: от 16 до 704 = 688 мм. При N=3 и t=16:
    # (688 - 3*16) / 4 = 640 / 4 = 160 мм ровно на каждый из 4 просветов!
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0, niche_count=3)
    res = solve_niche_placement((300.0, 350.0, 280.0), panels, cfg)
    assert res is not None
    assert res.box.valid
    assert len(res.all_boxes) == 3
    assert res.box == res.all_boxes[0]

    expected_ys = (176.0, 352.0, 528.0)  # 16 + 160, 176 + 16 + 160, 352 + 16 + 160
    for box, exp_y in zip(res.all_boxes, expected_ys):
        assert math.isclose(box.x, 16.0, abs_tol=1e-6)
        assert math.isclose(box.width, 568.0, abs_tol=1e-6)
        assert math.isclose(box.y, exp_y, abs_tol=1e-6)
        assert math.isclose(box.height, 16.0, abs_tol=1e-6)
        assert math.isclose(box.depth, 560.0, abs_tol=1e-6)

    # 4 равных зелёных выноски просветов по 160 мм
    assert len(res.callouts) == 4
    for callout in res.callouts:
        assert callout.is_midpoint
        assert math.isclose(callout.distance_mm, 160.0, abs_tol=1e-6)


def test_niche_equal_division_vertical_partitions_with_override() -> None:
    panels = _carcass_open_front()
    # Внутренний просвет по X: от 16 до 584 = 568 мм. При N=2 и t=16:
    # (568 - 2*16) / 3 = 536 / 3 = 178.6667 мм
    cfg = PanelPlacementConfig(panel_type="vertical", mode="niche", thickness_mm=16.0, niche_count=1)
    res = solve_niche_placement((300.0, 350.0, 280.0), panels, cfg, override_niche_count=2)
    assert res is not None
    assert res.box.valid
    assert len(res.all_boxes) == 2
    gap = (568.0 - 32.0) / 3.0
    assert math.isclose(res.all_boxes[0].x, 16.0 + gap, abs_tol=1e-3)
    assert math.isclose(res.all_boxes[1].x, 16.0 + 2.0 * gap + 16.0, abs_tol=1e-3)
    for b in res.all_boxes:
        assert math.isclose(b.width, 16.0, abs_tol=1e-6)
        assert math.isclose(b.height, 688.0, abs_tol=1e-6)
    assert len(res.callouts) == 3
    for c in res.callouts:
        assert c.is_midpoint
        assert math.isclose(c.distance_mm, round(gap, 1), abs_tol=1e-6)


def test_niche_equal_division_rejects_too_many_panels_or_missing_bounds() -> None:
    panels = _carcass_open_front()
    # 20 полок по 40 мм = 800 мм не влезут в 688 мм
    cfg_tight = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=40.0, niche_count=20)
    res_tight = solve_niche_placement((300.0, 350.0, 280.0), panels, cfg_tight)
    assert res_tight is not None
    assert not res_tight.box.valid
    assert "не помещается" in res_tight.box.reason

    # Убираем крышку: нет верхней границы — деление невозможно
    no_top = [p for p in panels if p.name != "Крышка"]
    cfg_div = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0, niche_count=2)
    res_open = solve_niche_placement((300.0, 350.0, 280.0), no_top, cfg_div)
    assert res_open is not None
    assert not res_open.box.valid
    assert "границы" in res_open.box.reason


# ---------------------------------------------------------------------------
# 5. Точный клавиатурный отступ в проёме и передача через find_niche_by_ray
# ---------------------------------------------------------------------------


def test_niche_typed_offset_bottom_and_top() -> None:
    panels = _carcass_open_front()
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)

    # 200 мм снизу (от внутренней пласти дна y=16 -> полка на y=216)
    res_low = solve_niche_placement(
        (300.0, 400.0, 280.0),
        panels,
        cfg,
        typed_offset_mm=200.0,
        typed_offset_from_high=False,
    )
    assert res_low is not None
    assert res_low.box.valid
    assert math.isclose(res_low.box.y, 216.0, abs_tol=1e-6)
    # Нижний просвет = 200, верхний = 704 - (216 + 16) = 472
    dists_low = {c.label: c.distance_mm for c in res_low.callouts}
    assert math.isclose(dists_low["снизу"], 200.0, abs_tol=1e-6)
    assert math.isclose(dists_low["сверху"], 472.0, abs_tol=1e-6)

    # -200 мм сверху (от внутренней пласти крышки y=704 -> верх полки 504 -> низ полки 488)
    res_high = solve_niche_placement(
        (300.0, 300.0, 280.0),
        panels,
        cfg,
        typed_offset_mm=200.0,
        typed_offset_from_high=True,
    )
    assert res_high is not None
    assert res_high.box.valid
    assert math.isclose(res_high.box.y, 488.0, abs_tol=1e-6)
    dists_high = {c.label: c.distance_mm for c in res_high.callouts}
    assert math.isclose(dists_high["сверху"], 200.0, abs_tol=1e-6)
    assert math.isclose(dists_high["снизу"], 472.0, abs_tol=1e-6)

    # Слишком большой отступ за пределы проёма отклоняется
    res_oob = solve_niche_placement(
        (300.0, 350.0, 280.0),
        panels,
        cfg,
        typed_offset_mm=700.0,
        typed_offset_from_high=False,
    )
    assert res_oob is not None
    assert not res_oob.box.valid
    assert "пределы" in res_oob.box.reason


def test_find_niche_by_ray_propagates_stage3_overrides() -> None:
    panels = _carcass_open_front()
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)
    # Луч спереди (из Z=+1500 внутрь открытого корпуса в точку (300, 350, 280))
    ray_orig = (300.0, 350.0, 1500.0)
    ray_dir = (0.0, 0.0, -1.0)

    _pt_div, res_div = find_niche_by_ray(ray_orig, ray_dir, panels, cfg, override_niche_count=3)
    assert res_div is not None
    assert res_div.box.valid
    assert len(res_div.all_boxes) == 3

    _pt_off, res_off = find_niche_by_ray(
        ray_orig,
        ray_dir,
        panels,
        cfg,
        typed_offset_mm=250.0,
        typed_offset_from_high=False,
    )
    assert res_off is not None
    assert res_off.box.valid
    assert math.isclose(res_off.box.y, 266.0, abs_tol=1e-6)

    # Фронтальная панель: typed_offset_mm переопределяет зазор по краям проёма
    cfg_front = PanelPlacementConfig(panel_type="frontal", mode="niche", thickness_mm=16.0, niche_clearance_mm=0.0)
    _pt_f, res_front = find_niche_by_ray(ray_orig, ray_dir, panels, cfg_front, typed_offset_mm=2.0)
    assert res_front is not None
    assert res_front.box.valid
    assert math.isclose(res_front.box.width, 564.0, abs_tol=1e-6)
    assert math.isclose(res_front.box.height, 684.0, abs_tol=1e-6)


def test_ui_placement_dataclass_kwargs_are_valid() -> None:
    """Регрессионная проверка: все именованные аргументы dataclass-моделей постановки в UI/domain существуют."""
    import ast
    import dataclasses
    from pathlib import Path

    from domain.panel_niche import ClearanceCallout, NichePlacementResult
    from domain.panel_placement import PanelBox
    from domain.panel_placement_input import PlacementInputSpec

    root = Path(__file__).resolve().parent.parent
    allowed_fields = {
        "PanelPlacementConfig": {f.name for f in dataclasses.fields(PanelPlacementConfig)},
        "PanelBox": {f.name for f in dataclasses.fields(PanelBox)},
        "NichePlacementResult": {f.name for f in dataclasses.fields(NichePlacementResult)},
        "ClearanceCallout": {f.name for f in dataclasses.fields(ClearanceCallout)},
        "PanelBounds": {f.name for f in dataclasses.fields(PanelBounds)},
        "PlacementInputSpec": {f.name for f in dataclasses.fields(PlacementInputSpec)},
    }
    rel_paths = (
        "ui/panels/panel_placement_panel.py",
        "ui/main_window_core/modeling_tasks.py",
        "ui/viewport_core/panel_placement.py",
        "ui/viewport_core/panel_placement_draw.py",
        "domain/panel_placement.py",
        "domain/panel_niche.py",
        "domain/panel_placement_input.py",
    )
    bad: list[str] = []
    for rel in rel_paths:
        src = (root / rel).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            cls_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
            if cls_name in allowed_fields:
                for kw in node.keywords:
                    if kw.arg is not None and kw.arg not in allowed_fields[cls_name]:
                        bad.append(f"{rel}:{node.lineno}: {cls_name}({kw.arg}=...)")
    assert not bad, f"Несуществующие аргументы dataclass-конструкторов: {bad}"
