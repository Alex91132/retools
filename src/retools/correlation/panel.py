# -*- coding: utf-8 -*-
"""Раскладка корреляционной схемы в экранных координатах.

Схема — скважины колонками; в каждой дорожки (глубина, ствол, кривые), между
скважинами — кровли пластов, соединённые линиями. Здесь считается геометрия:
какая глубина какой высоте соответствует и в какое место дорожки попадает значение
кривой. Рисуют раскладку render_plotly.py (интерактив) и render_mpl.py (картинка),
поэтому оба рисовальщика тонкие, а сама раскладка проверяется без графических библиотек.

Координаты: u — по горизонтали, одна дорожка кривой = 1; d — по вертикали, растёт вниз.
d — это MD, TVD, АО или высота от кровли — смотря какая шкала (DepthScale).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .tops import Scheme
from .well import ROLE_TITLE, ROLE_UNIT, Well

DEPTH_W, TRAJ_W, DEFAULT_GAP = 1.1, 0.6, 0.6      # ширина дорожки глубины, ствола и зазора между скважинами
FOOT_PAD = 0.08                                 # отступ крайних подписей шкалы от границы дорожки
SCALES = ("md", "tvd", "ao", "hang", "prop")
SCALE_LABEL = {"md": "MD, м", "tvd": "TVD, м", "ao": "АО, м"}
SCALE_SHORT = {"md": "MD", "tvd": "TVD", "ao": "АО", "hang": "от кровли", "prop": "проп."}   # для узкой колонки глубины
VARIANT_COLORS = ("#b33a1f", "#8e44ad", "#e07b00")
TOP_COLOR = "#1f4e9c"
LINK_COLOR = "#8a8f98"                       # линии связи между скважинами
LITHO_ROLE = "litho"
LITHO_COLORS = {"shale": "#9aa0a6", "water": "#5b9bd5", "hydro": "#70ad47", "matrix": "#eadfc8"}


@dataclass(frozen=True)
class DepthScale:
    """Шкала вертикальной оси.

    kind: md — по стволу; tvd — вертикальная; ao — абсолютные отметки (TVDSS);
    hang — по отбивке кровли пласта marker (кровля на нуле у каждой скважины);
    prop — пропорциональная: интервал top–base у каждой скважины растянут на span метров.
    """
    kind: str = "tvd"
    marker: str | None = None
    top: str | None = None
    base: str | None = None
    span: float = 100.0

    def __post_init__(self):
        if self.kind not in SCALES:
            raise ValueError(f"неизвестная шкала глубины: {self.kind!r} (нужно одно из: {', '.join(SCALES)})")

    @property
    def title(self) -> str:
        if self.kind in SCALE_LABEL:
            return SCALE_LABEL[self.kind]
        if self.kind == "hang":
            return f"TVD от кровли «{self.marker}», м"
        return f"Пропорционально «{self.top}»–«{self.base}»"


def _runs(mask) -> list[slice]:
    """Отрезки подряд идущих True."""
    idx = np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(mask, dtype=np.int8), [0]])))
    return [slice(a, b) for a, b in zip(idx[::2], idx[1::2])]


def _crossings(x: np.ndarray, y: np.ndarray, level: float) -> np.ndarray:
    """x в точках, где ломаная (x, y) пересекает уровень (горизонтальный участок на уровне — концами)."""
    diff = y - level
    idx = np.flatnonzero(np.sign(diff[:-1]) * np.sign(diff[1:]) < 0)
    out = [x[i] - diff[i] * (x[i + 1] - x[i]) / (diff[i + 1] - diff[i]) for i in idx]
    for sl in _runs(diff == 0):
        out += [float(x[sl.start]), float(x[sl.stop - 1])]
    return np.unique(np.round(out, 4))


def nice_step(span: float, target: int = 12) -> float:
    """Шаг подписей глубины из ряда 1-2-2,5-5-10…, чтобы уместилось около target делений."""
    for e in range(-1, 5):
        for c in (1, 2, 2.5, 5, 10, 20, 25, 50):
            step = c * 10.0 ** e
            if step >= 0.1 and span / step <= target:
                return step
    return 50000.0


def _fmt(v: float) -> str:
    """Число для подписи: без лишних нулей, с запятой и типографским минусом."""
    return f"{v:.10g}".replace("-", "−").replace(".", ",")


@dataclass
class DepthMap:
    """Шкала глубины одной скважины: MD → экранная глубина d и обратно."""
    well: Well
    scale: DepthScale
    shift: float = 0.0                            # вычитается из TVD (шкала по отбивке)
    knots: tuple[float, float] | None = None      # TVD кровли и подошвы интервала (пропорциональная шкала)
    warnings: list[str] = field(default_factory=list)
    _grid: tuple[np.ndarray, np.ndarray] | None = field(default=None, repr=False)

    @classmethod
    def build(cls, well: Well, scale: DepthScale, scheme: Scheme | None) -> "DepthMap":
        """Шкала для скважины; нет данных для шкалы по отбивке или растяжения — TVD с пояснением."""
        warnings, shift, knots, kind = [], 0.0, None, scale.kind
        picks = scheme.picks(well.name) if scheme else []
        if kind == "ao" and well.kb is None:
            warnings.append(f"{well.name}: нет альтитуды устья — шкала АО заменена на TVD")
            kind = "tvd"
        if kind == "hang":
            hit = [p for p in picks if p.marker == scale.marker]
            if not hit:
                warnings.append(f"{well.name}: нет отбивки кровли «{scale.marker}» — шкала TVD")
                kind = "tvd"
            else:
                shift = float(well.tvd(np.array([hit[0].md]))[0])
        if kind == "prop":
            t = [p for p in picks if p.marker == scale.top]
            b = [p for p in picks if p.marker == scale.base]
            if not (t and b):
                warnings.append(f"{well.name}: нужны кровля «{scale.top}» и подошва «{scale.base}» — "
                                "шкала TVD без растяжения")
                kind = "tvd"
            else:
                tt, bb = (float(well.tvd(np.array([x[0].md]))[0]) for x in (t, b))
                if bb <= tt:
                    warnings.append(f"{well.name}: подошва «{scale.base}» не ниже кровли «{scale.top}» — шкала TVD")
                    kind = "tvd"
                else:
                    knots = (tt, bb)
        return cls(well, replace(scale, kind=kind), shift, knots, warnings)

    def d(self, md) -> np.ndarray:
        """Экранная глубина для MD."""
        if self.scale.kind == "md":
            return np.asarray(md, dtype=float)
        d = np.asarray(self.well.tvd(md), dtype=float)
        if self.scale.kind == "ao":
            return d - self.well.kb
        d = d - self.shift
        if self.knots is not None:              # кусочно-линейно: до кровли и после подошвы — 1:1
            t, b = self.knots
            big = 1e6
            d = np.interp(d, [t - big, t, b, b + big], [-big, 0.0, self.scale.span, self.scale.span + big])
        return d

    def _inverse(self) -> tuple[np.ndarray, np.ndarray]:
        """Сетка (MD, экранная глубина) для обратного поиска — строится один раз."""
        if self._grid is None:
            lo, hi = (float(self.well.traj.md[0]), float(self.well.traj.md[-1])) if self.well.traj else self.well.md_range
            md = np.linspace(lo, hi, max(int((hi - lo) / 0.05) + 2, 4))
            self._grid = (md, self.d(md))
        return self._grid

    def md_at(self, d: float) -> list[float]:
        """MD, соответствующие экранной глубине (в наклонном стволе уровень может проходить несколько раз)."""
        if self.scale.kind == "md":
            return [float(d)]
        md, dd = self._inverse()
        return [float(v) for v in _crossings(md, dd, d)]

    def md_in_logged(self, d) -> np.ndarray:
        """MD на экранных глубинах d — сразу для массива уровней: первое пересечение уровня в записанном
        интервале каротажа, а если интервал уровень не пересекает — ближайшее к его границе; NaN — уровень
        вне ствола. Нужно слою отбивки, где MD считается на каждом ряду сетки."""
        d = np.asarray(d, dtype=float)
        if self.scale.kind == "md":
            return d.astype(float)
        md, dd = self._inverse()
        if not np.all(np.diff(dd) >= 0):                 # ствол с подъёмом: уровень может проходить несколько раз
            out = [_first_in_logged(_crossings(md, dd, float(v)), self.well.logged) for v in d.ravel()]
            return np.array(out).reshape(d.shape)
        hit = _interp_first(dd, md, d)                   # ствол только уходит вниз: уровень пересекается один раз
        hit[(d < dd[0]) | (d > dd[-1])] = np.nan
        return hit


def _first_in_logged(mds, logged: tuple[float, float]) -> float:
    """Из пересечений уровня — первое в записанном интервале, а вне его — ближайшее к границе; пусто — NaN."""
    a, b = logged
    mds = [float(m) for m in mds]                  # на входе бывает массив: пустой массив нельзя проверить через not
    inside = [m for m in mds if a <= m <= b]
    if inside:
        return inside[0]
    if not mds:
        return float("nan")
    return min(mds, key=lambda m: min(abs(m - a), abs(m - b)))


def _interp_first(xp: np.ndarray, fp: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Линейная интерполяция fp по неубывающему xp; для x, равного нескольким xp подряд (горизонтальный
    участок ствола), — первое из них."""
    i = np.searchsorted(xp, x, side="left")
    out = np.full(len(x), np.nan)
    exact = (i < len(xp)) & (xp[np.minimum(i, len(xp) - 1)] == x)
    out[exact] = fp[i[exact]]
    lo = i - 1
    between = ~exact & (i > 0) & (i < len(xp))
    li = lo[between]
    out[between] = fp[li] + (x[between] - xp[li]) * (fp[li + 1] - fp[li]) / (xp[li + 1] - xp[li])
    return out


