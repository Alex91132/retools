# -*- coding: utf-8 -*-
"""Траектория ствола: MD → TVD, координаты, абсолютные отметки; контроль инклинометрии.

Метод минимума кривизны — общепринятый пересчёт инклинометрии: между соседними
точками ствол считается дугой. Им проверяем TVD и координаты, записанные
экспортёром в файл, и достраиваем их, если в файле только зенитные углы и азимуты.
Азимут отсчитывается по часовой стрелке от оси Y (севера):
dx = sin(аз)·sin(зен), dy = cos(аз)·sin(зен).

Соглашения: MD и TVD растут вниз от устья; z — абсолютная отметка (TVDSS),
вниз — меньше; kb — альтитуда устья.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .io import Survey

TOL = 0.5                                    # допуск сверки TVD/координат с файлом, м


def min_curvature(md: np.ndarray, incl: np.ndarray, azim: np.ndarray
                  ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Накопленные смещения (dY, dX, dTVD) от первой точки — метод минимума кривизны."""
    i1, i2 = np.radians(incl[:-1]), np.radians(incl[1:])
    a1, a2 = np.radians(azim[:-1]), np.radians(azim[1:])
    cosb = np.cos(i1) * np.cos(i2) + np.sin(i1) * np.sin(i2) * np.cos(a2 - a1)
    b = np.arccos(np.clip(cosb, -1.0, 1.0))
    rf = np.divide(2.0 * np.tan(b / 2.0), b, out=np.ones_like(b), where=b > 1e-9)
    half = np.diff(md) / 2.0 * rf
    dn = half * (np.sin(i1) * np.cos(a1) + np.sin(i2) * np.cos(a2))
    de = half * (np.sin(i1) * np.sin(a1) + np.sin(i2) * np.sin(a2))
    dtv = half * (np.cos(i1) + np.cos(i2))
    cum = lambda v: np.concatenate([[0.0], np.cumsum(v)])   # noqa: E731
    return cum(dn), cum(de), cum(dtv)


def dogleg(incl: np.ndarray, azim: np.ndarray) -> np.ndarray:
    """Угол искривления между соседними точками, градусы."""
    i1, i2 = np.radians(incl[:-1]), np.radians(incl[1:])
    a1, a2 = np.radians(azim[:-1]), np.radians(azim[1:])
    cosb = np.cos(i1) * np.cos(i2) + np.sin(i1) * np.sin(i2) * np.cos(a2 - a1)
    return np.degrees(np.arccos(np.clip(cosb, -1.0, 1.0)))


def _tangent_interp(md: np.ndarray, md0: np.ndarray, v: np.ndarray, slope: np.ndarray) -> np.ndarray:
    """Линейная интерполяция; за пределами инклинометрии — вдоль касательной на конце."""
    out = np.interp(md, md0, v)
    lo, hi = md < md0[0], md > md0[-1]
    if lo.any():
        out[lo] = v[0] + (md[lo] - md0[0]) * slope[0]
    if hi.any():
        out[hi] = v[-1] + (md[hi] - md0[-1]) * slope[-1]
    return out


def _mean_angle(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2((np.sin(np.radians(a)) + np.sin(np.radians(b))) / 2,
                                 (np.cos(np.radians(a)) + np.cos(np.radians(b))) / 2))


def _float(v) -> float | None:
    try:
        out = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _xy_error(md, incl, azim, x, y) -> float:
    """Наибольшее расхождение координат ствола с методом минимума кривизны, м."""
    dn, de, _ = min_curvature(md, incl, azim)
    return float(np.hypot(dn - (y - y[0]), de - (x - x[0])).max())


def _fit_rotation(md, incl, azim, x, y) -> float:
    """Угол поворота азимутов, при котором ствол по углам совпадает с координатами X/Y, °."""
    coarse = np.arange(-60.0, 60.01, 0.5)
    best = coarse[int(np.argmin([_xy_error(md, incl, azim + g, x, y) for g in coarse]))]
    fine = np.arange(best - 0.5, best + 0.501, 0.01)
    return float(fine[int(np.argmin([_xy_error(md, incl, azim + g, x, y) for g in fine]))])


