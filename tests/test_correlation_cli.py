# -*- coding: utf-8 -*-
"""Команды corr: survey (проверка инклинометрии), panel (схема картинкой из файлов),
match (сопоставление скважин и перенос кровель), layers (пласты и сравнение скважин).

Файлы синтетические — приспособления из conftest.py; реальные данные в репозиторий не входят.
"""
import re

import numpy as np
import openpyxl
import pytest

import retools.__main__ as cli
from retools.correlation import Scheme, Top, read_schemes, schemes_json


def _run(capsys, *argv):
    code = cli.main(["corr", *argv])
    return code, capsys.readouterr().out


def test_corr_without_subcommand_prints_own_help(capsys):
    code, out = _run(capsys)
    assert code == 0 and "panel" in out and "survey" in out and "1:500" in out
    assert "match   — сопоставление скважин" in out and "layers  — пласты" in out


@pytest.mark.parametrize("argv", [["corr", "--help"], ["corr", "panel", "--help"], ["corr", "survey", "--help"],
                                  ["corr", "match", "--help"], ["corr", "layers", "--help"]])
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
    assert "corr  — корреляционные схемы" in out and "correlation" in out and "match (" in out and "layers (" in out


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
    assert code == 1 and "не удалось прочесть ни одного каротажа" in out and "~Curve" in out
    code, out = _run(capsys, "panel", make_las(strt=900.0), make_dev(), "--order", "Скв-2")
    assert code == 1 and "порядок скважин" in out
    code, out = _run(capsys, "panel", make_las(strt=900.0), "--range", "1000", "1000")
    assert code == 1 and "интервал глубины пуст" in out


def _shifted_pair(make_las):
    """Два вертикальных каротажа: в «Скв-2» тот же разрез залегает на 12 м глубже (запись начинается с 1012 м)."""
    md = np.arange(1000.0, 1200.0, 0.2)
    base = 90.0 + 30.0 * np.sin(md / 9.0) + 20.0 * np.exp(-0.5 * ((md - 1070.0) / 3.0) ** 2)
    a = make_las(well="Скв-1", strt=1000.0, step=0.2, curves=(("ГК", "GAPI", base),))
    b = make_las(well="Скв-2", strt=1012.0, step=0.2, curves=(("ГК", "GAPI", base),))
    return a, b, base


def _source_tops():
    return Scheme("основная", ["Ю1", "Ю2"], [Top("Скв-1", "Ю1", 1070.0), Top("Скв-1", "Ю2", 1135.0)])


