# -*- coding: utf-8 -*-
"""Автосопоставление скважин по кривой: DTW, постоянный сдвиг, деформация и перенос кровель.

Пары скважин синтетические, с заранее известным ответом: в скважине B тот же разрез, что в A,
залегает на 12 м глубже, а ниже 1150 м (по A) растянут на 8 %. Наклонная скважина — тот же
разрез по TVD, поэтому сопоставление по MD для неё не годится, а по TVD находит сдвиг.
"""
import math

import numpy as np
import pytest

from retools.correlation import (Scheme, Top, Well, common_curves, corr_text, demo_tops, demo_wells, dtw, match_report,
                                 match_wells, run_matching, transfer_tops, transferred_scheme)
from retools.correlation.match import Matching, _best_shift, _corr, _standardize
from retools.correlation.trajectory import Trajectory

SHIFT, STRETCH, AT = 12.0, 1.08, 1150.0


def _true(d):
    """Глубина в A → глубина в B."""
    return np.where(d > AT, AT + (d - AT) * STRETCH, d) + SHIFT


def _from_b(db):
    """Обратно: глубина в B → глубина в A."""
    return np.where(db > AT + SHIFT, AT + (db - AT - SHIFT) / STRETCH, db - SHIFT)


def _base(d):
    """Разрез: фон и семь аномалий разной ширины и знака."""
    out = np.full_like(d, 90.0)
    for c, w, a in ((1012, 2.5, -45), (1030, 4, 30), (1055, 3, -40), (1070, 6, 35), (1110, 3, -50), (1135, 5, 25),
                    (1175, 3, -45)):
        out += a * np.exp(-0.5 * ((d - c) / w) ** 2)
    return out


def _noise(n, sigma, seed):
    rng = np.random.default_rng(seed)
    return sigma * np.convolve(rng.standard_normal(n + 20), np.ones(21) / 21, mode="valid")


def _pair(gap=True):
    """Вертикальные скважины A и B; в B — разрыв записи каротажа, если gap."""
    md_a = np.round(np.arange(1000.0, 1200.0, 0.2), 1)
    va = _base(md_a) + _noise(len(md_a), 6.0, 1)
    md_b = np.round(np.arange(1000.0, 1205.0, 0.2), 1)
    vb = np.interp(_from_b(md_b), md_a, va) + _noise(len(md_b), 2.0, 2)
    if gap:
        vb[300:330] = np.nan
    a = Well(name="A", depth=md_a, curves={"GR": va}, roles={"gr": "GR"})
    b = Well(name="B", depth=md_b, curves={"GR": vb}, roles={"gr": "GR"})
    return a, b


def _deviated(md_a, va):
    """Наклонная скважина: тот же разрез (со сдвигом и растяжением) по TVD; каротаж записан по MD."""
    md_s = np.arange(0.0, 1500.1, 10.0)
    incl = np.interp(md_s, [0.0, 200.0, 600.0, 1500.0], [0.0, 0.0, 30.0, 30.0])
    traj = Trajectory.from_stations("Н", md_s, incl, np.full(len(md_s), 90.0), kb=0.0)
    md = np.round(np.arange(1000.0, 1500.0, 0.2), 1)
    v = np.interp(_from_b(traj.tvd_at(md)), md_a, va) + _noise(len(md), 2.0, 3)
    return Well(name="Н", depth=md, curves={"GR": v}, roles={"gr": "GR"}, traj=traj)


# --- DTW ---------------------------------------------------------------------------------------


def test_dtw_identical_series_takes_diagonal():
    x = np.sin(np.arange(50) / 3)
    path, cost = dtw(x, x, band=5)
    assert path.shape == (50, 2) and (path[:, 0] == path[:, 1]).all()
    assert cost == pytest.approx(0.0, abs=1e-12) and dtw(x, x, 0)[0].tolist() == [[i, i] for i in range(50)]


