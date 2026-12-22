# Wydruki PETG, dekor górny 07: lista do odhaczania

Wariant BEZ kieszeni 1DIN: dekor górny 07 (zamiast 3 zegarów i ramki DIN), PETG na Ender-3.
Ustawienia jak rama 03A/03B: 240/80 °C, 0,2 mm, 4 obrysy / 20 %, podpory od stołu, brim 8 mm.

> **Te pliki NIE są ustawione pod lustro 200 × 200.** Przed drukiem na lustrze przegeneruj je:
> `DEKOR=1 bash slicer/gcode.sh`.

> **UWAGA:** obrys dekoru jest oszacowany ze zdjęć (`params.py`, pola `dek_*` z „ZMIERZ”).
> Zanim wydrukujesz z PETG, zmierz dekor w aucie i przegeneruj:
> `python dekor_build.py --set dek_w_top=... --set dek_top_z=...`

Jak odhaczać: na GitHubie otwórz ten plik, kliknij ołówek (Edit), zmień `[ ]` na `[x]` i zapisz
(Commit changes). Obrazek o tej samej nazwie co G-code pokazuje część tak, jak leży na stole
drukarki: z lewej widok od przodu, z prawej z góry (dół obrazka = przód drukarki).

- [ ] **07A_dekor_lewy** · 6 h 35 min · 91 g · TYŁEM w dół, lico i gniazda szyn do góry<br>
  <img src="07A_dekor_lewy.png" width="600" alt="07A_dekor_lewy">

- [ ] **07B_dekor_prawy** · 6 h 20 min · 88 g · TYŁEM w dół, lico i gniazda szyn do góry<br>
  <img src="07B_dekor_prawy.png" width="600" alt="07B_dekor_prawy">

Do tego obudowa ekranu z [out/gcode_petg/](../gcode_petg/CZYTAJ.md) BEZ wkładki 01A–01E i łapaczy 02:
03A, 03B, 03C, 04 (x4), 05A, 05B, 05C, 06, czyli ok. 450 g i ok. 35 h.
Razem wariant bez kieszeni: ok. 630 g PETG, ok. 48 h (najdłuższy wydruk ~7 h 15 min).

Połówki skleja się epoksydem (nakładki od tyłu przy 07A).
