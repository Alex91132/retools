# -*- coding: utf-8 -*-
"""Версия в пакете и в pyproject должна совпадать (релиз не должен разъезжаться)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import retools

ROOT = Path(__file__).resolve().parents[1]


def test_version_matches_pyproject():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert retools.__version__ == data["project"]["version"]


def test_changelog_has_current_version():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {retools.__version__}" in text