@dataclass(frozen=True)
class Trajectory:
    name: str
    md: np.ndarray
    x: np.ndarray                            # координата X точки ствола, м
    y: np.ndarray                            # координата Y точки ствола, м
    z: np.ndarray                            # абсолютная отметка (TVDSS), м
    incl: np.ndarray                         # зенитный угол, град
    azim: np.ndarray                         # азимут (от севера по часовой), град — в системе координат X/Y
    kb: float                                # альтитуда устья, м
    x0: float = math.nan                     # устье; NaN — координаты устья не заданы
    y0: float = math.nan
    declination: float = math.nan            # магнитное склонение из шапки файла, °
    azim_offset: float = 0.0                 # насколько повернуты азимуты файла, чтобы согласовать с X/Y, °
    notes: tuple[str, ...] = ()              # как файл приведён к соглашениям модуля

    @property
    def tvd(self) -> np.ndarray:
        return self.kb - self.z

    @property
    def td(self) -> float:
        return float(self.md[-1])

    @property
    def azim_file(self) -> np.ndarray:
        """Азимуты как в файле (до приведения к координатам)."""
        return (self.azim - self.azim_offset) % 360.0

    def sample(self, md) -> dict[str, np.ndarray]:
        """x, y, z, tvd, incl, azim на заданных MD (число или массив)."""
        md = np.atleast_1d(np.asarray(md, dtype=float))
        inc = np.radians(self.incl)
        az = np.radians(np.degrees(np.unwrap(np.radians(self.azim))))   # без скачков 359° → 1°
        out = {
            "x": _tangent_interp(md, self.md, self.x, np.sin(inc) * np.sin(az)),
            "y": _tangent_interp(md, self.md, self.y, np.sin(inc) * np.cos(az)),
            "z": _tangent_interp(md, self.md, self.z, -np.cos(inc)),
            "incl": np.interp(md, self.md, self.incl),
            "azim": np.interp(md, self.md, np.degrees(az)) % 360.0,
        }
        out["tvd"] = self.kb - out["z"]
        return out

    def tvd_at(self, md) -> np.ndarray:
        return self.sample(md)["tvd"]

    def z_at(self, md) -> np.ndarray:
        return self.sample(md)["z"]

    def x_at(self, md) -> np.ndarray:
        return self.sample(md)["x"]

    def y_at(self, md) -> np.ndarray:
        return self.sample(md)["y"]

    def md_at_tvd(self, tvd: float) -> np.ndarray:
        """MD всех пересечений уровня TVD (в наклонном стволе уровень может проходить и дважды)."""
        diff = self.tvd - tvd
        cross = np.nonzero(np.sign(diff[:-1]) * np.sign(diff[1:]) < 0)[0]
        out = [self.md[i] - diff[i] * (self.md[i + 1] - self.md[i]) / (diff[i + 1] - diff[i]) for i in cross]
        out += [float(m) for m, d in zip(self.md, diff) if d == 0]
        return np.unique(np.round(out, 6))

    def departure(self, md) -> np.ndarray:
        """Горизонтальное отходление от устья, м (координаты устья не заданы — от первой точки)."""
        x0 = self.x[0] if math.isnan(self.x0) else self.x0
        y0 = self.y[0] if math.isnan(self.y0) else self.y0
        s = self.sample(md)
        return np.hypot(s["x"] - x0, s["y"] - y0)

    def dls(self, unit: float = 30.0) -> np.ndarray:
        """Интенсивность искривления на интервалах между точками, °/unit м."""
        return dogleg(self.incl, self.azim) / np.diff(self.md) * unit

    def check(self, tol: float = TOL, dls_max: float = 3.0, step_max: float = 50.0) -> list[str]:
        """Замечания по инклинометрии на русском; пустой список — замечаний нет.

        dls_max — допустимая интенсивность искривления, °/30 м (3 — обычный предел для
        спуска фильтров и пакеров).
        """
        out = list(self.notes)
        if len(self.md) < 2:
            out.append("в инклинометрии одна точка — ствол вне её продолжён вертикально вниз")
            return out
        step = np.diff(self.md)
        if self.md[0] > 5.0:
            out.append(f"инклинометрия начинается с MD {self.md[0]:.0f} м, а не с устья")
        curved = np.maximum(self.incl[:-1], self.incl[1:]) > 0.5        # на вертикальных участках шаг не важен
        big = np.nonzero((step > step_max) & curved)[0]
        if len(big):
            i = int(big[step[big].argmax()])
            out.append(f"шаг больше {step_max:g} м на {len(big)} интервалах с наклоном (максимальный {step[i]:.0f} м "
                       f"на MD {self.md[i]:.0f} м) — между точками ствол восстановлен интерполяцией")
        dn, de, dtv = min_curvature(self.md, self.incl, self.azim)
        err = np.abs(dtv - (self.tvd - self.tvd[0]))
        if err.max() > tol:
            out.append(f"TVD расходится с методом минимума кривизны на {err.max():.1f} м "
                       f"(MD {self.md[int(err.argmax())]:.0f} м) — проверьте зенитные углы и азимуты")
        err_xy = np.hypot(dn - (self.y - self.y[0]), de - (self.x - self.x[0]))
        if err_xy.max() > tol:
            out.append(f"координаты X/Y расходятся с методом минимума кривизны на {err_xy.max():.1f} м "
                       f"(MD {self.md[int(err_xy.argmax())]:.0f} м)")
        dl = self.dls()
        over = np.nonzero(np.round(dl, 1) > dls_max)[0]                 # сравнение с точностью подписи: 3,0 при пределе 3 — норма
        if len(over):
            i = int(over[np.round(dl[over], 1).argmax()])             # из равных (с точностью подписи) — первый: результат одинаков на любой платформе
            out.append(f"интенсивность искривления до {dl[i]:.1f}°/30 м на MD {self.md[i]:.0f} м "
                       f"— больше {dls_max:g}°/30 м (предел для спуска фильтров и пакеров)")
        return out

    def rows(self) -> list[dict]:
        """Точки инклинометрии для таблицы и экспорта; DLS — на интервале от точки до следующей.
        Числа округлены до миллиметра и тысячной градуса — как они записаны в исходнике."""
        dl = self.dls()
        return [{"MD, м": round(float(m), 3), "TVD, м": round(float(t), 3), "АО, м": round(float(z), 3),
                 "X, м": round(float(x), 3), "Y, м": round(float(y), 3), "Зенит, °": round(float(i), 3),
                 "Азимут, °": round(float(a), 3),
                 "DLS, °/30 м": round(float(dl[k]), 3) if k < len(dl) else None}
                for k, (m, t, z, x, y, i, a) in enumerate(zip(self.md, self.tvd, self.z, self.x, self.y,
                                                              self.incl, self.azim))]

    @classmethod
    def vertical(cls, name: str, kb: float = 0.0, td: float = 0.0) -> "Trajectory":
        """Вертикальный ствол: TVD = MD, когда инклинометрии нет."""
        td = max(float(td), 1.0)
        return cls(name=name, md=np.array([0.0, td]), x=np.zeros(2), y=np.zeros(2),
                   z=np.array([kb, kb - td]), incl=np.zeros(2), azim=np.zeros(2), kb=kb, x0=0.0, y0=0.0)

    @classmethod
    def from_stations(cls, name: str, md, incl, azim, kb: float, x0: float = 0.0, y0: float = 0.0,
                      notes: tuple[str, ...] = ()) -> "Trajectory":
        """Траектория по зенитным углам и азимутам (метод минимума кривизны)."""
        md, incl, azim = (np.asarray(v, dtype=float) for v in (md, incl, azim))
        dn, de, dtv = min_curvature(md, incl, azim)
        return cls(name=name, md=md, x=x0 + de, y=y0 + dn, z=kb - dtv, incl=incl, azim=azim % 360.0,
                   kb=kb, x0=x0, y0=y0, notes=notes)

    @classmethod
    def from_survey(cls, survey: Survey) -> "Trajectory":
        """Траектория из прочитанного файла; как файл приведён к соглашениям модуля — в notes и check()."""
        c, meta, notes = survey.columns, survey.meta, []
        order = np.argsort(np.asarray(c["md"], dtype=float), kind="stable")
        col = lambda k: np.asarray(c[k], dtype=float)[order]            # noqa: E731  столбцы в порядке MD
        md = col("md")
        keep = np.concatenate([[True], np.diff(md) > 0])                 # продублированные MD — один раз
        if not keep.all():
            notes.append("продублированные MD оставлены один раз")
            col = lambda k: np.asarray(c[k], dtype=float)[order][keep]   # noqa: E731
            md = md[keep]

        x0, y0 = _float(meta.get("x0")), _float(meta.get("y0"))
        kb = _float(meta.get("kb"))
        if kb is None:
            kb = 0.0
            notes.append("альтитуда устья не задана — принята 0 м, абсолютные отметки отсчитываются от устья")

        tvd = col("tvd") if "tvd" in c else None
        z = None
        if tvd is not None and "z" in c:
            # Z в разных экспортах отсчитывают по-разному: абсолютная отметка, глубина от устья
            # или «вниз от уровня моря» (Petrel: Z = TVD − KB). Различаем по TVD и KB.
            zf, want = col("z"), kb - tvd
            opts = (zf, kb - zf, -zf)
            err = [float(np.abs(v - want).max()) for v in opts]
            kind = int(np.argmin(err))
            z = opts[kind] if err[kind] <= TOL else want
            if err[kind] > TOL:
                notes.append(f"столбец Z не согласован с TVD и KB (расхождение {err[kind]:.1f} м) — отметки взяты по TVD")
        elif tvd is not None:
            z = kb - tvd
        elif "z" in c:
            z = col("z")
            notes.append("столбца TVD нет — вертикальная глубина взята по отметкам Z")

        x = col("x") if "x" in c else None
        y = col("y") if "y" in c else None
        if (x is None or y is None) and "dx" in c and "dy" in c:
            x, y = (0.0 if x0 is None else x0) + col("dx"), (0.0 if y0 is None else y0) + col("dy")
            notes.append("координаты ствола восстановлены по отходлению DX/DY")
        xy_file = x is not None and y is not None

        has_angles = "incl" in c and "azim" in c
        if has_angles:
            incl = col("incl")
            azim = np.degrees(np.unwrap(np.radians(col("azim"))))
            dn, de, dtv = min_curvature(md, incl, azim)
        if x is None or y is None or z is None:
            if not has_angles:
                raise ValueError(f"{survey.source}: в инклинометрии нет ни зенита с азимутом, ни координат ствола")
            if x is None or y is None:
                x, y = (0.0 if x0 is None else x0) + de, (0.0 if y0 is None else y0) + dn
                notes.append("координаты ствола построены методом минимума кривизны"
                             + ("" if x0 is not None else " от точки (0, 0): устье не задано"))
            if z is None:
                z = kb - dtv
                notes.append("TVD построен методом минимума кривизны")
        elif not has_angles:                    # углов в файле нет — восстанавливаем по координатам ствола
            dx, dy, dtv = np.diff(x), np.diff(y), -np.diff(z)
            seg_i = np.degrees(np.arctan2(np.hypot(dx, dy), dtv))
            seg_a = np.degrees(np.arctan2(dx, dy))
            incl = np.concatenate([[seg_i[0]], (seg_i[:-1] + seg_i[1:]) / 2, [seg_i[-1]]])
            azim = np.concatenate([[seg_a[0]], _mean_angle(seg_a[:-1], seg_a[1:]), [seg_a[-1]]]) % 360.0
            notes.append("зенитные углы и азимуты восстановлены по координатам ствола")

        decl, offset = _float(meta.get("declination")), 0.0
        if has_angles and xy_file and len(md) > 2 and _xy_error(md, incl, azim, x, y) > TOL:
            # Petrel пишет AZIM от магнитного севера, а X/Y считает уже с поправкой на склонение.
            # Приводим азимуты к координатам: сначала пробуем склонение из шапки, иначе подбираем угол.
            cands = ([decl, -decl] if decl is not None else []) + [_fit_rotation(md, incl, azim, x, y)]
            err = [_xy_error(md, incl, azim + c, x, y) for c in cands]
            k = int(np.argmin(err))
            if err[k] <= TOL:
                offset, azim = float(cands[k]), azim + cands[k]
                notes.append(f"азимуты файла приведены к координатам X/Y поворотом на {offset:+.2f}°"
                             + (" (магнитное склонение из шапки)" if decl is not None and k < 2 else
                                " — в шапке нет магнитного склонения, угол подобран по стволу"))
        if has_angles and "dls" in c and len(md) > 2:
            file_dls, step = col("dls")[1:], float(np.median(np.diff(md)))
            dl = dogleg(incl, azim)
            per30 = dl / np.diff(md) * 30.0
            if not (np.nanmax(np.abs(file_dls - per30)) <= 0.05 or
                    np.isnan(file_dls).all()):        # не °/30 м — смотрим, что именно записал экспортёр
                if np.nanmax(np.abs(file_dls - dl)) <= 0.05:
                    notes.append(f"столбец DLS файла — угол искривления между точками, ° (шаг {step:g} м), "
                                 f"а не °/30 м: в пересчёте максимум {per30.max():.1f}°/30 м")
                else:
                    notes.append("столбец DLS не согласуется с зенитными углами и азимутами")

        return cls(name=survey.name, md=md, x=np.asarray(x, float), y=np.asarray(y, float), z=np.asarray(z, float),
                   incl=np.asarray(incl, float), azim=np.asarray(azim, float) % 360.0, kb=kb,
                   x0=math.nan if x0 is None else x0, y0=math.nan if y0 is None else y0,
                   declination=math.nan if decl is None else decl, azim_offset=offset, notes=tuple(notes))


__all__ = ["TOL", "Trajectory", "dogleg", "min_curvature"]
