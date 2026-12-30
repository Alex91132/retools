# -*- coding: utf-8 -*-
"""Страница «Методы ГИС»: справочник методов — что измеряет, как устроено измерение, физический
смысл, формулы и как читать кривую. Содержимое — gis_theory.py, схемы — data/theory/*.svg.

Адрес страницы — THEORY_PAGE (gis_theory.py); параметр адреса ?method=<роль> открывает нужный
метод: по таким ссылкам страница «Корреляция скважин» ведёт сюда из блока «Кривые: какая что
показывает».
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import gis_theory, ui_theme
from .gis_theory import METHOD_BY_ROLE, METHODS, PETRO, THEORY_PAGE, THEORY_QUERY
from .resources import data_path


def _section(title: str, text: str) -> None:
    st.markdown(f"**{title}**")
    st.markdown(text)


def render(method: str | None = None) -> None:
    """method — какой метод открыть; без него — из адреса (?method=…), иначе первый."""
    st.header("Методы ГИС: что показывает каждая кривая")
    st.caption("Справочник: что измеряет метод, как устроено измерение, физический смысл, формулы и как читать "
               "кривую. Петрофизика приведена так, как её считает вкладка «Петрофизика».")
    roles = [m.role for m in METHODS]
    asked = st.query_params.get(THEORY_QUERY)
    default = method if method in roles else (asked if asked in roles else roles[0])
    choice = st.radio("Метод", roles, index=roles.index(default), format_func=lambda r: METHOD_BY_ROLE[r].short,
                      horizontal=True, key=f"theory_method_{default}", label_visibility="collapsed")
    if choice != asked and method is None:            # адрес можно скопировать и отправить коллеге
        st.query_params[THEORY_QUERY] = choice
    m = METHOD_BY_ROLE[choice]

    st.subheader(f"{m.short} — {m.name}")
    _section("Что измеряет", m.measures)
    st.image(str(data_path(f"theory/{m.figure}")), **ui_theme.STRETCH)
    _section("Как устроено измерение", m.principle)
    _section("Физический смысл", m.physics)
    st.markdown("**Математика**")
    for f in m.math:
        st.latex(f.tex)
        st.caption(f.note)
    _section("Как читать кривую", m.reading)
    st.markdown(f"**{m.table_caption}**")
    st.table(pd.DataFrame(m.table, columns=["Порода, пласт", "Значение"]), hide_index=True, **ui_theme.STRETCH)
    st.markdown("**Ограничения и поправки**")
    st.markdown("\n".join(f"- {t}" for t in m.limits))
    st.info(m.use)

    with st.expander("Петрофизика в программе: формулы вкладки «Петрофизика»"):
        st.markdown("Параметры — одни на все скважины; результат — черновик, который проверяет геолог. "
                    "Подписи в скобках — как поля называются на странице «Корреляция скважин».")
        for name, tex, where in PETRO:
            st.markdown(f"**{name}**")
            st.latex(tex)
            st.caption(where)


__all__ = ["render"]
