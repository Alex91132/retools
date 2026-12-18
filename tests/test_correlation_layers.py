# -*- coding: utf-8 -*-
"""Пласты между кровлями (мощности, статистики, сравнение скважин), расхождения вариантов схемы,
линии связи на раскладке и книга Excel — прочитанная обратно через openpyxl.

Числа — на синтетическом демо-разрезе: три скважины с известными кровлями (demo_wells).
"""
import io

import numpy as np
import openpyxl
import pytest

from retools.correlation import (Scheme, Top, Well, accept_variant, build_panel, compare_rows, correlation_xlsx, demo_tops,
                                 demo_wells, difference_rows, layer_columns, layer_rows, rows_csv, run_matching,
                                 transferred_scheme)
from retools.correlation.export import MATCH_COLUMNS, TOPS_COLUMNS
from retools.correlation.layers import COMPARE_COLUMNS, DIFF_COLUMNS


@pytest.fixture(scope="module")
def demo():
    return demo_wells(), demo_tops("основная")


def _tvd(well, md):
    return float(well.tvd(np.array([md]))[0])


def test_layer_rows_on_demo(demo):
    wells, truth = demo
    rows = layer_rows(wells, truth)
    cols = layer_columns(wells, None)
    assert cols == ["Пласт", "Скважина", "Кровля MD, м", "Подошва MD, м", "Мощность MD, м", "Мощность TVD, м",
                    "ГК среднее", "ГК медиана", "ГК P10", "ГК P90", "УЭС медиана", "НК медиана", "ПЛ медиана"]
    assert len(rows) == 9 and all(list(r) == cols for r in rows)                 # 3 пласта × 3 скважины
    assert [r["Пласт"] for r in rows] == ["Ю2 кровля – Ю1 кровля"] * 3 + ["Ю1 кровля – Прослой А кровля"] * 3 + \
        ["Прослой А кровля – Ю1 подошва"] * 3                                 # сверху вниз по кровле пласта
    assert [r["Скважина"] for r in rows] == ["Демо-101", "Демо-102", "Демо-103"] * 3
    a, b = rows[0], rows[1]
    assert (a["Кровля MD, м"], a["Подошва MD, м"], a["Мощность MD, м"], a["Мощность TVD, м"]) == (2452.0, 2473.0, 21.0, 21.0)
    assert (b["Кровля MD, м"], b["Подошва MD, м"], b["Мощность MD, м"]) == (2911.4, 2941.5, 30.1)
    assert b["Мощность TVD, м"] == pytest.approx(22.37, abs=0.02)                 # наклонная скважина: по стволу толще
    assert a["ГК среднее"] == pytest.approx(77.8, abs=0.1) and a["ГК медиана"] == pytest.approx(45.2, abs=0.1)
    assert a["ГК P10"] < a["ГК медиана"] < a["ГК P90"] and "Коллектор, %" not in a
    assert b["УЭС медиана"] == pytest.approx(32.77, abs=0.02) and b["НК медиана"] == pytest.approx(0.1851, abs=1e-3)


def test_layer_rows_follow_depth_not_marker_order(demo):
    """Соседние кровли — по глубине в скважине: порядок пластов в схеме не важен, а где промежуточной
    кровли нет, пласт получается от кровли до кровли."""
    wells, truth = demo
    shuffled = Scheme("основная", ["Ю1 подошва", "Прослой А кровля", "Ю1 кровля", "Ю2 кровля"], list(truth.tops))
    assert layer_rows(wells, shuffled) == layer_rows(wells, truth)
    sparse = Scheme("основная", list(truth.markers),
                    [t for t in truth.tops if not (t.well == "Демо-101" and t.marker == "Ю1 кровля")])
    rows = {(r["Пласт"], r["Скважина"]): r for r in layer_rows(wells, sparse)}
    assert ("Ю1 кровля – Прослой А кровля", "Демо-101") not in rows and len(rows) == 8
    thick = rows[("Ю2 кровля – Прослой А кровля", "Демо-101")]
    assert (thick["Кровля MD, м"], thick["Подошва MD, м"], thick["Мощность MD, м"]) == (2452.0, 2484.0, 32.0)
    assert layer_rows(wells, Scheme("пустая")) == []


