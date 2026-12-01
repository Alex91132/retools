# -*- coding: utf-8 -*-
"""Знак абсолютных отметок (АО): выгрузка с положительной глубиной и с отрицательной TVDSS —
один и тот же пласт, результат должен совпадать.

До исправления во всех сравнениях с контактами и барьером предполагалась положительная
глубина (s.bottom_tvd > 0, 0 < mid < owc): при TVDSS молча отключались подошвенная вода,
газ шапки и отступы от контактов.

Зеркало — смена знака отметки (АО = −глубина), без сдвига datum: сдвиг переворачивает
геометрию (в TVDSS вниз — меньше) и получилась бы другая скважина.
"""
from dataclasses import replace

import pytest

from retools import dynamics as dyn
from retools.completion import forbidden_mask, plan
from retools.forecast import forecast
from retools.rigis import Slice, ao_sign, compute, contact_warnings
from retools.rigis_io import load_project
from retools.resources import data_dir

FIX = data_dir()
OWC, GOC = 1625.0, 1570.0           # глубина; TVDSS — те же отметки с обратным знаком
KW = dict(months=60, vrr=0.8, k_oper=0.95, q_min=5.0)


def tvdss(case):
    """Та же скважина с отметками TVDSS (АО с обратным знаком)."""
    return replace(case, slices=[replace(s, top_tvd=-s.top_tvd, bottom_tvd=-s.bottom_tvd) for s in case.slices])


@pytest.fixture(scope="module")
def pair():
    """Скважина 4210H: глубина (1580–1610 м) и TVDSS (−1610…−1580 м); объект."""
    case, obj, pal = load_project(FIX / "rigis_4210H_project.json")
    return case, tvdss(case), obj, pal


def _vertical(f):
    return sum(1 for d in f.slice_info.values() if d.get("vertical"))


def test_ao_sign_and_axis():
    assert ao_sign([Slice("w", "p", 0, 1, 1500.0, 1500.5)]) == 1
    assert ao_sign([Slice("w", "p", 0, 1, -1500.0, -1500.5)]) == -1
    assert ao_sign([Slice("w", "p", 0, 1)]) == 1 and ao_sign([]) == 1          # без АО — как раньше


def test_bottom_water_and_gas_cap_do_not_depend_on_depth_sign(pair):
    case, neg, obj, pal = pair
    comp = plan(case, obj, pal, max_wc=5)
    comp_n = plan(neg, obj, pal, max_wc=5)
    a = forecast(case, obj, pal, comp, comp.l_total, displacement="bl", owc_tvd=OWC, goc_tvd=GOC, **KW)
    b = forecast(neg, obj, pal, comp_n, comp_n.l_total, displacement="bl", owc_tvd=-OWC, goc_tvd=-GOC, **KW)
    assert _vertical(a) > 100
    assert _vertical(b) == _vertical(a)
    assert {k: v["d_owc"] for k, v in b.slice_info.items()} == pytest.approx(
        {k: v["d_owc"] for k, v in a.slice_info.items()}, rel=1e-12, abs=1e-9)
    assert {k: v["d_goc"] for k, v in b.slice_info.items()} == pytest.approx(
        {k: v["d_goc"] for k, v in a.slice_info.items()}, rel=1e-12, abs=1e-9, nan_ok=True)
    assert [m.water_cut for m in b.months] == pytest.approx([m.water_cut for m in a.months], rel=1e-9)
    assert b.cum_oil == pytest.approx(a.cum_oil, rel=1e-9)
    assert b.cum_water == pytest.approx(a.cum_water, rel=1e-9)
    assert {k: v["bt_w"] for k, v in b.slice_info.items()} == {k: v["bt_w"] for k, v in a.slice_info.items()}


def test_tvdss_bottom_water_changes_result_vs_disabled(pair):
    """При TVDSS конус был выключен — обводнённость как без ВНК; теперь — как при глубине."""
    case, neg, obj, pal = pair
    comp = plan(case, obj, pal, max_wc=5)
    on = forecast(neg, obj, pal, comp, comp.l_total, displacement="bl", owc_tvd=-OWC, **KW)
    off = forecast(neg, obj, pal, comp, comp.l_total, displacement="bl", **KW)
    assert _vertical(off) == 0 and _vertical(on) > 100
    assert on.months[-1].water_cut < off.months[-1].water_cut and on.cum_water < off.cum_water


