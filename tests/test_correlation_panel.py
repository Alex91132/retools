# -*- coding: utf-8 -*-
"""Раскладка схемы без графических библиотек: геометрия колонок, шкалы глубины
(MD, TVD, АО, по отбивке кровли, пропорциональная), интервалы «по расстоянию», наложение
вариантов, выбор точки для отбивки."""
import numpy as np
import pytest

from retools.correlation import (DepthScale, Scheme, Top, Well, build_panel, demo_tops, demo_wells, read_dev, read_las)
from retools.correlation.panel import (DEFAULT_TRACKS, FOOT_PAD, TOP_COLOR, default_tracks, fit_limits, nice_step, track_ticks)
from retools.correlation.panel import _crossings, _first_in_logged, _runs
from retools.correlation.render_plotly import pick_from_selection


@pytest.fixture(scope="module")
def demo():
    wells, truth = demo_wells(), demo_tops()
    return wells, truth, build_panel(wells, truth, scale="tvd")


def _consistent(panel) -> bool:
    """У каждой линии и заливки координаты u и d одной длины — иначе рисовальщик падает."""
    return all(len(x.u) == len(x.d) for x in panel.lines + panel.areas)


def test_well_path_ending_inside_single_well(make_las, make_dev):
    """Одна наклонная скважина, ствол уходит поперёк разреза (проекция нулевая) и заканчивается внутри
    интервала схемы: у линии ствола координаты одной длины, сам ствол — по центру колонки."""
    las = read_las(make_las(strt=1000.0, step=0.2, curves=(("ГК", "GAPI", np.linspace(120.0, 40.0, 31)),)))
    w = Well.from_las(las, read_dev(make_dev(md=np.arange(0.0, 1000.1, 10.0), incl=np.linspace(0.0, 20.0, 101))))
    p = build_panel([w], show_traj=True)
    assert _consistent(p) and p.warnings == []
    path = next(ln for ln in p.lines if (ln.meta or {}).get("name") == "ствол")
    assert path.u.min() == path.u.max() and path.meta["md"][-1] == w.traj.td == 1000.0


def test_layout_geometry(demo):
    """Три скважины по 4,7 дорожки (глубина 1,1 + ствол 0,6 + ГК, УЭС, НК/ПЛ) и два зазора по 0,6."""
    _, _, p = demo
    assert [w.name for w in p.wells] == ["Демо-101", "Демо-102", "Демо-103"]
    assert p.width == pytest.approx(3 * 4.7 + 2 * 0.6) and p.wells[1].u0 == pytest.approx(5.3)
    assert p.wells[0].u1 == pytest.approx(4.7) and p.wells[2].u1 == pytest.approx(p.width)
    assert [(t.well, t.role) for t in p.tracks] == [(w.name, r) for w in p.wells for r in ("traj", "gr", "res", "nphi")]
    nphi = next(t for t in p.tracks if t.well == "Демо-101" and t.role == "nphi")
    assert nphi.legend == ("nphi", "rhob")                       # плотность наложена на нейтронную
    assert len(p.lines) == 3 * 5 + 4 and len(p.areas) == 3      # 5 кривых на скважину и 4 кровли; заливка только у ГК
    assert len(p.boxes) == 3 * 5 and 2425 < p.d0 < 2440 and 2550 < p.d1 < 2575   # записанный интервал 2436–2566 и поля 2 %
    assert _consistent(p) and p.warnings == [] and len(p.tick_labels) >= 5


def test_depth_scale_tvd_md_ao(demo):
    wells, truth, p = demo
    wf = p.wells[1]
    top = truth.picks("Демо-102", "Ю2 кровля")[0].md
    assert float(wf.dmap.d(np.array([top]))[0]) == pytest.approx(2466.0, abs=0.05)   # кровля Ю2 в скважине 102 — 2452 + 14 м погружения
    assert p.md_at("Демо-102", 2466.0) == pytest.approx([top], abs=0.1)
    a = build_panel(wells, truth, scale="ao")
    assert float(a.wells[1].dmap.d(np.array([top]))[0]) == pytest.approx(2466.0 - 103.5, abs=0.05)
    assert a.fmt_depth(2362.46) == "−2362,5" and a.tick_labels[0][1].startswith("−")  # АО: вниз — меньше
    m = build_panel(wells, truth, scale="md")
    assert m.md_at("Демо-103", 4200.0) == [4200.0] and m.fmt_depth(4200.0) == "4200"
    assert 2390 < m.d0 < 2410 and 4400 < m.d1 < 4415                 # по MD наклонные скважины далеко друг от друга


