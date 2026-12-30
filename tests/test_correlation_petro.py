# -*- coding: utf-8 -*-
"""Петрофизика по кривым: Кгл по гамма-каротажу, Кп по плотности и нейтронной, Кв по Арчи, Кпр, коллектор
по отсечкам; свойства пластов; таблица РИГИС, которую читает загрузчик страницы «Подбор компоновки»;
дорожка литологии и насыщения в раскладке и обеих отрисовках.

Скважины синтетические (собраны в тесте) и демо-разрез; реальные данные в репозиторий не входят.
"""
import io
import math
from dataclasses import replace

import numpy as np
import openpyxl
import pytest

from retools.correlation import (LITHO_TRACK, PETRO_COLUMNS, RIGIS_COLUMNS, Scheme, Top, Well, build_panel, correlation_xlsx,
                                 demo_tops, demo_wells, default_tracks, layer_rows, rigis_xlsx, rows_csv)
from retools.correlation.panel import LITHO_COLORS, LITHO_LEGEND
from retools.correlation.petro import (VSH_MODELS, PetroParams, formation_name, gamma_index, missing_curves, permeability,
                                        petro_curves, petro_rows, porosity, rigis_rows, vsh_from_gr, water_saturation)
from retools.rigis_io import detect_columns, read_rigis_table


def _well(gr=None, rhob=None, nphi=None, rt=None, unit_nphi="д.е."):
    """Вертикальная скважина без инклинометрии из заданных кривых (столько точек, сколько задано)."""
    n = len(next(v for v in (gr, rhob, nphi, rt) if v is not None))
    curves = {m: np.asarray(v, dtype=float) for m, v in (("GR", gr), ("RHOB", rhob), ("NPHI", nphi), ("RT", rt)) if v is not None}
    roles = {"gr": "GR", "rhob": "RHOB", "nphi": "NPHI", "res": "RT"}
    return Well(name="A", depth=np.arange(1000.0, 1000.0 + 0.2 * n, 0.2), curves=curves, units={"NPHI": unit_nphi},
                roles={r: m for r, m in roles.items() if m in curves})


# --- формулы -----------------------------------------------------------------------------------


def test_vsh_models_by_hand():
    """Глинистый индекс и четыре модели: на середине шкалы значения считаются вручную (Ларионов: 0,083·(2^1,85 − 1)
    для молодых отложений, 0,33·(2 − 1) для древних); ниже ГК коллектора — 0, выше ГК глин — значение на конце
    шкалы; пропуск остаётся пропуском."""
    gr = np.array([40.0, 80.0, 120.0, 20.0, 200.0, np.nan])
    p = PetroParams()
    igr = gamma_index(gr, p)
    assert list(igr[:5]) == [0.0, 0.5, 1.0, 0.0, 1.0] and np.isnan(igr[5])
    half = 0.083 * (2.0 ** 1.85)
    expected = {"linear": 0.5, "larionov_young": half - 0.083, "larionov_old": 0.33, "stieber": 0.25}
    formulas = {"linear": lambda i: i, "larionov_young": lambda i: 0.083 * (2.0 ** (3.7 * i) - 1.0),
                "larionov_old": lambda i: 0.33 * (2.0 ** (2.0 * i) - 1.0), "stieber": lambda i: i / (3.0 - 2.0 * i)}
    assert set(formulas) == set(VSH_MODELS) and p.vsh_model == "larionov_young"
    for model, formula in formulas.items():
        v = vsh_from_gr(gr, replace(p, vsh_model=model))
        assert v[1] == pytest.approx(expected[model]) and np.isnan(v[5])
        assert np.allclose(v[:5], np.clip(formula(igr[:5]), 0.0, 1.0))
    assert 0.99 < vsh_from_gr(gr, p)[2] < 1.0                                  # на конце шкалы Ларионов (молодые) даёт 0,996, а не 1
    assert vsh_from_gr(gr, replace(p, vsh_model="larionov_old"))[2] == pytest.approx(0.99)
    with pytest.raises(ValueError, match="неизвестная модель глинистости"):
        vsh_from_gr(gr, replace(p, vsh_model="чужая"))
    with pytest.raises(ValueError, match="неизвестная модель глинистости"):
        vsh_from_gr(gr, replace(p, vsh_model="larionov"))                       # ключа-«двойника» больше нет


