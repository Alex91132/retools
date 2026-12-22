# -*- coding: utf-8 -*-
"""Отметки кровель и варианты схемы: добавление, замена, таблица, JSON и CSV."""
import json

import pytest

from retools.correlation import FORMAT, Scheme, Top, merge_markers, read_schemes, scheme_csv, schemes_json
from retools.correlation.tops import scheme_from_dict, scheme_to_dict


def test_scheme_add_replace_remove():
    """Отбивка рядом с имеющейся заменяет её; у одной скважины кровля может встречаться дважды."""
    s = Scheme(markers=["А", "Б"])
    s.add("Скв-1", "Б", 1500.0).add("Скв-1", "А", 1400.0).add("Скв-2", "А", 1450.0)
    assert s.markers == ["А", "Б"] and [t.md for t in s.picks("Скв-1")] == [1400.0, 1500.0]
    s.add("Скв-1", "А", 1400.04)                 # в пределах 5 см — та же кровля
    assert [t.md for t in s.picks("Скв-1", "А")] == [1400.04] and len(s.tops) == 3
    s.add("Скв-1", "В", 1600.0)
    assert s.markers == ["А", "Б", "В"] and s.wells() == ["Скв-1", "Скв-2"]
    s.remove(s.picks("Скв-2", "А")[0])
    assert s.picks("Скв-2") == []
    s.add("Скв-1", "А", 1380.0)                  # наклонный ствол пересекает кровлю ещё раз
    assert [t.md for t in s.picks("Скв-1", "А")] == [1380.0, 1400.04]
    assert Top(" Скв-1 ", " А ", "1450,5").md == 1450.5 and Top("Скв-1", "А", 1.0).well == "Скв-1"


def test_table_orders_by_marker_rank():
    s = Scheme(markers=["Б", "А"])
    for well, marker, md in (("Скв-2", "А", 1450.0), ("Скв-1", "Б", 1500.0), ("Скв-1", "А", 1400.0)):
        s.add(well, marker, md)
    assert s.table() == [{"Пласт": "Б", "Скважина": "Скв-1", "MD, м": 1500.0},
                         {"Пласт": "А", "Скважина": "Скв-1", "MD, м": 1400.0},
                         {"Пласт": "А", "Скважина": "Скв-2", "MD, м": 1450.0}]


def test_json_roundtrip(tmp_path):
    s1 = Scheme("основная", ["А", "Б"], [Top("Скв-1", "А", 1400.0), Top("Скв-2", "А", 1450.5, "авто")])
    s2 = Scheme("вариант 2", [], [Top("Скв-1", "Б", 1500.0)])
    data = schemes_json([s1, s2])
    assert json.loads(data)["format"] == FORMAT == "retools-corr/1"
    path = tmp_path / "отметки.json"
    path.write_bytes(data)
    back = read_schemes(path)
    assert [s.name for s in back] == ["основная", "вариант 2"] and back[0].tops == s1.tops and back[1].tops == s2.tops
    assert scheme_from_dict(scheme_to_dict(s1)) == s1


def test_csv_roundtrip_and_russian_headers(tmp_path):
    s = Scheme("основная", ["А"], [Top("Скв-1", "А", 1400.5), Top("Скв-2", "А", 1450.0)])
    data = scheme_csv(s)
    assert data.startswith(b"\xef\xbb\xbf") and b";" in data             # BOM и «;» — русский Excel откроет по столбцам
    back, = read_schemes(data)
    assert back.tops == s.tops and back.markers == ["А"] and back.name == "основная"
    (tmp_path / "t.csv").write_bytes("скважина;пласт;глубина\nСкв-1;А;1400,5\n".encode("cp1251"))   # сохранено русским Excel
    (back,) = read_schemes(tmp_path / "t.csv")
    assert back.tops == [Top("Скв-1", "А", 1400.5)] and back.name == "основная"
    two, = read_schemes(b"well,marker,md,source\nW1,M1,10,\xd0\xb0\xd0\xb2\xd1\x82\xd0\xbe\nW2,M1,12,\n")
    assert [(t.well, t.md, t.source) for t in two.tops] == [("W1", 10.0, "авто"), ("W2", 12.0, "")]


def test_read_schemes_rejects_bad_files(tmp_path):
    (tmp_path / "f.json").write_text('{"format": "x/1", "schemes": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="неизвестный формат"):
        read_schemes(tmp_path / "f.json")
    with pytest.raises(ValueError, match="ни одного варианта"):
        read_schemes(b'{"format": "retools-corr/1", "schemes": []}')
    with pytest.raises(ValueError, match="нужны столбцы"):
        read_schemes(b"a,b,c\n1,2,3\n")
    with pytest.raises(ValueError, match="не число"):
        read_schemes(b"well,marker,md\n1,2,\xd1\x82\xd1\x80\xd0\xb8\n")


def test_merge_markers_keeps_first_variant_order():
    assert merge_markers([Scheme(markers=["Б"]), Scheme(markers=["А"], tops=[Top("x", "В", 1.0)])]) == ["Б", "А", "В"]
