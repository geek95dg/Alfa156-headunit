# Podsłuch K-Line i inżynieria wsteczna sygnałów (RPM, temperatura, itd.)

Ten dokument opisuje, jak **podsłuchać magistralę K-Line**, żeby poznać
kody (PID-y), których używa Twój ECU do wystawiania konkretnych wartości
— obroty silnika, temperatura cieczy, dawka wtrysku itd. — a potem
**wpisać je do BCM**, żeby dashboard czytał je sam, bez MES.

Dotyczy Alfy 156 1.9 JTD 8V ze sterownikiem **Bosch EDC15C7**, protokół
**KWP2000 (ISO 14230)** po jednoprzewodowej magistrali K-Line.

---

## 0. Sprzęt: jaki adapter

```
M910q USB ──► FT232RL (USB-UART) ──► L9637D (transceiver K-Line) ──► OBD-II pin 7
              └────────── to samo jest w środku kabla KKL 409.1 ──────────┘
```

| Co masz | Czy zadziała |
|---|---|
| Kabel **VIAKEN / KKL 409.1 z FT232RL** | tak, najprościej: nic nie lutujesz |
| Moduł **FT232RL** + L9637D | tak, do zabudowy na stałe |
| Moduł **CP2102N** + L9637D | prędkość tak; reszta niesprawdzona |
| Moduł **CP2102** (bez N) | **nie**: sterownik Linuksa (`cp210x`) ustawia tylko prędkości z tabeli i zamiast 10400 bodów daje 14400 |
| Kabel KKL z **CH340** | prędkość tak, powolna inicjalizacja niepewna; rozstrzygnie `--probe` |
| Sam moduł USB-UART, bez L9637D | **nie** i nie podłączaj: na pinie 7 jest 12 V |

- **L9637D** zamienia logikę 5 V na 12-woltową linię K i zasila się z pinu 16
  gniazda OBD.
- **Arduino** w tym projekcie nie obsługuje diagnostyki silnika.

Schemat modułu: `docs/SCHEMATY_POLACZEN.md` §3.5 i
`schematics/kline_circuit.svg` (tam, gdzie rysunek mówi CP2102, wstaw FT232RL).

### 0.1 Pierwszy test łącza

Zapłon ON, silnik zgaszony, MES zamknięty, moduł `obd` w BCM wyłączony:

```bash
cd /opt/bcm && sudo .venv/bin/python tools/kline_sniffer.py --probe --port /dev/ttyUSB0
```

Sprawdza po kolei port, prawdziwą prędkość adaptera, echo na przewodzie K
i budzi sterownik różnymi adresami. Na końcu wypisuje gotowy fragment do
`config/local.yaml` albo mówi, na czym się zatrzymało.

> **Niesprawdzone na aucie.** Inicjalizacja jest napisana według ISO 14230
> i przetestowana na symulowanym sterowniku. Adresu EDC15C7 w Alfie 156 nie
> znamy na pewno, dlatego `--probe` próbuje kilku.

---

## 1. Jak to działa (minimum teorii, żeby wiedzieć co łapać)

K-Line to **jeden przewód, półdupleks** — tester (MES) i ECU nadają na
przemian po tej samej linii. Każdy widzi też echo własnych bajtów.

### Sekwencja rozmowy
1. **Inicjalizacja 5-baud**: tester „wybija" adres ECU (zwykle 0x01
   dla silnika) bardzo wolno (5 bit/s), ECU odpowiada bajtem sync `0x55` i dwoma
   key-byte. Potem obie strony przełączają się na **10400 baud**.
2. **Sesja diagnostyczna**: `startDiagnosticSession` (0x10).
3. **Odczyt wartości**: tester wysyła `readDataByLocalIdentifier`
   (**SID 0x21**) + jednobajtowy **local ID**; ECU odsyła surowe bajty.
   To jest sedno — **każdej wielkości (RPM, temp…) odpowiada inne local ID**.
4. **Keep-alive**: `testerPresent` (0x3E) co ~2 s, żeby sesja nie wygasła.

