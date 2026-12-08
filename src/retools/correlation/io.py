# -*- coding: utf-8 -*-
"""Чтение кароттажа (LAS 2.0) и инклинометрии (экспорт Petrel, .dev).

LAS — текстовый формат обмена кривыми ГИС. «Горизонт+» пишет его в windows-1251
с русскими мнемониками («ГК (GAPI)», «ИКФ16В_Ш (ОММ)»), поэтому кодировка
определяется по содержимому, а не по настройке. Инклинометрия из Petrel —
шапка строками «#» (имя скважины, устье, альтитуда) и таблица
MD X Y Z TVD DX DY AZIM INCL DLS.

Здесь только чтение и приведение к массивам: пересчёт глубин — trajectory.py,
роли кривых (ГК, сопротивление…) — well.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FT = 0.3048                                   # фут, м
PETREL_COLUMNS = ("MD", "X", "Y", "Z", "TVD", "DX", "DY", "AZIM", "INCL", "DLS")


def decode_text(raw: bytes) -> tuple[str, str]:
    """(текст, кодировка): BOM → UTF-8 → Windows-1251 → CP866.

    Русский текст из DOS читается через Windows-1251 без ошибок, но строчные буквы
    «а–п» превращаются в служебные символы (® ­  и т. п.). Сравниваем, в какой из двух
    однобайтовых кодировок текста больше кириллицы «А–я»; при равенстве берём Windows-1251.
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8"
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    win = raw.decode("cp1251", "replace")
    dos = raw.decode("cp866", "replace")
    cyr = lambda s: len(re.findall(r"[А-Яа-яЁё]", s))   # noqa: E731
    if "\ufffd" not in win and cyr(win) >= cyr(dos):
        return win, "cp1251"
    return dos, "cp866"


@dataclass(frozen=True)
class Las:
    """Каротраж одной скважины: глубина (MD, м, растёт) и кривые (NaN вместо NULL)."""
    well: str
    depth: np.ndarray
    curves: dict[str, np.ndarray]             # мнемоника → значения
    units: dict[str, str]
    descr: dict[str, str]
    params: dict[str, str]                    # всё из ~Well и ~Parameter: поле, компания, дата…
    depth_mnemonic: str
    null: float
    source: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Survey:
    """Инклинометрия как есть, из файла: столбцы по именам из шапки."""
    name: str
    columns: dict[str, np.ndarray]
    meta: dict[str, str]
    source: str = ""


def _read(path) -> str:
    text, _ = decode_text(Path(path).read_bytes())
    return text


def _header_item(line: str) -> tuple[str, str, str, str]:
    """Строка «MNEM.UNIT VALUE : DESCRIPTION» → (мнемоника, единица, значение, описание).

    Разделитель значения — первое двоеточие с пробелом после него (или в конце строки),
    поэтому время «14:01:18» не рвёт строку. Первая точка отделяет мнемонику от единицы;
    если точка идёт сразу в пробел («WELL.  Скв-1»), единицы нет. «Горизонт+» пишет
    единицу в скобках внутри имени («ГК (GAPI) .») — она тоже попадает в units.
    """
    hit = re.search(r":(?=\s|$)", line)
    cut = hit.start() if hit else line.find(":")
    left, descr = (line[:cut], line[cut + 1:]) if cut >= 0 else (line, "")
    name, dot, rest = left.partition(".")
    mnem = re.sub(r"\s+", " ", name).strip()
    unit = value = ""
    if dot:
        if rest[:1].isspace():
            value = rest.strip()
        else:
            parts = rest.split(None, 1)
            unit, value = parts[0].strip(), parts[1].strip() if len(parts) > 1 else ""
    else:
        parts = left.split(None, 1)
        mnem, value = (parts[0], parts[1].strip()) if parts else ("", "")
    tail = re.search(r"\(([^()]+)\)\s*$", mnem)
    if tail and not unit:
        unit = tail.group(1)
    return mnem, unit.strip("()"), value, descr.strip()


def _numbers(tokens: list[str], path, section: str) -> np.ndarray:
    try:
        return np.array([float(x) for x in tokens], dtype=float)
    except ValueError as e:
        bad = str(e).split(": ")[-1].strip("'")
        raise ValueError(f"{Path(path).name}: в секции {section} не число: {bad!r}") from None


