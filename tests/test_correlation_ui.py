# -*- coding: utf-8 -*-
"""Страница «Корреляция скважин» (Streamlit AppTest): демо-пример, смена шкалы, отбивка
кликом, наложение варианта, скачивания — и разбор таблицы отметок; вкладки «Сопоставление»
(оценка, перенос кровель в вариант «авто», линии связи на схеме), «Пласты», «Петрофизика»
(свойства пластов, таблица РИГИС, дорожка литологии) и «Варианты» (расхождения, принятие в основной).

Streamlit и plotly — необязательный extra [ui]; там, где они не установлены (CI), тесты пропускаются.
Выделение на схеме задаётся через session_state виджета — это то же состояние, что присылает браузер.
"""
import json
from dataclasses import replace

import numpy as np
import pytest

from retools.correlation import (FORMAT, PetroParams, Scheme, Top, build_panel, demo_tops, demo_wells, petro_rows,
                                 schemes_json)

pytest.importorskip("streamlit")
pytest.importorskip("plotly")
pytest.importorskip("matplotlib")

from streamlit.testing.v1 import AppTest  # noqa: E402

from retools import ui_correlation  # noqa: E402
from retools.ui_correlation import apply_pick, auto_marker, move_pick, scheme_from_rows  # noqa: E402


def _page():
    from retools.ui_correlation import render    # AppTest исполняет исходник функции в чистом модуле — импорт внутри
    render()


def _errors(at):
    return [e.value for e in at.exception]


def _one(container, kind, text, optional=False):
    """Элемент по части подписи — ровно один (или ни одного, если optional)."""
    hit = [x for x in getattr(container, kind) if text in x.label]
    assert len(hit) == 1 or (optional and not hit), [x.label for x in getattr(container, kind)]
    return hit[0] if hit else None


DOWNLOADS = {"Картинка PNG": ".png", "Схема SVG": ".svg", "Схема PDF": ".pdf", "Отметки JSON (все варианты)": ".json",
             "Отметки CSV (основной вариант)": "", "Книга Excel": ".xlsx",                    # метка кнопки → расширение файла
             "Таблица РИГИС (Excel)": ".xlsx", "Таблица РИГИС (CSV)": ""}                     # (у text/csv расширения нет)


@pytest.fixture
def demo():
    """Страница с открытым демо-примером — свежая для каждого теста."""
    at = AppTest.from_function(_page, default_timeout=900).run()
    assert not at.exception, _errors(at)
    next(b for b in at.button if "Демо" in b.label).click()
    at.run()
    assert not at.exception, _errors(at)
    return at


def _click(at, well: int, md: float, key: str | None = None, blank: bool = False):
    """Щелчок по слою отбивки скважины с номером well на глубине md (по шкале TVD) — событие, какое присылает браузер:
    точка с готовым MD в customdata (Streamlit присылает элемент массива объектом «номер: значение»). key — виджет
    прежней схемы, если щелчок сделан по ней до замены; blank — пустой ряд выше записанного интервала каротажа."""
    panel = build_panel(demo_wells(), demo_tops("основная"))
    frame = panel.wells[well]
    at.session_state[key or f"corr_panel_{at.session_state['corr_ver']}_pick"] = {
        "selection": {"points": [{"x": sum(frame.u_depth) / 2, "y": panel.d0 + 1.0 if blank else float(frame.dmap.d([md])[0]),
                                  "curve_number": 2 * well, "point_index": 5,
                                  "customdata": {"0": 0.0, "1": 1} if blank else {"0": round(md, 1)}}],
                      "point_indices": [5]}}


def _picked(at, marker: str) -> list[tuple]:
    """Отбивки пластов, чьё имя начинается с marker: (пласт, скважина, MD), по порядку."""
    return sorted((t.marker, t.well, t.md) for t in at.session_state["corr_schemes"][0].tops if t.marker.startswith(marker))


def test_page_before_data():
    at = AppTest.from_function(_page).run()
    assert not at.exception, _errors(at)
    assert any("демо-пример" in i.value for i in at.info)
    folder, demo = (next(b for b in at.button if text in b.label) for text in ("Открыть из папки", "Демо"))
    assert not folder.disabled and not demo.disabled                 # форма: Enter в поле или кнопка — сразу открыть


