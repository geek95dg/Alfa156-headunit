/*
 * BCM v8.7 — Pro Micro: dwie drabinki guzików + manetka + jasność ekranu
 *            (przyciski OSD) + czujnik światła I2C + podgląd wskaźników → USB
 *
 * Hardware: Arduino Pro Micro (ATmega32U4, 5 V / 16 MHz), USB do M910q:
 *   klawiatura HID (przyciski) + port szeregowy CDC 115200 (linie LUX:,
 *   GAUGE:, OSD:, polecenia). Kompilacja jako „Arduino Micro”
 *   (arduino:avr:micro) z biblioteką HID-Project 2.8.4 — instrukcja wgrania
 *   z Arduino IDE 2.x na Windows: docs/ARDUINO_SETUP_GUIDE.md §5A.
 *
 * ===========================================================================
 * PINY — konfiguracja TEGO auta (domyślne FEATURE_* niżej)
 * ===========================================================================
 *   A0        ← drabinka nr 1: adapter SWC kierownicy (biały KEY)
 *               + pull-up 1 kΩ do 5 V                         FEATURE_SWC
 *   A6 (pad „4”) ← drabinka nr 2: panel z pokrętłem (biały KEY1)
 *               + pull-up 1 kΩ do 5 V                         FEATURE_PANEL
 *   A2        ← przycisk manetki przez PC817 (kolektor → A2, emiter → GND,
 *               INPUT_PULLUP)                                 FEATURE_STALK
 *   D5        ← bieg wsteczny przez PC817 (kolektor → D5, emiter → GND,
 *               INPUT_PULLUP)                                 FEATURE_REVERSE
 *   D14       → PC817 (przez 1 kΩ) równolegle do switcha OSD Left/Up
 *   D15       → PC817 (przez 1 kΩ) równolegle do switcha OSD Right/Down
 *               (domyślnie D15 = jaśniej; odwrotnie → OSD_SWAP_KEYS) FEATURE_OSD
 *   D16       → PC817 do switcha Power płytki ekranu (opcja,
 *               domyślnie WYŁĄCZONA)                           FEATURE_OSD_POWER
 *   D2 / D3   ↔ I2C SDA / SCL: czujnik światła BH1750 (GY-302, 0x23/0x5C)
 *               albo VEML7700 (0x10) — wykrywany sam         FEATURE_LUX
 *   A3        ← paliwo: przewód wskaźnika przez 100k/33k + Zener 5V1 + 100 nF
 *   A10 (pad „10”) ← temperatura płynu: jw.
 *   A9  (pad „9”)  ← zasilanie wskaźników (odniesienie): jw.  FEATURE_GAUGES
 *   A1        ← fotorezystor LDR (zapas dla BH1750, opcja)  FEATURE_LIGHT
 *
 *   Na Pro Micro A6..A10 to piny cyfrowe: A6 = D4, A7 = D6, A8 = D8,
 *   A9 = D9, A10 = D10 — ten sam fizyczny pin, nie dwa. A4 i A5 NIE są
 *   wyprowadzone na klasycznym Pro Micro. D2/D3 to sprzętowe I2C (SDA/SCL)
 *   — dlatego enkoder (D2/D3) i czujnik światła wykluczają się.
 *   D14/D15/D16 to piny SPI/ICSP (MISO/SCK/MOSI) — SPI nie jest używane,
 *   a bootloader ich nie rusza (po resecie są wejściami Hi-Z → dioda PC817
 *   zgaszona, przycisk OSD „puszczony”).
 *
 *   Starsze, opcjonalne grupy (domyślnie wyłączone — kolidują z powyższym):
 *   D2/D3/D1 enkoder (FEATURE_ENCODER), D5–D9 przyciski (FEATURE_BUTTONS),
 *   D10/D14/D15/D16/A3 panel muzyczny (FEATURE_MUSIC). Kolizje pilnuje #error.
 *
 * ===========================================================================
 * PORT SZEREGOWY (115200, linie zakończone \n) — co wysyła płytka
 * ===========================================================================
 *   LUX:<lx>              co 2 s i przy dużej zmianie (≥ 25 %, ≥ 2 lx),
 *                         nie częściej niż co 0,5 s; float, 1 miejsce po
 *                         przecinku, 0..200000
 *   LUXSENS:<typ>@0x<adr> wykryty czujnik (BH1750 / VEML7700); LUXSENS:NONE
 *                         — brak albo utracony; wypisywane przy starcie i przy
 *                         ZMIANIE (wykrywanie ponawiane po cichu co 10 s)
 *   GAUGE:F=<adc>,T=<adc>,V=<adc>   co 2 s: paliwo, temperatura, zasilanie
 *                         wskaźników — surowe ADC 0..1023 (mediana);
 *                         host liczy stosunek F/V i T/V (niezależny od
 *                         napięcia instalacji i od 5 V z USB)
 *   REV:1 / REV:0         bieg wsteczny włączony / wyłączony — przy zmianie
 *                         i co 2 s (FEATURE_REVERSE, reverse_logic.h)
 *   LIGHT:<0-1023>        LDR co 2 s (FEATURE_LIGHT)
 *   OSD:ACK UP|DN|TEST|PWR <n>   polecenie przyjęte
 *   OSD:ACK HUP|HDN <ms>  przytrzymanie przyjęte (OSD HOLD)
 *   OSD:BUSY <zostało>    kolejka pracuje (odpowiedź na OSD? i ODMOWA
 *                         nowego OSD UP/DN/TEST/PWR/T w trakcie)
 *   OSD:IDLE 0            kolejka pusta (po ostatniej przerwie, OSD?, STOP)
 *   OSD:STOP <porzucone>  OSD STOP — wyjścia puszczone od razu
 *   OSD:ERR <powód>       RANGE / OFF (funkcja niewkompilowana)
 *   ERR:CMD / ERR:ARG / ERR:LONG / ERR:CHAR / ERR:RATE / ERR:OFF
 *                         odrzucone polecenie (nieznane / zły argument /
 *                         linia > 24 znaki / znak spoza ASCII / > 10 poleceń
 *                         na sekundę / funkcja wyłączona w FEATURE_*)
 *   SWC: …, PANEL: …, STALK: …   diagnostyka wciśnięć (host tylko loguje)
 *   CAL:START <SWC|PANEL> / CAL:END OK|ABORT   okno kalibracji CAL / CAL2:
 *                         w nim płytka NIE odpowiada na polecenia i nie
 *                         wysyła LUX:/GAUGE: (host: „płytka zajęta”, OSD
 *                         z limitem czasu)
 *
 *   Telemetria (LUX:, GAUGE:, LIGHT:, LUXSENS:, OSD:IDLE, ADC:) jest
 *   „best-effort”: linia jest składana w buforze i wysyłana jednym
 *   Serial.write TYLKO, gdy bufor USB ją od razu przyjmie
 *   (Serial.availableForWrite). Host, który przestał czytać port, nie
 *   zablokuje pętli (USB_Send czeka do 250 ms na KAŻDY print) — linia po
 *   prostu przepada, następna przyjdzie w kolejnym cyklu. OSD:IDLE czeka
 *   w kolejce, aż się zmieści.
 *
 *   NIE ma linii FUEL: — ta należy do Nano #2 (sensor_hub, czujnik w baku
 *   zasilany bezpośrednio, inna skala); BCM liczy ją modułem fuel_sender.
 *   Podgląd wskaźnika ma inny dzielnik i inny sens, więc osobna linia GAUGE:.
 *
 * ===========================================================================
 * POLECENIA (Serial Monitor albo host; wielkość liter dowolna)
 * ===========================================================================
 *   HELP / ?        lista poleceń
 *   VER?            wersja i włączone funkcje
 *   VAL / VAL2      progi ADC drabinki nr 1 (A0) / nr 2 (A6)
 *   ADC / ADC2      5 s podglądu surowego ADC A0 / A6 (co 200 ms,
 *                   nie blokuje reszty)
 *   CAL / CAL2      kalibracja drabinki nr 1 / nr 2 (naciskasz przyciski po
 *                   kolei; zapis w EEPROM; 30 s bez przycisku = przerwane
 *                   bez zmian). BLOKUJE pętlę (do kilku minut): wyjścia OSD
 *                   są puszczone, druga drabinka, manetka i telemetria
 *                   stoją, a polecenia przysłane w trakcie są wyrzucane
 *                   (jedna linia „CMD: odrzucono N bajtow”). Początek
 *                   i koniec: CAL:START / CAL:END. Tylko dla właściciela
 *                   z Serial Monitora — host BCM nie wysyła CAL ani RESET.
 *   RESET / RESET2  skasuj kalibrację z EEPROM → progi z tabeli
 *                   SWC_R_OHM / PANEL_R_OHM (bez zapisu, gdy już skasowana)
 *   LUX?            czujnik światła: typ, adres, zakres, surowy odczyt, lx
 *   GAUGE?          wskaźniki: ADC i napięcie na przewodzie w aucie
 *   OSD UP [n]      n × „jaśniej” (1..64, bez n = 1)
 *   OSD DN [n]      n × „ciemniej” (1..64)
 *   OSD HOLD UP|DN <ms>  trzymaj przycisk 500..20000 ms (płytka sama
 *                   powtarza kroki) — szybki dojazd do końca zakresu
 *   OSD STOP        natychmiast puść przyciski, wyczyść kolejkę
 *   OSD?            stan kolejki (OSD:BUSY <n> / OSD:IDLE 0)
 *   OSD TEST        Right/Down (otwiera okienko jasności), 1 s, jedno
 *                   „ciemniej”, 1 s, jedno „jaśniej”
 *   OSD T <p> <g>   czasy naciśnięcia / przerwy w ms (30..500 / 50..2000),
 *                   do resetu płytki (domyślnie 80 / 120)
 *   OSD PWR         jedno naciśnięcie Power (tylko FEATURE_OSD_POWER)
 *
 * Kalibracja przy starcie: HOME + BACK (tylko z FEATURE_BUTTONS).
 * Watchdog: 2 s, działa cały czas (także w kalibracji — pętle oczekiwania
 * go odświeżają). Pętla nie blokuje: kolejka OSD, podgląd ADC, odczyt I2C
 * (limit czasu 25 ms + reset magistrali) i wskaźniki to maszyny stanów
 * na millis(). W trakcie naciśnięcia OSD pętla nie rusza I2C (zawieszona
 * magistrala nie wydłuży naciśnięcia), a czas naciśnięcia liczy się od
 * chwili, gdy wyjście naprawdę poszło HIGH (osd_logic.h).
 * ---------------------------------------------------------------------------
 * v8.5.3 — naprawa fałszywych przycisków SWC
 *
 * Objaw: przy niepodłączonych podach płytka sypała zdarzeniami, przy czym
 * OBA pody raportowały ten sam przycisk przy niemal tej samej wartości ADC.
 * Trzy niezależne przyczyny, wszystkie usunięte:
 *
 *   1. Wejścia analogowe były ustawione jako gołe INPUT. Kod uznaje spoczynek
 *      za "ADC > SWC_IDLE_THRESHOLD" (≈ VCC), więc WYMAGA, żeby coś trzymało
 *      linię wysoko. Teraz INPUT_PULLUP. W aucie i tak lepszy jest zewnętrzny
 *      10 kΩ do VCC — wewnętrzny ma 20–50 kΩ i szeroką tolerancję.
 *
 *   2. Multiplekser ADC ma JEDEN kondensator sample-and-hold na wszystkie
 *      kanały. Pierwsza konwersja po przełączeniu kanału niesie ładunek
 *      z kanału poprzedniego — przy pływającym wejściu praktycznie w całości.
 *      Stąd Pod 2 był kopią Pod 1. Teraz: adcStable() odrzuca dwie pierwsze
 *      konwersje i zwraca MEDIANĘ (mediana ignoruje pik, średnia go rozmazuje).
 *
 *   3. Nie było realnego debounce'u: licznik czasu odświeżał się tylko przy
 *      ZMIANIE odczytu, więc pierwsza odbiegająca próbka natychmiast wysyłała
 *      klawisz. Teraz kandydat musi być stabilny przez SWC_CONFIRM_MS, a między
 *      dwoma różnymi przyciskami wymagany jest powrót do spoczynku.
 *
 * To nie była wyłącznie uciążliwość: SWC MODE wysyła F10, które BCM mapuje na
 * input.bcm_power_toggle — szum potrafił wyłączyć komputer.
 *
 * Przy okazji: piny enkodera dostały INPUT_PULLUP (bez podłączonego enkodera
 * pływały i przerwanie CHANGE sypało strzałkami), a wejścia, których nie masz
 * podłączonych, można teraz wyłączyć przełącznikami FEATURE_* poniżej.
 * ---------------------------------------------------------------------------
 * v8.5.4 — JEDEN pod, 10 przycisków, bez power-toggle
 *
 * Konfiguracja quick-start: tylko Pod 1 (A0), drugi pod (A6) wyłączony.
 * Zestaw 10 przycisków w kolejności kalibracji: VOL+, VOL-, MUTE, NEXT, PREV,
 * HOME, PICKUP (odbierz), HANGUP (odrzuć), VOICE (mikrofon), NAV (nawigacja).
 * Slot "MODE" (dawniej F10 → input.bcm_power_toggle) SKASOWANY i zastąpiony
 * przez HOME (KEY_HOME → ekran A1) — szum ADC nie wyłączy już komputera.
 * Kalibracja pyta tylko o te 10 przycisków. Pull-up ma być 1 kΩ (patrz wyżej).
 * ---------------------------------------------------------------------------
 * v8.6 — panel z pokrętłem (drugi pod na A6), długie play/pause = uśpienie,
 *        przycisk z manetki = następny ekran
 *
 * Panel („smart steering wheel controller”): bezprzewodowy pasek z pokrętłem,
 * odbiornik w czarnej kostce — biały KEY1, czerwony +12 V, czarny GND.
 * Kostka zwiera KEY1 do masy przez inną rezystancję dla każdego przycisku,
 * dokładnie jak adapter SWC na A0. Dlatego: KEY1 → A6 (= D4) + pull-up
 * **1 kΩ do 5 V**, masa kostki wspólna z GND Pro Micro.
 * Przyciski panelu (FEATURE_PANEL; progi z tabeli PANEL_R_OHM — rezystancje
 * zmierzone multimetrem na stole; zapasowo kalibracja CAL2):
 *   VOL+ / VOL- (pokrętło), PLAY (wciśnięcie pokrętła), NEXT, PREV, HOME,
 *   PICKUP, HANGUP, VOICE (mikrofon).
 * PLAY: krótko → MEDIA_PLAY_PAUSE; trzymane ≥ PLAY_LONG_MS → F13
 *   (BCM: input.system_sleep → bcm-power-toggle.sh: stop BCM, S3).
 * Manetka (FEATURE_STALK, A2 przez transoptor): krótko → F15 (następny
 *   widok ekraniku w zegarach; dopóki go nie ma, BCM zmienia główny ekran),
 *   trzymana ≥ STALK_LONG_MS → F14 → input.screen_next (następny główny
 *   ekran, bez czekania na puszczenie). Stare zachowanie (F9, cykl
 *   jasności, bez długiego naciśnięcia): STALK_F9.
 * Logika wciśnięć: press_logic.h (test na hoście: test/test_press_logic.cpp).
 * Schemat podłączenia: docs/SCHEMATY_POLACZEN.md §4.4.
 * ---------------------------------------------------------------------------
 * v8.7 — obie drabinki naraz, manetka, jasność przez OSD, czujnik światła,
 *        podgląd wskaźników
 *
 * - Drabinka nr 1 (A0) też ma tabelę zmierzonych rezystancji (SWC_R_OHM),
 *   jak panel (PANEL_R_OHM); wspólna logika: ladder_logic.h. Każda drabinka:
 *   własna tabela, własna kalibracja (CAL / CAL2, osobne bloki EEPROM), własny
 *   stan wciśnięć (press_logic.h). Przesłuch multipleksera ADC — adcStable().
 * - Manetka przez press_logic.h (potwierdzenie STALK_CONFIRM_MS), F14.
 * - Jasność: przyciski OSD płytki ekranu „naciskane” transoptorami — kolejka
 *   osd_logic.h, polecenia z białej listy cmd_parse.h.
 * - Czujnik światła BH1750 / VEML7700 bez zewnętrznych bibliotek
 *   (lux_logic.h + Wire), wykrywany sam, ponawiany co 10 s.
 * - Wskaźniki paliwa / temperatury / zasilania: gauge_logic.h.
 * - Polecenia czytane bez blokowania (bez String i readStringUntil),
 *   z limitem długości i tempa.
 * - FEATURE_FUEL (A4) usunięte — A4 nie jest wyprowadzone; zastępuje go
 *   FEATURE_GAUGES. Wariant „zegary wyjęte” (czujniki zasilane przez Arduino)
 *   — później, opis w docs/SCHEMATY_POLACZEN.md §4.4.3 / §4.4.6.
 * Testy hosta (g++): make -C arduino rotary_encoder-test.
 * ---------------------------------------------------------------------------
 */

