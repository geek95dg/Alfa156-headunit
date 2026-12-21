"""The jw.org video end to end: the real dashboard server and player page in
headless Chromium (tests/js/jw_video_browser_smoke.js), with a stand-in
catalogue and video file. Skips without node / playwright."""

import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.dashboard import web_music as wm
from src.dashboard.web_viewer import WebViewer
from src.multimedia import jw_video as jv
from src.multimedia import music_library as ml
from tests.test_jw_video import _cat, _media

HERE = Path(__file__).resolve().parent
NODE = shutil.which("node")


@pytest.fixture
def server(tmp_path):
    from werkzeug.serving import make_server
    cfg = BCMConfig(platform_override="x86")
    cfg.save = lambda path=None: None
    cfg.set("dashboard.pilot", {"enabled": True, "devices_path": str(tmp_path / "p.json")})
    cfg.set("music", {"enabled": False})
    bus = EventBus(async_dispatch=True)            # as in main.py
    viewer = WebViewer(host="127.0.0.1", port=0, event_bus=bus, config=cfg)
    viewer._music = wm.MusicService(
        ml.MusicLibrary(str(tmp_path / "lib")), None, event_bus=bus,
        video=jv.JwVideo(fetch=lambda url: _cat(media=[_media(1), _media(2)])))
    app = viewer._build_app()

    @app.route("/test/nav/<int:on>", methods=["POST"])
    def _nav(on):
        """Android Auto starts / ends guidance."""
        bus.publish("nav.step", {"street": "Długa", "maneuver": "turn", "side": "right",
                                 "exit": 0, "m": 300, "s": 20, "rerouting": False} if on else None)
        return {"ok": True}

    httpd = make_server("127.0.0.1", 0, app, threaded=True)
    viewer._running = True
    threads = [threading.Thread(target=httpd.serve_forever, daemon=True),
               threading.Thread(target=viewer._broadcast_loop, daemon=True)]
    for t in threads:
        t.start()
    yield f"http://localhost:{httpd.server_port}"
    viewer._running = False
    httpd.shutdown()


@pytest.mark.skipif(NODE is None, reason="node not installed")
@pytest.mark.timeout(150)
def test_video_in_chromium(server):
    res = subprocess.run([NODE, str(HERE / "js/jw_video_browser_smoke.js"), server,
                          str(HERE / "fixtures/video.webm")],
                         capture_output=True, text=True, timeout=140)
    out = res.stdout.strip()
    if res.returncode == 0 and out.startswith("SKIP:"):
        pytest.skip(out[5:].strip())
    assert res.returncode == 0, res.stderr or res.stdout
    assert out.endswith("ok"), out
