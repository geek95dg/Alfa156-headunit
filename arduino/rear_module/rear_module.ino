/*
 * BCM — płytka z tyłu auta (ESP32-S3): czujniki parkowania i bagażnik
 *
 * Zastępuje Nano z arduino/parking_sensors i mówi do BCM tym samym protokołem,
 * więc moduł parking nie odróżnia jednej płytki od drugiej. Dodatkowo otwiera
 * bagażnik sparowanym telefonem przez Bluetooth, także przy wyłączonym BCM.
 * Części, schemat, parowanie: docs/TYL_AUTA_ESP32.md.
 *
 * --- Piny (ESP32-S3; omijają USB, flash, PSRAM i piny startowe) ---
 *   czujnik              1       2       3       4
 *   strzał (wyjście)     4       5       6       7     wysoki = przewód do masy
 *   nasłuch (wejście)    15      16      17      18    wysoki = przewód w masie
 *   10  przekaźnik bagażnika przez tranzystor NPN (wysoki = impuls; 10 kΩ bazy do GND)
 *   12  zapłon: PC817, stan niski = włączony, zewnętrzne 10 kΩ do 3,3 V
 *   13  przycisk w znaczku do GND, zewnętrzne 10 kΩ do 3,3 V, 1 kΩ i 100 nF
 *   1   akumulator: dzielnik 100k / 22k, 100 nF do GND
 * Wejścia ESP32 znoszą najwyżej 3,3 V. Nic z instalacji auta wprost.
 *
 * --- Bluetooth ---
 *   Otwarcie to zapis OPEN do charakterystyki, którą dopuszcza tylko telefon
 *   sparowany 6-cyfrowym kodem (LE Secure Connections). Nowy telefon da się
 *   sparować tylko w oknie 2 min po poleceniu PAIR z kabla USB. Sam adres
 *   Bluetooth niczego nie otwiera, bo da się go podrobić. Przycisk w znaczku
 *   działa tylko, gdy taki telefon jest połączony i blisko.
 *
 * --- Port USB (linie zakończone '\n') ---
 *   PC → ESP: PING, CFG:, RUN:, SCAN: jak w arduino/parking_sensors, oraz
 *     PAIR      okno parowania 2 min → PAIR:READY, potem PAIR:<kod>
 *     FORGET    usuń wszystkie telefony → PHONES:0
 *     STATUS    → IGN:<0|1>,BATT:<mV>,PHONES:<n>,WIRED:<0|1>,RSSI:<dBm|->
 *   ESP → PC: READY:PDC,1  PONG:PDC,1  PDC:...  NOCFG  ERR  SCAN ..., oraz
 *     TRUNK:OPEN | TRUNK:DENY,<powód>     powody: rear_logic.h
 */

#include <NimBLEDevice.h>
#include <Preferences.h>
#include <esp_sleep.h>
#include <esp_random.h>

#include "parking_logic.h"     // kopia z parking_sensors/ (test pilnuje)
#include "rear_logic.h"

#define PIN_RELAY     10
#define PIN_IGNITION  12
#define PIN_BUTTON    13
#define PIN_BATTERY   1

#define RELAY_PULSE_MS  500UL
#define SLOT_MS         35UL
#define PAIR_WINDOW_MS  120000UL
#define STRANGER_MS     20000UL     // niesparowany telefon nie blokuje połączenia
#define MAX_PHONES      2           // pamięć NimBLE mieści 3; zapas chroni sparowane
#define SAVER_LISTEN_MS 1200UL      // okno Bluetooth w oszczędzaniu
#define SAVER_SLEEP_US  4000000ULL
#define HOLD_SLEEP_US   3600000000ULL
#define BATT_R1_K       100UL
#define BATT_R2_K       22UL

#define BLE_NAME      "Alfa tyl"
#define UUID_SERVICE  "a1fa0156-7265-4172-8001-000000000001"
#define UUID_TRUNK    "a1fa0156-7265-4172-8001-000000000002"