def test_hang_scale_puts_marker_at_zero(demo):
    """Шкала по отбивке: кровля Ю2 на нуле у всех скважин, выше неё — отрицательные высоты."""
    wells, truth, _ = demo
    p = build_panel(wells, truth, scale=DepthScale("hang", marker="Ю2 кровля"))
    for wf in p.wells:
        md = truth.picks(wf.name, "Ю2 кровля")[0].md
        assert float(wf.dmap.d(np.array([md]))[0]) == pytest.approx(0.0, abs=1e-6)
    assert p.d0 < 0 and any(lbl.startswith("−") for _, lbl in p.tick_labels)
    assert p.scale.title == "TVD от кровли «Ю2 кровля», м"


def test_prop_scale_stretches_interval(demo):
    """Пропорциональная шкала: интервал Ю2–подошва Ю1 растянут на 100 м в каждой скважине."""
    wells, truth, _ = demo
    p = build_panel(wells, truth, scale=DepthScale("prop", top="Ю2 кровля", base="Ю1 подошва"))
    for wf in p.wells:
        a = truth.picks(wf.name, "Ю2 кровля")[0].md
        b = truth.picks(wf.name, "Ю1 подошва")[0].md
        d = wf.dmap.d(np.array([a, b]))
        assert d[0] == pytest.approx(0.0) and d[1] == pytest.approx(100.0)
        assert float(wf.dmap.d(np.array([b + 10.0]))[0]) > 100.0            # ниже подошвы — снова 1:1


def test_scales_fall_back_to_tvd_without_picks(demo):
    wells, _, _ = demo
    p = build_panel(wells, Scheme("пустая"), scale=DepthScale("hang", marker="Х"))
    assert all(wf.dmap.scale.kind == "tvd" for wf in p.wells) and len(p.warnings) == 3
    assert "нет отбивки кровли" in p.warnings[0]
    one = Scheme("одна", ["А", "Б"], [Top("Демо-101", "А", 2450.0), Top("Демо-101", "Б", 2440.0)])
    q = build_panel(wells, one, scale=DepthScale("prop", top="А", base="Б"))
    assert all("не ниже кровли" in w for w in q.warnings if w.startswith("Демо-101")) and q.warnings[0].startswith("Демо-101")


def test_order_and_spacing(demo):
    wells, truth, _ = demo
    p = build_panel(wells, spacing="distance")
    gaps = [p.wells[i + 1].u0 - p.wells[i].u1 for i in range(2)]
    assert gaps[0] == pytest.approx(gaps[1]) and p.warnings == []        # скважины через 1500 м вдоль разреза
    q = build_panel(wells, order=["Демо-103", "Демо-101", "Демо-102"], spacing="distance")
    assert [w.name for w in q.wells] == ["Демо-103", "Демо-101", "Демо-102"]
    assert (q.wells[1].u0 - q.wells[0].u1) == pytest.approx(2 * (q.wells[2].u0 - q.wells[1].u1)) and any(
        "не совпадает с направлением разреза" in w for w in q.warnings)
    r = build_panel(wells, order=["Демо-103", "Демо-101", "Демо-102"])
    assert r.wells[0].name == "Демо-103" and r.lines[0].meta["md"][0] > 4000     # кривые переставлены вместе с колонками
    with pytest.raises(ValueError, match="порядок скважин"):
        build_panel(wells, order=["Демо-101"])
    with pytest.raises(ValueError, match="нет скважин"):
        build_panel([])
    with pytest.raises(ValueError, match="неизвестная шкала"):
        build_panel(wells, scale="tvdss")


def test_depth_range_and_variants(demo):
    wells, truth, _ = demo
    p = build_panel(wells, truth, depth_range=(2460, 2500))
    assert p.d0 == 2460 and p.d1 == 2500
    curves = [ln for ln in p.lines if (ln.meta or {}).get("unit")]      # кривые (ствол — без единицы)
    assert curves and all(ln.d.min() >= 2460 - 0.3 and ln.d.max() <= 2500 + 0.3 for ln in curves)   # по точке за край — линия доходит до рамки
    with pytest.raises(ValueError, match="интервал глубины пуст"):
        build_panel(wells, depth_range=(2500, 2500))
    var = Scheme("вариант", ["Ю2 кровля"], [Top("Демо-101", "Ю2 кровля", 2455.0), Top("Демо-102", "Ю2 кровля", 2930.0)])
    q = build_panel(wells, truth, variants=[(var, "")])
    dashed = [ln for ln in q.lines if ln.dash]
    assert len(dashed) == 1 and dashed[0].meta["name"] == "Ю2 кровля" and dashed[0].color != TOP_COLOR
    assert dashed[0].u.tolist() == pytest.approx([p.wells[0].u0, p.wells[0].u1, p.wells[1].u0, p.wells[1].u1])
    assert np.diff(dashed[0].d)[0] == 0 and np.diff(dashed[0].d)[2] == 0        # вариант — так же горизонтален в скважинах
    assert [t.text for t in q.texts].count("Ю2 кровля") == 1              # подпись пласта не дублируется
    assert [t.text for t in q.texts if t.bold] == ["Ю2 кровля", "Ю1 кровля", "Прослой А кровля", "Ю1 подошва"]