#include <avr/wdt.h>
// UWAGA: nie dołączać <Keyboard.h> — HID-Project dostarcza własny obiekt
// Keyboard (ImprovedKeyboard) i definiuje KEY_* jako enum; makra KEY_*
// ze stockowego Keyboard.h psują kompilację (konflikt makro vs enum).
#include <HID-Project.h>
#include <EEPROM.h>
#include "press_logic.h"
#include "ladder_logic.h"
#include "cmd_parse.h"
#include "osd_logic.h"
#include "gauge_logic.h"
#include "telemetry_fmt.h"
#include "reverse_logic.h"

// --- Przełączniki funkcji -------------------------------------------------
// Zakomentuj to, czego nie masz podłączonego. Niepodłączone wejścia cyfrowe
// z pull-upem są nieszkodliwe, ale wyłączenie ich skraca pętlę i usuwa szum
// z portu szeregowego. Wejścia ANALOGOWE wyłączaj zawsze, gdy nic na nich
// nie wisi — pływający pin to śmieci w multiplekserze ADC.
//
// Domyślnie: komplet dla TEGO auta (docs/TODO_2026-12-09.md §4).
#define FEATURE_SWC        // drabinka nr 1: adapter SWC kierownicy na A0
#define FEATURE_PANEL      // drabinka nr 2: panel z pokrętłem na A6 (pad „4”)
#define FEATURE_STALK      // przycisk manetki (A2, PC817): krótko F15, długo F14
// #define STALK_F9        // ...albo stare F9 = cykl jasności zamiast ekranu
#define FEATURE_OSD        // jasność ekranu: PC817 na przyciskach OSD (D14, D15)
// #define OSD_SWAP_KEYS   // D14 (Left/Up) rozjaśnia — gdy OSD UP ściemnia
// #define FEATURE_OSD_POWER // trzeci PC817 na przycisku Power płytki (D16)
#define FEATURE_LUX        // czujnik światła I2C BH1750 / VEML7700 (D2, D3)
#define FEATURE_GAUGES     // podgląd wskaźników: A3 paliwo, A10 temp., A9 zasil.
#define FEATURE_REVERSE    // bieg wsteczny (D5, PC817) → kamera cofania w BCM
// #define FEATURE_LIGHT   // fotorezystor LDR (A1) — zapas dla FEATURE_LUX
// #define FEATURE_ENCODER // enkoder obrotowy + przycisk (D2, D3, D1)
// #define FEATURE_BUTTONS // HOME / BACK / MEDIA / VOL+ / VOL− (D5–D9)
// #define FEATURE_MUSIC   // panel muzyczny (D10, D14, D15, D16, A3)

#if defined(FEATURE_FUEL)
#error "FEATURE_FUEL (A4) usuniete: A4 nie jest wyprowadzone na Pro Micro. Podglad wskaznika paliwa: FEATURE_GAUGES (A3), czujnik w baku: Nano #2 FEATURE_FUEL_ADC."
#endif
#if defined(FEATURE_ENCODER) && defined(FEATURE_LUX)
#error "FEATURE_ENCODER i FEATURE_LUX: oba uzywaja D2/D3 (I2C SDA/SCL). Wybierz jedno."
#endif
#if defined(FEATURE_MUSIC) && (defined(FEATURE_OSD) || defined(FEATURE_GAUGES))
#error "FEATURE_MUSIC (D10, D14, D15, D16, A3) koliduje z FEATURE_OSD (D14/D15/D16) i FEATURE_GAUGES (A3, A10 = D10)."
#endif
#if defined(FEATURE_BUTTONS) && defined(FEATURE_GAUGES)
#error "FEATURE_BUTTONS (VOL- na D9) koliduje z FEATURE_GAUGES (A9 = D9 — zasilanie wskaznikow)."
#endif
#if defined(FEATURE_BUTTONS) && defined(FEATURE_REVERSE)
#error "FEATURE_BUTTONS (HOME na D5) koliduje z FEATURE_REVERSE (D5 — bieg wsteczny)."
#endif
#if defined(FEATURE_OSD_POWER) && !defined(FEATURE_OSD)
#error "FEATURE_OSD_POWER wymaga FEATURE_OSD."
#endif

#if !defined(FEATURE_SWC) && !defined(FEATURE_PANEL) && !defined(FEATURE_ENCODER) \
    && !defined(FEATURE_BUTTONS) && !defined(FEATURE_MUSIC) && !defined(FEATURE_STALK) \
    && !defined(FEATURE_LIGHT) && !defined(FEATURE_OSD) && !defined(FEATURE_LUX) \
    && !defined(FEATURE_GAUGES) && !defined(FEATURE_REVERSE)
#error "Wszystkie FEATURE_* sa zakomentowane — plytka nie robilaby nic. Odkomentuj przynajmniej FEATURE_SWC."
#endif

#ifdef FEATURE_LUX
#include <Wire.h>
#include "lux_logic.h"
#endif

#define FW_VERSION "8.7"

// --- Pin definitions ---
#define ENC_CLK 2
#define ENC_DT  3
#define ENC_SW  1   // was D4 — moved: D4 == A6 (SWC Pod 2) on Pro Micro
#define BTN_HOME  5
#define BTN_BACK  6
#define BTN_MEDIA 7
#define BTN_VOLUP 8
#define BTN_VOLDN 9
#define SWC_PIN1  A0
#define SWC_PIN2  A6

// Music panel buttons (near 7" Android Auto screen)
#define MUS_PREV  10
#define MUS_NEXT  14
#define MUS_VOLUP 15
#define MUS_VOLDN 16
#define MUS_MUTE  A3

// Brightness
#define LDR_PIN       A1   // Light sensor analog input (LDR fallback)
#define STALK_BTN_PIN A2   // Stalk button via PC817 (collector → A2)
#define REVERSE_PIN   5    // Reverse lamp via PC817 (collector → D5)

