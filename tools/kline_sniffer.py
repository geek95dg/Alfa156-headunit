#!/usr/bin/env python3
"""K-Line / KWP2000 — test łącza, podsłuch i skaner PID.

Pięć trybów:

  --probe     TEST ŁĄCZA, od tego zacznij: sprawdza po kolei port, prawdziwą
              prędkość adaptera, echo na przewodzie K i budzi sterownik
              silnika różnymi adresami. Na końcu mówi, co wpisać do
              config/local.yaml albo co jest nie tak.

  --passive   PODSŁUCH: tylko czyta magistralę i dekoduje ramki KWP2000.
              Podłącz drugi adapter RÓWNOLEGLE do K-Line i uruchom
              MES/Multiecuscan — zobaczysz pary request/response, których
              MES używa. To najpewniejsza metoda poznania kodów PID. Opis
              (co właśnie pokazuje MES) wpisujesz w tym samym oknie, a na
              końcu dostajesz zestawienie wszystkich parametrów.

  --usb       NAGRANIE z Windowsa: to samo co --passive, ale z pliku, który
              zrobił Wireshark (USBPcap) na laptopie z MES. Wystarcza jeden
              kabel. Z --csv (nagranie parametrów z MES) samo znajduje,
              który bajt jest którym parametrem, i liczy skalę.

  --scan      SKANER: odpytuje ECU readDataByLocalIdentifier (0x21) dla
              zakresu ID i pokazuje, które zwracają dane. NIE uruchamiaj
              równocześnie z MES ani z modułem obd w BCM — dwóch masterów
              na magistrali = kolizje.

  --replay    Wysyła jedno zapytanie (SID + argumenty, hex) i pokazuje
              odpowiedź. Przyjmuje tylko usługi do odczytu.

Przykłady (z katalogu głównego repo):
    python tools/kline_sniffer.py --probe --port /dev/ttyUSB0
    python tools/kline_sniffer.py --passive --port /dev/ttyUSB1 --log cap.txt
    python tools/kline_sniffer.py --usb nagranie.pcapng --csv mes.csv --notes opisy.txt
    python tools/kline_sniffer.py --scan --port /dev/ttyUSB0 --from 0x01 --to 0x40
    python tools/kline_sniffer.py --replay 21 0B --port /dev/ttyUSB0

Zależności: pyserial (jest w .venv BCM).
"""

import argparse
import datetime
import os
import queue
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from src.obd.kline import (  # noqa: E402
    BAUD_RATE,
    KLine,
    KLineBaudError,
    check_baudrate,
)
from src.obd.frames import (  # noqa: E402
    NRC_NAMES,
    SID_NAMES,
    PassiveDecoder,
    decode_capture,
    parse_frame,
)
from src.obd.edc15c7 import load_live_pids  # noqa: E402
from src.obd.kwp2000 import KWP2000  # noqa: E402
from src.obd import pid_match, usb_capture  # noqa: E402


# Usługi, które --replay może wysłać: same odczyty i podtrzymanie sesji
READ_ONLY_SIDS = {0x18, 0x1A, 0x21, 0x22, 0x3E}


# --- Tryb PASYWNY -----------------------------------------------------------

def _read_notes(notes):
    """Wątek: każdy wiersz wpisany z klawiatury to opis do logu."""
    for text in sys.stdin:
        if text.strip():
            notes.put(text.strip())


def run_passive(args):
    import serial
    print(f"# PODSŁUCH na {args.port} @ {args.baud} baud — Ctrl+C aby zakończyć")
    print("# Uruchom teraz MES/Multiecuscan i wejdź w podgląd parametrów.")
    print("# Opis dopisujesz na żywo: wpisz np. obroty 850 i naciśnij Enter.\n")
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    try:
        check_baudrate(ser, args.baud)
    except KLineBaudError as exc:
        ser.close()
        print(f"! {exc}")
        return 1
    decoder = PassiveDecoder()
    notes = queue.Queue()
    threading.Thread(target=_read_notes, args=(notes,), daemon=True).start()
    # Dopisywanie, nie nadpisywanie: drugi podsłuch nie kasuje pierwszego
    logf = open(args.log, "a", encoding="utf-8") if args.log else None

    def emit(lines):
        for line in lines:
            now = time.time()
            out = f"{time.strftime('%H:%M:%S', time.localtime(now))}.{int(now % 1 * 1000):03d}  {line}"
            print(out)
            if logf:
                logf.write(out + "\n")
                logf.flush()

    try:
        while True:
            chunk = ser.read(ser.in_waiting or 1)
            emit(decoder.feed(chunk) if chunk else decoder.idle())
            while not notes.empty():
                emit([f"# OPIS: {notes.get()}"])
    except KeyboardInterrupt:
        print("\n# Zakończono.")
        emit(decoder.idle())
        emit(decoder.summary())
    finally:
        ser.close()
        if logf:
            logf.close()
    return 0


