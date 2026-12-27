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
import re
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from src.obd.kline import (  # noqa: E402
    BAUD_RATE,
    KLine,
    KLineBaudError,
    check_baudrate,
    header_layout,
)
from src.obd.kwp2000 import KWP2000  # noqa: E402
from src.obd import pid_match, usb_capture  # noqa: E402


# --- Dekoder ramek KWP2000 (współdzielony przez tryby) ----------------------

# Znane nazwy usług (SID) — żeby log był czytelny
SID_NAMES = {
    0x10: "startDiagnosticSession",
    0x11: "ecuReset",
    0x14: "clearDiagnosticInformation",
    0x18: "readDTCByStatus",
    0x1A: "readEcuIdentification",
    0x20: "stopDiagnosticSession",
    0x21: "readDataByLocalIdentifier",
    0x22: "readDataByCommonIdentifier",
    0x23: "readMemoryByAddress",
    0x27: "securityAccess",
    0x2E: "writeDataByCommonId",
    0x30: "inputOutputControl",
    0x31: "startRoutineByLocalId",
    0x3E: "testerPresent",
    0x81: "startCommunication",
    0x82: "stopCommunication",
}
# Usługi, które --replay może wysłać: same odczyty i podtrzymanie sesji
READ_ONLY_SIDS = {0x18, 0x1A, 0x21, 0x22, 0x3E}

# Kody błędu (NRC) w odpowiedzi negatywnej 0x7F
NRC_NAMES = {
    0x10: "generalReject",
    0x11: "serviceNotSupported",
    0x12: "subFunctionNotSupported",
    0x21: "busyRepeatRequest",
    0x22: "conditionsNotCorrect",
    0x31: "requestOutOfRange",
    0x33: "securityAccessDenied",
    0x78: "responsePending",
}


def parse_frame(buf: bytes):
    """Rozłóż jedną ramkę KWP2000 na (długość_całkowita, opis) albo (0, None).

    Format ISO 14230:
      [fmt] [target] [source] [len] [dane...] [checksum]
      fmt: bit 7 = są bajty adresów, bity 5-0 = długość danych;
      długość 0 w fmt → osobny bajt długości za adresami.
    """
    if len(buf) < 4:
        return 0, None
    has_address, data_len = header_layout(buf[0])
    hdr = 3 if has_address else 1
    if not data_len:
        data_len = buf[hdr]
        hdr += 1
        if not data_len:
            return 1, None  # same zera to śmieci po impulsie init, nie ramka

    total = hdr + data_len + 1  # +1 checksum
    if len(buf) < total:
        return 0, None  # niekompletna — czekaj na resztę

    frame = buf[:total]
    if (sum(frame[:-1]) & 0xFF) != frame[-1]:
        return 1, None  # zła suma — przesuń o 1 i spróbuj resync

    data = frame[hdr:hdr + data_len]
    sid = data[0] if data else None

    if sid == 0x7F and len(data) >= 3:
        svc = SID_NAMES.get(data[1], f"0x{data[1]:02X}")
        nrc = NRC_NAMES.get(data[2], f"0x{data[2]:02X}")
        desc = f"NEG  {svc} -> {nrc}"
    elif sid is not None and sid >= 0x40 and (sid - 0x40) in SID_NAMES:
        svc = SID_NAMES[sid - 0x40]
        desc = f"RESP {svc}  data={data[1:].hex(' ')}"
    else:
        svc = SID_NAMES.get(sid, f"0x{sid:02X}" if sid is not None else "?")
        desc = f"REQ  {svc}  args={data[1:].hex(' ')}"

    who = f"{frame[2]:02X}->{frame[1]:02X}" if has_address else "??->??"
    line = f"[{who}] {frame.hex(' ')}  |  {desc}"
    return total, line


# --- Tryb PASYWNY -----------------------------------------------------------

