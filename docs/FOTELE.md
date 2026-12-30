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
| 4 | wentylator Nidec UltraFlo V40S12BS4A5-57T09 (12 V, PWM + tacho) | po dwa na fotel: oparcie, siedzisko; dane [niżej](#wentylatory-nidec) |
| 1 | przetwornica step-down na 12 V, **co najmniej 5 A ciągłe**, wejście do 30 V lub więcej | wspólna dla czterech wentylatorów |
| 2 | klucz mocy **po stronie plusa**, sterowany 5 V | po jednym na matę; prąd dobierz po pomiarze maty |
| 1 | przekaźnik samochodowy 12 V + moduł sterujący (aktywny stanem niskim) | nadrzędny, odcina obie maty |
| 4 | klucz po stronie plusa dla wentylatora (P-MOSFET + NPN albo gotowy moduł) | sterowany stanem wysokim; co najmniej 3 A ciągłe każdy |
| 4 | 2N7002 | sygnał PWM wentylatorów |
| 2 | NTC 10 kΩ, B 3950, na przewodzie | po jednym **na macie** każdego fotela |
| 2 | 10 kΩ (1 %) | dzielniki NTC |
| 6 | 10 kΩ | ściągnięcie do masy: D6, D7, D8, D11, D12, D13 |
| 1+1+1 | 100 kΩ, 27 kΩ, 100 nF | pomiar +12 V |
| 3 | bezpieczniki | mata L, mata P (po pomiarze mat), wentylatory: 5 A przed przetwornicą |

Maty **nie steruj zwykłym przekaźnikiem zamiast klucza**: moc reguluje się
przez włączanie co 2 s, więc styki szybko by się zużyły.

## Podłączenie

```
+12 V po zapłonie ── bezp. ── przekaźnik nadrzędny (D4) ─┬─ klucz L (D6) ── mata L ── masa
                                    │                    └─ klucz P (D7) ── mata P ── masa
                                    └─ 100k ─┬─ A2
                                             ├─ 27k ── GND
                                             └─ 100 nF ── GND

+12 V po zapłonie ── bezp. 5 A ── przetwornica 12 V ─┬─ klucz D8  ── lewy, oparcie
                                                     ├─ klucz D11 ── lewy, siedzisko
                                                     ├─ klucz D12 ── prawy, oparcie
                                                     └─ klucz D13 ── prawy, siedzisko
```

Wentylatorów **nie podłączaj wprost do instalacji auta**: są na 7,0–13,8 V,
a przy pracującym silniku bywa ok. 14,4 V. Przetwornica zasila tylko
wentylatory. Maty i dzielnik A2 zostają na napięciu auta, bo A2 ma mierzyć
akumulator.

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

### Wentylatory Nidec

Dokładnego oznaczenia V40S12BS4A5-57T09 nie ma w katalogu. Dane są
z bliźniaczego [W40S12BS4A5-5x](https://opis.cz/nidec/pdf/ultraflo.pdf)
i z [opisu wersji „-57”](https://opis.cz/ventilatory/fanpdfs/c2008_0203.pdf),
więc porównaj je z naklejką na swoim wentylatorze.

| Cecha | Wartość |
|---|---|
| zasilanie | 12 V, dopuszczalne 7,0–13,8 V |
| prąd | 0,73 A na sztukę, cztery razem ok. 2,9 A; prądu rozruchowego katalog nie podaje |
| PWM | 25 kHz mieści się w zakresie, wejście ma własne podciągnięcie, więc 2N7002 pasuje |
| tacho | otwarty kolektor, 2 impulsy na obrót, tak liczy je program |

| Przewód (standard Nidec) | Dokąd |
|---|---|
| czerwony | wyjście klucza (+12 V z przetwornicy) |
| czarny | wspólna masa |
| żółty | tacho, pin z tabeli wyżej |
| niebieski | PWM, dren 2N7002 |

* **Kolory sprawdź przed podłączeniem.** Dopisek „FTS” to prawdopodobnie
  wersja dla Fujitsu, a taka może mieć inny wtyk i inną kolejność przewodów.
* **Klucz zasilania jest konieczny.** Przy PWM 0 % taki wentylator zwykle kręci
  się dalej, ok. 1500 obr/min. Zatrzymuje go dopiero odcięcie plusa.
* **Rozruch zmierz** przy wszystkich czterech na 100 %. Jeśli przetwornica się
  wyłącza, weź mocniejszą, a nie większy bezpiecznik.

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
5. Ustaw przetwornicę na 12,0 V miernikiem, **zanim** podłączysz wentylatory.
6. Najpierw **bez mat** (wyjęte bezpieczniki): sprawdź temperatury na paskach,
   każdy wentylator osobno i to, że odłączenie NTC daje „Awaria czujnika”.
7. Potem jedna mata, na siedząco obok fotela, z miernikiem w obwodzie.
   Odłącz USB: grzanie ma zgasnąć w 5 s.

Obroty na stopniach 1–3 ustawia `seat_climate.vent_percent` (domyślnie 40 / 70 /
100 %). Te wentylatory są głośne, więc stopnie dobierz na słuch, na przykład od
20 / 40 / 70 %. Poniżej 20 % sterownik nie schodzi.
