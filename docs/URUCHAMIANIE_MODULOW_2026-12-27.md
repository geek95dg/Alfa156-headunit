# Uruchamianie modułów krok po kroku (stan na 27 grudnia 2026)

Co w projekcie już działa, co czeka na Twoją elektronikę albo montaż, a co na
kod ode mnie. Pod tabelą jest osobna instrukcja do każdego modułu: części,
przewody, wgranie, ustawienia, sprawdzenie i co zrobić, gdy nie działa.

**Skąd ten stan:** z kodu na gałęzi `main` z 27.12.2026, z konfiguracji auta
(`config/bcm_config.yaml`) i z listy `TODO_2026-12-09.md`. Nie widzę Twojego
auta ani `config/local.yaml`, więc jeśli coś już podłączyłeś, pomiń te kroki
i przejdź do „Sprawdzenie”.

**Nowe 27.12:** K-Line działa w aucie. BCM czyta silnik na żywo i odczytuje
błędy (§11). Po aktualizacji dochodzą spalanie i dystans ze sterownika oraz
kasowanie błędów: co jeszcze sprawdzić, jest w §11.3.

**Nowe 31.12:** telefon w aucie nie jest już potrzebny. Internet, SMS-y po
stłuczce i Traccar idą przez modem LTE (§14), pozycja z modułu GPS (§10),
jasność z czujnika światła (§5). Czego bez telefonu nie będzie: koniec §17.

## Spis treści

