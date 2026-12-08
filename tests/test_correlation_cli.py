# -*- coding: utf-8 -*-
"""Команды corr: survey (проверка инклинометрии) и panel (схема картинкой из файлов).

Файлы синтетические — приспособления из conftest.py; реальные данные в репозиторий не входят.
"""
import numpy as np
import pytest

import retools.__main__ as cli
from retools.correlation import Scheme, Top, schemes_json


def _run(capsys, *argv):
    code = cli.main(["corr", *argv])
    return code, capsys.readouterr().out


def test_corr_without_subcommand_prints_own_help(capsys):
    code, out = _run(capsys)
    assert code == 0 and "panel" in out and "survey" in out and "1:500" in out


@pytest.mark.parametrize("argv", [["corr", "--help"], ["corr", "panel", "--help"], ["corr", "survey", "--help"]])
def test_corr_help_prints(capsys, argv):
    """--help у каждой подкоманды завершает процесс с кодом 0."""
    try:
        code = cli.main(argv)
    except SystemExit as exit_info:                 # argparse: --help → print_help → SystemExit(0)
        code = exit_info.code
    assert code == 0 and "usage: retools corr" in capsys.readouterr().out


def test_info_and_main_help_mention_corr(capsys):
    assert cli.main(["info"]) == 0
    out = capsys.readouterr().out
    assert "corr  — корреляционные схемы" in out and "correlation" in out


def test_survey_prints_summary_notes_and_table(make_dev, capsys):
    """Сводка, замечания и выборка точек: начало, конец ствола и точка наибольшей интенсивности."""
    incl = np.r_[np.zeros(8), np.linspace(4.0, 10.0, 4), np.zeros(9)]           # спад 10° на интервале 330–360 м
    path = make_dev(md=np.arange(0.0, 601.0, 30.0), incl=incl)
    code, out = _run(capsys, "survey", path)
    assert code == 0
    assert "Скв-1: 21 точек, MD 0–600 м" in out and "устье X 1000 Y 2000" in out and "KB 50 м" in out
    assert "! интенсивность искривления до 10.0°/30 м на MD 330 м" in out and "заметка: столбец DLS не согласуется" in out
    table = [ln for ln in out.splitlines() if len(ln.split()) >= 8 and ln.split()[0].isdigit()]
    assert [ln.split()[0] for ln in table] == ["0", "30", "60", "330", "570", "600"] and out.count("...") == 2
    assert table[3].split()[-1] == "10.00" and table[-1].rstrip().endswith("—")   # вершина DLS; дальше забоя интенсивности нет
    code, out = _run(capsys, "survey", "--all", path)
    table = [ln for ln in out.splitlines() if len(ln.split()) >= 8 and ln.split()[0].isdigit()]
    assert code == 0 and len(table) == 21 and "..." not in out


def test_survey_reports_remarks_and_bad_file(make_dev, tmp_path, capsys):
    steep = make_dev(name="Крутая", md=np.array([0.0, 100.0, 200.0, 300.0]), incl=[0.0, 15.0, 30.0, 45.0], dls=False)
    broken = tmp_path / "плохо.dev"
    broken.write_text("не инклинометрия", encoding="cp1251")
    code, out = _run(capsys, "survey", steep, str(broken))
    assert code == 1 and "Ошибка" in out and "Крутая" in out
    assert "! интенсивность искривления до 4.5°/30 м" in out               # замечание — с «!», заметки — без


def test_panel_writes_png_svg_pdf(make_las, make_dev, tmp_path, capsys):
    pytest.importorskip("matplotlib")
    las = make_las(strt=900.0, step=0.2, curves=(("ГК", "GAPI", np.linspace(120.0, 40.0, 1001)),
                                                 ("ИК", "ОММ", np.linspace(5.0, 45.0, 1001)),
                                                 ("НК", "ДЕ", np.linspace(0.30, 0.18, 1001)),
                                                 ("ПЛ", "ГСМ3", np.linspace(2.47, 2.33, 1001))))
    dev = make_dev(md=np.arange(0.0, 1100.1, 10.0), incl=np.linspace(0.0, 20.0, 111))
    tops = tmp_path / "отметки.json"
    tops.write_bytes(schemes_json([Scheme("основная", ["А"], [Top("Скв-1", "А", 1000.0)]),
                                   Scheme("вариант", ["А"], [Top("Скв-1", "А", 1003.0)])]))
    out = tmp_path / "схема.png"
    code, text = _run(capsys, "panel", las, dev, "--tops", str(tops), "--gr-cut", "70", "--sheet", "1:500", "--out", str(out))
    assert code == 0 and out.read_bytes().startswith(b"\x89PNG") and "Ошибка" not in text
    assert "Скв-1" in text and "шкала TVD, м" in text and str(out) in text
    svg = tmp_path / "схема.svg"
    code, text = _run(capsys, "panel", las, dev, "--scale", "ao", "--order", "Скв-1", "--range", "980", "1020",
                      "--spacing", "distance", "--out", str(svg))
    assert code == 0 and svg.read_bytes().startswith(b"<?xml") and "шкала АО, м" in text
    pdf = tmp_path / "схема.pdf"
    code, text = _run(capsys, "panel", las, dev, "--no-traj", "--sheet", "масштаб", "--out", str(pdf))
    assert code == 1 and "масштаб задаётся" in text and not pdf.exists()
    code, _ = _run(capsys, "panel", las, dev, "--no-traj", "--out", str(pdf))
    assert code == 0 and pdf.read_bytes().startswith(b"%PDF")


def test_panel_explains_bad_input(make_las, make_dev, tmp_path, capsys):
    pytest.importorskip("matplotlib")
    bad = tmp_path / "плохо.las"
    bad.write_text("мусор", encoding="cp1251")
    code, out = _run(capsys, "panel", str(bad), make_dev(name="Одиночная"))
    assert code == 1 and "не удалось прочесть ни одного кароттажа" in out and "~Curve" in out
    code, out = _run(capsys, "panel", make_las(strt=900.0), make_dev(), "--order", "Скв-2")
    assert code == 1 and "порядок скважин" in out
    code, out = _run(capsys, "panel", make_las(strt=900.0), "--range", "1000", "1000")
    assert code == 1 and "интервал глубины пуст" in out
