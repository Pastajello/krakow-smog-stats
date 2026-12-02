"""Liczy wszystkie zestawienia dla strony i zapisuje data/krakow.json.

Kroki:
 1. Średnie dobowe PM10/PM2.5 dla każdej stacji (min. 18 godzin pomiarów).
 2. Indeks miejski z poprawką na skład stacji: log(PM stacji, dzień) = efekt dnia + efekt stacji.
    Wartość miejska dnia = exp(efekt dnia), czyli poziom „przeciętnej stacji”, porównywalny niezależnie od tego,
    które stacje akurat mierzyły.
 3. Lata kalendarzowe (365 dni, 29 lutego pominięty): średnie od 1.01 do ostatniego dnia, dni powyżej progu
    na najgorszej stacji (normy UE dotyczą każdej stacji osobno).
 4. Temperatura IMGW (Kraków-Balice): zimy (gru–lut), korelacja zmian z zimy na zimę, stężenie wg temperatury dnia.
 5. Normalizacja do temperatury: log(PM) = efekt roku + sezon (harmoniki) + b(dzień roku) × odchylenie temperatury
    od normy. Wartość znormalizowana usuwa tylko część zależną od odchylenia.

Użycie:
    python3 scripts/aggregate.py                      # ostatni pełny dzień = wczoraj
    python3 scripts/aggregate.py --last 2026-12-01
"""
import argparse
import csv
import datetime as dt
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIM = {'PM10': 50, 'PM2.5': 15}          # PM10: norma dobowa UE (35 dni/rok na stacji); PM2.5: zalecenie dobowe WHO 2021
FIRST_YEAR = 2004
MIN_DAYS = 300                            # rok pokazywany, jeśli indeks ma tyle dni
COVERAGE = 0.75                           # stacja w zestawieniach okresu: pomiary w co najmniej 75% dni
PERIOD_STARTS = [2005, 2013, 2019]        # sezony grzewcze (rok startu); 2019/20 = pierwszy sezon po zakazie palenia węglem


def doy_dates(y):
    d, out = dt.date(y, 1, 1), []
    while d.year == y:
        if not (d.month == 2 and d.day == 29):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def mean(a, nd=1):
    a = [x for x in a if x is not None]
    return round(sum(a) / len(a), nd) if a else None


def season_of(d):
    """Rok startu sezonu grzewczego (listopad–marzec) albo zimy (grudzień–luty)."""
    return d.year if d.month >= 7 else d.year - 1


