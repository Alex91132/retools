# -*- coding: utf-8 -*-
"""Синтетический демо-разрез: три скважины с заранее известными кровлями.

Это пример для первого запуска страницы, эталон для тестов (истинные кровли
известны — на них проверяются шкалы и перенос отбивок) и рисунки для документации
без реальных данных. Разрез терригенный, мощности и глубины правдоподобные,
но выдуманные: кровли пластов и мощности Ю2/Ю1 меняются от скважины к скважине,
пласты погружаются вдоль линии разреза.
"""
from __future__ import annotations

import math

import numpy as np

from .tops import Scheme
from .trajectory import Trajectory
from .well import Well

STEP = 0.2                                    # шаг кароттажа, м
MARKERS = ("Ю2 кровля", "Ю1 кровля", "Прослой А кровля", "Ю1 подошва")
# слой: (ГК песчаника, ГК глины, УЭС песчаника, УЭС глины, Кп песчаника, Кп глины, ПЛ песчаника, ПЛ глины, доля коллектора)
_LAYERS = {
    "over":  (None, 118.0, None, 6.5, None, 0.300, None, 2.46, 0.0),
    "yu2":   (42.0, 122.0, 38.0, 5.2, 0.175, 0.300, 2.32, 2.47, 0.78),
    "seal":  (None, 126.0, None, 4.8, None, 0.310, None, 2.49, 0.0),
    "yu1u":  (58.0, 112.0, 19.0, 6.0, 0.205, 0.285, 2.38, 2.45, 0.60),
    "a":     (98.0, 104.0, 9.0, 8.0, 0.240, 0.250, 2.55, 2.56, 0.15),
    "yu1l":  (38.0, 120.0, 52.0, 5.5, 0.180, 0.295, 2.30, 2.48, 0.90),
    "below": (None, 112.0, None, 7.0, None, 0.285, None, 2.50, 0.0),
}
_ORDER = ("over", "yu2", "seal", "yu1u", "a", "yu1l", "below")
# скважина: наклон, альтитуда, устье, погружение кровель, множители мощности Ю2 и Ю1,
# повышение ГК песчаника (заглинизация, API), записанный интервал по TVD
_WELLS = (
    dict(name="Демо-101", incl=0.0, kb=96.0, x=0.0, y=0.0, shift=0.0, ky=1.00, k1=1.00, gr=0.0, lo=2436.0, hi=2514.0, seed=11),
    dict(name="Демо-102", incl=42.0, kb=103.5, x=750.0, y=1299.0, shift=14.0, ky=1.10, k1=0.90, gr=6.0, lo=2456.0, hi=2540.0, seed=23),
    dict(name="Демо-103", incl=66.0, kb=91.2, x=1500.0, y=2598.0, shift=31.0, ky=0.60, k1=1.25, gr=18.0, lo=2476.0, hi=2566.0, seed=37),
)


def _bounds(cfg: dict) -> list[float]:
    """TVD границ слоёв от кровли Ю2 до подошвы Ю1 (6 границ, 7 слоёв)."""
    t_yu2 = 2452.0 + cfg["shift"]
    t_seal = t_yu2 + 14.0 * cfg["ky"]
    t_yu1 = t_seal + 7.0
    t_a = t_yu1 + 11.0 * cfg["k1"]
    t_low = t_a + 3.5
    return [t_yu2, t_seal, t_yu1, t_a, t_low, t_low + 12.0 * cfg["k1"]]


def _trajectory(cfg: dict) -> Trajectory:
    """Ствол «набор параметра и удержание»: вертикально до 900 м, дальше дуга до нужного наклона."""
    if cfg["incl"] <= 0:
        return Trajectory.vertical(cfg["name"], cfg["kb"], 3000.0)
    md = np.arange(0.0, 4500.0 + 10.0, 10.0)
    incl = np.clip((md - 900.0) / 30.0 * 3.0, 0.0, cfg["incl"])
    return Trajectory.from_stations(cfg["name"], md, incl, np.full_like(md, 30.0), cfg["kb"], cfg["x"], cfg["y"])