def test_porosity_from_density_and_neutron():
    """Кп по плотности: (2,65 − 2,30)/(2,65 − 1,00) = 0,212; по нейтронной — как записано, проценты переводятся."""
    p = PetroParams()
    phi = porosity(_well(rhob=[2.65, 2.30, 1.00, 3.20, np.nan]), p)
    assert np.allclose(phi[:4], [0.0, 0.35 / 1.65, 0.6, 0.0]) and np.isnan(phi[4])
    assert porosity(_well(rhob=[2.4]), replace(p, phi_from="nphi")) is None                # нейтронной нет — пористости нет
    assert porosity(_well(gr=[50.0, 50.0]), p) is None                                    # плотности нет — то же
    neutron = replace(p, phi_from="nphi")
    assert list(porosity(_well(nphi=[20.0, 25.0], unit_nphi="%"), neutron)) == pytest.approx([0.2, 0.25])
    assert list(porosity(_well(nphi=[20.0, 25.0]), neutron)) == pytest.approx([0.2, 0.25])  # единицы не указаны, но больше 1,5 — проценты
    assert list(porosity(_well(nphi=[0.20, 0.25]), neutron)) == pytest.approx([0.2, 0.25])


def test_archie_and_permeability_by_hand():
    """Кв по Арчи: Rw 0,1; Кп 0,2; УЭС 50 → 0,2236; выше 1 — обрезается; нет Кп или УЭС — не считается.
    Кпр = 100000·Кп^4,5: при Кп 0,2 — 71,6 мД, при Кп 0,1 — 3,16 мД, при Кп 0 — 0."""
    p = PetroParams()
    sw = water_saturation([0.2, 0.2, 0.2, 0.0], [50.0, 0.5, 0.0, 50.0], p)
    assert sw[0] == pytest.approx(math.sqrt(0.05)) and sw[1] == 1.0 and np.isnan(sw[2]) and np.isnan(sw[3])
    assert water_saturation(0.25, 40.0, replace(p, rw=0.05, a=0.8, m=2.2, n=1.8)) == pytest.approx(
        (0.8 * 0.05 / (0.25 ** 2.2 * 40.0)) ** (1 / 1.8))
    k = permeability([0.2, 0.0, 0.1, -0.05, np.nan], p)
    assert k[0] == pytest.approx(71.554, abs=0.01) and k[1] == 0.0 and k[2] == pytest.approx(3.162, abs=0.001) and k[3] == 0.0
    assert np.isnan(k[4]) and permeability(0.2, replace(p, perm_a=1000.0, perm_n=3.0)) == pytest.approx(8.0)


@pytest.mark.parametrize("field,value,message", [
    ("gr_max", 30.0, "ГК глин должен быть больше ГК коллектора"),
    ("rhofl", 2.65, "плотность скелета должна быть больше плотности флюида"),
    ("vsh_model", "чужая", "неизвестная модель глинистости"),
    ("phi_from", "dt", "неизвестный источник пористости"),
    ("rw", 0.0, "параметр «сопротивление пластовой воды» должен быть больше нуля"),
    ("m", -1.0, "параметр «показатель цементации m» должен быть больше нуля"),
    ("vsh_max", 1.5, "отсечка Кгл — доля единицы от 0 до 1"),
    ("phi_shale", 2.0, "пористость глин — доля единицы от 0 до 1")])
def test_params_are_checked(field, value, message):
    with pytest.raises(ValueError, match=message):
        replace(PetroParams(), **{field: value}).validate()


def test_curves_and_collector_flag():
    """Свойства по точкам: Кп эфф = Кп общ − Кгл·Кп глин; коллектор — по трём отсечкам. Нет УЭС — насыщение
    не определено, а коллектор считается по Кгл и Кп; нет ГК — Кгл и коллектор не считаются."""
    p = replace(PetroParams(), phi_shale=0.1)
    w = _well(gr=[40.0, 100.0, 120.0, 60.0, 60.0], rhob=[2.30, 2.35, 2.45, 2.30, 2.45], rt=[50.0, 50.0, 3.0, 1.0, 30.0])
    c = petro_curves(w, p)
    assert c["vsh"][0] == 0.0 and c["phit"][0] == pytest.approx(0.35 / 1.65) and c["phie"][0] == pytest.approx(0.35 / 1.65)
    assert c["phie"][1] == pytest.approx(0.30 / 1.65 - c["vsh"][1] * 0.1)
    assert c["sw"][0] == pytest.approx(math.sqrt(0.1 / (c["phie"][0] ** 2 * 50.0))) and c["sw"][2] == 1.0
    assert c["so"][0] == pytest.approx(1.0 - c["sw"][0])
    assert list(c["collector"]) == [True, False, False, False, True]           # глины, глина с водой, Кгл больше отсечки
    assert missing_curves(w, p) == []
    no_rt = petro_curves(_well(gr=[40.0, 120.0], rhob=[2.30, 2.50]), p)
    assert np.isnan(no_rt["sw"]).all() and list(no_rt["collector"]) == [True, False]
    assert missing_curves(_well(gr=[40.0], rhob=[2.3]), p) == ["нет УЭС — Кв не считается, насыщение не определено"]
    no_gr = petro_curves(_well(rhob=[2.3, 2.5], rt=[20.0, 5.0]), p)
    assert np.isnan(no_gr["vsh"]).all() and not no_gr["collector"].any() and np.isfinite(no_gr["phit"]).all()
    assert missing_curves(_well(rhob=[2.3]), p) == ["нет ГК — Кгл не считается, коллектор не выделяется",
                                                    "нет УЭС — Кв не считается, насыщение не определено"]
    no_phi = petro_curves(_well(gr=[40.0, 120.0]), p)
    assert np.isnan(no_phi["phit"]).all() and not no_phi["collector"].any() and np.isfinite(no_phi["vsh"]).all()   # без Кп коллектора нет
    assert missing_curves(_well(gr=[40.0]), replace(p, phi_from="nphi")) == [
        "нет кривой для пористости (по нейтронной) — Кп и Кпр не считаются, коллектор не выделяется",
        "нет УЭС — Кв не считается, насыщение не определено"]


