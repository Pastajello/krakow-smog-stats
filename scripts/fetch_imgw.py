"""Pobiera dobowe dane synoptyczne IMGW-PIB dla stacji Kraków-Balice (kod 566).

Źródło: https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/dobowe/synop/
Lata zamknięte są w plikach <rok>/<rok>_566_s.zip, bieżący rok w plikach miesięcznych <rok>/<rok>_<mm>_s.zip (wszystkie stacje).
Wynik: raw/imgw/zip/*.zip oraz rozpakowane raw/imgw/csv/*.csv.

Użycie:
    python3 scripts/fetch_imgw.py
"""
import argparse
import datetime as dt
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZIP = ROOT / 'raw' / 'imgw' / 'zip'
CSV = ROOT / 'raw' / 'imgw' / 'csv'
BASE = 'https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/dobowe/synop'
STATION = '566'


def download(url, dest):
    r = subprocess.run(['curl', '-sf', '--max-time', '120', '-o', str(dest), url])
    if r.returncode != 0:
        dest.unlink(missing_ok=True)
        return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='start', type=int, default=2004)
    a = ap.parse_args()
    ZIP.mkdir(parents=True, exist_ok=True)
    CSV.mkdir(parents=True, exist_ok=True)
    this_year = dt.date.today().year
    for y in range(a.start, this_year + 1):
        yearly = ZIP / f'{y}_{STATION}_s.zip'
        if yearly.exists() and y < this_year - 1:
            continue
        if download(f'{BASE}/{y}/{yearly.name}', yearly):
            print('pobrano', yearly.name)
            continue
        for m in range(1, 13):  # rok jeszcze nie zamknięty: pliki miesięczne
            f = ZIP / f'{y}_{m:02d}_s.zip'
            if download(f'{BASE}/{y}/{f.name}', f):
                print('pobrano', f.name)
    for z in sorted(ZIP.glob('*.zip')):
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                if n.endswith('.csv') and '/' not in n and '..' not in n:
                    (CSV / n).write_bytes(zf.read(n))
    print('rozpakowano do', CSV)


if __name__ == '__main__':
    main()
