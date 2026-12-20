# -*- coding: utf-8 -*-
"""Отрисовка схемы двумя библиотеками: plotly (интерактив, отбивка кликом) и matplotlib
(PNG, SVG, PDF в настоящем масштабе листа).

Обе — необязательные (extra [plot]); там, где они не установлены (CI), тесты пропускаются,
как в test_ui_smoke.py. Сама раскладка от них не зависит — она проверена в test_correlation_panel.py.
"""
import io
import json
import math

import numpy as np
import pytest

from retools.correlation import Scheme, Top, build_panel, demo_tops, demo_wells

pytest.importorskip("plotly")
pytest.importorskip("matplotlib")

from retools.correlation.render_mpl import FOOTER_PT, HEADER_PT, MARGIN_CM, TRACK_CM  # noqa: E402
from retools.correlation.render_mpl import figure as mpl_figure  # noqa: E402
from retools.correlation.render_mpl import image_bytes, save_image, scale_to_mm  # noqa: E402
from retools.correlation.render_plotly import GRIP_PX, PICK_COLS, PICK_HIT_PX, PICK_STEP  # noqa: E402
from retools.correlation.render_plotly import drag_from_selection  # noqa: E402
from retools.correlation.render_plotly import figure as plotly_figure  # noqa: E402
from retools.correlation.render_plotly import survey_figure  # noqa: E402


@pytest.fixture(scope="module")
def panel():
    return build_panel(demo_wells(), demo_tops())


@pytest.fixture(scope="module")
def variant():
    """Второй вариант схемы: кровля Ю2 отбита на 4 м ниже в первых двух скважинах и на 5 м выше в третьей."""
    tops = [Top("Демо-101", "Ю2 кровля", 2456.0), Top("Демо-102", "Ю2 кровля", 2920.0), Top("Демо-103", "Ю2 кровля", 4160.1)]
    return build_panel(demo_wells(), demo_tops(), variants=[(Scheme("вариант", ["Ю2 кровля"], tops), "")])


def _close(fig):
    import matplotlib.pyplot as plt
    plt.close(fig)


# --- plotly: интерактивная схема --------------------------------------------------------------


def test_plotly_figure_follows_layout(panel):
    """Заливки, линии, рамки и подписи переходят в фигуру один к одному; глубина растёт вниз."""
    fig = plotly_figure(panel)
    assert len(fig.data) == len(panel.areas) + len(panel.lines)
    assert fig.data[0].fill == "toself" and fig.data[0].hoverinfo == "skip"
    hover = [t for ln in fig.data[len(panel.areas):] if ln.text for t in ln.text]
    assert hover and all("MD" in t for t in hover)                       # всплывающая подпись: значение и глубина
    assert fig.layout.yaxis.range == pytest.approx([panel.d1, panel.d0])
    assert fig.layout.xaxis.range[0] < 0 < panel.width < fig.layout.xaxis.range[1]
    assert len(fig.layout.shapes) == len(panel.boxes)
    assert len(fig.layout.annotations) == len(panel.texts) + len(panel.headers) + len(panel.footers)
    assert fig.layout.dragmode == "zoom" and fig.layout.clickmode == "event" and not fig.layout.xaxis.visible
    assert any("Демо-102" in a["text"] for a in json.loads(fig.to_json())["layout"]["annotations"])   # JSON фигуры — так она уходит в браузер
    top = next(a for a in fig.layout.annotations if a.text == "<b>Ю1 подошва</b>")
    assert top.yanchor == "bottom" and top.bgcolor == "rgba(255,255,255,0.8)"   # подпись пласта — над линией, с подложкой
    feet = [a for a in fig.layout.annotations if a["yref"] == "paper" and a["yshift"] == -3]
    assert [a["xanchor"] for a in feet] == [t.anchor for t in panel.footers]     # шкалы кривых — с прижатием, как в раскладке


def test_plotly_height_scales_with_depth(panel):
    """Высота по числу метров на пиксель, но не меньше 540 и не больше 1820 px — иначе лист не пролистать."""
    span = panel.d1 - panel.d0
    assert plotly_figure(panel, px_per_m=4.0).layout.height == int(span * 4.0) + 120
    deep = build_panel(demo_wells(), demo_tops(), scale="md")           # наклонные скважины по MD — интервал 2 км
    assert plotly_figure(deep, px_per_m=1.0).layout.height == 1700 + 120
    small = build_panel(demo_wells(), depth_range=(2470.0, 2480.0))
    assert plotly_figure(small, px_per_m=2.0).layout.height == 420 + 120