# --- пласты и таблица РИГИС --------------------------------------------------------------------


def test_layer_properties_on_demo():
    """Свойства пластов демо: по строке на пласт и скважину в порядке таблицы пластов; песчаный прослой — коллектор
    с Кгл 0, Кп 0,211, Кв 0,195 и Кпр 91 мД. Если коллектора нет совсем — свойства по всему пласту."""
    wells, truth = demo_wells(), demo_tops()
    rows = petro_rows(wells, truth, PetroParams())
    assert len(rows) == 9 and list(rows[0]) == PETRO_COLUMNS
    layers = layer_rows(wells, truth)
    keys = ("Пласт", "Скважина", "Кровля MD, м", "Мощность MD, м")
    assert [tuple(r[k] for k in keys) for r in rows] == [tuple(r[k] for k in keys) for r in layers]
    assert petro_rows(wells, truth, PetroParams(), layers) == rows                 # строки пластов можно передать
    sand = next(r for r in rows if r["Пласт"] == "Прослой А кровля – Ю1 подошва" and r["Скважина"] == "Демо-101")
    assert (sand["Кгл"], sand["Кп общ"], sand["Кп эфф"], sand["Кв"]) == pytest.approx((0.0, 0.2112, 0.2112, 0.1954), abs=1e-4)
    assert sand["Кпр, мД"] == pytest.approx(91.4, abs=0.2) and sand["Коллектор, %"] == pytest.approx(76.9, abs=0.1) and sand["Коллектор"] == "К"
    assert {r["Коллектор"] for r in rows} == {"К", "НК"} and all(r["Кп общ"] == r["Кп эфф"] for r in rows)     # Кп глин = 0
    none = petro_rows(wells, truth, replace(PetroParams(), phi_min=0.9))
    assert all(r["Коллектор"] == "НК" and r["Коллектор, %"] == 0.0 for r in none)
    first = next(w for w in wells if w.name == "Демо-101")
    inside = (first.depth >= 2452.0) & (first.depth <= 2473.0)
    whole = float(np.median(petro_curves(first, PetroParams())["phit"][inside]))
    assert none[0]["Кп общ"] == pytest.approx(whole, abs=1e-4) and rows[0]["Кп общ"] > whole      # без коллектора — по всему пласту
    assert petro_rows(wells, Scheme("пустая"), PetroParams()) == []