@dataclass(frozen=True)
class TrackSpec:
    """Дорожка кривых. limits — значения на левом и на правом краю (первое — левое)."""
    role: str
    title: str = ""
    width: float = 1.0
    scale: str = "linear"                       # linear | log
    limits: tuple[float, float] = (0.0, 1.0)
    color: str = "#2f7fd8"
    fill: str | None = None                     # заливка от кривой до края: "left" | "right"
    fill_color: str = "#dcdfe4"
    cut: float | None = None                    # отсечка: полоса там, где кривая ниже (для ГК — коллектор)
    cut_color: str = "#ffe08a"


DEFAULT_TRACKS = {
    "gr": TrackSpec("gr", "ГК, API", limits=(0, 150), fill="right"),
    "res": TrackSpec("res", "УЭС, Ом·м", scale="log", limits=(0.2, 2000), color="#b33a1f"),
    "nphi": TrackSpec("nphi", "НК, д.е. / ПЛ, г/см³", limits=(0.45, -0.15), color="#2e9d4f"),
    "rhob": TrackSpec("rhob", "ПЛ, г/см³", limits=(1.95, 2.95), color="#1f4e9c"),
    "dt": TrackSpec("dt", "АК, мкс/м", limits=(600, 100), color="#8e44ad"),
    "sp": TrackSpec("sp", "ПС, мВ", limits=(20, -120), color="#e07b00"),
    "cali": TrackSpec("cali", "ДС, мм", limits=(100, 400), color="#7f8c8d"),
}