def test_folder_form_opens_folder_and_explains_mistakes(make_las, make_dev, tmp_path):
    """Папка открывается кнопкой формы (Enter в поле — то же самое); пустой и неверный путь — сообщением об ошибке."""
    at = AppTest.from_function(_page, default_timeout=900).run()
    make_las(strt=900.0)
    make_dev(md=np.arange(0.0, 1000.1, 10.0))
    at.text_input[0].set_value(str(tmp_path))
    _one(at, "button", "Открыть из папки").click()
    at.run()
    assert not at.exception, _errors(at)
    shown = str(tmp_path).replace("\\", "\\\\")                  # обратные слеши удвоены: иначе Markdown съедает «\» перед точкой
    assert any(f"Данные: папка «{shown}»: 2 файлов" in c.value for c in at.caption)
    assert [w.name for w in at.session_state["corr_wells"]] == ["Скв-1"] and at.session_state["corr_wells"][0].traj is not None
    assert at.session_state["corr_schemes"] == [Scheme("основная")] and len(at.data_editor[0].value) == 0   # отметок пока нет
    at.text_input[0].set_value(str(tmp_path / "нет-такой"))
    _one(at, "button", "Открыть из папки").click()
    at.run()
    assert any("не найдена" in e.value for e in at.error)
    at.text_input[0].set_value("")
    _one(at, "button", "Открыть из папки").click()
    at.run()
    assert any("укажите папку" in e.value for e in at.error)
    assert [w.name for w in at.session_state["corr_wells"]] == ["Скв-1"]           # прежние данные на месте


def test_demo_page(demo):
    at = demo
    assert any("демо-разрез" in c.value for c in at.caption) and not at.warning
    assert len(at.data_editor[0].value) == 12 and len(at.get("plotly_chart")) == 4      # схема и три ствола
    shown = {d.label: d for d in at.download_button}
    assert set(shown) == set(DOWNLOADS) and all(d.proto.url.endswith(DOWNLOADS[k]) for k, d in shown.items())   # файлы готовы
    data = json.loads(schemes_json(at.session_state["corr_schemes"]))   # содержимое JSON-кнопки — все варианты схемы
    assert data["format"] == FORMAT and [s["name"] for s in data["schemes"]] == ["основная"]
    assert len(data["schemes"][0]["tops"]) == 12


def test_scale_and_order_switch(demo):
    at = demo
    _one(at.sidebar, "selectbox", "Шкала глубины").select("АО (абсолютные отметки)")
    _one(at.sidebar, "multiselect", "Скважины слева направо").set_value(["Демо-103", "Демо-101", "Демо-102"])
    at.run()
    assert not at.exception, _errors(at)
    assert any("Шкала: АО, м" in c.value for c in at.caption)
    _one(at.sidebar, "selectbox", "Шкала глубины").select("по отбивке кровли пласта")
    at.run()
    _one(at.sidebar, "selectbox", "Отбивка, по которой").select("Ю1 подошва")
    _one(at.sidebar, "number_input", "Верх, м").set_value(-20.0)
    _one(at.sidebar, "number_input", "Низ, м").set_value(40.0)
    at.run()
    assert not at.exception, _errors(at)
    assert any("Шкала: TVD от кровли «Ю1 подошва», м" in c.value for c in at.caption)
    assert _one(at.sidebar, "multiselect", "Скважины слева направо").value == ["Демо-103", "Демо-101", "Демо-102"]


def test_click_pick_updates_table(demo):
    """Щелчок по слою отбивки скважины 102 на 3,2 м ниже кровли Ю1: в таблице появляется строка, кровля встаёт на MD
    из подсказки (customdata маркера), всплывает уведомление. Режим отбивки включён по умолчанию."""
    at = demo
    _one(at, "text_input", "Пласт для новой отбивки").set_value("Новая кровля")
    at.run()
    assert any("Сейчас отбивается: **«Новая кровля»**" in c.value for c in at.caption)     # видно, какой пласт отбивается
    md = demo_tops().picks("Демо-102", "Ю1 кровля")[0].md + 3.2
    ver = at.session_state["corr_ver"]
    _click(at, 1, md)
    at.run()
    assert not at.exception, _errors(at)
    assert [(t.well, t.md) for t in at.session_state["corr_schemes"][0].tops if t.marker == "Новая кровля"] == [
        ("Демо-102", round(md, 1))]
    rows = at.data_editor[0].value
    assert len(rows) == 13 and "Новая кровля" in set(rows["Пласт"])
    assert at.session_state["corr_ver"] == ver + 1                       # выделение сброшено — щелчок не повторится
    assert any("Кровля «Новая кровля»: скважина Демо-102, MD 2944.7 м" in t.value for t in at.toast)
    assert not at.warning


def test_click_pick_moves_existing_top(demo):
    """Кровля пласта в скважине одна: повторный щелчок тем же пластом переносит отбивку, а не дублирует."""
    at = demo
    _one(at, "text_input", "Пласт для новой отбивки").set_value("Ю1 кровля")
    at.run()
    _click(at, 0, 2476.4)
    at.run()
    assert not at.exception, _errors(at)
    picks = [(t.well, t.md) for t in at.session_state["corr_schemes"][0].picks("Демо-101", "Ю1 кровля")]
    assert picks == [("Демо-101", 2476.4)] and len(at.data_editor[0].value) == 12


