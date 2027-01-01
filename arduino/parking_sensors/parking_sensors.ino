/*
 * BCM — czujniki parkowania (Arduino Nano, ATmega328P)
 *
 * Cztery oryginalne czujniki Alfy (602 376 ...) bez sterownika parkowania.
 * Schemat, test na stole i montaż: docs/CZUJNIKI_PARKOWANIA.md.
 *
 * NIE ŁĄCZ przewodu sygnałowego wprost z Nano: w spoczynku ma napięcie
 * zasilania czujnika (ok. 8 V i więcej). Między nimi są dwa tranzystory
 * NPN na kanał:
 *
 *   czujnik              1       2       3       4
 *   strzał (wyjście)     D2      D3      D4      D5    wysoki = przewód do masy
 *   nasłuch (wejście)    D6      D7      D8      D9    wysoki = przewód w masie
 *
 * D11, A4 i A5 zostają wolne, żeby test dało się zrobić na Nano z przylutowaną
 * sondą DS18B20 i czujnikiem światła.
 *
 * --- Protokół (115200 8N1, linie zakończone '\n') ---
 *   PC → Nano:
 *     PING                 → PONG:PDC,1
 *     CFG:<µs>,<1|2>,<przerwa µs>,<okno µs>   nastawy impulsu → CFG:OK
 *     RUN:1 / RUN:0        mierz / stop; po 3 s bez RUN:1 pomiar sam staje
 *     SCAN:<1..4>          test na stole: różne impulsy na jednym czujniku
 *   Nano → PC:
 *     READY:PDC,1          po starcie
 *     PDC:83,-,E,S         cm | - wolne | E brak odpowiedzi | S zwarcie do masy
 *     NOCFG                RUN bez nastaw: pomiaru nie ma
 *     SCAN ...             wynik testu, tekst do przeczytania
 *     ERR                  nieczytelne polecenie
 */

#include <avr/wdt.h>

#include "parking_logic.h"

// Czas na jeden czujnik. Strzelają kolejno, żeby jeden nie słyszał drugiego;
// 35 ms pozwala wybrzmieć echu z ponad 3 m.
#define SLOT_MS 35UL

static const uint8_t DRIVE_PIN[PDC_CHANNELS] = {2, 3, 4, 5};
static const uint8_t SENSE_PIN[PDC_CHANNELS] = {6, 7, 8, 9};
// Sąsiedzi nie strzelają po sobie.
static const uint8_t ORDER[PDC_CHANNELS] = {0, 2, 1, 3};

// Impulsy próbowane w SCAN: {długość, liczba, przerwa} w µs. Podobny czujnik
// Bosch (3 styki, 8,5 V) rusza po parze impulsów w rytmie 9600 bodów, stąd
// pary 104 µs z przerwą o wielokrotności 104 µs.
static const uint16_t SCAN_SHOTS[][3] PROGMEM = {
  {50, 1, 0}, {100, 1, 0}, {200, 1, 0}, {300, 1, 0}, {500, 1, 0},
  {1000, 1, 0}, {2000, 1, 0},
  {104, 2, 104}, {104, 2, 208}, {104, 2, 312}, {104, 2, 416}, {104, 2, 520},
  {104, 2, 624}, {104, 2, 728}, {104, 2, 832},
  {208, 2, 208}, {312, 2, 312}, {500, 2, 500}
};
#define SCAN_SHOT_COUNT (sizeof(SCAN_SHOTS) / sizeof(SCAN_SHOTS[0]))

PdcConfig cfg = {0, 1, 0, 0};          // 0 = bez nastaw, patrz parking_logic.h
PdcTrace  trace;                       // jeden bufor, kanały idą po kolei
PdcResult results[PDC_CHANNELS];
bool      running = false;
uint32_t  runAt = 0;
uint32_t  slotAt = 0;
uint8_t   slot = 0;

char    lineBuf[32];
uint8_t lineLen = 0;
bool    lineBad = false;

// Przewód w masie → tranzystor nasłuchu zatkany → pull-up daje stan wysoki.
static bool lineLow(uint8_t ch) { return digitalRead(SENSE_PIN[ch]) == HIGH; }

// --- Strzał i nasłuch --------------------------------------------------------
static void listen(uint8_t ch) {
  trace.n = 0;
  trace.overflow = false;
  uint32_t t0 = micros();
  delayMicroseconds(40);               // przewód wraca do góry przez 4,7 kΩ
  bool low = lineLow(ch);
  trace.startLow = low;
  for (;;) {
    uint32_t dt = micros() - t0;
    if (dt >= PDC_WINDOW_US) break;
    bool is = lineLow(ch);
    if (is == low) continue;
    low = is;
    if (trace.n < PDC_MAX_EDGES) trace.at[trace.n++] = (uint16_t)dt;
    else trace.overflow = true;
  }
}