def test_layer_rows_collector_share_and_curve_gaps(demo):
    wells, truth = demo
    cols = layer_columns(wells, 60.0)
    assert "Коллектор, %" in cols and cols.index("Коллектор, %") == cols.index("ГК P90") + 1
    rows = layer_rows(wells, truth, 60.0)
    assert rows[0]["Коллектор, %"] == pytest.approx(54.7, abs=0.1) and rows[1]["Коллектор, %"] == pytest.approx(60.9, abs=0.1)
    assert all(0.0 <= r["Коллектор, %"] <= 100.0 for r in rows)
    w = wells[0]
    gr = w.curves[w.roles["gr"]].copy()
    gr[(w.depth >= 2452.0) & (w.depth <= 2473.0)] = np.nan                        # внутри пласта кривая не записана
    blind = type(w)(**{**w.__dict__, "curves": {**w.curves, w.roles["gr"]: gr}})
    (row,) = [r for r in layer_rows([blind], truth, 60.0)
              if r["Скважина"] == "Демо-101" and r["Пласт"] == "Ю2 кровля – Ю1 кровля"]
    assert row["Мощность MD, м"] == 21.0 and row["ГК среднее"] is None and row["Коллектор, %"] is None
    bare = Well(name="Голая", depth=np.arange(10.0), curves={})
    assert layer_columns([bare], None) == ["Пласт", "Скважина", "Кровля MD, м", "Подошва MD, м", "Мощность MD, м",
                                           "Мощность TVD, м"]


def test_compare_rows_on_demo(demo):
    wells, truth = demo
    rows = layer_rows(wells, truth)
    cmp_rows = compare_rows(wells, truth, rows)
    assert len(cmp_rows) == 9 and all(list(r) == COMPARE_COLUMNS for r in cmp_rows)    # 3 пласта × 3 пары
    first = cmp_rows[0]
    assert (first["Пласт"], first["Скважина A"], first["Скважина B"], first["Расстояние, м"]) == \
        ("Ю2 кровля – Ю1 кровля", "Демо-101", "Демо-102", 1500)
    assert (first["Мощность TVD A, м"], first["Мощность TVD B, м"]) == (21.0, pytest.approx(22.37, abs=0.02))
    assert first["Δ мощности TVD, м"] == pytest.approx(1.37, abs=0.02)
    assert first["Δ мощности MD, м"] == pytest.approx(9.1, abs=0.01) and first["Δ кровли TVD, м"] == pytest.approx(14.02, abs=0.02)
    assert first["Кажущийся наклон, °"] == pytest.approx(0.54, abs=0.01)            # кровля глубже в B — наклон положительный
    far = cmp_rows[1]
    assert (far["Скважина B"], far["Расстояние, м"]) == ("Демо-103", 3000) and far["Δ кровли TVD, м"] == pytest.approx(31.01, abs=0.02)
    assert far["Кажущийся наклон, °"] == pytest.approx(0.59, abs=0.01)              # вдоль разреза: 1500 + 1500 = 3000 м
    back = next(r for r in compare_rows(wells[::-1], truth) if (r["Скважина A"], r["Скважина B"]) == ("Демо-103", "Демо-101"))
    assert back["Δ кровли TVD, м"] == pytest.approx(-31.01, abs=0.02) and back["Кажущийся наклон, °"] < 0   # A и B поменялись
    assert len(compare_rows(wells[::-1], truth)) == 9 and compare_rows(wells, truth) == cmp_rows         # строки можно передать
    assert all(abs(r["Δ кровли TVD, м"]) <= 35.0 for r in cmp_rows)


def test_compare_without_coordinates_skips_distance_and_dip(demo):
    wells, truth = demo
    plain = [type(w)(**{**w.__dict__, "x": None, "y": None}) for w in wells]
    cmp_rows = compare_rows(plain, truth)
    assert len(cmp_rows) == 9 and all(r["Расстояние, м"] is None and r["Кажущийся наклон, °"] is None for r in cmp_rows)
    assert all(r["Δ кровли TVD, м"] is not None for r in cmp_rows)
    assert compare_rows(wells[:1], truth) == []