def test_click_without_marker_name_names_automatically(demo):
    """С пустым полем пласта щелчок не пропадает: новые пласты получают имена «Кровля 1», «Кровля 2», уведомление
    подсказывает переименовать их в таблице."""
    at = demo
    assert any("Поле пласта пустое — каждый щелчок даёт новый пласт «Кровля N»" in c.value for c in at.caption)
    _click(at, 0, 2460.0)
    at.run()
    assert not at.exception, _errors(at) and not at.warning
    _click(at, 1, 2960.0)
    at.run()
    assert not at.exception, _errors(at) and not at.warning
    assert _picked(at, "Кровля") == [("Кровля 1", "Демо-101", 2460.0), ("Кровля 2", "Демо-102", 2960.0)]
    assert len(at.data_editor[0].value) == 14
    assert any("Новый пласт «Кровля 2»: скважина Демо-102, MD 2960.0 м" in t.value and "переименуйте" in t.value
               for t in at.toast)


def test_click_outside_log_is_ignored(demo):
    """Щелчок по пустому ряду (выше записанного интервала каротажа) ничего не ставит и страницу не ломает."""
    at = demo
    ver = at.session_state["corr_ver"]
    _click(at, 0, 0.0, blank=True)
    at.run()
    assert not at.exception, _errors(at) and not at.warning and not at.toast
    assert len(at.data_editor[0].value) == 12 and at.session_state["corr_ver"] == ver


def test_late_click_on_previous_chart_is_applied(demo):
    """Щелчок по прежней схеме, сделанный, пока её заменяли новой, не теряется: его событие приходит с прежним ключом
    и читается следующим прогоном; то же событие, оставшееся в прежнем виджете, повторно ничего не ставит."""
    at = demo
    old = f"corr_panel_{at.session_state['corr_ver']}_pick"
    _click(at, 0, 2460.0)
    at.run()
    assert len(at.data_editor[0].value) == 13 and old != f"corr_panel_{at.session_state['corr_ver']}_pick"
    _click(at, 1, 2960.0, key=old)                 # щелчок по схеме, которая ещё была на экране
    at.run()
    assert not at.exception, _errors(at)
    assert _picked(at, "Кровля") == [("Кровля 1", "Демо-101", 2460.0), ("Кровля 2", "Демо-102", 2960.0)]
    assert len(at.data_editor[0].value) == 14
    ver = at.session_state["corr_ver"]
    at.run()
    assert not at.exception, _errors(at)
    assert len(at.data_editor[0].value) == 14 and at.session_state["corr_ver"] == ver    # то же событие уже обработано
    assert len(at.get("plotly_chart")) == 4         # лишней схемы на странице нет: та же схема + три ствола


def _drag(at, well: int, d0: float, d1: float, vertical: bool = False):
    """Перетаскивание в скважине с номером well: нажатие на глубине d0 шкалы, отпускание на d1 (в середине скважины).
    vertical — кнопку тянули строго вверх или вниз: такая рамка приходит контуром (lasso), а не рамкой (box)."""
    frame = build_panel(demo_wells(), demo_tops("основная")).wells[well]
    u = sum(frame.u_depth) / 2 + 1.0                      # линия кровли проходит через все дорожки скважины
    shape = {"xref": "x", "yref": "y", "x": [u] * 4, "y": [d0, d1, d1, d0]} if vertical else \
            {"xref": "x", "yref": "y", "x": [u, u + 0.05], "y": [d0, d1]}
    at.session_state[f"corr_panel_{at.session_state['corr_ver']}_drag"] = {
        "selection": {"points": [], "point_indices": [], "box": [] if vertical else [shape], "lasso": [shape] if vertical else []}}


def test_view_mode_hints_how_to_pick(demo):
    """Отбивка кликом — режим по умолчанию, и под схемой сказано, как им пользоваться; в режиме просмотра — где включить
    отбивку и перенос кровли."""
    at = demo
    mode = _one(at, "selectbox", "Работа со схемой")
    assert mode.value == "отбивка кликом" and list(mode.options) == ["отбивка кликом", "просмотр", "перенос кровли"]
    pick = [c.value for c in at.caption if "Щёлкните по скважине" in c.value]
    assert len(pick) == 1 and "показан под курсором" in pick[0]
    assert not any("переключателя «Работа со схемой»" in c.value for c in at.caption)
    mode.select("просмотр")
    at.run()
    assert not at.exception, _errors(at)
    hint = [c.value for c in at.caption if "переключателя «Работа со схемой»" in c.value]
    assert len(hint) == 1 and "отбивка кликом" in hint[0] and "перенос кровли" in hint[0]
    assert not any("Щёлкните по скважине" in c.value or "Щёлкните в любом месте скважины" in c.value for c in at.caption)


