/*
 * BCM — sterownik foteli: grzanie i wentylacja (Arduino Nano, ATmega328P)
 *
 * Osobna płytka: Nano #1 i sensor hub nie mają już wolnych wyjść PWM,
 * a grzanie nie powinno zależeć od firmware'u, który robi coś innego.
 * Podłączenie, części i pierwsze uruchomienie: docs/FOTELE.md.
 *
 * --- Mapa pinów (zajęte są wszystkie) ---
 *   Każdy fotel ma dwa niezależne wentylatory: oparcie i siedzisko.
 *                     L oparcie  L siedzisko  P oparcie  P siedzisko
 *   PWM 25 kHz        D9         D10          D3         D5     → bramka 2N7002 (odwraca)
 *   zasilanie         D8         D11          D12        D13    (wysoki = włączone; 10 kΩ do GND)
 *   tacho             A3         A4           A5         D2     (otwarty kolektor, pull-up wewn.)
 *
 *   D4   przekaźnik NADRZĘDNY mat (moduł aktywny stanem niskim)
 *   D6   klucz mocy maty L     (stan wysoki = grzeje; 10 kΩ do GND!)
 *   D7   klucz mocy maty P     (jak wyżej)
 *   A0   NTC 10k maty L        (5V─10k─┬─A0, NTC od A0 do GND)
 *   A1   NTC 10k maty P
 *   A2   +12 V mat za bezpiecznikiem (100k / 27k, 100 nF do GND)
 *   D13 to też dioda na płytce: miga chwilę po resecie, więc wentylator
 *   siedziska P może wtedy drgnąć. Dlatego nie ma tam niczego od grzania.
 *
 * --- Czas ---
 *   Cztery niezależne PWM 25 kHz wymagają trzech timerów, także Timer0, na
 *   którym Arduino liczy millis(). Dlatego w tym szkicu NIE DZIAŁAJĄ millis(),
 *   micros(), delay() ani analogWrite(); czas daje nowMs() z Timer2.
 *
 * --- Protokół (115200 8N1, linie zakończone '\n') ---
 *   BCM → Nano:
 *     PING                      → PONG:SEAT,1
 *     SET:<gL>,<oL>,<sL>,<gP>,<oP>,<sP>
 *                               g = grzanie 0..3, o / s = nawiew oparcia /
 *                               siedziska 0..100 %; co 1 s.
 *                               Cisza 5 s = wszystko wyłączone.
 *   Nano → BCM:
 *     READY:SEAT,1              po starcie
 *     ST:<L|P>,<stopień>,<moc %>,<temp ×0,1 °C albo ->,<oparcie %>,<siedzisko %>,
 *        <obr/min oparcia>,<obr/min siedziska>,<błąd>
 *     VB:<mV>
 *     ERR                       nieczytelne polecenie
 */

#include <avr/wdt.h>
#include <math.h>

#include "seat_logic.h"

#define PIN_RELAY    4
#define PIN_HEAT_L   6
#define PIN_HEAT_R   7
#define PIN_NTC_L    A0
#define PIN_NTC_R    A1
#define PIN_VBAT     A2

#define RELAY_ON  LOW
#define RELAY_OFF HIGH

// NTC 10 kΩ, B 3950, z rezystorem 10 kΩ do 5 V. Pomiar jest stosunkowy
// (to samo 5 V zasila dzielnik i przetwornik), więc spadek na USB nie szkodzi.
#define NTC_BETA 3950.0f

// Napięcie wzorcowe przetwornika. Przy zasilaniu z USB pin 5V Nano ma zwykle
// 4,6-4,8 V (dioda na płytce). Zmierz multimetrem między 5V a GND i wpisz, bo
// od tego zależy ochrona akumulatora:
//   make -C arduino seat_controller-upload PORT=... SEAT_VCC_MV=4650
#ifndef SEAT_VCC_MV
#define SEAT_VCC_MV 4700
#endif
#if SEAT_VCC_MV < 4000 || SEAT_VCC_MV > 5500
#error "SEAT_VCC_MV: oczekiwane 4000..5500 mV"
#endif
#define VBAT_R1_K 100UL
#define VBAT_R2_K 27UL

#define TICK_MS   100UL
#define REPORT_MS 1000UL
#define FAN_TOP16 320      // Timer1, korekcja fazy: 16 MHz / (2 * 320) = 25 kHz
#define FAN_TOP8  79       // Timer0 i Timer2, szybki PWM: 16 MHz / 8 / 80 = 25 kHz

static const uint8_t HEAT_PIN[2]   = {PIN_HEAT_L, PIN_HEAT_R};
// Wentylatory: [fotel][strefa], strefa 0 = oparcie, 1 = siedzisko.
static const uint8_t FANPWM_PIN[2][ZONES] = {{9, 10}, {3, 5}};
static const uint8_t FANPWR_PIN[2][ZONES] = {{8, 11}, {12, 13}};
static const uint8_t TACH_PIN[2][ZONES]   = {{A3, A4}, {A5, 2}};
static const uint8_t NTC_PIN[2]    = {PIN_NTC_L, PIN_NTC_R};