def test_plotly_pick_layer(panel):
    """В режиме отбивки в колонку глубины каждой скважины кладётся сетка прозрачных маркеров:
    без них щелчок по пустому месту не выделяет точку, а Streamlit знает только выделения."""
    fig = plotly_figure(panel, pick_mode=True)
    pickers = fig.data[len(panel.areas) + len(panel.lines):]
    assert [t.name for t in pickers] == [f"выбор: {w.name}" for w in panel.wells]
    assert fig.layout.dragmode == "zoom" and fig.layout.clickmode == "event+select"   # перетаскивание осталось увеличением
    for tr, wf in zip(pickers, panel.wells):
        xs, ys = np.asarray(tr.x, dtype=float), np.asarray(tr.y, dtype=float)
        lo, hi = wf.dmap.well.logged
        d_lo, d_hi = wf.dmap.d(np.array([lo, hi]))
        assert ys.min() == pytest.approx(d_lo, abs=0.25) and ys.max() == pytest.approx(d_hi, abs=0.25)   # весь записанный интервал
        n_rows = math.floor(((d_hi - d_lo) + PICK_STEP / 2) / PICK_STEP + 1e-6) + 1
        assert len(np.unique(np.round(ys, 6))) == n_rows                                      # ряд через 25 см глубины
        assert len(np.unique(xs)) == PICK_COLS and np.all((xs >= wf.u_depth[0]) & (xs <= wf.u_depth[1]))
        assert tr.marker.color == "rgba(0,0,0,0)" and tr.hoverinfo == "none"   # прозрачный цвет: opacity=0 и «skip» plotly не видит
        bias = PICK_HIT_PX / 3.2 - PICK_STEP / 2
        assert np.allclose(tr.customdata, ys - bias)                          # номинальная глубина с компенсацией радиуса захвата


def test_plotly_variant_is_dashed(variant):
    dashed = [ln for ln in variant.lines if ln.dash]
    assert len(dashed) == 1 and dashed[0].meta["name"] == "Ю2 кровля"
    traces = plotly_figure(variant).data[len(variant.areas):len(variant.areas) + len(variant.lines)]
    (hit,) = [t for t in traces if t.line.dash != "solid"]
    assert hit.line.dash == "dash" and hit.line.color != dashed[0].meta.get("color") and len(hit.y) == 6   # по две точки на скважину
    assert (np.diff(hit.y)[0::2] == 0).all()                                            # в каждой скважине линия горизонтальна


def test_plotly_drag_mode(panel, variant):
    """Режим переноса кровли: на каждой линии кровли основного варианта — держатель (у правого края своей скважины,
    на глубине отбивки), а рамка перетаскивания приходит событием выбора вместо увеличения."""
    fig = plotly_figure(panel, drag_mode=True)
    (grips,) = fig.data[len(panel.areas) + len(panel.lines):]
    assert grips.name == "кровли: держатели" and grips.hoverinfo == "text" and grips.marker.size == GRIP_PX
    assert len(grips.x) == len(demo_tops().tops) == 12
    assert fig.layout.dragmode == "select" and fig.layout.selectdirection == "d" and fig.layout.clickmode == "event"
    assert plotly_figure(panel).layout.dragmode == "zoom"                        # в просмотре рамка остаётся увеличением
    depths = {(t.well, round(float(panel.well(t.well).dmap.d(np.array([t.md]))[0]), 3)) for t in demo_tops().tops}
    for x, y, tip in zip(grips.x, grips.y, grips.text):
        wf = panel.well(panel.well_at(float(x)))
        assert wf.u1 - 0.3 < x < wf.u1 and wf.name in tip                        # у правого края своей скважины
        assert (wf.name, round(float(y), 3)) in depths and "тяните" in tip         # на глубине отбивки, с подсказкой
    (dashed,) = plotly_figure(variant, drag_mode=True).data[len(variant.areas) + len(variant.lines):]
    assert len(dashed.x) == len(demo_tops().tops)                                # кровля наложенного варианта — не здесь


