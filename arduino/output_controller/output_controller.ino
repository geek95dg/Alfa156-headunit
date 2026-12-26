/*
 * BCM v8.7 — Always-On Output Controller (Arduino Nano, ATmega328P)
 *
 * Domain A controller. Powered continuously from the 12 V battery buffer
 * (4-6 x SLA 5 Ah in parallel, ~20-30 Ah total). Runs regardless of M910q
 * (BCM) state. Handles the always-on subsystem:
 *
 *   - 4-window remote control via a 2nd 433 MHz keyfob (hold-to-move)
 *   - BLE-proximity-gated trunk release (HM-10 + known tag MAC)
 *   - Backlight PWM for the 7" and 4.3" displays (only relevant when BCM up)
 *
 * The Nano does NOT replace the OEM central lock — the original Alfa 156
 * lock system is left untouched. RF keyfob learning for OEM lock copy is
 * gone; the 433 MHz path now serves only the secondary window remote.
 *
 * --- Pin map ---
 *   D2  433 MHz RXB6 data        (RCSwitch on INT 0)
 *   D3  HM-10 BLE RX  (Nano TX → HM-10 RX, SoftwareSerial TX)
 *   D4  HM-10 BLE TX  (HM-10 TX → Nano RX, SoftwareSerial RX)
 *   D5  Trunk relay              (200 ms pulse on BLE-confirmed button press)
 *   D6  Trunk button input       (internal pull-up, momentary to GND)
 *   D7  Front-Left  Up   relay
 *   D8  Front-Left  Down relay
 *   D9  Backlight LARGE (7")     (Timer1 PWM ~490 Hz, drives display M_PWM)
 *   D10 Backlight SMALL (4.3")   (Timer1 PWM ~490 Hz, drives display M_PWM)
 *   D11 Front-Right Up   relay
 *   D12 Front-Right Down relay
 *   D13 Status LED (on-board)
 *   A0  Rear-Left   Up   relay
 *   A1  Rear-Left   Down relay
 *   A2  Rear-Right  Up   relay
 *   A3  Rear-Right  Down relay
 *   A4  reserved (I2C SDA, future expansion)
 *   A5  reserved (I2C SCL, future expansion)
 *
 * --- JSON command protocol (BCM → Nano, 9600 baud, '\n' terminated) ---
 *   {"cmd":"backlight","display":"large","brightness":80}
 *   {"cmd":"backlight","display":"small","brightness":60}
 *   {"cmd":"backlight","display":"both","brightness":0}     standby/off
 *   {"cmd":"ping"}                                          → {"event":"pong"}
 *   {"cmd":"status"}                                        → full state dump
 *   {"cmd":"learn_window","slot":"FL_UP"}                   capture next RF code
 *                       slot ∈ FL_UP|FL_DOWN|FR_UP|FR_DOWN|
 *                              RL_UP|RL_DOWN|RR_UP|RR_DOWN
 *   {"cmd":"learn_ble"}                                     scan, store strongest
 *   {"cmd":"set_ble_mac","mac":"001122334455"}              explicit set
 *                       12 hex digits; all-00 / all-FF is rejected
 *   {"cmd":"set_ble_rssi","threshold":-80}                  -120..-20 dBm
 *   {"cmd":"set_policy","window_down_needs_tag":true,"trunk_ble":true}
 *                       either key may be omitted; stored in EEPROM
 *   {"cmd":"clear"}                                         wipe EEPROM, factory
 *
 * --- JSON events (Nano → BCM) ---
 *   {"event":"ready","fw":"bcm-domain-a-v8.5"}
 *   {"event":"window","slot":"FL_DOWN"}            remote press start
 *   {"event":"window_release","slot":"FL_DOWN"}    remote button released
 *   {"event":"trunk","rssi":-67}                   BLE-OK, trunk pulse fired
 *   {"event":"window_denied","reason":"no_key"}    lowering refused, no BLE tag
 *   {"event":"trunk_denied","reason":"no_key"}     button pressed, no BLE tag
 *   {"event":"trunk_denied","reason":"disabled"}   trunk_ble policy is off
 *   {"event":"trunk_denied","reason":"busy"}       learn_ble scan in progress
 *   {"event":"trunk_denied","reason":"weak","rssi":-92}
 *   {"event":"learned","slot":"FL_UP","code":1234567}
 *   {"event":"learn_timeout","slot":"FL_UP"}
 *   {"event":"ble_learned","mac":"001122334455","rssi":-60}
 *   {"event":"rf_unknown","code":9999999}          unrecognised RF code
 *   {"event":"pong"}
 *
 * --- Security limits (docs/ARDUINO_SETUP_GUIDE.md § 6.8) ---
 * The keyfob sends a fixed code (it can be recorded and replayed) and the
 * BLE tag is only a MAC address (it can be cloned). By default lowering a
 * window therefore needs BOTH: the code and a tag seen in the last 10 s.
 * Raising a window never needs the tag. This raises the bar; it is not
 * cryptographic authentication.
 *
 * Decisions (windows, HM-10 parser, validation) live in output_logic.h and
 * are tested on a PC: make -C arduino output_controller-test
 *
 * --- Libraries (Arduino IDE → Library Manager) ---
 *   RCSwitch       by sui77
 *   ArduinoJson    by Benoit Blanchon (v7.x)
 *   SoftwareSerial (bundled with the IDE — no install needed)
 *
 * See docs/ARDUINO_SETUP_GUIDE.md for the full step-by-step manual,
 * including HM-10 setup, window-remote learning, and BLE tag pairing.
 */