static const uint8_t DRIVE_PIN[PDC_CHANNELS] = {4, 5, 6, 7};
static const uint8_t SENSE_PIN[PDC_CHANNELS] = {15, 16, 17, 18};
static const uint8_t ORDER[PDC_CHANNELS] = {0, 2, 1, 3};

// Te same impulsy co w parking_sensors.ino.
static const uint16_t SCAN_SHOTS[][3] = {
  {50, 1, 0}, {100, 1, 0}, {200, 1, 0}, {300, 1, 0}, {500, 1, 0},
  {1000, 1, 0}, {2000, 1, 0},
  {104, 2, 104}, {104, 2, 208}, {104, 2, 312}, {104, 2, 416}, {104, 2, 520},
  {104, 2, 624}, {104, 2, 728}, {104, 2, 832},
  {208, 2, 208}, {312, 2, 312}, {500, 2, 500}
};
#define SCAN_SHOT_COUNT (sizeof(SCAN_SHOTS) / sizeof(SCAN_SHOTS[0]))

// --- Stan --------------------------------------------------------------------
PdcConfig cfg = {0, 1, 0, 0};
PdcTrace  trace;
PdcResult results[PDC_CHANNELS];
bool      running = false;
uint32_t  runAt = 0, slotAt = 0;
uint8_t   slot = 0;

RTC_DATA_ATTR PowerLogic power;      // przeżywa drzemkę, zeruje się bez zasilania
Preferences prefs;
bool      ignitionSeen = false;
bool      ignitionOn = false, ignitionRaw = false;
uint32_t  ignitionAt = 0;
uint16_t  batteryMv = 0;
uint32_t  batteryAt = 0;

ButtonLogic button = {};
bool      relayOn = false;
uint32_t  relayAt = 0;
bool      openedBefore = false;
uint32_t  lastOpen = 0;

// Zapisuje zadanie Bluetooth (drugi rdzeń), czyta loop().
portMUX_TYPE bleMux = portMUX_INITIALIZER_UNLOCKED;
struct BleMail {
  bool     request;
  bool     fits;                     // polecenie nie dłuższe niż bufor
  char     data[8];
  size_t   len;
  bool     encrypted, authenticated, bonded;
  bool     showCode;
  uint32_t code;
  bool     paired;
} mail = {};
volatile bool pairing = false;
uint32_t pairAt = 0;
NimBLEServer* server = nullptr;
uint32_t strangerAt = 0;

char    lineBuf[32];
uint8_t lineLen = 0;
bool    lineBad = false;

// --- Bluetooth -----------------------------------------------------------------
class TrunkWrite : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* c, NimBLEConnInfo& info) override {
    NimBLEAttValue v = c->getValue();
    portENTER_CRITICAL(&bleMux);
    mail.request = true;
    mail.len = v.size();
    mail.fits = v.size() <= sizeof(mail.data);
    if (mail.fits) memcpy(mail.data, v.data(), v.size());
    mail.encrypted = info.isEncrypted();
    mail.authenticated = info.isAuthenticated();
    mail.bonded = info.isBonded();
    portEXIT_CRITICAL(&bleMux);
  }
};

class ServerEvents : public NimBLEServerCallbacks {
  // Poza oknem parowania kod też jest losowy, tylko nikt go nie zobaczy.
  uint32_t onPassKeyDisplay() override {
    uint32_t code = esp_random() % 1000000UL;
    if (pairing) {
      portENTER_CRITICAL(&bleMux);
      mail.code = code;
      mail.showCode = true;
      portEXIT_CRITICAL(&bleMux);
    }
    return code;
  }
  void onAuthenticationComplete(NimBLEConnInfo& info) override {
    if (!(info.isEncrypted() && info.isAuthenticated())) {
      // Kasujemy tylko parowanie bez kodu. Nieudane szyfrowanie może być
      // podszyciem się pod adres sparowanego telefonu: jego wpis zostaje.
      if (info.isEncrypted()) NimBLEDevice::deleteBond(info.getIdAddress());
      NimBLEDevice::getServer()->disconnect(info);
      return;
    }
    if (pairing && info.isBonded()) {
      portENTER_CRITICAL(&bleMux);
      mail.paired = true;
      portEXIT_CRITICAL(&bleMux);
    }
  }
};

