# -*- coding: utf-8 -*-
"""Траектория ствола: метод минимума кривизны на точных решениях, приведение файла
к соглашениям модуля (отметки Z, азимуты от магнитного севера), обратный пересчёт
TVD → MD, контроль инклинометрии."""
import math

import numpy as np
import pytest

from retools.correlation.io import read_dev
from retools.correlation.trajectory import Trajectory, dogleg, min_curvature


# --- метод минимума кривизны ----------------------------------------------------------------


def test_min_curvature_straight_well():
    """Прямая наклонная: TVD = MD·cos, отход = MD·sin — точно."""
    md = np.arange(0.0, 1001.0, 100.0)
    dn, de, dtv = min_curvature(md, np.full_like(md, 30.0), np.full_like(md, 90.0))
    assert np.allclose(dtv, md * math.cos(math.radians(30)), atol=1e-9)
    assert np.allclose(de, md * math.sin(math.radians(30)), atol=1e-9) and np.allclose(dn, 0.0)


def test_min_curvature_arc_matches_exact_solution():
    """Дуга 0→90° радиусом 600 м, точки через 5°: TVD = R·sin θ, отход = R·(1 − cos θ) — в пределах 0,2 %."""
    r, th = 600.0, np.radians(np.arange(0.0, 91.0, 5.0))
    dn, de, dtv = min_curvature(r * th, np.degrees(th), np.zeros(len(th)))
    assert np.allclose(dtv, r * np.sin(th), rtol=2e-3) and np.allclose(dn, r * (1 - np.cos(th)), rtol=2e-3)


def test_dogleg_and_dls_are_per_30_metres():
    """Набор с 0 до 3° за 30 м — это 3°/30 м; при шаге 10 м тот же набор даёт 3°/30 м, а не 1°."""
    md = np.array([0.0, 10.0, 20.0, 30.0])
    t = Trajectory.from_stations("x", md, [0.0, 1.0, 2.0, 3.0], [0.0, 0.0, 0.0, 0.0], kb=0.0)
    assert t.dls().tolist() == pytest.approx([3.0, 3.0, 3.0])
    assert dogleg(np.array([0.0, 3.0]), np.array([0.0, 0.0]))[0] == pytest.approx(3.0)


# --- приведение файла к соглашениям ---------------------------------------------------------


@pytest.mark.parametrize("z_mode", ["petrel", "tvd", "abs"])
def test_from_survey_recognises_z_reference(make_dev, z_mode):
    """Столбец Z в файлах отсчитывают по-разному; во всех трёх случаях получаем абсолютную отметку."""
    t = Trajectory.from_survey(read_dev(make_dev(z_mode=z_mode, dls="per30")))
    tvd_td = float(t.tvd[-1])
    assert t.kb == pytest.approx(50.0)
    assert t.z[0] == pytest.approx(50.0) and t.z[-1] == pytest.approx(50.0 - tvd_td)
    assert t.notes == ()                                     # согласованный файл — без замечаний


def test_from_survey_reports_inconsistent_z(make_dev):
    t = Trajectory.from_survey(read_dev(make_dev(z_mode="petrel", bad_tvd=True)))
    assert any("Z не согласован" in n for n in t.notes) and any("TVD расходится" in m for m in t.check())


def test_azimuths_are_aligned_to_coordinates_by_declination(make_dev):
    """AZIM в файле — от магнитного севера, X/Y — в истинной системе: азимуты разворачиваются на склонение из шапки."""
    t = Trajectory.from_survey(read_dev(make_dev(decl=15.23, azim_shift=15.23)))
    assert t.azim_offset == pytest.approx(15.23, abs=0.05)
    assert t.azim == pytest.approx(90.0, abs=0.05)           # ствол идёт на восток, как и координаты
    assert any("магнитное склонение из шапки" in n for n in t.notes)
    assert not any("X/Y расходится" in m for m in t.check())
    assert t.azim_file == pytest.approx(74.77, abs=0.05)


def test_azimuth_rotation_is_fitted_without_declination(make_dev):
    """Склонения в шапке нет: угол поворота подбирается по самому стволу."""
    t = Trajectory.from_survey(read_dev(make_dev(decl=None, azim_shift=12.5)))
    assert t.azim_offset == pytest.approx(12.5, abs=0.05) and any("подобран по стволу" in n for n in t.notes)
    assert not any("X/Y расходится" in m for m in t.check())


def test_dls_column_is_recognised_as_angle_per_step(make_dev):
    """В экспорте Petrel DLS — угол на интервал, а не °/30 м: при шаге 10 м это втрое меньше; модуль замечает и пересчитывает."""
    md = np.arange(0.0, 601.0, 10.0)
    t = Trajectory.from_survey(read_dev(make_dev(md=md, dls="angle")))
    assert any("угол искривления между точками" in n and "шаг 10 м" in n for n in t.notes)
    assert any("максимум 1.5°/30 м" in n for n in t.notes)   # набор 1,5° на 30 м
    assert Trajectory.from_survey(read_dev(make_dev(md=md, dls="per30"))).notes == ()
    assert any("не согласуется" in n for n in Trajectory.from_survey(read_dev(make_dev(md=md, dls="zero"))).notes)


def test_only_angles_build_the_well(make_dev):
    """В файле только MD, зенит и азимут: координаты ствола построены методом минимума кривизны от устья."""
    t = Trajectory.from_survey(read_dev(make_dev(cols=("MD", "INCL", "AZIM"))))
    assert t.x[0] == pytest.approx(1000.0) and t.y[0] == pytest.approx(2000.0)
    assert any("минимума кривизны" in n for n in t.notes)
    assert t.tvd[-1] > 0