# --- Nagranie USB z Windowsa ------------------------------------------------

def read_notes(path):
    """Opisy z Windowsa: wiersze ``2026-12-27T14:05:10+01:00 tekst``."""
    notes = []
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            stamp, _, text = line.strip().partition(" ")
            if not stamp:
                continue
            try:
                notes.append((datetime.datetime.fromisoformat(stamp).timestamp(),
                              f"# OPIS: {text.strip()}"))
            except ValueError:
                print(f"! {path}, wiersz {number}: brak daty i godziny, pomijam")
    return notes


def match_report(samples, path):
    """Porównaj nagranie z CSV z MES -> (wiersze raportu, wiersze YAML)."""
    with open(path, "rb") as handle:
        times, columns = pid_match.read_csv(handle.read())
    found, still = pid_match.match(samples, times, columns)
    lines, yaml = [f"DOPASOWANIE do {len(columns)} kolumn z MES"], []
    for m in sorted(found, key=lambda m: -m.quality):
        sure = m.quality >= pid_match.SURE_R and not m.rival
        lines.append(f"  {'PEWNE   ' if sure else 'SPRAWDŹ '} {m.column} | {pid_match.describe(m)}"
                     f" | zgodność {m.quality:.3f}"
                     + (f" | pasuje też {m.rival}" if m.rival else ""))
        yaml += filter(None, [pid_match.yaml_line(m, sure)])
    names = {m.column for m in found}
    missing = [c.name for c in columns if c.name not in names and c.name not in still]
    if missing:
        lines.append(f"  NIE ZNALEZIONO: {', '.join(missing)}")
    if still:
        lines.append(f"  NIE ZMIENIAŁY SIĘ (nagraj jeszcze raz, ruszając nimi): {', '.join(still)}")
    return lines, yaml


def run_usb(args):
    try:
        with open(args.usb, "rb") as handle:
            cable = usb_capture.find_cable(usb_capture.read_devices(handle.read()))
        heard = [c for c in cable.chunks if c.incoming]
        decoder, lines = decode_capture(heard)
        if not decoder.stats:
            # Kabel bez echa: zapytania MES są tylko po stronie wysyłania
            with_sent = decode_capture(cable.chunks)
            if with_sent[0].stats:
                decoder, lines = with_sent
        notes = read_notes(args.notes) if args.notes else []
        report, yaml = match_report(decoder.samples, args.csv) if args.csv else ([], [])
    except (OSError, ValueError) as exc:
        print(f"! {exc}")
        return 1

    out = [f"# Nagranie: {len(heard)} paczek z kabla, prędkości ustawiane przez MES: "
           f"{', '.join(map(str, cable.baudrates)) or 'nie widać (kabel otwarty przed nagraniem)'}"]
    for when, line in sorted(lines + notes, key=lambda x: x[0]):
        stamp = datetime.datetime.fromtimestamp(when)
        out.append(f"{stamp:%H:%M:%S}.{stamp.microsecond // 1000:03d}  {line}")
    end = decoder.summary() + report
    if yaml:
        end += ["", "Do config/local.yaml, do istniejącego bloku obd: (sprawdź z MES na ekranie):",
                "  pids:", *(y[2:] for y in yaml)]
    if args.log:
        with open(args.log, "w", encoding="utf-8") as handle:
            handle.write("\n".join(out + end) + "\n")
        print(out[0])
        print(f"# Wszystkie ramki: {args.log}")
    else:
        print("\n".join(out))
    print("\n".join(end))
    return 0


# --- Łączenie ze sterownikiem (wspólne dla trybów aktywnych) ----------------

FAILURE_HINTS = {
    "no_sync": "cisza (zły adres, zapłon wyłączony albo brak połączenia z pinem 7)",
    "no_key_bytes": "jest 0x55, ale brak bajtów kluczowych (zakłócenia?)",
    "no_echo": "sterownik odpowiada, ale adapter nie słyszy sam siebie",
    "no_ack": "sterownik odpowiada, ale odrzucił potwierdzenie",
}


def open_kline(args):
    """Otwórz adapter; None (i opis problemu na ekranie), gdy się nie da."""
    kl = KLine(args.port, baudrate=args.baud, echo=True)
    try:
        kl.open()
    except KLineBaudError as exc:
        print(f"! Zła prędkość adaptera: {exc}")
        return None
    except Exception as exc:
        print(f"! Nie mogę otworzyć {args.port}: {exc}")
        print("  Sprawdź: ls -l /dev/serial/by-id/ oraz czy BCM nie trzyma portu"
              " (moduł obd wyłączony).")
        return None
    return kl


