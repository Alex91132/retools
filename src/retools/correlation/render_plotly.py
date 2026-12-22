# -*- coding: utf-8 -*-
"""Интерактивная схема на plotly: одна пара осей (u — по горизонтали, d — по вертикали, растёт вниз).

Линии, заливки и подписи уже посчитаны в panel.py — здесь только отрисовка и
всплывающие подписи со значениями кривых.

Отбивка кровли кликом. Streamlit передаёт на сервер только событие plotly_selected, а plotly
выделяет щелчком только маркеры — точки линий (кривых, ствола) не выделяются, и щелчок по линии
не выделяет ничего. Поэтому в режиме отбивки на каждой скважине лежит слой прозрачных маркеров
(pick_points): ряды через пиксель по всей высоте схемы в нескольких колонках и маркеры вдоль кривых,
ствола и линий связи. Наведение ищет ближайший маркер без ограничения по расстоянию
(hoverdistance=-1), а наведение на сами линии в этом режиме выключено: при равной близости plotly
берёт более поздний слой, и иначе точка линии отбирала бы щелчок у маркера. Маркеры нельзя делать
невидимыми через opacity=0 или hoverinfo="skip" — plotly перестаёт их видеть. Перетаскивание
остаётся увеличением и в режиме отбивки.

Как plotly выбирает маркер под курсором (по его исходникам): дистанция — расстояние до центра
маркера минус 3 px, и все маркеры ближе 3 px одинаково близки; из равных побеждает нарисованный
последним, то есть самый нижний ряд в радиусе 3 px (маркеры линий идут после сетки — на кривой
побеждают они). Дальше 3 px — ближайший. Щелчок выделяет тот же маркер, что и подпись при
наведении. Отсюда выбранный маркер лежит от 3 px выше до 3 px ниже курсора: за глубину курсора
берётся середина этого промежутка, и маркер несёт в customdata готовый MD кровли — тот же MD
написан в подписи, так что кровля встаёт ровно туда, что было обещано.

Перенос кровли мышкой — отдельный режим (drag_mode): линию кровли тянут до нужной глубины, и рамка
перетаскивания приходит тем же событием plotly_selected (drag_from_selection). На одной схеме с отбивкой
кликом он не совмещается: Streamlit выключает выделение точки щелчком, как только график переведён в
режим выделения рамкой, — поэтому режимы выбирает переключатель «Работа со схемой» на странице.
"""

from __future__ import annotations

import math

import numpy as np

from .panel import LINK_COLOR, TOP_COLOR, Panel, WellFrame
from .well import ROLE_TITLE, ROLE_UNIT

PICK_STEP = 0.25                              # минимальный шаг рядов слоя отбивки по глубине схемы, м
PICK_ROW_PX = 1.0                             # ряд — не чаще чем раз в пиксель: чаще глаз не различит
PICK_COL_U = 1.3                              # колонки слоя отбивки через столько единиц u: наведение берёт ближайший маркер
PICK_MAX_POINTS = 12000                       # маркеров на скважину не больше: иначе ряды реже (отрисовка в браузере замедляется)
PICK_SIZE = 3                                 # размер маркера, px
PICK_NEAR_PX = 3                              # радиус, в котором plotly считает маркеры одинаково близкими
PICK_EMPTY = 1                                # второй столбец customdata пустого ряда: уровень вне каротажа — кровля не ставится
PICK_EMPTY_TIP = "Вне записанного интервала каротажа — кровля здесь не ставится"
GRIP_PX = 9                                   # держатель на линии кровли в режиме переноса, px
GRIP_U = 0.12                                 # его отступ от правого края скважины, единиц u: там линия ничем не занята
# Перенос кровли мышкой: кровля ищется не дальше DRAG_GRAB_PX от глубины, где нажали кнопку, а движение
# меньше DRAG_MIN_PX по вертикали считается дрожью руки — кровля остаётся на месте.
DRAG_GRAB_PX = 6
DRAG_MIN_PX = 3


def _go():
    try:
        import plotly.graph_objects as go
    except ImportError as e:                  # plotly — необязательная зависимость (extra [plot])
        raise ImportError("для интерактивной схемы нужен plotly: pip install \"retools[plot]\"") from e
    return go


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha:.2f})"


