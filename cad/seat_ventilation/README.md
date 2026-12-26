# Nawiew do wentylowanych foteli

Adapter na wentylator 40 × 40 mm i mała, płaska rura z otworami do wpuszczenia w piankę. Druk z PETG
na Enderze 3 z lustrem 200 × 200, bez podpór.

**Jeden komplet = jeden wentylator. Na fotel potrzebne są dwa:** osobny na siedzisko i osobny na oparcie,
sterowane niezależnie. Na oba fotele cztery.

![komplet na fotel](out/preview/08_komplet_na_fotel.png)

| Część | Ile w komplecie | Rozmiar |
|---|---|---|
| 40 kierownica (adapter na wentylator) | 1 | 44 × 44 × 43 mm, z uszami 76 mm |
| 41 kratka z miejscem na gąbkę filtra | 1 | 44 × 44 × 7,4 mm |
| 42 wlot (z rurki na płaską rurę) | 1 | 36 × 30 × 54 mm |
| 43 odcinek rury | 2 | 90 × 36 × 13 mm |
| 44 zamknięty koniec | 1 | 90 × 36 × 13 mm |
| 45 mufa | 3 | 40 × 17 × 22 mm |

Rura pod siedzącym ma 276 mm. Jest **płaska (13 mm), a nie okrągła**, bo okrągła o tym samym przepływie
miałaby ponad 20 mm i wymagałaby głębszego rowka. Mufy pozwalają lekko ugiąć ją do kształtu fotela.

## Zmierz przed drukiem

Żaden z tych wymiarów nie był mierzony.

| Co zmierzyć | Parametr | Przyjęte |
|---|---|---|
| Rozstaw otworów wentylatora | `fan_holes` | 32 mm |
| Średnica wylotu wentylatora | `fan_bore` | 38 mm |
| Grubość wentylatora (tylko długość śrub) | `fan_t` | 28 mm, bywa 56 mm |
| Średnica rurki, zewnętrzna i wewnętrzna | `hose_od`, `hose_id` | 25 i 19 mm |
| Pianka: grubość w osi siedziska i oparcia | `h`, `w` | co najmniej 50 mm |
| Długość perforowanego pola skóry | `tubes`, `tube_len` | co najmniej 280 mm |
| Szczelina między siedziskiem a oparciem | | przejdą dwie rurki 25 mm |

Przeliczenie, np. dla rurki 32/25: `python nawiew.py --set hose_od=32 --set hose_id=25 && bash gcode.sh`.
Krótsza rura to `--set tubes=1` (184 mm); w `gcode.sh` zmień wtedy nazwę `43_rura_x2` na `43_rura_x1`.

## Druk

Gotowe G-code z renderami i listą do odhaczania: [out/gcode_petg/CZYTAJ.md](out/gcode_petg/CZYTAJ.md).

## Co dokupić na jeden komplet

- 4 × M3 z nakrętką: 45 mm przy wentylatorze 28 mm, 75 mm przy 56 mm
- ok. 0,8 m **giętkiej** rurki karbowanej 25/19 i 2 opaski zaciskowe do 4,8 mm
- gąbka filtra, gruba, 40 × 40 × 5 mm
- siatka dystansowa 3D albo pianka otwartokomórkowa: pas 150 × 280 × 8 mm i pasek 36 × 280 × 7 mm
- taśma aluminiowa na mufy, cienka taśma piankowa między wentylator a kierownicę

Rurka od wentylatora do fotela musi być pełna, bez perforacji. Inaczej powietrze ucieknie pod fotelem.

## Składanie

![adapter](out/preview/01_adapter_rozstrzelony.png)

1. Skręć kratkę (41), wentylator i kierownicę (40) czterema śrubami, nakrętki od strony kierownicy. Strzałka na
   wentylatorze ma wskazywać kierownicę. Włóż gąbkę filtra w kratkę.
2. Wsuń rurkę w gniazdo do oporu i ściśnij opaską w rowku. Nacięcia gniazda oklej taśmą.
3. Złóż rurę na mufach: 42, 43, 43, 44. Otwory wszystkich części w tę samą stronę. Styki oklej taśmą.
4. **Zanim cokolwiek wytniesz w fotelu, podłącz wentylator i sprawdź dłonią, czy wieje z każdego otworu.**
5. Zamocuj adapter za uszy do ramy fotela, nie do podłogi, żeby jeździł razem z fotelem. Kratkę ustaw
   2–3 cm od wylotu klimatyzacji pod fotelem i nie zasłaniaj go całego. Sprawdź cały zakres przesuwu.

![rura](out/preview/03_rura_rozstrzelona.png)

## Montaż w fotelu

![przekrój](out/preview/06_fotel_w_poprzek.png)

- Rura leży w osi fotela, w rowku, ok. **15 mm pod matą grzewczą**. Nad nią i na boki idzie siatka 3D, która
  rozprowadza powietrze i sprawia, że plastiku nie czuć.
- Wlot 42 jest grubszy (30 mm), więc ma wypaść w szczelinie za siedzącym, nie pod nim.
- **Nie tnij i nie dziurkuj maty grzewczej.** Jeśli jest z pełnej folii, powietrze przez nią nie przejdzie.
  Potrzebna jest mata z otworami albo z drutem na siatce.
- PETG mięknie przy ok. 75–80 °C, dlatego rura nie może dotykać maty.
- **Poduszka boczna:** w oparciu może być airbag. Przed zdjęciem tapicerki odłącz akumulator i odczekaj co
  najmniej 20 minut. Nie prowadź rurki ani nie wycinaj pianki od strony drzwi i nie rozcinaj szwu nad poduszką.

## Jaki wentylator

Szacunek oporu jednego toru, bez pianki i skóry (rurka 25/19, 0,8 m):

| Przepływ | Opór |
|---|---|
| 1 l/s | ok. 55 Pa (6 mmH₂O) |
| 2 l/s | ok. 220 Pa (22 mmH₂O) |
| 3 l/s | ok. 490 Pa (50 mmH₂O) |

Ponad połowę oporu daje sama rurka, więc prowadź ją jak najkrócej. Celuj w wentylator o ciśnieniu
**co najmniej 50 mmH₂O**; zwykły cichy 40 mm z komputera ma kilka mmH₂O i tu nie wystarczy.
Serwerowe są głośne na pełnych obrotach, dlatego przyda się regulacja.

## Wytrzymałość

Obliczenie, nie próba: 1000 N (kolano) na kole 50 mm wprost na rurę, bez pianki pod spodem, daje do 24 MPa.
PETG wytrzymuje ok. 45–50 MPa, a w fotelu rurę podpiera pianka. W nagrzanym aucie zapas jest mniejszy.

Testy: `pytest tests/test_cad_seat_ventilation.py`.
