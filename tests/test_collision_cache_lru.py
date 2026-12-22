"""Тесты потокобезопасного LRU-кэша коллизий в CADKernel."""

from __future__ import annotations

import threading

from cad.cad_kernel import CADKernel
from models.panel import Panel


def _make_overlapping_pair(tag: str, offset_x: float = 0.0) -> tuple[Panel, Panel]:
    p1 = Panel(f"A_{tag}", offset_x, 0.0, 0.0, 100.0, 100.0, 16.0, rebuild=False)
    p2 = Panel(f"B_{tag}", offset_x + 50.0, 0.0, 0.0, 100.0, 100.0, 16.0, rebuild=False)
    return p1, p2


def test_collision_cache_lru_evicts_oldest_not_whole_cache(monkeypatch) -> None:
    """При переполнении кэша вытесняется только самая старая запись, а «горячая» остаётся."""
    CADKernel.clear_collision_cache()
    monkeypatch.setattr(CADKernel, "_COLLISION_CACHE_MAX", 2)

    try:
        pair1 = _make_overlapping_pair("1", 0.0)
        pair2 = _make_overlapping_pair("2", 500.0)
        pair3 = _make_overlapping_pair("3", 1000.0)

        v1 = CADKernel.check_collision(*pair1)
        v2 = CADKernel.check_collision(*pair2)
        assert v1 > 0.0 and v2 > 0.0
        assert len(CADKernel._COLLISION_CACHE) == 2

        # Повторное обращение к pair1 делает её самой свежей (MRU), а pair2 — самой старой (LRU)
        assert CADKernel.check_collision(*pair1) == v1

        # Запись pair3 должна вытеснить только pair2, оставив pair1 и pair3
        v3 = CADKernel.check_collision(*pair3)
        assert v3 > 0.0
        assert len(CADKernel._COLLISION_CACHE) == 2

        keys = list(CADKernel._COLLISION_CACHE.keys())
        tok1_a = CADKernel._panel_collision_token(pair1[0], CADKernel._panel_aabb(pair1[0]))
        tok1_b = CADKernel._panel_collision_token(pair1[1], CADKernel._panel_aabb(pair1[1]))
        key1 = (tok1_a, tok1_b) if tok1_a <= tok1_b else (tok1_b, tok1_a)

        tok2_a = CADKernel._panel_collision_token(pair2[0], CADKernel._panel_aabb(pair2[0]))
        tok2_b = CADKernel._panel_collision_token(pair2[1], CADKernel._panel_aabb(pair2[1]))
        key2 = (tok2_a, tok2_b) if tok2_a <= tok2_b else (tok2_b, tok2_a)

        assert key1 in keys
        assert key2 not in keys
    finally:
        CADKernel.clear_collision_cache()


def test_collision_cache_thread_safety(monkeypatch) -> None:
    """Параллельные вызовы check_collision и clear_collision_cache не вызывают гонок и исключений."""
    CADKernel.clear_collision_cache()
    monkeypatch.setattr(CADKernel, "_COLLISION_CACHE_MAX", 8)

    pairs = [_make_overlapping_pair(str(i), i * 300.0) for i in range(16)]
    errors: list[BaseException] = []

    def _worker(worker_id: int) -> None:
        try:
            for step in range(40):
                p1, p2 = pairs[(worker_id * 7 + step) % len(pairs)]
                vol = CADKernel.check_collision(p1, p2)
                assert vol > 0.0
                if step % 15 == 0:
                    CADKernel.clear_collision_cache()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)
            assert not t.is_alive()
        assert not errors, f"Ошибки в потоках: {errors!r}"
        assert len(CADKernel._COLLISION_CACHE) <= 8
    finally:
        CADKernel.clear_collision_cache()