- [1. Stan w skrócie](#1-stan-w-skrócie)
- [2. Kolejność, którą polecam](#2-kolejność-którą-polecam)
- [3. Kroki wspólne](#3-kroki-wspólne)
- [4. Pro Micro: firmware v8.7](#4-pro-micro-firmware-v87)
- [5. Czujnik światła BH1750](#5-czujnik-światła-bh1750)
- [6. Przycisk w manetce](#6-przycisk-w-manetce)
- [7. Panel z pokrętłem](#7-panel-z-pokrętłem)
- [8. Jasność ekranu przyciskami OSD](#8-jasność-ekranu-przyciskami-osd)
- [9. Paliwo i temperatura ze wskaźników](#9-paliwo-i-temperatura-ze-wskaźników)
- [9A. Temperatura na zewnątrz (DS18B20)](#9a-temperatura-na-zewnątrz-ds18b20)
- [10. Moduł GPS](#10-moduł-gps)
- [10A. Kamerka cofania AHD](#10a-kamerka-cofania-ahd)
- [11. K-Line: komputer silnika](#11-k-line-komputer-silnika)
- [12. Wzmacniacz TDA7850](#12-wzmacniacz-tda7850)
- [13. Ekran 10,1"](#13-ekran-101)
- [14. Modem LTE](#14-modem-lte)
- [15. Internet i klucze usług](#15-internet-i-klucze-usług)
- [15A. Asystent „Hej Alfa”](#15a-asystent-hej-alfa)
- [16. Traccar: pozycja auta na serwerze](#16-traccar-pozycja-auta-na-serwerze)
- [17. Stłuczka, SMS, 112, alarm na postoju](#17-stłuczka-sms-112-alarm-na-postoju)
- [18. Ekranik 2" w zegarach (ESP32)](#18-ekranik-2-w-zegarach-esp32)
- [19. Czego jeszcze nie podłączać](#19-czego-jeszcze-nie-podłączać)
- [20. Odłożone](#20-odłożone)
- [21. Gdy coś nie działa](#21-gdy-coś-nie-działa)

---

## 1. Stan w skrócie

### Działa, włączone w konfiguracji auta

| Co | Moduły |
|---|---|
| Ekran BCM, motywy, ustawienia | `dashboard` |
| Android Auto bezprzewodowo | `multimedia`, `wifi_ap`, `bluetooth` |
| Dźwięk, korektor, przyciski na kierownicy | `audio`, `input` |
| Kontakty, bateria i zasięg telefonu | `phonebook`, `phone_status` |
| Pogoda, ostrzeżenia, korki, trasy, głos | `weather`, `weather_alerts`, `traffic_alerts`, `route_planner`, `voice_announce` (potrzebują kluczy, §15) |
| Pozycja, trasy, komputer podróży, tankowania, ostatni postój | `location`, `tracking`, `trip_gps`, `fuel_log`, `last_park` |
| SMS-y i Traccar przez modem LTE, gdy modem jest podłączony (§14) | `modem_agent` |
| Stoper 0–100, z prędkości ze sterownika, a bez niego z GPS | `performance` |
| **Silnik na żywo przez K-Line** (sprawdzone w aucie 27.12): temperatura, napięcie, odczyt błędów | `obd`, włączony u Ciebie w Ustawieniach, §11 |

### Kod gotowy, czeka na Ciebie

| Funkcja | Czego brakuje | Części | Opis |
|---|---|---|---|
| Czujnik światła | podłączyć do Nano razem z DS18B20, zamontować pod szybą | są | §5, §9A |
| Przycisk w manetce: ekranik i główny ekran | znaleźć przewód, podłączyć | są | §6 |
| Panel z pokrętłem | podłączyć kostkę i 1 kΩ, wgrać nowy firmware (pomiary już są w programie) | są | §7 |
| Jasność przyciskami OSD | przylutować do płytki ekranu, wgrać nowy firmware (pomiary i kroki już są) | są | §8 |
| Poziom paliwa ze wskaźnika | dzielniki, trzy przewody za wskaźnikami, kalibracja | są | §9 |
| Temperatura na zewnątrz | wgrać Nano z oboma czujnikami, przewód do zderzaka | Nano jest | §9A |
| Moduł GPS z kamerki | połączyć trzy żyły z Twoim CP2102 | są | §10 |
| Kamerka cofania | przejściówka AHD na USB, żyła wstecznego przez PC817, firmware | przejściówka: **do kupienia** | §10A |
| Czujniki parkowania | test jednego czujnika na stole, potem nastawy i montaż | LM2596 jest; BC547 i rezystory | [`CZUJNIKI_PARKOWANIA.md`](CZUJNIKI_PARKOWANIA.md) |
| Bagażnik telefonem i znaczkiem, z czujnikami na jednej płytce | ESP32-S3 z tyłu auta, przekaźnik, przycisk z 159 | **do kupienia** | [`TYL_AUTA_ESP32.md`](TYL_AUTA_ESP32.md) |
| Asystent głosowy „Hej Alfa” | włączyć moduł, sprawdzić mikrofon w aucie; Bielik osobno | są | §15A |
| K-Line: spalanie, dystans, kasowanie błędów | zaktualizować BCM (§3.1), sprawdzić w aucie | są | §11.3 |
| K-Line: tempomat na ekraniku | ekranik 2" | **do kupienia** | §18 |
| Wzmacniacz TDA7850 | zasilanie, głośniki, przełączenie trybu | do sprawdzenia | §12 |
| Ekran 10,1" | podłączyć, raz puścić skrypt | jest | §13 |
| Modem LTE | włożyć kartę Orange (bez PIN-u), uruchomić jeden skrypt | modem jest (E3372h-153) | §14 |
| Traccar | modem LTE, serwer i dwa wpisy | — | §16 |
| Stłuczka i SMS do bliskich | modem LTE i GPS, odbiorcy, testowy SMS, świadome włączenie | są | §17 |
| Ekranik 2" | ESP32-S3, panel, 10 wejść | **do kupienia** | §18 |

„Części: są” = odhaczone przez Ciebie na liście zakupów z 9 grudnia.

### Czeka na kod ode mnie, nie podłączaj na zapas

Kamery boczne i widok 360°, kierunkowskazy, czujnik deszczu,
drzwi i ręczny na dużym ekranie, syrena alarmu. Szczegóły: §19.

### Odłożone przez Ciebie

Bufor zasilania, otwieranie po BLE z bagażnikiem, grzanie i wentylacja foteli (§20).

---

## 2. Kolejność, którą polecam

1. **§3.1 i §11.3**: aktualizacja BCM i sprawdzenie nowych danych z K-Line.
   Samo połączenie już działa.
2. **§9A z §5**: czujnik światła i temperatura na jednym Nano. Całość wgrasz
   i sprawdzisz na stole, Pro Micro zostaje w aucie bez zmian.
3. **§6**: manetka.
4. **§7 i §8**: panel i jasność OSD, najlepiej razem z ekranem 10,1" (§13),
   gdy obudowa i tak jest otwarta.
5. **§9**: wskaźnik paliwa. Najwięcej lutowania, a kalibracja trwa kilka dni.
   Temperaturę silnika masz już z K-Line.
6. **§10 i §14**: GPS na CP2102 i modem LTE. Razem zastępują telefon w aucie.
7. Reszta, gdy będą części.

Po każdym punkcie sprawdź działanie, zanim zaczniesz następny.

---

## 3. Kroki wspólne

### 3.1 Aktualizacja i restart

Na M910q, jako użytkownik kiosku (pull bez `sudo`):

```bash
cd /opt/bcm && git pull --ff-only
```

```bash
sudo systemctl restart bcm-headunit
```

Moduły włączasz w **Ustawienia → Moduły**. Zmiana działa po restarcie BCM.

### 3.2 Ręczna zmiana w `config/local.yaml`

Własne ustawienia trzymasz w tym pliku. `bcm_config.yaml` nie ruszaj, bo
aktualizacja go nadpisuje. Zawsze przy zatrzymanym BCM, inaczej nadpisze Twoją
zmianę:

```bash
sudo systemctl stop bcm-ignition-watcher bcm-headunit
```

```bash
sudo cp /opt/bcm/config/local.yaml /opt/bcm/config/local.yaml.moja-kopia
```

```bash
sudo nano /opt/bcm/config/local.yaml
```

Sprawdzenie składni (brak napisu = dobrze):

```bash
sudo /opt/bcm/.venv/bin/python -c "import yaml; yaml.safe_load(open('/opt/bcm/config/local.yaml'))"
```

```bash
sudo systemctl start bcm-ignition-watcher bcm-headunit
```

Trzy zasady:

- wcięcia spacjami, nigdy tabulatorem;
- **każda nazwa najwyższego poziomu tylko raz.** Jest już `hardware:` albo
  `modules:`? Dopisz do środka, nie wklejaj drugiego bloku. Po aktualizacji
  z 26.12 BCM takie bloki łączy, starsza wersja po cichu kasowała pierwszy;
- hasła i klucze tylko do `/etc/bcm/bcm.env`, nigdy do YAML-a.

Jeśli środowisko nazywa się `venv`, a nie `.venv`, zmień to w poleceniach.

### 3.3 Co wystartowało, a co nie

```bash
sudo journalctl -u bcm-headunit -b | grep -E 'ENABLED|NOT STARTED'
```

Log na żywo:

```bash
sudo journalctl -u bcm-headunit -f
```

### 3.4 Porty USB

```bash
ls -l /dev/serial/by-id/ /dev/serial/by-path/
```

Numery `/dev/ttyUSB0`, `ttyUSB1` zmieniają się między startami. Do prób są
dobre, w ustawieniach używaj nazw stałych (`/dev/ttyBCM_PROMICRO`,
`/dev/ttyUSB_kline`, `by-path`).

### 3.5 Zanim dotkniesz instalacji auta

- Odłącz minus akumulatora. Do pomiarów podłącz z powrotem.
- **12 V nigdy wprost na pin Arduino.** Zawsze przez PC817 albo dzielnik.
- Każdy odczep +12 V ma bezpiecznik 1 A tuż przy odczepie.
- Nie przecinaj przewodów fabrycznych. Wpinaj się złączką albo lutem z boku.
- Nie ruszaj żółtych wiązek i kostek przy poduszkach powietrznych.

---

## 4. Pro Micro: firmware v8.7

Jedna płytka obsługuje §5–§9, §10A i przyciski na kierownicy, które już działają.
Wgrywasz ją z laptopa.

**Wszystkie piny naraz** (nazwa = napis na płytce):

| Pad | Do czego | Przełącznik w programie |
|---|---|---|
| `A0` | przyciski na kierownicy (działa) | `FEATURE_SWC` |
| `4` | panel z pokrętłem, KEY1 | `FEATURE_PANEL` |
| `A2` | przycisk w manetce przez PC817 | `FEATURE_STALK` |
| `5` | bieg wsteczny przez PC817 (§10A) | `FEATURE_REVERSE` |
| `14` / `15` | OSD Left/Up i Right/Down przez PC817 | `FEATURE_OSD` |
| `2` / `3` | czujnik światła SDA / SCL | `FEATURE_LUX` |
| `A3` | paliwo | `FEATURE_GAUGES` |
| `10` | temperatura płynu | `FEATURE_GAUGES` |
| `9` | zasilanie wskaźników | `FEATURE_GAUGES` |
| `VCC` / `GND` | 5 V i masa | — |

### Wgranie

1. Laptop: zainstaluj **Arduino IDE 2.x**.
2. Boards Manager → **Arduino AVR Boards** → Install.
3. Library Manager → **HID-Project** (NicoHood) → Install. Jeśli masz bibliotekę
   „Keyboard”, usuń ją, bo się gryzą.
4. Pobierz repo (ZIP z GitHuba wystarczy) i otwórz
   `arduino/rotary_encoder/rotary_encoder.ino`. Nie przenoś plików z tego folderu.
5. Na górze pliku wyłącz to, czego jeszcze nie podłączyłeś, dopisując `//`.
   Na sam początek, z czujnikiem światła:

   ```cpp
   #define FEATURE_SWC
   // #define FEATURE_PANEL
   #define FEATURE_STALK
   #define FEATURE_OSD
   #define FEATURE_LUX
   // #define FEATURE_GAUGES
   #define FEATURE_REVERSE
   ```

   `PANEL` włącz dopiero z kostką i rezystorem 1 kΩ, bo bez rezystora myliłby
   przyciski. `GAUGES` bez przewodów czytałyby śmieci. Pozostałe mogą czekać włączone.
6. Płytka: **Arduino Micro**. Port: ten, który pojawia się po wpięciu kabla
   (kabel z danymi, nie sam ładujący).
7. **Verify**. Przy wszystkich funkcjach ma wyjść około 24 700 bajtów programu
   (86 %) i 1180 bajtów zmiennych (46 %); tyle daje kompilacja na GitHubie.
   Mniej funkcji = mniejsze liczby.
8. **Upload**.

Port znika albo „programmer is not responding”: kliknij Upload, a gdy pojawi się
„Uploading…”, dwa razy szybko zewrzyj `RST` z `GND`.

### Sprawdzenie

Serial Monitor, **115200**, zakończenie linii **New Line**:

| Wpisz | Ma być |
|---|---|
| `VER?` | `BCM v8.7 …` i lista włączonych funkcji `FEAT: …` |
| `HELP` | lista poleceń |
| *(przycisk na kierownicy)* | `SWC: VOL+` i podobne |

### W aucie

Stała nazwa portu:

```bash
cd /opt/bcm
sudo cp config/udev/99-bcm-promicro.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
ls -l /dev/ttyBCM_PROMICRO
```

Zamknij Serial Monitor, bo port może czytać tylko jeden program. Zrestartuj BCM:

```bash
sudo journalctl -u bcm-headunit -b | grep -i 'pro micro'
```

Ma być `Pro Micro serial … connected`.

---

## 5. Czujnik światła BH1750

**Co da:** ekran sam się ściemnia i rozjaśnia, bez telefonu.
**Części:** moduł GY-302, skrętka 4-żyłowa do 1 m, ewentualnie konwerter BSS138.

Czujnik może wisieć na jednej z dwóch płytek:

- **Nano, razem z DS18B20 (zalecane, dodane 30 grudnia).** Pro Micro zostaje
  w aucie ze swoim programem.
- **Pro Micro.** Wymaga nowego firmware (§4).

Podłącz do jednej z nich. Gdyby czujniki były na obu, BCM trzyma się tego, który
odezwał się pierwszy.

1. Płytka odłączona od USB. Połącz:

   | GY-302 | Nano | Pro Micro | Skręć z |
   |---|---|---|---|
   | VCC | `5V` | `VCC` | SCL |
   | GND | `GND` | `GND` | SDA |
   | SDA | `A4` | `2` | GND |
   | SCL | `A5` | `3` | VCC |
   | ADDR | nie podłączaj | nie podłączaj | — |

2. Wgraj program: Nano według §9A, Pro Micro z `FEATURE_LUX` według §4.
3. Serial Monitor, **115200**. Nano samo pisze `LUXSENS:BH1750@0x23` i `LUX:…`,
   w Pro Micro wpisz `LUX?`. Zasłoń czujnik ręką: liczba spada. Poświeć latarką:
   rośnie.
4. Zmierz napięcie SDA → GND i SCL → GND w spoczynku (Nano: `A4` i `A5`,
   Pro Micro: `2` i `3`):

   | Wynik | Co zrobić |
   |---|---|
   | 3,6–4,2 V | dobrze |
   | ok. 3,3 V lub mniej | wstaw konwerter BSS138 |
   | pełne 5 V | wstaw konwerter BSS138 (czujnik dostaje za dużo) |

   Konwerter: strona HV do płytki i 5 V, strona LV do czujnika i 3,3 V.
5. Zamontuj na desce pod szybą, **okienkiem do góry**, poza cieniem słupka
   i poświatą ekranu. Płytka nie może dotykać metalu.
6. W aucie: przy Nano ustaw port (§9A, „W aucie”). Moduł `auto_brightness` jest
   w konfiguracji auta włączony. Ustawienia → **Jasność ekranu** ma pokazać źródło **„czujnik
   światła”**.
7. Wieczorem popraw **Korekta auto** (−5/+5). Dotychczasowe +20 było dobrane do
   telefonu pod podsufitką, więc teraz ekran może być za jasny.

| Objaw | Przyczyna |
|---|---|
| `LUXSENS:NONE` | zamienione SDA/SCL, za długi przewód, poziomy z kroku 4 |
| Ustawienia dalej pokazują „telefon” | Nano: zły albo pusty `sensor_hub_port` (§9A); Pro Micro: otwarty Serial Monitor albo brak wiersza `connected` w logu (§4) |
| ekran za ciemny lub za jasny | „Korekta auto” |

---

## 6. Przycisk w manetce

**Co da:** krótkie naciśnięcie przełącza widok ekraniku w zegarach, a
przytrzymanie (0,7 s) główny ekran BCM. Dopóki ekraniku nie ma, krótkie też
przełącza główny ekran. Wymaga firmware'u Pro Micro z 2026-12-28 lub nowszego
i aktualnego BCM; ze starszym każde wciśnięcie zmienia główny ekran.
**Części:** jeden PC817 (goła kostka), 2,2 kΩ, bezpiecznik 1 A z oprawką.

1. **Znajdź przewody.** Zdejmij osłonę kolumny, miernik na ciągłość, akumulator
   odłączony. Szukaj w kostce manetki pary, która zwiera tylko przy wciśniętym
   przycisku.
2. **Sprawdź typ.** Podłącz akumulator, zapłon ON, zmierz względem masy:
   - po wciśnięciu pojawia się ok. 12 V → wariant **A**;
   - po wciśnięciu przewód idzie do 0 V → wariant **B**.
3. **Połącz stronę auta** (kropka na PC817 = nóżka 1):

   | | Nóżka 1 (przez 2,2 kΩ) | Nóżka 2 |
   |---|---|---|
   | **A**: przycisk daje +12 V | przewód z przycisku (jego zasilanie przez 1 A) | masa auta |
   | **B**: przycisk zwiera do masy | +12 V po zapłonie przez 1 A | przewód z przycisku |

4. **Połącz stronę Arduino:** nóżka 4 → `A2`, nóżka 3 → `GND`. Rezystora do 5 V
   nie dodajesz.
5. Serial Monitor: krótkie wciśnięcie wypisuje `STALK: Next view` (po
   puszczeniu), przytrzymanie `STALK: Next screen`.
6. W aucie: przytrzymanie przechodzi A1 → A2 → A3 → A4 → A1.

| Objaw | Przyczyna |
|---|---|
| nic się nie wypisuje | dioda odwrotnie (zamień nóżki 1 i 2) albo nóżki 3 i 4 |
| wypisuje bez wciskania | zły wariant A/B |
| wypisuje, ale ekran się nie zmienia | płytka nie jest wpięta w M910q albo jesteś na ekranie Android Auto w trakcie łączenia; spróbuj z A1 |

> Jeśli przycisk w manetce steruje dziś fabrycznym komputerem, nie odcinaj go.
> PC817 wpięty równolegle nie przeszkadza.

---

## 7. Panel z pokrętłem

**Co da:** głośność, utwory, odbieranie, mikrofon i pokrętło do suwaków.
**Części:** kostka odbiornika panelu, 1 kΩ, bezpiecznik 1 A, opcjonalnie 100 nF.

1. Połącz:

   | Kostka panelu | Dokąd |
   |---|---|
   | biały (KEY1) | pad `4` Pro Micro |
   | czarny | `GND` Pro Micro i masa auta |
   | czerwony | +12 V po zapłonie przez 1 A |

2. **1 kΩ między `4` a `VCC`**, przylutowany przy Pro Micro. Bez niego nic nie
   zadziała. 100 nF między `4` a `GND` tłumi zakłócenia.
3. Włącz `FEATURE_PANEL`, wgraj firmware z aktualnego repo. Twoje pomiary są już
   w programie, więc **kalibracja nie jest potrzebna**.
4. Serial Monitor → `VAL2`. Pierwsza linia ma mówić `progi z tabeli R_OHM`.
   Mówi `kalibracji EEPROM`? Wpisz `RESET2`.
5. Naciskaj po kolei. Każdy przycisk wypisuje swoją nazwę:

   | Przycisk | Pomiar 29.12 | Napis | Co robi w BCM |
   |---|---|---|---|
   | głośniej / ciszej (pokrętło) | 740 / 190 Ω | `PANEL: VOL+` / `VOL-` | głośność |
   | play/pauza | 1870 Ω | `PANEL: PLAY` | odtwarzaj / pauza |
   | dalej / wstecz | 1240 / 480 Ω | `PANEL: NEXT` / `PREV` | następny / poprzedni utwór |
   | home | 4130 Ω | `PANEL: HOME` | główny ekran |
   | odbierz / odrzuć | 340 Ω / 14,67 kΩ | `PANEL: PICKUP` / `HANGUP` | rozmowa |
   | mikrofon | 1,3 Ω | `PANEL: VOICE` | asystent |

   Pokrętło: jeden ząbek to jeden krok głośności. Przy szybkim kręceniu krok
   powtarza się co 150 ms, dopóki kręcisz. Za wolno albo za szybko? Zmień
   `KNOB_REPEAT_EVERY_MS` w programie i wgraj ponownie. W Serial Monitorze widać
   wtedy tylko pierwszy krok.
6. Zły napis albo cisza przy którymś: `CAL2` i naciskaj po kolei to, o co pyta:
   VOL+, VOL−, PLAY, NEXT, PREV, HOME, ODBIERZ, ODRZUĆ, MIKROFON. Na każdy masz
   30 s, koniec to `CAL:END OK`. Ta kalibracja ma pierwszeństwo przed pomiarami,
   a `RESET2` ją kasuje.

Panel nie ma wyciszenia. MUTE na kierownicy działa jak dotąd.

Długie wciśnięcie pokrętła (2 s) **usypia BCM**. Tak ma być.

| Objaw | Przyczyna |
|---|---|
| `ADC2` pokazuje w spoczynku mniej niż 1000 | brak 1 kΩ albo wspólnej masy |
| dwa przyciski się mylą | powtórz `CAL2`; dalej źle: rezystor 2,2 kΩ, `PANEL_PULLUP_OHM 2200` w programie, wgraj, `CAL2` |
| zła kalibracja | `RESET2` i od nowa `CAL2` |

---

## 8. Jasność ekranu przyciskami OSD

**Co da:** prawdziwe ściemnianie podświetlenia 10,1", a nie przyciemniona
nakładka. **Części:** 2 × PC817 (gołe kostki), 2 × 1 kΩ. Dotyczy ekranu 10,1".

> Nie używaj gotowej płytki „PC817 4 channel”. Często ma odwrotne sterowanie
> i trzymałaby przycisk wciśnięty na stałe.

**Zmierzone na Twoim ekranie (29.12.2026), BCM ma to już wpisane:**

| Co | Wynik |
|---|---|
| nóżki **Left/Up** i **Right/Down** | górna para gorąca, dolna para to masa; dwie nóżki obok siebie to ten sam punkt |
| **Right/Down** / **Left/Up** | rozjaśnia / ściemnia, więc `OSD_SWAP_KEYS` zostaje zakomentowane |
| zakres | 100 kroków |
| okienko jasności | otwiera je pierwsze wciśnięcie i puszczenie **Right/Down**, bez zmiany jasności; znika po ok. 10 s bez naciskania |
| przytrzymanie | jasność leci sama, od 100 do 0 w 10,07 s |

BCM sam otwiera okienko przed regulacją i nie liczy tego naciśnięcia.

1. **Sprawdzenie przed lutowaniem.** „Górna” to górna tak, jak leżała płytka przy
   pomiarze, a napisy na niej mogą być wtedy do góry nogami. Ekran włączony,
   czarna sonda na masie płytki: gorąca ma ok. 3,3 V, masa 0 V. Potem wyłącz ekran.
2. **Lutowanie**, jedna kostka na przycisk:

   | PC817 | Left/Up | Right/Down |
   |---|---|---|
   | 1 przez 1 kΩ | pad `14` | pad `15` |
   | 2 | `GND` Pro Micro | `GND` Pro Micro |
   | 3 | dolna nóżka („masa”), lewa albo prawa | tak samo |
   | 4 | górna nóżka („gorąca”), lewa albo prawa | tak samo |

   **Nie łącz** masy płytki ekranu z GND Pro Micro.
3. Obie nóżki mają napięcie? Nóżka 4 na wyższe, 3 na niższe. Gdy nie działa,
   zamień 3 z 4.
4. **Wgraj firmware** z aktualnego repo (§4), nawet jeśli v8.7 już tam jest.
   `VER?` ma pokazać `OSD OSD_HOLD` na liście `FEAT:`. Starsza wersja też
   zadziała, tylko zerowanie potrwa ok. 20 s zamiast 12 s.
5. Serial Monitor, `OSD TEST`: otwiera się okienko jasności, po sekundzie jasność
   spada o 1, po następnej wraca. To tylko 1 krok ze 100, więc patrz na liczbę
   w okienku, nie na jasność ekranu.
6. **Dalsze próby.** Tu okienko otwierasz sam: zacznij od `OSD UP 1`, następną
   komendę wyślij w ciągu 8 s od końca poprzedniej (`OSD:IDLE 0`).

   | Wpisz | Ma być |
   |---|---|
   | `OSD UP 1`, potem `OSD DN 10` | 10 kroków ciemniej |
   | `OSD HOLD UP 11600` | po ok. 10 s jasność stoi na 100 |
   | `OSD DN 64`, a po nim `OSD DN 40` | minimum; zapisz, czy podświetlenie gaśnie |
   | `OSD UP 64` | w okienku 64. Mniej? Płytka gubi naciśnięcia, patrz tabela niżej |

   Jedno polecenie bierze najwyżej 64 naciśnięcia, dlatego 100 kroków to dwa
   polecenia. BCM dzieli je sam.
7. W aucie, Ustawienia → **Jasność ekranu**:
   1. „Kroki OSD” ma pokazywać **100**. Inna liczba? Popraw przyciskami ±10, ±5,
      ±1 i odczekaj 3 s;
   2. „Jaśniej” = **Prawy**;
   3. Ściemnianie = **Przyciski ekranu (OSD)**;
   4. **Kalibruj (zeruj)**. Jasność jedzie do maksimum, a potem schodzi do celu.
      W tym czasie ekran przyciemnia nakładka, więc nie oślepi w nocy.

**Ile to trwa:**

| Zmiana | Czas |
|---|---|
| zerowanie (po starcie i co godzinę na postoju) | ok. 12 s przytrzymania |
| zwykła zmiana automatu, 10 punktów % | ok. 12 kroków, 2,5 s |
| z maksimum do minimum | 99 kroków, ok. 20 s |

Do poziomu pośredniego BCM zawsze dochodzi liczonymi naciśnięciami, bo tempa przy
trzymaniu nie zna co do kroku. Przytrzymuje tylko wtedy, gdy może dojechać do oporu.

**Szybciej (opcjonalnie).** Wpisz `OSD T 40 60` i powtórz próby z punktu 6. Jeśli
po `OSD DN 64`, `OSD DN 40` i `OSD UP 64` okienko nadal pokazuje 64, płytka nadąża:
ustaw `osd_press_ms: 40` i `osd_gap_ms: 60`, a wszystkie naciśnięcia
przyspieszą dwa razy. Inna liczba oznacza, że zostają wartości domyślne.

| Objaw | Przyczyna |
|---|---|
| jasność „pływa” po kilku zmianach | gubione naciśnięcia: `osd_press_ms: 150`, `osd_gap_ms: 200` |
| „najpierw policz kroki OSD” | krok 7.1 |
| jasność co jakiś czas o krok wyżej, niż powinna | okienko znika później niż po 10 s, zwiększ `osd_menu_s` |
| pierwsze naciśnięcia giną | okienko znika wcześniej, zmniejsz `osd_menu_s` |
| zmiana suwakiem rusza po 1–4 s | normalne: ok. 10 s po poprzedniej zmianie BCM czeka, aż okienko na pewno zniknie |
| zerowanie nie dojeżdża do 100 | zwiększ `osd_hold_full_s` (domyślnie 10.1) |
| minimum gasi ekran | nic nie zmieniaj, BCM i tak nie używa zera; zostaw `osd_home: up` |
| pasek OSD miga za często | zwiększ `osd_min_interval_s` |

Wszystkie klucze `osd_…` są w `display.auto_brightness` (`config/local.yaml`, §3.2).

---

## 9. Paliwo i temperatura ze wskaźników

**Co da:** poziom paliwa, zasięg i temperatura płynu na ekranie. Wskaźniki na
konsoli zostają i działają dalej, bo tylko podglądamy napięcie.

**Temperaturę masz już ze sterownika** (§11) i to ona ma pierwszeństwo na
ekranach. Z tego punktu potrzebujesz więc głównie paliwa. Temperatura ze
wskaźnika jest zapasem na czas, gdy kabel K-Line jest wypięty.

**Części:** 3 × 100 kΩ, 3 × 33 kΩ, 3 × Zener 5V1, 3 × 100 nF.

1. **Znajdź przewody** w kostce za wskaźnikami, zapłon ON:

   | Przewód | Jak poznać | Twój kolor |
   |---|---|---|
   | zasilanie | ok. 12 V, na pracującym silniku ok. 14 V | ______ |
   | masa | 0 V | ______ |
   | paliwo | kilka V, zależy od baku | ______ |
   | temperatura | zmienia się, gdy silnik się grzeje; zimny ____ V, ciepły ____ V | ______ |

   Nie podpinaj się pod czujnik temperatury komputera silnika.
2. **Zlutuj trzy takie same układy** na płytce przy Pro Micro:

   ```
   przewód z auta ── 100 kΩ ──┬── pad Pro Micro
                              ├── 33 kΩ ── GND
                              ├── Zener 5V1 (pasek do pada) ── GND
                              └── 100 nF ── GND
   ```

   | Przewód | Pad |
   |---|---|
   | paliwo | `A3` |
   | temperatura | `10` |
   | zasilanie wskaźników | `9` |

   Masa układu do `GND` Pro Micro i masy auta. **33 kΩ, nie 47 kΩ.**
3. **Bezpiecznik zdrowego rozsądku:** USB odpięte, zapłon ON, zmierz `VCC` → `GND`
   Pro Micro. Ma być poniżej 1 V. Więcej? Dodaj 100 kΩ między `VCC` a `GND`.
4. Włącz `FEATURE_GAUGES`, wgraj, wpisz `GAUGE?` przy zapłonie ON. Zasilanie ma
   pokazać 12 000–14 500 mV. `NASYCONY` = zły rezystor.
5. **Kalibracja paliwa:** Ustawienia → **Wskaźniki (Pro Micro)**. Auto na płaskim,
   postój co najmniej 30 s, potem wybierz stan i „Zapisz punkt”:
   - po tankowaniu do pełna: **Pełny**;
   - gdy zapali się rezerwa: **Rezerwa**.
   Dwa punkty wystarczą, **Połowa** poprawia dokładność. Do tego czasu paliwo ze
   wskaźnika się nie pokazuje.
6. **Kalibracja temperatury:**
   - zimny punkt BCM bierze sam po co najmniej 6 h postoju (potrzebuje
     temperatury z pogody) albo przycisk **Zimny silnik** zaraz po włączeniu
     zapłonu;
   - ciepły: po 20 min jazdy, wskazówka na zwykłym miejscu, przycisk **Silnik
     rozgrzany**.

| Objaw | Przyczyna |
|---|---|
| „brak odczytu ze wskaźnika” | zapłon OFF albo `FEATURE_GAUGES` wyłączone |
| „punkt nie pasuje do pozostałych” | zły punkt: „Wyczyść” i od nowa |
| temperatura **spada**, gdy silnik się grzeje | po obu punktach samo się naprawi; wcześniej `coolant_gauge.ntc_to_ground: false` |
| wskazówki zmieniły wskazania | rozłącz i sprawdź 100 kΩ, musi być szeregowo z przewodem |

---

## 9A. Temperatura na zewnątrz (DS18B20)

To samo Nano obsługuje też czujnik światła z §5. Zrób oba naraz.

**Co da:** temperaturę z czujnika na aucie zamiast tej z pogody: na górnym
pasku, na kaflu ekranu A1 i do kalibracji „Zimny silnik” (§9). Działa bez internetu.
**Części:** wodoodporna sonda DS18B20 na kablu, rezystor 4,7 kΩ, Arduino Nano,
kabel USB, przewód 3-żyłowy do zderzaka (ok. 3–5 m).

### Program w Nano

1. Arduino IDE → Library Manager → zainstaluj **OneWire** (Paul Stoffregen)
   i **DallasTemperature** (Miles Burton).
2. Otwórz `arduino/sensor_hub/sensor_hub.ino`. Do tego Nano podłączasz **tylko
   temperaturę i światło**, więc na górze usuń `// ` z początku tej linii:

   ```cpp
   #define FEATURE_ONLY_SENSORS
   ```

   Wyłącza to resztę funkcji, w tym sterowanie przyciskiem zasilania M910q.
   Bez czujnika światła użyj zamiast niej `FEATURE_ONLY_TEMP`.
3. Płytka **Arduino Nano**, właściwy port, **Upload**.
   - Nie wgrywa się: spróbuj Tools → Processor → **ATmega328P (Old Bootloader)**.
   - `Expected signature for ATmega328P`: masz układ 328PB, zrób
     [`ARDUINO_OD_ZERA.md`](ARDUINO_OD_ZERA.md) §11 (MiniCore).

### Podłączenie

Nano odłączone od USB:

| Sonda (typowe kolory) | Nano |
|---|---|
| czerwona, VDD | `5V` |
| czarna, GND | `GND` |
| żółta, DATA | `D11` |

Do tego **4,7 kΩ między `D11` a `5V`**, przylutowany przy Nano. Kolory sprawdź
w opisie swojej sondy, bo bywają inne. Zamiana VDD z GND może zniszczyć czujnik.
Nie podłączaj tu 12 V.

Czujnik światła: SDA → `A4`, SCL → `A5`, VCC → `5V`, GND → `GND` (§5).

### Sprawdzenie na biurku

Serial Monitor, **115200**:

| Widzisz | Co to znaczy |
|---|---|
| `TEMP:21.4` co 5 s | działa; złap sondę w dłoń, ma rosnąć |
| `TEMP:NONE` | Nano działa, czujnik nie odpowiada: rezystor, żółty przewód, kolory |
| `LUXSENS:BH1750@0x23` co 10 s | czujnik światła znaleziony |
| `LUX:312.5` co 0,5–2 s | działa; pod dłonią spada, pod latarką rośnie |
| `LUXSENS:NONE` | czujnik światła nie odpowiada: zamienione SDA/SCL, VCC, GND; po poprawce sam wróci do 10 s |
| nic | zła prędkość w Serial Monitorze albo stary program |

### Montaż

- Za przednim zderzakiem, nisko, tam gdzie wieje powietrze.
- **Z dala od chłodnicy, intercoolera, wydechu i świateł**, i nie na metalu.
  Inaczej pokaże ciepło silnika.
- Przewód przez istniejącą gumową przelotkę w grodzi, z dala od kabli
  zapłonowych i alternatora. Złącza w komorze silnika: lut i koszulka z klejem.
- Nano zostaje w kabinie, zasilane z USB M910q, najwyżej ok. 1 m od czujnika
  światła. Przewód do DS18B20 może być długi.

Na postoju z ciepłym silnikiem wskazanie rośnie. Po ruszeniu wraca do normy.

### W aucie

1. Wepnij Nano w M910q i znajdź jego stałą nazwę:

   ```bash
   ls -l /dev/serial/by-path/
   ```

   Nie wiesz, która to? Wypnij Nano i sprawdź, która linia znika. Nazwa należy
   do gniazda USB, więc potem nie przekładaj wtyczki.
2. Dopisz do `config/local.yaml` (§3.2). Jeśli `arduino:` już jest, dodaj tylko
   linię z portem:

   ```yaml
   arduino:
     sensor_hub_port: /dev/serial/by-path/...   # nazwa z kroku 1
   ```

3. Uruchom BCM, Ustawienia → Moduły → włącz `environment` (moduł `input` musi
   być włączony, u Ciebie jest), restart BCM.
4. Sprawdź:

   ```bash
   sudo journalctl -u bcm-headunit -b | grep 'Temperatura zewn'
   ```

   Ma być `czujnik działa, 4.2 °C`. Z kafla na A1 znika dopisek „z pogody”.
5. Światło: Ustawienia → **Jasność ekranu** pokazuje „czujnik światła BH1750”.

| Objaw | Przyczyna |
|---|---|
| w logu `brak odczytu z DS18B20` | zły port albo `TEMP:NONE` na biurku |
| dalej „z pogody” | moduł `environment` wyłączony albo brak odczytu; po 5 min bez odczytu BCM sam wraca do pogody |
| stale o kilka stopni za dużo | czujnik grzeje się od silnika, przesuń go |
| `—` zamiast liczby | nie ma ani czujnika, ani pogody |

Pojedyncze błędne odczyty BCM odrzuca. Wyskakujące okno o oblodzeniu zostaje
wyłączone, jak prosiłeś; przy 3 °C i mniej kafel na A1 pisze „możliwa gołoledź”.

**Nie sprawdzone na prawdziwych czujnikach**, tylko testami na komputerze.

---

## 10. Moduł GPS

**Co da:** pozycję bez telefonu.
**Części:** moduł z kamerki i Twój konwerter CP2102 (prędkość GPS, zwykle
9600 bodów, obsługuje bez problemu).

> Twój konwerter umie też RS232 i RS485. Przełącznikami albo zworkami ustaw tryb
> **USB na TTL** według opisu na płytce i używaj tylko pinów `RX`, `TX`, `GND`,
> `3,3V`. Wyjścia RS232 mają napięcia, które zniszczą moduł GPS.

1. Napięcie z kamerki: **3,15 V** (pomiar z 29.12), więc moduł zasilaj z pinu
   **3,3V**. Nie podłączaj 5 V.
2. Połącz:

   | Moduł | Żyła | CP2102 |
   |---|---|---|
   | GND | czarna | GND |
   | TXD | biała | RX |
   | VCC | czerwona | **3,3V**, nigdy 5 V |

   Kolory żył są odczytane ze zdjęcia. Zanim podłączysz moduł, zmierz
   konwerter: między `3,3V` i `GND` ma być około 3,3 V.
3. Zaktualizuj i uruchom BCM ponownie (§3.1), potem wepnij CP2102. Konfiguracji
   nie trzeba: BCM sam znajduje port i prędkość, a kabla K-Line nie rusza.
   Wyjątek: stare wpisy `hardware.gps` w `config/local.yaml` wygrywają
   z automatem, więc je usuń.
4. Ustawienia → „GPS”: najpierw „moduł GPS odpowiada, szuka satelitów”, a pod
   gołym niebem po kilku minutach „jest pozycja”.
5. K-Line w `local.yaml` nie może mieć `port_x86: /dev/ttyUSB0`, bo po dołożeniu
   CP2102 numery mogą się zamienić. Ustaw `/dev/ttyUSB_kline` (§11).
6. Zamontuj jasnym kwadratem (anteną) do góry, bez blachy nad nim. Przedłużaj
   kabel USB, nie cienkie żyły.

| Objaw | Przyczyna |
|---|---|
| „podłącz moduł GPS (CP2102)” | BCM nie widzi konwertera: `lsusb` ma pokazać `10c4:ea60` |
| „moduł GPS nie odpowiada” | zasilanie, masa, biała żyła nie na RX, konwerter nie w trybie USB na TTL |
| „szuka satelitów” i nic dalej | niebo nad anteną; po długim postoju poczekaj kilka minut |

Czy stara reguła K-Line nie przechwytuje CP2102:

```bash
grep -rn 'ttyUSB_kline' /etc/udev/rules.d/
```

Jeśli jest tam wiersz z `10c4`, usuń go. Więcej: [`GPS_MODUL.md`](GPS_MODUL.md).

---

## 10A. Kamerka cofania AHD

**Dopisane 2026-12-29.**
**Co da:** po wrzuceniu wstecznego obraz z tyłu na głównym ekranie, po
wyrzuceniu znika.
**Masz:** kamerkę AHD po Imagebon H9 na kablu 5 m z wtykiem microjack 2,5 mm.
**Do kupienia albo sprawdzenia:**

| Co | Na co patrzeć |
|---|---|
| **Przejściówka AHD na USB** | w opisie muszą być: `AHD` 720p i 1080p (25/30 kl./s), `UVC`, `MJPEG`, Linux |
| Przedłużacz microjack **2,5 mm, 4 styki** (3 czarne paski) | do przecięcia, dzięki niemu nie tniesz kabla kamerki |
| PC817, rezystor 2,2 kΩ, bezpiecznik 1 A z oprawką | jak w §6 |

> **Nie kupuj „EasyCap”** ani innych przejściówek tylko na CVBS/AV. Nie pokażą
> AHD. Przejściówka z HDMI też nie pasuje. M910q nie ma wejścia AHD, więc bez
> przejściówki się nie obejdzie.

Tych kroków nie sprawdziłem na Twojej kamerce. Opis styków w tym jacku jest
nieznany, dlatego krok 1 to pomiar, a nie gotowa tabela.

### 10A.1 Znajdź cztery żyły

Przetnij przedłużacz w połowie. Obie połówki mają te same kolory, więc co
zmierzysz na jednej, obowiązuje na drugiej. Sprawdź to miernikiem na ciągłość,
zanim przetniesz.

1. Połówkę z **wtykiem** włóż do lewego gniazda H9, bez kamerki. Włącz H9.
2. Czarna sonda na **metalową obudowę gniazda USB-C** H9 (to pewna masa).
   Czerwoną dotknij po kolei czterech żył i zapisz:

   | Wynik względem masy | Co to jest |
   |---|---|
   | 0 V i ciągłość z obudową USB-C przy wyłączonym H9 | **masa** |
   | ok. 5,3 V | **zasilanie kamerki** |
   | ok. 0,8 V | najpewniej **obraz** |
   | czwarta żyła | najpewniej **bieg wsteczny** |

   Twój pomiar (5,3 V między prawym dolnym stykiem a dwoma lewymi, 0,84 V
   między prawymi) nie mówi, który z tych styków jest masą. Pomiar względem
   USB-C to rozstrzyga. Dwie żyły pokazują 5,3 V? Zasilaniem jest ta, która
   trzyma napięcie po obciążeniu rezystorem 1 kΩ do masy.
3. Zapisz kolory: masa ______, 5 V ______, obraz ______, wsteczny ______.

### 10A.2 Sprawdź żyłę biegu wstecznego

Czerwony przewód przy kamerce ma zostać podłączony do **+12 V lampy cofania**,
tak jak przy H9.

1. Połówkę z **gniazdem** połącz z kamerką. Pozostałe żyły zostaw w powietrzu,
   osobno zaizolowane.
2. Zapłon ON, silnik zgaszony, ręczny zaciągnięty, wrzuć wsteczny. Zmierz żyłę
   „wsteczny” względem masy auta:

   | Wynik | Co zrobić |
   |---|---|
   | 4–14 V na wstecznym, 0 V bez niego | użyj tej żyły |
   | nic się nie zmienia albo mniej niż 4 V | weź sygnał osobnym przewodem z **+12 V lampy cofania** |

### 10A.3 Połącz

**Obraz i zasilanie** (połówka z gniazdem, H9 już niepodłączony):

| Żyła | Dokąd |
|---|---|
| obraz | środkowy styk wejścia AHD przejściówki |
| masa | ekran wejścia AHD przejściówki i minus 5 V |
| 5 V | wyjście 5 V przejściówki, a jeśli go nie ma: +5 V z kabla USB przez bezpiecznik 0,5 A |

Zanim wepniesz kamerkę, zmierz: na żyle 5 V ma być 4,8–5,3 V, **nigdy 12 V**.
Przewód obrazu od gniazda do przejściówki zrób możliwie krótki.

**Bieg wsteczny** (PC817, kropka = nóżka 1):

| Nóżka | Dokąd |
|---|---|
| 1 | przez 2,2 kΩ i bezpiecznik 1 A do żyły „wsteczny” |
| 2 | masa auta |
| 3 | `GND` Pro Micro |
| 4 | pad **`5`** Pro Micro |

Wgraj do Pro Micro firmware z `FEATURE_REVERSE` (§4). Bez podłączonego przewodu
wejście samo trzyma „nie wsteczny”.

Przejściówkę wepnij **prosto w M910q**, nie przez hub.

### 10A.4 Uruchom w BCM

1. Zaktualizuj BCM (§3.1), potem znajdź przejściówkę:

   ```bash
   v4l2-ctl --list-devices; ls -l /dev/v4l/by-id/
   ```

   Zapisz nazwę kończącą się na **`-video-index0`** (`index1` to dane
   pomocnicze, bez obrazu). Folderu `by-id` nie ma? Użyj `/dev/v4l/by-path/`.
2. Sprawdź tryby:

   ```bash
   v4l2-ctl -d /dev/video0 --list-formats-ext
   ```

   Ma być `MJPG` z 1280x720 albo 1920x1080 i 25 lub 30 fps.
3. Dopisz do `config/local.yaml` (§3.2):

   ```yaml
   camera:
     front_device: ""       # nie ma przedniej kamery
     rear_device: /dev/v4l/by-id/usb-...-video-index0
     # width: 1920          # tylko gdy kamerka jest 1080p i 720p nie działa
     # height: 1080
     # rear_flip: "h"       # lustrzane odbicie; "180" gdy obraz jest do góry nogami
   ```

4. Ustawienia → Moduły → włącz **`camera`**, zrestartuj BCM.
5. **Próba bez auta:** zewrzyj pad `5` z `GND` w Pro Micro. Na ekranie ma się
   pojawić obraz, a po rozwarciu zniknąć.
6. **Próba w aucie:** ręczny, wsteczny. Podejdź z tyłu z lewej strony: na
   ekranie masz być **po lewej**. Jeśli jesteś po prawej, ustaw `rear_flip: "h"`.

Kolorowe linie na obrazie są orientacyjne, nie są dopasowane do Twojego auta.
Pasek czujników pod obrazem pokazuje `--`, dopóki nie uruchomisz czujników parkowania
([`CZUJNIKI_PARKOWANIA.md`](CZUJNIKI_PARKOWANIA.md)).

| Objaw | Przyczyna |
|---|---|
| „BRAK KAMERY COFANIA” | zła nazwa w `rear_device` albo przejściówka wypięta |
| „BRAK OBRAZU Z KAMERY” | urządzenie jest, ale nie daje klatek; wypnij i wepnij przejściówkę |
| czarny albo niebieski obraz | przejściówka nie widzi sygnału: zamienione żyły, brak 5 V na kamerce albo inny standard niż AHD |
| obraz pływa, paski | brak masy razem z żyłą obrazu albo za długi, nieekranowany odcinek |
| rwie, ok. 5 kl./s | przejściówka nie ma `MJPG` (krok 2) |
| zwarcie padu `5` działa, wsteczny nie | żyła „wsteczny” (§10A.2) albo dioda PC817 odwrotnie |
| zwarcie padu `5` nic nie daje | Serial Monitor ma pokazać `REV:1`; nie pokazuje: stary firmware. Pokazuje: moduł `camera` wyłączony albo port czyta inny program |

---

## 11. K-Line: komputer silnika

**Stan: działa w aucie od 27.12.** Potwierdzone na Twoim sterowniku: temperatura
silnika, napięcie i odczyt błędów. Obroty, prędkość, doładowanie, przebieg
i tempomat używają kodów z Twoich nagrań MES. Spalanie i kasowanie błędów czekają
na sprawdzenie w aucie (§11.3). §11.2 i §11.5 przydadzą się przy ponownej
instalacji i do szukania kolejnych parametrów.

### 11.1 Co masz i co z tym zrobić

| Masz | Do czego |
|---|---|
| **Kabel VIAKEN na FTDI** | do K-Line, od razu, bez lutowania |
| **Konwerter CP2102** | nie do K-Line: pod Linuksem zamiast 10400 bodów dostaje 14400 (sprawdzone w kodzie sterownika). Użyj go do GPS (§10) |

> **Nie podłączaj CP2102 do gniazda OBD.** Na pinie 7 jest 12 V.

**Jeden kabel wystarczy do wszystkiego:** na stałe siedzi w BCM, a do MES
przekładasz go na chwilę do laptopa (§11.4).

**Przedłużka USB** może być. Cały kabel, razem z przewodem interfejsu, ma mieć
poniżej 5 m, najlepiej weź ekranowaną 1–2 m. Przedłużaj stronę USB, nie stronę
OBD. BCM często pisze w logu „sterownik zamilkł” przy włączonym zapłonie? Wypnij
przedłużkę i porównaj.

Adres sterownika (`0x10`) i sposób budzenia (fast init) są z nagrania MES
i potwierdzone w aucie.

### 11.2 Test łącza

1. Stała nazwa portu (reguła dla FT232RL):

   ```bash
   cd /opt/bcm
   sudo cp config/udev/99-bcm-kline.rules /etc/udev/rules.d/
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ls -l /dev/ttyUSB_kline
   ```

2. VIAKEN w gnieździe OBD i w USB M910q, zapłon ON, **silnik zgaszony**, MES
   zamknięty, moduł `obd` w BCM wyłączony. Kabel ma przełącznik pinów? Ustaw 7.
3. Uruchom:

   ```bash
   cd /opt/bcm && sudo .venv/bin/python tools/kline_sniffer.py --probe --port /dev/ttyUSB_kline
   ```

| Wynik | Co to znaczy |
|---|---|
| `Nie mogę otworzyć` | nie ma `/dev/ttyUSB_kline`: `lsusb` ma pokazać `0403:6001`. Inny numer? Podaj w teście port z `ls /dev/ttyUSB*` |
| `Zła prędkość adaptera` | wybrany jest port CP2102, nie VIAKEN |
| `[2/3] Echo … BRAK` | kabel bez 12 V albo zła masa: piny 16, 4, 5 |
| echo OK, wszędzie „cisza” | zapłon, pin 7, albo inny adres: podsłuch z §11.5 |
| „odpowiedział”, a na końcu blok `obd:` | działa, idź dalej |

   Na końcu test wypisuje też wartości z `obd.pids`: obroty, temperaturę,
   przebieg i resztę. Porównaj je z zegarami.

4. Zgaś i zapal silnik normalnie, żeby upewnić się, że podłączony adapter
   w niczym nie przeszkadza. Coś nie tak? Wypnij go i nie włączaj modułu.

### 11.3 Włączenie: błędy silnika

1. Zatrzymaj BCM i dopisz do `config/local.yaml` (§3.2):

   ```yaml
   obd:
     use_real_hardware: true
   ```

   Adres sterownika (16), szybkie budzenie i pierwsze kody parametrów są już
   w `config/bcm_config.yaml`, z Twojego nagrania MES z 27.12. Jeśli masz
   w `local.yaml` starsze `fast_init`, `ecu_address` albo `pids` w `obd:`
   lub `serial: kline:`, **usuń je**, bo mają pierwszeństwo.

   > `use_real_hardware: true` jest konieczne. Bez niego moduł pokazuje
   > zmyślone wartości z symulatora.
2. Uruchom BCM, Ustawienia → Moduły → `obd`, restart BCM.
3. Zapłon ON, do 30 s:

   ```bash
   sudo journalctl -u bcm-headunit -b | grep 'OBD:'
   ```

   Ma być `połączono ze sterownikiem`.
4. Ekran **Serwis** → **Odczytaj kody**. Okno pokazuje każdy kod z opisem po polsku:
   co jest nie tak, od czego zacząć i czy usterka jest teraz, czy była wcześniej.
   Kody `P1…` są kodami Fiata i nie mają tu opisu, pokaże go MES.

   **Skasuj błędy** → **Tak, skasuj** czyści wszystkie kody i od razu czyta je
   ponownie. Rób to przy zgaszonym silniku i włączonym zapłonie. Usterka, która
   nadal jest (np. zaślepiony EGR), wróci. W czasie jazdy kasowanie jest zablokowane.
5. Od tej chwili BCM bierze ze sterownika wszystko, co się da:

   | Co | Gdzie | Bez sterownika |
   |---|---|---|
   | temperatura silnika | ekran główny, Serwis, Osiągi, mały ekran | ze wskaźnika, jeśli go podłączysz |
   | dystans i prędkość jazdy | ekran podróży (A3) | GPS |
   | spalanie: teraz, średnie, zasięg | ekran podróży (A3), §11.5 F | dziennik tankowań |
   | obroty, doładowanie, prędkość, temp. dolotu, l/h | Osiągi (A7) | tylko prędkość z GPS |
   | czas 0–100 km/h | Osiągi (A7) | GPS |
   | tempomat i ustawiona prędkość | ekranik 2" | brak |

6. **Ostrzeżenia** (moduł `engine_watch`, włączony, rusza razem z `obd`), od 28.12.2026.
   BCM pokazuje popup i mówi, gdy coś trwa dłużej niż chwilę:

   | Ostrzeżenie | Kiedy |
   |---|---|
   | wysoka temperatura / przegrzanie | ponad 100 °C przez 30 s / ponad 105 °C |
   | silnik się nie dogrzewa | poniżej 70 °C po 20 min jazdy od 40 km/h (termostat) |
   | słabe ładowanie / za wysokie napięcie | poniżej 13 V przez minutę / ponad 15 V |
   | za niskie / za wysokie doładowanie | 0,3 bar różnicy od zadanego przez 4 s, tylko pod obciążeniem (zadane od 0,5 bar) |
   | ciśnienie paliwa poza normą | ponad 25% (i 80 bar) różnicy od zadanego, 5 odczytów z rzędu |
   | nowy błąd silnika | kod, którego wcześniej nie było |

   Kody, które auto ma przy pierwszym odczycie, i kody EGR (P0400–P0404) nie
   wywołują ostrzeżeń. Listę zmienisz w `config/local.yaml`
   (`engine_watch: ignore_codes:`), progi temperatury w `a1_gauges: coolant:`.
   **Wyłączenie jednego ostrzeżenia:** „Nie pokazuj więcej” na popupie albo ekran
   **Serwis** → **Ostrzeżenia**, tam też włączysz je z powrotem. BCM pamięta wybór
   po wyłączeniu auta. Przegrzania silnika nie da się wyłączyć.
   Ostrzeżenia „za mało powietrza w dolocie” już nie ma (od 31.12.2026): sterownik
   podaje masę zadaną i zmierzoną w różnych jednostkach (na biegu jałowym 280
   i 51,5), więc odzywało się na zdrowym silniku.
   To progi zdroworozsądkowe, nie dane Boscha: gdyby któreś ostrzeżenie
   odzywało się bez powodu, spisz jego treść i sytuację.
   Głos wyłącza przełącznik „komunikaty systemowe” w Ustawieniach.
7. **Przypomnienie o serwisie** (moduł `service_plan`, działa też bez `obd`):
   ekran **Serwis** → kafelek **Do serwisu**. Wpisz, przy jakim stanie licznika
   i ile miesięcy temu był olej z filtrami oraz rozrząd, i co ile mają być.
   Podpowiadane 15 000 km / 12 mies. i 120 000 km / 60 mies. to punkt wyjścia,
   ustaw swoje. BCM przypomni 1000 km albo 30 dni wcześniej, potem raz
   w tygodniu, a po terminie raz dziennie. Do liczenia kilometrów potrzebuje
   stanu licznika (A3 → **Licznik**), bez niego pilnuje samych miesięcy.

Kasuj błędy dopiero, gdy je spiszesz.

**Do sprawdzenia w aucie po aktualizacji z 27.12:**

- [ ] obroty i prędkość na Osiągach zgadzają się z zegarami;
- [ ] A3 na postoju, silnik ciepły: „Teraz” ok. 0,7 l/h;
- [ ] A3 w czasie jazdy: „Teraz” w l/100 km, dystans rośnie, także bez GPS;
- [ ] Serwis: „Skasuj błędy” przy zgaszonym silniku i włączonym zapłonie;
- [ ] A3 → **Licznik**: wpisany stan z zegarów, drugi raz po co najmniej 50 km.

### 11.4 Kiedy MES, a kiedy BCM

MES i moduł `obd` nie mogą rozmawiać naraz. Przed użyciem MES wyłącz moduł
`obd` i zrestartuj BCM albo wypnij jego kabel z OBD.

### 11.5 Kody parametrów z laptopa z Windowsem

Najważniejsze kody są już w BCM (tabela niżej), więc ten punkt jest potrzebny
tylko do kolejnych parametrów. **Nakładka K-Line** to małe okienko, które stoi obok MES i samo
zapisuje trzy rzeczy: rozmowę MES ze sterownikiem (z kabla VIAKEN), wartości
z ekranu MES i Twoje kliknięcia. Z tego na bieżąco liczy, które zapytanie i który
bajt to który parametr. Tylko słucha: nic nie wysyła do auta i niczego nie
zmienia w MES. Wystarcza jeden kabel.

**Co już mamy** (nagranie z 27.12.2026, wpisane do BCM; nakładka pokazuje je jako
`✓ mam`, a z zaznaczonym **Tylko brakujące** ukrywa):

| Parametr | Zapytanie | Wartość |
|---|---|---|
| Obroty silnika | `21 30` | 2 bajty |
| Temperatura silnika | `21 42` | 2 bajty x 0,1 − 273,1 |
| Temperatura powietrza | `21 41` | 2 bajty x 0,1 − 273,1 |
| Licznik przebiegu | `21 03` | 3 bajty x 0,1 |
| Przyciski tempomatu | `21 45` | drugi bajt: bit 5 włącznik, 2 „+”, 3 „−”, 4 RES |
| Prędkość | `21 44` | 2 bajty x 0,01 |
| Napięcie | `21 43` | 2 bajty x 0,0235 |
| Doładowanie | `21 3E` | 2 bajty, mbar bezwzględne; BCM pokazuje nadciśnienie w bar |
| Tempomat trzyma prędkość | `21 46` | drugi bajt, bit 1 |
| Ustawiona prędkość tempomatu | `21 5C` | 2 bajty x 0,01 |
| Paliwo na wtrysk | `21 61` | 2 bajty x 0,01 mg |
| Pedał hamulca, sprzęgło, włączona klima (klimę BCM czyta) | `21 45` | bity: hamulec (pierwszy bajt, bit 0), sprzęgło (drugi, bit 0), klima (drugi, bit 1) |

Pozostałe znalezione (ciśnienia paliwa, wtrysk, przepływ powietrza, pedał gazu) są
w `src/obd/mes_known.py`. **Ciśnienia oleju** ten sterownik nie podaje w barach,
MES ma tylko stan kontrolki.

**Czego się spodziewać** (z Twojej listy parametrów w MES):

| Parametr | W BCM |
|---|---|
| Temperatura silnika i powietrza, obroty, prędkość, napięcie, doładowanie, dawka paliwa | już w BCM |
| Pedał gazu | kod znany, BCM go nie czyta |
| Tempomat, ustawiona prędkość | już w BCM; pokazuje je dziś tylko ekranik 2" (§18) |
| Licznik przebiegu | już w BCM; bierze **tylko przyrost**, patrz E |
| Klasy wtryskiwaczy i korekty wtrysku | nakładka je zapisze, jeśli MES coś pokaże; BCM ich nie używa |
| Zakładka Testy | polecenia trafiają do raportu do wglądu, BCM ich nie wysyła |

#### A. Przygotowanie (raz, w domu, z internetem)

1. Zainstaluj **USBPcap**: ze strony desowin.org/usbpcap albo razem
   z Wiresharkiem („Install USBPcap” w instalatorze). **Uruchom laptopa
   ponownie.**
2. Zainstaluj **Python** 3.11 lub nowszy z python.org (zwykła instalacja,
   ustawienia domyślne).
3. Rozpakuj `nakladka-mes.zip` (dostałeś go w wątku) np. do `C:\nakladka-mes`.
   To samo jest w repo, w folderze `tools`.
4. Uruchom dwuklikiem `tools\nakladka_mes.bat`. Windows zapyta o uprawnienia
   administratora (potrzebuje ich USBPcap): **Tak**. Pierwsze uruchomienie
   pobiera dodatki, około minuty. Ma się otworzyć okienko „Nakładka K-Line”.
5. Sprawdź, że MES łączy się z autem kablem VIAKEN tak jak zwykle.

#### B. Zbieranie (przy aucie)

Zacznij na **zimnym silniku**, żeby temperatura miała się jak zmieniać.

1. Zapłon ON, kabel w OBD i w laptopie. Uruchom `nakladka_mes.bat`, **potem**
   połącz MES ze sterownikiem i otwórz **Parametry (F4)**. Okienko postaw obok
   MES. Okno MES nie może być zminimalizowane.
2. U góry okienka mają być dwa zielone wiersze:

   | Wiersz | Dobrze | Źle |
   |---|---|---|
   | Kabel | `słyszę MES` | `czekam…`: MES niepołączony. `brak USBPcap`: krok A1 |
   | Ekran | `czytam 1 wartości z okna` albo `z obrazu` | `nie widzę parametrów`: patrz C |

3. W MES zaznacz **jeden** parametr. Kliknięcie w MES zaznacza go też
   w okienku. Poczekaj, aż w kolumnie **Wynik** pojawi się `✓ pewne`
   (komputer wyda dźwięk). Odznacz i weź następny.
4. Parametr musi się w tym czasie zmieniać:

   | Parametr | Co robić |
   |---|---|
   | Obroty, dawka, doładowanie, pedał | silnik pracuje, kilka razy powoli dodaj gazu na postoju |
   | Temperatura silnika | zostaw zaznaczoną, aż przejdzie kilkanaście stopni |
   | Hamulec, sprzęgło, przyciski tempomatu | naciśnij i puść 3–4 razy, po około 3 sekundy |
   | Napięcie | włącz i wyłącz światła, ogrzewanie szyby |
   | Prędkość, ustawiona prędkość tempomatu | jazda; **laptopa obsługuje pasażer** |
   | Licznik przebiegu | nic, wystarczy stała wartość |

5. Zamknij okienko. Raport zapisuje się sam.

Zaczynaj od: temperatura silnika, licznik przebiegu, obroty, tempomat, ustawiona
prędkość tempomatu, prędkość, napięcie, ciśnienie doładowania.

| Wynik | Co to znaczy |
|---|---|
| `✓ pewne` | zapytanie, bajt i skala znalezione |
| `sprawdź` | coś pasuje, ale za mało zmian; pod listą jest powód |
| `jest pytanie` | wiadomo, o co MES pyta, nie wiadomo jeszcze, który to bajt |
| `szukam` | za mało danych albo zaznaczonych jest kilka parametrów naraz |

#### C. Gdy nakładka nie czyta wartości z MES

Sama sprawdza wszystkie okna MES i trzy sposoby: tekst z okna, obraz okna, obraz
z ekranu. Jeśli wiersz **Ekran** dalej jest czerwony:

- **Wskaż listę**: kliknij ten przycisk, ekran się przyciemni. Przeciągnij myszką
  od lewego górnego do prawego dolnego rogu tabeli, razem z kolumną wartości.
  Potem nie zasłaniaj tego miejsca i nie przesuwaj okna MES. Esc anuluje,
  **Szukaj sam** wraca do szukania;
- powiększ okno MES tak, żeby było widać nazwy i wartości;
- wpisuj sam: wybierz w okienku ten sam parametr co w MES, wpisz wartość, którą
  widzisz, Enter. Pięć różnych wartości wystarcza; dla przycisków wpisuj to, co
  pokazuje MES (np. `ZAŁ`, `WYŁ`), na zmianę co najmniej 4 razy. Wpisuj, gdy
  wartość stoi w miejscu;
- pomyłka? **Skasuj** usuwa wartości wybranego parametru.

Kabel jest nagrywany niezależnie od tego.

#### D. Wpisanie do BCM

Przycisk **Folder z zapisem** otwiera `nakladka-mes` w Twoim katalogu:

| Plik | Co w nim jest |
|---|---|
| `mes-….txt` | raport z gotowym blokiem `pids:` |
| `mes-….jsonl` | całe nagranie |
| `mes-…-ekran.txt` i `.png` | co nakładka widziała na ekranie |

**Coś nie wyszło?** Wyślij mi te pliki w wątku. Raport da się też policzyć
ponownie na BCM: `cd /opt/bcm && .venv/bin/python tools/mes_overlay.py --raport /tmp/mes-….jsonl`.

Blok `pids:` z raportu wklej do `config/local.yaml`, do istniejącego `obd:`:

```yaml
obd:
  use_real_hardware: true
  pids:
    - {topic: obd.rpm,          id: 0x0B, pos: 0, bytes: 2, scale: 0.25}
    - {topic: obd.coolant_temp, id: 0x08, pos: 0, bytes: 1, offset: -40}
    - {topic: obd.odometer,     id: 0x52, pos: 1, bytes: 3}
    - {topic: vehicle.cruise,   id: 0x21, pos: 3, bit: 4}
```

Numery w przykładzie są zmyślone. Twoja lista `pids:` w `local.yaml` zastępuje
całą listę z `bcm_config.yaml`, więc przepisz też stamtąd to, co chcesz zachować
(albo wyślij mi raport, a dopiszę nowe kody na stałe). Wiersze z `#` na początku sprawdź i odkomentuj
sam. MES ma kilka pozycji tempomatu: do `vehicle.cruise` wybierz tę, która mówi,
że tempomat **teraz trzyma prędkość**, nie sam przycisk.

Potem przełóż kabel do M910q, §11.2 i §11.3. Porównaj temperaturę i obroty
z zegarami. Pełna lista nazw i jednostek: [`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) §5.1.

#### E. Przebieg ze sterownika

Licznik w sterowniku pokazuje trochę inną liczbę niż zegary, a w czasie jazdy
**co 4 km cofa się o 4 km** (nagranie z 27.12: po 262207,9 przychodzi 262204,0).
Dogania prawdziwy stan później, najpewniej po ponownym włączeniu zapłonu. Do
30.12.2026 BCM gubił przez to kilometry; teraz to prostuje, także we wcześniejszych
zapisach. BCM nie wyświetla tej liczby, tylko dodaje jej **przyrost** do stanu,
który wpisałeś:

1. Wpis `obd.odometer` w `pids:`, moduł `fuel_log` włączony (jest domyślnie).
2. Ekran podróży (A3) → **Licznik** → wpisz stan z zegarów.
3. Po co najmniej 50 km wpisz stan jeszcze raz. BCM policzy z tego poprawkę
   (np. przez rozmiar kół) i odtąd ją stosuje. Im więcej km między wpisami,
   tym dokładniejsza: przy 50 km sam zaokrąglony licznik to do 2% błędu.

Przyrost ze sterownika zastępuje GPS w spalaniu, w kilometrach od tankowania
i w szacowanym stanie licznika. Działa też bez sygnału GPS. Gdy kabel jest
wyjęty, liczy GPS.

#### F. Spalanie ze sterownika

Sterownik podaje, ile miligramów paliwa idzie na jeden wtrysk. Razem z obrotami
daje to litry na godzinę, a z prędkością litry na 100 km. Nic nie włączasz:
wystarczy działający moduł `obd`.

- **Teraz** (A3): l/100 km w czasie jazdy, l/h na postoju, `—` bez sterownika.
- **Średnie** tej jazdy (A3): po pierwszym kilometrze ze sterownika, wcześniej
  z dziennika tankowań.
- **Dziennik tankowań**: po 20 km ze sterownikiem pokazuje spalanie z podpisem
  „sterownik”, zanim zbierzesz dwa tankowania do pełna. „Od pełna” i zasięg
  liczą prawdziwe litry z tej jazdy, a nie średnią.
- **Styl jazdy** (A3): ze spalania z ostatnich ok. 30 s jazdy: do 5 l/100 km eko,
  do 7 normalny, do 10 dynamiczny, wyżej sportowy. Na postoju zostaje ostatni.
- **Cztery duże kafelki** (A3, zakładka „Tankowania”), od 28.12.2026:
  - *chwilowe*: to samo co „Teraz”;
  - *ostatnie 100 km*: średnia z ostatnich 100 km ze sterownikiem. Pojawia się,
    gdy tyle się uzbiera (także z kilku jazd). Wcześniej kafelek pisze, ile już ma;
  - *od tankowania*: średnia, kilometry i litry od ostatniego wpisu
    **Zatankowano**, także częściowego. Pierwszy wynik po 5 km.
  - *klimatyzacja*: o ile więcej pali z klimą, przy tej samej prędkości. Liczy
    tylko ciepły silnik (od 70 °C) i potrzebuje co najmniej 20 km z klimą i 20 km
    bez niej przy podobnych prędkościach. Wcześniej pokazuje, ile już ma.
- **Historia jazd**: litry każdej jazdy, którą sterownik widział.

- **Paliwo w baku**: pojemność baku minus litry ze sterownika od ostatniego
  tankowania **do pełna**, plus tankowania częściowe. Liczy też postój
  z włączonym silnikiem. Średnie spalanie zastępuje sterownik tylko na odcinkach,
  których nie widział. Bez wpisu „do pełna” BCM nie wie, od czego liczyć.

Dawka to wyliczenie sterownika, nie przepływomierz, więc może się
od prawdy trochę różnić. Poprawia ją dystrybutor: po **dwóch tankowaniach do
pełna** wpisanych na A3 BCM porówna litry i sam ustawi poprawkę. Do tego czasu
traktuj wynik jako przybliżony. Wpisane wcześniej w `local.yaml` własne `pids:`
zastępują całą listę. Usuń je, żeby dostać wpis `obd.injector_qty`, a także
klimatyzację i wartości zadane dla ostrzeżeń.

#### G. Zapas: nagranie Wiresharkiem

Gdyby nakładka nie ruszyła na Twoim laptopie:

1. Wireshark, na liście `USBPcap1`, `USBPcap2`… Kliknij zębatkę i znajdź ten,
   który ma **USB Serial Converter** albo **USB Serial Port (COM…)**. Odznacz
   „Capture from all devices connected” i zaznacz tylko kabel.
2. Włącz nagrywanie, połącz MES, zaznacz parametry, w MES włącz zapis do CSV
   (zwykle **F10**), 10–15 minut zmieniaj obroty i resztę.
3. Zapisz `nagranie.pcapng` i CSV. Wyślij mi oba albo policz na BCM:

```bash
cd /opt/bcm && .venv/bin/python tools/kline_sniffer.py --usb /tmp/nagranie.pcapng --csv /tmp/mes.csv --log /tmp/kline.txt
```

**Co jest sprawdzone:** nakładka działa na prawdziwym Windowsie z udawanym MES
i udawanym kablem: oba sposoby czytania ekranu, kliknięcia, wynik i instalacja
z pliku .bat. Z Twoim MES, kablem i sterownikiem jeszcze nie. Najmniej pewne jest,
czy MES oddaje wartości prosto z okna; po to jest czytanie z obrazu i wpisywanie.

### 11.6 Własny moduł zamiast kabla (opcja)

Moduł FT232RL (zworka 5 V) i kostka L9637D na przejściówce SO-8:

| L9637D | Dokąd |
|---|---|
| 1 RX | RXD modułu FT232RL |
| 2 LO | wolne |
| 3 VCC | 5 V z FT232RL, 100 nF do masy przy kostce |
| 4 TX | TXD modułu FT232RL |
| 5 GND | GND FT232RL i OBD pin 4/5 |
| 6 K | OBD **pin 7**; z tego punktu 510 Ω 0,5 W do +12 V |
| 7 VS | OBD **pin 16** przez 1N4007 (pasek do kostki) |
| 8 LI | wolne; potwierdź z kartą układu |

Na przewodzie z pinu 16 daj bezpiecznik 1 A. Przed wpięciem zmierz: pin 16 ma
12 V, piny 4 i 5 to masa.

---

## 12. Wzmacniacz TDA7850

**Co da:** cztery kanały prosto z BCM, fader i wyrównanie czasowe bez radia JVC.

1. **Radiator** przykręcony do układu, z pastą. Profil 90 × 27 mm bez wentylatora
   szacuję tylko na cichą i średnią głośność. Przy głośnej muzyce po 10 minutach
   dotknij: jeśli parzy, dołóż wentylator.
2. **Zasilanie bez bufora:** +12 V z akumulatora → **bezpiecznik 20 A tuż przy
   akumulatorze** → przekaźnik 30 A → „+” płytki, przewód 4–6 mm². Masa takim
   samym przewodem do punktu masy M910q.
3. **Włączanie razem z BCM:** cewka przekaźnika na +12 V po zapłonie przez 1 A
   i styk modułu przekaźnika 5 V zasilanego z portu USB M910q. Dioda 1N4007
   równolegle do cewki, pasek do plusa.
4. **Sygnał:** Sound Blaster **FRONT** → wejście przednich, **REAR** → wejście
   tylnych.
5. **Głośniki** przez przejściówkę ISO:

   | ISO B | Głośnik |
   |---|---|
   | 1 / 2 | tył prawy + / − |
   | 3 / 4 | przód prawy + / − |
   | 5 / 6 | przód lewy + / − |
   | 7 / 8 | tył lewy + / − |

   Sprawdź każdą parę baterią 1,5 V (klik, membrana w przód = dobry plus).
   **Żaden przewód głośnika nie może dotykać masy** ani innego kanału.
6. **Najpierw** Audio → Głośność → „Tryb pracy wyjścia” → **Wzmacniacz TDA** →
   Przełącz. **Dopiero potem** daj wzmacniaczowi prąd.
7. Audio → Scena: tył **Lustro**, DTA **Wył.**. Graj cicho i sprawdź fader
   (przód/tył) i balans (lewo/prawo). Po teście ustaw po swojemu.

| Objaw | Przyczyna |
|---|---|
| fader zablokowany | tryb dalej JVC (AUX) |
| fader działa odwrotnie | zamień wtyki FRONT i REAR |
| kanał milknie | zwarcie głośnika do masy |
| pisk zmienny z obrotami | masa wzmacniacza w innym punkcie niż masa M910q |

---

## 13. Ekran 10,1"

1. **Przed wymianą:** Ustawienia → Ekran → **Przywróć domyślne**.
2. Podłącz obraz i USB dotyku.
3. Raz uruchom, inaczej dotyk nie trafi w obraz:

   ```bash
   cd /opt/bcm && sudo config/scripts/setup-x86.sh
   ```

   ```bash
   sudo reboot
   ```

4. Ustawienia → Ekran ma pokazać **1540×720 (10,1")**, a Android Auto tryb
   **Szeroki**.
5. Dotyk obok palca: `cat /tmp/bcm-xinput.log` ma zawierać `Touch mapped`.

Obudowa: `cad/headunit_mount/SKLADANIE.md` i `cad/headunit_mount/FORNIR.md`.

---

## 14. Modem LTE

*Opis z 31 grudnia 2026, dla Twojego modemu **Huawei E3372h-153**.*

**Co da:** internet w BCM bez telefonu, łączony sam po każdym starcie auta,
a do tego SMS-y po stłuczce (§17) i pozycje do Traccara (§16).

> **Działa tylko, gdy BCM ma prąd.** Na postoju z wyłączonym BCM modem niczego
> nie wyśle, więc alarmu na postoju nie zastąpi.

Twój modem pracuje w trybie „stick”: nie ma strony WWW ani adresu
`192.168.8.1`. Zaraz po wpięciu udaje pendrive (`12d1:14fe`), a po chwili
przełącza się w modem (`12d1:1506`). Tak ma być. Simlocka nie ma (sprawdzone
31 grudnia: `^CARDLOCK: 2`), więc karta może być z dowolnej sieci.

### Uruchomienie

1. Karta do BCM jest z **Orange** i nie ma PIN-u, więc nic z nią nie rób. Inną
   kartę włóż najpierw do telefonu i wyłącz jej PIN, inaczej modem się nie połączy.
2. Karta do modemu, modem do M910q. Na czas instalacji BCM musi mieć internet
   (Wi-Fi albo telefon).
3. Zaktualizuj BCM (§3.1) i uruchom skrypt:

   ```bash
   sudo bash /opt/bcm/config/scripts/bcm-lte-setup.sh --operator orange
   ```

   Wpisze to w `/etc/bcm/lte.conf`: APN, użytkownik i hasło `internet`,
   logowanie PAP. Inna sieć: `play`, `plus`, `t-mobile` albo `--apn NAZWA`,
   a gdy wymaga, także `--user` i `--pass`.
4. Skrypt na końcu sam sprawdza całość. Ma być `internet działa`.
5. Zrestartuj M910q, odczekaj dwie minuty i sprawdź jeszcze raz:

   ```bash
   sudo bash /opt/bcm/config/scripts/bcm-lte-setup.sh --check
   ```

### Gdy nie działa

`--check` nazywa przyczynę:

| Napis | Co zrobić |
|---|---|
| `udaje pendrive` | wyjmij modem i wepnij ponownie, najlepiej wprost do M910q, nie przez hub |
| `ModemManager nie widzi modemu` | odczekaj minutę i powtórz |
| `SIMLOCK` | dotyczy innego modemu, Twój blokady nie ma |
| `brak karty SIM` | wyjmij modem, włóż kartę do oporu właściwą stroną, wepnij modem ponownie |
| `włączony PIN` | wyłącz PIN w telefonie |
| `sieć odrzuca tę kartę` | karta nieaktywna albo bez pakietu danych |
| `nie dostał adresu` | zły APN: uruchom skrypt z właściwym `--operator` |

Log łączenia: `sudo journalctl -t bcm-lte -b`.

### SMS-y przez modem

Moduł `modem_agent` jest włączony w konfiguracji auta. Ustawienia → wiersz
**„SMS przez modem”** ma pokazać `działa` i zasięg.

1. Ustawienia → Moduły: włącz `crash_detect` i `crash_sms`, zrestartuj BCM.
   Nic groźnego: po stłuczce obowiązuje tryb próbny (§17).
2. Ustawienia → „SMS po stłuczce”: wpisz odbiorców.
3. **Wyślij testowy SMS** i sprawdź, czy doszedł (ten jest prawdziwy). Karta musi
   pozwalać na SMS-y, a karty tylko do internetu często ich nie wysyłają.
4. Nie doszedł: `sudo journalctl -u bcm-headunit -b | grep -i modem_agent`.
   Ręczna próba z pominięciem BCM (wstaw swój numer):

   ```bash
   sudo mmcli -m any --messaging-create-sms='number="+48XXXXXXXXX",text="test"'
   sudo mmcli -m any --messaging-list-sms      # numer SMS-a na końcu ścieżki
   sudo mmcli -s NUMER --send
   ```

Na Twoim modemie nie było to jeszcze sprawdzane. Dopóki testowy SMS nie
przejdzie, BCM i tak trzyma SMS-y po stłuczce w trybie próbnym.

**Masz stare wpisy telefonu?** Jeśli w `config/local.yaml` (§3.2), w bloku
`modules`, jest `car_phone`, `car_phone_hotspot`, `phone_sensors` albo
`car_phone_agent` z `true`, usuń je. To samo z `modem_agent: false`.

### Co ma pierwszeństwo

Wi-Fi, potem telefon po USB, potem **modem**, potem telefon po Bluetooth,
na końcu Ethernet. Żeby Ethernet i łącza bez internetu nie blokowały modemu,
musi być raz uruchomiony `config/scripts/bcm-net-auto.sh`.

### Porty: K-Line i GPS

Modem dokłada dwa porty i może zająć `/dev/ttyUSB0`, pod którym w aucie był
K-Line. Skrypt daje modemowi nazwy `/dev/ttyBCM_LTE…`, dokłada brakującą regułę
`/dev/ttyUSB_kline` i pilnuje, by ModemManager nie ruszał K-Line, GPS i Arduino.

Jeśli `--check` wypisze, że `config/local.yaml` używa `/dev/ttyUSB0`, popraw to
(§3.2): K-Line na `/dev/ttyUSB_kline`, GPS na `auto`.

---

## 15. Internet i klucze usług

Ustawienia → **Internet i usługi** → **Test**.

| Klucz w `/etc/bcm/bcm.env` | Do czego |
|---|---|
| `BCM_OWM_API_KEY` | pogoda, ostrzeżenia, wyszukiwanie celu |
| `BCM_ORS_API_KEY` | trasy |
| `BCM_TOMTOM_API_KEY` | korki i utrudnienia |
| `BCM_TAVILY_API_KEY` | szukanie w sieci przez „Hej Alfa” (§15A), nieobowiązkowy |

```bash
sudo nano /etc/bcm/bcm.env
```

Linia `NAZWA=wartość`, bez komentarza za wartością. Potem restart BCM. „błąd 401”
= zły albo świeżo założony klucz (OpenWeatherMap potrafi ruszyć po 2 h). „klucz:
nie” = linia zakomentowana.

---

## 15A. Asystent „Hej Alfa”

Mówisz „Hej Alfa” i od razu polecenie, albo robisz przerwę i czekasz na dymek
„Słucham…”. Odpowiedź słychać i widać w dymku. Czerwony przycisk
na dymku przerywa słuchanie, szukanie albo czytanie odpowiedzi. Na czas słuchania muzyka cichnie.

**Działa bez internetu:**

| Co | Przykłady |
|---|---|
| Fotele | „włącz grzanie foteli”, „grzanie pasażera na trzy”, „chłodzenie oparcia”, „wyłącz fotele”, „zimno mi”, „zwiększ grzanie”, „zmniejsz wentylację”, „jak ustawione są fotele”. Bez sterownika do wypróbowania w symulacji: `FOTELE.md` |
| Muzyka | „ścisz”, „głośniej”, „wycisz”, „następny utwór”, „pauza” |
| Ekrany | „włącz” / „pokaż” / „otwórz” / „przejdź do”: ekran główny, nawigacja, planowanie tras, pogoda, serwis (dane auta), telefon, osiągi, nagrania, ustawienia |
| Auto | „jaki masz przebieg”, „ile spaliłem”, „kiedy tankowałem”, „jakie doładowanie”, „jaka temperatura silnika”, „jaki mam zasięg”, „jakie jest spalanie”, „czy są błędy”, „kiedy serwis”, „która godzina” |

**Potrzebuje internetu:** pogoda („czy jutro będzie padać”, „pogoda w Krakowie”),
trasy („prowadź do Gdańska”, „ile zostało do celu”, „anuluj trasę”) i pytania
ogólne („jak wysoki jest Giewont”). Trasa pojawia się w planerze BCM. Nawigacji
w Android Auto BCM uruchomić nie może.

Spalanie i droga do miejscowości, bez ustawiania trasy: „ile spalę do Chorzowa”,
„ile spalę do Chorzowa i z powrotem”, „ile kilometrów z Katowic do Krakowa”,
„ile spaliłem ostatnio do Chorzowa”. BCM bierze drogę z planera, średnie
spalanie i cenę z dziennika tankowań, a ostatni przejazd z zapisanych jazd GPS
(koniec do 7 km od środka miasta).

Przebieg podaje taki jak na zegarach: ostatni wpisany stan licznika plus
kilometry ze sterownika (§11.5 E). Bez żadnego wpisu mówi liczbę ze sterownika,
która może odstawać o kilka lub więcej kilometrów.

Na inne pytania o Twoje auto („jaki masz silnik”) odpowiada Bielik, tylko
z danych auta. Takie pytania nie idą do internetu.

**Celowo nie potrafi:** zamków, bagażnika, alarmu, 112, kasowania błędów.

### Włączenie

1. W domu, na Wi-Fi, zaktualizuj BCM (§3.1).
2. Jedno polecenie robi resztę: pyta o klucz Tavily (niżej, można pominąć),
   pobiera rozpoznawanie mowy i Bielika, włącza moduł i restartuje BCM.

   ```bash
   sudo bash /opt/bcm/config/scripts/setup-voice-assistant.sh
   ```

   Potrwa około 15 minut. Bez Bielika: dopisz na końcu `--without-bielik`.
3. Powiedz „Hej Alfa, która godzina”, najpierw przy wyłączonej muzyce.

Wyłączenie: Ustawienia → Moduły → `voice_assistant`. Powtórne uruchomienie
skryptu niczego nie psuje, a przerwane pobieranie idzie dalej.

### Klucz do szukania w sieci (zalecany, darmowy)

BCM pyta wyszukiwarkę Tavily, a gdy ta odmówi, polską Wikipedię. Bez klucza
Tavily ma mały limit na adres IP, wspólny dla wielu osób w sieci komórkowej.

1. Załóż konto na <https://app.tavily.com>. Darmowy plan to 1000 szukań
   miesięcznie i nie wymaga karty, więc nic nie naliczy.
2. Skopiuj klucz `tvly-…` i wklej, gdy skrypt o niego zapyta.

Z auta wychodzi samo zapisane pytanie, nigdy nagranie.

### Bielik (nieobowiązkowy)

Polski model językowy 1.5B na Twoim komputerze: gawędzi, opowiada dowcipy
i streszcza znalezione strony, gdy wyszukiwarka nie poda gotowej odpowiedzi.

Instaluje go skrypt z „Włączenia”, a osobno:
`sudo bash /opt/bcm/config/scripts/install-bielik.sh`

- Pobiera 1,7 GB i buduje program (kilkanaście minut).
- Zajmuje ok. 2 GB RAM, u Ciebie 28.12 przy Android Auto wolne było 5,8 GB.
- Dostaje tylko czas procesora, którego nie chce nikt inny, ale dzieli pamięć
  z Android Auto. Jeśli po instalacji muzyka się zacina:
  `sudo systemctl disable --now bcm-bielik`
- Fakty z samej pamięci myli, dlatego BCM najpierw szuka w sieci. Bez internetu
  traktuj jego odpowiedzi jak pogawędkę.

### Gdy nie działa

| Objaw | Co zrobić |
|---|---|
| Brak reakcji na „Hej Alfa” | `journalctl -u bcm-headunit \| grep assistant`. Ma być „Speech recognition ready” |
| „Speech recognition ready” jest, reakcji brak | sprawdź mikrofon asystentem Google w Android Auto; jeśli też nie słyszy, problem jest w mikrofonie |
| Reaguje tylko przy cichej muzyce | normalne przy głośnej: mikrofon słyszy też głośniki. Mów bliżej albo najpierw ścisz pokrętłem |
| Odzywa się sam | napisz mi, co wtedy było słychać |
| „Wyszukiwarka teraz nie odpowiada” | limit bez klucza, dopisz klucz Tavily |
| Muzyka zacina się po włączeniu | wyłącz `voice_assistant` i sprawdź, czy przeszło: mikrofon i głośniki są na jednej karcie USB |

---

## 16. Traccar: pozycja auta na serwerze

Moduł jest włączony, ale nic nie robi bez dwóch wpisów. Pozycje z modułu GPS
(§10) wysyła BCM przez modem LTE (§14): co 30 s, gdy BCM działa. Po wyłączeniu
BCM na mapie zostaje ostatni punkt.

1. Postaw serwer i dodaj urządzenie: [`TRACCAR_SERWER.md`](TRACCAR_SERWER.md) §2–§6.
2. W `/etc/bcm/bcm.env`: `BCM_TRACCAR_DEVICE_ID=…` (identyfikator z Traccara).
3. W `config/local.yaml`:

   ```yaml
   traccar:
     url: https://DOMENA/traccar-gps/
   ```

4. Restart BCM.
5. Ustawienia → „Traccar” → **Wyślij pozycję teraz**.

---

## 17. Stłuczka, SMS, 112, alarm na postoju

*Opis z 31 grudnia 2026: bez telefonu w aucie.*

Kod jest gotowy, ale wszystko jest wyłączone, a wykrywanie stłuczki wyłączyłeś
sam. Najpierw muszą działać GPS (§10) i internet z modemu (§14). Potem po kolei:

| Krok | Co | Jak |
|---|---|---|
| 1 | `crash_detect` i `crash_sms` | Ustawienia → Moduły, restart BCM |
| 2 | testowy SMS | wpisz odbiorców, „Wyślij testowy SMS” (§14) |
| 3 | jazda próbna przez kilka dni | tryb próbny jest domyślny: okno się pokaże, SMS nie wyjdzie |
| 4 | prawdziwe SMS-y | w `config/local.yaml` (§3.2) `dry_run: false`, blok niżej, i restart |
| 5 | `call112`, nieobowiązkowo | dzwoni Twój główny telefon przez Bluetooth; wpisz **numer zaufanej osoby** jako testowy |

```yaml
crash_detection:
  sms:
    dry_run: false
```

Prawdziwy SMS po stłuczce wychodzi tylko wtedy, gdy testowy doszedł w ostatnich
30 dniach.

**Co zobaczysz:** okno „MOŻLIWY WYPADEK” na cały ekran główny, także na Android
Auto. Odlicza, a dużym przyciskiem **ANULUJ** albo **Wyślij teraz** sterujesz
dotykiem. Bez reakcji SMS z pozycją wychodzi sam.

**Co się zmieniło bez telefonu:**

- Stłuczkę widać tylko po GPS, mniej więcej od 45 km/h. Słabszych uderzeń BCM
  nie zauważy.
- Ostre hamowanie do zera wygląda dla GPS tak samo, więc okno czasem pokaże się
  bez powodu. Wtedy ANULUJ. Samo odwoła się
  tylko wtedy, gdy auto się nie zatrzymało i jedzie ponad 25 km/h przez 10 s. Po
  zatrzymaniu ruszenie niczego nie odwołuje: masz 45 s na ANULUJ
  (`crash_detection.sms.countdown_sec`, 15–120).
  Jeśli wolisz same zapisy, bez SMS-ów: `crash_detection.sms.allow_gps: false`.
- SMS wysyła BCM. Jeśli uderzenie odetnie mu prąd, SMS nie wyjdzie.

**Czego bez telefonu nie będzie:** alarmu na postoju (`parking_guard`), zdjęć
kabiny (`cabin_watch`) i budzenia auta z telefonu w kabinie. Potrzebują własnej
baterii, czujników i kamery. Zostaw je wyłączone.

> **Nigdy nie testuj prawdziwym 112.** Tryb testowy jest domyślny i ma zostać,
> dopóki nie przejdą wszystkie próby.

---

## 18. Ekranik 2" w zegarach (ESP32)

Stan z 2026-12-28: program jest gotowy, płytki i panelu jeszcze nie ma, więc
**na prawdziwym sprzęcie nic nie było sprawdzane**. Widoki da się obejrzeć bez
płytki: `make -C arduino esp32_cluster-preview` zapisuje je jako PNG
w `arduino/build/esp32_cluster-test/`.

**Części:** ESP32-S3 **N16R8** (z 8 MB PSRAM, bez niej ekran zostanie ciemny),
przetwornica 5 V, do 10 × PC817 z 4,7 kΩ oraz panel i drobiazgi z listy
„Panel w oryginalnej obudowie” niżej.

1. Zamontuj panel i połącz go z ESP32 według „Panel w oryginalnej obudowie”.
2. Kabel w **natywne** gniazdo USB-C płytki (podpisane „USB”, nie „COM”), potem reguła:

   ```bash
   cd /opt/bcm
   sudo cp config/udev/99-bcm-esp32-display.rules /etc/udev/rules.d/
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ls -l /dev/ttyACM_display
   ```

3. Zatrzymaj BCM (trzyma port) i wgraj program:

   ```bash
   sudo systemctl stop bcm-ignition-watcher bcm-headunit
   make -C arduino esp32_cluster-upload PORT=/dev/ttyACM_display
   sudo reboot
   ```

   Po wgraniu, bez BCM, na ekraniku ma być „Czekam na radio”.
4. Ustawienia → Moduły → `esp32_display`, restart BCM. W kilka sekund ma się
   pojawić widok „Auto” z zegarem.
5. Guzik na manetce: krótko = następny widok, przytrzymany 0,7 s = następny
   główny ekran. Otwartą kartę krótkie naciśnięcie najpierw zamyka.
6. Sygnały z auta (drzwi, ręczny, maska) dodaj na końcu:
   [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §11.1, piny te same co dla
   wersji 1,8". Każdy przewód najpierw zmierz.

| Widok | Co pokazuje | Skąd |
|---|---|---|
| Auto | spalanie chwilowe, silnik, zasięg, na zewnątrz, styl jazdy | K-Line, dziennik tankowań, pogoda |
| Nawigacja | strzałka, metry, ulica | Android Auto po przebudowie autoapp |
| Muzyka | tytuł, wykonawca, postęp | telefon albo odtwarzacz BCM |
| Spalanie | chwilowe, trasa, ostatnie 100 km, od tankowania, zasięg | K-Line |
| Silnik | temperatura, doładowanie, akumulator | K-Line |
| Prędkość | prędkość, obroty, bieg, kierunek, ostatnie 0–100 | K-Line, bez niego GPS |

Kreska zamiast liczby = nikt tego teraz nie mierzy.

| Objaw | Co zrobić |
|---|---|
| Barwy jak na negatywie | w `esp32_cluster.ino` zmień `PANEL_INVERT` na 0 i wgraj |
| Czerwony i niebieski zamienione | `PANEL_BGR` na 1 |
| Obraz do góry nogami | `PANEL_FLIP` na 1 |
| Śnieżenie, przekłamane linie | skróć przewody panelu (do 10 cm) albo zmień `SPI_HZ` na 20000000 |
| Ekran ciemny | sprawdź tranzystor podświetlenia; `make` buduje z PSRAM, w Arduino IDE ustaw „PSRAM: OPI PSRAM” |
| Ciągle „Czekam na radio” | czy jest `/dev/ttyACM_display` i włączony moduł `esp32_display` |

Własne 5 V dla płytki? Przetnij żyłę + w kablu USB.

Masz panel 1,8" ST7735? Starszy program `esp32_display` nadal działa, ma tylko
muzykę, tempomat i drzwi.

### Panel w oryginalnej obudowie

Oryginalna obudowa z zegarów zostaje. W środku ma 51 × 35 mm i przewężenie
pośrodku, a okienko ma 30 × 39 mm. Zwykły moduł 2" z płytką (58 × 35 mm) nie
wejdzie, wejdzie sam panel: 34,6 × 47,8 × 2 mm.

**Kup:**

| Część | Na co uważać |
|---|---|
| Panel **ER-TFT020-3** (buydisplay.com), bez dotyku | ER-TFT020-2 ma taśmę lutowaną; wersja z dotykiem jest za szeroka |
| Przejściówka FPC **14 pin, 0,5 mm** na DIP 2,54 mm | z wlutowanym gniazdem |
| MOSFET N sterowany z 3,3 V, np. AO3400 na płytce | nie IRFZ44N, ten potrzebuje 10 V |
| Rezystory 47 Ω 0,25 W i 10 kΩ | |
| Kondensatory 100 nF i 10 µF | |

**Dopasuj obudowę, zanim włożysz szkło:**

1. Wyjmij z obudowy wszystko, co się da, i wytnij z tektury 35 × 48 mm.
2. Szlifuj przewężenie po trochu z obu stron, papierem 120, potem 240, i co
   chwilę przymierzaj tekturę. Ma wejść do okienka bez wyginania.
3. Nie ruszaj ścianki z okienkiem ani miejsc, w których siedzą blaszki
   mocujące: one trzymają obudowę w desce.
4. Wydmuchaj pył. Panel ma wejść lekko; jeśli trzeba go wciskać, szlifuj dalej.

**Połącz na stole.** Numery to piny taśmy panelu:

| Pin taśmy | Nazwa | Dokąd |
|---|---|---|
| 1, 14 | NC | nigdzie |
| 2, 5, 13 | GND | GND |
| 3 | LED− | dren (D) MOSFET-a |
| 4 | LED+ | przez 47 Ω do **5 V** |
| 6 | RESET | GPIO 14 |
| 7 | RS (DC) | GPIO 13 |
| 8 | SDA (MOSI) | GPIO 11 |
| 9 | SCK | GPIO 12 |
| 10, 11 | VDD, IOVDD | **3V3**, nigdy 5 V |
| 12 | CS | GPIO 10 |

MOSFET: bramka (G) do GPIO 21 i przez 10 kΩ do GND, źródło (S) do GND.
Kondensatory 100 nF i 10 µF między 3V3 a GND, tuż przy przejściówce.

> **Zanim podasz prąd:** zależnie od strony, którą wejdzie taśma, numery na
> przejściówce mogą iść od końca. Wepnij taśmę i zmierz przejście między
> dziurkami przejściówki. Zwarte **2, 5 i 13**: numery się zgadzają. Zwarte
> **2, 10 i 13**: numeracja jest odwrócona, pin 1 to 14, 2 to 13 i tak dalej.
> Inny wynik: nie podłączaj zasilania.

**Włóż do obudowy:**

1. Wgraj program i sprawdź na stole, czy świeci „Czekam na radio”.
2. Wsuń panel taśmą w dół, szkłem do okienka. Górę i dół ustaw na włączonym
   obrazie: nagłówek i dolny pasek mają mieć równy margines. W pionie jest
   około 3 mm luzu.
3. Złap panel od tyłu cienką pianką. Nie klej szkła i nie zginaj ostro taśmy.
4. Za panelem daj kawałek izolacji, dopiero potem przejściówkę i ESP32.

Okienko zasłania po około 0,3 mm obrazu z boków i 0,9 mm u góry i dołu.
Widoki są pod to ułożone. Producent podaje, że panel nie jest przeznaczony do
czytania w pełnym słońcu.

### Podpowiedzi: bieg, prędkość, przerwa, kompas

Moduł `driver_hints` jest włączony i nie wymaga ekraniku. Ustawienia mają kartę
„Ostrzegaj powyżej” i „Przypomnij o przerwie”.

- **Bieg** pojawia się, gdy działa K-Line. Liczony jest z prędkości i obrotów,
  dla opon wybranych w Ustawieniach → „Opony na aucie” (zimowe 195/65 R15,
  letnie 205/55 R16; rozmiary: `driver_hints.tyres`). Po zmianie kół przestaw.
  Gdy pokazuje zły numer, jedź równo 2000 obr./min na danym biegu, podziel
  prędkość przez 2 i wpisz wynik w `config/local.yaml`:

  ```yaml
  driver_hints:
    gear:
      kmh_per_1000: [9.2, 15.6, 25.7, 36.1, 46.0]   # biegi 1-5
  ```

- **Prędkość**: próg ustawiasz sam (domyślnie 140 km/h). To nie jest ograniczenie
  na danej drodze. Głos do niego: `driver_hints.speed.voice: true`.
- **Przerwa**: po 2 h jazdy dymek i komunikat głosowy, potem co 30 min. Postój
  15 min zeruje licznik, a zgaszenie silnika na tankowanie nie.
- **Opony**: gdy na aucie są letnie, a średnia z 3 dni prognozy spadnie poniżej
  7 °C (wrzesień–marzec), BCM przypomni o zimowych. Od kwietnia do sierpnia, gdy
  także noce mają co najmniej 7 °C, przypomni o letnich. Dymek i głos, najwyżej
  raz na 7 dni, aż zaznaczysz drugi komplet. Działa z prawdziwą pogodą
  (klucz OpenWeatherMap). Wyłączenie: `driver_hints.tyres.remind: false`.
- **Kompas** potrzebuje GPS i ruchu powyżej 8 km/h.

Bieg i kierunek widać też na ekranie Osiągi (A7), pod prędkością.

---

## 19. Czego jeszcze nie podłączać

Tu brakuje kodu, więc przewody nic nie dadzą. Napisz, gdy będziesz chciał którąś
z tych rzeczy, a dorobię resztę.

| Co | Co jest teraz |
|---|---|
| Czujniki parkowania HC-SR04 na Nano #2 | Nano #2 je wysyła, ale BCM nic z nimi nie robi. Twoje oryginalne czujniki idą na osobne Nano: [`CZUJNIKI_PARKOWANIA.md`](CZUJNIKI_PARKOWANIA.md) |
| Drzwi, maska, ręczny, deszcz na Nano #2 | BCM je odbiera, ale żaden ekran ich nie pokazuje. Wyjątek: §18 |
| Kamery boczne, widok 360° | działa tylko jedna kamera, cofania (§10A) |
| Kierunkowskazy, wycieraczki od deszczu | kod czyta piny, których M910q nie ma. Włączony `blinker_monitor` nic nie robi i nie szkodzi |
| Alarm z syreną, światła „odprowadź do domu” | brak czujników i wyjść |
| Martwa strefa | pomysł, bez kodu |

Nano #2 ma dziś sens dla temperatury (§9A), czujnika paliwa w baku bez wskaźników
([`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §4.4.3) i dla bufora. Jeśli je
wpinasz, wyłącz `FEATURE_PWRBTN` i `FEATURE_PWRLED`: sterują przyciskiem
zasilania M910q.

---

## 20. Odłożone

Nic nie rób, moduły są wyłączone. Gdy wrócisz do tematu:

| Co | Opis |
|---|---|
| Bufor zasilania | [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) |
| Otwieranie po BLE i bagażnik | [`ARDUINO_SETUP_GUIDE.md`](ARDUINO_SETUP_GUIDE.md) §6 |
| Grzanie i wentylacja foteli | [`FOTELE.md`](FOTELE.md) |

Moduł `seat_climate` zostaw wyłączony także dlatego, że zgłosiłeś przy nim
przycinanie muzyki. Przyczyna nie jest jeszcze potwierdzona.

---

## 21. Gdy coś nie działa

1. Czy moduł wystartował? §3.3.
2. Czy port istnieje? §3.4.
3. Czy portu nie trzyma inny program (Serial Monitor, MES, drugi terminal)?

   ```bash
   sudo fuser -v /dev/ttyBCM_PROMICRO
   ```

4. Czy `local.yaml` ma tylko jeden blok o danej nazwie? §3.2.

   ```bash
   sudo grep -nE '^[a-z_]+:' /opt/bcm/config/local.yaml
   ```

5. BCM nie wstaje po Twojej zmianie: zatrzymaj go, przywróć kopię i uruchom:

   ```bash
   sudo cp /opt/bcm/config/local.yaml.moja-kopia /opt/bcm/config/local.yaml
   ```

6. Dalej nic? Zapisz log, wystarczy mi do diagnozy:

   ```bash
   sudo journalctl -u bcm-headunit -b > /tmp/bcm-log.txt
   ```
