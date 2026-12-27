"""Parameters already found in this car, so the overlay need not look for them.

From the owner's recordings of MES and the EDC15C7 (2026-12-27), the last two
made while driving with the cruise control on. "bajt 1" counts from 0. The BCM
reads its values from ``obd.pids``.
"""

#: MES name → where it is, in words for the overlay
KNOWN: dict[str, str] = {
    "Napięcie akumulatora": "21 43 | 2 bajty x 0.0235",
    "Prędkość pojazdu": "21 44 | 2 bajty x 0.01",
    "Obroty silnika": "21 30 | 2 bajty x 1",
    "Licznik przebiegu": "21 03 | 3 bajty x 0.1",
    "Przebieg przy ostatnim programowaniu": "21 0c | 3 bajty x 0.1",
    "Liczba przekroczeń obrotów max silnika": "21 08 | u Ciebie 0",
    "Czasu max obrotów silnika": "21 09 | u Ciebie 0",
    "Max zmierzone obr. silnika": "21 0a | u Ciebie 0",
    "Dawka paliwa": "21 36 | 2 bajty x 0.01",
    "Całkowita ilość paliwa": "21 61 | 2 bajty x 0.01",
    "Czas wtrysku pilotującego": "21 35 | 2 bajty / 1024",
    "Czas wtrysku głównego": "21 34 | 2 bajty / 1024",
    "Początek wtrysku pilotującego": "21 33 | 2 bajty x 3/128, ze znakiem",
    "Początek wtrysku głównego": "21 32 | 2 bajty x 3/128, ze znakiem",
    "Masa powietrza zasysanego": "21 3b | 2 bajty x 0.1",
    "Oczekiwana masa powietrza": "21 3a | 2 bajty x 0.1",
    "Sygnał przepływu powietrza": "21 4e | 2 bajty x 5/1023",
    "Temperatura powietrza": "21 41 | 2 bajty x 0.1 - 273.1",
    "Sygnał temperatury powietrza": "21 4d | 2 bajty x 5/1023",
    "Ciśnienie doładowania": "21 3e | 2 bajty x 1, bezwzględne",
    "Oczekiwane ciśnienie doładowania": "21 3d | 2 bajty x 1, bezwzględne",
    "Sterowanie doładowania/elektrozawór": "21 3f | 2 bajty x 0.01",
    "Temperatura paliwa": "21 5f | 2 bajty x 0.1 - 273.1",
    "Zmierzone ciśnienie paliwa": "21 38 | 2 bajty x 0.1",
    "Sygnał czujnika ciśnienia paliwa": "21 48 | 2 bajty x 5/1023",
    "Oczekiwane ciśnienie paliwa": "21 37 | 2 bajty x 0.1",
    "Otwarcie regulatora ciśnienia": "21 39 | 2 bajty x 0.01",
    "Temperatura silnika": "21 42 | 2 bajty x 0.1 - 273.1",
    "Sygnał temperatury silnika": "21 4c | 2 bajty x 5/1023",
    "Ciśnienie atmosferyczne": "21 40 | 2 bajty x 1",
    "Sygnał ciśnienia atmosferycznego": "21 47 | 2 bajty x 5/1023",
    "Pozycja pedału przyspieszenia": "21 31 | 2 bajty x 0.01",
    "Sygnał pozycji pedału przyspieszenia (ścieżka 1)": "21 49 | 2 bajty x 5/1023",
    "Sygnał pozycji pedału przyspieszenia (ścieżka 2)": "21 4a | 2 bajty x 5/1023",
    "Napięcie kondensatora 1": "21 4f | 2 bajty x 0.09975",
    "Tempomat - ZAŁ/WYŁ": "21 45 | bajt 1, bit 5",
    "Tempomat - przyspiesz (+)": "21 45 | bajt 1, bit 2",
    "Tempomat - zwolnij (-)": "21 45 | bajt 1, bit 3",
    "Tempomat - wznów (RES)": "21 45 | bajt 1, bit 4",
    "Tempomat": "21 46 | bajt 1, bit 1 = trzyma prędkość",
    "Kontrolka tempomatu": "21 59 | 10000 = świeci, 0 = nie",
    "Powód odłączenia tempomatu": "21 5b | 0 aktywny, 2 hamulec, 3 sprzęgło, 6 prędkość, 9 bieg",
    "Ustawiona prędkość tempomatu": "21 5c | 2 bajty x 0.01",
    "Dawka paliwa dla tempomatu": "21 5d | 2 bajty x 0.01",
}
