# -*- coding: utf-8 -*-
"""Сверки с реальными файлами: кароттаж LAS 2.0 из «Горизонт+» и инклинометрия — экспорт Petrel .dev.

Файлы — производственные данные, в репозиторий не входят. Папка задаётся переменной окружения
RETOOLS_CORR_DIR (как RETOOLS_BOOK в test_gtm_io.py); без неё тесты пропускаются — в CI их нет.
Координаты устьев в тест не выносятся: сверяются счётные результаты, а не положение скважин.
"""
import os
from pathlib import Path

import numpy as np
import pytest

from retools.correlation import build_panel, load_wells
from retools.correlation.io import read_dev, read_las
from retools.correlation.trajectory import Trajectory, min_curvature

DATA = os.environ.get("RETOOLS_CORR_DIR", "")
pytestmark = pytest.mark.skipif(not os.path.isdir(DATA), reason="файлы кароттажа и инклинометрии недоступны")

SURVEY = {                         # по инклинометрии: точки, забой, альтитуда, отходление, наклон и интенсивность
    "Опорная1": dict(n=290, td=2889.0, kb=105.54, tvd=2606.78, depart=960.06, incl=(39.70, 2220.0), dls=(7.13, 2720.0),
                     md2500=2781.418),
    "Опорная2": dict(n=454, td=4529.0, kb=112.60, tvd=2658.78, depart=3405.25, incl=(71.80, 3540.0), dls=(5.29, 4290.0),
                     md2500=4329.031),
}
LOGGED = {                         # записанный интервал кароттажа: MD (верх, низ) и TVD на его границах
    "Опорная1": (2644.0, 2855.0, 2370.52, 2572.97),
    "Опорная2": (4299.0, 4507.0, 2479.07, 2640.52),
}
CURVES = {"ГК (GAPI)", "ИКФ16В_Ш (ОММ)", "ВК_НКТ_ПЕСЧ (ДЕ)", "ПЛ_ГГ (ГСМ3)"}


def _files(ext):
    return sorted(str(p) for p in Path(DATA).glob(f"*{ext}"))


def _trajectories():
    return {t.name: t for t in (Trajectory.from_survey(read_dev(p)) for p in _files(".dev"))}


def test_survey_matches_minimum_curvature():
    """TVD файла — метод минимума кривизны (расхождение меньше сантиметра); азимуты в файле магнитные:
    поворотом на склонение из шапки они приводятся к координатам X/Y (расхождение меньше полуметра)."""
    trajs = _trajectories()
    assert set(trajs) == set(SURVEY)
    for name, e in SURVEY.items():
        t = trajs[name]
        assert len(t.md) == e["n"] and t.td == e["td"] and t.kb == pytest.approx(e["kb"])
        assert float(t.tvd[-1]) == pytest.approx(e["tvd"], abs=0.01)
        assert float(t.departure(np.array([t.td]))[0]) == pytest.approx(e["depart"], abs=0.5)
        dn, de, dtv = min_curvature(t.md, t.incl, t.azim)
        assert np.abs(dtv - (t.tvd - t.tvd[0])).max() < 0.01
        assert np.hypot(dn - (t.y - t.y[0]), de - (t.x - t.x[0])).max() < 0.5
        i = int(np.argmax(t.incl))
        assert float(t.incl[i]) == pytest.approx(e["incl"][0], abs=0.01) and float(t.md[i]) == e["incl"][1]
        dl = t.dls()
        j = int(np.argmax(dl))
        assert float(dl[j]) == pytest.approx(e["dls"][0], abs=0.01) and float(t.md[j]) == e["dls"][1]
        assert np.round(t.md_at_tvd(2500.0), 3).tolist() == pytest.approx([e["md2500"]], abs=0.001)
        assert np.all((np.diff(t.md) > 0) & (np.diff(t.md) <= 10.0 + 1e-9))   # точки через 10 м, последняя — забой


def test_survey_notes_and_remarks():
    """Заметки-пояснения (магнитные азимуты, столбец DLS файла — угол между точками) и по одному замечанию
    об интенсивности искривления выше 3°/30 м; прочих замечаний нет."""
    for name, t in _trajectories().items():
        notes = list(t.notes)
        assert any("магнитное склонение" in n for n in notes) and any("столбец DLS файла" in n for n in notes)
        remarks = [m for m in t.check() if m not in notes]
        assert len(remarks) == 1 and f"до {SURVEY[name]['dls'][0]:.1f}°/30 м" in remarks[0]
        assert not [m for m in t.check(dls_max=10.0) if m not in notes]


