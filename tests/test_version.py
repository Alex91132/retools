# -*- coding: utf-8 -*-
"""Версия в пакете и в pyproject должна совпадать (релиз не должен разъезжаться)."""

from __future__ import annotations

import re
from pathlib import Path

import retools

ROOT = Path(__file__).resolve().parents[1]


def test_version_matches_pyproject():
    # без tomllib: он появился только в Python 3.11, а CI гоняет и 3.10
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version = "([^"]+)"', text, re.M)
    assert m, "в pyproject.toml нет поля version"
    assert retools.__version__ == m.group(1)


def test_changelog_has_current_version():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {retools.__version__}" in text