LITHO_TRACK = TrackSpec(LITHO_ROLE, "", width=1.0)       # без заголовка: дорожка узкая, название длинных соседних наезжает
LITHO_LEGEND = ("Дорожка литологии и насыщения: глины — серым справа, левее вода (синим) и углеводороды (зелёным) "
                "по Кв; без УЭС неглинистая часть — светлым")


def default_tracks(roles, gr_cut: float | None = None) -> list[TrackSpec]:
    """Дорожки по набору ролей; плотность накладывается на нейтронную (классическая дорожка НК/ПЛ)."""
    roles = set(roles)
    out = []
    for role in ("gr", "res", "nphi", "rhob", "dt", "sp", "cali"):
        if role not in roles:
            continue
        spec = replace(DEFAULT_TRACKS[role], cut=gr_cut) if role == "gr" and gr_cut is not None else DEFAULT_TRACKS[role]
        out.append(replace(spec, width=0.0) if role == "rhob" and "nphi" in roles else spec)
    return out


def _round_to(v: float, up: bool) -> float:
    if v == 0 or not math.isfinite(v):
        return v
    step = 10.0 ** (math.floor(math.log10(abs(v))) - 1)   # две значащие цифры
    return (math.ceil if up else math.floor)(v / step + (1e-9 if up else -1e-9)) * step


WIDEN = {"gr": 3.0, "res": 1000.0, "nphi": 1.0, "rhob": 1.0}     # во сколько раз можно раздвинуть стандартную шкалу


def fit_limits(spec: TrackSpec, values) -> TrackSpec:
    """Расширить пределы дорожки, если кривая выходит за стандартные (по 0,5–99,5-му перцентилям).

    Диагностические шкалы (НК/ПЛ) не раздвигаются — аномальные значения обрезаются краем,
    как на бумажной схеме; ГК можно растянуть втрое, остальные — в полтора раза.
    """
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 20:
        return spec
    lo, hi = sorted(spec.limits)
    if spec.scale == "log":
        v = v[v > 0]
        p_lo, p_hi = np.percentile(v, [1, 99])
        lo = min(lo, 10.0 ** math.floor(math.log10(p_lo)))
        hi = max(hi, 10.0 ** math.ceil(math.log10(p_hi)))
    else:
        p_lo, p_hi = np.percentile(v, [0.5, 99.5])
        lo, hi = min(lo, _round_to(p_lo, False)), max(hi, _round_to(p_hi, True))
    if (hi - lo) > (max(spec.limits) - min(spec.limits)) * WIDEN.get(spec.role, 1.5):
        return spec
    return replace(spec, limits=(hi, lo) if spec.limits[0] > spec.limits[1] else (lo, hi))


