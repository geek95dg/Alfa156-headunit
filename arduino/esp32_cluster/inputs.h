/*
 * Ekranik 2" (ESP32-S3) — dziesięć wejść z transoptorów PC817
 *
 * INPUT_PULLUP, stan aktywny LOW: cztery kontrolki usterek (dolny pasek)
 * i sześć krańcówek nadwozia (karta z autem). Idą wprost z auta, więc
 * działają także wtedy, gdy M910q jeszcze wstaje albo już śpi.
 *
 * CZYSTY C++, czas jest wstrzykiwany (`now_ms` z millis()), więc odfiltrowanie
 * drgań sprawdza test/test_host.cpp bez płytki. Ta sama logika i te same
 * piny co w arduino/esp32_display/state.h.
 */
#pragma once

#include <stdint.h>

enum { INPUT_DEBOUNCE_MS = 30 };   // drgania styków i krańcówek drzwi

// Kolejność JEST kontraktem: pierwsze cztery odpowiadają LAMPS[], sześć
// kolejnych CAR_OPEN[] z assets_icons.h oraz INPUT_PINS[] w szkicu.
enum InputId : uint8_t {
    IN_ABS = 0,
    IN_BRAKE,
    IN_AIRBAG,
    IN_IMMO,
    IN_BONNET,
    IN_DOOR_FL,
    IN_DOOR_FR,
    IN_DOOR_RL,
    IN_DOOR_RR,
    IN_TRUNK,
    INPUT_COUNT
};

enum {
    TELLTALE_FIRST = IN_ABS,
    TELLTALE_COUNT = 4,
    PANEL_FIRST    = IN_BONNET,
    PANEL_COUNT    = 6
};

struct InputState {
    bool     stable[INPUT_COUNT];      // stan po odfiltrowaniu drgań
    bool     raw[INPUT_COUNT];         // ostatni surowy odczyt
    uint32_t changed_at[INPUT_COUNT];  // kiedy surowy odczyt ostatnio drgnął
};

inline void inputs_init(InputState *s, uint32_t now_ms)
{
    if (s == nullptr) {
        return;
    }
    for (uint8_t i = 0; i < INPUT_COUNT; i++) {
        s->stable[i] = false;
        s->raw[i] = false;
        s->changed_at[i] = now_ms;
    }
}

// Stan początkowy wprost z pinów, z pominięciem debounce'u. W chwili startu
// nie ma jeszcze czego odfiltrowywać, a pierwsza klatka ma od razu mówić
// prawdę — otwarty bagażnik nie może czekać 30 ms na własny ekran.
inline void inputs_preset(InputState *s, const bool *active, uint32_t now_ms)
{
    if (s == nullptr || active == nullptr) {
        return;
    }
    for (uint8_t i = 0; i < INPUT_COUNT; i++) {
        s->raw[i] = active[i];
        s->stable[i] = active[i];
        s->changed_at[i] = now_ms;
    }
}

// `active[i]` to surowy odczyt: true = sygnał aktywny (GPIO w stanie LOW).
// Zwraca maskę wejść, których odfiltrowany stan właśnie się zmienił.
inline uint32_t inputs_update(InputState *s, const bool *active, uint32_t now_ms)
{
    if (s == nullptr || active == nullptr) {
        return 0;
    }
    uint32_t changed = 0;
    for (uint8_t i = 0; i < INPUT_COUNT; i++) {
        if (active[i] != s->raw[i]) {
            s->raw[i] = active[i];
            s->changed_at[i] = now_ms;      // drgnęło — licznik od nowa
        }
        if (s->raw[i] != s->stable[i] &&
            (now_ms - s->changed_at[i]) >= INPUT_DEBOUNCE_MS) {
            s->stable[i] = s->raw[i];
            changed |= (1UL << i);
        }
    }
    return changed;
}

inline bool input_active(const InputState *s, uint8_t id)
{
    if (s == nullptr || id >= INPUT_COUNT) {
        return false;
    }
    return s->stable[id];
}

// Co w nadwoziu jest otwarte: bit 0 maska, 1..4 drzwi FL FR RL RR, 5 klapa.
inline uint8_t inputs_open_mask(const InputState *s)
{
    uint8_t mask = 0;
    for (uint8_t i = 0; s != nullptr && i < PANEL_COUNT; i++) {
        if (s->stable[PANEL_FIRST + i]) {
            mask |= static_cast<uint8_t>(1u << i);
        }
    }
    return mask;
}
