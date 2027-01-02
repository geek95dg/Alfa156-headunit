/*
 * Ekranik 2" w zegarach — ESP32-S3 N16R8 + IPS ST7789 240x320
 *
 * Sześć widoków przełączanych guzikiem na manetce (Auto, Nawigacja, Muzyka,
 * Spalanie, Silnik, Prędkość), karty (połączenie, otwarte drzwi, poważne
 * ostrzeżenie) i banery. Dane przysyła BCM po USB (src/dashboard/esp32_link.py),
 * kontrolki i krańcówki drzwi idą wprost z auta przez transoptory.
 *
 * Ten plik to WYŁĄCZNIE wejście i wyjście. Reszta jest czystym C++ i ma testy
 * na hoście (make -C arduino esp32_cluster-test):
 *
 *   protocol.h   linie z BCM -> ClusterData
 *   inputs.h     odfiltrowanie drgań wejść
 *   ui_state.h   co jest na wierzchu: widok, karta czy baner
 *   views.h      wygląd; podgląd bez płytki: make esp32_cluster-preview
 *   gfx.h        rysowanie do bufora klatki
 *   assets_*.h   wygenerowane: tools/esp32_cluster_assets.py
 *
 * --- Piny (jak w ekraniku 1,8": docs/SCHEMATY_POLACZEN.md) ---
 *   Panel SPI:  SCK=12  MOSI=11  CS=10  DC=13  RST=14  BL=21 (PWM)
 *     Sam panel (bez płytki) nie ma tranzystora podświetlenia: BL idzie na
 *     bramkę MOSFET-a N, nigdy wprost na diody (biorą do 60 mA).
 *   Wejścia z PC817, INPUT_PULLUP, stan aktywny LOW:
 *     ABS=4  hamulec=5  poduszka=6  immobilizer=7
 *     maska=1  drzwi FL=15  FR=16  RL=17  RR=18  bagażnik=2
 *   Zajęte na N16R8: 0, 3, 45, 46 (start), 19, 20 (USB), 26-37 (flash i PSRAM).
 *
 * Panel ma odwrócone barwy (negatyw)? Zmień PANEL_INVERT na 0. Moduły
 * IPS potrzebują 1, starsze TN 0; czerwony i niebieski zamienia PANEL_BGR.
 * Obraz do góry nogami? PANEL_FLIP na 1.
 */
#if !defined(ARDUINO_ARCH_ESP32)
#error "Ten szkic jest pod ESP32-S3 (fqbn esp32:esp32:esp32s3)."
#endif

#include <Preferences.h>
#include <SPI.h>
#include <esp_heap_caps.h>

#include "inputs.h"
#include "protocol.h"
#include "ui_state.h"
#include "views.h"

#ifndef PANEL_INVERT
#define PANEL_INVERT 1
#endif
#ifndef PANEL_BGR
#define PANEL_BGR 0
#endif
#ifndef PANEL_FLIP
#define PANEL_FLIP 0
#endif

enum {
    PIN_SCK = 12, PIN_MOSI = 11, PIN_CS = 10, PIN_DC = 13, PIN_RST = 14, PIN_BL = 21,
    SPI_HZ = 40000000,
    FRAME_MS = 50,              // najwyżej 20 klatek na sekundę
    READY_EVERY_MS = 3000,      // przedstawianie się, dopóki BCM milczy
    BL_FREQ_HZ = 5000, BL_BITS = 8, BL_DUTY = 220,
    RX_PER_LOOP = 1024
};

// Kolejność jak InputId w inputs.h.
static const uint8_t INPUT_PINS[INPUT_COUNT] = {4, 5, 6, 7, 1, 15, 16, 17, 18, 2};

static ClusterData   g_data;
static LineAssembler g_line;
static InputState    g_inputs;
static UiState       g_ui;
static Preferences   g_store;
static Canvas        g_canvas;          // klatka właśnie rysowana
static uint16_t     *g_shown;           // klatka, która wisi na panelu
static uint32_t      g_frame_ms, g_ready_ms;

// --- panel ST7789 -------------------------------------------------------------------

static void panelCommand(uint8_t command, const uint8_t *data = nullptr, size_t len = 0)
{
    digitalWrite(PIN_DC, LOW);
    SPI.write(command);
    digitalWrite(PIN_DC, HIGH);
    if (len > 0) {
        SPI.writeBytes(data, len);
    }
}

static void panelInit(void)
{
    pinMode(PIN_CS, OUTPUT);
    pinMode(PIN_DC, OUTPUT);
    pinMode(PIN_RST, OUTPUT);
    digitalWrite(PIN_CS, HIGH);
    digitalWrite(PIN_RST, LOW);
    delay(20);
    digitalWrite(PIN_RST, HIGH);
    delay(130);

    SPI.begin(PIN_SCK, -1, PIN_MOSI, -1);
    // Panel jest jedynym urządzeniem na tej magistrali: transakcja i CS
    // zostają otwarte na stałe.
    SPI.beginTransaction(SPISettings(SPI_HZ, MSBFIRST, SPI_MODE0));
    digitalWrite(PIN_CS, LOW);

    const uint8_t madctl = (PANEL_BGR ? 0x08 : 0x00) | (PANEL_FLIP ? 0xC0 : 0x00);
    const uint8_t colmod = 0x55;                      // 16 bitów na piksel
    panelCommand(0x11);                               // SLPOUT
    delay(120);
    panelCommand(0x3A, &colmod, 1);                   // COLMOD
    panelCommand(0x36, &madctl, 1);                   // MADCTL: pionowo
    panelCommand(PANEL_INVERT ? 0x21 : 0x20);         // INVON / INVOFF
    panelCommand(0x13);                               // NORON
    panelCommand(0x29);                               // DISPON
}