def _frac(spec: TrackSpec, v) -> np.ndarray:
    """Доля ширины дорожки (0 — левый край, 1 — правый) для значений кривой; NaN остаются NaN."""
    v = np.asarray(v, dtype=float)
    a, b = spec.limits
    x = np.log10(np.where(v > 0, v, np.nan)) if spec.scale == "log" else v
    a, b = (math.log10(a), math.log10(b)) if spec.scale == "log" else (a, b)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.clip((x - a) / (b - a), 0.0, 1.0)
    return np.where(np.isfinite(v) & np.isfinite(x), out, np.nan)


def track_ticks(spec: TrackSpec) -> list[tuple[float, str]]:
    """Подписи внизу дорожки: (значение, текст)."""
    lo, hi = sorted(spec.limits)
    if spec.scale == "log":
        vals = [10.0 ** e for e in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi)) + 1)
                if lo * 0.999 <= 10.0 ** e <= hi * 1.001]
    else:
        vals = [lo, (lo + hi) / 2, hi]
    return [(v, _fmt(v)) for v in vals]


@dataclass(frozen=True)
class Line:
    u: np.ndarray
    d: np.ndarray
    color: str = "#2f7fd8"
    width: float = 1.2
    dash: str | None = None                     # None — сплошная
    meta: dict | None = None                    # всплывающая подпись: name, unit, md, tvd, values


@dataclass(frozen=True)
class Area:
    u: np.ndarray                               # контур многоугольника (u, d)
    d: np.ndarray
    color: str = "#dcdfe4"
    alpha: float = 0.6


@dataclass(frozen=True)
class Text:
    u: float
    d: float
    text: str
    size: float = 10.0
    color: str = "#222222"
    bold: bool = False
    anchor: str = "center"                      # left | center | right
    rot: float = 0.0                            # поворот, град
    lift: bool = False                          # нижний край над точкой привязки (подпись пласта — над линией)
    halo: bool = False                          # белая подложка: подпись читается поверх линий и кривых


@dataclass(frozen=True)
class Box:
    u0: float
    u1: float
    d0: float
    d1: float
    color: str = "#555555"


@dataclass
class TrackFrame:
    well: str
    role: str                                   # depth | traj | роль кривой
    title: str
    u0: float
    u1: float
    spec: TrackSpec | None = None
    legend: tuple[str, ...] = ()                # какие роли кривых нарисованы в дорожке
    ticks: list[tuple[float, str]] = field(default_factory=list)   # (u, текст) под дорожкой


@dataclass
class WellFrame:
    name: str
    u0: float
    u1: float
    dmap: DepthMap | None = None
    u_depth: tuple[float, float] = (0.0, 0.0)
    u_traj: tuple[float, float] | None = None


@dataclass
class Panel:
    """Готовая раскладка: рамки, линии, заливки и подписи в координатах (u, d).

    texts — внутри поля схемы (подписи пластов и глубины); headers — над рамками
    (имена скважин, названия дорожек); footers — под ними (шкалы кривых).
    """
    wells: list[WellFrame]
    tracks: list[TrackFrame]
    lines: list[Line]
    areas: list[Area]
    texts: list[Text]
    boxes: list[Box]
    d0: float
    d1: float
    scale: DepthScale
    width: float
    headers: list[Text] = field(default_factory=list)
    footers: list[Text] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tick_labels: list[tuple[float, str]] = field(default_factory=list)     # общая сетка глубины (d, текст)
    links: list[tuple[str, str, float, float]] = field(default_factory=list)   # линии связи: (скважина A, скважина B, MD A, MD B)
    notes: list[str] = field(default_factory=list)          # строки под схемой (легенда заливок)

    def well(self, name: str) -> WellFrame:
        return next(w for w in self.wells if w.name == name)

    def well_at(self, u: float) -> str | None:
        """Скважина, в чью колонку попала горизонтальная координата u."""
        return next((w.name for w in self.wells if w.u0 <= u <= w.u1), None)

    def md_at(self, name: str, d: float) -> list[float]:
        """MD на экранной глубине d в скважине (все пересечения, по возрастанию)."""
        return self.well(name).dmap.md_at(d) if self.well(name).dmap else []

    def fmt_depth(self, d: float) -> str:
        """Подпись глубины с точностью 0,1 м: для АО — со знаком минус (вниз — меньше)."""
        return _fmt(round(-d, 1)) if self.scale.kind == "ao" else _fmt(round(d, 1))


def _bearing(x0, y0, x1, y1) -> float:
    """Азимут линии (от севера по часовой), град."""
    return math.degrees(math.atan2(x1 - x0, y1 - y0))


