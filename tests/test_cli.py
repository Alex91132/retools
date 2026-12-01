# -*- coding: utf-8 -*-
"""CLI: команда calc — порт листов «Рейтинг ГТМ» и «Расчёт добычи» (gtm_calc).

Раньше calc считал черновиком production.py с произвольными коэффициентами
(Jd = 0,3, перепад × (1 − 0,3·обв), Рпл = Pi·(1 − 2·Np%)): на первый месяц он давал
обводнённость 85,6 % при Sw = 0,3. Теперь — те же формулы, что на листах книги.
"""
import importlib.util
import math
import os
import re

import pytest

import retools
import retools.__main__ as cli
from retools.gtm_calc import production_rows, rating_row
from retools.resources import data_dir

BOOK = os.environ.get("RETOOLS_BOOK", "")
PARAMS = ["--perm", "250", "--h", "20", "--phi", "0.18", "--sw", "0.3", "--pres", "110", "--pwf", "50"]


def _profile(*argv):
    return cli.calc_profile(cli._build_parser().parse_args(["calc", *argv]))


def _run(capsys, *argv):
    code = cli.main(["calc", *argv])
    return code, capsys.readouterr().out


def test_draft_engine_is_gone():
    assert importlib.util.find_spec("retools.production") is None
    assert not {"produce", "ProductionProfile", "MonthResult"} & set(retools.__all__)


@pytest.mark.parametrize("argv", [[], ["--help"], ["calc", "--help"], ["fa", "--help"], ["pvt", "--help"]])
def test_help_prints(capsys, argv):
    """Справка каждой команды печатается (знак % в тексте экранирован для argparse;
    --help завершает процесс с кодом 0)."""
    try:
        code = cli.main(argv)
    except SystemExit as exit_info:                 # argparse: --help → print_help → SystemExit(0)
        code = exit_info.code
    assert code == 0
    assert "usage:" in capsys.readouterr().out


def test_calc_from_params_follows_sheet_formulas():
    """Строка рейтинга и расчёт добычи — те же функции, что на страницах интерфейса (gtm_calc)."""
    rating, rows = _profile(*PARAMS, "--months", "12")
    obj = cli._example_object()
    ref = rating_row(cli._rating_from_params(cli._build_parser().parse_args(["calc", *PARAMS, "--months", "12"]), obj),
                     obj)
    assert rating == ref
    assert rows == production_rows([ref], obj)
    assert rating["K"] == "ННС" and [r["FM"] for r in rows] == list(range(1, 13))


def test_calc_depletion_is_physically_sensible():
    """Без ППД: давление и дебит падают, обводнённость растёт от начальной, а не с 85 %."""
    rating, rows = _profile(*PARAMS, "--months", "36")
    p = [r["GJ"] for r in rows]
    qo = [r["BE"] for r in rows]
    assert all(b < a for a, b in zip(p, p[1:]))
    assert qo[0] > qo[11] > qo[35] > 0
    assert rows[0]["BD"] < 10 and rows[-1]["BD"] > rows[0]["BD"]
    assert all(r["DT"] == 0 for r in rows)
    assert rows[0]["BE"] == pytest.approx(qo[0]) and math.isfinite(rows[-1]["FV"])


def test_calc_first_month_equals_rating():
    """Первый месяц расчёта — стартовые Qж, Qн и обводнённость строки рейтинга."""
    rating, rows = _profile(*PARAMS, "--months", "3", "--inj-start", "3")
    assert rows[0]["BC"] == pytest.approx(rating["BC"], rel=1e-9)
    assert rows[0]["BE"] == pytest.approx(rating["BE"], rel=1e-9)
    assert rows[0]["BD"] == pytest.approx(rating["BD"], rel=1e-9)


def test_calc_waterflood_and_permeability_act_as_expected():
    base, rows0 = _profile(*PARAMS, "--months", "24")
    flood, rows1 = _profile(*PARAMS, "--months", "24", "--inj-start", "3")
    tight, rows2 = _profile(*PARAMS, "--months", "24", "--perm", "50")
    assert all(r["DT"] == 0 for r in rows0) and rows1[2]["DT"] > 0 and rows1[1]["DT"] == 0
    assert rows1[-1]["GJ"] > rows0[-1]["GJ"] and rows1[-1]["FV"] > rows0[-1]["FV"]
    assert rows2[0]["BE"] < 0.5 * rows0[0]["BE"] and flood["K"] == base["K"] == "ННС"


def test_calc_output_table_and_stop_note(capsys):
    code, out = _run(capsys, *PARAMS, "--months", "9")
    assert code == 0 and "Qн, т/сут" in out and "ННС" in out and "без ППД" in out
    lines = [x for x in out.splitlines() if re.match(r"\d{4}-\d{2}-\d{2}\s+\d+\s+\d+\s", x)]
    assert len(lines) == 9
    code, out = _run(capsys, *PARAMS, "--months", "60", "--qmin", "55")
    assert code == 0 and re.search(r"Остановка: месяц \d+ — Qн ниже минимума 55 т/сут", out)
    lines = [x for x in out.splitlines() if re.match(r"\d{4}-\d{2}-\d{2}\s+\d+\s+\d+\s", x)]
    assert lines and "—" in lines[-1] and len(lines) < 60    # строки после остановки не печатаются


def test_calc_horizontal_well_and_stadium_option():
    book, _ = _profile(*PARAMS, "--len", "300", "--months", "3")
    stad, _ = _profile(*PARAMS, "--len", "300", "--months", "3", "--drainage", "stadium")
    assert book["K"] == "ГС"
    assert book["AZ"] / stad["AZ"] == pytest.approx((4 * 400 * 300 + math.pi * 400 ** 2) /
                                                    (2 * 400 * 300 + math.pi * 400 ** 2), rel=1e-9)


def test_calc_missing_book_is_a_clean_error(capsys):
    code, out = _run(capsys, "--book", str(data_dir() / "no_such_book.xlsm"))
    assert code == 1 and out.startswith("Ошибка:")


@pytest.mark.skipif(not os.path.exists(BOOK), reason="книга недоступна")
def test_calc_from_book_matches_rating_sheet(capsys):
    from retools.gtm_io import _load_values, read_object_sheet, read_rating_rows
    rating, rows = _profile("--book", BOOK, "--well", "1", "--months", "3")
    wb = _load_values(BOOK)
    try:
        ref = read_rating_rows(wb=wb)[0]
        obj = read_object_sheet(wb=wb, sheet=ref["G"])
    finally:
        wb.close()
    expect = rating_row(ref, obj)
    assert [r["FM"] for r in rows] == [1, 2, 3]
    for c in ("BC", "BE", "BD", "AZ"):
        assert rating[c] == pytest.approx(expect[c], rel=1e-12)
    code, out = _run(capsys, "--book", BOOK, "--well", "1", "--months", "3")
    printed = re.search(r"Рейтинг: Qж ([\d.]+) м³/сут, Qн ([\d.]+) т/сут", out)
    assert code == 0 and float(printed.group(2)) == pytest.approx(expect["BE"], abs=0.05)

def test_version_flag(capsys):
    import retools
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "retools" in out and retools.__version__ in out