def test_drag_moves_top_on_page(demo):
    """Режим «перенос кровли»: линия «Ю1 кровля» во 2-й скважине потянута на 8 м ниже — кровля переставлена,
    рамка перетаскивания ушла со схемы, число кровель то же."""
    at = demo
    _one(at, "selectbox", "Работа со схемой").select("перенос кровли")
    at.run()
    assert not at.exception, _errors(at)
    assert any("Нажмите на линию кровли" in c.value for c in at.caption)            # инструкция режима — над таблицей
    assert any("Тяните линию кровли" in c.value for c in at.caption)                # и под схемой
    frame = build_panel(demo_wells(), demo_tops("основная")).wells[1]
    d0 = float(frame.dmap.d([demo_tops().picks("Демо-102", "Ю1 кровля")[0].md])[0])
    ver = at.session_state["corr_ver"]
    _drag(at, 1, d0, d0 + 8.0)
    at.run()
    assert not at.exception, _errors(at)
    picks = [(t.well, t.md) for t in at.session_state["corr_schemes"][0].picks("Демо-102", "Ю1 кровля")]
    assert picks == [("Демо-102", round(float(frame.dmap.md_at(d0 + 8.0)[0]), 1))]
    rows = at.data_editor[0].value
    assert len(rows) == 12 and "Ю1 кровля" in set(rows["Пласт"])
    assert at.session_state["corr_ver"] == ver + 1                                 # рамка перетаскивания сброшена
    assert any("Ю1 кровля" in t.value and "переставлена" in t.value for t in at.toast)
    assert not at.warning


def test_drag_off_the_line_warns(demo):
    """Движение с пустого места кровли не двигает: сообщение после перерисовки схемы, рамка убрана, таблица прежняя."""
    at = demo
    _one(at, "selectbox", "Работа со схемой").select("перенос кровли")
    at.run()
    before = at.data_editor[0].value
    ver = at.session_state["corr_ver"]
    _drag(at, 0, 2456.0, 2464.0, vertical=True)                                    # в Демо-101 кровли на 2452 и 2473
    at.run()
    assert not at.exception, _errors(at)
    assert any("начните перетаскивание на линии кровли" in w.value for w in at.warning)
    assert at.data_editor[0].value.equals(before) and at.session_state["corr_ver"] == ver + 1


def test_variant_overlay_from_file(demo):
    at = demo
    variant = Scheme("вариант Б", ["Ю1 кровля"], [Top("Демо-101", "Ю1 кровля", 2475.5), Top("Демо-102", "Ю1 кровля", 2944.0)])
    _one(at, "file_uploader", "Файл отметок").set_value(("вариант.json", schemes_json([variant]), "application/json"))
    at.run()
    assert not at.exception, _errors(at)
    assert [s.name for s in at.session_state["corr_schemes"]] == ["основная", "вариант Б"]
    assert any("«вариант Б» — 2 отбивок" in c.value for c in at.caption)
    assert "вариант Б" in json.loads(schemes_json(at.session_state["corr_schemes"]))["schemes"][1]["name"]
    _one(at, "button", "Убрать").click()
    at.run()
    assert [s.name for s in at.session_state["corr_schemes"]] == ["основная"]
    _one(at, "file_uploader", "Файл отметок").set_value(("плохо.csv", b"a,b,c\n1,2,3\n", "text/csv"))
    at.run()
    assert not at.exception, _errors(at)
    assert any("не удалось прочитать файл отметок" in e.value for e in at.error)


def _table(at, column):
    """Единственная таблица страницы (st.dataframe) с таким столбцом — вкладки различаются по столбцам
    (заголовки на странице короткие, ui_correlation.PAGE_NAMES)."""
    hit = [d.value for d in at.dataframe if column in d.value.columns]
    assert len(hit) == 1, [list(d.value.columns)[:2] for d in at.dataframe]
    return hit[0]


def _match(demo, target=None, scale=None):
    """Демо-страница после «Сопоставить» (источник — первая скважина, по TVD); возвращает (at, результат)."""
    at = demo
    if scale:
        _one(at, "selectbox", "Сопоставлять").select(scale)
        at.run()
    if target:
        _one(at, "selectbox", "Скважина-цель").select(target)
        at.run()
    _one(at, "button", "Сопоставить").click()
    at.run()
    assert not at.exception, _errors(at)
    return at, at.session_state["corr_matchings"][0]


