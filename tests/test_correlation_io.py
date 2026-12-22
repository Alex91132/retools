# -*- coding: utf-8 -*-
"""Чтение кароттажа (LAS 2.0) и инклинометрии (Petrel .dev): кодировки, WRAP, NULL, футы,
отсутствующие заголовки. Файлы синтетические, реальными данными проверяется
tests/test_correlation_realdata.py (переменная RETOOLS_CORR_DIR)."""
import numpy as np
import pytest

from retools.correlation.io import FT, decode_text, read_dev, read_las

# --- кодировка -----------------------------------------------------------------------------


def test_decode_text_detects_encoding():
    """Windows-1251, UTF-8 (с BOM и без), UTF-16 и DOS CP866 распознаются по содержимому."""
    assert decode_text("Опорная1".encode("cp1251")) == ("Опорная1", "cp1251")
    assert decode_text("Скв-1".encode("utf-8")) == ("Скв-1", "utf-8")
    assert decode_text(b"\xef\xbb\xbf" + "Опорная1".encode("utf-8")) == ("Опорная1", "utf-8")
    assert decode_text("Опорная1".encode("utf-16"))[0] == "Опорная1"
    assert decode_text("Опорная1".encode("cp866")) == ("Опорная1", "cp866")   # DOS-текст через 1251 читается без ошибок — различаем по кириллице


# --- LAS -----------------------------------------------------------------------------------


def test_read_las_horizon_style(make_las):
    """Файл в стиле «Горизонт+»: windows-1251, имя кривой с единицей в скобках, NULL, время в поле DATE."""
    path = make_las(well="Скв-7", curves=(("ГК", "GAPI", [90.0, 80.0, -999.25]), ("ИК", "ОММ", [5.0, 8.0, 12.0])))
    las = read_las(path)
    assert las.well == "Скв-7" and las.depth_mnemonic == "DEPTH"
    assert list(las.curves) == ["ГК (GAPI)", "ИК (ОММ)"]
    assert las.units == {"DEPTH": "", "ГК (GAPI)": "GAPI", "ИК (ОММ)": "ОММ"}
    assert las.descr["ГК (GAPI)"] == "ГК (GAPI)"
    assert np.isnan(las.curves["ГК (GAPI)"][2]) and las.curves["ИК (ОММ)"].tolist() == [5.0, 8.0, 12.0]
    assert np.allclose(las.depth, [1000.0, 1000.2, 1000.4]) and las.null == -999.25
    assert las.params["COMP"] == "ООО «Нефть»" and las.params["DATE"].endswith("14:01:18")
    assert las.units["DEPTH"] == "" and las.params["STRT"] == "1000.00000000"


def test_read_las_wrap_yes(make_las):
    """WRAP YES: числа перенесены строками по 80 символов — читаются так же, как в одну строку."""
    vals = [50.0 + k for k in range(60)]
    a = read_las(make_las(curves=(("ГК", "GAPI", vals),), wrap="YES"))
    b = read_las(make_las(curves=(("ГК", "GAPI", vals),), wrap="NO"))
    assert a.curves["ГК (GAPI)"].tolist() == b.curves["ГК (GAPI)"].tolist() == vals
    assert len(a.depth) == 60


def test_read_las_descending_depth_is_reversed(make_las):
    """STEP < 0 (глубина убывает): строки разворачиваются, глубина растёт."""
    las = read_las(make_las(step=-0.2, curves=(("ГК", "GAPI", [70.0, 80.0, 90.0]),)))
    assert las.depth.tolist() == pytest.approx([999.6, 999.8, 1000.0]) and las.curves["ГК (GAPI)"].tolist() == [90.0, 80.0, 70.0]
    assert any("STEP < 0" in n for n in las.notes)


def test_read_las_restores_depth_from_strt_and_step(make_las):
    """Столбец глубины из NULL: глубина восстановлена по STRT/STEP, с записью в notes."""
    las = read_las(make_las(depth=False))
    assert np.allclose(las.depth, [1000.0, 1000.2, 1000.4]) and any("STRT/STEP" in n for n in las.notes)


def test_read_las_feet_are_converted(make_las):
    las = read_las(make_las(depth_unit="FT", strt=3280.84))
    assert las.depth[0] == pytest.approx(1000.0, abs=1e-3) and any("футов" in n for n in las.notes)
    assert abs(FT - 0.3048) < 1e-12


def test_read_las_errors(tmp_path):
    (tmp_path / "no_curves.las").write_text("~Well\nWELL.  A : WELL\n~Ascii\n1 2 3\n", encoding="cp1251")
    with pytest.raises(ValueError, match="~Curve"):
        read_las(tmp_path / "no_curves.las")
    (tmp_path / "bad.las").write_text("~Curve\nDEPTH . : D\nGR.API : GR\n~Ascii\n1.0 abc\n", encoding="cp1251")
    with pytest.raises(ValueError, match="abc"):
        read_las(tmp_path / "bad.las")


# --- инклинометрия -------------------------------------------------------------------------


def test_read_dev_petrel_export(make_dev):
    s = read_dev(make_dev(name="Скв-5", x0=1234.5, y0=9876.5, kb=87.25, decl=15.1))
    assert s.name == "Скв-5" and s.meta == {"name": "Скв-5", "x0": "1234.5000", "y0": "9876.5000", "kb": "87.25",
                                            "declination": "15.10"}
    assert set(s.columns) == {"md", "x", "y", "z", "tvd", "dx", "dy", "azim", "incl", "dls"}
    assert len(s.columns["md"]) == 21 and s.columns["md"][0] == 0.0 and s.columns["incl"][-1] == pytest.approx(30.0)


def test_read_dev_without_header_uses_petrel_order(make_dev):
    s = read_dev(make_dev(header=False))
    assert set(s.columns) >= {"md", "tvd", "x"} and s.name == "dev1"      # имя — из имени файла


def test_read_dev_only_md_incl_azim(make_dev):
    s = read_dev(make_dev(cols=("MD", "INCL", "AZIM")))
    assert set(s.columns) == {"md", "incl", "azim"}


def test_read_dev_rejects_unknown_columns_and_text(make_dev):
    from pathlib import Path
    with pytest.raises(ValueError, match="столбц"):
        read_dev(make_dev(header=False, cols=("MD", "X", "Y", "Z", "TVD")))
    bad = Path(make_dev(encoding="utf-8"))
    bad.write_text(bad.read_text(encoding="utf-8").replace("\t30.0000\t", "\tтридцать\t", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="не число"):
        read_dev(bad)
