# -*- coding: utf-8 -*-
"""Скважина корреляционной схемы: каротаж, траектория и роли кривых.

Роль — это то, ЧТО показывает кривая (ГК, сопротивление, нейтронная пористость,
плотность); мнемоника — КАК она названа в файле («ГК (GAPI)», «ИКФ16В_Ш (ОММ)»).
Мнемоники у каждого экспортёра свои, поэтому роли угадываются по названию,
единицам и описанию, а в интерфейсе их можно переназначить.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .io import Las, Survey, read_dev, read_las
from .trajectory import Trajectory

ROLES = ("gr", "res", "nphi", "rhob", "dt", "sp", "cali")
ROLE_TITLE = {"gr": "ГК", "res": "УЭС", "nphi": "НК", "rhob": "ПЛ", "dt": "АК", "sp": "ПС", "cali": "ДС"}
ROLE_NAME = {"gr": "гамма-каротаж", "res": "удельное электрическое сопротивление", "nphi": "нейтронная пористость",
             "rhob": "объёмная плотность", "dt": "акустический каротаж", "sp": "собственный потенциал",
             "cali": "диаметр скважины"}
ROLE_UNIT = {"gr": "API", "res": "Ом·м", "nphi": "д.е.", "rhob": "г/см³", "dt": "мкс/м", "sp": "мВ", "cali": "мм"}

# начало токов мнемоники (ток — буквы и цифры без разделителей): латинские короткие — только точные
# или с цифрой после («GR», «ИКФ16В»), кириллические — свободно («БКЗ», «НКТ»)
_TOKENS = {
    "gr": ("gr", "gk", "гк", "gam", "ngr", "sgr", "cgr"),
    "res": ("rt", "res", "reps", "rxd", "rxo", "rll", "rsn", "rsh", "ll", "lld", "lls", "ild", "ilm", "msfl",
            "ик", "бк", "пз", "м2", "мбк", "икз", "ат", "эз", "bk", "ik", "pez", "mbk", "m2"),
    "nphi": ("nphi", "neu", "npor", "cnl", "tnra", "tnph", "нк", "nk", "нтк"),
    "rhob": ("rhob", "rho", "den", "zden", "zpd", "cdn", "ggk", "пл", "pl"),
    "dt": ("dt", "ак", "акф", "акп", "акш", "акц", "son", "slow"),
    "sp": ("sp", "пс"),
    "cali": ("cal", "cald", "cals", "cax", "кв", "dcal", "dc", "ds", "дс"),
}
_UNITS = {
    "gr": ("api", "gapi", "апи"),
    "res": ("ом", "ohm", "om"),
    "nphi": ("%", "д.е", "де", "frac", "v/v", "pu"),
    "rhob": ("g/cm", "g/c3", "g/cc", "gm/c", "gcm3", "gcc", "г/см", "г/с", "гсм", "кг/м", "kg/m"),
    "dt": ("us/m", "usec", "мкс", "us/f", "us"),
    "sp": ("mv", "мв"),
    "cali": ("mm", "мм", "in"),
}
_DESCR = {
    "gr": ("гк", "гамма", "gamma"),
    "res": ("сопрот", "resist", "омм", "ом*м", "ом·м", "ом м"),
    "nphi": ("нейтрон", "порист", "neut", "нкт"),
    "rhob": ("плотн", "dens", "г/см", "гсм", "ггк"),
    "dt": ("акуст", "interval", "мкс", "ак "),
    "sp": ("потенц", "potential", "мв"),
    "cali": ("диаметр", "caliper", "diameter", "каверн"),
}
# роль → (+4 за единицу, +1 за единицу-намёк), чтобы «%» у нейтронной не спорил с «API» у ГК
_UNIT_WEIGHT = {"nphi": 1}


def _tokens(mnem: str) -> list[str]:
    return [t for t in re.split(r"[^a-zа-я0-9]+", mnem.lower().replace("ё", "е")) if t]


def _hit(token: str, prefix: str) -> bool:
    if not token.startswith(prefix):
        return False
    rest = token[len(prefix):]
    cyr = prefix[0] in "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
    return not rest or cyr or len(prefix) >= 3 or rest[0].isdigit()


def guess_roles(curves: dict[str, tuple[str, str]], exclude: str | None = None) -> dict[str, str]:
    """Роли кривых по мнемоникам: {роль: мнемоника}. curves — {мнемоника: (единица, описание)}.

    Единица измерения весит больше названия, название — больше описания. Кривая получает
    только одну роль — ту, где она победила с большим счётом.
    """
    scores = []
    for mnem, (unit, descr) in curves.items():
        u = re.sub(r"\s+", "", str(unit).lower().replace("·", "*").replace("ё", "е"))
        toks = _tokens(mnem)
        text = f"{mnem} {descr}".lower()
        for role in ROLES:
            s = 0
            if any(k in u for k in _UNITS[role]):
                s += _UNIT_WEIGHT.get(role, 4)
            if any(_hit(t, p) for t in toks for p in _TOKENS[role]):
                s += 3 + any(t in _TOKENS[role] for t in toks)
            if any(k in text for k in _DESCR[role]):
                s += 1
            if s:
                scores.append((s, -list(curves).index(mnem), role, mnem))
    out: dict[str, str] = {}
    for s, _, role, mnem in sorted(scores, key=lambda x: (-x[0], -x[1])):
        if role not in out and mnem not in out.values() and mnem != exclude:
            out[role] = mnem
    return {r: out[r] for r in ROLES if r in out}


@dataclass
class Well:
    name: str
    depth: np.ndarray                            # MD, м (растёт)
    curves: dict[str, np.ndarray]
    units: dict[str, str] = field(default_factory=dict)
    descr: dict[str, str] = field(default_factory=dict)
    traj: Trajectory | None = None               # None — инклинометрии нет, скважина считается вертикальной
    x: float | None = None                       # координаты устья, м
    y: float | None = None
    kb: float | None = None                      # альтитуда устья, м
    roles: dict[str, str] = field(default_factory=dict)     # роль → мнемоника
    source: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @classmethod
    def from_las(cls, las: Las, survey: Survey | None = None) -> "Well":
        traj = Trajectory.from_survey(survey) if survey is not None else None
        if traj is None:
            notes = ["инклинометрия не задана: TVD = MD, ствол вертикальный"]
            kb = None
        else:
            notes, kb = [], traj.kb
        well = cls(name=las.well, depth=np.asarray(las.depth, float), curves=dict(las.curves), units=dict(las.units),
                   descr=dict(las.descr), traj=traj, x=None if traj is None or math.isnan(traj.x0) else traj.x0,
                   y=None if traj is None or math.isnan(traj.y0) else traj.y0, kb=kb,
                   source={"las": las.source, "dev": survey.source if survey is not None else ""},
                   notes=notes + list(las.notes))
        well.roles = guess_roles({m: (las.units.get(m, ""), las.descr.get(m, "")) for m in las.curves}, las.depth_mnemonic)
        return well

    @property
    def md_range(self) -> tuple[float, float]:
        return float(self.depth[0]), float(self.depth[-1])

    @property
    def logged(self) -> tuple[float, float]:
        """Интервал, где хотя бы одна кривая записана (без пустых краёв LAS)."""
        mask = np.zeros(len(self.depth), bool)
        for v in self.curves.values():
            mask |= np.isfinite(v)
        idx = np.nonzero(mask)[0]
        return (float(self.depth[idx[0]]), float(self.depth[idx[-1]])) if len(idx) else self.md_range

    def tvd(self, md=None) -> np.ndarray:
        return self.traj.tvd_at(self.depth if md is None else md) if self.traj else (
            np.asarray(self.depth if md is None else md, dtype=float))

    def z(self, md=None) -> np.ndarray | None:
        """Абсолютные отметки (TVDSS), м; None — нет ни инклинометрии, ни альтитуды."""
        if self.traj is not None:
            return self.traj.z_at(self.depth if md is None else md)
        if self.kb is None:
            return None
        return self.kb - np.asarray(self.depth if md is None else md, dtype=float)

    def curve(self, role: str) -> np.ndarray | None:
        m = self.roles.get(role)
        return self.curves[m] if m in self.curves else None

    def label(self, mnemonic: str) -> str:
        """Название кривой для интерфейса: «ГК (GAPI)», «GR (API) — Gamma Ray» — без повторов."""
        unit, descr = self.units.get(mnemonic, ""), self.descr.get(mnemonic, "")
        if descr and descr != mnemonic and (unit and unit in descr or descr.startswith(mnemonic)):
            return descr
        base = f"{mnemonic} ({unit})" if unit and unit not in mnemonic else mnemonic
        return f"{base} — {descr}" if descr and descr != mnemonic and descr != base else base

    def curve_labels(self) -> dict[str, str]:
        return {m: self.label(m) for m in self.curves}

    def frame(self) -> dict:
        lo, hi = self.logged
        tvd = self.tvd(np.array([lo, hi]))
        z = self.z(np.array([lo, hi])) if self.kb is not None else [None, None]
        return {"Скважина": self.name, "KB, м": self.kb, "X, м": self.x, "Y, м": self.y,
                "Каротаж MD, м": f"{lo:.1f}–{hi:.1f}", "TVD, м": f"{tvd[0]:.1f}–{tvd[1]:.1f}",
                "АО, м": "—" if z[0] is None else f"{z[0]:.1f}…{z[1]:.1f}",
                "Отходление, м": round(float(np.hypot(self.traj.x[-1] - self.traj.x[0],
                                                      self.traj.y[-1] - self.traj.y[0])), 2) if self.traj else 0.0,
                "Кривые": ", ".join(ROLE_TITLE.get(r, "") + "=" + self.label(m) for r, m in self.roles.items())}


def _key(s: str) -> str:
    return re.sub(r"[^a-zа-я0-9]", "", str(s).lower())


def load_wells(paths, roles: dict | None = None) -> tuple[list[Well], list[str]]:
    """Скважины из списка файлов (.las — каротаж, .dev — инклинометрия) и предупреждения.

    Пары «каротаж — инклинометрия» подбираются по имени скважины из шапок, затем —
    по имени файла. roles — {роль: мнемоника} для всех скважин или {скважина: {роль: мнемоника}}.
    """
    las, dev, warn = [], [], []
    for p in paths:
        ext = Path(p).suffix.lower()
        try:
            if ext == ".las":
                las.append(read_las(p))
            elif ext == ".dev":
                dev.append(read_dev(p))
            else:
                warn.append(f"{Path(p).name}: неизвестный тип файла — нужны .las (каротаж) или .dev (инклинометрия)")
        except ValueError as e:
            warn.append(str(e))
    used, wells, seen = set(), [], {}
    for item in las:
        k = _key(item.well)
        hit = next((i for i, s in enumerate(dev) if _key(s.name) == k and i not in used), None)
        if hit is None:
            ks = _key(Path(item.source).stem)
            hit = next((i for i, s in enumerate(dev) if _key(Path(s.source).stem) == ks and i not in used), None)
        survey = None
        if hit is not None:
            used.add(hit)
            survey = dev[hit]
        well = Well.from_las(item, survey)
        seen[well.name] = seen.get(well.name, 0) + 1                   # одинаковые имена — различаем номером
        if seen[well.name] > 1:
            well.name = f"{well.name} ({seen[well.name]})"
        if roles:
            per_well = any(isinstance(v, dict) for v in roles.values())
            spec = roles.get(well.name, {}) if per_well else roles
            for r, m in spec.items():
                full = m if m in well.curves else _resolve(m, well.curves)
                if full is not None:
                    well.roles[r] = full
                elif m in (None, ""):
                    well.roles.pop(r, None)
        wells.append(well)
    warn += [f"инклинометрия «{s.name}» не сопоставлена ни с одним каротажем" for i, s in enumerate(dev) if i not in used]
    return wells, warn


def _resolve(name, curves: dict) -> str | None:
    """Мнемоника без единицы в скобках («ГК» вместо «ГК (GAPI)»), если такая кривая одна."""
    key = str(name).strip().upper()
    hits = [k for k in curves if k.split(" (")[0].strip().upper() == key]
    return hits[0] if len(hits) == 1 else None


__all__ = ["ROLES", "ROLE_NAME", "ROLE_TITLE", "ROLE_UNIT", "Well", "guess_roles", "load_wells"]