def test_drag_from_selection(panel):
    """Рамка перетаскивания → скважина и глубины нажатия и отпускания: рамка (box) при движении с дрожью по
    горизонтали и контур (lasso) строго вертикального движения; между скважинами тянуть нельзя."""
    wf = panel.wells[1]
    u = sum(wf.u_depth) / 2 + 0.3
    box = {"selection": {"points": [], "box": [{"xref": "x", "yref": "y", "x": [u, u + 0.05], "y": [2466.0, 2476.0]}], "lasso": []}}
    assert drag_from_selection(box, panel) == ("Демо-102", 2466.0, 2476.0)
    path = {"selection": {"points": [], "box": [], "lasso": [{"xref": "x", "yref": "y", "x": [u] * 4,
                                                              "y": [2476.0, 2466.0, 2466.0, 2476.0]}]}}
    assert drag_from_selection(path, panel) == ("Демо-102", 2476.0, 2466.0)
    assert drag_from_selection({"selection": {"points": [], "box": [], "lasso": []}}, panel) is None   # рамки не было
    assert drag_from_selection(None, panel) is None
    gap = (panel.wells[0].u1 + panel.wells[1].u0) / 2
    across = {"selection": {"box": [{"x": [u, gap], "y": [2466.0, 2476.0]}], "lasso": []}}
    with pytest.raises(ValueError, match="в пределах одной скважины"):
        drag_from_selection(across, panel)


def test_survey_figure_keeps_dls_in_angle_plot():
    """Проверка инклинометрии: DLS — на правой оси графика углов (а не поверх ствола), оси накрывают данные,
    у вертикальной скважины нулевые линии не прячутся под осями."""
    wells = demo_wells()
    for w in wells:
        traj = w.traj
        fig = survey_figure(traj, w.name)
        path, angle, dls = fig.data
        assert (path.xaxis, path.yaxis, angle.xaxis, angle.yaxis, dls.xaxis, dls.yaxis) == ("x", "y", "x2", "y2", "x2", "y3")
        lay = fig.layout
        assert lay.yaxis3.overlaying == "y2" and lay.yaxis3.anchor == "x2" and lay.yaxis.autorange == "reversed"
        dep = traj.departure(traj.md)
        assert lay.xaxis.range[0] <= 0 and lay.xaxis.range[1] - dep.max() >= 10.0 - 1e-9   # поле справа и слева
        assert lay.yaxis2.range == (0.0, max(10.0, float(traj.incl.max()) * 1.1))
        assert np.array_equal(dls.y[1:], traj.dls(), equal_nan=True) and np.isnan(dls.y[0])   # первая точка — пустая
        assert lay.yaxis3.range == (0.0, max(6.0, float(np.nanmax(traj.dls())) * 1.1))
    vertical = survey_figure(wells[0].traj)
    assert vertical.layout.xaxis.range == (-10.0, 10.0) and vertical.layout.yaxis2.range == (0.0, 10.0)


# --- matplotlib: картинка для отчёта ----------------------------------------------------------


def test_sheet_scale(panel):
    """Лист «1:200» — 5 мм на метр: высота поля схемы и ширина дорожек точно в сантиметрах."""
    assert scale_to_mm("1:200") == pytest.approx(5.0) and scale_to_mm("1:500") == 2.0 and scale_to_mm("200") == 5.0
    for bad in ("масштаб", "1:0", "1:-200"):
        with pytest.raises(ValueError, match="масштаб задаётся"):
            scale_to_mm(bad)
    fig = mpl_figure(panel, scale="1:200", title="Разрез")
    width_in, height_in = fig.get_size_inches()
    depth_cm = (panel.d1 - panel.d0) * 0.5
    assert width_in * 2.54 == pytest.approx(panel.width * TRACK_CM + 2 * MARGIN_CM)
    assert height_in * 2.54 == pytest.approx(depth_cm + 2 * MARGIN_CM + (HEADER_PT + FOOTER_PT) / 72 * 2.54)
    (ax,) = fig.axes
    assert ax.get_position().height * height_in * 2.54 == pytest.approx(depth_cm, rel=1e-3)
    assert ax.get_position().width * width_in * 2.54 == pytest.approx(panel.width * TRACK_CM, rel=1e-3)
    assert ax.get_ylim() == pytest.approx([panel.d1, panel.d0]) and not ax.axison
    assert len(ax.lines) == len(panel.lines)
    kinds = [type(p).__name__ for p in ax.patches]
    assert kinds.count("Rectangle") == len(panel.boxes) and kinds.count("Polygon") == len(panel.areas)
    assert len(ax.texts) == len(panel.texts) + len(panel.headers) + len(panel.footers)
    assert [t.get_text() for t in fig.texts] == ["Разрез", panel.scale.title]
    _close(fig)


