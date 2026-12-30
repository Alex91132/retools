# -*- coding: utf-8 -*-
"""Справочник методов ГИС: содержание полное и цельное, схемы лежат в пакете, страница
выполняется для каждого метода. Содержимое — gis_theory.py; тесты без Streamlit идут в любом CI."""
from __future__ import annotations

from pathlib import Path

import pytest

from retools import gis_theory
from retools.correlation.petro import VSH_MODELS
from retools.correlation.well import ROLES
from retools.resources import data_path

ROOT = Path(__file__).resolve().parents[1]


def test_methods_follow_roles_and_hints_cover_them():
    assert tuple(m.role for m in gis_theory.METHODS) == tuple(ROLES)
    assert tuple(gis_theory.METHOD_BY_ROLE) == tuple(ROLES)
    assert set(gis_theory.HINTS) == set(ROLES)
    assert all(10 < len(h) < 220 for h in gis_theory.HINTS.values())


@pytest.mark.parametrize("method", gis_theory.METHODS, ids=lambda m: m.role)
def test_method_sections_are_filled(method):
    for name in ("short", "name", "measures", "principle", "physics", "reading", "use", "figure", "table_caption"):
        value = getattr(method, name)
        assert isinstance(value, str) and value.strip(), f"{method.role}: пусто «{name}»"
    assert len(method.measures) > 40 and len(method.principle) > 150 and len(method.physics) > 150
    assert len(method.math) >= 3 and method.limits and len(method.table) >= 3
    for row in method.table:
        assert len(row) == 2 and all(isinstance(x, str) and x.strip() for x in row), row


@pytest.mark.parametrize("method", gis_theory.METHODS, ids=lambda m: m.role)
def test_formulas_are_balanced(method):
    for f in method.math:
        assert f.tex.count("{") == f.tex.count("}"), f.tex
        assert f.tex.count(r"\left") == f.tex.count(r"\right"), f.tex
        assert "$" not in f.tex, f"формула без обрамления $$: {f.tex}"
        assert f.note.strip(), f.tex


def test_petro_formulas_name_every_shale_model():
    names = [name for name, _, _ in gis_theory.PETRO]
    assert len(gis_theory.PETRO) >= 8
    for key, words in (("linear", "линейная"), ("larionov_young", "молодые"), ("larionov_old", "древние"),
                       ("stieber", "Стибер")):
        assert any(words in name for name in names), (key, VSH_MODELS[key])
    for name, tex, where in gis_theory.PETRO:
        assert tex.count("{") == tex.count("}") and where.strip(), name


@pytest.mark.parametrize("method", gis_theory.METHODS, ids=lambda m: m.role)
def test_figure_is_in_the_package(method):
    path = data_path(f"theory/{method.figure}")
    head = path.read_bytes()[:200]
    assert b"<svg" in head or b"<?xml" in head, path
    assert path.stat().st_size > 10_000


def test_page_address_matches_navigation():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert f'url_path="{gis_theory.THEORY_PAGE}"' in app
    assert "ui_theory.render()" in app
    ui = (ROOT / "src" / "retools" / "ui_correlation.py").read_text(encoding="utf-8")
    assert "from .gis_theory import HINTS, THEORY_PAGE, THEORY_QUERY" in ui


def test_theory_page_renders_every_method():
    pytest.importorskip("streamlit")
    pytest.importorskip("plotly")
    from streamlit.testing.v1 import AppTest

    for m in gis_theory.METHODS:
        at = (AppTest.from_string(f"from retools.ui_theory import render\nrender({m.role!r})", default_timeout=120)
              .run())
        assert not at.exception, [e.value for e in at.exception]
        assert f"{m.short} — {m.name}" in [h.value for h in at.subheader]
        assert len(at.image) == 1
        assert len(at.latex) == len(m.math) + len(gis_theory.PETRO)
        assert len(at.table) == 1 and len(at.radio) == 1
        assert not [x for x in at.markdown if "Traceback" in x.value]


def test_theory_page_default_is_the_first_method_and_unknown_is_ignored():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    for arg in ("None", "'нет-такой-роли'"):
        at = AppTest.from_string(f"from retools.ui_theory import render\nrender({arg})", default_timeout=120).run()
        assert not at.exception, [e.value for e in at.exception]
        assert any(gis_theory.METHODS[0].name in h.value for h in at.subheader)


def test_correlation_page_links_to_theory_from_the_curve_block():
    pytest.importorskip("streamlit")
    pytest.importorskip("plotly")
    pytest.importorskip("matplotlib")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_string("from retools.ui_correlation import render\nrender()", default_timeout=300).run()
    at = [b for b in at.button if "Демо" in b.label][0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    links = [x.value for x in at.markdown if gis_theory.THEORY_PAGE in x.value]
    assert len(links) == 1, links
    for role in ROLES:
        assert f"./{gis_theory.THEORY_PAGE}?{gis_theory.THEORY_QUERY}={role}" in links[0], role
    role_boxes = [s for s in at.selectbox if s.label.startswith(tuple(f"{r} (" for r in ("ГК", "УЭС", "НК", "ПЛ", "АК", "ПС", "ДС")))]
    assert len(role_boxes) == len(ROLES) * 3                                         # три скважины демо
    assert all(s.proto.help for s in role_boxes)                                     # подсказка «что измеряет» у каждого селектора роли
