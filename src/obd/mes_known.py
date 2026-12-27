"""Parameters already found in this car, so the overlay need not look for them.

From the owner's recording of MES and the EDC15C7 (2026-12-27). Only what one
recording settles is here; speed and battery voltage still wait for a second
reading of their scale. The BCM reads its values from ``obd.pids``.
"""

#: MES name → where it is, in words for the overlay
KNOWN: dict[str, str] = {
    "Licznik przebiegu": "21 03 | 3 bajty x 0.1",
    "Przebieg przy ostatnim programowaniu": "21 0c | 3 bajty x 0.1",
    "Liczba przekroczeń obrotów max silnika": "21 08 | u Ciebie 0",
    "Czasu max obrotów silnika": "21 09 | u Ciebie 0",
    "Max zmierzone obr. silnika": "21 0a | u Ciebie 0",
    "Obroty silnika": "21 30 | 2 bajty x 1",
    "Temperatura powietrza": "21 41 | 2 bajty x 0.1 - 273.1",
    "Sygnał temperatury powietrza": "21 4d | 2 bajty x 5/1023",
    "Temperatura silnika": "21 42 | 2 bajty x 0.1 - 273.1",
    "Tempomat - ZAŁ/WYŁ": "21 45 | bajt 1, bit 5",
    "Tempomat - przyspiesz (+)": "21 45 | bajt 1, bit 2",
    "Tempomat - zwolnij (-)": "21 45 | bajt 1, bit 3",
    "Tempomat - wznów (RES)": "21 45 | bajt 1, bit 4",
}
