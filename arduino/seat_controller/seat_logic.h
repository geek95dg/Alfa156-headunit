/*
 * seat_logic.h — decyzje sterownika foteli (grzanie + wentylacja).
 *
 * Czysty C++ bez Arduino i bez I/O: sketch podaje pomiary i czas, dostaje
 * stan wyjść. Dzięki temu zabezpieczenia są testowane na komputerze
 * (make -C arduino seat_controller-test), a nie dopiero na fotelu.
 *
 * Zasada: BCM tylko PROSI o stopień. O tym, czy mata dostanie prąd, decyduje
 * ten plik — także gdy BCM się zawiesi, kabel USB wypadnie albo BCM wyśle
 * bzdurę. Każda wątpliwość = grzanie wyłączone.
 *
 * Temperatury w dziesiątych °C (int16_t), napięcie w mV, czas z millis()
 * (uint32_t; różnice liczone bez znaku, więc przepełnienie po 49 dniach nie
 * przeszkadza).
 */
#ifndef SEAT_LOGIC_H
#define SEAT_LOGIC_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// --- Nastawy ----------------------------------------------------------------
// Temperatura zadana mierzona NTC na macie, pod tapicerką (skóra jest
// chłodniejsza). Stopień = temperatura, nie moc: mata startuje pełną mocą
// i zwalnia dopiero PROP_BAND przed celem.
static const int16_t TARGET_DC[4] = {0, 320, 360, 400};
static const int16_t PROP_BAND_DC = 30;     // 3,0 °C
static const int16_t HOT_DC = 450;          // odcięcie + przekaźnik nadrzędny
static const int16_t HOT_CLEAR_DC = 400;    // poniżej można znowu włączyć
static const uint8_t MAX_HEAT_LEVEL = 3;

// Czujnik: poza tym zakresem to przerwa / zwarcie, nie temperatura.
static const uint16_t NTC_ADC_MIN = 50;     // zwarcie do masy (> 110 °C)
static const uint16_t NTC_ADC_MAX = 990;    // przerwa (< -35 °C)
static const uint8_t SENSOR_BAD_TICKS = 5;  // tyle złych pomiarów z rzędu

// Czujnik odpadł od maty: pełna moc, zimno, a temperatura nie rośnie.
static const uint32_t RISE_WINDOW_MS = 300000UL;
static const int16_t RISE_MIN_DC = 20;
static const int16_t RISE_CHECK_BELOW_DC = 280;

// Klucz mocy zwarty: fotel grzeje się, choć nikt o to nie prosi.
static const int16_t RUNAWAY_RISE_DC = 50;
static const uint32_t RUNAWAY_MIN_MS = 60000UL;

static const uint32_t LINK_TIMEOUT_MS = 5000UL;    // cisza z BCM = wszystko stop
static const uint32_t HEAT_MAX_MS = 3600000UL;     // twardy limit 60 min
static const uint16_t VBAT_LOW_MV = 11800;         // nie rozładuj akumulatora
static const uint16_t VBAT_OK_MV = 12600;
static const uint32_t VBAT_LOW_MS = 5000UL;
static const uint32_t VBAT_OK_MS = 5000UL;

static const uint8_t FAN_MIN_PCT = 20;       // niżej wentylatory potrafią stanąć
static const uint32_t FAN_KICK_MS = 800UL;   // rozruch pełną mocą
static const uint32_t FAN_STALL_MS = 6000UL;

static const uint16_t PWM_WINDOW_MS = 2000;  // wolne PWM maty (klucz, nie przekaźnik)

enum Fault : uint8_t {
  F_OK = 0,
  F_SENSOR,    // NTC: przerwa albo zwarcie
  F_HOT,       // za gorąco
  F_NORISE,    // pełna moc, a temperatura nie rośnie (czujnik odpadł?)
  F_TIME,      // 60 min grzania bez przerwy
  F_RUNAWAY,   // grzeje bez polecenia — tylko odłączenie zasilania kasuje
  F_LOWV,      // przerwa: za niskie napięcie (sama mija)
  F_FAN_BACK,     // stoi wentylator oparcia (tylko ostrzeżenie)
  F_FAN_CUSHION,  // stoi wentylator siedziska
  F_FAN_BOTH
};

inline const char* fault_name(uint8_t f) {
  switch (f) {
    case F_OK: return "OK";
    case F_SENSOR: return "SENSOR";
    case F_HOT: return "HOT";
    case F_NORISE: return "NORISE";
    case F_TIME: return "TIME";
    case F_RUNAWAY: return "RUNAWAY";
    case F_LOWV: return "LOWV";
    case F_FAN_BACK: return "FAN_BACK";
    case F_FAN_CUSHION: return "FAN_CUSHION";
    default: return "FAN_BOTH";
  }
}

// --- Polecenia --------------------------------------------------------------
// Fotel: 0 = lewy, 1 = prawy. Strefa nawiewu: 0 = oparcie, 1 = siedzisko.
// Grzanie jest wspólne dla całego fotela.
static const uint8_t ZONES = 2;

