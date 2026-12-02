# Powietrze Kraków rok do roku

Stężenia pyłu PM10 i PM2.5 w Krakowie od 2005 r. porównane rok do roku, zestawione z temperaturą i znormalizowane do temperatury.

Wynik to jedna strona HTML, `web/index.html`, z danymi wbudowanymi w plik. Działa bez serwera: wystarczy ją otworzyć w przeglądarce. Codzienny bot publikuje ją też na GitHub Pages.

## Źródła danych

| Dane | Źródło | Plik w repozytorium |
|---|---|---|
| PM10, PM2.5: automatyczne pomiary godzinowe (`-1g`) ze wszystkich obecnie działających stacji w Krakowie | GIOŚ, API Państwowego Monitoringu Środowiska: `https://api.gios.gov.pl/pjp-api/v1/rest` | `data/raw/gios/pm_<rok>.csv`, `data/raw/gios/stacje.csv` |
| Dane dobowe stacji synoptycznej Kraków-Balice: temperatura, opad, pokrywa śnieżna | IMGW-PIB, dane publiczne: `https://danepubliczne.imgw.pl` | `data/raw/imgw/krakow_balice.csv` |

- **Pliki PM**: kolumna `czas` (koniec godziny pomiaru, CET, jak w API) i po jednej kolumnie na stanowisko (kod GIOŚ, µg/m³). Plik roku Y zawiera godziny od Y-01-01 01:00 do Y+1-01-01 00:00. W dniu zmiany czasu na letni API podaje godzinę 03:00 dwa razy, a 02:00 wcale; pierwszy z tych rekordów zapisujemy jako 02:00.
- **Plik IMGW**: kolumny `data, tmax, tmin, tsr` (°C), `opad_mm`, `snieg_cm`. Puste pole oznacza brak pomiaru.

Dane GIOŚ z bieżącego roku mogą być jeszcze niezweryfikowane. IMGW publikuje dane dobowe z opóźnieniem około miesiąca, więc wartości znormalizowane do temperatury kończą się na ostatnim opublikowanym dniu.

## Struktura

```
data/raw/               surowe dane (CSV, ~13 MB)
data/krakow.json        przetworzone zestawienia dla strony
scripts/fetch_gios.py   pobiera pomiary PM -> data/raw/gios/
scripts/fetch_imgw.py   pobiera dane IMGW -> data/raw/imgw/
scripts/aggregate.py    liczy zestawienia -> data/krakow.json
scripts/build_page.py   wstawia dane do web/template.html -> web/index.html
web/template.html       strona bez danych (placeholder __DATA__)
web/index.html          gotowa strona
.github/workflows/update.yml  codzienny bot
```

## Codzienny bot (GitHub Actions)

`.github/workflows/update.yml` działa w dwóch trybach:

| Tryb | Kiedy | Co pobiera | Czas |
|---|---|---|---|
| `daily` | codziennie 04:30 UTC (05:30 zimą, 06:30 latem), po każdym pushu do `main` | GIOŚ: nowe godziny od ostatniej zapisanej, z zakładką 7 dób na spóźnione pomiary. IMGW: tylko miesiące opublikowane od ostatniego pobrania | ~20 s |
| `full` | 1. dnia miesiąca 03:00 UTC | GIOŚ i IMGW: bieżący i poprzedni rok od nowa, żeby złapać poprawki | ~5 min |

Oba tryby można też uruchomić ręcznie: **Actions → Aktualizacja danych → Run workflow**. Za każdym razem bot:

1. pobiera dane w wybranym trybie,
2. przelicza zestawienia do wczoraj (pełne doby) i buduje stronę,
3. commituje zmiany w `data/` i `web/`, jeśli pojawiły się nowe dane,
4. publikuje `web/index.html` na GitHub Pages.

Dzisiejsza doba trafia na wykres następnego ranka, bo średnia dobowa wymaga co najmniej 18 godzin pomiarów.

Jednorazowa konfiguracja w ustawieniach repozytorium na GitHubie:

- **Settings → Pages → Build and deployment → Source: GitHub Actions**,
- **Settings → Actions → General → Workflow permissions: Read and write permissions**, jeśli bot nie może zrobić pusha.

GitHub Pages w repozytorium prywatnym wymaga płatnego planu. W darmowym planie repozytorium musi być publiczne.

## Ręczna aktualizacja

Wymaga Pythona 3.10+ i `curl`. Bez dodatkowych pakietów.

```bash
python3 scripts/fetch_gios.py
```

```bash
python3 scripts/fetch_imgw.py
```

```bash
python3 scripts/aggregate.py
```