def test_matching_tab_reports_and_adds_auto_variant(demo):
    at, m = _match(demo, target="Демо-103")
    assert m.uid == "Демо-101→Демо-103:gr:tvd" and len(m.moved) == 4 and m.match.corr_warp > 0.9 and not m.match.notes
    assert [t.marker for t in m.transfers] == list(demo_tops().markers)
    assert {x.label for x in at.metric} == {"Постоянный сдвиг, м", "Корреляция: без сдвига", "после сдвига", "после деформации"}
    assert len(at.get("plotly_chart")) == 5 and not at.warning and not at.error       # схема, три ствола и рисунок сопоставления
    assert any("Сопоставление — черновик" in c.value for c in at.caption)
    table = _table(at, "MD в источнике, м")
    assert len(table) == 4 and list(table["Пласт"]) == list(demo_tops().markers) and "TVD цели, м" in table
    truth = {(t.well, t.marker): t.md for t in demo_tops().tops}
    assert all(abs(t.top.md - truth[("Демо-103", t.marker)]) < 8.0 for t in m.moved)
    _one(at, "button", "Добавить вариант").click()
    at.run()
    assert not at.exception, _errors(at)
    schemes = at.session_state["corr_schemes"]
    assert [s.name for s in schemes] == ["основная", "авто: Демо-101 → Демо-103"]
    assert len(schemes[1].tops) == 4 and all(t.well == "Демо-103" and t.source == "авто" for t in schemes[1].tops)
    assert len(schemes[0].tops) == 12 and any("добавлен" in t.value for t in at.toast)      # основной не тронут
    assert _one(at, "button", "Обновить вариант «авто: Демо-101 → Демо-103»").label          # повторно — обновить, не задвоить
    diff = _table(at, "MD основной, м")
    assert len(diff) == 4 and set(diff["Скважина"]) == {"Демо-103"} and set(diff["Статус"]) <= {"вариант выше", "вариант ниже"}
    _one(at, "button", "Принять в основной").click()
    at.run()
    assert not at.exception, _errors(at)
    main = at.session_state["corr_schemes"][0]
    assert len(at.session_state["corr_schemes"]) == 1 and len(main.tops) == len(at.data_editor[0].value) == 12
    assert [(t.md, t.source) for t in main.picks("Демо-103", "Ю2 кровля")] == [(m.transfers[0].top.md, "авто")]
    assert all(t.source == "" for t in main.picks("Демо-101")) and any("принят" in t.value for t in at.toast)


def test_link_lines_switch_on_the_scheme(demo):
    at, m = _match(demo)                                                   # цель по умолчанию — вторая скважина
    assert m.uid == "Демо-101→Демо-102:gr:tvd" and not _one(at, "toggle", "Линии связи").value
    assert ui_correlation._link_pairs(at.session_state["corr_wells"], at.session_state) == []
    _one(at, "toggle", "Линии связи").set_value(True)
    at.run()
    assert not at.exception, _errors(at)
    state = at.session_state
    pairs = ui_correlation._link_pairs(state["corr_wells"], state)
    assert len(pairs) == 1 and pairs[0][:2] == ("Демо-101", "Демо-102") and len(pairs[0][2]) > 10
    panel = build_panel(demo_wells(), demo_tops("основная"), links=pairs)
    assert len(panel.links) == len(pairs[0][2]) and not panel.warnings          # линии попадают в интервал схемы
    _one(at, "button", "Убрать результат").click()
    at.run()
    assert at.session_state["corr_matchings"] == [] and not _one(at, "toggle", "Линии связи", optional=True) and not at.metric
    assert any("Выберите скважины" in i.value for i in at.info)


def test_matching_by_md_explains_itself_on_demo(demo):
    """По MD демо-скважины разнесены на сотни метров: команда объясняет это сообщением и не падает."""
    at = demo
    _one(at, "selectbox", "Сопоставлять").select("по MD (стволу)")
    at.run()
    _one(at, "button", "Сопоставить").click()
    at.run()
    assert not at.exception, _errors(at)
    assert at.session_state["corr_matchings"] == [] and any("общих точек у кривых слишком мало" in e.value for e in at.error)
    assert any("Выберите скважины" in i.value for i in at.info) and not at.metric


def test_matching_result_list_keeps_several_pairs(demo):
    at, first = _match(demo)
    at, second = _match(at, target="Демо-103")
    assert [m.uid for m in at.session_state["corr_matchings"]] == ["Демо-101→Демо-103:gr:tvd", first.uid]
    pick = _one(at, "selectbox", "Результат")
    assert pick.value == 0 and len(pick.options) == 2 and pick.options[0].startswith("Демо-101 → Демо-103")
    assert list(_table(at, "MD в источнике, м")["Пласт"].unique()) == list(demo_tops().markers)       # показан новый
    pick.select(1)
    at.run()
    assert not at.exception, _errors(at)
    assert list(_table(at, "MD в источнике, м")["MD в цели, м"]) == [t.top.md for t in first.transfers]   # показан прежний
    next(b for b in at.button if "Демо" in b.label).click()                   # другие данные — результаты к прежним не подходят
    at.run()
    assert not at.exception, _errors(at)
    assert at.session_state["corr_matchings"] == [] and not at.metric and not _one(at, "toggle", "Линии связи", optional=True)