static TrunkWrite   trunkWrite;
static ServerEvents serverEvents;

// Poza oknem nowe parowanie nie jest zapamiętywane, więc obcy telefon nie
// wypchnie z pamięci sparowanego. Zapamiętane telefony łączą się dalej.
static void setPairing(bool on) {
  pairing = on;
  NimBLEDevice::setSecurityAuth(on, true, true);
}

static void startBluetooth() {
  NimBLEDevice::init(BLE_NAME);
  NimBLEDevice::setSecurityIOCap(BLE_HS_IO_DISPLAY_ONLY);
  setPairing(false);
  server = NimBLEDevice::createServer();
  server->setCallbacks(&serverEvents, false);
  server->advertiseOnDisconnect(true);
  NimBLEService* service = server->createService(UUID_SERVICE);
  NimBLECharacteristic* trunk = service->createCharacteristic(
      UUID_TRUNK, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_ENC | NIMBLE_PROPERTY::WRITE_AUTHEN);
  trunk->setCallbacks(&trunkWrite);
  service->start();
  NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
  adv->addServiceUUID(UUID_SERVICE);
  adv->enableScanResponse(true);     // nazwa nie mieści się obok UUID
  adv->setName(BLE_NAME);
  adv->start();
}

static bool phoneConnected() { return server && server->getConnectedCount() > 0; }

// Kto się połączył i nie potwierdził klucza, traci połączenie.
static void dropStrangers(uint32_t now) {
  if (!phoneConnected()) { strangerAt = now; return; }
  NimBLEConnInfo info = server->getPeerInfo((uint8_t)0);
  if (info.isEncrypted() && info.isAuthenticated()) { strangerAt = now; return; }
  if (now - strangerAt >= (pairing ? PAIR_WINDOW_MS : STRANGER_MS)) {
    strangerAt = now;
    server->disconnect(info);
  }
}

static void decideTrunk(const TrunkRequest& r, uint32_t now) {
  TrunkVerdict v = trunkDecide(r, now, openedBefore, lastOpen);
  if (v != TRUNK_OPEN) {
    Serial.printf("TRUNK:DENY,%s\n", trunkName(v));
    return;
  }
  openedBefore = true;
  lastOpen = relayAt = now;
  relayOn = true;
  digitalWrite(PIN_RELAY, HIGH);
  Serial.println(F("TRUNK:OPEN"));
}

// Siła sygnału połączonego telefonu; false = nikt nie jest połączony.
static bool phoneSignal(int8_t* dbm) {
  return phoneConnected() &&
         ble_gap_conn_rssi(server->getPeerInfo((uint8_t)0).getConnHandle(), dbm) == 0;
}

static void handleButton(uint32_t now) {
  buttonStep(button, now, digitalRead(PIN_BUTTON) == LOW);
  if (!button.waiting) return;
  int8_t dbm;
  if (phoneSignal(&dbm) && dbm >= PHONE_NEAR_DBM) {
    NimBLEConnInfo info = server->getPeerInfo((uint8_t)0);
    if (info.isEncrypted() && info.isAuthenticated() && info.isBonded()) {
      button.waiting = false;
      TrunkRequest r = {"", 0, true, true, true, ignitionOn || ignitionRaw, ignitionSeen, true};
      decideTrunk(r, now);
      return;
    }
  }
  if (buttonExpired(button, now)) {
    button.waiting = false;
    Serial.printf("TRUNK:DENY,%s\n", trunkName(TRUNK_NO_PHONE));
  }
}