class PassiveDecoder:
    """Składa podsłuchane bajty w ramki i zbiera zestawienie parametrów.

    Nic nie ginie: bajty, które nie są ramką KWP2000 (impuls init, zakłócenia,
    inny protokół), wychodzą jako wiersz ``SUROWE``.
    """

    def __init__(self):
        self._buf = bytearray()
        self._raw = bytearray()
        self._request = None  # ostatnie zapytanie: SID + argumenty
        self.stats = {}       # zapytanie -> [liczba, min bajtów, max bajtów]
        # Tylko --usb: zapytanie -> [(czas, bajty)], czas ustawia wywołujący.
        # Podsłuch na żywo trwa godzinami, więc sam niczego nie gromadzi.
        self.samples = None
        self.now = 0.0

    def feed(self, chunk):
        """Dołóż bajty z portu i zwróć gotowe wiersze."""
        self._buf.extend(chunk)
        lines = []
        while len(self._buf) >= 4:
            consumed, line = parse_frame(bytes(self._buf))
            if not consumed:
                break  # niekompletna ramka: dobierz więcej bajtów
            if line:
                lines += self._take_raw()
                self._count(bytes(self._buf[:consumed]))
                lines.append(line)
            else:
                self._raw += self._buf[:consumed]
            del self._buf[:consumed]
        return lines

    def idle(self):
        """Na przewodzie cisza: to, co zostało w buforze, nie jest całą ramką.

        Fałszywa długość w śmieciach nie może zatrzymać prawdziwej ramki za
        nimi, więc przesuwaj się po bajcie aż do końca bufora."""
        lines = []
        while self._buf:
            self._raw.append(self._buf.pop(0))
            lines += self.feed(b"")
        return lines + self._take_raw()

    def _take_raw(self):
        if not self._raw:
            return []
        line = f"SUROWE {self._raw.hex(' ')}"
        self._raw.clear()
        return [line]

    def _count(self, frame):
        has_address, data_len = header_layout(frame[0])
        start = (3 if has_address else 1) + (0 if data_len else 1)
        data = frame[start:-1]
        if data[0] == 0x7F:
            return
        if self._request is None or data[0] != self._request[0] + 0x40:
            self._request = data
            return
        # W odpowiedzi 0x61/0x62 najpierw wraca samo ID, dalej jest wartość.
        skip = {0x21: 2, 0x22: 3}.get(self._request[0], 1)
        value = data[skip:]
        if self.samples is not None:
            self.samples.setdefault(self._request, []).append((self.now, value))
        old = self.stats.get(self._request)
        if old is None or len(old[1]) != len(value):
            self.stats[self._request] = [1, value, value]
        else:
            old[0] += 1
            old[1] = bytes(map(min, old[1], value))
            old[2] = bytes(map(max, old[2], value))

    def summary(self):
        """Zestawienie: każde zapytanie z odpowiedzią, bajty min i max."""
        if not self.stats:
            return ["ZESTAWIENIE: nie było żadnej pary zapytanie-odpowiedź"]
        lines = ["ZESTAWIENIE (zapytanie | ile razy | bajty wartości: min / max)"]
        for request, (count, low, high) in sorted(self.stats.items()):
            changed = [str(i) for i, (x, y) in enumerate(zip(low, high)) if x != y]
            lines.append(
                f"  {request.hex(' '):<12} | {count:>5} | {low.hex(' ')} / {high.hex(' ')}"
                f" | zmieniały się: {', '.join(changed) or 'żaden'}")
        return lines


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

GAP_S = 0.2     # tyle ciszy = ramka skończona (jak timeout w --passive)


def decode_capture(chunks):
    """Bajty z nagrania -> (dekoder z próbkami, [(czas, wiersz)])."""
    decoder = PassiveDecoder()
    decoder.samples = {}
    lines = []
    for when, _, data in chunks:
        if when - decoder.now > GAP_S:
            lines += [(decoder.now, line) for line in decoder.idle()]
        decoder.now = when
        lines += [(when, line) for line in decoder.feed(data)]
    return decoder, lines + [(decoder.now, line) for line in decoder.idle()]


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
        where = f"{m.request.hex(' ')} | pos {m.pos}"
        if m.bit is None:
            where += f", bytes {m.size}, scale {m.scale:g}, offset {m.offset:g}" \
                     + (", signed" if m.signed else "")
        else:
            where += f", bit {m.bit} (1 = {m.on_text})"
        lines.append(f"  {'PEWNE   ' if sure else 'SPRAWDŹ '} {m.column} | {where}"
                     f" | zgodność {m.quality:.3f}"
                     + (f" | pasuje też {m.rival}" if m.rival else ""))
        topic = pid_match.topic_for(m.column)
        if topic and m.bit is None and len(m.request) == 2 and m.request[0] == 0x21:
            yaml.append(f"    {'' if sure else '# '}- {{topic: {topic}, id: 0x{m.request[1]:02X},"
                        f" pos: {m.pos}, bytes: {m.size}, scale: {m.scale:g},"
                        f" offset: {m.offset:g}{', signed: true' if m.signed else ''}}}"
                        f"  # {m.column}")
        elif m.bit is not None and len(m.request) == 2 and m.request[0] == 0x21 \
                and re.search("cruise|tempomat", m.column, re.I):
            # Zawsze jako komentarz: MES ma kilka stanów tempomatu, a BCM
            # potrzebuje tego, który mówi „teraz trzyma prędkość”.
            yaml.append(f"    # - {{topic: vehicle.cruise, id: 0x{m.request[1]:02X}, pos: {m.pos},"
                        f" bit: {m.bit}}}  # {m.column}, 1 = {m.on_text}")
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
    for address, fast in [(a, f) for f in (False, True) for a in addresses]:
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