def _hover(line) -> list[str] | None:
    m = line.meta
    if not m:
        return None
    if m.get("text"):                           # готовая подпись на всю линию (линии связи)
        return [m["text"]] * len(line.u)
    md = np.asarray(m.get("md"), dtype=float)
    if "values" not in m:
        return None
    tvd = np.asarray(m.get("tvd", np.full(len(md), np.nan)), dtype=float)
    v = np.asarray(m["values"], dtype=float)
    out = []
    for a, b, x in zip(md, tvd, v):
        val = f"{x:.4g}" if math.isfinite(x) else "—"
        tv = f" · TVD {b:.1f} м" if math.isfinite(b) else ""
        out.append(f"{m.get('curve', m.get('name', ''))}: {val} {m.get('unit', '')}<br>MD {a:.1f} м{tv}"
                   if m.get("unit") else f"{m.get('name', '')}: {val} м<br>MD {a:.1f} м{tv}")
    return out


def figure(panel: Panel, pick_mode: bool = False, px_per_m: float = 3.2, title: str = "", drag_mode: bool = False):
    """Figure plotly по раскладке. pick_mode — отбивка кровли кликом (слой выбора), drag_mode — перенос
    кровли мышкой (держатели на линиях и рамка перетаскивания)."""
    go = _go()
    fig = go.Figure()
    span = panel.d1 - panel.d0
    px_per_m = min(max(span * px_per_m, 420.0), 1700.0) / span   # фактические пиксели на метр — высота схемы ограничена
    if pick_mode:                             # слой отбивки первым: при равной близости plotly берёт более поздний слой
        marker = dict(size=PICK_SIZE, color="rgba(0,0,0,0)")
        for wf in panel.wells:
            pts = pick_points(panel, wf, px_per_m) if wf.dmap is not None else None
            if pts is None:
                continue
            main, blank = pts
            common = dict(mode="markers", selected=dict(marker=dict(opacity=0.0)), showlegend=False, name=wf.name)
            if len(blank["u"]):                # ряды вне записанного интервала каротажа: щелчок по ним ничего не ставит
                fig.add_trace(go.Scatter(x=blank["u"], y=blank["d"], customdata=blank["md"],
                                         hovertemplate=PICK_EMPTY_TIP + "<extra>%{fullData.name}</extra>", marker=marker,
                                         **common))
            fig.add_trace(go.Scatter(x=main["u"], y=main["d"], customdata=main["md"], text=main["text"],
                                     hovertemplate="Кровля: MD %{customdata[0]:.1f} м%{text}<extra>%{fullData.name}</extra>",
                                     marker=marker, **common))
    for a in panel.areas:
        fig.add_trace(go.Scatter(x=a.u, y=a.d, mode="lines", fill="toself", fillcolor=_rgba(a.color, a.alpha),
                                 line=dict(width=0), hoverinfo="skip", showlegend=False))
    for ln in panel.lines:
        fig.add_trace(go.Scatter(x=ln.u, y=ln.d, mode="lines", line=dict(color=ln.color, width=ln.width * 0.9,
                                                                         dash=ln.dash or "solid"),
                                 hoverinfo="skip" if pick_mode else "text", text=None if pick_mode else _hover(ln),
                                 showlegend=False, connectgaps=False))
    if drag_mode:                             # режим переноса: держатели на линиях кровлей основного варианта
        xs, ys, tips = [], [], []
        for ln in panel.lines:
            m = ln.meta or {}
            if not m.get("top") or ln.dash:  # пунктир — наложенный вариант, его кровли здесь не двигают
                continue
            for i in range(0, len(ln.u), 2):  # линия — по две точки на скважину: (левый край, глубина), (правый край, глубина)
                wf = panel.well(m["well"][i])
                xs.append(wf.u1 - GRIP_U)
                ys.append(ln.d[i])
                tips.append(f"«{m['name']}», {wf.name}: MD {m['md'][i]:.1f} м<br>тяните линию, чтобы переставить")
        if xs:
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="markers", hoverinfo="text", text=tips, showlegend=False,
                                     marker=dict(size=GRIP_PX, color=TOP_COLOR, line=dict(width=1.5, color="#ffffff")),
                                     name="кровли: держатели"))
    fig.update_layout(
        template="plotly_white", margin=dict(l=10, r=10, t=70, b=50),
        height=int(span * px_per_m) + 120,
        hovermode="closest", hoverdistance=-1 if pick_mode else 30,   # отбивка: ближайший маркер находится из любого места скважины
        xaxis=dict(range=[-0.03, panel.width + 0.03], visible=False, fixedrange=True, zeroline=False),
        yaxis=dict(range=[panel.d1, panel.d0], visible=False, zeroline=False),
        dragmode="select" if drag_mode else "zoom",   # zoom: выделение прямоугольником не нужно, клик и так выделяет
        selectdirection="d",                         # рамка перетаскивания — как нарисовали, а не на всю ширину схемы
        clickmode="event+select" if pick_mode else "event",
        newselection=dict(line=dict(color="#b33a1f", width=1, dash="dot")),
        title=title or None,
    )
    for b in panel.boxes:
        fig.add_shape(type="rect", x0=b.u0, x1=b.u1, y0=b.d0, y1=b.d1, line=dict(color=b.color, width=1),
                      fillcolor="rgba(0,0,0,0)", layer="above")
    ann = []
    for t in panel.texts:
        ann.append(dict(x=t.u, y=t.d, xref="x", yref="y", text=f"<b>{t.text}</b>" if t.bold else t.text, showarrow=False,
                        font=dict(size=t.size, color=t.color), xanchor=t.anchor, yanchor="bottom" if t.lift else "middle",
                        textangle=t.rot, yshift=2 if t.lift else 0,
                        bgcolor="rgba(255,255,255,0.8)" if t.halo else None, borderpad=1 if t.halo else 0))
    for t in panel.headers:                    # имена скважин — выше, названия дорожек — под ними
        ann.append(dict(x=t.u, y=1.0, xref="x", yref="paper", text=f"<b>{t.text}</b>" if t.bold else t.text,
                        showarrow=False, font=dict(size=t.size, color=t.color), xanchor=t.anchor,
                        yanchor="bottom", yshift=22 if t.bold else 5))
    for t in panel.footers:
        ann.append(dict(x=t.u, y=0.0, xref="x", yref="paper", text=t.text, showarrow=False,
                        font=dict(size=t.size, color=t.color), xanchor=t.anchor, yanchor="top", yshift=-3))
    for i, line in enumerate(panel.notes):        # легенда — строками под шкалами, от левого края схемы
        ann.append(dict(x=0, y=0, xref="paper", yref="paper", text=line, showarrow=False,
                        font=dict(size=9, color="#555555"), xanchor="left", yanchor="top", yshift=-19 - 14 * i))
    fig.update_layout(annotations=ann)
    return fig