def test_barrier_between_well_and_owc_in_both_conventions(pair):
    case, neg, obj, pal = pair
    comp = plan(case, obj, pal, max_wc=5)
    a = forecast(case, obj, pal, comp, comp.l_total, displacement="bl", owc_tvd=OWC, bottom_share=1.0,
                 barrier=dict(top_tvd=1610.5, thickness=1.0, perm=0.0), **KW)
    b = forecast(neg, obj, pal, comp, comp.l_total, displacement="bl", owc_tvd=-OWC, bottom_share=1.0,
                 barrier=dict(top_tvd=-1610.5, thickness=1.0, perm=0.0), **KW)
    n_bar = lambda f: sum(1 for d in f.slice_info.values() if d.get("barrier"))   # noqa: E731
    assert n_bar(a) > 0 and n_bar(b) == n_bar(a)
    assert b.cum_oil == pytest.approx(a.cum_oil, rel=1e-9)


def test_contact_offsets_in_both_conventions(pair):
    case, neg, obj, pal = pair
    m_pos = forbidden_mask(case.slices, 0.0, GOC, 20.0, OWC, 20.0)
    m_neg = forbidden_mask(neg.slices, 0.0, -GOC, 20.0, -OWC, 20.0)
    assert m_neg == m_pos and sum(1 for x in m_pos if x) > 100
    assert set(m_pos) == {"", "отступ от ГНК", "отступ от ВНК"}
    a = plan(case, obj, pal, max_wc=20, goc_tvd=GOC, owc_tvd=OWC, owc_offset=20.0)
    b = plan(neg, obj, pal, max_wc=20, goc_tvd=-GOC, owc_tvd=-OWC, owc_offset=20.0)
    assert [(f.top, f.bottom) for f in b.filters] == [(f.top, f.bottom) for f in a.filters]
    assert b.q_oil == pytest.approx(a.q_oil, rel=1e-12)


def test_vertical_well_thickness_by_tvd_in_both_conventions(pair):
    case, neg, obj, pal = pair
    a = compute(replace(case, well_type="vertical"), obj, pal)
    b = compute(replace(neg, well_type="vertical"), obj, pal)
    assert [r.q_oil for r in b] == pytest.approx([r.q_oil for r in a], rel=1e-12)


def test_vertical_well_deviated_layer_uses_tvd_not_md(pair):
    """Наклонный слой: мощность по вертикали 8,7 м при мощности по стволу 10 м — в обоих соглашениях."""
    case, neg, obj, pal = pair
    s0 = next(s for s, r in zip(case.slices, compute(case, obj, pal)) if r.used)    # работающий срез (ниже ПГМЦ)
    mk = lambda sign, tvd_h: replace(case, well_type="vertical", slices=[   # noqa: E731
        Slice("w", "p", s0.top, s0.top + 10.0, sign * 1500.0, sign * (1500.0 + tvd_h), h=10.0, phit=0.2,
              phi=0.2, perm=100.0, sw=0.3, so=0.7, collector="К")])
    q_pos, q_neg, q_md = (compute(mk(s, h), obj, pal)[0].q_oil for s, h in ((1, 8.7), (-1, 8.7), (1, 10.0)))
    assert q_pos > 0
    assert q_neg == pytest.approx(q_pos, rel=1e-12)
    assert q_pos < q_md * 0.95                                     # до исправления TVDSS давала мощность по стволу


def test_crossflow_path_is_mirror_symmetric(pair):
    case, neg, obj, pal = pair
    comp = plan(case, obj, pal, max_wc=5)
    ra = compute(case, obj, pal, l_total=comp.l_total)
    rb = compute(neg, obj, pal, l_total=comp.l_total)
    om = [False] * len(case.slices)
    for k, r in enumerate(ra):
        om[k] = r.used
    assert dyn.crossflow_eps(neg.slices, rb, om, 0.1) == pytest.approx(
        dyn.crossflow_eps(case.slices, ra, om, 0.1), rel=1e-12)
    tvd = [1500.0, 1501.0, 1502.5, 1502.0, 1502.3, 1503.0, 1502.6, 1502.2]       # вниз, вверх, вниз… по стволу
    mk = lambda sign: [replace(case.slices[i], top_tvd=sign * tvd[i], bottom_tvd=sign * tvd[i + 1])   # noqa: E731
                       for i in range(7)]
    res = [replace(r, used=True, pi=1.0, h_eff=10.0, r_contour=300.0, mu=2.0, b=1.1) for r in comp.slices[:7]]
    open_mask = [False, False, False, True, False, False, False]
    assert dyn.crossflow_eps(mk(-1), res, open_mask, 0.1) == pytest.approx(
        dyn.crossflow_eps(mk(1), res, open_mask, 0.1), rel=1e-12)


