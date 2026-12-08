# -*- coding: utf-8 -*-
"""Общие приспособления тестов: синтетические файлы кароттажа (LAS 2.0) и инклинометрии (.dev).

Реальные кароттажи в репозиторий не входят; тесты пишут файлы той же структуры
во временную папку — в том числе в windows-1251, как их пишет «Горизонт+».
"""
from __future__ import annotations

import numpy as np
import pytest

PETREL_HEADER = ("MD", "X", "Y", "Z", "TVD", "DX", "DY", "AZIM", "INCL", "DLS")


def las_text(well="Скв-1", curves=(("ГК", "GAPI", [90.0, 80.0, 70.0]),), strt=1000.0, step=0.2, null=-999.25,
             wrap="NO", depth=True, depth_unit="m", params=("COMP.   ООО «Нефть»   : COMPANY",
                                                            "DATE.  чт, апр 14 2022 14:01:18   : DATE")) -> str:
    """Текст LAS 2.0; curves — (мнемоника, единица, значения), глубина — первым столбцом."""
    n = len(curves[0][2])
    head = ["# LAS format log file from test", "#======", "~Version information", "VERS.   2.0:", f"WRAP.   {wrap}:",
            "#======", "~Well",
            f"STRT .{depth_unit:<7} {strt:.8f} :", f"STOP .{depth_unit:<7} {strt + step * (n - 1):.8f} :",
            f"STEP .{depth_unit:<7} {step:.8f} :", f"NULL .        {null:.8f} :",
            f"WELL.  {well}   : WELL", *params, "#======", "~Curve", "DEPTH .                    : DEPTH"]
    head += [f"{m} ({u}) .                : {m} ({u})" for m, u, _ in curves]
    rows = [[strt + step * i if depth else null] + [c[2][i] for c in curves] for i in range(n)]
    if wrap == "NO":
        body = ["  " + " ".join(f"{v:.7f}" for v in r) for r in rows]
    else:                                      # WRAP YES: числа подряд, строка не длиннее 80 символов
        body, line = [], ""
        for v in [f"{x:.7f}" for r in rows for x in r]:
            if len(line) + len(v) + 1 > 80:
                body.append(line)
                line = ""
            line = (line + " " + v).strip()
        if line:
            body.append(line)
    return "\n".join(head + ["~Ascii"] + body) + "\n"


def dev_text(name="Скв-1", x0=1000.0, y0=2000.0, kb=50.0, decl=None, md=None, incl=None, azim=None, header=True,
             z_mode="petrel", dls="zero", cols=PETREL_HEADER, azim_shift=0.0, bad_tvd=False) -> str:
    """Экспорт Petrel «WELL TRACE». По умолчанию — набор с 0 до 30° при азимуте 90°, точки через 30 м.

    Координаты считаются по средним углам на интервале — независимо от проверяемого модуля.
    z_mode: petrel — Z = TVD − KB (как у Petrel), tvd — Z равен TVD, abs — абсолютная отметка.
    azim_shift — на сколько столбец AZIM отличается от азимута, по которому считались X/Y
    (так выглядит азимут от магнитного севера при координатах в истинной системе).
    dls: zero | angle (угол на интервал) | per30 (°/30 м) | False (столбца нет).
    """
    md = np.arange(0.0, 601.0, 30.0) if md is None else np.asarray(md, float)
    cols = tuple(c.lower() for c in cols)
    incl = np.linspace(0.0, 30.0, len(md)) if incl is None else np.asarray(incl, float)
    azim = np.full(len(md), 90.0) if azim is None else np.asarray(azim, float)
    dm = np.diff(md)
    i, a = np.radians((incl[:-1] + incl[1:]) / 2), np.radians((azim[:-1] + azim[1:]) / 2)
    dx, dy, dtv = (np.concatenate([[0.0], np.cumsum(dm * f)]) for f in (np.sin(i) * np.sin(a), np.sin(i) * np.cos(a), np.cos(i)))
    tvd = dtv * 1.05 if bad_tvd else dtv                    # bad_tvd: столбец TVD врёт относительно углов и Z
    z = {"petrel": dtv - kb, "tvd": dtv, "abs": kb - dtv}[z_mode]
    deg = np.degrees(np.arccos(np.clip(np.cos(np.radians(incl[:-1])) * np.cos(np.radians(incl[1:]))
                                         + np.sin(np.radians(incl[:-1])) * np.sin(np.radians(incl[1:]))
                                         * np.cos(np.radians(azim[1:] - azim[:-1])), -1, 1)))
    table = {"md": md, "x": x0 + dx, "y": y0 + dy, "z": z, "tvd": tvd, "dx": dx, "dy": dy,
             "azim": (azim - azim_shift) % 360, "incl": incl,
             "dls": np.zeros(len(md)) if dls == "zero" else np.concatenate([[0.0], deg]) if dls == "angle"
             else np.concatenate([[0.0], deg / dm * 30.0])}
    lines = []
    if header:
        lines = ["# WELL TRACE FROM PETREL", f"# WELL NAME:              {name}",
                 f"# WELL HEAD X-COORDINATE: {x0:.4f}", f"# WELL HEAD Y-COORDINATE: {y0:.4f}",
                 f"# WELL KB:                {kb:.2f}"]
        if decl is not None:
            lines.append(f"# MAG.DECLINATION:        {decl:.2f}")
        lines += ["# MD AND TVD ARE REFERENCED (=0) AT KB AND INCREASE DOWNWARDS", "# ANGLES ARE GIVEN IN DEGREES",
                  "\t".join(c.upper() for c in cols)]
    lines += ["\t".join(f"{table[c][k]:.4f}" for c in cols) for k in range(len(md))]
    return "\n".join(lines) + "\n"


@pytest.fixture
def make_las(tmp_path):
    """make_las(**kw) -> путь к синтетическому LAS во временной папке."""
    n = [0]

    def make(encoding="cp1251", **kw):
        n[0] += 1
        path = tmp_path / f"las{n[0]}.las"
        path.write_bytes(las_text(**kw).encode(encoding))
        return str(path)
    return make


@pytest.fixture
def make_dev(tmp_path):
    """make_dev(**kw) -> путь к синтетической инклинометрии во временной папке."""
    n = [0]

    def make(encoding="cp1251", **kw):
        n[0] += 1
        path = tmp_path / f"dev{n[0]}.dev"
        path.write_bytes(dev_text(**kw).encode(encoding))
        return str(path)
    return make
