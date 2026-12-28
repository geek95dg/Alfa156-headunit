"""BCM's own players (jw.org video in Chromium, MP3 in mpv) start at 100 %.

WirePlumber restores a stream volume per application; a low remembered value
made the video very quiet and nothing in BCM could turn it up again.
"""

import json

import pytest

import src.audio.pipewire_ctrl as pc
from src.core.event_bus import EventBus
from src.multimedia.now_playing import TOPIC_LOCAL, TOPIC_VIDEO


class Cfg(dict):
    def get(self, key, default=None):
        return dict.get(self, key, default)


def _stream(oid, app, volume, muted=False, media_class="Stream/Output/Audio"):
    return {"id": oid, "type": "PipeWire:Interface:Node", "info": {
        "props": {"media.class": media_class, "application.name": app, "node.name": app},
        "params": {"Props": [{"channelVolumes": [volume, volume], "mute": muted}]}}}


@pytest.fixture
def make(monkeypatch):
    def _make(dumps):
        """``dumps``: one pw-dump per look; the last one repeats."""
        calls = []

        def run(cmd, timeout=5.0):
            calls.append(list(cmd))
            if cmd[0] == "pw-dump":
                looks = sum(c[0] == "pw-dump" for c in calls)
                return 0, json.dumps(dumps[min(looks, len(dumps)) - 1]), ""
            return 0, "", ""

        monkeypatch.setattr(pc, "_run_cmd", run)
        monkeypatch.setattr(pc, "OWN_STREAM_DELAY", 0)
        bus = EventBus()
        ctrl = pc.PipeWireController(Cfg(), bus)
        calls.clear()
        ctrl._own_sounding.update((TOPIC_VIDEO, TOPIC_LOCAL))
        return ctrl, bus, calls
    return _make


def _wpctl(calls):
    return [c for c in calls if c[0] == "wpctl"]


def test_quiet_video_stream_goes_back_to_full(make):
    ctrl, _bus, calls = make([[_stream(88, "Chromium", 0.02, muted=True),
                               _stream(90, "QtPulseAudio:1", 0.5),
                               _stream(91, "Chromium", 0.3, media_class="Stream/Input/Audio")]])
    ctrl._pin_own_player_unity(TOPIC_VIDEO)
    assert _wpctl(calls) == [["wpctl", "set-mute", "88", "0"],
                             ["wpctl", "set-volume", "88", "1.0"]]


def test_full_volume_is_left_alone(make):
    ctrl, _bus, calls = make([[_stream(88, "Chromium", 1.0)]])
    ctrl._pin_own_player_unity(TOPIC_VIDEO)
    assert _wpctl(calls) == []


def test_waits_for_the_stream_to_show_up_and_gives_up(make):
    ctrl, _bus, calls = make([[], [], [_stream(70, "mpv", 0.1)]])
    ctrl._pin_own_player_unity(TOPIC_LOCAL)
    assert _wpctl(calls) == [["wpctl", "set-volume", "70", "1.0"]]
    ctrl, _bus, calls = make([[]])
    ctrl._pin_own_player_unity(TOPIC_VIDEO)
    assert len(calls) == pc.OWN_STREAM_ATTEMPTS and _wpctl(calls) == []


def test_does_not_fight_the_ducker_without_the_eq(make, monkeypatch):
    ctrl, _bus, calls = make([[_stream(88, "Chromium", 0.25)]])
    monkeypatch.setattr(ctrl, "_music_ducked", lambda: True)
    ctrl._eq_proc = None
    ctrl._pin_own_player_unity(TOPIC_VIDEO)
    assert calls == []


def test_only_the_start_of_playing_triggers_it(make, monkeypatch):
    ctrl, _bus, _calls = make([[]])
    ctrl._own_sounding.clear()
    started = []

    class FakeThread:
        def __init__(self, target, args, **_kw):
            self.args = args

        def start(self):
            started.append(self.args[0])

    monkeypatch.setattr(pc.threading, "Thread", FakeThread)
    monkeypatch.setattr(ctrl, "_schedule_preamp_now", lambda: None)
    for playing in (True, True, False, True):
        ctrl._on_own_player(TOPIC_VIDEO, {"active": True, "playing": playing}, 0.0)
    assert started == [TOPIC_VIDEO, TOPIC_VIDEO]