def test_match_reports_and_writes_variant_file(make_las, tmp_path, capsys):
    """Сдвиг 12 м найден по кривой; кровли источника перенесены в файл варианта, который читается обратно."""
    a, b, _ = _shifted_pair(make_las)
    tops = tmp_path / "кровли.json"
    tops.write_bytes(schemes_json([_source_tops()]))
    out = tmp_path / "авто.json"
    code, text = _run(capsys, "match", a, b, "--source", "Скв-1", "--target", "Скв-2", "--tops", str(tops), "--out", str(out))
    assert code == 0 and "Ошибка" not in text and str(out) in text
    assert "Сопоставление: Скв-1 → Скв-2 по кривой ГК (ГК (GAPI) / ГК (GAPI)), по TVD" in text
    assert "постоянный сдвиг: 12.0 м (глубже в целевой скважине)" in text
    assert re.search(r"корреляция: без сдвига -?[\d.]+, после сдвига [\d.]+, после деформации [\d.]+", text)
    assert re.search(r"интервал сопоставления TVD 1000\.0–1199\.[68] м \(\d+ точек, шаг 0\.20 м\)", text)
    assert "Перенесённые кровли (черновик, источник «авто»):" in text and "Замечание" not in text
    rows = [ln.split() for ln in text.splitlines() if ln.startswith("  Ю")]
    assert [r[0] for r in rows] == ["Ю1", "Ю2"]
    assert [r[2] for r in rows] == ["1070.0", "1135.0"] and [float(r[4]) for r in rows] == pytest.approx([1082.0, 1147.0], abs=0.6)
    assert all(float(r[5]) > 0.8 for r in rows)                                  # TVD источника, TVD цели, MD цели, качество
    (variant,) = read_schemes(out)
    assert variant.name == "авто: Скв-1 → Скв-2" and variant.markers == ["Ю1", "Ю2"]
    assert [(t.well, t.marker, t.source) for t in variant.tops] == [("Скв-2", "Ю1", "авто"), ("Скв-2", "Ю2", "авто")]
    assert [t.md for t in variant.tops] == pytest.approx([1082.0, 1147.0], abs=0.6)
    csv = tmp_path / "авто.csv"
    code, text = _run(capsys, "match", a, b, "--source", "Скв-1", "--target", "Скв-2", "--tops", str(tops),
                      "--scale", "md", "--out", str(csv))
    assert code == 0 and "по MD" in text and csv.read_bytes().startswith(b"\xef\xbb\xbfscheme;well;marker;md;source")
    assert [(t.well, t.marker, t.md, t.source) for t in read_schemes(csv)[0].tops] == \
        [(t.well, t.marker, t.md, t.source) for t in variant.tops]
    no_out = tmp_path / "не-создан.json"
    code, text = _run(capsys, "match", a, b, "--source", "Скв-1", "--target", "Скв-2", "--out", str(no_out))
    assert code == 0 and "В скважине-источнике нет отбивок — переносить нечего." in text
    assert "Файл варианта не создан" in text and not no_out.exists()


def test_match_explains_bad_input(make_las, tmp_path, capsys):
    a, b, _ = _shifted_pair(make_las)
    tops = tmp_path / "кровли.json"
    tops.write_bytes(schemes_json([_source_tops()]))
    base = ("match", a, b, "--tops", str(tops))
    code, out = _run(capsys, *base, "--source", "Нет", "--target", "Скв-2")
    assert code == 1 and "Ошибка: скважины источника «Нет» нет среди прочитанных: Скв-1, Скв-2" in out
    code, out = _run(capsys, *base, "--source", "Скв-1", "--target", "Скв-1")
    assert code == 1 and "должны быть разными" in out
    code, out = _run(capsys, *base, "--source", "Скв-1", "--target", "Скв-2", "--role", "nphi")
    assert code == 1 and "в скважине «Скв-1» нет кривой с ролью «НК»" in out
    code, out = _run(capsys, *base, "--source", "Скв-1", "--target", "Скв-2", "--max-shift", "2")   # предел меньше сдвига
    assert code == 0 and "постоянный сдвиг: 2.0 м" in out and "Ошибка" not in out
    assert "Замечание: сдвиг найден на границе предела поиска (2 м)" in out and "больше половины полосы" in out
    out_txt = tmp_path / "вариант.txt"
    code, out = _run(capsys, *base, "--source", "Скв-1", "--target", "Скв-2", "--out", str(out_txt))
    assert code == 1 and "файл варианта должен быть .json или .csv" in out and not out_txt.exists()
    bad = tmp_path / "плохо.json"
    bad.write_text('{"format": "чужой", "schemes": []}', encoding="utf-8")
    code, out = _run(capsys, "match", a, b, "--source", "Скв-1", "--target", "Скв-2", "--tops", str(bad))
    assert code == 1 and "неизвестный формат файла отметок" in out
    code, out = _run(capsys, "match", str(tmp_path / "нет-файла.las"), "--source", "Скв-1", "--target", "Скв-2")
    assert code == 1 and f"Ошибка: файл «{tmp_path / 'нет-файла.las'}» не найден" in out


