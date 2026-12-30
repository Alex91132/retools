# -*- coding: utf-8 -*-
"""CLI retools: расчёт добычи, факторный анализ, PVT-свойства, корреляционные схемы.

Использование:
    python -m retools calc --book RE_Tools.xlsm --well 1 --months 60
    python -m retools calc --perm 250 --h 20 --phi 0.18 --sw 0.3 --pres 110 --pwf 50
    python -m retools fa --base 200,10,150,80,120 --new 210,0,170,90,110
    python -m retools pvt --pressure 110
    python -m retools corr panel скв1.las скв1.dev скв2.las скв2.dev --out схема.pdf --sheet 1:500
    python -m retools corr survey скв1.dev скв2.dev
    python -m retools corr match скв1.las скв1.dev скв2.las скв2.dev --source 1 --target 2 --tops кровли.json --out авто.json
    python -m retools corr layers скв1.las скв1.dev скв2.las скв2.dev --tops кровли.json --out таблица.xlsx
    python -m retools corr petro скв1.las скв2.las --tops кровли.json --out ригис.xlsx

calc — порт листов «Рейтинг ГТМ» и «Расчёт добычи» (retools.gtm_calc): строка
рейтинга по одной скважине и её помесячный расчёт — истощаемая и заводняемая
части пласта, ППД, остановка по минимальному Qн и предельной обводнённости.
corr — корреляционные схемы (retools.correlation): чтение LAS и инклинометрии,
перевод MD → TVD, картинка схемы, проверка инклинометрии, сопоставление скважин
по кривой с переносом кровель (черновик), таблица пластов, петрофизика по кривым
и таблица РИГИС; графические библиотеки — extra [plot].
"""
import argparse
import datetime as dt
import math
import sys
from pathlib import Path

from .cpvt import CPVT
from .fa import Scenario, decompose


def _example_object():
    """Лист объекта примера (обезличенная скважина 4210H): матбаланс и палетки — из параметров, без книги."""
    from .gtm_calc import ObjectSheet
    from .resources import data_path
    from .rigis_io import load_project
    _case, obj, _pal = load_project(data_path("rigis_4210H_project.json"))
    return ObjectSheet.from_params(dict(obj.params), name="пример 4210H")


def _rating_from_params(args, obj) -> dict:
    """Строка рейтинга ГТМ (A:AY) по параметрам командной строки; остальные входы — 0, как в пустой строке листа."""
    months = 24 if args.months is None else args.months
    row = {"A": 1, "E": "скважина (CLI)", "G": obj.name, "J": dt.date.today().replace(day=1),
           "M": args.h, "N": args.phi, "O": args.perm, "P": args.kv, "Q": args.sw, "R": args.pres, "S": args.flood,
           "T": args.len, "U": args.len, "AF": args.rcontour, "AG": args.rw, "AI": args.pwf,
           "AJ": args.tss, "AT": args.qmin, "AU": args.wc, "AV": args.maxdp, "AW": 1.0,
           "AX": args.koper, "AY": max(months, 1)}
    if args.inj_start > 0:
        row.update(AL=args.inj_start, AM=args.inj_ratio, AN=args.inj_p, AQ=args.inj_max, AR=args.vrr_max)
    return row


def calc_profile(args) -> tuple:
    """(строка рейтинга с расчётом, строки «Расчёта добычи») по аргументам команды calc."""
    from .gtm_calc import production_rows, rating_row
    from .gtm_io import _load_values, read_object_sheet, read_rating_rows
    if args.book:
        wb = _load_values(args.book)
        try:
            rows_in = read_rating_rows(wb=wb)
            if not rows_in:
                raise ValueError("рейтинг ГТМ пуст")
            row = dict(rows_in[min(args.well, len(rows_in)) - 1])
            objs = {name: read_object_sheet(wb=wb, sheet=name) for name in {row.get("G")} - {None}}
        finally:
            wb.close()
        if args.months is not None:
            row["AY"] = max(int(args.months), 1)
        elif not row.get("AY"):
            raise ValueError("в строке рейтинга не задана длительность (AY) — укажите --months")
        obj = objs[row["G"]]
    else:
        obj = _example_object()
        row = _rating_from_params(args, obj)
    rating = rating_row(row, obj, drainage_area=args.drainage)
    return rating, production_rows([rating], obj)


def _nan(v) -> bool:
    return isinstance(v, float) and math.isnan(v)


def _stop_note(rows: list) -> str | None:
    """Последняя строка — остановка скважины (мин. Qн или предельная обводнённость): её причина."""
    from .gtm_calc import _stopped
    r = rows[-1]
    if not _stopped(r):
        return None
    if not _nan(r["BE"]) and r["BD"] >= r["AU"]:
        return f"месяц {r['FM']} — обводнённость достигла предела {r['AU']:g} %"
    return f"месяц {r['FM']} — Qн ниже минимума {r['AT']:g} т/сут"


