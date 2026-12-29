# -*- coding: utf-8 -*-
"""Петрофизика по кривым: Кгл по гамма-каротажу, Кп по плотности или нейтронной, Кв по Арчи, Кпр по степенной.

Экспресс-оценка для корреляционной схемы и таблицы РИГИС: параметры — константы на все
скважины, без модели по керну. Формулы стандартные, чтобы каждое число можно было сверить
вручную; результат — черновик, который геолог проверяет. Нет нужной кривой — свойство
не считается (NaN), а в таблицах остаётся пустым.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .layers import layer_rows
from .well import Well

VSH_MODELS = {"linear": "линейная", "larionov_young": "Ларионов, молодые отложения",
              "larionov_old": "Ларионов, древние породы", "stieber": "Стибера"}
PHI_SOURCES = {"rhob": "по плотности", "nphi": "по нейтронной"}
PETRO_COLUMNS = ["Пласт", "Скважина", "Кровля MD, м", "Подошва MD, м", "Мощность MD, м", "Кгл", "Кп общ", "Кп эфф", "Кв",
                 "Кпр, мД", "Коллектор, %", "Коллектор"]
RIGIS_COLUMNS = ["№ скважины", "Свита / пласт", "Кровля, иг", "Подошва, иг", "Кровля, ао", "Подошва, ао", "Мощность",
                 "УЭС", "Кп общ (PHIT)", "Кп для расчёта", "Кгл", "Кпр для расчёта", "Кв для расчёта", "Кн",
                 "Характер насыщения", "Коллектор *"]
RESERVOIR_SHARE = 50.0                  # пласт считается коллектором, когда коллекторских точек не меньше этого, %


@dataclass(frozen=True)
class PetroParams:
    """Параметры на все скважины. Единицы: ГК — API; плотности — г/см³; Rw — Ом·м; Кп и Кгл — доли единицы."""
    gr_min: float = 40.0                 # ГК чистого неглинистого коллектора
    gr_max: float = 120.0                # ГК глин
    vsh_model: str = "larionov_young"   # linear | larionov_young | larionov_old | stieber
    phi_from: str = "rhob"               # rhob | nphi
    rhoma: float = 2.65                  # плотность скелета (кварц 2,65)
    rhofl: float = 1.0                   # плотность флюида в зоне исследования
    phi_shale: float = 0.0               # пористость глин: Кп эфф = Кп общ − Кгл·Кп глин (0 — без поправки)
    rw: float = 0.1                      # сопротивление пластовой воды при пластовой температуре
    a: float = 1.0                       # Арчи: коэффициент
    m: float = 2.0                       # Арчи: показатель цементации
    n: float = 2.0                       # Арчи: показатель насыщения
    perm_a: float = 100000.0             # Кпр = perm_a·Кп эфф^perm_n, мД
    perm_n: float = 4.5
    vsh_max: float = 0.4                 # отсечки коллектора
    phi_min: float = 0.1
    sw_max: float = 0.6

    def validate(self) -> None:
        if not self.gr_max > self.gr_min:
            raise ValueError("ГК глин должен быть больше ГК коллектора")
        if not self.rhoma > self.rhofl:
            raise ValueError("плотность скелета должна быть больше плотности флюида")
        if self.vsh_model not in VSH_MODELS:
            raise ValueError(f"неизвестная модель глинистости: «{self.vsh_model}» (нужно {', '.join(VSH_MODELS)})")
        if self.phi_from not in PHI_SOURCES:
            raise ValueError(f"неизвестный источник пористости: «{self.phi_from}» (нужно rhob или nphi)")
        for name, value in (("сопротивление пластовой воды", self.rw), ("коэффициент a", self.a),
                            ("показатель цементации m", self.m), ("показатель насыщения n", self.n),
                            ("коэффициент проницаемости", self.perm_a), ("показатель проницаемости", self.perm_n)):
            if not value > 0:
                raise ValueError(f"параметр «{name}» должен быть больше нуля")
        if self.phi_shale < 0 or self.phi_shale > 1:
            raise ValueError("пористость глин — доля единицы от 0 до 1")
        for name, value in (("отсечка Кгл", self.vsh_max), ("отсечка Кп", self.phi_min), ("отсечка Кв", self.sw_max)):
            if not 0 <= value <= 1:
                raise ValueError(f"{name} — доля единицы от 0 до 1")

    def describe(self) -> list[str]:
        """Параметры словами — для подписи на странице и отчёта командной строки."""
        n = lambda v: f"{v:g}".replace(".", ",")     # noqa: E731
        phi = f"Кп: {PHI_SOURCES[self.phi_from]}"
        if self.phi_from == "rhob":
            phi += f" (скелет {n(self.rhoma)}, флюид {n(self.rhofl)} г/см³)"
        if self.phi_shale:
            phi += f"; Кп эфф = Кп общ − Кгл·{n(self.phi_shale)}"
        return [f"Кгл: ГК {n(self.gr_min)}–{n(self.gr_max)} API, модель «{VSH_MODELS[self.vsh_model]}»", phi,
                f"Кв: Арчи (Rw {n(self.rw)} Ом·м, a {n(self.a)}, m {n(self.m)}, n {n(self.n)})",
                f"Кпр = {n(self.perm_a)}·Кп эфф^{n(self.perm_n)}, мД",
                f"Коллектор: Кгл ≤ {n(self.vsh_max)}, Кп эфф ≥ {n(self.phi_min)}, Кв ≤ {n(self.sw_max)}"]


def gamma_index(gr, p: PetroParams) -> np.ndarray:
    """Глинистый индекс: (ГК − ГК коллектора)/(ГК глин − ГК коллектора), от 0 до 1."""
    gr = np.asarray(gr, dtype=float)
    with np.errstate(invalid="ignore"):
        return np.clip((gr - p.gr_min) / (p.gr_max - p.gr_min), 0.0, 1.0)


def vsh_from_gr(gr, p: PetroParams) -> np.ndarray:
    """Кгл по гамма-каротажу: линейная, Ларионова (молодые и древние отложения) или Стибера — от 0 до 1.

    Ларионов (1969): 0,083·(2^(3,7·Iгр) − 1) — молодые (третичные) отложения,
    0,33·(2^(2·Iгр) − 1) — древние (дотретичные) породы.
    """
    p.validate()
    igr = gamma_index(gr, p)
    if p.vsh_model == "linear":
        v = igr
    elif p.vsh_model == "larionov_young":
        v = 0.083 * (2.0 ** (3.7 * igr) - 1.0)
    elif p.vsh_model == "larionov_old":
        v = 0.33 * (2.0 ** (2.0 * igr) - 1.0)
    else:
        v = igr / (3.0 - 2.0 * igr)
    return np.where(np.isfinite(gr), np.clip(v, 0.0, 1.0), np.nan)


def _fraction(values: np.ndarray, unit: str) -> np.ndarray:
    """Нейтронная пористость в долях единицы: «%» в единицах или значения больше 1,5 — проценты."""
    values = np.asarray(values, dtype=float)
    with np.errstate(invalid="ignore"):
        percent = "%" in str(unit) or (np.nanmax(values) > 1.5 if np.isfinite(values).any() else False)
    return values / 100.0 if percent else values


def porosity(well: Well, p: PetroParams) -> np.ndarray | None:
    """Кп общ: по плотности (ρск − ρп)/(ρск − ρфл) или по нейтронной; None — кривой нет."""
    p.validate()
    v = well.curve(p.phi_from)
    if v is None:
        return None
    if p.phi_from == "nphi":
        phi = _fraction(v, well.units.get(well.roles[p.phi_from], ""))
    else:
        den = p.rhoma - p.rhofl
        phi = (p.rhoma - np.asarray(v, dtype=float)) / den
    return np.where(np.isfinite(phi), np.clip(phi, 0.0, 0.6), np.nan)


def water_saturation(phi, rt, p: PetroParams) -> np.ndarray:
    """Кв по Арчи: (a·Rw/(Кп^m·УЭС))^(1/n), от 0 до 1; NaN, где нет Кп или УЭС."""
    phi, rt = np.asarray(phi, dtype=float), np.asarray(rt, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        sw = (p.a * p.rw / (phi ** p.m * rt)) ** (1.0 / p.n)
    return np.where((phi > 0) & (rt > 0), np.clip(sw, 0.0, 1.0), np.nan)


def permeability(phi, p: PetroParams) -> np.ndarray:
    """Кпр = perm_a·Кп эфф^perm_n, мД (по умолчанию 100000·Кп^4,5 — близко к зависимости Тимура при Кв = 25 %)."""
    phi = np.asarray(phi, dtype=float)
    with np.errstate(invalid="ignore"):
        return np.where(np.isfinite(phi), p.perm_a * np.maximum(phi, 0.0) ** p.perm_n, np.nan)


def petro_curves(well: Well, p: PetroParams) -> dict[str, np.ndarray]:
    """Свойства по точкам каротажа скважины (по глубинам well.depth): igr, vsh, phit, phie, sw, so, perm, collector."""
    p.validate()
    nan = np.full(len(well.depth), np.nan)
    gr = well.curve("gr")
    vsh = vsh_from_gr(gr, p) if gr is not None else nan
    phit = porosity(well, p)
    phit = nan if phit is None else phit
    phie = np.where(np.isfinite(phit), np.maximum(phit - np.nan_to_num(vsh) * p.phi_shale, 0.0), np.nan)
    rt = well.curve("res")
    sw = water_saturation(phie, rt, p) if rt is not None else nan
    with np.errstate(invalid="ignore"):
        collector = (vsh <= p.vsh_max) & (phie >= p.phi_min) & (~np.isfinite(sw) | (sw <= p.sw_max))
    return {"igr": gamma_index(gr, p) if gr is not None else nan, "vsh": vsh, "phit": phit, "phie": phie, "sw": sw,
            "so": 1.0 - sw, "perm": permeability(phie, p), "collector": collector}


def missing_curves(well: Well, p: PetroParams) -> list[str]:
    """Каких кривых не хватает для расчёта — по одной строке на пропущенное свойство."""
    out = []
    if well.curve("gr") is None:
        out.append("нет ГК — Кгл не считается, коллектор не выделяется")
    if well.curve(p.phi_from) is None:
        out.append(f"нет кривой для пористости ({PHI_SOURCES[p.phi_from]}) — Кп и Кпр не считаются, коллектор не выделяется")
    if well.curve("res") is None:
        out.append("нет УЭС — Кв не считается, насыщение не определено")
    return out


def _median(values) -> float | None:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    return round(float(np.median(values)), 4) if len(values) else None


def petro_rows(wells, scheme, p: PetroParams, layers: list[dict] | None = None) -> list[dict]:
    """Свойства пластов: по строке на пласт и скважину — медианы по точкам каротажа внутри пласта
    (по коллекторской части, если она есть), доля коллекторских точек и итог «К» или «НК».

    Порядок строк — как в таблице пластов (сверху вниз); layers — уже посчитанные строки layer_rows.
    """
    p.validate()
    by_name = {w.name: w for w in wells}
    curves = {w.name: petro_curves(w, p) for w in wells}
    out = []
    for lr in (layer_rows(wells, scheme) if layers is None else layers):
        w, c = by_name[lr["Скважина"]], curves[lr["Скважина"]]
        inside = (w.depth >= lr["Кровля MD, м"]) & (w.depth <= lr["Подошва MD, м"])
        res = inside & c["collector"]
        use = res if res.any() else inside                 # нет коллектора — свойства по всему пласту
        share = 100.0 * float(res.sum()) / float(inside.sum()) if inside.any() else None
        out.append({"Пласт": lr["Пласт"], "Скважина": lr["Скважина"], "Кровля MD, м": lr["Кровля MD, м"],
                    "Подошва MD, м": lr["Подошва MD, м"], "Мощность MD, м": lr["Мощность MD, м"],
                    "Кгл": _median(c["vsh"][use]), "Кп общ": _median(c["phit"][use]), "Кп эфф": _median(c["phie"][use]),
                    "Кв": _median(c["sw"][use]), "Кпр, мД": _median(c["perm"][use]),
                    "Коллектор, %": None if share is None else round(share, 1),
                    "Коллектор": "К" if share is not None and share >= RESERVOIR_SHARE else "НК"})
    return out


def formation_name(marker: str) -> str:
    """Название пласта по маркировке кровли: «Ю1 кровля» → «Ю1», «Прослой А кровля» → «Прослой А»."""
    words = [w for w in str(marker).split() if w.lower() not in ("кровля", "подошва", "верх", "низ", "основание", "кров.", "подош.")]
    return " ".join(words) or str(marker)


def rigis_rows(wells, scheme, p: PetroParams) -> list[dict]:
    """Таблица РИГИС (по строке на пласт и скважину) с заголовками, которые читает rigis_io.read_rigis_table:
    глубины — MD и абсолютные отметки, УЭС, Кп, Кгл, Кпр, Кв, характер насыщения, коллектор."""
    p.validate()
    by_name = {w.name: w for w in wells}
    out = []
    for r in petro_rows(wells, scheme, p):
        w = by_name[r["Скважина"]]
        top, bottom = r["Кровля MD, м"], r["Подошва MD, м"]
        z = w.z(np.array([top, bottom]))
        rt = w.curve("res")
        inside = (w.depth >= top) & (w.depth <= bottom)
        collector = r["Коллектор"] == "К"
        sw = r["Кв"]
        sat = ("неколлектор" if not collector else
               "не определено (нет УЭС)" if sw is None else "нефть" if sw <= p.sw_max else "вода")
        out.append({"№ скважины": w.name, "Свита / пласт": formation_name(r["Пласт"].split(" – ")[0]),
                    "Кровля, иг": top, "Подошва, иг": bottom,
                    "Кровля, ао": None if z is None else round(float(z[0]), 2),
                    "Подошва, ао": None if z is None else round(float(z[1]), 2),
                    "Мощность": r["Мощность MD, м"], "УЭС": _median(rt[inside]) if rt is not None else None,
                    "Кп общ (PHIT)": r["Кп общ"], "Кп для расчёта": r["Кп эфф"], "Кгл": r["Кгл"],
                    "Кпр для расчёта": (r["Кпр, мД"] or 0.0) if collector else 0.0,      # неколлектор — как в книге: Кпр = 0
                    "Кв для расчёта": sw, "Кн": None if sw is None else round(1.0 - sw, 4),
                    "Характер насыщения": sat, "Коллектор *": "К" if collector else "НК"})
    return out


__all__ = ["PETRO_COLUMNS", "PHI_SOURCES", "RIGIS_COLUMNS", "RESERVOIR_SHARE", "VSH_MODELS", "PetroParams",
           "formation_name", "gamma_index", "missing_curves", "permeability", "petro_curves", "petro_rows",
           "porosity", "rigis_rows", "vsh_from_gr", "water_saturation"]