static void handleBluetooth(uint32_t now) {
  portENTER_CRITICAL(&bleMux);
  BleMail m = mail;
  mail.request = mail.showCode = mail.paired = false;
  portEXIT_CRITICAL(&bleMux);

  if (m.showCode) Serial.printf("PAIR:%06lu\n", (unsigned long)m.code);
  if (m.paired) {
    setPairing(false);
    Serial.printf("PAIR:OK\nPHONES:%d\n", NimBLEDevice::getNumBonds());
  }
  if (pairing && now - pairAt >= PAIR_WINDOW_MS) {
    setPairing(false);
    Serial.println(F("PAIR:END"));
  }
  if (m.request) {
    TrunkRequest r = {m.data, m.fits ? m.len : 0, m.encrypted, m.authenticated, m.bonded,
                      ignitionOn || ignitionRaw, ignitionSeen, false};
    decideTrunk(r, now);
  }
  dropStrangers(now);
}

// --- Czujniki parkowania: jak w parking_sensors.ino ---------------------------------
static bool lineLow(uint8_t ch) { return digitalRead(SENSE_PIN[ch]) == HIGH; }

static void listenLine(uint8_t ch) {
  trace.n = 0;
  trace.overflow = false;
  uint32_t t0 = micros();
  delayMicroseconds(40);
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
  listenLine(ch);
}

static void printTrace() {
  Serial.print(trace.startLow ? F(" start=masa") : F(" start=gora"));
  if (trace.n == 0) { Serial.println(F(" bez zmian")); return; }
  Serial.print(F(" zmiany[us]:"));
  for (uint8_t i = 0; i < trace.n; i++)
    Serial.printf(" %c%u", pdcEdgeFalls(trace, i) ? 'v' : '^', trace.at[i]);
  Serial.println(trace.overflow ? F(" ...") : F(""));
}

static void scan(uint8_t ch) {
  Serial.printf("SCAN czujnik %u\n", ch + 1);
  listenLine(ch);
  Serial.print(F("SCAN cisza:")); printTrace();
  for (size_t i = 0; i < SCAN_SHOT_COUNT; i++) {
    const uint16_t* s = SCAN_SHOTS[i];
    for (uint8_t k = 0; k < 2; k++) {
      delay(100);
      shoot(ch, s[0], (uint8_t)s[1], s[2]);
      Serial.printf("SCAN %ux%u", s[1], s[0]);
      if (s[1] > 1) Serial.printf(" przerwa %u", s[2]);
      Serial.print(':');
      printTrace();
    }
  }
  Serial.println(F("SCAN koniec"));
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

// --- Port USB --------------------------------------------------------------------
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
  } else if (!strcmp(lineBuf, "PAIR")) {
    if (NimBLEDevice::getNumBonds() >= MAX_PHONES) {
      Serial.println(F("PAIR:FULL"));           // najpierw FORGET
    } else {
      pairAt = now;
      setPairing(true);
      Serial.println(F("PAIR:READY"));
    }
  } else if (!strcmp(lineBuf, "FORGET")) {
    if (phoneConnected()) server->disconnect(server->getPeerInfo((uint8_t)0));
    NimBLEDevice::deleteAllBonds();
    Serial.printf("PHONES:%d\n", NimBLEDevice::getNumBonds());
  } else if (!strcmp(lineBuf, "STATUS")) {
    int8_t dbm;
    Serial.printf("IGN:%d,BATT:%u,PHONES:%d,WIRED:%d,RSSI:", ignitionOn, batteryMv,
                  NimBLEDevice::getNumBonds(), ignitionSeen);
    if (phoneSignal(&dbm)) Serial.println(dbm);
    else Serial.println('-');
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
    char c = (char)Serial.read();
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
      lineBad = true;
    }
  }
}

// --- Zapłon, akumulator, sen ---------------------------------------------------------
static void readCar(uint32_t now) {
  bool raw = digitalRead(PIN_IGNITION) == LOW;
  if (raw != ignitionRaw) { ignitionRaw = raw; ignitionAt = now; }
  if (raw != ignitionOn && now - ignitionAt >= 100) {
    ignitionOn = raw;
    if (raw && !ignitionSeen) {
      ignitionSeen = true;
      prefs.putBool("ign", true);
    }
  }
  if (batteryMv == 0 || now - batteryAt >= 2000) {
    batteryAt = now;
    uint32_t mv = analogReadMilliVolts(PIN_BATTERY);
    batteryMv = (uint16_t)(mv * (BATT_R1_K + BATT_R2_K) / BATT_R2_K);
  }
}

