# -*- coding: utf-8 -*-
"""Скважина корреляционной схемы: роли кривых по названиям, сопоставление кароттажа
с инклинометрией, поведение без инклинометрии."""
import shutil

import numpy as np
import pytest

from retools.correlation import ROLES, Well, guess_roles, load_wells, read_dev, read_las


def test_guess_roles_russian_and_english_names():
    """Мнемоники «Горизонта+» и стандартные латинские распознаются в одни и те же роли."""
    rus = {m: (u, m) for m, u in (("ГК (GAPI)", "GAPI"), ("ИКФ16В_Ш (ОММ)", "ОММ"), ("ВК_НКТ_ПЕСЧ (ДЕ)", "ДЕ"),
                                  ("ПЛ_ГГ (ГСМ3)", "ГСМ3"), ("DEPTH", ""))}
    assert guess_roles(rus, exclude="DEPTH") == {
        "gr": "ГК (GAPI)", "res": "ИКФ16В_Ш (ОММ)", "nphi": "ВК_НКТ_ПЕСЧ (ДЕ)", "rhob": "ПЛ_ГГ (ГСМ3)"}
    lat = {"GR": ("API", "Gamma Ray"), "RT": ("OHMM", "Resistivity"), "NPHI": ("V/V", "Neutron"),
           "RHOB": ("G/C3", "Density"), "DT": ("US/M", "Sonic"), "SP": ("MV", "Spontaneous Potential"),
           "CALI": ("MM", "Caliper"), "DEPTH": ("M", "Depth")}
    assert guess_roles(lat, exclude="DEPTH") == {
        "gr": "GR", "res": "RT", "nphi": "NPHI", "rhob": "RHOB", "dt": "DT", "sp": "SP", "cali": "CALI"}
    assert ROLES == ("gr", "res", "nphi", "rhob", "dt", "sp", "cali")


def test_guess_roles_gives_one_role_per_curve():
    """Два гамма-кароттажа спорят за роль ГК: побеждает кривая с единицей; вторая роль не достаётся."""
    r = guess_roles({"GR": ("API", ""), "GRSAND": ("API", ""), "SGR": ("", "Spectral GR"), "CALI": ("MM", "")})
    assert r == {"gr": "GR", "cali": "CALI"}
    assert guess_roles({"PE": ("B/E", "Photoelectric"), "DEPTH": ("M", "")}, exclude="DEPTH") == {}


def test_well_from_las_with_survey(make_las, make_dev):
    las = read_las(make_las(curves=(("ГК", "GAPI", [100.0, 90.0, 80.0, 70.0]),), strt=400.0, step=10.0))
    w = Well.from_las(las, read_dev(make_dev(md=np.arange(0.0, 601.0, 100.0))))
    assert w.name == "Скв-1" and w.roles == {"gr": "ГК (GAPI)"} and w.kb == 50.0 and (w.x, w.y) == (1000.0, 2000.0)
    assert w.tvd().shape == (4,) and w.tvd(400.0)[0] < 400.0 and w.z(np.array([400.0]))[0] < 50.0
    assert w.notes == [] and w.source["las"].endswith(".las") and w.source["dev"].endswith(".dev")
    assert w.label("ГК (GAPI)") == "ГК (GAPI)"


def test_well_without_survey_is_vertical(make_las):
    w = Well.from_las(read_las(make_las()))
    assert w.traj is None and w.kb is None and w.z() is None
    assert w.tvd().tolist() == pytest.approx([1000.0, 1000.2, 1000.4]) and w.logged == (1000.0, 1000.4)
    assert any("вертикальн" in n for n in w.notes) and w.x is None


def test_logged_skips_null_edges(make_las):
    w = Well.from_las(read_las(make_las(curves=(("ГК", "GAPI", [-999.25, 80.0, 70.0, 60.0, -999.25]),))))
    assert w.logged == pytest.approx((1000.2, 1000.6))
    empty = Well.from_las(read_las(make_las(curves=(("ГК", "GAPI", [-999.25] * 3),))))
    assert empty.logged == pytest.approx((1000.0, 1000.4))                # всё пусто — весь интервал LAS