def test_difference_rows_statuses(demo):
    _, truth = demo
    var = Scheme("авто: Демо-101 → Демо-102", list(truth.markers),
                 [Top("Демо-102", "Ю2 кровля", 2910.8, "авто"), Top("Демо-102", "Ю1 кровля", 2941.52, "авто"),
                  Top("Демо-102", "Новый пласт", 2960.0, "авто")])
    rows = difference_rows(truth, [var])
    by = {(r["Пласт"], r["Скважина"]): r for r in rows}
    assert len(rows) == 5 and {r["Скважина"] for r in rows} == {"Демо-102"} and all(list(r) == DIFF_COLUMNS for r in rows)
    assert by[("Ю2 кровля", "Демо-102")]["Статус"] == "вариант выше" and by[("Ю2 кровля", "Демо-102")]["Δ MD, м"] == -0.6
    assert by[("Ю1 кровля", "Демо-102")]["Статус"] == "совпадает"                    # 2941,52 против 2941,5 — в пределах 0,05 м
    assert by[("Новый пласт", "Демо-102")]["Статус"] == "нет в основном" and by[("Новый пласт", "Демо-102")]["MD основной, м"] is None
    assert by[("Ю1 подошва", "Демо-102")]["Статус"] == "нет в варианте" and by[("Ю1 подошва", "Демо-102")]["MD вариант, м"] is None
    assert [r["Вариант"] for r in rows] == ["авто: Демо-101 → Демо-102"] * 5
    below = difference_rows(truth, [Scheme("ниже", ["Ю2 кровля"], [Top("Демо-102", "Ю2 кровля", 2912.0)])])
    assert below[0]["Статус"] == "вариант ниже" and below[0]["Δ MD, м"] == 0.6
    other = difference_rows(truth, [Scheme("чужая", ["Лишний"], [Top("Демо-103", "Лишний", 4100.0)])])
    assert [(r["Пласт"], r["Статус"]) for r in other] == [("Ю2 кровля", "нет в варианте"), ("Ю1 кровля", "нет в варианте"),
                                                          ("Прослой А кровля", "нет в варианте"), ("Ю1 подошва", "нет в варианте"),
                                                          ("Лишний", "нет в основном")]               # порядок пластов — как в основном


def test_accept_variant_replaces_and_adds(demo):
    _, truth = demo
    var = Scheme("авто: Демо-101 → Демо-102", ["Ю2 кровля"],
                 [Top("Демо-102", "Ю2 кровля", 2910.8, "авто"), Top("Демо-102", "Новый пласт", 2960.0, "авто"),
                  Top("Демо-101", "Ю2 кровля", 2452.0, "")])
    merged = accept_variant(truth, var)
    assert merged.name == "основная" and merged.markers == list(truth.markers) + ["Новый пласт"]
    assert [(t.md, t.source) for t in merged.picks("Демо-102", "Ю2 кровля")] == [(2910.8, "авто")]     # старая отбивка снята
    assert [(t.md, t.source) for t in merged.picks("Демо-102", "Новый пласт")] == [(2960.0, "авто")]
    assert [(t.md, t.source) for t in merged.picks("Демо-101", "Ю2 кровля")] == [(2452.0, "")]          # вариант совпал
    assert merged.picks("Демо-103") == truth.picks("Демо-103") and len(truth.tops) == 12                # исходный не тронут
    assert len(merged.tops) == 13
    moved = compare_rows(demo_wells(), merged)[0]                              # кровля в 102 поднялась на 0,6 м — пласт стал толще
    assert moved["Δ мощности TVD, м"] == pytest.approx(1.81, abs=0.02) and moved["Δ кровли TVD, м"] == pytest.approx(13.58, abs=0.02)