def test_dtw_path_stays_in_band_and_joins_the_ends():
    """Путь идёт от первой пары к последней шагами по сетке, не выходит из полосы и не замечает пропусков."""
    rng = np.random.default_rng(0)
    x = np.cumsum(rng.standard_normal(120))
    x[30:36] = np.nan
    y = np.roll(x, 3) + 0.5 * rng.standard_normal(120)
    y[70] = np.nan
    path, cost = dtw(x, y, band=4)
    i, j = path[:, 0], path[:, 1]
    assert path[0].tolist() == [0, 0] and path[-1].tolist() == [119, 119]
    di, dj = np.diff(i), np.diff(j)                                          # шаги — по диагонали, вправо или вниз
    assert (np.abs(di) <= 1).all() and (np.abs(dj) <= 1).all() and ((di == dj) | (di + dj == 1)).all()
    assert (np.abs(i - j) <= 4).all()
    both = np.isfinite(x[i]) & np.isfinite(y[j])
    assert cost == pytest.approx(float(np.mean((x[i[both]] - y[j[both]]) ** 2)))
    assert cost > 0 and dtw(x, y, 0)[0].tolist() == [[k, k] for k in range(120)]       # нулевая полоса — только диагональ


def test_dtw_rejects_different_lengths_and_handles_single_point():
    with pytest.raises(ValueError, match="одной длины"):
        dtw(np.zeros(5), np.zeros(4), band=1)
    path, cost = dtw(np.zeros(1), np.zeros(1), band=1)
    assert path.tolist() == [[0, 0]] and cost == 0.0


# --- сопоставление -----------------------------------------------------------------------------


@pytest.mark.parametrize("domain", ["md", "tvd"])
def test_match_recovers_known_shift_and_stretch(domain):
    """Вертикальные скважины: шкалы MD и TVD совпадают, сдвиг 12 м и растяжение ниже 1150 м находятся по кривой."""
    a, b = _pair()
    m = match_wells(a, b, "gr", domain, max_shift=30, band=15)
    assert abs(m.shift - SHIFT) <= 0.6 and m.domain == domain and m.depth_title == ("TVD" if domain == "tvd" else "MD")
    assert m.mnemonic == ("GR", "GR") and (m.lo, m.hi) == (pytest.approx(1000.0), pytest.approx(1192.2))
    for d in (1050.0, 1100.0, 1150.0, 1180.0):
        assert float(m.map_depth(d)[0]) == pytest.approx(float(_true(np.array([d]))[0]), abs=0.6)
    assert m.corr_before < 0.2 and m.corr_shift > 0.95 and m.corr_warp > m.corr_shift
    assert 0.3 < m.warp <= 15.0 and 0.0 <= m.cost < 0.05 and m.step == pytest.approx(0.2)
    assert len(m.depth) == len(m.x) == len(m.y) == len(m.x_raw) == len(m.y_raw) == len(m.y_before)


def test_deviated_well_matches_by_tvd_not_by_md():
    """Наклонная скважина: по TVD сдвиг находится, по MD одна и та же кровля уехала бы на десятки метров."""
    a, _ = _pair()
    b = _deviated(a.depth, a.curves["GR"])
    m = match_wells(a, b, "gr", "tvd", max_shift=30, band=15)
    assert abs(m.shift - SHIFT) <= 0.6 and m.corr_warp > 0.95
    for d in (1030.0, 1100.0, 1180.0):
        assert float(m.map_depth(d)[0]) == pytest.approx(float(_true(np.array([d]))[0]), abs=0.8)
    poor = match_wells(a, b, "gr", "md", max_shift=30, band=15)
    assert abs(poor.shift - SHIFT) > 10.0 and poor.corr_warp < m.corr_warp - 0.1


def test_penalty_keeps_path_near_constant_shift():
    """Без платы за деформацию путь гуляет по шуму; с платой отходит от сдвига только там, где требует разрез."""
    a, b = _pair()
    free = match_wells(a, b, "gr", "md", max_shift=30, band=15, penalty=0.0)
    held = match_wells(a, b, "gr", "md", max_shift=30, band=15, penalty=1.0)
    assert free.warp > held.warp >= 1.0 and held.corr_warp > 0.98           # растяжение ниже 1150 м путь отслеживает
    assert float(held.map_depth(1180.0)[0]) == pytest.approx(float(_true(np.array([1180.0]))[0]), abs=0.6)