def pick_points(panel: Panel, wf: WellFrame, px_per_m: float) -> tuple[dict, dict] | None:
    """Слой отбивки скважины — прозрачные маркеры, по щелчку на которые ставится кровля: (маркеры отбивки,
    пустые ряды); None — нет шкалы глубины.

    Маркеры лежат рядами через max(PICK_STEP, пиксель) по всей высоте схемы в PICK_COL_U колонок: наведение
    берёт ближайший маркер без ограничения по расстоянию, так что плотная сетка не нужна. Вдоль кривых,
    ствола и линий связи идут свои маркеры не чаще ряда — с тем же MD и второй строкой подписи, что
    у линии. Ряды вне записанного интервала каротажа — отдельные пустые маркеры: подпись говорит
    об этом, щелчок кровлю не ставит. Выбранный маркер лежит от PICK_NEAR_PX выше до PICK_NEAR_PX ниже
    курсора (см. в начале файла), поэтому за глубину курсора берётся середина этого промежутка; MD считается
    на ряду и интерполируется.

    Возвращает словари u, d, md, text: у маркеров отбивки md — MD кровли (уходит в customdata), text —
    вторая строка подписи (пустая у сетки); у пустых рядов md — столбцы «0» и «PICK_EMPTY». Точки идут
    по возрастанию глубины, маркеры линий — после сетки: из одинаково близких plotly берёт последнего,
    и на кривой это её маркер.
    """
    cols = np.round(np.arange(wf.u0 + PICK_COL_U / 2, wf.u1 - PICK_COL_U / 2 + 1e-9, PICK_COL_U), 4)
    lines = [ln for ln in panel.lines if ((ln.meta or {}).get("values") is not None or (ln.meta or {}).get("text"))
             and panel.well_at(float(np.nanmedian(ln.u[np.isfinite(ln.u)]))) == wf.name]
    step = max(PICK_STEP, PICK_ROW_PX / px_per_m,
               (panel.d1 - panel.d0) * (len(cols) + len(lines)) / PICK_MAX_POINTS)      # маркеров на скважину — не больше лимита
    bias = PICK_NEAR_PX / 2 / px_per_m - step / 2
    rows = np.round(np.arange(panel.d0, panel.d1 + step / 2, step), 4)      # доли тысячной метра в JSON не нужны
    logged = wf.dmap.d(np.array(wf.dmap.well.logged, dtype=float))
    lo, hi = float(np.nanmin(logged)), float(np.nanmax(logged))
    md_rows = wf.dmap.md_in_logged(rows - bias)
    empty = ~np.isfinite(md_rows) | (rows - bias < lo) | (rows - bias > hi)
    in_range = ~np.repeat(empty, len(cols))
    u, d = np.tile(cols, len(rows)), np.repeat(rows, len(cols))
    md = np.round(np.repeat(md_rows, len(cols)), 1)      # кровля ставится на 0,1 м — сразу с этой точностью
    text = np.full(len(d), "", dtype=object)
    live = rows[~empty]                           # пределы записанного интервала каротажа на шкале схемы
    top, bottom = (float(live[0]), float(live[-1])) if len(live) else (np.inf, -np.inf)
    along_u, along_d, along_md, along_text = [], [], [], []     # маркеры линий — по возрастанию глубины каждой
    for ln in lines:                             # кривые, ствол и линии связи — линии со своей подписью
        lu, ld = np.asarray(ln.u, dtype=float), np.asarray(ln.d, dtype=float)
        keep, last = [], -np.inf                  # вдоль линии — не чаще ряда
        for i in np.flatnonzero(np.isfinite(lu) & np.isfinite(ld) & (ld >= top) & (ld <= bottom)):
            if abs(ld[i] - last) >= step - 1e-9:
                keep.append(i)
                last = ld[i]
        if not keep:
            continue
        keep = np.asarray(keep)[np.argsort(ld[keep], kind="stable")]
        tips = _hover(ln)
        along_u.append(lu[keep])
        along_d.append(ld[keep])
        along_md.append(np.round(np.interp(ld[keep], rows, md_rows), 1))
        along_text.append(np.array([f"<br>{tips[i].split('<br>')[0]}" for i in keep], dtype=object))
    parts = (along_u, along_d, along_md)
    line_u, line_d, line_md = (np.concatenate(p) if p else np.array([]) for p in parts)
    line_text = np.concatenate(along_text) if along_text else np.array([], dtype=object)
    main = {"u": np.concatenate([u[in_range], line_u]), "d": np.concatenate([d[in_range], line_d]),
            "md": np.concatenate([md[in_range], line_md])[:, None],      # столбец: к нему обращается подпись %{customdata[0]}
            "text": np.concatenate([text[in_range], line_text])}
    n_blank = int((~in_range).sum())
    return main, {"u": u[~in_range], "d": d[~in_range], "md": np.tile([0.0, float(PICK_EMPTY)], (n_blank, 1))}


