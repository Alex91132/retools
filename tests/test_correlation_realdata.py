# -*- coding: utf-8 -*-
"""Сверки с реальными файлами: каротаж LAS 2.0 из «Горизонт+» и инклинометрия — экспорт Petrel .dev.

Файлы — производственные данные, в репозиторий не входят. Папка задаётся переменной окружения
RETOOLS_CORR_DIR (как RETOOLS_BOOK в test_gtm_io.py); без неё тесты пропускаются — в CI их нет.
Координаты устьев в тест не выносятся: сверяются счётные результаты, а не положение скважин.
"""
import io
import os
from pathlib import Path

import numpy as np
import openpyxl
import pytest

from retools.correlation import (PetroParams, Scheme, Top, build_panel, compare_rows, correlation_xlsx, layer_rows,
                                 load_wells, missing_curves, petro_curves, petro_rows, rigis_rows, rigis_xlsx, run_matching)
from retools.correlation.io import read_dev, read_las
from retools.correlation.panel import LITHO_COLORS, LITHO_TRACK, default_tracks
from retools.correlation.trajectory import Trajectory, min_curvature
from retools.rigis_io import read_rigis_table

DATA = os.environ.get("RETOOLS_CORR_DIR", "")
pytestmark = pytest.mark.skipif(not os.path.isdir(DATA), reason="файлы каротажа и инклинометрии недоступны")