def test_frame_lists_well_facts(make_las, make_dev):
    w = Well.from_las(read_las(make_las(strt=400.0, step=10.0)), read_dev(make_dev()))
    row = w.frame()
    assert row["Скважина"] == "Скв-1" and row["KB, м"] == 50.0 and row["Кароттаж MD, м"] == "400.0–420.0"
    tvd = [float(x) for x in row["TVD, м"].split("–")]
    assert tvd[0] < 400.0 and tvd[1] - tvd[0] < 20.0 and row["АО, м"].startswith("-")   # ствол наклонный: TVD меньше MD
    assert row["Отходление, м"] > 0 and row["Кривые"].startswith("ГК=") and (row["X, м"], row["Y, м"]) == (1000.0, 2000.0)


def test_load_wells_pairs_by_name_then_by_file_name(make_las, make_dev, tmp_path):
    a = make_las(well="Скв-1")
    b = make_las(well="Скв-2")
    d1 = make_dev(name="Скв-1")
    d2 = make_dev(name="другое имя")
    shutil.move(b, tmp_path / "Скв-2.las")
    shutil.move(d2, tmp_path / "Скв-2.dev")               # имя в шапке не совпало — сойдёт имя файла
    wells, warn = load_wells([a, d1, str(tmp_path / "Скв-2.las"), str(tmp_path / "Скв-2.dev")])
    assert [w.name for w in wells] == ["Скв-1", "Скв-2"] and warn == []
    assert all(w.traj is not None for w in wells)


def test_load_wells_reports_unmatched_survey_and_bad_file(make_las, make_dev, tmp_path):
    (tmp_path / "broken.las").write_text("мусор", encoding="cp1251")
    (tmp_path / "notes.txt").write_text("не кароттаж", encoding="cp1251")
    wells, warn = load_wells([make_las(well="Скв-1"), make_dev(name="Скважина-9"), str(tmp_path / "broken.las"),
                               str(tmp_path / "notes.txt")])
    assert [w.name for w in wells] == ["Скв-1"] and wells[0].traj is None
    assert any("не сопоставлена" in w and "Скважина-9" in w for w in warn)
    assert any("неизвестный тип" in w for w in warn) and any("~Curve" in w for w in warn)
    assert load_wells([]) == ([], [])


def test_load_wells_numbers_duplicate_names(make_las):
    wells, _ = load_wells([make_las(well="Скв-1"), make_las(well="Скв-1")])
    assert [w.name for w in wells] == ["Скв-1", "Скв-1 (2)"]


def test_load_wells_roles_override(make_las):
    path = make_las(curves=(("XX", "API", [1.0] * 30), ("YY", "ОММ", [2.0] * 30)))
    wells, _ = load_wells([path])
    assert wells[0].roles == {"gr": "XX (API)", "res": "YY (ОММ)"}
    (w,), _ = load_wells([path], roles={"gr": "YY (ОММ)", "res": None})
    assert w.roles == {"gr": "YY (ОММ)"}                                     # None — роль выключена
    (w,), _ = load_wells([path], roles={"Скв-1": {"gr": "XX", "res": "YY"}})
    assert w.roles == {"gr": "XX (API)", "res": "YY (ОММ)"}                   # достаточно имени без единицы


def test_label_for_plain_curves():
    w = Well(name="x", depth=np.arange(3.0), curves={"GR": np.ones(3)}, units={"GR": "API"}, descr={"GR": "Gamma Ray"},
             roles={"gr": "GR"})
    assert w.label("GR") == "GR (API) — Gamma Ray"
    assert w.curve("gr").tolist() == [1.0, 1.0, 1.0] and w.curve("res") is None