def _point_customdata(point: dict) -> list | None:
    """customdata точки события выбора — списком или None; Streamlit присылает элемент двумерного массива
    объектом «номер: значение», а в тестах событие задают списком или скаляром."""
    c = point.get("customdata")
    if c is None or c == "":
        return None
    if isinstance(c, dict):
        return [c[k] for k in sorted(c, key=int)]
    return list(c) if isinstance(c, (list, tuple)) else [c]


def pick_from_selection(event, panel: Panel) -> tuple[str, float] | None:
    """(скважина, MD) по событию выбора plotly или None — щелчка не было либо он пришёлся на пустой ряд.

    Годится любая выделенная точка: u даёт скважину, а MD берётся из customdata (маркеры слоя отбивки)
    или по координате d (прочие точки); если точек несколько — медиана. Из нескольких пересечений уровня
    (наклонный ствол) берётся первое в записанном интервале каротажа.
    """
    pts = [p for p in ((event or {}).get("selection") or {}).get("points", []) if p.get("y") is not None]
    if not pts:
        return None
    try:
        well = panel.well_at(float(pts[0]["x"]))
    except (TypeError, ValueError):
        return None
    if well is None:
        return None
    same = [p for p in pts if panel.well_at(float(p["x"])) == well]
    tagged, empty = [], False
    for p in same:
        c = _point_customdata(p)
        if c is None:
            continue
        if len(c) > 1 and c[1]:                   # пустой ряд: уровень вне записанного интервала каротажа
            empty = True
            continue
        tagged.append(float(c[0]))
    if tagged:
        return well, round(float(np.median(tagged)), 1)
    if empty:
        return None
    md = md_at_depth(panel, well, float(np.median([p["y"] for p in same])))
    return None if md is None else (well, round(md, 1))