def wake_ecu(kl, address, fast):
    """Obudź sterownik jednym sposobem. Zwraca (KWP2000 albo None, opis)."""
    kwp = KWP2000(kl, ecu_address=address)
    if fast:
        if kwp.init_fast(wake_up=True):
            return kwp, "odpowiedział"
        return None, "cisza" if kwp.last_nrc is None else f"odmowa 0x{kwp.last_nrc:02X}"
    if kl.five_baud_init(address):
        return kwp, "odpowiedział, key bytes %02X %02X" % kl.key_bytes
    return None, FAILURE_HINTS[kl.last_failure]


def connect(args):
    """Port + init + sesja dla --scan i --replay. Zwraca KWP2000 albo None."""
    kl = open_kline(args)
    if kl is None:
        return None
    kwp, note = wake_ecu(kl, args.ecu, args.fast)
    if kwp is None:
        print(f"! Sterownik 0x{args.ecu:02X}: {note}. Zacznij od --probe.")
    elif kwp.start_session() or kwp.last_nrc is not None:
        return kwp
    else:
        print("! Sterownik nie odpowiada na otwarcie sesji diagnostycznej.")
    kl.close()
    return None


# --- Tryb TESTU ŁĄCZA -------------------------------------------------------

# Adresy silnika spotykane w KWP2000. Dla EDC15C7 w Alfie 156 nie mamy
# potwierdzonego, dlatego test próbuje wszystkich.
PROBE_ADDRESSES = (0x01, 0x10, 0x11, 0x12, 0x33)


def configured_pids():
    """obd.pids z konfiguracji BCM (razem z local.yaml)."""
    from src.core.config import BCMConfig
    try:
        return load_live_pids(BCMConfig().get("obd.pids"))
    except Exception as exc:        # test łącza ma działać także bez konfiguracji
        print(f"  (nie czytam konfiguracji: {exc})")
        return []


def run_probe(args):
    print(f"# TEST ŁĄCZA K-Line na {args.port}. Zapłon ON, silnik zgaszony,")
    print("# MES zamknięty, moduł obd w BCM wyłączony.\n")

    kl = open_kline(args)
    if kl is None:
        return 1
    print(f"[1/3] Port i prędkość {args.baud}: OK")

    if not kl.echo_test():
        print("[2/3] Echo na przewodzie K: BRAK")
        print("  Adapter nie słyszy własnego bajtu. Sprawdź kolejno: 12 V na pinie 16")
        print("  gniazda OBD (zasila kostkę w kablu), masę (piny 4 i 5), a w module")
        print("  L9637D: VS, VCC 5 V, opornik 510 Ω z K do +12 V, zamienione TX/RX.")
        kl.close()
        return 1
    print("[2/3] Echo na przewodzie K: OK")

    print("[3/3] Budzenie sterownika (do 40 s):")
    addresses = [args.ecu] if args.ecu is not None else PROBE_ADDRESSES
    kwp = None
    fast = False
    # Tak budzi go MES w tym aucie; reszta na wypadek innego sterownika
    tries = [(a, f) for f in (False, True) for a in addresses]
    for address, fast in sorted(tries, key=lambda t: t != (0x10, True)):
        kwp, note = wake_ecu(kl, address, fast)
        print(f"  {'fast init ' if fast else '5-baud init'} 0x{address:02X}: {note}")
        if kwp:
            break
        time.sleep(0.5)
    if kwp is None:
        print("\n! Żaden wariant nie zadziałał. Echo jest, więc adapter żyje: sprawdź")
        print("  zapłon i ciągłość K do pinu 7, a potem podsłuchaj MES (--passive),")
        print("  żeby zobaczyć, jak on budzi ten sterownik.")
        kl.close()
        return 1

    session = kwp.start_session()
    ident = kwp.read_ecu_id()
    codes = kwp.read_dtcs()
    print(f"\n# Sesja diagnostyczna: {'otwarta' if session else 'domyślna'}")
    if ident:
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in ident)
        print(f"# Identyfikacja: {ident.hex(' ')}  |{text}|")
    print("# Kody błędów: " + ("brak odpowiedzi" if codes is None else
                              ", ".join(f"0x{c:04X}" for c, _ in codes) or "brak"))
    print("# Wartości z obd.pids (porównaj z zegarami):")
    for pid in configured_pids():
        raw = kwp.read_local_id(pid.local_id)
        try:
            shown = "brak odpowiedzi" if raw is None else f"{pid.decode(raw):g}  ({raw.hex(' ')})"
        except ValueError as exc:
            shown = str(exc)
        print(f"  {pid.event_topic:26} {shown}")
    kwp.stop_session()
    kl.close()
    print("\n# Łącze działa. Wpisz do config/local.yaml:")
    print("obd:")
    print("  use_real_hardware: true")
    print(f"  fast_init: {'true' if fast else 'false'}")
    print("serial:")
    print("  kline:")
    print(f"    port_x86: {args.port}")
    print(f"    ecu_address: {kwp.ecu_address}")
    return 0