static void shoot(uint8_t ch, uint16_t widthUs, uint8_t pulses, uint16_t gapUs) {
  for (uint8_t i = 0; i < pulses; i++) {
    if (i) delayMicroseconds(gapUs);
    digitalWrite(DRIVE_PIN[ch], HIGH);
    delayMicroseconds(widthUs);
    digitalWrite(DRIVE_PIN[ch], LOW);
  }
  listen(ch);
}

static void printTrace() {
  Serial.print(trace.startLow ? F(" start=masa") : F(" start=gora"));
  if (trace.n == 0) { Serial.println(F(" bez zmian")); return; }
  Serial.print(F(" zmiany[us]:"));
  for (uint8_t i = 0; i < trace.n; i++) {
    Serial.print(pdcEdgeFalls(trace, i) ? F(" v") : F(" ^"));
    Serial.print(trace.at[i]);
  }
  Serial.println(trace.overflow ? F(" ...") : F(""));
}

// Test na stole. Każdy impuls dwa razy: prawdziwa odpowiedź się powtarza.
static void scan(uint8_t ch) {
  Serial.print(F("SCAN czujnik ")); Serial.println(ch + 1);
  listen(ch);
  Serial.print(F("SCAN cisza:")); printTrace();
  for (uint8_t i = 0; i < SCAN_SHOT_COUNT; i++) {
    uint16_t width = pgm_read_word(&SCAN_SHOTS[i][0]);
    uint16_t pulses = pgm_read_word(&SCAN_SHOTS[i][1]);
    uint16_t gap = pgm_read_word(&SCAN_SHOTS[i][2]);
    for (uint8_t k = 0; k < 2; k++) {
      wdt_reset();
      delay(100);                      // czujnik ma wrócić do spoczynku
      shoot(ch, width, (uint8_t)pulses, gap);
      Serial.print(F("SCAN ")); Serial.print(pulses);
      Serial.print('x'); Serial.print(width);
      if (pulses > 1) { Serial.print(F(" przerwa ")); Serial.print(gap); }
      Serial.print(':');
      printTrace();
      Serial.flush();
    }
  }
  Serial.println(F("SCAN koniec"));
}

// --- Port szeregowy ----------------------------------------------------------
static void handleLine(uint32_t now) {
  uint8_t ch;
  if (!strcmp(lineBuf, "PING")) {
    Serial.println(F("PONG:PDC,1"));
  } else if (!strcmp(lineBuf, "RUN:1")) {
    if (cfg.widthUs == 0) { Serial.println(F("NOCFG")); return; }
    if (!running) { running = true; slot = 0; slotAt = now - SLOT_MS; }
    runAt = now;
  } else if (!strcmp(lineBuf, "RUN:0")) {
    running = false;
  } else if (pdcParseCfg(lineBuf, &cfg)) {
    Serial.println(F("CFG:OK"));
  } else if ((ch = pdcParseScan(lineBuf)) != 255) {
    running = false;
    scan(ch);
  } else {
    Serial.println(F("ERR"));
  }
}

static void readSerial(uint32_t now) {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      lineBuf[lineLen] = '\0';
      if (lineBad) Serial.println(F("ERR"));
      else if (lineLen) handleLine(now);
      lineLen = 0;
      lineBad = false;
    } else if (lineLen < sizeof(lineBuf) - 1) {
      lineBuf[lineLen++] = c;
    } else {
      lineBad = true;                  // za długa: odrzuć całą, nie ogon
    }
  }
}

static void report() {
  Serial.print(F("PDC:"));
  for (uint8_t i = 0; i < PDC_CHANNELS; i++) {
    if (i) Serial.print(',');
    switch (results[i].kind) {
      case PDC_CM:    Serial.print(results[i].cm); break;
      case PDC_CLEAR: Serial.print('-'); break;
      case PDC_STUCK: Serial.print('S'); break;
      default:        Serial.print('E'); break;
    }
  }
  Serial.println();
}

void setup() {
  for (uint8_t i = 0; i < PDC_CHANNELS; i++) {
    digitalWrite(DRIVE_PIN[i], LOW);   // najpierw poziom, potem kierunek
    pinMode(DRIVE_PIN[i], OUTPUT);
    pinMode(SENSE_PIN[i], INPUT_PULLUP);
  }
  Serial.begin(115200);
  Serial.println(F("READY:PDC,1"));
  wdt_enable(WDTO_2S);                 // zawieszenie = reset = przewody puszczone
}

void loop() {
  wdt_reset();
  uint32_t now = millis();
  readSerial(now);
  now = millis();                      // SCAN trwa kilka sekund

  if (running && now - runAt > PDC_RUN_KEEP_MS) running = false;
  if (!running || now - slotAt < SLOT_MS) return;
  slotAt = now;
  uint8_t ch = ORDER[slot];
  shoot(ch, cfg.widthUs, cfg.pulses, cfg.gapUs);
  results[ch] = pdcEvaluate(trace, cfg.blankUs);
  if (++slot == PDC_CHANNELS) { slot = 0; report(); }
}
