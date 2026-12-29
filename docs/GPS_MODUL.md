# Moduł GPS zamiast telefonu

Headunit czyta NMEA z portu szeregowego (`src/location/gps.py`), więc
zwykły moduł GPS z wyjściem UART nie wymaga zmian w kodzie: wystarczy
przejściówka USB-UART (albo wolne Arduino, §3.1) i kilka linii w `config/local.yaml`.

Opis dotyczy modułu z kamerki iMAGEBON H9 (zielona płytka z anteną
ceramiczną, gniazdo 4-pin, opisy VCC, TXD, RXD, GND), ale kroki są te same
dla innych modułów.

> **Napięcie nierozstrzygnięte.** Pomiary z 29.12.2026: 3,15 V przy module
> wpiętym do kamerki (nie wiadomo, między którymi punktami) i 5,3 V na lewym
> gnieździe jack płyty kamerki (nie wiadomo, czy to gniazdo GPS). Zacznij od
> **3,3 V**. 5 V dopiero po pomiarze z §2.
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

1. **GND modułu.** Przy odłączonym zasilaniu znajdź pin gniazda, który ma
   przejście na blaszkę ekranu.
2. **Napięcie VCC.** Wepnij moduł do kamerki, włącz ją i zmierz na module
   napięcie między VCC (czerwona) i GND (czarna albo blaszka). Ten pomiar
   rozstrzyga: około 3,3 V oznacza zasilanie tylko z 3V3, około 5 V pozwala
   użyć 5V. Potem zmierz TXD (biała) względem GND: ma być najwyżej
   około 3,3 V. Sam pomiar na gnieździe jack nie wystarcza, bo kamerka ma dwa
   podobne gniazda, a 3 V można też zobaczyć na TXD lub za stabilizatorem modułu.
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
| VCC | czerwona | **3V3** | 5V tylko, gdy w §2 wyszło około 5 V na VCC |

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
| czerwona (VCC) | **3V3**; 5V jak w §3 |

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

- Pro Micro 5 V nie ma pinu 3V3. Jeśli moduł nie jest na 5 V (§2), potrzebny
  jest stabilizator 3,3 V.
- Nie używaj Pro Micro, który obsługuje przyciski: ma własny firmware. Drugi
  w aucie ma tę samą nazwę USB, więc BCM może pomylić płytki. Trzeba wtedy
  ustawić `arduino.promicro.port` na ścieżkę `by-path` tego od przycisków.

Dalej wszystko jest takie samo: `tools/gps_probe.py` i `by-path` w konfiguracji.

## 4. Rozpoznanie modułu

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

## 5. Konfiguracja

Narzędzie wypisuje gotowy fragment. Dopisz go do `config/local.yaml`; jeśli jest
tam już sekcja `hardware:`, dołącz do niej, nie twórz drugiej:

```yaml
hardware:
  gps:
    source: [serial, tcp, udp]     # moduł, a telefon tylko w zapasie
    priority: [serial, tcp, udp]
    port: /dev/serial/by-path/...  # z wyniku narzędzia
    baudrate: 9600                 # z wyniku narzędzia
```

Bez telefonu: `source: [serial]`. Potem
`sudo systemctl restart bcm-headunit`. W Ustawieniach wiersz „GPS” ma
pokazać „port szeregowy” i „jest pozycja”.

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

Moduł zastępuje telefon tylko jako źródło pozycji w headunicie (trasy, pogoda,
korki, wykrywanie stłuczki). Telefon w aucie wciąż daje internet,
wysyła pozycje do Traccara, także na postoju, i SMS-y po stłuczce. To zmieni
dopiero modem LTE i osobne prace w kodzie.