def test_match_explains_what_is_wrong():
    a, b = _pair()
    with pytest.raises(ValueError, match="должны быть разными"):
        match_wells(a, a, "gr", "md")
    with pytest.raises(ValueError, match="неизвестная шкала сопоставления"):
        match_wells(a, b, "gr", "ao")
    with pytest.raises(ValueError, match="в скважине «A» нет кривой с ролью «НК»"):
        match_wells(a, b, "nphi", "md")
    with pytest.raises(ValueError, match="в скважине «A» нет кривой «XX»"):     # смотрим источник, потом цель
        match_wells(a, b, "XX", "md")
    empty = Well(name="Пустая", depth=b.depth, curves={"GR": np.full(len(b.depth), np.nan)}, roles={"gr": "GR"})
    with pytest.raises(ValueError, match="в скважине «Пустая» кривая «GR» без значений"):
        match_wells(a, empty, "gr", "md")
    far = Well(name="Дальняя", depth=np.arange(1500.0, 1510.0, 0.2), curves={"GR": a.curves["GR"][:50]}, roles={"gr": "GR"})
    with pytest.raises(ValueError, match="слишком мало для сопоставления"):
        match_wells(a, far, "gr", "md", max_shift=50.0)
    assert match_wells(a, far, "gr", "md", max_shift=600.0).shift == pytest.approx(500.0, abs=0.3)   # предела хватило — нашла


def test_links_warped_and_local_quality():
    a, b = _pair()
    m = match_wells(a, b, "gr", "md", max_shift=30, band=15)
    links = m.links(10.0)
    assert links[0][0] == pytest.approx(m.lo) and len(links) == math.floor((m.hi - m.lo) / 10.0) + 1
    assert all(bb == pytest.approx(float(_true(np.array([aa]))[0]), abs=0.7)
               for aa, bb in links if aa <= 1180.0)                # до конца записи B (1205 м) хватает с запасом
    end = links[-1]                                                  # у самого конца записи B растянутый разрез не покрыт
    assert end[0] == pytest.approx(m.hi, abs=10.0) and end[1] < float(_true(np.array([end[0]]))[0]) - 1.5
    assert m.links(1000.0) == [(pytest.approx(m.lo), pytest.approx(m.lo + m.shift, abs=0.6))]
    edge = float(m.map_depth(m.lo - 10.0)[0])                              # вне интервала — продолжение краёв
    assert edge == pytest.approx(float(m.map_depth(m.lo)[0]) - 10.0, abs=1e-6)
    warped = m.warped()
    assert len(warped) == len(m.depth) and 0 < np.isfinite(warped).sum() < len(warped)     # разрыв записи — NaN
    assert m.local_quality(1070.0) > 0.8 and not math.isfinite(m.local_quality(m.lo - 5.0))  # у края окна не хватает точек
    ok = np.isfinite(warped) & np.isfinite(m.x)
    assert float(np.corrcoef(m.x[ok], warped[ok])[0, 1]) > 0.98            # после деформации кривые совпадают
    raw = m.warped(m.y_raw)                                                 # то же в своих единицах
    assert float(np.nanmean(raw)) == pytest.approx(float(np.nanmean(m.x_raw)), abs=3.0)
    assert float(np.nanstd(raw)) == pytest.approx(float(np.nanstd(m.x_raw)), rel=0.1)
    assert np.isnan(raw).sum() == np.isnan(warped).sum()


# --- перенос кровель ----------------------------------------------------------------------------


