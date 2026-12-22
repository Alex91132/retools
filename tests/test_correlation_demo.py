# -*- coding: utf-8 -*-
"""Синтетический демо-разрез: три скважины с заранее известными кровлями.

Демо — пример для первого запуска страницы и эталон для тестов: истинные кровли
должны попадать на изломы ГК, стволы — проходить контроль без замечаний, а генерация
быть воспроизводимой (иначе снимки документации и тесты «поплывут»).
"""
import numpy as np
import pytest

from retools.correlation import MARKERS, STEP, demo_tops, demo_wells

TRUE_TVD = {                      # TVD истинных кровель: Ю2, Ю1, прослой А, подошва Ю1
    "Демо-101": (2452.0, 2473.0, 2484.0, 2499.5),
    "Демо-102": (2466.0, 2488.4, 2498.3, 2512.6),      # погружение 14 м, Ю2 мощнее в 1,1 раза, Ю1 — в 0,9
    "Демо-103": (2483.0, 2498.4, 2512.15, 2530.65),    # погружение 31 м, Ю2 в 0,6 раза, Ю1 — в 1,25
}


@pytest.fixture(scope="module")
def demo():
    return demo_wells(), demo_tops()


def test_wells_are_complete_and_pass_qc(demo):
    wells, _ = demo
    assert [w.name for w in wells] == list(TRUE_TVD)
    assert [float(np.max(w.traj.incl)) for w in wells] == pytest.approx([0.0, 42.0, 66.0])
    assert [w.kb for w in wells] == [96.0, 103.5, 91.2]
    for w in wells:
        assert w.logged == (w.depth[0], w.depth[-1])                   # записан без пустых краёв
        assert set(w.roles) == {"gr", "res", "nphi", "rhob"} and all(np.isfinite(v).all() for v in w.curves.values())
        assert np.allclose(np.diff(w.depth), STEP) and w.traj.check() == []   # набор 3°/30 м — на пределе, но норма
    assert np.allclose(wells[0].tvd(), wells[0].depth)                 # вертикальная: TVD = MD
    for w in wells[1:]:
        dx, dy = w.traj.x[-1] - w.traj.x[0], w.traj.y[-1] - w.traj.y[0]
        assert dx > 0 and dy > dx and np.degrees(np.arctan2(dx, dy)) == pytest.approx(30.0)   # ствол уходит на северо-восток


def test_true_tops_sit_on_gamma_ray_breaks(demo):
    """На каждой истинной кровли средний ГК выше и ниже различается минимум на 15 API:
    ниже кровель Ю2 и Ю1 он падает (коллектор), ниже прослоя А и подошвы Ю1 — растёт (глина)."""
    wells, truth = demo
    assert truth.markers == list(MARKERS) and len(truth.tops) == 12
    for w in wells:
        gr, md = w.curves["GR"], w.depth
        for top, tvd in zip(truth.picks(w.name), TRUE_TVD[w.name]):
            above = gr[(md < top.md) & (md >= top.md - 1.6)]
            below = gr[(md >= top.md) & (md < top.md + 1.6)]
            assert 7 <= len(above) <= 9 and 7 <= len(below) <= 9       # восемь точек через 0,2 м, ±1 на округлениях
            step = above.mean() - below.mean()
            assert abs(step) > 15 and (step > 0) == (top.marker in ("Ю2 кровля", "Ю1 кровля")), (w.name, top.marker, step)
            assert float(w.tvd(np.array([top.md]))[0]) == pytest.approx(tvd, abs=0.06)   # MD подобрана по TVD с точностью 0,1 м


def test_tops_are_inside_logged_intervals_in_order(demo):
    _, truth = demo
    table = truth.table()
    assert [r["Пласт"] for r in table[::3]] == list(MARKERS) and [r["Скважина"] for r in table[:3]] == list(TRUE_TVD)
    for w in demo_wells():
        mds = [t.md for t in truth.picks(w.name)]
        assert mds == sorted(mds) and w.logged[0] < mds[0] and mds[-1] < w.logged[1]


def test_demo_is_reproducible(demo):
    for first, again in zip(demo[0], demo_wells()):
        assert first.name == again.name and all(np.array_equal(v, again.curves[k]) for k, v in first.curves.items())
    assert demo_tops().tops == demo[1].tops and demo_tops("другое имя").name == "другое имя"


def test_curves_are_plausible(demo):
    """Диапазоны — как в терригенном разрезе: ГК 28–136 API, УЭС 3–84 Ом·м, НК 0,15–0,34, ПЛ 2,27–2,59 г/см³."""
    bounds = {"GR": (25, 140), "RT": (3, 90), "NPHI": (0.14, 0.35), "RHOB": (2.2, 2.62)}
    for w in demo[0]:
        for name, (lo, hi) in bounds.items():
            assert lo < float(np.min(w.curves[name])) and float(np.max(w.curves[name])) < hi, (w.name, name)