#include <avr/wdt.h>
#include <ArduinoJson.h>
#include <EEPROM.h>
#include <RCSwitch.h>
#include <SoftwareSerial.h>

#include "output_logic.h"

// --- Pin definitions ---------------------------------------------------------
#define PIN_RF_RX         2
#define PIN_BLE_TO        3   // Nano TX → HM-10 RXD
#define PIN_BLE_FROM      4   // HM-10 TXD → Nano RX
#define PIN_TRUNK_RELAY   5
#define PIN_TRUNK_BUTTON  6
#define PIN_FL_UP         7
#define PIN_FL_DOWN       8
#define PIN_BACKLIGHT_L   9   // "large" — 10.1" dashboard PWM
#define PIN_BACKLIGHT_S   10  // "small" — 6.86" side panel PWM
#define PIN_FR_UP         11
#define PIN_FR_DOWN       12
#define PIN_LED           13
#define PIN_RL_UP         A0
#define PIN_RL_DOWN       A1
#define PIN_RR_UP         A2
#define PIN_RR_DOWN       A3

// Window slots — order matters: indexes are used in EEPROM layout
enum WindowSlot {
  FL_UP = 0, FL_DOWN, FR_UP, FR_DOWN,
  RL_UP,     RL_DOWN, RR_UP, RR_DOWN,
  WIN_COUNT
};

const char* SLOT_NAMES[WIN_COUNT] = {
  "FL_UP", "FL_DOWN", "FR_UP", "FR_DOWN",
  "RL_UP", "RL_DOWN", "RR_UP", "RR_DOWN",
};

const int SLOT_PINS[WIN_COUNT] = {
  PIN_FL_UP, PIN_FL_DOWN, PIN_FR_UP, PIN_FR_DOWN,
  PIN_RL_UP, PIN_RL_DOWN, PIN_RR_UP, PIN_RR_DOWN,
};

// --- Behaviour constants -----------------------------------------------------
#define TRUNK_PULSE_MS        200
#define BLE_SCAN_MS           2500   // HM-10 discovery scan window
#define BLE_DEFAULT_THRESHOLD -80    // RSSI threshold (dBm)
#define LEARN_TIMEOUT_MS      30000  // window-learn / BLE-learn timeout

// Relay polarity (active-LOW for typical opto-isolated relay modules)
#define RELAY_ACTIVE   LOW
#define RELAY_INACTIVE HIGH

// --- EEPROM layout (41 bytes total)  ------------------------------------------
//   addr  0      magic byte (0xB5)
//   addr  1-32   8 × 4-byte RF codes (little-endian) for each WindowSlot
//   addr 33-38   6 bytes BLE tag MAC
//   addr 39      1 byte int8_t RSSI threshold
//   addr 40      1 byte policy flags (erased 0xFF = both ON, the safe default)
#define EEPROM_MAGIC_ADDR  0
#define EEPROM_MAGIC_VALUE 0xB5
#define EEPROM_CODES_ADDR  1
#define EEPROM_BLE_MAC     33
#define EEPROM_BLE_RSSI    39
#define EEPROM_POLICY      40
#define EEPROM_SIZE_USED   41