def cmd_calc(args):
    """Профиль добычи скважины: рейтинг ГТМ + «Расчёт добычи»."""
    try:
        rating, rows = calc_profile(args)
    except (ValueError, OSError, KeyError) as e:
        print(f"Ошибка: {e}")
        return 1
    g = lambda c: rating.get(c)   # noqa: E731
    where = f" ({g('C')}, {g('F')})" if g("C") or g("F") else ""
    gtm = f", ГТМ: {g('H')}" if g("H") else ""
    print(f"Скважина: {g('E')}{where}{gtm} — {g('K')}; лист объекта: {g('G')}")
    flood = (f", ППД с месяца {g('AL'):g} (ППД/доб {g('AM'):g}, макс. приёмистость {g('AQ'):g} м³/сут)"
             if g("AL") else ", без ППД")
    print(f"Вход: h эфф {g('M'):g} м, Кп {g('N'):g}, k {g('O'):g} мД, Kv/Kh {g('P'):g}, Sw нач. {g('Q'):g}, "
          f"Рпл нач. {g('R'):g} атм, Рзаб {g('AI'):g} атм, Rконт {g('AF'):g} м, "
          f"доля заводняемых толщин {g('S'):g}{flood}")
    print(f"Рейтинг: Qж {g('BC'):.1f} м³/сут, Qн {g('BE'):.1f} т/сут, обв. {g('BD'):.1f} %, "
          f"ПИ {g('DF'):.3f} м³/сут/атм, Jd {g('CF'):.3f}; НГЗ {g('AZ'):.1f} тыс. т, НИЗ {g('BB'):.1f} тыс. т, "
          f"КИН потенц. {g('BA'):.3f}"
          + (" (площадь дренирования — «стадион» 2·R·L + π·R²)" if args.drainage == "stadium" else ""))
    note = _stop_note(rows)
    f = lambda v, spec: "—" if _nan(v) else format(v, spec)   # noqa: E731
    print(f"\n{'Дата':>10} {'Мес':>4} {'Дни':>4} {'Рпл':>7} {'Рзаб':>6} {'Qж, м³/сут':>10} {'Qн, т/сут':>9} "
          f"{'Обв, %':>6} {'Закачка':>9} {'Нак. нефть':>11}")
    print("-" * 84)
    for r in rows:               # расчёт скважины заканчивается остановкой — строк после неё нет
        print(f"{r['FL'].isoformat():>10} {r['FM']:4d} {r['FN']:4d} {f(r['GJ'], '7.1f'):>7} {f(r['GK'], '6.1f'):>6} "
              f"{f(r['BC'], '10.1f'):>10} {f(r['BE'], '9.1f'):>9} {f(r['BD'], '6.1f'):>6} {f(r['DT'], '9.1f'):>9} "
              f"{f(r['FV'], '11.3f'):>11}")
    last = rows[-1]
    print(f"\n{'Остановка: ' + note if note else 'Отработала весь горизонт: ' + str(last['AY']) + ' мес'}. "
          f"Накоплено: нефть {last['FV']:.1f} тыс. т, жидкость {last['FZ']:.1f} тыс. м³, "
          f"закачка {f(last['GA'], '.1f')} тыс. м³")
    return 0


def cmd_fa(args):
    """Факторный анализ."""
    base_vals = [float(v) for v in args.base.split(",")]
    new_vals = [float(v) for v in args.new.split(",")]
    if len(base_vals) != 5 or len(new_vals) != 5:
        print("Ошибка: нужно 5 параметров через запятую: Qж,обв,Qн,Рзаб,Рпл")
        return 1

    base = Scenario(q_liq=base_vals[0], water_cut=base_vals[1], q_oil=base_vals[2],
                    p_wf=base_vals[3], p_res=base_vals[4])
    new = Scenario(q_liq=new_vals[0], water_cut=new_vals[1], q_oil=new_vals[2],
                   p_wf=new_vals[3], p_res=new_vals[4])

    res = decompose(base, new)
    print(f"\nРазложение ΔQн = {res.delta_q_oil:.1f} м³/сут:")
    print(f"{'Фактор':20s} {'Вклад':>10s}")
    print("-" * 32)
    for name, val in [("Обводнённость", res.water_cut), ("Рпл", res.p_res),
                      ("Рзаб", res.p_wf), ("Кпр", res.pi)]:
        print(f"{name:20s} {val:+10.2f}")
    print(f"{'Сумма':20s} {res.total:+10.2f}")
    print(f"{'Невязка':20s} {res.balance_error:+10.6f}")
    return 0


