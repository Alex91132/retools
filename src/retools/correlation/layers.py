# -*- coding: utf-8 -*-
"""Пласты между соседними кровлями: мощности, статистики кривых, сравнение скважин и вариантов схемы.

Пласт здесь — интервал между двумя соседними по глубине кровлями в одной скважине; всё
считается по уже отбитым кровлям. Кажущийся наклон — подъём кровли на расстояние между
скважинами вдоль линии разреза: это наклон линии, соединяющей две точки, а не элемент
структурной карты.
"""
from __future__ import annotations

import math

import numpy as np

from .panel import _bearing
from .tops import Scheme, Top, merge_markers
from .well import ROLE_TITLE, Well

MEDIAN_ROLES = ("res", "nphi", "rhob", "dt", "sp")     # для этих кривых в пласте — медиана
TOL = 0.05                                           # отбивки ближе этого считаются совпадающими
COMPARE_COLUMNS = ["Пласт", "Скважина A", "Скважина B", "Расстояние, м", "Мощность TVD A, м", "Мощность TVD B, м",
                   "Δ мощности TVD, м", "Δ мощности MD, м", "Δ кровли TVD, м", "Кажущийся наклон, °"]
DIFF_COLUMNS = ["Вариант", "Пласт", "Скважина", "MD основной, м", "MD вариант, м", "Δ MD, м", "Статус"]


def layer_columns(wells, gr_cut: float | None) -> list[str]:
    """Столбцы таблицы пластов — по кривым, которые есть в скважинах."""
    roles = {r for w in wells for r in w.roles}
    cols = ["Пласт", "Скважина", "Кровля MD, м", "Подошва MD, м", "Мощность MD, м", "Мощность TVD, м"]
    if "gr" in roles:
        cols += ["ГК среднее", "ГК медиана", "ГК P10", "ГК P90"]
        if gr_cut is not None:
            cols.append("Коллектор, %")
    cols += [f"{ROLE_TITLE[r]} медиана" for r in MEDIAN_ROLES if r in roles]
    return cols


def _pairs(scheme: Scheme, well: str) -> list[tuple[Top, Top]]:
    """Соседние кровли скважины сверху вниз: (кровля, подошва) интервала.

    Соседство — по глубине в этой скважине: порядок пластов в схеме не важен, а где
    промежуточной кровли нет, пласт получается толще (от кровли до кровли).
    """
    pk = sorted(scheme.picks(well), key=lambda t: t.md)
    return [(a, b) for a, b in zip(pk, pk[1:]) if b.md > a.md]


def _layer_row(w: Well, a: Top, b: Top, cols: list[str], gr_cut: float | None) -> dict:
    """Строка таблицы: интервал от кровли a до кровли b в скважине w."""
    row = dict.fromkeys(cols)
    row.update({"Пласт": f"{a.marker} – {b.marker}", "Скважина": w.name, "Кровля MD, м": round(a.md, 2),
                "Подошва MD, м": round(b.md, 2), "Мощность MD, м": round(b.md - a.md, 2),
                "Мощность TVD, м": round(float(np.diff(w.tvd(np.array([a.md, b.md])))[0]), 2)})
    inside = (w.depth >= a.md) & (w.depth <= b.md)
    for role in ("gr",) + MEDIAN_ROLES:
        if ("ГК среднее" if role == "gr" else f"{ROLE_TITLE[role]} медиана") not in cols:
            continue
        curve = w.curve(role)
        if curve is None:
            continue
        v = curve[inside]
        v = v[np.isfinite(v)]
        if not len(v):
            continue
        if role == "gr":
            p10, med, p90 = (float(x) for x in np.percentile(v, (10, 50, 90)))
            row.update({"ГК среднее": round(float(v.mean()), 1), "ГК медиана": round(med, 1),
                        "ГК P10": round(p10, 1), "ГК P90": round(p90, 1)})
            if gr_cut is not None:
                row["Коллектор, %"] = round(100.0 * float(np.mean(v < gr_cut)), 1)
        else:
            row[f"{ROLE_TITLE[role]} медиана"] = round(float(np.median(v)), 4)
    return row


def layer_rows(wells, scheme: Scheme, gr_cut: float | None = None) -> list[dict]:
    """По строке на пласт и скважину: границы и мощности по MD и TVD, статистики кривых в пласте.

    Пласты идут сверху вниз — по средней TVD кровли во всех скважинах, где он есть; внутри пласта
    скважины — в заданном порядке. Отсечки нет — нет и доли коллектора; кривой в скважине нет —
    её столбцы пусты.
    """
    cols = layer_columns(wells, gr_cut)
    out, top_tvd = [], {}
    for w in wells:
        for a, b in _pairs(scheme, w.name):
            row = _layer_row(w, a, b, cols, gr_cut)
            top_tvd.setdefault(row["Пласт"], []).append(float(w.tvd(np.array([a.md]))[0]))
            out.append(row)
    rank = {name: float(np.median(v)) for name, v in top_tvd.items()}
    return sorted(out, key=lambda r: rank[r["Пласт"]])