#define POLICY_DOWN_NEEDS_TAG  0x01   // lowering a window needs the BLE tag nearby
#define POLICY_TRUNK_BLE       0x02   // the trunk button may open via the BLE tag

// --- State -------------------------------------------------------------------
unsigned long winCodes[WIN_COUNT] = {0};
uint8_t bleMac[6] = {0};
int8_t  bleRssiThreshold = BLE_DEFAULT_THRESHOLD;
bool    bleMacValid = false;

RCSwitch rfRx = RCSwitch();
SoftwareSerial ble(PIN_BLE_FROM, PIN_BLE_TO);  // RX, TX

uint8_t policy = 0xFF;                // POLICY_* bits

WindowCtl windows;
TagPresence tag;                      // known tag seen above the threshold

// Trunk relay state. A flag, not "deadline != 0": 0 is a valid millis().
bool trunkOn = false;
unsigned long trunkOnSince = 0;

// Trunk button debounce
bool lastTrunkButton = HIGH;
unsigned long lastTrunkChange = 0;

// Heartbeat LED
unsigned long lastHeartbeat = 0;
bool ledState = false;

// Learn modes
int  learnSlot = -1;           // -1 = not in window-learn mode
unsigned long learnSince = 0;

// BLE scan state machine — NIEBLOKUJĄCA. Poprzednia wersja czekała
// synchronicznie do 2.5 s (gate) / 5 s (learn) w pętli, zamrażając
// pilota 433 MHz i auto-stop szyby. Teraz skan biegnie w tle,
// a loop() obsługuje wszystko na bieżąco.
enum BleMode { BLE_IDLE, BLE_GATE, BLE_LEARN };
BleMode bleMode = BLE_IDLE;
unsigned long bleStartedAt = 0;
unsigned long bleDuration = 0;
Hm10Parser bleParser;
bool    trunkPending = false;  // BLE_GATE: skan ma rozstrzygnąć o bagażniku
int8_t  gateBestRssi = BLE_RSSI_NONE;   // BLE_GATE: najlepszy RSSI znanego taga
uint8_t learnBestMac[6] = {0}; // BLE_LEARN: najsilniejszy znaleziony tag
int8_t  learnBestRssi = BLE_RSSI_NONE;

// Serial input buffer
char lineBuf[160];
uint8_t lineLen = 0;
bool    lineOverflow = false;  // reszta za długiej linii do wyrzucenia

// --- Forward declarations ----------------------------------------------------
// Stałe teksty zostają we flashu (F/PSTR): RAM ma 2048 B, a stos i JsonDocument
// potrzebują miejsca.
void handleCommand(const JsonDocument& doc, unsigned long now);
void emitEvent(const __FlashStringHelper* name);
void emitErrorMsg(const __FlashStringHelper* msg);
void emitDenied(const __FlashStringHelper* event, const __FlashStringHelper* reason);
void emitWindowEvent(const __FlashStringHelper* type, int slot);
void setRelay(int pin, bool active);
void setBacklight(const char* display, int brightness);
void applyWindows(uint8_t before);
uint8_t slotsForCode(unsigned long code);
void handleRfCode(unsigned long code, unsigned long now);
void enterLearnWindow(const char* slotName, unsigned long now);
void enterLearnBle(unsigned long now);
void handleTrunkButton(unsigned long now);
void bleStartScan(BleMode mode, unsigned long durationMs, unsigned long now);
void bleService(unsigned long now);
void bleRecord(unsigned long now);
void bleFinishScan(unsigned long now);
void loadEeprom();
void prepareEeprom();
void saveCode(int slot, unsigned long code);
void saveBleMac(const uint8_t* mac);
void saveBleRssi(int8_t r);
void savePolicy(uint8_t flags);
void clearEeprom();
int  slotByName(const char* name);