def cmd_pvt(args):
    """PVT-свойства при заданном давлении."""
    fluid = CPVT(gamma_gas=0.7, gamma_oil=0.9, gamma_wat=1.01, rsb_m3m3=60,
                 pb_atma=159, bob_m3m3=1.08, muob_cP=8.8, corr=1, t_res_C=32)
    print(f"\nPVT при P={args.pressure} атм, T=32°C (контрольный флюид):")
    print(f"{'Параметр':25s} {'Значение':>12s}")
    print("-" * 38)
    for p in [50, 80, 110, 140, 159, 180, 220, 300]:
        props = fluid.calc(p, 32)
        marker = " ←" if abs(p - args.pressure) < 1 else ""
        print(f"P={p:3d}: Rs={props['rs']:6.1f} Bo={props['bo']:.4f} "
              f"Bg={props['bg']:.5f} µo={props['mu_oil']:.2f} z={props['z']:.3f}{marker}")
    return 0


def _corr_load(args):
    """Скважины из файлов; отсутствующий файл — сообщением по-русски, а не системной ошибкой."""
    from .correlation import load_wells
    try:
        return load_wells(args.files)
    except FileNotFoundError as e:
        raise ValueError(f"файл «{e.filename}» не найден") from None


def _corr_panel(args) -> int:
    """Схема картинкой из файлов каротажа и инклинометрии."""
    import numpy as np

    from .correlation import build_panel, read_schemes
    from .correlation.panel import default_tracks
    from .correlation.render_mpl import save_image
    try:
        wells, warn = _corr_load(args)
        if not wells:                             # объясняем, почему пусто: сообщения о каждом файле — здесь
            raise ValueError("не удалось прочесть ни одного каротажа (.las)" + ("\n  " + "\n  ".join(warn) if warn else ""))
        schemes = read_schemes(args.tops) if args.tops else []
        panel = build_panel(wells, schemes[0] if schemes else None, scale=args.scale,
                            order=[s.strip() for s in args.order.split(",") if s.strip()] if args.order else None,
                            depth_range=tuple(args.range) if args.range else None, spacing=args.spacing,
                            tracks=default_tracks({r for w in wells for r in w.roles}, args.gr_cut),
                            show_traj=not args.no_traj, variants=[(s, "") for s in schemes[1:]])
        path = save_image(panel, args.out, scale=args.sheet, dpi=args.dpi)
    except (ValueError, OSError, KeyError, ImportError) as e:
        print(f"Ошибка: {e}")
        return 1
    for msg in warn + panel.warnings:
        print(f"Предупреждение: {msg}")
    print(f"{'Скважина':<20} {'KB, м':>7} {'Каротаж MD, м':>18} {'TVD, м':>18}")
    for w in wells:
        a, b = w.logged
        t = w.tvd(np.array([a, b]))
        print(f"{w.name:<20} {w.kb if w.kb is not None else float('nan'):>7.2f} {a:>8.1f}–{b:<9.1f} {t[0]:>8.2f}–{t[1]:<9.2f}")
    print(f"\nСхема: {path} ({_size_text(path.stat().st_size)}); шкала {panel.scale.title}, "
          f"интервал {panel.d0:.1f}–{panel.d1:.1f} м, скважин: {len(wells)}")
    return 0


def _corr_survey(args) -> int:
    """Проверка инклинометрии: сводка, замечания, таблица точек."""
    from .correlation.io import read_dev
    from .correlation.trajectory import Trajectory
    status = 0
    for f in args.files:
        try:
            t = Trajectory.from_survey(read_dev(f))
        except ValueError as e:
            print(f"Ошибка: {e}")
            status = 1
            continue
        dl = t.dls()
        head = (f"{t.name}: {len(t.md)} точек, MD {t.md[0]:.0f}–{t.md[-1]:.0f} м, TD {t.tvd[-1]:.2f} м TVD, "
                f"отход {float(t.departure(t.td)[0]):.0f} м, KB {t.kb:g} м")
        if not math.isnan(t.x0):
            head += f", устье X {t.x0:.0f} Y {t.y0:.0f}"
        print("\n" + head)
        if len(dl):
            print(f"макс. зенит {t.incl.max():.1f}°, макс. интенсивность искривления {dl.max():.2f}°/30 м "
                  f"на MD {t.md[int(dl.argmax())]:.0f} м")
        for msg in t.notes:
            print(f"  заметка: {msg}")
        for msg in t.check():
            if msg not in t.notes:
                print(f"  ! {msg}")
        rows = t.rows()
        idx = range(len(rows)) if args.all else sorted({0, 1, 2, len(rows) - 2, len(rows) - 1}
                                                       | ({int(dl.argmax())} if len(dl) else set()))
        shown, prev = [], None
        for i in idx:
            if prev is not None and i > prev + 1:
                shown.append(None)                                # пропуск между началом, концом и вершиной DLS
            shown.append(rows[i])
            prev = i
        print(f"  {'MD, м':>8} {'TVD, м':>9} {'АО, м':>9} {'X, м':>12} {'Y, м':>12} {'Зенит, °':>8} {'Азимут, °':>9} "
              f"{'DLS':>6}  (DLS — от точки до следующей)")
        for r in shown:
            if r is None:
                print("  ...")
                continue
            dls = "—" if r["DLS, °/30 м"] is None else f"{r['DLS, °/30 м']:.2f}"
            print(f"  {r['MD, м']:>8.0f} {r['TVD, м']:>9.2f} {r['АО, м']:>9.2f} {r['X, м']:>12.1f} {r['Y, м']:>12.1f} "
                  f"{r['Зенит, °']:>8.2f} {r['Азимут, °']:>9.2f} {dls:>6}")
    return status


