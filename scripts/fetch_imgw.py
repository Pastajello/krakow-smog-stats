"""Pobiera dane synoptyczne IMGW-PIB dla stacji Kraków-Balice (kod 566).

Źródło: https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/
  dobowe/synop     temperatura, opad, pokrywa śnieżna
  terminowe/synop  prędkość wiatru co godzinę (UTC); średnia dobowa liczona z 24 godzin. Dobowe pliki z wiatrem
                   (s_d_t) IMGW publikuje tylko dla lat zamkniętych, terminowe także miesięcznie dla roku bieżącego.
Lata zamknięte są w plikach <rok>/<rok>_566_s.zip, rok bieżący w plikach miesięcznych <rok>/<rok>_<mm>_s.zip (wszystkie stacje).
Wynik: data/raw/imgw/krakow_balice.csv (data, tmax, tmin, tsr [°C], opad_mm, snieg_cm, wiatr_ms).

Tryby:
    python3 scripts/fetch_imgw.py                 # daily: tylko miesiące opublikowane od ostatniego pobrania
    python3 scripts/fetch_imgw.py --mode full     # full: bieżący i poprzedni rok od nowa + brakujące lata
    python3 scripts/fetch_imgw.py --all           # wszystkie lata od nowa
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
BASE = 'https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/{}/synop'
KINDS = ('dobowe', 'terminowe')
STATION_FILE = '566'           # kod w nazwach plików
STATION_ID = '350190566'       # kod w danych
COLS = ['data', 'tmax', 'tmin', 'tsr', 'opad_mm', 'snieg_cm', 'wiatr_ms']
# (indeks wartości, indeks statusu) w plikach s_d_*.csv; status 8 = brak pomiaru, 9 = brak zjawiska
FIELDS = [(5, 6), (7, 8), (9, 10), (13, 14), (16, 17)]
WIND = (25, 26)                # FWR i status w plikach s_t_*.csv
MIN_HOURS = 20                 # średnia dobowa wiatru z co najmniej tylu godzin


def download(url, dest):
    r = subprocess.run(['curl', '-sf', '--max-time', '120', '-o', str(dest), url])
    if r.returncode != 0:
        dest.unlink(missing_ok=True)
        return False
    return True


def value(v, status):
    """Status 8: brak pomiaru. Status 9: brak zjawiska (od 2024 r. IMGW zostawia wtedy puste pole), czyli 0."""
    v, status = v.strip(), status.strip()
    if status == '8':
        return ''
    return v or ('0' if status == '9' else '')


def parse_zip(path, rows, wind):
    """Dopisuje dane stacji z archiwum: s_d_* do rows (dobowe), s_t_* do wind (godzinowe prędkości)."""
    with zipfile.ZipFile(path) as zf:
        for n in zf.namelist():
            daily = n.startswith('s_d_') and not n.startswith('s_d_t_')
            if not (daily or n.startswith('s_t_')) or not n.endswith('.csv'):
                continue
            for r in csv.reader(io.TextIOWrapper(zf.open(n), encoding='cp1250')):
                if r[0] != STATION_ID:
                    continue
                d = dt.date(int(r[2]), int(r[3]), int(r[4])).isoformat()
                if daily:
                    old = rows.get(d) or [''] * len(COLS)
                    rows[d] = [d] + [value(r[v], r[s]) for v, s in FIELDS] + old[len(FIELDS) + 1:]
                elif r[WIND[1]].strip() != '8' and r[WIND[0]].strip():
                    wind.setdefault(d, {})[r[5]] = float(r[WIND[0]])


def year_files(tmp, y, months=range(1, 13)):
    """Dla każdego rodzaju danych: plik roczny stacji, a jeśli rok nie jest jeszcze zamknięty, pliki miesięczne."""
    files = []
    for kind in KINDS:
        base = BASE.format(kind)
        yearly = Path(tmp) / f'{kind}_{y}_{STATION_FILE}_s.zip'
        if download(f'{base}/{y}/{y}_{STATION_FILE}_s.zip', yearly):
            files.append(yearly)
            continue
        for m in months:
            f = Path(tmp) / f'{kind}_{y}_{m:02d}_s.zip'
            if download(f'{base}/{y}/{y}_{m:02d}_s.zip', f):
                files.append(f)
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['daily', 'full'], default='daily',
                    help='daily: tylko nowo opublikowane miesiące; full: bieżący i poprzedni rok od nowa + brakujące lata')
    ap.add_argument('--from', dest='start', type=int, default=2004)
    ap.add_argument('--all', action='store_true', help='wszystkie lata od nowa')
    a = ap.parse_args()
    today = dt.date.today()
    rows, wind = {}, {}
    if OUT.exists() and not a.all:
        with open(OUT, encoding='utf-8') as f:
            rows = {r[0]: r + [''] * (len(COLS) - len(r)) for r in list(csv.reader(f))[1:]}
    with tempfile.TemporaryDirectory() as tmp:
        if a.mode == 'daily' and rows and not a.all:
            last = dt.date.fromisoformat(max(rows))
            prev_month_end = today.replace(day=1) - dt.timedelta(days=1)
            if last >= prev_month_end:
                print(f'Brak nowych miesięcy do pobrania (dane do {last}).')
                return
            # miesiące od następnego po ostatnim zapisanym do poprzedniego miesiąca
            want, d = {}, last.replace(day=1) + dt.timedelta(days=32)
            d = d.replace(day=1)
            while d <= prev_month_end:
                want.setdefault(d.year, []).append(d.month)
                d = (d + dt.timedelta(days=32)).replace(day=1)
            for y, months in want.items():
                files = year_files(tmp, y, months)
                for f in files:
                    parse_zip(f, rows, wind)
                print(y, 'miesiące', months, 'plików:', len(files), flush=True)
        else:
            have_years = {int(d[:4]) for d in rows}
            for y in range(a.start, today.year + 1):
                if a.all or y not in have_years or y >= today.year - 1:
                    files = year_files(tmp, y)
                    for f in files:
                        parse_zip(f, rows, wind)
                    print(y, 'plików:', len(files), flush=True)
    if not rows:
        raise SystemExit('Nie pobrano żadnych danych IMGW.')
    for d, h in wind.items():
        if d in rows:
            rows[d][COLS.index('wiatr_ms')] = f'{sum(h.values()) / len(h):.2f}' if len(h) >= MIN_HOURS else ''
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(COLS)
        for d in sorted(rows):
            w.writerow(rows[d])
    print(f'{OUT.relative_to(ROOT)}: {len(rows)} dni, ostatni {max(rows)}')


if __name__ == '__main__':
    main()