// =============================================================================
void setup() {
  // Relay outputs — all start INACTIVE
  const int relays[] = {
    PIN_FL_UP, PIN_FL_DOWN, PIN_FR_UP, PIN_FR_DOWN,
    PIN_RL_UP, PIN_RL_DOWN, PIN_RR_UP, PIN_RR_DOWN,
    PIN_TRUNK_RELAY,
  };
  for (uint8_t i = 0; i < sizeof(relays) / sizeof(relays[0]); i++) {
    // Najpierw poziom, potem kierunek: po resecie PORT ma 0, więc odwrotna
    // kolejność na chwilę załącza przekaźniki aktywne stanem niskim.
    digitalWrite(relays[i], RELAY_INACTIVE);
    pinMode(relays[i], OUTPUT);
  }

  // Inputs
  pinMode(PIN_TRUNK_BUTTON, INPUT_PULLUP);

  // Backlight PWM — start at 0 (BCM will command duty as needed)
  pinMode(PIN_BACKLIGHT_L, OUTPUT);
  pinMode(PIN_BACKLIGHT_S, OUTPUT);
  analogWrite(PIN_BACKLIGHT_L, 0);
  analogWrite(PIN_BACKLIGHT_S, 0);

  pinMode(PIN_LED, OUTPUT);

  // RF receiver (window remote) — RCSwitch interrupt-driven
  rfRx.enableReceive(digitalPinToInterrupt(PIN_RF_RX));

  // HM-10 BLE module on SoftwareSerial @ 9600 baud (HM-10 factory default)
  ble.begin(9600);

  // USB serial to BCM
  Serial.begin(9600);

  windowInit(windows);
  loadEeprom();

  delay(200);
  Serial.println(F("{\"event\":\"ready\",\"fw\":\"bcm-domain-a-v8.7\"}"));

  // Watchdog 2 s — płytka jest zasilana na stałe; zawieszenie bez
  // watchdoga wymagałoby fizycznego odłączenia zasilania.
  wdt_enable(WDTO_2S);
}

// =============================================================================
void loop() {
  wdt_reset();
  // Jeden odczyt na obieg — patrz „CZAS” w output_logic.h.
  unsigned long now = millis();

  // -------- 1. USB serial — read JSON commands --------
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (lineOverflow) {
        lineOverflow = false;
      } else if (lineLen > 0) {
        lineBuf[lineLen] = '\0';
        JsonDocument doc;
        DeserializationError err = deserializeJson(doc, lineBuf);
        if (err) emitErrorMsg(err.f_str());
        else     handleCommand(doc, now);
      }
      lineLen = 0;
    } else if (lineOverflow) {
      continue;                // ogon za długiej linii to nie jest polecenie
    } else if (lineLen < sizeof(lineBuf) - 1) {
      lineBuf[lineLen++] = c;
    } else {
      lineLen = 0;
      lineOverflow = true;
      emitErrorMsg(F("line too long"));
    }
  }

  // -------- 2. Windows — button released, 8 s cutoff, tag expiry --------
  uint8_t before = windows.active;
  windowTick(windows, now);
  applyWindows(before);
  tagTick(tag, now);

  // -------- 3. 433 MHz receiver — window remote --------
  if (rfRx.available()) {
    unsigned long code = rfRx.getReceivedValue();
    rfRx.resetAvailable();
    if (code != 0) handleRfCode(code, now);
  }

  // -------- 4. Trunk button + BLE scan state machine --------
  if (trunkOn && timeElapsed(now, trunkOnSince, TRUNK_PULSE_MS)) {
    setRelay(PIN_TRUNK_RELAY, false);
    trunkOn = false;
  }
  handleTrunkButton(now);
  bleService(now);

  // -------- 5. Learn-mode timeouts --------
  if (learnSlot >= 0 && timeElapsed(now, learnSince, LEARN_TIMEOUT_MS)) {
    Serial.print(F("{\"event\":\"learn_timeout\",\"slot\":\""));
    Serial.print(SLOT_NAMES[learnSlot]);
    Serial.println(F("\"}"));
    learnSlot = -1;
  }

  // -------- 6. Heartbeat LED — 100 ms flash every 2 s --------
  if ((now - lastHeartbeat) >= 2000) {
    lastHeartbeat = now;
    ledState = true;
    digitalWrite(PIN_LED, HIGH);
  } else if (ledState && (now - lastHeartbeat) >= 100) {
    ledState = false;
    digitalWrite(PIN_LED, LOW);
  }
}