def _corr_wells(args):
    """Скважины из файлов и варианты схемы — общее начало команд match и layers (--order есть только у layers)."""
    from .correlation import read_schemes
    wells, warn = _corr_load(args)
    if not wells:
        raise ValueError("не удалось прочесть ни одного каротажа (.las)" + ("\n  " + "\n  ".join(warn) if warn else ""))
    schemes = read_schemes(args.tops) if args.tops else []
    if getattr(args, "order", None):
        names = [x.strip() for x in args.order.split(",") if x.strip()]
        if sorted(names) != sorted(w.name for w in wells):
            raise ValueError("--order должен перечислять все скважины: " + ", ".join(w.name for w in wells))
        wells = [next(w for w in wells if w.name == n) for n in names]
    return wells, warn, schemes


def _corr_match(args) -> int:
    """Сопоставление двух скважин по кривой: оценка и перенесённые кровли (черновик)."""
    from .correlation import Scheme, match_report, run_matching, scheme_csv, schemes_json, transferred_scheme
    try:
        wells, warn, schemes = _corr_wells(args)
        by = {w.name: w for w in wells}
        for name, what in ((args.source, "источника"), (args.target, "цели")):
            if name not in by:
                raise ValueError(f"скважины {what} «{name}» нет среди прочитанных: " + ", ".join(by))
        scheme = schemes[0] if schemes else Scheme("основная")
        m = run_matching(by[args.source], by[args.target], scheme, args.role, args.scale, None, args.max_shift, args.band,
                         args.window, args.smooth, args.penalty)
        data = None
        if args.out:
            if Path(args.out).suffix.lower() == ".json":
                data = schemes_json([transferred_scheme(m.transfers, scheme.markers, f"авто: {args.source} → {args.target}")])
            elif Path(args.out).suffix.lower() == ".csv":
                data = scheme_csv(transferred_scheme(m.transfers, scheme.markers, f"авто: {args.source} → {args.target}"))
            else:
                raise ValueError("файл варианта должен быть .json или .csv")
    except (ValueError, OSError, KeyError) as e:
        print(f"Ошибка: {e}")
        return 1
    for msg in warn:
        print(f"Предупреждение: {msg}")
    print("\n".join(match_report(m)))
    print("Сопоставление — черновик: найдено наилучшее из возможных соответствий кривых, а не доказанная корреляция; "
          "перенесённые кровли нужно проверить.\n"
          "Сдвиг в отчёте положителен, когда в целевой скважине эта часть разреза залегает глубже.")
    if data is not None:
        if not m.moved:
            print("Файл варианта не создан: не перенесена ни одна кровля.")
        else:
            Path(args.out).write_bytes(data)
            print(f"Вариант схемы (источник «авто»): {Path(args.out)} — его можно наложить на схеме (--tops).")
    return 0


def _plural(n: int, one: str, few: str, many: str) -> str:
    """Форма слова по числу: 1 строка, 2 строки, 5 строк, 11 строк."""
    n = abs(int(n)) % 100
    if 11 <= n <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(n % 10, many)


def _size_text(n: int) -> str:
    """Размер файла: в байтах, пока меньше килобайта, дальше — в килобайтах."""
    return f"{n} Б" if n < 1024 else f"{n // 1024} КБ"