// OSD keys of the main panel board, each through 1 kΩ to a PC817 LED.
// HIGH = LED on = transistor shorts the panel switch = key "pressed".
#define OSD_PIN_LEFT  14   // Left/Up
#define OSD_PIN_RIGHT 15   // Right/Down
#define OSD_PIN_POWER 16   // Power (FEATURE_OSD_POWER only)
#ifdef OSD_SWAP_KEYS
#define OSD_PIN_BRIGHTER OSD_PIN_LEFT
#define OSD_PIN_DARKER   OSD_PIN_RIGHT
#define OSD_MENU_KEY     OSD_KEY_DN
#else
#define OSD_PIN_BRIGHTER OSD_PIN_RIGHT
#define OSD_PIN_DARKER   OSD_PIN_LEFT
#define OSD_MENU_KEY     OSD_KEY_UP   // Right/Down opens the brightness menu (OSD TEST)
#endif

// Gauge taps (100k/33k + Zener 5V1 + 100 nF each — gauge_logic.h: why not 47k)
#define GAUGE_FUEL_PIN   A3
#define GAUGE_TEMP_PIN   A10   // = D10
#define GAUGE_SUPPLY_PIN A9    // = D9
#define GAUGE_SAMPLE_MS  150   // one channel per tick → each every 450 ms
#define GAUGE_REPORT_MS  2000
#define GAUGE_VCC_MV     5000  // only for the GAUGE? diagnostic (USB 5 V)

// --- Debounce ---
#define DEBOUNCE_MS 50
#define ENCODER_DEBOUNCE_MS 5
#define ADC_TOLERANCE 40
#define LIGHT_REPORT_MS 2000  // Send light level every 2 seconds
#define STALK_CONFIRM_MS 40   // PC817 output is clean; 40 ms rejects spikes
#define STALK_LONG_MS 700     // held this long → main screen (F14), else F15

// --- Odczyt ADC (patrz nota v8.5.3 w nagłówku) ---
// Dwie konwersje na rozruch multipleksera, potem 5 próbek i mediana.
// Koszt: ~2,4 ms na kanał. Przy dwóch podach pętla trwa ~5 ms — bez znaczenia
// wobec 50 ms debounce'u przycisków i 2 s watchdoga. Wskaźniki czytają
// jeden kanał na GAUGE_SAMPLE_MS, więc pętli prawie nie wydłużają.
#define ADC_SETTLE_US   200   // po przełączeniu kanału, na naładowanie S/H
#define ADC_SAMPLES       5   // nieparzyście — mediana musi mieć środek
#define ADC_SPACING_US  400   // rozrzut próbek, żeby nie złapać jednego piku

// Kandydat musi być odczytany tak samo przez tyle czasu, zanim poleci HID.
// 60 ms to kompromis: krócej łapie zakłócenia, dłużej daje wrażenie opóźnienia.
#define SWC_CONFIRM_MS   60

// --- Pokrętło panelu (VOL+ / VOL- na A6) ---
// Szybkie kręcenie = ciągła wartość rezystancji, więc krok głośności powtarza
// się, dopóki wartość trwa. Kręcisz i jest za wolno / za szybko: zmień EVERY.
// Przyciski kierownicy (A0) działają bez zmian: jedno wciśnięcie = jeden krok.
#define KNOB_CONFIRM_MS       30   // krótsze niż przy guzikach: ząbek to krótki impuls
#define KNOB_REPEAT_DELAY_MS  300  // od pierwszego kroku do drugiego
#define KNOB_REPEAT_EVERY_MS  150  // potem co tyle (150 ms = ok. 7 kroków na sekundę)

// --- Długie naciśnięcie (PLAY na panelu) ---
// 2 s: dość, żeby zwykłe „pauza” nigdy go nie wyzwoliło, i nie tak długo,
// żeby kierowca zwątpił, czy działa.
#define PLAY_LONG_MS 2000

#define SWC_IDLE_THRESHOLD 1000
// Wartość „nieskalibrowany” — większa niż każdy odczyt ADC (0..1023),
// więc taki przycisk nigdy nie zostanie rozpoznany.
#define ADC_UNSET LADDER_ADC_UNSET

// Kalibracja: tyle czekamy na KAŻDY krok (puszczenie / wciśnięcie), potem
// przerywamy bez zmian — porzucona kalibracja nie blokuje drabinek na zawsze.
#define CAL_STEP_TIMEOUT_MS 30000UL

// Podgląd ADC / ADC2: 25 odczytów co 200 ms (5 s), bez blokowania pętli.
#define DIAG_SAMPLES     25
#define DIAG_INTERVAL_MS 200

// Ile bajtów z portu szeregowego na jeden przebieg pętli.
#define SERIAL_BYTES_PER_LOOP 32

// --- Akcje (co wysłać do komputera) ---
enum Action : uint8_t {
  ACT_VOLUP, ACT_VOLDN, ACT_MUTE, ACT_NEXT, ACT_PREV, ACT_HOME,
  ACT_PICKUP, ACT_HANGUP, ACT_VOICE, ACT_NAV, ACT_PLAY,
};

// --- Pod 1: adapter SWC kierownicy (A0) — 10 przycisków, układ bez zmian ---
#define SWC_BUTTON_COUNT 10
const char* const SWC_NAMES[SWC_BUTTON_COUNT] = {
  "VOL+", "VOL-", "MUTE", "NEXT", "PREV",
  "HOME", "PICKUP", "HANGUP", "VOICE", "NAV"
};
const Action SWC_ACTIONS[SWC_BUTTON_COUNT] = {
  ACT_VOLUP, ACT_VOLDN, ACT_MUTE, ACT_NEXT, ACT_PREV,
  ACT_HOME, ACT_PICKUP, ACT_HANGUP, ACT_VOICE, ACT_NAV,
};
// ZMIERZONE rezystancje modułu SWC (biały ↔ GND), pull-up 1 kΩ do 5 V.
// Progi ADC = 1023 · R / (R + SWC_PULLUP_OHM) — te same co dawna tabela
// swcValues (433, 157, 666, 328, 1, 254, 566, 958, 823, 78); rozrzut min. 74
// przy tolerancji 40. 0 = nie zmierzono (przycisk ignorowany do CAL).
// Kalibracja CAL (EEPROM) ma pierwszeństwo; RESET wraca do tej tabeli.
#define SWC_PULLUP_OHM 1000UL       // rezystor z A0 do 5 V
const uint32_t SWC_R_OHM[SWC_BUTTON_COUNT] = {
  734,     // VOL+
  181,     // VOL-
  1863,    // MUTE
  472,     // NEXT
  1,       // PREV   (zwiera prawie do masy)
  331,     // HOME
  1237,    // PICKUP (odbierz)
  14660,   // HANGUP (odrzuć)
  4110,    // VOICE  (mikrofon)
  82,      // NAV
};
uint16_t swcValues[SWC_BUTTON_COUNT];       // wypełnia podFromOhms()

// --- Pod 2: panel z pokrętłem (A6, KEY1 kostki odbiornika) — 9 przycisków ---
#define PANEL_BUTTON_COUNT 9
const char* const PANEL_NAMES[PANEL_BUTTON_COUNT] = {
  "VOL+", "VOL-", "PLAY", "NEXT", "PREV", "HOME", "PICKUP", "HANGUP", "VOICE"
};
const Action PANEL_ACTIONS[PANEL_BUTTON_COUNT] = {
  ACT_VOLUP, ACT_VOLDN, ACT_PLAY, ACT_NEXT, ACT_PREV, ACT_HOME,
  ACT_PICKUP, ACT_HANGUP, ACT_VOICE,
};
// ZMIERZONE NA STOLE rezystancje kostki (Ω) — biały KEY1 ↔ czarny GND przy
// trzymanym przycisku, kostka zasilona 12 V (tak samo mierzono adapter na A0).
// Kolejność jak PANEL_NAMES. 0 = nie zmierzono → przycisk ignorowany.
// Firmware sam przelicza je na progi ADC dla pull-upu PANEL_PULLUP_OHM:
//   ADC = 1023 * R / (R + PANEL_PULLUP_OHM)
// Mierzysz napięcie zamiast rezystancji? Z odczytu `ADC2` (albo z U na A6
// przy 5 V: ADC = U / 5 V * 1023) rezystancja to R = 1000 * ADC / (1023 − ADC).
// Wartości z pomiarów właściciela (29.12.2026, zakres 20 kΩ, więc co 10 Ω).
// Progi ADC: 435, 163, 667, 566, 332, 824, 260, 958, 1 — najbliższe dzieli 72.
// Tylko korekta: CAL2 (zapis w EEPROM) ma pierwszeństwo przed tą tabelą;
// RESET2 kasuje ją i wraca do wartości stąd.
#define PANEL_PULLUP_OHM 1000UL     // rezystor z A6 do 5 V
const uint32_t PANEL_R_OHM[PANEL_BUTTON_COUNT] = {
  740,     // VOL+   (pokrętło w prawo)
  190,     // VOL-   (pokrętło w lewo)
  1870,    // PLAY   (wciśnięcie pokrętła; trzymane 2 s = uśpienie)
  1240,    // NEXT   (dalej)
  480,     // PREV   (wstecz)
  4130,    // HOME
  340,     // PICKUP (odbierz)
  14670,   // HANGUP (odrzuć)
  1,       // VOICE  (mikrofon; zmierzone 1,3 Ω — zwiera prawie do masy)
};
uint16_t panelValues[PANEL_BUTTON_COUNT];   // wypełnia podFromOhms()

#define POD_MAX_BUTTONS 10

// --- EEPROM layout ---
// Pod 1 zostaje tam, gdzie był (kalibracje z v8.5.4 przeżywają aktualizację).
#define EEPROM_MAGIC_ADDR 0
#define EEPROM_MAGIC_VALUE 0xBF   // wstępne nastawy z pomiarów (pull-up 1k)
#define EEPROM_SWC_ADDR 1         // 10 x 2 bytes = 20 bytes (1..20)
#define EEPROM_PANEL_MAGIC_ADDR 32
#define EEPROM_PANEL_MAGIC_VALUE 0xC2   // 0xC1: stary układ (MUTE zamiast HOME)
#define EEPROM_PANEL_ADDR 33      // 9 x 2 bytes = 18 bytes (33..50)

// Opis jednego poda drabinki: pin, nazwy / akcje / progi ADC, tabela Ω,
// miejsce kalibracji w EEPROM i własny stan wciśnięć.
struct LadderPod {
  uint8_t          pin;
  uint8_t          count;
  const char* const* names;
  const Action*    actions;
  uint16_t*        values;
  const uint32_t*  ohms;
  uint32_t         pullup;
  uint8_t          magicAddr;
  uint8_t          magicValue;
  uint8_t          dataAddr;
  const char*      tag;
  const char*      calCmd;     // nazwa polecenia kalibracji (komunikaty)
  PressState       st;
  bool             knob;       // VOL+/VOL- to pokrętło: powtarzaj krok
  RepeatState      rep;
};

#ifdef FEATURE_ENCODER
// --- State: encoder ---
volatile int encoderPos = 0;
int lastEncoderPos = 0;
int lastCLK = HIGH;
#endif

#if defined(FEATURE_BUTTONS) || defined(FEATURE_ENCODER)
// --- State: main buttons (6: enc_sw, home, back, media, vol+, vol-) ---
#define MAIN_BTN_COUNT 6
unsigned long lastButtonTime[MAIN_BTN_COUNT] = {0};
bool lastButtonState[MAIN_BTN_COUNT] = {HIGH, HIGH, HIGH, HIGH, HIGH, HIGH};
const int buttonPins[MAIN_BTN_COUNT] = {ENC_SW, BTN_HOME, BTN_BACK, BTN_MEDIA, BTN_VOLUP, BTN_VOLDN};
#endif

#ifdef FEATURE_MUSIC
// --- State: music panel buttons (5) ---
#define MUSIC_BTN_COUNT 5
unsigned long lastMusicTime[MUSIC_BTN_COUNT] = {0};
bool lastMusicState[MUSIC_BTN_COUNT] = {HIGH, HIGH, HIGH, HIGH, HIGH};
const int musicPins[MUSIC_BTN_COUNT] = {MUS_PREV, MUS_NEXT, MUS_VOLUP, MUS_VOLDN, MUS_MUTE};
#endif

