"""A stand-in for USBPcapCMD.exe: the traffic of a VIAKEN cable, live."""

import math
import struct
import sys
import time
from pathlib import Path


def packet(payload, endpoint, transfer=3):
    data = struct.pack("<HQIHBHHBBI", 27, 0, 0, 9, endpoint >> 7, 1, 5, endpoint,
                       transfer, len(payload)) + payload
    now = time.time()
    return struct.pack("<4I", int(now), int(now % 1 * 1e6), len(data), len(data)) + data


def frame(target, source, *data):
    body = bytes([0x80 | len(data), target, source, *data])
    return body + bytes([sum(body) & 0xFF])


if "--extcap-interfaces" in sys.argv:
    print(r"extcap {version=1.5.4.0}{help=https://desowin.org/usbpcap/}")
    print(r"interface {value=\\.\USBPcap1}{display=USBPcap1}")
    sys.exit()

assert sys.argv[1:] == ["-d", r"\\.\USBPcap1", "-A", "-o", "-"], sys.argv
out = sys.stdout.buffer
out.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 249))
# The first run goes deaf, as USBPcap does after the laptop slept
slept = Path(sys.argv[0]).with_name("slept.tmp")
end = time.time() + (1e9 if slept.exists() else 3)
slept.touch()
while time.time() < end:
    for local_id in (0x0B, 0x08):
        t = time.time()
        rpm = round((850 + 1500 * (1 + math.sin(t / 3)) / 2) * 4)
        temp = round(60 + 25 * math.sin(t / 5)) + 40
        data = [rpm >> 8, rpm & 0xFF] if local_id == 0x0B else [0x33, temp]
        ask = frame(0x01, 0xF1, 0x21, local_id)
        out.write(packet(ask, 0x02) + packet(b"\x01\x60", 0x81)
                  + packet(b"\x01\x60" + ask + frame(0xF1, 0x01, 0x61, local_id, *data), 0x81))
        out.flush()
        time.sleep(0.12)
time.sleep(60)