def test_layers_tab_tables_follow_cut(demo):
    at = demo
    layers = _table(at, "ГК среднее")
    assert len(layers) == 9 and list(layers["Скважина"]) == ["Демо-101", "Демо-102", "Демо-103"] * 3
    assert list(layers["Пласт"].unique()) == ["Ю2 кровля – Ю1 кровля", "Ю1 кровля – Прослой А кровля", "Прослой А кровля – Ю1 подошва"]
    assert "Коллектор, %" not in layers and any("сейчас отсечка не задана" in c.value for c in at.caption)
    assert list(layers.columns)[:4] == ["Пласт", "Скважина", "Кровля, м", "Подошва, м"] and layers.loc[0, "Кровля, м"] == 2452.0
    cmp_table = _table(at, "Скважина A")
    assert len(cmp_table) == 9 and list(cmp_table["Скважина A"][:1]) == ["Демо-101"] and list(cmp_table["Скважина B"][:1]) == ["Демо-102"]
    _one(at.sidebar, "number_input", "Отсечка ГК").set_value(60.0)
    at.run()
    assert not at.exception, _errors(at)
    assert float(_table(at, "ГК среднее").loc[0, "Коллектор, %"]) == pytest.approx(54.7, abs=0.1)
    _one(at.sidebar, "multiselect", "Скважины слева направо").set_value(["Демо-103", "Демо-102", "Демо-101"])
    at.run()
    assert list(_table(at, "Скважина A")["Скважина A"][:1]) == ["Демо-103"]    # пары — как на схеме слева направо
    assert list(_table(at, "ГК среднее")["Скважина"]) == ["Демо-103", "Демо-102", "Демо-101"] * 3


def test_petro_tab_table_rigis_and_litho_track(demo):
    """Вкладка «Петрофизика»: свойства пластов на демо — песчаные прослои коллекторы, заглинизированные нет;
    неверные параметры — сообщение без падения; таблица РИГИС — в скачиваниях; дорожка литологии включается
    переключателем и гаснет при неверных параметрах."""
    at = demo
    wells = at.session_state["corr_wells"]
    table = _table(at, "Кгл")
    assert len(table) == 9 and list(table.columns)[:3] == ["Пласт", "Скважина", "Кровля, м"]
    row = table[table["Пласт"] == "Прослой А кровля – Ю1 подошва"].iloc[0]           # первая строка — Демо-101
    assert row["Скважина"] == "Демо-101" and row["Кгл"] == pytest.approx(0.0, abs=1e-9) and row["Кп эфф"] == pytest.approx(0.2112, abs=1e-3)
    assert row["Кв"] == pytest.approx(0.1954, abs=1e-3) and row["Кпр, мД"] == pytest.approx(91.4, abs=0.2) and row["Коллектор"] == "К"
    assert set(table["Коллектор"]) == {"К", "НК"} and float(row["Коллектор, %"]) == pytest.approx(76.9, abs=0.1)
    assert any("Кгл: ГК 40–120 API, модель «Ларионов, молодые отложения»" in c.value for c in at.caption)   # умолчания — как в CLI
    assert not any("нет ГК" in c.value for c in at.caption)
    assert ui_correlation._petro_params(at.session_state) == PetroParams()
    linear = petro_rows(wells, demo_tops(), replace(PetroParams(), vsh_model="linear"))
    clay = float(table.iloc[0]["Кгл"])                                              # «Ю2 кровля – Ю1 кровля» в Демо-101
    assert clay == pytest.approx(0.0038, abs=1e-3) and clay < linear[0]["Кгл"]      # Ларионов даёт меньше линейной
    _one(at, "selectbox", "Модель глинистости").set_value("linear")
    at.run()
    assert not at.exception, _errors(at)
    assert float(_table(at, "Кгл").iloc[0]["Кгл"]) == pytest.approx(linear[0]["Кгл"], abs=1e-3)    # смена модели пересчитывает таблицу
    rigis = ui_correlation._rigis(wells, at.session_state["corr_schemes"][0], at.session_state)
    assert len(rigis) == 9 and rigis[0]["Свита / пласт"] == "Ю2" and rigis[0]["Коллектор *"] == "К"
    assert {r["Коллектор *"] for r in rigis} == {"К", "НК"} and {d.label for d in at.download_button} >= {"Таблица РИГИС (Excel)", "Таблица РИГИС (CSV)"}
    litho = _one(at, "toggle", "Дорожка литологии")
    assert not litho.value and ui_correlation._petro_curves(wells, at.session_state) is None
    litho.set_value(True)
    at.run()
    assert not at.exception, _errors(at)
    curves = ui_correlation._petro_curves(wells, at.session_state)
    assert sorted(curves) == ["Демо-101", "Демо-102", "Демо-103"]
    assert set(curves["Демо-101"]) == {"igr", "vsh", "phit", "phie", "sw", "so", "perm", "collector"}
    _one(at, "number_input", "ГК глин").set_value(30.0)                            # меньше, чем ГК коллектора
    at.run()
    assert any("ГК глин должен быть больше ГК коллектора" in e.value for e in at.error)
    assert ui_correlation._petro_curves(wells, at.session_state) is None
    assert ui_correlation._rigis(wells, at.session_state["corr_schemes"][0], at.session_state) == ()


