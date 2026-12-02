"""Pobiera dobowe dane synoptyczne IMGW-PIB dla stacji Kraków-Balice (kod 566).

Źródło: https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/dobowe/synop/
Lata zamknięte są w plikach <rok>/<rok>_566_s.zip, rok bieżący w plikach miesięcznych <rok>/<rok>_<mm>_s.zip (wszystkie stacje).
Wynik: data/raw/imgw/krakow_balice.csv (data, tmax, tmin, tsr [°C], opad_mm, snieg_cm).

Użycie:
    python3 scripts/fetch_imgw.py                 # brakujące lata + bieżący i poprzedni rok
    python3 scripts/fetch_imgw.py --all           # wszystko od nowa
"""
import argparse
import csv
import datetime as dt
import io
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data' / 'raw' / 'imgw' / 'krakow_balice.csv'
BASE = 'https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/dobowe/synop'
STATION_FILE = '566'           # kod w nazwach plików
STATION_ID = '350190566'       # kod w danych
COLS = ['data', 'tmax', 'tmin', 'tsr', 'opad_mm', 'snieg_cm']
# (indeks wartości, indeks statusu) w plikach s_d_*.csv; status 8 = brak pomiaru
FIELDS = [(5, 6), (7, 8), (9, 10), (13, 14), (16, 17)]


def download(url, dest):
    r = subprocess.run(['curl', '-sf', '--max-time', '120', '-o', str(dest), url])
    if r.returncode != 0:
        dest.unlink(missing_ok=True)
        return False
    return True


def parse_zip(path):
    rows = {}
    with zipfile.ZipFile(path) as zf:
        for n in zf.namelist():
            if not n.startswith('s_d_') or n.startswith('s_d_t_') or not n.endswith('.csv'):
                continue
            for r in csv.reader(io.TextIOWrapper(zf.open(n), encoding='cp1250')):
                if r[0] != STATION_ID:
                    continue
                d = dt.date(int(r[2]), int(r[3]), int(r[4])).isoformat()
                rows[d] = [d] + ['' if r[s].strip() == '8' else r[v].strip() for v, s in FIELDS]
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=2004)
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args()
    today = dt.date.today()
    rows = {}
    if OUT.exists() and not a.all:
        with open(OUT, encoding='utf-8') as f:
            rows = {r[0]: r for r in list(csv.reader(f))[1:]}
    have_years = {int(d[:4]) for d in rows}
    todo = [y for y in range(a.start, today.year + 1) if a.all or y not in have_years or y >= today.year - 1]
    with tempfile.TemporaryDirectory() as tmp:
        for y in todo:
            yearly = Path(tmp) / f'{y}_{STATION_FILE}_s.zip'
            files = [yearly] if download(f'{BASE}/{y}/{yearly.name}', yearly) else []
            if not files:  # rok jeszcze nie zamknięty: pliki miesięczne
                for m in range(1, 13):
                    f = Path(tmp) / f'{y}_{m:02d}_s.zip'
                    if download(f'{BASE}/{y}/{f.name}', f):
                        files.append(f)
            for f in files:
                rows.update(parse_zip(f))
            print(y, 'plików:', len(files), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(COLS)
        for d in sorted(rows):
            w.writerow(rows[d])
    print(f'{OUT.relative_to(ROOT)}: {len(rows)} dni, ostatni {max(rows)}')


if __name__ == '__main__':
    main()
