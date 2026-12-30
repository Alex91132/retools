# -*- coding: utf-8 -*-
"""Дымовой тест интерфейса (Streamlit AppTest): страницы «Подбор компоновки» и «Расчёт добычи»
выполняются на примерах без исключений, новые настройки работают.

Streamlit — необязательный extra [ui]; там, где он не установлен (CI), тест пропускается.
"""
import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402


def _rigis_page():
    from retools.ui_rigis import render
    render()


def _gtm_page():
    from retools.ui_gtm import render
    render()


@pytest.fixture(scope="module")
def rigis():
    return AppTest.from_function(_rigis_page, default_timeout=900).run()


@pytest.fixture(scope="module")
def gtm():
    return AppTest.from_function(_gtm_page, default_timeout=900).run()


def _errors(at):
    return [e.value for e in at.exception]


def _set(at, kind, text, value):
    """Задать значение виджету и перезапустить страницу.

    Виджет ищется заново после каждого прогона: set_value на объекте, полученном до
    предыдущего run(), AppTest молча игнорирует.
    """
    hit = [x for x in getattr(at, kind) if text in x.label]
    assert len(hit) == 1, [x.label for x in getattr(at, kind)]
    hit[0].set_value(value)
    at.run()
    assert not at.exception, _errors(at)
    return hit[0].value


def _texts(at, kind):
    return [x.value for x in getattr(at, kind)]


def test_rigis_page_runs_on_demo(rigis):
    """Подбор компоновки на примере 4210H: без исключений, Qн при пределе 5 % — 528,9 т/сут
    (с перетоками по пласту, включёнными по умолчанию)."""
    assert not rigis.exception, _errors(rigis)
    shown = {m.label: m.value for m in rigis.metric}
    assert shown["Qн, т/сут"] == "528,9", shown
    assert not any("знак отметки" in w for w in _texts(rigis, "warning"))
    assert any("Рзаб постоянное" in c for c in _texts(rigis, "caption"))      # под графиком прогноза — режим Рзаб
    assert _totals(rigis)["подобранная"] == pytest.approx(268.1, abs=0.1)


def test_rigis_contact_with_other_sign_is_accepted_and_warns(rigis):
    """ВНК можно задать отрицательной отметкой; если её знак не совпадает со знаком АО выгрузки — предупреждение,
    в том же соглашении — предупреждения нет, прогноз пересчитан, и надпись «параметры изменились» не висит."""
    assert _set(rigis, "number_input", "ВНК, АО", -1625.0) == -1625.0
    assert any("ВНК -1625" in w and "знак отметки" in w for w in _texts(rigis, "warning"))
    _set(rigis, "number_input", "ВНК, АО", 1625.0)
    assert not any("знак отметки" in w for w in _texts(rigis, "warning")), _texts(rigis, "warning")
    assert _totals(rigis)["подобранная"] == pytest.approx(272.6, abs=0.1)      # подошвенная вода учтена
    assert not any("Параметры изменились" in w for w in _texts(rigis, "warning"))
    _set(rigis, "number_input", "ВНК, АО", 0.0)
    assert _totals(rigis)["подобранная"] == pytest.approx(268.1, abs=0.1)


def test_rigis_lowering_bottomhole_pressure(rigis):
    """«Рзаб мин.» больше нуля — Рзаб снижается вслед за Рпл: нефти за горизонт больше, подпись меняется."""
    base = _totals(rigis)["подобранная"]
    _set(rigis, "number_input", "Рзаб мин., атм", 30.0)
    deep = _totals(rigis)["подобранная"]
    assert deep > base * 1.5, (base, deep)
    assert any("Рзаб снижается вслед за Рпл, но не ниже 30" in c for c in _texts(rigis, "caption"))
    _set(rigis, "number_input", "Рзаб мин., атм", 0.0)
    assert any("Рзаб постоянное" in c for c in _texts(rigis, "caption"))


def _totals(at):
    """Накопленная нефть по вариантам за горизонт — из таблицы итогов."""
    for table in at.dataframe:
        try:
            df = table.value
        except Exception:  # noqa: BLE001 — не-табличные данные
            continue
        if df is not None and list(df.columns)[:2] == ["Вариант", "Qн нач., т/сут"]:
            return dict(zip(df["Вариант"], df["Нефть, тыс. т"].astype(float)))
    raise AssertionError("таблица итогов не найдена")


def test_gtm_page_runs_on_example(gtm):
    assert not gtm.exception, _errors(gtm)
    assert _oip(gtm) == pytest.approx(2482.5, abs=0.1)                    # НГЗ скважины 1 — как в книге


def test_gtm_stadium_option_lowers_reserves(gtm):
    """Галочка «стадион» убирает повтор полосы 2·R·L: НГЗ скважины 1 — 2482,5 → 2080,0 тыс. т."""
    _set(gtm, "checkbox", "Площадь дренирования", True)
    assert _oip(gtm) == pytest.approx(2080.0, abs=0.1)
    _set(gtm, "checkbox", "Площадь дренирования", False)
    assert _oip(gtm) == pytest.approx(2482.5, abs=0.1)


def _oip(at):
    """НГЗ скважины 1 из таблицы рейтинга."""
    for table in at.dataframe:
        try:
            df = table.value
        except Exception:  # noqa: BLE001
            continue
        if df is not None and "НГЗ, тыс. т" in list(df.columns):
            return float(df["НГЗ, тыс. т"].iloc[0])
    raise AssertionError("таблица рейтинга не найдена")


def _console_warnings(monkeypatch, page):
    """Что Streamlit пишет в консоль уровня «предупреждение» при прогоне страницы —
    то есть в окно запуска. Логгеры Streamlit не передают записи корневому, поэтому
    перехватывается сам метод warning."""
    import logging

    seen = []
    original = logging.Logger.warning

    def warning(self, message, *args, **kwargs):
        if self.name.startswith("streamlit"):
            seen.append(message % args if args else message)
        return original(self, message, *args, **kwargs)

    monkeypatch.setattr(logging.Logger, "warning", warning)
    AppTest.from_function(page, default_timeout=900).run()
    return seen


_NOISY = ("Please replace", "hide_index", "Arrow-incompatible")


def test_rigis_page_is_quiet_in_the_console(monkeypatch):
    """0.8.0: при каждой загрузке страницы в окне запуска — «Please replace `use_container_width`
    with `width`», замечание про hide_index в редакторе зон (после отбора пустых строк индекс
    переставал быть 0, 1, 2…) и «Converting Arrow-incompatible dataframe columns» для таблицы
    прорывов (в одной колонке числа и «нет»)."""
    noisy = [m for m in _console_warnings(monkeypatch, _rigis_page) if any(p in m for p in _NOISY)]
    assert noisy == [], noisy


def test_gtm_page_is_quiet_in_the_console(monkeypatch):
    noisy = [m for m in _console_warnings(monkeypatch, _gtm_page) if any(p in m for p in _NOISY)]
    assert noisy == [], noisy


def _theory_page():
    from retools.ui_theory import render
    render("gr")


def test_theory_page_is_quiet_in_the_console(monkeypatch):
    noisy = [m for m in _console_warnings(monkeypatch, _theory_page) if any(p in m for p in _NOISY)]
    assert noisy == [], noisy