### Format ramki (to dekoduje skrypt za Ciebie)
```
[fmt] [target] [source] [dane...] [checksum]
 │      │        │        │          └ suma wszystkich poprzednich & 0xFF
 │      │        │        └ SID + argumenty
 │      │        └ nadawca (0xF1 = tester, 0x01 = ECU)
 │      └ odbiorca
 └ bity 7-6: tryb adresowania; bity 5-0: długość danych (0 → osobny bajt długości)
```
Przykład realnej pary (obroty):
```
Tester → ECU:  82 01 F1 21 0B A0            (readLocalId 0x0B)
ECU → Tester:  84 F1 01 61 0B 1A F0 EC      (odpowiedź: dane = 1A F0)
                              └──┴ echo local ID   └──┴ 2 bajty surowej wartości
```
`0x1AF0 = 6896`, a RPM = `6896 × 0.25 = 1724 obr/min`. Skalę `0.25`
ustalasz metodą z §4.

---

## 2. Trzy metody zdobycia kodów PID

| Metoda | Co robi | Kiedy | Wiarygodność |
|---|---|---|---|
| **A. Podsłuch** | Czytasz magistralę, gdy MES odpytuje | Masz MES (Multiecuscan) — **Twój przypadek** | ★★★ najwyższa |
| **B. Log z MES** | Włączasz w MES logowanie komunikacji | Gdy MES na to pozwala | ★★☆ |
| **C. Aktywny skan** | Sam odpytujesz wszystkie ID po kolei | Bez MES, na czuja | ★☆☆ (ryzyko trafienia w zapis) |

Ponieważ masz **pełny MES**, metoda **A jest najlepsza** — MES już zna
poprawne kody dla EDC15C7, Ty je tylko podglądasz „na żywo".

---

> **Masz jeden kabel i MES na Windowsie?** Nie potrzebujesz drugiego: nakładka
> `tools/nakladka_mes.bat` stoi obok MES, słucha kabla, czyta wartości z ekranu
> i sama dopasowuje bajty do parametrów. Zapasowo to samo robi nagranie
> z Wiresharka i `tools/kline_sniffer.py --usb`.
> Krok po kroku: [`URUCHAMIANIE_MODULOW_2026-12-26.md`](URUCHAMIANIE_MODULOW_2026-12-26.md) §11.5.

---

## 3. Metoda A — podsłuch magistrali (krok po kroku)

### 3.1 Sprzęt
Potrzebujesz **drugiego** adaptera do samego czytania, podpiętego
**równolegle** do K-Line, podczas gdy VIAKEN prowadzi rozmowę z ECU.
Opcje:

- **Najprościej — drugi kabel VIAKEN/KKL** (albo moduł FT232RL+L9637D):
  podepnij jego **K (pin 7)** i **GND (pin 4/5)** do tych samych pinów
  OBD-II co pierwszy. Transceiver drugiego adaptera tylko słucha —
  nie nadaje. Nic nie konfigurujesz po stronie ECU.
- **Analizator logiczny / drugi UART** na sygnale TTL między FT232RL a
  L9637D pierwszego adaptera (jeśli budujesz własny) — też działa, ale
  wygodniej dwoma adapterami.

> Podsłuch jest **pasywny i bezpieczny** — drugi adapter nie wysyła nic
> na magistralę, więc nie zakłóca sesji MES ani nie może nic zapisać do ECU.

### 3.2 Ustaw port
Sprawdź, który `/dev/ttyUSB*` to podsłuchujący adapter:
```bash
ls -la /dev/serial/by-id/          # czytelne nazwy
dmesg | tail                        # który się właśnie wpiął
```

### 3.3 Uruchom sniffer
Z katalogu głównego repo (venv aktywny):
```bash
python tools/kline_sniffer.py --passive --port /dev/ttyUSB1 --log kline_capture.txt
```
Zobaczysz strumień zdekodowanych ramek. `--log` dopisuje wszystko do pliku.

- **Opis na żywo:** wpisz w tym samym oknie, co pokazuje MES (np. `obroty 850`),
  i naciśnij Enter. Trafi do logu jako `# OPIS:` z godziną.
