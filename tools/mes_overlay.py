#!/usr/bin/env python3
"""Nakładka na MES (Windows): sama zbiera kody parametrów silnika.

Okienko zostaje na wierzchu obok Multiecuscana i zapisuje naraz:
  * rozmowę MES ze sterownikiem (kabel VIAKEN, przez USBPcap),
  * wartości, które MES pokazuje na ekranie: prosto z okna, a gdy MES ich nie
    udostępnia, rozpoznając tekst z obrazu; przycisk „Wskaż listę” pokazuje
    jej miejsce na ekranie, a w ostateczności wartości można wpisać,
  * kliknięcia w oknie MES.
Z tego od razu liczy, które zapytanie i bajt to który parametr. Tylko słucha:
niczego nie wysyła do sterownika i niczego nie zmienia w MES.

Uruchamianie: nakladka_mes.bat (prawy przycisk niepotrzebny, sam prosi
o uprawnienia administratora; potrzebuje ich USBPcap).

    python tools/mes_overlay.py                       okienko
    python tools/mes_overlay.py --raport zapis.jsonl  sam raport, też na BCM

Opis krok po kroku: docs/URUCHAMIANIE_MODULOW_2026-12-27.md §11.5.
Zależności na Windowsie: tools/mes_overlay_requirements.txt.
"""

import argparse
import ctypes
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.obd import mes_session, pid_match  # noqa: E402
from src.obd.mes_known import KNOWN  # noqa: E402
from src.obd.mes_screen import NAMES, UNITS, Piece, find_name, read_rows  # noqa: E402
from src.obd.usb_capture import CaptureError, LiveCapture  # noqa: E402

MES_WINDOW = re.compile(r"multi\s*ecu\s*scan", re.I)
MES_PROGRAM = re.compile(r"multiecuscan[^\\]*\.exe$|\\mes\.exe$", re.I)
# Okna, które mogą mieć „Multiecuscan” w tytule, a nim nie są
NOT_MES = re.compile(r"\\(explorer|chrome|msedge|firefox|opera|brave|claude|wireshark)\.exe$", re.I)
TITLE = "Nakładka K-Line"        # nie może pasować do MES_WINDOW
NO_WINDOW = 0x08000000


# --- Kabel: USBPcap ---------------------------------------------------------

class Cable:
    """Czyta wszystkie koncentratory USB naraz, więc nie trzeba wybierać,
    w którym gnieździe jest kabel. Zostają z tego tylko dane kabla FTDI."""

    RESTART_S = 20              # tyle ciszy = uruchom podsłuch od nowa

    def __init__(self, recorder, program):
        self.recorder = recorder
        self.program = program
        self.heard = 0
        self.last = 0.0
        self.error = ""
        self._processes = []
        self._running = False
        self._started_at = 0.0

    @staticmethod
    def find_program():
        for base in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            path = Path(os.environ.get(base, r"C:\Program Files")) / "USBPcap" / "USBPcapCMD.exe"
            if path.is_file():
                return str(path)
        return None

    def start(self):
        if not self.program:
            self.error = "brak USBPcap (zainstaluj i uruchom komputer ponownie)"
            return
        self._running = True
        self._listen()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        """Po uśpieniu laptopa albo przepięciu kabla USBPcap milczy, choć MES
        już czyta: podsłuch uruchomiony od nowa słyszy znowu."""
        while self._running:
            time.sleep(1)
            if self._running and time.time() - max(self.last, self._started_at) > self.RESTART_S:
                old, self._processes = self._processes, []
                for process in old:
                    process.terminate()
                self._listen()

    def _listen(self):
        self._started_at = time.time()
        try:
            listed = subprocess.run([self.program, "--extcap-interfaces"], capture_output=True,
                                    timeout=20, creationflags=NO_WINDOW, check=False).stdout
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.error = f"USBPcap nie działa: {exc}"
            return
        hubs = re.findall(r"interface \{value=([^}]+)\}", listed.decode("utf-8", "replace"))
        if not hubs:
            self.error = "USBPcap nie widzi portów USB (uruchom komputer ponownie)"
        for hub in hubs:
            try:
                process = subprocess.Popen(
                    [self.program, "-d", hub, "-A", "-o", "-"], stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
            except OSError as exc:
                self.error = f"USBPcap nie działa: {exc}"
                continue
            self._processes.append(process)
            threading.Thread(target=self._read, args=(hub, process), daemon=True).start()

    def _read(self, hub, process):
        capture = LiveCapture()
        name = hub.rsplit("\\", 1)[-1]
        while True:
            raw = os.read(process.stdout.fileno(), 65536)
            if not raw:
                break
            now = time.time()
            try:
                heard = capture.feed(raw, now)
            except CaptureError as exc:
                self.error = str(exc)
                process.terminate()
                return
            for device, chunk in heard:
                self.recorder.cable(f"{name}/{device}", chunk)
                self.heard += len(chunk.data)
                self.last = now

    def status(self):
        if self.last:
            quiet = time.time() - self.last
            return (True, f"słyszę MES ({self.heard} B)") if quiet < 5 \
                else (False, f"cisza od {quiet:.0f} s: MES nic teraz nie czyta")
        if self.error:
            return False, self.error
        if self._processes and all(p.poll() is not None for p in self._processes):
            return False, "USBPcap się zatrzymał: uruchom przez nakladka_mes.bat"
        return False, "czekam: wepnij kabel i połącz MES ze sterownikiem"

    def stop(self):
        self._running = False
        for process in self._processes:
            process.terminate()


# --- Okno MES ---------------------------------------------------------------

class _Bitmap(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
                ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16),
                ("compression", ctypes.c_uint32), ("image", ctypes.c_uint32),
                ("xppm", ctypes.c_int32), ("yppm", ctypes.c_int32),
                ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]


