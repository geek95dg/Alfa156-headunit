# Wdrożenie BCM v8.5 na Lenovo ThinkCentre M910q

Skonsolidowana instrukcja wdrożeniowa head unitu do Alfa Romeo 156 1.9 JTD 8V
na **platformie produkcyjnej x86 — Lenovo ThinkCentre M910q Tiny**.

Dokument opisuje **faktyczny stan repozytorium** — każda komenda, ścieżka
i nazwa pliku odnosi się do tego, co jest w drzewie. Miejsca, w których
dokumentacja źródłowa jest niespójna albo kod odbiega od opisu, są
oznaczone jako ⚠.

**Zasilanie buforowane** (bufor CSB HR1221W w dwóch koszach, ładowanie 2 × XY-SK120, blokada przeładowania,
step-up 20 V) ma osobny dokument: **[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md)**.

---

## Spis treści

1. [Zakres i warunki wstępne](#1-zakres-i-warunki-wstępne)
2. [Sprzęt](#2-sprzęt)
3. [Zasilanie — streszczenie](#3-zasilanie--streszczenie)
4. [BIOS](#4-bios)
5. [System operacyjny](#5-system-operacyjny)
6. [Instalacja BCM](#6-instalacja-bcm)
7. [Usługi systemd](#7-usługi-systemd)
8. [Boot, splash, kiosk](#8-boot-splash-kiosk)
9. [Suspend i wybudzanie](#9-suspend-i-wybudzanie)
10. [Wyświetlacze i dotyk](#10-wyświetlacze-i-dotyk)
11. [Arduino — trzy płytki](#11-arduino--trzy-płytki)
12. [K-Line / OBD](#12-k-line--obd)
13. [WiFi i Android Auto](#13-wifi-i-android-auto)
14. [Audio](#14-audio)
15. [Konfiguracja modułów](#15-konfiguracja-modułów)
16. [Odbiór techniczny](#16-odbiór-techniczny)
17. [Diagnostyka](#17-diagnostyka)
18. [Reset i ponowna instalacja](#18-reset-i-ponowna-instalacja)
19. [Znane rozbieżności](#19-znane-rozbieżności)
20. [Wyświetlacz pomocniczy 1,8" na ESP32](#20-wyświetlacz-pomocniczy-18-na-esp32)

---

## 1. Zakres i warunki wstępne

### Co ten dokument obejmuje

Pełną ścieżkę od pustego M910q do działającego head unitu w aucie:
sprzęt → zasilanie → BIOS → OS → BCM → usługi → kiosk → peryferia → odbiór.

### Czego nie obejmuje

| Temat | Gdzie szukać |
|-------|--------------|
| Symulacja na laptopie (bez sprzętu) | [`URUCHOMIENIE.md`](URUCHOMIENIE.md) § 1 |
| **Wariant testowo-rozwojowy** (AA + dźwięk + SWC, reszta wyłączona) | [`WDROZENIE_TESTOWE.md`](WDROZENIE_TESTOWE.md) |
| Szczegóły zasilania buforowanego | [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) |
| Tabele połączeń, przekroje, kolejność montażu | [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) |
| Rozmieszczenie podzespołów w aucie | [`../schematics/vehicle_layout_m910q.svg`](../schematics/vehicle_layout_m910q.svg) |
| Pierwsze wgranie firmware na Arduino (od zera) | [`ARDUINO_OD_ZERA.md`](ARDUINO_OD_ZERA.md) |
| Okablowanie Arduino pin-po-pinie | [`ARDUINO_SETUP_GUIDE.md`](ARDUINO_SETUP_GUIDE.md) |
| Podsłuch K-Line, poznawanie PID-ów | [`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) |
| Wersja ilustrowana (12 rozdziałów HTML) | [`x86-production/index.html`](x86-production/index.html) |
| Referencja krok-po-kroku (EN) | [`X86_PLATFORM_SETUP.md`](X86_PLATFORM_SETUP.md) |
| Platformy Orange Pi / VM | [`../Archive/README.md`](../Archive/README.md) |

### Warunki wstępne

- M910q sprawny, z dyskiem NVMe i pamięcią
- Pendrive ≥ 2 GB na obraz instalacyjny Debiana
- Klawiatura i monitor na czas instalacji (potem niepotrzebne)
- Dostęp do sieci (pobieranie pakietów)
- Podstawowe narzędzia elektryczne: multimetr, zaciskarka, lutownica

### Kolejność prac

Zalecana kolejność to **najpierw komplet software'u na biurku**, dopiero
potem zabudowa w aucie. Diagnostyka układu, który leży na stole, jest
nieporównanie łatwiejsza niż tego samego układu wciśniętego za deskę
rozdzielczą.

```
1. Sprzęt + BIOS + OS + BCM na biurku              (§2, §4–§7)
2. Wyświetlacze, dotyk, kiosk, splash              (§8, §10)
3. Arduino + K-Line + audio na stole               (§11, §12, §14)
4. Testy zasilania buforowanego na stole           (ZASILANIE_BUFOROWANE.md §11)
5. Zabudowa w aucie                                (ZASILANIE_BUFOROWANE.md §11 etap 3+)
6. Odbiór techniczny                               (§16)
```

---

## 2. Sprzęt

### 2.1 Lenovo ThinkCentre M910q Tiny

| Element | Specyfikacja |
|---------|--------------|
| CPU | Intel i5-6400T (4C/4T, 2,2–2,8 GHz, Skylake) |
| GPU | Intel HD 530 — sprzętowe dekodowanie VAAPI |
| RAM | 8 GB DDR4 2400 |
| Dysk | 256 GB NVMe SSD |
| WiFi/BT | **MediaTek MT7921** (M.2 Key E) — wymiana za fabryczny Intel 8265 |
| Wyjścia obrazu | **2× DisplayPort** |
| USB | 6× USB 3.0 + 1× USB-C |
| Zasilanie | 65 W, 20 V, gniazdo firmowe Lenovo |
| Obudowa | 1 litr — mieści się za deską rozdzielczą |

**Wymiana karty WiFi jest obowiązkowa.** Fabryczny Intel 8265 nie daje
stabilnego P2P-GO na 5 GHz i cierpi na resety tx-timeout przy Bluetooth.
MT7921 (PCIe `[14c3:7961]` + BT po USB `[0489:e0cd]`) obsługuje P2P-GO na
kanale 149, 80 MHz VHT, 30 dBm oraz A2DP i HFP bez problemów. Wymaga pakietu
`firmware-mediatek` z sekcji non-free-firmware.

**Orientacja montażu:** poziomo, logo do góry. Pionowo działa, ale nieco
gorzej chłodzi. M910q ma otwory VESA 100 na spodzie — najprościej zrobić
wspornik. Wszystkie kable spinaj opaskami, bo na dziurach będzie grzechotać.

### 2.2 Lista sprzętu — etap 1 (rdzeń)

| # | Element | Model / spec | Szt. | Cena (PLN) |
|---|---------|--------------|------|-----------|
| 1 | Mini-PC | Lenovo M910q Tiny (i5-6400T, 8 GB, 256 GB) — używany | 1 | 200–400 |
| 2 | Karta WiFi + BT | Fenvi FU-AX1800 (MT7921, WiFi 6 + BT 5.2) | 1 | 120–180 |
| 3 | Przetwornica step-up | **1200 W / 20 A, 8–60 V → 12–80 V**, ustawiona na 20,0 V, w skrzynce pod deską obok M910q (odcinek 20 V ~0,5–1 m, 4 mm²) — test po zakupie: `ZASILANIE_BUFOROWANE.md` §3.4 | 1 | 45–60 |
| 4 | Wyświetlacz główny | **Waveshare 10.1HP-CAPLCD** (10,1" IPS 1280×800, dotyk USB, DDC/CI) albo 10.1DP-CAPLCD | 1 | 330–750 |
| 5 | Wyświetlacz drugi *(opcjonalny)* | **6,86" widescreen 1280×480**, bez dotyku | 0–1 | 150–300 |
| 6 | Przejściówki DP → HDMI | pasywne, kablowe | 2 | 20–30 |
| 7 | DAC USB | pudełko **ES9038Q2M** z wyjściem RCA (USB Audio Class 2, bez sterowników) — [AliExpress](https://www.aliexpress.com/w/wholesale-ES9038Q2M-USB-DAC-RCA.html), [Allegro](https://allegro.pl/listing?string=DAC%20ES9038Q2M%20USB%20RCA); zapas budżetowy: [Behringer UCA202](https://www.thomann.pl/behringer_ucontrol_uca_202.htm) (75–115 zł) | 1 | 120–200 |
| 8 | Wzmacniacz | płytka **TDA7850** 4-kanałowa (4 × 30 W / 4 Ω przy 14,4 V, 10 % THD; często z BA3121) — [Allegro](https://allegro.pl/listing?string=TDA7850%20wzmacniacz%204x50W), [AliExpress](https://www.aliexpress.com/w/wholesale-TDA7850-4x50W-amplifier-board.html); zapas: płytka **TDA7388** (15–40 zł, [Allegro](https://allegro.pl/listing?string=TDA7388%20wzmacniacz), [AliExpress](https://www.aliexpress.com/w/wholesale-TDA7388-amplifier-board.html)); radiator ~1 °C/W (w cenie) | 1 | 60–130 |
| 9 | Zasilanie i sterowanie wzmacniacza (pod deską) | **F14** ATO 20 A w hermetycznej oprawce inline na 4–6 mm² przy bloku wejściowym skrzynki, krótki przewód 4–6 mm², przekaźnik **KA** Bosch 0 332 209 150 (12 V / 30 A) z podstawką 5-pin i 1N4007, **F15** 1 A na płytce B, moduł przekaźnika 5 V SRD-05VDC z transoptorem (zasilany z USB M910q) | kpl. | 60–150 |
| 9a | Okablowanie audio | krótki RCA ekranowany 2 × 0,5–1 m, rozgałęźniki Y, krótki przewód 1,5 mm² od wzmacniacza do przejściówki ISO; w razie przydźwięku izolator masy RCA 1:1 ([Allegro](https://allegro.pl/listing?string=izolator%20masy%20RCA%20separator), 20–40 zł) | kpl. | 40–90 |
| 9b | Przejściówka ISO radia | męski wtyk ISO A + B z przewodami albo przejściówka ISO męsko-żeńska — głośniki przez fabryczne **ISO B**, sygnał zapłonu z **ISO A7** ([Allegro](https://allegro.pl/listing?string=przej%C5%9Bci%C3%B3wka%20ISO%20radio%20m%C4%99ska)) | 1 | 15–30 |
| 9c | Para zasilająca bagażnik → deska | **10 mm² OFC** czerwony ~5 m + czarny ~5 m ([Allegro](https://allegro.pl/listing?string=przew%C3%B3d%2010mm2%20OFC%20miedziany)), **F7 MIDI 40 A** z oprawką przy banku ([Allegro](https://allegro.pl/listing?string=bezpiecznik%20midival%2040A)), oczka M8/M6 na 10 mm², zaciskarka młotkowa / hydrauliczna do 10 mm²; szczegóły: `ZASILANIE_BUFOROWANE.md` §8a.2 | kpl. | 150–300 |
| 9d | Skrzynka pod deską | mała obudowa ABS albo aluminiowa z wentylacją, blok rozdzielczy (np. 4 × M6 albo 2 wejścia / 4 wyjścia) na wejście 10 mm², kołek punktu gwiazdy | 1 | 40–90 |
| 10 | Interfejs K-Line | FT232RL (USB-UART; nie CP2102) + L9637D (SO-8) + rezystor 510 Ω | 1 | 30–60 |
| 11 | Hub USB | 7-portowy USB 3.0 **z własnym zasilaniem** | 1 | 40–60 |
| 12 | Kable | 2× DP-HDMI, USB-A, zasilanie, RCA | — | 50–80 |

Etapy 2–4 (kamery, czujniki, wejścia, subwoofer, czujnik deszczu) są
w [`x86-production/01-bom.html`](x86-production/01-bom.html).

**Pełna, aktualna lista zakupowa z linkami** (zasilanie, ekran, K-Line,
przyciski, wzmacniacz): [`LISTA_ZAKUPOWA.md`](LISTA_ZAKUPOWA.md).

### 2.3 Rozmieszczenie USB

Trzy urządzenia i moduł przekaźnika KA idą **bezpośrednio w port M910q**,
reszta przez hub. Wszystko to siedzi z przodu, przy nogach pasażera — obok
skrzynki pod deską i wzmacniacza:

```
Porty USB M910q
  ├── Hub USB (zasilany, 7 portów)
  │     ├── Arduino Pro Micro   (wejścia: SWC, przyciski, enkoder)
  │     ├── Arduino Nano #1     (wyjścia: przekaźniki, PWM podświetlenia)
  │     ├── Arduino Nano #2     (sensor hub: drzwi, zapłon z ISO A7, deszcz, DS18B20, napięcie banku)
  │     ├── FT232RL / kabel KKL (K-Line / OBD)
  │     ├── GPS NEO-M8N
  │     ├── Modem LTE Huawei E3372
  │     └── Mikrofon USB
  ├── DAC USB (ES9038Q2M)       ← bezpośrednio, nie przez hub
  │     └── RCA 0,5–1 m → rozgałęźniki Y → wzmacniacz TDA7850 (obok)
  ├── moduł przekaźnika KA (zasilanie z portu USB) ← bezpośrednio, nie przez hub
  │     └── styk NO: F15 (płytka B, za LVD) → cewka KA
  └── Graber AHD 4-kanałowy     ← bezpośrednio, nie przez hub
```

**Dlaczego bezpośrednio:** DAC to urządzenie USB Audio Class 2 — hub dokłada
opóźnienie i rywalizację o pasmo. Graber przesyła cztery strumienie 720p
jednocześnie; na hubie zaczyna gubić klatki. Moduł przekaźnika KA bierze
z portu tylko 5 V: musi to być port M910q, bo hub jest zasilany z bufora
i trzymałby 5 V w S3 — wzmacniacz grałby dalej. DAC też jest zasilany z USB
M910q, więc i on gaśnie razem z BCM.

---

## 3. Zasilanie — streszczenie

Pełny opis: **[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md)**.
Tutaj tylko to, co trzeba wiedzieć, żeby zrozumieć resztę wdrożenia.

![Tor zasilania](../schematics/power_buffered_m910q.svg)

**Wszystko wisi na jednej szynie buforowanej.** Zapłon nie odcina żadnego
odbiornika — jest sygnałem, który Arduino zamienia na impuls na styki
**przycisku zasilania M910q**:

| Stan | Pobór z banku | Postój (7 pakietów, 35,7 Ah) |
|------|---------------|------------------------------|
| Praca | ≈ 50–75 W, czyli ≈ 4–6 A z banku (przyjęte 5 A) | ~3,6 h przy zgaszonym silniku |
| Praca + muzyka | ≈ 7–9 A (5 A + 2–4 A wzmacniacz) | ~2,0–2,6 h, potem LVD gasi M910q i KA |
| **S3** (kluczyk OFF) | 200–460 mA + prąd jałowy step-upu | ~1,6–3,7 dnia (bez prądu jałowego) |
| **Wyłączony** (impuls 5 s po 2 h) | 50–150 mA + prąd jałowy step-upu | ~5,0–14,9 dnia (bez prądu jałowego) |

Przekaźnik zapłonu przed odbiornikami nie istnieje: w torze mocy są K1
(ładowanie), przekaźnik LVD i KA (gałąź wzmacniacza, załączany pracą BCM,
nie zapłonem — §14).
Uzasadnienie i porównanie z porzuconym dawniej modelem z przekaźnikiem
odcinającym komputer: [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §2.2.

Między akumulatorem auta a head unitem stoi **bank 7 × CSB HR1221W F2**
(12 V / 5,1 Ah AGM, łączone równolegle — razem **35,7 Ah** przy niezmienionym
napięciu 12 V) w **dwóch stalowych koszach 4 + 3 w bagażniku**, przy grodzi
za tylną kanapą (≈ 16,8 kg z koszami). Ładują go **dwie XY-SK120**
(buck-boost CC-CV, **CV 14,40 V, CC 5,0 A każda** — netto do banku ≈ 5 A
przy suficie katalogowym 14,7 A), każda z własnym rozłącznikiem
nadnapięciowym **XH-M603** (15,30 V); przed głębokim rozładowaniem chroni
**XH-M609** jako LVD (11,0 / 12,60 V). M910q zasila — **stale**, bez
przekaźnika zapłonu — **przetwornica step-up 1200 W / 20 A ustawiona na 20 V**,
stojąca pod deską obok niego.

**Co gdzie stoi** (szczegóły:
[`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §2,
[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §8a):

| Miejsce | Elementy |
|---------|----------|
| Bagażnik | bank 7 × HR1221W z FB1…FB7 i blokami L+/L−/P+/P−, tor ładowania (F1 przy rozruchowym, K1, 2 × XY-SK120, 2 × XH-M603, FC1/FC2, F12, płytka A), rozłącznik masy S1, punkt masy przy banku, **F7 MIDI 40 A** |
| Trasa do przodu | **jedna para 10 mm² OFC** (czerwony z F7, czarny powrót do punktu masy przy banku) + cienkie: sygnał cewki K1 (FK 1 A z przodu) i pomiar napięcia banku 0,5 mm² (1 A przy banku) |
| Skrzynka pod deską (strona pasażera) | blok wejściowy, **XH-M609** (LVD), płytka B z F8–F11, F13, F15, step-up 20 V, **F14 ATO 20 A + KA** (gałąź wzmacniacza przed LVD), punkt gwiazdy mas przodu — **bez** połączenia z karoserią |
| Przy M910q | DAC USB, wzmacniacz TDA7850 → przejściówka ISO → fabryczne głośniki, buki LM2596 / MP1584, Arduino, hub USB |

Spadek na parze 10 mm² (pętla ≈ 15,5 mΩ) to ≈ 0,31 V przy 20 A
i ≈ 0,1 V przy samym PC — LVD z przodu odcina więc odrobinę wcześniej, po
bezpiecznej stronie; nastawy 11,00 / 12,60 V zostają.

**Konsekwencje dla software'u:**

- BCM **nie startuje z bootu** — startuje go `bcm-ignition-watcher`
  w reakcji na sygnał zapłonu z Arduino (§7),
- BIOS musi mieć **After Power Loss = Power On** (§4), inaczej maszyna nie
  wstanie po zaniku zasilania,
- przycisk zasilania jest przechwycony przez `acpid` i wykonuje czysty
  suspend do S3 (§9), a nie shutdown,
- limit poboru pakietu CPU (RAPL) **nie jest potrzebny** — przetwornica
  1200 W / 20 A ma zapas na pełne 65 W; usługa `bcm-power-cap` zostaje jako opcja
  (cichsza praca, niższa temperatura) —
  [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §3.5a.

---

## 4. BIOS

Wejście: **F1** przy starcie.

| Ustawienie | Ścieżka | Wartość | Po co |
|-----------|---------|---------|-------|
| **After Power Loss** | Power | **Power On** | maszyna wstaje sama po zaniku zasilania (zapad przy rozruchu, powrót po LVD) |
| **Fast Boot** | Startup | Enabled | skraca POST |
| **Secure Boot** | Security | Disabled | wymagane przez kernel i sterowniki |
| **USB Legacy** | USB Setup | Disabled | skraca POST |
| **Wake on USB** | Power | **Disabled** | M910q w S3 odcina zasilanie portów USB, więc nic na USB (klawisze HID z Arduino, telefon w aucie) go nie obudzi — zostają tylko fałszywe wybudzenia. Budzi przekaźnik Nano #2 na przycisku zasilania |
| **Wake on LAN** | Power | **Disabled** | port Ethernet nie jest używany |
| **Ładowanie USB w S3/S5** (np. „USB Charging” / „Always On USB”) | Power / USB Setup | **Disabled** | port z modułem przekaźnika KA musi mieć 0 V w S3, inaczej wzmacniacz gra dalej — sprawdź multimetrem ([`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §2.6); jeśli żaden port nie ma 0 V — nie montuj, patrz [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §2.2 |

> ⚠ **After Power Loss = Power On to ustawienie krytyczne.** Przy „Last
> State" albo „Power Off" M910q nie wstanie po chwilowym zaniku napięcia
> na przetwornicy — a to zdarzy się przy pierwszym mocniejszym zapadzie.

Sprawdź też, czy BIOS ma włączone **S3 (nie Modern Standby / S0ix)** —
weryfikacja w §9.

---

## 5. System operacyjny

### 5.1 Instalacja Debiana 13 (Trixie)

Obraz **netinst amd64**, wgrany na pendrive.

Podczas instalacji:

- instalacja **minimalna** — tylko `SSH server` i `standard system utilities`,
- **bez** środowiska graficznego (X i kiosk instalujemy sami),
- włączone repozytorium **non-free-firmware** (potrzebne dla MT7921).

### 5.2 Po instalacji

```bash
# sudo dla użytkownika
su -
apt install -y sudo
usermod -aG sudo abner
exit
# wyloguj się i zaloguj ponownie

# non-free-firmware (Trixie może mieć już włączone)
sudo sed -i 's/main$/main non-free-firmware/' /etc/apt/sources.list
sudo apt update
```

### 5.3 Pakiety systemowe

```bash
sudo apt update && sudo apt upgrade -y

# rdzeń
sudo apt install -y \
    python3 python3-venv python3-full python3-dev python3-serial \
    git curl wget

# X + kiosk (w Debianie 13 pakiet nazywa się "chromium")
sudo apt install -y \
    xserver-xorg xinit x11-xserver-utils \
    unclutter chromium

# GPU Intel — sprzętowe dekodowanie wideo
sudo apt install -y intel-media-va-driver vainfo libva-drm2

# audio
sudo apt install -y pipewire pipewire-pulse wireplumber alsa-utils mpv

# WiFi + Bluetooth MediaTek MT7921
sudo apt install -y \
    firmware-mediatek bluez bluez-tools network-manager hostapd dnsmasq

# wideo / kamery
sudo apt install -y ffmpeg v4l-utils

# zarządzanie zasilaniem
sudo apt install -y acpid

# zram zamiast swapa na NVMe
sudo apt install -y zram-tools
echo -e 'ALGO=lz4\nPERCENT=50' | sudo tee /etc/default/zramswap
sudo systemctl enable zramswap

sudo reboot
```

Po restarcie weryfikacja sprzętowego dekodowania:

```bash
vainfo    # musi wypisać wpisy VAProfileH264
```

---

## 6. Instalacja BCM

### 6.1 Klon i środowisko

```bash
cd /opt
sudo git clone https://github.com/geek95dg/Alfa156-headunit.git bcm
sudo chown -R $USER:$USER /opt/bcm
cd /opt/bcm

# Debian 13 egzekwuje PEP 668 — venv jest obowiązkowy
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-x86.txt
```

### 6.2 Uprawnienia

```bash
sudo usermod -aG dialout $USER    # porty szeregowe Arduino
# wyloguj się i zaloguj ponownie
```

### 6.3 Rozdzielczość wyświetlacza

#### Dwa ekrany: 7" i 10,1"

Ten sam kod działa na obu ekranach, jakie bywają w aucie, bez zmian
w plikach: na **7" 1024×600** (dzisiejszy panel) i na **10,1" 1540×720**
(płytka „10.1" LCD Display-G”, 10,1" IPS, dotyk po USB). BCM sam rozpoznaje
ekran (`src/core/display_profile.py`), w tej kolejności:

1. **kiosk** — Chromium przy starcie zgłasza rozmiar swojego okna
   (`POST /api/display/viewport`, przyjmowane tylko z samego komputera);
2. **plik stanu** `/tmp/bcm-display.env` — zapisuje go `~/.xinitrc`
   (`config/scripts/bcm-main-display.sh`) po `xrandr --auto`;
3. **EDID** — preferowany tryb z `/sys/class/drm/card*-*/modes` (pomija mały
   ekran 1280×480; złącze można wskazać w `display.main_output`);
4. nic z powyższych — **1024×600** (7"), czyli tak jak przed 10,1".

Z rozmiaru wynika **profil**: proporcje ≥ 1,95 (1540×720, 1920×720) → `10`;
około 1024×600 → `7`; inny ekran (monitor na biurku) → `custom`. Profil daje
wartości domyślne — wszystkie tylko wtedy, gdy nie ustawiłeś własnych:

| | 7" 1024×600 | 10,1" 1540×720 |
|-|-------------|----------------|
| skala interfejsu (`display.dashboard.ui_scale`) | 1.0 | 1.1 |
| obraz AA (`multimedia.aa_fit`) | `stretch` — jak przed 10,1": płótno 1024×600, marginesy 0 | `widescreen` — marginesy 0/122 przy 720p |
| DPI AA (`multimedia.aa_dpi`) | 140 | 160 |
| szerokość ekranu głównego dla `small-display-watch.sh` | z `xrandr` (1024) | z `xrandr` (1540) |
| panel z pokrętłem (`arduino.promicro.panel: auto`) | gdy Pro Micro zgłasza `PANEL` w `FEAT:` **i** ktoś wcisnął guzik panelu | gdy Pro Micro zgłasza `PANEL` w `FEAT:` |

Na 7" Android Auto dostaje dokładnie to samo `openauto.ini` co przed
przejściem na 1540×720 (`Resolution=2`, `ScreenDPI=140`, marginesy 0, Xvfb
1024×600) — pilnuje tego test `tests/test_display_profile.py`.

**Ustawienia → Ekran** pokazuje wykryty rozmiar i skąd pochodzi oraz
przyciski *Automatycznie / 7" / 10,1"* (zapis do `config/local.yaml`
jako `display.profile`). Wymuszony profil bierze rozmiar nominalny, chyba że
wykryty ekran należy do tego samego profilu. *Przywróć domyślne* usuwa
z `config/local.yaml` własną skalę interfejsu, `aa_fit`, `aa_dpi` i stary
rozmiar `display.*.width/height` — wtedy wszystko znów idzie z profilu.
Bez przycisków, w `config/local.yaml`:

```yaml
display:
  profile: auto        # auto | 7 | 10 | custom
  main_output: ''      # np. HDMI-2 — gdy EDID ma wybrać konkretne złącze
arduino:
  promicro:
    panel: auto        # auto | true | false — panel z pokrętłem
```

Stary `config/local.yaml` z wpisanym `display.dashboard.width/height`
(albo `display.multimedia.width/height`) przy `profile: auto` jest tylko
**podpowiedzią**: wygrywa, gdy nic nie wykryto, albo gdy to rozmiar inny niż
nominalny (np. 1520×720), a wykryty ekran jest tej samej klasy. Wpisane
1024×600 lub 1540×720 są pomijane (profil i tak daje ten rozmiar) — więc
dawne ręczne 1024×600 nie zatrzyma profilu 7" na 10,1" po wymianie
(Ustawienia pokazują wtedy notkę, w logu jest ostrzeżenie). `custom` używa
wpisanego rozmiaru wprost, a wymuszone `7`/`10` go pomijają. Własne
`ui_scale`, `aa_fit` i `aa_dpi` w `config/local.yaml` zawsze wygrywają
z profilem — przed wymianą na 10,1" usuń je (*Przywróć domyślne*), jeśli
wpisałeś je pod 7".

Wymuszenie *7"* / *10,1"* w Ustawieniach na ekranie wykrytym inaczej pyta
o potwierdzenie. Zmienia skalę interfejsu i obraz AA, **nie** zmienia trybu
X (okno kiosku zostaje w rozmiarze z `xrandr`) — z jednym wyjątkiem: panel
**bez EDID** (`/sys/class/drm/card*-<złącze>/edid` pusty; jądro daje wtedy
zastępcze 1024×768). Wtedy `bcm-main-display.sh` ustawia tryb profilu
(`10` → 1540×720 przez `cvt`, `7` → 1024×600) — profil bierze z
`BCM_DISPLAY_PROFILE` w `~/.xinitrc`, a gdy tam jest `auto`, z
`display.profile` w `config/local.yaml` (czyli z Ustawień; działa od
następnego startu X). Działa to tylko z `~/.xinitrc` wygenerowanym przez
obecny `setup-x86.sh`; ze starym — wpisz tryb ręcznie w `MAIN_W`/`MAIN_H`.

**Po `git pull` na aucie z 7"** nic nie trzeba robić: baza
`config/bcm_config.yaml` nie ma już na sztywno 1540×720, a backend rozpoznaje
7" z raportu kiosku i z EDID. Wystarczy restart BCM
(`sudo systemctl restart bcm-headunit` albo restart auta; po samym restarcie
BCM kiosk zgłasza rozmiar okna ponownie, gdy wróci połączenie). Ręczne
1024×600 w `config/local.yaml` może zostać.

Jaki masz `~/.xinitrc`, zależy od tego, kiedy ostatnio uruchomiono
`setup-x86.sh` — sprawdź:

```bash
grep -n 'MAIN_W\|MAIN_FALLBACK\|bcm-main-display\|TOUCH_DEVICE' ~/.xinitrc
```

- jest `bcm-main-display` — aktualny (logika ekranu i dotyku z repozytorium,
  aktualizuje się przez `git pull`);
- `MAIN_FALLBACK_W="1540"` (albo `"1520"`) — wersja z okresu 10,1"; zapas
  używany tylko, gdy `xrandr` nie poda żadnej geometrii;
- brak obu, zapas `1024`/`600` i ścieżka `/opt/bcm/config/scripts/small-display-watch.sh`
  — wersja z czasów 7" (najpewniej ta w aucie); nowy `small-display-watch.sh`
  przyjmuje jej wywołanie.

Na 7" z działającym EDID **żadna z nich nie przeszkadza** — ponowne
uruchomienie `setup-x86.sh` jest przy 7" opcjonalne. Jedno trzeba sprawdzić:
jeśli na górze pliku stoi niepuste `MAIN_W=` / `MAIN_H=` (np. ręcznie
wpisane `MAIN_W="1540"`), wyczyść je (`MAIN_W=""`, `MAIN_H=""`).

**Wymiana na 10,1" — kolejność:**

1. Jeszcze na 7": Ustawienia → Ekran → *Przywróć domyślne* (usuwa ręczne
   1024×600, `ui_scale`, `aa_fit`, `aa_dpi` z `config/local.yaml`).
2. **Obowiązkowo** wygeneruj `~/.xinitrc` od nowa:
   `config/scripts/setup-x86.sh` (albo przynajmniej wpisz w starym
   `TOUCH_DEVICE` nazwę nowego dotyku z `xinput list`). Stary plik szuka
   dotyku tylko po nazwie 7" („QDtech MPI5001”); dotyk 10,1" nazywa się
   inaczej, więc bez tego nie zostanie przypięty do ekranu głównego
   i dotknięcia trafią w złe miejsce (rozciągnięte na oba ekrany). Nowy plik
   ma zapasowe wyszukiwanie dotyku (`bcm_find_touch`: po właściwościach
   urządzenia — „Abs MT Position X” / „libinput Calibration Matrix”, nie
   touchpad — a dopiero potem po nazwie z „touch”).
3. Podłącz panel i dotyk, uruchom auto — profil `10` włączy się sam (skala
   1.1, AA szeroki, DPI 160); sprawdź Ustawienia → Ekran („1540×720
   (10,1") — wykryto automatycznie”) i `/tmp/bcm-xinput.log` („Touch
   mapped”). Panel z pokrętłem pojawi się w interfejsie, gdy firmware Pro
   Micro zgłosi `PANEL`.

#### Okno kiosku i tryb panelu

**Wielkość interfejsu.** Kiosk liczy podstawę czcionki z rozmiaru okna:
17 px × min(szerokość/1024, wysokość/600) — 17 px na 1024×600, ~20,4 px
na 1540×720 (decyduje wysokość 720 px). Na to nakłada się
`display.dashboard.ui_scale` (0.8–1.5; domyślnie z profilu: 1.0 na 7",
1.1 na 10,1"), zmieniane w *Ustawienia → Motyw → Skala interfejsu*
(90/100/110/125/140 %): działa od razu i zapisuje się do
`config/local.yaml`. Serwer wpisuje skalę do strony przy jej wczytaniu, więc
jest właściwa od pierwszej klatki (profil Chromium kiosku jest kasowany przy
każdym starcie). Przyciski i listy na ekranach mają co najmniej 40 px × skala
wysokości.

**Rozmiar okna kiosku** bierze `~/.xinitrc` z `xrandr` **po**
`xrandr --auto`. Niczego nie wymusza: na 7" zostaje tryb, który zgłasza
panel. Tylko gdy panel nie zgłasza **żadnego** trybu, a w `~/.xinitrc` jest
`BCM_DISPLAY_PROFILE="10"`, skrypt dodaje 1540×720 przez `cvt` +
`xrandr --newmode/--addmode`; przy `auto` bierze wtedy tryb z EDID
w `/sys/class/drm`, a gdy i tego brak — 1024×600. Własny tryb wymusisz,
wpisując na górze `~/.xinitrc` `MAIN_W` i `MAIN_H`. Uwaga: `cvt` zaokrągla
szerokość w dół do wielokrotności 8 (1540 → 1536), więc skrypt prosi `cvt`
o 1544×720 i wpisuje w linię trybu z powrotem dokładne 1540 (te same
czasy, 4 px więcej w „front porch”) — tryb ma nazwę i rozmiar 1540x720.

### 6.4 Test ręczny

```bash
source /opt/bcm/.venv/bin/activate
cd /opt/bcm
python3 main.py --platform x86 --config config/bcm_config.yaml --frontend
```

Otwórz `http://localhost:5002` — musi pojawić się dashboard. To jest brama:
jeśli tu nie działa, nie ma sensu iść dalej.

### 6.5 Skrót — skrypt all-in-one

Zamiast §7–§13 można uruchomić skrypt, który robi to wszystko naraz:

```bash
cd /opt/bcm
sudo bash config/scripts/setup-x86.sh
```

Skrypt jest **idempotentny** — można go puszczać wielokrotnie.

**Bez internetu.** Skrypt najpierw sprawdza łączność (apt + PyPI), zanim
cokolwiek usunie. Gdy sieci nie ma, a wszystkie pakiety i `.venv` już są,
działa w trybie offline (bez apt i pip, `.venv` zostaje, usługi, kiosk
i drop-iny instaluje z repo). Gdy czegoś brakuje — kończy się i **niczego
nie zmienia**. Telefon na kablu USB daje internet tylko przy działającym BCM
(on włącza profil `bcm-car-phone`), więc gdy BCM stoi:

```bash
# w telefonie: włącz Tethering przez USB (albo przez Bluetooth)
sudo bash config/scripts/bcm-tether-up.sh
```

> ⚠ **Najpierw zedytuj sekcję USER CONFIG na górze skryptu**
> (`config/scripts/setup-x86.sh`, linie 15–45). Domyślne wartości to
> `MAIN_OUTPUT="HDMI-1"` i `SMALL_OUTPUT="HDMI-2"`, a **M910q ma dwa
> wyjścia DisplayPort** — u Ciebie złącza najprawdopodobniej nazywają się
> `DP-1` i `DP-2`. Sprawdź faktyczne nazwy:
>
> ```bash
> for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done
> ```
>
> Do sprawdzenia i ewentualnej zmiany są też: `BCM_USER`, `TOUCH_DEVICE`,
> `MAIN_W`/`MAIN_H`, `WIFI_IFACE`, `WIFI_SSID`, `WIFI_PASS`.

Jeżeli używasz skryptu, przejdź od razu do §16 (odbiór techniczny).
Poniższe sekcje opisują to, co skrypt robi — przydają się przy diagnostyce.

---

## 7. Usługi systemd

### 7.1 Instalacja

```bash
cd /opt/bcm

sudo cp config/systemd/bcm-headunit-x86.service /etc/systemd/system/bcm-headunit.service
sudo cp config/systemd/bcm-ignition-watcher.service /etc/systemd/system/
sudo cp config/systemd/bcm-splash-main.service      /etc/systemd/system/
sudo cp config/systemd/bcm-splash-small.service     /etc/systemd/system/
sudo cp config/systemd/bcm-resume.service           /etc/systemd/system/

sudo systemctl mask bcm-kiosk.service    # kiosk startuje z xinitrc, nie z systemd
sudo systemctl daemon-reload
sudo systemctl enable bcm-ignition-watcher bcm-splash-main bcm-splash-small bcm-resume
```

> **Zwróć uwagę na pierwszą linię.** Plik źródłowy nazywa się
> `bcm-headunit-x86.service`, a instaluje się go **pod nazwą**
> `bcm-headunit.service`. Reszta jednostek odwołuje się do tej drugiej nazwy.

### 7.2 Cykl życia — to jest nieoczywiste

| Jednostka | `enable`? | Kto ją uruchamia |
|-----------|-----------|------------------|
| `bcm-ignition-watcher` | **tak** | systemd przy boocie |
| `bcm-splash-main` | tak | systemd przy boocie |
| `bcm-splash-small` | tak | systemd przy boocie |
| `bcm-resume` | tak | systemd po wyjściu z S3 |
| `bcm-headunit` | **NIE** | `bcm-ignition-watcher` w reakcji na zapłon |
| `bcm-kiosk` | **zamaskowana** | `~/.xinitrc` |

`bcm-headunit.service` ma `PartOf=bcm-ignition-watcher.service` — zatrzymuje
się razem z watcherem. Ma też `Restart=on-failure` (RestartSec=3, limit
4 restartów / 120 s), więc po crashu wstaje sam, ale czyste `systemctl stop`
od watchera go nie wskrzesza. Watcher ma dodatkowo cykliczny **liveness
check** — druga warstwa zabezpieczenia.

**Konsekwencja praktyczna:** jeśli BCM nie wstaje po boocie, sprawdzaj
**watcher**, nie `bcm-headunit`:

```bash
systemctl status bcm-ignition-watcher
journalctl -u bcm-ignition-watcher -n 50
```

### 7.3 Przycisk zasilania → suspend

```bash
sudo mkdir -p /etc/acpi/events
sudo tee /etc/acpi/events/power-button >/dev/null <<'EOF'
event=button/power
action=/usr/local/bin/bcm-power-toggle.sh
EOF
sudo cp /opt/bcm/config/scripts/bcm-power-toggle.sh /usr/local/bin/
sudo chmod +x /usr/local/bin/bcm-power-toggle.sh
sudo systemctl enable acpid
```

Dodatkowo `logind` musi przestać obsługiwać przycisk sam:

```bash
# /etc/systemd/logind.conf
[Login]
HandlePowerKey=ignore
```

### 7.4 Test bez restartu

```bash
sudo systemctl start bcm-ignition-watcher
sudo journalctl -fu bcm-ignition-watcher -u bcm-headunit
# oczekiwane: AUTOSTART → BCM started

curl http://localhost:5002    # musi zwrócić HTML
```

---

## 8. Boot, splash, kiosk

Cel: od wciśnięcia przycisku do dashboardu **bez ani jednej linijki
komunikatów kernela**. Czarny ekran → splash → dashboard.

### 8.1 GRUB — cichy i ukryty

```bash
sudo cp /etc/default/grub /etc/default/grub.bak
sudo tee /etc/default/grub >/dev/null <<'EOF'
GRUB_DEFAULT=0
GRUB_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT=0
GRUB_HIDDEN_TIMEOUT_QUIET=true
GRUB_DISTRIBUTOR=""
GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=0 vt.global_cursor_default=0 rd.systemd.show_status=false rd.udev.log_level=3 fsck.repair=yes console=tty2"
GRUB_CMDLINE_LINUX=""
GRUB_DISABLE_OS_PROBER=true
EOF
sudo update-grub
```

> **`fsck.repair=yes`, nigdy `fsck.mode=skip`:** bez zasilania buforowanego
> każde zgaszenie silnika to twarde odcięcie prądu. Pominięty fsck pozwala
> uszkodzeniom ext4 narastać, aż system przestanie wstawać; czysty dysk
> sprawdza się w ułamku sekundy (to samo ustawia `setup-x86.sh` i
> `bcm-harden.sh`).

> **Nie dodawaj `splash`** do linii kernela — to włącza Plymouth, który
> gryzie się z odtwarzaniem wideo przez DRM.

```bash
sudo apt remove -y plymouth plymouth-themes 2>/dev/null
sudo update-initramfs -u
```

### 8.2 Pliki splash

```bash
mkdir -p /opt/bcm/assets/splash

# główny — dopasuj do rozdzielczości wyświetlacza
# auto: ffmpeg -i source.mp4 -vf scale=1540:720 -c:v libx264 -crf 23 -c:a aac -y main.mp4
#  7":  ffmpeg -i source.mp4 -vf scale=1024:600 -c:v libx264 -crf 23 -c:a aac -y main.mp4
# 10":  ffmpeg -i source.mp4 -vf scale=1280:800 -c:v libx264 -crf 23 -c:a aac -y main.mp4
cp twoj_splash.mp4 /opt/bcm/assets/splash/main.mp4

# drugi ekran — bez dźwięku, 1280×480
# ffmpeg -i source.mp4 -vf scale=800:480 -an -c:v libx264 -crf 23 -y small.mp4
cp twoj_splash_maly.mp4 /opt/bcm/assets/splash/small.mp4
```

Materiały brandingowe **nie są w repozytorium** — patrz
[`../assets/splash/README.md`](../assets/splash/README.md).

### 8.3 Test splash

```bash
sudo chvt 2
sudo pkill Xorg 2>/dev/null

for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done

sudo mpv --fs --vo=drm --hwdec=auto /opt/bcm/assets/splash/main.mp4
sudo mpv --fs --vo=drm --drm-connector=DP-2 --no-audio --hwdec=auto \
    /opt/bcm/assets/splash/small.mp4
```

Jeśli mały wyświetlacz siedzi na innym złączu, nadpisz to w jednostce:

```bash
sudo systemctl edit bcm-splash-small.service
# [Service]
# Environment=BCM_SPLASH_DRM_SMALL=NazwaTwojegoZlacza
```

> `bcm-splash-play.sh` **wykrywa aktywne złącze automatycznie** — starsze
> wersje miały wpisane na sztywno `HDMI-A-1`, które na M910q jest
> rozłączone (panel siedzi na `HDMI-A-2`/DP). Nie wracaj do sztywnych nazw.

### 8.4 Autologin i start X

```bash
# start X bez roota
sudo dpkg-reconfigure xserver-xorg-legacy    # → Anybody

# autologin na tty1
sudo systemctl edit getty@tty1.service
# [Service]
# ExecStart=
# ExecStart=-/sbin/agetty --autologin abner --noclear %I $TERM

# start X tylko na tty1 — w ~/.bash_profile:
# if [ -z "$DISPLAY" ] && [ "$(tty)" = "/dev/tty1" ]; then exec startx; fi

cp /opt/bcm/config/scripts/xinitrc-x86-dual ~/.xinitrc
```

W `~/.xinitrc` na górze są zmienne `MAIN_OUTPUT` / `SMALL_OUTPUT` — ustaw
faktyczne nazwy złączy. Wariant jednoekranowy:
`config/scripts/xinitrc-x86-single`.

---

## 9. Suspend i wybudzanie

### 9.1 Weryfikacja S3

```bash
cat /sys/power/mem_sleep
# oczekiwane:  s2idle [deep]
```

Jeśli wynik to `[s2idle] deep` albo samo `[s2idle]`, wymuś deep sleep:

```bash
sudo nano /etc/default/grub
# do GRUB_CMDLINE_LINUX_DEFAULT dopisz:  mem_sleep_default=deep
sudo update-grub && sudo reboot
```

Jeśli po tym dalej nie ma `deep` — w BIOS-ie włączony jest Modern Standby
(S0ix). Przełącz na S3.

### 9.2 Co robi `bcm-power-toggle.sh`

1. `systemctl stop bcm-headunit` — czyste zamknięcie Flaska, kamer, audio
2. wyłączenie wszystkich źródeł wybudzania po USB
3. **odpięcie modemu Huawei E3372 od sterownika** — modem HiLink blokuje
   wejście w S3 na wielu systemach
4. wyłączenie wybudzania z XHCI i PS2K
5. `systemctl suspend`

### 9.3 Co robi `bcm-resume.service`

1. `sleep 2` — czas na re-enumerację USB
2. przepięcie root hubów USB (modem LTE wraca do życia)
3. `systemctl start bcm-headunit`

### 9.4 Test

```bash
# przycisk zasilania → maszyna wchodzi w S3
# przycisk ponownie → wybudzenie w ~3 s, nie 40 s zimnego startu
journalctl -b -u bcm-resume
```

---

## 10. Wyświetlacze i dotyk

**Sprawdź, jakie wyjścia ma Twoja sztuka** — M910q występuje w wersjach
z DisplayPort i z HDMI, a na maszynie referencyjnej złącza enumerują się
jako `HDMI-A-1` / `HDMI-A-2` (§19.1). Jeżeli wyjścia są DisplayPort,
a wyświetlacz ma HDMI, potrzebne są **pasywne przejściówki DP → HDMI**
(~10–15 PLN/szt.).

| Wyjście | Wyświetlacz | Rozdzielczość | Zawartość | Port |
|---------|-------------|---------------|-----------|------|
| główne | **7" 1024×600** (dziś w aucie) albo **10,1" IPS 1540×720 z dotykiem USB** (docelowo); alternatywnie 10,1" 1280×800 | wykrywana sama (§6.3): 7": **1024×600**; 10,1": **1540×720**; 1280×800 jako `custom` | dashboard BCM (A1–A8 + Settings) | 5002 |
| drugie | **6,86" widescreen** *(opcjonalne)* | **1280×480** | karuzela statystyk + kamera cofania | 5003 |

Ekran główny BCM rozpoznaje sam (§6.3, *Ustawienia → Ekran*); drugi ekran
opisuje `display.small` w `config/bcm_config.yaml`.

> **Drugi ekran jest opcjonalny i obsługuje hotplug.** `small-display-watch.sh`
> (uruchamiany z wygenerowanego `~/.xinitrc`) podnosi i zdejmuje okno
> Chromium, gdy panel zostanie wpięty lub wypięty po starcie systemu.
> Nie musi być podłączony przy boocie.

Wykrycie nazw złączy:

```bash
for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done
```

Dotyk musi być przypisany **tylko do ekranu głównego**, inaczej kursor
będzie chodził po obu. W `~/.xinitrc`:

```bash
xinput map-to-output "QDtech MPI5001" DP-1
```

Nazwę urządzenia dotykowego sprawdzisz przez `xinput list`.

---

## 11. Arduino — trzy płytki

Na M910q **nie ma GPIO** — całe I/O pojazdu idzie przez Arduino po USB.
Komunikat o braku `gpiod` przy starcie jest normalny i można go zignorować.

| Sketch | Płytka | Domena | Rola |
|--------|--------|--------|------|
| `arduino/rotary_encoder` | **Pro Micro** (ATmega32U4, USB HID) | B | Enkoder, przyciski, SWC, panel muzyczny, jasność |
| `arduino/output_controller` | **Nano #1** | **A** | Pilot szyb 433 MHz, bagażnik bramkowany BLE (HM-10), PWM podświetlenia |
| `arduino/sensor_hub` | **Nano #2** | A | Drzwi, maska, klapa, ręczny, zapłon, deszcz, DS18B20 |

### 11.1 Kompilacja i wgrywanie

```bash
# jednorazowo
curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh | sh
arduino-cli core update-index && arduino-cli core install arduino:avr

# kompilacja wszystkich trzech
make -C arduino

# wgrywanie — podaj właściwy port
make -C arduino rotary_encoder-upload    PORT=/dev/ttyACM0   # Pro Micro
make -C arduino output_controller-upload PORT=/dev/ttyUSB0   # Nano #1
make -C arduino sensor_hub-upload        PORT=/dev/ttyUSB1   # Nano #2
# Numery ttyUSB obu Nano mogą się zamienić; stałe nazwy: ARDUINO_SETUP_GUIDE.md § 6.9
```

Profile w `sketch.yaml` przypinają wersje core'a i bibliotek, więc
`arduino-cli` pobiera dokładnie to, czego potrzeba.

### 11.2 Przełączniki funkcji w `sensor_hub`

Na górze `sensor_hub.ino` każda grupa wejść ma `#define FEATURE_*`:

- domyślnie włączone: `FEATURE_DOORS`, `FEATURE_HBRAKE`, `FEATURE_IGN`,
  `FEATURE_RAIN`, `FEATURE_TEMP`
- domyślnie wyłączone: `FEATURE_PARK`, `FEATURE_CRUISE`, `FEATURE_IMMO`,
  `FEATURE_AIRBAG`
- `FEATURE_ONLY_TEMP`: Nano tylko z czujnikiem temperatury, reszta wyłączona
- `FEATURE_LUX`: czujnik światła BH1750 na A4 (SDA) i A5 (SCL)
- `FEATURE_ONLY_SENSORS`: Nano tylko z DS18B20 i BH1750, reszta wyłączona

Zakomentowanie `#define` usuwa funkcję z firmware i zwalnia pin. Po zmianie
wgraj sketch ponownie.

### 11.3 Uwaga do wersji 8.5.2

Przycisk enkodera przeniesiony z **D4 na D1** — na Pro Micro D4 i A6 to ten
sam fizyczny pin i kolidowało z SWC Pod 2. Przy starszym okablowaniu przepnij
jeden przewód. Wszystkie trzy sketche mają teraz 2-sekundowy watchdog
sprzętowy.

### 11.4 Szybki test

```bash
picocom -b 115200 /dev/ttyUSB1
# oczekiwane linie: DOOR:..., IGN:0, TEMP:21.4
```

Okablowanie pin-po-pinie: [`ARDUINO_SETUP_GUIDE.md`](ARDUINO_SETUP_GUIDE.md)
§7 (Nano always-on) i §7b (sensor hub).

### 11.5 Pro Micro v8.7 — jasność ekranu przyciskami OSD i wskaźniki

Od firmware v8.7 Pro Micro poza klawiaturą HID ma port szeregowy CDC
(115200). BCM czyta go modułem `src/input/promicro_serial.py`
(`arduino.promicro` w `config/bcm_config.yaml`, włączony domyślnie):

- port: `/dev/ttyBCM_PROMICRO` z reguły `config/udev/99-bcm-promicro.rules`
  (opcjonalna, zalecana), bez niej nazwa z `/dev/serial/by-id/`
  (`…Arduino…Micro…`) — BCM nie otwiera „na próbę” innych portów, a ten
  port jest wyłączony ze skanu Nano i wyświetlacza ESP32;
- linie przyjmowane tylko po ścisłej walidacji: `LUX:` (0..200000 lx),
  `LUXSENS:`, `GAUGE:F=,T=,V=` (trzy liczby 0..1023), `LIGHT:`, odpowiedzi
  `OSD:` z białej listy, `CAL:START`/`CAL:END` (płytka zajęta — BCM nic nie
  wysyła, najdłużej 10 min); reszta tylko do logu;
- do płytki BCM wysyła **wyłącznie**: `OSD UP/DN <1..64>`, `OSD HOLD UP/DN <ms>`, `OSD STOP`,
  `OSD?`, `OSD T <p> <g>`, `LUX?`, `GAUGE?`, `VER?` — najwyżej 5 poleceń na
  sekundę. **Nigdy** `CAL`, `RESET` ani `OSD PWR`.

**Źródło jasności.** `display.auto_brightness.source_priority`
(domyślnie `[sensor, phone, arduino]`): czujnik światła na Pro Micro
(BH1750 / VEML7700) → telefon → LDR z Nano. Źródło bez świeżego odczytu jest
pomijane. Ustawienia → „Jasność ekranu” pokazuje, które źródło działa.

**Backend „Przyciski ekranu (OSD)”.** Płytka ekranu nie mówi, na jakim
poziomie jest, więc BCM **liczy** naciśnięcia:

1. Kroki OSD: ekran 10,1" ma ich 100 i tyle jest domyślnie. Przy innym ekranie
   policz i wpisz w Ustawienia → Jasność ekranu → „Kroki OSD” (albo
   `display.auto_brightness.osd_steps`, najwyżej 120). Dopóki `osd_steps: 0`, backend
   „osd” **nic nie wysyła** i jasność działa nakładką css.
2. „Jaśniej”: `Prawy` (domyślnie, Right/Down rozjaśnia) albo `Lewy`. Albo to,
   albo `OSD_SWAP_KEYS` w firmware — nie oba.
3. Wybierz backend „Przyciski ekranu (OSD)” i naciśnij „Kalibruj (zeruj)”:
   domyślnie (`osd_home: up`) BCM jedzie do oporu, do
   maksimum (`OSD HOLD UP`, a bez `osd_hold_full_s` albo ze starszym firmware
   `OSD UP` na kroki+2, po najwyżej 64 w poleceniu), potem `OSD DN` do celu — poziomu 0 nie używa nigdy, a na czas
   zerowania i ruchu do celu ekran przyciemnia nakładka css. `auto`
   (do bliższego końca) albo `down` tylko wtedy, gdy minimum panelu
   **nie gasi** podświetlenia.
4. Zabezpieczenia: najniższy używany krok `osd_min_step` (≥ 1, nigdy 0),
   automat rusza panel dopiero przy zmianie ≥ `osd_hysteresis_pp` (10 pkt %)
   i najwyżej co `osd_min_interval_s` (15 s) — pasek OSD na ekranie nie
   miga; jedno polecenie naraz, poziom liczony dopiero po `OSD:IDLE`;
   ponowne zerowanie po `osd_rehome_min` (60 min) — tylko na postoju
   (< 3 km/h z OBD/GPS) albo przy ręcznej zmianie, nigdy w jeździe — i po
   każdym ponownym podłączeniu płytki (gubione naciśnięcia); w oknie `CAL`
   nic nie idzie. Gdy poziom panelu nie jest pewny (płytka odłączona, bez
   FEATURE_OSD, błąd, kalibracja drabinki, zerowanie), ekran przyciemnia
   nakładka css. Przy zmianie backendu z „osd” na inny (także „Kroki OSD”
   → 0) BCM przywraca pełną jasność panelu starą liczbą kroków. Nowa liczba
   kroków / klawisz działa po ~3 s bez kolejnej zmiany.
5. Przed regulacją BCM naciska raz Right/Down, bo to dopiero otwiera okienko
   jasności; tego kroku nie liczy. Okienko znika po `osd_menu_s` (10 s); w pobliżu
   tej chwili (±2 s) BCM czeka, aż na pewno zniknie.
6. Gubi kroki? `osd_press_ms` / `osd_gap_ms` (np. 150 / 200) — BCM wysyła
   `OSD T` po każdym podłączeniu płytki.

**Wskaźniki (podgląd przewodów za zegarami).** `GAUGE:` daje surowe ADC;
BCM liczy stosunek F/V i T/V do zasilania wskaźników (napięcie instalacji
się skraca). Ustawienia → „Wskaźniki (Pro Micro)”:

- **Paliwo** (`modules.fuel_sender`): zapisz co najmniej dwa punkty przy
  znanym stanie baku — Pusty / Rezerwa / Połowa / Pełny (mediana ostatnich
  30 s). Punkty muszą być monotoniczne, inaczej zapis jest odrzucany.
  Trafiają do `fuel_sender.gauge_points` w `config/local.yaml`. Droga z Nano
  (`vehicle.fuel_raw`) działa jak dotąd.
- **Temperatura płynu** (`modules.coolant_gauge`): krzywa NTC
  `1/T = a + b·ln(r/(1−r))` z dwóch punktów. Zimny = temperatura zewnętrzna
  (DS18B20 albo pogoda) po **≥ 6 h postoju** — BCM bierze go sam w pierwszej
  minucie zimnego startu albo z przycisku „Zimny silnik”. Ciepły =
  `coolant_gauge.warm_c` (88 °C) — przycisk „Silnik rozgrzany” po długiej
  jeździe, gdy wskazówka stoi na swoim miejscu (automat `auto_warm`
  domyślnie wyłączony). Z jednym punktem temperatura jest przybliżona
  (Beta 3500 K, na A1 „· przybl.”). Para punktów dająca nierealną Betę jest
  odrzucana. OBD (`obd.coolant_temp`) zawsze ma pierwszeństwo. BCM nie
  podejmuje na tej podstawie żadnych działań (to tylko podgląd).

> **Czwarta płytka — opcjonalna.** Wyświetlacz pomocniczy 1,8" ma własny
> ESP32-S3 (`arduino/esp32_display`), też wgrywany przez `make -C arduino`,
> ale z rdzeniem `esp32:esp32` i po natywnym USB. Cała procedura: §20.

---

## 12. K-Line / OBD

Tor na M910q: **USB → FT232RL (USB-UART) → L9637D (transceiver) → pin 7
złącza OBD-II**. Rezystor podciągający 510 Ω z linii K do 12 V.

Domyślnie x86 pracuje na **symulatorze ECU** — wygodne przy testach na stole.
Żeby czytać z prawdziwego auta, w `config/local.yaml` (nakładka na
`config/bcm_config.yaml`):

```yaml
obd:
  use_real_hardware: true
serial:
  kline:
    port_x86: /dev/ttyUSB_kline    # reguła config/udev/99-bcm-kline.rules
```

Reguła udev jest konieczna — bez niej numeracja `/dev/ttyUSBn` przeskakuje
między restartami i K-Line trafia na port Arduino.

Poznawanie PID-ów (obroty, temperatury) i pełna procedura podsłuchu:
[`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) + `tools/kline_sniffer.py`.

ECU w Alfa 156 1.9 JTD 8V: **Bosch EDC15C7**, protokół KWP2000
(`src/obd/edc15c7.py`, `src/obd/kwp2000.py`).

---

## 13. WiFi i Android Auto

### 13.1 Dwie niezależne funkcje WiFi

| Moduł | Do czego | Domyślnie |
|-------|----------|-----------|
| `wifi_ap` | **tylko** Android Auto wireless (Wi-Fi Direct / P2P-GO na karcie wewnętrznej) | włączony |
| `wifi_hotspot` | dodatkowy AP **ALFA-NET** do współdzielenia internetu z LTE | wyłączony |

Karta wewnętrzna **nie zrobi P2P-GO i AP jednocześnie** — MT7921 zgłasza
`#{AP, P2P-GO} <= 1`. `wifi_hotspot` wymaga więc **osobnego dongla USB WiFi**
(RTL8812BU). Włączaj go dopiero po podpięciu dongla.

### 13.2 Test P2P-GO

```bash
# sprawdź, że załadował się właściwy sterownik
lspci -k | grep -A3 -i network      # oczekiwane: mt7921e
iw list | grep -A10 "valid interface combinations"
```

Domyślny tryb to `wpa_supplicant` P2P-GO sterowany z `src/multimedia/wifi_ap.py`
— systemowy `hostapd` zostaje wyłączony, żeby proces Pythona miał radio na
wyłączność. Fallback na `hostapd` jest utrzymany dla starszych wdrożeń
(`wifi.mode: hostapd` w YAML).

### 13.3 Android Auto

`openauto` kompiluje się ze źródeł — procedura (aasdk, h264bitstream,
openauto, łatki na OpenSSL 3.0 i librtaudio 6.x) jest w
[`X86_PLATFORM_SETUP.md`](X86_PLATFORM_SETUP.md) §11 oraz
[`x86-production/11-android-auto.html`](x86-production/11-android-auto.html).

Weryfikacja po kompilacji:

```bash
ls -la /usr/local/bin/autoapp     # ~5 MB
sudo systemctl restart bcm-headunit
journalctl -u bcm-headunit | grep -i openauto
# oczekiwane: "OpenAuto found: /usr/local/bin/autoapp"
```

**Obraz AA na panelu 1540×720 — tryb szeroki.** Protokół Android Auto
(aasdk/openDsh, z którego budujemy `autoapp`) zna tylko stałe
rozdzielczości 16:9: 480p, 720p, 1080p (`[Video] Resolution`). Telefonowi
**nie da się zgłosić** dowolnej rozdzielczości w rodzaju 1540×720 —
telefon zawsze wysyła klatkę 16:9. Szerokie radia fabryczne (np. 1920×720)
robią to przez **marginesy** (`[Video] MarginWidth/MarginHeight`): telefon
układa swój interfejs w obszarze *klatka − marginesy*, w proporcjach
panelu, a marginesy wypełnia czernią. Prawdziwy protokół AA ma jeszcze
pole proporcji piksela, ale proto openDsh go nie przenosi — aasdk nie
łatamy.

`multimedia.aa_fit` (Ustawienia → **Obraz Android Auto** → *Tryb obrazu
AA*; bez wpisu — z profilu ekranu, §6.3: `widescreen` na 10,1", `stretch`
na 7"):

| `aa_fit` | płótno Xvfb | openauto.ini `[Video]` | co widać |
|----------|-------------|------------------------|----------|
| `widescreen` — „Szeroki (zalecany)”, w aucie; stara nazwa `crop` dalej działa | = klatka (1280×720 / 1920×1080) | `MarginHeight` z proporcji panelu: **122** przy 720p, **182** przy 1080p | telefon sam układa szeroki interfejs w pasie 1280×598 (1920×898); kiosk odrzuca tylko czarne pasy i skaluje resztę na cały ekran tym samym współczynnikiem w obu osiach — nic nie jest rozciągnięte ani ucięte; dotyk przeliczany tak samo |
| `stretch` — „Rozciągnięty”, domyślne na 7" (tam klatka 16:9 prawie pasuje) | = panel (1540×720; na 7" 1024×600) | marginesy 0 (lub ręczne) | autoapp rozciąga klatkę — na 1540×720 obraz ~20 % za szeroki |

Na OPi (autoapp rysuje prosto na HDMI, bez przechwytywania) `widescreen`
wraca do `stretch` z ostrzeżeniem w logu.

**Rozdzielczość** (`multimedia.aa_resolution`, Ustawienia: 720p / 1080p;
480p tylko w YAML):

| | klatka | UI na 1540×720 | skala na panel | koszt |
|-|--------|----------------|----------------|-------|
| **720p** (domyślne, sprawdzone) | 1280×720 | 1280×598 | ×1,20 (powiększenie) | punkt odniesienia |
| 1080p | 1920×1080 | 1920×898 | ×0,80 (pomniejszenie, ostrzejszy tekst) | ~2,25× więcej pikseli na każdym etapie |

Tor obrazu na x86: telefon koduje H.264 → `autoapp` dekoduje i rysuje
w Xvfb (`:99`, rozmiar = klatka) → `ffmpeg -f x11grab` 25 kl./s →
MJPEG `-q:v 3` → `/aa/stream` → `<img>` w Chromium (dekodowanie JPEG
i skalowanie). Przy 1080p każdy z tych kroków obsługuje 2,25 raza więcej
pikseli. Szacunek dla i5 M910q (4 rdzenie; **niezmierzony**): cały tor AA
z ok. ½ rdzenia przy 720p do ok. 1 rdzenia przy 1080p (kodowanie MJPEG
i dekodowanie JPEG w Chromium to największe pozycje; strumień MJPEG po
loopbacku to ok. 3–6 MB/s przy 720p i ok. 8–14 MB/s przy 1080p — szacunek,
do zmierzenia: `pidstat -u 5` na `ffmpeg`/`autoapp`/`chromium`).
Przy `widescreen` przechwytywanie nadal obejmuje czarne pasy (122/720 przy
720p, 182/1080 przy 1080p — ok. 17 % pikseli każdej klatki). Przechwytywanie
samego pasa UI (`x11grab -i :99+0,<góra> -video_size W×H_UI`, kiosk bez
przycinania) to możliwa późniejsza optymalizacja, gdyby 1080p okazało się
za ciężkie — nie jest częścią tego etapu. Po stronie telefonu
1080p to cięższe kodowanie i ~2× większa przepływność Wi-Fi; część
telefonów wysyła 1080p dopiero po włączeniu go w opcjach programisty AA.
Dlatego w aucie zostaje **720p**, a 1080p to opcja do sprawdzenia.

**Skala (DPI)** — `multimedia.aa_dpi` (Ustawienia: 120/140/160/180/200;
bez wpisu z profilu ekranu: 140 na 7", 160 na 10,1"). Android Auto rozmieszcza interfejs
w dp: *dp = px × 160 / DPI*. Wyższe DPI = większe przyciski i napisy,
mniej mieści się na mapie; niższe = drobniej, więcej szczegółów.
`aa_dpi` to wartość **przy 720p** — do `ScreenDPI` w openauto.ini trafia
przeliczona z wysokością klatki (160 → 240 przy 1080p), więc zmiana
rozdzielczości zmienia ostrość, a nie wielkość przycisków.
**Zmiana względem wcześniejszych wersji:** dawniej `aa_dpi` trafiało do
`ScreenDPI` bez przeliczenia. Instalacja, która dochodzi do 1080p (panel
≥ 1080 px bez `aa_resolution` albo 1080p ustawione w YAML), dostaje teraz
×1,5 (np. 140 → 210). Kto miał `aa_dpi` dobrane pod 1080p, powinien je
podzielić przez 1,5. Dla 1540×720
(10,1", ~168 ppi) piksel klatki 720p to ~1/140 cala: przy 160 obszar UI
1280×598 px to 1280×598 dp, a elementy są ~14 % większe niż „fizycznie
wierne” — czytelne z miejsca kierowcy. 200 daje 1024×478 dp (duże
przyciski, mało mapy), 120 daje ~1707×797 dp (drobno).

`aa_margin_width/height` (domyślnie 0) ustawiają marginesy ręcznie (przy
`widescreen` 0/0 = automat). Ręczne marginesy to piksele klatki, więc są
**osobne dla każdej rozdzielczości** — przy zmianie 720p ↔ 1080p trzeba je
przeliczyć albo wrócić do 0/0; gdy proporcje obszaru UI nie pasują do
panelu, w logu pojawia się ostrzeżenie. Linia `Created openauto config ...
Resolution=…, DPI=… (aa_dpi … at 720p), margins=…, fit=…, canvas=…`
w journalu pokazuje, co zapisano.

**Zmiana w Ustawieniach działa od następnego startu AA** — działający
`autoapp`, Xvfb, przechwytywanie i mapowanie dotyku trzymają ustawienia, z
którymi wystartowały (BCM nigdy nie restartuje AA sam, bo kierowca może na
nie patrzeć). Karta pokazuje wtedy „Restartuj AA teraz”; bez tego zmiana
wejdzie przy następnym uruchomieniu auta.

**Do sprawdzenia w aucie (`widescreen`, i osobno 1080p):** obraz bez
czarnych pasów i bez uciętych krawędzi, okrągłe elementy okrągłe,
stuknięcia w rogach trafiają w przyciski; przy 1080p dodatkowo `top`
(obciążenie `autoapp`, `ffmpeg`, Chromium) i płynność. Gdy nie:
*Rozciągnięty* / *720p* w Ustawieniach (albo
`multimedia: {aa_fit: stretch}` w `config/local.yaml`) i restart AA
(przycisk w Ustawieniach lub na ekranie A2).

---

## 14. Audio

Tor: **ES9038Q2M (DAC USB) → 2 × RCA (0,5–1 m) → rozgałęźniki Y →
wzmacniacz TDA7850 (płytka DIY, pod deską) → przejściówka ISO → fabryczne
złącze ISO B → 4 głośniki Kenwood KFC-S1756 w drzwiach**. Cały tor jest
z przodu, przy M910q.
Schemat: [`../schematics/audio_system.svg`](../schematics/audio_system.svg).

> **DAC USB nie jest warunkiem uruchomienia.** `src/audio/pipewire_ctrl.py`
> na x86 używa **domyślnego sinka PipeWire**, więc wbudowane wyjście analogowe
> M910q (mini-jack) działa bez zmian w kodzie — `wpctl set-default <ID>`
> i tyle. DAC to podniesienie jakości, nie wymóg. Wariant na samym mini-jacku:
> [`WDROZENIE_TESTOWE.md`](WDROZENIE_TESTOWE.md).

| Element | Dobór | Uwagi |
|---------|-------|-------|
| Głośniki (są w aucie) | **Kenwood KFC-S1756**, 16,5/17 cm, dwudrożne koaksjalne | 30 W RMS / 250 W szczyt, 4 Ω, 89 dB/W/m, 35–18 000 Hz, głębokość ~44 mm |
| Wzmacniacz — podstawowy | płytka **TDA7850** 4-kanałowa, wyjście MOSFET, często ze stopniem BA3121 | wg karty ST 4 × 30 W / 4 Ω przy 14,4 V, 10 % THD (≈ 4 × 50 W „max”), znosi 2 Ω |
| Wzmacniacz — zapasowy | płytka **TDA7388** („4 × 41 W” to moc max) | wg karty 26 W typ. przy 10 % THD, 14,4 V, 4 Ω |
| DAC — podstawowy | pudełko USB **ES9038Q2M**, wyjście RCA | USB Audio Class 2, bez sterowników w Linuksie |
| DAC — zapas budżetowy | **Behringer UCA202** | 16 bit / 48 kHz, UAC1 full-speed; słabsza odporność na przydźwięk wg recenzji |

Obie płytki dają ok. **20–26 W czystej mocy na kanał** przy 13,8–14,4 V —
dobre dopasowanie do głośników 30 W RMS: czysta moc nie przekracza ich
30 W RMS. Nie graj na przesterowanym wzmacniaczu — clipping szkodzi
wysokotonowym.
Prąd spoczynkowy układu ok. 190 mA typowo. Płytka na radiatorze ~1 °C/W lub
lepszym (płyta albo obudowa aluminiowa), opcjonalnie mały wentylator 12 V
(z linii za KA przez własną wkładkę 1 A ATO przy odczepie);
pod deską albo przy nogach pasażera, obok M910q i skrzynki pod deską,
z przepływem powietrza — **nie na wykładzinie**, z dala od modułu poduszki
i od pedałów; radiator nie może dotykać karoserii.

Konfiguracja już pasuje: `audio.dac: ES9038Q2M`, `audio.sink:
alsa_output.usb-` — kod bez zmian. DAC wpinasz **bezpośrednio w port
M910q** (§2.3). Sprawdzenie: `aplay -l` i `cat /proc/asound/cardX/stream0`.
**Nie wstawiaj izolatora USB ADuM3160** przed ES9038Q2M — izolator jest
tylko full-speed, a DAC to urządzenie high-speed UAC2. Karta USB 7.1
(CM6206) nie jest warta zachodu — przeciętna jakość, gniazda 3,5 mm; ma
sens tylko, gdyby kiedyś naprawdę potrzebny był fader przód/tył.

Software: PipeWire + WirePlumber, 10-pasmowy EQ, analizator widma, ducking
(`src/audio/`). Presety EQ są w `src/audio/pipewire_ctrl.py`
(`config/pipewire/eq-profile.json` to tylko opis).

Bluetooth: profil HFP przez oFono (`config/systemd/ofono.service.d/`,
`config/wireplumber/wireplumber.conf.d/51-bcm-hfp-ofono.conf`), z wymuszeniem
BR/EDR (`config/scripts/bt-prefer-bredr.sh`) — BLE-only powodowało problemy
z parowaniem telefonów.

> **Zasilanie wzmacniacza idzie z banku buforowego** parą 10 mm² do
> skrzynki pod deską, a stamtąd z bloku wejściowego (**przed** LVD) przez
> **F14** (ATO 20 A w hermetycznej oprawce, krótki przewód 4–6 mm²) i styk
> przekaźnika **KA** (Bosch 0 332 209 150, 30 A). ATO wystarcza, bo na końcu
> pary prąd zwarciowy to szacunkowo 500–600 A, poniżej ok. 1 kA zdolności
> wyłączania ATO. Gałąź mocy **omija przekaźnik LVD** — XH-M609 ma
> 20 A, a szczyty wzmacniacza ~8–10 A dodałyby się do ~6,6 A M910q przy 11 V
> (razem ~15–17 A, a z resztą odbiorników ~18,5–20,5 A — ZB §7.4)
> ([`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §2.2).

> **Włączanie razem z BCM, bez REM.** Płytki TDA nie mają wejścia REM —
> grają, gdy tylko mają zasilanie — więc włącznikiem jest KA na „+”.
> Cewka KA jest zasilana z płytki B **za LVD** (F15 1 A, X14) przez styk modułu
> przekaźnika 5 V zasilanego z portu USB M910q. 5 V na USB jest tylko, gdy
> M910q pracuje: w S3 (zapłon wyłączony, długi PLAY na panelu, bezczynność),
> po wyłączeniu i po odcięciu przez LVD przy 11,0 V KA puszcza i wzmacniacz
> traci zasilanie. W BIOS wyłącz ładowanie USB w S3/S5 (§4) i sprawdź
> multimetrem, że port ma 0 V w S3. Szczegóły:
> [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §2.6.

> **Masa we wspólnym punkcie.** Masa wzmacniacza 4–6 mm² idzie krótko do
> **punktu gwiazdy pod deską**, tak jak M910q (przez „−” step-upu), DAC
> i buki. Gwiazda łączy się z resztą wyłącznie czarnym 10 mm² do punktu
> masy przy banku — **nie** z karoserią z przodu (pętla przez nadwozie).
> Jedna gwiazda to najmniejsza pętla masy z komputerem i DAC-iem.

> **Trzaski.** Układy TDA mają miękkie wyciszenie przy włączeniu, a przy
> usypianiu `bcm-power-toggle.sh` najpierw zatrzymuje `bcm-headunit` (§9.2),
> więc dźwięk milknie, zanim zniknie 5 V z USB. Jeżeli trzask zostaje —
> opcjonalnie MUTE (pin 22) sterowany przez RC.

> **Energia.** Muzyka na umiarkowanej głośności to ~2–4 A średnio z banku,
> szczyty ~8–10 A. W jeździe dwie XY-SK120 dają ~10 A brutto, a PC (4–6 A)
> i wzmacniacz (2–4 A) zostawiają **~0–4 A netto na ładowanie** — przy
> głośnej muzyce bank może się w jeździe powoli rozładowywać. Na postoju
> z muzyką wzmacniacz drenuje bank, aż LVD przy 11,0 V odetnie PC — wtedy
> gaśnie też wzmacniacz. W S3 i po wyłączeniu gałąź wzmacniacza bierze 0 A.
> Bilans: [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §9.

Kabel RCA jest krótki (2 × ekranowany, 0,5–1 m) — prowadź go **z dala
od pary 10 mm², przewodów step-upu i wyjść wzmacniacza**. Przy buczeniu:
pasywny izolator masy RCA 1:1 (transformatorowy) przed wzmacniaczem; płytka
TDA7850 z BA3121 też pomaga.

**Głośniki przez złącze ISO radia.** Wyjścia wzmacniacza idą krótkim
1,5 mm² do przejściówki ISO wpiętej w fabryczne złącze **ISO B** (ISO 10487:
B1/B2 tył prawy, B3/B4 przód prawy, B5/B6 przód lewy, B7/B8 tył lewy,
„+” / „−”) — bez nowych przewodów przez przepusty drzwiowe. Pary
i polaryzację sprawdź baterią 1,5 V (klik, membrana do przodu przy „+” na
„+”); wyjścia TDA są mostkowe, więc żaden „−” głośnika nie idzie do masy.
Z **ISO A** bierzesz tylko sygnały: **A7** (zapłon) przez PC817 na Nano #2,
opcjonalnie **A6** (światła) na przyszły tryb nocny; **A8** to masa strony
auta PC817. **A4** (+12 V stałe radia, bezpiecznik 7,5–15 A) zostaje
nieużywane — wzmacniacza z niego nie zasilasz. Tabele pinów:
[`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §2.6 i §3.2. Kolejność diagnozy przy buczeniu i procedura
ustawiania wzmocnienia: [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §5.4.

**Subwoofer (przyszłość, osobny obwód):** płytka mono **TPA3116D2**
z filtrem NE5532 ([Allegro](https://allegro.pl/listing?string=TPA3116%20subwoofer%20NE5532),
30–60 zł), zasilana z tej samej linii za KA przez własny bezpiecznik 15 A
ATO, sygnał z tego samego DAC-a przez rozgałęźnik Y. Przy 14 V daje ok.
25 W na 4 Ω (PBTL) albo ok. 45 W na 2 Ω; „100 W” wymaga ok. 24 V (step-up
12 → 24 V ≥ 150 W) — decyzja później. **F14 20 A nie wystarcza na
wzmacniacz + subwoofer** (szczyty ~12–17 A): podnieś F14 do ATO 25–30 A
na przewodzie 6 mm² i sprawdź KA 30 A oraz F7 40 A, które w szczytach
zbliżają się do granicy (ZB §13.5); wariant 24 V wymaga ponownego
przeliczenia.

### 14.1 Kwadro (4 kanały), fader, balans, zapis ustawień

Wariant z **kartą USB 5.1** (4 wyjścia analogowe w użyciu) zamiast DAC-a
stereo z rozgałęźnikami Y: przednie gniazdo karty (FL/FR) → kanały przednie
wzmacniacza TDA7850, tylne gniazdo (RL/RR) → kanały tylne. Fader działa
wtedy naprawdę.

| Klucz `audio.` | Auto | Stanowisko | Co robi |
|----------------|------|------------|---------|
| `channels` | `4` | `2` | 4 = graf EQ gra FL FR RL RR (fader + balans), 2 = stereo (sam balans) |
| `card_profile` | `output:analog-surround-40` | `''` | profil karty ustawiany przed wyborem sinka; brak → `surround-51`, brak obu → bez zmian |
| `startup_volume` | `25` | `25` | głośność po starcie (zmienialna z ekranu Audio przez API) |
| `startup_volume_mode` | `default` | `default` | `last` = ostatnia głośność, ale najwyżej `startup_volume_max` |
| `startup_volume_max` | `45` | `45` | sufit dla trybu `last` |
| `volume_step` | `5` | `5` | krok VOL+/VOL− w %: `1`, `2`, `3`, `4`, `5` albo `10` (inna wartość = 5), zmienialny na ekranie Audio |
| `volume_accel` | `false` | `false` | przyspieszenie pokrętła przy szybkim obrocie |
| `volume_accel_ms` | `200` | `200` | ząbki bliżej niż tyle ms (80..400) liczą się jako „szybki obrót” |
| `bt_input_unity` | `true` | `true` | muzyka z telefonu (A2DP) wchodzi do EQ z pełnym poziomem (wejście `bluez_input` = 1.0), patrz „Głośność z telefonu” |
| `bt_volume_sync` | `true` | `true` | suwak głośności w telefonie steruje głośnością auta (tylko telefon → BCM) |
| `rear_mode` | `ambience` | `ambience` | tył: `mirror` = kopia przodu, `ambience` = przestrzeń (matryca + opóźnienie), patrz niżej |
| `rear_width` | `60` | `60` | szerokość przestrzeni 0..100 % (0 = kopia przodu) |
| `rear_delay_ms` | `10` | `10` | opóźnienie tyłu 0..30 ms (tylko w trybie `ambience`) |

* Sink `bcm_eq_sink` zostaje **2-kanałowy** — A2DP, rozmowy HFP, widmo,
  komunikaty głosowe i ściszanie działają jak dotąd. Dopiero wyjście grafu
  (`bcm_eq_sink_output`) ma 4 kanały: lewy tor EQ idzie na FL i RL, prawy na
  FR i RR (tył wprost albo przez matrycę „Przestrzeń”, patrz niżej), każdy kanał przez własne wzmocnienie (węzeł `mixer`, wymaga
  **PipeWire ≥ 0.3.60**). Jeśli graf 4-kanałowy nie wstanie, BCM zapisze
  ostrzeżenie i gra stereo — nigdy cisza.
* Fader/balans tylko **ściszają** stronę przeciwną (krok 1 ≈ -4 dB, ±10 =
  wyłączona), nic nie jest podbijane, więc nie ma przesterowania.
* Zmiany EQ, basu/sopranu, fadera i balansu idą na żywo
  (`pw-cli set-param`), bez restartu łańcucha i bez przerwy w dźwięku;
  restart jest tylko awaryjny. Restart nie cofa już głośności do wartości
  z konfiguracji.
* Preset, własny EQ, bas/sopran, fader, balans i ostatnia głośność zapisują
  się same do `config/local.yaml` ok. 3 s po ostatniej zmianie i przy
  wyłączaniu (zapis atomowy z kopią `.bak` — zgaszenie silnika to na razie
  twarde odcięcie zasilania).
* Sprawdzenie w aucie: `wpctl status` (sink `…analog-surround-40`),
  `wpctl inspect <id karty>` (aktywny profil), a w logu BCM
  `Card … profile … -> output:analog-surround-40` i `EQ filter-chain
  started (… 4 ch)`. Tylne głośniki milczą → sprawdź w `alsamixer -c <karta>`
  kontrolki Surround/Rear (BCM odcisza je przy starcie).

#### Tył: lustro czy przestrzeń

**Dlaczego nie ma „prawdziwego” kwadro.** Wszystkie źródła w aucie —
telefon przez A2DP, Android Auto, radio, pliki — dają **stereo** (L/P).
Nie ma skąd wziąć osobnej treści na tył, więc „pełne kwadro” to zawsze jakiś
sposób rozłożenia dwóch kanałów na cztery. Są dwa:

* **Lustro** (`rear_mode: mirror`) — tył gra dokładnie to samo co przód
  (RL = L, RR = P). Tak było do tej pory. Wada: wokal i cała scena są też
  za głową, przy fader = 0 scena „siedzi” w środku auta.
* **Przestrzeń** (`rear_mode: ambience`) — pasywny dekoder matrycowy, jak
  tryb „surround/ambience” w fabrycznych radiach:

  ```
  RL = (L − w·P) / (1 + w)        RR = (P − w·L) / (1 + w)
  ```

  `w` = `rear_width` / 100. To, co wspólne dla L i P (wokal, środek miksu,
  większość basu), w tyle się znosi (przy 60 % o ok. 12 dB), a zostaje to,
  co się różni — pogłos sali, szerokie instrumenty, efekty. Scena zostaje
  z przodu, a tył dokłada przestrzeń zamiast drugiego wokalisty za głową.
  Dzielenie przez `1 + w` gwarantuje, że tył nigdy nie przekroczy poziomu
  wejścia (nawet sygnał w przeciwfazie), więc szerokość nie powoduje
  przesterowania — tył jest za to trochę cichszy (ok. −3 dB przy 60 %),
  co w razie potrzeby wyrównuje fader.
  Do tego **opóźnienie tyłu** (`rear_delay_ms`): dźwięk z tyłu przychodzi
  5–20 ms po przednim, więc ucho łączy go z przodem i lokalizuje scenę
  z przodu (efekt Haasa). W 156 sedan tylne głośniki są ok. 1 m dalej od
  kierowcy (~3 ms), domyślne +10 ms daje razem ~13 ms — środek okna, daleko
  od progu echa (~30 ms). Ostatni element to łagodna półka −6 dB·w powyżej
  7 kHz na tyle (jak pasmo 7 kHz kanału surround w dekoderze Dolby
  Surround): ostre syczące wysokie z tyłu ciągną wokal do tyłu.

Graf (`/tmp/bcm_eq_filter.conf`): na każdy tylny kanał węzeł `invert`
(odwrócony przeciwny kanał), `mixer` (Gain 1 = własny, Gain 2 = odwrócony
przeciwny), `bq_highshelf` 7 kHz i `delay`, potem jak dotąd wzmocnienie
fadera/balansu. **Topologia jest stała** — „Lustro” to te same węzły
z wartościami neutralnymi (1 / 0 / 0 dB / 0 s), więc przełączanie trybu,
szerokości i opóźnienia idzie na żywo przez `pw-cli set-param`, bez
restartu i bez przerwy w dźwięku. Wbudowane węzły zmieniają wartości
skokowo (bez płynnego przejścia), więc przy zmianie opóźnienia **i przy
przełączeniu Lustro ↔ Przestrzeń** (wzmocnienia 1/0 → 0,625/0,375 plus
opóźnienie 0 → 10 ms naraz) może być słychać jedno ciche kliknięcie z tyłu.
Suwak zapisuje zmianę dopiero po puszczeniu / chwili bez ruchu pokrętła,
więc to jedno kliknięcie na gest, nie seria.

**Wymaga PipeWire ≥ 1.0** (węzeł `invert` filter-chaina; Debian 13 ma
1.4.x). BCM raz sprawdza `pipewire --version`; na starszym (albo gdy wersji
nie da się odczytać) buduje dawny graf „lustro” i pisze w logu jedną z linii
(obie zawierają `rear ambience needs PipeWire >= 1.0`):

* `PipeWire 0.3.65 has no filter-chain 'invert' node — rear ambience needs
  PipeWire >= 1.0 …` — za stara wersja,
* `PipeWire version unknown — rear ambience matrix off: rear ambience needs
  PipeWire >= 1.0 …` — wersji nie dało się odczytać.

Gdy graf z matrycą padnie przy starcie, BCM raz próbuje go ponownie (jedna
czkawka, np. chwilowy zanik karty USB, nie wyłącza przestrzeni do końca
jazdy); dopiero po drugim padnięciu gra kwadro z tyłem jako kopią przodu,
a gdy i to padnie — stereo. Wybór innej karty / wyjścia daje matrycy nową
szansę. Ekran Audio pokazuje, czemu przestrzeń nie działa („Tryb Przestrzeń
nie uruchomił się…”, „…wymaga PipeWire 1.0…”); zaraz po starcie, zanim graf
wstanie, suwaki tyłu są aktywne, a stan odświeża się sam, bez przeładowania
ekranu.

**Strojenie na ucho w aucie** (ekran Audio → „Tył”, suwaki chodzą też
pokrętłem panelu):

1. Fader na 0, balans na 0, utwór z wyraźnym wokalem i pogłosem.
2. Tryb „Przestrzeń”, szerokość 60 %, opóźnienie 10 ms (domyślne).
3. Z fotela kierowcy wokal ma być **przed** tobą, tył ma tylko „otwierać”
   dźwięk. Wokal ciągnie do tyłu → zwiększ opóźnienie (12–18 ms) albo
   szerokość. Tył za chudy / bez basu → zmniejsz szerokość (40–50 %).
4. Słychać echo / „dwa źródła” → opóźnienie za duże, zejdź poniżej 15 ms.
5. Z tyłu za cicho → fader o 1–2 kroki w stronę tyłu (nie podbijaj
   szerokości, ona nie zwiększa głośności).
6. Posłuchaj z tylnej kanapy: pasażerowie mają słyszeć muzykę, nie sam
   pogłos — jeśli tak, szerokość w dół.

**Weryfikacja:**

* Log BCM: `EQ filter-chain started (… 4 ch, rear matrix)`; bez
  `, rear matrix` = graf lustra (sprawdź wersję: `pipewire --version`).
* `speaker-test -D pipewire -c 2 -t wav` z „Przestrzenią” na 100 %:
  „Front Left” słychać z przodu tylko po lewej, a z tyłu z **obu**
  głośników po równo (prawy w przeciwfazie) — w „Lustrze” tylko z tylnego
  lewego. To znak, że matryca działa. Ten sam dźwięk na obu kanałach naraz
  (mono, np. wokal w nagraniu mono) przy 100 % z tyłu prawie znika.
* Szerokość 0 % albo tryb „Lustro” = dokładnie dawne zachowanie (tył =
  przód); opóźnienie 0 ms + szerokość 0 % w „Przestrzeni” brzmi tak samo
  jak „Lustro”.
* Kanały tylne bez dźwięku w ogóle → to nie matryca: `alsamixer -c <karta>`
  (Surround/Rear) i fader, jak wyżej.

#### Krok głośności

Jedno VOL+/VOL− (ząbek pokrętła panelu, przycisk na kierownicy, klawisz)
zmienia głośność o `audio.volume_step` procent. Ekran Audio ma pod
„Głośność po starcie” wybór **Krok głośności** z liczbą kroków od ciszy do
maksimum:

| Krok | Kroków 0 → 100 |
|------|----------------|
| 1 % | 100 |
| 2 % | 50 |
| 3 % | 34 (ostatni krótszy: 99 → 100) |
| 4 % | 25 |
| 5 % | 20 (domyślnie, jak dotąd) |
| 10 % | 10 |

* Zmiana działa od razu (BCM czyta krok przy każdym naciśnięciu) i od razu
  zapisuje się do `config/local.yaml` (zapis atomowy) — to rzadkie,
  świadome ustawienie, więc nie czeka na zbiorczy zapis co 3 s.
* Głośność nie jest „przyciągana” do siatki kroku: zostaje liczbą 0..100,
  a końce są obcinane, więc z 3 % krokiem 5 % zawsze dojdziesz do 0 i do
  100. Głośność po starcie i limit działają tak samo przy każdym kroku.
* Suwak głośności na ekranie A1 ustawia dowolną wartość (co 1 %) —
  krok dotyczy tylko VOL+/VOL−.
* **Jeden ząbek = jeden krok.** Każdy ząbek dociera do BCM dwiema drogami
  (evdev z Pro Micro i kopia z przeglądarki kiosku) i dotąd obie zmieniały
  głośność — ząbek dawał 2 × 5 = 10 %, czyli tylko 10 kroków. Teraz kopia
  jest odrzucana: ten sam kierunek z drugiego źródła w ciągu
  `swc.knob_dedup_ms` (150 ms), a przy podłączonym Pro Micro kopia
  z przeglądarki do 0,5 s po ząbku z evdev. Pojedynczy klawisz
  z przeglądarki (klawiatura na stanowisku) dalej działa.
* **Przyspieszenie** (`audio.volume_accel: true`, domyślnie wyłączone):
  ząbki w tym samym kierunku bliżej niż `volume_accel_ms` to „szybki
  obrót” — co 2 ząbki krok rośnie o jeden (x2, x3, najwyżej x4), ale nigdy
  ponad 10 % na ząbek. Z krokiem 1 % wolny obrót daje precyzję, szybki
  przechodzi skalę w kilkunastu ząbkach. Domyślne okno 200 ms (a nie
  80 ms) to **szacunek**: odstęp ząbków z drabinki rezystorowej nie został
  zmierzony (firmware potwierdza ząbek po `SWC_CONFIRM_MS` = 60 ms) —
  zmierz go w aucie (log `input.volume_up` z czasami) i popraw
  `volume_accel_ms`. Przerwa albo zmiana kierunku wraca do zwykłego kroku.
  Kroki podane jawnie w zdarzeniu (np. `input.volume_up` z liczbą) nigdy
  nie są przyspieszane.
* Przytrzymanie VOL+/VOL− (pokrętło albo kierownica) **nie** przyspiesza:
  firmware wysyła jedno naciśnięcie na zdarzenie, a autorepeat evdev
  (wartość 2) jest pomijany przez `arduino_hid`.
* Przyspieszenie zakłada drogę Pro Micro → evdev. Bez Pro Micro
  (stanowisko) kopia z przeglądarki spóźniona ponad `swc.knob_dedup_ms`
  (150 ms) liczy się jak drugi ząbek i może zacząć „szybki obrót” — na
  stanowisku zostaw `volume_accel: false`.

#### Głośność z telefonu (Bluetooth)

Dotąd suwak głośności w telefonie przez BCM nic nie zmieniał, a muzyka
z telefonu była cicha: PipeWire wiązał głośność wejścia `bluez_input.*`
z głośnością AVRCP telefonu („hardware volume”), więc strumień był
ściszany jeszcze przed korektorem. Teraz:

* `config/wireplumber/wireplumber.conf.d/52-bcm-bt-volume.conf` wyłącza
  hardware volume dla A2DP (rola `a2dp_source` = telefon gra do nas;
  rozmowy HFP bez zmian). BCM po podłączeniu telefonu ustawia wejście
  `bluez_input` na 1.0 (`audio.bt_input_unity`).
* Suwak w telefonie (BlueZ `MediaTransport1.Volume`, 0..127) ustawia
  głośność auta jak pokrętło: 0 → 0 %, 64 → 50 %, 127 → 100 %, z ekranem,
  OSD i zapamiętaniem (`audio.bt_volume_sync`). Tylko w jedną stronę —
  pokrętło nie rusza suwaka w telefonie. Poziom zgłaszany przez telefon przy
  połączeniu i po pauzie jest pomijany (BCM zostaje przy swojej głośności) —
  działa dopiero ruch suwaka.
* **Trzeba ponownie uruchomić `setup-x86.sh`** (albo `apply-fixes.sh`).
  Ręcznie: skopiuj plik do `/etc/wireplumber/wireplumber.conf.d/`,
  zrestartuj WirePlumbera jako użytkownik kiosku
  (`systemctl --user restart wireplumber`) i połącz telefon ponownie.
  Bez tego pliku BCM **nie** ustawia wejścia na 1.0 (telefonowi wysłałoby
  to „głośność 127” i suwak skoczyłby na maksimum), nie podąża za suwakiem
  i zapisuje w logu jedno ostrzeżenie `input volume NOT set to 100%`.
* Sprawdzenie (tylko odczyt), przy grającym telefonie:
  `wpctl status | grep -i bluez_input` — oczekiwane `[vol: 1.00]`.

### 14.2 Ekran Audio i pokrętło panelu

Ekran Audio jest ułożony pod główny ekran 1540×720 (ograniczeniem jest
wysokość 720 px), więc ustawienia są podzielone na **zakładki** — pionowy
pasek po lewej. Przełączenie zakładki nie przerysowuje ekranu, a wybrana
zakładka zostaje zapamiętana do następnego wejścia (do restartu kiosku). W
pasku pod zakładkami: **„Preamp (auto): −X dB”** (tylko do odczytu —
automatyczny zapas przed przesterowaniem z § 14.3, liczony z ustawień,
głośności i głośności źródła; 0 dB = nic nie jest ściszane), wiersz błędu (widoczny na
każdej zakładce) i „Powrót do panelu”.

| Zakładka | Co tam jest | Klucze `audio.` |
|---|---|---|
| **Korektor** | presety jako duże przyciski (Płasko, Jazda 1–3, Hard rock, Hip-hop, Jazz, Pop, R&B, Klasyczna, Użytkownika; stare Rock / Bas+ tylko gdy wybrane), korektor 10-pasmowy (suwaki pionowe, dB), barwa: bas / środek / sopran | `eq_preset`, `eq_custom_gains`, `bass`, `mid`, `treble` |
| **Efekty** | Loudness (Wył./1/2), podbicie basu (Wył./+1…+5), korekcja z głośnością (Wył./Wł.), dynamika (Wył./1–3), podniesienie sceny (Wył./Niski/Średni/Wysoki), poszerzenie przodu (Wył./Mały/Średni/Duży) — przyciski z jednozdaniowym opisem; pod spodem „Teraz: 80 Hz … · 2,5 kHz … · 8 kHz …” (co efekty dają przy bieżącej głośności) | `loudness`, `bass_boost`, `vol_link`, `sound_response`, `sound_lift`, `space_enhance` |
| **Scena** | układ wyjścia (Kwadro / Stereo, tylko odczyt), fader (T10…P10) i balans (L10…P10), tył **Lustro / Przestrzeń** z szerokością i opóźnieniem (tylko kwadro); DTA: miejsce odsłuchu **Wył. / Kierowca / Pasażer / Cały przód**, dla każdego głośnika odległość (cm) i poziom (dB) z wyliczonym opóźnieniem, obok widok auta z góry (4 głośniki w drzwiach, tweetery w słupkach A, głowa słuchacza), **„Przywróć preset 156”** (pyta o potwierdzenie; przywraca odległości i 0 dB tylko dla wybranego miejsca) | `fader`, `balance`, `rear_mode`, `rear_width`, `rear_delay_ms`, `dta_position`, `dta_distances`, `dta_gains` |
| **Zwrotnica** | filtr górnoprzepustowy przodu i tyłu: Wył. albo 30…250 Hz, nachylenie 12 / 24 dB/okt | `hpf_front_hz`, `hpf_front_slope`, `hpf_rear_hz`, `hpf_rear_slope` |
| **Głośność** | głośność po starcie (**Domyślna / Ostatnia**, wartość, limit), krok głośności (1/2/3/4/5/10 % z liczbą kroków), głośność źródła −15…+6 dB (Android Auto, Bluetooth, Radio FM — zarezerwowane) z obwódką i „gra teraz” przy źródle, które właśnie gra; przycisk „Restart komputera” | `startup_volume`, `startup_volume_mode`, `startup_volume_max`, `volume_step`, `volume_adjust` |

Wartości mają jednostki (dB, %, ms, cm; fader P = przód, T = tył; balans
L / P). Wszystkie pola dotykowe mają co najmniej 44 px. Przy skali
interfejsu 1,0 każda zakładka mieści się nad paskiem nawigacji bez
przewijania; przy większej skali (do 1,4) zakładka może się przewijać, ale
ostatni element zawsze da się wysunąć nad pasek nawigacji, a pasek zakładek
stoi w miejscu (sprawdza to `tests/js/audio_layout_browser_smoke.js`).
Zmiana suwaka nie przerysowuje ekranu i idzie do BCM ok. 0,4 s po ostatnim
ruchu (na żywo, bez przerwy w dźwięku): korektor, barwa, fader, tył i
głośność po starcie przez `/api/audio/eq`, reszta przez `/api/audio/dsp`.
Przyciski wyboru (efekty, filtry, miejsce DTA) zmieniają się od razu; gdy
BCM odrzuci zmianę, wraca poprzednia wartość i pojawia się błąd. Tak samo
suwaki: odrzucona zmiana wraca do ostatniej wartości potwierdzonej przez
BCM (wartość, suwak i pokrętło). Ostrzeżenie „Zmiana działa, ale nie
zapisała się” zostaje w pasku zakładek, dopóki zapis się nie uda — inne
udane zmiany go nie kasują. Odległość DTA zmienia się co 2 cm na ząbek
pokrętła / stuknięcie −/+ (0,06 ms), środek barwy pokazuje dB (1 krok =
1 dB). Nachylenie filtra jest wyszarzone, gdy filtr jest „Wył.”.

Gdy efekty nie są w działającym grafie (`audio.dsp_enabled: false` albo
awaryjny powrót do samego korektora), pasek zakładek pokazuje „Preamp:
brak (efekty wyłączone)” zamiast wartości, linia „Teraz: …” na zakładce
Efekty jest pusta, a zakładki Efekty, Scena (DTA), Zwrotnica i Głośność
mówią, dlaczego zapisane ustawienia nie grają. W czasie rozmowy żadne
źródło nie jest oznaczone „gra teraz” (rozmowa nie dostaje korekty
głośności źródła).

**Pokrętło.** Każdy suwak (także środek, odległości i poziomy DTA, głośność
źródła, głośność po starcie i jej limit) można kręcić pokrętłem panelu.
Stuknięcie w nazwę albo wartość suwaka (nie w sam suwak —
wartość nie skacze) przełącza pokrętło panelu z głośności na ten suwak:
wiersz dostaje obwódkę, plakietkę „Pokrętło” z dużą wartością i pasek
odliczania, a górny pasek pokazuje „pokrętło: Bas”. Przeciągnięcie suwaka
albo −/+ też go wybiera. Pokrętło wraca do głośności:

* po 5 s bez obrotu (`swc.knob_focus_ttl_s`, liczone też w BCM — zawieszony
  albo przeładowany kiosk nie zostawi martwej głośności; ekran bierze ten
  czas z BCM, więc pasek odliczania zgadza się z ustawieniem),
* po drugim stuknięciu w ten sam suwak, stuknięciu obok, zmianie ekranu
  albo zakładki,
* od razu przy rozmowie telefonicznej, oknie wypadkowym (odliczanie / SMS /
  połączenie 112) i wyłączaniu BCM, oraz gdy kiosk rozłączy się z BCM.

Szczegóły: bramka jest w BCM (`src/input/knob_focus.py`,
`ActionDispatcher.dispatch_keycode`), bo każdy ząbek przychodzi dwiema
drogami — evdev z Pro Micro i kopia z przeglądarki kiosku. Gdy Pro Micro
jest podłączony, liczy się tylko kopia evdev; bez niego (stanowisko) kopia
z przeglądarki. Dodatkowo ten sam kierunek z drugiego źródła w ciągu
`swc.knob_dedup_ms` (150 ms) jest pomijany. Przejęcie pokrętła przyjmuje
tylko kiosk (loopback) — telefon w sieci auta nie może go zabrać, a jego
klawisze VOL+/− zawsze zmieniają głośność (nigdy nie ruszają suwaka).

> **Uwaga:** przyciski VOL+/− na kierownicy wysyłają te same kody co
> pokrętło, więc gdy suwak jest wybrany, one też nim ruszają (najdłużej 5 s
> po ostatnim ruchu). Wyciszenie (MUTE) działa zawsze.

### 14.3 Ustawienia dźwięku w stylu JVC

Zestaw ustawień jak w menu audio typowego radia JVC (KD-X382BT i podobne):
presety EQ, EASY EQ (bas / **środek** / sopran), Loudness, podbicie basu,
korekcja z głośnością, dynamika, podniesienie i poszerzenie sceny, filtry
górnoprzepustowe, wyrównanie czasowe (DTA) i głośność osobno dla źródła.
K2 Technology (zastrzeżony algorytm JVC) i ustawienia subwoofera pominięte —
w aucie nie ma subwoofera. Kod i uzasadnienie każdej krzywej:
`src/audio/dsp.py`; graf: `src/audio/pipewire_ctrl.py`.

**Auto, dla którego to jest strojone:** Alfa Romeo 156 sedan, kierownica
po lewej (kierowca = **lewy przód**), 4 × Kenwood KFC-S1756 (16,5 cm,
współosiowe) w **czterech drzwiach** (tylne w tylnych drzwiach, nie na
półce), fabryczne głośniki wysokotonowe w słupkach A na **tym samym**
kanale co przednie drzwi (pasywnie, bez dodatkowych zwrotnic), **bez
subwoofera**, 4 kanały FL FR RL RR z TDA7850 przez wtyczkę ISO.
Tak wygląda tryb **TDA**; dopóki głośnikami steruje radio JVC przez AUX,
BCM pracuje w trybie **JVC (AUX)** — stereo, fader / tył / DTA w radiu
(§ 14.4).

#### Tor sygnału

```
wejście L/P → przedwzmacniacz (zapas + głośność źródła)
  → korektor 10-pasmowy (preset + bas / środek / sopran)
  → efekty: półka 80 Hz (podbicie basu + Loudness + korekcja z głośnością
            + dynamika), szczyt 2,5 kHz (dynamika), półka 8 kHz (Loudness
            + korekcja z głośnością)
  → PRZÓD: poszerzenie (środek/bok, bok powyżej 160 Hz) → podniesienie
           sceny (500 Hz / 4 kHz) → filtr górnoprzepustowy przodu → DTA
           → fader × balans × poziom DTA → FL / FR
  → TYŁ:   matryca „Przestrzeń” (§ 14.1) → półka 7 kHz → filtr
           górnoprzepustowy tyłu → opóźnienie „Przestrzeni” → DTA
           → fader × balans × poziom DTA → RL / RR
  → limiter szczytów (sufit −1 dBFS, tylko z swh-plugins, § 14.4)
  → wyjście
```

W trybie JVC (AUX) graf jest stereo: tylko gałąź PRZÓD (bez
poszerzenia — brak węzłów `invert`), fader 0 i DTA wyłączone (§ 14.4).

* **Topologia grafu jest stała** — każde ustawienie to wartość węzła,
  zmieniana na żywo (`pw-cli set-param`), bez restartu i bez przerwy
  w dźwięku. „Wyłączone” = te same węzły z wartością neutralną.
* **Zapas przed przesterowaniem (preamp).** Najwyższy punkt
  charakterystyki całego toru (preset, bas / środek / sopran, efekty,
  podniesienie sceny, poszerzenie — liczony z prawdziwych filtrów, osobno
  dla przodu i tyłu, RAZEM z filtrami górnoprzepustowymi, w krokach
  0,5 dB) to `status.headroom_db`. Głośność (`wpctl`) działa PRZED grafem,
  więc przedwzmacniacz ścisza tylko o tyle, ile przy **bieżącej**
  głośności (i bieżącym `volume_adjust`) przekroczyłoby 0 dBFS
  (`status.attenuation_db`). Przy cichym słuchaniu nic nie jest ściszane —
  Loudness i podbicia działają w pełni; dopiero blisko maksimum gałki
  preamp zaczyna odejmować i dalsze kręcenie w górę już nie zwiększa
  poziomu (zamiast przesterowania). Przy podgłaśnianiu preamp idzie od
  razu (bez czekania), przy ściszaniu z małym opóźnieniem.
  `GET /api/audio/dsp` → `status.headroom_db`, `status.attenuation_db`,
  `status.preamp_db`. Preamp to jedno płaskie wzmocnienie przed
  korektorem: **nigdy nie zmienia kształtu krzywej**, tylko jej poziom
  (pasmo +5 dB zawsze jest 5 dB nad resztą). Blisko maksimum gałki
  korektor nie może jednak grać głośniej niż „płasko” bez przesterowania,
  więc tam zamiast podbijać ścisza resztę — pod „Preamp (auto)” pojawia
  się wtedy „blisko max: korektor ścisza resztę”. Pełną wagę ma słyszalna
  część charakterystyki (do 16 kHz); powyżej 16 kHz podbicie liczy się
  pomniejszone o 6 dB (w muzyce jest tam dużo mniej energii), a półki
  korektora (31 Hz, 16 kHz) mają kształt bez przerzutu (Q 0,7071), więc
  preamp nie zabiera poziomu za podbicia, których nikt nie słyszy. Dla
  presetów JVC (także z efektami na maksimum) nic powyżej 16 kHz nie
  zostaje pominięte poza ≤ 1,5 dB; duże własne podbicie pasma 16 kHz
  (np. +12 dB) jest liczone ponownie. Pełnej skali ton testowy powyżej
  16 kHz z dużym podbiciem sopranów może jednak przesterować przy
  gałce blisko maksimum.
  **Z limiterem** (`audio.limiter: auto` i zainstalowane swh-plugins,
  § 14.4) preamp ścisza o 4 dB mniej (`audio.limiter_drive_db`): do 4 dB
  podbicia przechodzi w pełni, a szczyty łapie limiter z sufitem −1 dBFS —
  podbicia brzmią jak podbicia, a nie jak „wszystko inne ciszej”. Pod
  „Preamp (auto)” jest wtedy „auto; szczyty łapie limiter”.
* **Koszt CPU:** 62 węzły w kwadro z matrycą (42 filtry biquad, 12
  mikserów, 6 linii opóźniających, 2 odwracacze) — ok. 10 mln mnożeń na
  sekundę, poniżej 1 % jednego rdzenia (szacunek; sprawdź `pw-top`).
* Wyłącznik awaryjny: `audio.dsp_enabled: false` = graf bez tych stopni
  (jak przed tą zmianą). Gdy graf z efektami nie wstanie (dwa razy pod
  rząd), BCM **najpierw** rezygnuje z efektów i uruchamia ten sam układ
  (kwadro, matryca tyłu, fader) bez nich — w logu: `EQ graph with the JVC
  DSP stages did not start`. Dopiero gdy i taki graf nie wstanie, działają
  wcześniejsze kroki awaryjne (lustro tyłu, potem stereo). Limiter
  (§ 14.4) odpada jeszcze wcześniej: graf z limiterem, który dwa razy nie
  wstanie, startuje bez niego, a efekty i układ kanałów zostają.

#### Klucze `audio.` (wszystkie zmienialne przez `/api/audio/dsp`)

| Klucz | Auto | Stanowisko | Wartości / co robi |
|-------|------|------------|--------------------|
| `dsp_enabled` | `true` | `true` | stopnie DSP w grafie |
| `mid` | `0` | `0` | środek −9..+9 kroków (krok = +1 dB na każdym z pasm 500 Hz / 1 kHz / 2 kHz; pasma się nakładają, więc +9 daje szczyt ok. +12,6 dB przy 1 kHz); bas i sopran zostają w dB, −12..+12 (zgodność z zapisanymi ustawieniami) |
| `loudness` | `0` | `0` | 0 / 1 / 2: bas +4 / +7 dB, sopran +2 / +3 dB przy cichym słuchaniu, zanika liniowo (w dB) od ok. 25 % do ok. 71 % głośności |
| `bass_boost` | `0` | `0` | 0..5 → +2 / +3 / +4 / +5 / +6 dB na półce 80 Hz |
| `vol_link` | `false` | `false` | korekcja z głośnością: od ok. 32 % do ok. 79 % głośności bas rośnie do +3 dB, sopran do +1 dB |
| `sound_response` | `0` | `0` | 0..3: bas +1,5 / +3 / +4 dB i 2,5 kHz +1 / +1,5 / +2 dB |
| `sound_lift` | `off` | `off` | `off` / `low` / `middle` / `high`: tylko przód, 4 kHz +1 / +2 / +3 dB i 500 Hz −1 / −1,5 / −2 dB |
| `space_enhance` | `off` | `off` | `off` / `small` / `medium` / `large`: poszerzenie przodu, bok ×0,15 / 0,3 / 0,5 |
| `hpf_front_hz`, `hpf_rear_hz` | `50` | `0` | `0` = wył. albo 30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 180, 220, 250 Hz |
| `hpf_front_slope`, `hpf_rear_slope` | `12` | `12` | 12 albo 24 dB/okt |
| `dta_position` | `driver` | `off` | `off` / `driver` / `passenger` / `front_all` |
| `dta_car` | `alfa156_sedan` | `alfa156_sedan` | preset odległości („typ auta”) |
| `dta_distances` | tabela niżej | z presetu | cm 0..610, osobno dla każdego miejsca i głośnika |
| `dta_gains` | same `0` | same `0` | dB −8..0, osobno dla każdego miejsca i głośnika |
| `volume_adjust` | same `0` | same `0` | dB −15..+6 dla `android_auto`, `bluetooth`, `fm_radio` (zarezerwowane, patrz niżej) |
| `limiter` | `auto` | brak klucza = `off` | `auto` / `off`: limiter szczytów na końcu grafu (§ 14.4) |

Filtr przodu w trybie JVC (AUX) i głośność startowa należą do profilu
trybu (`audio.output_profiles`, § 14.4) — wartości w tabeli to tryb TDA.

Sumy efektów mają sufity: **półka basu najwyżej +9 dB** (tyle zniosą
głośniki 16,5 cm w drzwiach bez subwoofera — więcej to tylko wychylenie
membrany i stuki boczków), **półka sopranu najwyżej +4 dB**, podniesienie
sceny najwyżej +3 dB — fabryczne głośniki wysokotonowe w słupkach są
pasywne i delikatne. Wartości zależne od głośności (Loudness, korekcja
z głośnością) zmieniają się w krokach 1 dB, ok. 0,3 s po ostatnim ruchu
gałki (najpóźniej 3 s przy ciągłym kręceniu; nie przy każdym ząbku):
zmiana wzmocnienia filtra zeruje jego stan, a na półce basu przy głośnej
muzyce to słyszalne „pyknięcie”. Pełne Loudness 2 to w całym zakresie
głośności ok. 7 takich zmian basu i 3 sopranu.

**Dlaczego filtr 50 Hz / 12 dB w aucie.** KFC-S1756 w nieszczelnych
drzwiach (to nie jest obudowa) poniżej ok. 50 Hz daje głównie wychylenie
membrany i drgania boczków, a nie ciśnienie akustyczne — a podbicie basu,
Loudness i najniższe pasmo EQ pchałyby tam najwięcej energii. Łagodne
12 dB/okt. zostawia „ciepło” basu (wnętrze sedana samo podbija najniższą
oktawę), a nie ma subwoofera, który przejąłby niższe częstotliwości — więc
nie ustawiaj wyżej niż 60–70 Hz. 24 dB/okt. (Linkwitz-Riley, −6 dB na
częstotliwości filtra) tnie ostrzej, gdy przy podbiciu basu drzwi dalej
stukają. „Wył.” = oba filtry na 10 Hz (niesłyszalne, chronią przed
podźwiękami).

**Poszerzenie przodu.** `L' = L + s·HP(L − P)`: sygnał bezpośredni
zostaje bez zmian (wzmocnienie 1), dochodzi tylko różnica kanałów powyżej
160 Hz. Środek (wokal) i bas grają dokładnie tak głośno jak przedtem,
a balans przód/tył się nie przesuwa; to, co szerokie w nagraniu
(instrumenty z boku, pogłos), staje się wyraźniejsze — to daje wrażenie
szerszej sceny. Najgorszy przypadek (sygnał w przeciwfazie, +1,2..+6 dB)
pokrywa zapas preampu. Bas poniżej ok. 160 Hz zostaje mono (fale > 1,7 m, w aucie i tak
nielokalizowalne; różnica w przeciwfazie między drzwiami tylko by się
znosiła). Wymaga `channels: 4` i PipeWire ≥ 1.0 (węzeł `invert`, jak
„Przestrzeń”); inaczej `status.space_available` = `false` i ustawienie
czeka.

#### DTA — wyrównanie czasowe

Każdy głośnik dostaje opóźnienie `(najdalszy − własna odległość) / 343 m/s`
— dźwięk ze wszystkich czterech dociera do głowy naraz, a scena przesuwa
się na środek przed słuchaczem. Mniejsza odległość = większe opóźnienie
tego głośnika. Zmiana odległości jest wysyłana ok. 0,3 s po ostatnim
ruchu gałki i może raz cicho cyknąć (przesuwa się linia opóźniająca). Najdalszy głośnik ma 0, maks. 610 cm ≈
17,8 ms. Poziom (−8..0 dB) dodatkowo ścisza bliższe głośniki. Opóźnienie
„Przestrzeni” (`rear_delay_ms`, § 14.1) **dodaje się** do opóźnienia DTA
tyłu (dwa węzły po kolei), więc tył przychodzi dokładnie `rear_delay_ms`
po przodzie.

**Odległość przodu** = punkt między tweeterem w słupku A a głośnikiem
w drzwiach: oba grają ten sam kanał przez fabryczną zwrotnicę, głośnik
w drzwiach niesie prawie wszystko, co lokalizuje głos, więc punkt leży
bliżej niego — zmierz oba i weź ok. `(2 × drzwi + słupek) / 3`.

Preset `alfa156_sedan` (SZACUNKI — zmierz taśmą):

| Miejsce | FL | FR | RL | RR |
|---------|----|----|----|----|
| `driver` (kierowca) | 75 | 130 | 105 | 150 |
| `passenger` (lustro) | 130 | 75 | 150 | 105 |
| `front_all` (między fotelami) | 95 | 95 | 125 | 125 |

`POST /api/audio/dsp` z `{"dta_reset": true}` przywraca odległości
z presetu i poziomy 0 dB dla **wybranego** miejsca (inne zostają).

#### Głośność źródła

Przesunięcie −15..+6 dB na przedwzmacniaczu, przełączane samo, gdy zmienia
się źródło:

* `android_auto` — telefon połączony z Android Auto
  (`multimedia.openauto_status` = `connected`); ma pierwszeństwo,
* `bluetooth` — telefon gra przez A2DP (`bt.media_playing`),
* `fm_radio` — zarezerwowane: w kodzie nie ma modułu radia FM, więc dziś
  nigdy nie jest aktywne (ustawienie czeka na moduł radia),
* wszystko inne (dźwięki systemowe, nierozpoznane) — 0 dB. Odtwarzacza
  plików i AUX w kodzie nie ma.

Przy zmianie źródła nowe przesunięcie idzie od razu (jeden skok poziomu,
bez narastania). Stan źródła jest odczytywany także przy starcie modułu
audio (gdy Android Auto już jest połączone albo telefon już gra). W czasie
rozmowy telefonicznej przesunięcie = 0 dB (rozmowa też idzie przez
`bcm_eq_sink`, a nie jest źródłem muzyki).

Plus (+1..+6 dB) dla źródeł, które grają za cicho, działa tylko tak
daleko, jak pozwala zapas: przy niższej głośności w pełni, blisko maksimum
gałki (szczególnie z podbiciami) preamp go znosi — nic nie przesteruje.

#### Korektor w aucie — jak sprawdzić, że działa

Presety (`src/audio/dsp.py`, `JVC_PRESETS`) są dobrane pod to auto: bas
w pasmach 62 / 125 Hz (pasmo 31 Hz i tak wycina filtr 50 Hz i drzwi go
nie zagrają), każdy preset zmienia coś w zakresie 80 Hz – 8 kHz o co
najmniej 3 dB, bez szerokich cięć 500 Hz – 1 kHz, które brzmią jak
„ciszej”, a nie „inaczej”. Testy (`tests/test_audio_dsp.py`,
`TestGraphResponse`) liczą charakterystykę **wygenerowanego** grafu wzorami
filtrów PipeWire i sprawdzają m.in., że +10 dB przy 62 Hz daje +10 dB
względem 1 kHz, a preamp przy 100 % nie zmienia kształtu krzywej.

W aucie (tylko odczyt, jako użytkownik kiosku, nic nie zmienia):

1. **Czy preamp ścisza przy Twojej głośności?** Na ekranie Audio patrz na
   „Preamp (auto)” przy przełączaniu Płasko → Jazz → Hard rock albo:
   `curl -s http://127.0.0.1:5002/api/audio/dsp | python3 -m json.tool | grep -E 'peak_db|attenuation_db|preamp_db'`.
   `attenuation_db` > 0 = głośność jest blisko maksimum i korektor ścisza
   resztę zamiast podbijać (kształt zostaje, poziom spada).
2. **Czy muzyka idzie przez korektor?** BCM sprawdza to sam po każdym
   starcie grafu, po podłączeniu telefonu, starcie muzyki z BT i AA:
   strumień grający prosto do karty = w logu `EQ bypassed: …`, na pasku
   Audio „Korektor pominięty (n)”, nazwy strumieni na karcie „Głośność”;
   gdy domyślnym wyjściem nie jest `bcm_eq_sink`, BCM przywraca je
   (`Default sink is …`). Wejście telefonu (`bluez_input…`) podpięte
   prosto do karty BCM odpina samo (`EQ bypass removed: …`) — to była
   „sucha” kopia grająca obok korektora, przez którą zmiany korektora
   było słabo albo wcale słychać. Ręcznie:
   `wpctl status` — `bcm_eq_sink`
   ma być domyślnym wyjściem (gwiazdka), a strumień Android Auto
   (autoapp / „QtPulseAudio…”) i `bluez_input…` mają wisieć pod
   `bcm_eq_sink`, nie bezpośrednio pod `alsa_output.usb-…`. Pomocniczo:
   `pw-link -l | grep -B1 -A3 -i -E 'autoapp|qt|bluez_input'` oraz
   `pw-dump | grep -n '"target.object"'` (czy jakiś strumień nie jest
   przypięty na sztywno do karty). Jeśli AA gra prosto do karty, żadna
   zmiana korektora nie będzie słyszalna — wtedy daj znać (do poprawki
   w routingu).
3. **Czy wartości dochodzą do grafu?** Ustaw w „Użytkownika” +10 dB przy
   62 Hz i sprawdź:
   `pw-cli enum-params $(pw-dump | python3 -c 'import json,sys; print(next(o["id"] for o in json.load(sys.stdin) if (o.get("info") or {}).get("props",{}).get("node.name")=="bcm_eq_sink"))') Props | grep -A1 -E '"eqL_2:Gain"'`
   (dokładnie `bcm_eq_sink` — nie `bcm_eq_sink_output`)
   — powinno być `10.0`.
4. **Logi:** `journalctl -u bcm-headunit --since -1h | grep -E 'EQ live update failed|EQ filter-chain started|Default sink|EQ bypassed|did not appear'`
   — częste „EQ live update failed” albo powtarzające się „started” =
   graf się restartuje.
5. **Odsłuch:** przy ok. 40 % głośności ustaw w „Użytkownika” +10 dB przy
   125 Hz i −10 dB przy 4 kHz — dźwięk ma zrobić się wyraźnie dudniący
   i stłumiony. Jeśli nic się nie zmienia, dźwięk omija korektor (pkt 2).
6. **Tryb JVC — czy telefon nie gra do JVC po jego własnym Bluetooth?**
   Gdy telefon jest sparowany także z JVC, muzyka może iść telefon → JVC
   (BT), a nie telefon → BCM → AUX; wtedy korektor BCM nic nie zmienia,
   bo dźwięk w ogóle przez BCM nie przechodzi. Sprawdź na wyświetlaczu
   JVC źródło (ma być AUX, nie BT AUDIO) i w telefonie, do czego jest
   podłączone audio multimedialne. Przy grającej muzyce z BT w trybie JVC
   zapisz `pw-link -l` i `wpctl status` — raz od razu, raz po przełączeniu
   trybu TDA → JVC — i porównaj, czy `bluez_input…` wisi tylko pod
   `bcm_eq_sink`.

#### API

* `GET /api/audio/dsp` — ustawienia, `status` (co DSP robi teraz:
  `effects_db`, `headroom_db`, `attenuation_db` (razem ze stałym zapasem),
  `reserve_db` (stały zapas na korektor trybu, § 14.4), `preamp_db`,
  `source`, `call_active`, `dta_delay_ms`, `space_available`, `reason`,
  `limiter`, `output_mode`, `eq_bypass` — strumienie grające prosto do
  karty, z ostatniego sprawdzenia routingu) i `choices` (dozwolone
  wartości).
* `POST /api/audio/dsp` — dowolny podzbiór kluczy z tabeli plus
  `dta_reset`; tabele DTA i `volume_adjust` można podać częściowo
  (`{"dta_distances": {"driver": {"fl": 80}}}`). Wszystko jest
  sprawdzane przed zmianą: zła wartość = 400 z listą `fields`, nic się nie
  zmienia; liczby są obcinane do zakresu, a częstotliwości filtra muszą być
  z listy (55 Hz = błąd, nie zaokrąglenie). Ciało do 4 KB.
* `GET/POST /api/audio/eq` — dodatkowo `mid` (z `mid_step_db`; bas i sopran
  w `tone_unit` = dB), a preset `user` = `custom`. Stare nazwy presetów
  z `local.yaml` (`rock`, `bass_boost`) działają dalej, ale na liście
  `presets` (przyciski) są tylko wtedy, gdy jeden z nich jest wybrany —
  obok efektu BASS BOOST i presetu `hard_rock` byłyby duplikatami.
* Pokrętło panelu (§ 14.2) może prowadzić `mid`, odległości i poziomy DTA
  (`dta_dist_fl` … `dta_gain_rr`, dla wybranego miejsca) i głośność źródeł
  (`vol_adj_android_auto`, `vol_adj_bluetooth`, `vol_adj_fm_radio` —
  ostatnie zarezerwowane, jak wyżej).
  Przełączniki (Loudness, filtr, miejsce…) nie są celem pokrętła.

#### Strojenie w Alfie 156 — krok po kroku

Postój, silnik na biegu jałowym (szum jak w trasie, tylko cichszy), drzwi
zamknięte. Utwór dobrze znany, z wyraźnym wokalem w środku; potem coś
z basem.

1. **Start od zera:** preset `flat`, bas / środek / sopran 0, efekty
   wyłączone, fader i balans 0, „Przestrzeń” jak w § 14.1.
2. **Zmierz odległości taśmą** z fotela kierowcy w normalnej pozycji, od
   miejsca między uszami (np. zagłówek przesunięty do głowy):
   * do środka siatki głośnika w lewych i prawych przednich drzwiach oraz
     do tweetera w lewym i prawym słupku A; przód = `(2 × drzwi + słupek) / 3`,
   * do środka siatek w tylnych drzwiach,
   * wpisz w `dta_distances.driver` (cm, zaokrąglone do 1 cm). Pasażer:
     to samo z jego fotela (albo lustro), `front_all` — z punktu między
     zagłówkami.
3. **DTA = `driver`.** Wokal ma stać na środku deski, nie przy lewych
   drzwiach. Ciągnie w lewo → ZMNIEJSZ odległość FL o 5–10 cm (mniejsza
   odległość = więcej opóźnienia lewego przodu), w prawo → zmniejsz FR. Gdy środek jest, a jeden
   bok wciąż głośniejszy — poziom DTA tego głośnika −1..−2 dB.
4. **Filtry:** przód i tył 50 Hz / 12 dB. Utwór z mocnym basem, gałka do
   typowej głośności w trasie: boczki drzwi stukają albo bas „trzepocze” →
   60–70 Hz albo 24 dB/okt. Tył możesz dać wyżej (70–80 Hz) — tylne drzwi
   mają grać przestrzeń, nie bas.
5. **Barwa:** preset albo bas / środek / sopran. Za dużo dudnienia przy
   ~100–200 Hz w drzwiach → środek albo pasmo 125/250 Hz w dół, nie bas.
6. **Efekty (w trasie):**
   * Loudness 1 — gdy często słuchasz cicho; przy głośnym słuchaniu i tak
     zanika,
   * korekcja z głośnością — przy szybszej jeździe (szum opon), sprawdź na
     autostradzie, czy bas nie dudni przy wysokiej głośności,
   * podbicie basu najwyżej 2–3 na tych głośnikach; jeśli drzwi stukają,
     cofnij albo podnieś filtr,
   * podniesienie sceny `low`/`middle` — scena ma się podnieść z drzwi na
     wysokość deski; jeśli sopran zaczyna kłuć / syczeć, zejdź niżej
     (tweetery są fabryczne i pasywne),
   * poszerzenie `small` — scena szersza niż słupki, wokal nadal w środku;
     jeśli wokal „rozjeżdża się” albo słychać fazowe „kręcenie” w głowie,
     wyłącz.
7. **Głośność źródeł:** ten sam utwór z telefonu przez Bluetooth i przez
   Android Auto; cichsze źródło podnieś o kilka dB albo głośniejsze ścisz
   (lepiej ściszać — minus nigdy nie przesteruje).
8. **Na koniec posłuchaj z kanapy** (tył: muzyka, nie sam pogłos) i z fotela
   pasażera z `dta_position: front_all` albo `passenger`.

**Co sprawdzić w aucie (nie dało się na stanowisku):**

* log BCM: `EQ filter-chain started (… 4 ch, rear matrix, JVC DSP)`; brak
  `, JVC DSP` → `audio.dsp_enabled` albo fallback (patrz wyżej),
* `pw-top`: obciążenie łańcucha EQ (kolumna BUSY / W/Q) — powinno być
  pomijalne,
* brak trzasków przy kręceniu głośnością z włączonym Loudness / korekcją
  z głośnością (krok 0,5 dB); jeśli słychać — zgłoś, krok zostanie
  zwiększony,
* `speaker-test -D pipewire -c 2 -t wav` z DTA `driver`: „Front Left”
  i „Front Right” z fotela kierowcy w tej samej odległości od środka,
* odległości z presetu to szacunki — po pomiarze wpisz prawdziwe.

### 14.4 Tryb pracy: JVC (AUX) / TDA

BCM gra przez kartę USB Creative Sound Blaster SB1560 (Omni Surround 5.1).
Dwa układy toru:

* **JVC (AUX)** — teraz: przednie gniazdo karty (stereo) → wejście AUX
  radia JVC KD-X385BT, które samo napędza 4 głośniki (jego fader
  i balans). BCM wysyła stereo; tył, fader i wyrównanie czasowe robi JVC.
* **TDA** — później: radio znika, 4-kanałowy wzmacniacz TDA (np. TDA7388 /
  TDA7850) dostaje przód i tył prosto z karty. BCM robi wszystko: kwadro,
  „Przestrzeń”, fader, DTA, oba filtry (§ 14.1, § 14.3).

| | JVC (AUX) | TDA |
|---|---|---|
| kanały (`channels`) | 2 | 4 |
| głośność karty (`hw_volume`) | 100 % | 100 % |
| filtr przodu (`hpf_front_hz` / `_slope`) | wył. / 12 | 50 Hz / 12 |
| głośność startowa / limit (`startup_volume` / `_max`) | 55 / 70 % | 25 / 45 % |
| fader w BCM | wyłączony (ustaw w JVC) | tak |
| DTA w BCM | wyłączone (JVC gra jeden kanał L/P na przód i tył) | tak |
| filtr tyłu, „Przestrzeń”, poszerzenie | czekają (brak tylnego wyjścia) | tak |
| loudness / korekcja z głośnością | odniesienie −12 dB (`volume_ref_offset_db`) | 0 dB |
| stały zapas na korektor (`eq_headroom_db`, opcja) | 0 dB | 0 dB |
| komunikaty głosowe (`voice_follow_volume`) | stały poziom (ścisza JVC) | za pokrętłem: 6 dB nad muzyką, najciszej −24 dB |
| korektor, bas / środek / sopran, efekty, balans, głośność źródeł, limiter | wspólne | wspólne |

Profil trybu (`audio.output_profiles.<tryb>` w `config/bcm_config.yaml`)
to wartości, które tryb ustawia. **Własne zmiany każdego trybu są
zachowane**: po przełączeniu wartości poprzedniego trybu, które różnią się
od jego profilu, trafiają do `audio.output_mode_store.<tryb>`
w `config/local.yaml` i wracają przy powrocie do tego trybu. Fader i DTA
w trybie JVC są tylko maskowane (zapisane wartości zostają na TDA).
Zmiana profilu w `config/local.yaml` działa od następnego startu BCM
także w aktywnym trybie: wartości, których w tym trybie nie zmieniałeś,
dostają nową wartość profilu (BCM pamięta, co ustawił profil —
`audio.output_mode_applied_profile`), własne zmiany zostają.
Głośność startowa w trybie JVC jest wyższa, bo poziom ma iść z BCM,
a JVC stoi na stałej głośności (kalibracja niżej); `volume_ref_offset_db`
przesuwa loudness i korekcję z głośnością tak, żeby przy ok. 80 % w BCM
działały jak przy ok. 50 % w trybie TDA.

**Przełączanie:** Audio → Głośność → „Tryb pracy wyjścia” → drugi tryb →
„Przełącz” (dźwięk znika na 0,3–3 s — restart grafu; głośność nigdy nie
jest wyższa niż startowa nowego trybu, z 80 % w JVC na TDA spada do
25 %). API: `POST /api/audio/output_mode` z `{"mode": "tda"}` albo
`{"mode": "jvc_aux"}` (zły tryb = 400 `fields: ["mode"]`, brak audio =
503). Na stałe: `audio.output_mode` w `config/local.yaml` (Ustawienia
robią to same). Pierwszy start z tą wersją: dotychczasowe płaskie klucze
(układ TDA) idą do `output_mode_store.tda`, tryb = `jvc_aux` (w logu
`Audio output mode: tda -> jvc_aux (first start with output modes …)`).
Brak klucza `output_mode` = zachowanie sprzed trybów (jak TDA).

#### TDA7850 z dwoma wejściami minijack

* SB1560 **FRONT** → wejście przednich głośników (L+P), **REAR** → wejście
  tylnych (L+P). Nie „jedno wejście = jedna strona auta”: wtedy fader
  i balans działają na złe głośniki.
* Najpierw przełącz tryb na TDA, dopiero potem włącz zasilanie wzmacniacza.
* Opisywanie wyjść: Audio → Scena → tył **Lustro**, DTA **Wył.**
  W „Przestrzeni” lewy sygnał gra też (ciszej, w przeciwfazie) z prawego
  tyłu i łatwo źle podpisać kanały.
* Kontrola: fader P10 = tylko przód, T10 = tylko tył; balans L10 / P10 =
  tylko jedna strona. Fader gra odwrotnie → zamień wtyczki FRONT i REAR.
* Fader i balans obejmują wszystko, co gra przez `bcm_eq_sink`: Android
  Auto, Bluetooth, pliki. **Komunikaty głosowe** idą prosto na kartę, więc
  fader i balans ich nie dotyczą, a poziom BCM liczy z pokrętła.

#### Zapas na korektor (`eq_headroom_db`, opcja — domyślnie wyłączona)

Preamp (§ 14.3) chroni przed przesterem: blisko maksimum gałki podbicie
korektora jest „opłacane” ściszeniem całości. W trybie JVC BCM gra wysoko
(60–100 %), więc np. przy 100 % +6 dB przy 62 Hz daje ok. +3 dB basu
i −2,6 dB reszty (z limiterem). **Różnica bas / środek (ok. 6 dB) jest
taka sama jak bez preampu** — korektor zmienia brzmienie, tylko całość
robi się trochę ciszej.

`eq_headroom_db` (0..12) to stały zapas: preamp zawsze ścisza o tyle dB,
więc podbicia do zapas + 4 dB (`limiter_drive_db`) nie ściszają reszty
przy żadnej głośności, a limiter mniej pracuje na basie. Ale to **nie
zmienia tego, co korektor robi z dźwiękiem**, a całe wyjście jest o tyle
dB cichsze — dokładnie tak, jakby gałka BCM stała o tyle niżej (JVC trzeba
podkręcić, jego szum i ewentualny pisk alternatora są wtedy bliżej
muzyki). Dlatego domyślnie 0 w obu trybach. Jeśli wolisz stały poziom
przy zmianach krzywej: `audio.output_profiles.jvc_aux.eq_headroom_db: 6`
w `config/local.yaml` — na pasku Audio pojawi się wtedy „Preamp (auto):
−6 dB — stały zapas na korektor (tryb JVC)”, a „blisko max: korektor
ścisza resztę” dopiero powyżej zapasu.

**Korektor „nic nie zmienia”** to nie sprawa zapasu, tylko routingu:
muzyka omija `bcm_eq_sink` albo telefon gra do JVC po jego własnym BT —
§ 14.3, „W aucie”, pkt 2 i 6.

#### Gniazda SB1560

* **FRONT (zielone, line out L/P)** → kabel jack 3,5 mm → AUX JVC.
* **REAR (czarne)** i **CENTER/SUB (pomarańczowe)** — w trybie JVC puste;
  później TDA dostaje FRONT + REAR. Sprawdź opisy przy gniazdach — kolory
  bywają inne.
* Jeśli karta ma pokrętło głośności albo przełącznik słuchawki / głośniki:
  pokrętło na maksimum, „głośniki”, potem nie ruszać (BCM trzyma
  `hw_volume`).
* Profil karty zostaje `output:analog-surround-40` także w trybie JVC:
  tylne gniazdo dostaje ciszę z grafu (komunikaty głosowe mogą tam trafić
  przez upmix PipeWire — nic nie jest podłączone, więc bez znaczenia).

#### Menu JVC KD-X385BT

Nazwy jak w instrukcjach KD-X38x; pozycję, której firmware nie ma,
pomiń.

* SOURCE SELECT → AUX: ON,
* EQ: PRESET EQ **FLAT** (USER / EASY EQ wszystko 0),
* LOUDNESS: OFF; BASS BOOST: OFF / poziom 0; VOL LINK EQ: OFF,
* SOUND RESPONSE: OFF; SOUND LIFT: OFF; SPACE ENHANCE: OFF,
* K2 TECHNOLOGY: OFF,
* CROSSOVER → HPF FRONT / REAR: THROUGH (OFF) — filtr przodu jest w BCM
  (domyślnie też wył.; **nigdy oba naraz**),
* SUB.W: OFF (SPK/PRE OUT: REAR/REAR — tylne głośniki nie dostają
  sygnału subwoofera),
* DTA / CAR SETTINGS: OFF,
* FADER 0, BALANCE 0 — fader ustawiaj tutaj, nie w BCM,
* VOL ADJUST (przy wybranym AUX): patrz kalibracja,
* telefon **nie** łączy się z JVC przez Bluetooth (przejmowałby rozmowy
  albo zmieniał źródło) — tylko z BCM.

#### Kalibracja (raz)

1. BCM w trybie JVC, preset „Płasko”, efekty wyłączone, głośność BCM
   80 %. Głośny, dobrze zmasterowany utwór. (Z włączonym zapasem na
   korektor, np. 6 dB, JVC stoi o tyle wyżej — to normalne.)
2. Głośność JVC na normalne słuchanie — zwykle podobnie jak przy BT prosto
   do JVC (ok. 15–22). Trzeba więcej niż ok. 30 → podnieś AUX VOL ADJUST
   (do maksimum), potem sprawdź `hw_volume: 100` i pokrętło karty.
3. BCM na 100 %: wyraźnie głośniej i czysto. Przesterowanie już przy
   niskiej głośności JVC = przeciążone wejście AUX → w `config/local.yaml`
   `audio.output_profiles.jvc_aux.hw_volume: 85` (ok. −4 dB), restart BCM
   i powtórz (w logu `profile audio.output_profiles.jvc_aux changed —
   applied {'hw_volume': 85}`).
4. Od teraz głośność JVC stoi; poziom tylko z BCM (pokrętło, kierownica,
   telefon), zwykle 60–90 %.

**Pisk alternatora** rosnący z obrotami i słyszalny przy pauzie = pętla
masy między masą komputera / karty USB a masą JVC przez ekran kabla AUX.
Lekarstwo: transformatorowy izolator pętli masy na kablu AUX (porządny —
tanie przy pełnym poziomie linii nasycają się i obcinają głęboki bas)
i wspólny punkt masy przetwornicy DC-DC / M910q i radia. Sama kalibracja
(BCM wysoko, JVC nisko) obniża pisk o tyle samo dB.

#### Limiter szczytów

LADSPA „Fast Lookahead limiter” (`fast_lookahead_limiter_1913.so`, etykieta
`fastLookaheadLimiter`) z pakietu **swh-plugins** — ostatni stopień grafu
(`lim_f`, w TDA też `lim_r`): sufit −1 dBFS, czas powrotu 0,2 s. Dzięki
niemu preamp (§ 14.3) ścisza o 4 dB mniej (`audio.limiter_drive_db`,
0..6): do 4 dB podbicia przechodzi w pełni, a szczyty łapie limiter, więc
bas / Loudness słychać jako zmianę brzmienia, a nie „wszystko ciszej”.
Przy gęstym materiale na 100 % możliwe lekkie „pompowanie” — wtedy
`limiter_drive_db: 2` albo `0` (limiter tylko jako zabezpieczenie).

* Instalacja: `sudo apt-get install swh-plugins` (robią to `setup-x86.sh`
  i `apply-fixes.sh`; bez internetu tylko ostrzeżenie), potem restart BCM.
* Audio → Głośność → „Limiter”: Auto / Wył. (`audio.limiter`, przez
  `POST /api/audio/dsp`). W pasku po lewej (na ekranie 7" — pod
  przełącznikiem „Limiter” na karcie Głośność): „Limiter: aktywny, sufit
  −1 dBFS”, „brak wtyczki (swh-plugins)”, „wyłączony”, „nie wstał — gra
  bez niego” albo „brak (efekty wyłączone)”.
* BCM szuka wtyczki przy każdym starcie grafu (`LADSPA_PATH`,
  `/usr/lib/ladspa`, `/usr/lib/x86_64-linux-gnu/ladspa` …) i sprawdza
  loader LADSPA PipeWire (`spa-0.2/filter-graph/libspa-filter-graph-plugin-ladspa.so`).
  Brak = graf bez limitera; graf z limiterem, który dwa razy nie wstanie
  = bez limitera (efekty i układ zostają).

#### Sprawdzenie (tylko odczyt)

```bash
wpctl status                                   # sink „BCM 10-band EQ” i SB1560
grep -E 'audio.position|lim_f|fastLookahead' /tmp/bcm_eq_filter.conf
journalctl -b | grep 'EQ filter-chain started'
#   JVC: "… 2 ch, JVC DSP, limiter)"   TDA: "… 4 ch, rear matrix, JVC DSP, limiter)"
curl -s http://127.0.0.1:5002/api/audio/eq | python3 -m json.tool | grep -A6 output_mode
curl -s http://127.0.0.1:5002/api/audio/dsp | python3 -m json.tool | grep -A8 '"limiter"'
ls -l /usr/lib/ladspa/fast_lookahead_limiter_1913.so \
      /usr/lib/x86_64-linux-gnu/spa-0.2/filter-graph/libspa-filter-graph-plugin-ladspa.so
dpkg -L swh-plugins | grep lookahead
pw-top                                         # BUSY łańcucha EQ
```

**Do sprawdzenia w aucie:** poziomy z kalibracji (55 % startu, cel ok.
80 %, czy SB1560 nie przesterowuje AUX), czy muzyka z Bluetooth gra dalej
po przełączeniu trybu, brzmienie limitera na 100 % (pompowanie),
głośność komunikatów głosowych (idą obok BCM i limitera) i nazwy pozycji
menu JVC.

---

## 15. Konfiguracja modułów

Jedno źródło prawdy: `src/core/modules_catalog.py`. Każdy moduł włącza się
na dwa sposoby:

- **UI:** Settings → Moduły (endpoint `/api/modules`)
- **YAML:** `modules.<nazwa>` w `config/local.yaml` (nakładka na bazę
  `config/bcm_config.yaml` — konfigurację docelową auta od 23.11; bazy
  z gita nie edytuj, `git pull` by ją nadpisał)

**Zmiany wymagają restartu BCM.** Pełna tabela 28 przełączników jest
w [`URUCHOMIENIE.md`](URUCHOMIENIE.md) §5.

Honorowane są też starsze klucze (`bluetooth.enabled`, `wifi.enabled`,
`fuel_sender.enabled`, blok `modules_v85.*`), ale `modules.<nazwa>` ma
zawsze pierwszeństwo.

### Moduły wymagające dodatkowej konfiguracji

| Moduł | Co trzeba |
|-------|-----------|
| `obd` | `use_real_hardware: true` + reguła udev (§12) |
| `esp32_display` | płytka ESP32-S3 na USB + reguła udev (§20) |
| `wifi_hotspot` | osobny dongiel USB WiFi (§13.1) |
| `weather` | klucz API OpenWeatherMap |
| `route_planner` | klucze OpenRouteService / TomTom |
| `network` | na x86 **tylko raportuje** stan łącza — połączenie robi NetworkManager, a przygotowuje je `config/scripts/bcm-lte-setup.sh` |
| `battery` | sensor hub z `SENSOR_HUB_FEATURES=BATT_ADC` albo `BATT_INA226` (dzielnik na A6 / INA226) — §19.3 |

---

## 16. Odbiór techniczny

Checklista końcowa. Wszystko musi przejść przed uznaniem wdrożenia
za zakończone.

### 16.1 Software

```
[ ] curl http://localhost:5002 zwraca HTML
[ ] Wyświetlacz główny (DP-1) pokazuje dashboard BCM
[ ] Wyświetlacz mały (DP-2) pokazuje ekran statystyk
[ ] Ekrany są niezależne, nie rozciągnięte jako jeden pulpit
[ ] Dotyk działa i tylko na ekranie głównym
[ ] Splash odtwarza się na obu ekranach przy zimnym starcie
[ ] Splash znika w momencie pojawienia się dashboardu
[ ] Podczas bootu nie ma ANI JEDNEJ linii komunikatów kernela
[ ] Przycisk zasilania → S3; ponowne wciśnięcie → wybudzenie w ~3 s
[ ] Audio wychodzi przez DAC USB na głośniki (aplay -l pokazuje DAC USB)
[ ] Telefon widzi sieć ALFA_AA i dostaje adres IP
[ ] Android Auto łączy się (jeśli openauto skompilowany)
```

### 16.2 Peryferia

```
[ ] Wszystkie trzy Arduino widoczne jako osobne /dev/tty*
[ ] picocom na sensor hubie pokazuje DOOR / IGN / TEMP
[ ] SWC z kierownicy steruje głośnością i utworami
[ ] Enkoder i przyciski panelu działają
[ ] Kamera cofania włącza się na wstecznym biegu
[ ] Kierunkowskazy przełączają kamery boczne
[ ] Czujniki parkowania mierzą i buzzer reaguje
[ ] K-Line czyta obroty i temperatury z ECU (jeśli use_real_hardware)
```

### 16.3 Zasilanie i integracja z autem

```
[ ] Rozruch silnika przy działającym BCM — komputer NIE resetuje się
[ ] Wyłączenie zapłonu → impuls z Arduino, M910q schodzi do S3 (200–460 mA)
[ ] Domena A dalej działa — pilot 433 MHz i BLE bagażnika odpowiadają
[ ] Prąd spoczynkowy logiki ~60 mA
[ ] Prąd na wyjściu ładowarki ≤ 8 A, do szyny banku ~4,5 A (silnik pracuje)
[ ] Napięcie banku nie przekracza 14,40 V (wg kompensacji temperaturowej)
[ ] Po 48 h postoju auto normalnie odpala
[ ] BCM wstaje automatycznie po włączeniu zapłonu
[ ] Wzmacniacz: KA zwiera przy działającym BCM, puszcza w S3 (także po
    długim PLAY na panelu); port USB modułu KA ma 0 V w S3
[ ] Para 10 mm²: F7 MIDI 40 A przy banku; spadek bank → blok wejściowy
    pod deską przy pracy PC ≈ 0,1 V (zmierz oba końce naraz)
[ ] Punkt gwiazdy pod deską nie ma połączenia z karoserią z przodu
[ ] Głośniki przez ISO B: każdy kanał gra na właściwym głośniku,
    polaryzacja sprawdzona baterią 1,5 V; wzmacniacz nie wisi na ISO A4
[ ] Zapłon z ISO A7 → PC817 → Nano #2: IGN:1 / IGN:0 w picocom
[ ] Brak przydźwięku zależnego od obrotów przy włączonym silniku
```

Pełna procedura pomiarowa dla zasilania:
[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §11.

---

## 17. Diagnostyka

### Logi

```bash
tail -f /opt/bcm/logs/bcm.log              # log aplikacji (system.log_file w YAML)
journalctl -u bcm-headunit -n 50           # usługa BCM
journalctl -u bcm-ignition-watcher -n 50   # watcher zapłonu
journalctl -b -u bcm-resume                # wyjście z S3
```

### Najczęstsze problemy

| Objaw | Przyczyna | Co zrobić |
|-------|-----------|-----------|
| BCM nie wstaje po boocie | `bcm-headunit` nie jest i **nie ma być** enable'owany | sprawdź `bcm-ignition-watcher` — to on startuje BCM |
| `Address already in use` na 5002 | działa druga instancja | `ss -tlnp \| grep 5002`, potem `pkill -f main.py` lub `systemctl stop bcm-headunit` |
| Splash nie startuje | zła nazwa złącza DRM albo X trzyma framebuffer | `systemctl edit bcm-splash-small.service` → `BCM_SPLASH_DRM_SMALL=`; przy teście ręcznym najpierw ubij X |
| Widoczny tylko jeden ekran | przejściówka DP-HDMI albo kabel | sprawdź `/sys/class/drm/card*-*/status` — muszą być dwa `connected` |
| Ekrany połączone w jeden pulpit | brak `xrandr --pos` | popraw `~/.xinitrc` |
| Dotyk chodzi po obu ekranach | brak `map-to-output` | `xinput map-to-output "<nazwa>" DP-1` |
| Brak `gpiod` przy starcie | **normalne na x86** | zignoruj — I/O idzie przez Arduino |
| Błędy BlueZ na maszynie deweloperskiej | brak sprzętu BT | `modules.bluetooth: false` + `modules.phonebook: false` |
| WiFi „hardware init failed" | brak `firmware-mediatek` | `sudo apt install firmware-mediatek` i restart |
| Nie wchodzi w S3 | modem LTE HiLink blokuje suspend | `bcm-power-toggle.sh` odpina go — sprawdź, czy skrypt jest w `/usr/local/bin` i wykonywalny |
| `mem_sleep` bez `deep` | Modern Standby w BIOS | włącz S3 w BIOS, ewentualnie `mem_sleep_default=deep` |
| Zepsuty venv (`pip: command not found`) | — | `rm -rf .venv && python3 -m venv .venv` + reinstalacja requirements |
| Nowe klasy Tailwind bez stylów | CSS jest prekompilowany | `./config/scripts/build-frontend.sh` |

### Frontend — prekompilowany Tailwind

Frontend **nie** używa runtime'owego `tailwind.js`. Statyczny, zminifikowany
arkusz `src/dashboard/web/assets/vendor/tailwind.css` (~37 KB) jest generowany
z góry i commitowany. Po dodaniu nowych klas w `index.html` albo w `js/**`
trzeba przebudować:

```bash
./config/scripts/build-frontend.sh    # wymaga node/npm
```

---

## 18. Reset i ponowna instalacja

Przy nawarstwionych konfiguracjach z wielu prób najprościej wyczyścić
wszystko i zainstalować od nowa:

```bash
cd /opt/bcm && git pull
sudo bash config/scripts/setup-x86.sh      # czyści i instaluje
```

Samo czyszczenie, bez instalacji:

```bash
sudo bash config/scripts/cleanup-x86.sh
```

Usuwane są: wszystkie usługi BCM, `~/.xinitrc`, `~/.bash_profile`, override
autologinu, konfiguracje hostapd / dnsmasq / NetworkManager, override acpid
dla przycisku zasilania, polityka Chromium, konfiguracja X11 wrapper oraz
venv.

Jest jeszcze `config/scripts/apply-fixes.sh` — nakłada poprawki na istniejącą
instalację bez pełnego resetu.

---

## 19. Znane rozbieżności

Rzeczy wykryte przy porządkowaniu dokumentacji. Żadna nie blokuje wdrożenia,
ale wszystkie potrafią kosztować godzinę szukania.

### 19.1 Nazwy złączy — sprawdź na maszynie, nie w specyfikacji

Wcześniejsze wydanie tej dokumentacji twierdziło, że skrypty błędnie używają
nazw `HDMI-*`, bo M910q ma dwa wyjścia DisplayPort. **To było ustalenie
z tabeli specyfikacji, nie z maszyny — i jest sprzeczne z tym, co widać
w kodzie.**

`config/scripts/bcm-splash-play.sh` oraz `config/systemd/bcm-splash-main.service`
zawierają notatki z realnej diagnostyki na tej sztuce M910q: złącza
enumerują się jako **`HDMI-A-1` / `HDMI-A-2`**, a główny panel wyszedł na
**złączu 2** (stara konfiguracja przypięta na sztywno do `HDMI-A-1` powodowała
znikanie splasha, bo tam nic nie było podłączone).

Wnioski:

- **nie zakładaj nazw** — odczytaj je z maszyny:
  `for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done`
- `setup-x86.sh` ma teraz `MAIN_OUTPUT="HDMI-2"` / `SMALL_OUTPUT="HDMI-1"`,
  zgodnie z powyższym; jeżeli na Twojej sztuce jest odwrotnie, zamień je
  miejscami (główny panel ciemny, a drugi pokazuje dashboard = zamienione),
- splash **nie wymaga** już żadnej konfiguracji złącza — wykrywa wszystkie
  podłączone automatycznie,
- jeżeli Twój egzemplarz faktycznie ma wyjścia DisplayPort, potrzebne będą
  pasywne przejściówki DP → HDMI; nazwy złączy i tak odczytaj z systemu.

### 19.2 Limit prądu ładowania jest za wysoki dla CSB HR1221W

`X86_PLATFORM_SETUP.md` § 2.2 i `x86-production/10-power-suspend.html` podają
14,4 V absorpcji / 13,8 V float i limit prądu **15–20 A**.

**Napięcia są prawidłowe** — HR1221W to AGM, a karta katalogowa CSB dopuszcza
14,4–15,0 V cyklicznie i 13,5–13,8 V buforowo. **Limit prądu nie jest**:
katalog podaje 2,1 A na pakiet. Przy dzisiejszym banku **siedmiu** pakietów
sufit wynosi 14,7 A, więc dolna wartość z tamtych notatek mieści się w karcie
— ale obowiązuje **2 × XY-SK120 po CC 5,0 A** (netto do banku ≈ 5 A),
a ogranicza to tor ładowania (płytka XH-M603 realnie ok. 8 A, stąd jeden
moduł na ładowarkę), nie akumulator. Brakuje też kompensacji temperaturowej
(−18 mV/°C float, −30 mV/°C cykl) — przy XY-SK120 CV przestawiasz sezonowo.

Obowiązujące nastawy: [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §4.4–§4.5 i §5.

Tam też jest wyjaśnione, dlaczego proponowany w starszych notatkach moduł
**buck** XL4016 nie może pełnić roli ładowarki (nie podniesie napięcia do
absorpcji) — §5.1.

### 19.3 Moduł `battery` — monitor banku buforowego (przygotowany, domyślnie wyłączony)

Dawniej `src/power/battery.py` miał progi **ogniwa Li-ion 18650** (4,2 / 3,7
/ 3,3 / 3,0 V) i czekał na `arduino.battery_voltage`, którego żaden sketch
nie wysyłał. Dziś:

- `arduino/sensor_hub` ma pomiar banku w dwóch wariantach, domyślnie
  wyłączonych: `FEATURE_BATT_ADC` (dzielnik 100k/27k na A6, samo napięcie)
  i `FEATURE_BATT_INA226` (I2C + bocznik, napięcie i prąd). Wysyła
  `BATT:<mV>[,<mA>]` co 2 s; `arduino_serial.py` publikuje
  `arduino.battery_voltage` [V] i `arduino.battery_current` [A];
- `battery.py` ma progi AGM 12 V (12,85 / 12,40 / 11,80 / 11,20 V,
  blok `battery:` w configu) i publikuje `battery.state`. Niczego nie
  wyłącza — to robi sprzętowe LVD.

Włączenie: wgranie sensor huba z flagą (bez edycji sketcha), port
w `arduino.sensor_hub_port`, `modules.battery: true`:

```bash
make -C arduino sensor_hub-upload PORT=/dev/ttyUSB1 SENSOR_HUB_FEATURES=BATT_ADC
```

Szczegóły, w tym kalibracja (`BATT_ADC_CAL` względem multimetru, znak
prądu INA226): [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §13.4.

### 19.4 Czas postoju „17 dni"

Liczba w `X86_PLATFORM_SETUP.md` § 2.3 pochodzi z pełnego rozładowania banku,
mimo adnotacji o ograniczeniu do 50 % DoD. Poprawione wartości:
[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §9.2.

### 19.5 Tor audio: płytka TDA7850 z banku zamiast gotowego wzmacniacza

Historia: pierwotnie wzmacniacz DIY na TDA7388 + TDA2050, potem **gotowy
4-kanałowy wzmacniacz samochodowy** zasilany wprost z akumulatora
rozruchowego, z REM i osobną masą lokalną. Obecny projekt to znów płytka
na układzie TDA — **TDA7850** (zapas TDA7388) — ale **zasilana z banku
buforowego** parą 10 mm² do skrzynki pod deską, przez F14 (ATO 20 A)
i przekaźnik KA, włączana razem z BCM, z masą w punkcie gwiazdy pod deską
i z głośnikami przez fabryczne złącze ISO B (§14,
[`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §2.6). Wcześniejsze wydanie
stawiało wzmacniacz w bagażniku (F14 MIDI 30 A przy banku, RCA ~4–5 m,
osobne przewody do drzwi) — to też jest nieaktualne.
Wariant z akumulatora rozruchowego i REM jest **nieaktualny**.

Dokumenty HTML (`x86-production/01-bom.html`, `02-assembly.html`,
`10-power-suspend.html`, `index.html`, `bcm_v85_docs.html`) i schemat
[`../schematics/audio_system.svg`](../schematics/audio_system.svg) mogą
jeszcze opisywać gotowy wzmacniacz z akumulatora rozruchowego. Przy
rozbieżności **obowiązuje opis z §14**.

Po stronie software'u nic się nie zmienia — PipeWire widzi wyłącznie DAC USB,
a co jest za gniazdem RCA, jest dla niego niewidoczne.

### 19.6 Limit poboru CPU — już nie wymagany

Poprzednie wydanie zasilało M910q z posiadanego modułu XL6019 (realnie
ok. 45 W) i wymagało usługi `bcm-power-cap` (pakiet CPU 28 W). Obowiązuje
przetwornica 12 → 20 V 1200 W / 20 A, przy której M910q może brać pełne 65 W —
`bcm-power-cap` zostaje jako opcja, instrukcja w
[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §3.5a.

### 19.7 Nazewnictwo jednostki `bcm-headunit.service`

Plik `config/systemd/bcm-headunit.service` był **wariantem Orange Pi PC**,
mimo neutralnej nazwy. Został zarchiwizowany jako
`Archive/orange-pi-pc/bcm-headunit-opi-pc.service`. Na M910q instaluje się
`bcm-headunit-x86.service` **pod nazwą** `bcm-headunit.service` (§7.1).

---

## 20. Wyświetlacz pomocniczy 1,8" na ESP32

Panel **ST7735 128 × 160 px, pionowo**, w miejscu fabrycznego wyświetlacza:
ekran 1 to metadane muzyki z kontrolkami, ekran 2 — ostrzeżenie o otwartym
nadwoziu. Sterownikiem jest **ESP32-S3** wpięty w USB, ale kontrolki i czujniki
otwarcia idą **wprost z auta na GPIO**, więc ekran 2 działa niezależnie od
komputera.

Projekt ekranów, protokół i budżet poboru:
[`WYSWIETLACZ_ESP32_1V8.md`](WYSWIETLACZ_ESP32_1V8.md). Okablowanie
zacisk po zacisku: [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §11
+ [`../schematics/esp32_display_wiring.svg`](../schematics/esp32_display_wiring.svg).

**Moduł jest opcjonalny** — domyślnie wyłączony (`modules.esp32_display: false`).
Brak płytki na USB niczego nie psuje: most loguje to raz i czeka.

### 20.1 Firmware

Rdzeń Espressifa dla `arduino-cli` instaluje się osobno (~1 GB) — komplet
poleceń jest w nagłówku [`../arduino/Makefile`](../arduino/Makefile).

```bash
make -C arduino esp32_display-test                        # testy hosta, bez płytki
make -C arduino esp32_display                             # kompilacja
make -C arduino esp32_display-upload PORT=/dev/ttyACM_display
```

> **W Arduino IDE zaznacz „USB CDC On Boot: Enabled”.** Bez tego `Serial`
> nie jest natywnym USB i protokół nie ma czym jechać. `Makefile` podaje
> komplet ustawień panelu (`TFT_ESPI_FLAGS`) flagami kompilatora, żeby
> konfiguracja `TFT_eSPI` została w repo, a nie w katalogu biblioteki.

Testy hosta (`arduino/esp32_display/test/test_host.cpp`) sprawdzają parser
protokołu, debounce wejść, wybór ekranu, font i składanie napisów — czystym
`g++`, bez płytki.
Warto je puścić przed każdym wgraniem.

### 20.2 Port USB i reguła udev

Wpięcie: **natywne** gniazdo USB-C ESP32-S3 → hub USB → M910q
([`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) §5.3). Drugie gniazdo na
płytkach deweloperskich idzie do mostka UART i **nie** nadaje się do tego
zastosowania.

Reguła udev jest konieczna z tego samego powodu co przy K-Line (§12):
numeracja `/dev/ttyACM*` przeskakuje między restartami, a na tych węzłach
siedzi już Pro Micro (§11 — oba Nano są na `/dev/ttyUSB*`).

```bash
cd /opt/bcm
sudo cp config/udev/99-bcm-esp32-display.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
ls -l /dev/ttyACM_display      # oczekiwane: dowiązanie -> ttyACMn
```

Gdy dowiązanie nie powstaje:

```bash
lsusb | grep -i espressif                 # oczekiwane: ID 303a:1001
udevadm info -a -n /dev/ttyACM0 | grep -m3 'idVendor\|idProduct\|{serial}'
groups | grep dialout                     # bez tego port jest tylko do odczytu roota
```

> **Dwa ESP32 w aucie = ten sam VID:PID.** `303a:1001` mają wszystkie płytki
> z tej rodziny. Wtedy dopisz do reguły `ATTRS{serial}=="..."` — numer seryjny
> odczytasz poleceniem wyżej. Plik reguły ma to opisane w komentarzu.

### 20.3 Włączenie modułu

```yaml
# config/local.yaml (blok esp32_display jest już w config/bcm_config.yaml)
modules:
  esp32_display: true
esp32_display:
  port: /dev/ttyACM_display   # ścieżce z udev most ufa bez pytania
  baudrate: 115200
  scan: true                  # brak ścieżki -> skan ttyACM0..3 z PING/PONG
  ping_interval: 2.0          # ESP32 uznaje BCM za offline po 5 s ciszy
  time_unit: ms               # jednostka bt.media_position na magistrali
```

Most po stronie BCM to [`../src/dashboard/esp32_link.py`](../src/dashboard/esp32_link.py),
startowany generycznie z rejestru `src/core/modules_catalog.py`.
**Zmiana wymaga restartu BCM** (§15).

### 20.4 Weryfikacja — czy linie lecą

Najpierw „na sucho”, z zatrzymanym BCM (dwa procesy nie mogą trzymać jednego
portu):

```bash
sudo systemctl stop bcm-headunit
stty -F /dev/ttyACM_display 115200 raw -echo
cat /dev/ttyACM_display &                      # po resecie płytki: READY
printf 'PING\n' > /dev/ttyACM_display          # oczekiwane: PONG
printf 'SRC:BT\nTITLE:Nightcall\nARTIST:Kavinsky\nPLAY:1\nDUR:258\nPOS:87\n' \
    > /dev/ttyACM_display                      # na ekranie: tytuł, wykonawca, pasek
kill %1
```

Potem z uruchomionym BCM:

```bash
sudo systemctl start bcm-headunit
journalctl -u bcm-headunit -f | grep -i esp32
# oczekiwane:  ESP32 display: most uruchomiony (port docelowy /dev/ttyACM_display)
#              ESP32 display podłączony: /dev/ttyACM_display
```

| Objaw | Przyczyna |
|-------|-----------|
| Brak `/dev/ttyACM_display` | reguła nie wgrana albo kabel w gnieździe mostka UART, a nie w natywnym USB |
| `ESP32 display: brak portu (...) — tryb bezczynny` | portu nie ma; most czeka i próbuje dalej, to nie jest błąd |
| `... nie jest wyświetlaczem (3 próby) — przestaję go zaczepiać` | skan trafił na Pro Micro (`/dev/ttyACM0`) i nie dostał `PONG`; wgraj regułę udev, żeby skan w ogóle nie ruszał — czytanie z tego portu podkrada bajty `arduino_serial.py` |
| `ESP32 display: utrata portu ...` | kabel wypięty albo płytka zresetowana w trakcie pracy; most zamyka port, szuka od nowa i po znalezieniu wysyła pełny stan — nic nie trzeba robić |
| Metadane gasną do `---`, kontrolki działają | BCM milczy > 5 s — moduł wyłączony, BCM zatrzymany albo kabel wypięty |
| Kontrolki i ekran 2 działają przy wyłączonym komputerze | tak ma być — te sygnały idą wprost na GPIO |
| Płytka resetuje się przy otwieraniu portu | ktoś otworzył port przy **1200 bps**; rdzeń S3 traktuje to jako wejście w bootloader |

Wgranego firmware nie trzeba ruszać przy aktualizacjach BCM — protokół jest
jednokierunkowy i wstecznie zgodny: **nieznany klucz ESP32 ignoruje bez błędu**.

---

## Powiązane dokumenty

| Dokument | Zakres |
|----------|--------|
| [`WDROZENIE_TESTOWE.md`](WDROZENIE_TESTOWE.md) | wariant minimalny do bieżącej weryfikacji + lista zakupowa na już |
| [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) | zasilanie buforowane: schematy, dobór, lista zakupowa, procedura rozruchu |
| [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) | schematy połączeniowe: tabele „skąd → dokąd”, przekroje, bezpieczniki, masy |
| [`URUCHOMIENIE.md`](URUCHOMIENIE.md) | symulacja na laptopie, przełączniki modułów, Arduino w skrócie |
| [`X86_PLATFORM_SETUP.md`](X86_PLATFORM_SETUP.md) | referencja krok-po-kroku (EN) — pamiętaj o §19 |
| [`x86-production/index.html`](x86-production/index.html) | 12 rozdziałów z ilustracjami |
| [`QA_ODBIOR.md`](QA_ODBIOR.md) | ankieta odbiorowa v8.5.3 — SWC, dźwięk, Android Auto, zestaw modułów |
| [`ARDUINO_OD_ZERA.md`](ARDUINO_OD_ZERA.md) | pierwsze wgranie firmware — dla zupełnie początkujących |
| [`ARDUINO_SETUP_GUIDE.md`](ARDUINO_SETUP_GUIDE.md) | okablowanie trzech płytek Arduino |
| [`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) | podsłuch K-Line, poznawanie PID-ów ECU |
| [`../schematics/README.md`](../schematics/README.md) | indeks schematów elektrycznych |
| [`PODSUMOWANIE_KONSOLIDACJI.md`](PODSUMOWANIE_KONSOLIDACJI.md) | raport z konsolidacji: co przeniesiono, jakie rozbieżności wykryto |
| [`../AUDYT_I_PLAN.md`](../AUDYT_I_PLAN.md) | audyt repozytorium i roadmapa |
| [`../Archive/README.md`](../Archive/README.md) | platformy zarchiwizowane |