#ifdef FEATURE_STALK
// --- State: stalk button (press_logic.h, jeden „przycisk” nr 0) ---
PressState stalkSt;
#endif

#ifdef FEATURE_REVERSE
// --- State: reverse gear (reverse_logic.h) ---
ReverseState reverseSt;
#endif

#ifdef FEATURE_SWC
LadderPod swcPod = {SWC_PIN1, SWC_BUTTON_COUNT, SWC_NAMES, SWC_ACTIONS, swcValues,
                    SWC_R_OHM, SWC_PULLUP_OHM,
                    EEPROM_MAGIC_ADDR, EEPROM_MAGIC_VALUE, EEPROM_SWC_ADDR,
                    "SWC", "CAL", {-1, -1, 0, 0, false}, false, {0, 0, false}};
#endif
#ifdef FEATURE_PANEL
LadderPod panelPod = {SWC_PIN2, PANEL_BUTTON_COUNT, PANEL_NAMES, PANEL_ACTIONS, panelValues,
                      PANEL_R_OHM, PANEL_PULLUP_OHM,
                      EEPROM_PANEL_MAGIC_ADDR, EEPROM_PANEL_MAGIC_VALUE, EEPROM_PANEL_ADDR,
                      "PANEL", "CAL2", {-1, -1, 0, 0, false}, true, {0, 0, false}};
#endif

#ifdef FEATURE_LIGHT
// --- State: light sensor ---
unsigned long lastLightReport = 0;
#endif

#ifdef FEATURE_OSD
// --- State: OSD brightness keys ---
OsdQueue osdQ;
#endif

#ifdef FEATURE_LUX
// --- State: I2C light sensor ---
#define LUX_READ_MS      500     // odczyt co tyle
#define LUX_DETECT_MS    10000   // brak czujnika → ponowne wykrywanie co tyle
#define LUX_REFRESH_MS   60000   // ponowny zapis konfiguracji (czujnik mógł
                                 // stracić zasilanie i wrócić w stanie domyślnym)
#define LUX_MAX_FAILS    3       // tyle błędów z rzędu → „brak czujnika”
#define LUX_I2C_HZ       50000   // wolniej niż 100 kHz: przewód do 1 m w aucie
#define LUX_I2C_TIMEOUT_US 25000 // zawieszona magistrala: reset po 25 ms
enum LuxChip : uint8_t { LUX_NONE = 0, LUX_BH1750 = 1, LUX_VEML7700 = 2 };
uint8_t  luxChip = LUX_NONE;
uint8_t  luxAddr = 0;
uint8_t  luxMt = BH1750_MT_DEFAULT;
uint8_t  luxStep = VEML_STEP_START;
uint8_t  luxSkip = 0;            // tyle odczytów pominąć po zmianie zakresu
uint8_t  luxFails = 0;
uint16_t luxRaw = 0;
float    luxValue = 0.0f;
bool     luxHave = false;
uint32_t luxNextReadAt = 0;
uint32_t luxNextDetectAt = 0;
uint32_t luxNextRefreshAt = 0;
LuxReporter luxRep;
#endif

#ifdef FEATURE_GAUGES
// --- State: gauge taps ---
GaugeRing gaugeFuel, gaugeTemp, gaugeSupply;
uint8_t  gaugeNextCh = 0;
uint32_t gaugeNextSampleAt = 0;
uint32_t gaugeNextReportAt = 0;
#endif

// --- State: polecenia z portu szeregowego ---
LineReader cmdReader;
CmdRate    cmdRate;

// --- State: podgląd ADC / ADC2 ---
uint8_t  diagPin = 0;
uint8_t  diagLeft = 0;
bool     diagSecond = false;     // false = ADC (A0), true = ADC2 (A6)
uint32_t diagNextAt = 0;

// --- Forward declarations ---
#if defined(FEATURE_BUTTONS) || defined(FEATURE_ENCODER)
void handleButtonPress(int buttonIndex);
#endif
#ifdef FEATURE_MUSIC
void handleMusicButton(int buttonIndex);
#endif
#ifdef FEATURE_ENCODER
void readEncoder();
#endif
void tapKey(KeyboardKeycode k);
#if defined(FEATURE_SWC) || defined(FEATURE_PANEL)
void doAction(Action a);
int8_t readLadder(const LadderPod &p);
void handlePod(LadderPod &p, unsigned long now);
void podFromOhms(LadderPod &p);
void loadPod(LadderPod &p);
void checkPod(const LadderPod &p);
bool calibratePod(LadderPod &p);
void resetPod(LadderPod &p);
void printPodValues(const LadderPod &p);
#endif
#ifdef FEATURE_LIGHT
void reportLightLevel();
#endif
#ifdef FEATURE_OSD
void osdApply(uint8_t key);
void osdAllOff();
void osdService(uint32_t now);
#endif
#ifdef FEATURE_LUX
bool luxDetect(uint32_t now, bool announce);
void luxService(uint32_t now);
void luxStatus();
#endif
#ifdef FEATURE_GAUGES
void gaugeService(uint32_t now);
void gaugeStatus();
#endif
void serialService(uint32_t now);
void runCommand(const Command &c, uint32_t now);
void diagService(uint32_t now);
void printHelp();
void printVersion();
void flushSerialInput();
int adcStable(uint8_t pin);

void setup() {
#ifdef FEATURE_OSD
  // NAJPIERW wyjścia OSD w stan „puszczony” (LOW = dioda PC817 zgaszona).
  // Do tej chwili piny były wejściami Hi-Z — też zgaszone. Kolejność:
  // najpierw poziom, potem kierunek, więc nawet na mikrosekundę nie ma HIGH.
  digitalWrite(OSD_PIN_LEFT, LOW);
  digitalWrite(OSD_PIN_RIGHT, LOW);
  pinMode(OSD_PIN_LEFT, OUTPUT);
  pinMode(OSD_PIN_RIGHT, OUTPUT);
#ifdef FEATURE_OSD_POWER
  digitalWrite(OSD_PIN_POWER, LOW);
  pinMode(OSD_PIN_POWER, OUTPUT);
#endif
  osdInit(osdQ);
#endif
  wdt_disable();  // czysty stan po resecie watchdogiem

#ifdef FEATURE_ENCODER
  // Enkoder — INPUT_PULLUP, nie gołe INPUT. Bez podłączonej płytki enkodera
  // pin pływa, a przerwanie CHANGE sypie strzałkami do komputera. Zewnętrzne
  // 10 kΩ (jeśli je masz) po prostu zadziała równolegle.
  pinMode(ENC_CLK, INPUT_PULLUP);
  pinMode(ENC_DT, INPUT_PULLUP);
  pinMode(ENC_SW, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(ENC_CLK), readEncoder, CHANGE);
#endif

#ifdef FEATURE_BUTTONS
  pinMode(BTN_HOME, INPUT_PULLUP);
  pinMode(BTN_BACK, INPUT_PULLUP);
  pinMode(BTN_MEDIA, INPUT_PULLUP);
  pinMode(BTN_VOLUP, INPUT_PULLUP);
  pinMode(BTN_VOLDN, INPUT_PULLUP);
#endif

#ifdef FEATURE_MUSIC
  pinMode(MUS_PREV, INPUT_PULLUP);
  pinMode(MUS_NEXT, INPUT_PULLUP);
  pinMode(MUS_VOLUP, INPUT_PULLUP);
  pinMode(MUS_VOLDN, INPUT_PULLUP);
  pinMode(MUS_MUTE, INPUT_PULLUP);
#endif

#ifdef FEATURE_STALK
  // Wyjście PC817 (kolektor) tylko zwiera do masy — pull-up daje pin.
  pinMode(STALK_BTN_PIN, INPUT_PULLUP);
  pressInit(stalkSt, millis());
#endif

#ifdef FEATURE_REVERSE
  // Bez przewodu pull-up trzyma HIGH = „nie wsteczny”.
  pinMode(REVERSE_PIN, INPUT_PULLUP);
  reverseInit(reverseSt, millis());
#endif

#ifdef FEATURE_SWC
  // INPUT_PULLUP, nie INPUT. Spoczynek jest tu zdefiniowany jako ADC ≈ VCC,
  // więc linia MUSI być czymś podciągnięta. Wewnętrzny pull-up (20–50 kΩ)
  // wystarcza na biurku; w aucie dołóż zewnętrzne 1 kΩ do VCC i skalibruj
  // pody DOPIERO po jego zamontowaniu — przy pasywnej drabince rezystorowej
  // podciągnięcie współtworzy dzielnik i zmienia wszystkie progi.
  pinMode(SWC_PIN1, INPUT_PULLUP);
#endif
#ifdef FEATURE_PANEL
  // A6 = D4. Jak przy A0: wewnętrzny pull-up tylko na biurko, w aucie
  // zewnętrzne 1 kΩ do 5 V i kalibracja (CAL2) DOPIERO z nim.
  pinMode(SWC_PIN2, INPUT_PULLUP);
#endif

#ifdef FEATURE_LIGHT
  pinMode(LDR_PIN, INPUT);
#endif
#ifdef FEATURE_GAUGES
  // Wejścia z dzielnikiem — BEZ pull-upu (20–50 kΩ do 5 V przesunąłby
  // dzielnik 33 kΩ). Bez podłączonego przewodu odczyt ~0 przez 33 kΩ.
  pinMode(GAUGE_FUEL_PIN, INPUT);
  pinMode(GAUGE_TEMP_PIN, INPUT);
  pinMode(GAUGE_SUPPLY_PIN, INPUT);
  gaugeInit(gaugeFuel);
  gaugeInit(gaugeTemp);
  gaugeInit(gaugeSupply);
#endif

  // Start USB HID
  Keyboard.begin();
  Consumer.begin();

  // Start serial for calibration/debug + sensor lines
  Serial.begin(115200);
  lineInit(cmdReader);
  rateInit(cmdRate, millis());

#ifdef FEATURE_SWC
  podFromOhms(swcPod);               // tabela z pomiarów; EEPROM (CAL) nadpisze
  loadPod(swcPod);
  pressInit(swcPod.st, millis());
#endif
#ifdef FEATURE_PANEL
  podFromOhms(panelPod);             // tabela z pomiarów; EEPROM (CAL2) nadpisze
  loadPod(panelPod);
  pressInit(panelPod.st, millis());
#endif

#if defined(FEATURE_SWC) && defined(FEATURE_BUTTONS)
  // Kalibracja z przycisków: HOME + BACK przy starcie. Sprawdzane tylko gdy
  // te przyciski są w ogóle skonfigurowane — inaczej czytalibyśmy pływający
  // pin i wchodzili w kalibrację przypadkiem.
  delay(100);
  if (digitalRead(BTN_HOME) == LOW && digitalRead(BTN_BACK) == LOW) {
    calibratePod(swcPod);
  }
#endif

#ifdef FEATURE_LUX
  Wire.begin();                      // włącza też wewnętrzne pull-upy D2/D3
  Wire.setClock(LUX_I2C_HZ);
  // setWireTimeout jest w rdzeniu arduino:avr od 1.8.3 (sketch.yaml: 1.8.6).
  // Zawieszony czujnik albo zwarta linia nie zatrzymają loop().
  Wire.setWireTimeout(LUX_I2C_TIMEOUT_US, true);
  luxReporterInit(luxRep);
#endif

  // Uwaga: port CDC wyrzuca to, co wysłano przed otwarciem go na komputerze
  // — kto otworzy Serial Monitor później, wpisuje VER? (i LUX?).
  printVersion();
#ifdef FEATURE_SWC
  checkPod(swcPod);
#endif
#ifdef FEATURE_PANEL
  checkPod(panelPod);
#endif
  Serial.println(F("Wpisz HELP i Enter, aby zobaczyc polecenia"));
#ifdef FEATURE_LUX
  luxDetect(millis(), true);         // wypisuje LUXSENS:...
#endif

  // Watchdog ON dopiero po (ewentualnej) kalibracji przy starcie. Kalibracja
  // z polecenia CAL/CAL2 działa już przy włączonym watchdogu (odświeża go).
  wdt_enable(WDTO_2S);
}