def test_matplotlib_variant_is_dashed(variant):
    fig = mpl_figure(variant, height_cm=10.0)
    (ax,) = fig.axes
    dashed = [ln for ln in ax.lines if ln.get_linestyle() == "--"]
    assert len(dashed) == 1 and len(dashed[0].get_ydata()) == 6 and [t.get_text() for t in fig.texts] == [variant.scale.title]
    _close(fig)


def test_links_are_dotted_in_both_renderers():
    """Линии связи (результат сопоставления) точечные и в интерактивной схеме, и в листе; наведение поясняет соответствие."""
    links = [("Демо-101", "Демо-102", [(2452.0, 2911.4), (2473.0, 2941.5), (2499.5, 2974.1)])]
    with_links = build_panel(demo_wells(), demo_tops(), links=links)
    assert len(with_links.links) == 3
    fig = plotly_figure(with_links)
    assert len(fig.data) == len(with_links.areas) + len(with_links.lines)
    dotted = [t for t in fig.data[len(with_links.areas):] if t.line.dash == "dot"]
    assert len(dotted) == 3 and all(list(t.text) == [t.text[0]] * 2 for t in dotted)
    assert [t.text[0] for t in dotted] == ["связь: Демо-101 MD 2452.0 ↔ Демо-102 MD 2911.4",
                                           "связь: Демо-101 MD 2473.0 ↔ Демо-102 MD 2941.5",
                                           "связь: Демо-101 MD 2499.5 ↔ Демо-102 MD 2974.1"]
    mpl = mpl_figure(with_links, height_cm=10.0)
    (ax,) = mpl.axes
    assert sum(ln.get_linestyle() == ":" for ln in ax.lines) == 3 and not any(ln.get_linestyle() == "--" for ln in ax.lines)
    _close(mpl)


@pytest.mark.parametrize("fmt,magic", [("png", b"\x89PNG\r\n\x1a\n"), ("svg", b"<?xml"), ("pdf", b"%PDF")])
def test_image_bytes(panel, tmp_path, fmt, magic):
    data = image_bytes(panel, fmt=fmt, height_cm=12.0, dpi=100)
    assert data.startswith(magic) and len(data) > 2000
    out = save_image(panel, tmp_path / f"схема.{fmt}", height_cm=12.0, dpi=100)
    assert out.exists() and out.read_bytes().startswith(magic)
    with pytest.raises(ValueError, match="не поддерживается"):
        image_bytes(panel, fmt="gif")


def test_png_size_matches_sheet(panel):
    """Пиксели картинки соответствуют листу: поля не обрезаются, иначе изменится масштаб печати."""
    from matplotlib.image import imread
    img = imread(io.BytesIO(image_bytes(panel, fmt="png", height_cm=12.0, dpi=100)))
    fig = mpl_figure(panel, height_cm=12.0)
    w_in, h_in = fig.get_size_inches()
    _close(fig)
    assert abs(img.shape[0] - h_in * 100) <= 1 and abs(img.shape[1] - w_in * 100) <= 1


def test_svg_keeps_text(panel):
    """В SVG подписи остаются текстом (не кривыми): кровли и имена скважин ищутся, копируются и правятся."""
    import xml.etree.ElementTree as ET

    svg = image_bytes(panel, fmt="svg", height_cm=12.0)
    assert b"<svg" in svg[:600]
    tag = "{http://www.w3.org/2000/svg}text"
    texts = ["".join(e.itertext()) for e in ET.fromstring(svg).iter(tag)]
    assert len(texts) == len(panel.texts) + len(panel.headers) + len(panel.footers) + 1   # все подписи и заголовок листа
    assert "Демо-103" in texts and "Ю1 подошва" in texts and "MD | TVD" in texts and panel.scale.title in texts