def lstsq(rows, ys):
    """Najmniejsze kwadraty przez równania normalne (kilkadziesiąt kolumn), bez zależności zewnętrznych."""
    k = len(rows[0])
    M = [[0.0] * (k + 1) for _ in range(k)]
    for x, y in zip(rows, ys):
        nz = [(j, v) for j, v in enumerate(x) if v]
        for a, va in nz:
            Ma = M[a]
            for b, vb in nz:
                Ma[b] += va * vb
            Ma[k] += va * y
    for c in range(k):  # eliminacja Gaussa z wyborem elementu głównego
        p = max(range(c, k), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        piv = M[c][c]
        if abs(piv) < 1e-12:
            continue
        for r in range(k):
            if r != c and M[r][c]:
                f = M[r][c] / piv
                Mr, Mc = M[r], M[c]
                for j in range(c, k + 1):
                    Mr[j] -= f * Mc[j]
    return [M[i][k] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(k)]


def r2(rows, ys, beta):
    m = sum(ys) / len(ys)
    sst = sum((y - m) ** 2 for y in ys)
    sse = sum((y - sum(a * b for a, b in zip(x, beta))) ** 2 for x, y in zip(rows, ys))
    return 1 - sse / sst


# ---------- 1-3. PM ----------
def station_daily(last):
    gios = ROOT / 'data' / 'raw' / 'gios'
    with open(gios / 'stacje.csv', encoding='utf-8') as f:
        names = {r['kod_stacji']: r['nazwa'] for r in csv.DictReader(f)}
    hours = defaultdict(lambda: defaultdict(list))
    for path in sorted(gios.glob('pm_*.csv')):
        with open(path, encoding='utf-8') as f:
            rd = csv.reader(f)
            codes = next(rd)[1:]   # tylko automatyczne pomiary godzinowe (-1g)
            keys = [('PM2.5' if '-PM2.5-' in c else 'PM10', names.get(c.split('-')[0], c.split('-')[0])) for c in codes]
            for row in rd:
                t = dt.datetime.strptime(row[0], '%Y-%m-%d %H:%M:%S') - dt.timedelta(hours=1)
                if t.date() > last:
                    continue
                for k, v in zip(keys, row[1:]):
                    if v != '':
                        hours[k][t.date()].append(float(v))
    out = {}
    for pol in ('PM10', 'PM2.5'):
        out[pol] = {s: {d: sum(v) / len(v) for d, v in hours[(pol, s)].items() if len(v) >= 18}
                    for (p, s) in hours if p == pol}
    return out


def city_index(daily):
    """log x[s,d] = day[d] + st[s]; efekty stacji o średniej 0. Zwraca ({dzień: wartość}, {stacja: mnożnik})."""
    obs = [(s, d, math.log(x)) for s, dd in daily.items() for d, x in dd.items() if x > 0]
    st = {s: 0.0 for s in daily}
    day = {}
    for _ in range(100):
        acc = defaultdict(list)
        for s, d, l in obs:
            acc[d].append(l - st[s])
        day = {d: sum(v) / len(v) for d, v in acc.items()}
        acc = defaultdict(list)
        for s, d, l in obs:
            acc[s].append(l - day[d])
        new = {s: sum(v) / len(v) for s, v in acc.items()}
        m = sum(new.values()) / len(new)
        new = {s: v - m for s, v in new.items()}
        done = max(abs(new[s] - st[s]) for s in new) < 1e-7
        st = new
        if done:
            break
    return {d: math.exp(v) for d, v in day.items()}, {s: round(math.exp(v), 3) for s, v in st.items()}


def window_stats(daily, dates, lim):
    """Średnie stacji i dni powyżej progu w podanym zbiorze dni; stacje z pokryciem >= COVERAGE."""
    need = COVERAGE * len(dates)
    st = {}
    for s, dd in daily.items():
        v = [dd[d] for d in dates if d in dd]
        if v and len(v) >= need:
            st[s] = {'mean': round(sum(v) / len(v), 1), 'n': len(v), 'over': sum(x > lim for x in v)}
    worst = max(st.items(), key=lambda kv: kv[1]['over'], default=(None, {'over': None}))
    return st, worst[1]['over'], worst[0] if worst[1]['over'] else None


def pm_years(last, daily_all):
    cut = (last.month, last.day)
    res, meta_st = {}, {}
    for pol in ('PM10', 'PM2.5'):
        daily = daily_all[pol]
        idx, eff = city_index(daily)
        meta_st[pol] = eff
        years = {}
        for y in range(FIRST_YEAR, last.year + 1):
            dates = doy_dates(y)
            raw = [idx.get(d) for d in dates]
            have = [x for x in raw if x is not None]
            if len(have) < MIN_DAYS and y != last.year:
                continue
            if not have:
                continue
            wdates = [d for d in dates if (d.month, d.day) <= cut]
            ytd = [idx[d] for d in wdates if d in idx]
            st, over_max, over_st = window_stats(daily, wdates, LIM[pol])
            full = y != last.year
            fst = window_stats(daily, dates, LIM[pol]) if full else (None, None, None)
            years[y] = {
                's': [round(x, 1) if x is not None else None for x in raw],
                'stations': sorted(s for s in daily if any(d in daily[s] for d in dates)),
                'ytd_mean': mean(ytd), 'ytd_over_city': sum(x > LIM[pol] for x in ytd),
                'ytd_over': over_max, 'ytd_over_st': over_st,
                'full_mean': mean(have) if full else None,
                'full_over': fst[1], 'full_over_st': fst[2],
                'n': len(have), 'st': st}
        res[pol] = years
    return res, meta_st


# ---------- 4. temperatura ----------
def temperatures():
    with open(ROOT / 'data' / 'raw' / 'imgw' / 'krakow_balice.csv', encoding='utf-8') as f:
        return {dt.date.fromisoformat(r['data']): float(r['tsr']) for r in csv.DictReader(f) if r['tsr'] != ''}


def corr(x, y):
    n = len(x); mx = sum(x) / n; my = sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x); syy = sum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy), sxy / sxx