def _tick_anchor(u: float, u0: float, u1: float) -> str:
    """Крайние подписи шкалы прижаты внутрь дорожки — не наезжают на подписи соседней."""
    return "left" if u - u0 < 1e-9 else "right" if u1 - u < 1e-9 else "center"


def _top_lines(p_wells: list[WellFrame], scheme: Scheme, color: str, dash: str | None, label: bool,
               lines: list, texts: list) -> None:
    """Линии кровель: в каждой скважине горизонтальна на глубине отбивки — от левого края колонок до правого, —
    а между скважинами идёт прямо от правого края одной до левого края следующей. Подпись пласта — у первой отбивки."""
    markers = scheme.markers or list(dict.fromkeys(t.marker for t in scheme.tops))
    for marker in markers:
        pts, first = [], None
        for wf in p_wells:
            for p in scheme.picks(wf.name, marker):
                y = float(wf.dmap.d(np.array([p.md]))[0])
                pts.append((wf.u0, wf.u1, y, p.md, wf.name))
                if first is None:
                    first = (wf, y)
        if not pts:
            continue
        lines.append(Line(np.array([u for q in pts for u in q[:2]]), np.array([q[2] for q in pts for _ in range(2)]),
                          color=color, width=1.4, dash=dash,
                          meta={"name": marker, "top": True, "md": np.array([q[3] for q in pts for _ in range(2)]),
                                "well": [q[4] for q in pts for _ in range(2)]}))    # скважина каждой точки — держателям переноса
        if label:                               # подпись — за колонкой глубины, над линией: числа в колонке не задевает
            wf = first[0]                     # за колонкой глубины и ствола, над линией: числа и ствол не задевает
            texts.append(Text((wf.u_traj or wf.u_depth)[1] + 0.05, first[1], marker, size=9.5, color=color, bold=True,
                              anchor="left", lift=True, halo=True))


def _litho_fill(curves: dict, w: Well, dd, d0: float, d1: float, u0: float, u1: float, tvd, areas, lines) -> None:
    """Дорожка литологии и насыщения: от правого края — глины (Кгл), левее вода и углеводороды — доли
    неглинистой части по Кв; где УЭС нет, вся неглинистая часть — светлым «скелетом»."""
    vsh, sw = np.asarray(curves["vsh"], dtype=float), np.asarray(curves["sw"], dtype=float)
    matrix = 1.0 - vsh
    inside = (dd >= d0) & (dd <= d1) & np.isfinite(vsh)
    known = inside & np.isfinite(sw)

    def band(mask, left, right, color):
        for sl in _runs(mask):
            i, j = sl.start, sl.stop
            ul, ur = u0 + left[i:j] * (u1 - u0), u0 + right[i:j] * (u1 - u0)
            areas.append(Area(np.concatenate([ul, ur[::-1]]), np.concatenate([dd[i:j], dd[i:j][::-1]]), color=color, alpha=0.85))

    def edge(mask, x, name, values):
        for sl in _runs(mask):
            i, j = sl.start, sl.stop
            lines.append(Line(u0 + x[i:j] * (u1 - u0), dd[i:j], color="#555555", width=0.7,
                              meta={"name": name, "unit": "%", "curve": name, "md": w.depth[i:j], "tvd": tvd[i:j],
                                    "values": values[i:j]}))

    band(inside, 1.0 - vsh, np.ones(len(vsh)), LITHO_COLORS["shale"])
    band(known, matrix * sw, matrix, LITHO_COLORS["water"])
    band(known, np.zeros(len(vsh)), matrix * (1.0 - sw), LITHO_COLORS["hydro"])
    band(inside & ~np.isfinite(sw), np.zeros(len(vsh)), matrix, LITHO_COLORS["matrix"])
    edge(inside, 1.0 - vsh, "Кгл", 100.0 * vsh)
    edge(known, matrix * (1.0 - sw), "Кв", 100.0 * sw)