def _noise(rng, n: int, sigma: float, corr_m: float) -> np.ndarray:
    """Сглаженный шум с дисперсией sigma² и радиусом корреляции corr_m."""
    w = max(int(corr_m / STEP), 1)
    x = np.exp(-0.5 * (np.arange(4 * w + 1) - 2 * w) ** 2 / w ** 2)
    return sigma * np.convolve(rng.standard_normal(n + 4 * w), x / math.sqrt((x ** 2).sum()), mode="valid")[:n]


def _beds(rng, n: int, net: float) -> np.ndarray:
    """Чередование прослоев (толщина ~1,2 м): True — песчаник; доля песчаника стремится к net."""
    out, i, sand = np.zeros(n, bool), 0, rng.random() < net
    while i < n:
        thick = max(1, int(round(rng.lognormal(math.log(1.2 / STEP), 0.5))))
        out[i:i + thick] = sand
        i += thick
        sand = rng.random() < net
    return out


def _logs(tvd: np.ndarray, bounds: list[float], gr_shift: float, rng) -> dict[str, np.ndarray]:
    layer = np.searchsorted(np.concatenate([[-1e9], bounds, [1e9]]), tvd, side="right") - 1
    out = {k: np.empty(len(tvd)) for k in ("GR", "RT", "NPHI", "RHOB")}
    for n, key in enumerate(_ORDER):
        m = layer == n
        if not m.any():
            continue
        gs, gsh, rs, rsh, ps, psh, ds, dsh, net = (v if v is not None else 0.0 for v in _LAYERS[key])   # нет песчаника — конец не нужен
        cnt = int(m.sum())
        sand = _beds(rng, cnt, net)
        out["GR"][m] = np.where(sand, gs + gr_shift, gsh) + _noise(rng, cnt, 4.5, 0.6)
        out["RT"][m] = np.where(sand, rs, rsh) * np.exp(_noise(rng, cnt, 0.18, 1.0))
        out["NPHI"][m] = np.where(sand, ps, psh) + _noise(rng, cnt, 0.010, 0.5)
        out["RHOB"][m] = np.where(sand, ds, dsh) + _noise(rng, cnt, 0.015, 0.5)
    return out


def demo_wells() -> list[Well]:
    """Три синтетические скважины (вертикальная, 42° и 66°) с кривыми ГК, УЭС, НК и плотности."""
    wells = []
    for cfg in _WELLS:
        traj = _trajectory(cfg)
        lo, hi = (float(traj.md_at_tvd(v)[0]) for v in (cfg["lo"], cfg["hi"]))
        md = np.round(np.arange(lo, hi + STEP / 2, STEP), 1)
        wells.append(Well(name=cfg["name"], depth=md, curves=_logs(traj.tvd_at(md), _bounds(cfg), cfg["gr"],
                                                                   np.random.default_rng(cfg["seed"])),
                          units={"GR": "API", "RT": "Ом·м", "NPHI": "д.е.", "RHOB": "г/см³"},
                          traj=traj, x=cfg["x"], y=cfg["y"], kb=cfg["kb"],
                          roles={"gr": "GR", "res": "RT", "nphi": "NPHI", "rhob": "RHOB"},
                          source={"las": "демо-разрез", "dev": "демо-разрез"}))
    return wells


def demo_tops(name: str = "эталон демо") -> Scheme:
    """Истинные кровли демо-разреза — эталон для тестов и наложения на схему."""
    scheme = Scheme(name=name, markers=list(MARKERS))
    for cfg in _WELLS:
        traj, bounds = _trajectory(cfg), _bounds(cfg)
        for marker, tvd in zip(MARKERS, (bounds[0], bounds[2], bounds[3], bounds[5])):
            scheme.add(cfg["name"], marker, round(float(traj.md_at_tvd(tvd)[0]), 1))
    return scheme


__all__ = ["MARKERS", "STEP", "demo_tops", "demo_wells"]