def winters(A, T, last):
    years = sorted(A['PM10'])
    A['T'] = {y: [T.get(d) for d in doy_dates(y)] for y in years}
    PM = {pol: {d: x for y, v in A[pol].items() for d, x in zip(doy_dates(y), v['s']) if x is not None} for pol in ('PM10', 'PM2.5')}
    W = []
    for y in range(years[0], last.year + 1):
        end = dt.date(y + 1, 3, 1) - dt.timedelta(days=1)
        if end > last:
            continue
        ds = [dt.date(y, 12, 1) + dt.timedelta(days=i) for i in range((end - dt.date(y, 12, 1)).days + 1)]
        t = [T.get(d) for d in ds]
        p10 = [PM['PM10'].get(d) for d in ds]; p25 = [PM['PM2.5'].get(d) for d in ds]
        if sum(x is None for x in t) > 5 or sum(x is not None for x in p10) < 80:
            continue
        W.append({'w': f'{y}/{str(y + 1)[2:]}', 'y': y, 't': mean(t, 2), 'frost': sum(1 for x in t if x is not None and x < 0),
                  'pm10': mean(p10, 2), 'pm25': mean(p25, 2) if sum(x is not None for x in p25) >= 80 else None,
                  'over50': sum(1 for x in p10 if x is not None and x > 50)})
    A['W'] = W
    starts = PERIOD_STARTS + [season_of(last) + 1]
    periods = [(starts[i], starts[i + 1] - 1) for i in range(len(PERIOD_STARTS))]
    A['PERIODS'] = [{'a': a, 'b': b, 'label': f'{a}/{str(a + 1)[2:]}–{b}/{str(b + 1)[2:]}'} for a, b in periods]
    # zmiany z zimy na zimę: odporne na wieloletni spadek emisji (także skokowy, np. zakaz palenia węglem 2019)
    A['meta']['winter'] = {}
    for pol, key in (('PM10', 'pm10'), ('PM2.5', 'pm25')):
        ws = [w for w in W if w[key] is not None]
        pairs = [(b['t'] - a['t'], math.log(b[key] / a[key])) for a, b in zip(ws, ws[1:]) if b['y'] == a['y'] + 1]
        r, slope = corr([p[0] for p in pairs], [p[1] for p in pairs])
        n = len(pairs); z = math.atanh(r); se = 1 / math.sqrt(n - 3)
        r_raw, _ = corr([w['t'] for w in ws], [w[key] for w in ws])
        per = []
        for p in A['PERIODS']:
            P = [w for w in ws if p['a'] <= w['y'] <= p['b']]
            per.append(corr([w['t'] for w in P], [w[key] for w in P])[1] if len(P) >= 3 else None)
        A['meta']['winter'][pol] = {'r': round(r, 2), 'lo': round(math.tanh(z - 1.96 * se), 2), 'hi': round(math.tanh(z + 1.96 * se), 2),
                                    'n': n, 'pct': round((math.exp(slope) - 1) * 100, 1), 'r_raw': round(r_raw, 2),
                                    'period_slopes': [round(s, 2) if s is not None else None for s in per]}
    bins = [(-99, -5), (-5, 0), (0, 5), (5, 10), (10, 99)]
    A['BIN'] = {}
    for pol in ('PM10', 'PM2.5'):
        out = []
        for p in A['PERIODS']:
            row = []
            for lo, hi in bins:
                v = [PM[pol][d] for d in PM[pol] if d.month in (11, 12, 1, 2, 3) and p['a'] <= season_of(d) <= p['b'] and d in T and lo <= T[d] < hi]
                row.append({'m': mean(v, 2), 'n': len(v)})
            out.append({'p': p['label'], 'bins': row})
        A['BIN'][pol] = out
    A['meta']['t_last'] = max(T).isoformat()


# ---------- 5. normalizacja ----------
def harm(i):
    th = 2 * math.pi * i / 365
    return th


