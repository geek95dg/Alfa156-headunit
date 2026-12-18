"""Album art from Android Auto on the BCM side (src/multimedia/openauto.py).

The patched autoapp (config/scripts/openauto-patches/album_art.py) writes the
cover to $BCM_AA_ART_PATH and logs "BCM album art: <n> bytes" / "cleared";
OpenAutoController turns that into ``multimedia.aa_cover`` (a counter or
None) and keeps the file to one AA session.
"""

import os

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.multimedia import openauto as oa
from src.multimedia.openauto import AA_COVER_TOPIC, OpenAutoController, aa_cover_event


def _ctrl(tmp_path):
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86")
    cfg.save = lambda path=None: None
    ctrl = OpenAutoController(cfg, bus)
    ctrl._cover_path = str(tmp_path / "aa" / "cover")
    seen = []
    bus.subscribe(AA_COVER_TOPIC, lambda t, v, ts: seen.append(v))
    return ctrl, bus, seen


def test_log_lines():
    line = ("[2026-12-17 21:21:24.6] [0x7ff4] [info]    [OpenAuto] "
            "[MediaStatusService] BCM album art: 48211 bytes")
    assert aa_cover_event(line) == "set"
    assert aa_cover_event("[MediaStatusService] BCM album art: cleared") == "cleared"
    assert aa_cover_event("[MediaStatusService] Metadata update, track: BCM album art: x") is None
    assert aa_cover_event("[MediaStatusService] Metadata update, track: x") is None


def test_prepare_makes_a_private_dir_and_drops_a_stale_cover(tmp_path):
    ctrl, _bus, seen = _ctrl(tmp_path)
    os.makedirs(tmp_path / "aa")
    (tmp_path / "aa" / "cover").write_bytes(b"old")
    (tmp_path / "aa" / "cover.tmp").write_bytes(b"half")
    assert ctrl._prepare_cover() is True
    assert not (tmp_path / "aa" / "cover").exists()
    assert not (tmp_path / "aa" / "cover.tmp").exists()
    assert (os.stat(tmp_path / "aa").st_mode & 0o777) == 0o700
    assert seen == [None]


def test_prepare_refuses_a_symlinked_dir(tmp_path):
    ctrl, _bus, _seen = _ctrl(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", tmp_path / "aa")
    assert ctrl._prepare_cover() is False
    assert ctrl._cover_path is None


def test_events_count_up_and_clear(tmp_path):
    ctrl, _bus, seen = _ctrl(tmp_path)
    ctrl._on_cover_event("set")
    ctrl._on_cover_event("set")
    ctrl._on_cover_event("cleared")
    assert seen == [1, 2, None]
    (tmp_path / "aa").mkdir()
    (tmp_path / "aa" / "cover").write_bytes(b"x")
    ctrl._clear_cover()                       # session over
    assert not (tmp_path / "aa" / "cover").exists() and seen[-1] is None


def test_constants_match_the_patch():
    import importlib.util
    from pathlib import Path
    path = Path(oa.__file__).resolve().parents[2] / "config" / "scripts" / "openauto-patches" / "album_art.py"
    spec = importlib.util.spec_from_file_location("bcm_album_art", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert 'std::getenv("BCM_AA_ART_PATH")' in mod.BLOCK
    assert "BCM album art: " in mod.BLOCK and "BCM album art: cleared" in mod.BLOCK
    assert oa.AA_COVER_PATH.startswith("/run/")