def test_rows_csv(demo):
    wells, truth = demo
    rows = layer_rows(wells, truth, 60.0)[:2]
    data = rows_csv(layer_columns(wells, 60.0), rows)
    text = data.decode("utf-8-sig")
    assert data.startswith(b"\xef\xbb\xbf") and text.splitlines()[0].split(";") == layer_columns(wells, 60.0)
    first = text.splitlines()[1].split(";")
    assert first[:6] == ["Ю2 кровля – Ю1 кровля", "Демо-101", "2452.0", "2473.0", "21.0", "21.0"]
    assert rows_csv(["a", "b"], [{"a": float("nan"), "b": 1.5}]).decode("utf-8-sig") == "a;b\n;1.5\n"


def _sheets(data):
    return openpyxl.load_workbook(io.BytesIO(data))


def test_workbook_minimal(demo):
    wells, truth = demo
    wb = _sheets(correlation_xlsx(wells, [truth], 60.0))
    assert wb.sheetnames == ["Отметки", "Пласты", "Сравнение", "Инклинометрия", "Скважины"]     # без вариантов и сопоставления
    top = wb["Отметки"]
    assert [c.value for c in top[1]] == TOPS_COLUMNS and top["A1"].font.bold and top.freeze_panes == "A2"
    assert top.max_row == 13
    assert [c.value for c in top[2]] == ["основная", "Ю2 кровля", "Демо-101", 2452.0, 2452.0, None]
    last = [c.value for c in top[13]]
    assert last[:4] == ["основная", "Ю1 подошва", "Демо-103", 4282.2] and last[4] == pytest.approx(_tvd(wells[2], 4282.2), abs=0.01)
    assert last[5] is None
    assert 10 <= top.column_dimensions["B"].width <= 48 and wb["Пласты"].max_row == 10 and wb["Сравнение"].max_row == 10
    assert [c.value for c in wb["Сравнение"][2]][:4] == ["Ю2 кровля – Ю1 кровля", "Демо-101", "Демо-102", 1500]
    assert wb["Скважины"].max_row == 4 and wb["Инклинометрия"].max_row > 900


def test_workbook_with_variant_and_matching(demo):
    wells, truth = demo
    src, tgt = wells[0], wells[1]
    scheme = Scheme("основная", list(truth.markers),
                    [t for t in truth.tops if t.well == "Демо-101"] + [Top("Демо-101", "Край", 2400.0)])
    m = run_matching(src, tgt, scheme, "gr", "tvd", None, 30.0, 15.0)
    var = transferred_scheme(m.transfers, list(truth.markers), "авто: Демо-101 → Демо-102")
    wb = _sheets(correlation_xlsx(wells, [truth, var], 60.0, [m]))
    assert wb.sheetnames == ["Отметки", "Пласты", "Сравнение", "Варианты", "Сопоставление", "Инклинометрия", "Скважины"]
    assert [c.value for c in wb["Варианты"][1]] == DIFF_COLUMNS                       # вариант — 4 перенесённые кровли в скважине 102
    sheet = wb["Сопоставление"]
    assert [c.value for c in sheet[1]] == MATCH_COLUMNS and sheet.max_row == 1 + 5
    rows = [list(r) for r in sheet.iter_rows(min_row=2, values_only=True)]
    assert [r[10] for r in rows] == ["Ю2 кровля", "Ю1 кровля", "Прослой А кровля", "Ю1 подошва", "Край"]
    assert all(r[:10] == rows[0][:10] for r in rows)                      # оценка сопоставления одна на все кровли
    head = rows[0]
    assert head[:4] == ["Демо-101", "Демо-102", "ГК (GR / GR)", "TVD"] and head[4] == pytest.approx(14.8, abs=0.11)
    assert head[5] < head[6] < head[7] and head[8] == pytest.approx(3.2, abs=0.11) and head[9] == f"{m.match.lo:.1f}–{m.match.hi:.1f}"
    assert head[11:13] == [2452.0, 2452.0]
    assert head[13] == pytest.approx(_tvd(tgt, truth.picks("Демо-102", "Ю2 кровля")[0].md), abs=0.6)   # истина демо: TVD 2466
    assert head[14] == m.transfers[0].top.md and abs(head[14] - 2911.4) < 1.0 and 0.9 < head[15] < 1.0 and head[16] is None
    edge = rows[-1]                                                       # кровля вне записи каротажа цели — не перенесена
    assert edge[11] == 2400.0 and edge[14] is None and edge[15] is None
    assert edge[16] == "вне записи каротажа целевой скважины — не перенесена"
    assert len(var.tops) == 4 and wb["Варианты"].max_row == 1 + 4 and wb["Отметки"].max_row == 1 + 12 + 4
    only = _sheets(correlation_xlsx(wells, [truth], None, [run_matching(src, tgt, Scheme("основная"), "gr", "tvd", None, 30.0, 15.0)]))
    assert only["Сопоставление"].max_row == 2 and only["Сопоставление"]["K2"].value is None     # без отбивок — только оценка


