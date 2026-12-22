# -*- coding: utf-8 -*-
"""Отметки кровель и варианты схемы корреляции.

Top — одна отбивка: кровля пласта на глубине MD в скважине. Scheme — именованный
набор отбивок с порядком пластов сверху вниз. Вариантов схемы может быть несколько
(две интерпретации, «до» и «после» правки) — тогда их накладывают друг на друга.

Файл — JSON («format»: «retools-corr/1», все варианты сразу) или CSV (один вариант).
"""
from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

FORMAT = "retools-corr/1"


@dataclass(frozen=True)
class Top:
    well: str
    marker: str
    md: float
    source: str = ""                # "" — отбита вручную; «авто» — перенесена сопоставлением

    def __post_init__(self):
        for name in ("well", "marker"):
            object.__setattr__(self, name, str(getattr(self, name)).strip())
        object.__setattr__(self, "md", float(str(self.md).replace(",", ".")))   # запятая — как в таблицах Excel


@dataclass
class Scheme:
    name: str = "основная"
    markers: list[str] = field(default_factory=list)       # порядок пластов сверху вниз
    tops: list[Top] = field(default_factory=list)

    def picks(self, well: str | None = None, marker: str | None = None) -> list[Top]:
        """Отбивки скважины и/или пласта по возрастанию MD."""
        out = [t for t in self.tops if (well is None or t.well == well) and (marker is None or t.marker == marker)]
        return sorted(out, key=lambda t: t.md)

    def add(self, well: str, marker: str, md: float, source: str = "", tol: float = 0.05) -> "Scheme":
        """Добавить отбивку; рядом (в пределах tol, м) с уже имеющейся — заменить её."""
        self.markers = self.markers + [marker] if marker not in self.markers else list(self.markers)
        self.tops = [t for t in self.tops if not (t.well == well and t.marker == marker and abs(t.md - md) <= tol)]
        self.tops.append(Top(well, marker, md, source))
        return self

    def remove(self, top: Top) -> "Scheme":
        self.tops = [t for t in self.tops if t != top]
        return self

    def wells(self) -> list[str]:
        """Скважины в порядке появления отбивок."""
        return list(dict.fromkeys(t.well for t in self.tops))

    def table(self) -> list[dict]:
        """Отбивки для таблицы: пласт, скважина, MD — по порядку пластов."""
        rank = {m: i for i, m in enumerate(self.markers)}
        return [{"Пласт": t.marker, "Скважина": t.well, "MD, м": round(t.md, 2)}
                for t in sorted(self.tops, key=lambda t: (rank.get(t.marker, len(rank)), t.well, t.md))]


def scheme_to_dict(s: Scheme) -> dict:
    return {"name": s.name, "markers": list(s.markers), "tops": [asdict(t) for t in s.tops]}


def scheme_from_dict(d: dict) -> Scheme:
    return Scheme(name=str(d.get("name") or "схема"), markers=[str(m) for m in d.get("markers", [])],
                  tops=[Top(**{k: v for k, v in t.items() if k in ("well", "marker", "md", "source")})
                        for t in d.get("tops", [])])


def schemes_json(schemes) -> bytes:
    """Все варианты схемы в байтах JSON — для скачивания без временного файла."""
    return json.dumps({"format": FORMAT, "schemes": [scheme_to_dict(s) for s in schemes]},
                      ensure_ascii=False, indent=1).encode("utf-8")


def read_schemes(src) -> list[Scheme]:
    """Варианты схемы из файла JSON или CSV (путь или байты)."""
    raw = src if isinstance(src, (bytes, bytearray)) else Path(src).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1251")
    if text.lstrip().startswith("{"):
        data = json.loads(text)
        if data.get("format") != FORMAT:
            raise ValueError(f"неизвестный формат файла отметок: {data.get('format')!r}, ожидается {FORMAT!r}")
        out = [scheme_from_dict(d) for d in data.get("schemes", [])]
        if not out:
            raise ValueError("в файле отметок нет ни одного варианта схемы")
        return out
    rows = list(csv.DictReader(io.StringIO(text), delimiter=_csv_delimiter(text)))
    keys = rows[0].keys() if rows else []
    lower = {str(k).strip().lower(): k for k in keys}
    col = lambda names, default: next((lower[n] for n in names if n in lower), default)   # noqa: E731
    w, m, d = col(("well", "скважина", "скв", "скважины"), None), col(("marker", "пласт", "отметка"), None), col(("md", "глубина"), None)
    src = col(("source", "источник"), None)
    if not (w and m and d):
        raise ValueError("в CSV с отметками нужны столбцы well/marker/md (или «скважина/пласт/глубина»)")
    by_name: dict[str, Scheme] = {}
    for r in rows:
        name = (r.get(lower["scheme"]) or "основная").strip() if "scheme" in lower else "основная"
        s = by_name.setdefault(name or "основная", Scheme(name=name or "основная"))
        try:
            s.add(r[w], r[m], float(str(r[d]).strip().replace(",", ".")), (r.get(src) or "").strip() if src else "")
        except (TypeError, ValueError):
            raise ValueError(f"в CSV с отметками глубина не число: {r[d]!r}") from None
    return list(by_name.values())


def _csv_delimiter(text: str) -> str:
    """Разделитель CSV — по строке заголовка: русский Excel пишет через «;», прочие — через «,»."""
    head = next((ln for ln in text.splitlines() if ln.strip()), "")
    return ";" if head.count(";") > head.count(",") else ","


def scheme_csv(s: Scheme) -> bytes:
    """Один вариант схемы в CSV (scheme;well;marker;md;source) — с «;», чтобы русский Excel открыл по столбцам."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n", delimiter=";")
    w.writerow(["scheme", "well", "marker", "md", "source"])
    for t in s.tops:
        w.writerow([s.name, t.well, t.marker, f"{t.md:.2f}", t.source])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")        # BOM — чтобы Excel открыл кириллицу верно


def merge_markers(schemes) -> list[str]:
    """Порядок пластов нескольких вариантов: по первому варианту, дальше — новые пласты по порядку появления."""
    out: list[str] = []
    for s in schemes:
        out += [m for m in s.markers if m not in out]
        tops = [t.marker for t in s.tops if t.marker not in out]
        out += list(dict.fromkeys(tops))
    return out


__all__ = ["FORMAT", "Scheme", "Top", "merge_markers", "read_schemes", "scheme_csv", "scheme_from_dict",
           "scheme_to_dict", "schemes_json"]