// Odczyt ADC odporny na przesłuch multipleksera i pojedyncze piki.
//
// ATmega32U4 ma jeden kondensator sample-and-hold na WSZYSTKIE kanały. Po
// przełączeniu kanału pierwsza konwersja niesie w sobie ładunek z kanału
// poprzedniego — przy wysokiej impedancji źródła praktycznie w całości.
// To dlatego niepodłączony Pod 2 raportował dokładnie to samo co Pod 1.
//
// Mediana zamiast średniej: pojedynczy pik przesuwa średnią, medianę
// zostawia w spokoju.
int adcStable(uint8_t pin) {
  analogRead(pin);                    // 1. przełącz multiplekser
  delayMicroseconds(ADC_SETTLE_US);
  analogRead(pin);                    // 2. S/H zdążył się naładować
  delayMicroseconds(ADC_SETTLE_US);

  uint16_t s[ADC_SAMPLES];
  for (uint8_t i = 0; i < ADC_SAMPLES; i++) {
    s[i] = (uint16_t)analogRead(pin);
    delayMicroseconds(ADC_SPACING_US);
  }
  return (int)medianU16(s, ADC_SAMPLES);   // gauge_logic.h
}

// Wysyła gotową linię jednym Serial.write — tylko gdy bufor USB przyjmie ją
// od razu. false = pominięta (host nie odbiera, port zajęty). Patrz
// telemetry_fmt.h: pojedynczy print potrafi czekać 250 ms.
bool txLine(const char *buf, uint8_t len) {
  if (len == 0) return false;
  if (Serial.availableForWrite() < (int)len) return false;
  Serial.write((const uint8_t *)buf, len);
  return true;
}

// Czy krótka linia diagnostyczna (do ~`n` bajtów) zmieści się bez czekania.
bool txRoom(uint8_t n) {
  return Serial.availableForWrite() >= (int)n;
}

void tapKey(KeyboardKeycode k) {
  Keyboard.press(k);
  delay(10);
  Keyboard.release(k);
}

#if defined(FEATURE_SWC) || defined(FEATURE_PANEL)
// PLAY ma długie naciśnięcie, reszta przycisków reaguje od razu.
static bool isHoldable(const LadderPod &p, int8_t b) {
  return b >= 0 && b < (int8_t)p.count && p.actions[b] == ACT_PLAY;
}

// Pokrętło: głośniej / ciszej na podzie, który je ma.
static bool isKnob(const LadderPod &p, int8_t b) {
  return p.knob && b >= 0 && b < (int8_t)p.count
      && (p.actions[b] == ACT_VOLUP || p.actions[b] == ACT_VOLDN);
}

// Jeden pod, jeden przebieg: odczyt → press_logic.h → ewentualny HID.
// Zasady potwierdzania (SWC_CONFIRM_MS, powrót do spoczynku między
// przyciskami) i długie naciśnięcie są w press_logic.h. Każdy pod ma własny
// PressState, więc wciśnięcie na jednym nie blokuje drugiego.
void handlePod(LadderPod &p, unsigned long now) {
  int8_t btn = readLadder(p);
  int8_t which;
  // Pokrętło: krótsze potwierdzenie (także puszczenia, żeby kolejne ząbki się
  // nie zlewały) i dozwolona zmiana kierunku bez spoczynku.
  bool turning = isKnob(p, p.st.reported);
  bool knobNow = isKnob(p, btn) || (btn < 0 && turning);
  PressEvent ev = pressStep(p.st, btn, now, knobNow ? KNOB_CONFIRM_MS : SWC_CONFIRM_MS,
                            PLAY_LONG_MS, [&p](int8_t b) { return isHoldable(p, b); },
                            which, turning && isKnob(p, btn));
  if (ev == PRESS_DOWN && isKnob(p, which)) {
    repeatStart(p.rep, now, KNOB_REPEAT_DELAY_MS);
  } else if (repeatStep(p.rep, btn >= 0 && btn == p.st.reported, p.st.reported < 0, now,
                        KNOB_REPEAT_EVERY_MS)) {
    doAction(p.actions[btn]);        // dalszy ciąg obrotu (bez wydruku)
    return;
  }
  if (ev == PRESS_NONE || which < 0) return;

  // Diagnostyka tylko, gdy port ją przyjmie od razu — HID nie może czekać
  // na host, który nie czyta portu szeregowego.
  bool logIt = txRoom(40);
  if (logIt) {
    Serial.print(p.tag);
    Serial.print(F(": "));
    Serial.print(p.names[which]);
  }
  if (ev == PRESS_LONG) {
    // Długie PLAY → F13 → BCM: input.system_sleep (stop BCM + S3).
    if (logIt) Serial.println(F(" (dlugo) -> SLEEP"));
    tapKey(KEY_F13);
    return;
  }
  if (logIt) Serial.println();
  doAction(p.actions[which]);        // PRESS_DOWN albo PRESS_SHORT (PLAY)
}
#endif

void loop() {
  wdt_reset();
  uint32_t now = millis();
  (void)now;                         // nieużywane przy niektórych zestawach FEATURE_*

#ifdef FEATURE_OSD
  osdService(now);                   // najpierw: puszczenie przycisku na czas
#endif

#ifdef FEATURE_ENCODER
  // --- Handle encoder rotation ---
  if (encoderPos != lastEncoderPos) {
    int diff = encoderPos - lastEncoderPos;
    lastEncoderPos = encoderPos;

    if (diff > 0) {
      Keyboard.press(KEY_DOWN_ARROW);
      delay(10);
      Keyboard.release(KEY_DOWN_ARROW);
    } else if (diff < 0) {
      Keyboard.press(KEY_UP_ARROW);
      delay(10);
      Keyboard.release(KEY_UP_ARROW);
    }
  }
#endif

#if defined(FEATURE_BUTTONS) || defined(FEATURE_ENCODER)
  // --- Handle main buttons (debounced) ---
  // Bez FEATURE_ENCODER pomijamy indeks 0 (ENC_SW), bez FEATURE_BUTTONS
  // pomijamy resztę — pinMode tych pinów nie był ustawiany.
#ifdef FEATURE_ENCODER
  const int btnFrom = 0;
#else
  const int btnFrom = 1;
#endif
#ifdef FEATURE_BUTTONS
  const int btnTo = MAIN_BTN_COUNT;
#else
  const int btnTo = 1;
#endif
  for (int i = btnFrom; i < btnTo; i++) {
    bool currentState = digitalRead(buttonPins[i]);

    if (currentState != lastButtonState[i] && (now - lastButtonTime[i]) > DEBOUNCE_MS) {
      lastButtonTime[i] = now;
      lastButtonState[i] = currentState;

      if (currentState == LOW) {
        handleButtonPress(i);
      }
    }
  }
#endif

#ifdef FEATURE_MUSIC
  // --- Handle music panel buttons (debounced) ---
  for (int i = 0; i < MUSIC_BTN_COUNT; i++) {
    bool currentState = digitalRead(musicPins[i]);

    if (currentState != lastMusicState[i] && (now - lastMusicTime[i]) > DEBOUNCE_MS) {
      lastMusicTime[i] = now;
      lastMusicState[i] = currentState;

      if (currentState == LOW) {
        handleMusicButton(i);
      }
    }
  }
#endif

#ifdef FEATURE_STALK
  // --- Przycisk manetki (PC817 → A2, LOW = wciśnięty) ---
  // press_logic.h: stan musi trwać STALK_CONFIRM_MS, a kolejne wciśnięcie
  // wymaga puszczenia — zakłócenie z instalacji 12 V nie przełączy ekranu.
  {
    int8_t which;
    int8_t btn = digitalRead(STALK_BTN_PIN) == LOW ? 0 : -1;
#ifdef STALK_F9
    // Stare zachowanie: cykl jasności od razu przy wciśnięciu.
    PressEvent ev = pressStep(stalkSt, btn, now, STALK_CONFIRM_MS, STALK_LONG_MS,
                              [](int8_t) { return false; }, which);
    if (ev == PRESS_DOWN) {
      tapKey(KEY_F9);
      if (txRoom(24)) Serial.println(F("STALK: Brightness cycle"));
    }
#else
    // Długie działa już w trakcie trzymania; krótkie dopiero po puszczeniu,
    // bo wcześniej nie wiadomo, czy to nie początek długiego.
    PressEvent ev = pressStep(stalkSt, btn, now, STALK_CONFIRM_MS, STALK_LONG_MS,
                              [](int8_t) { return true; }, which);
    if (ev == PRESS_SHORT) {
      tapKey(KEY_F15);               // BCM: widok ekraniku w zegarach
      if (txRoom(24)) Serial.println(F("STALK: Next view"));
    } else if (ev == PRESS_LONG) {
      tapKey(KEY_F14);               // BCM: input.screen_next, główny ekran
      if (txRoom(24)) Serial.println(F("STALK: Next screen"));
    }
#endif
  }
#endif

#ifdef FEATURE_REVERSE
  // --- Bieg wsteczny (PC817 → D5, LOW = świeci lampa cofania) ---
  if (reverseStep(reverseSt, digitalRead(REVERSE_PIN) == LOW, now)
      && txLine(reverseSt.on ? "REV:1\r\n" : "REV:0\r\n", 7)) {
    reverseSent(reverseSt, now);
  }
#endif

#ifdef FEATURE_SWC
  handlePod(swcPod, now);            // drabinka nr 1 — adapter SWC (A0)
#endif
#ifdef FEATURE_PANEL
  handlePod(panelPod, now);          // drabinka nr 2 — panel z pokrętłem (A6)
#endif

  wdt_reset();                       // HID z podów mógł chwilę poczekać na USB
#ifdef FEATURE_OSD
  osdService(millis());              // drugi raz: pody trwają ~5 ms
#endif

  // Polecenia z portu (bez blokowania; CAL/CAL2 blokują, ale odświeżają WDT).
  serialService(millis());
  diagService(millis());

#ifdef FEATURE_LIGHT
  // --- Report light level periodically via serial ---
  if ((now - lastLightReport) > LIGHT_REPORT_MS) {
    reportLightLevel();
    lastLightReport = now;
  }
#endif

#ifdef FEATURE_LUX
  luxService(millis());
#endif
#ifdef FEATURE_GAUGES
  gaugeService(millis());
#endif
  wdt_reset();

#ifdef FEATURE_OSD
  osdService(millis());              // i trzeci: tuż przed delay(1)
#endif
  delay(1);
}

#if defined(FEATURE_BUTTONS) || defined(FEATURE_ENCODER)
void handleButtonPress(int buttonIndex) {
  switch (buttonIndex) {
    case 0:  // Encoder push → Enter
      tapKey(KEY_RETURN);
      break;
    case 1:  // HOME
      tapKey(KEY_HOME);
      break;
    case 2:  // BACK
      tapKey(KEY_BACKSPACE);
      break;
    case 3:  // MEDIA
      Consumer.write(MEDIA_PLAY_PAUSE);
      break;
    case 4:  // VOL+
      Consumer.write(MEDIA_VOLUME_UP);
      break;
    case 5:  // VOL-
      Consumer.write(MEDIA_VOLUME_DOWN);
      break;
  }
}
#endif

