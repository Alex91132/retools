# -*- coding: utf-8 -*-
"""Автосопоставление двух скважин по кривой: постоянный сдвиг, деформация (DTW) и перенос кровлей.

Кривые обеих скважин пересчитываются на общую сетку по TVD (или MD), сглаживаются и
стандартизируются. Сначала ищется постоянный сдвиг — максимум корреляции в пределах
±max_shift среди сдвигов, где записи пересекаются хотя бы на треть более короткой кривой;
затем алгоритм DTW (dynamic time warping) в ограниченной полосе уточняет соответствие
локально. Результат — функция «глубина в одной скважине → глубина в другой», по которой
кровли переносятся из скважины с отбивками в скважину без них.

Это черновик для геолога, а не готовая корреляция: на нескольких километрах между
скважинами разрез может меняться по фациям, и алгоритм находит лишь наилучшее из возможных
соответствий; DTW способен «натянуть» и непохожие кривые до r ≈ 0,7–0,8. Поэтому каждый
результат идёт с оценкой — коэффициент корреляции до сопоставления, после сдвига и после
деформации, качество у каждой перенесённой кровли, замечания (сдвиг на границе предела,
слабое сходство, деформация больше половины полосы, короткое пересечение записей) —
а перенесённые кровли попадают в отдельный вариант схемы с источником «авто».

Соглашение о сдвиге: target(d + shift) ≈ source(d). Положительный сдвиг значит, что
в целевой скважине эта часть разреза залегает глубже: кровля на глубине d в источнике
соответствует глубине d + shift в целевой.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .tops import Scheme, Top
from .well import ROLES, ROLE_TITLE, Well

MAX_POINTS = 6000                               # точек сетки не больше — иначе шаг укрупняется
MIN_POINTS = 30                                  # меньше общих точек — корреляция не считается
MIN_SHARE = 1 / 3                                # пересечение меньше трети короткой кривой — сдвигу не верим
WEAK_CORR = 0.75                                  # ниже после деформации — результат с замечанием


@dataclass(frozen=True)
class Transfer:
    """Кровля источника, перенесённая в целевую скважину, с оценкой — или строка о том, почему она не перенесена."""
    marker: str                                 # название пласта
    top: Top | None                             # в целевой скважине, источник «авто»; None — не перенесена
    source_md: float                            # MD кровли в скважине-источнике
    source_depth: float                         # глубина сопоставления (TVD или MD) в источнике
    target_depth: float                         # та же точка разреза в целевой скважине
    quality: float                              # корреляция кривых в окне у кровли; NaN — мало точек
    note: str = ""


@dataclass
class Match:
    source: str
    target: str
    role: str                                   # роль кривой, по которой сопоставляли
    mnemonic: tuple[str, str]                   # мнемоники кривых (источник, цель)
    domain: str                                 # "tvd" | "md"
    step: float
    lo: float                                   # сопоставленный интервал — глубина шкалы в источнике
    hi: float
    shift: float                                # постоянный сдвиг, м
    corr_before: float                          # корреляция без сдвига
    corr_shift: float                           # после постоянного сдвига
    corr_warp: float                            # после деформации
    cost: float                                 # средняя цена пути на пару точек (стандартизованные кривые)
    warp: float                                 # наибольшее отклонение деформации от постоянного сдвига, м
    band: float                                 # насколько деформации разрешено отойти от сдвига, м
    path: np.ndarray = field(repr=False)        # путь DTW, (K, 2): индексы (источник, цель) на сетке интервала
    depth: np.ndarray = field(repr=False)       # глубины источника на сетке интервала
    x: np.ndarray = field(repr=False)           # стандартизованная кривая источника на сетке интервала
    y: np.ndarray = field(repr=False)           # кривая цели, сдвинутая к источнику: y(d) = target(d + shift)
    x_raw: np.ndarray = field(default=None, repr=False)     # те же кривые в своих единицах — источник на сетке интервала
    y_raw: np.ndarray = field(default=None, repr=False)     # … цель после сдвига (в глубинах источника)
    y_before: np.ndarray = field(default=None, repr=False)  # … цель без сдвига (на общей шкале)
    notes: list[str] = field(default_factory=list)          # замечания о качестве результата — показывать обязательно
    _grid: np.ndarray = field(default=None, repr=False, init=False)   # узлы деформации: глубины источника
    _map: np.ndarray = field(default=None, repr=False, init=False)    # … и соответствующие глубины цели

    def __post_init__(self):
        ii, jj = self.path[:, 0], self.path[:, 1]
        uniq, inv = np.unique(ii, return_inverse=True)
        self._grid = self.depth[uniq]
        self._map = np.bincount(inv, weights=self.depth[jj] + self.shift) / np.bincount(inv)

    @property
    def depth_title(self) -> str:
        return "TVD" if self.domain == "tvd" else "MD"

    def map_depth(self, d) -> np.ndarray:
        """Глубина шкалы в целевой скважине по глубине в источнике (число или массив).

        Вне сопоставленного интервала — линейным продолжением краёв деформации.
        """
        d = np.atleast_1d(np.asarray(d, dtype=float))
        out = np.interp(d, self._grid, self._map)
        lo, hi = d < self._grid[0], d > self._grid[-1]
        out[lo] = self._map[0] + (d[lo] - self._grid[0])
        out[hi] = self._map[-1] + (d[hi] - self._grid[-1])
        return out

    def warped(self, values: np.ndarray | None = None) -> np.ndarray:
        """Кривая цели после деформации — в глубинах источника (NaN, где у цели нет записи):
        стандартизованная (по умолчанию) или values в тех же точках, что y."""
        values = self.y if values is None else values
        ii, jj = self.path[:, 0], self.path[:, 1]
        ok = np.isfinite(values[jj])
        count = np.bincount(ii[ok], minlength=len(self.depth))
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.bincount(ii[ok], weights=values[jj[ok]], minlength=len(self.depth)) / count

    def links(self, every: float = 5.0) -> list[tuple[float, float]]:
        """Пары (глубина в источнике, глубина в цели) через every метров — линии связи на схеме."""
        n = max(int(math.floor((self.hi - self.lo) / every)), 0) + 1
        d = self.lo + every * np.arange(n)
        return [(float(a), float(b)) for a, b in zip(d, self.map_depth(d))]

    def local_quality(self, d: float, window: float = 10.0, min_points: int = 10) -> float:
        """Корреляция кривых вдоль пути DTW в окне ±window/2 м вокруг глубины d (в источнике)."""
        ii, jj = self.path[:, 0], self.path[:, 1]
        near = np.abs(self.depth[ii] - d) <= window / 2
        ok = near & np.isfinite(self.x[ii]) & np.isfinite(self.y[jj])
        return _corr(self.x[ii[ok]], self.y[jj[ok]], min_points)


# --- подготовка кривых -----------------------------------------------------------------------


def _domain_depth(well: Well, domain: str) -> np.ndarray:
    return np.asarray(well.depth if domain == "md" else well.tvd(well.depth), dtype=float)


def _on_grid(depth: np.ndarray, d: np.ndarray, v: np.ndarray, grid: np.ndarray, tol: float) -> np.ndarray:
    """Кривая в точках сетки по глубине шкалы d; дальше tol от ближайшей записи — NaN."""
    ok = np.isfinite(v) & np.isfinite(d)
    out = np.full(len(grid), np.nan)
    if ok.sum() < 2:
        return out
    order = np.lexsort((depth[ok], d[ok]))       # по глубине шкалы, при равной — по MD
    dd, vv = d[ok][order], v[ok][order]
    keep = np.concatenate([[True], np.diff(dd) > 1e-9])   # строго возрастающая ось
    dd, vv = dd[keep], vv[keep]
    if len(dd) < 2:
        return out
    out[:] = np.interp(grid, dd, vv, left=np.nan, right=np.nan)
    k = np.clip(np.searchsorted(dd, grid), 1, len(dd) - 1)
    gap = np.minimum(np.abs(grid - dd[k - 1]), np.abs(dd[k] - grid))
    out[gap > tol] = np.nan                      # внутри разрыва записи
    return out


def _smooth(x: np.ndarray, width: int) -> np.ndarray:
    """Скользящее среднее по width точкам, пропуская пустые; где в окне меньше трети — NaN."""
    if width <= 1:
        return x
    ok = np.isfinite(x)
    w = np.ones(width)
    num = np.convolve(np.where(ok, x, 0.0), w, mode="same")
    den = np.convolve(ok.astype(float), w, mode="same")
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den >= max(3, width // 3), num / den, np.nan)


def _standardize(x: np.ndarray) -> np.ndarray:
    ok = np.isfinite(x)
    if ok.sum() < 2:
        return np.full_like(x, np.nan)
    sd = float(np.std(x[ok]))
    return (x - float(np.mean(x[ok]))) / (sd if sd > 0 else 1.0)


def _corr(x: np.ndarray, y: np.ndarray, min_points: int = MIN_POINTS) -> float:
    """Коэффициент корреляции Пирсона по общим точкам; NaN, если их меньше min_points."""
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < min_points:
        return math.nan
    xs, ys = x[ok] - x[ok].mean(), y[ok] - y[ok].mean()
    den = math.sqrt(float(xs @ xs) * float(ys @ ys))
    return float(xs @ ys) / den if den > 0 else math.nan


def _best_shift(a: np.ndarray, b: np.ndarray, step: float, max_shift: float) -> tuple[int, float, float]:
    """Целочисленный сдвиг k (в шагах сетки): a(d) ≈ b(d + k·step) — максимум корреляции.

    Сдвиг ищется среди тех, где записи пересекаются хотя бы на треть более короткой кривой
    (MIN_SHARE): на коротком пересечении корреляция ненадёжна — на 16 м общего интервала шум
    даёт и 0,6, и такой сдвиг обошёл бы настоящий, если сравнивать одну корреляцию. Если сдвигов
    с длинным пересечением нет (предел поиска мал) — берётся самый длинный из имеющихся.
    Возвращает (k, корреляция, доля пересечения от более короткой кривой).
    """
    n = len(a)
    limit = min(int(round(max_shift / step)), n - 1)      # при большем сдвиге общих точек не осталось бы
    shorter = min(int(np.isfinite(a).sum()), int(np.isfinite(b).sum()))
    seen = []
    for k in range(-limit, limit + 1):
        if k >= 0:
            x, y = (a[:n - k] if k else a), b[k:]
        else:
            x, y = a[-k:], b[:n + k]
        ok = np.isfinite(x) & np.isfinite(y)
        common = int(ok.sum())
        if common >= MIN_POINTS:
            r = _corr(x[ok], y[ok], 0)
            if math.isfinite(r):
                seen.append((k, r, common / shorter))
    good = [c for c in seen if c[2] >= MIN_SHARE]
    if not good:
        return max(seen, key=lambda c: (c[2], c[1])) if seen else (0, math.nan, 0.0)
    return max(good, key=lambda c: c[1])                 # при равенстве — первый, с меньшим сдвигом


# --- DTW -------------------------------------------------------------------------------------


def dtw(x: np.ndarray, y: np.ndarray, band: int, penalty: float = 1.0) -> tuple[np.ndarray, float]:
    """Путь DTW двух рядов одинаковой длины; цена — квадрат разности, |i − j| ≤ band.

    Пары с пустым значением в одном из рядов получают среднюю цену: путь проходит их
    наискосок, ничего не выигрывая. К цене пары прибавляется penalty·|i − j|/band — плата за
    отход от постоянного сдвига: там, где кривые неинформативны (однородный интервал), путь
    остаётся на диагонали, а деформируется только там, где этого требуют данные.
    Возвращает путь (K, 2) индексов от (0, 0) до (n−1, n−1) и среднюю цену на пару с двумя
    значениями (без платы за отход).
    """
    n = len(x)
    if len(y) != n:
        raise ValueError("ряды DTW должны быть одной длины")
    if n < 2:
        return np.zeros((1, 2), dtype=int), 0.0
    band = min(max(int(band), 0), n - 1)
    width = 2 * band + 1
    valid = np.isfinite(x) & np.isfinite(y)
    neutral = float(np.mean((x[valid] - y[valid]) ** 2)) if valid.any() else 0.0
    inf = math.inf
    cost = np.full((n, width), inf)               # cost[i, c] — строка i, столбец j = i − band + c
    for i in range(n):
        c0 = max(0, band - i)                     # столбцы с j < 0 не существуют
        m = min(width - c0, n - (i - band + c0))  # и с j ≥ n
        diff = x[i] - y[i - band + c0:i - band + c0 + m]
        c = np.where(np.isfinite(diff), diff * diff, neutral)
        if band:
            c = c + penalty * np.abs(np.arange(c0, c0 + m) - band) / band
        if i == 0:
            cost[0, c0:c0 + m] = np.cumsum(c)
            continue
        prev = cost[i - 1]
        right = np.full(m, inf)                   # D[i−1, j]: в предыдущей строке та же глубина на столбец правее
        r = min(m, width - c0 - 1)
        right[:r] = prev[c0 + 1:c0 + 1 + r]
        base = np.minimum(prev[c0:c0 + m], right)   # D[i−1, j−1] и D[i−1, j]
        # cur[c] = цена[c] + min(base[c], cur[c−1]) = минимум по k ≤ c из base[k] + сумма цены от k+1 до c
        g = np.concatenate([[0.0], np.cumsum(c)])
        cost[i, c0:c0 + m] = g[1:] + np.minimum.accumulate(base - g[:-1])
    path = [(n - 1, n - 1)]
    while path[-1] != (0, 0):
        i, j = path[-1]
        cand = [(i - 1, j - 1), (i - 1, j), (i, j - 1)]
        cand = [(a, b) for a, b in cand if a >= 0 and b >= 0 and abs(a - b) <= band]
        path.append(min(cand, key=lambda p: cost[p[0], p[1] - (p[0] - band)]))
    path = np.array(path[::-1], dtype=int)
    both = np.isfinite(x[path[:, 0]]) & np.isfinite(y[path[:, 1]])
    return path, float(np.mean((x[path[both, 0]] - y[path[both, 1]]) ** 2)) if both.any() else math.nan


# --- сопоставление ---------------------------------------------------------------------------


def _curve_of(well: Well, role: str) -> str:
    """Мнемоника кривой по роли («gr») или сама мнемоника, если она есть в скважине."""
    m = well.roles.get(role)
    if m in well.curves:
        return m
    if role in well.curves:
        return role
    what = f"кривой с ролью «{ROLE_TITLE.get(role, role)}»" if role in ROLE_TITLE else f"кривой «{role}»"
    raise ValueError(f"в скважине «{well.name}» нет {what}")


def match_wells(source: Well, target: Well, role: str = "gr", domain: str = "tvd", max_shift: float = 50.0,
                band: float = 10.0, smooth: float = 1.0, step: float | None = None, penalty: float = 1.0) -> Match:
    """Сопоставить скважины по кривой role — общая для обеих роль или мнемоника.

    domain — "tvd" (по вертикали) или "md" (по стволу); max_shift — предел постоянного
    сдвига, м; band — насколько деформация может отойти от постоянного сдвига, м;
    smooth — окно сглаживания, м; penalty — плата за отход от сдвига (0 — обычный DTW).
    Отбивки не нужны: сопоставляются кривые.
    """
    if domain not in ("tvd", "md"):
        raise ValueError(f"неизвестная шкала сопоставления: {domain!r} (нужно tvd или md)")
    if source.name == target.name:
        raise ValueError("скважины источника и цели должны быть разными")
    wells, mnem = (source, target), (_curve_of(source, role), _curve_of(target, role))
    steps, ends = [], []
    for well, m in zip(wells, mnem):
        ok = np.isfinite(well.curves[m])
        if ok.sum() < 2:
            raise ValueError(f"в скважине «{well.name}» кривая «{m}» без значений")
        dd = well.depth[ok]
        steps.append(float(np.median(np.diff(dd))) if len(dd) > 1 else 0.2)
        ends.append((float(_domain_depth(well, domain)[ok].min()), float(_domain_depth(well, domain)[ok].max())))
    step = float(step) if step else min(max(max(steps), 0.1), 0.5)
    d0, d1 = min(e[0] for e in ends), max(e[1] for e in ends)
    step = max(step, (d1 - d0) / MAX_POINTS)
    grid = np.arange(d0, d1 + step / 2, step)
    curves, raw = [], []
    for well, m in zip(wells, mnem):
        v = _on_grid(well.depth, _domain_depth(well, domain), well.curves[m], grid, 3.0 * max(steps))
        raw.append(v)
        curves.append(_standardize(_smooth(v, max(int(round(smooth / step)), 1))))
    a, b = curves
    corr_before = _corr(a, b)
    k, corr_shift, share = _best_shift(a, b, step, max_shift)
    if not math.isfinite(corr_shift):
        raise ValueError("общих точек у кривых слишком мало для сопоставления — увеличьте предел сдвига")

    # DTW на пересечении записанных интервалов после сдвига: y(d) = target(d + shift)
    ia, ib = np.flatnonzero(np.isfinite(a)), np.flatnonzero(np.isfinite(b))
    lo, hi = max(ia[0], ib[0] - k), min(ia[-1], ib[-1] - k)
    x = a[lo:hi + 1]
    y = b[np.arange(lo, hi + 1) + k]
    depth = grid[lo:hi + 1]
    path, cost = dtw(x, y, int(round(band / step)), penalty)
    ii = path[:, 0]
    jj = path[:, 1]
    corr_warp = _corr(x[ii], y[jj])
    shift = float(k * step)
    warp = float(np.max(np.abs(depth[jj] - depth[ii])))            # насколько деформация уходит от постоянного сдвига
    notes = []
    if abs(shift) >= max_shift - 1.5 * step:
        notes.append(f"сдвиг найден на границе предела поиска ({max_shift:g} м): возможно, настоящий сдвиг ещё больше — "
                     "увеличьте предел и повторите")
    if corr_warp < WEAK_CORR:
        notes.append(f"после сопоставления кривые похожи слабо (r = {corr_warp:.2f}): разрез мог измениться по фациям "
                     "или кривая для сопоставления не подходит — перенесённые кровли особенно внимательно проверять")
    if band and warp >= 0.5 * band:
        notes.append(f"деформация отходит от сдвига на {warp:.1f} м — больше половины полосы ({band:g} м): "
                     "алгоритм мог подогнать непохожие участки, проверьте соответствие по кривым")
    if share < 0.5:                                # какая часть более короткой кривой вошла в сопоставление
        notes.append(f"записи каротажа пересекаются лишь на {(hi - lo + 1) * step:.0f} м из "
                     f"{min(len(ia), len(ib)) * step:.0f} м более короткой кривой: соответствие проверено только "
                     "внутри интервала сопоставления — кровли вне него особенно тщательно проверяйте")
    return Match(source=source.name, target=target.name, role=role, mnemonic=mnem, domain=domain, step=step,
                 lo=float(depth[0]), hi=float(depth[-1]), shift=shift, corr_before=corr_before,
                 corr_shift=corr_shift, corr_warp=corr_warp, cost=cost, warp=warp, band=float(band), path=path,
                 depth=depth, x=x, y=y,
                 x_raw=raw[0][lo:hi + 1], y_raw=raw[1][np.arange(lo, hi + 1) + k], y_before=raw[1][lo:hi + 1],
                 notes=notes)


def _md_at_depth(well: Well, d: float, domain: str) -> float:
    """MD в скважине по глубине шкалы: первое пересечение уровня в записанном интервале каротажа."""
    if domain == "md" or well.traj is None:
        return float(d)
    a, b = well.logged
    hits = [float(m) for m in well.traj.md_at_tvd(float(d))]
    inside = [m for m in hits if a <= m <= b]
    return inside[0] if inside else (min(hits, key=lambda m: min(abs(m - a), abs(m - b))) if hits else float(d))


OUTSIDE = "вне сопоставленного интервала — продолжением деформации"
UNLOGGED = "вне записи каротажа целевой скважины — не перенесена"


def transfer_tops(match: Match, source: Well, target: Well, scheme: Scheme, markers: list[str] | None = None,
                  window: float = 10.0) -> list[Transfer]:
    """Кровли скважины-источника — в целевую скважину (черновик с источником «авто»).

    Кровля вне сопоставленного интервала переносится продолжением краёв деформации — но только
    если в целевой скважине на этом месте записан каротаж; иначе она остаётся строкой таблицы
    с пометкой «не перенесена» (top = None), чтобы было видно, что её не забыли.
    """
    if source.name != match.source or target.name != match.target:
        raise ValueError("скважины не те, по которым построено сопоставление")
    out = []
    a_t, b_t = target.logged
    for t in scheme.tops:
        if t.well != source.name or (markers and t.marker not in markers):
            continue
        d = float(t.md) if match.domain == "md" else float(source.tvd(np.array([t.md]))[0])
        d_t = float(match.map_depth(d)[0])
        md_t = round(_md_at_depth(target, d_t, match.domain), 1)
        quality = match.local_quality(d, window)
        if match.lo <= d <= match.hi:
            note = "" if math.isfinite(quality) else "у кровли мало общих точек кривых"
        elif a_t <= md_t <= b_t:
            note = OUTSIDE
        else:
            note = UNLOGGED
        out.append(Transfer(t.marker, None if note == UNLOGGED else Top(target.name, t.marker, md_t, "авто"),
                            float(t.md), d, d_t, quality, note))
    order = {m: i for i, m in enumerate(scheme.markers or [])}
    return sorted(out, key=lambda tr: (order.get(tr.marker, len(order)), tr.source_depth))


def transferred_scheme(transfers: list[Transfer], markers: list[str] | None = None, name: str = "авто") -> Scheme:
    """Вариант схемы из перенесённых кровель (неперенесённые строки не входят); порядок пластов —
    заданный или как в перенесённых кровлях."""
    tops = [t.top for t in transfers if t.top is not None]
    return Scheme(name=name, markers=list(markers) if markers else list(dict.fromkeys(top.marker for top in tops)), tops=tops)


@dataclass
class Matching:
    """Сопоставление двух скважин и кровли источника, перенесённые по нему, — всё, что показывают и выгружают."""
    match: Match
    transfers: list[Transfer]                   # по строке на каждую кровлю источника, в том числе неперенесённую

    @property
    def moved(self) -> list[Transfer]:
        """Перенесённые кровли — без тех, что остались строками «не перенесена»."""
        return [t for t in self.transfers if t.top is not None]

    def summary(self) -> dict:
        m = self.match
        return {"Скважина-источник": m.source, "Скважина-цель": m.target,
                "Кривая": f"{ROLE_TITLE.get(m.role, m.role)} ({m.mnemonic[0]} / {m.mnemonic[1]})",
                "Шкала": m.depth_title, "Сдвиг, м": round(m.shift, 1),
                "Корреляция до": m.corr_before, "После сдвига": m.corr_shift, "После деформации": m.corr_warp,
                "Деформация, м": round(m.warp, 1), "Интервал сопоставления, м": f"{m.lo:.1f}–{m.hi:.1f}"}

    def table(self) -> list[dict]:
        m = self.match
        return [{"Пласт": t.marker, "MD в источнике, м": t.source_md, f"{m.depth_title} источника, м": t.source_depth,
                 f"{m.depth_title} цели, м": t.target_depth, "MD в цели, м": None if t.top is None else t.top.md,
                 "Качество (r)": t.quality, "Примечание": t.note} for t in self.transfers]

    def md_links(self, source: Well, target: Well, every: float = 5.0) -> list[tuple[float, float]]:
        """Пары (MD в источнике, MD в цели) через every метров — линии связи на схеме в любой шкале глубины."""
        return [(_md_at_depth(source, a, self.match.domain), _md_at_depth(target, b, self.match.domain))
                for a, b in self.match.links(every)]

    @property
    def uid(self) -> str:
        """Идентификатор сопоставления — скважины, кривая и шкала (без параметров)."""
        m = self.match
        return f"{m.source}→{m.target}:{m.role}:{m.domain}"

    @property
    def title(self) -> str:
        """Строка для списка результатов: «А → Б · ГК · по TVD»."""
        m = self.match
        return f"{m.source} → {m.target} · {ROLE_TITLE.get(m.role, m.role)} · по {m.depth_title}"


def run_matching(source: Well, target: Well, scheme: Scheme, role: str = "gr", domain: str = "tvd",
                 markers: list[str] | None = None, max_shift: float = 50.0, band: float = 10.0, window: float = 10.0,
                 smooth: float = 1.0, penalty: float = 1.0) -> Matching:
    """Сопоставить скважины и перенести кровли источника (или только пласты markers) в целевую."""
    match = match_wells(source, target, role, domain, max_shift, band, smooth, penalty=penalty)
    return Matching(match, transfer_tops(match, source, target, scheme, markers, window))


def common_curves(source: Well, target: Well) -> list[tuple[str, str]]:
    """[(ключ, название)] кривых, по которым скважины можно сопоставить: общие роли, затем общие мнемоники.

    ключ — роль («gr») или мнемоника: то, что принимают match_wells и run_matching в role.
    """
    out = []
    for role in ROLES:
        a, b = source.roles.get(role), target.roles.get(role)
        if a in source.curves and b in target.curves:
            out.append((role, f"{ROLE_TITLE[role]} ({a} / {b})"))
    taken = {source.roles.get(r) for r, _ in out}
    for m in dict.fromkeys(list(source.curves) + list(target.curves)):
        if m in source.curves and m in target.curves and m not in taken:
            out.append((m, source.label(m)))
    return out


def corr_text(value: float) -> str:
    """Корреляция тремя знаками; «—», если она не определена (без сдвига интервалы записи могут не пересекаться)."""
    return f"{value:.3f}" if math.isfinite(value) else "—"


def match_report(matching: Matching) -> list[str]:
    """Сопоставление текстом — для командной строки: оценка и перенесённые кровли."""
    m = matching.match
    t = m.depth_title
    shift = (f"  постоянный сдвиг: {abs(m.shift):.1f} м "
             f"({'глубже' if m.shift > 0 else 'выше'} в целевой скважине)" if abs(m.shift) > 0.05 else "  постоянный сдвиг: нет")
    before = corr_text(m.corr_before) + ("" if math.isfinite(m.corr_before) else " (на общих глубинах точек слишком мало)")
    lines = [f"Сопоставление: {m.source} → {m.target} по кривой {matching.summary()['Кривая']}, по {t}", shift,
             f"  корреляция: без сдвига {before}, после сдвига {m.corr_shift:.3f}, "
             f"после деформации {m.corr_warp:.3f}",
             f"  деформация от сдвига: до {m.warp:.1f} м; интервал сопоставления {t} {m.lo:.1f}–{m.hi:.1f} м "
             f"({len(m.depth)} точек, шаг {m.step:.2f} м)"]
    head = f"  {'Пласт':<24} {'MD ист.':>9} " + (f"{t + ' ист.':>9} {t + ' цели':>9} " if t != "MD" else "") + \
        f"{'MD цели':>9} {'r':>6}  Примечание"
    scale = (lambda x: f"{x.source_depth:>9.1f} {x.target_depth:>9.1f} ") if t != "MD" else (lambda x: "")
    if matching.transfers:
        lines.append("Перенесённые кровли (черновик, источник «авто»):")
        lines.append(head)
        for x in matching.transfers:
            r = "     —" if not math.isfinite(x.quality) else f"{x.quality:6.3f}"
            md = "        —" if x.top is None else f"{x.top.md:>9.1f}"
            lines.append(f"  {x.marker:<24} {x.source_md:>9.1f} {scale(x)}{md} {r}  {x.note}")
    else:
        lines.append("В скважине-источнике нет отбивок — переносить нечего.")
    lines += [f"Замечание: {note}" for note in m.notes]
    return lines


__all__ = ["Match", "Matching", "Transfer", "common_curves", "corr_text", "dtw", "match_report", "match_wells",
           "run_matching", "transfer_tops", "transferred_scheme"]