def test_top_line_runs_through_wells_in_order(demo):
    """Линия кровли в каждой скважине горизонтальна на глубине отбивки — от левого края колонок до правого, —
    а наклонной бывает только в промежутке между скважинами; без отбивки в средней скважине идёт напрямую."""
    _, truth, p = demo
    a, b, c = p.wells
    ln = next(x for x in p.lines if (x.meta or {}).get("name") == "Ю1 подошва")
    assert ln.u.tolist() == pytest.approx([a.u0, a.u1, b.u0, b.u1, c.u0, c.u1])
    step = np.diff(ln.d)
    assert np.all(step[0::2] == 0) and np.all(step[1::2] > 0)     # внутри скважины горизонтальна; пласты погружаются вдоль разреза
    md = [truth.picks(w.name, "Ю1 подошва")[0].md for w in (a, b, c)]
    assert ln.meta["md"].tolist() == pytest.approx([m for m in md for _ in range(2)])   # наведение знает MD на обоих краях
    skip = build_panel(demo[0], Scheme("без средней", ["Ю1 подошва"], [t for t in truth.tops if t.well != b.name]))
    (ln2,) = [x for x in skip.lines if (x.meta or {}).get("name") == "Ю1 подошва"]
    assert ln2.u.tolist() == pytest.approx([a.u0, a.u1, c.u0, c.u1]) and ln2.d.tolist() == pytest.approx(
        [ln.d[0], ln.d[0], ln.d[4], ln.d[4]])
    label = next(t for t in p.texts if t.text == "Ю1 подошва")
    assert label.anchor == "left" and label.color == TOP_COLOR and label.bold and label.lift and label.halo
    assert label.u == pytest.approx(p.wells[0].u_traj[1] + 0.05)        # за колонками глубины и ствола — их не задевает
    assert all(t.halo for t in p.texts if not t.bold)                # глубины — с подложкой: линии кровель их не перечёркивают


def test_pick_from_selection(demo):
    """Клик даёт (скважина, MD): маркер слоя отбивки несёт готовый MD в customdata, без него MD берётся по глубине
    точки; рамка — медиану; пустой ряд (вне каротажа), чужие точки и отсутствие события — ничего."""
    wells, truth, p = demo
    wf = p.wells[1]
    md = truth.picks("Демо-102", "Ю1 кровля")[0].md
    y = float(wf.dmap.d(np.array([md]))[0])
    x = sum(wf.u_depth) / 2
    tagged = {"selection": {"points": [{"x": x, "y": y + 0.9, "customdata": [md]}]}}
    assert pick_from_selection(tagged, p) == ("Демо-102", round(md, 1))       # берётся MD из customdata, не глубина точки
    as_sent = {"selection": {"points": [{"x": x, "y": y + 0.9, "curve_number": 3, "point_index": 12, "customdata": {"0": md}}]}}
    assert pick_from_selection(as_sent, p) == ("Демо-102", round(md, 1))      # Streamlit присылает элемент массива объектом «номер: значение»
    assert pick_from_selection({"selection": {"points": [{"x": x, "y": y, "customdata": md}]}}, p) == ("Демо-102", round(md, 1))
    box = {"selection": {"points": [{"x": x, "y": y - 3}, {"x": x, "y": y}, {"x": x, "y": y + 5}]}}   # медиана — точный клик
    assert pick_from_selection(box, p) == ("Демо-102", round(md, 1))
    blank = {"selection": {"points": [{"x": x, "y": p.d0 + 0.5, "customdata": [0.0, 1]}, {"x": x + 0.1, "y": p.d0 + 0.5}]}}
    assert pick_from_selection(blank, p) is None                              # ряд вне записанного интервала каротажа
    assert pick_from_selection({"selection": {"points": [{"x": x, "y": y + 0.9, "customdata": None}]}}, p) != (
        "Демо-102", round(md, 1))                                             # а без номинала — сама точка
    assert pick_from_selection({"selection": {"points": []}}, p) is None
    assert pick_from_selection({"selection": {"points": [{"x": p.width + 5, "y": y}]}}, p) is None
    assert pick_from_selection(None, p) is None and p.well_at(p.width + 1) is None


