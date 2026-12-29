# Arduino Setup Guide — Beginner Walkthrough

This guide walks you through flashing the two Arduino boards used by the
BCM headunit on the x86 (Lenovo M910q) platform, from a completely fresh
start. **No prior Arduino experience required.**

> **Absolute beginner — never plugged an Arduino in at all?** Read
> [`ARDUINO_OD_ZERA.md`](ARDUINO_OD_ZERA.md) (PL) first. It covers the
> layer below this guide: which cable, the CH340 driver, installing the
> IDE, finding the serial port, a Blink smoke test, and a minimal
> first-upload config for `sensor_hub` that needs no external libraries.
> Come back here for the full pin tables and SWC calibration.

You will end up with:

| Board | Role | Sketch | USB device |
|-------|------|--------|------------|
| **Arduino Pro Micro** (ATmega32U4) — *on the M910q USB, sleeps with it* | Inputs — two button ladders (SWC + knob panel), stalk button, screen brightness via the panel's OSD keys (PC817), BH1750 light sensor, fuel/coolant gauge taps | `arduino/rotary_encoder/rotary_encoder.ino` | `/dev/ttyACM0` (also USB HID keyboard) |
| **Arduino Nano** (ATmega328P, CH340) — *always on, own 5 V* | 4-window remote, BLE-gated trunk button, **display backlight PWM** | `arduino/output_controller/output_controller.ino` | `/dev/ttyBCM_NANO` (udev, § 6.9) |
| **Arduino Nano #2** (ATmega328P, CH340) — *always on, own 5 V (presses the power button)* | **Vehicle sensor hub** — doors/bonnet/trunk, handbrake, ignition, rain, DS18B20 temp, (opt.) parking, cruise/immo/airbag | `arduino/sensor_hub/sensor_hub.ino` | `/dev/ttyBCM_SENSOR` (udev, § 6.9) |

> **Build from the command line (recommended, repeatable):** every sketch
> has a pinned `sketch.yaml` profile — `make -C arduino` compiles all
> three, `make -C arduino sensor_hub-upload PORT=/dev/ttyUSB1` flashes
> one. Requires `arduino-cli` (install: see `arduino/Makefile` header).
>
> **Firmware changes v8.5.2:**
> - All three sketches run a **2 s hardware watchdog** — a hang
>   self-resets the board instead of requiring a power pull.
> - **Pro Micro wiring change:** encoder push button moved **D4 → D1**
>   (on the Pro Micro D4 and A6 are the same physical pin — PD4 / ADC8 —
>   so the old wiring conflicted with SWC Pod 2). If you wired before
>   v8.5.2, move that one wire.
> - **There is no pad labelled "A6" on a Pro Micro — solder to the pad
>   marked `4`.** On the ATmega32U4 the ADC channels A6–A11 are
>   multiplexed onto digital pins and only A0–A3 get analog silkscreen:
>   A6=`4`, A7=`6`, A8=`8`, A9=`9`, A10=`10`. The sketch still says `A6`
>   so `analogRead()` picks the right channel. A4 and A5 are not broken
>   out at all.
> - The always-on Nano's BLE scan is now **non-blocking** — the window
>   remote and the auto-release safety cutoff keep working during the
>   2.5 s trunk-tag scan.
> - **New sensor hub sketch** feeds `src/input/arduino_serial.py` the
>   `DOOR:/HBRAKE:/IGN:/RAIN:/TEMP:/PARK:` telemetry that was documented
>   but never actually transmitted by any firmware. Each input group is
>   a `#define FEATURE_*` toggle at the top of the sketch — comment out
>   what you don't wire.

The Pro Micro plugs into the powered USB hub (its USB side goes dark when
the M910q sleeps in S3). Both Nanos get their own 5 V from the buffered
12 V rail (7 × CSB HR1221W AGM in parallel, 35.7 Ah) via a small buck
converter, so they stay alive while the car is parked and the BCM is
asleep. There is no ignition relay cutting anything any more — the whole
head unit sits on one buffered rail and ignition is only a signal. See
`docs/X86_PLATFORM_SETUP.md` § 2 for the summary and
`docs/ZASILANIE_BUFOROWANE.md` for the authoritative design.

> **What the always-on Nano does even while the BCM sleeps:**
> - Watches the 2nd 433 MHz keyfob → drives 4 window relays hold-to-move
> - Watches the trunk button → if the HM-10 BLE module sees a known tag
>   within range, pulses the trunk relay
>
> **What it does only while the BCM is up:**
> - Receives `backlight` PWM commands over USB serial to dim the screens

---

## 1. What you need

### Hardware

**Microcontrollers and cables:**
- 1 × Arduino Pro Micro (ATmega32U4, 5 V / 16 MHz). Genuine SparkFun or
  any of the very common clones. Avoid 3.3 V variants.
- 1 × Arduino Nano (ATmega328P) with a **CH340** USB-UART chip — the
  classic blue-PCB clone. The FTDI variant works too.
- 1 × Micro-USB cable (Pro Micro) and 1 × Mini-USB cable (most Nanos
  use mini-USB; some clones use micro). Both must be **data cables**
  — charge-only cables look identical and will not enumerate.
- Your computer for flashing (the same M910q is fine, or any laptop).

**For the always-on Nano subsystem (Domain A):**
- 1 × **HM-10 BLE module** (CC2540/CC2541 based, the green PCB with a
  small chip antenna). ~5 EUR. *Not* an HC-05 — that's Bluetooth Classic
  and won't work as a scanner.
- 1 × **RXB6 (or equivalent) 433 MHz superheterodyne receiver**. ~3 EUR.
  Avoid the cheap blue-board "MX-RM-5V" receivers — they have poor
  selectivity and you'll get phantom triggers from neighbour's gates.