def build_panel(wells: list[Well], scheme: Scheme | None = None, scale="tvd", order: list[str] | None = None,
                depth_range: tuple[float, float] | None = None, spacing: str = "equal", gap: float = DEFAULT_GAP,
                tracks: list[TrackSpec] | None = None, show_traj: bool | None = None,
                variants: list[tuple[Scheme, str]] | None = None, section_azim: float | None = None,
                links: list[tuple[str, str, list[tuple[float, float]]]] | None = None,
                petro: dict[str, dict] | None = None) -> Panel:
    """Раскладка схемы.

    order — скважины слева направо (по умолчанию как заданы); spacing — "equal" (равные
    интервалы) или "distance" (пропорционально проекции расстояния на линию разреза);
    depth_range — (верх, низ) в метрах шкалы; variants — [(схема, цвет)] для наложения;
    links — [(скважина A, скважина B, [(MD в A, MD в B)])] — линии связи между скважинами
    (результат автосопоставления) пунктиром в зазоре;
    show_traj — колонка ствола (по умолчанию — да, если есть наклонные скважины);
    petro — {скважина: кривые из petro.petro_curves} — дорожка литологии и насыщения (LITHO_TRACK).
    """
    scale = scale if isinstance(scale, DepthScale) else DepthScale(scale)
    if not wells:
        raise ValueError("нет скважин для схемы")
    names = list(order) if order else [w.name for w in wells]
    if set(names) != {w.name for w in wells}:
        raise ValueError(f"порядок скважин должен перечислять все: задано {', '.join(names)}")
    wells = [next(w for w in wells if w.name == n) for n in names]
    warnings: list[str] = []
    dmaps = [DepthMap.build(w, scale, scheme) for w in wells]
    for dm in dmaps:
        warnings += dm.warnings

    # --- интервал глубины: по записанным точкам каротажа (пустые края LAS не считаются) -----
    spans = []
    for w, dm in zip(wells, dmaps):
        mask = np.zeros(len(w.depth), bool)
        for v in w.curves.values():
            mask |= np.isfinite(v)
        spans.append(dm.d(w.depth[mask]) if mask.any() else dm.d(w.depth))
    d0, d1 = float(min(s.min() for s in spans)), float(max(s.max() for s in spans))
    if depth_range is not None:                 # заданный интервал — точно, без полей
        d0, d1 = sorted(float(v) for v in depth_range)
        if d1 <= d0:
            raise ValueError("интервал глубины пуст")
    else:
        pad = (d1 - d0) * 0.02
        d0, d1 = d0 - pad, d1 + pad

    # --- дорожки и общие для всех скважин пределы ------------------------------------------
    roles = {r for w in wells for r in w.roles}
    tracks = [t for t in (list(tracks) if tracks is not None else default_tracks(roles))
              if t.role in roles or (t.role == LITHO_ROLE and petro)]
    fitted = []
    for t in tracks:
        vals = [w.curves[w.roles[t.role]] for w in wells if t.role in w.roles and w.roles[t.role] in w.curves]
        fitted.append(fit_limits(t, np.concatenate(vals)) if vals else t)
    tracks = fitted
    traj_needed = (any(w.traj is not None and float(np.max(np.abs(w.traj.incl))) > 0.5 for w in wells)
                   if show_traj is None else bool(show_traj))

    # --- линия разреза: от первой скважины к последней (или заданная) ----------------------
    ends = (wells[0].x, wells[0].y, wells[-1].x, wells[-1].y)
    az = float(section_azim) if section_azim is not None else (
        _bearing(*ends) if len(wells) > 1 and None not in ends else 0.0)
    sin_a, cos_a = math.sin(math.radians(az)), math.cos(math.radians(az))

    def along(w: Well, md) -> np.ndarray:
        """Проекция смещения точки ствола от устья на линию разреза, м."""
        if w.traj is None:
            return np.zeros(np.shape(md))
        s = w.traj.sample(md)
        x0 = w.traj.x[0] if math.isnan(w.traj.x0) else w.traj.x0
        y0 = w.traj.y[0] if math.isnan(w.traj.y0) else w.traj.y0
        return (s["x"] - x0) * sin_a + (s["y"] - y0) * cos_a

    path_md, path_s = [], []
    for w in wells:
        md = np.arange(0.0, (w.traj.td if w.traj else float(w.depth[-1])) + 0.5, 0.5)
        path_md.append(md)
        path_s.append(along(w, md))
    smax = max((float(np.max(np.abs(s))) for s in path_s), default=0.0)

    # --- интервалы между скважинами --------------------------------------------------------
    gaps = [gap] * (len(wells) - 1)
    if spacing == "distance" and len(wells) > 1:
        if any(w.x is None or w.y is None for w in wells):
            warnings.append("интервалы «по расстоянию»: не у всех скважин заданы координаты устьев — интервалы равные")
        else:
            sp = [(w.x - wells[0].x) * sin_a + (w.y - wells[0].y) * cos_a for w in wells]
            dist = [abs(b - a) for a, b in zip(sp, sp[1:])]
            mean = sum(dist) / len(dist)
            if mean > 0:
                gaps = [v / mean * gap for v in dist]
            if any(b < a for a, b in zip(sp, sp[1:])):
                warnings.append("интервалы «по расстоянию»: порядок скважин не совпадает с направлением разреза "
                                "(линия от первой к последней)")

    # --- расстановка скважин ---------------------------------------------------------------
    well_w = DEPTH_W + (TRAJ_W if traj_needed else 0.0) + sum(max(t.width, 1.0) for t in tracks if t.width > 0)
    p_wells, p_tracks, lines, areas, texts, boxes, headers, footers = [], [], [], [], [], [], [], []
    u = 0.0
    for k, (w, dm) in enumerate(zip(wells, dmaps)):
        u_start = u
        wf = WellFrame(w.name, u, u + well_w, dmap=dm)
        p_wells.append(wf)
        dd, tvd_w = dm.d(w.depth), np.asarray(w.tvd(w.depth), dtype=float)
        a, b = w.logged

        # дорожка глубины: MD слева и шкала схемы справа (когда шкала — MD, слева TVD)
        wf.u_depth = (u, u + DEPTH_W)
        boxes.append(Box(u, u + DEPTH_W, d0, d1))
        left_tvd = scale.kind == "md" and w.traj is not None
        headers.append(Text(u + DEPTH_W / 2, d0, "TVD | MD" if left_tvd else f"MD | {SCALE_SHORT[scale.kind]}", size=9))
        if left_tvd:
            step_t = nice_step(float(tvd_w.max() - tvd_w.min()))
            for lvl in np.arange(math.ceil(float(tvd_w.min()) / step_t) * step_t, float(tvd_w.max()) + 1e-9, step_t):
                for m in w.traj.md_at_tvd(float(lvl)):
                    if a <= m <= b:
                        texts.append(Text(u + 0.03, float(m), _fmt(float(lvl)), size=8.5, color="#555555", anchor="left",
                                      halo=True))
        else:
            step_m = nice_step(b - a)
            last_y = -math.inf
            for m in np.arange(math.ceil(a / step_m) * step_m, b + 1e-9, step_m):
                y = float(dd[np.argmin(np.abs(w.depth - m))])
                if y - last_y >= (d1 - d0) / 45:      # в почти горизонтальном стволе подписи режем, чтобы не слипались
                    texts.append(Text(u + 0.03, y, _fmt(float(m)), size=8.5, color="#555555", anchor="left", halo=True))
                    last_y = y
        u += DEPTH_W

        # колонка ствола: проекция траектории на линию разреза
        if traj_needed:
            wf.u_traj = (u, u + TRAJ_W)
            boxes.append(Box(u, u + TRAJ_W, d0, d1, color="#9aa0a6"))
            p_tracks.append(TrackFrame(w.name, "traj", "ствол", u, u + TRAJ_W))
            headers.append(Text(u + TRAJ_W / 2, d0, "ствол", size=9))
            footers.append(Text(u + TRAJ_W / 2, d1, f"±{smax:.0f}", size=8.5, color="#555555"))
            md, s = path_md[k], path_s[k]
            y = dm.d(md)
            idx = np.flatnonzero((y >= d0) & (y <= d1))
            if len(idx):
                i0, i1 = max(idx[0] - 1, 0), min(idx[-1] + 2, len(md))   # по точке за край — до рамки
                part = s[i0:i1]
                frac = np.clip((part + smax) / (2 * smax), 0.0, 1.0) if smax > 0 else np.full(len(part), 0.5)
                lines.append(Line(u + TRAJ_W * frac, y[i0:i1], color="#333333", width=1.6,
                                  meta={"name": "ствол", "md": md[i0:i1], "values": md[i0:i1]}))
            u += TRAJ_W

        # дорожки кривых; width = 0 — кривая накладывается на предыдущую дорожку
        last: TrackFrame | None = None
        for t in tracks:
            if t.width > 0 or last is None:
                width = max(t.width, 1.0)
                frame = TrackFrame(w.name, t.role, t.title, u, u + width, spec=t, legend=(t.role,),
                                   ticks=[] if t.role == LITHO_ROLE else
                                   [(u + float(_frac(t, np.array([v]))[0]) * width, txt) for v, txt in track_ticks(t)])
                boxes.append(Box(u, u + width, d0, d1))
                p_tracks.append(frame)
                if t.title:
                    headers.append(Text(u + width / 2, d0, t.title, size=9))
                for fu, txt in frame.ticks:     # крайние подписи прижаты внутрь дорожки — не наезжают на соседние
                    side = _tick_anchor(fu, u, u + width)
                    footers.append(Text(fu + (FOOT_PAD if side == "left" else -FOOT_PAD if side == "right" else 0.0),
                                        d1, txt, size=8.5, color="#555555", anchor=side))
                u += width
                last = frame
            else:
                last.legend = last.legend + (t.role,)
            u0, u1 = last.u0, last.u1
            if t.role == LITHO_ROLE:                # литология и насыщение — заливки по Кгл и Кв, без шкалы
                if (petro or {}).get(w.name):
                    _litho_fill(petro[w.name], w, dd, d0, d1, u0, u1, tvd_w, areas, lines)
                continue
            m = w.roles.get(t.role)
            if m not in w.curves:
                continue
            v = w.curves[m]
            frac = _frac(t, v)
            inside = np.isfinite(v) & (dd >= d0) & (dd <= d1)
            for sl in _runs(inside):
                i, j = sl.start, sl.stop
                if i > 0 and np.isfinite(v[i - 1]):
                    i -= 1                          # по одной точке за край — линия и заливка доходят до рамки
                if j < len(v) and np.isfinite(v[j]):
                    j += 1
                uu = u0 + frac[i:j] * (u1 - u0)
                lines.append(Line(uu, dd[i:j], color=t.color, width=1.3,
                                  meta={"name": ROLE_TITLE.get(t.role, t.role), "unit": ROLE_UNIT.get(t.role, ""),
                                        "curve": w.label(m), "md": w.depth[i:j], "tvd": tvd_w[i:j], "values": v[i:j]}))
                if t.fill in ("left", "right"):
                    edge = u0 if t.fill == "left" else u1
                    areas.append(Area(np.concatenate([uu, [edge, edge]]), np.concatenate([dd[i:j], [dd[j - 1], dd[i]]]),
                                      color=t.fill_color, alpha=0.55))
            if t.cut is not None:
                for sl in _runs(inside & (v < t.cut)):
                    areas.append(Area(np.concatenate([np.full(sl.stop - sl.start, u0), (u0 + frac[sl] * (u1 - u0))[::-1]]),
                                      np.concatenate([dd[sl], dd[sl][::-1]]), color=t.cut_color, alpha=0.75))
        wf.u1 = u
        headers.append(Text(u_start + (u - u_start) / 2, d0, w.name, size=12, bold=True))
        u += gaps[k] if k < len(gaps) else 0.0

    # --- общая сетка глубины, кровли, варианты ---------------------------------------------
    step = nice_step(d1 - d0)
    tick_labels = [(float(v), _fmt(-v) if scale.kind == "ao" else _fmt(v))
                   for v in np.arange(math.ceil(d0 / step) * step, d1 + 1e-9, step)]
    for v, txt in tick_labels:
        for wf in p_wells:
            texts.append(Text(wf.u_depth[1] - 0.03, v, txt, size=9, anchor="right", halo=True))
    if scheme is not None and scheme.tops:
        _top_lines(p_wells, scheme, TOP_COLOR, None, True, lines, texts)
    main_markers = {m for s in ([scheme] if scheme else []) for m in (s.markers or [t.marker for t in s.tops])}
    for n, (var, color) in enumerate(variants or []):
        _top_lines(p_wells, var, color or VARIANT_COLORS[n % len(VARIANT_COLORS)], "dash",
                   any(m not in main_markers for m in (var.markers or [t.marker for t in var.tops])), lines, texts)
    frame = {w.name: w for w in p_wells}
    shown = []
    for wa, wb, pairs in (links or []):
        fa, fb = frame.get(wa), frame.get(wb)
        if fa is None or fb is None or fa.dmap is None or fb.dmap is None:
            warnings.append(f"линии связи «{wa} → {wb}»: скважины не найдены в схеме")
            continue
        for md_a, md_b in pairs:
            da, db = (float(f.dmap.d(np.array([m]))[0]) for f, m in ((fa, md_a), (fb, md_b)))
            if d0 <= da <= d1 and d0 <= db <= d1:
                lines.append(Line(np.array([fa.u1, fb.u0]), np.array([da, db]), color=LINK_COLOR, width=0.9, dash="dot",
                                  meta={"name": "связь", "text": f"связь: {wa} MD {md_a:.1f} ↔ {wb} MD {md_b:.1f}"}))
                shown.append((wa, wb, md_a, md_b))
    return Panel(wells=p_wells, tracks=p_tracks, lines=lines, areas=areas, texts=texts, boxes=boxes, d0=d0, d1=d1,
                 scale=scale, width=u, headers=headers, footers=footers, warnings=warnings, tick_labels=tick_labels,
                 links=shown, notes=[LITHO_LEGEND] if any(t.role == LITHO_ROLE for t in p_tracks) else [])


__all__ = ["DEFAULT_GAP", "DEFAULT_TRACKS", "DEPTH_W", "LITHO_COLORS", "LITHO_LEGEND", "LITHO_ROLE", "LITHO_TRACK", "SCALES",
           "Area",
           "Box", "DepthMap", "DepthScale", "Line", "Panel", "Text", "TrackFrame", "TrackSpec", "TRAJ_W",
           "build_panel", "default_tracks", "fit_limits", "nice_step", "track_ticks"]
