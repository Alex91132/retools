# -*- coding: utf-8 -*-
"""Запуск без командной строки: launch.py и его обёртки — запустить_RE_Tools.bat и run.sh.

Сам запуск программы (окружение, установка, Streamlit) проверен вручную и в CI
через run.sh --check; здесь — то, что можно проверить без установки.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(path: Path):
    # launch.py лежит в корне репозитория, а не в src: он нужен ещё до установки пакета
    spec = importlib.util.spec_from_file_location("_launch", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


launch = _load(ROOT / "launch.py")


# --- ставить или не ставить -------------------------------------------------------


def test_need_install_without_stamp(tmp_path):
    assert launch.need_install(tmp_path / "retools-installed.txt", "abc") is True


def test_need_install_with_stamp_of_the_same_pyproject(tmp_path):
    stamp = tmp_path / "retools-installed.txt"
    stamp.write_text("abc\r\n", encoding="utf-8")  # bat-файл 0.8.0 писал CRLF через certutil
    assert launch.need_install(stamp, "abc") is False


def test_need_install_after_pyproject_change(tmp_path):
    stamp = tmp_path / "retools-installed.txt"
    stamp.write_text("old", encoding="utf-8")
    assert launch.need_install(stamp, "new") is True


def test_digest_is_the_md5_of_pyproject():
    expected = hashlib.md5((ROOT / "pyproject.toml").read_bytes()).hexdigest()
    assert launch.pyproject_digest() == expected


# --- порт и сообщения программы ---------------------------------------------------


def test_free_port_skips_busy_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        assert launch.free_port(port, port + 5) != port


def test_free_port_reports_when_all_are_busy():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        with pytest.raises(OSError):
            launch.free_port(port, port)


def test_relay_strips_colour_codes_and_streamlit_greeting(capsys):
    class FakeProc:
        stdout = iter([
            "\x1b[34mℹ\x1b[0m  You can now view your Streamlit app in your browser.\x1b[0m\n",
            "\x1b[0m\n",
            "  \x1b[34mURL: \x1b[0m\x1b[1mhttp://127.0.0.1:8501\x1b[0m\n",
            "  Help agents write better Streamlit apps?\n",
            "  Install the official Streamlit skills by running \x1b[36m[1mstreamlit skills\x1b[0m in your terminal.\n",
            "  2026-12-29 12:26:26.701 Uvicorn server started on 127.0.0.1:8502\n",
            "  \x1b[34mNetwork URL: \x1b[0m\x1b[1mhttp://192.168.1.5:8501\x1b[0m\n",
        ])

    launch.relay(FakeProc())

    # адрес для этой машины печатает сам launch.py; адрес сети остаётся — он нужен на сервере
    assert capsys.readouterr().out.splitlines() == [
        "  2026-12-29 12:26:26.701 Uvicorn server started on 127.0.0.1:8502",
        "  Network URL: http://192.168.1.5:8501",
    ]


def _fake_start(monkeypatch, ready, returncode=0, alive=True):
    """Подменяет всё, что launch.start запускает наружу; возвращает списки вызовов."""
    started, opened = [], []
    monkeypatch.setattr(launch, "free_port", lambda: 8501)
    monkeypatch.setattr(launch, "wait_ready", lambda port, proc=None, timeout=launch.READY_TIMEOUT: ready)
    monkeypatch.setattr(launch.subprocess, "Popen",
                        lambda cmd, **kw: started.append(cmd)
                        or SimpleNamespace(stdout=iter([]), wait=lambda: returncode,
                                           poll=lambda: None if alive else returncode))
    monkeypatch.setattr(launch.threading, "Thread",
                        lambda target, args, daemon: SimpleNamespace(start=lambda: None, join=lambda timeout=None: None))
    monkeypatch.setattr(launch.webbrowser, "open", lambda url: opened.append(url) or True)
    return started, opened


def test_start_opens_browser_once_ready(monkeypatch, capsys):
    started, opened = _fake_start(monkeypatch, ready=True)

    assert launch.start(Path("python"), server=False) == 0

    assert opened == ["http://127.0.0.1:8501"]
    cmd = started[0]
    assert cmd[cmd.index("--server.port") + 1] == "8501"
    assert cmd[cmd.index("--server.address") + 1] == "127.0.0.1"
    assert cmd[cmd.index("--server.headless") + 1] == "true"
    assert "--server.showEmailPrompt" in cmd and "--browser.gatherUsageStats" in cmd
    out = capsys.readouterr().out
    assert "Программа открыта в браузере: http://127.0.0.1:8501" in out
    assert "Не закрывайте это окно" in out


def test_start_in_server_mode_listens_everywhere_and_opens_nothing(monkeypatch, capsys):
    started, opened = _fake_start(monkeypatch, ready=True)

    assert launch.start(Path("python"), server=True) == 0

    assert opened == []
    assert "--server.address" not in started[0]
    assert "Режим сервера" in capsys.readouterr().out


def test_start_without_answer_opens_nothing_and_says_so(monkeypatch, capsys):
    _, opened = _fake_start(monkeypatch, ready=False)

    assert launch.start(Path("python"), server=False) == 0

    assert opened == []
    out = capsys.readouterr().out
    assert "не ответила" in out and "http://127.0.0.1:8501" in out
    assert "Не закрывайте это окно" in out


def test_start_when_program_stops_at_once_does_not_wait_a_minute(monkeypatch, capsys):
    _, opened = _fake_start(monkeypatch, ready=False, returncode=1, alive=False)

    assert launch.start(Path("python"), server=False) == 1

    assert opened == []
    out = capsys.readouterr().out
    assert "остановилась, не запустившись" in out
    assert "Не закрывайте это окно" not in out


def test_start_environment_disables_colour_and_buffering(monkeypatch):
    seen = {}

    def popen(cmd, **kw):
        seen.update(kw)
        return SimpleNamespace(stdout=iter([]), wait=lambda: 0, poll=lambda: None)

    monkeypatch.setattr(launch, "free_port", lambda: 8501)
    monkeypatch.setattr(launch, "wait_ready", lambda port, proc=None, timeout=launch.READY_TIMEOUT: True)
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    monkeypatch.setattr(launch.threading, "Thread",
                        lambda target, args, daemon: SimpleNamespace(start=lambda: None, join=lambda timeout=None: None))
    monkeypatch.setattr(launch.webbrowser, "open", lambda url: True)

    launch.start(Path("python"), server=False)

    assert seen["env"]["NO_COLOR"] == "1"
    assert seen["env"]["PYTHONUNBUFFERED"] == "1"
    # только ввод-вывод: PYTHONUTF8 поменял бы кодировку по умолчанию для файлов самой программы
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8:replace"
    assert seen["stdout"] == launch.subprocess.PIPE   # сообщения программы идут через launch.py
    assert seen["stderr"] == launch.subprocess.STDOUT
    assert seen["cwd"] == launch.ROOT


def test_venv_python_per_os():
    if os.name == "nt":
        assert launch.venv_python() == launch.VENV / "Scripts" / "python.exe"
    else:
        assert launch.venv_python() == launch.VENV / "bin" / "python"


# --- обёртки ----------------------------------------------------------------------


def test_bat_is_ascii_with_crlf():
    # cmd.exe читает батник в кодовой странице OEM (кириллица в файле стала бы мусором)
    # и ошибается на переходах к меткам в файле с одними LF, а архив GitHub хранит файлы как есть
    data = next(ROOT.glob("*_RE_Tools.bat")).read_bytes()
    assert all(b < 128 for b in data)
    assert data.count(b"\n") == data.count(b"\r\n")


def test_run_sh_has_lf_and_shebang():
    data = (ROOT / "run.sh").read_bytes()
    assert data.startswith(b"#!/usr/bin/env bash\n")
    assert b"\r" not in data
