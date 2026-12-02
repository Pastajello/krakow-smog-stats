"""Pobiera godzinowe pomiary PM10 i PM2.5 ze wszystkich stacji GIOŚ w Krakowie.

Źródło: API Państwowego Monitoringu Środowiska, https://api.gios.gov.pl/pjp-api/v1/rest
Wynik:
  data/raw/gios/pm_<rok>.csv   kolumna `czas` (koniec godziny pomiaru, CET) + kolumna na każde stanowisko (kod GIOŚ, µg/m³)
  data/raw/gios/stacje.csv     kody i nazwy stacji
Plik roku Y obejmuje godziny od Y-01-01 01:00 do Y+1-01-01 00:00, czyli pełne doby roku Y.

Tryby:
    python3 scripts/fetch_gios.py                     # daily: dopisuje nowe godziny (od ostatniej zapisanej minus 7 dób)
    python3 scripts/fetch_gios.py --mode full         # full: bieżący i poprzedni rok od nowa (łapie poprawki GIOŚ) + brakujące lata
    python3 scripts/fetch_gios.py --mode full --refresh 2023 2024   # wskazane lata od nowa

Zapytania idą przez curl (część instalacji Pythona na macOS nie ma certyfikatów CA).
"""
import argparse
import csv
import datetime as dt
import json
import subprocess
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data' / 'raw' / 'gios'
API = 'https://api.gios.gov.pl/pjp-api/v1/rest'
CITY = 'Kraków'
POLLUTANTS = ('PM10', 'PM2.5')
DATA_KEY = 'Lista archiwalnych wyników pomiarów'
FMT = '%Y-%m-%d %H:%M:%S'
OVERLAP = dt.timedelta(days=7)   # tryb daily: pobierz ponownie ostatnie doby (spóźnione godziny); starsze poprawki łapie tryb full


def get(url, tries=6):
    for a in range(tries):
        try:
            out = subprocess.run(['curl', '-sf', '--max-time', '180', url], capture_output=True, check=True).stdout
            return json.loads(out)
        except Exception as e:  # noqa: BLE001 - retry on any network/parse error
            print(f'  ponawiam ({e})', flush=True)
            time.sleep(5 * (a + 1))
    raise SystemExit(f'Nie udało się pobrać: {url}')


def first_list(d):
    return next(v for v in d.values() if isinstance(v, list))


def sensors():
    """Zapisuje listę stacji w mieście i zwraca identyfikatory stanowisk PM10/PM2.5."""
    stations = [s for s in first_list(get(f'{API}/station/findAll?size=500')) if s['Nazwa miasta'] == CITY]
    with open(OUT / 'stacje.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['kod_stacji', 'nazwa', 'szerokosc', 'dlugosc'])
        for s in sorted(stations, key=lambda s: s['Kod stacji']):
            w.writerow([s['Kod stacji'], s['Nazwa stacji'], s['WGS84 φ N'], s['WGS84 λ E']])
    ids = []
    for s in stations:
        lst = first_list(get(f'{API}/station/sensors/{s["Identyfikator stacji"]}'))
        ids += [x['Identyfikator stanowiska'] for x in lst if x['Wskaźnik - kod'] in POLLUTANTS]
    return ids


def fetch(sid, start, end):
    """Rekordy stanowiska z przedziału [start, end] (oba jako datetime, max 366 dni)."""
    rows, page = [], 0
    while True:
        q = urllib.parse.urlencode({'dateFrom': start.strftime('%Y-%m-%d %H:%M'), 'dateTo': end.strftime('%Y-%m-%d %H:%M'), 'size': 5000, 'page': page})
        d = get(f'{API}/archivalData/getDataBySensor/{sid}?{q}')
        rows += d.get(DATA_KEY, [])
        page += 1
        if page >= (d.get('totalPages') or 1):
            return rows
        time.sleep(0.3)


def year_of(t):
    """Rok doby, do której należy godzina (godzina 00:00 zamyka poprzednią dobę)."""
    return (dt.datetime.strptime(t, FMT) - dt.timedelta(hours=1)).year


def to_table(rows):
    """Rekordy API -> {czas: {kod: wartość}}; tylko pomiary godzinowe (kody kończące się na -1g)."""
    table = {}
    for r in rows:
        code = r['Kod stanowiska']
        if r['Wartość'] is None or not code.endswith('-1g'):
            continue
        cell = table.setdefault(r['Data'], {})
        if code in cell:
            # W dniu zmiany czasu na letni API podaje 03:00 dwa razy, a 02:00 wcale; pierwszy rekord to godzina 02:00.
            prev = (dt.datetime.strptime(r['Data'], FMT) - dt.timedelta(hours=1)).strftime(FMT)
            table.setdefault(prev, {}).setdefault(code, cell[code])
        cell[code] = r['Wartość']
    return table


def read_table(path):
    if not path.exists():
        return {}
    with open(path, encoding='utf-8') as f:
        rd = csv.reader(f)
        codes = next(rd)[1:]
        return {row[0]: {c: float(v) for c, v in zip(codes, row[1:]) if v != ''} for row in rd}


def write_table(path, table):
    codes = sorted({c for cell in table.values() for c in cell})
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['czas'] + codes)
        for t in sorted(table):
            w.writerow([t] + [table[t].get(c, '') for c in codes])
    return len(codes), len(table)


def write_year(path, rows):
    """Zapisuje rok od nowa z rekordów API."""
    return write_table(path, to_table(rows))


def full(ids, years):
    for y in years:
        rows = []
        for sid in ids:
            rows += fetch(sid, dt.datetime(y, 1, 1, 1), dt.datetime(y + 1, 1, 1, 0))
        if not rows:
            print(f'{y}: brak danych', flush=True)
            continue
        path = OUT / f'pm_{y}.csv'
        n, h = write_year(path, rows)
        print(f'{path.relative_to(ROOT)}: {n} stanowisk, {h} godzin', flush=True)


def daily(ids):
    files = sorted(OUT.glob('pm_*.csv'))
    if not files:
        raise SystemExit('Brak danych w data/raw/gios. Najpierw uruchom: python3 scripts/fetch_gios.py --mode full')
    last = max(read_table(files[-1]))
    start = dt.datetime.strptime(last, FMT) - OVERLAP
    end = dt.datetime.combine(dt.date.today() + dt.timedelta(days=1), dt.time())
    rows = []
    for sid in ids:
        rows += fetch(sid, start, end)
    new = to_table(rows)
    by_year = {}
    for t, cell in new.items():
        by_year.setdefault(year_of(t), {})[t] = cell
    for y, part in sorted(by_year.items()):
        path = OUT / f'pm_{y}.csv'
        table = read_table(path)
        for t, cell in part.items():
            table.setdefault(t, {}).update(cell)
        n, h = write_table(path, table)
        print(f'{path.relative_to(ROOT)}: {n} stanowisk, {h} godzin (dopisano {start:%Y-%m-%d %H:%M} – {max(part)})', flush=True)


def main():
    today = dt.date.today()
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['daily', 'full'], default='daily')
    ap.add_argument('--from', dest='start', type=int, default=2004, help='tryb full: pierwszy rok')
    ap.add_argument('--refresh', type=int, nargs='*', default=[today.year - 1, today.year], help='tryb full: lata pobierane od nowa')
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ids = sensors()
    print(f'{len(ids)} stanowisk PM w mieście {CITY}', flush=True)
    if a.mode == 'daily':
        daily(ids)
    else:
        years = [y for y in range(a.start, today.year + 1) if y in a.refresh or not (OUT / f'pm_{y}.csv').exists()]
        full(ids, years)


if __name__ == '__main__':
    main()