// Przycisk budzi tylko z drzemki. Przy słabym akumulatorze i przy zwartym
// przycisku budziłby płytkę bez końca.
static void sleepFor(uint64_t us, bool byButton) {
  digitalWrite(PIN_RELAY, LOW);
  esp_sleep_enable_timer_wakeup(us);
  uint64_t pins = 1ULL << PIN_IGNITION;
  if (byButton && digitalRead(PIN_BUTTON) == HIGH) pins |= 1ULL << PIN_BUTTON;
  esp_sleep_enable_ext1_wakeup(pins, ESP_EXT1_WAKEUP_ANY_LOW);
  esp_deep_sleep_start();            // po przebudzeniu program rusza od setup()
}

void setup() {
  digitalWrite(PIN_RELAY, LOW);
  pinMode(PIN_RELAY, OUTPUT);
  for (uint8_t i = 0; i < PDC_CHANNELS; i++) {
    digitalWrite(DRIVE_PIN[i], LOW);
    pinMode(DRIVE_PIN[i], OUTPUT);
    pinMode(SENSE_PIN[i], INPUT_PULLUP);
  }
  pinMode(PIN_IGNITION, INPUT_PULLUP);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  ignitionRaw = digitalRead(PIN_IGNITION) == LOW;
  setCpuFrequencyMhz(80);            // mniej prądu; Bluetooth wymaga min. 80
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);          // wyłączony BCM nie zatrzymuje płytki
  prefs.begin("rear", false);
  ignitionSeen = prefs.getBool("ign", false);

  powerWake(power, millis());
  readCar(millis());
  // Słaby akumulator: wracamy do snu, zanim ruszy Bluetooth.
  if (powerStep(power, millis(), ignitionRaw, batteryMv) == POWER_HOLD) {
    sleepFor(HOLD_SLEEP_US, false);
  }
  // Naciśnięcie, które obudziło płytkę, też się liczy.
  if (esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_EXT1 &&
      (esp_sleep_get_ext1_wakeup_status() & (1ULL << PIN_BUTTON))) {
    button.raw = button.down = true;
    buttonPress(button, millis());
  }
  startBluetooth();
  Serial.println(F("READY:PDC,1"));
}

void loop() {
  uint32_t now = millis();
  // Najpierw koniec impulsu: nic niżej nie trwa dłużej niż jeden pomiar
  // (SCAN to test na stole i zaczyna się dopiero po impulsie).
  if (relayOn && now - relayAt >= RELAY_PULSE_MS) {
    relayOn = false;
    digitalWrite(PIN_RELAY, LOW);
  }
  readCar(now);
  handleBluetooth(now);
  handleButton(now);
  if (!relayOn) readSerial(now);
  now = millis();

  if (running && now - runAt > PDC_RUN_KEEP_MS) running = false;
  PowerMode mode = powerStep(power, now, ignitionOn || ignitionRaw, batteryMv);
  if (!relayOn && !running && !pairing) {
    // Telefon w zasięgu (auto pod domem) nie trzyma płytki przy słabym akumulatorze.
    if (mode == POWER_HOLD) sleepFor(HOLD_SLEEP_US, false);
    if (mode == POWER_SAVER && now >= SAVER_LISTEN_MS && !phoneConnected() && !button.waiting)
      sleepFor(SAVER_SLEEP_US, true);
  }
  if (!running) { delay(5); return; }
  if (now - slotAt < SLOT_MS) { delay(1); return; }
  slotAt = now;
  uint8_t ch = ORDER[slot];
  shoot(ch, cfg.widthUs, cfg.pulses, cfg.gapUs);
  results[ch] = pdcEvaluate(trace, cfg.blankUs);
  if (++slot == PDC_CHANNELS) { slot = 0; report(); }
}
