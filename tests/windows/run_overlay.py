"""The overlay on a real Windows, next to a stand-in MES and cable.

Run by .github/workflows/windows-overlay.yml; needs an interactive desktop:
    python tests/windows/run_overlay.py grid|paint|area
"""

import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

from src.obd import mes_session  # noqa: E402
from tools import mes_overlay  # noqa: E402

LIMIT_S = 120
WANTED = {"Obroty silnika": (b"\x21\x0b", 0, 2, 0.25, 0.0),
          "Temperatura silnika": (b"\x21\x08", 1, 1, 1.0, -40.0)}


def click(x, y):
    user = ctypes.windll.user32
    user.SetCursorPos(x, y)
    user.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    user.mouse_event(4, 0, 0, 0, 0)


def drag():
    """From corner to corner of the fake list, from another thread: the
    window has to stay alive meanwhile."""
    def move():
        user = ctypes.windll.user32
        user.SetCursorPos(12, 34)
        time.sleep(0.2)
        user.mouse_event(2, 0, 0, 0, 0)
        for x, y in ((200, 100), (400, 200), (540, 280)):
            user.SetCursorPos(x, y)
            time.sleep(0.2)
        user.mouse_event(4, 0, 0, 0, 0)
    threading.Thread(target=move, daemon=True).start()


def main(mode):
    folder = Path(tempfile.mkdtemp())
    program = folder / "USBPcapCMD.bat"
    program.write_text(f'@"{sys.executable}" "{HERE / "fake_usbpcap.py"}" %*\n')
    mes = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(HERE / "fake_mes.ps1"), "-Mode", mode])
    (HERE / "slept.tmp").unlink(missing_ok=True)
    mes_overlay.Cable.RESTART_S = 5
    recorder = mes_session.Recorder(folder / "mes.jsonl")
    app = mes_overlay.App(recorder, mes_overlay.Cable(recorder, str(program)), folder)
    app.root.geometry("+700+0")
    assert app.hidden, "nakładka widziałaby samą siebie"
    mes_overlay.KNOWN.clear()           # the stand-in reuses names already found
    app.fill()
    app.root.update()
    if mode == "area":
        # Drag over the list the way a person does, on the real cover window
        app.root.after(6000, lambda: (app.point.invoke(), app.root.after(1500, drag)))
    end = time.time() + LIMIT_S
    selected = []

    def watch():
        rows = {p.text: p for p in app.screen.pieces if "Temperatura" in p.text}
        if rows and app.screen.rows and not selected:
            piece = next(iter(rows.values()))
            click(int(piece.left + piece.right) // 2, int(piece.top + piece.bottom) // 2)
        if app.selected() == "Temperatura silnika":
            selected.append(True)
        done = selected and all(app.found.get(n) and app.found[n].sure for n in WANTED)
        if done or time.time() > end:
            print("Kabel:", app.cable.status(), "\nEkran:", app.screen.state)
            if len(sys.argv) > 2:
                from PIL import ImageGrab
                ImageGrab.grab().save(sys.argv[2])
            app.close()
        else:
            app.root.after(1000, watch)

    app.root.after(3000, watch)
    try:
        app.run()
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(mes.pid)], check=False)
    print((folder / "mes.txt").read_text("utf-8-sig"))
    print((folder / "mes-ekran.txt").read_text("utf-8-sig")[:3000])
    png = folder / "mes-ekran.png"
    if mode != "grid" and len(sys.argv) > 2:
        from PIL import Image
        Image.open(png).load()
        Path("seen-" + sys.argv[2]).write_bytes(png.read_bytes())
    text = (folder / "mes.jsonl").read_text("utf-8")
    source = {"grid": "okno", "paint": "obraz", "area": "obszar"}[mode]
    assert f'"skad": "{source}"' in text, "wartości z innego źródła"
    assert '"typ": "klik", "tekst": "Temperatura silnika"' in text, "brak kliknięcia"
    assert selected, "kliknięcie w MES nie wybrało parametru"
    session = mes_session.Session(folder / "mes.jsonl")
    for name, wanted in WANTED.items():
        for found in (app.found[name], recorder_find(session, name)):
            m = found.match
            assert found.sure, (name, found)
            assert (m.request, m.pos, m.size, m.scale, m.offset) == wanted, (name, m)
    print("OK", mode)


def recorder_find(session, name):
    return mes_overlay.pid_match.match_points(session.samples, name, session.points[name])


if __name__ == "__main__":
    os.environ["PYTHONIOENCODING"] = "utf-8"
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main(sys.argv[1])
    except BaseException as exc:
        print(f"::error::{sys.argv[1]}: {type(exc).__name__}: {exc}".replace("\n", " ")[:900])
        raise
