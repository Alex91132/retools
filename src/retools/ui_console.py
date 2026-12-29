# -*- coding: utf-8 -*-
"""Консоль программы — то же, что видит пользователь в окне запуска.

Здесь убирается то, что Python и Streamlit печатают в неё без пользы для пользователя.
Модуль не зависит от Streamlit: фильтр ставится один раз на процесс, где работает сервер.
"""
from __future__ import annotations

import logging


class _IgnoreConnectionReset(logging.Filter):
    """Пропускает записи цикла asyncio об ошибке в обработчике, если это ConnectionResetError."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        if not isinstance(exc, ConnectionResetError):
            return True
        try:
            text = record.getMessage()
        except (TypeError, ValueError):   # запись плохо сформирована — не прятать её
            return True
        return not text.startswith("Exception in callback")


def silence_connection_reset() -> None:
    """Не печатать трейсбек, когда браузер обрывает соединение при уходе со страницы.

    Сетевой цикл asyncio в Windows (Proactor) на этом падает в shutdown сокета с
    ConnectionResetError и пишет в консоль целый трейсбек — при каждом переключении
    страницы. На работу это не влияет (известная особенность Windows), поэтому такие
    записи не печатаются; остальные ошибки цикла печатаются как раньше.
    """
    logger = logging.getLogger("asyncio")
    if not any(isinstance(f, _IgnoreConnectionReset) for f in logger.filters):
        logger.addFilter(_IgnoreConnectionReset())


__all__ = ["silence_connection_reset"]
