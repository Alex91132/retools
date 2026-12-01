# -*- coding: utf-8 -*-
"""Числа в руководстве должны совпадать с тем, что считает код.

Документация уже разъезжалась с кодом (277,6 против 268,1 в тесте интерфейса).
Этот тест держит примеры USER_GUIDE привязанными к расчёту.
"""

from __future__ import annotations

import statistics
from pathlib import Path

import pytest

from retools.completion import plan
from retools.forecast import forecast
from retools.resources import data_path
from retools.rigis_io import load_project

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "USER_GUIDE.md"

COMMON = dict(months=60, vrr=0.8, k_oper=0.95, q_min=5.0, wc_max=98.0, displacement="bl",
              crossflow=True, trans_mult=1.0, owc_tvd=1625.0)


@pytest.fixture(scope="module")
def runs():
    case, obj, pal = load_project(data_path("rigis_4210H_project.json"))
    comp = plan(case, obj, pal, max_wc=5.0, crossflow=True, owc_tvd=1625.0)
    down = forecast([case], obj, pal, [comp], comp.l_total, bottom_share=1.0, **COMMON)
    side = forecast([case], obj, pal, [comp], comp.l_total, bottom_share=0.0, **COMMON)
    deep = forecast([case], obj, pal, [comp], comp.l_total, bottom_share=1.0,
                    p_wf_min=30.0, **COMMON)
    return dict(comp=comp, down=down, side=side, deep=deep)


def _guide_text() -> str:
    return GUIDE.read_text(encoding="utf-8")


def test_cone_numbers_in_guide_are_reproducible(runs):
    """132 вскрытых среза, 89 выше Дитца, медиана 1,9, максимум 14 — как в разделе о «конусе»."""
    down = runs["down"]
    info = down.slice_info
    opened = down.opened
    unstable = [info[k] for k in opened
                if info.get(k, {}).get("flux_w", 0) > info.get(k, {}).get("q_crit_w", float("inf"))]
    ratios = [info[k]["flux_w"] / info[k]["q_crit_w"] for k in opened
              if info.get(k, {}).get("q_crit_w")]

    assert len(opened) == 132
    assert len(unstable) == 89
    assert round(statistics.median(ratios), 1) == 1.9
    assert round(max(ratios)) == 14

    text = _guide_text()
    for token in ("132", "89", "1,9", "14", "13,6", "28,1", "272,6", "268,1"):
        assert token in text, token


def test_forecast_numbers_in_guide_are_reproducible(runs):
    down, side, deep = runs["down"], runs["side"], runs["deep"]
    m_down, m_side, m_deep = down.months[-1], side.months[-1], deep.months[-1]

    assert m_down.cum_oil == pytest.approx(272.6, abs=0.05)
    assert m_side.cum_oil == pytest.approx(268.1, abs=0.05)
    assert m_down.water_cut == pytest.approx(13.6, abs=0.05)
    assert m_side.water_cut == pytest.approx(28.1, abs=0.05)
    assert m_deep.cum_oil == pytest.approx(450.4, abs=0.05)
    assert len(deep.months) == 52
    assert m_deep.water_cut == pytest.approx(91.1, abs=0.1)
    water_down = m_down.cum_liq - m_down.cum_oil / 0.9
    water_deep = m_deep.cum_liq - m_deep.cum_oil / 0.9
    assert water_down == pytest.approx(22.6, abs=0.1)
    assert water_deep == pytest.approx(199.3, abs=0.1)

    text = _guide_text()
    for token in ("272,6", "22,6", "13,6", "268,1", "28,1", "450,4", "199,3", "52 месяца", "91 %"):
        assert token in text, token