def test_tabs_need_data_and_wells(make_las, make_dev, tmp_path):
    """Одна скважина без отметок: сопоставлять не с кем, пласты считать не из чего — страница объясняет и не падает."""
    at = AppTest.from_function(_page, default_timeout=900).run()
    make_las(strt=900.0)
    make_dev(md=np.arange(0.0, 1000.1, 10.0))
    at.text_input[0].set_value(str(tmp_path))
    _one(at, "button", "Открыть из папки").click()
    at.run()
    assert not at.exception, _errors(at)
    assert [t.label for t in at.tabs] == ["Сопоставление", "Пласты", "Петрофизика", "Варианты", "Инклинометрия", "Скачать"]
    assert any("хотя бы две скважины" in i.value for i in at.info) and any("хотя бы две кровли" in i.value for i in at.info)
    assert any("Вариантов нет" in i.value for i in at.info)
    shown = {c for d in at.dataframe for c in d.value.columns}                   # ни таблицы пластов, ни сопоставления
    assert not shown & {"Кровля, м", "Скважина A", "MD основной, м", "MD в источнике, м", "Кгл"} and "Пласт" in shown
    assert any(d.label == "Книга Excel" for d in at.download_button) and not _one(at, "selectbox", "Скважина-источник", optional=True)


def test_scheme_from_rows_skips_bad_rows():
    rows = [{"Пласт": "А", "Скважина": "Скв-1", "MD, м": 1500.0},
            {"Пласт": "А", "Скважина": "нет такой", "MD, м": 1600.0},       # скважина не из схемы
            {"Пласт": "", "Скважина": "Скв-1", "MD, м": 1600.0},            # без пласта
            {"Пласт": "Б", "Скважина": "Скв-1", "MD, м": None},             # глубина не введена
            {"Пласт": "Б", "Скважина": " Скв-1 ", "MD, м": "мусор"},
            {"Пласт": "Б", "Скважина": "Скв-1", "MD, м": "1700,5"}]         # запятая из Excel
    scheme = scheme_from_rows(rows, ["Скв-1", "Скв-2"])
    assert [(t.marker, t.well, t.md) for t in scheme.picks("Скв-1")] == [("А", "Скв-1", 1500.0), ("Б", "Скв-1", 1700.5)]
    assert scheme.markers == ["А", "Б"] and scheme.name == "основная"


def test_scheme_from_rows_keeps_source_until_depth_changes():
    sources = {("Скв-1", "А", 1500.0): "авто"}
    row = lambda md: {"Пласт": "А", "Скважина": "Скв-1", "MD, м": md}  # noqa: E731
    assert scheme_from_rows([row(1500.0)], ["Скв-1"], sources).tops[0].source == "авто"
    assert scheme_from_rows([row(1501.0)], ["Скв-1"], sources).tops[0].source == ""      # глубину поправили — «авто» снят


def test_auto_marker():
    """Имя нового пласта с пустым полем: «Кровля N» с первым свободным номером."""
    assert auto_marker(Scheme()) == "Кровля 1" and auto_marker(Scheme(markers=["Ю1 кровля"])) == "Кровля 1"
    scheme = Scheme(markers=["Кровля 2", "Ю1 кровля"])
    assert auto_marker(scheme) == "Кровля 1"
    scheme.add("Скв-1", "Кровля 1", 1500.0)
    assert auto_marker(scheme) == "Кровля 3"


def test_apply_pick():
    """Отбивка по событию: пласт не назван — получается «Кровля N»; тот же пласт в скважине переносится; мимо скважин,
    по пустому ряду и без события — ничего."""
    truth = demo_tops()
    panel = build_panel(demo_wells(), truth)
    frame = panel.wells[2]
    md = truth.picks("Демо-103", "Ю2 кровля")[0].md
    y = float(frame.dmap.d([md])[0])
    event = {"selection": {"points": [{"x": sum(frame.u_depth) / 2, "y": y, "customdata": {"0": round(md, 1)}}]}}
    assert apply_pick(truth, panel, None, "Новый") is None                          # щелчка не было
    outside = {"selection": {"points": [{"x": panel.width + 5, "y": y}]}}
    assert apply_pick(truth, panel, outside, "Новый") is None                       # мимо скважин
    blank = {"selection": {"points": [{"x": sum(frame.u_depth) / 2, "y": panel.d0 + 1.0, "customdata": {"0": 0.0, "1": 1}}]}}
    assert apply_pick(truth, panel, blank, "") is None                              # вне записанного интервала каротажа
    moved = apply_pick(truth, panel, event, " Ю2 кровля ")                          # тот же пласт — перенос
    assert (moved.well, moved.marker, moved.md) == ("Демо-103", "Ю2 кровля", md) and len(truth.tops) == 12
    fresh = apply_pick(truth, panel, event, "Новый")
    assert fresh.source == "" and fresh.md == md and len(truth.tops) == 13
    first = apply_pick(truth, panel, event, "  ")                                   # пустое имя — «Кровля 1»
    second = apply_pick(truth, panel, event, None)                                  # следующая — «Кровля 2»: номер занят
    assert (first.marker, second.marker) == ("Кровля 1", "Кровля 2") and len(truth.tops) == 15