#ifdef FEATURE_MUSIC
void handleMusicButton(int buttonIndex) {
  switch (buttonIndex) {
    case 0:  // MUSIC PREV
      Consumer.write(MEDIA_PREVIOUS);
      Serial.println(F("MUSIC: PREV"));
      break;
    case 1:  // MUSIC NEXT
      Consumer.write(MEDIA_NEXT);
      Serial.println(F("MUSIC: NEXT"));
      break;
    case 2:  // MUSIC VOL+
      Consumer.write(MEDIA_VOLUME_UP);
      Serial.println(F("MUSIC: VOL+"));
      break;
    case 3:  // MUSIC VOL-
      Consumer.write(MEDIA_VOLUME_DOWN);
      Serial.println(F("MUSIC: VOL-"));
      break;
    case 4:  // MUSIC MUTE
      Consumer.write(MEDIA_VOLUME_MUTE);
      Serial.println(F("MUSIC: MUTE"));
      break;
  }
}
#endif

#if defined(FEATURE_SWC) || defined(FEATURE_PANEL)
// Akcja → klawisz HID. Mapowanie po stronie BCM: src/input/action_dispatch.py.
void doAction(Action a) {
  switch (a) {
    case ACT_VOLUP:  Consumer.write(MEDIA_VOLUME_UP);   break;
    case ACT_VOLDN:  Consumer.write(MEDIA_VOLUME_DOWN); break;
    case ACT_MUTE:   Consumer.write(MEDIA_VOLUME_MUTE); break;
    case ACT_NEXT:   Consumer.write(MEDIA_NEXT);        break;
    case ACT_PREV:   Consumer.write(MEDIA_PREVIOUS);    break;
    case ACT_PLAY:   Consumer.write(MEDIA_PLAY_PAUSE);  break;
    case ACT_HOME:   tapKey(KEY_HOME); break;   // ekran A1
    case ACT_PICKUP: tapKey(KEY_F5);   break;   // input.phone_pickup
    case ACT_HANGUP: tapKey(KEY_F6);   break;   // input.phone_hangup
    case ACT_VOICE:  tapKey(KEY_F7);   break;   // input.voice_aa_trigger
    case ACT_NAV:    tapKey(KEY_F8);   break;   // input.navigate_aa → A2
  }
}

int8_t readLadder(const LadderPod &p) {
  return ladderMatch(adcStable(p.pin), p.values, p.count, ADC_TOLERANCE,
                     SWC_IDLE_THRESHOLD);
}
#endif

#ifdef FEATURE_LIGHT
void reportLightLevel() {
  char line[TELEMETRY_LINE_MAX];
  txLine(line, fmtLightLine(line, sizeof(line), (uint16_t)adcStable(LDR_PIN)));
}
#endif

// ===========================================================================
// Drabinki: tabela Ω, EEPROM, kalibracja
// ===========================================================================
#if defined(FEATURE_SWC) || defined(FEATURE_PANEL)
// Tabela Ω → progi ADC (ladder_logic.h). 0 Ω = „nie zmierzono”.
void podFromOhms(LadderPod &p) {
  ladderFromOhms(p.ohms, p.values, p.count, p.pullup);
}

// Kalibracja z EEPROM (jeśli jest) zastępuje progi z tabeli.
void loadPod(LadderPod &p) {
  if (EEPROM.read(p.magicAddr) != p.magicValue) {
    return;                          // zostają progi z tabeli Ω
  }
  for (uint8_t i = 0; i < p.count; i++) {
    uint8_t lo = EEPROM.read(p.dataAddr + i * 2);
    uint8_t hi = EEPROM.read(p.dataAddr + i * 2 + 1);
    uint16_t v = (uint16_t)((hi << 8) | lo);
    // Uszkodzony / obcy EEPROM: wartość spoza ADC = „brak progu”.
    p.values[i] = v <= 1023 ? v : ADC_UNSET;
  }
}

// Raport przy starcie i po zmianach: skąd progi, czego brakuje, co się myli.
void checkPod(const LadderPod &p) {
  bool fromEeprom = EEPROM.read(p.magicAddr) == p.magicValue;
  Serial.print(p.tag);
  Serial.print(F(" (A"));
  Serial.print(p.pin == SWC_PIN1 ? 0 : 6);
  Serial.print(F("): progi z "));
  Serial.println(fromEeprom ? F("kalibracji EEPROM") : F("tabeli R_OHM"));
  uint8_t unset = ladderUnsetCount(p.values, p.count);
  if (unset > 0) {
    Serial.print(p.tag);
    Serial.print(F(" UWAGA: "));
    Serial.print(unset);
    Serial.print(F(" z "));
    Serial.print(p.count);
    Serial.print(F(" przyciskow bez progu (0 w tabeli) - wpisz pomiary albo wykonaj "));
    Serial.println(p.calCmd);
  }
  uint8_t i = 0, j = 0;
  while (ladderNextTooClose(p.values, p.count, ADC_TOLERANCE, i, j)) {
    Serial.print(p.tag);
    Serial.print(F(" UWAGA: "));
    Serial.print(p.names[i]);
    Serial.print(F(" i "));
    Serial.print(p.names[j]);
    Serial.println(F(" za blisko - inny pull-up albo kalibracja jeszcze raz"));
    j++;
  }
  for (uint8_t k = 0; k < p.count; k++) {
    if (ladderNearIdle(p.values[k], ADC_TOLERANCE, SWC_IDLE_THRESHOLD)) {
      Serial.print(p.tag);
      Serial.print(F(" UWAGA: "));
      Serial.print(p.names[k]);
      Serial.println(F(" prawie jak spoczynek - mniejszy pull-up albo kalibracja"));
    }
  }
}

void printPodValues(const LadderPod &p) {
  for (uint8_t i = 0; i < p.count; i++) {
    Serial.print(p.tag);
    Serial.print(' ');
    Serial.print(p.names[i]);
    Serial.print(F(": "));
    if (p.values[i] == ADC_UNSET) Serial.println(F("brak (0 w tabeli)"));
    else Serial.println(p.values[i]);
  }
}

// RESET / RESET2: skasuj kalibrację, wróć do tabeli Ω. Komórka EEPROM ma
// ~100 tys. zapisów — gdy kalibracji już nie ma, nic nie zapisujemy (host,
// który w kółko wysyła RESET, nie zużyje EEPROM); update() pisze tylko
// przy zmianie.
void resetPod(LadderPod &p) {
  if (EEPROM.read(p.magicAddr) != p.magicValue) {
    podFromOhms(p);
    pressInit(p.st, millis());
    Serial.print(p.tag);
    Serial.println(F(": RESET - juz z tabeli R_OHM (EEPROM bez zmian)"));
    return;
  }
  EEPROM.update(p.magicAddr, 0xFF);
  podFromOhms(p);
  pressInit(p.st, millis());
  Serial.print(p.tag);
  Serial.println(F(": kalibracja skasowana, progi z tabeli R_OHM"));
  checkPod(p);
}

// Czeka, aż warunek na ADC poda będzie spełniony; odświeża watchdog i trzyma
// wyjścia OSD puszczone. false = minął CAL_STEP_TIMEOUT_MS.
static bool calWait(const LadderPod &p, bool wantPressed, int &adcOut) {
  uint32_t t0 = millis();
  while ((uint32_t)(millis() - t0) < CAL_STEP_TIMEOUT_MS) {
    wdt_reset();
    int adc = adcStable(p.pin);
    bool pressed = adc < SWC_IDLE_THRESHOLD;
    if (pressed == wantPressed) {
      adcOut = adc;
      return true;
    }
    delay(20);
  }
  return false;
}

// Pyta kolejno o każdy przycisk poda, mierzy ADC i — dopiero gdy przejdzie
// cały pod — zapisuje do EEPROM. Przerwana (30 s bez reakcji) nie zmienia
// niczego. Watchdog zostaje włączony (pętle go odświeżają), kolejka OSD jest
// zatrzymana, a polecenia przysłane w trakcie są potem wyrzucane.
bool calibratePod(LadderPod &p) {
#ifdef FEATURE_OSD
  osdStop(osdQ);
  osdAllOff();
#endif
  diagLeft = 0;                      // podgląd ADC też stop
  uint16_t fresh[POD_MAX_BUTTONS];
  bool ok = p.count <= POD_MAX_BUTTONS;

  Serial.println();
  Serial.print(F("CAL:START "));     // host: od teraz „płytka zajęta”
  Serial.println(p.tag);
  Serial.print(F("=== KALIBRACJA "));
  Serial.print(p.tag);
  Serial.println(F(" - zwalniaj przycisk miedzy wcisnieciami (30 s na krok) ==="));

  for (uint8_t i = 0; ok && i < p.count; i++) {
    Serial.print(F("Nacisnij: "));
    Serial.print(p.names[i]);
    Serial.println(F(" ..."));
    int adc = 0;
    ok = calWait(p, false, adc);     // czekaj na rozwarcie
    if (!ok) break;
    delay(300);
    wdt_reset();
    ok = calWait(p, true, adc);      // czekaj na wciśnięcie
    if (!ok) break;
    delay(80);                       // ustalenie stanu
    wdt_reset();
    adc = adcStable(p.pin);
    fresh[i] = (uint16_t)adc;
    Serial.print(F("  -> ADC = "));
    Serial.println(adc);
    delay(300);
    wdt_reset();
  }

  if (ok) {
    for (uint8_t i = 0; i < p.count; i++) p.values[i] = fresh[i];
    // Kolejność odporna na odcięcie zasilania w połowie zapisu (w aucie nie
    // ma bufora): 1) unieważnij magic, 2) dane, 3) magic NA KOŃCU. Przerwany
    // zapis zostawia brak magic → progi z tabeli R_OHM, nigdy mieszankę
    // starych i nowych progów. update() oszczędza komórki (zapis przy zmianie).
    EEPROM.update(p.magicAddr, 0xFF);
    for (uint8_t i = 0; i < p.count; i++) {
      EEPROM.update(p.dataAddr + i * 2, p.values[i] & 0xFF);
      EEPROM.update(p.dataAddr + i * 2 + 1, (p.values[i] >> 8) & 0xFF);
    }
    EEPROM.update(p.magicAddr, p.magicValue);
    Serial.println(F("=== ZAPISANO W EEPROM ==="));
    checkPod(p);
  } else {
    Serial.println(F("=== KALIBRACJA PRZERWANA (30 s bez przycisku) - bez zmian ==="));
  }
  Serial.println();
  pressInit(p.st, millis());
  flushSerialInput();                // polecenia z czasu kalibracji — precz
  Serial.println(ok ? F("CAL:END OK") : F("CAL:END ABORT"));
  return ok;
}
#endif  // FEATURE_SWC || FEATURE_PANEL

// ===========================================================================
// Jasność: przyciski OSD przez PC817
// ===========================================================================
#ifdef FEATURE_OSD
// Dokładnie jeden (albo żaden) przycisk „wciśnięty”.
void osdApply(uint8_t key) {
  digitalWrite(OSD_PIN_BRIGHTER, key == OSD_KEY_UP ? HIGH : LOW);
  digitalWrite(OSD_PIN_DARKER, key == OSD_KEY_DN ? HIGH : LOW);
#ifdef FEATURE_OSD_POWER
  digitalWrite(OSD_PIN_POWER, key == OSD_KEY_POWER ? HIGH : LOW);
#endif
}

void osdAllOff() {
  osdApply(OSD_KEY_NONE);
}