- **Zestawienie:** Ctrl+C wypisuje każde zapytanie, które dostało odpowiedź,
  z najmniejszymi i największymi bajtami i listą bajtów, które się zmieniały.
- **`SUROWE`** to bajty, które nie są ramką KWP2000. Kilka przy inicjalizacji
  jest normalnych. Same `SUROWE` oznaczają inny protokół.

Sniffer widzi tylko to, o co MES zapyta. Parametr, którego nie wybierzesz
w MES, nie pojawi się w logu.

### 3.4 Wywołaj konkretną funkcję w MES
Teraz w **MES/Multiecuscan** wejdź w podgląd parametrów i **zaznaczaj po
jednej wielkości na raz** (najlepiej: włącz tylko „RPM", chwilę popatrz,
wyłącz; potem tylko „temperatura cieczy", itd.). W snifferze wyłapiesz,
które `readDataByLocalIdentifier` odpowiada której funkcji:

```
14:22:31.120  [F1->01] 82 01 f1 21 0b a0        |  REQ  readDataByLocalIdentifier  args=0b
14:22:31.160  [01->F1] 84 f1 01 61 0b 1a f0 ec  |  RESP readDataByLocalIdentifier  data=0b 1a f0
```
→ Gdy w MES aktywne są tylko obroty, powtarza się **ID `0x0B`** →
to jest local ID obrotów. Zapisz sobie: `RPM = local ID 0x0B, 2 bajty`.

Powtórz dla każdej wielkości, którą chcesz mieć na dashboardzie:
obroty, prędkość, temperatura cieczy, temperatura powietrza, dawka
wtrysku, ciśnienie doładowania, napięcie, pozycja pedału…

> **Wskazówka:** izoluj po jednym parametrze. Jeśli MES odpytuje kilka
> naraz, w logu przeplatają się różne ID i trudniej je przypisać. Filtr:
> `grep "21 " kline_capture.txt` pokaże same żądania odczytu.

---

## 4. Zamiana surowych bajtów na wartość fizyczną (skala + offset)

Masz local ID i surowe bajty — teraz trzeba znaleźć wzór
`wartość = surowe × skala + offset`. Metoda „dwóch punktów":

1. W MES odczytaj **wyświetlaną** wartość (np. RPM = **1724**) i w tej
   samej chwili z sniffera surowe bajty (np. `1A F0` = `0x1AF0` = **6896**).
2. Zrób to dla drugiego, wyraźnie innego stanu (np. bieg jałowy 812 obr/min
   → surowe `0x0CB0` = 3248).
3. Policz:
   ```
   skala  = (1724 - 812) / (6896 - 3248) = 912 / 3648 = 0.25
   offset = 1724 - 6896 × 0.25 = 0
   ```
   → `RPM = surowe × 0.25`.

Typowe zależności EDC15C7 (dla orientacji — potwierdź podsłuchem u siebie):

| Wielkość | Bajty | Wzór typowy |
|---|---|---|
| Obroty (RPM) | 2 | `raw × 0.25` |
| Prędkość | 1 | `raw` (km/h) |
| Temp. cieczy | 1 | `raw − 40` (°C) |
| Temp. powietrza | 1 | `raw − 40` (°C) |
| Dawka wtrysku | 2 | `raw × 0.01` (mg/skok) |
| Napięcie | 1 | `raw × 0.1` (V) |
| Ciśnienie doładowania | 2 | `raw` (mbar) |
| Pozycja pedału | 1 | `raw × 0.4` (%) |

> Offset `−40` przy temperaturach to standard — 1 bajt bez znaku (0–255)
> pokrywa wtedy zakres −40…+215 °C. Jak zobaczysz „ok. 40" surowego przy
> zimnym silniku w temperaturze pokojowej, to na pewno ten offset.

---

## 5. Wpisanie znalezionych PID-ów do BCM

Kody wpisujesz do **`config/local.yaml`** (BCM zatrzymany). Kodu programu nie
zmieniasz, więc `git pull` niczego nie nadpisze. Dopóki lista jest pusta, BCM
utrzymuje połączenie i czyta kody błędów (ekran Serwis), ale nie pokazuje
żadnych wartości: numery z symulatora nie są prawdziwymi kodami Twojego ECU.

### 5.1 Lista `obd.pids`

```yaml
obd:
  use_real_hardware: true
  fast_init: true                 # wynik --probe
  pids:
    - {topic: obd.rpm,          id: 0x0B, bytes: 2, scale: 0.25}
    - {topic: obd.coolant_temp, id: 0x08, bytes: 1, offset: -40}
serial:
  kline:
    port_x86: /dev/ttyUSB_kline
    ecu_address: 16               # wynik --probe
```

Liczby `id` powyżej to tylko przykład zapisu. Kody znalezione w Twoim aucie są
w `config/bcm_config.yaml`, w bloku `obd:`.

| Pole | Znaczenie | Gdy pominiesz |
|---|---|---|
| `topic` | co to za wielkość (tabela niżej) | wymagane |
| `id` | local ID z podsłuchu, 0x00–0xFF | wymagane |
| `pos` | od którego bajtu odpowiedzi (licząc od 0, po echu ID) | 0 |
| `bytes` | ile bajtów, 1–4 | 1 |
| `scale`, `offset` | wartość = surowe × `scale` + `offset` | 1 i 0 |
| `signed` | `true`, gdy liczba może być ujemna | `false` |

Kilka wielkości w jednej odpowiedzi: kilka wpisów z tym samym `id` i różnym
`pos`. BCM zapyta o nie raz.

| `topic` | Jednostka | Gdzie widać |
|---|---|---|
| `obd.rpm` | obr/min | Osiągi (A7) |
| `obd.speed` | km/h | Osiągi (A7) i pomiar 0–100, zamiast GPS; jazda na A3 |
| `obd.coolant_temp` | °C | ekran główny i Serwis, przed odczytem ze wskaźnika |
| `obd.boost` | **bar** nadciśnienia | Osiągi (A7) |
| `obd.battery_voltage` | V | Serwis (A5) |
| `obd.oil_pressure` | bar | Serwis (A5) |
| `obd.odometer` | km | dystans jazdy, spalanie i szacowany licznik (A3); liczy się tylko przyrost |
| `vehicle.cruise` | tak/nie: zamiast `bytes`/`scale` podajesz `bit: 0–7`, opcjonalnie `invert: true` | ekranik 1,8" (ESP32) |
| `vehicle.cruise_set_speed` | km/h | ekranik 1,8" (ESP32) |
| `obd.injector_qty` | mg na wtrysk | z obrotami daje `obd.fuel_rate` (l/h): spalanie na A3 i A7, dziennik tankowań |
| `obd.intake_air_temp` | °C | Osiągi (A7) |
| `obd.fuel_rate` | l/h | podaj tylko, gdy sterownik ma gotowy przepływ; inaczej BCM liczy go z `obd.injector_qty` |
| `obd.turbo_pressure`, `obd.throttle_position` | mbar, % | tylko dane, bez kafelka |

Doładowanie: ECU zwykle podaje ciśnienie bezwzględne w mbar. Na `obd.boost`
to `scale: 0.001, offset: -1`.

Zły wpis BCM pomija i pisze w logu, który i dlaczego:

```bash
sudo journalctl -u bcm-headunit -b | grep -E 'obd|OBD'
```

### 5.2 Stała nazwa portu

```bash
cd /opt/bcm
sudo cp config/udev/99-bcm-kline.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
ls -l /dev/ttyUSB_kline
```

Reguła jest dla FT232RL; warianty dla innych układów są w pliku.

### 5.3 Włączenie

Ustawienia → Moduły → `obd`, restart BCM. Połączenie nawiązuje się w tle:
przy wyłączonym zapłonie sterownik milczy, a BCM ponawia próbę co 5–30 s.

> Przy `use_real_hardware: false` moduł `obd` pokazuje **zmyślone** wartości
> z symulatora. W aucie nie włączaj go bez tego przełącznika.

> **MES i BCM nie mogą rozmawiać naraz.** Przed użyciem MES wyłącz moduł
> `obd` albo wypnij adapter BCM.

---

## 6. Metoda C — aktywny skan (bez MES, ostrożnie)

Jeśli kiedyś nie masz MES pod ręką, skaner sam odpyta zakres local ID i
pokaże, które zwracają dane:
```bash
# ODŁĄCZ MES — na magistrali może być tylko jeden master!
python tools/kline_sniffer.py --scan --port /dev/ttyUSB0 --from 0x01 --to 0x40
```
Wynik: lista ID, które odpowiedziały, z surowymi bajtami. Potem tak samo
ustalasz skalę (§4).

> **Bezpieczeństwo:** skan używa **tylko** `readDataByLocalIdentifier`
> (0x21) — usługi wyłącznie do **odczytu**. Nie dotyka `writeData` (0x2E),
> `inputOutputControl` (0x30) ani `securityAccess` (0x27), więc nie
> zmienia niczego w ECU. Mimo to: rób to na postoju z zaciągniętym
> ręcznym i zapłonem ON (silnik nie musi pracować).

### Weryfikacja pojedynczego kodu
Znalazłeś w logu ramkę i chcesz ją sprawdzić ręcznie:
```bash
python tools/kline_sniffer.py --replay 21 0B --port /dev/ttyUSB0
```
Podajesz samą usługę i argumenty, bez nagłówka i sumy. Skrypt budzi sterownik,
wysyła zapytanie raz i pokazuje odpowiedź. Przyjmuje tylko usługi do odczytu.
Adres albo fast init inny niż domyślny: `--ecu 0x10`, `--fast` (jak w wyniku
`--probe`; działa też ze `--scan`).

---

## 7. Bezpieczeństwo i dobre praktyki

- **Do inżynierii wstecznej używaj podsłuchu (metoda A)** — jest pasywny,
  nie może nic popsuć, a MES zna właściwe kody lepiej niż zgadywanie.
- **Nigdy dwóch masterów naraz** na magistrali (MES + skaner aktywny) —
  kolizje i błędy sum kontrolnych. Podsłuch (read-only) można trzymać
  równolegle bez problemu.
- **Nie eksperymentuj z zapisem** (`writeData`, `securityAccess`,
  `clearDiagnosticInformation`) podczas nauki — łatwo skasować adaptacje
  albo kody, których jeszcze nie przeanalizowałeś.
- **Rób w garażu, nie w ruchu.** Zapłon ON wystarcza do odczytu; silnik
  pracujący tylko wtedy, gdy chcesz zobaczyć zmienne obroty do kalibracji.
- **Zapisuj logi** (`--log`) — łatwiej wrócić i porównać niż odczytywać
  ekran na żywo.
- Kasowanie DTC z poziomu BCM (ekran Serwis) używa już tych samych usług
  0x18/0x14 — patrz `src/obd/kwp2000.py`. Jak potwierdzisz kody live
  data, dashboard i diagnostyka będą spójne.

---

## 8. Ściąga — cały przepływ w skrócie

```
0. python tools/kline_sniffer.py --probe --port /dev/ttyUSB0   (łącze działa?)
1. Kabel KKL → OBD-II   (rozmowa, jak zwykle w MES)
2. Drugi adapter → OBD-II pin 7 + GND   (tylko podsłuch)
3. python tools/kline_sniffer.py --passive --port /dev/ttyUSB1 --log cap.txt
4. MES → podgląd parametrów, zaznaczaj JEDNĄ wielkość na raz
5. Wynotuj: która wielkość = które local ID + ile bajtów
6. Ustal skalę/offset metodą dwóch punktów (§4)
7. Wpisz kody do obd.pids w config/local.yaml (§5.1)
8. Reguła udev, use_real_hardware: true, moduł obd, restart BCM
```

Po tym dashboard BCM czyta obroty, temperatury itd. **bezpośrednio z ECU**,
bez MES — dokładnie tak, jak MES to robi, tylko na stałe.
