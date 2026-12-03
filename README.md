# Powietrze Kraków rok do roku

Stężenia PM10, PM2.5 i NO₂ w Krakowie od 2005 r. porównane rok do roku, zestawione z temperaturą i skorygowane o pogodę (temperatura, wiatr, opad), z oceną zmiany po zakazie palenia węglem.

Wynik to jedna strona HTML, `web/index.html`, z danymi wbudowanymi w plik. Działa bez serwera: wystarczy ją otworzyć w przeglądarce. Codzienny bot publikuje ją też na GitHub Pages.

## Źródła danych

| Dane | Źródło | Plik w repozytorium |
|---|---|---|
| PM10, PM2.5, NO₂: automatyczne pomiary godzinowe (`-1g`) ze wszystkich obecnie działających stacji w Krakowie | GIOŚ, API Państwowego Monitoringu Środowiska: `https://api.gios.gov.pl/pjp-api/v1/rest` | `data/raw/gios/pm_<rok>.csv`, `data/raw/gios/no2_<rok>.csv`, `data/raw/gios/stacje.csv` |
| Stacja synoptyczna Kraków-Balice: temperatura, opad, pokrywa śnieżna (dane dobowe), prędkość wiatru (dane terminowe, co godzinę) | IMGW-PIB, dane publiczne: `https://danepubliczne.imgw.pl` | `data/raw/imgw/krakow_balice.csv` |

- **Pliki PM i NO₂**: kolumna `czas` (koniec godziny pomiaru, CET, jak w API) i po jednej kolumnie na stanowisko (kod GIOŚ, µg/m³). Plik roku Y zawiera godziny od Y-01-01 01:00 do Y+1-01-01 00:00. W dniu zmiany czasu na letni API podaje godzinę 03:00 dwa razy, a 02:00 wcale; pierwszy z tych rekordów zapisujemy jako 02:00.
- **Plik IMGW**: kolumny `data, tmax, tmin, tsr` (°C), `opad_mm`, `snieg_cm`, `wiatr_ms` (średnia z 24 pomiarów godzinowych, doba UTC). Puste pole oznacza brak pomiaru. Status „brak zjawiska” (od 2024 r. IMGW zostawia wtedy puste pole) zapisujemy jako 0. Wiatr pochodzi z danych terminowych, bo dobowe pliki z wiatrem IMGW publikuje tylko dla lat zamkniętych.

Dane GIOŚ z bieżącego roku mogą być jeszcze niezweryfikowane. IMGW publikuje dane z opóźnieniem około miesiąca, więc wartości skorygowane o pogodę kończą się na ostatnim opublikowanym dniu.

## Struktura