void osdService(uint32_t now) {
  // Host zniknął z USB (odpięty, reset hosta): nic nie naciskamy dalej.
  if (osdBusy(osdQ) && !USBDevice.configured()) {
    osdStop(osdQ);
  }
  osdApply(osdStep(osdQ, now));       // najpierw piny, potem ewentualny wydruk
  // OSD:IDLE czeka, aż bufor USB je przyjmie bez czekania (host je liczy).
  if (osdQ.finished && txRoom(12)) {
    osdQ.finished = false;
    Serial.println(F("OSD:IDLE 0"));
  }
}

// Zaraz po przyjęciu polecenia: pierwsze naciśnięcie rusza od razu, a jego
// czas liczy się od tej chwili (osd_logic.h). Wołane PO odpowiedzi OSD:ACK —
// wydruk, który by czekał na USB, opóźnia start, a nie wydłuża naciśnięcia.
static void osdKick() {
  osdApply(osdStep(osdQ, millis()));
}

static void osdPrintBusy() {
  Serial.print(F("OSD:BUSY "));
  Serial.println(osdRemaining(osdQ));
}

static void osdReply(OsdResult r, const __FlashStringHelper *what, uint16_t n) {
  if (r == OSD_OK) {
    Serial.print(F("OSD:ACK "));
    Serial.print(what);
    Serial.print(' ');
    Serial.println(n);
  } else if (r == OSD_ERR_BUSY) {
    osdPrintBusy();
  } else {
    Serial.println(F("OSD:ERR RANGE"));
  }
}
#endif

void replyOff() {
  Serial.println(F("ERR:OFF"));
}

static void osdCommand(const Command &c, uint32_t now) {
#ifdef FEATURE_OSD
  switch (c.type) {
    case CMD_OSD_UP:
      osdReply(osdStart(osdQ, OSD_KEY_UP, c.a, now), F("UP"), c.a);
      osdKick();
      break;
    case CMD_OSD_DN:
      osdReply(osdStart(osdQ, OSD_KEY_DN, c.a, now), F("DN"), c.a);
      osdKick();
      break;
    case CMD_OSD_HOLD_UP:
      osdReply(osdStartHold(osdQ, OSD_KEY_UP, c.a, now), F("HUP"), c.a);
      osdKick();
      break;
    case CMD_OSD_HOLD_DN:
      osdReply(osdStartHold(osdQ, OSD_KEY_DN, c.a, now), F("HDN"), c.a);
      osdKick();
      break;
    case CMD_OSD_TEST:
      osdReply(osdStartTest(osdQ, OSD_MENU_KEY, now), F("TEST"), 3);
      osdKick();
      break;
    case CMD_OSD_PWR:
#ifdef FEATURE_OSD_POWER
      osdReply(osdStart(osdQ, OSD_KEY_POWER, 1, now), F("PWR"), 1);
      osdKick();
#else
      Serial.println(F("OSD:ERR OFF"));
#endif
      break;
    case CMD_OSD_STOP: {
      uint8_t dropped = osdStop(osdQ);
      osdAllOff();
      Serial.print(F("OSD:STOP "));
      Serial.println(dropped);
      Serial.println(F("OSD:IDLE 0"));
      break;
    }
    case CMD_OSD_STATUS:
      if (osdBusy(osdQ)) osdPrintBusy();
      else Serial.println(F("OSD:IDLE 0"));
      break;
    case CMD_OSD_TIMING: {
      OsdResult r = osdSetTiming(osdQ, c.a, c.b);
      if (r == OSD_OK) {
        Serial.print(F("OSD:ACK T "));
        Serial.print(c.a);
        Serial.print(' ');
        Serial.println(c.b);
      } else {
        osdReply(r, F("T"), 0);
      }
      break;
    }
  }
#else
  (void)c;
  (void)now;
  Serial.println(F("OSD:ERR OFF"));
#endif
}

// ===========================================================================
// Czujnik światła I2C (BH1750 / VEML7700), bez zewnętrznych bibliotek
// ===========================================================================
#ifdef FEATURE_LUX
static bool i2cWrite1(uint8_t addr, uint8_t b) {
  Wire.beginTransmission(addr);
  Wire.write(b);
  return Wire.endTransmission() == 0;
}

// Rejestr 16-bit VEML7700: najpierw młodszy bajt.
static bool vemlWrite(uint8_t reg, uint16_t v) {
  Wire.beginTransmission((uint8_t)VEML7700_ADDR);
  Wire.write(reg);
  Wire.write((uint8_t)(v & 0xFF));
  Wire.write((uint8_t)(v >> 8));
  return Wire.endTransmission() == 0;
}

static bool vemlRead(uint8_t reg, uint16_t &v) {
  Wire.beginTransmission((uint8_t)VEML7700_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((uint8_t)VEML7700_ADDR, (uint8_t)2) != 2) return false;
  // Dwa osobne odczyty: w wyrażeniu „read() | read() << 8” kolejność
  // wywołań nie jest w C++ określona.
  uint8_t lo = (uint8_t)Wire.read();
  uint8_t hi = (uint8_t)Wire.read();
  v = (uint16_t)(((uint16_t)hi << 8) | lo);
  return true;
}

// BH1750: włącz, ustaw MTreg, tryb ciągły High-Res. Każdy bajt musi dostać ACK.
static bool bhConfigure(uint8_t addr, uint8_t mt) {
  return i2cWrite1(addr, BH1750_CMD_POWER_ON)
      && i2cWrite1(addr, bh1750MtHighCmd(mt))
      && i2cWrite1(addr, bh1750MtLowCmd(mt))
      && i2cWrite1(addr, BH1750_CMD_CONT_HRES);
}

static bool bhRead(uint8_t addr, uint16_t &v) {
  if (Wire.requestFrom(addr, (uint8_t)2) != 2) return false;
  uint8_t hi = (uint8_t)Wire.read();   // BH1750: najpierw starszy bajt
  uint8_t lo = (uint8_t)Wire.read();
  v = (uint16_t)(((uint16_t)hi << 8) | lo);
  return true;
}

static void luxPrintSensor() {
  Serial.print(F("LUXSENS:"));
  if (luxChip == LUX_NONE) {
    Serial.println(F("NONE"));
    return;
  }
  Serial.print(luxChip == LUX_BH1750 ? F("BH1750@0x") : F("VEML7700@0x"));
  Serial.println(luxAddr, HEX);
}

// Kolejno: BH1750 pod 0x23, BH1750 pod 0x5C, VEML7700 pod 0x10 (po ID).
// LUXSENS: wypisuje przy starcie (announce) i przy ZMIANIE wyniku — brak
// czujnika nie sypie „LUXSENS:NONE” co 10 s (i nie czeka na port USB).
bool luxDetect(uint32_t now, bool announce) {
  Wire.clearWireTimeoutFlag();
  uint8_t before = luxChip;
  static const uint8_t BH_ADDRS[2] = {BH1750_ADDR_LOW, BH1750_ADDR_HIGH};
  luxChip = LUX_NONE;
  for (uint8_t i = 0; i < 2 && luxChip == LUX_NONE; i++) {
    if (bhConfigure(BH_ADDRS[i], BH1750_MT_DEFAULT)) {
      luxChip = LUX_BH1750;
      luxAddr = BH_ADDRS[i];
      luxMt = BH1750_MT_DEFAULT;
    }
  }
  if (luxChip == LUX_NONE) {
    uint16_t id = 0;
    if (vemlRead(VEML7700_REG_ID, id) && (id & 0xFF) == VEML7700_ID_LOW
        && vemlWrite(VEML7700_REG_CONF, vemlConfigWord(VEML_STEP_START))) {
      luxChip = LUX_VEML7700;
      luxAddr = VEML7700_ADDR;
      luxStep = VEML_STEP_START;
    }
  }
  luxFails = 0;
  luxHave = false;
  // Pierwszy pomiar trwa do ~180 ms (BH1750) / 100 ms + rozruch (VEML).
  luxSkip = 1;
  luxNextReadAt = now + LUX_READ_MS;
  luxNextRefreshAt = now + LUX_REFRESH_MS;
  luxNextDetectAt = now + LUX_DETECT_MS;
  if (announce || (luxChip != before && txRoom(24))) luxPrintSensor();
  return luxChip != LUX_NONE;
}

// Ponowny zapis bieżącej konfiguracji (zmiana zakresu albo odświeżenie).
static bool luxApplyRange() {
  if (luxChip == LUX_BH1750) return bhConfigure(luxAddr, luxMt);
  if (luxChip == LUX_VEML7700) return vemlWrite(VEML7700_REG_CONF, vemlConfigWord(luxStep));
  return false;
}

static void luxFail(uint32_t now) {
  Wire.clearWireTimeoutFlag();
  if (++luxFails >= LUX_MAX_FAILS) {
    luxChip = LUX_NONE;
    luxHave = false;
    luxNextDetectAt = now + LUX_DETECT_MS;
    if (txRoom(24)) luxPrintSensor();  // LUXSENS:NONE — host przestaje ufać LUX
                                       // (i tak przestaje po 10 s bez LUX:)
  }
}

void luxService(uint32_t now) {
#ifdef FEATURE_OSD
  // W trakcie NACIŚNIĘCIA OSD żadnego I2C: zawieszona magistrala (do 4 × 25 ms
  // przy wykrywaniu) wydłużyłaby naciśnięcie i mogła włączyć auto-repeat
  // płytki. W przerwie między naciśnięciami wolno — dłuższa przerwa niczego
  // nie psuje, a LUX: nie zamiera na całą serię (64 kroki = 12,8 s).
  // Przytrzymanie (OSD HOLD) trwa sekundy i jest „do oporu” — tu I2C wolno.
  if (osdPressTimed(osdQ)) return;
#endif
  if (luxChip == LUX_NONE) {
    if ((int32_t)(now - luxNextDetectAt) >= 0) luxDetect(now, false);
    return;
  }
  if ((int32_t)(now - luxNextReadAt) < 0) return;
  luxNextReadAt = now + LUX_READ_MS;

  if ((int32_t)(now - luxNextRefreshAt) >= 0) {
    luxNextRefreshAt = now + LUX_REFRESH_MS;
    if (!luxApplyRange()) {
      luxFail(now);
      return;
    }
    luxSkip = 1;                     // BH1750 zaczyna pomiar od nowa
    return;
  }

  uint16_t raw = 0;
  bool ok = luxChip == LUX_BH1750 ? bhRead(luxAddr, raw)
                                  : vemlRead(VEML7700_REG_ALS, raw);
  if (!ok) {
    luxFail(now);
    return;
  }
  luxFails = 0;
  if (luxSkip > 0) {                 // odczyt jeszcze ze starego zakresu
    luxSkip--;
    return;
  }

  float lux;
  bool rangeChanged = false;
  // Przycięty odczyt (65535 na czułym zakresie, np. noc → pełne słońce):
  // prawdziwe natężenie nieznane — nie raportujemy go, tylko od razu
  // przełączamy na najmniej czuły zakres (lux_logic.h).
  bool clipped = luxChip == LUX_BH1750 ? bh1750Clipped(raw, luxMt)
                                       : vemlClipped(raw, luxStep);
  if (luxChip == LUX_BH1750) {
    lux = bh1750Lux(raw, luxMt);
    uint8_t mt = bh1750NextMt(raw, luxMt);
    rangeChanged = mt != luxMt;
    luxMt = mt;
  } else {
    lux = vemlLux(raw, luxStep);
    uint8_t st = vemlNextStep(raw, luxStep);
    rangeChanged = st != luxStep;
    luxStep = st;
  }
  if (rangeChanged) {
    // Odczyt powyżej był jeszcze w starym zakresie (i jest poprawny); dwa
    // następne mogą mieszać zakresy (BH1750 przy MT 254 mierzy do ~660 ms).
    if (!luxApplyRange()) {
      luxFail(now);
      return;
    }
    luxSkip = 2;
  }
  luxRaw = raw;
  if (clipped) return;               // ta próbka nic nie mówi
  luxValue = luxClamp(lux);
  luxHave = true;
  if (luxShouldReport(luxRep, luxValue, now)) {
    char line[TELEMETRY_LINE_MAX];
    // Pominięta (port nie odbiera) → bez luxMarkReported: spróbujemy znowu
    // przy następnym odczycie.
    if (txLine(line, fmtLuxLine(line, sizeof(line), luxValue))) {
      luxMarkReported(luxRep, luxValue, now);
    }
  }
}

