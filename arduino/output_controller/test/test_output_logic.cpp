/*
 * BCM v8.7 — testy hosta dla output_logic.h (Nano #1)
 *
 *   make -C arduino output_controller-test
 *
 * Odpowiedzi HM-10 niżej są zapisane według opisów jego firmware'u, a nie
 * nagrane z modułu w aucie — po podłączeniu sprzętu dopisz tu prawdziwą.
 */
#ifdef NDEBUG
#error "Testy stoją na assert() — nie kompiluj z NDEBUG."
#endif

#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

#include "../output_logic.h"

static int g_checks = 0;
#define CHECK(cond) do { g_checks++; assert(cond); } while (0)

enum { FL_UP = 1, FL_DOWN = 2, FR_UP = 4, FR_DOWN = 8, RL_UP = 16, RR_DOWN = 128 };

static const uint32_t WRAP = 0xFFFFFFFFUL;
// Każdy scenariusz czasowy leci od zera i tuż przed przepełnieniem millis().
static const uint32_t STARTS[] = {0, 1000, WRAP - 9000, WRAP - 500, WRAP - 100, WRAP};

// Pilot powtarza kod co 60 ms, loop() obraca się co 10 ms.
static uint32_t hold(WindowCtl& w, uint32_t now, uint32_t ms, uint32_t code,
                     uint8_t slots, bool down) {
    for (uint32_t t = 0; t < ms; t += 10, now += 10) {
        windowTick(w, now);
        if (t % 60 == 0) windowCode(w, now, code, slots, down);
        CHECK(windowSafeMask(w.active) == w.active);
    }
    return now;
}

static uint32_t idle(WindowCtl& w, uint32_t now, uint32_t ms) {
    for (uint32_t t = 0; t < ms; t += 10, now += 10) windowTick(w, now);
    return now;
}

static void test_hold_and_release() {
    for (uint32_t t0 : STARTS) {
        WindowCtl w; windowInit(w);
        uint32_t now = hold(w, t0, 1000, 11, FL_UP, true);
        CHECK(w.active == FL_UP);
        now = idle(w, now, 150);
        CHECK(w.active == FL_UP);              // krótsza dziura niż 250 ms
        now = idle(w, now, 150);
        CHECK(w.active == 0 && !w.pressed);
    }
}

static void test_cutoff_needs_release() {
    for (uint32_t t0 : STARTS) {
        WindowCtl w; windowInit(w);
        uint32_t now = hold(w, t0, 7900, 11, FL_UP, true);
        CHECK(w.active == FL_UP);
        now = hold(w, now, 200, 11, FL_UP, true);
        CHECK(w.active == 0);
        now = hold(w, now, 20000, 11, FL_UP, true);
        CHECK(w.active == 0);                  // zacięty przycisk nie wznawia
        now = idle(w, now, 300);
        now = hold(w, now, 60, 11, FL_UP, true);
        CHECK(w.active == FL_UP);              // nowe naciśnięcie działa
    }
}

static void test_reverse_dead_time() {
    for (uint32_t t0 : STARTS) {
        WindowCtl w; windowInit(w);
        uint32_t now = hold(w, t0, 500, 11, FL_UP, true);
        windowCode(w, now, 22, FL_DOWN, true);
        CHECK(w.active == 0);                  // stop, jeszcze bez nawrotu
        uint32_t stopped = now;
        while (!w.active) {
            now += 10;
            windowTick(w, now);
            windowCode(w, now, 22, FL_DOWN, true);
            CHECK((uint32_t)(now - stopped) <= WINDOW_REVERSE_MS + 10);
        }
        CHECK(w.active == FL_DOWN);
        CHECK((uint32_t)(now - stopped) >= WINDOW_REVERSE_MS);
    }
    // Przerwa dotyczy tylko tej samej szyby i tylko kierunku przeciwnego.
    WindowCtl w; windowInit(w);
    hold(w, 0, 500, 11, FL_UP, true);
    windowCode(w, 500, 33, FR_DOWN, true);
    CHECK(w.active == FR_DOWN);
    windowCode(w, 510, 11, FL_UP, true);
    CHECK(w.active == FL_UP);
    // GÓRA → inna szyba → DÓŁ: przerwa pierwszej szyby wciąż obowiązuje.
    windowCode(w, 520, 33, FR_DOWN, true);
    windowCode(w, 530, 22, FL_DOWN, true);
    CHECK(w.active == 0);
}

