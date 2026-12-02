# Powietrze Kraków rok do roku

Stężenia pyłu PM10 i PM2.5 w Krakowie od 2005 r. porównane rok do roku, zestawione z temperaturą i znormalizowane do temperatury.

Wynik to jedna strona HTML, `web/index.html`, z danymi wbudowanymi w plik. Działa bez serwera: wystarczy ją otworzyć w przeglądarce.

## Źródła danych

| Dane | Źródło | Zakres |
|---|---|---|
| PM10, PM2.5: automatyczne pomiary godzinowe (`-1g`) ze wszystkich obecnie działających stacji w Krakowie | GIOŚ, API Państwowego Monitoringu Środowiska: `https://api.gios.gov.pl/pjp-api/v1/rest` | od 2004 r. |
| Średnia dobowa temperatura powietrza, stacja synoptyczna Kraków-Balice (kod 566) | IMGW-PIB, dane publiczne: `https://danepubliczne.imgw.pl` | od 2004 r. |

Dane GIOŚ z bieżącego roku mogą być jeszcze niezweryfikowane. IMGW publikuje dane dobowe z opóźnieniem około miesiąca.

## Struktura

```
scripts/fetch_gios.py   pobiera pomiary PM do raw/gios/
scripts/fetch_imgw.py   pobiera i rozpakowuje dane IMGW do raw/imgw/
scripts/aggregate.py    liczy wszystkie zestawienia -> data/krakow.json
scripts/build_page.py   wstawia dane do web/template.html -> web/index.html
data/krakow.json        przetworzone dane (w repozytorium)
web/template.html       strona bez danych (placeholder __DATA__)
web/index.html          gotowa strona
raw/                    surowe pobrane dane (~165 MB, poza gitem)
```

## Aktualizacja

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

`fetch_gios.py` pobiera tylko brakujące lata, a bieżący rok zawsze od nowa. Pełne pierwsze pobranie trwa kilkanaście minut. `aggregate.py` przyjmuje `--last RRRR-MM-DD` (ostatni pełny dzień); domyślnie bierze wczorajszy dzień.

## Metoda

- **Średnia dobowa stacji**: z co najmniej 18 godzin pomiarów. Godzina w danych GIOŚ oznacza koniec okresu uśredniania, więc pomiar z 00:00 należy do poprzedniej doby.
- **Średnia miejska**: średnia ze stacji, które miały pomiar danego dnia. Liczba stacji zmieniała się w czasie, od 2 w latach 2005–2009 do 8 obecnie. Stacji już zamkniętych nie uwzględniono.
- **Lata kalendarzowe**: 365 dni, 29 lutego pominięty. Pokazywane są lata z co najmniej 300 dniami pomiarów, więc rok 2004 nie jest uwzględniony.
- **Normy**: PM10: 50 µg/m³ (norma dobowa UE, dopuszczalne 35 dni w roku). PM2.5: 15 µg/m³ (zalecenie WHO 2021; dobowa norma UE wchodzi dopiero w 2030 r.).
- **Zimy**: grudzień–luty. Korelację liczono także po usunięciu liniowego trendu wieloletniego.
- **Normalizacja do temperatury**: model `log(PM) = efekt roku + f(temperatura)`. `f` to wspólna dla wszystkich lat krzywa w przedziałach co 2 °C z interpolacją liniową. Wartość znormalizowana to `PM × exp(f(T typowa dnia) − f(T rzeczywista))`, gdzie temperatura typowa to średnia z lat 2005–(bieżący rok − 1) dla danego dnia roku, wygładzona ±7 dni. Model nie uwzględnia wiatru, inwersji ani opadów.

To analiza robocza, a nie oficjalna metoda GIOŚ. Wyniki warto zweryfikować przed publicznym użyciem.
