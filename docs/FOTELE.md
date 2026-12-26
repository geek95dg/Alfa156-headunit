# Fotele: grzanie i wentylacja (moduł `seat_climate`)

Sterowanie z ekranu: pasek z lewej to lewy fotel, z prawej prawy. Dotknięcie
paska otwiera dymek z trzema stopniami grzania (wspólne dla oparcia i
siedziska) i trzema stopniami chłodzenia (oparcie i siedzisko **razem** albo
**osobno**). Grzanie i chłodzenie jednego fotela wykluczają się: nawiew
chłodziłby czujnik, a nie całą matę.

> **Stan:** kod jest sprawdzony testami i symulacją, nie na sprzęcie.
> Moduł jest wyłączony, dopóki go nie włączysz.

## Podgląd bez sprzętu

1. W `config/local.yaml` dopisz na końcu: `seat_climate: {simulation: true}`.
2. Włącz moduł w Ustawienia → Moduły → Fotele.

Nie dopisuj drugiego bloku `modules:`, jeśli plik już go ma: starsze wersje BCM
brały tylko ostatni i gubiły pozostałe przełączniki.

Restart BCM; na paskach widać „SYMULACJA”. Po podłączeniu sterownika usuń
`simulation` i wpisz `port`.

## Gdzie są paski

| Ekran | Paski |
|---|---|
| 10,1" 1520×720 | stałe, po 120 px; między nimi zostaje 1280×720, czyli obraz Android Auto 1:1 |
| 7" 1024×600 | wysuwają się z dolnym paskiem (przeciągnięcie od dołu), nie zabierają miejsca |

`display.seat_bars: auto | fixed | slide` wymusza jeden z wariantów. Android
Auto dopasuje rozmiar po swoim restarcie. Dymek znika po 12 s bez dotyku.

## Części

| Ile | Co | Uwagi |
|---|---|---|
| 1 | Arduino Nano (ATmega328P, 16 MHz, 5 V) | osobna płytka, wszystkie piny zajęte |
| 4 | wentylator 12 V **4-przewodowy** (PWM + tacho) | po dwa na fotel: oparcie, siedzisko |
| 2 | klucz mocy **po stronie plusa**, sterowany 5 V | po jednym na matę; prąd dobierz po pomiarze maty |
| 1 | przekaźnik samochodowy 12 V + moduł sterujący (aktywny stanem niskim) | nadrzędny, odcina obie maty |
| 4 | klucz po stronie plusa dla wentylatora (P-MOSFET + NPN albo gotowy moduł) | sterowany stanem wysokim |
| 4 | 2N7002 | sygnał PWM wentylatorów |
| 2 | NTC 10 kΩ, B 3950, na przewodzie | po jednym **na macie** każdego fotela |
| 2 | 10 kΩ (1 %) | dzielniki NTC |
| 6 | 10 kΩ | ściągnięcie do masy: D6, D7, D8, D11, D12, D13 |
| 1+1+1 | 100 kΩ, 27 kΩ, 100 nF | pomiar +12 V |
| 3 | bezpieczniki | mata L, mata P, wentylatory |

Maty **nie steruj zwykłym przekaźnikiem zamiast klucza**: moc reguluje się
przez włączanie co 2 s, więc styki szybko by się zużyły.

## Podłączenie

```
+12 V po zapłonie ── bezp. ── przekaźnik nadrzędny (D4) ─┬─ klucz L (D6) ── mata L ── masa
                                    │                    └─ klucz P (D7) ── mata P ── masa
                                    └─ 100k ─┬─ A2
                                             ├─ 27k ── GND
                                             └─ 100 nF ── GND
```

Dzielnik A2 wepnij **przed** stykami przekaźnika (za bezpiecznikiem), bo
napięcie musi być widoczne, zanim przekaźnik się zamknie. Zasilanie bierz
z obwodu, który gaśnie razem z zapłonem: to ostatnie zabezpieczenie, niezależne
od elektroniki. Fabryczny włącznik można pominąć, ale nie zostawiaj maty
podłączonej równolegle do starego obwodu.