static void test_one_button_many_windows() {
    CHECK(windowSafeMask(FL_DOWN | FR_DOWN) == (FL_DOWN | FR_DOWN));
    CHECK(windowSafeMask(FL_UP | FL_DOWN) == 0);
    CHECK(windowSafeMask(FL_UP | FL_DOWN | FR_UP) == FR_UP);
    CHECK(windowSafeMask(0xFF) == 0);
    WindowCtl w; windowInit(w);
    windowCode(w, 0, 5, FL_DOWN | FR_DOWN, true);
    CHECK(w.active == (FL_DOWN | FR_DOWN));
}

static void test_down_needs_tag() {
    WindowCtl w; windowInit(w);
    CHECK(windowCode(w, 0, 5, FL_DOWN, false));        // odmowa zgłoszona...
    CHECK(!windowCode(w, 60, 5, FL_DOWN, false));      // ...raz na naciśnięcie
    CHECK(w.active == 0);
    CHECK(!windowCode(w, 120, 5, FL_DOWN, true));      // tag znaleziony w trakcie
    CHECK(w.active == FL_DOWN);
    CHECK(!windowCode(w, 180, 5, FL_DOWN, false));     // tag „zniknął” w ruchu
    CHECK(w.active == FL_DOWN);
    windowTick(w, 180 + WINDOW_RELEASE_MS);
    CHECK(w.active == 0);
    windowTick(w, 1000);
    CHECK(windowCode(w, 1000, 5, FL_DOWN, false));     // nowe naciśnięcie
    CHECK(!windowCode(w, 1010, 6, FL_UP, false));      // zamykanie bez tagu
    CHECK(w.active == FL_UP);
    // Jeden przycisk: góra jednej i dół drugiej szyby — rusza tylko góra.
    windowInit(w);
    CHECK(windowCode(w, 0, 7, FL_UP | FR_DOWN, false));
    CHECK(w.active == FL_UP);
}

static void test_learned_press_does_not_move() {
    WindowCtl w; windowInit(w);
    windowConsume(w, 0, 5);
    uint32_t now = hold(w, 10, 1000, 5, FL_UP, true);
    CHECK(w.active == 0);
    now = idle(w, now, 300);
    hold(w, now, 60, 5, FL_UP, true);
    CHECK(w.active == FL_UP);
}

static void test_tag_expiry() {
    for (uint32_t t0 : STARTS) {
        TagPresence t = {false, 0};
        tagTick(t, t0);
        CHECK(!t.seen);
        tagSeen(t, t0);
        tagTick(t, t0 + TAG_FRESH_MS - 1);
        CHECK(t.seen);
        tagTick(t, t0 + TAG_FRESH_MS);
        CHECK(!t.seen);
        tagTick(t, t0);                        // pełny obrót licznika
        CHECK(!t.seen);
    }
}

static void test_validation() {
    uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    for (const char* bad : {"", "0011223344", "00112233445G", "0011223344556", "0x1122334455",
                            "00 122334455", "-01122334455"}) {
        CHECK(!parseMac(bad, mac));
        CHECK(mac[0] == 1 && mac[5] == 6);     // bez zmian przy błędzie
    }
    CHECK(parseMac("00a1B2c3D4fF", mac));
    CHECK(mac[0] == 0x00 && mac[1] == 0xA1 && mac[2] == 0xB2 && mac[5] == 0xFF);
    CHECK(macUsable(mac));
    CHECK(parseMac("000000000000", mac) && !macUsable(mac));
    CHECK(parseMac("FFFFFFFFFFFF", mac) && !macUsable(mac));

    CHECK(rssiThresholdValid(-80) && rssiThresholdValid(-120) && rssiThresholdValid(-20));
    for (long bad : {200L, 0L, -1L, -19L, -121L, -200L, 65456L}) CHECK(!rssiThresholdValid(bad));

    CHECK(parseRssi("-067") == -67 && parseRssi("-67") == -67 && parseRssi("-5") == -5);
    for (const char* bad : {"", "-", "67", "-6a", "-0", "-127", "-200", "-0067"})
        CHECK(parseRssi(bad) == BLE_RSSI_NONE);
}

