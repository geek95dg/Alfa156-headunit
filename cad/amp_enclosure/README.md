# Obudowa wzmacniacza TDA7850

Obudowa na czerwoną płytkę TDA7850 (65 × 53 mm) z okrągłym radiatorem 90 × 27 mm, do druku z PETG
na Enderze 3 z lustrem 200 × 200. Całość ma **105 × 105 × 135 mm**, z uszami do przykręcenia 105 × 134 mm.

![składanie](out/preview/01_rozstrzelona.png)

Radiator leży żebrami pionowo. Chłodne powietrze wchodzi od dołu między nóżkami, a ciepłe wychodzi
górą. **Obudowa musi stać dachem do góry**, bo inaczej chłodzenie bez wentylatora prawie nie działa.

## Zmierz przed drukiem

Wymiary są odczytane ze zdjęć z linijką (dokładność ok. ±1 mm).

| Co zmierzyć | Parametr | Przyjęte | Kiedy przeliczyć model |
|---|---|---|---|
| Średnica radiatora na żebrach | `hs_r` (promień) | do 90 mm | ponad 90 mm |
| Od środka radiatora do kanału na wkręt w grubym ramieniu (kanał na całą wysokość) | `hs_boss_r` | 41 mm | poza 39,5–42,5 mm |
| Rozstaw otworów płytki | `hole_dx`, `hole_dz` | 59 × 47 mm | różnica ponad 1 mm w poziomie lub 2 mm w pionie |
| Od lica płytki do środka wcięć na bokach układu | `pcb_y` (ze znakiem minus) | 12,8 mm | różnica ponad 1 mm |

**Sprawdź też plecy układu.** Przyłóż do nich linijkę. Jeśli krawędź płytki wystaje poza plecy, płytka
oprze się o radiator, zanim układ go dotknie. Wtedy daj pod układ aluminiową płaską podkładkę
30 × 17 mm, o 1 mm grubszą niż to wystawanie, z pastą po obu stronach.

Przeliczenie: `python obudowa.py --set hs_boss_r=43 && bash gcode.sh`.

## Druk

Gotowe G-code z renderami i listą do odhaczania: [out/gcode_petg/CZYTAJ.md](out/gcode_petg/CZYTAJ.md).

## Co dokupić

| Ile | Co | Do czego |
|---|---|---|
| 4 | M3 × 10 z łbem walcowym + podkładka Ø7 | radiator do podstawy, od spodu |
| 2 | M3 × 10 imbusowa + podkładka sprężysta | układ do radiatora |
| 4 | M3 × 16 | podstawa do nóżek |
| 4 | M3 × 10 | pokrywa |
| 3–4 | M3 × 8 + podkładka poszerzana Ø9 | płyta 12 do mosiężnych dystansów |
| – | wiertło 2,5 mm i gwintownik M3, pasta termoprzewodząca, taśma kaptonowa, opaski zaciskowe | |
| opcja | wentylator 80 × 80 × 25 mm 12 V, 4 × M3 × 30, wyłącznik termiczny KSD9700 45 °C **NO** | chłodzenie przy głośnym graniu |

## Składanie

1. **Radiator (10):** wstaw go do podstawy i obróć tak, żeby cztery grube ramiona stanęły na czterech
   języczkach. Przykręć od spodu czterema M3 × 10.
2. **Dystanse:** zdejmij mosiężne dystanse z płytki i załóż je z drugiej strony, od lutów, z nakrętką od strony
   elementów. Podkładkami 14 (1 i 2 mm) wyrównaj odległość płytki od płyty 12 do **8 mm**.
3. **Płyta 12:** przykręć do niej płytkę lekko, żeby dała się przesuwać. Wsuń nogi płyty w rowki podstawy.
4. **Układ:** ustaw go na środku radiatora, tak żeby leżał płasko. Zaznacz na radiatorze oba wcięcia na bokach
   układu. Wyjmij płytkę, wywierć w zaznaczonych miejscach otwory 2,5 mm na głębokość ok. 12 mm,
   nagwintuj M3 i usuń wióry.
5. Pod dolną krawędzią płytki naklej na żebra taśmę kaptonową, żeby luty nie dotknęły aluminium.
6. Posmaruj plecy układu cienko pastą, włóż płytkę i **najpierw dokręć układ**, na zmianę po trochu.
   Dopiero potem dokręć śruby płytki. Dzięki temu nóżki układu nie są naprężone.
7. **Nóżki 11:** jeśli dajesz wentylator, przykręć go najpierw od spodu podstawy, nadmuchem do góry. Potem
   przykręć nóżki z góry, przez narożniki podstawy.
8. **Kable:** podłącz zaciski, wyprowadź przewody bokami i złap opaską przez dwa otwory pod każdym wycięciem.
9. **Pokrywa 13:** nasuń z góry i przykręć czterema M3 × 10. Wtyki audio wchodzą od góry przez okno.

![bez pokrywy](out/preview/02_bez_pokrywy.png)

## Temperatura

PETG mięknie przy ok. 75–80 °C, więc radiator nie powinien przekraczać **ok. 65 °C**. Bez wentylatora
wystarczy to według szacunku tylko do cichego i średniego grania. Przy pierwszym uruchomieniu graj
godzinę tak głośno jak zwykle i zmierz temperaturę radiatora. Jeśli przekroczy 60 °C, załóż wentylator
z wyłącznikiem termicznym przyklejonym do radiatora.

Metalowe plecy układu są połączone z masą, więc radiator też jest na masie. Nie może dotknąć +12 V.
Na przewodzie +12 V daj bezpiecznik blisko akumulatora.

![przekrój](out/preview/04_przekroj.png)

Testy: `pytest tests/test_cad_amp_enclosure.py`.