| Wentylator | PWM (przez 2N7002) | zasilanie | tacho |
|---|---|---|---|
| lewy, oparcie | D9 | D8 | A3 |
| lewy, siedzisko | D10 | D11 | A4 |
| prawy, oparcie | D3 | D12 | A5 |
| prawy, siedzisko | D5 | D13 | D2 |

* **PWM:** pin Nano → bramka 2N7002, dren → przewód PWM wentylatora, źródło →
  masa. Wentylator ma własne podciągnięcie, więc nic więcej nie trzeba.
* **Tacho:** wprost do pinu. Fotel z nieużywaną strefą pokaże „Stoi
  wentylator…” dopiero, gdy tę strefę włączysz.
* **NTC:** 5 V — 10 kΩ — pin (A0 lewy, A1 prawy) — NTC — GND.
* Masa Nano, wentylatorów i kluczy musi być wspólna.
* Kolory przewodów wentylatorów serwerowych bywają inne niż w komputerowych:
  sprawdź kartę katalogową swojego modelu.

**Czujnik** przyklej do maty w jej najcieplejszym miejscu, pod tapicerką, i zabezpiecz przed przesunięciem. Bez sprawnego czujnika
fotel się nie włączy.

Czujnik jest jeden na fotel, a maty oparcia i siedziska grzeją razem, więc
oparcia nikt nie pilnuje osobno. Przy pierwszym grzaniu zmierz obie części:
jeśli oparcie robi się cieplejsze niż siedzisko, przenieś czujnik tam.

## Zabezpieczenia

Działają w Nano, także gdy BCM się zawiesi albo wypadnie kabel USB.

| Co | Kiedy odcina grzanie |
|---|---|
| temperatura | stopnie trzymają 32 / 36 / 40 °C na macie; od 45 °C odcięcie obu mat przekaźnikiem |
| czujnik | przerwa, zwarcie albo 5 min pełnej mocy bez wzrostu temperatury |
| zwarty klucz | fotel grzeje się bez polecenia → przekaźnik otwarty do odłączenia zasilania |
| łączność | 5 s bez poleceń z BCM |
| czas | 30 min od ostatniego dotknięcia (BCM), 60 min bez przerwy (Nano) |
| akumulator | poniżej 11,8 V przez 5 s, wraca od 12,6 V |

BCM po starcie, uśpieniu i zaniku łączności zawsze zaczyna od wyłączonych
foteli. Sterować można tylko z ekranu auta, nie z telefonu.

## Pierwsze uruchomienie

1. **Pomiary.** Rezystancja każdej maty (prąd = 12 / R) i czy ma własny
   termostat. Do tego dobierz klucz, przewód i bezpiecznik.
2. Zmierz napięcie między 5V a GND Nano zasilanego z USB i wgraj program:
   `make -C arduino seat_controller-upload PORT=/dev/ttyUSB0 SEAT_VCC_MV=4650`
3. Nazwa portu: instrukcja w `config/udev/99-bcm-seats.rules`.
4. W `config/local.yaml`: `seat_climate: {port: /dev/ttyBCM_SEATS}`, potem włącz
   moduł w Ustawienia → Moduły i zrestartuj BCM.
5. Najpierw **bez mat** (wyjęte bezpieczniki): sprawdź temperatury na paskach,
   każdy wentylator osobno i to, że odłączenie NTC daje „Awaria czujnika”.
6. Potem jedna mata, na siedząco obok fotela, z miernikiem w obwodzie.
   Odłącz USB: grzanie ma zgasnąć w 5 s.

Obroty na stopniach 1–3 ustawia `seat_climate.vent_percent` (domyślnie 40 / 70 /
100 %). Wentylatory 1U są głośne, więc stopień 1 warto dobrać na słuch.