struct Request {
  uint8_t heat[2];          // 0..3
  uint8_t vent[2][ZONES];   // 0..100 %
};

// "SET:<grzanie>,<oparcie>,<siedzisko>" dla lewego i dalej tak samo dla prawego
// fotela (6 liczb) → Request. Ścisły parser: brakujące pole, znak spoza cyfr,
// liczba spoza zakresu albo cokolwiek na końcu = false i *out nietknięte.
// Ucięta linia nie zmieni niczego.
inline bool parse_set(const char* line, Request* out) {
  if (strncmp(line, "SET:", 4) != 0) return false;
  const char* p = line + 4;
  uint8_t v[6];
  for (uint8_t i = 0; i < 6; i++) {
    uint8_t digits = 0;
    uint16_t n = 0;
    while (*p >= '0' && *p <= '9') {
      if (++digits > 3) return false;
      n = n * 10 + (uint16_t)(*p++ - '0');
    }
    if (digits == 0 || n > (i % 3 == 0 ? MAX_HEAT_LEVEL : 100)) return false;
    if (*p != (i < 5 ? ',' : '\0')) return false;
    p++;
    v[i] = (uint8_t)n;
  }
  for (uint8_t seat = 0; seat < 2; seat++) {
    out->heat[seat] = v[3 * seat];
    for (uint8_t z = 0; z < ZONES; z++) out->vent[seat][z] = v[3 * seat + 1 + z];
  }
  return true;
}

// --- Wolne PWM --------------------------------------------------------------
// Stan klucza maty w tej chwili. Prawy fotel ma okno przesunięte o połowę,
// żeby obie maty nie włączały się w tym samym momencie.
inline bool slow_pwm_on(uint32_t now, uint8_t duty, uint8_t seat) {
  if (duty == 0) return false;
  if (duty >= 100) return true;
  uint16_t phase = (uint16_t)((now + (seat ? PWM_WINDOW_MS / 2 : 0)) % PWM_WINDOW_MS);
  return phase < (uint16_t)(duty * (PWM_WINDOW_MS / 100));
}

// --- Jeden wentylator --------------------------------------------------------
struct Fan {
  uint8_t pct;     // 0 = odcięty od zasilania
  bool fault;      // ma się kręcić, a tacho milczy
  bool running;
  uint32_t since;
  uint32_t spin_at;

  void update(uint32_t now, uint8_t req, uint16_t rpm) {
    if (req == 0) {
      running = fault = false;
      pct = 0;
      return;
    }
    if (!running) {
      running = true;
      since = spin_at = now;
    }
    if (rpm > 0) spin_at = now;
    fault = now - spin_at >= FAN_STALL_MS;
    pct = now - since < FAN_KICK_MS ? 100 : (req < FAN_MIN_PCT ? FAN_MIN_PCT : req);
  }
};

// --- Jeden fotel ------------------------------------------------------------
struct Seat {
  // wyjścia
  uint8_t heat_duty;   // 0..100 %
  Fan fan[ZONES];      // oparcie, siedzisko
  uint8_t heat_level;  // stopień po zabezpieczeniach
  // stan
  uint8_t latched;     // błąd trzymany do wyłączenia grzania w BCM
  bool heating;
  uint8_t bad_ticks;
  uint32_t heat_since;
  bool rise_armed;
  uint32_t rise_since;
  int16_t rise_from;
  bool idle_armed;
  uint32_t idle_since;
  int16_t idle_from;

  void reset() { memset(this, 0, sizeof(*this)); }

  // Czy ten fotel wymaga odcięcia przekaźnika nadrzędnego dla obu mat?
  bool blocks_relay(bool sensor_ok, int16_t temp) const {
    if (latched == F_RUNAWAY) return true;
    return latched == F_HOT && (!sensor_ok || temp >= HOT_CLEAR_DC);
  }

  uint8_t fault(bool low_voltage) const {
    if (latched) return latched;
    if (heat_level && low_voltage) return F_LOWV;
    if (fan[0].fault && fan[1].fault) return F_FAN_BOTH;
    return fan[0].fault ? F_FAN_BACK : fan[1].fault ? F_FAN_CUSHION : F_OK;
  }