// =============================================================================
// JSON command dispatch
// =============================================================================
void handleCommand(const JsonDocument& doc, unsigned long now) {
  const char* cmd = doc["cmd"] | "";

  if (!strcmp_P(cmd, PSTR("backlight"))) {
    const char* display = doc["display"] | "large";
    int brightness = doc["brightness"] | -1;
    if (brightness >= 0) setBacklight(display, brightness);

  } else if (!strcmp_P(cmd, PSTR("ping"))) {
    emitEvent(F("pong"));

  } else if (!strcmp_P(cmd, PSTR("status"))) {
    JsonDocument out;
    out["event"] = "status";
    // The lowest active slot (one button may drive several windows).
    const char* active = "none";
    for (int i = WIN_COUNT - 1; i >= 0; i--) {
      if (windows.active & (1 << i)) active = SLOT_NAMES[i];
    }
    out["active_slot"] = active;
    out["ble_mac_set"] = bleMacValid;
    out["ble_rssi_threshold"] = bleRssiThreshold;
    out["window_down_needs_tag"] = (policy & POLICY_DOWN_NEEDS_TAG) != 0;
    out["trunk_ble"] = (policy & POLICY_TRUNK_BLE) != 0;
    JsonArray codes = out["codes"].to<JsonArray>();
    for (int i = 0; i < WIN_COUNT; i++) codes.add(winCodes[i]);
    serializeJson(out, Serial);
    Serial.println();

  } else if (!strcmp_P(cmd, PSTR("learn_window"))) {
    const char* slotName = doc["slot"] | "";
    enterLearnWindow(slotName, now);

  } else if (!strcmp_P(cmd, PSTR("learn_ble"))) {
    enterLearnBle(now);

  } else if (!strcmp_P(cmd, PSTR("set_ble_mac"))) {
    const char* mac = doc["mac"] | "";
    uint8_t buf[6];
    if (parseMac(mac, buf) && macUsable(buf)) {
      saveBleMac(buf);
      emitEvent(F("ble_mac_saved"));
    } else {
      emitErrorMsg(F("mac must be 12 hex chars"));
    }

  } else if (!strcmp_P(cmd, PSTR("set_ble_rssi"))) {
    // Brak pola albo zły typ → 0, czyli poza zakresem.
    long t = doc["threshold"] | 0L;
    if (rssiThresholdValid(t)) {
      saveBleRssi((int8_t) t);
      emitEvent(F("ble_rssi_saved"));
    } else {
      emitErrorMsg(F("threshold must be -120..-20"));
    }

  } else if (!strcmp_P(cmd, PSTR("set_policy"))) {
    JsonVariantConst down = doc["window_down_needs_tag"];
    JsonVariantConst trunk = doc["trunk_ble"];
    // Tylko true/false: "0" albo null nie może po cichu osłabić ochrony.
    if ((down.isNull() && trunk.isNull()) ||
        (!down.isNull() && !down.is<bool>()) ||
        (!trunk.isNull() && !trunk.is<bool>())) {
      emitErrorMsg(F("set_policy needs true/false"));
    } else {
      uint8_t flags = policy;
      if (!down.isNull()) {
        if (down.as<bool>()) flags |= POLICY_DOWN_NEEDS_TAG;
        else                 flags &= (uint8_t) ~POLICY_DOWN_NEEDS_TAG;
      }
      if (!trunk.isNull()) {
        if (trunk.as<bool>()) flags |= POLICY_TRUNK_BLE;
        else                  flags &= (uint8_t) ~POLICY_TRUNK_BLE;
      }
      savePolicy(flags);
      emitEvent(F("policy_saved"));
    }

  } else if (!strcmp_P(cmd, PSTR("clear"))) {
    clearEeprom();
    emitEvent(F("cleared"));

  } else {
    emitErrorMsg(F("unknown cmd"));
  }
}

// =============================================================================
// Helpers — relays and slots
// =============================================================================
void setRelay(int pin, bool active) {
  digitalWrite(pin, active ? RELAY_ACTIVE : RELAY_INACTIVE);
}

// Przenosi zmianę windows.active na przekaźniki i zdarzenia. Najpierw
// wyłączenia, potem załączenia — nigdy oba kierunki jednej szyby naraz.
void applyWindows(uint8_t before) {
  uint8_t off = before & (uint8_t) ~windows.active;
  uint8_t on = windows.active & (uint8_t) ~before;
  if (!off && !on) return;
  for (int i = 0; i < WIN_COUNT; i++) {
    if (off & (1 << i)) setRelay(SLOT_PINS[i], false);
  }
  for (int i = 0; i < WIN_COUNT; i++) {
    if (on & (1 << i)) setRelay(SLOT_PINS[i], true);
  }
  // Serial na końcu: przy 9600 bodów wypisywanie nie może opóźniać silników.
  for (int i = 0; i < WIN_COUNT; i++) {
    if (off & (1 << i)) emitWindowEvent(F("window_release"), i);
    if (on & (1 << i))  emitWindowEvent(F("window"), i);
  }
}

