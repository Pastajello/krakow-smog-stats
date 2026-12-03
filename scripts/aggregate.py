"""Liczy wszystkie zestawienia dla strony i zapisuje data/krakow.json.

Kroki:
 1. Średnie dobowe PM10, PM2.5 i NO2 dla każdej stacji (min. 18 godzin pomiarów).
 2. Indeks miejski z poprawką na skład stacji: log(PM stacji, dzień) = efekt dnia + efekt stacji.
    Wartość miejska dnia = exp(efekt dnia), czyli poziom „przeciętnej stacji”, porównywalny niezależnie od tego,
    które stacje akurat mierzyły.
 3. Lata kalendarzowe (365 dni, 29 lutego pominięty): średnie od 1.01 do ostatniego dnia, dni powyżej progu
    na najgorszej stacji (normy UE dotyczą każdej stacji osobno).
 4. Temperatura IMGW (Kraków-Balice): zimy (gru–lut), korelacja zmian z zimy na zimę, stężenie wg temperatury dnia.
 5. Korekta o pogodę: log(indeks) = efekt roku + sezon (harmoniki) + Σ b_k(dzień roku) × odchylenie_k od normy
    dla temperatury, wiatru i opadu (średnia z dnia pomiaru i poprzedniego). Wartość skorygowana usuwa tylko
    część zależną od odchyleń pogody.
 6. Zakaz palenia węglem (od 1.09.2019): nadwyżka sezonu grzewczego (lis–mar) nad latem (maj–wrz) na wartościach
    skorygowanych o pogodę, przed i po zakazie.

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
POLS = ('PM10', 'PM2.5', 'NO2')
KEY = {'PM10': 'pm10', 'PM2.5': 'pm25', 'NO2': 'no2'}
LIM = {'PM10': 50, 'PM2.5': 15, 'NO2': 25}  # PM10: norma dobowa UE (35 dni/rok na stacji); PM2.5, NO2: zalecenia dobowe WHO 2021
FIRST_YEAR = 2004
MIN_DAYS = 300                            # rok pokazywany, jeśli indeks ma tyle dni
COVERAGE = 0.75                           # stacja w zestawieniach okresu: pomiary w co najmniej 75% dni
PERIOD_STARTS = [2005, 2013, 2019]        # sezony grzewcze (rok startu); 2019/20 = pierwszy sezon po zakazie palenia węglem
BAN = 2019                                # pierwszy sezon grzewczy po zakazie
# zmienne pogodowe: (nazwa, liczba wyrazów harmonicznych nachylenia, wygładzenie normy ± dni)
COVS = (('T', 5, 7), ('W', 5, 15), ('P', 3, 15))
WIND_MIN = 0.5                            # m/s; słabszy wiatr traktujemy jak 0,5 (logarytm)
T975 = [12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16, 2.14, 2.13, 2.12, 2.11, 2.10, 2.09,
        2.09, 2.08, 2.07, 2.07, 2.06, 2.06, 2.06, 2.05, 2.05, 2.05, 2.04]   # kwantyl 0,975 rozkładu t, df = 1..30


def tcrit(df):
    return T975[min(max(int(df), 1), 30) - 1] if df <= 30 else 2.0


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
    for path in sorted(gios.glob('pm_*.csv')) + sorted(gios.glob('no2_*.csv')):
        with open(path, encoding='utf-8') as f:
            rd = csv.reader(f)
            codes = next(rd)[1:]   # kod stanowiska: <stacja>-<wskaźnik>-1g (tylko automatyczne pomiary godzinowe)
            keys = [(c.split('-')[1], names.get(c.split('-')[0], c.split('-')[0])) for c in codes]
            for row in rd:
                t = dt.datetime.strptime(row[0], '%Y-%m-%d %H:%M:%S') - dt.timedelta(hours=1)
                if t.date() > last:
                    continue
                for k, v in zip(keys, row[1:]):
                    if v != '':
                        hours[k][t.date()].append(float(v))
    out = {}
    for pol in POLS:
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
    """Średnie stacji i dni powyżej progu w podanym zbiorze dni; stacje z pokryciem >= COVERAGE.

    Zwraca też stację z niepełnymi pomiarami (poniżej COVERAGE), która mimo braków ma więcej dni powyżej progu
    niż najgorsza stacja z pełnymi danymi: [nazwa, dni powyżej, dni z pomiarem, dni okresu], inaczej None.
    """
    need = COVERAGE * len(dates)
    st, part = {}, {}
    for s, dd in daily.items():
        v = [dd[d] for d in dates if d in dd]
        if v:
            (st if len(v) >= need else part)[s] = {'mean': round(sum(v) / len(v), 1), 'n': len(v), 'over': sum(x > lim for x in v)}
    worst = max(st.items(), key=lambda kv: kv[1]['over'], default=(None, {'over': None}))
    over = worst[1]['over']
    cand = max(part.items(), key=lambda kv: kv[1]['over'], default=None)
    inc = [cand[0], cand[1]['over'], cand[1]['n'], len(dates)] if cand and over is not None and cand[1]['over'] > over else None
    return st, over, worst[0] if over else None, inc, part


def top_mean(st, part, ndays):
    """Najwyższa średnia stacji z pełnymi danymi: (średnia, nazwa, stacja z niepełnymi danymi i wyższą średnią lub None)."""
    s = max(st.items(), key=lambda kv: kv[1]['mean'], default=None)
    if not s:
        return None, None, None
    c = max(part.items(), key=lambda kv: kv[1]['mean'], default=None)
    inc = [c[0], c[1]['mean'], c[1]['n'], ndays] if c and c[1]['mean'] > s[1]['mean'] else None
    return s[1]['mean'], s[0], inc


def pm_years(last, daily_all):
    cut = (last.month, last.day)
    res, meta_st = {}, {}
    for pol in POLS:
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
            st, over_max, over_st, over_inc, part = window_stats(daily, wdates, LIM[pol])
            full = y != last.year
            fst = window_stats(daily, dates, LIM[pol]) if full else (None, None, None, None, None)
            tm = top_mean(st, part, len(wdates))
            years[y] = {
                's': [round(x, 1) if x is not None else None for x in raw],
                'stations': sorted(s for s in daily if any(d in daily[s] for d in dates)),
                'ytd_mean': mean(ytd), 'ytd_over_city': sum(x > LIM[pol] for x in ytd),
                'ytd_over': over_max, 'ytd_over_st': over_st, 'ytd_over_inc': over_inc,
                'ytd_top': tm[0], 'ytd_top_st': tm[1], 'ytd_top_inc': tm[2],
                'full_mean': mean(have) if full else None,
                'full_over': fst[1], 'full_over_st': fst[2],
                'n': len(have), 'st': st}
        res[pol] = years
    return res, meta_st


# ---------- 4. temperatura ----------
def weather():
    """IMGW Kraków-Balice: {dzień: (temperatura średnia °C, wiatr m/s, opad mm)}, None = brak pomiaru."""
    out = {}
    with open(ROOT / 'data' / 'raw' / 'imgw' / 'krakow_balice.csv', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            out[dt.date.fromisoformat(r['data'])] = tuple(float(r[k]) if r.get(k) else None for k in ('tsr', 'wiatr_ms', 'opad_mm'))
    return out


def corr(x, y):
    n = len(x); mx = sum(x) / n; my = sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x); syy = sum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy), sxy / sxx


def winters(A, T, last):
    years = sorted(A['PM10'])
    A['T'] = {y: [T.get(d) for d in doy_dates(y)] for y in years}
    PM = {pol: {d: x for y, v in A[pol].items() for d, x in zip(doy_dates(y), v['s']) if x is not None} for pol in POLS}
    W = []
    for y in range(years[0], last.year + 1):
        end = dt.date(y + 1, 3, 1) - dt.timedelta(days=1)
        if end > last:
            continue
        ds = [dt.date(y, 12, 1) + dt.timedelta(days=i) for i in range((end - dt.date(y, 12, 1)).days + 1)]
        t = [T.get(d) for d in ds]
        v = {pol: [PM[pol].get(d) for d in ds] for pol in POLS}
        if sum(x is None for x in t) > 5 or sum(x is not None for x in v['PM10']) < 80:
            continue
        w = {'w': f'{y}/{str(y + 1)[2:]}', 'y': y, 't': mean(t, 2), 'frost': sum(1 for x in t if x is not None and x < 0),
             'over50': sum(1 for x in v['PM10'] if x is not None and x > 50)}
        for pol in POLS:
            w[KEY[pol]] = mean(v[pol], 2) if sum(x is not None for x in v[pol]) >= 80 else None
        W.append(w)
    A['W'] = W
    starts = PERIOD_STARTS + [season_of(last) + 1]
    periods = [(starts[i], starts[i + 1] - 1) for i in range(len(PERIOD_STARTS))]
    A['PERIODS'] = [{'a': a, 'b': b, 'label': f'{a}/{str(a + 1)[2:]}–{b}/{str(b + 1)[2:]}'} for a, b in periods]
    # zmiany z zimy na zimę: odporne na wieloletni spadek emisji (także skokowy, np. zakaz palenia węglem 2019)
    A['meta']['winter'] = {}
    for pol, key in KEY.items():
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
    for pol in POLS:
        out = []
        for p in A['PERIODS']:
            row = []
            for lo, hi in bins:
                v = [PM[pol][d] for d in PM[pol] if d.month in (11, 12, 1, 2, 3) and p['a'] <= season_of(d) <= p['b'] and d in T and lo <= T[d] < hi]
                row.append({'m': mean(v, 2), 'n': len(v)})
            out.append({'p': p['label'], 'bins': row})
        A['BIN'][pol] = out
    A['meta']['t_last'] = max(T).isoformat()


# ---------- 5. korekta o pogodę ----------
def harmonics(i, n):
    th = 2 * math.pi * i / 365
    return [1.0, math.cos(th), math.sin(th), math.cos(2 * th), math.sin(2 * th)][:n]


def weather_anomalies(A, last, met):
    """Odchylenia pogody od normy dla dnia roku: {(rok, i): [T, W, P]}.

    Każda zmienna to średnia z dnia pomiaru i dnia poprzedniego (smog narasta przez kilka dni):
    T = temperatura °C, W = ln(wiatr m/s), P = ln(1 + opad mm). Norma: średnia z lat do roku bieżącego − 1
    dla danego dnia roku, wygładzona.
    """
    tr = (lambda v: v, lambda v: math.log(max(v, WIND_MIN)), math.log1p)
    raw = {}
    for y in range(FIRST_YEAR, last.year + 1):
        for i, d in enumerate(doy_dates(y)):
            a, b = met.get(d), met.get(d - dt.timedelta(days=1))
            if a and b and None not in a and None not in b:
                raw[(y, i)] = [(f(a[k]) + f(b[k])) / 2 for k, f in enumerate(tr)]
    clim = []
    for k, (_, _, sm) in enumerate(COVS):
        c = [[] for _ in range(365)]
        for (y, i), v in raw.items():
            if y < last.year:
                c[i].append(v[k])
        c = [sum(x) / len(x) for x in c]
        clim.append([sum(c[(i + j) % 365] for j in range(-sm, sm + 1)) / (2 * sm + 1) for i in range(365)])
    ano = {(y, i): [v[k] - clim[k][i] for k in range(len(COVS))] for (y, i), v in raw.items()}
    lastd = max(doy_dates(y)[i] for y, i in ano)
    return ano, clim, lastd


def normalize(A, last, daily_all, met):
    ano, clim, t_last = weather_anomalies(A, last, met)
    A['TREF'] = [round(v, 2) for v in clim[0]]
    A['meta']['t_last'] = t_last.isoformat()
    # okno porównań: od 1.01 do ostatniego dnia z pomiarem i pogodą w bieżącym roku (brak, jeśli IMGW nie ma jeszcze tego roku)
    end = min(last, t_last)
    if end.year < last.year:
        idx_end, A['meta']['nwin'] = 0, None
    else:
        if end.month == 2 and end.day == 29:
            end = dt.date(end.year, 2, 28)
        idx_end = doy_dates(end.year).index(end) + 1
        A['meta']['nwin'] = f'1.01–{end.day}.{end.month:02d}'
    nterms = [n for _, n, _ in COVS]
    A['F'] = {}
    for pol in POLS:
        ys_ = sorted(A[pol])
        data = [(y, i, A[pol][y]['s'][i], ano[(y, i)]) for y in ys_ for i in range(365)
                if A[pol][y]['s'][i] and (y, i) in ano]
        yi = {y: k for k, y in enumerate(ys_)}

        def base(y, i):
            x = [0.0] * len(ys_); x[yi[y]] = 1.0
            return x + harmonics(i, 5)[1:] + [f(3 * 2 * math.pi * i / 365) for f in (math.cos, math.sin)]

        def cov(i, a, upto):
            return [h * a[k] for k in range(upto) for h in harmonics(i, nterms[k])]

        Ly = [math.log(s) for _, _, s, _ in data]
        Xs = [base(y, i) for y, i, _, _ in data]
        Xy = [b[:len(ys_)] for b in Xs]
        Xt = [b + cov(i, a, 1) for b, (y, i, _, a) in zip(Xs, data)]
        Xf = [b + cov(i, a, len(COVS)) for b, (y, i, _, a) in zip(Xs, data)]
        fit = {name: r2(X, Ly, lstsq(X, Ly)) for name, X in (('year', Xy), ('season', Xs))}
        bt = lstsq(Xt, Ly)
        fit['temp'] = r2(Xt, Ly, bt)
        t_only = [sum(c * h for c, h in zip(bt[len(Xs[0]):], harmonics(i, nterms[0]))) for i in range(365)]  # model bez wiatru i opadu
        beta = lstsq(Xf, Ly)
        fit['full'] = r2(Xf, Ly, beta)
        coef, off = [], len(Xs[0])
        for n in nterms:
            coef.append(beta[off:off + n]); off += n
        slope = [[sum(c * h for c, h in zip(coef[k], harmonics(i, nterms[k]))) for i in range(365)] for k in range(len(COVS))]
        # efekty do pokazania: +1 °C, wiatr 2× silniejszy, opad 5 mm (w obu dniach) względem normy
        unit = (1.0, math.log(2), math.log1p(5))
        A['F'][pol] = {**{f'r2_{k}': round(v, 3) for k, v in fit.items()},
                       'eff': [[round((math.exp(slope[k][i] * unit[k]) - 1) * 100, 2) for i in range(365)] for k in range(len(COVS))],
                       'eff_t_only': [round((math.exp(v) - 1) * 100, 2) for v in t_only]}
        mult = {}  # dzień -> mnożnik korygujący (wspólny dla miasta)
        for y in ys_:
            Y = A[pol][y]; s = Y['s']; dates = doy_dates(y)
            m = [math.exp(-sum(slope[k][i] * ano[(y, i)][k] for k in range(len(COVS)))) if (y, i) in ano else None for i in range(365)]
            for d, v in zip(dates, m):
                if v is not None:
                    mult[d] = v
            Y['ns'] = [round(s[i] * m[i], 1) if s[i] is not None and m[i] is not None else None for i in range(365)]
        meas = {st: {d: x for d, x in dd.items() if d in mult} for st, dd in daily_all[pol].items()}
        norm = {st: {d: x * mult[d] for d, x in dd.items()} for st, dd in meas.items()}
        for y in ys_:
            Y = A[pol][y]; s = Y['s']; dates = doy_dates(y)
            if idx_end == 0:
                for k in ('w_mean', 'w_nmean', 'w_over', 'w_nover', 'w_over_st', 'w_nover_st', 'w_over_inc', 'w_nover_inc', 'w_top', 'w_top_st', 'w_top_inc', 'w_ntop', 'w_ntop_st', 'w_ntop_inc'):
                    Y[k] = None
                continue
            wd = [dates[i] for i in range(idx_end) if Y['ns'][i] is not None]
            Y['w_mean'] = mean([s[i] for i in range(idx_end) if Y['ns'][i] is not None])
            Y['w_nmean'] = mean([Y['ns'][i] for i in range(idx_end)])
            sm, Y['w_over'], Y['w_over_st'], Y['w_over_inc'], pm = window_stats(meas, wd, LIM[pol])
            sn, Y['w_nover'], Y['w_nover_st'], Y['w_nover_inc'], pn = window_stats(norm, wd, LIM[pol])
            Y['w_top'], Y['w_top_st'], Y['w_top_inc'] = top_mean(sm, pm, len(wd))
            Y['w_ntop'], Y['w_ntop_st'], Y['w_ntop_inc'] = top_mean(sn, pn, len(wd))
        print(f'{pol}: R² rok {fit["year"]:.3f}, + sezon {fit["season"]:.3f}, + temperatura {fit["temp"]:.3f}, + wiatr i opad {fit["full"]:.3f}')


# ---------- 6. zakaz palenia węglem ----------
def ols(X, y):
    """Najmniejsze kwadraty z błędami standardowymi (małe macierze)."""
    k, n = len(X[0]), len(X)
    XtX = [[sum(r[a] * r[b] for r in X) for b in range(k)] for a in range(k)]
    inv = [row[:] + [1.0 if i == j else 0.0 for j in range(k)] for i, row in enumerate(XtX)]
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(inv[r][c])); inv[c], inv[p] = inv[p], inv[c]
        piv = inv[c][c]; inv[c] = [v / piv for v in inv[c]]
        for r in range(k):
            if r != c:
                f = inv[r][c]; inv[r] = [a - f * b for a, b in zip(inv[r], inv[c])]
    inv = [row[k:] for row in inv]
    Xty = [sum(r[a] * v for r, v in zip(X, y)) for a in range(k)]
    beta = [sum(inv[a][b] * Xty[b] for b in range(k)) for a in range(k)]
    sse = sum((v - sum(b * x for b, x in zip(beta, r))) ** 2 for r, v in zip(X, y))
    s2 = sse / (n - k)
    return beta, [math.sqrt(s2 * inv[a][a]) for a in range(k)], n - k


def ban(A, last):
    """Nadwyżka sezonu grzewczego (lis–mar) nad poprzedzającym latem (maj–wrz), wartości skorygowane o pogodę.

    Latem nie ma ogrzewania, więc zmiana tej nadwyżki oddziela ogrzewanie od zmian ruchu, przemysłu i tła. Sam poziom
    nadwyżki zawiera też typową zimową meteorologię (inwersje), bo korekta usuwa tylko odchylenia pogody od normy;
    punktem odniesienia jest NO2, który prawie nie pochodzi z ogrzewania.
    Porównanie okresów: średnia log(zima/lato) z przedziałem t; zmiana po zakazie: test Welcha okres 2 vs 3.
    """
    pct = lambda v: round((math.exp(v) - 1) * 100, 1)
    A['BAN'] = {}
    for pol in POLS:
        idx = {d: x for y, v in A[pol].items() for d, x in zip(doy_dates(y), v['ns']) if x}
        rows = []
        for y in range(FIRST_YEAR, last.year):
            hd = [dt.date(y, 11, 1) + dt.timedelta(days=k) for k in range((dt.date(y + 1, 4, 1) - dt.date(y, 11, 1)).days)]
            sd = [dt.date(y, 5, 1) + dt.timedelta(days=k) for k in range(153)]
            if hd[-1] > last:
                break
            h = [math.log(idx[d]) for d in hd if d in idx]; s = [math.log(idx[d]) for d in sd if d in idx]
            if len(h) < 0.8 * len(hd) or len(s) < 0.8 * len(sd):
                continue
            gh, gs = sum(h) / len(h), sum(s) / len(s)
            rows.append({'y': y, 'h': round(math.exp(gh), 1), 's': round(math.exp(gs), 1), 'g': gh - gs})
        out = {'seasons': [{**r, 'g': pct(r['g'])} for r in rows], 'periods': []}
        for per in A['PERIODS']:
            g = [r['g'] for r in rows if per['a'] <= r['y'] <= per['b']]
            if len(g) < 3:
                out['periods'].append(None); continue
            m = sum(g) / len(g); sd = math.sqrt(sum((v - m) ** 2 for v in g) / (len(g) - 1)); t = tcrit(len(g) - 1)
            out['periods'].append({'m': pct(m), 'lo': pct(m - t * sd / math.sqrt(len(g))), 'hi': pct(m + t * sd / math.sqrt(len(g))),
                                   'n': len(g), 'g': g})
        pre, post = out['periods'][-2], out['periods'][-1]
        if pre and post:
            vp = sum((v - sum(pre['g']) / pre['n']) ** 2 for v in pre['g']) / (pre['n'] - 1) / pre['n']
            vq = sum((v - sum(post['g']) / post['n']) ** 2 for v in post['g']) / (post['n'] - 1) / post['n']
            d = sum(post['g']) / post['n'] - sum(pre['g']) / pre['n']; se = math.sqrt(vp + vq)
            df = se ** 4 / (vp ** 2 / (pre['n'] - 1) + vq ** 2 / (post['n'] - 1))
            # zmiana nadwyżki (stosunek zima/lato) po zakazie wobec poprzedniego okresu, w procentach
            out['change'] = {'d': pct(d), 'lo': pct(d - tcrit(df) * se), 'hi': pct(d + tcrit(df) * se)}
            # czy po zakazie nadwyżka dalej się zmienia: trend w sezonach od 2019/20
            P = [r for r in rows if r['y'] >= BAN]
            beta, se2, df2 = ols([[1.0, r['y'] - BAN] for r in P], [r['g'] for r in P])
            out['post_trend'] = {'b': round(beta[1] * 100, 1), 'lo': round((beta[1] - tcrit(df2) * se2[1]) * 100, 1),
                                 'hi': round((beta[1] + tcrit(df2) * se2[1]) * 100, 1)}
        for per in out['periods']:
            if per:
                del per['g']
        A['BAN'][pol] = out
        if 'change' in out:
            print(f'{pol}: nadwyżka sezonu grzewczego nad latem w okresach {[p and p["m"] for p in out["periods"]]}%, '
                  f'zmiana po zakazie {out["change"]["d"]}% ({out["change"]["lo"]}..{out["change"]["hi"]}), trend po zakazie {out["post_trend"]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--last', type=dt.date.fromisoformat, default=dt.date.today() - dt.timedelta(days=1), help='ostatni pełny dzień danych')
    a = ap.parse_args()
    daily = station_daily(a.last)
    A, eff = pm_years(a.last, daily)
    A['meta'] = {'last': a.last.isoformat(), 'generated': dt.date.today().isoformat(), 'station_effect': eff}
    met = weather()
    winters(A, {d: v[0] for d, v in met.items() if v[0] is not None}, a.last)
    normalize(A, a.last, daily, met)
    ban(A, a.last)
    out = ROOT / 'data' / 'krakow.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(A, ensure_ascii=False, separators=(',', ':')))
    print('zapisano', out.relative_to(ROOT), f'({out.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
