// Testy ekraniku 2" na hoście: make -C arduino esp32_cluster-test
// Rysowanie sprawdza AddressSanitizer: scenes.h przechodzi przez wszystkie
// widoki, karty i banery, a na końcu przez losowe śmieci z kabla.
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "scenes.h"

static int g_failed = 0;
#define CHECK(cond)                                                       \
    do {                                                                  \
        if (!(cond)) {                                                    \
            std::printf("BŁĄD %s:%d: %s\n", __FILE__, __LINE__, #cond);   \
            g_failed++;                                                   \
        }                                                                 \
    } while (0)

static void test_numbers()
{
    CHECK(parse_num("5.8", 1).v == 58);
    CHECK(parse_num("5", 1).v == 50);
    CHECK(parse_num("5.87", 1).v == 58);
    CHECK(parse_num("-0.4", 1).v == -4);
    CHECK(parse_num("0", 0).ok);
    CHECK(!parse_num("", 0).ok);
    CHECK(!parse_num("-", 0).ok);
    CHECK(!parse_num("12a", 0).ok);
    CHECK(!parse_num("99999999999999", 0).ok);
    CHECK(std::string(tenths({true, -4}).s) == "\xE2\x88\x92" "0,4");
    CHECK(std::string(whole({true, -3}).s) == "\xE2\x88\x92" "3");
    CHECK(std::string(whole({false, 7}).s) == DASH);
    CHECK(std::string(minutes(85).s) == "1:25");
    CHECK(std::string(minutes(3725).s) == "1:02:05");
}

static std::string dist(int m)
{
    Text v;
    const char *unit;
    distance({true, m}, &v, &unit);
    return std::string(v.s) + " " + unit;
}

static void test_distance()
{
    CHECK(dist(0) == "0 m");
    CHECK(dist(347) == "350 m");
    CHECK(dist(994) == "990 m");
    CHECK(dist(996) == "1,0 km");
    CHECK(dist(1249) == "1,2 km");
    CHECK(dist(9960) == "10 km");
    CHECK(dist(56400) == "56 km");
}

static void test_protocol()
{
    ClusterData d = {};
    CHECK(!bcm_online(&d, 0));
    CHECK(apply_line(&d, "PING", 10) == LINE_PING);
    CHECK(bcm_online(&d, 5009) && !bcm_online(&d, 5010));
    feed(&d, "SPEED:87\r\nINST:5.8\nTITLE:Zażółć: gęślą\nNIEZNANY:1\nBARDZODLUGIKLUCZ:2\nbez dwukropka\n", 20);
    CHECK(d.speed.v == 87 && d.inst.v == 58);
    CHECK(std::string(d.title) == "Zażółć: gęślą");
    apply_line(&d, "SPEED:", 30);
    CHECK(!d.speed.ok);
    feed(&d, "CALL:1|Anna Kowalska|600123456\n", 1000);
    CHECK(d.call == 1 && d.call_ms == 1000 && std::string(d.call_number) == "600123456");
    feed(&d, "CALL:1|Anna|600123456\n", 2000);
    CHECK(d.call_ms == 1000);                     // ten sam stan, zegar nie rusza od nowa
    feed(&d, "CALL:7|x|\nALERT:0|2|engine|Tytuł|Opis | z kreską\n", 2000);
    CHECK(d.call == 0 && d.alert_id == 1 && d.alert_level == 2);
    CHECK(std::string(d.alert_title) == "Tytuł" && std::string(d.alert_text) == "Opis ");
    apply_line(&d, "ALERT:", 2000);
    CHECK(d.alert_id == 0);
    feed(&d, "VIEW:NEXT\nVIEW:PREV\n", 2000);
    CHECK(d.view_steps == 1);

    const std::string longline = "TITLE:" + std::string(1000, 'x') + "\nSPEED:50\n";
    feed(&d, longline.c_str(), 2000);
    CHECK(strlen(d.title) == sizeof(d.title) - 1 && d.speed.v == 50);
    // Cięcie nie zostawia połówki dwubajtowej litery
    std::string pl;
    for (int i = 0; i < 60; i++) {
        pl += "ż";
    }
    apply_line(&d, ("ARTIST:" + pl).c_str(), 2000);
    CHECK(strlen(d.artist) == 62);
}

static void test_music_position()
{
    ClusterData d = {};
    feed(&d, "PLAY:1\nDUR:100\nPOS:10\n", 1000);
    CHECK(position_now(&d, 4500) == 13);
    CHECK(position_now(&d, 900000) == 100);
    apply_line(&d, "PLAY:0", 5000);
    CHECK(position_now(&d, 9000) == 10);
}

static void test_text()
{
    CHECK(text_width(&F_BODY, "") == 0);
    CHECK(find_glyph(&F_BODY, 0x416) == find_glyph(&F_BODY, '?'));      // cyrylica
    CHECK(find_glyph(&F_HUGE, 'a') == nullptr);
    // Każdy znak, który sami wypisujemy, musi być w kroju.
    const Font *numeric[] = {&F_BIG, &F_NUM, &F_TITLE, &F_HEAD, &F_BODY, &F_SMALL};
    for (const Font *f : numeric) {
        for (const int cp : {0x2212, 0x2014, int(','), int('0')}) {
            const Glyph *g = find_glyph(f, cp);
            CHECK(g != nullptr && g->cp == cp);
        }
    }
    CHECK(find_glyph(&F_HUGE, 0x2014)->cp == 0x2014);
    for (const char *s : VIEW_NAMES) {
        int pos = 0;
        for (int cp; (cp = utf8_next(s, &pos)) >= 0;) {
            CHECK(find_glyph(&F_LABEL, cp)->cp == cp);
        }
    }
    // Uszkodzone UTF-8 nie wychodzi poza napis i się nie zapętla.
    int pos = 0;
    int n = 0;
    while (utf8_next("\xC5\x82\xC5 a\xE2\x80", &pos) >= 0) {
        n++;
    }
    CHECK(n == 5);

    char line[40];
    const char *rest = wrap_line(&F_BODY, "Jan Kowalski i Orkiestra", text_width(&F_BODY, "Jan Kowalski") + 2, false, line, sizeof(line));
    CHECK(std::string(line) == "Jan Kowalski" && std::string(rest) == " i Orkiestra");
    wrap_line(&F_BODY, "Jan Kowalski i Orkiestra", 110, true, line, sizeof(line));
    CHECK(std::string(line).find("\xE2\x80\xA6") != std::string::npos);
    CHECK(text_width(&F_BODY, line) <= 110);
    CHECK(*wrap_line(&F_BODY, "WWW", 3, false, line, sizeof(line)) == '\0');
}

static void test_symbols()
{
    CHECK(std::string(find_symbol("snow")->name) == "al_snow");
    CHECK(std::string(find_symbol("cos_nowego")->name) == "al_warn");
    CHECK(std::string(find_arrow("rb_7")->name) == "rb_0");
    CHECK(std::string(find_arrow("???")->name) == "neutral");
    CHECK(std::string(compass_point(0)) == "N" && std::string(compass_point(359)) == "N");
    CHECK(std::string(compass_point(22)) == "N" && std::string(compass_point(23)) == "NE");
    CHECK(std::string(compass_point(180)) == "S" && std::string(compass_point(270)) == "W");
    char who[12];
    initials("Żaneta  Ócka Nowak", who, sizeof(who));
    CHECK(std::string(who) == "ŻÓ");
}

static void test_inputs()
{
    InputState s;
    bool a[INPUT_COUNT] = {};
    inputs_init(&s, 0);
    a[IN_DOOR_FL] = true;
    CHECK(inputs_update(&s, a, 10) == 0);                 // drgnięcie
    CHECK(inputs_update(&s, a, 39) == 0);
    CHECK(inputs_update(&s, a, 40) == (1u << IN_DOOR_FL));
    CHECK(inputs_open_mask(&s) == 2);
    a[IN_ABS] = true;
    inputs_update(&s, a, 50);
    inputs_update(&s, a, 90);
    CHECK(input_active(&s, IN_ABS) && inputs_open_mask(&s) == 2);
}

static void test_button_and_cards()
{
    ClusterData d = {};
    UiState ui = {};
    uint32_t now = 1000;
    feed(&d, "SPEED:50\n", now);
    for (int i = 1; i <= VIEW_COUNT; i++) {
        CHECK(ui_button(&ui, &d, 0, now));
        CHECK(ui.view == i % VIEW_COUNT);
    }
    // Drzwi: guzik zamyka kartę, a następne drzwi pokazują ją znowu.
    ui_update(&ui, &d, 0x02, now);
    CHECK(ui.card == CARD_DOORS);
    CHECK(!ui_button(&ui, &d, 0x02, now) && ui.view == VIEW_AUTO);
    ui_update(&ui, &d, 0x02, now);
    CHECK(ui.card == CARD_NONE);
    ui_update(&ui, &d, 0x22, now);
    CHECK(ui.card == CARD_DOORS);
    ui_update(&ui, &d, 0, now);
    ui_update(&ui, &d, 0x02, now);
    CHECK(ui.card == CARD_DOORS);                         // zamknięte i otwarte od nowa
    // Połączenie zasłania drzwi; rozmowa sama znika po chwili.
    feed(&d, "CALL:1|Anna|\n", now);
    ui_update(&ui, &d, 0x02, now);
    CHECK(ui.card == CARD_CALL);
    ui_button(&ui, &d, 0, now);
    ui_update(&ui, &d, 0, now);
    CHECK(ui.card == CARD_NONE);
    feed(&d, "CALL:3|Anna|\n", now);
    ui_update(&ui, &d, 0, now + 100);
    CHECK(ui.card == CARD_CALL);
    ui_update(&ui, &d, 0, now + CALL_CARD_MS);
    CHECK(ui.card == CARD_NONE);
    // Poważne ostrzeżenie: karta, zamknięta nie wraca, następna tak.
    feed(&d, "CALL:0||\nALERT:5|2|temp|A|B\n", now);
    ui_update(&ui, &d, 0, now);
    CHECK(ui.card == CARD_ALERT && ui.banner == BANNER_NONE);
    ui_button(&ui, &d, 0, now);
    ui_update(&ui, &d, 0, now);
    CHECK(ui.card == CARD_NONE);
    feed(&d, "ALERT:6|2|temp|A|B\n", now);
    ui_update(&ui, &d, 0, now);
    CHECK(ui.card == CARD_ALERT);
    // Po utracie BCM zostają tylko drzwi.
    ui_update(&ui, &d, 0x01, now + BCM_TIMEOUT_MS);
    CHECK(ui.card == CARD_DOORS && ui.banner == BANNER_NONE);
}

static void test_banners()
{
    ClusterData d = {};
    UiState ui = {};
    feed(&d, "NAV:right\nNAVM:301\n", 1000);
    ui_update(&ui, &d, 0, 1000);
    CHECK(ui.banner == BANNER_NONE);
    apply_line(&d, "NAVM:300", 1000);
    ui_update(&ui, &d, 0, 1000);
    CHECK(ui.banner == BANNER_NAV);
    ui.view = VIEW_NAV;
    ui_update(&ui, &d, 0, 1000);
    CHECK(ui.banner == BANNER_NONE);
    ui.view = VIEW_AUTO;
    apply_line(&d, "ALERT:1|1|snow|A|B", 1000);
    ui_update(&ui, &d, 0, 1000);
    CHECK(ui.banner == BANNER_ALERT);
    apply_line(&d, "OVER:140", 2000);
    ui_update(&ui, &d, 0, 2000);
    CHECK(ui.banner == BANNER_SPEED);
    ui_update(&ui, &d, 0, 2000 + SPEED_BANNER_MS - 2000);
    apply_line(&d, "PING", 2000 + SPEED_BANNER_MS);
    ui_update(&ui, &d, 0, 2000 + SPEED_BANNER_MS);
    CHECK(ui.banner == BANNER_ALERT && ui.over == 140);   // znak w nagłówku zostaje
}

static void test_drawing()
{
    std::vector<uint16_t> px(SCREEN_W * SCREEN_H);
    std::vector<uint16_t> other(px.size());
    for (const char *theme : {"0", "1", "2"}) {
        for (const Scene &s : SCENES) {
            draw_scene(&s, theme, px.data());
            draw_scene(&s, theme, other.data());
            CHECK(px == other);                           // ta sama scena, ta sama klatka
        }
    }
    // Kontrolka świeci także pod kartą.
    const Scene lamp = {"", VIEW_AUTO, (1u << IN_AIRBAG) | (1u << IN_DOOR_FL), ""};
    const Scene dark = {"", VIEW_AUTO, 1u << IN_DOOR_FL, ""};
    draw_scene(&lamp, "0", px.data());
    draw_scene(&dark, "0", other.data());
    CHECK(px[296 * SCREEN_W + 62] != other[296 * SCREEN_W + 62]);

    // Śmieci z kabla w każdym polu, każdym widoku: nic nie wychodzi poza bufor.
    static const char *const KEYS[] = {
        "TITLE", "ARTIST", "SRC", "NAV", "NAVTXT", "STREET", "CLOCK", "SPEED", "RPM", "GEAR", "HINT", "OVER",
        "INST", "FLOW", "STYLE", "COOL", "RANGE", "EXT", "AVG", "AVG100", "AVGREF", "BATT", "BOOST", "BOOSTW",
        "HEAD", "RUN", "ACC", "NAVM", "NAVS", "CALL", "ALERT", "THEME", "SETSPD", "CRUISE", "PLAY", "POS", "DUR"};
    std::srand(156);
    ClusterData d = {};
    UiState ui = {};
    InputState in;
    Canvas c = {px.data()};
    inputs_init(&in, 0);
    for (int round = 0; round < 400; round++) {
        for (const char *key : KEYS) {
            std::string v = std::string(key) + ":";
            const int kind = std::rand() % 4;
            const int n = std::rand() % 200;
            if (kind == 0) {
                v += std::to_string(std::rand() % 10000000 - 5000000);
            } else {
                for (int i = 0; i < n; i++) {
                    v += kind == 1 ? 'W' : static_cast<char>(kind == 2 ? 1 + std::rand() % 255 : "12|ż"[i % 5]);
                }
            }
            if (std::rand() % 2) {
                apply_line(&d, v.c_str(), 1000);
            }
        }
        ui.view = static_cast<uint8_t>(round % VIEW_COUNT);
        ui_update(&ui, &d, static_cast<uint8_t>(std::rand() % 8 == 0 ? 63 : 0), 1000 + std::rand() % 5000);
        render(&c, &d, &in, &ui, 1000 + std::rand() % 4000);
    }
}

// Okienko w zegarach zasłania brzeg obrazu: może tam być tylko tło i kreski
// biegnące przez całą szerokość.
static void test_window()
{
    std::vector<uint16_t> px(SCREEN_W * SCREEN_H);
    for (const char *theme : {"0", "1", "2"}) {
        for (const Scene &s : SCENES) {
            draw_scene(&s, theme, px.data());
            int hidden = 0;
            for (int y = 0; y < SCREEN_H; y++) {
                const uint16_t *row = px.data() + y * SCREEN_W;
                const bool covered = y < SAFE_Y || y >= SCREEN_H - SAFE_Y;
                for (int x = 0; x < SCREEN_W; x++) {
                    if (covered) {
                        hidden += row[x] != px[y < SAFE_Y ? 0 : px.size() - 1];
                    } else if (x < SAFE_X || x >= SCREEN_W - SAFE_X) {
                        hidden += row[x] != row[0];
                    }
                }
            }
            if (hidden != 0) {
                std::printf("zasłonięte przez okienko: %s, motyw %s\n", s.name, theme);
            }
            CHECK(hidden == 0);
        }
    }
}

int main()
{
    test_numbers();
    test_distance();
    test_protocol();
    test_music_position();
    test_text();
    test_symbols();
    test_inputs();
    test_button_and_cards();
    test_banners();
    test_drawing();
    test_window();
    std::printf(g_failed == 0 ? "esp32_cluster: OK\n" : "esp32_cluster: %d błędów\n", g_failed);
    return g_failed == 0 ? 0 : 1;
}
