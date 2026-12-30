"""Тесты ядра расчёта деталировки и сводной спецификации (domain/spec_builder, spec_materials)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.joint import JointRecord
from domain.spec_builder import build_parts_spec, classify_panel_operations
from domain.spec_materials import build_project_spec_bundle
from domain.spec_models import ProductSpecInput, SpecOptions
from models.cabinet import Block
from models.panel import Panel
from models.panel_modifiers import PanelModifier


@dataclass
class _StubMat:
    id: str
    sku: str
    name: str
    thickness_mm: float
    price_per_m2: float
    currency: str = "RUB"

    @property
    def display_name(self) -> str:
        return f"{self.name} {self.thickness_mm:g} мм"


@dataclass
class _StubEdge:
    id: str
    sku: str
    name: str
    thickness_mm: float
    width_mm: float
    price_per_m: float
    currency: str = "RUB"

    @property
    def display_name(self) -> str:
        return f"{self.name} {self.thickness_mm:g}×{self.width_mm:g} мм"


@dataclass
class _StubFastener:
    id: str
    sku: str
    name: str
    price: float
    pack_qty: int = 1
    currency: str = "RUB"

    @property
    def display_name(self) -> str:
        return self.name


class _StubCatalog:
    def __init__(self) -> None:
        self.materials = {
            "mat_ldsp_16": _StubMat("mat_ldsp_16", "LDSP-16", "ЛДСП Белый", 16.0, 1200.0),
            "mat_hdf_4": _StubMat("mat_hdf_4", "HDF-4", "ХДФ Белый", 4.0, 0.0),
        }
        self.edges = {
            "edge_2": _StubEdge("edge_2", "PVC-2", "ПВХ Белый", 2.0, 19.0, 45.0),
            "edge_04": _StubEdge("edge_04", "PVC-04", "ПВХ Белый", 0.4, 19.0, 15.0),
        }
        self.fasteners = {
            "fst_conf_7x50": _StubFastener("fst_conf_7x50", "CONF-7x50", "Конфирмат 7×50", 4.5, pack_qty=10),
        }

    def get_material(self, material_id: str):
        return self.materials.get(material_id)

    def get_edge(self, edge_id: str):
        return self.edges.get(edge_id)

    def get_fastener(self, fastener_id: str):
        return self.fasteners.get(fastener_id)


def test_classify_operations_holes_grooves_modifiers_and_small_part() -> None:
    """Классификация операций отличает пласть А, пласть Б, торец, паз, вырез и малую деталь."""
    # Вертикальная панель (thickness_axis=0 → X=16, Y=720, Z=60) — ширина 60 <= 70 (малая деталь)
    p = Panel("Планка", 0, 0, 0, 16, 720, 60, thickness_axis=0, rebuild=False)
    p.holes = [
        (16.0, 100.0, 30.0, 2.5, 10.0, "-X"),  # глухое со стороны +X → пласть А
        (0.0, 200.0, 30.0, 2.5, 10.0, "+X"),   # глухое со стороны 0 → пласть Б
        (8.0, 0.0, 30.0, 4.0, 30.0, "+Y"),     # в торец → drill_edge
    ]
    p.grooves = [(0.0, 10.0, 50.0, 4.0, 700.0, 4.0)]
    p.modifiers = [PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius": 15.0})]

    ops = classify_panel_operations(p, small_part_threshold_mm=70.0)
    assert ops.drill_face_a is True
    assert ops.drill_face_b is True
    assert ops.drill_edge is True
    assert ops.has_groove is True
    assert ops.has_contour is True
    assert ops.is_small_part is True


def test_parts_spec_saw_dimensions_and_grouping() -> None:
    """Пильные размеры совпадают с Panel.get_saw_dimensions(), идентичные детали группируются."""
    cat = _StubCatalog()
    blk = Block("Корпус 1", pos_num="1")

    p1 = Panel("Полка", 16, 200, 0, 568, 16, 500, pos_num="1.1", thickness_axis=1, rebuild=False)
    p1.material_id = "mat_ldsp_16"
    p1.set_edge("top", "edge_2", thickness_mm=2.0)
    p1.set_edge("left", "edge_04", thickness_mm=0.4)

    p2 = Panel("Полка", 16, 400, 0, 568, 16, 500, pos_num="1.2", thickness_axis=1, rebuild=False)
    p2.material_id = "mat_ldsp_16"
    p2.set_edge("top", "edge_2", thickness_mm=2.0)
    p2.set_edge("left", "edge_04", thickness_mm=0.4)

    # Полка с другим отверстием — не должна сливаться с p1/p2
    p3 = Panel("Полка", 16, 550, 0, 568, 16, 500, pos_num="1.3", thickness_axis=1, rebuild=False)
    p3.material_id = "mat_ldsp_16"
    p3.set_edge("top", "edge_2", thickness_mm=2.0)
    p3.set_edge("left", "edge_04", thickness_mm=0.4)
    p3.holes = [(50.0, 16.0, 50.0, 2.5, 10.0, "-Y")]

    blk.add_panel(p1)
    blk.add_panel(p2)
    blk.add_panel(p3)

    rows_grouped, groups = build_parts_spec([blk], catalog=cat, options=SpecOptions(group_identical_parts=True))
    assert len(rows_grouped) == 2
    assert len(groups) == 1
    assert groups[0].total_qty == 3

    r_pair = next(r for r in rows_grouped if r.qty == 2)
    sx, _sy, sz = p1.get_saw_dimensions()
    assert r_pair.saw_length_mm == round(sx, 2)
    assert r_pair.saw_width_mm == round(sz, 2)
    assert r_pair.pos_num == "1.1, 1.2"

    rows_flat, _ = build_parts_spec([blk], catalog=cat, options=SpecOptions(group_identical_parts=False))
    assert len(rows_flat) == 3


def test_materials_edges_fasteners_summary_with_reserves_and_flags() -> None:
    """Сводная спецификация считает м², пог. м, крепёж, коэффициенты запаса, упаковки и флаги."""
    cat = _StubCatalog()
    blk = Block("Тумба", pos_num="1")
    side_l = Panel("Боковина Л", 0, 0, 0, 16, 700, 500, pos_num="1.1", thickness_axis=0, rebuild=False)
    side_l.material_id = "mat_ldsp_16"
    side_l.set_edge("top", "edge_2", thickness_mm=2.0)

    shelf = Panel("Полка", 16, 300, 0, 500, 16, 500, pos_num="1.2", thickness_axis=1, rebuild=False)
    shelf.material_id = "mat_ldsp_16"

    back = Panel("Задняя стенка", 0, 0, 0, 532, 700, 4, pos_num="1.3", thickness_axis=2, rebuild=False)
    back.material_id = "mat_hdf_4"  # цена 0.0 -> zero_price=True

    blk.add_panel(side_l)
    blk.add_panel(shelf)
    blk.add_panel(back)
    blk.joints = [
        JointRecord(
            panel_a_uid=side_l.uid,
            panel_b_uid=shelf.uid,
            preset_id="confirmat_3",
            fastener_id="fst_conf_7x50",
            params={"count": 3},
        )
    ]

    opts = SpecOptions(
        sheet_reserve_pct=15.0,
        edge_reserve_pct=10.0,
        round_sheets=False,
        round_fastener_packs=True,
    )
    bundle = build_project_spec_bundle(
        [ProductSpecInput(project_name="Кухня", order_number="101", blocks=[blk])],
        catalog=cat,
        options=opts,
    )

    assert len(bundle.all_materials) == 2
    ldsp = next(m for m in bundle.all_materials if m.material_id == "mat_ldsp_16")
    hdf = next(m for m in bundle.all_materials if m.material_id == "mat_hdf_4")
    # Площадь ЛДСП: 0.7*0.5 + 0.5*0.5 = 0.60 м², с запасом +15% = 0.69 м²
    assert abs(ldsp.net_area_m2 - 0.6) < 1e-4
    assert abs(ldsp.gross_area_m2 - 0.69) < 1e-4
    assert ldsp.zero_price is False
    assert hdf.zero_price is True

    assert len(bundle.all_edges) == 1
    # Кромка по длинной стороне side_l (700 мм = 0.7 м), с запасом +10% = 0.77 м
    assert abs(bundle.all_edges[0].net_length_m - 0.7) < 1e-4
    assert abs(bundle.all_edges[0].gross_length_m - 0.77) < 1e-3

    assert len(bundle.all_fasteners) == 1
    fst = bundle.all_fasteners[0]
    assert fst.net_qty == 3
    assert fst.use_packs is True
    assert fst.packs_qty == 1
    assert fst.total == 45.0  # 1 упаковка * 10 шт * 4.5