# --- Tryb SKANERA -----------------------------------------------------------

def run_scan(args):
    print(f"# SKANER readDataByLocalIdentifier na {args.port}")
    print(f"# Zakres ID: 0x{args.range_from:02X}..0x{args.range_to:02X}")
    print("# UWAGA: odłącz MES — tylko jeden master na magistrali.\n")
    kwp = connect(args)
    if kwp is None:
        return 1

    found = silences = 0
    for lid in range(args.range_from, args.range_to + 1):
        raw = kwp.read_local_id(lid)
        if raw:
            print(f"  ID 0x{lid:02X}  ->  {raw.hex(' ')}  ({len(raw)} B)")
            found += 1
        silences = silences + 1 if raw is None and kwp.last_nrc is None else 0
        if silences == 5:
            print(f"! Sterownik zamilkł przy ID 0x{lid:02X} — przerywam.")
            break

    kwp.stop_session()
    kwp.kline.close()
    print(f"\n# Znaleziono {found} aktywnych ID. Po ustaleniu skali wpisz je do "
          "obd.pids w config/local.yaml (docs/KLINE_SNIFFING.md §5).")
    return 0


# --- Tryb REPLAY (jedno zapytanie) ------------------------------------------

def run_replay(args):
    sid, params = args.replay[0], bytes(args.replay[1:])
    if sid not in READ_ONLY_SIDS:
        allowed = ", ".join(f"{s:02X}" for s in sorted(READ_ONLY_SIDS))
        print(f"! Usługa 0x{sid:02X} nie jest odczytem. Dozwolone: {allowed}.")
        print("  Podaj samo SID i argumenty, bez nagłówka i sumy (np. 21 0B).")
        return 2
    kwp = connect(args)
    if kwp is None:
        return 1
    result = kwp.request(sid, params)
    if result:
        print(f"# Odpowiedź: {result[0]:02x} {result[1].hex(' ')}")
    elif kwp.last_nrc is not None:
        nrc = kwp.last_nrc
        print(f"# Odmowa: 0x{nrc:02X} {NRC_NAMES.get(nrc, '')}")
    else:
        print("# Brak odpowiedzi (timeout).")
    kwp.stop_session()
    kwp.kline.close()
    return 0 if result else 1


def main():
    ap = argparse.ArgumentParser(description="K-Line / KWP2000: test łącza, podsłuch, skaner PID")
    ap.add_argument("--port", default="/dev/ttyUSB0", help="Port szeregowy adaptera")
    ap.add_argument("--baud", type=int, default=BAUD_RATE, help="Baud (domyślnie 10400)")
    ap.add_argument("--ecu", type=lambda x: int(x, 0), default=None,
                    help="Adres ECU (domyślnie 0x01; --probe próbuje kilku)")
    ap.add_argument("--fast", action="store_true",
                    help="--scan/--replay: fast init zamiast 5-baud (wynik --probe)")
    ap.add_argument("--log", default=None, help="Zapisuj podsłuch do pliku")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true", help="Test łącza, od tego zacznij")
    mode.add_argument("--passive", action="store_true", help="Tryb podsłuchu")
    mode.add_argument("--usb", metavar="PLIK", help="Nagranie USB z Wiresharka (Windows)")
    mode.add_argument("--scan", action="store_true", help="Aktywny skan PID")
    mode.add_argument("--replay", nargs="+", metavar="HEX",
                      type=lambda x: bytes([int(x, 16)])[0],
                      help="Jedno zapytanie do odczytu: SID i argumenty (np. 21 0B)")
    ap.add_argument("--csv", default=None, help="--usb: nagranie parametrów z MES (CSV)")
    ap.add_argument("--notes", default=None, help="--usb: plik z opisami i godziną")
    ap.add_argument("--from", dest="range_from", type=lambda x: int(x, 0),
                    default=0x01, help="--scan: pierwsze ID")
    ap.add_argument("--to", dest="range_to", type=lambda x: int(x, 0),
                    default=0x40, help="--scan: ostatnie ID")
    args = ap.parse_args()

    if args.probe:
        return run_probe(args)
    if args.passive:
        return run_passive(args)
    if args.usb:
        return run_usb(args)
    if args.ecu is None:
        args.ecu = 0x01
    return run_scan(args) if args.scan else run_replay(args)


if __name__ == "__main__":
    sys.exit(main())
