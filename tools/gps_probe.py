#!/usr/bin/env python3
"""Rozpoznanie odbiornika GPS na porcie szeregowym: prędkość, układ, fix.

Po co: moduł bez oznaczeń (np. wyjęty z wideorejestratora) trzeba najpierw
poznać — jaką ma prędkość UART i czy w ogóle widzi satelity — zanim wpisze
się go do ``hardware.gps`` w ``config/local.yaml``.

Co robi:

1. Próbuje kolejnych prędkości, aż trafi na zdania NMEA z poprawną sumą
   kontrolną (:data:`BAUDS`).
2. Przez ``--seconds`` czyta dalej tym samym parserem, którego używa BCM
   (src/location/gps.py) — „fix” tutaj znaczy „fix” także w headunicie.
3. Zgaduje układ z tekstów, które odbiornik wypisuje PO WŁĄCZENIU ZASILANIA
   (``$GPTXT`` itp.) — dlatego w trakcie czytania warto na chwilę odłączyć
   i podłączyć przewód zasilania modułu.
4. Wypisuje gotowy fragment konfiguracji.

Bezpieczeństwo: domyślnie tylko CZYTA. ``--ask`` wysyła zapytania o wersję
(nic nie zapisują w module) i wymaga podłączonego RXD. Współrzędne nie są
wypisywane bez ``--show-position``, więc wynik można wkleić na czat.

Port musi być wolny: zatrzymaj BCM (``sudo systemctl stop
bcm-ignition-watcher bcm-headunit``). Nie uruchamiaj na porcie Arduino —
otwarcie portu resetuje Nano.

Przykłady:
    python tools/gps_probe.py                      # lista portów
    python tools/gps_probe.py --port /dev/ttyUSB0
    python tools/gps_probe.py --port /dev/ttyUSB0 --ask --seconds 120
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.location.gps import NMEAParser, _valid_serial_port  # noqa: E402

#: Najczęstsze prędkości odbiorników, od najbardziej prawdopodobnej.
BAUDS = (9600, 38400, 115200, 57600, 19200, 4800)
#: Odbiornik nadaje co sekundę; 2,5 s daje co najmniej dwie serie.
BAUD_WINDOW_S = 2.5
#: Tyle poprawnych sum kontrolnych rozstrzyga o prędkości (jedna mogłaby
#: być przypadkiem: suma ma tylko 8 bitów).
MIN_VALID = 2
#: Bufor na niedokończoną linię; więcej bez znaku nowej linii to szum.
MAX_PENDING = 4096

#: Wzorzec w tekście odbiornika → układ. Kolejność ma znaczenie.
CHIP_HINTS = (
    (re.compile(r"u-?blox", re.I), "u-blox"),
    (re.compile(r"AT6558|URANUS|CASIC|PCAS|ZHONGKEWEI", re.I),
     "AT6558 / CASIC (Zhongkewei)"),
    (re.compile(r"\$PMTK|\$PAIR|\bAG33\d\d|\bMT33\d\d|AXN", re.I), "MediaTek / Airoha"),
    (re.compile(r"\$PSRF|SiRF", re.I), "SiRF"),
)


def nmea_sentence(body: str) -> bytes:
    """``PMTK605`` → ``$PMTK605*31\\r\\n``."""
    checksum = 0
    for ch in body:
        checksum ^= ord(ch)
    return f"${body}*{checksum:02X}\r\n".encode("ascii")


#: Zapytania o wersję (``--ask``): MediaTek, Airoha, CASIC i u-blox
#: (UBX-MON-VER, ramka binarna). Same odczyty, bez zmiany ustawień.
VERSION_QUERIES = (
    nmea_sentence("PMTK605"),
    nmea_sentence("PAIR020"),
    nmea_sentence("PCAS06,0"),
    bytes.fromhex("B5620A0400000E34"),
)


def valid_sentence(raw: bytes) -> Optional[str]:
    """Zdanie ``$…*hh`` z poprawną sumą kontrolną jako tekst, inaczej None."""
    start = raw.rfind(b"$")
    if start < 0:
        return None
    text = raw[start:].strip()
    if len(text) < 9 or text[-3:-2] != b"*":
        return None
    try:
        expected = int(text[-2:], 16)
        decoded = text.decode("ascii")
    except ValueError:                  # także UnicodeDecodeError
        return None
    if not decoded.isprintable():
        return None
    computed = 0
    for byte in text[1:-3]:
        computed ^= byte
    return decoded if computed == expected else None


class Report:
    """To, czego dowiedzieliśmy się z jednego nasłuchu."""

    def __init__(self) -> None:
        self.parser = NMEAParser()
        self.sentences = 0
        self.types: dict[str, int] = {}
        self.texts: list[str] = []          # komunikaty odbiornika, bez pozycji
        self.in_view: dict[str, int] = {}   # system → satelity w zasięgu
        self.chip: Optional[str] = None

    def add(self, sentence: str) -> None:
        self.sentences += 1
        head = sentence[1:].split(",", 1)[0].split("*", 1)[0]
        self.types[head] = self.types.get(head, 0) + 1
        self.parser.parse(sentence)
        fields = sentence.split("*", 1)[0].split(",")
        if head.endswith("GSV") and len(fields) > 3 and fields[3].isdigit():
            self.in_view[head[:2]] = int(fields[3])
        # Tylko TXT i zdania producenta ($P…): nie zawierają współrzędnych
        # w standardowych komunikatach startowych. PUBX,00 i podobne — tak,
        # więc teksty z ułamkiem jak we współrzędnej pomijamy.
        if (head.endswith("TXT") or head.startswith("P")) \
                and not re.search(r"\d{4}\.\d{3}", sentence):
            self.add_text(sentence)

    def add_text(self, text: str) -> None:
        if text not in self.texts and len(self.texts) < 40:
            self.texts.append(text)
        if self.chip is None:
            self.chip = next((name for rx, name in CHIP_HINTS if rx.search(text)), None)

    def add_binary(self, data: bytes) -> bool:
        """Odpowiedź UBX-MON-VER (tylko u-blox tak odpowiada). True = odczytana.

        Szukana w surowym strumieniu, a nie w liniach: nagłówek ramki
        zawiera bajt 0x0A, czyli znak nowej linii.
        """
        at = data.find(b"\xb5\x62\x0a\x04")
        if at < 0 or len(data) < at + 6:
            return False
        end = at + 6 + int.from_bytes(data[at + 4:at + 6], "little")
        if len(data) < end:
            return False                # reszta ramki jeszcze nie przyszła
        words = re.findall(rb"[ -~]{4,}", data[at + 6:end])
        self.add_text("u-blox MON-VER: " + " | ".join(w.decode("ascii") for w in words[:6]))
        return True


def listen(ser: Any, seconds: float, report: Report,
           clock: Callable[[], float] = time.monotonic,
           stop_after: Optional[int] = None) -> int:
    """Czytaj przez ``seconds``; zwraca liczbę odebranych bajtów (także śmieci)."""
    end = clock() + seconds
    pending = b""
    raw = b""           # ostatnie bajty bez dzielenia na linie (ramki UBX)
    received = 0
    while clock() < end:
        chunk = ser.read(256)
        if not chunk:
            continue
        received += len(chunk)
        pending += chunk
        *lines, pending = pending.split(b"\n")
        raw = (raw + chunk)[-MAX_PENDING:]
        if report.add_binary(raw):
            raw = b""
        for line in lines:
            sentence = valid_sentence(line)
            if sentence:
                report.add(sentence)
        if len(pending) > MAX_PENDING:
            pending = pending[-MAX_PENDING:]
        if stop_after is not None and report.sentences >= stop_after:
            break
    return received


def find_baud(ser: Any, bauds: tuple = BAUDS, window: float = BAUD_WINDOW_S,
              clock: Callable[[], float] = time.monotonic) -> tuple[Optional[int], int]:
    """``(prędkość, bajty)`` — prędkość None, gdy nigdzie nie było NMEA."""
    total = 0
    for baud in bauds:
        ser.baudrate = baud
        ser.reset_input_buffer()
        report = Report()
        total += listen(ser, window, report, clock, stop_after=MIN_VALID)
        if report.sentences >= MIN_VALID:
            return baud, total
    return None, total


def stable_path(port: str) -> str:
    """Stała nazwa portu: numer ttyUSB* zmienia się między restartami.

    ``by-path`` (gniazdo USB), a nie ``by-id``: CH340 nie ma numeru
    seryjnego, a CP2102 mają często ten sam „0001”, więc przy dwóch
    takich przejściówkach ``by-id`` wskazywałby raz jedną, raz drugą.
    """
    real = os.path.realpath(port)
    for link in sorted(glob.glob("/dev/serial/by-path/*")):
        if os.path.realpath(link) == real and _valid_serial_port(link):
            return link
    return port


def config_snippet(port: str, baud: int) -> str:
    return ("hardware:\n"
            "  gps:\n"
            "    source: [serial, tcp, udp]     # moduł, a telefon tylko w zapasie\n"
            "    priority: [serial, tcp, udp]\n"
            f"    port: {port}\n"
            f"    baudrate: {baud}\n")


def list_ports() -> None:
    ports = sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
    if not ports:
        print("Brak portów /dev/ttyUSB* i /dev/ttyACM* — sprawdź kabel i `dmesg | tail`.")
        return
    names = {os.path.realpath(p): os.path.basename(p)
             for p in sorted(glob.glob("/dev/serial/by-id/*"))}
    print("Porty (wybierz przejściówkę GPS i podaj ją w --port):")
    for port in ports:
        print(f"  {port}  {names.get(port, '')}".rstrip())


def print_report(report: Report, port: str, baud: int, show_position: bool) -> None:
    p = report.parser
    print(f"\nPrędkość:   {baud}")
    print(f"Układ:      {report.chip or 'nierozpoznany (przydałby się start zasilania albo --ask)'}")
    print("Zdania:     " + ", ".join(f"{k}×{v}" for k, v in sorted(report.types.items())))
    if report.in_view:
        print("W zasięgu:  " + ", ".join(f"{k}: {v}" for k, v in sorted(report.in_view.items())))
    if p.fix_count:
        print(f"Pozycja:    JEST (satelity w użyciu: {p.satellites})")
        if show_position:
            print(f"            {p.lat:.6f}, {p.lon:.6f}")
    else:
        print("Pozycja:    jeszcze nie ma — pierwszy start pod gołym niebem trwa zwykle"
              " kilka minut")
    if report.texts:
        print("Komunikaty odbiornika:")
        for text in report.texts:
            print("  " + text)
    if not any(k.endswith(("RMC", "GGA")) for k in report.types):
        print("UWAGA: brak zdań RMC i GGA — BCM nie odczyta z tego pozycji.")
        return
    print("\nDo config/local.yaml (dopisz do istniejącej sekcji hardware, nie dubluj jej):\n")
    print(config_snippet(stable_path(port), baud))


def main(argv: Optional[list] = None, serial_factory: Optional[Callable] = None) -> int:
    ap = argparse.ArgumentParser(description="Rozpoznanie odbiornika GPS na UART")
    ap.add_argument("--port", help="np. /dev/ttyUSB0; bez tego: lista portów")
    ap.add_argument("--baud", type=int, help="znana prędkość — bez szukania")
    ap.add_argument("--seconds", type=float, default=30.0, help="czas nasłuchu (domyślnie 30)")
    ap.add_argument("--ask", action="store_true", help="zapytaj moduł o wersję (wymaga RXD)")
    ap.add_argument("--show-position", action="store_true", help="wypisz współrzędne")
    args = ap.parse_args(argv)

    if not args.port:
        list_ports()
        return 2
    if not _valid_serial_port(args.port):
        print(f"{args.port!r} nie jest ścieżką /dev/…", file=sys.stderr)
        return 2
    if serial_factory is None:
        import serial
        serial_factory = serial.Serial
    try:
        # exclusive: drugi program na tym samym porcie podkradałby bajty.
        ser = serial_factory(args.port, args.baud or BAUDS[0], timeout=0.2, exclusive=True)
    except (OSError, ValueError) as e:      # SerialException dziedziczy po OSError
        print(f"Nie mogę otworzyć {args.port}: {e}", file=sys.stderr)
        return 1
    try:
        print("Szukam prędkości…", flush=True)
        baud, received = find_baud(ser, (args.baud,) if args.baud else BAUDS)
        if baud is None:
            if received:
                print("Coś przychodzi, ale nie jest to NMEA na żadnej sprawdzonej prędkości.\n"
                      "Sprawdź wspólną masę i czy przejściówka ma logikę 3,3 V.")
            else:
                print("Cisza: nie przyszedł ani jeden bajt. Sprawdź zasilanie modułu, masę\n"
                      "i czy TXD modułu idzie do RX przejściówki (a nie do TX).")
            return 1
        print(f"NMEA na {baud}. Czytam {args.seconds:g} s — teraz odłącz i podłącz przewód "
              "zasilania modułu, żeby się przedstawił.", flush=True)
        report = Report()
        if args.ask:
            for query in VERSION_QUERIES:
                ser.write(query)
        listen(ser, args.seconds, report)
        print_report(report, args.port, baud, args.show_position)
        return 0
    except OSError as e:
        print(f"Port {args.port} przestał odpowiadać: {e}", file=sys.stderr)
        return 1
    finally:
        ser.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
