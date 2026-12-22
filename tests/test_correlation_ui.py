# -*- coding: utf-8 -*-
"""Страница «Корреляция скважин» (Streamlit AppTest): демо-пример, смена шкалы, отбивка
кликом, наложение варианта, скачивания — и разбор таблицы отметок.

Streamlit и plotly — необязательный extra [ui]; там, где они не установлены (CI), тесты пропускаются.
Выделение на схеме задаётся через session_state виджета — это то же состояние, что присылает браузер.
"""
import json

import numpy as np
import pytest

from retools.correlation import FORMAT, Scheme, Top, build_panel, demo_tops, demo_wells, schemes_json

pytest.importorskip("streamlit")
pytest.importorskip("plotly")
pytest.importorskip("matplotlib")

from streamlit.testing.v1 import AppTest  # noqa: E402

from retools.ui_correlation import apply_pick, scheme_from_rows  # noqa: E402


def _page():
    from retools.ui_correlation import render    # AppTest исполняет исходник функции в чистом модуле — импорт внутри
    render()


def _errors(at):
    return [e.value for e in at.exception]


def _one(container, kind, text):
    """Элемент по части подписи — ровно один."""
    hit = [x for x in getattr(container, kind) if text in x.label]
    assert len(hit) == 1, [x.label for x in getattr(container, kind)]
    return hit[0]


DOWNLOADS = {"Картинка PNG": ".png", "Схема SVG": ".svg", "Схема PDF": ".pdf", "Отметки JSON (все варианты)": ".json",
             "Отметки CSV (основной вариант)": ""}            # метка кнопки → расширение прикреплённого файла


@pytest.fixture
def demo():
    """Страница с открытым демо-примером — свежая для каждого теста."""
    at = AppTest.from_function(_page, default_timeout=900).run()
    assert not at.exception, _errors(at)
    next(b for b in at.button if "Демо" in b.label).click()
    at.run()
    assert not at.exception, _errors(at)
    return at


def _click(at, well: int, md: float):
    """Щелчок по колонке глубины скважины с номером well на глубине md (по шкале TVD)."""
    frame = build_panel(demo_wells(), demo_tops("основная")).wells[well]
    at.session_state[f"corr_panel_{at.session_state['corr_ver']}_pick"] = {
        "selection": {"points": [{"x": sum(frame.u_depth) / 2, "y": float(frame.dmap.d([md])[0])}], "point_indices": [0]}}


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
    assert any(f"Данные: папка «{tmp_path}»: 2 файлов" in c.value for c in at.caption)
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
    _one(at.sidebar, "selectbox", "Шкала глубины").select("по кровле пласта — подвес")
    at.run()
    _one(at.sidebar, "selectbox", "Кровля, на которую").select("Ю1 подошва")
    _one(at.sidebar, "number_input", "Верх, м").set_value(-20.0)
    _one(at.sidebar, "number_input", "Низ, м").set_value(40.0)
    at.run()
    assert not at.exception, _errors(at)
    assert any("Шкала: TVD от кровли «Ю1 подошва», м" in c.value for c in at.caption)
    assert _one(at.sidebar, "multiselect", "Скважины слева направо").value == ["Демо-103", "Демо-101", "Демо-102"]


def test_click_pick_updates_table(demo):
    """Щелчок по колонке глубины скважины 102 на 3,2 м ниже кровли Ю1: в таблице появляется строка."""
    at = demo
    _one(at, "selectbox", "Работа со схемой").select("отбивка кликом")
    _one(at, "text_input", "Пласт для новой отбивки").set_value("Новая кровля")
    at.run()
    md = demo_tops().picks("Демо-102", "Ю1 кровля")[0].md + 3.2
    ver = at.session_state["corr_ver"]
    _click(at, 1, md)
    at.run()
    assert not at.exception, _errors(at)
    tops = [t for t in at.session_state["corr_schemes"][0].tops if t.marker == "Новая кровля"]
    assert [(t.well, t.md) for t in tops] == [("Демо-102", round(md, 1))]
    rows = at.data_editor[0].value
    assert len(rows) == 13 and "Новая кровля" in set(rows["Пласт"])
    assert at.session_state["corr_ver"] == ver + 1                       # выделение сброшено — щелчок не повторится
    assert any("Новая кровля" in t.value and "2944.70" in t.value for t in at.toast)


def test_click_pick_moves_existing_top(demo):
    """Кровля пласта в скважине одна: повторный щелчок тем же пластом переносит отбивку, а не дублирует."""
    at = demo
    _one(at, "selectbox", "Работа со схемой").select("отбивка кликом")
    _one(at, "text_input", "Пласт для новой отбивки").set_value("Ю1 кровля")
    at.run()
    _click(at, 0, 2476.4)
    at.run()
    assert not at.exception, _errors(at)
    picks = [(t.well, t.md) for t in at.session_state["corr_schemes"][0].picks("Демо-101", "Ю1 кровля")]
    assert picks == [("Демо-101", 2476.4)] and len(at.data_editor[0].value) == 12


def test_click_without_marker_name_warns(demo):
    at = demo
    _one(at, "selectbox", "Работа со схемой").select("отбивка кликом")
    at.run()
    _click(at, 0, 2460.0)
    at.run()
    assert not at.exception, _errors(at)
    assert any("укажите пласт" in w.value for w in at.warning) and len(at.data_editor[0].value) == 12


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


def test_apply_pick():
    truth = demo_tops()
    panel = build_panel(demo_wells(), truth)
    frame = panel.wells[2]
    md = truth.picks("Демо-103", "Ю2 кровля")[0].md
    event = {"selection": {"points": [{"x": sum(frame.u_depth) / 2, "y": float(frame.dmap.d([md])[0])}]}}
    with pytest.raises(ValueError, match="укажите пласт"):
        apply_pick(truth, panel, event, "  ")
    assert apply_pick(truth, panel, None, "Новый") is None                          # щелчка не было
    outside = {"selection": {"points": [{"x": panel.width + 5, "y": float(frame.dmap.d([md])[0])}]}}
    assert apply_pick(truth, panel, outside, "Новый") is None                       # мимо скважин
    added = apply_pick(truth, panel, event, " Ю2 кровля ")                          # тот же пласт — перенос
    assert (added.well, added.marker, added.md) == ("Демо-103", "Ю2 кровля", md) and len(truth.tops) == 12
    fresh = apply_pick(Scheme(), panel, event, "Новый")
    assert fresh.source == "" and fresh.md == md