def test_rigis_table_round_trip(tmp_path):
    """Таблица РИГИС читается загрузчиком страницы «Подбор компоновки»: все столбцы распознаны, значения совпадают;
    отдельная книга, лист в общей книге и CSV; неколлектор идёт с Кпр = 0; без альтитуды абсолютные отметки пусты."""
    wells, truth = demo_wells(), demo_tops()
    rows = rigis_rows(wells, truth, PetroParams())
    assert list(rows[0]) == RIGIS_COLUMNS and len(detect_columns(RIGIS_COLUMNS)) == len(RIGIS_COLUMNS) == 16
    path = tmp_path / "ригис.xlsx"
    path.write_bytes(rigis_xlsx(rows))
    slices, names = read_rigis_table(str(path), sheet="РИГИС")
    assert len(slices) == len(rows) == 9 and names["vsh"] == "Кгл"
    for s, r in zip(slices, rows):
        assert (s.well, s.formation, s.top, s.bottom, s.top_tvd, s.bottom_tvd, s.h) == (
            r["№ скважины"], r["Свита / пласт"], r["Кровля, иг"], r["Подошва, иг"], r["Кровля, ао"], r["Подошва, ао"], r["Мощность"])
        assert (s.res, s.phit, s.phi, s.vsh, s.perm, s.sw, s.so) == pytest.approx(
            (r["УЭС"], r["Кп общ (PHIT)"], r["Кп для расчёта"], r["Кгл"], r["Кпр для расчёта"], r["Кв для расчёта"], r["Кн"]))
        assert (s.saturation, s.collector) == (r["Характер насыщения"], r["Коллектор *"])
    tight = [s for s in slices if s.collector == "НК"]
    assert tight and all(s.perm == 0.0 and s.saturation == "неколлектор" for s in tight)     # неколлектор — Кпр = 0, как в книге
    oil = next(s for s in slices if s.collector == "К")
    assert oil.saturation == "нефть" and 0 < oil.sw < 0.6 and oil.perm > 0 and oil.formation == "Ю2"
    book = openpyxl.load_workbook(io.BytesIO(correlation_xlsx(wells, [truth], rigis=rows)))
    assert book.sheetnames[0] == "РИГИС" and [c.value for c in book["РИГИС"][1]] == RIGIS_COLUMNS and book["РИГИС"].max_row == 10
    assert openpyxl.load_workbook(io.BytesIO(correlation_xlsx(wells, [truth]))).sheetnames[0] == "Отметки"   # без РИГИС — как раньше
    text = rows_csv(RIGIS_COLUMNS, rows).decode("utf-8-sig").splitlines()
    assert text[0].startswith("№ скважины;Свита / пласт;Кровля, иг;Подошва, иг;") and text[1].startswith("Демо-101;Ю2;2452.0;2473.0;")
    bare = rigis_rows([Well(name="С", depth=np.arange(1000.0, 1004.0), curves={"GR": np.full(4, 40.0)}, roles={"gr": "GR"})],
                      Scheme("о", ["Ю1 кровля", "Ю1 подошва"], [Top("С", "Ю1 кровля", 1000.0), Top("С", "Ю1 подошва", 1003.0)]),
                      PetroParams())
    assert bare[0]["Кровля, ао"] is None and bare[0]["Кп для расчёта"] is None and bare[0]["Кпр для расчёта"] == 0.0
    assert bare[0]["Характер насыщения"] == "неколлектор"                                   # неколлектор — без разбора насыщения


def test_formation_name_and_describe():
    assert formation_name("Ю1 кровля") == "Ю1" and formation_name("Прослой А кровля") == "Прослой А"
    assert formation_name("Ю1 подошва") == "Ю1" and formation_name("Ю1") == "Ю1" and formation_name("кровля") == "кровля"
    text = PetroParams().describe()
    assert text[0] == "Кгл: ГК 40–120 API, модель «Ларионов, молодые отложения»" and "Арчи (Rw 0,1 Ом·м, a 1, m 2, n 2)" in text[2]
    assert text[3] == "Кпр = 100000·Кп эфф^4,5, мД" and text[4] == "Коллектор: Кгл ≤ 0,4, Кп эфф ≥ 0,1, Кв ≤ 0,6"
    other = replace(PetroParams(), phi_from="nphi", phi_shale=0.08).describe()
    assert other[1] == "Кп: по нейтронной; Кп эфф = Кп общ − Кгл·0,08"


# --- дорожка литологии и насыщения ------------------------------------------------------------


def _litho_panel(petro):
    wells = demo_wells()
    tracks = default_tracks({r for w in wells for r in w.roles}) + [LITHO_TRACK]
    return build_panel(wells, demo_tops(), tracks=tracks, petro=petro)