// Wszystkie sloty z tym kodem — jeden przycisk może ruszać dwiema szybami.
uint8_t slotsForCode(unsigned long code) {
  uint8_t mask = 0;
  for (int i = 0; i < WIN_COUNT; i++) {
    if (winCodes[i] != 0 && winCodes[i] == code) mask |= (uint8_t) (1 << i);
  }
  return mask;
}

void handleRfCode(unsigned long code, unsigned long now) {
  if (learnSlot >= 0) {
    // Learning mode — accept this code for the armed slot
    uint8_t before = windows.active;
    windowConsume(windows, now, code);
    applyWindows(before);
    saveCode(learnSlot, code);
    Serial.print(F("{\"event\":\"learned\",\"slot\":\""));
    Serial.print(SLOT_NAMES[learnSlot]);
    Serial.print(F("\",\"code\":"));
    Serial.print(code);
    Serial.println(F("}"));
    learnSlot = -1;
    return;
  }

  uint8_t slots = slotsForCode(code);
  if (!slots) {
    // Unknown code — a neighbour's remote or a stray
    Serial.print(F("{\"event\":\"rf_unknown\",\"code\":"));
    Serial.print(code);
    Serial.println(F("}"));
    return;
  }

  bool downAllowed = !(policy & POLICY_DOWN_NEEDS_TAG) || tag.seen;
  uint8_t before = windows.active;
  bool denied = windowCode(windows, now, code, slots, downAllowed);
  applyWindows(before);
  if (denied) {
    emitDenied(F("window_denied"), F("no_key"));
    // Szukamy tagu w tle. Gdy się znajdzie, a przycisk jest dalej trzymany,
    // szyba ruszy przy następnej powtórce kodu.
    if (bleMacValid && bleMode == BLE_IDLE) bleStartScan(BLE_GATE, BLE_SCAN_MS, now);
  }
}

int slotByName(const char* name) {
  for (int i = 0; i < WIN_COUNT; i++) {
    if (!strcmp(SLOT_NAMES[i], name)) return i;
  }
  return -1;
}

// =============================================================================
// Backlight
// =============================================================================
void setBacklight(const char* display, int brightness) {
  if (brightness < 0)   brightness = 0;
  if (brightness > 100) brightness = 100;
  int duty = (brightness * 255L) / 100;
  if (!strcmp_P(display, PSTR("large"))) {
    analogWrite(PIN_BACKLIGHT_L, duty);
  } else if (!strcmp_P(display, PSTR("small"))) {
    analogWrite(PIN_BACKLIGHT_S, duty);
  } else if (!strcmp_P(display, PSTR("both")) || !strcmp_P(display, PSTR("all"))) {
    analogWrite(PIN_BACKLIGHT_L, duty);
    analogWrite(PIN_BACKLIGHT_S, duty);
  } else {
    emitErrorMsg(F("unknown display"));
  }
}

// =============================================================================
// Trunk + BLE
// =============================================================================
void handleTrunkButton(unsigned long now) {
  bool state = digitalRead(PIN_TRUNK_BUTTON);
  if (state != lastTrunkButton && (now - lastTrunkChange) > 50) {
    lastTrunkChange = now;
    lastTrunkButton = state;
    if (state == LOW) {
      // Falling edge — button pressed. The verdict (trunk / trunk_denied)
      // falls in bleFinishScan().
      if (!(policy & POLICY_TRUNK_BLE)) {
        emitDenied(F("trunk_denied"), F("disabled"));
      } else if (!bleMacValid) {
        emitDenied(F("trunk_denied"), F("no_key"));
      } else if (bleMode == BLE_LEARN) {
        emitDenied(F("trunk_denied"), F("busy"));
      } else {
        // Skan już trwa (szyby albo poprzednie naciśnięcie) → przedłużamy go
        // do pełnego okna i to on rozstrzygnie.
        if (bleMode == BLE_IDLE) bleStartScan(BLE_GATE, BLE_SCAN_MS, now);
        else bleStartedAt = now;
        trunkPending = true;
      }
    }
  }
}