def md_at_depth(panel: Panel, well: str, depth: float) -> float | None:
    """MD на глубине d шкалы или None: из нескольких пересечений уровня (наклонный ствол) — первое
    в записанном интервале каротажа, а вне интервала — ближайшее к его границе."""
    frame = panel.well(well)
    if frame.dmap is None:
        return None
    hit = frame.dmap.md_in_logged(np.array([float(depth)]))[0]
    return float(hit) if np.isfinite(hit) else None


def drag_from_selection(event, panel: Panel) -> tuple[str, float, float] | None:
    """(скважина, глубина нажатия, глубина отпускания) по рамке перетаскивания; None — рамки не было.

    Streamlit присылает рамку как box — две точки, нажатие и отпускание, — а если кнопку тянули
    строго по вертикали, рамка вырождается в контур и приходит как lasso: четыре угла, где первые
    две точки — те же нажатие и отпускание.
    """
    sel = (event or {}).get("selection") or {}
    shapes = sel.get("box") or sel.get("lasso") or []
    if not shapes:
        return None
    x = [float(v) for v in shapes[0]["x"][:2]]
    y = [float(v) for v in shapes[0]["y"][:2]]
    well = panel.well_at(x[0])
    if well is None or panel.well_at(x[1]) != well:
        raise ValueError("тяните кровлю в пределах одной скважины: нажмите на её линию и тяните до нужной глубины")
    return well, y[0], y[1]


def survey_figure(traj, name: str = ""):
    """Проверка инклинометрии: ствол (TVD от отхода) и зенитный угол с интенсивностью искривления.

    DLS — на правой оси второго графика, обе оси начинаются от нуля и накрывают данные
    (у вертикальной скважины нулевые линии остаются на виду).
    """
    from plotly.subplots import make_subplots

    go = _go()
    dl = np.full(len(traj.md), np.nan)
    dl[1:] = traj.dls()                       # первая точка — с чем сравнивать нечего
    fig = make_subplots(rows=1, cols=2, specs=[[{"secondary_y": False}, {"secondary_y": True}]],
                        subplot_titles=("Ствол: TVD от отхода", "Зенитный угол и DLS"))
    dep = traj.departure(traj.md)
    pad = max(float(dep.max()) * 0.03, 10.0)  # вертикальный ствол не должен прятаться под осью
    fig.add_trace(go.Scatter(x=dep, y=traj.tvd, mode="lines", name="ствол", customdata=np.column_stack([traj.md]),
                             hovertemplate="MD %{customdata[0]:.0f} м<br>TVD %{y:.1f} м<br>отход %{x:.0f} м"
                                           "<extra>" + name + "</extra>"), 1, 1)
    fig.add_trace(go.Scatter(x=traj.md, y=traj.incl, mode="lines", name="зенит, °"), 1, 2)
    fig.add_trace(go.Scatter(x=traj.md, y=dl, mode="lines", name="DLS, °/30 м"), 1, 2, secondary_y=True)
    fig.update_yaxes(autorange="reversed", title="TVD, м", row=1, col=1)
    fig.update_xaxes(title="отход, м", range=[-pad, float(dep.max()) + pad], row=1, col=1)
    fig.update_xaxes(title="MD, м", row=1, col=2)
    fig.update_yaxes(title="", range=[0.0, max(10.0, float(np.nanmax(traj.incl)) * 1.1)], row=1, col=2)
    fig.update_yaxes(title="DLS, °/30 м", showgrid=False, range=[0.0, max(6.0, float(np.nanmax(dl)) * 1.1)], secondary_y=True)
    return fig


MATCH_COLORS = ("#1f4e9c", "#c0621a")             # кривая-источник, кривая-цель


