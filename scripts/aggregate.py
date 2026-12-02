"""Liczy wszystkie zestawienia dla strony i zapisuje data/krakow.json.

Kroki:
 1. Średnie dobowe PM10/PM2.5 dla każdej stacji (min. 18 godzin pomiarów), średnia miejska ze stacji.
 2. Szeregi dla lat kalendarzowych (365 dni, 29 lutego pominięty), średnie 1.01–<ostatni dzień>, dni powyżej normy.
 3. Temperatura IMGW (Kraków-Balice): zimy (gru–lut), korelacje, stężenie wg temperatury dnia w sezonie grzewczym.
 4. Normalizacja do temperatury: log(PM) = efekt roku + f(temperatura), wartość przeliczona na typową temperaturę dnia.

Użycie:
    python3 scripts/aggregate.py                      # ostatni pełny dzień = wczoraj
    python3 scripts/aggregate.py --last 2026-12-01
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIM = {'PM10': 50, 'PM2.5': 15}          # PM10: norma dobowa UE; PM2.5: zalecenie WHO 2021
FIRST_YEAR = 2004
MIN_DAYS = 300                            # rok pokazywany, jeśli ma tyle dni z pomiarem
IMGW_STATION = '350190566'                # Kraków-Balice
PERIOD_STARTS = [2005, 2013, 2020]        # okresy do porównań zależności od temperatury


def doy_dates(y):
    d, out = dt.date(y, 1, 1), []
    while d.year == y:
        if not (d.month == 2 and d.day == 29):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def mean(a, nd=2):
    a = [x for x in a if x is not None]
    return round(sum(a) / len(a), nd) if a else None


# ---------- 1-2. PM ----------
def pm_years(last):
    seen, hours = set(), defaultdict(lambda: defaultdict(list))
    for f in sorted((ROOT / 'raw' / 'gios').glob('h_*.json')):
        for r in json.loads(f.read_text()):
            code = r['Kod stanowiska']
            if r['Wartość'] is None or not code.endswith('-1g'):   # tylko automatyczne pomiary godzinowe
                continue
            k = (code, r['Data'])
            if k in seen:
                continue
            seen.add(k)
            pol = 'PM2.5' if '-PM2.5-' in code else 'PM10'
            t = dt.datetime.strptime(r['Data'], '%Y-%m-%d %H:%M:%S') - dt.timedelta(hours=1)
            if t.date() > last:
                continue
            hours[(pol, r['Nazwa stacji'])][t.date()].append(r['Wartość'])
    cut = (last.month, last.day)
    res = {}
    for pol in ('PM10', 'PM2.5'):
        stations = sorted(k[1] for k in hours if k[0] == pol)
        daily = {s: {d: sum(v) / len(v) for d, v in hours[(pol, s)].items() if len(v) >= 18} for s in stations}
        years = {}
        for y in range(FIRST_YEAR, last.year + 1):
            ser, nst = [], set()
            for d in doy_dates(y):
                vals = [(s, daily[s][d]) for s in stations if d in daily[s]]
                nst.update(s for s, _ in vals)
                ser.append(round(sum(v for _, v in vals) / len(vals), 1) if vals else None)
            have = [x for x in ser if x is not None]
            if len(have) < MIN_DAYS and y != last.year:
                continue
            ytd = [x for d, x in zip(doy_dates(y), ser) if (d.month, d.day) <= cut and x is not None]
            st = {}
            for s in stations:
                v = [daily[s][d] for d in doy_dates(y) if d in daily[s] and (d.month, d.day) <= cut]
                if len(v) >= 200:
                    st[s] = {'mean': round(sum(v) / len(v), 1), 'n': len(v), 'over': sum(x > LIM[pol] for x in v)}
            full = y != last.year
            years[y] = {'s': ser, 'stations': sorted(nst),
                        'ytd_mean': round(sum(ytd) / len(ytd), 1), 'ytd_over': sum(x > LIM[pol] for x in ytd), 'ytd_n': len(ytd),
                        'full_mean': round(sum(have) / len(have), 1) if full else None,
                        'full_over': sum(x > LIM[pol] for x in have) if full else None,
                        'n': len(have), 'st': st}
        res[pol] = years
    return res


# ---------- 3. temperatura ----------
def temperatures():
    T = {}
    for f in sorted((ROOT / 'raw' / 'imgw' / 'csv').glob('s_d_*.csv')):
        if f.name.startswith('s_d_t_'):
            continue
        for r in csv.reader(io.open(f, encoding='cp1250')):
            if r[0] != IMGW_STATION or r[10].strip() == '8':   # status 8 = brak pomiaru
                continue
            T.setdefault(dt.date(int(r[2]), int(r[3]), int(r[4])), float(r[9]))
    return T


def detrend(xs, v):
    n = len(xs); mx = sum(xs) / n; mv = sum(v) / n
    b = sum((a - mx) * (c - mv) for a, c in zip(xs, v)) / sum((a - mx) ** 2 for a in xs)
    return [c - (mv + b * (a - mx)) for a, c in zip(xs, v)]


def winters(A, T, last):
    years = sorted(A['PM10'])
    A['T'] = {y: [T.get(d) for d in doy_dates(y)] for y in years}
    PM = {pol: {d: x for y, v in A[pol].items() for d, x in zip(doy_dates(y), v['s']) if x is not None} for pol in ('PM10', 'PM2.5')}
    W = []
    for y in range(years[0], last.year + 1):
        if dt.date(y + 1, 2, 28) > last:
            continue
        ds = [d for d in (dt.date(y, 12, 1) + dt.timedelta(days=i) for i in range(92)) if d < dt.date(y + 1, 3, 1)]
        t = [T.get(d) for d in ds]
        p10 = [PM['PM10'].get(d) for d in ds]; p25 = [PM['PM2.5'].get(d) for d in ds]
        if sum(x is None for x in t) > 5 or sum(x is not None for x in p10) < 80:
            continue
        W.append({'w': f'{y}/{str(y + 1)[2:]}', 'y': y, 't': mean(t), 'frost': sum(1 for x in t if x is not None and x < 0),
                  'pm10': mean(p10), 'pm25': mean(p25) if sum(x is not None for x in p25) >= 80 else None,
                  'over50': sum(1 for x in p10 if x is not None and x > 50)})
    A['W'] = W
    periods = [(a, (PERIOD_STARTS[i + 1] - 1) if i + 1 < len(PERIOD_STARTS) else last.year) for i, a in enumerate(PERIOD_STARTS)]
    A['PERIODS'] = periods
    bins = [(-99, -5), (-5, 0), (0, 5), (5, 10), (10, 99)]
    A['BIN'] = {}
    for pol in ('PM10', 'PM2.5'):
        A['BIN'][pol] = [{'p': f'{a}–{b}', 'bins': [
            {'m': mean(v), 'n': len(v)} for v in (
                [PM[pol][d] for d in PM[pol] if a <= d.year <= b and d.month in (11, 12, 1, 2, 3) and d in T and lo <= T[d] < hi]
                for lo, hi in bins)]} for a, b in periods]
    ys = [w['y'] for w in W]
    A['meta']['r_raw'] = round(statistics.correlation([w['t'] for w in W], [w['pm10'] for w in W]), 2)
    A['meta']['r_detr'] = round(statistics.correlation(detrend(ys, [w['t'] for w in W]), detrend(ys, [w['pm10'] for w in W])), 2)
    w25 = [w for w in W if w['pm25'] is not None]
    y25 = [w['y'] for w in w25]
    A['meta']['r_detr25'] = round(statistics.correlation(detrend(y25, [w['t'] for w in w25]), detrend(y25, [w['pm25'] for w in w25])), 2)
    A['meta']['t_last'] = max(T).isoformat()


# ---------- 4. normalizacja ----------
CENT = list(range(-14, 29, 2))   # środki przedziałów temperatury co 2 °C


def interp(f, t):
    if t <= CENT[0]:
        return f[0]
    if t >= CENT[-1]:
        return f[-1]
    j = int((t - CENT[0]) // 2); w = (t - CENT[j]) / 2
    return f[j] * (1 - w) + f[j + 1] * w


def fit(pairs):
    """log(PM) = a[rok] + f(T); dopasowanie naprzemienne, f kotwiczone w 5 °C (mnożnik 1,0)."""
    f = [0.0] * len(CENT); a = {}
    for _ in range(60):
        s = defaultdict(list)
        for y, t, l in pairs:
            s[y].append(l - interp(f, t))
        a = {y: sum(v) / len(v) for y, v in s.items()}
        num = [0.0] * len(CENT); den = [0.0] * len(CENT)
        for y, t, l in pairs:
            r = l - a[y]
            tt = min(max(t, CENT[0]), CENT[-1]); j = min(int((tt - CENT[0]) // 2), len(CENT) - 2); w = (tt - CENT[j]) / 2
            num[j] += (1 - w) * (r - w * f[j + 1]); den[j] += (1 - w) ** 2
            num[j + 1] += w * (r - (1 - w) * f[j]); den[j + 1] += w ** 2
        f = [num[k] / den[k] if den[k] > 1 else f[k] for k in range(len(CENT))]
        ref = interp(f, 5.0); f = [x - ref for x in f]
    return f, a


def normalize(A, last):
    years = sorted(A['PM10']); T = A['T']
    raw = [sum(v) / len(v) for v in ([T[y][i] for y in years if y < last.year and T[y][i] is not None] for i in range(365))]
    A['TREF'] = [round(sum(raw[(i + k) % 365] for k in range(-7, 8)) / 15, 2) for i in range(365)]
    # okno porównań: od 1.01 do dnia, dla którego jest i PM, i temperatura w ostatnim roku
    t_last = dt.date.fromisoformat(A['meta']['t_last'])
    end = min(last, t_last) if t_last.year == last.year else last
    idx_end = next(i for i, d in enumerate(doy_dates(last.year)) if d >= end) + 1
    A['meta']['nwin'] = f'1.01–{end.day}.{end.month:02d}'
    A['F'] = {}
    for pol in ('PM10', 'PM2.5'):
        pairs = [(y, T[y][i], math.log(s)) for y in years if y in A[pol]
                 for i, s in enumerate(A[pol][y]['s']) if s is not None and s > 0 and T[y][i] is not None]
        f, a = fit(pairs)
        ly = [l for *_, l in pairs]; m = sum(ly) / len(ly); sst = sum((l - m) ** 2 for l in ly)
        sse_y = sum((l - a[y]) ** 2 for y, _, l in pairs); sse = sum((l - a[y] - interp(f, t)) ** 2 for y, t, l in pairs)
        A['F'][pol] = {'cent': CENT, 'mult': [round(math.exp(x), 3) for x in f],
                       'r2_years': round(1 - sse_y / sst, 3), 'r2_full': round(1 - sse / sst, 3)}
        for y in years:
            if y not in A[pol]:
                continue
            Y = A[pol][y]; s = Y['s']
            Y['ns'] = [round(s[i] * math.exp(interp(f, A['TREF'][i]) - interp(f, T[y][i])), 1)
                       if s[i] is not None and T[y][i] is not None else None for i in range(365)]
            mv = [s[i] for i in range(idx_end) if Y['ns'][i] is not None]
            nv = [Y['ns'][i] for i in range(idx_end) if Y['ns'][i] is not None]
            Y['w_mean'] = round(sum(mv) / len(mv), 1); Y['w_nmean'] = round(sum(nv) / len(nv), 1)
            Y['w_over'] = sum(x > LIM[pol] for x in mv); Y['w_nover'] = sum(x > LIM[pol] for x in nv)
        print(f'{pol}: R² sam rok {A["F"][pol]["r2_years"]}, rok + temperatura {A["F"][pol]["r2_full"]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--last', type=dt.date.fromisoformat, default=dt.date.today() - dt.timedelta(days=1), help='ostatni pełny dzień danych')
    a = ap.parse_args()
    A = pm_years(a.last)
    A['meta'] = {'last': a.last.isoformat(), 'generated': dt.date.today().isoformat()}
    winters(A, temperatures(), a.last)
    normalize(A, a.last)
    out = ROOT / 'data' / 'krakow.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(A, ensure_ascii=False, separators=(',', ':')))
    print('zapisano', out.relative_to(ROOT), f'({out.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
