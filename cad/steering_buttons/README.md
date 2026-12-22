# Trzymacze przycisków do drewnianej kierownicy

Plastikowe uchwyty na przyciski radia (WYCISZ, +, − oraz SRC, ⏫, ⏬) z nowszej kierownicy,
montowane na ramionach drewnianej kierownicy Alfy 156 pod skórą wykańczającą.

![składanie](out/preview/01_rozstrzelona.png)

| Nr | Część | Pliki w `out/` |
|---|---|---|
| 08L / 08P | Podstawa: miska na folię i gumkę, przyklejana do ramienia | `08L_podstawa_lewa`, `08P_podstawa_prawa` |
| 09L / 09P | Nakładka z oknami, na nią idzie skóra | `09L_nakladka_lewa`, `09P_nakladka_prawa` |

Do tego 6 wkrętów **M2x5 do plastiku z łbem stożkowym** (po 3 na stronę).

## Najpierw pomiary

Obrys gumki i okien jest odrysowany ze zdjęcia, ale **skala i wysokości są oszacowane**
(skala z przyjętej średnicy kierownicy 380 mm, niepewność około 10 %). Bez pomiaru nie drukuj z PETG.

| Co zmierzyć suwmiarką | Parametr | Przyjęte |
|---|---|---|
| Największa długość gumki (bok od strony piasty) | `pad_len` | 44,6 mm |
| Grubość samego kołnierza gumki | `pad_base_t` | 1,5 mm |
| Grubość folii z blaszkami / podkładką | `foil_t` | 0,8 mm |
| Wysokość przycisku ponad kołnierz | `button_h` | 5,0 mm |
| Wysokość pustego, wypukłego pola na gumce | `pad_blank_h` | 1,0 mm |
| Grubość skóry wykańczającej | `leather_t` | 1,0 mm |

Zanim włączysz drukarkę 3D, wydrukuj na papierze `out/SZABLON_1do1_A4.pdf` (100 %, bez dopasowania
do strony). Połóż na nim gumkę, a wycięty obrys przyłóż do ramienia.

Potem przelicz model na swoje wymiary:

```bash
pip install -r ../headunit_mount/requirements.txt
python trzymacz.py --set pad_len=44.2 --set button_h=5.3
```

## Druk

- Obie części leżą płasko, **bez podpór**. Pliki STL są już ustawione.
- Przymiarka z PLA: `out/gcode_pla_probka/LEWA_08L_09L.gcode` (podstawa i nakładka lewa naraz).
- Ostatecznie PETG, bo PLA mięknie w nagrzanym aucie: warstwa 0,2 mm, wypełnienie 100 %.

## Montaż

1. **Poduszka powietrzna:** wyłącz zapłon, odłącz akumulator i odczekaj co najmniej 20 minut przed jej
   zdjęciem. Trzymacz, skóra i klej nie mogą wchodzić pod poduszkę ani na linię jej otwierania. Jeśli
   nie masz doświadczenia z poduszkami, zleć ten krok warsztatowi.
2. Zdejmij skórę z ramienia. Sam trzymacz ma około 7 mm wysokości, a skóra oddaje tylko około 1 mm.
   Resztę można zagłębić w piance pod skórą. **Nie nacinaj metalowego szkieletu.** Jeśli pianki jest za mało,
   trzymacz będzie wystawał, a przejście wyrównasz elastyczną szpachlą.
3. Przymierz podstawę na sucho i przeprowadź przewód przez wycięcie w ściance od strony piasty.
4. Zmatowij spód podstawy (papier 120), odtłuść i przyklej do ramienia klejem konstrukcyjnym.
5. Włóż folię, potem gumkę. Sprawdź kliknięcie każdego przycisku i dopiero wtedy dokręć nakładkę, lekko.
6. Sprawdź przyciski elektrycznie **przed** naklejeniem skóry.
7. Naklej skórę, natnij okna od środka i zawiń brzegi. Okna mają 0,7 mm luzu na stronę, więc skóra
   zawinięta do środka się nie zmieści: przytnij ją równo z krawędzią okna.

## Sprawdź przed klejeniem

Czy w drewnianej kierownicy jest wolne połączenie elektryczne z kolumną dla przycisków (taśma zwijana
z dodatkowymi żyłami). Na zdjęciu widać tylko przewody w piaście, więc tego nie da się potwierdzić.
**Nie podłączaj przycisków do przewodów poduszki.**

Testy: `pytest tests/test_cad_steering_buttons.py`.
