# -*- coding: utf-8 -*-
"""Схемы для справочника методов ГИС (страница «Методы ГИС»): по две панели на метод —
принцип измерения (скважина, прибор, среда) и чтение кривой (синтетический разрез с правилом
отбивки). Рисует src/retools/data/theory/{роль}.svg; текст — кривыми, поэтому выглядит
одинаково на любой машине.

    python docs/theory/make_figures.py            # все схемы
    python docs/theory/make_figures.py --png ПАПКА # и ещё копии PNG для просмотра

Все разрезы синтетические: три слоя (глина, коллектор, глина), для плотностного и акустического
методов — плотный прослой внутри коллектора.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Arc, Circle, FancyArrowPatch, Polygon, Rectangle  # noqa: E402

plt.rcParams["svg.fonttype"] = "path"
plt.rcParams["font.family"] = "DejaVu Sans"

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "src" / "retools" / "data" / "theory"

C = dict(mud="#d6e6f5", bore_edge="#6f93b3", tool="#4a4f55", tool_light="#8c949c", shale="#b9bdc3",
         sand="#f2dc9b", tight="#d9d2c0", water="#5b9bd5", curve="#1f4e9c", pick="#b33a1f", text="#222222",
         ray="#c0392b", neutron="#8e44ad", gamma="#e07b00", elastic="#2e9d4f", equip="#7f8c8d")

# разрез для правой панели: (кровля, подошва, тип слоя)
LAYERS = ((0, 28, "shale"), (28, 62, "sand"), (62, 100, "shale"))
TIGHT = (45, 48)                       # плотный прослой внутри коллектора
TOP = 28                               # отбиваемая кровля

SPECS = {
    "gr": dict(title="Гамма-каротаж (ГК), API", limits=(0, 150), log=False, v=dict(shale=120, sand=55, tight=25),
               pick="кровля коллектора — начало спада или полупик"),
    "res": dict(title="Удельное сопротивление, Ом·м (лог. шкала)", limits=(0.2, 2000), log=True,
                v=dict(shale=4, sand=60, tight=900), pick="кровля — начало роста сопротивления"),
    "nphi": dict(title="Нейтронный каротаж, д.е.", limits=(0.45, -0.15), log=False,
                 v=dict(shale=0.36, sand=0.22, tight=0.04), pick="кровля — начало спада НК"),
    "rhob": dict(title="Объёмная плотность, г/см³", limits=(1.95, 2.95), log=False,
                 v=dict(shale=2.45, sand=2.33, tight=2.71), pick="кровля — начало уменьшения плотности"),
    "dt": dict(title="Интервальное время, мкс/м", limits=(600, 100), log=False,
               v=dict(shale=320, sand=270, tight=156), pick="плотный прослой — резкий уход влево"),
    "sp": dict(title="Собственный потенциал, мВ", limits=(20, -120), log=False,
               v=dict(shale=0, sand=-80, tight=-10), pick="кровля — точка максимальной крутизны"),
    "cali": dict(title="Диаметр скважины, мм", limits=(100, 400), log=False,
                 v=dict(shale=300, sand=212, tight=216), pick="коллектор — сужение (глинистая корка)"),
}


# --- общая сцена: скважина, прибор, породы ------------------------------------------------


def scene(ax, cave=False, mudcake=False):
    """Три слоя пород, скважина с раствором и прибор; возвращает координаты прибора."""
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.axis("off")
    y_top, y_bot = 6.6, 3.2                   # кровля и подошва коллектора
    ax.add_patch(Rectangle((0, 0), 10, y_bot, fc=C["shale"], ec="none"))
    ax.add_patch(Rectangle((0, y_bot), 10, y_top - y_bot, fc=C["sand"], ec="none"))
    ax.add_patch(Rectangle((0, y_top), 10, 10 - y_top, fc=C["shale"], ec="none"))
    for y in (y_bot, y_top):
        ax.plot([0, 10], [y, y], color="#8a8f98", lw=0.8)
    # скважина: в глинах — каверны (шире), в коллекторе — корка (уже)
    xl, xr = 4.3, 5.7
    if cave:
        wall = [(xl, 0), (xl - 0.55, 0.6), (xl - 0.55, y_bot - 0.2), (xl + (0.08 if mudcake else 0), y_bot),
                (xl + (0.08 if mudcake else 0), y_top), (xl - 0.55, y_top + 0.2), (xl - 0.55, 9.4), (xl, 10)]
        wall_r = [(10 - x, y) for x, y in wall]
        poly = wall + wall_r[::-1]
    else:
        poly = [(xl, 0), (xl, 10), (xr, 10), (xr, 0)]
    ax.add_patch(Polygon(poly, closed=True, fc=C["mud"], ec=C["bore_edge"], lw=1.0))
    return dict(xl=xl, xr=xr, xc=5.0, y_top=y_top, y_bot=y_bot)


def tool(ax, x0=4.55, x1=5.45, y0=1.2, y1=9.0, color=None):
    ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc=color or C["tool"], ec="none", zorder=5))
    ax.plot([5.0, 5.0], [y1, 10], color=C["tool_light"], lw=1.2, zorder=4)      # кабель
    return dict(x0=x0, x1=x1, y0=y0, y1=y1)


def label(ax, text, xy, xytext, color=None, ha="left"):
    ax.annotate(text, xy=xy, xytext=xytext, fontsize=9.5, color=color or C["text"], ha=ha, va="center",
                arrowprops=dict(arrowstyle="-", color="#777777", lw=0.8), zorder=8)


# --- принцип измерения: по методу ----------------------------------------------------------


def draw_gr(ax):
    s = scene(ax)
    t = tool(ax)
    ax.add_patch(Rectangle((t["x0"], 7.2), t["x1"] - t["x0"], 1.5, fc="#ffe08a", ec="none", zorder=6))
    label(ax, "детектор (сцинтиллятор)", (5.0, 7.9), (6.2, 9.3))
    rng = np.random.default_rng(1)
    for band, n in (((7.0, 9.6), 26), ((3.4, 6.4), 6), ((0.4, 3.0), 22)):      # глины «светятся» сильнее
        for _ in range(n):
            y = rng.uniform(*band)
            x = rng.choice([rng.uniform(0.3, 4.0), rng.uniform(6.0, 9.7)])
            ax.add_patch(FancyArrowPatch((x, y), (t["x0"] if x < 5 else t["x1"], 7.9 + rng.uniform(-0.6, 0.6)),
                                         arrowstyle="-|>", mutation_scale=8, color=C["gamma"], lw=0.8, alpha=0.8,
                                         zorder=6))
    ax.text(0.3, 9.75, "глина: много K, U, Th", fontsize=8.5, color=C["text"], va="center")
    ax.text(0.3, 5.0, "коллектор: мало", fontsize=8.5, color=C["text"], va="center")
    ax.text(0.3, 2.9, "глина", fontsize=8.5, color=C["text"], va="center")


def draw_res(ax):
    scene(ax)
    t = tool(ax)
    for y in (3.9, 4.9, 5.9):
        ax.add_patch(Circle((t["x0"] - 0.08, y), 0.11, fc="#ffe08a", ec="#333333", lw=0.6, zorder=7))
        ax.add_patch(Circle((t["x1"] + 0.08, y), 0.11, fc="#ffe08a", ec="#333333", lw=0.6, zorder=7))
    for side in (-1, 1):
        for r in (1.3, 2.2, 3.1):
            arc = Arc((5.0, 4.9), 2 * r, 2 * r * 1.1, theta1=(200 if side < 0 else 340), theta2=(160 if side < 0 else 20),
                      color=C["ray"], lw=0.9, ls="--")
            ax.add_patch(arc)
    label(ax, "электроды: ток в породе", (4.4, 5.9), (0.3, 8.6))
    ax.text(0.3, 1.4, "ток идёт по пластовой воде в порах;\nнефть и газ не проводят", fontsize=8.5, va="center")
    ax.text(6.3, 8.6, "глина: низкое ρ", fontsize=8.5, va="center")
    ax.text(6.3, 5.0, "нефтенасыщенный песок:\nвысокое ρ", fontsize=8.5, va="center")


def draw_nphi(ax):
    scene(ax)
    t = tool(ax)
    ax.add_patch(Circle((5.0, 1.6), 0.2, fc=C["neutron"], ec="none", zorder=7))
    ax.add_patch(Rectangle((t["x0"], 6.4), t["x1"] - t["x0"], 0.7, fc="#ffe08a", ec="none", zorder=6))
    label(ax, "источник быстрых нейтронов", (5.0, 1.6), (6.2, 0.6))
    label(ax, "детектор тепловых нейтронов", (5.0, 6.75), (6.2, 8.4))
    rng = np.random.default_rng(2)
    for ang in np.linspace(20, 160, 9):
        x, y = 5.0 + 2.0 * np.cos(np.radians(ang)), 1.6 + 2.0 * np.sin(np.radians(ang))
        ax.add_patch(FancyArrowPatch((5.0, 1.6), (x, y), arrowstyle="-|>", mutation_scale=8, color=C["neutron"],
                                     lw=0.9, ls="--", zorder=6))
    for _ in range(40):                                           # ядра водорода в порах
        ax.add_patch(Circle((rng.choice([rng.uniform(0.5, 4.1), rng.uniform(5.9, 9.5)]), rng.uniform(0.4, 9.6)),
                            0.05, fc=C["water"], ec="none", zorder=6))
    for side in (-1, 1):
        ax.add_patch(FancyArrowPatch((5.0 + side * 1.6, 5.6), (5.0 + side * 0.5, 6.75), arrowstyle="-|>",
                                     mutation_scale=8, color=C["neutron"], lw=1.0, zorder=6))
    ax.text(0.3, 9.3, "водород в порах (●) замедляет нейтроны;\nчем больше водорода, тем меньше их доходит до детектора",
            fontsize=8.5, va="center")


def draw_rhob(ax):
    scene(ax)
    t = tool(ax)
    ax.add_patch(Rectangle((5.45, 1.2), 0.45, 6.0, fc=C["tool_light"], ec="none", zorder=5))      # прижимной башмак
    ax.add_patch(Circle((5.9, 2.0), 0.17, fc=C["gamma"], ec="none", zorder=7))
    ax.add_patch(Rectangle((5.75, 5.6), 0.3, 0.8, fc="#ffe08a", ec="none", zorder=7))
    ax.add_patch(Rectangle((5.72, 3.9), 0.36, 1.0, fc="#333333", ec="none", zorder=7))           # экран
    label(ax, "источник γ (Cs-137)", (5.9, 2.0), (7.0, 1.0))
    label(ax, "экран", (5.9, 4.4), (7.6, 3.0))
    label(ax, "детектор", (5.9, 6.0), (7.0, 7.4))
    rng = np.random.default_rng(3)
    for _ in range(12):
        y1 = rng.uniform(2.6, 5.2)
        ax.add_patch(FancyArrowPatch((5.95, 2.0), (rng.uniform(6.6, 8.6), y1), arrowstyle="-|>", mutation_scale=7,
                                     color=C["gamma"], lw=0.7, ls="--", zorder=6))
        ax.add_patch(FancyArrowPatch((rng.uniform(6.4, 8.2), y1), (6.05, 6.0), arrowstyle="-|>", mutation_scale=7,
                                     color=C["gamma"], lw=0.7, ls=":", zorder=6))
    ax.text(0.3, 9.3, "рассеяние на электронах (Комптон);\nсчёт тем ниже, чем плотнее порода", fontsize=8.5, va="center")
    ax.text(0.3, 4.9, "пористый песок — легче", fontsize=8.5, va="center")


def draw_dt(ax):
    scene(ax)
    t = tool(ax)
    ax.add_patch(Rectangle((4.62, 1.4), 0.76, 0.45, fc="#ffe08a", ec="none", zorder=7))      # излучатель
    for y in (5.3, 5.9):
        ax.add_patch(Rectangle((4.62, y), 0.76, 0.3, fc="#ffe08a", ec="none", zorder=7))  # приёмники
    label(ax, "излучатель", (5.0, 1.6), (6.2, 0.6))
    label(ax, "приёмники R1, R2", (5.0, 5.6), (6.2, 7.6))
    for side in (-1, 1):
        wall_x = 5.0 + side * 0.7
        ax.plot([5.0, wall_x], [1.6, 2.4], color=C["elastic"], lw=1.1, zorder=6)
        ax.plot([wall_x, wall_x], [2.4, 6.0], color=C["elastic"], lw=1.6, zorder=6)
        ax.plot([wall_x, 5.0 + side * 0.2], [5.3, 5.3], color=C["elastic"], lw=1.1, zorder=6)
        ax.plot([wall_x, 5.0 + side * 0.2], [5.9, 5.9], color=C["elastic"], lw=1.1, zorder=6)
        for r in (0.5, 0.9, 1.3):
            ax.add_patch(Arc((wall_x, 4.0), 2 * r, 2 * r, theta1=(90 if side > 0 else 270), theta2=(270 if side > 0 else 90),
                             color=C["elastic"], lw=0.7, alpha=0.7))
    ax.text(0.3, 9.3, "продольная волна идёт вдоль стенки;\nΔt = (t₂ − t₁)/L — свойства раствора исключаются",
            fontsize=8.5, va="center")
    ax.text(0.3, 4.9, "пористый песок — медленнее", fontsize=8.5, va="center")


def draw_sp(ax):
    scene(ax)
    t = tool(ax)
    ax.add_patch(Circle((4.45, 4.9), 0.13, fc="#ffe08a", ec="#333333", lw=0.6, zorder=7))
    label(ax, "электрод M (в скважине)", (4.45, 4.9), (0.3, 6.0))
    ax.add_patch(Rectangle((0, 9.75), 10, 0.25, fc="#dfe6c3", ec="none", zorder=1))
    ax.plot([5.0, 5.0], [9.0, 9.75], color=C["tool_light"], lw=1.2, zorder=4)
    ax.plot([5.0, 1.2], [9.85, 9.85], color=C["tool_light"], lw=1.0, zorder=4)
    ax.add_patch(Circle((1.2, 9.6), 0.12, fc="#ffe08a", ec="#333333", lw=0.6, zorder=7))
    ax.text(1.5, 9.4, "электрод N на поверхности", fontsize=8.5, va="center")
    for side in (-1, 1):
        ax.annotate("", xy=(5.0 + side * 2.2, 6.6), xytext=(5.0 + side * 2.2, 4.9),
                    arrowprops=dict(arrowstyle="<->", color=C["ray"], lw=1.0))
    ax.text(0.3, 1.4, "у кровли коллектора — диффузионный\nи мембранный потенциалы", fontsize=8.5, va="center")
    ax.text(6.3, 8.4, "линия глин", fontsize=8.5, va="center")
    ax.text(6.3, 4.9, "проницаемый пласт\nс солёной водой", fontsize=8.5, va="center")


def draw_cali(ax):
    s = scene(ax, cave=True, mudcake=True)
    t = tool(ax)
    for y in (2.0, 4.9, 7.8):                                   # рычаги: от прибора к стенке на своей высоте
        reach = 0.78 if y == 4.9 else 1.33
        for side in (-1, 1):
            ax.plot([5.0, 5.0 + side * reach], [y, y], color="#333333", lw=1.6, zorder=7)
            ax.add_patch(Circle((5.0 + side * reach, y), 0.09, fc="#333333", ec="none", zorder=7))
    for x in (4.3, 5.7):
        ax.plot([x, x], [0, 10], color="#b33a1f", lw=0.8, ls=":", zorder=8)
    label(ax, "рычаги прижаты к стенке", (5.0 + 1.33, 7.8), (6.4, 9.3))
    ax.text(0.3, 9.3, "каверна в глинах", fontsize=8.5, color="#b33a1f", va="center")
    ax.text(0.3, 4.2, "корка: диаметр\nменьше номинала", fontsize=8.5, color="#b33a1f", va="center")
    ax.text(6.7, 2.0, "пунктир — номинал долота", fontsize=8.5, va="center")


DRAW = dict(gr=draw_gr, res=draw_res, nphi=draw_nphi, rhob=draw_rhob, dt=draw_dt, sp=draw_sp, cali=draw_cali)


# --- правая панель: чтение кривой ----------------------------------------------------------


def layered(depth: np.ndarray, values: dict, tight: bool) -> np.ndarray:
    v = np.full_like(depth, np.nan, dtype=float)
    for a, b, kind in LAYERS:
        v[(depth >= a) & (depth < b)] = values[kind]
    if tight:
        v[(depth >= TIGHT[0]) & (depth < TIGHT[1])] = values["tight"]
    k = np.exp(-0.5 * (np.arange(-6, 7) / 1.6) ** 2)          # сглаживание переходов ≈ 1,5 м
    return np.convolve(v, k / k.sum(), mode="same")


def frac(v, limits, log):
    a, b = limits
    x = np.log10(np.where(v > 0, v, np.nan)) if log else v
    a, b = (np.log10(a), np.log10(b)) if log else (a, b)
    return np.clip((x - a) / (b - a), 0, 1)


def _fmt(v: float) -> str:
    """Число для подписи шкалы: без лишних нулей, с запятой и типографским минусом."""
    return f"{v:.10g}".replace("-", "−").replace(".", ",")


def ticks_for(limits, log):
    a, b = sorted(limits)
    if log:
        vals = [10.0 ** e for e in range(int(np.floor(np.log10(a))), int(np.ceil(np.log10(b))) + 1)]
        return [(v, _fmt(v)) for v in vals if a * 0.999 <= v <= b * 1.001]
    return [(v, _fmt(v)) for v in (a, (a + b) / 2, b)]


def reading(ax, role: str, spec: dict) -> None:
    tight = role in ("rhob", "dt")
    ax.set_xlim(0, 5)
    ax.set_ylim(100, 0)                                        # глубина вниз
    ax.axis("off")
    for a, b, kind in LAYERS:
        ax.add_patch(Rectangle((0.2, a), 0.8, b - a, fc=C[kind], ec="none"))
    if tight:
        ax.add_patch(Rectangle((0.2, TIGHT[0]), 0.8, TIGHT[1] - TIGHT[0], fc=C["tight"], ec="#8a8f98", lw=0.5))
    x0, x1 = 1.5, 4.4
    ax.add_patch(Rectangle((x0, 0), x1 - x0, 100, fc="white", ec="#8a8f98", lw=0.8))
    depth = np.arange(0, 100, 0.25)
    v = layered(depth, spec["v"], tight)
    x = x0 + frac(v, spec["limits"], spec["log"]) * (x1 - x0)
    ax.plot(x, depth, color=C["curve"], lw=1.4)
    ax.plot([0.2, x1], [TOP, TOP], color=C["pick"], lw=1.0, ls="--")
    ax.text(x1 - 0.05, TOP + 1.5, spec["pick"], fontsize=8.5, color=C["pick"], va="top", ha="right",
            bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none", alpha=0.85), zorder=8)
    for value, text in ticks_for(spec["limits"], spec["log"]):
        fx = x0 + frac(np.array([value]), spec["limits"], spec["log"])[0] * (x1 - x0)
        ax.text(fx, 102.5, text, fontsize=8, color="#555555", ha="center", va="top")
        ax.plot([fx, fx], [100, 101], color="#555555", lw=0.8)
    ax.text(0.6, 102.5, "м", fontsize=8, color="#555555", ha="center", va="top")
    for d in (0, 20, 40, 60, 80, 100):
        ax.text(1.05, d, str(d), fontsize=8, color="#555555", ha="right", va="center")
    ax.text(0.6, 8, "глина", fontsize=8, ha="center", va="center", rotation=90)
    ax.text(0.6, 45, "коллектор", fontsize=8, ha="center", va="center", rotation=90)
    ax.text(0.6, 81, "глина", fontsize=8, ha="center", va="center", rotation=90)


def make(role: str, png_dir: Path | None) -> None:
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 5.4), gridspec_kw=dict(width_ratios=[1.45, 1]))
    DRAW[role](a1)
    a1.set_title("Принцип измерения", fontsize=10, loc="left")
    reading(a2, role, SPECS[role])
    title = SPECS[role]["title"]
    a2.set_title("Как читать кривую: " + title[0].lower() + title[1:], fontsize=10, loc="left")
    fig.subplots_adjust(left=0.02, right=0.98, top=0.9, bottom=0.04, wspace=0.08)
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{role}.svg", format="svg")
    if png_dir is not None:
        png_dir.mkdir(parents=True, exist_ok=True)
        fig.savefig(png_dir / f"{role}.png", dpi=110, format="png")
    plt.close(fig)


if __name__ == "__main__":
    out_png = Path(sys.argv[sys.argv.index("--png") + 1]) if "--png" in sys.argv else None
    for r in SPECS:
        make(r, out_png)
        print(r, (OUT / f"{r}.svg").stat().st_size, "байт")
