# Obudowy na płytki Arduino: Pro Micro (32U4) i Nano V3 (328PB)

Dwie obudowy z tego samego modelu, do druku z PETG na Enderze 3 z lustrem 200 × 200, bez podpór.

| | Pro Micro, ATmega32U4 | Nano V3, ATmega328PB |
|---|---|---|
| Wymiary bez uszu | 69 × 41 × 29 mm | 75 × 41 × 29 mm |
| Złapie płytkę o długości | 32,5–38,5 mm | 42,5–46,5 mm |
| Szerokość płytki | 18 mm (gniazdo 18,5 mm) | 18 mm (gniazdo 18,5 mm) |

![32U4](out/preview/32u4_1_rozstrzelona.png)

- **Miejsce na lutowanie:** 12 mm pod płytką, 9 mm z każdego boku i 10,5 mm nad nią. Zmieszczą się przewody
  lutowane z góry lub z dołu, a także płytka z wlutowanymi goldpinami. Na wtyczki nasuwane na goldpiny jest za nisko.
- **Otwór na przewody:** 14 × 9 mm z tyłu, otwarty od góry, więc przewody wkładasz bez przeciągania. Przed nim jest
  mostek na opaskę zaciskową (do 4 mm szerokości).
- **USB:** okno 14 × 10 mm, na wtyk USB-C razem z jego obudową.
- **Uszy:** dwa otwory 4,5 mm w rozstawie 53 mm.

Wymiary nie były mierzone. Długość Pro Micro (ok. 35,6 mm) jest odczytana ze zdjęcia z oferty według rozstawu
pól 2,54 mm, a wymiary Nano są typowe dla tej płytki. Różnice między klonami wyrównuje przesuwny docisk.

## Druk

Gotowe G-code z renderami i listą do odhaczania: [out/gcode_petg/CZYTAJ.md](out/gcode_petg/CZYTAJ.md).

## Składanie (na jedną obudowę)

Potrzebujesz: 1 × M3 × 8 (docisk), 4 × M3 × 10 (pokrywa) i wąskiej opaski zaciskowej. Śruby wkręcasz prosto w plastik.

1. Przylutuj przewody i wgraj program, zanim zamkniesz płytkę w obudowie.
2. Wsuń płytkę gniazdem USB w okno, tak żeby oba przednie rogi weszły pod zaczepy.
3. Dosuń docisk do tylnej krawędzi płytki i przykręć go śrubą M3 × 8. Dokręć lekko, żeby nie wygiąć płytki.
4. Ułóż przewody na mostku, złap je opaską i dopiero wtedy wyprowadź przez otwór. Szarpnięcie nie dojdzie do lutów.
5. Załóż pokrywę języczkiem w otwór na przewody i przykręć czterema M3 × 10.

![przekrój](out/preview/32u4_4_przekroj.png)

Przeliczenie: `python obudowy.py && bash gcode.sh` (wymiary są na liście `BOARDS`).
Testy: `pytest tests/test_cad_arduino_enclosures.py`.
