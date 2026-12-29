# -*- coding: utf-8 -*-
"""Запуск RE Tools без командной строки.

Его вызывают запустить_RE_Tools.bat (Windows) и run.sh (Linux, macOS). Скрипт ставит
программу в окружение .venv рядом с собой — один раз, потом только если изменился
pyproject.toml, — и запускает её, открывая адрес в браузере сам, как только программа
ответит. Только стандартная библиотека: пакет в этот момент ещё не установлен.

    python launch.py            запустить
    python launch.py --check    подготовить окружение и показать версии, не запуская
    RETOOLS_HEADLESS=1          режим сервера: слушать все интерфейсы, браузер не открывать
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
STAMP = VENV / "retools-installed.txt"
FIRST_PORT, LAST_PORT = 8501, 8510
READY_TIMEOUT = 60.0

# Цветовые коды, которые Streamlit пишет в терминал, и его приветствие: адрес мы
# печатаем сами, по-русски, поэтому строки с ним не повторяем.
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
NOISE = re.compile(
    r"You can now view your Streamlit app|^\s*URL:"
    r"|Help agents write better Streamlit apps|streamlit skills"
)


def say(text: str = "") -> None:
    print(text, flush=True)


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def pyproject_digest() -> str:
    return hashlib.md5((ROOT / "pyproject.toml").read_bytes()).hexdigest()


def need_install(stamp: Path | None = None, digest: str | None = None) -> bool:
    """Программу ещё не ставили или pyproject.toml изменился с тех пор."""
    stamp = STAMP if stamp is None else stamp
    digest = pyproject_digest() if digest is None else digest
    try:
        return stamp.read_text(encoding="utf-8").strip() != digest
    except OSError:
        return True


def free_port(first: int = FIRST_PORT, last: int = LAST_PORT) -> int:
    for port in range(first, last + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise OSError(f"нет свободного порта с {first} по {last}")


def wait_ready(port: int, proc: subprocess.Popen | None = None, timeout: float = READY_TIMEOUT) -> bool:
    """Ждёт, пока программа ответит на запрос самопроверки (или остановится)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with opener.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as answer:
                if answer.read().strip() == b"ok":
                    return True
        except OSError:
            pass
        if proc is not None and proc.poll() is not None:
            return False
        time.sleep(0.5)
    return False


def run(cmd: list[str]) -> int:
    return subprocess.run(cmd, cwd=ROOT).returncode


def prepare() -> Path:
    """Создаёт окружение и ставит программу, если нужно. Возвращает его python."""
    py = venv_python()
    if not py.exists():
        say("Создаю окружение — один раз...")
        if run([sys.executable, "-m", "venv", str(VENV)]):
            hint = "" if os.name == "nt" else " На Ubuntu и Debian нужен пакет python3-venv: sudo apt install python3-venv."
            sys.exit("Не удалось создать окружение." + hint)
    if need_install():
        say("Ставлю программу и её зависимости. Первый раз это несколько минут, нужен интернет...")
        if run([str(py), "-m", "pip", "install", "--quiet", "--upgrade", "pip"]):
            sys.exit("Не удалось обновить pip. Проверьте подключение к интернету и запустите снова.")
        if run([str(py), "-m", "pip", "install", "--progress-bar", "off", "-e", f"{ROOT}[ui]"]):
            sys.exit("Не удалось поставить зависимости. Проверьте подключение к интернету и запустите снова.")
        STAMP.write_text(pyproject_digest(), encoding="utf-8")
    return py


def versions(py: Path) -> str:
    out = subprocess.run(
        [str(py), "-c", "import retools, streamlit; print(f'retools {retools.__version__}, Streamlit {streamlit.__version__}')"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if out.returncode:
        sys.exit("Программа не импортируется в окружении. Сообщение:\n" + out.stderr.strip())
    return out.stdout.strip()


def relay(proc: subprocess.Popen) -> None:
    """Печатает сообщения программы без цветовых кодов."""
    assert proc.stdout is not None
    for line in proc.stdout:
        line = ANSI.sub("", line).strip()
        if line and not NOISE.search(line):
            say("  " + line)


def start(py: Path, server: bool) -> int:
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    cmd = [
        str(py), "-m", "streamlit", "run", "app.py",
        "--server.headless", "true",
        "--server.port", str(port),
        "--server.showEmailPrompt", "false",
        "--browser.gatherUsageStats", "false",
    ]
    if not server:
        cmd += ["--server.address", "127.0.0.1"]
    # PYTHONIOENCODING, а не PYTHONUTF8: последний поменял бы кодировку по умолчанию
    # для файлов, которые читает сама программа.
    env = dict(os.environ, PYTHONIOENCODING="utf-8:replace", PYTHONUNBUFFERED="1", NO_COLOR="1")

    say("Запускаю RE Tools...")
    proc = subprocess.Popen(
        cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    relay_thread = threading.Thread(target=relay, args=(proc,), daemon=True)
    relay_thread.start()
    try:
        if not wait_ready(port, proc):
            relay_thread.join(timeout=10)   # сообщения программы — раньше этой строки
            if proc.poll() is None:
                say(f"Программа не ответила за {int(READY_TIMEOUT)} с по адресу {url}. Её сообщения — выше.")
            else:
                say("Программа остановилась, не запустившись. Её сообщения — выше.")
        elif server:
            say(f"Программа запущена: {url}. Режим сервера — браузер не открывается.")
        elif webbrowser.open(url):
            say(f"Программа открыта в браузере: {url}")
        else:
            say(f"Откройте программу в браузере: {url}")
        if proc.poll() is None:
            say("Не закрывайте это окно: закроете — программа остановится.")
        code = proc.wait()
        relay_thread.join(timeout=10)
        return code
    except KeyboardInterrupt:
        proc.terminate()
        return proc.wait()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if sys.version_info < (3, 10):
        sys.exit("Нужен Python 3.10 или новее. Установите его с https://www.python.org/downloads/ и запустите снова.")
    parser = argparse.ArgumentParser(description="Запуск RE Tools без командной строки.")
    parser.add_argument("--check", action="store_true", help="подготовить окружение и показать версии, не запуская")
    args = parser.parse_args(argv)

    py = prepare()
    if args.check:
        say(f"Окружение готово: {versions(py)}")
        return 0
    try:
        return start(py, server=bool(os.environ.get("RETOOLS_HEADLESS")))
    except OSError as exc:
        sys.exit(f"Не удалось запустить программу: {exc}")


if __name__ == "__main__":
    sys.exit(main())