def _print_table(columns: list[str], rows: list[dict]) -> None:
    """Таблица ровными столбцами: пустое и неопределённое — прочерк, числа — до трёх знаков после запятой,
    но не меньше одного."""
    def fmt(v):
        if v is None or (isinstance(v, float) and not math.isfinite(v)):
            return "—"
        if not isinstance(v, float):
            return str(v)
        s = f"{v:.3f}".rstrip("0")
        return s + "0" if s.endswith(".") else s

    cells = [[fmt(r.get(c)) for c in columns] for r in rows]
    widths = [max([len(c)] + [len(row[i]) for row in cells]) for i, c in enumerate(columns)]
    print("  ".join(c.ljust(w) for c, w in zip(columns, widths)))
    for row in cells:
        print("  ".join(v.ljust(w) for v, w in zip(row, widths)))


def _corr_layers(args) -> int:
    """Пласты между кровлями, сравнение скважин и книга Excel по схеме."""
    from .correlation import compare_rows, correlation_xlsx, layer_columns, layer_rows, rows_csv
    from .correlation.layers import COMPARE_COLUMNS
    try:
        wells, warn, schemes = _corr_wells(args)
        if not schemes or not schemes[0].tops:
            raise ValueError("нужны отметки кровель — задайте --tops (JSON или CSV)")
        scheme, gr_cut = schemes[0], args.gr_cut
        layers = layer_rows(wells, scheme, gr_cut)
        data = None
        if args.out:
            suffix = Path(args.out).suffix.lower()
            if suffix == ".xlsx":
                data = correlation_xlsx(wells, schemes, gr_cut)
            elif suffix == ".csv":
                data = rows_csv(layer_columns(wells, gr_cut), layers)
            else:
                raise ValueError("--out должен быть .xlsx (книга по схеме) или .csv (таблица пластов)")
    except (ValueError, OSError, KeyError, ImportError) as e:
        print(f"Ошибка: {e}")
        return 1
    for msg in warn:
        print(f"Предупреждение: {msg}")
    cols = layer_columns(wells, args.gr_cut)
    print(f"Пласты — интервалы между соседними кровлями ({len(layers)} {_plural(len(layers), 'строка', 'строки', 'строк')}):")
    _print_table(cols, layers)
    cmp_rows = compare_rows(wells, schemes[0], layers)
    print(f"\nСравнение скважин по парам ({len(cmp_rows)} {_plural(len(cmp_rows), 'пара', 'пары', 'пар')}):")
    _print_table(COMPARE_COLUMNS, cmp_rows)
    if not cmp_rows:
        print("  расстояние и наклон не считаются: нет координат устьев или общих пластов")
    if data is not None:
        Path(args.out).write_bytes(data)
        print(f"\nФайл: {Path(args.out)} ({_size_text(len(data))})")
    return 0


def _corr_petro(args) -> int:
    """Петрофизика по кривым: свойства пластов (Кгл, Кп, Кв, Кпр) и таблица РИГИС."""
    from .correlation import (PETRO_COLUMNS, RIGIS_COLUMNS, PetroParams, missing_curves, petro_rows, rigis_rows, rigis_xlsx,
                              rows_csv)
    try:
        wells, warn, schemes = _corr_wells(args)
        if not schemes or not schemes[0].tops:
            raise ValueError("нужны отметки кровель — задайте --tops (JSON или CSV)")
        p = PetroParams(args.gr_min, args.gr_max, args.vsh, args.phi_from, args.rhoma, args.rhofl, args.phi_shale, args.rw,
                        args.a, args.m, args.n, args.perm_a, args.perm_n, args.vsh_max, args.phi_min, args.sw_max)
        p.validate()
        rows = petro_rows(wells, schemes[0], p)
        data = None
        if args.out:
            suffix = Path(args.out).suffix.lower()
            if suffix == ".xlsx":
                data = rigis_xlsx(rigis_rows(wells, schemes[0], p))
            elif suffix == ".csv":
                data = rows_csv(RIGIS_COLUMNS, rigis_rows(wells, schemes[0], p))
            else:
                raise ValueError("--out должен быть .xlsx (таблица РИГИС) или .csv")
    except (ValueError, OSError, KeyError, ImportError) as e:
        print(f"Ошибка: {e}")
        return 1
    for msg in warn:
        print(f"Предупреждение: {msg}")
    print("Петрофизика по кривым — экспресс-оценка, параметры одни на все скважины:")
    for line in p.describe():
        print(f"  {line}")
    for w in wells:
        gaps = missing_curves(w, p)
        if not gaps:
            print(f"  {w.name}: есть все нужные кривые — ГК, {'нейтронная' if p.phi_from == 'nphi' else 'плотность'}, УЭС")
        for msg in gaps:
            print(f"  {w.name}: {msg}")
    print(f"\nСвойства пластов ({len(rows)} {_plural(len(rows), 'строка', 'строки', 'строк')}):")
    _print_table(PETRO_COLUMNS, rows)
    print("\nСвойства — медианы по точкам каротажа внутри пласта (по коллекторской части, если она есть); "
          "«Коллектор» — доля коллекторских точек, пласт считается коллектором, когда их не меньше половины.")
    print("Это черновик: параметры нужно задать по своему объекту (керн, опробование), результат проверяет геолог.")
    if data is not None:
        Path(args.out).write_bytes(data)
        print(f"\nФайл: {Path(args.out)} ({_size_text(len(data))}) — таблица РИГИС: открывается на странице «Подбор компоновки»")
    return 0