Controller ctl;
bool     sensorOk[2];
int16_t  tempDc[2];
uint16_t rpm[2][ZONES];
uint16_t vbatMv = 0;
uint32_t lastTick = 0, lastReport = 0;

// Kolejność: L oparcie, L siedzisko, P oparcie, P siedzisko.
volatile uint16_t tachCount[4];
volatile uint16_t tachLast[4];

char lineBuf[40];
uint8_t lineLen = 0;
bool lineBad = false;

// --- Czas: przepełnienie Timer2 co 40 µs ------------------------------------
volatile uint16_t ticks40us = 0;
volatile uint32_t clockMs = 0;
ISR(TIMER2_OVF_vect) {
  static uint8_t part = 0;
  ticks40us++;
  if (++part == 25) { part = 0; clockMs++; }
}

static uint32_t nowMs() {
  uint8_t sreg = SREG;
  cli();
  uint32_t t = clockMs;
  SREG = sreg;
  return t;
}

// --- Tacho: 2 impulsy na obrót; zakłócenia krótsze niż 320 µs pomijane ------
// Przerwania zmiany stanu, liczone tylko zbocza w dół.
static void tachPulse(uint8_t i) {
  uint16_t t = ticks40us;
  if ((uint16_t)(t - tachLast[i]) >= 8) { tachCount[i]++; tachLast[i] = t; }
}
ISR(PCINT1_vect) {
  static uint8_t was = 0xFF;
  uint8_t is = PINC, fell = was & ~is;
  was = is;
  if (fell & _BV(PC3)) tachPulse(0);
  if (fell & _BV(PC4)) tachPulse(1);
  if (fell & _BV(PC5)) tachPulse(2);
}
ISR(PCINT2_vect) {
  if (!(PIND & _BV(PD2))) tachPulse(3);
}

// --- Wyjścia ----------------------------------------------------------------
// Wentylator ma własny pull-up na przewodzie PWM, a tranzystor ściąga go do
// masy: przewodzi przez (100 - pct) % czasu, stąd odwrócenie.
static void setFan(uint8_t seat, uint8_t zone, uint8_t pct) {
  uint8_t low = 100 - pct;
  if (seat == 0) {
    uint16_t v = (uint16_t)((uint32_t)low * FAN_TOP16 / 100);
    if (zone == 0) OCR1A = v; else OCR1B = v;
  } else {
    // Szybki PWM przy zerze nadal daje szpilkę, więc 0 % = odpięte od timera
    // (rejestr portu trzyma wtedy stan niski).
    uint8_t v = (uint8_t)((uint16_t)low * (FAN_TOP8 + 1) / 100);
    if (zone == 0) {
      if (v) { OCR2B = v - 1; TCCR2A |= _BV(COM2B1); } else TCCR2A &= ~_BV(COM2B1);
    } else {
      if (v) { OCR0B = v - 1; TCCR0A |= _BV(COM0B1); } else TCCR0A &= ~_BV(COM0B1);
    }
  }
  digitalWrite(FANPWR_PIN[seat][zone], pct > 0 ? HIGH : LOW);
}

static void setupTimers() {
  TIMSK0 = 0;   // koniec millis() — patrz „Czas" w nagłówku
  // Timer1: korekcja fazy, TOP = ICR1, wyjścia OC1A (D9) i OC1B (D10).
  ICR1 = FAN_TOP16;
  OCR1A = OCR1B = FAN_TOP16;
  TCCR1A = _BV(COM1A1) | _BV(COM1B1) | _BV(WGM11);
  TCCR1B = _BV(WGM13) | _BV(CS10);
  // Timer2 i Timer0: szybki PWM, TOP = OCRxA, wyjścia OC2B (D3) i OC0B (D5).
  OCR2A = OCR0A = FAN_TOP8;
  TCCR2A = _BV(WGM21) | _BV(WGM20);
  TCCR2B = _BV(WGM22) | _BV(CS21);
  TCCR0A = _BV(WGM01) | _BV(WGM00);
  TCCR0B = _BV(WGM02) | _BV(CS01);
  TIMSK2 = _BV(TOIE2);
}

// Kolejność: przekaźnik zamyka się PRZED kluczem i otwiera PO nim, więc jego
// styki nie przerywają prądu maty.
static void applyHeat(uint32_t now) {
  static bool relayWas = false;
  static uint32_t relayAt = 0;
  if (!ctl.relay) {
    digitalWrite(PIN_HEAT_L, LOW);
    digitalWrite(PIN_HEAT_R, LOW);
    if (relayWas) { relayWas = false; relayAt = now; }
    if (now - relayAt >= 20) digitalWrite(PIN_RELAY, RELAY_OFF);
    return;
  }
  digitalWrite(PIN_RELAY, RELAY_ON);
  if (!relayWas) { relayWas = true; relayAt = now; }
  bool settled = now - relayAt >= 50;
  for (uint8_t i = 0; i < 2; i++)
    digitalWrite(HEAT_PIN[i], settled && slow_pwm_on(now, ctl.seat[i].heat_duty, i) ? HIGH : LOW);
}

