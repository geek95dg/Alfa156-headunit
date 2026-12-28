# Obudowa płytki TDA7850 i maskownica wentylatora

Radiator z oryginalnym wentylatorem Cooler Master **FA09025L12LPB** zostaje odkryty. Obudowa zakrywa
samą płytkę i jest przykręcona do radiatora od strony układu. Na wentylator zatrzaskuje się kratka.
Zastępuje to poprzednią, większą obudowę 10–14.

![składanie](out/preview/01_rozstrzelona.png)

| Nr | Część | Wymiary |
|---|---|---|
| 15 | Rama na radiator, z dwoma uszami Ø5,3 do montażu w aucie (rozstaw 106 mm) | 89 × 125 × 14 mm |
| 16 | Pionowa płyta trzymająca płytkę wzmacniacza | 83 × 55 × 4 mm |
| 17 | Pokrywa | 89 × 73 × 58 mm |
| 18 | Maskownica wentylatora | Ø97 × 12 mm |

Całość z radiatorem, wentylatorem i maskownicą ma ok. 120 mm wysokości.

## Zmierz przed drukiem

Wymiary są odczytane ze zdjęć (ok. ±1 mm).

| Co zmierzyć | Parametr | Przyjęte | Kiedy przeliczyć model |
|---|---|---|---|
| **Średnica obrzeża wentylatora** od strony napisu AMD | `fan_rim_d` | 93 mm | poza 92,6–93,4 mm |
| **Szerokość obrzeża**, od czoła do uskoku 1 mm | `fan_rim_h` | 4,3 mm | poza 4,0–4,6 mm |
| Od środka radiatora do kanału na wkręt w grubym ramieniu | `hs_boss_r` | 41 mm | poza 39,5–42,5 mm |
| Długość mosiężnego dystansu płytki | `standoff` | 6 mm | różnica ponad 1 mm |
| Rozstaw górnych otworów płytki | `hole_dx` | 59 mm | różnica ponad 1 mm |

**Sprawdź też plecy układu.** Przyłóż do nich linijkę. Jeśli krawędź płytki wystaje poza plecy, płytka
oprze się o radiator, zanim układ go dotknie. Wtedy daj pod układ aluminiową płaską podkładkę
30 × 17 mm, o 1 mm grubszą niż to wystawanie, z pastą po obu stronach.

Przeliczenie: `python obudowa.py --set fan_rim_d=92.2 --set fan_rim_h=4 && bash gcode.sh`.

## Co dokupić

| Ile | Co | Do czego |
|---|---|---|
| 4 | M3 × 10 z łbem walcowym | rama do radiatora |
| 2 | M3 × 10 imbusowa + podkładka sprężysta | układ do radiatora |
| 2 | M3 × 8 + podkładka poszerzana Ø9 | płyta 16 do górnych mosiężnych dystansów |
| 4 | M3 × 10 | pokrywa |
| – | wiertło 2,5 mm i gwintownik M3, pasta termoprzewodząca, taśma kaptonowa, opaski zaciskowe | |

## Składanie

1. **Wentylator:** przykręć go do radiatora tak jak fabrycznie, napisem AMD na zewnątrz. Dmucha wtedy w żebra.
   Sprawdź, czy uszy, którymi go przykręcasz, są całe.
2. **Rama 15:** połóż ją na radiatorze od strony układu. Obróć radiator tak, żeby kanały w czterech grubych
   ramionach wypadły pod podłużnymi otworami, i przykręć czterema M3 × 10.
3. **Dystanse:** przełóż mosiężne dystanse na stronę lutów, nakrętką od strony elementów. W górnych rogach
   potrzebne są dwa, w dolnych dystanse tylko opierają się o płytę 16.
4. **Płyta 16:** przykręć do niej płytkę dwiema górnymi śrubami, lekko, i wsuń całość w rowki ramy.
5. **Układ:** ustaw go na środku radiatora, żeby leżał płasko, i zaznacz oba wcięcia na jego bokach. Wyjmij
   płytkę, wywierć w tych miejscach otwory 2,5 mm na ok. 12 mm, nagwintuj M3 i usuń wióry.
6. Pod dolną krawędzią płytki naklej na żebra taśmę kaptonową, żeby luty nie dotknęły aluminium.
7. Posmaruj plecy układu cienko pastą, włóż płytkę i **najpierw dokręć układ**, na zmianę po trochu.
   Dopiero potem dokręć górne śruby płytki.
8. **Kable:** podłącz zaciski, wyprowadź przewody bokami i złap opaską przez otwory w ramie.
9. **Pokrywa 17:** nasuń z góry i przykręć czterema M3 × 10. Wtyki audio wchodzą od góry przez okno.
10. **Maskownica 18:** nałóż ją na obrzeże i dociskaj po kolei każdy z 6 palców, aż zaskoczy za uskok.
    Jeśli trzyma za słabo, zabezpiecz ją dwiema kropkami kleju.

W aucie zostaw **co najmniej 20 mm** wolnego miejsca przed maskownicą.

![zatrzask](out/preview/05_zatrzask.png)

## Zasilanie wentylatora

Wentylator jest na 12 V i pobiera ok. 0,15 A (dane ze sklepu, sprawdź na naklejce).

| Pin | Zwykły kolor (Cooler Master) | Funkcja |
|---|---|---|
| 1 | czarny | masa |
| 2 | żółty | +12 V |
| 3 | zielony | odczyt obrotów, można zostawić wolny |
| 4 | niebieski | sterowanie PWM |

Pin 1 jest z brzegu, po stronie dwóch prowadnic wtyczki. Kolejność pinów jest pewniejsza niż kolory.

- **Bez podłączonego pinu 4 wentylator kręci się na 100 %.** To bezpieczne, ale głośniejsze.
- **Regulacja:** zasilanie zostaje stałe, a na pin 4 podaje się PWM 25 kHz o poziomie do 5 V. Nie steruj
  obrotami, przerywając +12 V.
- **Zalecane:** moduł regulatora wentylatorów 4-pin na 12 V z czujnikiem NTC. Czujnik przyklej do radiatora blisko
  układu. Nastawy na początek: ok. 30 % do 40 °C i 100 % od 60 °C. Po awarii czujnika wentylator powinien
  chodzić na 100 %.
- **+12 V weź z tego samego włączanego obwodu co wzmacniacz**, przez bezpiecznik 1 A. Wentylator stoi wtedy,
  gdy wzmacniacz jest wyłączony, i nie rozładowuje akumulatora.
- Przy pracującym silniku w aucie jest ok. 14,4 V, a wentylator jest na 12 V. Dwie diody 1N4007
  szeregowo w plusie wentylatora obniżą to o ok. 1,5 V.

## Temperatura

PETG mięknie przy ok. 75–80 °C, więc radiator nie powinien przekraczać **ok. 65 °C**. Zmierz go po
godzinie głośnego grania. Metalowe plecy układu są połączone z masą, więc radiator też jest na masie i nie może
dotknąć +12 V.

Druk: [out/gcode_petg/CZYTAJ.md](out/gcode_petg/CZYTAJ.md). Testy: `pytest tests/test_cad_amp_enclosure.py`.