def test_litho_track_fills_follow_vsh_and_sw():
    """Дорожка литологии: глины — от (1 − Кгл) до правого края, вода — от (1 − Кгл)·Кв до кровли глин,
    углеводороды — левее; без УЭС неглинистая часть залита «скелетом»; без кривых дорожка не строится."""
    wells = demo_wells()
    const = {w.name: {"vsh": np.full(len(w.depth), 0.3), "sw": np.full(len(w.depth), 0.25)} for w in wells}
    panel = _litho_panel(const)
    litho = [t for t in panel.tracks if t.role == "litho"]
    assert [t.well for t in litho] == [w.name for w in wells] and all(t.ticks == [] and t.title == "" for t in litho)
    assert panel.notes == [LITHO_LEGEND] and not [h for h in panel.headers if h.text == ""]   # вместо заголовка — легенда под схемой
    for t in litho:
        areas = [a for a in panel.areas if t.u0 - 1e-9 <= a.u.min() and a.u.max() <= t.u1 + 1e-9]
        width = t.u1 - t.u0
        assert len(areas) == 3 and {a.color for a in areas} == {LITHO_COLORS[k] for k in ("shale", "water", "hydro")}
        by = {a.color: a for a in areas}
        shale, water, hydro = by[LITHO_COLORS["shale"]], by[LITHO_COLORS["water"]], by[LITHO_COLORS["hydro"]]
        assert (shale.u.min(), shale.u.max()) == pytest.approx((t.u0 + 0.7 * width, t.u1))
        assert (water.u.min(), water.u.max()) == pytest.approx((t.u0 + 0.7 * 0.25 * width, t.u0 + 0.7 * width))
        assert (hydro.u.min(), hydro.u.max()) == pytest.approx((t.u0, t.u0 + 0.7 * 0.75 * width))
        assert all(a.d.min() >= panel.d0 and a.d.max() <= panel.d1 for a in areas)
    edges = {name: [ln for ln in panel.lines if (ln.meta or {}).get("curve") == name] for name in ("Кгл", "Кв")}
    assert len(edges["Кгл"]) == 3 and all(np.allclose(ln.meta["values"], 30.0) for ln in edges["Кгл"])
    assert len(edges["Кв"]) == 3 and all(np.allclose(ln.meta["values"], 25.0) for ln in edges["Кв"])
    bare = _litho_panel({w.name: {"vsh": np.full(len(w.depth), 0.3), "sw": np.full(len(w.depth), np.nan)} for w in wells})
    fills = [a for a in bare.areas if a.color in LITHO_COLORS.values()]
    assert len(fills) == 6 and {a.color for a in fills} == {LITHO_COLORS["shale"], LITHO_COLORS["matrix"]}
    off = _litho_panel(None)
    assert not [t for t in off.tracks if t.role == "litho"] and off.width == pytest.approx(panel.width - len(wells))
    assert off.notes == []
    real = _litho_panel({w.name: petro_curves(w, PetroParams()) for w in wells})
    shale = [a for a in real.areas if a.color == LITHO_COLORS["shale"]]
    assert len(shale) == 3 and not real.warnings and all(len(np.unique(np.round(a.u, 4))) > 100 for a in shale)   # граница глин идёт по кривой


def test_litho_track_in_both_renderers():
    """Заливки дорожки переходят в plotly и matplotlib как обычные многоугольники — обе отрисовки без своей правки;
    наведение на границу глин показывает Кгл в процентах."""
    pytest.importorskip("plotly")
    pytest.importorskip("matplotlib")
    from retools.correlation.render_mpl import NOTES_PT, figure as mpl_figure
    from retools.correlation.render_plotly import figure as plotly_figure
    wells = demo_wells()
    panel = _litho_panel({w.name: petro_curves(w, PetroParams()) for w in wells})
    fig = plotly_figure(panel)
    assert len([t for t in fig.data if t.fill == "toself"]) == len(panel.areas)
    shale = [t for t in fig.data if t.text and isinstance(t.text, (list, tuple)) and t.text[0].startswith("Кгл:")]
    assert len(shale) == sum(1 for ln in panel.lines if (ln.meta or {}).get("curve") == "Кгл") > 0
    (legend,) = [a for a in fig.layout.annotations if a.text == LITHO_LEGEND]
    assert legend.xref == "paper" and legend.xanchor == "left" and legend.yshift < -3            # под шкалами, в левом углу
    mpl = mpl_figure(panel, height_cm=10.0)
    (ax,) = mpl.axes
    assert sum(type(p).__name__ == "Polygon" for p in ax.patches) == len(panel.areas)
    assert [t.get_text() for t in mpl.texts if t.get_text() == LITHO_LEGEND] == [LITHO_LEGEND]
    plain = _litho_panel(None)                                                                  # без дорожки — как раньше
    assert not [a for a in plotly_figure(plain).layout.annotations if a.xref == "paper" and a.yref == "paper"]
    sheet = mpl_figure(plain, height_cm=10.0)
    assert sheet.get_size_inches()[1] == pytest.approx(mpl.get_size_inches()[1] - NOTES_PT / 72.0, abs=1e-6)
    assert not [t for t in sheet.texts if t.get_text() == LITHO_LEGEND]
    import matplotlib.pyplot as plt
    plt.close(mpl)
    plt.close(sheet)
