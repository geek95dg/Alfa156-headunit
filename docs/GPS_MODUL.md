# Moduł GPS zamiast telefonu

Headunit czyta NMEA z portu szeregowego (`src/location/gps.py`), więc
zwykły moduł GPS z wyjściem UART wystarczy podłączyć przez przejściówkę
**CP2102**. BCM sam znajdzie ją i prędkość modułu (§5). Inna przejściówka albo
wolne Arduino (§3.1) wymaga dwóch linii w `config/local.yaml`.

Opis dotyczy modułu z kamerki iMAGEBON H9 (zielona płytka z anteną
ceramiczną, gniazdo 4-pin, opisy VCC, TXD, RXD, GND), ale kroki są te same
dla innych modułów.

> **Zmierzone (29.12.2026):** kamerka zasila moduł napięciem 3,15 V, więc to
> linia 3,3 V. **Nie podawaj 5 V.**
> Drugie gniazdo jack w kamerce ma 5,3 V i służy do kamerki, nie do GPS.
>
> **Niepotwierdzone:** prędkość i układ GPS. Kolory żył niżej są odczytane ze
> zdjęcia, nie zmierzone.

## 1. Co jest potrzebne

- Przejściówka USB-UART z logiką **3,3 V**, najlepiej **CP2102**: do GPS
  wystarcza, a do K-Line się nie nadaje. FT232RL zostaw dla K-Line, a CH340 siedzi
  w obu Arduino Nano, więc łatwiej o pomyłkę portu (§5).
- Zamiast przejściówki może być wolne Arduino Uno albo Nano, a w ostateczności
  Pro Micro (§3.1).
- Multimetr.
- Oryginalny przewód z białą wtyczką do modułu i jackiem 2,5 mm.

## 2. Pomiary przed cięciem przewodu

1. **Napięcie z kamerki.** Włącz kamerkę z wpiętym przewodem, bez modułu.
   Zmierz napięcie między stykami białej wtyczki. Para ze stałym napięciem
   to VCC i GND. W module z iMAGEBON H9 wyszło **3,15 V**; inny moduł zmierz
   sam. Linia TX kamerki też może pokazać około 3 V, dlatego GND potwierdź
   krokiem 2.
2. **GND modułu.** Przy odłączonym zasilaniu znajdź pin gniazda, który ma
   przejście na blaszkę ekranu.
3. **Żyły.** Sprawdź przejście: czarna do blaszki ekranu. Licząc od bateryjki,
   opis na płytce to VCC, TXD, RXD, GND, a w wtyczce siedzą kolejno: czerwona,
   biała, puste miejsce, czarna. RXD nie ma żyły, więc moduł przez ten kabel
   tylko nadaje. BCM niczego więcej nie potrzebuje.

Dopiero potem utnij jack, **zostawiając jak najdłuższy przewód przy białej
wtyczce**. Uwaga: ucięty przewód nie wróci już do kamerki.

## 3. Połączenie

| Moduł | Żyła | Przejściówka USB-UART | Uwagi |
|-------|------|-----------------------|-------|
| GND | czarna | GND | najpierw masa |
| TXD | biała | RX (RXD) | jedyna linia danych |
| RXD | brak | nie podłączaj | dlatego `--ask` tu nie zadziała |
| VCC | czerwona | **3V3** | kamerka dawała 3,15 V; nigdy 5 V |

- Zanim podłączysz moduł, zmierz przejściówkę: między 3V3 i GND ma być około
  3,3 V. W modelach ze zworką 3,3/5 V ustaw 3,3 V.
- Wyjście 3V3 w FT232RL daje do 50 mA. Jeśli moduł się restartuje albo milczy,
  może mu brakować prądu; potrzebny jest wtedy osobny stabilizator 3,3 V.

### 3.1 Arduino zamiast przejściówki

**Uno albo Nano (bez szkicu).** Zewrzyj `RESET` z `GND`: procesor śpi, a płytka
działa jak sama przejściówka.

| Żyła | Uno / Nano |
|------|------------|
| czarna (GND) | GND |
| biała (TXD modułu) | **TX / D1**, nie RX |
| czerwona (VCC) | **3V3**, nie 5V |

- Opisy na płytce są z punktu widzenia procesora, stąd biała żyła do TX: to
  wejście układu USB.
- Zworka RESET–GND zostaje na stałe. Bez niej procesor może nadawać na tej samej
  linii co moduł.
- W wielu klonach Nano pin 3V3 pochodzi z CH340 i daje za mało prądu. Jeśli
  moduł milczy albo się restartuje, zasil go z osobnego stabilizatora 3,3 V.
- Port to zwykle `/dev/ttyUSB*` (klony z CH340) albo `/dev/ttyACM*` (oryginalne
  Uno).

**Pro Micro / Leonardo (ze szkicem).** Procesor sam obsługuje USB, więc sztuczka
z RESET nie zadziała. Biała żyła idzie do **RXI / D0**, a szkic przekazuje dane
(nie był jeszcze sprawdzony na płytce):

```cpp
// Most GPS: Serial1 (RXI/D0) -> USB. Tylko odczyt, D1 zostaje wolne.
unsigned long baud = 0;

void setup() { Serial.begin(9600); }

void loop() {
  // Prędkość UART taka, jaką wybrał komputer (gps_probe.py, BCM).
  const unsigned long wanted = Serial.baud();
  if (wanted >= 4800 && wanted != baud) {
    baud = wanted;
    Serial1.begin(baud);
  }
  while (Serial1.available()) Serial.write(Serial1.read());
}
```