class _Rect(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int32) for n in ("left", "top", "right", "bottom")]


def _api():
    """user32/gdi32/kernel32 z typami uchwytów (64 bity)."""
    user, gdi, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
    handle, number = ctypes.c_void_p, ctypes.c_int
    for function, result, arguments in (
            (user.GetWindowDC, handle, [handle]),
            (user.ReleaseDC, number, [handle, handle]),
            (user.GetDC, handle, [handle]),
            (user.GetSystemMetrics, number, [number]),
            (user.PrintWindow, number, [handle, handle, ctypes.c_uint]),
            (user.GetWindowRect, number, [handle, ctypes.POINTER(_Rect)]),
            (user.GetWindowThreadProcessId, ctypes.c_uint32,
             [handle, ctypes.POINTER(ctypes.c_uint32)]),
            (user.WindowFromPoint, handle, [_Point]),
            (user.IsWindow, number, [handle]),
            (user.GetAncestor, handle, [handle, ctypes.c_uint]),
            (user.SetWindowDisplayAffinity, number, [handle, ctypes.c_uint32]),
            (user.IsWindowVisible, number, [handle]),
            (user.IsIconic, number, [handle]),
            (user.GetWindowTextW, number, [handle, ctypes.c_wchar_p, number]),
            (user.GetAsyncKeyState, ctypes.c_short, [number]),
            (gdi.CreateCompatibleDC, handle, [handle]),
            (gdi.CreateCompatibleBitmap, handle, [handle, number, number]),
            (gdi.SelectObject, handle, [handle, handle]),
            (gdi.SetStretchBltMode, number, [handle, number]),
            (gdi.StretchBlt, number, [handle, number, number, number, number,
                                      handle, number, number, number, number, ctypes.c_uint32]),
            (gdi.DeleteObject, number, [handle]),
            (gdi.DeleteDC, number, [handle]),
            (gdi.GetDIBits, number, [handle, handle, ctypes.c_uint, ctypes.c_uint,
                                     handle, handle, ctypes.c_uint]),
            (kernel.OpenProcess, handle, [ctypes.c_uint32, number, ctypes.c_uint32]),
            (kernel.CloseHandle, number, [handle]),
            (kernel.QueryFullProcessImageNameW, number,
             [handle, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)])):
        function.restype, function.argtypes = result, arguments
    return user, gdi, kernel


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class Picture:
    """Obraz ekranu: piksele BGRA i to, gdzie na ekranie leży."""

    def __init__(self, raw, width, height, left, top, scale):
        self.raw, self.width, self.height = raw, width, height
        self.left, self.top, self.scale = left, top, scale

    def png(self):
        rgb = bytearray(self.width * self.height * 3)
        for channel in range(3):
            rgb[channel::3] = self.raw[2 - channel::4]
        line = self.width * 3
        rows = b"".join(b"\0" + rgb[i:i + line] for i in range(0, len(rgb), line))

        def part(kind, data):
            return struct.pack(">I", len(data)) + kind + data \
                + struct.pack(">I", zlib.crc32(kind + data))
        size = struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", size) \
            + part(b"IDAT", zlib.compress(rows, 6)) + part(b"IEND", b"")


