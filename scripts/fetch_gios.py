"""Pobiera godzinowe pomiary PM10 i PM2.5 ze wszystkich stacji GIOŚ w Krakowie.

Źródło: API Państwowego Monitoringu Środowiska, https://api.gios.gov.pl/pjp-api/v1/rest
Wynik:
  data/raw/gios/pm_<rok>.csv   kolumna `czas` (koniec godziny pomiaru, CET) + kolumna na każde stanowisko (kod GIOŚ, µg/m³)
  data/raw/gios/stacje.csv     kody i nazwy stacji
Plik roku Y obejmuje godziny od Y-01-01 01:00 do Y+1-01-01 00:00, czyli pełne doby roku Y.

Użycie:
    python3 scripts/fetch_gios.py                      # brakujące lata + bieżący rok (w styczniu także poprzedni)
    python3 scripts/fetch_gios.py --refresh 2024 2025  # pobierz ponownie wskazane lata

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


def fetch_year(sid, year):
    rows, page = [], 0
    while True:
        q = urllib.parse.urlencode({'dateFrom': f'{year}-01-01 01:00', 'dateTo': f'{year + 1}-01-01 00:00', 'size': 5000, 'page': page})
        d = get(f'{API}/archivalData/getDataBySensor/{sid}?{q}')
        rows += d.get(DATA_KEY, [])
        page += 1
        if page >= (d.get('totalPages') or 1):
            return rows
        time.sleep(0.3)


def write_year(path, rows):
    """rows: rekordy API (Kod stanowiska, Data, Wartość). Zapisuje tylko pomiary godzinowe (kody kończące się na -1g)."""
    table, codes = {}, set()
    for r in rows:
        code = r['Kod stanowiska']
        if r['Wartość'] is None or not code.endswith('-1g'):
            continue
        codes.add(code)
        cell = table.setdefault(r['Data'], {})
        if code in cell:
            # W dniu zmiany czasu na letni API podaje 03:00 dwa razy, a 02:00 wcale; pierwszy rekord to godzina 02:00.
            prev = (dt.datetime.strptime(r['Data'], '%Y-%m-%d %H:%M:%S') - dt.timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
            table.setdefault(prev, {}).setdefault(code, cell[code])
        cell[code] = r['Wartość']
    codes = sorted(codes)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['czas'] + codes)
        for t in sorted(table):
            w.writerow([t] + [table[t].get(c, '') for c in codes])
    return len(codes), len(table)


def main():
    today = dt.date.today()
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=2004)
    ap.add_argument('--to', dest='end', type=int, default=today.year)
    ap.add_argument('--refresh', type=int, nargs='*',
                    default=[today.year] + ([today.year - 1] if today.month == 1 else []),
                    help='lata pobierane zawsze od nowa')
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ids = sensors()
    print(f'{len(ids)} stanowisk PM w mieście {CITY}', flush=True)
    for y in range(a.start, a.end + 1):
        path = OUT / f'pm_{y}.csv'
        if path.exists() and y not in a.refresh:
            continue
        rows = []
        for sid in ids:
            rows += fetch_year(sid, y)
        if not rows:
            continue
        n, h = write_year(path, rows)
        print(f'{path.relative_to(ROOT)}: {n} stanowisk, {h} godzin', flush=True)


if __name__ == '__main__':
    main()