- Pro Micro 5 V nie ma pinu 3V3, więc potrzebny jest stabilizator 3,3 V.
- Nie używaj Pro Micro, który obsługuje przyciski: ma własny firmware. Drugi
  w aucie ma tę samą nazwę USB, więc BCM może pomylić płytki. Trzeba wtedy
  ustawić `arduino.promicro.port` na ścieżkę `by-path` tego od przycisków.

Dalej wszystko jest takie samo: `tools/gps_probe.py` i `by-path` w konfiguracji.

## 4. Rozpoznanie modułu (tylko gdy coś nie działa)

Moduł z widokiem na niebo, BCM zatrzymany (nie może trzymać portu):

```bash
sudo systemctl stop bcm-ignition-watcher bcm-headunit
cd /opt/bcm
PY=.venv/bin/python; [ -x "$PY" ] || PY=venv/bin/python
sudo "$PY" tools/gps_probe.py                       # lista portów
sudo "$PY" tools/gps_probe.py --port /dev/serial/by-id/usb-Silicon_Labs* --seconds 120
sudo systemctl start bcm-ignition-watcher bcm-headunit
```

Druga komenda wybiera przejściówkę CP2102 po nazwie. Dla innej wpisz port
z listy, ale nie ten od kabla K-Line (FTDI), który w aucie był `/dev/ttyUSB0`.

Narzędzie samo znajduje prędkość. Gdy napisze, że czyta, odłącz na chwilę
i podłącz czerwoną żyłę (VCC): większość układów podaje swoją nazwę tylko
przy starcie. Wynik nie zawiera współrzędnych, chyba że dodasz
`--show-position`.

| Wynik | Co sprawdzić |
|-------|--------------|
| „Cisza” | zasilanie, masa, TXD modułu do RX przejściówki |
| „Coś przychodzi, ale nie NMEA” | wspólna masa, poziom logiki |
| NMEA, ale pozycji nie ma | niebo nad anteną, kilka minut cierpliwości |

## 5. Uruchomienie w BCM

1. Zaktualizuj i uruchom BCM ponownie (sam `git pull` nie zmienia działającego
   programu):

   ```bash
   cd /opt/bcm && git pull --ff-only
   sudo systemctl restart bcm-headunit
   ```

2. Wepnij CP2102 z modułem, przed startem albo w trakcie. Reguły udev nie są
   potrzebne.
3. Sprawdź Ustawienia → „GPS”:

   | Napis | Znaczenie |
   |-------|-----------|
   | „podłącz moduł GPS (CP2102)” | BCM nie widzi przejściówki |
   | „moduł GPS nie odpowiada” | przejściówka jest, NMEA nie ma: zasilanie, masa, biała żyła do RX |
   | „moduł GPS odpowiada, szuka satelitów” | działa, potrzebuje nieba nad anteną |
   | „jest pozycja” | gotowe |

Moduł jest jedynym źródłem pozycji: telefonu w aucie już nie ma (31.12.2026).
BCM szuka po nazwie USB (CP2102 albo u-blox), więc nie rusza kabla K-Line (FTDI).
Pomija też port ustawiony dla innego włączonego modułu.

**Jeśli w `config/local.yaml` jest już `hardware.gps`** (`source`, `priority`,
`port`, `baudrate`), te wpisy wygrywają z automatem. Usuń je. Sprawdź też, czy
K-Line nie ma tam `port_x86: /dev/ttyUSB0`: po dołożeniu CP2102 numery mogą się
zamienić. Ustaw `/dev/ttyUSB_kline` z regułą udev `config/udev/99-bcm-kline.rules`.

Inna przejściówka niż CP2102 wymaga wpisu na stałe:

```yaml
hardware:
  gps:
    port: /dev/serial/by-path/...  # ls -l /dev/serial/by-path/
    baudrate: auto
```

- Nazwa `by-path` oznacza **gniazdo USB**: po przełożeniu wtyczki do innego
  gniazda trzeba ją odczytać ponownie. Nie wpisuj `/dev/ttyUSB0`, bo numer
  zmienia się między restartami.
- Reguła K-Line (`config/udev/99-bcm-kline.rules`) łapie każdy FT232RL. Jeśli
  GPS też jest na FT232RL, dopisz do niej `ATTRS{serial}` kabla K-Line. Z GPS
  na CP2102 nie ma konfliktu.

## 6. Montaż

- Antena ceramiczna (jasny kwadrat) **do góry**, z widokiem na niebo, np. na
  podszybiu. Blacha nad nią blokuje sygnał. Szyba z metaliczną powłoką
  mocno go tłumi.
- Przejściówkę umieść przy module i przedłuż kabel **USB**, a nie przewody
  UART.
- Bateryjka na płytce podtrzymuje pamięć odbiornika. Po długim postoju
  pierwszy start może potrwać kilka minut.

## 7. Co nadal wymaga telefonu

Razem z modemem LTE moduł zastępuje telefon w aucie: z jego pozycji korzystają
trasy, pogoda, korki, wykrywanie stłuczki, SMS-y po stłuczce i Traccar
([opis](URUCHAMIANIE_MODULOW_2026-12-27.md), §14, §16 i §17). Telefonu wymagałyby
już tylko alarm na postoju i zdjęcia kabiny, bo działają przy wyłączonym BCM.