```
data/raw/               surowe dane (CSV, ~19 MB)
data/krakow.json        przetworzone zestawienia dla strony
scripts/fetch_gios.py   pobiera pomiary PM i NO2 -> data/raw/gios/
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

Skrypty pobierające domyślnie działają w trybie `daily`. Jeśli dla danego wskaźnika nie ma jeszcze żadnych plików, `fetch_gios.py` pobiera całą historię (dla NO₂ około 15 minut). `--mode full` pobiera od nowa bieżący i poprzedni rok oraz lata, których brakuje. `fetch_gios.py --mode full --refresh 2023 2024` pobiera od nowa wskazane lata, co przydaje się po rocznej weryfikacji danych przez GIOŚ. `aggregate.py` przyjmuje `--last RRRR-MM-DD` (ostatni pełny dzień); domyślnie bierze wczorajszy dzień.

## Metoda

- **Średnia dobowa stacji**: z co najmniej 18 godzin pomiarów. Godzina w danych GIOŚ oznacza koniec okresu uśredniania, więc pomiar z 00:00 należy do poprzedniej doby.
- **Indeks miejski** (wartość „dla Krakowa” na wszystkich wykresach): model `log(PM stacji, dzień) = efekt dnia + efekt stacji`, a indeks dnia to `exp(efekt dnia)`, czyli poziom przeciętnej stacji. Dzięki temu porównanie lat nie zależy od tego, które stacje akurat mierzyły. W latach 2005–2009 PM10 mierzyły tylko Al. Krasińskiego (średnio ×1,37 względem przeciętnej stacji) i Bulwarowa, a obecnie mierzy 8 stacji. Indeks zakłada stały w czasie stosunek stężeń między stacjami. Stacji już zamkniętych w danych nie ma, bo API zwraca tylko stacje czynne.
- **Lata kalendarzowe**: 365 dni, 29 lutego pominięty. Pokazywane są lata, w których indeks ma co najmniej 300 dni, więc rok 2004 nie jest uwzględniony.
- **Przekroczenia**: liczone dla każdej stacji osobno, tak jak w normie UE, na średnich dobowych bez zaokrągleń. Pokazujemy najgorszą stację spośród tych, które mają pomiary w co najmniej 75% dni okresu. Jeśli stacja z niepełnymi pomiarami mimo braków ma więcej dni powyżej progu (albo wyższą średnią) niż najgorsza stacja z pełnymi danymi, wykres roczny oznacza to obrysem lub pustą kropką: to wartość minimalna, np. Al. Krasińskiego w 2022 r. (pomiary w ok. 70% dni). Ten sam próg pokrycia obowiązuje w tabeli stacji. Liczby pochodzą z automatycznych pomiarów godzinowych i mogą się różnić od oficjalnej oceny GIOŚ, opartej na metodzie referencyjnej.
- **Normy**:
  - PM10: 50 µg/m³ (norma dobowa UE, najwyżej 35 dni w roku na stacji).
  - Od 2030 r. (dyrektywa 2024/2881): PM10 45 µg/m³ i PM2.5 25 µg/m³, każdy najwyżej 18 dni w roku.
  - Dla PM2.5 próg 15 µg/m³ to zalecenie dobowe WHO 2021, które dopuszcza 3–4 dni przekroczeń w roku.
- **Zimy**: grudzień–luty. Zależność od temperatury liczona na zmianach z zimy na zimę: różnica średniej temperatury a zmiana logarytmu stężenia. Taka miara nie zależy od wieloletniego spadku emisji, także skokowego po zakazie palenia węglem i drewnem (wrzesień 2019). Przedział ufności 95% z transformacji Fishera.
- **Okresy porównań** to sezony grzewcze: 2005/06–2012/13, 2013/14–2018/19 i od 2019/20, pierwszego sezonu po zakazie.
- **Korekta o pogodę**:
  - Model: `log(indeks) = efekt roku + sezon + Σ b_k(dzień roku) × odchylenie_k od normy` dla trzech zmiennych: temperatura, `ln(wiatr)` (wiatr słabszy niż 0,5 m/s liczony jako 0,5) i `ln(1 + opad)`. Każda zmienna to średnia z dnia pomiaru i dnia poprzedniego, bo smog narasta przez kilka dni.
  - Sezon to 3 harmoniki dnia roku. Nachylenia `b` zmieniają się płynnie w ciągu roku: 2 harmoniki dla temperatury i wiatru, 1 dla opadu.
  - Efekt roku przejmuje spadek emisji, a sezon typowy cykl roczny, więc `b` mierzą tylko wpływ pogody innej niż zwykle o tej porze roku.
  - Norma to średnia z lat 2005–(bieżący rok − 1) dla danego dnia roku, wygładzona: temperatura ±7 dni, wiatr i opad ±15 dni.
  - Wartość skorygowana to `indeks × exp(−Σ b × odchylenie)`. Przekroczenia skorygowane liczone są tak samo, na skorygowanych wartościach stacji.
  - R² dla PM10: sam rok 0,22, z sezonem 0,42, z temperaturą 0,52, z wiatrem i opadem 0,76. W połowie stycznia dwa razy silniejszy wiatr niż zwykle obniża PM10 o ok. 40%, opad 5 mm (w obu dniach) o ok. 49%, a 1 °C cieplej o ok. 4%. W modelu bez wiatru efekt temperatury wychodzi ok. dwa razy większy (−8%), bo mroźne dni są zwykle bezwietrzne.
  - Model nie zna wysokości warstwy mieszania ani inwersji, więc typowe zimowe warunki zostają w wartościach skorygowanych.
- **Zakaz palenia węglem i drewnem** (Kraków, od 1 września 2019 r.):
  - Dla każdego sezonu liczymy stosunek średniej geometrycznej wartości skorygowanych o pogodę w listopadzie–marcu do maja–września przed sezonem. Oba okresy muszą mieć pomiary w co najmniej 80% dni.
  - Latem w domach się nie pali, więc zmiana tego stosunku oddziela ogrzewanie od zmian ruchu, przemysłu i tła regionalnego.
  - Porównujemy średnie okresów (z przedziałem t) i ostatnie dwa okresy testem Welcha. Trend po zakazie to regresja liniowa na sezonach od 2019/20. Sezony traktujemy jak niezależne.
  - Wynik dla PM10: nadwyżka sezonu grzewczego spadła ze 105% (2013/14–2018/19) do 68% (od 2019/20), czyli stosunek zima/lato zmienił się o −18% (95% CI od −27% do −7%). Większość spadku nastąpiła przed zakazem, w czasie wymiany pieców, a po zakazie nadwyżka nie ma wyraźnego trendu. Dla PM2.5, mierzonego tylko na 2 stacjach, zmiana mieści się w granicach przypadku.
  - Sam poziom nadwyżki zawiera też typową zimową pogodę. Punktem odniesienia jest NO₂, który prawie nie pochodzi z ogrzewania; jego nadwyżka zimowa wynosi ok. 20%.
  - Zakaz był ostatnim etapem wieloletniej wymiany pieców, więc porównanie okresów nie oddziela samego zakazu od wcześniejszego programu.
- **NO₂**: ten sam indeks miejski i ta sama korekta o pogodę. Linia na wykresach to zalecenie dobowe WHO 2021 (25 µg/m³). Norma UE dla NO₂ dotyczy średniej rocznej (40 µg/m³, od 2030 r. 20) i godzinowej (200 µg/m³).
- **Wygładzanie** na wykresie dziennym: średnia krocząca z dokładnie 7 albo 30 dni, liczona tylko dla dni z pomiarem. Linia nie wychodzi poza ostatni pomiar.

To analiza robocza, a nie oficjalna metoda GIOŚ. Wyniki warto zweryfikować przed publicznym użyciem.