def test_md_in_logged_matches_scalar_rule(demo, make_las, make_dev):
    """Обратный поиск сразу для массива уровней (так считает слой отбивки) даёт тот же MD, что поиск по одному уровню, —
    на стволах, которые только уходят вниз, и на стволе с подъёмом; вне ствола — NaN."""
    _, _, p = demo
    for wf in p.wells:
        lo, hi = wf.dmap.well.logged
        levels = wf.dmap.d(np.linspace(lo, hi, 600))                          # глубины шкалы по записанному интервалу каротажа
        one = np.array([_first_in_logged(wf.dmap.md_at(float(v)), (lo, hi)) for v in levels])
        assert np.allclose(wf.dmap.md_in_logged(levels), one, atol=1e-6)
        assert np.allclose(wf.dmap.d(wf.dmap.md_in_logged(levels)), levels, atol=0.01)     # туда-обратно без сдвига
    md = np.arange(0.0, 2000.1, 10.0)
    incl = np.linspace(0.0, 110.0, len(md))                                   # ствол забирает вверх: уровень TVD проходится дважды
    las = make_las(strt=400.0, step=0.2, curves=(("ГК", "GAPI", np.linspace(120.0, 40.0, 7001)),))    # запись 400–1800 м
    w = Well.from_las(read_las(las), read_dev(make_dev(md=md, incl=incl)))
    dm = build_panel([w], scale="tvd").wells[0].dmap
    assert not np.all(np.diff(dm._inverse()[1]) >= 0) and dm.well.logged == (400.0, 1800.0)
    levels = np.linspace(float(dm.d(np.array([400.0]))[0]), float(dm.d(np.array([1800.0]))[0]), 500)
    one = np.array([_first_in_logged(dm.md_at(float(v)), dm.well.logged) for v in levels])
    many = dm.md_in_logged(levels)
    assert np.allclose(many, one, atol=1e-6) and np.all((many >= 400.0) & (many <= 1800.0))
    outside = np.array([levels[0] - 50.0, levels[-1] + 50.0])                 # ствол проходит, каротаж — нет
    near = dm.md_in_logged(outside)
    assert np.allclose(near, [_first_in_logged(dm.md_at(float(v)), dm.well.logged) for v in outside], atol=1e-6, equal_nan=True)
    assert 340.0 < near[0] < 400.0                                           # ближайшее к границе записи
    assert np.isnan(dm.md_in_logged(np.array([levels[0] - 500.0, levels[-1] + 500.0]))).all()   # вне ствола


def test_curve_lines_split_at_gaps_and_stay_in_track():
    """Разрыв записи делит кривую на две линии; значения за пределами шкалы обрезаются краем дорожки."""
    md = np.arange(0.0, 10.0, 0.1)
    v = np.full(len(md), 50.0)
    v[40:50] = np.nan
    v[60:65] = 500.0                                                      # далеко за шкалой 0–150
    w = Well(name="X", depth=md, curves={"GR": v}, roles={"gr": "GR"})
    p = build_panel([w], tracks=[DEFAULT_TRACKS["gr"]])
    gr = [ln for ln in p.lines if (ln.meta or {}).get("unit") == "API"]
    frame = p.tracks[0]
    assert len(gr) == 2 and gr[0].d[-1] >= 3.9 and gr[1].d[0] <= 5.1
    assert all(ln.u.min() >= frame.u0 - 1e-12 and ln.u.max() <= frame.u1 + 1e-12 for ln in gr)
    assert gr[1].u.max() == pytest.approx(frame.u1)
    assert len(p.areas) == 2 and [t.role for t in p.tracks] == ["gr"]     # ствола нет — скважина без инклинометрии


