# -*- coding: utf-8 -*-
"""Схема картинкой (matplotlib): PNG для презентаций, SVG и PDF — вектор, для отчётов.

Размер считается в сантиметрах, поэтому картинку можно напечатать в настоящем
масштабе: 5 мм на метр — это 1:200, 2 мм на метр — 1:500. matplotlib — необязательная
зависимость (extra [plot]); сама раскладка (panel.py) от неё не зависит.
"""
from __future__ import annotations

import io
from pathlib import Path

from .panel import Panel

TRACK_CM = 4.0                                 # ширина одной дорожки, см
MARGIN_CM = 1.2                                # поля листа
HEADER_PT, FOOTER_PT, NOTES_PT = 34, 20, 11        # место под шапку, шкалы и строку легенды, пункты
HALO = {"boxstyle": "square,pad=0.2", "facecolor": "white", "edgecolor": "none"}   # подложка подписи
RC = {"font.family": "DejaVu Sans", "font.size": 8, "pdf.fonttype": 42, "svg.fonttype": "none"}   # текст в SVG остаётся текстом


def _mpl():
    try:
        import matplotlib
        matplotlib.use("Agg")                  # без окна: только файлы и байты
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
    except ImportError as e:
        raise ImportError("для картинки схемы нужен matplotlib: pip install \"retools[plot]\"") from e
    return plt, Rectangle


def scale_to_mm(scale: str) -> float:
    """Числовой масштаб («1:200») → миллиметров на метр."""
    try:
        den = float(str(scale).lower().replace("1:", "").strip())
    except ValueError:
        raise ValueError(f"масштаб задаётся как 1:200 или 1:500, получено {scale!r}") from None
    if den <= 0:
        raise ValueError(f"масштаб задаётся как 1:200 или 1:500, получено {scale!r}")
    return 1000.0 / den


def figure(panel: Panel, scale: str | None = None, height_cm: float = 24.0, track_cm: float = TRACK_CM,
           title: str = ""):
    """Figure matplotlib. scale — «1:200» (вертикальный масштаб листа); без него высота height_cm."""
    plt, Rectangle = _mpl()
    depth_cm = (panel.d1 - panel.d0) * scale_to_mm(scale) / 10.0 if scale else height_cm
    width_cm = panel.width * track_cm
    notes_pt = NOTES_PT * len(panel.notes)        # легенда под шкалами — лист выше, масштаб не меняется
    fig_w = (width_cm + 2 * MARGIN_CM) / 2.54
    fig_h = (depth_cm + 2 * MARGIN_CM) / 2.54 + (HEADER_PT + FOOTER_PT + notes_pt) / 72.0
    with plt.rc_context(RC):
        fig = plt.figure(figsize=(fig_w, fig_h))
        ax = fig.add_axes([MARGIN_CM / 2.54 / fig_w, (MARGIN_CM / 2.54 + (FOOTER_PT + notes_pt) / 72.0) / fig_h,
                           width_cm / 2.54 / fig_w, depth_cm / 2.54 / fig_h])
        ax.set_xlim(-0.02, panel.width + 0.02)
        ax.set_ylim(panel.d1, panel.d0)
        ax.axis("off")
        for a in panel.areas:
            ax.fill(a.u, a.d, color=a.color, alpha=a.alpha, linewidth=0, zorder=1)
        for b in panel.boxes:
            ax.add_patch(Rectangle((b.u0, b.d0), b.u1 - b.u0, b.d1 - b.d0, fill=False, edgecolor=b.color,
                                   linewidth=0.8, zorder=2))
        for ln in panel.lines:
            ax.plot(ln.u, ln.d, color=ln.color, linewidth=ln.width * 0.75,
                    linestyle={"dash": "--", "dot": ":"}.get(ln.dash, "-") if ln.dash else "-",
                    solid_capstyle="round", zorder=3)
        for t in panel.texts:
            ax.annotate(t.text, xy=(t.u, t.d), xytext=(0, 1.5 if t.lift else 0), textcoords="offset points",
                        fontsize=t.size * 0.85, color=t.color, ha=t.anchor, va="bottom" if t.lift else "center",
                        rotation=t.rot, fontweight="bold" if t.bold else "normal", zorder=4, clip_on=False,
                        bbox=HALO if t.halo else None)      # подложка отдельным прямоугольником: в SVG текст остаётся текстом
        for t in panel.headers:                # имена скважин — выше, названия дорожек — под ними
            ax.annotate(t.text, xy=(t.u, 1.0), xycoords=ax.get_xaxis_transform(), xytext=(0, 15 if t.bold else 2),
                        textcoords="offset points", ha=t.anchor, va="bottom", fontsize=t.size * 0.85, color=t.color,
                        fontweight="bold" if t.bold else "normal")
        for t in panel.footers:
            ax.annotate(t.text, xy=(t.u, 0.0), xycoords=ax.get_xaxis_transform(), xytext=(0, -3),
                        textcoords="offset points", ha=t.anchor, va="top", fontsize=t.size * 0.85, color=t.color)
        left, top = MARGIN_CM / 2.54 / fig_w, 1.0 - 0.10 / fig_h     # угол листа над схемой, в долях фигуры
        for i, line in enumerate(panel.notes):     # легенда — строками под шкалами, от левого края листа
            fig.text(left, (MARGIN_CM / 2.54 + NOTES_PT * (len(panel.notes) - 1 - i) / 72.0) / fig_h, line,
                     fontsize=7.5, color="#555555", ha="left", va="bottom")
        fig.text(left, top, title or panel.scale.title, fontsize=9, ha="left", va="top")
        if title:
            fig.text(left, top - 0.42 / 72.0 / fig_h, panel.scale.title, fontsize=8, ha="left", va="top",
                     color="#555555")
    return fig


def image_bytes(panel: Panel, fmt: str = "png", dpi: int = 200, **kw) -> bytes:
    """Картинка в байтах: png, svg или pdf — для скачивания без временного файла."""
    if fmt not in ("png", "svg", "pdf"):
        raise ValueError(f"формат картинки {fmt!r} не поддерживается: png, svg или pdf")
    plt, _ = _mpl()
    fig = figure(panel, **kw)
    try:
        buf = io.BytesIO()
        with plt.rc_context(RC):              # те же настройки, что при построении: иначе SVG выйдет кривыми
            fig.savefig(buf, format=fmt, dpi=dpi)  # без bbox_inches="tight" — иначе изменится масштаб листа
        return buf.getvalue()
    finally:
        plt.close(fig)


def save_image(panel: Panel, path, **kw) -> Path:
    """Картинку в файл; формат — по расширению (.png, .svg, .pdf)."""
    path = Path(path)
    path.write_bytes(image_bytes(panel, fmt=path.suffix.lower().lstrip(".") or "png", **kw))
    return path


__all__ = ["figure", "image_bytes", "save_image", "scale_to_mm"]