def test_missing_kb_and_duplicates_are_handled(make_dev):
    from pathlib import Path
    path = Path(make_dev(encoding="utf-8"))
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = [ln for ln in lines if not ln.startswith("# WELL KB")] + [lines[-1]]   # без KB, с продублированной последней точкой
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    t = Trajectory.from_survey(read_dev(path))
    assert t.kb == 0.0 and any("альтитуда" in n for n in t.notes) and len(t.md) == 21
    assert any("продублированные" in n for n in t.notes)


def test_check_reports_step_and_dls():
    """Разреженная инклинометрия и крутое искривление — предупреждениями; ровно на пределе — без замечания."""
    md = np.array([100.0, 200.0, 300.0, 400.0, 900.0])
    t = Trajectory.from_stations("x", md, [0.0, 15.0, 30.0, 45.0, 45.0], [0.0] * 5, kb=0.0)
    msgs = t.check()
    assert any("начинается с MD 100" in m for m in msgs)
    step, = [m for m in msgs if "шаг больше 50" in m]
    assert "на 4 интервалах" in step and "максимальный 500 м на MD 400" in step        # длинный интервал и его глубина — из одной точки
    assert any("интенсивность искривления до 4.5°/30 м на MD 100" in m for m in msgs)
    limit = Trajectory.from_stations("y", np.arange(0.0, 600.0, 10.0), np.minimum(np.arange(60.0) * 1.0, 42.0), [30.0] * 60, kb=0.0)
    assert limit.dls().max() == pytest.approx(3.0) and not any("интенсивность" in m for m in limit.check())
    flat = Trajectory.from_stations("z", [0.0, 2000.0, 2010.0], [0.0, 0.0, 5.0], [0.0] * 3, kb=0.0)
    assert not any("шаг больше" in m for m in flat.check())          # вертикальный участок в две точки — не замечание


def test_check_names_first_of_equal_dls(monkeypatch):
    """Из равных (с точностью подписи) интервалов называется первый: arccos на разных платформах даёт
    4,4999999… и 4,5000001… в разном порядке, а сообщение должно быть одним и тем же."""
    md = np.array([100.0, 200.0, 300.0, 400.0])
    t = Trajectory.from_stations("x", md, [0.0, 15.0, 30.0, 45.0], [0.0] * 4, kb=0.0)
    monkeypatch.setattr(Trajectory, "dls", lambda self, unit=30.0: np.array([4.4999999, 4.5000001, 4.5]))
    (msg,) = [m for m in t.check() if "интенсивность" in m]
    assert "до 4.5°/30 м на MD 100" in msg


# --- пересчёты ------------------------------------------------------------------------------


def test_md_at_tvd_finds_every_crossing():
    """Ствол с подъёмом в средней части: уровень TVD 470 м пересекается трижды."""
    t = Trajectory(name="s", md=np.array([0.0, 100.0, 300.0, 400.0, 500.0]), x=np.zeros(5), y=np.zeros(5),
                   z=np.array([0.0, -300.0, -500.0, -450.0, -600.0]), incl=np.zeros(5), azim=np.zeros(5), kb=0.0)
    assert t.md_at_tvd(470.0).tolist() == pytest.approx([270.0, 360.0, 413.3333], abs=1e-3)   # спад, подъём, снова спад
    assert t.md_at_tvd(500.0).tolist() == pytest.approx([300.0, 433.3333], abs=1e-3)   # вершина и спад после неё
    assert len(t.md_at_tvd(700.0)) == 0


def test_sample_extrapolates_along_tangent():
    """За последней точкой ствол продолжён по касательной, а не обрезан."""
    md = np.arange(0.0, 1001.0, 100.0)
    t = Trajectory.from_stations("x", md, np.full_like(md, 30.0), np.full_like(md, 90.0), kb=0.0)
    s = t.sample(1500.0)
    assert s["tvd"][0] == pytest.approx(1500.0 * math.cos(math.radians(30)))   # 500 м за последней точкой — по той же касательной
    assert s["x"][0] == pytest.approx(750.0) and s["y"][0] == pytest.approx(0.0)
    assert t.departure(1500.0)[0] == pytest.approx(750.0)


def test_azimuth_wraparound_is_interpolated():
    """Азимут 359° → 1° интерполируется через север (0°), а не через 180°."""
    t = Trajectory.from_stations("x", [0.0, 100.0], [10.0, 10.0], [359.0, 1.0], kb=0.0)
    assert t.sample(50.0)["azim"][0] == pytest.approx(0.0, abs=1e-6)
    assert t.y[-1] > 0 and abs(t.x[-1]) < 1.0                # ствол идёт на север


def test_vertical_and_rows():
    t = Trajectory.vertical("v", kb=100.0, td=250.0)
    assert t.tvd.tolist() == [0.0, 250.0] and t.z.tolist() == [100.0, -150.0]
    assert t.sample(300.0)["tvd"][0] == 300.0
    assert t.md_at_tvd(120.0).tolist() == [120.0]
    rows = Trajectory.from_stations("x", [0.0, 30.0], [0.0, 3.0], [0.0, 0.0], kb=10.0).rows()
    assert list(rows[0]) == ["MD, м", "TVD, м", "АО, м", "X, м", "Y, м", "Зенит, °", "Азимут, °", "DLS, °/30 м"]
    assert rows[0]["DLS, °/30 м"] == pytest.approx(3.0) and rows[1]["DLS, °/30 м"] is None and rows[1]["АО, м"] < 10.0