// --- BLE scan state machine (non-blocking) -----------------------------------
// Issues AT+DISC? to HM-10; the reply formats are described at the streaming
// parser in output_logic.h.
void bleStartScan(BleMode mode, unsigned long durationMs, unsigned long now) {
  while (ble.available()) ble.read();  // flush leftovers
  ble.print(F("AT+DISC?"));
  bleMode = mode;
  bleStartedAt = now;
  bleDuration = durationMs;
  hm10Reset(bleParser);
  trunkPending = false;
  gateBestRssi = BLE_RSSI_NONE;
  learnBestRssi = BLE_RSSI_NONE;
}

void bleService(unsigned long now) {
  if (bleMode == BLE_IDLE) return;

  while (ble.available()) {
    if (hm10Feed(bleParser, (char) ble.read())) bleRecord(now);
  }

  if (timeElapsed(now, bleStartedAt, bleDuration)) {
    if (hm10Finish(bleParser)) bleRecord(now);
    bleFinishScan(now);
  }
}

// One complete (MAC, RSSI) record from the HM-10.
void bleRecord(unsigned long now) {
  if (bleMode == BLE_GATE) {
    if (memcmp(bleParser.mac, bleMac, 6) != 0) return;
    if (bleParser.rssi > gateBestRssi) gateBestRssi = bleParser.rssi;
    if (bleParser.rssi >= bleRssiThreshold) tagSeen(tag, now);
  } else if (bleMode == BLE_LEARN) {
    if (macUsable(bleParser.mac) && bleParser.rssi > learnBestRssi) {
      learnBestRssi = bleParser.rssi;
      memcpy(learnBestMac, bleParser.mac, 6);
    }
  }
}

void bleFinishScan(unsigned long now) {
  BleMode finished = bleMode;
  bleMode = BLE_IDLE;

  if (finished == BLE_GATE) {
    if (!trunkPending) return;         // skan tylko dla szyb
    trunkPending = false;
    if (gateBestRssi == BLE_RSSI_NONE) {
      emitDenied(F("trunk_denied"), F("no_key"));
    } else if (gateBestRssi >= bleRssiThreshold) {
      setRelay(PIN_TRUNK_RELAY, true);
      trunkOn = true;
      trunkOnSince = now;
      Serial.print(F("{\"event\":\"trunk\",\"rssi\":"));
      Serial.print(gateBestRssi);
      Serial.println(F("}"));
    } else {
      Serial.print(F("{\"event\":\"trunk_denied\",\"reason\":\"weak\",\"rssi\":"));
      Serial.print(gateBestRssi);
      Serial.println(F("}"));
    }
  } else if (finished == BLE_LEARN) {
    if (learnBestRssi != BLE_RSSI_NONE) {
      saveBleMac(learnBestMac);
      char macHex[13];
      for (int i = 0; i < 6; i++) snprintf(macHex + i*2, 3, "%02X", learnBestMac[i]);
      macHex[12] = 0;
      Serial.print(F("{\"event\":\"ble_learned\",\"mac\":\""));
      Serial.print(macHex);
      Serial.print(F("\",\"rssi\":"));
      Serial.print(learnBestRssi);
      Serial.println(F("}"));
    } else {
      emitErrorMsg(F("no BLE device found"));
    }
  }
}

// =============================================================================
// Learn modes
// =============================================================================
void enterLearnWindow(const char* slotName, unsigned long now) {
  int slot = slotByName(slotName);
  if (slot < 0) { emitErrorMsg(F("bad slot")); return; }
  learnSlot = slot;
  learnSince = now;
  Serial.print(F("{\"event\":\"learn_window_armed\",\"slot\":\""));
  Serial.print(slotName);
  Serial.println(F("\"}"));
}

void enterLearnBle(unsigned long now) {
  // Non-blocking: kick off a background scan; the result event
  // (ble_learned / error) is emitted from bleFinishScan().
  if (bleMode != BLE_IDLE) {
    emitErrorMsg(F("BLE scan busy"));
    return;
  }
  bleStartScan(BLE_LEARN, BLE_SCAN_MS * 2, now);
}

