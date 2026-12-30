# Obudowy na płytki Arduino: Pro Micro (32U4) i Nano V3 (328PB)

Do druku z PETG na Enderze 3 z lustrem 200 × 200, bez podpór.

| | Pro Micro, ATmega32U4 | Nano V3, ATmega328PB |
|---|---|---|
| Wymiary z zewnątrz | 69 × 41 × 29 mm (bez uszu) | **50 × 21 × 20 mm** |
| Złapie płytkę o długości | 32,5–38,5 mm | 42,5–45 mm |
| Mocowanie płytki | docisk, śruby M3, opaska | klej na gorąco |

Wymiary płytek nie były mierzone. Długość Pro Micro (ok. 35,6 mm) jest odczytana ze zdjęcia z oferty według rozstawu
pól 2,54 mm, a wymiary Nano są typowe dla tej płytki.

Gotowe G-code z renderami i listą do odhaczania: [out/gcode_petg/CZYTAJ.md](out/gcode_petg/CZYTAJ.md).

## Nano: mała obudowa zalewana klejem

![328PB](out/preview/328pb_1_rozstrzelona.png)

Góra i dół są w jednym pliku. Podział przechodzi przez środek gniazda USB i otworu na przewody (10 × 8 mm), więc płytkę
z przylutowanymi czujnikami wkładasz z góry, bez przewlekania kabli. Szerokość to 21 mm, a nie 20, bo sama płytka
ma 18 mm: zostaje 0,3 mm luzu na stronę i ścianka 1,2 mm.

Pod płytką jest 7 mm, nad nią 9 mm. **Wlutowane goldpiny skróć do 6 mm od płytki**, bo inaczej oprą się o dno.

1. Wgraj docelowy program i sprawdź oba czujniki. Po zalaniu naprawa lutów będzie trudna.
2. Przymierz na sucho: płytka leży na czterech podpórkach, USB w oknie, a góra domyka się bez szpary.
3. Zaklej z przodu szparę wokół gniazda USB taśmą kaptonową, żeby klej nie wpłynął do środka gniazda.
4. Wyjmij płytkę, daj trochę kleju na dno, włóż ją z powrotem i zalej luty oraz przewody przy otworze.
   Lej cienkimi porcjami i na niskiej temperaturze pistoletu: PETG mięknie przy ok. 80 °C, a ścianki mają 1,2 mm.
5. Zanim klej stężeje, załóż górę. Cztery słupki w rogach same ją ustawią. Trzymaj, aż wystygnie.

Czujniki światła i temperatury zostają na zewnątrz, na przewodach.

![przekrój](out/preview/328pb_3_przekroj.png)

## Pro Micro: obudowa na śruby

![32U4](out/preview/32u4_1_rozstrzelona.png)

- **Miejsce na lutowanie:** 12 mm pod płytką, 9 mm z każdego boku i 10,5 mm nad nią. Zmieszczą się przewody
  lutowane z góry lub z dołu, a także płytka z wlutowanymi goldpinami. Na wtyczki nasuwane na goldpiny jest za nisko.
- **Otwór na przewody:** 14 × 9 mm z tyłu, otwarty od góry, więc przewody wkładasz bez przeciągania. Przed nim jest
  mostek na opaskę zaciskową (do 4 mm szerokości).
- **USB:** okno 14 × 10 mm, na wtyk USB-C razem z jego obudową.
- **Uszy:** dwa otwory 4,5 mm w rozstawie 53 mm.

### Składanie

Potrzebujesz: 1 × M3 × 8 (docisk), 4 × M3 × 10 (pokrywa) i wąskiej opaski zaciskowej. Śruby wkręcasz prosto w plastik.

1. Przylutuj przewody i wgraj program, zanim zamkniesz płytkę w obudowie.
2. Wsuń płytkę gniazdem USB w okno, tak żeby oba przednie rogi weszły pod zaczepy.
3. Dosuń docisk do tylnej krawędzi płytki i przykręć go śrubą M3 × 8. Dokręć lekko, żeby nie wygiąć płytki.
4. Ułóż przewody na mostku, złap je opaską i dopiero wtedy wyprowadź przez otwór. Szarpnięcie nie dojdzie do lutów.
5. Załóż pokrywę języczkiem w otwór na przewody i przykręć czterema M3 × 10.

![przekrój](out/preview/32u4_4_przekroj.png)

Przeliczenie: `python obudowy.py && python nano.py && bash gcode.sh` (wymiary są w klasach `Params`).
Testy: `pytest tests/test_cad_arduino_enclosures.py tests/test_cad_nano_enclosure.py`.