def match_figure(match, links: int = 40):
    """Сопоставление наглядно: слева кривая-источник, в середине кривая-цель как записана, справа цель после
    деформации (в глубинах источника). Между источником и целью — линии связи в зазоре, как на схеме:
    чем они наклоннее, тем сильнее разрез сдвинут или растянут.

    Все три — на общей шкале глубины источника и в общих пределах значений; кривые показаны
    в своих единицах, а сопоставлялись стандартизованные. links — сколько линий связи рисовать.
    """
    from plotly.subplots import make_subplots

    go = _go()
    t, unit = match.depth_title, ROLE_UNIT.get(match.role, "")
    fig = make_subplots(rows=1, cols=3, shared_yaxes=True, horizontal_spacing=0.05,
                        subplot_titles=(f"<b>{match.source}</b> — источник", f"<b>{match.target}</b> — как записана",
                                        f"<b>{match.target}</b> — после деформации"))
    hover = f"%{{x:.4g}} {unit}<br>{t} %{{y:.1f}} м<extra>%{{fullData.name}}</extra>"
    spec = dict(mode="lines", connectgaps=False, hovertemplate=hover)
    fig.add_trace(go.Scatter(x=match.x_raw, y=match.depth, name=match.source, line=dict(color=MATCH_COLORS[0]), **spec), 1, 1)
    fig.add_trace(go.Scatter(x=match.y_before, y=match.depth, name=f"{match.target}, до", line=dict(color=MATCH_COLORS[1]), **spec),
                  1, 2)
    fig.add_trace(go.Scatter(x=match.warped(match.y_raw), y=match.depth, name=f"{match.target}, после",
                             line=dict(color=MATCH_COLORS[1]), **spec), 1, 3)
    ii, jj = match.path[:, 0], match.path[:, 1]          # линии связи в зазоре между дорожками: глубина источника → глубина цели
    step = max(1, int(math.ceil((len(match.depth) - 1) / max(links, 1))))
    k = int(round(match.shift / match.step))
    shapes, tips, mid = [], [], []                       # у фигур plotly нет всплывающих подписей — для них невидимые точки
    for i in range(0, len(match.depth), step):
        j = jj[ii == i]
        if len(j) and 0 <= j[0] + k < len(match.y_before) and np.isfinite(match.y_before[j[0] + k]):
            d_t = float(match.depth[j[0]] + match.shift)
            shapes.append(dict(type="line", xref="paper", yref="y", x0=float(fig.layout.xaxis.domain[1]),
                               x1=float(fig.layout.xaxis2.domain[0]), y0=float(match.depth[i]), y1=d_t,
                               line=dict(color=LINK_COLOR, width=0.7)))
            tips.append(f"{match.source}: {t} {match.depth[i]:.1f} м ↔ {match.target}: {t} {d_t:.1f} м")
            mid.append((float(match.depth[i]) + d_t) / 2)
    finite = np.concatenate([v[np.isfinite(v)] for v in (match.x_raw, match.y_before) if np.isfinite(v).any()])
    pad = (float(finite.max()) - float(finite.min())) * 0.06 if len(finite) else 1.0
    if shapes:
        fig.add_trace(go.Scatter(x=[float(finite.max()) + pad] * len(mid), y=mid, mode="markers", name="связь",
                                 text=tips, hoverinfo="text", marker=dict(size=7, color="rgba(0,0,0,0)"), showlegend=False), 1, 1)
    for col in (1, 2, 3):
        fig.update_xaxes(range=[float(finite.min()) - pad, float(finite.max()) + pad] if len(finite) else None,
                         title=f"{ROLE_TITLE.get(match.role, match.role)}, {unit}" if unit else None, row=1, col=col,
                         showgrid=False)
    fig.update_yaxes(autorange="reversed", title=f"{t}, м", row=1, col=1)
    fig.update_layout(
        template="plotly_white", margin=dict(l=10, r=10, t=50, b=40), height=int(min(max((match.hi - match.lo) * 3.2, 420.0), 1100.0)),
        hovermode="closest", dragmode="zoom", showlegend=False, shapes=shapes,
        annotations=[dict(a.to_plotly_json(), font=dict(size=12, color=MATCH_COLORS[1] if n else MATCH_COLORS[0]))
                     for n, a in enumerate(fig.layout.annotations)])     # заголовки — в цвет своих кривых
    return fig


__all__ = ["figure", "match_figure", "pick_from_selection", "survey_figure"]