void luxStatus() {
  luxPrintSensor();
  if (luxChip == LUX_NONE) {
    Serial.println(F("LUX: brak czujnika na D2/D3 - sprawdz VCC/GND/SDA/SCL; ponawiam co 10 s"));
    return;
  }
  Serial.print(F("LUX: zakres "));
  if (luxChip == LUX_BH1750) {
    Serial.print(F("MTreg="));
    Serial.print(luxMt);
  } else {
    Serial.print(F("krok="));
    Serial.print(luxStep);
    Serial.print(F(" ("));
    Serial.print(vemlResolution(luxStep), 4);
    Serial.print(F(" lx/j)"));
  }
  Serial.print(F(", raw="));
  Serial.print(luxRaw);
  Serial.print(F(", lx="));
  if (luxHave) Serial.print(luxValue, 1);
  else Serial.print(F("(jeszcze brak)"));
  bool sat = luxChip == LUX_BH1750 ? bh1750Saturated(luxRaw, luxMt)
                                   : vemlSaturated(luxRaw, luxStep);
  if (luxHave && sat) Serial.print(F(" NASYCENIE (wiecej niz pokazuje)"));
  Serial.println();
}
#endif  // FEATURE_LUX

// ===========================================================================
// Podgląd wskaźników (zegary zostają): A3 paliwo, A10 temperatura, A9 zasil.
// ===========================================================================
#ifdef FEATURE_GAUGES
void gaugeService(uint32_t now) {
  if ((int32_t)(now - gaugeNextSampleAt) >= 0) {
    gaugeNextSampleAt = now + GAUGE_SAMPLE_MS;
    switch (gaugeNextCh) {
      case 0: gaugePush(gaugeFuel, (uint16_t)adcStable(GAUGE_FUEL_PIN)); break;
      case 1: gaugePush(gaugeTemp, (uint16_t)adcStable(GAUGE_TEMP_PIN)); break;
      default: gaugePush(gaugeSupply, (uint16_t)adcStable(GAUGE_SUPPLY_PIN)); break;
    }
    gaugeNextCh = (uint8_t)((gaugeNextCh + 1) % 3);
  }
  if ((int32_t)(now - gaugeNextReportAt) >= 0) {
    gaugeNextReportAt = now + GAUGE_REPORT_MS;
    uint16_t f, t, v;
    if (gaugeMedian(gaugeFuel, f) && gaugeMedian(gaugeTemp, t)
        && gaugeMedian(gaugeSupply, v)) {
      // Jedna linia, jeden Serial.write — albo nic (telemetry_fmt.h).
      char line[TELEMETRY_LINE_MAX];
      txLine(line, fmtGaugeLine(line, sizeof(line), f, t, v));
    }
  }
}

static void gaugePrintOne(const __FlashStringHelper *name, const GaugeRing &g) {
  uint16_t m;
  Serial.print(F("GAUGE: "));
  Serial.print(name);
  if (!gaugeMedian(g, m)) {
    Serial.println(F(" (jeszcze brak probek)"));
    return;
  }
  Serial.print(F(" ADC="));
  Serial.print(m);
  Serial.print(F(" ~"));
  Serial.print(gaugeCarMillivolts(m, GAUGE_VCC_MV));
  Serial.print(F(" mV na przewodzie (przy 5,00 V USB)"));
  // ADC >= 1020: napięcie na pinie >= odniesienia — wartość i stosunki do
  // niej są bezużyteczne (zły dzielnik, USB mocno poniżej 5 V, usterka).
  if (gaugeSaturated(m)) Serial.print(F(" NASYCONY - sprawdz dzielnik 100k/33k"));
  Serial.println();
}

void gaugeStatus() {
  gaugePrintOne(F("paliwo (A3)"), gaugeFuel);
  gaugePrintOne(F("temperatura (A10)"), gaugeTemp);
  gaugePrintOne(F("zasilanie wskaznikow (A9)"), gaugeSupply);
}
#endif  // FEATURE_GAUGES

// ===========================================================================
// Polecenia z portu szeregowego
// ===========================================================================
void flushSerialInput() {
  uint16_t n = 0;
  while (Serial.available() > 0 && n < 1024) {
    Serial.read();
    n++;
  }
  lineInit(cmdReader);
  if (n > 0) {
    Serial.print(F("CMD: odrzucono "));
    Serial.print(n);
    Serial.println(F(" bajtow przyslanych w trakcie kalibracji"));
  }
}

void serialService(uint32_t now) {
  uint8_t budget = SERIAL_BYTES_PER_LOOP;
  while (budget-- > 0 && Serial.available() > 0) {
    int ch = Serial.read();
    if (ch < 0) break;
    LineStatus st = lineFeed(cmdReader, ch);
    if (st == LINE_NONE) continue;
    if (!rateAllow(cmdRate, now)) {
      if (!cmdRate.warned) {
        cmdRate.warned = true;
        Serial.println(F("ERR:RATE"));
      }
      continue;
    }
    if (st == LINE_TOO_LONG) {
      Serial.println(F("ERR:LONG"));
      continue;
    }
    if (st == LINE_BAD) {
      Serial.println(F("ERR:CHAR"));
      continue;
    }
    Command c;
    if (!cmdParse(cmdReader.buf, c)) {
      Serial.println(c.error == CMD_ERR_ARG ? F("ERR:ARG") : F("ERR:CMD"));
      continue;
    }
    runCommand(c, now);
    if (c.type == CMD_CAL || c.type == CMD_CAL2) return;   // bufor już wyczyszczony
    now = millis();
  }
}

void startDiag(uint8_t pin, bool second) {
  diagPin = pin;
  diagSecond = second;
  diagLeft = DIAG_SAMPLES;
  diagNextAt = millis();
}

void diagService(uint32_t now) {
  if (diagLeft == 0 || (int32_t)(now - diagNextAt) < 0) return;
  diagNextAt = now + DIAG_INTERVAL_MS;
  diagLeft--;
  if (!txRoom(16)) return;           // podgląd best-effort, jak telemetria
  Serial.print(diagSecond ? F("ADC2: ") : F("ADC: "));
  Serial.println(adcStable(diagPin));
}

void runCommand(const Command &c, uint32_t now) {
  switch (c.type) {
    case CMD_HELP: printHelp(); break;
    case CMD_VER:  printVersion(); break;
#ifdef FEATURE_SWC
    case CMD_VAL:   printPodValues(swcPod); break;
    case CMD_ADC:   startDiag(SWC_PIN1, false); break;
    case CMD_CAL:   calibratePod(swcPod); break;
    case CMD_RESET: resetPod(swcPod); break;
#else
    case CMD_VAL: case CMD_ADC: case CMD_CAL: case CMD_RESET: replyOff(); break;
#endif
#ifdef FEATURE_PANEL
    case CMD_VAL2:   printPodValues(panelPod); break;
    case CMD_ADC2:   startDiag(SWC_PIN2, true); break;
    case CMD_CAL2:   calibratePod(panelPod); break;
    case CMD_RESET2: resetPod(panelPod); break;
#else
    case CMD_VAL2: case CMD_ADC2: case CMD_CAL2: case CMD_RESET2: replyOff(); break;
#endif
#ifdef FEATURE_LUX
    case CMD_LUX: luxStatus(); break;
#else
    case CMD_LUX: replyOff(); break;
#endif
#ifdef FEATURE_GAUGES
    case CMD_GAUGE: gaugeStatus(); break;
#else
    case CMD_GAUGE: replyOff(); break;
#endif
    case CMD_OSD_UP: case CMD_OSD_DN: case CMD_OSD_STOP: case CMD_OSD_STATUS:
    case CMD_OSD_TEST: case CMD_OSD_TIMING: case CMD_OSD_PWR:
      osdCommand(c, now);
      break;
    default:
      Serial.println(F("ERR:CMD"));
      break;
  }
}

void printVersion() {
  Serial.println(F("BCM v" FW_VERSION " Input Controller ready"));
  Serial.print(F("FEAT:"));
#ifdef FEATURE_SWC
  Serial.print(F(" SWC"));
#endif
#ifdef FEATURE_PANEL
  Serial.print(F(" PANEL"));
#endif
#ifdef FEATURE_STALK
  Serial.print(F(" STALK"));
#endif
#ifdef FEATURE_OSD
  Serial.print(F(" OSD"));
#ifdef OSD_SWAP_KEYS
  Serial.print(F("(SWAP)"));
#endif
  Serial.print(F(" OSD_HOLD"));      // host: wolno wysłać OSD HOLD
#endif
#ifdef FEATURE_OSD_POWER
  Serial.print(F(" OSD_POWER"));
#endif
#ifdef FEATURE_LUX
  Serial.print(F(" LUX"));
#endif
#ifdef FEATURE_GAUGES
  Serial.print(F(" GAUGES"));
#endif
#ifdef FEATURE_REVERSE
  Serial.print(F(" REVERSE"));
#endif
#ifdef FEATURE_LIGHT
  Serial.print(F(" LIGHT"));
#endif
#ifdef FEATURE_ENCODER
  Serial.print(F(" ENCODER"));
#endif
#ifdef FEATURE_BUTTONS
  Serial.print(F(" BUTTONS"));
#endif
#ifdef FEATURE_MUSIC
  Serial.print(F(" MUSIC"));
#endif
  Serial.println();
}

void printHelp() {
  Serial.println(F("Polecenia (115200, Enter na koncu):"));
  Serial.println(F("  HELP / ?        ta lista;  VER?  wersja i funkcje"));
  Serial.println(F("  VAL / VAL2      progi drabinki nr 1 (A0) / nr 2 (A6)"));
  Serial.println(F("  ADC / ADC2      5 s surowego ADC A0 / A6"));
  Serial.println(F("  CAL / CAL2      kalibracja drabinki nr 1 / nr 2 (EEPROM)"));
  Serial.println(F("  RESET / RESET2  skasuj kalibracje -> tabela R_OHM"));
  Serial.println(F("  LUX?            czujnik swiatla (typ, zakres, lx)"));
  Serial.println(F("  GAUGE?          wskazniki paliwa / temperatury / zasilania"));
  Serial.println(F("  OSD UP [n]      n x jasniej (1..64);  OSD DN [n]  n x ciemniej"));
  Serial.println(F("  OSD HOLD UP|DN <ms>  trzymaj przycisk (500..20000)"));
  Serial.println(F("  OSD TEST        menu, ciemniej, jasniej;  OSD STOP;  OSD?"));
  Serial.println(F("  OSD T <p> <g>   czas nacisniecia / przerwy ms (30..500 / 50..2000)"));
  Serial.println(F("  OSD PWR         przycisk Power (tylko FEATURE_OSD_POWER)"));
}

#ifdef FEATURE_ENCODER
void readEncoder() {
  int clkState = digitalRead(ENC_CLK);
  int dtState = digitalRead(ENC_DT);

  if (clkState != lastCLK) {
    if (dtState != clkState) {
      encoderPos++;
    } else {
      encoderPos--;
    }
    lastCLK = clkState;
  }
}
#endif  // FEATURE_ENCODER