- 1 × **Secondary 4-button 433 MHz keyfob remote** (EV1527 or PT2262
  fixed-code type). The repository's RCSwitch library decodes both.
  Get one with 4 distinct buttons — you'll assign them: front pair
  down, front pair up, rear pair down, rear pair up. ~3 EUR.
- 1 × **BLE tag** for proximity detection. Options:
  - An **iTag** / **Tile** / similar BLE beacon (~3 EUR). Advertises
    its MAC continuously; HM-10 picks it up at ~5-10 m.
  - Your **smartphone** running a BLE-advertise app (e.g. nRF
    Connect on Android, "Advertise" mode). Zero extra cost but you
    need to keep the app running.
- 1 × **Momentary push-button** for the new trunk-release button
  (panel-mount, NO contacts). 12 mm IP67-rated chrome ones look factory
  on a dash trim panel. ~3 EUR.
- 1 × **10-channel 5 V opto-isolated relay module** (active-LOW). The
  always-on Nano uses 9 channels: 4 windows × 2 directions + 1 trunk.
- 7 × **CSB HR1221W (12 V 5.1 Ah AGM)** for the buffer, in parallel
  (you own 8; seven go into the bank, 35.7 Ah — sizing, charging and
  standby times in `docs/ZASILANIE_BUFOROWANE.md`).
- 1 × **Buck converter 12 V → 5 V** (MP1584 in the current power design,
  1 A minimum) feeding the Nanos' **5V** pin from the buffered rail.
- 1 × **LVD (low-voltage disconnect)** module set to 11.0 V to protect
  the SLA bank from deep discharge.

### Software
- **Arduino IDE 2.x** — the modern editor with built-in board/library
  manager. Download from <https://www.arduino.cc/en/software>.
- **CH340 driver** — only needed on Windows / macOS. On Linux the
  driver (`ch341`) ships with the kernel; nothing to install.

### Tools (only the IDE — no soldering iron needed yet for the flashing step)
- Arduino IDE
- Serial Monitor (built into the IDE, accessed by the magnifying-glass icon)
- A USB port on your computer (any one — you can flash both boards
  one after the other from a single port)

---

## 2. Install the Arduino IDE

### Linux (Debian / Ubuntu — the M910q itself)

```bash
# Easiest: use the AppImage from arduino.cc
cd ~/Downloads
wget https://downloads.arduino.cc/arduino-ide/arduino-ide_latest_Linux_64bit.AppImage
chmod +x arduino-ide_latest_Linux_64bit.AppImage
./arduino-ide_latest_Linux_64bit.AppImage
```

You also need to be in the `dialout` group so the IDE can open the serial
ports without `sudo`:

```bash
sudo usermod -aG dialout $USER
```

Then **log out and back in** (or reboot). This step is the single most
common cause of "permission denied /dev/ttyACM0" errors later.

### Windows

1. Download the Windows installer from <https://www.arduino.cc/en/software>.
2. Run it, accept the defaults (it will offer to install USB drivers — say yes).
3. Separately install the CH340 driver:
   <https://www.wch-ic.com/downloads/CH341SER_EXE.html> — run, reboot if asked.

### macOS

1. Download the .dmg from <https://www.arduino.cc/en/software>.
2. Drag Arduino IDE into Applications.
3. CH340 driver: <https://github.com/adrianmihalko/ch340g-ch34g-ch34x-mac-os-x-driver>
   — follow the README for your macOS version.

---

## 3. First launch — open the project sketches

1. Start the Arduino IDE.
2. **File → Open…** and navigate to the cloned repo:
   - For the Pro Micro: `arduino/rotary_encoder/rotary_encoder.ino`
   - For the Nano:      `arduino/output_controller/output_controller.ino`

   You can have both open at once — the IDE will create a window per
   sketch.

> **Tip:** Arduino requires every sketch file to live inside a folder
> with the **same name** as the `.ino`. The repo already follows this —
> just don't rename the folders.

---

## 4. Install the required libraries

Open **Tools → Manage Libraries…** (or `Ctrl+Shift+I`). In the search
box, install each of these one at a time — click the entry, then
**Install** (use the latest version unless noted):

| Library | Used by | Notes |
|---------|---------|-------|
| **HID-Project** by NicoHood | Pro Micro | Provides `Consumer.write(MEDIA_*)` — media-key HID support. Version 2.8.4 is pinned in `sketch.yaml`. **Do not** install the separate "Keyboard" library (macro/enum clash). `Wire` and `EEPROM` ship with the board package. |
| **ArduinoJson** by Benoit Blanchon | Nano | **Version 7.x** (the sketch uses the v7 `JsonDocument` API) |
| **RCSwitch** by sui77 | Nano | Required for the 433 MHz window-remote decoder |
| **SoftwareSerial** | Nano | Bundled with the IDE — no install needed. Used for the HM-10 BLE module on D3/D4. |

The IDE downloads and installs them into `~/Arduino/libraries/`.

---

## 5. Flash the Pro Micro (input controller)

### 5.1 Select the board

In Arduino IDE, with the **Pro Micro sketch window active**:

1. **Tools → Board → Arduino AVR Boards → Arduino Micro**
   - The Pro Micro (5 V / 16 MHz) is not in the default list. It uses the
     same chip (ATmega32U4) and bootloader family as the Micro; the repo's
     build profile compiles it as `arduino:avr:micro` too, so pick
     **Arduino Micro** in the IDE as well (Leonardo also works). Never
     pick a 3.3 V / 8 MHz board profile for a 5 V Pro Micro — the USB
     timing would be wrong and the board seems "bricked" (recover with
     the double-tap reset below).
   - **Step-by-step for Windows in Polish: §5A.**

### 5.2 Plug in the Pro Micro and select the port

1. Connect the Pro Micro via USB. The on-board LED should light up.
2. **Tools → Port** — pick the new port:
   - Linux: `/dev/ttyACM0` (or `ttyACM1`)
   - Windows: `COM3`, `COM4`, …
   - macOS: `/dev/cu.usbmodem*`