SURVEY = {                         # по инклинометрии: точки, забой, альтитуда, отходление, наклон и интенсивность
    "Опорная1": dict(n=290, td=2889.0, kb=105.54, tvd=2606.78, depart=960.06, incl=(39.70, 2220.0), dls=(7.13, 2720.0),
                     md2500=2781.418),
    "Опорная2": dict(n=454, td=4529.0, kb=112.60, tvd=2658.78, depart=3405.25, incl=(71.80, 3540.0), dls=(5.29, 4290.0),
                     md2500=4329.031),
}
LOGGED = {                         # записанный интервал каротажа: MD (верх, низ) и TVD на его границах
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
    """Пары «каротаж — инклинометрия» подобраны по имени; TVD на границах записи совпадает с ручной сверкой;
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


def test_real_wells_match_by_gr_and_tvd():
    """По ГК и TVD скважины сопоставляются: сдвиг 29,8 м, корреляция 0,244 → 0,933 → 0,971 при деформации до 2,6 м.
    По MD единого сдвига нет (вторая скважина наклонная): подошва переносится на 18 м иначе — поэтому
    шкала сопоставления по умолчанию TVD. Отметки здесь условные, внутри записанного интервала."""
    (src, tgt), _ = load_wells(_files(".las") + _files(".dev"))
    scheme = Scheme("основная", ["Ю1 кровля", "Ю1 подошва"],
                    [Top(src.name, "Ю1 кровля", 2740.0), Top(src.name, "Ю1 подошва", 2800.0)])
    m = run_matching(src, tgt, scheme, "gr", "tvd", None, 50.0, 10.0)
    mt = m.match
    assert mt.shift == pytest.approx(29.8, abs=0.3) and mt.notes == [] and mt.step == pytest.approx(0.2)
    assert mt.corr_before == pytest.approx(0.244, abs=0.01) and mt.corr_shift == pytest.approx(0.933, abs=0.01)
    assert mt.corr_warp == pytest.approx(0.971, abs=0.01) and mt.warp == pytest.approx(2.6, abs=0.3)
    assert (mt.lo, mt.hi) == pytest.approx((2449.3, 2572.9), abs=0.3) and len(mt.depth) == 619
    assert [t.marker for t in m.transfers] == ["Ю1 кровля", "Ю1 подошва"] and all(t.note == "" for t in m.transfers)
    top, bottom = (t.top.md for t in m.transfers)
    assert top == pytest.approx(4313.8, abs=1.0) and bottom == pytest.approx(4393.6, abs=2.5)
    assert tgt.logged[0] < top < bottom < tgt.logged[1]
    assert [float(tgt.tvd(np.array([md]))[0]) for md in (top, bottom)] == pytest.approx([2489.2, 2548.2], abs=1.5)  # кровля источника + сдвиг ± деформация
    assert m.transfers[0].quality > 0.9                                                   # у подошвы качество ниже (0,32) — видно в таблице
    with pytest.raises(ValueError, match="слишком мало для сопоставления"):                # по MD в пределах ±50 м общих точек нет
        run_matching(src, tgt, scheme, "gr", "md", None, 50.0, 10.0)
    by_md = run_matching(src, tgt, scheme, "gr", "md", None, 2000.0, 10.0)
    assert abs(by_md.transfers[1].top.md - bottom) > 10.0 and by_md.match.corr_warp < mt.corr_warp
    dense = run_matching(src, tgt, scheme, "rhob", "tvd", None, 50.0, 10.0)                 # плотность не сопоставляется
    assert dense.match.corr_shift < 0.5 and dense.match.notes[0].startswith("после сопоставления кривые похожи слабо (r = 0.72)")
    assert any(n.startswith("записи каротажа пересекаются лишь на 60 м из 162 м") for n in dense.match.notes)
    neutron = run_matching(src, tgt, scheme, "nphi", "tvd", None, 50.0, 10.0)                # нейтронный: максимум на краю записи
    assert neutron.match.shift == pytest.approx(-32.6, abs=0.6)                             # при сдвиге по ГК (+29,8 м) r = 0,48, тут 0,59
    assert any(n.startswith("записи каротажа пересекаются лишь на 61 м из 162 м") for n in neutron.match.notes)
    assert [t.marker for t in neutron.transfers] == ["Ю1 кровля", "Ю1 подошва"] and neutron.transfers[0].top is None


def test_real_wells_layers_and_workbook():
    """Пласты и книга Excel на реальных скважинах с условными отметками: мощности по стволу и по вертикали
    расходятся у наклонной скважины, а в книге те же числа, что в таблице."""
    wells, _ = load_wells(_files(".las") + _files(".dev"))
    src, tgt = wells
    scheme = Scheme("основная", ["Ю1 кровля", "Ю1 подошва"],
                    [Top(src.name, "Ю1 кровля", 2740.0), Top(src.name, "Ю1 подошва", 2800.0),
                     Top(tgt.name, "Ю1 кровля", 4313.8), Top(tgt.name, "Ю1 подошва", 4393.6)])
    rows = layer_rows(wells, scheme, 60.0)
    assert len(rows) == 2 and [r["Скважина"] for r in rows] == [src.name, tgt.name]
    a, b = rows
    thickness = lambda w, a, b: round(float(np.diff(w.tvd(np.array([a, b])))[0]), 2)   # noqa: E731  мощность по вертикали
    assert (a["Мощность MD, м"], a["Мощность TVD, м"]) == (60.0, thickness(src, 2740.0, 2800.0))
    assert 55.0 < a["Мощность TVD, м"] <= 60.0                                                # в интервале записи ствол слегка наклонён
    assert b["Мощность MD, м"] == pytest.approx(79.8, abs=0.01) and b["Мощность TVD, м"] == thickness(tgt, 4313.8, 4393.6)
    assert b["Мощность MD, м"] > b["Мощность TVD, м"] + 15.0                                  # наклонная: по стволу толще
    assert "Коллектор, %" in a and 0.0 <= a["Коллектор, %"] <= 100.0
    (cmp_row,) = compare_rows(wells, scheme, rows)
    assert cmp_row["Расстояние, м"] > 1000 and abs(cmp_row["Кажущийся наклон, °"]) < 1.0
    wb = openpyxl.load_workbook(io.BytesIO(correlation_xlsx(wells, [scheme], 60.0)))
    assert wb.sheetnames == ["Отметки", "Пласты", "Сравнение", "Инклинометрия", "Скважины"] and wb["Отметки"].max_row == 5
    assert wb["Пласты"]["E3"].value == pytest.approx(79.8, abs=0.01) and wb["Пласты"]["F3"].value == b["Мощность TVD, м"]


def test_real_wells_petro_and_rigis(tmp_path):
    """Петрофизика на реальных кривых с параметрами по умолчанию (отметки условные): все четыре кривые на месте,
    свойства пласта — медианы по коллекторским точкам, а их 6 из 301 и 14 из 400 — пласт «НК», Кпр для расчёта 0;
    абсолютные отметки — от альтитуды; таблица РИГИС читается обратно, дорожка литологии заполнена по обеим скважинам."""
    wells, _ = load_wells(_files(".las") + _files(".dev"))
    src, tgt = wells
    scheme = Scheme("основная", ["Ю1 кровля", "Ю1 подошва"],
                    [Top(src.name, "Ю1 кровля", 2740.0), Top(src.name, "Ю1 подошва", 2800.0),
                     Top(tgt.name, "Ю1 кровля", 4313.8), Top(tgt.name, "Ю1 подошва", 4393.6)])
    p = PetroParams()
    assert missing_curves(src, p) == [] and missing_curves(tgt, p) == []
    a, b = petro_rows(wells, scheme, p)
    assert (a["Кгл"], a["Кп общ"], a["Кп эфф"], a["Кв"], a["Кпр, мД"], a["Коллектор, %"], a["Коллектор"]) == (
        0.2281, 0.2091, 0.2091, 0.4617, 87.5439, 2.0, "НК")
    assert (b["Кгл"], b["Кп общ"], b["Кп эфф"], b["Кв"], b["Кпр, мД"], b["Коллектор, %"], b["Коллектор"]) == (
        0.213, 0.2212, 0.2212, 0.4551, 112.7928, 3.5, "НК")
    for r, w, top, bottom, n, total, gaps in ((a, src, 2740.0, 2800.0, 6, 301, 0), (b, tgt, 4313.8, 4393.6, 14, 400, 6)):
        c = petro_curves(w, p)
        inside = (w.depth >= top) & (w.depth <= bottom)
        assert int(inside.sum()) == total and int((inside & c["collector"]).sum()) == n
        assert int(np.isnan(c["vsh"][inside]).sum()) == gaps                        # пропуски записи переносятся в Кгл
        res = inside & c["collector"]
        assert round(float(np.median(c["vsh"][res])), 4) == r["Кгл"] and round(float(np.median(c["phie"][res])), 4) == r["Кп эфф"]
        assert round(float(np.median(c["sw"][res])), 4) == r["Кв"] and r["Коллектор, %"] == round(100.0 * n / total, 1)
    rigis = rigis_rows(wells, scheme, p)
    assert [(r["№ скважины"], r["Свита / пласт"], r["Кровля, иг"], r["Подошва, иг"], r["Мощность"], r["УЭС"]) for r in rigis] == [
        (src.name, "Ю1", 2740.0, 2800.0, 60.0, 6.25), (tgt.name, "Ю1", 4313.8, 4393.6, 79.8, 6.33)]
    assert [(r["Кровля, ао"], r["Подошва, ао"]) for r in rigis] == [(-2353.87, -2412.82), (-2376.62, -2435.57)]
    assert [(r["Кв для расчёта"], r["Кн"], r["Кпр для расчёта"], r["Характер насыщения"], r["Коллектор *"]) for r in rigis] == [
        (0.4617, 0.5383, 0.0, "неколлектор", "НК"), (0.4551, 0.5449, 0.0, "неколлектор", "НК")]
    path = tmp_path / "ригис.xlsx"
    path.write_bytes(rigis_xlsx(rigis))
    slices, names = read_rigis_table(str(path))
    assert [(s.well, s.formation, s.top, s.bottom, s.top_tvd, s.bottom_tvd) for s in slices] == [
        (src.name, "Ю1", 2740.0, 2800.0, -2353.87, -2412.82), (tgt.name, "Ю1", 4313.8, 4393.6, -2376.62, -2435.57)]
    assert [(s.vsh, s.phit, s.phi, s.sw, s.perm, s.collector) for s in slices] == [
        (0.2281, 0.2091, 0.2091, 0.4617, 0.0, "НК"), (0.213, 0.2212, 0.2212, 0.4551, 0.0, "НК")]
    panel = build_panel(wells, scheme, tracks=default_tracks({r for w in wells for r in w.roles}) + [LITHO_TRACK],
                        petro={w.name: petro_curves(w, p) for w in wells})
    litho = [t for t in panel.tracks if t.role == "litho"]
    assert [t.well for t in litho] == [src.name, tgt.name] and not panel.warnings
    for t, counts in zip(litho, ((1, 12, 12, 12), (2, 16, 16, 14))):       # число заливок: глины, вода, нефть, скелет без УЭС
        areas = [ar for ar in panel.areas if t.u0 - 1e-9 <= ar.u.min() and ar.u.max() <= t.u1 + 1e-9]
        by = {}
        for ar in areas:
            by[ar.color] = by.get(ar.color, 0) + 1
        assert by == dict(zip(LITHO_COLORS.values(), counts))
        assert all(ar.d.min() >= panel.d0 and ar.d.max() <= panel.d1 for ar in areas)
    edges = {name: [ln for ln in panel.lines if (ln.meta or {}).get("curve") == name] for name in ("Кгл", "Кв")}
    assert len(edges["Кгл"]) == 3 and len(edges["Кв"]) == 28       # линия на непрерывный участок: в ГК наклонной скважины пропуск
    assert all(0.0 <= np.nanmin(ln.meta["values"]) and np.nanmax(ln.meta["values"]) <= 100.0 for group in edges.values() for ln in group)
