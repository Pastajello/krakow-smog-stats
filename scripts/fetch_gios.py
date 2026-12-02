"""Pobiera godzinowe pomiary PM10 i PM2.5 ze wszystkich stacji GIOŚ w Krakowie.

Źródło: API Państwowego Monitoringu Środowiska, https://api.gios.gov.pl/pjp-api/v1/rest
Wynik: raw/gios/h_<id stanowiska>_<rok>.json (jeden plik na stanowisko i rok).

Użycie:
    python3 scripts/fetch_gios.py                 # od 2004 do bieżącego roku, brakujące pliki
    python3 scripts/fetch_gios.py --refresh 2026  # pobierz ponownie wskazane lata

Zapytania idą przez curl (część instalacji Pythona na macOS nie ma certyfikatów CA).
"""
import argparse
import datetime as dt
import json
import subprocess
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'raw' / 'gios'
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
    stations = first_list(get(f'{API}/station/findAll?size=500'))
    (OUT / 'stations.json').write_text(json.dumps(stations, ensure_ascii=False))
    out = []
    for s in stations:
        if s['Nazwa miasta'] != CITY:
            continue
        sid = s['Identyfikator stacji']
        lst = first_list(get(f'{API}/station/sensors/{sid}'))
        (OUT / f'sensors_{sid}.json').write_text(json.dumps(lst, ensure_ascii=False))
        out += [x['Identyfikator stanowiska'] for x in lst if x['Wskaźnik - kod'] in POLLUTANTS]
    return out


def fetch_year(sid, year):
    # Godzina oznacza koniec okresu uśredniania, więc doba roku Y to Y-01-01 01:00 .. Y+1-01-01 00:00 (max 366 dni na zapytanie).
    rows, page = [], 0
    while True:
        q = urllib.parse.urlencode({'dateFrom': f'{year}-01-01 01:00', 'dateTo': f'{year + 1}-01-01 00:00', 'size': 5000, 'page': page})
        d = get(f'{API}/archivalData/getDataBySensor/{sid}?{q}')
        rows += d.get(DATA_KEY, [])
        page += 1
        if page >= (d.get('totalPages') or 1):
            return rows
        time.sleep(0.3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=2004)
    ap.add_argument('--to', dest='end', type=int, default=dt.date.today().year)
    ap.add_argument('--refresh', type=int, nargs='*', default=[dt.date.today().year], help='lata pobierane zawsze od nowa')
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ids = sensors()
    print(f'{len(ids)} stanowisk PM w mieście {CITY}', flush=True)
    for sid in ids:
        for y in range(a.start, a.end + 1):
            f = OUT / f'h_{sid}_{y}.json'
            if f.exists() and y not in a.refresh:
                continue
            rows = fetch_year(sid, y)
            f.write_text(json.dumps(rows, ensure_ascii=False))
            print(sid, y, len(rows), flush=True)


if __name__ == '__main__':
    main()
