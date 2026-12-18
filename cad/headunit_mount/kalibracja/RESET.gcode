; RESET.gcode - przywraca ustawienia z firmware (Marlin) i zapisuje je w pamieci drukarki.
; Odpowiednik menu: Control -> Restore failsafe, potem Control -> Store settings.
; Wydrukuj z karty jak zwykly plik (Print from TF). Trwa 1 sekunde, nic sie nie rusza.
M502        ; wczytaj wartosci domyslne z firmware (kroki/mm, PID, predkosci, offsety)
M500        ; zapisz je w EEPROM (przetrwaja wylaczenie)
M503        ; wypisz biezace ustawienia (widoczne tylko po USB, nie szkodzi)
M117 Reset OK ; komunikat na wyswietlaczu
