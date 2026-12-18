; PID_DYSZA_PLA.gcode - automatyczne strojenie regulatora temperatury dyszy dla 205 C.
; Trwa ok. 5-10 min, dysza kilka razy grzeje sie i stygnie. Badz przy drukarce.
; Wynik jest od razu uzywany (U1) i zapisywany w EEPROM (M500).
G28         ; bazowanie osi (glowica jedzie do rogu)
G91         ; ruchy wzgledne
G1 Z50 F600 ; podnies glowice 50 mm nad stol - wyplywajacy plastik nie przyklei sie do stolu
G90         ; z powrotem ruchy bezwzgledne
M117 Strojenie PID...
M106 S255          ; wentylator czesci wlaczony, jak przy druku PLA
M303 E0 S205 C8 U1 ; 8 cykli wokol 205 C, wynik zastosuj
M107               ; wentylator wylaczony
M500               ; zapisz w EEPROM
M117 PID zapisany