def test_move_pick():
    """Перенос мышкой: кровля, у которой началось движение, встаёт на глубину отпускания — вниз и вверх, с любого
    места линии, пласт указывать не нужно; соседи не трогаются."""
    truth = demo_tops()
    panel = build_panel(demo_wells(), truth)
    depth = lambda w, md: float(panel.wells[w].dmap.d([md])[0])   # noqa: E731  (скважина, MD) → глубина шкалы
    md_at = lambda w, d: round(float(panel.wells[w].dmap.md_at(d)[0]), 1)     # noqa: E731
    mid = lambda w: sum(panel.wells[w].u_depth) / 2 + 1.0          # noqa: E731  середина скважины — не у колонки глубины
    box = lambda w, y0, y1, x1=None: {"selection": {"points": [], "box": [{"x": [mid(w), x1 if x1 is not None else mid(w) + 0.04],
                                                                          "y": [y0, y1]}], "lasso": []}}
    path = lambda w, y0, y1: {"selection": {"points": [], "box": [], "lasso": [{"x": [mid(w)] * 4, "y": [y0, y1, y1, y0]}]}}
    md = truth.picks("Демо-102", "Ю1 подошва")[0].md
    moved = move_pick(truth, panel, box(1, depth(1, md), depth(1, md) + 8.0), "", 3.0)
    assert (moved.well, moved.marker, moved.md) == ("Демо-102", "Ю1 подошва", md_at(1, depth(1, md) + 8.0)) and len(truth.tops) == 12
    assert not truth.picks("Демо-102", "Ю1 подошва")[0].source
    md = truth.picks("Демо-103", "Ю1 кровля")[0].md
    d0 = depth(2, md)
    moved = move_pick(truth, panel, path(2, d0 + 1.0, d0 - 5.0), "", 3.0)          # строго вверх, нажатие на метр ниже линии — в допуске
    assert (moved.well, moved.marker, moved.md) == ("Демо-103", "Ю1 кровля", md_at(2, d0 - 5.0)) and len(truth.tops) == 12
    layer, onto = truth.picks("Демо-101", "Прослой А кровля")[0].md, depth(0, truth.picks("Демо-101", "Ю1 подошва")[0].md)
    moved = move_pick(truth, panel, box(0, depth(0, layer), onto), "", 3.0)        # на глубину соседней кровли
    assert moved.marker == "Прослой А кровля" and moved.md == round(onto, 1)
    assert truth.picks("Демо-101", "Ю1 подошва")[0].md == 2499.5 and len(truth.tops) == 12
    before = sorted((t.well, t.marker, t.md) for t in truth.tops)
    assert move_pick(truth, panel, box(0, onto, onto + 0.5), "", 3.0) is None      # дрожь руки меньше 3 px — не перенос
    assert sorted((t.well, t.marker, t.md) for t in truth.tops) == before
    assert move_pick(truth, panel, None, "", 3.0) is None and move_pick(truth, panel, {"selection": {}}, "", 3.0) is None
    for wrong in (box(0, onto + 4.0, onto + 9.0), path(0, onto + 4.0, onto + 9.0),        # от пустого места
                  box(0, onto + 4.0, onto), path(0, onto + 4.0, onto),                   # кончили у кровли, но начинали не на ней
                  box(0, depth(0, layer), onto, x1=panel.wells[0].u1 + 0.3)):             # потащили в соседнюю скважину
        with pytest.raises(ValueError, match="на линии кровли|одной скважины"):
            move_pick(truth, panel, wrong, "", 3.0)
    assert sorted((t.well, t.marker, t.md) for t in truth.tops) == before
    with pytest.raises(ValueError, match="на линии кровли"):                             # указан пласт — двигается только его кровля
        move_pick(truth, panel, box(0, depth(0, layer), onto), "Ю1 подошва", 3.0)
    named = move_pick(truth, panel, box(0, onto, onto - 6.0), "Ю1 подошва", 3.0)        # на одной глубине две кровли — по названию
    assert named.marker == "Ю1 подошва" and named.md == round(onto - 6.0, 1)
    assert truth.picks("Демо-101", "Прослой А кровля")[0].md == round(onto, 1)
