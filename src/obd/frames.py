"""KWP2000 frames out of a stream of K-Line bytes, with a per-request summary.

Shared by the sniffer (tools/kline_sniffer.py) and the MES overlay
(tools/mes_overlay.py). The overlay runs on Windows, so nothing here may need
a serial port or a Linux-only module.
"""


def header_layout(fmt: int) -> tuple[bool, int]:
    """Split a KWP2000 format byte into (has address bytes, data length).

    Data length 0 means that a separate length byte ends the header.
    """
    return bool(fmt & 0x80), fmt & 0x3F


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