If you don't see any port, the cable is charge-only — swap it.

### 5.3 Compile and upload

1. Click the **checkmark** (Verify) in the toolbar. It compiles the
   sketch. The first compile takes ~30 s; subsequent ones are fast.
   Expect a clean "Done compiling" message — warnings about unused
   variables are harmless.
2. Click the **arrow** (Upload). The IDE compiles again, then flashes.

> **Pro Micro tip — the "double-tap reset" trick.** If upload fails with
> `avrdude: butterfly_recv(): programmer is not responding`, the
> bootloader window timed out. Click Upload, then quickly tap the RST
> pad on the Pro Micro to GND **twice in <750 ms** — the IDE will then
> find the bootloader. Some clones expose RST on a labelled pad you can
> short with a wire; on others you bridge RST↔GND with tweezers.

After upload the Pro Micro re-enumerates as both a USB keyboard
**and** a serial port — that's normal. Don't be alarmed if your mouse
suddenly types `H` once — that's a stray HID event during reset.

### 5.4 Verify it's alive

Open **Tools → Serial Monitor**. Set baud to **115200** (bottom-right
dropdown). You should see:

```
BCM v8.7 Input Controller ready
FEAT: SWC PANEL STALK OSD LUX GAUGES
SWC (A0): progi z tabeli R_OHM
PANEL (A6): progi z tabeli R_OHM
PANEL UWAGA: 9 z 9 przyciskow bez progu (0 w tabeli) - wpisz pomiary albo wykonaj CAL2
Wpisz HELP i Enter, aby zobaczyc polecenia
LUXSENS:BH1750@0x23
LUX:183.3
GAUGE:F=402,T=515,V=781
…
```

Type `HELP` (Enter) for the command list. All commands, pins and what
each line means are in the sketch header and in §5A (Polish).

### 5.5 Optional — SWC calibration