def test_las_curves_and_nulls():
    """Четыре кривые с шагом 0,2 м; во второй скважине 22 км записи, из них записан только нижний интервал,
    у ГК внутри него ещё один пропуск (4310,6–4314,8 м)."""
    las = {l.well: l for l in (read_las(p) for p in _files(".las"))}
    assert set(las) == set(LOGGED)
    for name, l in las.items():
        assert set(l.curves) == CURVES and np.allclose(np.diff(l.depth), 0.2) and l.null == pytest.approx(-999.25)
        assert l.notes == []
    first = las["Опорная1"]
    assert len(first.depth) == 1056 and first.depth[0] == LOGGED["Опорная1"][0] and first.depth[-1] == LOGGED["Опорная1"][1]
    assert not any(np.isnan(v).any() for v in first.curves.values())
    second = las["Опорная2"]
    assert len(second.depth) == 22592 and second.depth[0] == 0.0 and second.depth[-1] == pytest.approx(4518.2)
    nulls = {k: int(np.isnan(v).sum()) for k, v in second.curves.items()}
    assert nulls["ГК (GAPI)"] == 21573 and set(nulls.values()) == {21573, 21551}
    gr = second.curves["ГК (GAPI)"]
    gap = second.depth[~np.isfinite(gr) & (second.depth > 4299) & (second.depth < 4507)]
    assert len(gap) == 22 and gap[0] == pytest.approx(4310.6) and gap[-1] == pytest.approx(4314.8)


def test_wells_pair_survey_and_tvd_at_logging_edges():
    """Пары «кароттаж — инклинометрия» подобраны по имени; TVD на границах записи совпадает с ручной сверкой;
    АО = TVD − KB (вниз — меньше)."""
    wells, warn = load_wells(_files(".las") + _files(".dev"))
    assert warn == [] and {w.name for w in wells} == set(LOGGED)
    for w in wells:
        lo, hi, tvd_lo, tvd_hi = LOGGED[w.name]
        assert w.logged == pytest.approx((lo, hi))
        assert w.roles == {"gr": "ГК (GAPI)", "res": "ИКФ16В_Ш (ОММ)", "nphi": "ВК_НКТ_ПЕСЧ (ДЕ)", "rhob": "ПЛ_ГГ (ГСМ3)"}
        tvd = w.tvd(np.array([lo, hi]))
        assert tvd[0] == pytest.approx(tvd_lo, abs=0.01) and tvd[1] == pytest.approx(tvd_hi, abs=0.01)
        z = w.z(np.array([lo, hi]))                                         # АО = KB − TVD: вниз — меньше
        assert z[0] == pytest.approx(w.kb - tvd_lo, abs=0.01) and z[1] < z[0]
        assert w.notes == []


def test_panel_on_real_wells():
    """Схема по TVD: интервал по записанным точкам обеих скважин с полями 2 %; шкалы кривых подогнаны под данные;
    ГК второй скважины разорван на пропуске."""
    wells, _ = load_wells(_files(".las") + _files(".dev"))
    panel = build_panel(wells)
    assert (round(panel.d0, 2), round(panel.d1, 2)) == (2365.12, 2645.92) and panel.width == pytest.approx(10.0)
    assert [t.spec.limits for t in panel.tracks if t.spec] == [(0, 360.0), (0.2, 2000), (0.45, -0.15)] * 2
    assert panel.warnings == [] and len(panel.tick_labels) == 11 and panel.tick_labels[0] == (2375.0, "2375")
    gr2 = [ln for ln in panel.lines if (ln.meta or {}).get("curve") == "ГК (GAPI)" and np.max(ln.meta["md"]) > 4000]
    assert len(gr2) == 2 and sorted(len(ln.meta["md"]) for ln in gr2) == [58, 961]      # 22 пропущенных значений делят кривую
    assert all(len(x.u) == len(x.d) for x in panel.lines + panel.areas)
    ao = build_panel(wells, scale="ao")
    assert ao.tick_labels[0] == (2275.0, "−2275") and ao.fmt_depth(float(ao.wells[0].dmap.d(np.array([2644.0]))[0])) == "−2265"
