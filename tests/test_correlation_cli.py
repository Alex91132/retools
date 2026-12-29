# -*- coding: utf-8 -*-
"""Команды corr: survey (проверка инклинометрии), panel (схема картинкой из файлов),
match (сопоставление скважин и перенос кровель), layers (пласты и сравнение скважин),
petro (петрофизика по кривым и таблица РИГИС).

Файлы синтетические — приспособления из conftest.py; реальные данные в репозиторий не входят.
"""
import re

import numpy as np
import openpyxl
import pytest

import retools.__main__ as cli
from retools.correlation import Scheme, Top, read_schemes, schemes_json
from retools.rigis_io import read_rigis_table


def _run(capsys, *argv):
    code = cli.main(["corr", *argv])
    return code, capsys.readouterr().out


def test_corr_without_subcommand_prints_own_help(capsys):
    code, out = _run(capsys)
    assert code == 0 and "panel" in out and "survey" in out and "1:500" in out
    assert "match   — сопоставление скважин" in out and "layers  — пласты" in out
    assert "petro   — петрофизика по кривым" in out


@pytest.mark.parametrize("argv", [["corr", "--help"], ["corr", "panel", "--help"], ["corr", "survey", "--help"],
                                  ["corr", "match", "--help"], ["corr", "layers", "--help"], ["corr", "petro", "--help"]])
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
    assert "petro (петрофизика" in out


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


def _petro_well(make_las, tmp_path):
    """Вертикальная скважина: прослой коллектора 1060–1080 м (ГК 45 API, УЭС 40 Ом·м, плотность 2,32) в глинах
    (115 API, 5 Ом·м, 2,52); отметки — кровля пласта, кровля и подошва прослоя."""
    md = np.arange(1000.0, 1200.0, 0.2)
    sand = (md > 1060.1) & (md < 1079.9)
    las = make_las(well="Скв-1", strt=1000.0, step=0.2, curves=(("ГК", "GAPI", np.where(sand, 45.0, 115.0)),
                                                              ("ИК", "ОММ", np.where(sand, 40.0, 5.0)),
                                                              ("ПЛ", "ГСМ3", np.where(sand, 2.32, 2.52))))
    tops = tmp_path / "кровли.json"
    tops.write_bytes(schemes_json([Scheme("основная", ["Ю1 кровля", "Прослой кровля", "Ю1 подошва"],
                                          [Top("Скв-1", "Ю1 кровля", 1000.0), Top("Скв-1", "Прослой кровля", 1060.0),
                                           Top("Скв-1", "Ю1 подошва", 1080.0)])]))
    return las, tops


def test_petro_prints_table_and_writes_rigis(make_las, tmp_path, capsys):
    """Свойства прослоя считаются вручную (Кгл 0,0144, Кп 0,2, Кв 0,25, Кпр 71,554 мД); таблица РИГИС — файл .xlsx,
    который читает страница «Подбор компоновки»; без кривой пористости прослой не признаётся коллектором."""
    las, tops = _petro_well(make_las, tmp_path)
    code, out = _run(capsys, "petro", las, "--tops", str(tops))
    assert code == 0 and "Ошибка" not in out and "Предупреждение" not in out
    assert "Кгл: ГК 40–120 API, модель «Ларионов, молодые отложения»" in out and "Кп: по плотности (скелет 2,65, флюид 1 г/см³)" in out
    assert "Свойства пластов (2 строки):" in out and "Скв-1: есть все нужные кривые — ГК, плотность, УЭС" in out
    rows = [ln.split() for ln in out.splitlines() if ln.startswith(("Ю1 кровля", "Прослой"))]
    assert [r[:5] for r in rows] == [["Ю1", "кровля", "–", "Прослой", "кровля"], ["Прослой", "кровля", "–", "Ю1", "подошва"]]
    assert rows[0][5:] == ["Скв-1", "1000.0", "1060.0", "60.0", "0.836", "0.079", "0.079", "1.0", "1.082", "0.0", "НК"]
    assert rows[1][5:] == ["Скв-1", "1060.0", "1080.0", "20.0", "0.014", "0.2", "0.2", "0.25", "71.554", "98.0", "К"]
    assert "Файл:" not in out and "черновик" in out
    book = tmp_path / "ригис.xlsx"
    code, out = _run(capsys, "petro", las, "--tops", str(tops), "--out", str(book))
    assert code == 0 and f"Файл: {book}" in out and "открывается на странице «Подбор компоновки»" in out
    slices, names = read_rigis_table(str(book))
    assert len(slices) == 2 and names["vsh"] == "Кгл"
    shale, sand = slices
    assert (shale.well, shale.formation, shale.top, shale.bottom, shale.h) == ("Скв-1", "Ю1", 1000.0, 1060.0, 60.0)
    assert (shale.vsh, shale.phi, shale.sw) == pytest.approx((0.8359, 0.0788, 1.0), abs=1e-4)
    assert (shale.collector, shale.perm, shale.saturation) == ("НК", 0.0, "неколлектор")
    assert (sand.formation, sand.top, sand.bottom, sand.h, sand.top_tvd) == ("Прослой", 1060.0, 1080.0, 20.0, 0.0)
    assert (sand.vsh, sand.phit, sand.phi, sand.sw, sand.res) == pytest.approx((0.0144, 0.2, 0.2, 0.25, 40.0), abs=1e-4)
    assert (sand.perm, sand.collector, sand.saturation) == (pytest.approx(71.554, abs=1e-3), "К", "нефть")
    csv = tmp_path / "ригис.csv"
    code, out = _run(capsys, "petro", las, "--tops", str(tops), "--vsh", "linear", "--phi-from", "nphi", "--out", str(csv))
    assert code == 0 and "Скв-1: нет кривой для пористости (по нейтронной) — Кп и Кпр не считаются" in out
    lines = csv.read_bytes().decode("utf-8-sig").splitlines()
    assert lines[0].startswith("№ скважины;Свита / пласт;Кровля, иг;") and lines[0].endswith("Коллектор *")
    assert lines[1].endswith(";;;0.9375;0.0;;;неколлектор;НК")                         # Кп, Кпр и Кв пустые
    assert lines[2].startswith("Скв-1;Прослой;1060.0;1080.0;") and lines[2].endswith(";;;0.0625;0.0;;;неколлектор;НК")


def test_petro_explains_bad_input(make_las, tmp_path, capsys):
    las, tops = _petro_well(make_las, tmp_path)
    code, out = _run(capsys, "petro", las, "--tops", str(tops), "--gr-max", "30")
    assert code == 1 and "Ошибка: ГК глин должен быть больше ГК коллектора" in out
    code, out = _run(capsys, "petro", las, "--tops", str(tops), "--rw", "0")
    assert code == 1 and "параметр «сопротивление пластовой воды» должен быть больше нуля" in out
    other = tmp_path / "таблица.txt"
    code, out = _run(capsys, "petro", las, "--tops", str(tops), "--out", str(other))
    assert code == 1 and "--out должен быть .xlsx (таблица РИГИС) или .csv" in out and not other.exists()
    with pytest.raises(SystemExit) as exit_info:                    # --tops обязателен: argparse печатает справку
        cli.main(["corr", "petro", las])
    assert exit_info.value.code == 2 and "--tops" in capsys.readouterr().err