def test_layers_prints_tables_and_writes_book_or_csv(make_las, tmp_path, capsys):
    a, b, base = _shifted_pair(make_las)
    tops = tmp_path / "кровли.json"
    tops.write_bytes(schemes_json([Scheme("основная", ["Ю1", "Ю2"], [Top("Скв-1", "Ю1", 1070.0), Top("Скв-1", "Ю2", 1135.0),
                                                                     Top("Скв-2", "Ю1", 1082.0), Top("Скв-2", "Ю2", 1147.0)])]))
    book = tmp_path / "книга.xlsx"
    code, out = _run(capsys, "layers", a, b, "--tops", str(tops), "--gr-cut", "80", "--out", str(book))
    assert code == 0 and "Ошибка" not in out and str(book) in out and out.rstrip().endswith("КБ)")
    assert "Пласты — интервалы между соседними кровлями (2 строки):" in out          # форма слова по числу
    table, cmp_text = out.split("Сравнение скважин по парам (1 пара):")
    rows = [ln.split() for ln in table.splitlines() if ln.startswith("Ю1 – Ю2")]
    assert [r[3] for r in rows] == ["Скв-1", "Скв-2"] and rows[0][4:8] == ["1070.0", "1135.0", "65.0", "65.0"]
    assert rows[1][4:8] == ["1082.0", "1147.0", "65.0", "65.0"]
    share = 100.0 * float(np.mean(base[350:676] < 80.0))
    assert float(rows[0][-1]) == pytest.approx(share, abs=1.0) and float(rows[0][8]) == pytest.approx(float(base[350:676].mean()), abs=0.5)
    assert "расстояние и наклон не считаются" not in out
    (pair,) = [ln.split() for ln in cmp_text.splitlines() if ln.startswith("Ю1 – Ю2")]
    assert pair == ["Ю1", "–", "Ю2", "Скв-1", "Скв-2", "—", "65.0", "65.0", "0.0", "0.0", "12.0", "—"]     # координат нет
    wb = openpyxl.load_workbook(book)
    assert wb.sheetnames == ["Отметки", "Пласты", "Сравнение", "Скважины"] and wb["Пласты"].max_row == 3
    assert [c.value for c in wb["Пласты"][1]][-3:] == ["ГК P10", "ГК P90", "Коллектор, %"]
    csv = tmp_path / "пласты.csv"
    code, out = _run(capsys, "layers", a, b, "--tops", str(tops), "--order", "Скв-2,Скв-1", "--out", str(csv))
    assert code == 0 and "Ошибка" not in out and f"Файл: {csv} ({csv.stat().st_size} Б)" in out    # мелкий файл — в байтах, не «0 КБ»
    text = csv.read_bytes().decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Пласт;Скважина;Кровля MD, м;") and "Коллектор" not in text.splitlines()[0]
    assert text.splitlines()[1].startswith("Ю1 – Ю2;Скв-2;")                              # порядок --order сохранён
    code, out = _run(capsys, "layers", a, b, "--tops", str(tops))                       # без --out — только отчёт
    assert code == 0 and "Пласты — интервалы" in out and "Файл:" not in out


def test_layers_explains_bad_input(make_las, tmp_path, capsys):
    a, b, _ = _shifted_pair(make_las)
    empty = tmp_path / "пусто.json"
    empty.write_bytes(schemes_json([Scheme("основная")]))
    code, out = _run(capsys, "layers", a, b, "--tops", str(empty))
    assert code == 1 and "нужны отметки кровель — задайте --tops" in out
    tops = tmp_path / "кровли.json"
    tops.write_bytes(schemes_json([_source_tops()]))
    other = tmp_path / "таблица.txt"
    code, out = _run(capsys, "layers", a, b, "--tops", str(tops), "--out", str(other))
    assert code == 1 and "--out должен быть .xlsx (книга по схеме) или .csv (таблица пластов)" in out
    code, out = _run(capsys, "layers", a, b, "--tops", str(tops), "--order", "Скв-1")
    assert code == 1 and "--order должен перечислять все скважины: Скв-1, Скв-2" in out