// --- Pomiary ----------------------------------------------------------------
static uint16_t readAdc(uint8_t pin) {
  analogRead(pin);                       // przełącz multiplekser, odrzuć
  uint16_t sum = 0;
  for (uint8_t i = 0; i < 8; i++) sum += analogRead(pin);
  return sum / 8;
}

static void readSensors() {
  for (uint8_t i = 0; i < 2; i++) {
    uint16_t a = readAdc(NTC_PIN[i]);
    sensorOk[i] = a >= NTC_ADC_MIN && a <= NTC_ADC_MAX;
    if (!sensorOk[i]) continue;
    float ratio = (float)a / (1023.0f - (float)a);          // R_ntc / 10k
    float k = 1.0f / (1.0f / 298.15f + log(ratio) / NTC_BETA);
    tempDc[i] = (int16_t)lround((k - 273.15f) * 10.0f);
  }
  uint32_t mv = (uint32_t)readAdc(PIN_VBAT) * SEAT_VCC_MV / 1023UL;
  vbatMv = (uint16_t)(mv * (VBAT_R1_K + VBAT_R2_K) / VBAT_R2_K);
}

// --- Port szeregowy ---------------------------------------------------------
static void handleLine(uint32_t now) {
  Request r;
  if (!strcmp(lineBuf, "PING")) Serial.println(F("PONG:SEAT,1"));
  else if (parse_set(lineBuf, &r)) ctl.command(now, r);
  else Serial.println(F("ERR"));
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
      lineBad = true;                    // za długa: odrzuć całą, nie ogon
    }
  }
}

static void report() {
  for (uint8_t i = 0; i < 2; i++) {
    const Seat& s = ctl.seat[i];
    Serial.print(F("ST:"));
    Serial.print(i ? 'P' : 'L');
    Serial.print(','); Serial.print(s.heat_level);
    Serial.print(','); Serial.print(s.heat_duty);
    Serial.print(',');
    if (sensorOk[i]) Serial.print(tempDc[i]); else Serial.print('-');
    for (uint8_t z = 0; z < ZONES; z++) { Serial.print(','); Serial.print(s.fan[z].pct); }
    for (uint8_t z = 0; z < ZONES; z++) { Serial.print(','); Serial.print(rpm[i][z]); }
    Serial.print(','); Serial.println(fault_name(s.fault(ctl.volt.low)));
  }
  Serial.print(F("VB:"));
  Serial.println(vbatMv);
}

void setup() {
  // Najpierw poziom, potem kierunek: żadne wyjście nie mignie przy starcie.
  digitalWrite(PIN_RELAY, RELAY_OFF);
  pinMode(PIN_RELAY, OUTPUT);
  for (uint8_t i = 0; i < 2; i++) {
    digitalWrite(HEAT_PIN[i], LOW);
    pinMode(HEAT_PIN[i], OUTPUT);
    for (uint8_t z = 0; z < ZONES; z++) {
      digitalWrite(FANPWR_PIN[i][z], LOW);
      pinMode(FANPWR_PIN[i][z], OUTPUT);
      digitalWrite(FANPWM_PIN[i][z], LOW);
      pinMode(FANPWM_PIN[i][z], OUTPUT);
      pinMode(TACH_PIN[i][z], INPUT_PULLUP);
    }
  }
  setupTimers();   // po digitalWrite: ono odpina wyjście od timera

  PCMSK1 = _BV(PCINT11) | _BV(PCINT12) | _BV(PCINT13);   // A3, A4, A5
  PCMSK2 = _BV(PCINT18);                                 // D2
  PCICR |= _BV(PCIE1) | _BV(PCIE2);

  ctl.reset();
  Serial.begin(115200);
  Serial.println(F("READY:SEAT,1"));
  wdt_enable(WDTO_2S);   // zawieszenie = reset = wszystkie wyjścia wyłączone
}

void loop() {
  wdt_reset();
  uint32_t now = nowMs();
  readSerial(now);

  if (now - lastTick >= TICK_MS) {
    lastTick = now;
    readSensors();
    ctl.update(now, sensorOk, tempDc, vbatMv, rpm);
    for (uint8_t i = 0; i < 2; i++)
      for (uint8_t z = 0; z < ZONES; z++) setFan(i, z, ctl.seat[i].fan[z].pct);
  }
  applyHeat(now);

  uint32_t elapsed = now - lastReport;
  if (elapsed >= REPORT_MS) {
    lastReport = now;
    uint16_t n[4];
    noInterrupts();
    for (uint8_t i = 0; i < 4; i++) { n[i] = tachCount[i]; tachCount[i] = 0; }
    interrupts();
    for (uint8_t i = 0; i < 4; i++)
      rpm[i / 2][i % 2] = (uint16_t)((uint32_t)n[i] * 30000UL / elapsed);
    report();
  }
}