class Desktop:
    """Okna na ekranie, ich obrazy i kliknięcia."""

    ZOOM_TO = 2400              # mniejszy obraz jest powiększany 2x: drobny tekst

    def __init__(self):
        self.user, self.gdi, self.kernel = _api()

    def process(self, handle):
        number = ctypes.c_uint32()
        self.user.GetWindowThreadProcessId(handle, ctypes.byref(number))
        return number.value

    def _program(self, process):
        opened = self.kernel.OpenProcess(0x1000, 0, process)    # QUERY_LIMITED_INFORMATION
        if not opened:
            return ""
        size = ctypes.c_uint32(1024)
        name = ctypes.create_unicode_buffer(size.value)
        self.kernel.QueryFullProcessImageNameW(opened, 0, name, ctypes.byref(size))
        self.kernel.CloseHandle(opened)
        return name.value

    def _area(self, handle):
        rect = _Rect()
        self.user.GetWindowRect(handle, ctypes.byref(rect))
        return rect.left, rect.top, rect.right, rect.bottom

    def mes_windows(self):
        """[(uchwyt, opis)]: wszystkie okna, które mogą być MES, najpewniejsze
        i największe najpierw. MES miewa ich kilka (menu, główne, pomoc)."""
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        def look(handle, _):
            process = self.process(handle)
            if process == os.getpid() or not self.user.IsWindowVisible(handle) \
                    or self.user.IsIconic(handle):
                return 1
            title = ctypes.create_unicode_buffer(300)
            self.user.GetWindowTextW(handle, title, 300)
            program = self._program(process)
            sure = bool(MES_PROGRAM.search(program))
            if sure or (MES_WINDOW.search(title.value) and not NOT_MES.search(program)):
                left, top, right, bottom = self._area(handle)
                if right - left > 150 and bottom - top > 100:
                    name = program.rsplit("\\", 1)[-1]
                    found.append((not sure, -(right - left) * (bottom - top), handle,
                                  f"„{title.value}” ({name}) {right - left}x{bottom - top}"))
            return 1

        self.user.EnumWindows(look, None)
        return [(handle, about) for _, _, handle, about in sorted(found)]

    def hide_from_pictures(self, handle):
        """Okno zostaje na ekranie, ale nie ma go na obrazach ekranu: nakładka
        leżąca na MES nie czyta wtedy samej siebie. Wymaga Windows 10 2004."""
        return bool(self.user.SetWindowDisplayAffinity(self.user.GetAncestor(handle, 2), 0x11))

    def clicked(self):
        """(x, y, proces okna pod kursorem) po kliknięciu, inaczej None."""
        if not self.user.GetAsyncKeyState(0x01) & 1:
            return None
        point = _Point()
        self.user.GetCursorPos(ctypes.byref(point))
        under = self.user.WindowFromPoint(point)
        return (point.x, point.y, self.process(under)) if under else None

    def all_screens(self):
        """(lewy, górny, szerokość, wysokość) wszystkich monitorów razem."""
        return tuple(self.user.GetSystemMetrics(n) for n in (76, 77, 78, 79))

    def window_picture(self, handle):
        """Okno narysowane na nowo, więc może być zasłonięte."""
        def draw(memory, window, width, height):
            self.user.PrintWindow(handle, memory, 2)            # PW_RENDERFULLCONTENT
        return self._picture(handle, self._area(handle), draw)

    def screen_picture(self, area):
        """To, co naprawdę widać na ekranie w (lewy, górny, prawy, dolny)."""
        def draw(memory, screen, width, height):
            self.gdi.StretchBlt(memory, 0, 0, width, height,
                                screen, area[0], area[1], width, height, 0x00CC0020)
        return self._picture(None, area, draw)

    def visible_picture(self, handle):
        return self.screen_picture(self._area(handle))

    def _picture(self, handle, area, draw):
        width, height = area[2] - area[0], area[3] - area[1]
        if width <= 0 or height <= 0:
            return None
        scale = 2 if max(width, height) <= self.ZOOM_TO else 1
        source = self.user.GetWindowDC(handle) if handle else self.user.GetDC(None)
        made = []

        def canvas(wide, high):
            memory = self.gdi.CreateCompatibleDC(source)
            bitmap = self.gdi.CreateCompatibleBitmap(source, wide, high)
            made.append((memory, bitmap, self.gdi.SelectObject(memory, bitmap)))
            return memory, bitmap

        try:
            memory, bitmap = canvas(width, height)
            draw(memory, source, width, height)
            if scale > 1:
                small, (memory, bitmap) = memory, canvas(width * scale, height * scale)
                self.gdi.SetStretchBltMode(memory, 4)           # HALFTONE: gładkie litery
                self.gdi.StretchBlt(memory, 0, 0, width * scale, height * scale,
                                    small, 0, 0, width, height, 0x00CC0020)
                width, height = width * scale, height * scale
            self.gdi.SelectObject(memory, made[-1][2])
            header = _Bitmap(ctypes.sizeof(_Bitmap), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            pixels = ctypes.create_string_buffer(width * height * 4)
            got = self.gdi.GetDIBits(memory, bitmap, 0, height, pixels, ctypes.byref(header), 0)
        finally:
            for memory, bitmap, old in made:
                self.gdi.SelectObject(memory, old)
                self.gdi.DeleteObject(bitmap)
                self.gdi.DeleteDC(memory)
            self.user.ReleaseDC(handle, source)
        return Picture(pixels.raw, width, height, area[0], area[1], scale) if got else None


class Automation:
    """Teksty z okna przez Windows UI Automation (dokładne, bez zgadywania)."""

    LIMIT = 4000                # tyle elementów to już nie tabela parametrów

    def __init__(self):
        import uiautomation
        self.auto = uiautomation

    @staticmethod
    def _text(control):
        """Komórka tabeli .NET ma treść w Value, a w Name tylko „Kolumna Wiersz 3”."""
        try:
            value = control.GetLegacyIAccessiblePattern().Value
        except Exception:       # COM rzuca różnymi typami, brak wzorca to też wyjątek
            value = ""
        return (value or control.Name or "").strip()

    def pieces(self, handle):
        root = self.auto.ControlFromHandle(handle)
        out, waiting, seen = [], [root] if root else [], 0
        while waiting and seen < self.LIMIT:
            control = waiting.pop()
            seen += 1
            try:
                children = control.GetChildren()
                if children:
                    waiting += children
                    continue
                text = self._text(control)
                rect = control.BoundingRectangle
            except Exception:   # element zniknął w trakcie czytania
                continue
            if text:
                out.append(Piece(text, rect.left, rect.top, rect.right, rect.bottom))
        return out

    def text_at(self, x, y):
        control = self.auto.ControlFromPoint(x, y)
        return self._text(control) if control else ""


class Recognition:
    """Tekst z obrazu okna: rozpoznawanie wbudowane w Windows 10/11."""

    def __init__(self):
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        self.engine = OcrEngine.try_create_from_user_profile_languages()
        if self.engine is None:         # język Windows bez rozpoznawania: weź dowolny
            for language in OcrEngine.available_recognizer_languages:
                self.engine = self.engine or OcrEngine.try_create_from_language(language)
        if self.engine is None:
            raise RuntimeError("brak języka rozpoznawania w Windows")
        self.language = self.engine.recognizer_language.language_tag
        self._make = lambda raw, width, height: SoftwareBitmap.create_copy_from_buffer(
            raw, BitmapPixelFormat.BGRA8, width, height)

    def pieces(self, picture):
        import asyncio
        async def recognise():
            return await self.engine.recognize_async(
                self._make(picture.raw, picture.width, picture.height))

        def place(x, y):
            return picture.left + x / picture.scale, picture.top + y / picture.scale

        out = []
        for line in asyncio.run(recognise()).lines:
            for word in line.words:
                box = word.bounding_rect
                out.append(Piece(word.text, *place(box.x, box.y),
                                 *place(box.x + box.width, box.y + box.height)))
        return out


class Screen:
    """Wątek: co sekundę czyta tabelę z MES i pilnuje kliknięć.

    Sposoby odczytu: tekst wprost z okna, obraz okna, obraz z ekranu. Które
    okno i który sposób działa, wychodzi z prób: wygrywa ten, który widzi
    najwięcej wartości. Wskazany przez człowieka obszar ma pierwszeństwo.
    """

    EVERY_S = 0.7
    TRIES = 4                   # tyle razy bez wartości = szukaj od nowa
    HOW = {"okno": "z okna", "obraz": "z obrazu okna", "ekran": "z ekranu",
           "obszar": "ze wskazanego miejsca"}

    def __init__(self, recorder, on_click):
        self.recorder = recorder
        self.on_click = on_click
        self.state = (False, "szukam okna MES")
        self.area = None            # wskazana lista: (lewy, górny, prawy, dolny)
        self.pieces = []
        self.rows = []
        self.picture = None         # ostatni obraz, do raportu
        self.log = []               # co dały ostatnie próby, do raportu
        self.process = None         # proces okna, z którego czytamy
        self.running = True

    def start(self):
        threading.Thread(target=self._guard, args=(self._read,), daemon=True).start()
        threading.Thread(target=self._guard, args=(self._clicks,), daemon=True).start()

    def _guard(self, work):
        try:
            import uiautomation
            with uiautomation.UIAutomationInitializerInThread():
                work()
        except Exception as exc:    # bez ekranu nagrywanie kabla ma działać dalej
            self.state = (False, f"nie czytam ekranu ({exc}); wpisuj wartości")

    def _look(self, how, handle):
        """Jeden odczyt → (teksty, wiersze tabeli)."""
        if how == "okno":
            pieces = self.automation.pieces(handle)
        else:
            picture = self.desktop.screen_picture(self.area) if how == "obszar" \
                else self.desktop.window_picture(handle) if how == "obraz" \
                else self.desktop.visible_picture(handle)
            if picture is None:
                return [], []
            self.picture = picture
            pieces = self.recognition.pieces(picture)
        return pieces, read_rows(pieces)

    def _try_all(self, windows):
        """Najlepszy (sposób, uchwyt) albo None, gdy nigdzie nie widać listy."""
        best, log = (0, 0, None), []
        ways = ["okno"] + (["obraz", "ekran"] if self.recognition else [])
        for handle, about in windows[:4]:
            for how in ways:
                try:
                    pieces, rows = self._look(how, handle)
                except Exception as exc:    # okno zamknięte w trakcie albo odmowa Windows
                    log.append(f"{about}, {how}: błąd {exc}")
                    continue
                values = sum(bool(r.value) for r in rows)
                log.append(f"{about}, {how}: tekstów {len(pieces)}, parametrów {len(rows)},"
                           f" wartości {values}")
                self.pieces = pieces or self.pieces
                if (values, len(rows)) > best[:2]:
                    best = (values, len(rows), (how, handle))
        self.log = log
        return best[2]

    def _read(self):
        self.desktop, self.automation = Desktop(), Automation()
        try:
            self.recognition, missing = Recognition(), ""
            self.language = self.recognition.language
        except Exception as exc:
            self.recognition, missing = None, str(exc)
        chosen, empty = None, 0
        while self.running:
            time.sleep(self.EVERY_S)
            if self.area:
                if not self.recognition:
                    self.state = (False, f"Windows nie rozpoznaje tekstu: {missing}")
                    continue
                chosen, empty = ("obszar", None), 0
            elif chosen is None or chosen[0] == "obszar" or empty >= self.TRIES:
                windows = self.desktop.mes_windows()
                chosen, empty = self._try_all(windows), 0
                if chosen is None:
                    self.rows, self.process = [], None
                    self.state = (False, "nie widzę listy w MES: kliknij „Wskaż listę”" if windows
                                  else "nie widzę okna MES: otwórz je albo kliknij „Wskaż listę”")
                    if missing:
                        self.state = (False, f"{self.state[1]} (rozpoznawanie: {missing})")
                    continue
                self.process = self.desktop.process(chosen[1])
            try:
                pieces, rows = self._look(*chosen)
            except Exception as exc:        # okno zamknięte w trakcie czytania
                self.state = (False, f"nie mogę odczytać MES: {exc}")
                empty = self.TRIES
                continue
            now = time.time()
            self.pieces, self.rows = pieces, [r for r in rows if r.value]
            for row in self.rows:
                self.recorder.value(now, row.name, row.value, chosen[0])
            empty = 0 if self.rows else empty + 1
            if self.rows:
                self.state = (True, f"czytam {len(self.rows)} wartości {self.HOW[chosen[0]]}")
            elif rows:
                self.state = (False, f"widzę {len(rows)} parametrów bez wartości: zaznacz jeden w MES")
            elif self.area:
                self.state = (False, "we wskazanym miejscu nie widzę listy: odsłoń ją"
                                     " albo wskaż jeszcze raz")

    def _clicks(self):
        desktop, automation = Desktop(), Automation()
        while self.running:
            time.sleep(0.03)
            click = desktop.clicked()
            if not click:
                continue
            x, y, process = click
            area = self.area
            inside = bool(area) and area[0] <= x <= area[2] and area[1] <= y <= area[3]
            if process == os.getpid() or not (inside or process == self.process):
                continue
            now = time.time()
            try:
                text = automation.text_at(x, y)
            except Exception:
                text = ""
            if find_name(text) is None:     # MES bez UI Automation: tekst z ostatniego odczytu
                rows = read_rows([p for p in self.pieces if p.top <= y <= p.bottom])
                text = rows[0].name if rows else text
            self.recorder.note(now, "klik", tekst=text[:200], x=x, y=y)
            index = find_name(text)
            if index is not None:
                self.on_click(NAMES[index])


# --- Okienko ----------------------------------------------------------------

class App:
    GREEN, GREY, RED = "#0a7a2f", "#555555", "#b00020"

    def __init__(self, recorder, cable, folder):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.recorder, self.cable, self.folder = tk, recorder, cable, folder
        self.found = {}                     # parametr → Found
        self.messages = queue.Queue()       # z wątków do okienka
        self.screen = Screen(recorder, lambda name: self.messages.put(("klik", name)))
        self.typed_at = None
        self.running = True

        root = self.root = tk.Tk()
        root.title(TITLE)
        root.attributes("-topmost", True)
        root.minsize(480, 560)
        root.geometry("490x720")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = lambda *e: self.say(f"Błąd: {e[1]}", self.RED)
        box = ttk.Frame(root, padding=10)
        box.pack(fill="both", expand=True)

        self.status = {}
        for key, title in (("cable", "Kabel"), ("screen", "Ekran")):
            line = ttk.Frame(box)
            line.pack(fill="x")
            ttk.Label(line, text=title, width=7, font=("Segoe UI", 10, "bold")).pack(side="left")
            self.status[key] = tk.Label(line, anchor="w", justify="left", font=("Segoe UI", 10),
                                        wraplength=390)
            self.status[key].pack(side="left", fill="x", expand=True)

        self.filter = tk.StringVar()
        self.filter.trace_add("write", lambda *_: self.fill())
        line = ttk.Frame(box)
        line.pack(fill="x", pady=(10, 4))
        ttk.Label(line, text="Szukaj").pack(side="left")
        ttk.Entry(line, textvariable=self.filter).pack(side="left", fill="x", expand=True, padx=6)
        self.missing = tk.BooleanVar(value=True)
        ttk.Checkbutton(line, text="Tylko brakujące", variable=self.missing,
                        command=self.fill).pack(side="left")

        middle = ttk.Frame(box)
        middle.pack(fill="both", expand=True)
        self.list = ttk.Treeview(middle, columns=("value", "result"), selectmode="browse")
        for column, text, width in (("#0", "Parametr", 270), ("value", "Wartość", 70),
                                    ("result", "Wynik", 95)):
            self.list.heading(column, text=text)
            self.list.column(column, width=width, stretch=column == "#0")
        bar = ttk.Scrollbar(middle, command=self.list.yview)
        self.list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.list.pack(side="left", fill="both", expand=True)
        self.list.tag_configure("sure", foreground=self.GREEN)
        self.list.bind("<<TreeviewSelect>>", self.chosen)

        self.name = tk.Label(box, anchor="w", font=("Segoe UI", 11, "bold"),
                             text="Wybierz parametr, ten sam co w MES")
        self.name.pack(fill="x", pady=(8, 0))
        self.detail = tk.Label(box, anchor="nw", justify="left", height=5, wraplength=460,
                               font=("Consolas", 9))
        self.detail.pack(fill="x")

        line = ttk.Frame(box)
        line.pack(fill="x", pady=4)
        ttk.Label(line, text="MES pokazuje").pack(side="left")
        self.entry = ttk.Entry(line, width=10)
        self.entry.pack(side="left", padx=6)
        self.entry.bind("<Key>", self.typing)
        self.entry.bind("<Return>", self.save)
        self.unit = ttk.Label(line, width=7)
        self.unit.pack(side="left")
        ttk.Button(line, text="Zapisz", command=self.save).pack(side="left")
        ttk.Button(line, text="Skasuj", command=self.forget).pack(side="left", padx=4)

        line = ttk.Frame(box)
        line.pack(fill="x", pady=(4, 0))
        self.point = ttk.Button(line, text="Wskaż listę", command=self.point_at_list)
        self.point.pack(side="left", padx=(0, 6))
        ttk.Button(line, text="Raport", command=self.report).pack(side="left")
        ttk.Button(line, text="Folder z zapisem", command=self.open_folder).pack(side="left", padx=6)
        self.message = tk.Label(box, anchor="w", justify="left", wraplength=460,
                                font=("Segoe UI", 9), fg=self.GREY)
        self.message.pack(fill="x", pady=(4, 0))
        self.fill()
        root.update_idletasks()
        self.hidden = Desktop().hide_from_pictures(root.winfo_id())

    # Lista
    def selected(self):
        picked = self.list.selection()
        return picked[0] if picked else None

    def fill(self):
        wanted, chosen = self.filter.get().casefold(), self.selected()
        self.list.delete(*self.list.get_children())
        for name in NAMES:
            if wanted in name.casefold() and not (self.missing.get() and name in KNOWN):
                self.list.insert("", "end", iid=name, text=name)
                self.refresh(name)
        if chosen and self.list.exists(chosen):
            self.list.selection_set(chosen)

    def refresh(self, name):
        if not self.list.exists(name):
            return
        points, found = self.recorder.points.get(name, []), self.found.get(name)
        known = name in KNOWN
        if known:
            result = "✓ mam"
        elif found and found.sure:
            result = "✓ pewne"
        elif found and found.match:
            result = "sprawdź"
        elif found and len(found.requests) == 1:
            result = "jest pytanie"
        else:
            result = "szukam" if points else ""
        self.list.item(name, values=(points[-1][1] if points else "", result),
                       tags=("sure",) if known or (found and found.sure) else ())

    def chosen(self, _event=None):
        name = self.selected()
        if name and name != self.name.cget("text"):
            self.name.config(text=name)
            self.unit.config(text=UNITS[name])
            self.entry.delete(0, "end")
            self.typed_at = None
            self.recorder.note(time.time(), "wybor", param=name)
            self.show()

    def show(self):
        name = self.selected()
        asked = [f"{request.hex(' ')} → {answer.hex(' ')[:35]}"
                 for request, answer in self.recorder.asked_now(time.time())]
        lines = ["MES czyta teraz: " + (asked[0] if len(asked) == 1 else
                 "nic" if not asked else f"{len(asked)} zapytań naraz")]
        found = self.found.get(name)
        if name:
            count = len(self.recorder.points.get(name, []))
            lines.append(f"Zebrane wartości: {count}")
        if name in KNOWN:
            lines.append(f"Już znany: {KNOWN[name]}")
        elif found and found.match:
            lines.append(pid_match.describe(found.match))
        if found and found.note and name not in KNOWN:
            lines.append(found.note)
        self.detail.config(text="\n".join(lines))

    # Wskazywanie listy na ekranie
    def point_at_list(self):
        if self.screen.area:
            self.screen.area = None
            self.point.config(text="Wskaż listę")
            self.say("Znowu sam szukam okna MES")
            return
        left, top, width, height = Desktop().all_screens()
        cover = self.tk.Toplevel(self.root)
        cover.overrideredirect(True)
        cover.geometry(f"{width}x{height}{left:+d}{top:+d}")
        cover.attributes("-alpha", 0.35, "-topmost", True)
        canvas = self.tk.Canvas(cover, bg="black", cursor="cross", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        frame = canvas.create_rectangle(0, 0, 0, 0, outline="yellow", width=4, fill="white")
        start = []

        def finish(event=None):
            cover.destroy()
            self.root.deiconify()
            if event and start:
                x, y = start
                self.use_area((min(x, event.x_root), min(y, event.y_root),
                               max(x, event.x_root), max(y, event.y_root)))

        def press(event):
            start[:] = [event.x_root, event.y_root]

        def drag(event):
            x, y = start[0] - cover.winfo_rootx(), start[1] - cover.winfo_rooty()
            canvas.coords(frame, x, y, event.x, event.y)

        canvas.bind("<ButtonPress-1>", press)
        canvas.bind("<B1-Motion>", drag)
        canvas.bind("<ButtonRelease-1>", finish)
        cover.bind("<Escape>", lambda _event: finish())
        self.root.withdraw()            # okienko nie zasłania listy przy zaznaczaniu
        cover.deiconify()
        cover.focus_force()

    def use_area(self, area):
        if area[2] - area[0] < 100 or area[3] - area[1] < 20:
            self.say("Zaznacz całą listę: przeciągnij myszką od rogu do rogu", self.RED)
            return
        self.screen.area = area
        self.point.config(text="Szukaj sam")
        self.say("Czytam wskazane miejsce. Nie zasłaniaj go i nie przesuwaj okna MES")

    # Wpisywanie z ręki
    def typing(self, _event):
        if not self.entry.get():
            self.typed_at = time.time()     # liczy się chwila odczytania, nie Enter

    def save(self, _event=None):
        name, text = self.selected(), self.entry.get().strip()
        if not name or not text:
            self.say("Wybierz parametr z listy i wpisz wartość z MES", self.RED)
            return
        if UNITS[name] and pid_match.parse_number(text) is None:
            self.say(f"„{text}” to nie liczba", self.RED)
            return
        self.recorder.value(self.typed_at or time.time(), name, text, "reka")
        self.entry.delete(0, "end")
        self.typed_at = None
        self.say(f"Zapisane: {name} = {text}")
        self.refresh(name)

    def forget(self):
        name = self.selected()
        if name:
            self.recorder.forget(time.time(), name)
            self.found.pop(name, None)
            self.refresh(name)
            self.say(f"Skasowane wartości: {name}")

    # Praca w tle
    def search(self):
        """Wątek: licz dopasowanie tam, gdzie doszły wartości."""
        done = {}
        while self.running:
            time.sleep(0.5)
            for name in list(self.recorder.points):
                count = len(self.recorder.points.get(name, []))
                # Długi zapis licz rzadziej: co 1/8 nowych wartości
                if count and (name not in done or not 0 <= count - done[name] <= done[name] // 8):
                    done[name] = count
                    self.messages.put(("wynik", name, self.recorder.find(name)))

    def tick(self):
        while not self.messages.empty():
            kind, name, *rest = self.messages.get()
            if kind == "klik" and self.list.exists(name):
                self.list.selection_set(name)
                self.list.see(name)
            elif kind == "wynik" and self.recorder.points.get(name):
                before = self.found.get(name)
                self.found[name] = rest[0]
                if rest[0].sure and not (before and before.sure) and name not in KNOWN:
                    self.root.bell()
                    self.say(f"Znalezione: {name}", self.GREEN)
        for name in list(self.recorder.points):
            self.refresh(name)
        for key, (good, text) in (("cable", self.cable.status()), ("screen", self.screen.state)):
            self.status[key].config(text=text, fg=self.GREEN if good else self.RED)
        self.show()
        self.root.after(500, self.tick)

    def say(self, text, colour=GREY):
        self.message.config(text=text, fg=colour)

    def write_report(self):
        path = self.recorder.path.with_suffix(".txt")
        path.write_text(mes_session.report_text(self.recorder.samples(), dict(self.recorder.points)),
                        encoding="utf-8-sig")
        # Co nakładka widzi w oknie MES: potrzebne, gdy nie czyta wartości
        seen = "\n".join(f"{p.left:.0f},{p.top:.0f},{p.right:.0f},{p.bottom:.0f}\t{p.text}"
                         for p in self.screen.pieces)
        about = [f"Stan: {self.screen.state[1]}", f"Wskazany obszar: {self.screen.area}",
                 f"Język rozpoznawania: {getattr(self.screen, 'language', '?')}", *self.screen.log]
        path.with_name(path.stem + "-ekran.txt").write_text(
            "\n".join(about) + "\n\n" + seen, encoding="utf-8-sig")
        if self.screen.picture:
            path.with_name(path.stem + "-ekran.png").write_bytes(self.screen.picture.png())
        return path

    def report(self):
        path = self.write_report()
        self.say(f"Raport: {path}")
        os.startfile(path)

    def open_folder(self):
        os.startfile(self.folder)

    def close(self):
        self.running = self.screen.running = False
        self.cable.stop()
        try:
            self.write_report()
        finally:
            self.recorder.close()
            self.root.destroy()

    def run(self):
        self.cable.start()
        self.screen.start()
        threading.Thread(target=self.search, daemon=True).start()
        self.tick()
        self.root.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raport", metavar="PLIK", help="policz raport z zapisu .jsonl i zakończ")
    parser.add_argument("--folder", type=Path, default=Path.home() / "nakladka-mes",
                        help="gdzie zapisywać (domyślnie %(default)s)")
    parser.add_argument("--usbpcap", help="ścieżka do USBPcapCMD.exe, gdy nie jest w Program Files")
    args = parser.parse_args()

    if args.raport:
        try:
            session = mes_session.Session(args.raport)
        except OSError as exc:
            print(f"! {exc}")
            return 1
        print(mes_session.report_text(session.samples, session.points), end="")
        if session.damaged:
            print(f"\n! uszkodzone wiersze w pliku: {session.damaged}")
        return 0
    if sys.platform != "win32":
        print("! Okienko działa tylko na Windowsie. Tutaj: --raport zapis.jsonl")
        return 1
    args.folder.mkdir(parents=True, exist_ok=True)
    recorder = mes_session.Recorder(args.folder / time.strftime("mes-%Y-%m-%d-%H%M%S.jsonl"))
    App(recorder, Cable(recorder, args.usbpcap or Cable.find_program()), args.folder).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