// Wiersze first..last klatki na panel.
static void panelPush(int first, int last)
{
    const uint8_t cols[4] = {0, 0, 0, SCREEN_W - 1};
    const uint8_t rows[4] = {static_cast<uint8_t>(first >> 8), static_cast<uint8_t>(first),
                             static_cast<uint8_t>(last >> 8), static_cast<uint8_t>(last)};
    panelCommand(0x2A, cols, sizeof(cols));           // CASET
    panelCommand(0x2B, rows, sizeof(rows));           // RASET
    panelCommand(0x2C);                               // RAMWR
    // writePixels sam zamienia kolejność bajtów na tę, której chce panel
    SPI.writePixels(g_canvas.px + first * SCREEN_W,
                    static_cast<uint32_t>(last - first + 1) * SCREEN_W * sizeof(uint16_t));
}

// Wysyła tylko pasma wierszy, które różnią się od obrazu na panelu.
static void showFrame(bool all)
{
    int from = -1;
    for (int y = 0; y <= SCREEN_H; y++) {
        const uint16_t *row = g_canvas.px + y * SCREEN_W;
        const bool changed = y < SCREEN_H &&
                             (all || memcmp(row, g_shown + y * SCREEN_W, SCREEN_W * sizeof(uint16_t)) != 0);
        if (changed) {
            memcpy(g_shown + y * SCREEN_W, row, SCREEN_W * sizeof(uint16_t));
            from = from < 0 ? y : from;
        } else if (from >= 0) {
            panelPush(from, y - 1);
            from = -1;
        }
    }
}

// --- wejścia, port, pamięć widoku -----------------------------------------------------

static void readInputs(bool *active)
{
    for (int i = 0; i < INPUT_COUNT; i++) {
        active[i] = digitalRead(INPUT_PINS[i]) == LOW;    // PC817 zwiera do masy
    }
}

static void sayViews(void)
{
    Serial.printf("VIEWS:%d\n", static_cast<int>(VIEW_COUNT));
}

static void sayReady(uint32_t now)
{
    g_ready_ms = now;
    if (Serial) {                     // bez odbiorcy zapis do CDC mógłby czekać
        Serial.println("READY");      // BCM odpowie pełnym stanem
        sayViews();
    }
}

static void pumpSerial(uint32_t now)
{
    for (int i = 0; i < RX_PER_LOOP && Serial.available() > 0; i++) {
        if (line_feed(&g_line, static_cast<char>(Serial.read())) &&
            apply_line(&g_data, g_line.buf, now) == LINE_PING) {
            Serial.println("PONG");
            sayViews();               // BCM mógł wrócić, zanim zauważyliśmy ciszę
        }
    }
    while (g_data.view_steps > 0) {
        g_data.view_steps--;
        if (ui_button(&g_ui, &g_data, inputs_open_mask(&g_inputs), now)) {
            g_store.putUChar("view", g_ui.view);
        }
    }
    if (!bcm_online(&g_data, now) && now - g_ready_ms >= READY_EVERY_MS) {
        sayReady(now);
    }
}

static void drawFrame(uint32_t now, bool all)
{
    ui_update(&g_ui, &g_data, inputs_open_mask(&g_inputs), now);
    render(&g_canvas, &g_data, &g_inputs, &g_ui, now);
    showFrame(all);
}

// Rysujemy w szybkiej pamięci wewnętrznej; gdy zabraknie jednego kawałka
// 150 KB, w PSRAM (wolniej, ale działa).
static uint16_t *allocFrame(uint32_t caps)
{
    const size_t size = static_cast<size_t>(SCREEN_W) * SCREEN_H * sizeof(uint16_t);
    void *p = heap_caps_calloc(1, size, caps | MALLOC_CAP_8BIT);
    return static_cast<uint16_t *>(p != nullptr ? p : heap_caps_calloc(1, size, MALLOC_CAP_8BIT));
}

// -----------------------------------------------------------------------------------------

void setup()
{
    for (const uint8_t pin : INPUT_PINS) {
        pinMode(pin, INPUT_PULLUP);
    }
    // Zgaszone podświetlenie, dopóki w pamięci panelu są śmieci.
    ledcAttach(PIN_BL, BL_FREQ_HZ, BL_BITS);
    ledcWrite(PIN_BL, 0);

    Serial.setRxBufferSize(2048);     // pełny stan po READY to około 1 KB
    Serial.begin(115200);

    g_canvas.px = allocFrame(MALLOC_CAP_INTERNAL);
    g_shown = allocFrame(MALLOC_CAP_SPIRAM);
    if (g_canvas.px == nullptr || g_shown == nullptr) {
        for (;;) {                    // płytka bez PSRAM: ekran zostaje ciemny
            Serial.println("ERROR: brak pamięci na klatkę, włącz PSRAM");
            delay(2000);
        }
    }

    g_store.begin("cluster", false);
    const uint8_t view = g_store.getUChar("view", VIEW_AUTO);
    g_ui.view = view < VIEW_COUNT ? view : static_cast<uint8_t>(VIEW_AUTO);

    const uint32_t now = millis();
    bool active[INPUT_COUNT];
    readInputs(active);
    inputs_init(&g_inputs, now);
    inputs_preset(&g_inputs, active, now);

    panelInit();
    drawFrame(now, true);
    for (int duty = 0; duty <= BL_DUTY; duty += 4) {
        ledcWrite(PIN_BL, duty);
        delay(2);
    }
    sayReady(now);
}

void loop()
{
    const uint32_t now = millis();
    bool active[INPUT_COUNT];
    readInputs(active);
    inputs_update(&g_inputs, active, now);
    pumpSerial(now);
    if (now - g_frame_ms >= FRAME_MS) {
        g_frame_ms = now;
        drawFrame(now, false);
    }
}
