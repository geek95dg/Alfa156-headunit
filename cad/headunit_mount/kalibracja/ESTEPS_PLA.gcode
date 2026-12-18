; ESTEPS_PLA.gcode - test podajnika: wypycha 100 mm filamentu PLA przez goraca dysze.
; PRZED: zaznacz markerem filament 120 mm nad wejsciem do podajnika (patrz poradnik).
; Po zakonczeniu zmierz, ile zostalo od znacznika do wejscia (dobrze = 20 mm).
G28         ; bazowanie osi (glowica jedzie do rogu)
G91         ; ruchy wzgledne
G1 Z50 F600 ; podnies glowice 50 mm nad stol - wyplywajacy plastik nie przyklei sie do stolu
G90         ; z powrotem ruchy bezwzgledne
M117 Grzanie 205C...
M104 S205   ; dysza 205 C (PLA)
M109 S205   ; czekaj na temperature
M83         ; ekstruder w trybie wzglednym
M117 Wypycham 100 mm...
G1 E100 F100 ; 100 mm filamentu z predkoscia 100 mm/min (ok. 1 min)
M400        ; poczekaj na koniec ruchu
M104 S0     ; wylacz grzanie dyszy
M117 Zmierz znacznik!