def test_transfer_tops_moves_picks_with_quality():
    a, b = _pair()
    scheme = Scheme("основная", ["Ю2", "Ю1"], [Top("A", "Ю1", 1070.0), Top("A", "Ю2", 1135.0), Top("A", "Край", 995.0)])
    m = run_matching(a, b, scheme, "gr", "md", max_shift=30, band=15)
    assert isinstance(m, Matching) and [t.marker for t in m.transfers] == ["Ю2", "Ю1", "Край"]   # по порядку пластов
    assert [t.marker for t in m.moved] == ["Ю2", "Ю1", "Край"] and all(t.top is not None for t in m.transfers)
    for t in m.transfers[:2]:
        assert t.top.well == "B" and t.top.source == "авто" and t.note == ""
        assert t.top.md == pytest.approx(float(_true(np.array([t.source_md]))[0]), abs=0.6) and t.quality > 0.8
        assert t.source_depth == t.source_md == pytest.approx(t.target_depth - m.match.shift, abs=1.0)
    far = m.transfers[2]                                     # чуть выше интервала, но каротаж в B там записан
    assert far.note == "вне сопоставленного интервала — продолжением деформации" and far.top.md == pytest.approx(1007.0, abs=0.6)
    assert far.quality != far.quality and m.table()[2]["Качество (r)"] != m.table()[2]["Качество (r)"]      # NaN
    assert [t.top.md for t in transfer_tops(m.match, a, b, scheme, ["Ю1"])] == [m.transfers[1].top.md]
    with pytest.raises(ValueError, match="скважины не те"):
        transfer_tops(m.match, b, a, scheme)
    variant = transferred_scheme(m.transfers, scheme.markers, "авто: A → B")
    assert variant.name == "авто: A → B" and variant.markers == ["Ю2", "Ю1"] and len(variant.tops) == 3
    assert transferred_scheme(m.transfers).markers == ["Ю2", "Ю1", "Край"] and transferred_scheme([]).tops == []


def test_top_beyond_target_log_is_not_transferred():
    """Кровля, которая после деформации попадает туда, где в цели каротаж не записан, остаётся строкой «не перенесена»."""
    a, b = _pair()
    scheme = Scheme("основная", ["Ю1", "Низ"], [Top("A", "Ю1", 1070.0), Top("A", "Низ", 1199.0)])
    m = run_matching(a, b, scheme, "gr", "md", max_shift=30, band=15)
    low = m.transfers[1]
    assert low.marker == "Низ" and low.top is None and low.source_md == 1199.0
    assert low.target_depth > b.logged[1] and low.note == "вне записи каротажа целевой скважины — не перенесена"
    assert [t.marker for t in m.moved] == ["Ю1"] and m.table()[1]["MD в цели, м"] is None
    assert [t.marker for t in transferred_scheme(m.transfers).tops] == ["Ю1"]
    row = next(ln for ln in match_report(m) if ln.startswith("  Низ "))
    assert row.split()[2:4] == ["—", "—"] and row.endswith("не перенесена")      # MD цели и качество — прочерки


def test_notes_flag_shift_at_limit_and_forced_match():
    """Результат несёт замечания: сдвиг упёрся в предел поиска, кривые похожи слабо или деформация
    забрала больше половины полосы — DTW способен «натянуть» даже непохожую кривую до высокого r."""
    a, b = _pair()
    narrow = match_wells(a, b, "gr", "md", max_shift=5.0, band=15)             # предел меньше настоящего сдвига (12 м)
    assert abs(narrow.shift) == pytest.approx(5.0, abs=1e-6) and narrow.notes[0].startswith("сдвиг найден на границе предела поиска (5 м)")
    good = match_wells(a, b, "gr", "md", max_shift=30, band=15)
    assert good.notes == [] and good.band == 15.0 and good.warp < 0.5 * good.band
    foreign = Well(name="Чужая", depth=b.depth, curves={"GR": 60.0 + 25.0 * np.sin(b.depth / 7.0)}, roles={"gr": "GR"})
    forced = match_wells(a, foreign, "gr", "md", max_shift=30, band=15)
    assert forced.corr_warp > 0.75 and forced.warp >= 0.5 * forced.band and "слабо" not in " ".join(forced.notes)
    assert forced.notes[0] == (f"деформация отходит от сдвига на {forced.warp:.1f} м — больше половины полосы (15 м): "
                               "алгоритм мог подогнать непохожие участки, проверьте соответствие по кривым")
    noise = Well(name="Шум", depth=b.depth, curves={"GR": 90.0 + 10.0 * np.random.default_rng(7).standard_normal(len(b.depth))},
                 roles={"gr": "GR"})
    weak = match_wells(a, noise, "gr", "md", max_shift=30, band=15)
    assert weak.corr_shift < 0.5 and any(n.startswith(f"после сопоставления кривые похожи слабо (r = {weak.corr_warp:.2f})")
                                         for n in weak.notes)                           # шум и тот DTW подтягивает до 0,7
    assert any(n.startswith(f"деформация отходит от сдвига на {weak.warp:.1f} м") for n in weak.notes)
    report = match_report(run_matching(a, noise, Scheme(), "gr", "md", max_shift=30, band=15))
    assert [ln for ln in report if ln.startswith("Замечание: ")] == [f"Замечание: {n}" for n in weak.notes]