def _section_axis(wells) -> tuple[float, float] | None:
    """Направление линии разреза (синус и косинус азимута от первой скважины к последней)."""
    ends = (wells[0].x, wells[0].y, wells[-1].x, wells[-1].y)
    if len(wells) < 2 or None in ends:
        return None
    az = math.radians(_bearing(*ends))
    return math.sin(az), math.cos(az)


def _distance(a: Well, b: Well, axis) -> float | None:
    """Расстояние между скважинами вдоль линии разреза, м; None — нет координат устьев."""
    if axis is None or None in (a.x, a.y, b.x, b.y):
        return None
    return abs((b.x - a.x) * axis[0] + (b.y - a.y) * axis[1])


def compare_rows(wells, scheme: Scheme, rows: list[dict] | None = None) -> list[dict]:
    """Сравнение пластов по парам скважин в порядке следования: сдвиг кровли, разница мощностей,
    кажущийся наклон. Наклон считается, только если заданы координаты устьев; положительный —
    кровля залегает глубже в скважине B."""
    rows = layer_rows(wells, scheme) if rows is None else rows
    have = {(r["Пласт"], r["Скважина"]): r for r in rows}
    upper = {(f"{x.marker} – {y.marker}", w.name): x for w in wells for x, y in _pairs(scheme, w.name)}
    axis = _section_axis(wells)
    out = []
    for name in dict.fromkeys(r["Пласт"] for r in rows):
        for i, a in enumerate(wells):
            for b in wells[i + 1:]:
                ra, rb = have.get((name, a.name)), have.get((name, b.name))
                if ra is None or rb is None or (name, a.name) not in upper or (name, b.name) not in upper:
                    continue
                dist = _distance(a, b, axis)
                d_top = float(b.tvd(np.array([upper[(name, b.name)].md]))[0] - a.tvd(np.array([upper[(name, a.name)].md]))[0])
                out.append(dict(zip(COMPARE_COLUMNS, (
                    name, a.name, b.name, None if dist is None else int(round(dist)),
                    ra["Мощность TVD, м"], rb["Мощность TVD, м"],
                    round(rb["Мощность TVD, м"] - ra["Мощность TVD, м"], 2),
                    round(rb["Мощность MD, м"] - ra["Мощность MD, м"], 2),
                    round(d_top, 2),
                    None if not dist else round(math.degrees(math.atan2(d_top, dist)), 2)))))
    return out


def difference_rows(main: Scheme, variants) -> list[dict]:
    """«пласт × скважина»: MD в основном варианте и в каждом наложенном, разница — и чего где нет.

    Перебираются скважины варианта: у перенесённых сопоставлением кровлей есть только целевая
    скважина, и остальные не показываются как «нет в варианте».
    """
    markers = merge_markers([main] + list(variants))
    out = []
    for var in variants:
        for m in markers:
            for w in dict.fromkeys(t.well for t in var.tops):      # только скважины варианта
                a = (main.picks(w, m) or [None])[0]
                b = (var.picks(w, m) or [None])[0]
                if a is None and b is None:
                    continue
                if a is not None and b is not None:
                    d = b.md - a.md
                    status = "совпадает" if abs(d) <= TOL else ("вариант ниже" if d > 0 else "вариант выше")
                else:
                    d = None
                    status = "нет в основном" if a is None else "нет в варианте"
                out.append(dict(zip(DIFF_COLUMNS, (var.name, m, w, None if a is None else a.md,
                                                   None if b is None else b.md, None if d is None else round(d, 2), status))))
    return out


def accept_variant(main: Scheme, variant: Scheme) -> Scheme:
    """Основной вариант после принятия другого: отбивка того же пласта в той же скважине заменяется
    (насколько бы ни разошлась), недостающие добавляются — с сохранением источника."""
    out = Scheme(main.name, list(merge_markers([main, variant])), list(main.tops))
    for t in variant.tops:
        out.tops = [x for x in out.tops if not (x.well == t.well and x.marker == t.marker)]   # кровля в скважине одна
        out.add(t.well, t.marker, t.md, t.source)
    return out


__all__ = ["COMPARE_COLUMNS", "DIFF_COLUMNS", "MEDIAN_ROLES", "accept_variant", "compare_rows", "difference_rows",
           "layer_columns", "layer_rows"]