Both ladders work out of the box from their measured-resistance tables
(`SWC_R_OHM` for A0 is filled in; `PANEL_R_OHM` for A6 is still zeros
until you measure the knob panel). To calibrate instead, type `CAL`
(ladder #1, A0) or `CAL2` (ladder #2, A6) in the Serial Monitor and press
each button it asks for; values go to EEPROM and win over the table.
`RESET` / `RESET2` wipe the calibration and go back to the table. Details
and the order to follow: §5A and `SCHEMATY_POLACZEN.md` §4.4.7.

---

## 5A. Pro Micro — wgranie z Arduino IDE 2.x na Windows (PL)

Krok po kroku dla laptopa z Windows. Firmware v8.7
(`arduino/rotary_encoder/`): dwie drabinki guzików, manetka, jasność ekranu
przyciskami OSD, czujnik światła BH1750, podgląd wskaźników. Okablowanie:
`SCHEMATY_POLACZEN.md` §4.2 i §4.4.

### 5A.1 Raz na laptopie

1. Zainstaluj **Arduino IDE 2.x** (<https://www.arduino.cc/en/software>,
   „Windows Win 10 and newer”, instalator `.exe`). Przy pytaniu o sterowniki
   USB — zgódź się (Pro Micro to natywne USB, osobny sterownik CH340 nie jest
   potrzebny).
2. **Boards Manager** (ikona płytki po lewej albo *Tools → Board → Boards
   Manager…*): wyszukaj **Arduino AVR Boards** → *Install* (wersja 1.8.6
   albo nowsza z gałęzi 1.8.x).
3. **Library Manager** (ikona książek, `Ctrl+Shift+I`): wyszukaj
   **HID-Project** (autor NicoHood) → *Install* (repo jest sprawdzone
   z 2.8.4). **Nie instaluj** biblioteki „Keyboard” — HID-Project ma własny
   obiekt Keyboard i kompilacja by się wysypała (konflikt `KEY_*`). Jeśli
   już jest zainstalowana: *Library Manager → Keyboard → Remove*.
   `Wire` i `EEPROM` są w pakiecie płytki — nic nie doinstalowujesz.
   Czujnik światła działa **bez** biblioteki BH1750 (sterownik jest
   w sketchu).
4. Skopiuj repo na laptopa (git clone albo ZIP z GitHuba → rozpakuj).

### 5A.2 Otwórz sketch

*File → Open…* → `arduino\rotary_encoder\rotary_encoder.ino`. IDE otworzy
**cały folder** — w kartach u góry zobaczysz też `press_logic.h`,
`ladder_logic.h`, `osd_logic.h`, `cmd_parse.h`, `lux_logic.h`,
`gauge_logic.h`, `telemetry_fmt.h`. Wszystkie muszą zostać w tym samym folderze; folder musi
się nazywać tak jak plik (`rotary_encoder`) — nie zmieniaj nazwy.

### 5A.3 Przełączniki FEATURE_* dla TEGO auta

Na górze `rotary_encoder.ino`, blok „Przełączniki funkcji”. Domyślnie
włączone jest wszystko, co planujemy w tym aucie:

| Przełącznik | Co | Zostaw włączone, gdy… |
|---|---|---|
| `#define FEATURE_SWC` | drabinka nr 1, A0 (adapter SWC kierownicy) | zawsze |
| `#define FEATURE_PANEL` | drabinka nr 2, A6 = pad `4` (panel z pokrętłem) | kostka panelu podłączona |
| `#define FEATURE_STALK` | przycisk manetki, A2 przez PC817: krótko → widok ekraniku w zegarach, 0,7 s → następny główny ekran | PC817 manetki podłączony |
| `#define FEATURE_OSD` | jasność: PC817 na Left/Up (D14) i Right/Down (D15) | transoptory na płytce ekranu |
| `#define FEATURE_LUX` | czujnik światła BH1750 / VEML7700, D2 SDA / D3 SCL | czujnik podłączony (bez niego też nie szkodzi — raz `LUXSENS:NONE`, wykrywanie co 10 s po cichu) |
| `#define FEATURE_GAUGES` | podgląd wskaźników: A3 paliwo, A10 temp., A9 zasilanie | dzielniki wlutowane i podpięte |

Wyłączone (zostaw zakomentowane, chyba że wiesz, po co):
`OSD_SWAP_KEYS` (odkomentuj, gdy `OSD UP` ściemnia zamiast rozjaśniać),
`FEATURE_OSD_POWER` (trzeci PC817 na Power — D16), `FEATURE_LIGHT` (LDR na
A1, zapas), `STALK_F9`, `FEATURE_ENCODER`, `FEATURE_BUTTONS`,
`FEATURE_MUSIC` (stare okablowanie — kolidują z D2/D3, D9, D14/D15, A3;
kompilacja przerwie się czytelnym `#error`).

**Zasada:** wejście analogowe, na którym nic nie wisi, wyłącz (`//` przed
`#define`) — pływający pin to śmieci w odczytach. Masz już wszystko
podłączone → nic nie zmieniasz.

Panel z pokrętłem: dopóki nie zmierzysz rezystancji, tabela `PANEL_R_OHM`
ma zera — firmware to zgłosi i panel zadziała dopiero po kalibracji `CAL2`
(§5A.6). Po pomiarze wpisz liczby w tabelę i wgraj ponownie.

### 5A.4 Wgranie

1. Podłącz Pro Micro kablem USB **z transmisją danych** (nie „do
   ładowania”).
2. *Tools → Board → Arduino AVR Boards → **Arduino Micro***.
3. *Tools → Port* → `COMx (Arduino Micro)` (albo `Arduino Leonardo` /
   nieznane urządzenie USB — to ten sam port).
4. **✓ Verify** — kompilacja; na dole „Done compiling” i zajętość pamięci
   (program musi się zmieścić w 28 672 B, zmienne globalne powinny zostać
   poniżej ~75 % z 2560 B). Ostrzeżenie „Low memory available” albo błąd
   „Sketch too big” — przepisz mi obie liczby, zanim cokolwiek wyłączysz.
   Kompilacja na GitHubie (2026-12-29, wszystkie funkcje): program 24 290 B
   (84 %), zmienne 1175 B (45 %). Zbliżone liczby = wszystko OK.
5. **→ Upload**. IDE resetuje płytkę i wgrywa w ~5 s.

**Port znika albo „No device found on COMx” / „butterfly_recv(): programmer
is not responding” (sztuczka z podwójnym resetem):** kliknij *Upload*, a gdy
na dole pojawi się „Uploading…”, **dwa razy szybko (w < 0,75 s) zewrzyj RST
z GND** (pady `RST` i `GND` obok siebie — pęsetą albo kawałkiem drutu). Pro
Micro wchodzi wtedy na 8 s w bootloader (pojawia się nowy port COM) i IDE
wgra program. Nie udało się — spróbuj jeszcze raz, czasem trzeba trafić
w moment.

Po wgraniu Pro Micro zgłasza się jako klawiatura USB **i** port COM — to
normalne. Windows może pokazać „Instalowanie urządzenia” przy pierwszym
razie.

### 5A.5 Sprawdzenie — Serial Monitor 115200

*Tools → Serial Monitor*, prawy dolny róg: **115200 baud** i **New Line**
(albo „Both NL & CR”). Komunikat startowy wysyła się zanim otworzysz
monitor — wpisz **`VER?`** i Enter:

```
BCM v8.7 Input Controller ready
FEAT: SWC PANEL STALK OSD LUX GAUGES
```

Potem po kolei (wpisujesz polecenie i Enter; wielkość liter dowolna):

| Polecenie | Co powinno się stać |
|---|---|
| `HELP` | lista poleceń |
| *(naciśnij przyciski na kierownicy)* | `SWC: VOL+`, `SWC: NEXT`… — i klawisze idą do komputera |
| *(pokrętło / przyciski panelu)* | `PANEL: VOL+`… (po `CAL2` albo wpisaniu `PANEL_R_OHM`) |
| *(przycisk manetki, krótko / 0,7 s)* | `STALK: Next view` / `STALK: Next screen` |
| `VAL` / `VAL2` | progi ADC drabinki nr 1 / nr 2 (`brak` = przycisk bez progu) |
| `ADC` / `ADC2` | przez 5 s odczyt A0 / A6; spoczynek > 1000, przycisk — liczba jak w `VAL` |
| `RESET` / `RESET2` | kasuje kalibrację (gdy już skasowana: `… juz z tabeli R_OHM`, bez zapisu EEPROM) |
| `LUX?` | `LUXSENS:BH1750@0x23`, zakres, `raw`, `lx`; zasłoń czujnik → lx spada |
| *(samo z siebie)* | `LUX:…` co 2 s, `GAUGE:F=…,T=…,V=…` co 2 s |
| `GAUGE?` | ADC i ~mV na przewodach paliwa / temperatury / zasilania (zapłon ON: zasilanie ~12 000–14 500 mV, ADC ~609 przy 12,0 V i ~731 przy 14,4 V; `NASYCONY` = zły dzielnik) |
| `OSD TEST` | otwiera się okienko jasności, po 1 s krok ciemniej, po 1 s z powrotem; port: `OSD:ACK TEST 3`, potem `OSD:IDLE 0` |
| `OSD UP 1` | przy zamkniętym okienku jasności tylko je otwiera (znika po ok. 10 s) |
| `OSD UP 3` / `OSD DN 3` | przy otwartym okienku 3 kroki jaśniej / ciemniej (gdy odwrotnie → `OSD_SWAP_KEYS`) |
| `OSD HOLD UP 11600` | trzyma przycisk 11,6 s — jasność na maksimum |
| `OSD DN 64`, potem `OSD DN 40` | jasność na minimum (100 kroków) — podświetlenie ma być ciemne, **nie wyłączone** |
| `OSD STOP` | przerywa serię od razu (`OSD:STOP <n>`, `OSD:IDLE 0`) |
| `OSD?` | `OSD:IDLE 0` albo `OSD:BUSY <ile zostało>` |

Błędy: `ERR:CMD` (nie ma takiego polecenia), `ERR:ARG` (np. `OSD UP 99`),
`ERR:OFF` (funkcja wyłączona w `FEATURE_*`), `ERR:RATE` (> 10 poleceń na
sekundę), `ERR:LONG` (linia > 24 znaki).

### 5A.6 Kalibracja drabinek (gdy trzeba)

- `CAL` — drabinka nr 1 (A0), `CAL2` — nr 2 (A6). Monitor pisze „Nacisnij:
  VOL+ …” — naciśnij, puść, następny. 30 s bez reakcji przerywa bez zmian.
  Wynik ląduje w EEPROM i ma pierwszeństwo przed tabelą `*_R_OHM`.
- `RESET` / `RESET2` — kasuje kalibrację, wraca do tabeli.
- Kalibruj **z wlutowanym pull-upem 1 kΩ** (z innym progi będą złe).
- W czasie kalibracji przyciski OSD są puszczone, druga drabinka, manetka
  i linie `LUX:`/`GAUGE:` stoją, a polecenia wysłane w tym czasie są
  odrzucane (port wypisze ile). Początek i koniec okna: `CAL:START SWC`
  (albo `PANEL`) … `CAL:END OK` / `CAL:END ABORT`.
- Kalibracja i RESET są tylko dla Ciebie z Serial Monitora — BCM ich nie
  wysyła. Zapis jest odporny na odcięcie prądu w połowie: najpierw kasuje
  znacznik, potem progi, znacznik na końcu (przerwany zapis = progi
  z tabeli, nigdy mieszanka).

### 5A.7 Z linii poleceń (Linux / M910q) — bez zmian

`make -C arduino rotary_encoder` (kompilacja, profil `sketch.yaml`:
`arduino:avr:micro` + HID-Project 2.8.4), `make -C arduino
rotary_encoder-upload PORT=/dev/ttyACM0` (wgranie przez arduino-cli),
`make -C arduino rotary_encoder-test` (testy logiki na komputerze, bez
płytki). Przełączniki `FEATURE_*` są te same — w sketchu.

---

## 6. Flash the Nano (output controller)

### 6.1 Select the board

With the **Nano sketch window active**:

1. **Tools → Board → Arduino AVR Boards → Arduino Nano**
2. **Tools → Processor → ATmega328P** *(try this first)*
   - If upload fails later with `stk500_recv(): programmer is not
     responding`, change to **ATmega328P (Old Bootloader)** and retry.
     About half of the cheap clones use the old bootloader.

### 6.2 Plug in the Nano and select the port

1. Connect via USB. The on-board red power LED lights up.
2. **Tools → Port** — pick the new port:
   - Linux: `/dev/ttyUSB0` (CH340 → `ch341` driver)
   - Windows: `COM*` (whatever appears)
   - macOS: `/dev/cu.wchusbserial*`

If no port appears on Linux, run `dmesg | tail` after plugging in —
you should see `ch341-uart converter now attached to ttyUSB0`. If not,
your cable is charge-only.

### 6.3 Compile and upload

Click **Verify** (checkmark), then **Upload** (arrow). The on-board RX
and TX LEDs flicker during flashing. On success the IDE prints
`avrdude done. Thank you.`.

### 6.4 Verify it's alive

Open **Tools → Serial Monitor** — **change baud to 9600** (different
from the Pro Micro). You should see immediately after reset:

```
{"event":"ready","fw":"bcm-domain-a-v8.7"}
```

And the on-board LED (D13) gives a short flash every 2 seconds —
that's the heartbeat.

Now type a test command into the Serial Monitor input box. Make sure
the line-ending dropdown is set to **Newline**, then send:

```
{"cmd":"ping"}
```

Reply:

```
{"event":"pong"}
```

Try the 7" display backlight (PWM 50 %). With nothing wired you can't
see anything change, but no error means the firmware accepted it:

```
{"cmd":"backlight","display":"large","brightness":50}
```

Ask the Nano for its current state:

```
{"cmd":"status"}
```

Reply (something like):

```
{"event":"status","active_slot":"none","ble_mac_set":false,"ble_rssi_threshold":-80,"window_down_needs_tag":true,"trunk_ble":true,"codes":[0,0,0,0,0,0,0,0]}
```

A fresh sketch has no learned RF codes (all zeros) and no BLE MAC set
yet. The next two sub-sections walk you through learning both.

### 6.5 Learn the window remote (one-time)

The Nano stores 8 RF codes in EEPROM, one per window direction. Pair
each button of your 4-button 433 MHz keyfob to a (window, direction)
slot. The natural mapping for a 4-button remote is:

| Remote button | Slot you assign it to | Effect |
|---------------|----------------------|--------|
| Button 1 | `FL_DOWN` (then loop into `FR_DOWN` via JSON) | Lower front windows |
| Button 2 | `FL_UP`   (then `FR_UP`)   | Raise front windows |
| Button 3 | `RL_DOWN` (then `RR_DOWN`) | Lower rear windows |
| Button 4 | `RL_UP`   (then `RR_UP`)   | Raise rear windows |

If your remote sends the same code on press-and-hold (most do), the
Nano keeps the relay engaged for as long as the code keeps arriving
and releases ~250 ms after you let go. A hard safety cutoff at 8 s
prevents the relay sticking on and burning out the window motor: after
the cutoff the button must be released before the window moves again.
Reversing a window (UP straight to DOWN or back) waits 300 ms so the
motor never gets an instant polarity change. Never pair one button to
both directions of the same window: the Nano ignores such a slot pair.

**Lowering needs the BLE tag.** By default `*_DOWN` works only when the
paired tag (§ 6.6) was seen in the last 10 s; raising always works. The
first press starts a scan and reports
`{"event":"window_denied","reason":"no_key"}`. Keep the button held: the
window starts moving as soon as the tag answers (up to about 2.5 s). See
§ 6.8 for the reason and the switch.

Procedure (run in Serial Monitor with Newline line-ending):

1. Send `{"cmd":"learn_window","slot":"FL_DOWN"}` → expect
   `{"event":"learn_window_armed","slot":"FL_DOWN"}`.
2. Press Button 1 on the remote briefly. The Nano captures the code
   and replies `{"event":"learned","slot":"FL_DOWN","code":1234567}`.
3. Repeat for the other 7 slots. To pair Button 1 to both `FL_DOWN`
   and `FR_DOWN` (so it drops both front windows together), arm
   `FR_DOWN` and press the *same* Button 1 — the code is recorded
   into the second slot too, and both windows then move together
   (firmware v8.7; older versions moved only the first one).
4. Verify with `{"cmd":"status"}` — all 8 entries in the `codes` array
   should be non-zero.

After learning, just press buttons on the remote (no Serial Monitor
needed) and the Nano emits `{"event":"window","slot":"…"}` while you
hold, and `{"event":"window_release",…}` when you let go.

### 6.6 Pair the BLE tag (one-time)

The HM-10 must be wired up first — see § 7 for the wiring table.

> **Not yet checked on the real module:** according to the HM-10
> datasheet `AT+DISC?` works only in the central role, and modules ship
> as peripherals. If every scan ends with `no_key` / `no BLE device
> found`, connect the HM-10 to a 3.3 V USB-UART adapter once and send
> (9600 baud, no line ending) `AT+ROLE1`, then `AT+IMME1`, then
> `AT+RESET`. The scan reply must also contain `OK+RSSI:`; some firmware
> versions add it only after `AT+SHOW` is set (see your module's manual).

The simplest path is **learn-by-scan**: with the BLE tag close to the
HM-10 antenna (within 30 cm), send:

```
{"cmd":"learn_ble"}
```

The Nano triggers a 5 s discovery scan and picks the device with the
strongest RSSI. Reply (example):

```
{"event":"ble_learned","mac":"AA1122334455","rssi":-42}
```

If you have multiple BLE devices nearby, the strongest-RSSI heuristic
might pick the wrong one. Set the MAC explicitly instead:

```
{"cmd":"set_ble_mac","mac":"AA1122334455"}
```

Tune the proximity threshold (lower number = farther away):

```
{"cmd":"set_ble_rssi","threshold":-75}
```

Accepted range: -120 to -20. The same threshold decides about the trunk
and about lowering the windows.

Defaults to -80 dBm (≈ 5 m line-of-sight with an iTag).

Test: press the trunk button.

- Tag in pocket nearby → `{"event":"trunk","rssi":-52}` + 200 ms relay pulse.
- Tag in another room → `{"event":"trunk_denied","reason":"weak","rssi":-95}`.
- Tag not advertising / out of range → `{"event":"trunk_denied","reason":"no_key"}`.

### 6.7 Optional — wipe EEPROM and start over

```
{"cmd":"clear"}
```

Replies `{"event":"cleared"}` — all 8 window codes and the BLE MAC are
forgotten, the switches from § 6.8 return to their defaults, and you can
re-learn from scratch.

### 6.8 What this protects against, and what it does not

- **The window remote sends a fixed code.** Anyone nearby can record one
  press with a cheap receiver and replay it later. That is why lowering
  also needs the BLE tag. Raising does not.
- **The BLE "key" is only a MAC address.** The tag broadcasts it in the
  open, so a phone or an ESP32 can imitate it. Somebody who recorded the
  remote **and** cloned the tag can still lower the windows; somebody who
  cloned the tag can open the trunk after pressing the physical button.
- A real fix needs different hardware: a rolling-code remote (e.g.
  KeeLoq) with a matching receiver, and a tag that answers a random
  challenge (e.g. an ESP32 with HMAC).

Two switches, stored in EEPROM, both `true` by default:

| Command | Effect |
|---------|--------|
| `{"cmd":"set_policy","window_down_needs_tag":false}` | Lowering works with the remote alone (**replayable**, use only if you accept it) |
| `{"cmd":"set_policy","trunk_ble":false}` | The trunk button never opens the trunk (`trunk_denied`, reason `disabled`) |

Set both in one command if you like. Reply: `{"event":"policy_saved"}`.
From the BCM side the same switch is the `vehicle.cmd.set_nano_policy`
event.

### 6.9 Fixed port names for both Nanos

Both Nanos use the same CH340 chip, so `/dev/ttyUSB0` and `/dev/ttyUSB1`
can swap after a reboot. Fill in and install both templates, each has the
steps in its header:

- `config/udev/99-bcm-nano-output.rules` → `/dev/ttyBCM_NANO` (this Nano,
  the default of `central_lock.port`)
- `config/udev/99-bcm-sensor-hub.rules` → `/dev/ttyBCM_SENSOR`

Until the rule is installed the `central_lock` module logs one
"not available" warning and keeps retrying; it never touches another port.

---

## 7. Wiring quick-reference — Arduino Nano (always-on Domain A)

Wire as you build out each subsystem; you don't need everything at once.
Starting from a bare Nano, the minimum to drive the displays is just
GND + D9/D10 to the panels' PWM pads. The window remote and trunk-BLE
features layer on top.

| Pin | Function | Wire to |
|-----|----------|---------|
| **D2**  | **433 MHz RXB6 data input**          | **RXB6 DATA pin** |
| **D3**  | **HM-10 RXD** (Nano TX → HM-10)       | **HM-10 RXD** |
| **D4**  | **HM-10 TXD** (HM-10 → Nano RX)       | **HM-10 TXD** |
| D5  | Trunk relay (200 ms pulse)             | Relay module IN1 |
| D6  | Trunk button input (pull-up)           | **NO momentary switch → GND** |
| D7  | Front-Left  UP   relay (hold)          | Relay module IN2 |
| D8  | Front-Left  DOWN relay (hold)          | Relay module IN3 |
| **D9**  | **main 10.1" display backlight PWM**  | **Display "PWM" pad** |
| **D10** | **second 6.86" display backlight PWM** | **Display PWM pad (M_PWM)** |
| D11 | Front-Right UP   relay (hold)          | Relay module IN4 |
| D12 | Front-Right DOWN relay (hold)          | Relay module IN5 |
| D13 | Status LED (on-board, no wiring)       | — |
| A0  | Rear-Left   UP   relay (hold)          | Relay module IN6 |
| A1  | Rear-Left   DOWN relay (hold)          | Relay module IN7 |
| A2  | Rear-Right  UP   relay (hold)          | Relay module IN8 |
| A3  | Rear-Right  DOWN relay (hold)          | Relay module IN9 |
| A4  | reserved (I2C SDA, future expansion)   | — |
| A5  | reserved (I2C SCL, future expansion)   | — |
| 5V  | Logic supply                           | Relay module VCC, RXB6 VCC, HM-10 VCC |
| GND | Ground (common!)                       | Relay module GND, **display GND pads**, RXB6 GND, HM-10 GND, trunk button COM |
| Vin (7-12V) | unused                          | Leave empty. The Nanos are fed on the **5V** pin from the MP1584 buck (5.0 V, behind F10 3 A); the LM2596 feeds only the display backlight (SCHEMATY_POLACZEN.md §10.3, wires 13a and 25) |

> **Common ground is mandatory:** every module — the displays, the
> relay board, RXB6, HM-10, the trunk button — shares a single ground
> with the Nano. Without it the M_PWM gate has no reference and the
> RXB6/HM-10 see noise.

> **HM-10 wiring gotcha:** the HM-10's RXD pin is *the input you
> drive*. So Nano D3 (`PIN_BLE_TO`) goes to HM-10 **RXD**, and HM-10
> **TXD** comes back to Nano D4 (`PIN_BLE_FROM`). The labels look
> reversed at first glance — they are correct.

> **Display PWM input** on the 7" Waveshare "Display-D" board: the on-
> board N-MOSFET on M_PWM accepts 0-5 V logic-level PWM directly, no
> level shifter needed.

> **Important — common ground:** the display's `GND` pad **must** be
> tied to the Nano's GND, otherwise the M_PWM gate has no reference
> and the backlight won't respond. Run a single wire from any Nano GND
> pin to the display GND pad.

> **5 V logic on the display PWM input:** the 7" Waveshare-style
> Display-D board has an N-MOSFET on `M_PWM`. The Nano outputs 0–5 V
> logic on D9/D10, which is well above the MOSFET's gate threshold.
> No level shifter needed.

---

## 7b. Wiring quick-reference — Arduino Nano #2 (vehicle sensor hub)

All switch inputs use the internal pull-ups — wire each switch between
the pin and **chassis GND** (active LOW). The 12 V ignition signal MUST
go through a PC817 optocoupler, never directly to a pin.

| Pin | Signal | Notes |
|-----|--------|-------|
| D2-D5 | Door switches FL/FR/RL/RR | OEM door plunger switches ground when open |
| D6 | Bonnet switch | |
| D7 | Trunk switch | |
| D8 | Handbrake switch | LOW = engaged |
| D9 | Ignition (via **PC817**) | 12 V ACC → 4.7 kΩ → PC817 LED; collector → D9 |
| D10 | Rain sensor module DO | comparator digital output, LOW = rain |
| D11 | DS18B20 data | 4.7 kΩ pull-up to 5 V |
| D12 | HC-SR04 TRIG (shared ×4) | only with `FEATURE_PARK` |
| A0-A3 | HC-SR04 ECHO FL/FR/RL/RR | **1 kΩ/2 kΩ divider from 5 V!** |
| A4/A5 | Cruise / Immo (optional) | `FEATURE_CRUISE` / `FEATURE_IMMO` |
| D13 | Airbag OK (optional) | shares the on-board LED — prefer leaving off |

Every input group is compiled in/out with a `#define FEATURE_*` switch at
the top of `sensor_hub.ino` — disable what you don't wire and the pins are
freed. `FEATURE_PARK` is **off by default** (parking sensors are normally
handled by the parking module; enable only if the HC-SR04s hang off this
Nano instead).

Verify it talks (115200 baud):

```bash
picocom -b 115200 /dev/ttyUSB1
# expect lines like:
#   DOOR:FL=0,FR=0,RL=0,RR=0,BONNET=0,TRUNK=0
#   HBRAKE:1
#   IGN:0
#   TEMP:21.4
```

`src/input/arduino_serial.py` auto-detects the port and publishes these
as `vehicle.*` events on the BCM bus (doors → alarm, rain → wipers, etc.).

## 8. Powering the boards in the car

Once both sketches are flashed and verified, everything goes onto the
one buffered 12 V rail (`docs/X86_PLATFORM_SETUP.md` § 2,
`docs/ZASILANIE_BUFOROWANE.md` § 2). What differs is where each board
takes its 5 V from:

**Pro Micro — on the M910q's USB (sleeps with it)**

The Pro Micro plugs into the **powered USB hub** that sits on the
M910q. It is up whenever the M910q is running (ignition ON, or a wake
from the parking features). When the M910q sleeps in S3 its USB ports
go dark — the Pro Micro is off, which is fine because none of its
features are needed while parked.

**Nano #1 / Nano #2 + HM-10 + RXB6 + relays — always on, own 5 V**

The Nanos run continuously from the buffered rail via a 12 V → 5 V buck
converter feeding the **5V** pin (see the note below). Its USB cable still goes to the M910q's hub so the BCM can
send `backlight` commands when it's awake — but the Nano keeps
running even with USB disconnected, because its 5V pin is fed by the
MP1584 buck.

> **Important — don't power the Nano from two sources at once.**
> The buck output (5.0 V) goes to the Nano's **5V** pin, not Vin. In
> the car, **cut the VBUS (red) wire in the Nano's USB cable**
> (SCHEMATY_POLACZEN.md §10.5): the USB port is dead while the M910q
> sleeps, data works without VBUS, and two 5 V sources tied together
> are an avoidable risk. On the bench, power the Nano from USB only
> and leave the buck disconnected.

Confirm both boards enumerate when the M910q is on:

```bash
ls -l /dev/ttyACM* /dev/ttyUSB*
# /dev/ttyACM0 → Pro Micro
# /dev/ttyUSB0, /dev/ttyUSB1 → the Nanos (order varies, see § 6.9)
```

Confirm permissions (you should be in `dialout`):

```bash
groups | grep dialout
```

The BCM Python code opens the fixed names from § 6.9
(`src/input/arduino_serial.py` and `src/vehicle/central_lock.py`).
Check `journalctl -u bcm-headunit | grep -i arduino` after boot.

---

## 9. Common errors and fixes

| Symptom | Cause / fix |
|---------|-------------|
| Upload fails: `avrdude: ser_open(): can't open device '/dev/ttyACM0': Permission denied` | You aren't in the `dialout` group, or you haven't logged out/in since adding yourself. Run `sudo usermod -aG dialout $USER`, then **reboot**. |
| Upload fails: `avrdude: stk500_recv(): programmer is not responding` (Nano) | Wrong bootloader. **Tools → Processor → ATmega328P (Old Bootloader)** and retry. |
| Upload fails: `avrdude: butterfly_recv(): programmer is not responding` (Pro Micro) | Bootloader window closed. Click Upload, then double-tap RST→GND on the Pro Micro within 750 ms. |
| Serial Monitor shows garbage characters | Wrong baud rate. Pro Micro = **115200**, Nano = **9600**. |
| `Library ArduinoJson not found` at compile time | Open Library Manager and install the ArduinoJson package (v7.x). |
| `JsonDocument has no member named …` at compile time | You installed ArduinoJson **v6** instead of **v7**. Uninstall and install the latest. |
| Nano not detected on Linux (no `/dev/ttyUSB0`) | Cable is charge-only; or the CH340 didn't enumerate. Run `dmesg \| tail` after plugging in. |
| Nano not detected on Windows | Install the CH340 driver from WCH (link in §2). |
| 7" display brightness doesn't change when you send `backlight` commands | Check the GND wire between Nano and display PWM pad. Check D9 is going to the display PWM pad (multimeter, ~2.5 V at 50 % duty). |
| Pro Micro acts as a keyboard and types stuff into your editor | Normal during reset — it's a feature, not a bug. Switch focus to Serial Monitor while testing. |
| Pro Micro: `LUXSENS:NONE` (and no `LUX:` lines) | No light sensor found on D2/D3 (the board retries every 10 s quietly): check VCC 5 V / GND / SDA (D2) / SCL (D3), cable ≤ 1 m, and SDA/SCL idle level 3.6–4.2 V — `SCHEMATY_POLACZEN.md` §4.4.5. |
| Pro Micro: `LUX:` / `GAUGE:` lines stop while the port is open but nobody reads it | By design — telemetry is best-effort and is skipped when the USB buffer is full, so a stalled host cannot trip the watchdog. Lines resume as soon as the host reads again. |
| Pro Micro: `OSD TEST` replies but the screen does not change | PC817 output polarity on the OSD switch — swap collector/emitter, or the panel needs longer presses (`OSD T 150 200`) — `SCHEMATY_POLACZEN.md` §4.4.4. |

---

## 10. What to do next

Once both Arduinos are flashed and verified:

- Wire the display PWM pads to **Nano D9 (main 10.1") and D10 (second 6.86")**
  plus a common GND, then verify in Serial Monitor with
  `{"cmd":"backlight","display":"large","brightness":20}` and watch the
  screen dim.
- Wire the RXB6 receiver to D2 + 5V + GND and learn the four window
  keyfob buttons (§ 6.5). With nothing else wired you'll see
  `{"event":"window","slot":…}` lines in Serial Monitor — confirms
  the RF decode works before you wire any motor relays.
- Wire the HM-10 to D3/D4 + 5V + GND and pair your BLE tag (§ 6.6).
  Once paired, the trunk button + tag combination will fire the
  trunk relay.
- Build out the 9 relay outputs (4 window pairs + trunk) on the
  10-channel relay module. Test each relay channel with the keyfob
  before connecting it to the car wiring.
- Turn on `modules.central_lock` in `config/local.yaml`.
  `src/vehicle/central_lock.py` then forwards `power.backlight_brightness`
  events to this Nano, so auto-brightness and the Settings screen drive the
  real hardware.

> **Note — features not on this Nano.** The earlier project docs
> mentioned the same Arduino driving headlights, horn, wipers, and
> blinkers as part of a "replace the OEM body computer" concept. That
> idea has been dropped — the original Alfa 156 systems stay
> untouched. If you ever want those outputs back, run a *second*
> Nano that sleeps with the M910q, with a slimmer sketch; the pin budget on this
> always-on Nano is fully committed to the new windows + trunk + BLE
> scope.

You now have a working, debuggable two-Arduino bridge between the
M910q and the car, with always-on window + trunk remote control.
Have fun.