def test_shift_is_not_taken_from_a_short_overlap():
    """Хвост записи B — точная копия начала A (как будто сдвиг 191 м): на пересечении 14 м корреляция 1,0, и без
    поправки на длину пересечения выиграл бы именно этот сдвиг. Настоящее пересечение — 190 м при сдвиге 12 м;
    сдвиг, где записи цепляются друг за друга меньше чем на треть кривой, не выбирается."""
    a, b = _pair()
    va, vb = a.curves["GR"], b.curves["GR"].copy()
    tail = b.depth >= 1191.0
    vb[tail] = np.interp(b.depth[tail] - 191.0, a.depth, va)
    x, y = _standardize(va), _standardize(vb[:len(va)])
    n = len(x)
    naive = max((_corr(x[:n - k], y[k:n], 0), k * 0.2) for k in range(1, n)
                if (np.isfinite(x[:n - k]) & np.isfinite(y[k:n])).sum() >= 30)[1]
    assert naive == pytest.approx(191.0, abs=0.21)                               # ловушка существует
    k, r, share = _best_shift(x, y, 0.2, 200.0)
    assert k * 0.2 == pytest.approx(SHIFT, abs=0.6) and r > 0.9 and share > 0.85


def test_short_overlap_is_reported_and_limit_explains_what_to_do():
    """Пересечение записей меньше половины короткой кривой — замечание; до настоящего сдвига предел поиска
    не дотягивается — замечание о пределе. Более длинное пересечение с чужим сдвигом (r = 0,83) не перевешивает
    настоящий (r = 0,999)."""
    full, _ = _pair()
    a = Well(name="A", depth=full.depth[:420], curves={"GR": full.curves["GR"][:420]}, roles={"gr": "GR"})   # 1000–1083,8 м
    md_b = np.round(np.arange(1200.0, 1300.0, 0.2), 1)
    b = Well(name="B", depth=md_b, curves={"GR": _base(md_b - 150.0) + _noise(len(md_b), 2.0, 5)}, roles={"gr": "GR"})
    with pytest.raises(ValueError, match="слишком мало для сопоставления"):
        match_wells(a, b, "gr", "md", max_shift=100, band=15)
    short = match_wells(a, b, "gr", "md", max_shift=140, band=15)
    assert short.shift == pytest.approx(140.0, abs=0.6) and short.notes[0].startswith("сдвиг найден на границе предела поиска (140 м)")
    assert any(n.startswith("записи каротажа пересекаются лишь на 24 м из 84 м более короткой кривой") for n in short.notes)
    m = match_wells(a, b, "gr", "md", max_shift=300, band=15)
    assert m.shift == pytest.approx(150.0, abs=0.6) and m.corr_shift > 0.99 and m.warp < 1.0
    assert len(m.notes) == 1 and m.notes[0].startswith("записи каротажа пересекаются лишь на 34 м из 84 м более короткой кривой")