  // Wołane co ~100 ms. relay_closed: stan przekaźnika z poprzedniego obrotu.
  void update(uint32_t now, uint8_t req_heat, const uint8_t req_vent[ZONES],
              bool sensor_ok, int16_t temp, bool low_voltage, bool relay_closed,
              const uint16_t rpm[ZONES]) {
    if (req_heat > MAX_HEAT_LEVEL) req_heat = 0;
    for (uint8_t z = 0; z < ZONES; z++) {
      uint8_t vent = req_vent[z] > 100 ? 0 : req_vent[z];
      // Nawiew chłodzi czujnik, a nie całą matę — nigdy razem z grzaniem,
      // także gdy dmucha tylko w oparcie albo tylko w siedzisko.
      if (vent > 0) req_heat = 0;
      fan[z].update(now, vent, rpm[z]);
    }
    check_runaway(now, req_heat, sensor_ok, temp, relay_closed);

    if (req_heat == 0) {
      // Wyłączenie w BCM kasuje błąd, o ile jego przyczyna minęła.
      if (latched != F_RUNAWAY && !(latched == F_HOT && (!sensor_ok || temp >= HOT_CLEAR_DC)))
        latched = F_OK;
      heating = false;
      rise_armed = false;
      bad_ticks = 0;
      heat_level = 0;
      heat_duty = 0;
      return;
    }
    if (!heating) {
      heating = true;
      heat_since = now;
      rise_armed = false;
      bad_ticks = 0;
    }
    heat_level = req_heat;
    heat_duty = 0;

    if (!sensor_ok) {
      if (bad_ticks < 255) bad_ticks++;
      if (bad_ticks >= SENSOR_BAD_TICKS && !latched) latched = F_SENSOR;
    } else {
      bad_ticks = 0;
      if (temp >= HOT_DC && !latched) latched = F_HOT;
    }
    if (now - heat_since >= HEAT_MAX_MS && !latched) latched = F_TIME;

    if (latched) {
      heat_level = 0;
      rise_armed = false;
      return;
    }
    if (!sensor_ok || low_voltage) {   // pojedynczy zły pomiar / przerwa
      rise_armed = false;
      return;
    }

    int16_t gap = TARGET_DC[req_heat] - temp;
    uint8_t duty = gap <= 0 ? 0
                 : gap >= PROP_BAND_DC ? 100
                 : (uint8_t)((int32_t)gap * 100 / PROP_BAND_DC);

    if (duty == 100 && temp < RISE_CHECK_BELOW_DC) {
      if (!rise_armed || temp - rise_from >= RISE_MIN_DC) {
        rise_armed = true;
        rise_since = now;
        rise_from = temp;
      } else if (now - rise_since >= RISE_WINDOW_MS) {
        latched = F_NORISE;
        heat_level = 0;
        rise_armed = false;
        return;
      }
    } else {
      rise_armed = false;
    }
    heat_duty = duty;
  }

 private:
  // Zwarty klucz mocy: przekaźnik zamknięty dla DRUGIEGO fotela, ten nie ma
  // grzać, a mimo to się nagrzewa i jest gorący.
  void check_runaway(uint32_t now, uint8_t req_heat, bool sensor_ok, int16_t temp,
                     bool relay_closed) {
    if (req_heat || !relay_closed || !sensor_ok) {
      idle_armed = false;
      return;
    }
    if (!idle_armed || temp < idle_from) {
      idle_armed = true;
      idle_since = now;
      idle_from = temp;
    }
    if (temp >= HOT_DC && temp - idle_from >= RUNAWAY_RISE_DC &&
        now - idle_since >= RUNAWAY_MIN_MS)
      latched = F_RUNAWAY;
  }
};

// --- Napięcie z histerezą ---------------------------------------------------
struct VoltageGuard {
  bool low;            // start: true — najpierw udowodnij, że napięcie jest
  bool timing;
  uint32_t since;

  void reset() { low = true; timing = false; since = 0; }

  void update(uint32_t now, uint16_t mv) {
    bool against = low ? mv >= VBAT_OK_MV : mv < VBAT_LOW_MV;
    if (!against) { timing = false; return; }
    if (!timing) { timing = true; since = now; }
    if (now - since >= (low ? VBAT_OK_MS : VBAT_LOW_MS)) { low = !low; timing = false; }
  }
};

// --- Całość: dwa fotele + wspólny przekaźnik --------------------------------
struct Controller {
  Seat seat[2];
  VoltageGuard volt;
  Request req;
  bool linked;
  uint32_t last_set;
  bool relay;          // przekaźnik nadrzędny mat zamknięty

  void reset() {
    seat[0].reset();
    seat[1].reset();
    volt.reset();
    memset(&req, 0, sizeof(req));
    linked = false;
    last_set = 0;
    relay = false;
  }

  void command(uint32_t now, const Request& r) {
    req = r;
    linked = true;
    last_set = now;
  }

  void update(uint32_t now, const bool ok[2], const int16_t temp[2], uint16_t vbat_mv,
              const uint16_t rpm[2][ZONES]) {
    if (linked && now - last_set >= LINK_TIMEOUT_MS) {
      linked = false;                 // zapomnij polecenia: po powrocie BCM
      memset(&req, 0, sizeof(req));   // musi poprosić od nowa
    }
    volt.update(now, vbat_mv);
    for (uint8_t i = 0; i < 2; i++)
      seat[i].update(now, req.heat[i], req.vent[i], ok[i], temp[i], volt.low, relay, rpm[i]);
    bool block = false, want = false;
    for (uint8_t i = 0; i < 2; i++) {
      block = block || seat[i].blocks_relay(ok[i], temp[i]);
      want = want || seat[i].heat_level > 0;
    }
    relay = want && !block && !volt.low;
    if (!relay) seat[0].heat_duty = seat[1].heat_duty = 0;
  }
};

#endif  // SEAT_LOGIC_H