def normalize(A, last, daily_all):
    years = sorted(A['PM10']); T = A['T']
    raw = [sum(v) / len(v) for v in ([T[y][i] for y in years if y < last.year and T[y][i] is not None] for i in range(365))]
    A['TREF'] = [round(sum(raw[(i + k) % 365] for k in range(-7, 8)) / 15, 2) for i in range(365)]
    TREF = A['TREF']
    t_last = dt.date.fromisoformat(A['meta']['t_last'])
    # okno porównań: od 1.01 do ostatniego dnia z PM i temperaturą w bieżącym roku (brak, jeśli IMGW nie ma jeszcze tego roku)
    end = min(last, t_last)
    if end.year < last.year:
        idx_end, A['meta']['nwin'] = 0, None
    else:
        if end.month == 2 and end.day == 29:
            end = dt.date(end.year, 2, 28)
        idx_end = doy_dates(end.year).index(end) + 1
        A['meta']['nwin'] = f'1.01–{end.day}.{end.month:02d}'
    A['F'] = {}
    for pol in ('PM10', 'PM2.5'):
        ys_ = [y for y in years if y in A[pol]]
        data = [(y, i, A[pol][y]['s'][i], T[y][i]) for y in ys_ for i in range(365)
                if A[pol][y]['s'][i] and T[y][i] is not None]
        yi = {y: k for k, y in enumerate(ys_)}

        def base(y, i):
            th = harm(i)
            x = [0.0] * len(ys_); x[yi[y]] = 1.0
            return x + [f(k * th) for k in (1, 2, 3) for f in (math.cos, math.sin)]

        def slope_terms(i):
            th = harm(i)
            return [1.0, math.cos(th), math.sin(th), math.cos(2 * th), math.sin(2 * th)]

        Ly = [math.log(s) for _, _, s, _ in data]
        Xs = [base(y, i) for y, i, _, _ in data]
        Xf = [b + [v * (t - TREF[i]) for v in slope_terms(i)] for b, (y, i, _, t) in zip(Xs, data)]
        Xy = [b[:len(ys_)] for b in Xs]
        r2_year = r2(Xy, Ly, lstsq(Xy, Ly))
        r2_season = r2(Xs, Ly, lstsq(Xs, Ly))
        beta = lstsq(Xf, Ly)
        r2_full = r2(Xf, Ly, beta)
        b = beta[-5:]
        slope = [sum(c * v for c, v in zip(b, slope_terms(i))) for i in range(365)]
        A['F'][pol] = {'r2_year': round(r2_year, 3), 'r2_season': round(r2_season, 3), 'r2_full': round(r2_full, 3),
                       'pct': [round((math.exp(s) - 1) * 100, 2) for s in slope]}
        mult = {}  # dzień -> mnożnik normalizujący (wspólny dla miasta)
        for y in ys_:
            Y = A[pol][y]; s = Y['s']; dates = doy_dates(y)
            m = [math.exp(-slope[i] * (T[y][i] - TREF[i])) if T[y][i] is not None else None for i in range(365)]
            for d, v in zip(dates, m):
                if v is not None:
                    mult[d] = v
            Y['ns'] = [round(s[i] * m[i], 1) if s[i] is not None and m[i] is not None else None for i in range(365)]
        meas = {st: {d: x for d, x in dd.items() if d in mult} for st, dd in daily_all[pol].items()}
        norm = {st: {d: x * mult[d] for d, x in dd.items()} for st, dd in meas.items()}
        for y in ys_:
            Y = A[pol][y]; s = Y['s']; dates = doy_dates(y)
            if idx_end == 0:
                Y['w_mean'] = Y['w_nmean'] = Y['w_over'] = Y['w_nover'] = Y['w_over_st'] = Y['w_nover_st'] = None
                continue
            wd = [dates[i] for i in range(idx_end) if Y['ns'][i] is not None]
            Y['w_mean'] = mean([s[i] for i in range(idx_end) if Y['ns'][i] is not None])
            Y['w_nmean'] = mean([Y['ns'][i] for i in range(idx_end)])
            _, Y['w_over'], Y['w_over_st'] = window_stats(meas, wd, LIM[pol])
            _, Y['w_nover'], Y['w_nover_st'] = window_stats(norm, wd, LIM[pol])
        print(f'{pol}: R² rok {r2_year:.3f}, rok + sezon {r2_season:.3f}, + odchylenie temperatury {r2_full:.3f}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--last', type=dt.date.fromisoformat, default=dt.date.today() - dt.timedelta(days=1), help='ostatni pełny dzień danych')
    a = ap.parse_args()
    daily = station_daily(a.last)
    A, eff = pm_years(a.last, daily)
    A['meta'] = {'last': a.last.isoformat(), 'generated': dt.date.today().isoformat(), 'station_effect': eff}
    winters(A, temperatures(), a.last)
    normalize(A, a.last, daily)
    out = ROOT / 'data' / 'krakow.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(A, ensure_ascii=False, separators=(',', ':')))
    print('zapisano', out.relative_to(ROOT), f'({out.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
