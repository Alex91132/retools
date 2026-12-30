# -*- coding: utf-8 -*-
"""Страница Streamlit «Корреляция скважин».

Сценарий: открыть каротаж (.las) и инклинометрию (.dev) — из папки, файлами или
демо-примером → выбрать шкалу глубины и дорожки → отбить кровли пластов кликом по схеме,
перетаскиванием линии или в таблице → сопоставить скважины по кривой и перенести кровли (черновик) →
сравнить пласты и варианты схемы → скачать картинку (PNG/SVG/PDF), отметки (JSON/CSV) и книгу Excel.
Вариантов схемы может быть несколько: второй (другая интерпретация или перенесённые
сопоставлением кровли) рисуется пунктиром поверх основного, пока его не примут.
"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from . import ui_theme
from .correlation import (PETRO_COLUMNS, ROLES, ROLE_NAME, ROLE_TITLE, LITHO_TRACK, Panel, PetroParams, Scheme, Top,
                          accept_variant, build_panel, common_curves, compare_rows, correlation_xlsx, corr_text, demo_tops,
                          demo_wells, difference_rows, layer_columns, layer_rows, load_wells, missing_curves, petro_curves,
                          petro_rows, read_schemes, rigis_rows, rigis_xlsx, rows_csv, run_matching, scheme_csv, schemes_json,
                          transferred_scheme)
from .correlation.layers import COMPARE_COLUMNS, DIFF_COLUMNS
from .correlation.petro import PHI_SOURCES, RIGIS_COLUMNS, VSH_MODELS
from .correlation.panel import DepthMap, DepthScale, default_tracks
from .correlation.render_mpl import image_bytes, scale_to_mm
from .correlation.render_plotly import DRAG_GRAB_PX, DRAG_MIN_PX
from .correlation.render_plotly import drag_from_selection, figure as panel_figure, md_at_depth
from .correlation.render_plotly import match_figure, pick_from_selection, survey_figure
from .gis_theory import HINTS, THEORY_PAGE, THEORY_QUERY

SCALE_KINDS = {"TVD (вертикальная)": "tvd", "MD (по стволу)": "md", "АО (абсолютные отметки)": "ao",
               "по отбивке кровли пласта": "hang", "пропорционально двум кровлям": "prop"}
MATCH_DOMAINS = {"по TVD (вертикали)": "tvd", "по MD (стволу)": "md"}
# поле PetroParams → ключ виджета; значение по умолчанию — как в PetroParams, чтобы страницу и параметры можно было
# собрать вне прогона (по переданному состоянию)
PETRO_WIDGETS = {"gr_min": "corr_p_gr_min", "gr_max": "corr_p_gr_max", "vsh_model": "corr_p_vsh", "phi_from": "corr_p_phi_from",
                 "rhoma": "corr_p_rhoma", "rhofl": "corr_p_rhofl", "phi_shale": "corr_p_phi_shale", "rw": "corr_p_rw",
                 "a": "corr_p_a", "m": "corr_p_m", "n": "corr_p_n", "perm_a": "corr_p_perm_a", "perm_n": "corr_p_perm_n",
                 "vsh_max": "corr_p_vsh_max", "phi_min": "corr_p_phi_min", "sw_max": "corr_p_sw_max"}
PAGE_NAMES = {"Кровля MD, м": "Кровля, м", "Подошва MD, м": "Подошва, м",             # на странице заголовки короче:
              "Мощность MD, м": "Мощн. MD, м", "Мощность TVD, м": "Мощн. TVD, м",      # таблица помещается по ширине;
              "Мощность TVD A, м": "Мощн. TVD A", "Мощность TVD B, м": "Мощн. TVD B",  # в книге Excel и CSV — полные
              "Δ мощности TVD, м": "Δ мощн. TVD", "Δ мощности MD, м": "Δ мощн. MD",
              "Δ кровли TVD, м": "Δ кровли, м", "Кажущийся наклон, °": "Наклон, °"}
LINK_STEP = 5.0                                  # линии связи на схеме — через столько метров
SHEETS = ("1:200", "1:500", "1:1000", "высота 24 см")
NONE = "—"
TOP_COLUMNS = ["Пласт", "Скважина", "MD, м"]
SCHEME_MODES = ("отбивка кликом", "просмотр", "перенос кровли")     # переключатель «Работа со схемой»: щелчок ставит кровлю
AUTO_MARKER = "Кровля {}"                        # имя нового пласта при щелчке с пустым полем пласта
PICK_REPEAT_S = 0.8                              # второй щелчок двойного в ту же точку за это время — не новая отбивка
PICK_GRACE_S = 10.0                              # столько секунд после отбивки щелчок по прежней схеме ещё догоняет перерисовку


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


def auto_marker(scheme: Scheme) -> str:
    """Имя для нового пласта, когда щелчок сделали с пустым полем: «Кровля N» с первым свободным номером."""
    used = set(scheme.markers) | {t.marker for t in scheme.tops}
    n = 1
    while AUTO_MARKER.format(n) in used:
        n += 1
    return AUTO_MARKER.format(n)


def apply_pick(scheme: Scheme, panel, event, marker: str) -> Top | None:
    """Отбивка по событию выбора на схеме: кровля marker в скважине и возвращает её (или None).

    Кровля пласта в скважине одна: если она уже отбита, щелчок переносит ближайшую
    к нему отбивку (в таблице можно оставить и два пересечения — тогда перенесётся ближайшее).
    Пласт не назван — новый пласт получает имя «Кровля N» (auto_marker).
    """
    hit = pick_from_selection(event, panel)
    if hit is None:
        return None
    marker = (marker or "").strip() or auto_marker(scheme)
    existing = [t for t in scheme.tops if t.well == hit[0] and t.marker == marker]
    if existing:
        scheme.remove(min(existing, key=lambda t: abs(t.md - hit[1])))
    scheme.add(hit[0], marker, hit[1])
    return next(t for t in scheme.tops if t.well == hit[0] and t.marker == marker and t.md == hit[1])


def move_pick(scheme: Scheme, panel, event, marker: str, px_per_m: float) -> Top | None:
    """Перенос кровли мышкой: кровля, у которой началось перетаскивание, встаёт на глубину, где оно
    закончилось; возвращает её (или None, если по вертикали не тянули).

    Рамка перетаскивания приходит событием выбора. Кровля берётся та, чья линия не дальше
    DRAG_GRAB_PX от глубины нажатия; marker, если указан, оставляет только кровли этого пласта.
    """
    hit = drag_from_selection(event, panel)
    if hit is None:
        return None
    well, d0, d1 = hit
    if abs(d1 - d0) * px_per_m < DRAG_MIN_PX:
        return None
    marker = (marker or "").strip()
    tops = [t for t in scheme.tops if t.well == well and (not marker or t.marker == marker)]
    frame = panel.well(well)
    dist = sorted(((abs(float(frame.dmap.d(np.array([t.md]))[0]) - d0), t) for t in tops), key=lambda q: q[0])
    if not dist or dist[0][0] * px_per_m > DRAG_GRAB_PX:      # ближайшая кровля дальше захвата — начинали не на линии
        raise ValueError("начните перетаскивание на линии кровли: нажмите на неё и тяните до нужной глубины")
    md = md_at_depth(panel, well, d1)
    if md is None:
        raise ValueError("отпустите кнопку в пределах ствола скважины")
    md = round(md, 1)
    scheme.remove(dist[0][1])
    scheme.add(well, dist[0][1].marker, md)
    return next(t for t in scheme.tops if t.well == well and t.marker == dist[0][1].marker and t.md == md)


def _selection(event, key: str):
    """Событие выбора — из возвращённого значения st.plotly_chart или из session_state."""
    obj = event if event is not None else st.session_state.get(key)
    sel = obj.get("selection") if isinstance(obj, dict) else getattr(obj, "selection", None)
    return {"selection": sel} if sel else None


def _has_event(selection) -> bool:
    """В событии что-то есть: точки, рамка или контур (пустое событие Streamlit присылает тоже)."""
    sel = (selection or {}).get("selection") or {}
    return bool(sel.get("points") or sel.get("box") or sel.get("lasso"))


def _event_sig(selection) -> str:
    """Подпись события — по нему событие узнают, когда оно приходит повторно."""
    return json.dumps((selection or {}).get("selection"), sort_keys=True, default=str)


def _late_selection(current: str, state=None):
    """Событие от прежней схемы, сделанное, пока её заменяли новой: (схема, событие) или None; схема —
    (ключ, фигура, режим выделения), как source в _panel.

    После отбивки схема перерисовывается с новым ключом, и ещё около секунды на экране стоит прежняя.
    Щелчок по ней приходит с идентификатором прежнего виджета — прочесть его можно, только зарегистрировав
    прежнюю схему ещё раз. Она регистрируется «вхолостую»: на месте одного слота, который сразу очищается.
    """
    state = st.session_state if state is None else state
    done = state.setdefault("corr_done", {})
    slot = st.empty()
    for chart in reversed(state.get("corr_recent") or []):
        key, fig, mode = chart
        if key == current:
            continue
        try:
            event = slot.plotly_chart(fig, **ui_theme.STRETCH, key=key, config={"displaylogo": False},
                                      on_select="rerun", selection_mode=mode)
        finally:
            slot.empty()                            # сама схема не нужна — только состояние её виджета
        selection = _selection(event, key)
        if _has_event(selection) and _event_sig(selection) != done.get(key):
            return chart, selection
    return None


def _remember_charts(state, *charts: tuple) -> None:
    """Схемы, которые могли получить щелчок до замены: последние две — столько одновременно бывает на экране.
    Ключ у каждой свой: одной схемой нельзя регистрироваться дважды за прогон."""
    fresh = {c[0]: c for c in charts}
    recent = [c for c in state.get("corr_recent") or [] if c[0] not in fresh]
    state.corr_recent = (recent + list(fresh.values()))[-2:]


def _settle(state, source: tuple, current: tuple, selection) -> None:
    """Событие обработано: запомнить его подпись и схемы, которые ещё могли получить щелчок, и сменить ключ —
    новый виджет схемы начнёт без выделения."""
    state.corr_done[source[0]] = _event_sig(selection)
    _remember_charts(state, source, current)
    state.corr_pick_time = time.monotonic()
    state.corr_ver = state.get("corr_ver", 0) + 1


def _reset(wells, schemes, source: str, warn: list[str]) -> None:
    state = st.session_state
    state.corr_wells, state.corr_load_warn, state.corr_source = wells, warn, source
    state.corr_schemes = schemes
    state.corr_order = [w.name for w in wells]
    state.corr_tracks = sorted({r for w in wells for r in w.roles}, key=list(ROLES).index)
    state.corr_ver = state.get("corr_ver", 0) + 1
    state.corr_tops_ver = state.get("corr_tops_ver", 0) + 1
    state.corr_matchings = []                      # результаты сопоставления — к прежним скважинам, не к этим
    state.pop("corr_m_pick", None)
    for name in ("corr_recent", "corr_done", "corr_pick_time", "corr_last_pick"):
        state.pop(name, None)                      # события прежних схем больше не догоняют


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
        folder = st.text_input("Папка с каротажем (.las) и инклинометрией (.dev)", placeholder=r"C:\скважины")
        if st.form_submit_button("Открыть из папки", type="primary", **ui_theme.STRETCH):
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
    if c3.button("Демо-пример: 3 скважины", **ui_theme.STRETCH, key="corr_demo"):
        _reset(demo_wells(), [demo_tops("основная")], "демо-разрез: три синтетические скважины, кровли известны заранее", [])


def _load(paths, label: str) -> None:
    wells, warn = load_wells(paths)
    if not wells:
        st.error("Не удалось прочитать ни одного каротажа (.las)." + ("\n\n" + "\n".join(warn) if warn else ""))
        return
    _reset(wells, [Scheme("основная")], label, warn)


def _roles(wells) -> None:
    """Какая кривая что показывает. Роли угаданы по названиям; здесь их можно переназначить.

    Ссылки над селекторами ведут в справочник «Методы ГИС» — что измеряет каждый метод, как
    устроено измерение и что им измеряют; у каждого селектора — короткая подсказка о том же.
    Ссылки — обычные (не st.page_link): тот требует реестра страниц и падает в тестах.
    """
    with st.expander("Кривые: какая что показывает"):
        links = " · ".join(f"[{ROLE_TITLE[r]}](./{THEORY_PAGE}?{THEORY_QUERY}={r})" for r in ROLES)
        st.markdown(f"Что измеряет каждый метод и что им измеряют — [Справочник методов ГИС](./{THEORY_PAGE}): {links}")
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
                    format_func=lambda m, l=labels: NONE if m == NONE else l[m], help=HINTS[role])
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
        sb.caption("Для шкалы по отбивке и пропорциональной нужна хотя бы одна кровля в таблице — пока шкала TVD.")
    if kind == "hang":
        scale = DepthScale("hang", marker=sb.selectbox("Отбивка, по которой выравниваем", markers, key="corr_hang"))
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
    """Режим отбивки и таблица кровель; возвращает основной вариант схемы."""
    state = st.session_state
    scheme = state.corr_schemes[0]
    st.markdown("**Отметки кровлей**")
    c1, c2 = st.columns([1, 1])
    mode = c1.selectbox("Работа со схемой", SCHEME_MODES, key="corr_mode")
    state.corr_marker = c2.text_input("Пласт для новой отбивки", value=state.get("corr_marker", ""),
                                      placeholder="например: кровля Ю1", key="corr_marker_input")
    marker = (state.get("corr_marker") or "").strip()
    if mode == "отбивка кликом":
        st.caption("Щёлкните в любом месте скважины — по колонке глубины, по кривой или рядом: под курсором показан MD, "
                   "на котором встанет кровля. Если эта кровля в скважине уже отбита — щелчок перенесёт её. "
                   + (f"Сейчас отбивается: **«{marker}»**." if marker else
                      "Поле пласта пустое — каждый щелчок даёт новый пласт «Кровля N», переименуйте его в таблице."))
    elif mode == "перенос кровли":
        st.caption("Нажмите на линию кровли в скважине и тяните вверх или вниз — кровля встанет там, где вы отпустите "
                   "кнопку. Пласт указывать не нужно."
                   + (f" Переносится только кровля **«{marker}»**." if marker else " Щелчки в этом режиме не отбивают."))
    st.caption("Глубины правятся прямо в таблице; строку можно добавить («+» внизу) и удалить. Перенесённые "
               "сопоставлением кровли сначала попадают в отдельный вариант — вкладка «Варианты».")
    frame = pd.DataFrame(scheme.table(), columns=TOP_COLUMNS)
    edited = st.data_editor(frame, num_rows="dynamic", **ui_theme.STRETCH, hide_index=True,
                            key=f"corr_tops_{state.get('corr_tops_ver', 0)}",
                            column_config={"Скважина": st.column_config.SelectboxColumn(options=[w.name for w in wells]),
                                           "MD, м": st.column_config.NumberColumn(format="%.1f", step=0.1)})
    sources = {(t.well, t.marker, round(t.md, 3)): t.source for t in scheme.tops}
    new = scheme_from_rows(edited.to_dict("records"), [w.name for w in wells], sources)
    new.name = scheme.name
    if _sig(new) != _sig(scheme):
        state.corr_schemes[0] = scheme = new
    return scheme


def _link_pairs(wells, state=None) -> list[tuple[str, str, list[tuple[float, float]]]]:
    """Линии связи для схемы — результаты сопоставления, у которых включён переключатель
    (состояние можно передать — так функцию проверяют вне прогона страницы)."""
    state = st.session_state if state is None else state
    by_name = {w.name: w for w in wells}
    out = []
    for m in state.get("corr_matchings", []):
        if state.get(f"corr_m_links_{m.uid}") and m.match.source in by_name and m.match.target in by_name:
            out.append((m.match.source, m.match.target,
                        m.md_links(by_name[m.match.source], by_name[m.match.target], LINK_STEP)))
    return out


def _petro_params(state=None) -> PetroParams:
    """Параметры петрофизики по виджетам вкладки «Петрофизика» (до их первого показа — значения по умолчанию)."""
    state = st.session_state if state is None else state
    base = PetroParams()
    return PetroParams(**{f: state.get(key, getattr(base, f)) for f, key in PETRO_WIDGETS.items()})


def _petro_curves(wells, state=None):
    """Кривые Кгл и Кв по скважинам для дорожки литологии — или None: переключатель выключен, параметры неверны
    или ни в одной скважине нет ГК (состояние можно передать — так функцию проверяют вне прогона страницы)."""
    state = st.session_state if state is None else state
    if not state.get("corr_litho"):
        return None
    try:
        p = _petro_params(state)
        p.validate()
        out = {w.name: petro_curves(w, p) for w in wells}
    except ValueError:
        return None
    return out if any(np.isfinite(c["vsh"]).any() for c in out.values()) else None


def _panel_of(wells, scheme, cfg: dict, state=None) -> Panel:
    state = st.session_state if state is None else state
    petro = _petro_curves(wells, state)
    return build_panel(wells, scheme, scale=cfg["scale"], order=cfg["order"], depth_range=cfg["depth_range"],
                       spacing=cfg["spacing"], tracks=cfg["tracks"] + ([LITHO_TRACK] if petro else []),
                       show_traj=cfg["show_traj"], variants=[(s, "") for s in state.corr_schemes[1:]],
                       links=_link_pairs(wells, state), petro=petro)


def _panel(wells, scheme, cfg: dict) -> None:
    state = st.session_state
    panel = _panel_of(wells, scheme, cfg)
    for msg in panel.warnings:
        st.warning(msg)
    notice = state.pop("corr_notice", None)         # итог переноса кровли: схему перерисовали — сообщение показываем здесь
    if notice:
        st.warning(notice)
    mode = state.get("corr_mode", "отбивка кликом")
    pick_mode, drag_mode = mode == "отбивка кликом", mode == "перенос кровли"
    kind = "view"
    if pick_mode:
        kind = "pick"
    elif drag_mode:
        kind = "drag"
    key = f"corr_panel_{state.get('corr_ver', 0)}_{kind}"
    fig = panel_figure(panel, pick_mode=pick_mode, px_per_m=cfg["px_per_m"], drag_mode=drag_mode)
    kwargs = dict(**ui_theme.STRETCH, key=key, config={"displaylogo": False})
    if pick_mode:
        kwargs.update(on_select="rerun", selection_mode=("points",))
    elif drag_mode:          # рамка перетаскивания приходит рамкой (box), а строго вертикальная — контуром (lasso)
        kwargs.update(on_select="rerun", selection_mode=("box", "lasso"))
    event = st.plotly_chart(fig, **kwargs)          # схема сама задаёт поля и наведение — без ui_theme.style
    if not (pick_mode or drag_mode):
        st.caption(f"Шкала: {cfg['scale'].title}. Выделите прямоугольник — увеличение, двойной щелчок — сброс, "
                   "инструмент «Рука» на панели — сдвиг. Наведите курсор на кривую — увидите значение, MD и TVD."
                   " Отбить кровлю кликом или переставить её линию мышкой можно в режимах «отбивка кликом» и "
                   "«перенос кровли» переключателя «Работа со схемой».")
        return
    source = (key, fig, kwargs["selection_mode"])   # схема, с которой пришло событие
    selection = _selection(event, key)
    if not _has_event(selection) and time.monotonic() - state.get("corr_pick_time", float("-inf")) < PICK_GRACE_S:
        late = _late_selection(key, state)          # щелчок по прежней схеме, сделанный, пока её заменяли новой
        if late is not None:
            source, selection = late
    if _has_event(selection) and _event_sig(selection) == state.setdefault("corr_done", {}).get(source[0]):
        selection = None                           # это событие уже обработано — повторный прогон
    if pick_mode:
        hit = pick_from_selection(selection, panel) if _has_event(selection) else None
        if hit is not None:                         # щелчок по маркеру слоя отбивки
            last = state.get("corr_last_pick")
            state.corr_last_pick = (time.monotonic(), *hit)
            repeat = last is not None and time.monotonic() - last[0] < PICK_REPEAT_S and tuple(last[1:]) == hit
            added = None if repeat else apply_pick(scheme, panel, selection, state.get("corr_marker", ""))
            if added is not None:
                state.corr_tops_ver = state.get("corr_tops_ver", 0) + 1
                if (state.get("corr_marker") or "").strip():
                    st.toast(f"Кровля «{added.marker}»: скважина {added.well}, MD {added.md:.1f} м")
                else:
                    st.toast(f"Новый пласт «{added.marker}»: скважина {added.well}, MD {added.md:.1f} м. "
                             "Имя задано автоматически — переименуйте его в таблице.")
            _settle(state, source, (key, fig, kwargs["selection_mode"]), selection)
            st.rerun()
    else:
        shapes = (selection or {}).get("selection") or {}
        if shapes.get("box") or shapes.get("lasso"):         # было перетаскивание
            try:
                moved = move_pick(scheme, panel, selection, state.get("corr_marker", ""), cfg["px_per_m"])
            except ValueError as e:
                state.corr_notice = str(e)
            else:
                if moved is not None:
                    state.corr_tops_ver = state.get("corr_tops_ver", 0) + 1
                    st.toast(f"Кровля «{moved.marker}» переставлена: скважина {moved.well}, MD {moved.md:.2f} м")
            _settle(state, source, (key, fig, kwargs["selection_mode"]), selection)
            st.rerun()
    if drag_mode:
        st.caption(f"Шкала: {cfg['scale'].title}. Тяните линию кровли вверх или вниз, чтобы переставить её. Рамка и щелчки "
                   "в этом режиме не увеличивают: масштаб — кнопками «+» и «−» на панели графика, двойной щелчок — сброс. "
                   "Наведите курсор на кривую — увидите значение, MD и TVD.")
    else:
        st.caption(f"Шкала: {cfg['scale'].title}. Щёлкните по скважине — кровля встанет на MD, который показан под курсором. "
                   "Выделите прямоугольник — увеличение, двойной щелчок — сброс (начинается с щелчка, так что ставит "
                   "и кровлю — лишнюю строку удалите в таблице), инструмент «Рука» на панели — сдвиг.")


def _survey(wells) -> None:
    """Вкладка «Инклинометрия»: проверка и ствол."""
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
        st.plotly_chart(ui_theme.style(survey_figure(t, w.name), height=330, legend=False), **ui_theme.STRETCH,
                        key=f"corr_traj_{w.name}", config={"displaylogo": False})
        rows += [{"Скважина": w.name, **r} for r in t.rows()]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, **ui_theme.STRETCH, height=240, key="corr_survey_table")


def _blank(frame: pd.DataFrame) -> pd.DataFrame:
    """Для показа на странице: пустые ячейки остаются пустыми, а не «nan»."""
    return frame.astype(object).where(pd.notna(frame), None)


def _number_formats(columns, fmt: str) -> dict:
    """Настройка столбцов: числа — с заданным числом знаков после запятой."""
    return {c: st.column_config.NumberColumn(format=fmt) for c in columns}


def _matching(wells, scheme) -> None:
    """Вкладка «Сопоставление»: параметры, результат с оценкой, перенос кровель в вариант «авто»."""
    state = st.session_state
    by_name = {w.name: w for w in wells}
    st.markdown("**Автосопоставление двух скважин по кривой**")
    st.caption("Источник — скважина, где кровли уже отбиты; цель — куда их перенести. Наклонные скважины "
               "сопоставляйте по TVD: по MD одна и та же кровля в них разнесена на сотни метров.")
    if len(wells) < 2:
        st.info("Для сопоставления нужны хотя бы две скважины.")
        return
    c1, c2, c3 = st.columns([3, 3, 3])
    src = c1.selectbox("Скважина-источник", list(by_name), key="corr_m_src")
    tgt = c2.selectbox("Скважина-цель", [n for n in by_name if n != src], key="corr_m_tgt")
    curves = dict(common_curves(by_name[src], by_name[tgt]))
    if not curves:
        st.warning(f"у скважин «{src}» и «{tgt}» нет общей кривой — сопоставлять не по чему")
        return
    role = c3.selectbox("Кривая", list(curves), format_func=lambda k, l=curves: l[k], key="corr_m_role")
    c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
    domain = MATCH_DOMAINS[c1.selectbox("Сопоставлять", list(MATCH_DOMAINS), key="corr_m_domain")]
    max_shift = c2.number_input("Предел сдвига, м", 0.0, 1000.0, 50.0, 10.0, key="corr_m_max_shift",
                                help="Насколько далеко искать соответствие — не меньше ожидаемого сдвига разреза")
    band = c3.number_input("Полоса деформации, м", 0.0, 200.0, 10.0, 5.0, key="corr_m_band",
                           help="Насколько соответствие может отойти от постоянного сдвига")
    window = c4.number_input("Окно оценки кровли, м", 2.0, 100.0, 10.0, 2.0, key="corr_m_window",
                             help="Корреляция кривых у кровли считается по окну ±половина этой величины")
    with st.expander("Ещё параметры"):
        s1, s2 = st.columns(2)
        smooth = s1.number_input("Сглаживание, м", 0.0, 20.0, 1.0, 0.5, key="corr_m_smooth",
                                 help="Скользящее среднее перед сопоставлением — убирает шум каротажа")
        penalty = s2.number_input("Плата за деформацию", 0.0, 5.0, 1.0, 0.5, key="corr_m_penalty",
                                  help="0 — свободная деформация; чем больше, тем сильнее соответствие держится "
                                       "постоянного сдвига")
    if st.button("Сопоставить", type="primary", key="corr_m_run"):
        try:
            with st.spinner("Сопоставляю кривые…"):
                m = run_matching(by_name[src], by_name[tgt], scheme, role, domain, None, max_shift, band, window,
                                 smooth, penalty)
        except ValueError as e:
            st.error(str(e))
        else:
            state.corr_matchings = [m] + [x for x in state.get("corr_matchings", []) if x.uid != m.uid][:11]
            state.corr_m_pick = 0                          # показать новое; список результатов строится ниже
    results = state.get("corr_matchings", [])
    if not results:
        st.info("Выберите скважины и нажмите «Сопоставить».")
        return
    pick = st.selectbox("Результат", range(len(results)), key="corr_m_pick",
                        format_func=lambda i, r=results: f"{r[i].title} · r = {r[i].match.corr_warp:.3f}")
    m = results[min(int(pick), len(results) - 1)]
    mt = m.match
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Постоянный сдвиг, м", f"{mt.shift:+.1f}",
              help="Положительный — в целевой скважине эта часть разреза залегает глубже")
    c2.metric("Корреляция: без сдвига", corr_text(mt.corr_before))
    c3.metric("после сдвига", f"{mt.corr_shift:.3f}")
    c4.metric("после деформации", f"{mt.corr_warp:.3f}")
    st.caption(f"Интервал сопоставления: {mt.depth_title} {mt.lo:.1f}–{mt.hi:.1f} м; деформация отходит от постоянного "
               f"сдвига не более чем на {mt.warp:.1f} м. Слева кривая-источник, в середине цель как записана — с линиями "
               "связи по найденному соответствию, справа цель после деформации: сравните её форму с источником.")
    for note in mt.notes:
        st.warning(note)
    st.plotly_chart(match_figure(mt), **ui_theme.STRETCH, key=f"corr_m_fig_{m.uid}", config={"displaylogo": False})
    st.caption("Сопоставление — черновик: алгоритм находит наилучшее из возможных соответствий кривых, а не доказанную "
               "корреляцию. Перенесённые кровли попадают в отдельный вариант с источником «авто» и ничего не меняют "
               "в основном — утверждает их человек.")
    st.markdown("**Перенесённые кровли**")
    if m.transfers:
        table = _blank(pd.DataFrame(m.table()))
        st.dataframe(table, hide_index=True, **ui_theme.STRETCH, key=f"corr_m_table_{m.uid}",
                     column_config={**_number_formats([c for c in table.columns if c not in ("Пласт", "Примечание", "Качество (r)")], "%.1f"),
                                    "Качество (r)": st.column_config.NumberColumn(format="%.3f")})
        if len(m.moved) < len(m.transfers):
            st.caption("«не перенесена» — кровля вне записи каротажа целевой скважины: продолжать деформацию туда "
                       "не на чем.")
    else:
        st.info(f"В скважине «{mt.source}» нет отбивок — переносить нечего. Отбейте кровли в источнике и нажмите "
                "«Сопоставить» ещё раз.")
    name = f"авто: {mt.source} → {mt.target}"
    exists = any(s.name == name for s in state.corr_schemes[1:])
    c1, c2, c3 = st.columns([3, 3, 2])
    if c1.button("Обновить вариант «{0}»".format(name) if exists else "Добавить вариант «{0}»".format(name),
                 disabled=not m.moved, key="corr_m_add",
                 help="Перенесённые кровли рисуются на схеме пунктиром; принять их можно во вкладке «Варианты»"):
        state.corr_schemes = ([state.corr_schemes[0]] + [s for s in state.corr_schemes[1:] if s.name != name]
                              + [transferred_scheme(m.transfers, state.corr_schemes[0].markers, name)])
        st.toast(f"Вариант «{name}» добавлен: {len(m.moved)} кровлей — сравнение во вкладке «Варианты»")
        st.rerun()                                         # схема выше нарисована без варианта
    c2.toggle("Линии связи на схеме", key=f"corr_m_links_{m.uid}",
              help=f"Пунктир между скважинами: соответствие глубин по кривой через {LINK_STEP:g} м")
    if c3.button("Убрать результат", key="corr_m_drop"):
        state.corr_matchings = [x for x in results if x is not m]
        st.rerun()


def _layers(wells, scheme) -> None:
    """Вкладка «Пласты»: интервалы между кровлями со статистиками и сравнение скважин по парам."""
    state = st.session_state
    by_name = {w.name: w for w in wells}
    order = [n for n in state.get("corr_order", []) if n in by_name] or list(by_name)
    ordered = [by_name[n] for n in order] + [w for w in wells if w.name not in order]     # как на схеме, слева направо
    gr_cut = state.get("corr_gr_cut") or None
    rows = layer_rows(ordered, scheme, gr_cut)
    st.markdown("**Пласты** — интервалы между соседними кровлями в скважине")
    if not rows:
        st.info("Пласт считается между двумя кровлями одной скважины. Отбейте хотя бы две кровли — кликом по схеме "
                "или в таблице справа.")
        return
    layers = _blank(pd.DataFrame(rows, columns=layer_columns(wells, gr_cut)).rename(columns=PAGE_NAMES))
    st.dataframe(layers, hide_index=True, **ui_theme.STRETCH, key="corr_layers",
                 column_config={**_number_formats([c for c in layers.columns if c not in ("Пласт", "Скважина") and "медиана" not in c], "%.1f"),
                                **_number_formats([c for c in layers.columns if "медиана" in c], "%.3f")})
    st.caption("Глубины и мощности — в метрах, ГК — API; «Коллектор» — доля точек ГК ниже отсечки из боковой панели"
               + ("" if gr_cut is not None else " (сейчас отсечка не задана — столбца нет)")
               + "; медианы УЭС, НК, ПЛ, АК и ПС — по точкам каротажа внутри пласта.")
    st.markdown("**Сравнение скважин** — по парам слева направо")
    compare = _blank(pd.DataFrame(compare_rows(ordered, scheme, rows), columns=COMPARE_COLUMNS).rename(columns=PAGE_NAMES))
    st.dataframe(compare, hide_index=True, **ui_theme.STRETCH, key="corr_compare",
                 column_config={"Расстояние, м": st.column_config.NumberColumn(format="%d"),
                                **_number_formats([c for c in compare.columns if c not in ("Пласт", "Скважина A", "Скважина B", "Расстояние, м")], "%.2f")})
    st.caption("A и B — скважины пары; Δ — разница (B − A): мощности по вертикали и по стволу, глубина кровли. «Наклон» — "
               "кажущийся наклон кровли: подъём на расстояние между скважинами вдоль линии разреза (от первой к последней), "
               "в градусах; это наклон линии между двумя точками, а не элемент структурной карты. Положительный — кровля "
               "залегает глубже в скважине B. Без координат устьев расстояние и наклон не считаются.")


def _petro_form() -> None:
    """Параметры петрофизики по группам: глинистость, пористость, насыщенность, проницаемость, отсечки."""
    c1, c2, c3 = st.columns(3)
    c1.number_input("ГК коллектора, API", 0.0, 500.0, 40.0, 5.0, key="corr_p_gr_min", help="Гамма-каротаж чистого песчаника")
    c2.number_input("ГК глин, API", 0.0, 500.0, 120.0, 5.0, key="corr_p_gr_max", help="Гамма-каротаж опорных глин")
    models = list(VSH_MODELS)
    c3.selectbox("Модель глинистости", models, index=models.index(PetroParams().vsh_model),      # как в CLI: Ларионов, молодые
                 format_func=lambda k, d=VSH_MODELS: d[k], key="corr_p_vsh",
                 help="Линейная завышает Кгл в промежуточных значениях; Ларионов (молодые — третичные, "
                      "древние — дотретичные отложения) и Стибера — стандартные нелинейные связи")
    c1, c2, c3 = st.columns(3)
    sources = list(PHI_SOURCES)
    c1.selectbox("Пористость", sources, index=sources.index(PetroParams().phi_from),
                 format_func=lambda k, d=PHI_SOURCES: d[k], key="corr_p_phi_from")
    c2.number_input("Плотность скелета, г/см³", 2.0, 3.1, 2.65, 0.01, key="corr_p_rhoma", help="Кварц 2,65; известняк 2,71")
    c3.number_input("Плотность флюида, г/см³", 0.5, 1.3, 1.0, 0.05, key="corr_p_rhofl", help="В зоне исследования каротажа")
    c1, c2, c3 = st.columns(3)
    c1.number_input("Пористость глин", 0.0, 0.5, 0.0, 0.01, key="corr_p_phi_shale",
                    help="Кп эфф = Кп общ − Кгл·Кп глин; 0 — без поправки, Кп эфф равен Кп общ")
    c2.number_input("Rw, Ом·м", 0.001, 10.0, 0.1, 0.01, format="%.3f", key="corr_p_rw",
                    help="Сопротивление пластовой воды при пластовой температуре")
    c3.number_input("Коэффициент a (Арчи)", 0.1, 5.0, 1.0, 0.1, key="corr_p_a")
    c1, c2, c3 = st.columns(3)
    c1.number_input("Показатель цементации m (Арчи)", 0.5, 4.0, 2.0, 0.1, key="corr_p_m", help="Для гранулярных коллекторов 2")
    c2.number_input("Показатель насыщения n (Арчи)", 0.5, 4.0, 2.0, 0.1, key="corr_p_n")
    c3.number_input("Коэффициент в формуле Кпр", 1.0, 1e9, 100000.0, 10000.0, format="%.0f", key="corr_p_perm_a",
                    help="Кпр = коэффициент·Кп эфф^показатель, мД")
    c1, c2, c3 = st.columns(3)
    c1.number_input("Показатель степени в формуле Кпр", 1.0, 8.0, 4.5, 0.1, key="corr_p_perm_n",
                    help="По умолчанию 4,5 — близко к зависимости Тимура при Кв = 25 %")
    c2.number_input("Отсечка по Кгл, до", 0.0, 1.0, 0.4, 0.05, key="corr_p_vsh_max", help="Выше — неколлектор")
    c3.number_input("Отсечка по Кп эфф, от", 0.0, 0.6, 0.1, 0.01, key="corr_p_phi_min", help="Ниже — неколлектор")
    c1, c2, c3 = st.columns(3)
    c1.number_input("Отсечка по Кв, до", 0.0, 1.0, 0.6, 0.05, key="corr_p_sw_max", help="Выше — неколлектор или водонасыщенный")
    c2.caption("Доли единицы: 0,2 = 20 %.")
    st.caption("Значения по умолчанию — пример. Для своего объекта их задают по керну и опробованию: ГК коллектора и глин — по "
               "эталонным пластам, Rw — по пластовой воде, a, m, n и зависимость Кпр — по керновым исследованиям.")


def _petro(wells, scheme) -> None:
    """Вкладка «Петрофизика»: параметры, свойства пластов по кривым, дорожка литологии и насыщения, таблица РИГИС."""
    st.markdown("**Петрофизика по кривым** — Кгл, Кп, Кв и Кпр по каждому пласту")
    st.caption("Экспресс-оценка по стандартным формулам, параметры — одни на все скважины. Это черновик: результат "
               "проверяет геолог, параметры задают по своему объекту.")
    st.toggle("Дорожка литологии и насыщения на схеме", key="corr_litho",
              help="У каждой скважины: глины — серым справа, левее — вода и углеводороды по Кв; наведите на границу — "
                   "увидите Кгл или Кв в процентах")
    with st.expander("Параметры"):
        _petro_form()
    try:
        p = _petro_params()
        p.validate()
        layers = layer_rows(wells, scheme)
        rows = petro_rows(wells, scheme, p, layers)
        rigis = rigis_rows(wells, scheme, p)
    except ValueError as e:
        st.error(str(e))
        return
    for line in p.describe():
        st.caption(line)
    for w in wells:
        for msg in missing_curves(w, p):
            st.caption(f"{w.name}: {msg}")
    if not rows:
        st.info("Свойства считаются по пластам — интервалам между двумя кровлями одной скважины. Отбейте хотя бы две "
                "кровли — кликом по схеме или в таблице справа.")
        return
    st.dataframe(_blank(pd.DataFrame(rows, columns=PETRO_COLUMNS).rename(columns=PAGE_NAMES)), hide_index=True,
                 **ui_theme.STRETCH, key="corr_petro_table",
                 column_config={**_number_formats(["Кгл", "Кп общ", "Кп эфф", "Кв"], "%.3f"),
                                **_number_formats(["Кпр, мД"], "%.1f"), **_number_formats(["Коллектор, %"], "%.0f"),
                                **_number_formats([c for c in PAGE_NAMES.values() if c.startswith("Мощн.") or c.endswith(", м")], "%.1f")})
    st.caption("Свойства — медианы по точкам каротажа внутри пласта (по коллекторской части, если она есть). «Коллектор, %» — "
               "доля коллекторских точек; пласт считается коллектором («К»), когда их не меньше половины.")
    st.markdown("**Таблица РИГИС** — по строке на пласт и скважину, для страницы «Подбор компоновки»")
    c1, c2 = st.columns(2)
    c1.download_button("Таблица РИГИС (Excel)", rigis_xlsx(rigis), "ригис.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", **ui_theme.STRETCH,
                       key="corr_dl_rigis")
    c2.download_button("Таблица РИГИС (CSV)", rows_csv(RIGIS_COLUMNS, rigis), "ригис.csv", "text/csv; charset=utf-8",
                       **ui_theme.STRETCH, key="corr_dl_rigis_csv")
    st.caption("Лист открывается на странице «Подбор компоновки» как выгрузка РИГИС: неколлекторные пласты идут с Кпр = 0 "
               "и пометкой «НК» — их строки можно удалить перед расчётом.")


def _rigis(wells, scheme, state=None):
    """Строки листа «РИГИС» для книги Excel — только когда отбиты кровли и параметры верны."""
    if not scheme.tops:
        return ()
    try:
        p = _petro_params(state)
        p.validate()
    except ValueError:
        return ()
    return rigis_rows(wells, scheme, p)


def _variants(wells, scheme) -> None:
    """Вкладка «Варианты»: наложение из файла, расхождения с основным, принятие в основной."""
    state = st.session_state
    st.markdown("**Наложить вариант схемы** — вторая интерпретация (файл отметок) рисуется на схеме пунктиром; "
                "кровли, перенесённые сопоставлением, попадают сюда из вкладки «Сопоставление»")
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
            st.rerun()                                         # схема выше нарисована без нового варианта
    variants = state.corr_schemes[1:]
    st.markdown("**Расхождения с основным вариантом**")
    rows = difference_rows(scheme, variants)
    if rows:
        table = _blank(pd.DataFrame(rows, columns=DIFF_COLUMNS))
        st.dataframe(table, hide_index=True, **ui_theme.STRETCH, key="corr_diff",
                     column_config=_number_formats([c for c in table.columns if c.endswith("м")], "%.2f"))
        st.caption("«Вариант ниже» или «выше» — кровля в варианте на столько метров глубже или выше, чем в основном; "
                   "«нет в основном» — в основном варианте этой кровли в скважине нет.")
    else:
        st.info("Вариантов нет: загрузите файл отметок или перенесите кровли во вкладке «Сопоставление».")
    for i, s in enumerate(variants):
        c1, c2, c3 = st.columns([5, 1.7, 1])
        c1.caption(f"«{s.name}» — {len(s.tops)} отбивок: " + ", ".join(dict.fromkeys(t.well for t in s.tops)))
        if c2.button("Принять в основной", key=f"corr_var_ok_{i}", **ui_theme.STRETCH,
                     help="Кровли варианта заменят отбивки того же пласта в тех же скважинах и добавят недостающие; "
                          "вариант снимается со схемы"):
            state.corr_schemes = [accept_variant(scheme, s)] + [x for j, x in enumerate(variants) if j != i]
            state.corr_tops_ver = state.get("corr_tops_ver", 0) + 1     # таблица кровлей — уже с принятыми
            st.toast(f"Вариант «{s.name}» принят: {len(s.tops)} кровлей в основном варианте")
            st.rerun()
        if c3.button("Убрать", key=f"corr_var_off_{i}", **ui_theme.STRETCH):
            state.corr_schemes = [scheme] + [x for j, x in enumerate(variants) if j != i]
            st.rerun()


@st.cache_data(show_spinner="Готовлю картинки схемы…", max_entries=32)
def _image(panel: Panel, fmt: str, **kw) -> bytes:
    """Картинка схемы; кэш по содержимому раскладки — повторные прогоны страницы не рендерят заново."""
    return image_bytes(panel, fmt, **kw)


def _book(wells, schemes, gr_cut, matchings, rigis=()) -> bytes:
    """Книга Excel по схеме; пересчитывается, только когда отметки, роли кривых, результаты или таблица РИГИС изменились."""
    state = st.session_state
    sig = (schemes_json(schemes), gr_cut, tuple((w.name, tuple(sorted(w.roles.items()))) for w in wells),
           tuple((m.uid, m.match.shift, m.match.corr_warp) for m in matchings), tuple(str(r) for r in rigis))
    if state.get("corr_book_sig") != sig:
        state.corr_book = correlation_xlsx(wells, schemes, gr_cut, matchings, rigis)
        state.corr_book_sig = sig
    return state.corr_book


def _downloads(wells, scheme, cfg: dict) -> None:
    """Вкладка «Скачать»: картинка листа, отметки, книга Excel."""
    state = st.session_state
    panel = _panel_of(wells, scheme, cfg)
    sheet = st.selectbox("Вертикальный масштаб листа", SHEETS, index=SHEETS.index("1:500"), key="corr_sheet_scale")
    kw = {"scale": sheet, "dpi": 100} if ":" in sheet else {"dpi": 200}       # масштабный лист большой — 100 dpi хватает
    note = (f"масштаб {sheet}: 1 см листа — {10 / scale_to_mm(sheet):g} м по вертикали;" if ":" in sheet
            else "высота листа 24 см;")
    c1, c2, c3 = st.columns(3)
    c1.download_button("Картинка PNG", _image(panel, "png", **kw), "корреляционная_схема.png", "image/png",
                       **ui_theme.STRETCH, key="corr_dl_png")
    c2.download_button("Схема SVG", _image(panel, "svg", **kw), "корреляционная_схема.svg", "image/svg+xml",
                       **ui_theme.STRETCH, key="corr_dl_svg")
    c3.download_button("Схема PDF", _image(panel, "pdf", **kw), "корреляционная_схема.pdf", "application/pdf",
                       **ui_theme.STRETCH, key="corr_dl_pdf")
    st.caption(f"{note} ширина дорожки 4 см. SVG и PDF — векторные: в отчёт вставляются без потери качества; "
               "PNG при печати «в натуральную величину» сохраняет масштаб.")
    st.markdown("**Отметки и таблицы**")
    c1, c2, c3 = st.columns(3)
    c1.download_button("Отметки JSON (все варианты)", schemes_json(state.corr_schemes), "отметки.json",
                       "application/json", **ui_theme.STRETCH, key="corr_dl_json")
    c2.download_button("Отметки CSV (основной вариант)", scheme_csv(scheme), "отметки.csv",
                       "text/csv; charset=utf-8", **ui_theme.STRETCH, key="corr_dl_csv")
    c3.download_button("Книга Excel",
                       _book(wells, state.corr_schemes, state.get("corr_gr_cut") or None, state.get("corr_matchings", []),
                             _rigis(wells, scheme)),
                       "корреляционная_схема.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       **ui_theme.STRETCH, key="corr_dl_xlsx")
    st.caption("Книга Excel: листы «РИГИС» (когда отбиты кровли — параметры петрофизики во вкладке «Петрофизика»), "
               "«Отметки», «Пласты», «Сравнение», «Варианты», «Сопоставление», «Инклинометрия» и «Скважины» — пустые "
               "листы не создаются.")


def render() -> None:
    st.header("Корреляция скважин")
    _source()
    state = st.session_state
    wells = state.get("corr_wells")
    if not wells:
        st.info("Откройте каротаж и инклинометрию из папки или файлами — либо посмотрите демо-пример: три "
                "синтетические скважины, у которых кровли известны заранее.")
        return
    source = state.get("corr_source", "").replace("\\", "\\\\")   # иначе Markdown съедает «\» перед точкой: «C:\Users\User.zcode»
    st.caption(f"Данные: {source}")
    for msg in state.get("corr_load_warn", []):
        st.warning(msg)
    for w in wells:
        for msg in w.notes:
            st.caption(f"{w.name}: {msg}")
    _roles(wells)
    c_chart, c_tops = st.columns([5, 2.3], gap="medium")       # таблица кровлей — рядом со схемой, видна при отбивке
    with c_tops:
        scheme = _tops(wells)
    cfg = _settings(wells, scheme)
    with c_chart:
        _panel(wells, scheme, cfg)
    t_match, t_layers, t_petro, t_var, t_survey, t_files = st.tabs(
        ["Сопоставление", "Пласты", "Петрофизика", "Варианты", "Инклинометрия", "Скачать"])
    with t_match:
        _matching(wells, scheme)
    with t_layers:
        _layers(wells, scheme)
    with t_petro:
        _petro(wells, scheme)
    with t_var:
        _variants(wells, scheme)
    with t_survey:
        _survey(wells)
    with t_files:
        _downloads(wells, scheme, cfg)


__all__ = ["apply_pick", "render", "scheme_from_rows"]