// =============================================================================
// EEPROM
// =============================================================================
void loadEeprom() {
  if (EEPROM.read(EEPROM_MAGIC_ADDR) != EEPROM_MAGIC_VALUE) {
    // Fresh chip — initialise to defaults
    bleRssiThreshold = BLE_DEFAULT_THRESHOLD;
    bleMacValid = false;
    policy = 0xFF;
    return;
  }
  for (int i = 0; i < WIN_COUNT; i++) {
    unsigned long c = 0;
    for (int b = 0; b < 4; b++) {
      c |= ((unsigned long) EEPROM.read(EEPROM_CODES_ADDR + i*4 + b)) << (b*8);
    }
    // 0xFFFFFFFF = bajty skasowanego EEPROM-u, nie kod pilota (starszy
    // firmware zapisywał znacznik bez czyszczenia reszty).
    winCodes[i] = (c == 0xFFFFFFFFUL) ? 0 : c;
  }
  for (int i = 0; i < 6; i++) bleMac[i] = EEPROM.read(EEPROM_BLE_MAC + i);
  bleMacValid = macUsable(bleMac);
  bleRssiThreshold = (int8_t) EEPROM.read(EEPROM_BLE_RSSI);
  if (!rssiThresholdValid(bleRssiThreshold)) bleRssiThreshold = BLE_DEFAULT_THRESHOLD;
  policy = EEPROM.read(EEPROM_POLICY);
}

// Pierwszy zapis na czystej kostce: kasujemy nasze bajty, a znacznik idzie na
// końcu. Bez tego loadEeprom() wczytałby śmieci jako kody i adres tagu.
void prepareEeprom() {
  if (EEPROM.read(EEPROM_MAGIC_ADDR) == EEPROM_MAGIC_VALUE) return;
  for (int i = 1; i < EEPROM_SIZE_USED; i++) EEPROM.update(i, 0xFF);
  EEPROM.update(EEPROM_MAGIC_ADDR, EEPROM_MAGIC_VALUE);
}

void saveCode(int slot, unsigned long code) {
  prepareEeprom();
  winCodes[slot] = code;
  for (int b = 0; b < 4; b++) {
    EEPROM.update(EEPROM_CODES_ADDR + slot*4 + b, (uint8_t)((code >> (b*8)) & 0xFF));
  }
}

void saveBleMac(const uint8_t* mac) {
  prepareEeprom();
  tag.seen = false;                    // obecność dotyczyła starego adresu
  for (int i = 0; i < 6; i++) {
    EEPROM.update(EEPROM_BLE_MAC + i, mac[i]);
    bleMac[i] = mac[i];
  }
  bleMacValid = true;
}

void saveBleRssi(int8_t r) {
  prepareEeprom();
  EEPROM.update(EEPROM_BLE_RSSI, (uint8_t) r);
  bleRssiThreshold = r;
  tag.seen = false;                    // stary próg mógł być łagodniejszy
}

void savePolicy(uint8_t flags) {
  prepareEeprom();
  EEPROM.update(EEPROM_POLICY, flags);
  policy = flags;
}

void clearEeprom() {
  for (int i = 0; i < EEPROM_SIZE_USED; i++) EEPROM.update(i, 0xFF);
  for (int i = 0; i < WIN_COUNT; i++) winCodes[i] = 0;
  for (int i = 0; i < 6; i++) bleMac[i] = 0;
  bleMacValid = false;
  bleRssiThreshold = BLE_DEFAULT_THRESHOLD;
  policy = 0xFF;
  tag.seen = false;
}

// =============================================================================
// JSON emit helpers
// =============================================================================
void emitEvent(const __FlashStringHelper* name) {
  Serial.print(F("{\"event\":\""));
  Serial.print(name);
  Serial.println(F("\"}"));
}

void emitErrorMsg(const __FlashStringHelper* msg) {
  Serial.print(F("{\"event\":\"error\",\"msg\":\""));
  Serial.print(msg);
  Serial.println(F("\"}"));
}

void emitDenied(const __FlashStringHelper* event, const __FlashStringHelper* reason) {
  Serial.print(F("{\"event\":\""));
  Serial.print(event);
  Serial.print(F("\",\"reason\":\""));
  Serial.print(reason);
  Serial.println(F("\"}"));
}

void emitWindowEvent(const __FlashStringHelper* type, int slot) {
  Serial.print(F("{\"event\":\""));
  Serial.print(type);
  Serial.print(F("\",\"slot\":\""));
  Serial.print(SLOT_NAMES[slot]);
  Serial.println(F("\"}"));
}