def test_demo_pairs_by_tvd():
    """Демо-разрез по TVD. 101 → 102: сдвиг 14,8 м, r = 0,976, все четыре кровли перенесены не далее метра (MD)
    от истинных. 102 → 103: сдвиг 18,6 м по пересечению записей 82 м из 84 м — прежде максимум корреляции искали
    без поправки на длину пересечения, поиск цеплялся за 16 м на краю записи (сдвиг −48 м) и кровли не переносил."""
    wells = {w.name: w for w in demo_wells()}
    truth = demo_tops()

    def span(name):                                   # записанный интервал по вертикали, м
        return float(np.diff(wells[name].tvd(np.array(wells[name].logged)))[0])

    for a, b, shift, far in (("Демо-101", "Демо-102", 14.8, 1.0), ("Демо-102", "Демо-103", 18.6, 25.0)):
        m = run_matching(wells[a], wells[b], Scheme("основной", truth.markers, [t for t in truth.tops if t.well == a]), "gr", "tvd")
        mt = m.match
        assert mt.shift == pytest.approx(shift, abs=0.3) and mt.corr_warp > 0.94 and mt.notes == []
        assert (mt.hi - mt.lo) > 0.8 * min(span(a), span(b))            # сопоставление опирается на обе записи целиком
        errors = [abs(t.top.md - truth.picks(b, t.marker)[0].md) for t in m.moved]
        assert len(errors) == 4 and max(errors) <= far and min(errors) <= 1.0


def test_deviated_transfer_lands_on_tvd_of_target():
    """В наклонной цели кровля ставится на MD, где её TVD равна TVD кровли в источнике плюс сдвиг."""
    a, _ = _pair()
    b = _deviated(a.depth, a.curves["GR"])
    scheme = Scheme("основная", ["Ю1"], [Top("A", "Ю1", 1100.0)])
    m = run_matching(a, b, scheme, "gr", "tvd", max_shift=30, band=15)
    (t,) = m.transfers
    assert t.source_depth == pytest.approx(1100.0) and t.target_depth == pytest.approx(1112.0, abs=0.6)
    assert t.top.md > 1100.0 and float(b.tvd(np.array([t.top.md]))[0]) == pytest.approx(1112.0, abs=0.9)
    assert t.top.md == pytest.approx(float(b.traj.md_at_tvd(t.target_depth)[0]), abs=0.15)   # первое пересечение уровня
    lines = match_report(m)
    assert "Перенесённые кровли (черновик, источник «авто»):" in lines
    assert lines[lines.index("Перенесённые кровли (черновик, источник «авто»):") + 1].split() == [
        "Пласт", "MD", "ист.", "TVD", "ист.", "TVD", "цели", "MD", "цели", "r", "Примечание"]
    row = next(ln for ln in lines if ln.startswith("  Ю1 "))
    assert row.split() == ["Ю1", "1100.0", "1100.0", f"{t.target_depth:.1f}", f"{t.top.md:.1f}", f"{t.quality:.3f}"]


def test_summary_uid_and_report():
    a, b = _pair()
    empty = run_matching(a, b, Scheme(), "gr", "md", max_shift=30, band=15)
    assert empty.uid == "A→B:gr:md" and empty.title == "A → B · ГК · по MD" and empty.transfers == []
    s = empty.summary()
    assert s["Скважина-источник"] == "A" and s["Скважина-цель"] == "B" and s["Шкала"] == "MD"
    assert s["Сдвиг, м"] == pytest.approx(SHIFT, abs=0.6) and s["После деформации"] == pytest.approx(empty.match.corr_warp)
    assert s["Кривая"] == "ГК (GR / GR)" and s["Интервал сопоставления, м"] == f"{empty.match.lo:.1f}–{empty.match.hi:.1f}"
    text = "\n".join(match_report(empty))
    assert "Сопоставление: A → B по кривой ГК (GR / GR), по MD" in text and "В скважине-источнике нет отбивок" in text
    assert f"корреляция: без сдвига {empty.match.corr_before:.3f}, после сдвига {empty.match.corr_shift:.3f}" in text
    full = run_matching(a, b, Scheme(markers=["Ю1", "Край"], tops=[Top("A", "Ю1", 1070.0), Top("A", "Край", 995.0)]),
                        "gr", "md", max_shift=30, band=15)
    lines = match_report(full)
    assert "Перенесённые кровли (черновик, источник «авто»):" in lines
    head = lines[lines.index("Перенесённые кровли (черновик, источник «авто»):") + 1]
    assert head.split() == ["Пласт", "MD", "ист.", "MD", "цели", "r", "Примечание"]       # по MD шкала и MD — одно и то же
    x = full.transfers[0]
    row = next(ln for ln in lines if ln.startswith("  Ю1 "))
    assert row.split() == ["Ю1", "1070.0", f"{x.top.md:.1f}", f"{x.quality:.3f}"]
    far = next(ln for ln in lines if ln.startswith("  Край "))
    assert far.split()[2:4] == [f"{full.transfers[1].top.md:.1f}", "—"]                 # качество не считается
    assert far.endswith("вне сопоставленного интервала — продолжением деформации")
    assert "В скважине-источнике нет отбивок" not in "\n".join(lines)