def cmd_corr(args):
    """Корреляционные схемы скважин."""
    return {"panel": _corr_panel, "survey": _corr_survey, "match": _corr_match, "layers": _corr_layers,
            "petro": _corr_petro}[args.corr_command](args)


def cmd_info(args):
    """Информация о пакете."""
    import retools
    print(f"retools {retools.__version__}")
    print("Порт расчётника RE Tools (Excel/VBA) на Python; корреляционные схемы скважин.")
    print("Модули: rigis, completion, forecast, gtm_calc, fa, jd, cpvt, pvt_mbe, pallets, correlation")
    print("\nКоманды:")
    print("  calc  — профиль добычи: рейтинг ГТМ и «Расчёт добычи»")
    print("  corr  — корреляционные схемы: panel (картинка), survey (проверка инклинометрии),\n"
          "         match (сопоставление скважин и перенос кровлей), layers (пласты и сравнение скважин),\n"
          "         petro (петрофизика по кривым и таблица РИГИС)")
    print("  fa    — факторный анализ отклонений Qн")
    print("  pvt   — PVT-свойства при заданном давлении")
    print("  info  — эта справка")
    return 0


def _version() -> str:
    import retools
    return retools.__version__


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="retools",
                                     description="Порт RE Tools на Python")
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    sub = parser.add_subparsers(dest="command")

    # calc
    p_calc = sub.add_parser("calc", help="профиль добычи скважины (рейтинг ГТМ и «Расчёт добычи»)")
    p_calc.add_argument("--book", help="книга RE Tools (.xlsm): строка рейтинга и лист объекта из неё")
    p_calc.add_argument("--well", type=int, default=1, help="№ скважины в рейтинге (сверху вниз), по умолчанию 1")
    p_calc.add_argument("--months", type=int, default=None,
                        help="месяцев прогноза; по умолчанию — длительность из рейтинга (для скважины из "
                             "параметров — 24)")
    p_calc.add_argument("--drainage", choices=("book", "stadium"), default="book",
                        help="площадь дренирования в запасах: book — как в книге (полоса 2·R·L учтена дважды), "
                             "stadium — 2·R·L + π·R²")
    g_well = p_calc.add_argument_group("скважина и пласт (без --book)")
    g_well.add_argument("--perm", type=float, default=250, help="проницаемость, мД")
    g_well.add_argument("--h", type=float, default=20, help="эфф. мощность, м")
    g_well.add_argument("--phi", type=float, default=0.18, help="пористость")
    g_well.add_argument("--sw", type=float, default=0.3, help="нач. водонасыщенность")
    g_well.add_argument("--pres", type=float, default=110, help="нач. Рпл, атм")
    g_well.add_argument("--pwf", type=float, default=50, help="целевое Рзаб, атм")
    g_well.add_argument("--len", type=float, default=0, help="длина ГС, м (0 — вертикальная скважина)")
    g_well.add_argument("--kv", type=float, default=0.1, help="Kv/Kh")
    g_well.add_argument("--rw", type=float, default=0.1, help="радиус скважины, м")
    g_well.add_argument("--tss", type=float, default=10, help="время выхода на режим (Tзап), сут")
    g_well.add_argument("--flood", type=float, default=0.5, help="доля заводняемых толщин")
    g_well.add_argument("--rcontour", type=float, default=400, help="R контура, м")
    g_lim = p_calc.add_argument_group("ограничения и режим (без --book)")
    g_lim.add_argument("--qmin", type=float, default=1, help="мин. Qн, т/сут")
    g_lim.add_argument("--wc", type=float, default=98, help="предельная обводнённость, %%")
    g_lim.add_argument("--maxdp", type=float, default=350, help="макс. депрессия, атм")
    g_lim.add_argument("--koper", type=float, default=0.95, help="коэффициент эксплуатации")
    g_lim.add_argument("--inj-start", type=int, default=0, help="начало ППД, мес (0 — без ППД)")
    g_lim.add_argument("--inj-ratio", type=float, default=1.0, help="ППД/доб")
    g_lim.add_argument("--inj-p", type=float, default=200, help="Рбуф ППД, атм")
    g_lim.add_argument("--inj-max", type=float, default=1500, help="макс. приёмистость, м³/сут")
    g_lim.add_argument("--vrr-max", type=float, default=1.5, help="макс. компенсация")

    # fa
    p_fa = sub.add_parser("fa", help="факторный анализ")
    p_fa.add_argument("--base", required=True,
                      help="базовый сценарий: Qж,обв,Qн,Рзаб,Рпл")
    p_fa.add_argument("--new", required=True,
                      help="новый сценарий: Qж,обв,Qн,Рзаб,Рпл")

    # pvt
    p_pvt = sub.add_parser("pvt", help="PVT-свойства")
    p_pvt.add_argument("--pressure", type=float, default=110, help="давление, атм")

    # corr: корреляционные схемы
    p_corr = sub.add_parser("corr", help="корреляционные схемы скважин: каротаж LAS и инклинометрия .dev")
    c_sub = p_corr.add_subparsers(dest="corr_command")
    p_cp = c_sub.add_parser("panel", help="схема картинкой: PNG, SVG или PDF")
    p_cp.add_argument("files", nargs="+", help="файлы .las (каротаж) и .dev (инклинометрия); пары подбираются по имени скважины")
    p_cp.add_argument("--tops", help="отметки кровель: JSON или CSV (второй и следующие варианты рисуются пунктиром)")
    p_cp.add_argument("--scale", choices=("md", "tvd", "ao"), default="tvd", help="шкала глубины (по умолчанию tvd)")
    p_cp.add_argument("--order", help="скважины слева направо через запятую (по умолчанию — как заданы)")
    p_cp.add_argument("--range", type=float, nargs=2, metavar=("ВЕРХ", "НИЗ"), help="интервал глубины, м")
    p_cp.add_argument("--spacing", choices=("equal", "distance"), default="equal",
                      help="интервалы между скважинами: equal — равные, distance — по расстоянию вдоль разреза")
    p_cp.add_argument("--gr-cut", type=float, default=None, help="отсечка ГК, API: ниже неё полоса коллектора")
    p_cp.add_argument("--no-traj", action="store_true", help="без колонки ствола")
    p_cp.add_argument("--sheet", default=None, help="вертикальный масштаб листа: 1:200, 1:500, 1:1000 (без него — высота 24 см)")
    p_cp.add_argument("--dpi", type=int, default=150, help="разрешение PNG, точек на дюйм листа (по умолчанию 150)")
    p_cp.add_argument("--out", default="корреляционная_схема.png", help="файл картинки: .png, .svg или .pdf")
    p_cs = c_sub.add_parser("survey", help="проверка инклинометрии: сводка и замечания")
    p_cs.add_argument("files", nargs="+", help="файлы .dev")
    p_cs.add_argument("--all", action="store_true", help="все точки инклинометрии, а не выборка")
    p_cm = c_sub.add_parser("match", help="сопоставление скважин по кривой: оценка и перенос кровлей (черновик)")
    p_cm.add_argument("files", nargs="+", help="файлы .las (каротаж) и .dev (инклинометрия); пары подбираются по имени скважины")
    p_cm.add_argument("--source", required=True, help="скважина-источник: где кровли уже отбиты")
    p_cm.add_argument("--target", required=True, help="скважина-цель: куда перенести кровли")
    p_cm.add_argument("--tops", help="отметки кровель источника: JSON или CSV (без него — только оценка сопоставления)")
    p_cm.add_argument("--role", default="gr",
                      help="кривая: роль (gr, res, nphi, rhob, dt, sp) или мнемоника, общая для обеих скважин (по умолчанию gr)")
    p_cm.add_argument("--scale", choices=("tvd", "md"), default="tvd", help="шкала сопоставления (по умолчанию tvd)")
    p_cm.add_argument("--max-shift", type=float, default=50.0, help="предел постоянного сдвига, м (по умолчанию 50)")
    p_cm.add_argument("--band", type=float, default=10.0, help="насколько соответствие может отойти от сдвига, м (по умолчанию 10)")
    p_cm.add_argument("--window", type=float, default=10.0, help="окно оценки кровли ±половина, м (по умолчанию 10)")
    p_cm.add_argument("--smooth", type=float, default=1.0, help="сглаживание перед сопоставлением, м (по умолчанию 1)")
    p_cm.add_argument("--penalty", type=float, default=1.0,
                      help="плата за деформацию: 0 — свободная, чем больше, тем сильнее соответствие держится сдвига (по умолчанию 1)")
    p_cm.add_argument("--out", default=None,
                      help="файл варианта с перенесёнными кровлями: .json или .csv (пригоден для --tops); без него — только отчёт")
    p_cl = c_sub.add_parser("layers", help="пласты между кровлями и сравнение скважин; книга Excel по схеме")
    p_cl.add_argument("files", nargs="+", help="файлы .las (каротаж) и .dev (инклинометрия); пары подбираются по имени скважины")
    p_cl.add_argument("--tops", required=True, help="отметки кровель: JSON или CSV (основной вариант)")
    p_cl.add_argument("--order", help="скважины слева направо через запятую (пары для сравнения — в этом порядке)")
    p_cl.add_argument("--gr-cut", type=float, default=None, help="отсечка ГК, API: ниже неё — коллектор (доля в пласте)")
    p_cl.add_argument("--out", default=None, help=".xlsx — книга по схеме, .csv — таблица пластов; без него — только отчёт")
    from .correlation.petro import VSH_MODELS
    p_ct = c_sub.add_parser("petro", help="петрофизика по кривым: Кгл, Кп, Кв, Кпр по пластам; таблица РИГИС")
    p_ct.add_argument("files", nargs="+", help="файлы .las (каротаж) и .dev (инклинометрия); пары подбираются по имени скважины")
    p_ct.add_argument("--tops", required=True, help="отметки кровель: JSON или CSV (основной вариант)")
    p_ct.add_argument("--order", help="скважины слева направо через запятую")
    p_ct.add_argument("--gr-min", type=float, default=40.0, help="ГК чистого коллектора, API (по умолчанию 40)")
    p_ct.add_argument("--gr-max", type=float, default=120.0, help="ГК глин, API (по умолчанию 120)")
    p_ct.add_argument("--vsh", choices=tuple(VSH_MODELS), default="larionov_young",
                      help="модель глинистости: linear — линейная, larionov_young — Ларионов, молодые отложения (по умолчанию), "
                           "larionov_old — Ларионов, древние породы, stieber — Стибера")
    p_ct.add_argument("--phi-from", choices=("rhob", "nphi"), default="rhob", help="пористость: по плотности (по умолчанию) или по нейтронной")
    p_ct.add_argument("--rhoma", type=float, default=2.65, help="плотность скелета, г/см³ (по умолчанию 2,65)")
    p_ct.add_argument("--rhofl", type=float, default=1.0, help="плотность флюида, г/см³ (по умолчанию 1,0)")
    p_ct.add_argument("--phi-shale", type=float, default=0.0, help="пористость глин для Кп эфф (по умолчанию 0 — без поправки)")
    p_ct.add_argument("--rw", type=float, default=0.1, help="сопротивление пластовой воды, Ом·м (по умолчанию 0,1)")
    p_ct.add_argument("--a", type=float, default=1.0, help="Арчи: коэффициент a (по умолчанию 1)")
    p_ct.add_argument("--m", type=float, default=2.0, help="Арчи: показатель цементации m (по умолчанию 2)")
    p_ct.add_argument("--n", type=float, default=2.0, help="Арчи: показатель насыщения n (по умолчанию 2)")
    p_ct.add_argument("--perm-a", type=float, default=100000.0, help="Кпр = perm-a·Кп эфф^perm-n, мД (по умолчанию 100000)")
    p_ct.add_argument("--perm-n", type=float, default=4.5, help="показатель степени в Кпр (по умолчанию 4,5)")
    p_ct.add_argument("--vsh-max", type=float, default=0.4, help="отсечка коллектора по Кгл, д.ед. (по умолчанию 0,4)")
    p_ct.add_argument("--phi-min", type=float, default=0.1, help="отсечка коллектора по Кп эфф, д.ед. (по умолчанию 0,1)")
    p_ct.add_argument("--sw-max", type=float, default=0.6, help="отсечка коллектора по Кв, д.ед. (по умолчанию 0,6)")
    p_ct.add_argument("--out", default=None,
                      help=".xlsx — таблица РИГИС (лист открывается на странице «Подбор компоновки»), .csv — та же таблица; без него — только отчёт")

    sub.add_parser("info", help="справка")
    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    if args.command == "corr" and not args.corr_command:
        print("Команды corr:\n  panel   — схема картинкой (PNG, SVG, PDF)\n  survey  — проверка инклинометрии\n"
              "  match   — сопоставление скважин по кривой и перенос кровлей\n"
              "  layers  — пласты между кровлями и сравнение скважин\n"
              "  petro   — петрофизика по кривым и таблица РИГИС\n\n"
              "Пример:\n  python -m retools corr panel скв1.las скв1.dev скв2.las скв2.dev --out схема.pdf --sheet 1:500")
        return 0

    handlers = {"calc": cmd_calc, "fa": cmd_fa, "pvt": cmd_pvt, "corr": cmd_corr, "info": cmd_info}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