def read_las(path) -> Las:
    """LAS 2.0: секции ~Version, ~Well, ~Curve, ~Parameter, ~Ascii (регистр не важен).

    Поддержаны переносы строк внутри строки данных (WRAP YES), значение NULL,
    отрицательный STEP (глубина сверху вниз убывает — строки разворачиваются),
    глубина в футах (переводится в метры).
    """
    path = str(path)
    section, well, well_units, curves, params, tokens = "", {}, {}, [], {}, []
    for raw in _read(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("~"):
            section = line[1:].strip()[:1].upper()
            continue
        if section == "A":
            tokens += line.split()
        elif section in ("V", "W", "C", "P", "O"):
            mnem, unit, value, descr = _header_item(line)
            if not mnem:
                continue
            if section == "C":
                curves.append((mnem, unit, descr))
            else:
                params[mnem] = value
                if section == "W":
                    well[mnem] = value
                    well_units[mnem] = unit
    if not curves:
        raise ValueError(f"{Path(path).name}: не найдена секция ~Curve — это LAS 2.0?")
    data = _numbers(tokens, path, "~Ascii")
    n = len(data) // len(curves)
    if n == 0:
        raise ValueError(f"{Path(path).name}: секция ~Ascii пуста")
    extra = len(data) - n * len(curves)
    notes = [f"лишних чисел в ~Ascii отброшено: {extra}"] if extra else []
    data = data[:n * len(curves)].reshape(n, len(curves))

    try:
        null = float(well.get("NULL", "-999.25"))
    except ValueError:
        null = -999.25
    data[data == null] = np.nan

    names = [c[0] for c in curves]
    depth = data[:, 0].copy()
    unit_depth = curves[0][1] or well_units.get("STRT", "")     # у кривой глубины единицы может не быть — берём у STRT
    try:                                       # глубина по STRT/STOP/STEP — если столбец глубины не заполнен
        strt, stop, step = (float(well[k]) for k in ("STRT", "STOP", "STEP"))
    except (KeyError, ValueError):
        strt = stop = step = None
    if not np.isfinite(depth).all() or (n > 1 and not (np.diff(depth) > 0).all()):
        if step in (None, 0):
            raise ValueError(f"{Path(path).name}: столбец глубины не заполнен, а STRT/STOP/STEP не заданы")
        if step < 0:
            data, depth = data[::-1].copy(), depth[::-1].copy()
            step = -step
            notes.append("STEP < 0: строки развёрнуты, глубина растёт")
        if not np.isfinite(depth).all() or not (np.diff(depth) > 0).all():
            depth = strt + step * np.arange(n)
            notes.append("столбец глубины восстановлен по STRT/STEP")
    if unit_depth.upper() in ("F", "FT", "FEET", "FEETS"):
        depth = depth * FT
        notes.append("глубина переведена из футов в метры")

    return Las(well=(well.get("WELL") or Path(path).stem).strip(), depth=depth,
               curves={nm: data[:, j].copy() for j, nm in enumerate(names) if j},
               units={nm: u for nm, u, _ in curves},
               descr={nm: d for nm, _, d in curves}, params=params, depth_mnemonic=names[0], null=null,
               source=path, notes=notes)


def _dev_key(s: str) -> str:
    return re.sub(r"[\s_\-]+", "", s).lower()


DEV_ALIASES = {
    "md": ("md", "measmd", "measureddepth", "measured", "depth", "mdepth"),
    "x": ("x", "east", "easting", "utmx", "xcoord", "xcord", "xcoordinate"),
    "y": ("y", "north", "northing", "utmy", "ycoord", "ycord", "ycoordinate"),
    "z": ("z", "tvdss", "elevation", "elev", "dz", "zcoord"),
    "tvd": ("tvd", "truedepth", "truetvd", "tvdssm"),
    "dx": ("dx", "departure", "deviation"),
    "dy": ("dy",),
    "azim": ("azim", "azi", "az", "azimuth", "dphi", "heading", "azimut"),
    "incl": ("incl", "inc", "dev", "angle", "inclination", "zenith", "dip", "theta"),
    "dls": ("dls", "dogleg", "doglegseverity", "dl"),
}
META_KEYS = {
    "name": ("wellname", "well", "name"),
    "x0": ("wellheadxcoordinate", "xcoordinate", "easting", "utmx", "x"),
    "y0": ("wellheadycoordinate", "ycoordinate", "northing", "utmy", "y"),
    "kb": ("wellkb", "kb", "elevation", "groundlevel", "rotarytable"),
    "declination": ("mag.declination", "declination", "magdec"),
}


def read_dev(path) -> Survey:
    """Инклинометрия: экспорт Petrel «WELL TRACE» или таблица MD/INCL/AZIM(+TVD, X, Y).

    Столбцы ищутся по заголовку (регистр и разделители не важны); если заголовка
    нет — по числу столбцов: 10 — порядок Petrel, 3 — MD INCL AZIM. Шапка «#» даёт
    имя скважины, координаты устья и альтитуду.
    """
    path = str(path)
    meta, names, tokens = {}, None, []
    for raw in _read(path).splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            key, sep, val = line[1:].partition(":")
            if sep:
                meta[key.strip()] = val.strip()
            continue
        parts = line.split()
        if names is None:                      # первая строка без «#» — заголовок столбцов или уже данные
            try:
                float(parts[0])
            except ValueError:
                names = [_dev_key(p) for p in parts]
                continue
            names = list(PETREL_COLUMNS) if len(parts) == 10 else (["md", "incl", "azim"] if len(parts) == 3 else None)
            names = [c.lower() for c in names] if names else names
            if names is None or len(names) != len(parts):
                raise ValueError(f"{Path(path).name}: не понятны столбцы инклинометрии ({len(parts)} шт.) — нужна строка заголовка")
        if len(parts) != len(names):
            raise ValueError(f"{Path(path).name}: в строке «{line[:40]}…» {len(parts)} чисел, а столбцов {len(names)}")
        tokens += parts
    if not tokens:
        raise ValueError(f"{Path(path).name}: нет данных инклинометрии")
    table = _numbers(tokens, path, "инклинометрии").reshape(-1, len(names)).T
    columns = {}
    for key, aliases in DEV_ALIASES.items():
        hit = next((nm for nm in names if nm in aliases), None)
        if hit is not None:
            columns[key] = table[names.index(hit)]
    if "md" not in columns:
        raise ValueError(f"{Path(path).name}: в инклинометрии нет столбца MD")
    out = {}
    keys = {_dev_key(k): v for k, v in meta.items()}
    for key, aliases in META_KEYS.items():
        hit = next((keys[a] for a in aliases if a in keys), None)
        if hit is not None:
            out[key] = hit
    name = out.get("name") or Path(path).stem
    return Survey(name=name, columns=columns, meta=out, source=path)


__all__ = ["FT", "Las", "Survey", "decode_text", "read_dev", "read_las"]
