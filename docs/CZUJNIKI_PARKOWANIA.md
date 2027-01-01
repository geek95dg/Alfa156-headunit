# Czujniki parkowania: oryginalne czujniki Alfy i BCM

**Stan na 1 stycznia 2027.** Masz 4 czujniki `602 376 02` z oryginalną wiązką,
bez sterownika. Na stole zastępuje go Arduino Nano, a odległości pokazuje BCM.
W aucie tę samą pracę razem z otwieraniem bagażnika może przejąć jedno ESP32-S3:
[`TYL_AUTA_ESP32.md`](TYL_AUTA_ESP32.md). Nastawy z testu są wspólne.

| Etap | Stan |
|---|---|
| Program Nano, moduł w BCM, cztery strefy na obrazie z cofania | gotowe, sprawdzone bez czujników |
| Styki, napięcie i impuls czujnika 602 376 | **nieznane**, ustala je test na stole (§2–§5) |
| Montaż w aucie | po udanym teście (§6) |
| Widok 360° | po podłączeniu kamer bocznych (§7) |

BCM nie pokaże żadnej odległości, dopóki nie wpiszesz wyniku testu. To celowe:
zła odległość jest gorsza niż żadna.

> Układ niżej zakłada typowy czujnik z 3 stykami: zasilanie, masa i jeden
> przewód, którym idzie impuls i echo. Opisu tego czujnika nie znalazłem. Jeśli
> w dokumentacji Alfy jest coś innego, **ważniejsza jest dokumentacja**.
> Wzorem jest [opis podobnego czujnika Bosch](https://www.instructables.com/Hacking-Automotive-Ultrasonic-Sensors/)
> z aut GM i Chryslera: 8,5 V, 20–25 mA, przewód w spoczynku ma 8 V, a sterownik
> i czujnik na zmianę ściągają go do masy.

## 1. Części

| Co | Do testu jednego czujnika | Do czterech |
|---|---|---|
| Arduino Nano | 1 (może być to z czujnikiem światła i temperatury) | 1 osobne |
| LM2596 (masz) i zasilacz 12 V | 1 | 1, w aucie z instalacji 12 V |
| BC547 (NPN) | 2 | 8 |
| R1: rezystor 100 Ω / 1 W, tylko do pierwszego włączenia | 1 | 1 |
| R1: rezystor 10 Ω / 1 W | 1 | 4 |
| rezystor 100 Ω w linii sygnału | 1 | 4 |
| rezystory 1 kΩ, 4,7 kΩ, 10 kΩ, 22 kΩ | po 1 | po 4 |
| kondensator 47 µF / 25 V | 1 | 4 |

## 2. Znajdź styki czujnika

Wszystko **bez zasilania**, samym miernikiem.

**Sygnał.** Cztery wtyczki czujników na wiązce, miernik na ciągłość:

1. Dotykaj tego samego styku we wszystkich czterech wtyczkach.
2. Dwa styki powinny łączyć się między wszystkimi wtyczkami: to zasilanie i masa.
3. Trzeci nie łączy się z pozostałymi wtyczkami: to **sygnał**.

Wychodzi inaczej? Zatrzymaj się i przyślij pomiary.

**Zasilanie i masa.** Najpewniej z dokumentacji Alfy. Bez niej, na samym czujniku,
miernik na test diody, między dwoma wspólnymi stykami:

| Wynik | Co znaczy |
|---|---|
| ok. 0,4–0,8 V tylko w jedną stronę | czerwona sonda jest na **masie**, czarna na zasilaniu |
| nic w obie strony albo coś w obie | nie wiadomo, **nie podłączaj**, czekaj na dokumentację |

Sprawdź tak wszystkie cztery czujniki. Wynik ma być taki sam. Test diody to
wskazówka, nie dowód. Przy pierwszym włączeniu prąd ogranicza R1 = 100 Ω, więc go
nie pomijaj.

Zapisz: zasilanie ______, sygnał ______, masa ______.

## 3. Złóż układ

![Schemat jednego czujnika](design/czujniki_parkowania_schemat.svg)

1. **Najpierw LM2596 bez niczego na wyjściu:** ustaw **8,5 V** miernikiem. Jeśli
   dokumentacja podaje inne napięcie, ustaw tamto, ale **nie więcej niż 12 V**.
2. Złóż układ ze schematu, na razie **bez czujnika**. R1 na początek to **100 Ω**.
3. Nóżki BC547, płaską stroną do siebie: kolektor, baza, emiter. Sprawdź
   w karcie swojej sztuki, bo zdarzają się inne.
4. Masy LM2596 i Nano muszą być połączone.

| Kanał | Strzał (T1) | Nasłuch (T2) |
|---|---|---|
| 1 | D2 | D6 |
| 2 | D3 | D7 |
| 3 | D4 | D8 |
| 4 | D5 | D9 |

D11, A4 i A5 są wolne, więc sonda temperatury i czujnik światła mogą zostać
przylutowane. Po teście wgraj na tamto Nano z powrotem `sensor_hub`.

## 4. Wgraj program i sprawdź układ bez czujnika

1. Arduino IDE → `arduino/parking_sensors/parking_sensors.ino` → płytka Arduino
   Nano → Upload. Bibliotek nie trzeba. Kłopot z wgraniem: tak jak w
   [poradniku modułów](URUCHAMIANIE_MODULOW_2026-12-27.md) §9A.
2. Serial Monitor: **115200**, koniec linii **Newline**. Ma być `READY:PDC,1`.
3. Włącz 8,5 V i wyślij `SCAN:1`.

| Wynik | Co znaczy |
|---|---|
| `SCAN cisza: start=gora bez zmian`, dalej to samo | układ działa |
| `start=masa` | brak 8,5 V, brak 4,7 kΩ albo źle wpięty tranzystor |

4. Połącz linię sygnału z masą (jest za 100 Ω, więc to bezpieczne) i powtórz
   `SCAN:1`. Teraz ma być `SCAN cisza: start=masa`. Rozłącz.

**Nie podłączaj czujnika, dopóki oba sprawdzenia się nie zgadzają.**

## 5. Test czujnika

1. **Pierwsze włączenie, R1 = 100 Ω.** Wyłącz 8,5 V, podłącz czujnik, włącz i od
   razu zmierz napięcie **na R1** (sondy na jego końcach):

   | Na R1 | Co znaczy |
   |---|---|
   | ok. 0,5–3 V | prąd 5–30 mA, tak ma być |
   | powyżej 4 V | **od razu odłącz**: styki źle ustalone albo zwarcie |
   | 0 V | czujnik nie ma zasilania lub masy |

2. Dobrze? Wyłącz zasilanie i zmień R1 na **10 Ω**. Przy 100 Ω czujnik dostaje
   za niskie napięcie do pracy.
3. Ustaw czujnik przodem do ściany, dokładnie **100 cm**, nic po bokach.
   Wyślij `SCAN:1` i skopiuj całość.
4. To samo z **50 cm**.
5. To samo bez przeszkody, na przykład w stronę otwartych drzwi.
6. **Wklej mi wszystkie trzy wyniki.** Dobiorę z nich nastawy.

Możesz też odczytać je sam. `v` to ściągnięcie przewodu do masy, `^` puszczenie,
liczba to mikrosekundy. Szukasz linii, w której jedno `v` przesuwa się razem ze ścianą:

| Ściana | `v` w pobliżu |
|---|---|
| 100 cm | 5800 |
| 50 cm | 2900 |
| brak | nie ma go wcale |

Przykład: `SCAN 1x200: start=masa zmiany[us]: ^900 v5840 ^6150`. Impuls 1 × 200 µs,
czujnik sam dzwoni do 900 µs, echo przy 5840 µs. Nastawy: długość 200, liczba 1,
przerwa 0, okno 1200 (koniec dzwonienia i ok. 300 zapasu).

Sprawdzenie na żywo: wyślij `CFG:200,1,0,1200`, potem `RUN:1`. Przez 3 s lecą linie
`PDC:`: liczba to cm, `-` wolne, `E` brak odpowiedzi, `S` przewód w masie.
Niepodłączone wejścia pokazują `E` albo `S`.

Wszędzie `bez zmian`? Czujnik nie rozumie tych impulsów albo potrzebuje innego
napięcia. Nie podnoś napięcia na próbę, przyślij wynik.

## 6. W aucie

Dopiero gdy §5 pokazuje dobre odległości na wszystkich czterech czujnikach.

1. Dołóż kanały 2–4 (§3). Każdy czujnik ma swój R1 = 10 Ω i kondensator.
2. LM2596 zasil z 12 V po zapłonie, przez bezpiecznik 1 A. Przy silniku na
   obrotach sprawdź, że na wyjściu dalej jest to samo napięcie.
3. Nano podłącz do USB M910q. Masa LM2596 do tej samej masy co BCM.
4. Stała nazwa portu: instrukcja jest w `config/udev/99-bcm-parking.rules`.
5. W `config/local.yaml` (liczby z §5):

   ```yaml
   modules:
     parking: true
   parking:
     port: /dev/ttyBCM_PARKING
     pulse: {width_us: 200, count: 1, gap_us: 0, blank_us: 1200}
     order: [1, 2, 3, 4]
   ```

6. Uruchom BCM ponownie i wrzuć wsteczny, ręczny zaciągnięty.
   Ktoś staje po kolei za każdym czujnikiem. Zapala się zła strona? Zmień `order`:
   to numery wejść Nano od **lewej** do **prawej** strony auta.

Bieg wsteczny BCM bierze z tego samego przewodu co kamerka cofania
([poradnik modułów](URUCHAMIANIE_MODULOW_2026-12-27.md) §10A).

| Na ekranie | Co znaczy |
|---|---|
| `0.8m` i kolor | odległość: żółty do 1 m, pomarańczowy do 0,5 m, czerwony do 0,3 m |
| `wolne` | czujnik działa, w zasięgu 2 m nic nie ma |
| `BŁĄD` | czujnik nie odpowiada albo zwarcie; **nie znaczy, że jest wolne** |
| `--` | odległość nieznana |
| `BRAK CZUJNIKÓW` | Nano odłączone |
| `CZUJNIKI BEZ NASTAW` | brakuje `parking.pulse` |

Mróz i upał zmieniają prędkość dźwięku, więc wskazanie może się różnić o kilka procent.

## 7. Razem z kamerami

- **Kamerka cofania:** na dole obrazu są cztery strefy, od lewej do prawej, każda
  od jednego czujnika. Rosną i czerwienieją, gdy przeszkoda się zbliża. Dźwięk
  przyspiesza razem z nimi. Obraz musi być lustrzany (lewa strona auta po lewej).
  Jeśli nie jest, ustaw `camera: {rear_flip: h}`.
- **Widok 360°:** BCM podaje odległości i stan czterech czujników
  (`parking.distances`, `parking.state`), więc te same strefy da się narysować wokół
  auta z góry. Zrobię to razem z widokiem 360°, gdy będą kamery.
- Zakładam, że wszystkie cztery czujniki są w **tylnym** zderzaku.