struct Rec { std::string mac; int rssi; };

static std::vector<Rec> scan(const std::string& in) {
    Hm10Parser p; hm10Reset(p);
    std::vector<Rec> out;
    auto push = [&]() {
        char h[13];
        for (int i = 0; i < 6; i++) snprintf(h + 2 * i, 3, "%02X", p.mac[i]);
        out.push_back({h, p.rssi});
    };
    for (char c : in) if (hm10Feed(p, c)) push();
    if (hm10Finish(p)) push();
    return out;
}

static void one(const std::string& in) {
    auto r = scan(in);
    CHECK(r.size() == 1 && r[0].mac == "001122334455" && r[0].rssi == -67);
}

static void test_hm10_formats() {
    one("OK+DISCSOK+DIS0:001122334455OK+RSSI:-067OK+DISCE");
    one("OK+DISCS\r\nOK+DISC:001122334455\r\nOK+RSSI:-67\r\nOK+DISCE\r\n");
    one("OK+DIS0:001122334455:RSSI:-67\r\n");
    one("OK+DIS0:001122334455OK+NAME:iTAGOK+RSSI:-067");      // urwane na końcu skanu
    one("OK+DIS0:001122334455OK+NAME:bardzo dluga nazwa OK urzadzeniaOK+RSSI:-067OK+DISCE");
    one("OK+DIS0:001122334455OK+NAME:112233445566OK+RSSI:-067OK+DISCE");
}

static void test_hm10_many_devices_no_newlines() {
    std::string in = "OK+DISCS";
    char buf[64];
    for (int i = 0; i < 12; i++) {             // dużo dłuższe niż dawny bufor 80 B
        snprintf(buf, sizeof buf, "OK+DIS%d:0011223344%02XOK+RSSI:-%03d", i % 6, i, 40 + i);
        in += buf;
    }
    auto r = scan(in + "OK+DISCE");
    CHECK(r.size() == 12);
    for (int i = 0; i < 12; i++) {
        snprintf(buf, sizeof buf, "0011223344%02X", i);
        CHECK(r[i].mac == buf && r[i].rssi == -(40 + i));
    }
}

static void test_hm10_never_borrows_rssi() {
    // Pierwsze urządzenie bez RSSI nie dostaje poziomu od drugiego.
    auto r = scan("OK+DIS0:AABBCCDDEEFFOK+DIS1:001122334455OK+RSSI:-040");
    CHECK(r.size() == 1 && r[0].mac == "001122334455");
    CHECK(scan("OK+DIS0:AABBCCDDEEFFOK+DISCEOK+RSSI:-040").empty());
    CHECK(scan("OK+RSSI:-040OK+DIS0:AABBCCDDEEFF").empty());
    CHECK(scan("OK+DIS0:AABBCCDDEEFFOK+RSSI:xxOK+RSSI:-040").empty());
    CHECK(scan("OK+DIS0:AABBCCDDEEOK+RSSI:-040").empty());
    CHECK(scan(std::string(5000, 'A')).empty());
    CHECK(scan("OOK+KOK+OOKK++:::OK+OK+").empty());
}

int main() {
    test_hold_and_release();
    test_cutoff_needs_release();
    test_reverse_dead_time();
    test_one_button_many_windows();
    test_down_needs_tag();
    test_learned_press_does_not_move();
    test_tag_expiry();
    test_validation();
    test_hm10_formats();
    test_hm10_many_devices_no_newlines();
    test_hm10_never_borrows_rssi();
    printf("output_controller output_logic: OK (%d)\n", g_checks);
    return 0;
}