def test_report_when_curves_do_not_overlap_without_shift():
    """Интервалы записи не пересекаются (наклонная скважина по MD): корреляция без сдвига не определена —
    в отчёте прочерк с пояснением, а не nan; остальное считается как обычно."""
    a, _ = _pair()
    far = Well(name="Дальняя", depth=np.arange(1500.0, 1510.0, 0.2), curves={"GR": a.curves["GR"][:50]}, roles={"gr": "GR"})
    m = run_matching(a, far, Scheme(), "gr", "md", max_shift=600.0)
    assert not math.isfinite(m.match.corr_before) and m.match.corr_warp > 0.99
    assert m.summary()["Корреляция до"] != m.summary()["Корреляция до"]           # NaN — в книге Excel станет пустой ячейкой
    assert corr_text(m.match.corr_before) == "—" and corr_text(0.5) == "0.500"
    text = "\n".join(match_report(m))
    assert "корреляция: без сдвига — (на общих глубинах точек слишком мало), после сдвига " in text
    assert "nan" not in text and "В скважине-источнике нет отбивок — переносить нечего." in text


def test_common_curves_roles_first_then_plain_mnemonics():
    a = Well(name="A", depth=np.arange(3.0), curves={"GR": np.ones(3), "RT": np.ones(3), "CALI": np.ones(3)},
             roles={"gr": "GR", "res": "RT"})
    b = Well(name="B", depth=np.arange(3.0), curves={"GR": np.ones(3), "RT": np.ones(3), "CALI": np.ones(3), "SP": np.ones(3)},
             roles={"gr": "GR", "res": "RT", "sp": "SP"})
    assert common_curves(a, b) == [("gr", "ГК (GR / GR)"), ("res", "УЭС (RT / RT)"), ("CALI", "CALI")]   # SP есть только в B
    assert common_curves(a, Well(name="C", depth=np.arange(3.0), curves={"SP": np.ones(3)}, roles={"sp": "SP"})) == []


def test_match_figure_shows_source_target_and_links():
    pytest.importorskip("plotly")
    from retools.correlation.render_plotly import match_figure
    a, b = _pair()
    m = match_wells(a, b, "gr", "md", max_shift=30, band=15)
    fig = match_figure(m, links=20)
    src, before, after, tips = fig.data
    assert (src.name, before.name, after.name, tips.name) == ("A", "B, до", "B, после", "связь")
    assert len(src.x) == len(before.x) == len(after.x) == len(src.y) == len(m.depth)
    shapes = fig.layout.shapes                                              # линии связи — в зазоре между первой и второй дорожками
    assert 15 <= len(shapes) <= 20 and len(tips.text) == len(shapes)
    assert all(sh.xref == "paper" and sh.yref == "y" for sh in shapes)
    assert all(sh.x0 == fig.layout.xaxis.domain[1] and sh.x1 == fig.layout.xaxis2.domain[0] for sh in shapes)
    assert shapes[0].y0 == pytest.approx(m.lo) and all(sh.y1 > sh.y0 + 0.5 * SHIFT for sh in shapes)   # цель глубже на сдвиг
    assert tips.marker.color == "rgba(0,0,0,0)" and all("A: MD" in x and "B: MD" in x for x in tips.text)   # наведение — о соответствии
    assert [float(y) for y in tips.y] == pytest.approx([(sh.y0 + sh.y1) / 2 for sh in shapes])
    assert fig.layout.yaxis.autorange == "reversed" and fig.layout.showlegend is False
    assert [a.text for a in fig.layout.annotations] == ["<b>A</b> — источник", "<b>B</b> — как записана", "<b>B</b> — после деформации"]
    assert fig.layout.xaxis.range == fig.layout.xaxis3.range
