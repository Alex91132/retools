# -*- coding: utf-8 -*-
"""Страница Streamlit «Корреляция скважин».

Сценарий: открыть кароттаж (.las) и инклинометрию (.dev) — из папки, файлами или
демо-примером → выбрать шкалу глубины и дорожки → отбить кровли пластов кликом по схеме
или в таблице → скачать картинку (PNG/SVG/PDF) и отметки (JSON/CSV).
Вариантов схемы может быть несколько: второй (другая интерпретация) рисуется пунктиром
поверх основного.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from . import ui_theme
from .correlation import (ROLES, ROLE_NAME, ROLE_TITLE, Panel, Scheme, Top, build_panel, demo_tops, demo_wells, load_wells,
                          read_schemes, scheme_csv, schemes_json)
from .correlation.panel import DepthMap, DepthScale, default_tracks
from .correlation.render_mpl import image_bytes, scale_to_mm
from .correlation.render_plotly import figure as panel_figure
from .correlation.render_plotly import pick_from_selection, survey_figure

SCALE_KINDS = {"TVD (вертикальная)": "tvd", "MD (по стволу)": "md", "АО (абсолютные отметки)": "ao",
               "по кровле пласта — подвес": "hang", "пропорционально двум кровлям": "prop"}
SHEETS = ("1:200", "1:500", "1:1000", "высота 24 см")
NONE = "—"
TOP_COLUMNS = ["Пласт", "Скважина", "MD, м"]


def scheme_from_rows(rows, well_names, sources: dict | None = None) -> Scheme:
    """Схема по строкам таблицы отметок; пустые и неполные строки пропускаются.

    sources — {(скважина, пласт, MD): источник}: у строки, которую не трогали, источник
    (например, «авто» у перенесённой сопоставлением кровли) сохраняется.
    """
    sources = sources or {}
    out = Scheme(markers=[])
    for r in rows:
        well, marker, md = str(r.get("Скважина") or "").strip(), str(r.get("Пласт") or "").strip(), r.get("MD, м")
        if not well or not marker or well not in well_names or md is None:
            continue
        try:
            md = float(str(md).replace(",", "."))           # «2452,5» из Excel — тоже число
        except (TypeError, ValueError):
            continue
        if not np.isfinite(md):
            continue
        out.add(well, marker, md, sources.get((well, marker, round(md, 3)), ""))
    return out


def _sig(s: Scheme) -> list[tuple]:
    return sorted((t.well, t.marker, round(t.md, 3), t.source) for t in s.tops)


def apply_pick(scheme: Scheme, panel, event, marker: str) -> Top | None:
    """Отбивка по событию выбора на схеме: кровля marker в скважине и возвращает её (или None).

    Кровля пласта в скважине одна: если она уже отбита, щелчок переносит ближайшую
    к нему отбивку (в таблице можно оставить и два пересечения — тогда перенесётся ближайшее).
    """
    marker = (marker or "").strip()
    if not marker:
        raise ValueError("укажите пласт, кровлю которого отбиваете")
    hit = pick_from_selection(event, panel)
    if hit is None:
        return None
    existing = [t for t in scheme.tops if t.well == hit[0] and t.marker == marker]
    if existing:
        scheme.remove(min(existing, key=lambda t: abs(t.md - hit[1])))
    scheme.add(hit[0], marker, hit[1])
    return next(t for t in scheme.tops if t.well == hit[0] and t.marker == marker and t.md == hit[1])


def _selection(event, key: str):
    """Событие выбора — из возвращённого значения st.plotly_chart или из session_state."""
    obj = event if event is not None else st.session_state.get(key)
    sel = obj.get("selection") if isinstance(obj, dict) else getattr(obj, "selection", None)
    return {"selection": sel} if sel else None


def _reset(wells, schemes, source: str, warn: list[str]) -> None:
    state = st.session_state
    state.corr_wells, state.corr_load_warn, state.corr_source = wells, warn, source
    state.corr_schemes = schemes
    state.corr_order = [w.name for w in wells]
    state.corr_tracks = sorted({r for w in wells for r in w.roles}, key=list(ROLES).index)
    state.corr_ver = state.get("corr_ver", 0) + 1
    state.corr_tops_ver = state.get("corr_tops_ver", 0) + 1


def _open_folder(folder: str) -> None:
    """Файлы .las и .dev из папки — в схему; ошибки — сообщением на странице."""
    folder = folder.strip().strip('"')
    p = Path(folder)
    files = sorted(str(x) for x in p.iterdir() if x.suffix.lower() in (".las", ".dev")) if folder and p.is_dir() else []
    if not folder:
        st.error("укажите папку с файлами .las и .dev")
    elif not p.is_dir():
        st.error(f"папка «{p}» не найдена")
    elif not files:
        st.error(f"в папке «{p}» нет файлов .las и .dev")
    else:
        _load(files, f"папка «{p}»: {len(files)} файлов")   # дальше схема рисуется в этом же прогоне


def _source() -> None:
    st.subheader("Данные")
    c1, c2, c3 = st.columns([3, 3, 2])
    with c1.form("corr_folder_form"):               # форма: Enter в поле или кнопка открывают папку сразу
        folder = st.text_input("Папка с кароттажем (.las) и инклинометрией (.dev)", placeholder=r"C:\скважины")
        if st.form_submit_button("Открыть из папки", type="primary", use_container_width=True):
            _open_folder(folder)
    files = c2.file_uploader("или перетащите файлы сюда", type=["las", "dev"], accept_multiple_files=True,
                             key="corr_files")
    names = [f.name for f in files]
    if files and names != st.session_state.get("corr_files_seen"):
        tmp = Path(tempfile.mkdtemp(prefix="retools_corr_"))
        paths = []
        for f in files:
            path = tmp / f.name
            path.write_bytes(f.getbuffer())
            paths.append(str(path))
        st.session_state.corr_files_seen = names
        _load(paths, f"загрузка: {len(paths)} файлов")
    if c3.button("Демо-пример: 3 скважины", use_container_width=True, key="corr_demo"):
        _reset(demo_wells(), [demo_tops("основная")], "демо-разрез: три синтетические скважины, кровли известны заранее", [])


def _load(paths, label: str) -> None:
    wells, warn = load_wells(paths)
    if not wells:
        st.error("Не удалось прочитать ни одного кароттажа (.las)." + ("\n\n" + "\n".join(warn) if warn else ""))
        return
    _reset(wells, [Scheme("основная")], label, warn)


def _roles(wells) -> None:
    """Какая кривая что показывает. Роли угаданы по названиям; здесь их можно переназначить."""
    with st.expander("Кривые: какая что показывает"):
        for w in wells:
            st.markdown(f"**{w.name}**: " + ", ".join(w.label(m) for m in w.curves))
            cols = st.columns(4)
            for n, role in enumerate(ROLES):
                options = [NONE] + list(w.curves)
                cur = w.roles.get(role)
                labels = {m: w.label(m) for m in w.curves}
                pick = cols[n % 4].selectbox(
                    f"{ROLE_TITLE[role]} ({ROLE_NAME[role]})", options,
                    index=0 if cur not in options else options.index(cur), key=f"corr_role_{w.name}_{role}",
                    format_func=lambda m, l=labels: NONE if m == NONE else l[m])
                if pick == NONE:
                    w.roles.pop(role, None)
                else:
                    w.roles[role] = pick


def _auto_range(wells, scale: DepthScale, scheme) -> tuple[float, float]:
    lo, hi = [], []
    for w in wells:
        mask = np.zeros(len(w.depth), bool)
        for v in w.curves.values():
            mask |= np.isfinite(v)
        y = DepthMap.build(w, scale, scheme).d(w.depth[mask])
        lo.append(float(y.min()))
        hi.append(float(y.max()))
    return min(lo), max(hi)


def _settings(wells, scheme) -> dict:
    state, sb = st.session_state, st.sidebar
    names = [w.name for w in wells]
    order = sb.multiselect("Скважины слева направо", names, key="corr_order") or names
    c1, c2 = sb.columns(2)
    kind = SCALE_KINDS[c1.selectbox("Шкала глубины", list(SCALE_KINDS), key="corr_scale_kind")]
    spacing = c2.selectbox("Интервалы между скважинами", {"равные": "equal", "по расстоянию": "distance"}, key="corr_spacing")
    markers = list(dict.fromkeys([m for s in state.corr_schemes for m in s.markers]
                                 + [t.marker for s in state.corr_schemes for t in s.tops]))
    if kind in ("hang", "prop") and not markers:
        kind = "tvd"
        sb.caption("Для подвеса и пропорциональной шкалы нужна хотя бы одна кровля в таблице — пока шкала TVD.")
    if kind == "hang":
        scale = DepthScale("hang", marker=sb.selectbox("Кровля, на которую подвешиваем", markers, key="corr_hang"))
    elif kind == "prop":
        a = sb.selectbox("Кровля интервала", markers, key="corr_prop_top")
        b = sb.selectbox("Подошва интервала", markers, index=min(1, len(markers) - 1), key="corr_prop_base")
        scale = DepthScale("prop", top=a, base=b)
    else:
        scale = DepthScale(kind)
    roles = sorted({r for w in wells for r in w.roles}, key=list(ROLES).index)
    if not set(state.get("corr_tracks", roles)) <= set(roles):      # роль отключили в «Кривые» — из выбора убираем
        state.corr_tracks = [r for r in state.corr_tracks if r in roles]
    if roles:
        chosen = sb.multiselect("Дорожки кривых", roles, key="corr_tracks", format_func=lambda r: ROLE_TITLE[r])
    else:
        chosen = []
        sb.caption("Роли кривых отключены — на схеме глубина, ствол и кровли.")
    gr_cut = sb.number_input("Отсечка ГК (коллектор ниже), API; 0 — выключена", 0.0, 400.0, 0.0, 5.0, key="corr_gr_cut")
    show_traj = sb.toggle("Колонка ствола", value=True, key="corr_traj")
    c1, c2 = sb.columns(2)
    top = c1.number_input("Верх, м (0 — автоматически)", value=0.0, step=10.0, key="corr_top")
    bottom = c2.number_input("Низ, м (0 — автоматически)", value=0.0, step=10.0, key="corr_bottom")
    px = sb.slider("Крупность схемы, пикселей на метр", 1.0, 8.0, 3.0, 0.5, key="corr_px")
    depth_range = None
    if top or bottom:
        auto = _auto_range(wells, scale, scheme)
        depth_range = (top or auto[0], bottom or auto[1])
        if depth_range[1] <= depth_range[0]:
            st.warning("Низ интервала должен быть ниже верха — показываю автоматический интервал")
            depth_range = None
    return {"order": order, "scale": scale, "spacing": spacing, "depth_range": depth_range, "show_traj": show_traj,
            "tracks": default_tracks(chosen, gr_cut or None), "px_per_m": px}


def _tops(wells) -> Scheme:
    """Режим отбивки, таблица кровель и наложенные варианты; возвращает основной вариант схемы."""
    state = st.session_state
    scheme = state.corr_schemes[0]
    st.markdown("**Отметки кровлей**")
    c1, c2 = st.columns([1, 1])
    mode = c1.selectbox("Работа со схемой", ("просмотр", "отбивка кликом"), key="corr_mode")
    state.corr_marker = c2.text_input("Пласт для новой отбивки", value=state.get("corr_marker", ""),
                                      placeholder="например: кровля Ю1", key="corr_marker_input")
    if mode == "отбивка кликом":
        st.caption("Щёлкните по колонке глубины скважины или по её кривой — кровля встанет на глубине щелчка "
                   "(с шагом 0,25 м). Если эта кровля в скважине уже отбита — перенесётся. Точнее правьте число в таблице.")
    st.caption("Глубины правятся прямо в таблице; строку можно добавить («+» внизу) и удалить.")
    frame = pd.DataFrame(scheme.table(), columns=TOP_COLUMNS)
    edited = st.data_editor(frame, num_rows="dynamic", use_container_width=True, hide_index=True,
                            key=f"corr_tops_{state.get('corr_tops_ver', 0)}",
                            column_config={"Скважина": st.column_config.SelectboxColumn(options=[w.name for w in wells]),
                                           "MD, м": st.column_config.NumberColumn(format="%.1f", step=0.1)})
    sources = {(t.well, t.marker, round(t.md, 3)): t.source for t in scheme.tops}
    new = scheme_from_rows(edited.to_dict("records"), [w.name for w in wells], sources)
    new.name = scheme.name
    if _sig(new) != _sig(scheme):
        state.corr_schemes[0] = scheme = new
    st.markdown("**Наложить вариант схемы** — вторая интерпретация рисуется пунктиром")
    up = st.file_uploader("Файл отметок (JSON или CSV)", type=["json", "csv"], key="corr_tops_file")
    if up is not None and up.name != state.get("corr_tops_file_seen"):
        try:
            extra = read_schemes(up.getvalue())
        except (ValueError, KeyError) as e:
            st.error(f"не удалось прочитать файл отметок: {e}")
        else:
            old = [s for s in state.corr_schemes[1:] if s.name not in {x.name for x in extra}]
            state.corr_schemes = [scheme] + old + extra
            state.corr_tops_file_seen = up.name
            state.corr_ver = state.get("corr_ver", 0) + 1
    for i, s in enumerate(state.corr_schemes[1:]):
        c1, c2 = st.columns([4, 1])
        c1.caption(f"«{s.name}» — {len(s.tops)} отбивок")
        if c2.button("Убрать", key=f"corr_var_off_{i}", use_container_width=True):
            state.corr_schemes = [scheme] + [x for j, x in enumerate(state.corr_schemes[1:]) if j != i]
            state.corr_ver = state.get("corr_ver", 0) + 1
    return scheme


def _panel_of(wells, scheme, cfg: dict) -> Panel:
    return build_panel(wells, scheme, scale=cfg["scale"], order=cfg["order"], depth_range=cfg["depth_range"],
                       spacing=cfg["spacing"], tracks=cfg["tracks"], show_traj=cfg["show_traj"],
                       variants=[(s, "") for s in st.session_state.corr_schemes[1:]])


def _panel(wells, scheme, cfg: dict) -> None:
    state = st.session_state
    panel = _panel_of(wells, scheme, cfg)
    for msg in panel.warnings:
        st.warning(msg)
    pick_mode = state.get("corr_mode") == "отбивка кликом"
    key = f"corr_panel_{state.get('corr_ver', 0)}_{'pick' if pick_mode else 'view'}"
    fig = panel_figure(panel, pick_mode=pick_mode, px_per_m=cfg["px_per_m"])
    kwargs = dict(use_container_width=True, key=key, config={"displaylogo": False})
    if pick_mode:
        kwargs.update(on_select="rerun", selection_mode=("points",))
    event = st.plotly_chart(fig, **kwargs)          # схема сама задаёт поля и наведение — без ui_theme.style
    if pick_mode:
        try:
            added = apply_pick(scheme, panel, _selection(event, key), state.get("corr_marker", ""))
        except ValueError as e:
            st.warning(str(e))
        else:
            if added is not None:
                state.corr_ver = state.get("corr_ver", 0) + 1      # новый ключ сбрасывает выделение — щелчок не повторится
                state.corr_tops_ver = state.get("corr_tops_ver", 0) + 1
                st.toast(f"Кровля «{added.marker}»: скважина {added.well}, MD {added.md:.2f} м")
                st.rerun()
    st.caption(f"Шкала: {cfg['scale'].title}. Выделите прямоугольник — увеличение, двойной щелчок — сброс, "
               "инструмент «Рука» на панели — сдвиг. Наведите курсор на кривую — увидите значение, MD и TVD.")


def _survey(wells) -> None:
    with st.expander("Инклинометрия: проверка и ствол"):
        rows = []
        for w in wells:
            st.markdown(f"**{w.name}**")
            if w.traj is None:
                st.info(f"{w.name}: инклинометрии нет — скважина считается вертикальной (TVD = MD)")
                continue
            t = w.traj
            for msg in t.notes:
                st.caption(msg)
            for msg in t.check():
                if msg not in t.notes:
                    st.warning(msg)
            st.plotly_chart(ui_theme.style(survey_figure(t, w.name), height=330, legend=False), use_container_width=True,
                            key=f"corr_traj_{w.name}", config={"displaylogo": False})
            rows += [{"Скважина": w.name, **r} for r in t.rows()]
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True, height=240, key="corr_survey_table")


@st.cache_data(show_spinner="Готовлю картинки схемы…", max_entries=32)
def _image(panel: Panel, fmt: str, **kw) -> bytes:
    """Картинка схемы; кэш по содержимому раскладки — повторные прогоны страницы не рендерят заново."""
    return image_bytes(panel, fmt, **kw)


def _downloads(wells, scheme, cfg: dict) -> None:
    panel = _panel_of(wells, scheme, cfg)
    with st.expander("Скачать"):
        sheet = st.selectbox("Вертикальный масштаб листа", SHEETS, index=SHEETS.index("1:500"), key="corr_sheet_scale")
        kw = {"scale": sheet, "dpi": 100} if ":" in sheet else {"dpi": 200}   # масштабный лист большой — 100 dpi хватает
        note = (f"масштаб {sheet}: 1 см листа — {10 / scale_to_mm(sheet):g} м по вертикали;" if ":" in sheet
                else "высота листа 24 см;")
        c1, c2, c3 = st.columns(3)
        c1.download_button("Картинка PNG", _image(panel, "png", **kw), "корреляционная_схема.png", "image/png",
                           use_container_width=True, key="corr_dl_png")
        c2.download_button("Схема SVG", _image(panel, "svg", **kw), "корреляционная_схема.svg", "image/svg+xml",
                           use_container_width=True, key="corr_dl_svg")
        c3.download_button("Схема PDF", _image(panel, "pdf", **kw), "корреляционная_схема.pdf", "application/pdf",
                           use_container_width=True, key="corr_dl_pdf")
        c1, c2 = st.columns(2)
        c1.download_button("Отметки JSON (все варианты)", schemes_json(st.session_state.corr_schemes), "отметки.json",
                           "application/json", use_container_width=True, key="corr_dl_json")
        c2.download_button("Отметки CSV (основной вариант)", scheme_csv(scheme), "отметки.csv",
                           "text/csv; charset=utf-8", use_container_width=True, key="corr_dl_csv")
        st.caption(f"{note} ширина дорожки 4 см. SVG и PDF — векторные: в отчёт вставляются без потери качества; "
                   "PNG при печати «в натуральную величину» сохраняет масштаб.")


def render() -> None:
    st.header("Корреляция скважин")
    _source()
    state = st.session_state
    wells = state.get("corr_wells")
    if not wells:
        st.info("Откройте кароттаж и инклинометрию из папки или файлами — либо посмотрите демо-пример: три "
                "синтетические скважины, у которых кровли известны заранее.")
        return
    st.caption(f"Данные: {state.get('corr_source', '')}")
    for msg in state.get("corr_load_warn", []):
        st.warning(msg)
    for w in wells:
        for msg in w.notes:
            st.caption(f"{w.name}: {msg}")
    _roles(wells)
    c_chart, c_tops = st.columns([5, 2.3], gap="medium")       # таблица кровлей — рядом со схемой, видно при отбивке;
    # уже — и колонка «MD» в таблице не помещается
    with c_tops:
        scheme = _tops(wells)
    cfg = _settings(wells, scheme)
    with c_chart:
        _panel(wells, scheme, cfg)
    _survey(wells)
    _downloads(wells, scheme, cfg)


__all__ = ["apply_pick", "render", "scheme_from_rows"]