def test_cutoff_band_and_custom_tracks():
    md = np.arange(0.0, 20.0, 0.1)
    v = np.where((md > 5) & (md < 10), 40.0, 120.0)
    const = np.full(len(md), 2.4)
    w = Well(name="X", depth=md, curves={"GR": v, "RHOB": const}, roles={"gr": "GR", "rhob": "RHOB"})
    p = build_panel([w], tracks=default_tracks(["gr"], gr_cut=60.0))
    band = [a for a in p.areas if a.color == "#ffe08a"]
    assert len(band) == 1 and band[0].d.min() == pytest.approx(5.1) and band[0].d.max() == pytest.approx(9.9)
    assert [t.role for t in build_panel([w], tracks=default_tracks(["gr", "rhob"])).tracks] == ["gr", "rhob"]
    assert [t.role for t in build_panel([w], tracks=default_tracks(["gr", "nphi", "rhob"])).tracks] == ["gr"]   # нет кривой — нет дорожки
    full = Well(name="Y", depth=md, curves={"GR": v, "NPHI": const, "RHOB": const}, roles={"gr": "GR", "nphi": "NPHI", "rhob": "RHOB"})
    p = build_panel([full], tracks=default_tracks(["gr", "nphi", "rhob"]))
    assert [t.role for t in p.tracks] == ["gr", "nphi"] and p.tracks[1].legend == ("nphi", "rhob")   # ПЛ поверх НК
    gr, nk = p.tracks
    assert [(round(t.u, 3), t.text, t.anchor) for t in p.footers] == [   # крайние подписи — внутрь своей дорожки
        (round(gr.u0 + FOOT_PAD, 3), "0", "left"), (round((gr.u0 + gr.u1) / 2, 3), "75", "center"),
        (round(gr.u1 - FOOT_PAD, 3), "150", "right"), (round(nk.u1 - FOOT_PAD, 3), "−0,15", "right"),
        (round((nk.u0 + nk.u1) / 2, 3), "0,15", "center"), (round(nk.u0 + FOOT_PAD, 3), "0,45", "left")]
    assert {ln.meta["curve"] for ln in p.lines if (ln.meta or {}).get("curve")} == {"GR", "NPHI", "RHOB"}
    assert build_panel([w], show_traj=True).tracks[0].role == "traj"   # без наклонных ствол рисуют только по просьбе


def test_fit_limits_and_ticks():
    rng = np.random.default_rng(0)
    gr = DEFAULT_TRACKS["gr"]
    assert fit_limits(gr, rng.uniform(0, 400, 5000)).limits[1] >= 390
    assert fit_limits(gr, rng.uniform(0, 120, 5000)).limits == (0, 150)
    assert fit_limits(gr, rng.uniform(0, 5000, 5000)).limits == (0, 150)       # дальше трёх стандартных шкал — не тянемся
    assert fit_limits(DEFAULT_TRACKS["nphi"], rng.uniform(0.05, 0.7, 5000)).limits == (0.45, -0.15)   # НК/ПЛ — фиксированная шкала
    assert fit_limits(DEFAULT_TRACKS["res"], rng.uniform(0.5, 5000, 5000)).limits[1] == 10000
    assert fit_limits(gr, np.array([np.nan, 1.0])).limits == (0, 150)
    assert [t for _, t in track_ticks(DEFAULT_TRACKS["nphi"])] == ["−0,15", "0,15", "0,45"]   # значения по возрастанию, на дорожке НК правый край — левее
    assert track_ticks(DEFAULT_TRACKS["res"]) == [(1.0, "1"), (10.0, "10"), (100.0, "100"), (1000.0, "1000")]   # логарифмическая — декады


def test_helpers():
    assert [nice_step(x) for x in (270, 37, 1000, 12.5)] == [25, 5, 100, 2]
    assert _runs([0, 1, 1, 0, 1, 0, 0]) == [slice(1, 3), slice(4, 5)] and _runs([]) == []
    assert _crossings(np.array([0.0, 1.0, 2.0, 3.0]), np.array([0.0, 2.0, 0.0, 2.0]), 1.0).tolist() == pytest.approx([0.5, 1.5, 2.5])
    assert _crossings(np.array([0.0, 1.0, 2.0]), np.array([1.0, 1.0, 2.0]), 1.0).tolist() == [0.0, 1.0]


def test_build_panel_without_curve_tracks(demo):
    """Дорожки можно убрать все: останутся глубина, ствол и кровли; пустой список — не «по умолчанию»."""
    wells, truth, _ = demo
    p = build_panel(wells, truth, tracks=[])
    assert [t.role for t in p.tracks] == ["traj"] * 3 and _consistent(p)
    assert len(p.lines) == 3 + 4 and p.width == pytest.approx(3 * 1.7 + 2 * 0.6)


def test_missing_plot_library_message(demo, monkeypatch):
    """Без plotly и matplotlib ядро работает, а отрисовщики объясняют, что поставить."""
    import sys

    import retools.correlation.render_mpl as mpl
    import retools.correlation.render_plotly as ply
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    monkeypatch.setitem(sys.modules, "plotly.graph_objects", None)
    with pytest.raises(ImportError, match="retools\\[plot\\]"):
        ply.figure(demo[2])
    with pytest.raises(ImportError, match="retools\\[plot\\]"):
        mpl.image_bytes(demo[2])
