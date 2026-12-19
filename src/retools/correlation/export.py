# -*- coding: utf-8 -*-
"""Книга Excel по корреляционной схеме — в памяти через openpyxl, как report.py.

Листы: РИГИС (если переданы строки — таблица для страницы «Подбор компоновки»), Отметки (все варианты),
Пласты, Сравнение (пары скважин), Варианты (расхождения с основным), Сопоставление (перенесённые кровли
с оценкой), Инклинометрия, Скважины. Пустые листы не создаются.
"""
from __future__ import annotations

import csv
import io
import math

from .layers import COMPARE_COLUMNS, DIFF_COLUMNS, compare_rows, difference_rows, layer_columns, layer_rows
from .petro import RIGIS_COLUMNS

TOPS_COLUMNS = ["Вариант", "Пласт", "Скважина", "MD, м", "TVD, м", "Источник"]
SUMMARY_COLUMNS = ["Скважина-источник", "Скважина-цель", "Кривая", "Шкала", "Сдвиг, м", "Корреляция до",
                   "После сдвига", "После деформации", "Деформация, м", "Интервал сопоставления, м"]
MATCH_COLUMNS = SUMMARY_COLUMNS + ["Пласт", "MD в источнике, м", "Глубина источника, м", "Глубина цели, м",
                                   "MD в цели, м", "Качество (r)", "Примечание", "Замечания"]


def _cell(v):
    return None if isinstance(v, float) and not math.isfinite(v) else v      # NaN и inf в Excel — пусто


def rows_csv(columns: list[str], rows: list[dict]) -> bytes:
    """Таблица в CSV — с «;» и BOM, как scheme_csv: русский Excel открывает по столбцам."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n", delimiter=";")
    w.writerow(columns)
    for r in rows:
        w.writerow([_cell(r.get(c)) for c in columns])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _sheet(wb, title: str, columns: list[str], rows: list[dict], bold) -> None:
    ws = wb.create_sheet(title)
    ws.append(columns)
    for c in ws[ws.max_row]:
        c.font = bold
    for r in rows:
        ws.append([_cell(r.get(c)) for c in columns])
    ws.freeze_panes = "A2"
    for col in ws.columns:                       # ширина — по самому длинному значению
        width = max((len(str(c.value)) for c in col if c.value is not None), default=0)
        ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 48)


def match_rows(matchings) -> list[dict]:
    """Строки листа «Сопоставление»: оценка сопоставления и перенесённые кровли (или одна строка оценки)."""
    out = []
    for m in matchings:
        head = m.summary()
        rows = m.table()
        title = m.match.depth_title
        for r in rows or [{}]:
            out.append({**head, "Пласт": r.get("Пласт"), "MD в источнике, м": r.get("MD в источнике, м"),
                        "Глубина источника, м": r.get(f"{title} источника, м"), "Глубина цели, м": r.get(f"{title} цели, м"),
                        "MD в цели, м": r.get("MD в цели, м"), "Качество (r)": r.get("Качество (r)"),
                        "Примечание": r.get("Примечание"), "Замечания": "; ".join(m.match.notes) or None})
    return out


def rigis_xlsx(rows: list[dict]) -> bytes:
    """Книга из одного листа «РИГИС» — её читает страница «Подбор компоновки» (rigis_io.read_rigis_table)."""
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    _sheet(wb, "РИГИС", RIGIS_COLUMNS, list(rows), Font(bold=True))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def correlation_xlsx(wells, schemes, gr_cut: float | None = None, matchings=(), rigis=()) -> bytes:
    """Книга по схеме: wells — скважины, schemes — варианты (первый основной), gr_cut — отсечка ГК
    для доли коллектора, matchings — результаты сопоставления (Matching), rigis — строки таблицы
    РИГИС (petro.rigis_rows) — лист «РИГИС» идёт первым."""
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    bold = Font(bold=True)
    if rigis:
        _sheet(wb, "РИГИС", RIGIS_COLUMNS, list(rigis), bold)
    by_name = {w.name: w for w in wells}
    tops = []
    for s in schemes:
        rank = {m: i for i, m in enumerate(s.markers)}
        for t in sorted(s.tops, key=lambda x: (rank.get(x.marker, len(rank)), x.well, x.md)):
            w = by_name.get(t.well)
            tops.append({"Вариант": s.name, "Пласт": t.marker, "Скважина": t.well, "MD, м": t.md,
                         "TVD, м": round(float(w.tvd([t.md])[0]), 2) if w is not None else None, "Источник": t.source})
    _sheet(wb, "Отметки", TOPS_COLUMNS, tops, bold)
    main = schemes[0]
    layers = layer_rows(wells, main, gr_cut)
    _sheet(wb, "Пласты", layer_columns(wells, gr_cut), layers, bold)
    _sheet(wb, "Сравнение", COMPARE_COLUMNS, compare_rows(wells, main, layers), bold)
    if len(schemes) > 1:
        _sheet(wb, "Варианты", DIFF_COLUMNS, difference_rows(main, schemes[1:]), bold)
    if matchings:
        _sheet(wb, "Сопоставление", MATCH_COLUMNS, match_rows(matchings), bold)
    survey = [{"Скважина": w.name, **r} for w in wells if w.traj is not None for r in w.traj.rows()]
    if survey:
        _sheet(wb, "Инклинометрия", list(survey[0]), survey, bold)
    frames = [w.frame() for w in wells]
    _sheet(wb, "Скважины", list(frames[0]) if frames else [], frames, bold)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


__all__ = ["MATCH_COLUMNS", "TOPS_COLUMNS", "correlation_xlsx", "match_rows", "rigis_xlsx", "rows_csv"]