```bash
python3 scripts/build_page.py
```

Skrypty pobierające domyślnie działają w trybie `daily`. `--mode full` pobiera od nowa bieżący i poprzedni rok oraz lata, których brakuje. `fetch_gios.py --mode full --refresh 2023 2024` pobiera od nowa wskazane lata, co przydaje się po rocznej weryfikacji danych przez GIOŚ. `aggregate.py` przyjmuje `--last RRRR-MM-DD` (ostatni pełny dzień); domyślnie bierze wczorajszy dzień.

## Metoda

- **Średnia dobowa stacji**: z co najmniej 18 godzin pomiarów. Godzina w danych GIOŚ oznacza koniec okresu uśredniania, więc pomiar z 00:00 należy do poprzedniej doby.
- **Indeks miejski** (wartość „dla Krakowa” na wszystkich wykresach): model `log(PM stacji, dzień) = efekt dnia + efekt stacji`, a indeks dnia to `exp(efekt dnia)`, czyli poziom przeciętnej stacji. Dzięki temu porównanie lat nie zależy od tego, które stacje akurat mierzyły. W latach 2005–2009 PM10 mierzyły tylko Al. Krasińskiego (średnio ×1,37 względem przeciętnej stacji) i Bulwarowa, a obecnie mierzy 8 stacji. Indeks zakłada stały w czasie stosunek stężeń między stacjami. Stacji już zamkniętych w danych nie ma, bo API zwraca tylko stacje czynne.
- **Lata kalendarzowe**: 365 dni, 29 lutego pominięty. Pokazywane są lata, w których indeks ma co najmniej 300 dni, więc rok 2004 nie jest uwzględniony.
- **Przekroczenia**: liczone dla każdej stacji osobno, tak jak w normie UE, na średnich dobowych bez zaokrągleń. Pokazujemy najgorszą stację spośród tych, które mają pomiary w co najmniej 75% dni okresu. Ten sam próg pokrycia obowiązuje w tabeli stacji. Liczby pochodzą z automatycznych pomiarów godzinowych i mogą się różnić od oficjalnej oceny GIOŚ, opartej na metodzie referencyjnej.
- **Normy**:
  - PM10: 50 µg/m³ (norma dobowa UE, najwyżej 35 dni w roku na stacji).
  - Od 2030 r. (dyrektywa 2024/2881): PM10 45 µg/m³ i PM2.5 25 µg/m³, każdy najwyżej 18 dni w roku.
  - Dla PM2.5 próg 15 µg/m³ to zalecenie dobowe WHO 2021, które dopuszcza 3–4 dni przekroczeń w roku.
- **Zimy**: grudzień–luty. Zależność od temperatury liczona na zmianach z zimy na zimę: różnica średniej temperatury a zmiana logarytmu stężenia. Taka miara nie zależy od wieloletniego spadku emisji, także skokowego po zakazie palenia węglem i drewnem (wrzesień 2019). Przedział ufności 95% z transformacji Fishera.
- **Okresy porównań** to sezony grzewcze: 2005/06–2012/13, 2013/14–2018/19 i od 2019/20, pierwszego sezonu po zakazie.
- **Normalizacja do temperatury**:
  - Model: `log(indeks) = efekt roku + sezon + b(dzień roku) × odchylenie temperatury od normy`. Sezon to 3 harmoniki dnia roku, a `b` zmienia się płynnie w ciągu roku (2 harmoniki).
  - Efekt roku przejmuje spadek emisji, a sezon typowy cykl roczny, więc `b` mierzy tylko wpływ dnia cieplejszego lub chłodniejszego niż zwykle. Zimą `b` jest ujemne (około −7% na 1 °C w styczniu), latem dodatnie (około +8% w sierpniu).
  - Norma temperatury to średnia z lat 2005–(bieżący rok − 1) dla danego dnia roku, wygładzona ±7 dni.
  - Wartość znormalizowana to `indeks × exp(−b × odchylenie)`. Przekroczenia znormalizowane liczone są tak samo, na znormalizowanych wartościach stacji.
  - Strona podaje R² trzech modeli: sam rok, rok z sezonem i pełny model, żeby było widać, ile wnosi sama temperatura.
  - Model nie uwzględnia wiatru, inwersji ani opadów.
- **Wygładzanie** na wykresie dziennym: średnia krocząca z dokładnie 7 albo 30 dni, liczona tylko dla dni z pomiarem. Linia nie wychodzi poza ostatni pomiar.

To analiza robocza, a nie oficjalna metoda GIOŚ. Wyniki warto zweryfikować przed publicznym użyciem.
