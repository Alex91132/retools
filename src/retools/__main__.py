# -*- coding: utf-8 -*-
"""CLI retools: расчёт добычи, факторный анализ, PVT-свойства.

Использование:
    python -m retools calc --book RE_Tools.xlsm --well 1 --months 60
    python -m retools calc --perm 250 --h 20 --phi 0.18 --sw 0.3 --pres 110 --pwf 50
    python -m retools fa --base 200,10,150,80,120 --new 210,0,170,90,110
    python -m retools pvt --pressure 110

calc — порт листов «Рейтинг ГТМ» и «Расчёт добычи» (retools.gtm_calc): строка
рейтинга по одной скважине и её помесячный расчёт — истощаемая и заводняемая
части пласта, ППД, остановка по минимальному Qн и предельной обводнённости.
"""
import argparse
import datetime as dt
import math
import sys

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


def cmd_info(args):
    """Информация о пакете."""
    import retools
    print(f"retools {retools.__version__}")
    print("Порт расчётника RE Tools (Excel/VBA) на Python.")
    print("Модули: rigis, completion, forecast, gtm_calc, fa, jd, cpvt, pvt_mbe, pallets")
    print("\nКоманды:")
    print("  calc  — профиль добычи: рейтинг ГТМ и «Расчёт добычи»")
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

    sub.add_parser("info", help="справка")
    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    handlers = {"calc": cmd_calc, "fa": cmd_fa, "pvt": cmd_pvt, "info": cmd_info}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