def test_workbook_without_trajectories():
    w = Well(name="В", depth=np.arange(100.0, 140.0, 0.2), curves={"GR": np.linspace(90.0, 40.0, 200)}, roles={"gr": "GR"})
    scheme = Scheme("основная", ["А", "Б"], [Top("В", "А", 110.0), Top("В", "Б", 130.0)])
    wb = _sheets(correlation_xlsx([w], [scheme]))
    assert wb.sheetnames == ["Отметки", "Пласты", "Сравнение", "Скважины"] and wb["Пласты"].max_row == 2
    sheet = wb["Пласты"]
    assert [c.value for c in sheet[1]] == layer_columns([w], None)
    assert [sheet.cell(2, i).value for i in (5, 6, 7)] == [20.0, 20.0, pytest.approx(65.0, abs=0.3)]   # мощности и среднее ГК
    assert wb["Скважины"]["B2"].value is None                                                   # KB без инклинометрии


def test_panel_draws_link_lines_between_wells(demo):
    wells, truth = demo
    pairs = [("Демо-101", "Демо-102", [(2452.0, 2911.4), (2473.0, 2941.5)]), ("Демо-101", "Нет такой", [(1.0, 2.0)]),
             ("Демо-101", "Демо-102", [(2000.0, 2000.0)])]
    p = build_panel(wells, truth, links=pairs)
    drawn = [ln for ln in p.lines if ln.meta.get("name") == "связь"]
    assert len(drawn) == 2 and p.links == [("Демо-101", "Демо-102", 2452.0, 2911.4), ("Демо-101", "Демо-102", 2473.0, 2941.5)]
    assert p.warnings == ["линии связи «Демо-101 → Нет такой»: скважины не найдены в схеме"]
    a, b = p.well("Демо-101"), p.well("Демо-102")
    assert drawn[0].u.tolist() == [a.u1, b.u0] and drawn[0].dash == "dot"
    assert drawn[0].d.tolist() == [float(a.dmap.d(np.array([2452.0]))[0]), float(b.dmap.d(np.array([2911.4]))[0])]
    assert drawn[0].meta["text"] == "связь: Демо-101 MD 2452.0 ↔ Демо-102 MD 2911.4"
    assert build_panel(wells, truth).links == []


def test_md_links_follow_the_match(demo):
    wells, truth = demo
    src, tgt = wells[0], wells[1]
    scheme = Scheme("основная", list(truth.markers), [t for t in truth.tops if t.well == "Демо-101"])
    m = run_matching(src, tgt, scheme, "gr", "tvd", None, 30.0, 15.0)
    links = m.md_links(src, tgt, 5.0)
    assert len(links) == len(m.match.links(5.0)) > 10
    for (md_a, md_b), (tvd_a, tvd_b) in zip(links, m.match.links(5.0)):
        assert abs(_tvd(src, md_a) - tvd_a) < 0.01                                # вертикальный источник: MD = TVD
        assert abs(_tvd(tgt, md_b) - tvd_b) < 0.11 and tgt.logged[0] <= md_b <= tgt.logged[1]    # цель наклонная — MD на её траектории
    p = build_panel(wells, truth, links=[(src.name, tgt.name, links)])
    assert len(p.links) == len(links) and not p.warnings                          # интервал схемы вмещает все линии
