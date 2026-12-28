/*
 * Ekranik 2" — co jest teraz na ekranie: widok, karta, baner
 *
 * CZYSTY C++ (test/test_host.cpp), czas wstrzykiwany.
 *
 * Kolejność pierwszeństwa (wyższa zasłania niższą):
 *   karty na środku:  połączenie > otwarte nadwozie > poważne ostrzeżenie
 *   banery u góry:    przekroczony próg > ostrzeżenie > zbliżający się manewr
 * Guzik najpierw zamyka kartę, a dopiero gdy żadnej nie ma, zmienia widok.
 */
#pragma once

#include <stdint.h>

#include "inputs.h"
#include "protocol.h"

enum View : uint8_t { VIEW_AUTO = 0, VIEW_NAV, VIEW_MUSIC, VIEW_FUEL, VIEW_ENGINE, VIEW_SPEED, VIEW_COUNT };
enum Card : uint8_t { CARD_NONE = 0, CARD_CALL, CARD_DOORS, CARD_ALERT };
enum Banner : uint8_t { BANNER_NONE = 0, BANNER_SPEED, BANNER_ALERT, BANNER_NAV };

enum {
    CALL_CARD_MS = 4000,       // rozmowa: karta na chwilę, potem czas w nagłówku
    SPEED_BANNER_MS = 6000,
    NAV_PEEK_M = 300           // tyle przed manewrem podpowiedź na innym widoku
};

struct UiState {
    uint8_t  view;
    uint8_t  doors_closed;     // otwarte panele, których kartę kierowca zamknął
    uint8_t  call_closed;      // stan połączenia, którego kartę zamknął
    uint32_t alert_closed;     // numer zamkniętego ostrzeżenia
    int32_t  over;             // przekroczony próg [km/h], 0 = nie
    uint32_t over_ms;
    // wynik ui_update():
    Card     card;
    Banner   banner;
};

inline void ui_update(UiState *ui, const ClusterData *d, uint8_t open_mask, uint32_t now)
{
    const bool online = bcm_online(d, now);

    // Zamknięta karta wraca dopiero, gdy otworzy się COŚ NOWEGO.
    ui->doors_closed &= open_mask;
    if (d->call != ui->call_closed) {
        ui->call_closed = 0;
    }
    const int32_t over = online && d->over.ok ? d->over.v : 0;
    if (over != ui->over) {
        ui->over = over;
        ui->over_ms = now;
    }

    const bool call = online && d->call != 0 && ui->call_closed == 0 &&
                      (d->call != 3 || now - d->call_ms < CALL_CARD_MS);
    const bool alert = online && d->alert_id != 0 && d->alert_id != ui->alert_closed;
    ui->card = call                                    ? CARD_CALL
               : (open_mask & ~ui->doors_closed) != 0  ? CARD_DOORS
               : (alert && d->alert_level == 2)        ? CARD_ALERT
                                                       : CARD_NONE;

    const bool peek = online && d->nav[0] != '\0' && ui->view != VIEW_NAV && d->navm.ok &&
                      d->navm.v <= NAV_PEEK_M;
    ui->banner = (ui->over > 0 && now - ui->over_ms < SPEED_BANNER_MS) ? BANNER_SPEED
                 : (alert && d->alert_level == 1)                      ? BANNER_ALERT
                 : peek                                                ? BANNER_NAV
                                                                       : BANNER_NONE;
}

// Krótkie naciśnięcie guzika na manetce (VIEW:NEXT z BCM).
// Zwraca true, gdy zmienił się widok (warto go zapamiętać).
inline bool ui_button(UiState *ui, const ClusterData *d, uint8_t open_mask, uint32_t now)
{
    ui_update(ui, d, open_mask, now);
    switch (ui->card) {
    case CARD_CALL:
        ui->call_closed = d->call;
        return false;
    case CARD_DOORS:
        ui->doors_closed = open_mask;
        return false;
    case CARD_ALERT:
        ui->alert_closed = d->alert_id;
        return false;
    default:
        ui->view = static_cast<uint8_t>((ui->view + 1) % VIEW_COUNT);
        return true;
    }
}
