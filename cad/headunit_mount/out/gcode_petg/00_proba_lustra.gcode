; Próba lustra 200 x 200 x 4 mm na Ender-3. Bez grzania i bez plastiku, ok. 2 min.
; Puść dopiero po podniesieniu krańcówki Z i wypoziomowaniu stołu (DRUK_KROK_PO_KROKU.md, 10.0).
; Patrz na dyszę i klipsy. Gdy coś ma się dotknąć: wyłącz drukarkę wyłącznikiem.
G91
G1 Z20 F600 ; w górę przed bazowaniem
G90
G28 ; bazowanie osi
M117 1. Rog lustra?
G4 S15 ; dysza powinna być nad lewym przednim rogiem lustra (do 3 mm różnicy)
G1 Z20 F600
M117 2. Lewy przod
G1 X4 Y4 F3000
G1 Z10 F600
G4 S8
M117 3. Prawy przod
G1 X196 Y4 F3000
G4 S8
M117 4. Prawy tyl
G1 X196 Y196 F3000
G4 S8
M117 5. Lewy tyl
G1 X4 Y196 F3000
G4 S8
; najbliższe klipsom miejsca, w których pracuje dysza (wkładka 01 i rama 03B); dojazd na wysokości 20 mm
G1 Z20 F600
M117 6. Klipsy: 03B tyl
G1 X8 Y165 F3000
G1 Z2 F120 ; powoli w dół
G4 S10
G1 Z20 F600
M117 7. Klipsy: wkladka
G1 X33 Y120 F3000
G1 Z2 F120
G4 S10
G1 Z20 F600
M117 8. Klipsy: 03B przod
G1 X8 Y75 F3000
G1 Z2 F120
G4 S10
G1 Z30 F600
M84 X Y E
M117 Proba OK
