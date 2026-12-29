# -*- coding: utf-8 -*-
"""Что программа пишет в консоль — то есть в окно запуска: ничего лишнего.

При запуске в один клик консоль видит пользователь, а не разработчик. Три источника
мусора убраны в 0.8.1: устаревший параметр ширины (предупреждение на каждый вызов),
смешанные колонки таблиц и трейсбек asyncio об обрыве соединения браузером.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "retools"


# --- ширина элементов ---------------------------------------------------------------


def test_pages_do_not_use_the_deprecated_width_parameter():
    pages = sorted(p.name for p in SRC.glob("ui_*.py") if p.name != "ui_theme.py")
    assert pages, "страницы не найдены"
    offenders = [name for name in pages if "use_container_width" in (SRC / name).read_text(encoding="utf-8")]
    assert offenders == [], offenders


def test_stretch_is_a_parameter_of_every_element_that_pages_use():
    pytest.importorskip("streamlit")
    import inspect

    import streamlit as st

    from retools import ui_theme

    (key,) = ui_theme.STRETCH
    elements = (st.dataframe, st.data_editor, st.plotly_chart, st.button, st.form_submit_button, st.download_button)
    unknown = [e.__name__ for e in elements if key not in inspect.signature(e).parameters]
    assert unknown == [], (key, unknown)


def test_stretch_prefers_the_new_parameter_when_streamlit_has_it():
    pytest.importorskip("streamlit")
    import inspect

    import streamlit as st

    from retools import ui_theme

    if "width" in inspect.signature(st.dataframe).parameters:
        assert ui_theme.STRETCH == {"width": "stretch"}
    else:
        assert ui_theme.STRETCH == {"use_container_width": True}


# --- обрыв соединения браузером -----------------------------------------------------


def _record(message: str, exc: BaseException | None, args: tuple = ()) -> logging.LogRecord:
    if exc is None:
        return logging.LogRecord("asyncio", logging.ERROR, __file__, 1, message, args, None)
    try:
        raise exc
    except type(exc):
        return logging.LogRecord("asyncio", logging.ERROR, __file__, 1, message, args, sys.exc_info())


def test_connection_reset_in_asyncio_callback_is_dropped_and_other_errors_pass():
    from retools import ui_console

    ui_console.silence_connection_reset()
    ui_console.silence_connection_reset()   # повторный вызов (новый прогон app.py) не дублирует фильтр
    logger = logging.getLogger("asyncio")
    assert sum(isinstance(f, ui_console._IgnoreConnectionReset) for f in logger.filters) == 1

    reset = ConnectionResetError(10054, "Удаленный хост принудительно разорвал существующее подключение")
    handle = ("_ProactorBasePipeTransport._call_connection_lost(None)",)
    assert not logger.filter(_record("Exception in callback %s", reset, handle))
    assert logger.filter(_record("Exception in callback %s", ValueError("настоящая ошибка"), handle))
    assert logger.filter(_record("Unhandled error in event loop", reset))
    assert logger.filter(_record("Exception in callback %s", None, handle))
    # запись с лишними аргументами не должна ронять фильтр
    assert logger.filter(_record("Unhandled error in event loop", reset, handle))
