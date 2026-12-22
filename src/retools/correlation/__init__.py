# -*- coding: utf-8 -*-
"""Корреляционные схемы скважин: каротаж (LAS), инклинометрия (.dev), кровли пластов.

Здесь ядро без графических библиотек: чтение файлов, траектория, шкалы глубины,
раскладка схемы и отбивки. Отрисовку импортируют явно — render_plotly (интерактив)
и render_mpl (картинка для отчётов); plotly и matplotlib — необязательные (extra [plot]).
"""
from .demo import MARKERS, STEP, demo_tops, demo_wells
from .export import correlation_xlsx, rigis_xlsx, rows_csv
from .layers import accept_variant, compare_rows, difference_rows, layer_columns, layer_rows
from .match import (Match, Matching, common_curves, corr_text, dtw, match_report, match_wells, run_matching, transfer_tops,
                    transferred_scheme)
from .io import Las, Survey, read_dev, read_las
from .panel import LITHO_TRACK, DepthMap, DepthScale, Panel, TrackSpec, build_panel, default_tracks, fit_limits
from .petro import (PETRO_COLUMNS, RIGIS_COLUMNS, PetroParams, missing_curves, petro_curves, petro_rows, rigis_rows,
                    vsh_from_gr)
from .tops import FORMAT, Scheme, Top, merge_markers, read_schemes, scheme_csv, schemes_json
from .trajectory import Trajectory, min_curvature
from .well import ROLES, ROLE_NAME, ROLE_TITLE, ROLE_UNIT, Well, guess_roles, load_wells

__all__ = [
    "Las", "Survey", "read_las", "read_dev",
    "Trajectory", "min_curvature",
    "ROLES", "ROLE_NAME", "ROLE_TITLE", "ROLE_UNIT", "Well", "guess_roles", "load_wells",
    "FORMAT", "Top", "Scheme", "read_schemes", "schemes_json", "scheme_csv", "merge_markers",
    "DepthScale", "DepthMap", "TrackSpec", "Panel", "build_panel", "default_tracks", "fit_limits",
    "MARKERS", "STEP", "demo_tops", "demo_wells",
    "Match", "Matching", "match_wells", "run_matching", "transfer_tops", "transferred_scheme",
    "common_curves", "corr_text", "dtw", "match_report",
    "layer_columns", "layer_rows", "compare_rows", "difference_rows", "accept_variant",
    "correlation_xlsx", "rigis_xlsx", "rows_csv",
    "LITHO_TRACK", "PetroParams", "PETRO_COLUMNS", "RIGIS_COLUMNS", "petro_curves", "petro_rows", "rigis_rows",
    "vsh_from_gr", "missing_curves",
]