def test_contact_warnings():
    pos = [Slice("w", "p", 0, 1, 1500.0, 1500.5)]
    neg = [Slice("w", "p", 0, 1, -1500.0, -1500.5)]
    none = [Slice("w", "p", 0, 1)]
    assert contact_warnings(pos, None, None) == []
    assert contact_warnings(pos, 1450.0, 1600.0) == [] and contact_warnings(neg, -1450.0, -1600.0) == []
    bad = contact_warnings(neg, None, 1600.0)
    assert len(bad) == 1 and "знак" in bad[0] and "TVDSS" in bad[0]           # неверный знак — одно замечание
    assert len(contact_warnings(neg, 1450.0, -1600.0)) == 1                    # один контакт верный, другой нет
    assert len(contact_warnings(neg, -1700.0, -1600.0)) == 1                   # верный знак, но ГНК ниже ствола
    assert len(contact_warnings(pos, None, -1600.0)) == 1
    assert len(contact_warnings(pos, 1550.0, 1600.0)) == 1                    # ГНК ниже ствола
    assert "выше кровли" in contact_warnings(pos, None, 1400.0)[0]            # ВНК выше ствола
    assert "нет абс. отметок" in contact_warnings(none, None, 1600.0)[0]

def test_mixed_sign_keeps_positive_convention_and_warns():
    """Одна «битая» строка не переворачивает соглашение; о смешанных знаках предупреждаем."""
    from retools.rigis import ao_sign, depth_sign_warnings
    from retools.resources import data_path
    from retools.rigis_io import load_project
    import dataclasses

    case, _obj, _pal = load_project(data_path("rigis_4210H_project.json"))
    slices = list(case.slices)
    slices[5] = dataclasses.replace(slices[5], top_tvd=-slices[5].top_tvd,
                                    bottom_tvd=-slices[5].bottom_tvd)
    assert ao_sign(slices) == 1                     # по большинству — глубина положительная
    messages = depth_sign_warnings(slices)
    assert len(messages) == 1
    assert "Смешанные знаки" in messages[0]
    assert "положительных" in messages[0] and "отрицательных" in messages[0]


def test_clean_data_has_no_sign_warnings():
    from retools.rigis import depth_sign_warnings
    from retools.resources import data_path
    from retools.rigis_io import load_project
    import dataclasses

    case, _obj, _pal = load_project(data_path("rigis_4210H_project.json"))
    assert depth_sign_warnings(case.slices) == []
    neg = [dataclasses.replace(s, top_tvd=-s.top_tvd, bottom_tvd=-s.bottom_tvd) for s in case.slices]
    assert depth_sign_warnings(neg) == []


def test_mixed_sign_does_not_break_plan():
    """Смешанные знаки: расчёт не падает, отбрасывается только «битая» строка."""
    from retools.completion import forbidden_mask
    from retools.completion import plan
    from retools.resources import data_path
    from retools.rigis_io import load_project
    import dataclasses

    case, obj, pal = load_project(data_path("rigis_4210H_project.json"))
    clean = sum(1 for r in forbidden_mask(case.slices, 0.0, None, 0.0, 1625.0, 20.0) if r)
    slices = list(case.slices)
    slices[5] = dataclasses.replace(slices[5], top_tvd=-slices[5].top_tvd,
                                    bottom_tvd=-slices[5].bottom_tvd)
    mixed = sum(1 for r in forbidden_mask(slices, 0.0, None, 0.0, 1625.0, 20.0) if r)
    # «битый» срез с другим знаком выпадает из расчёта так же, как запрещённый; но
    # пользователь уже предупреждён (иначе это было бы молчаливое искажение)
    assert mixed == clean
    w = plan(dataclasses.replace(case, slices=slices), obj, pal, max_wc=5.0, owc_tvd=1625.0,
             owc_offset=20.0)
    assert w.q_oil >= 0.0
