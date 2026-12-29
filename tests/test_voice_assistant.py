"""Voice assistant "Hej Alfa" (src/assistant/): the phrase table, the
recognizer's state machine, the tools, the Gemini client and the module.
No microphone, no libvosk, no network, no thread is started."""

import base64
import io
import json
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.assistant import assistant as va
from src.assistant import actions as act
from src.assistant import chat as ch
from src.assistant import gemini as gm
from src.assistant import listener as ln
from src.assistant import phrases, worker
from src.assistant.understand import about_car, decide, understand
from src.audio import announce_api
from src.audio.ducking import DuckingManager
from src.audio.voice_announce import AnnounceQueue, Settings
from src.core.event_bus import EventBus
from src.dashboard import web_viewer as wv
from src.dashboard.trip_computer import TOPIC_CLEAR, TOPIC_SET_DESTINATION, TripComputer
from src.vehicle import seat_climate as sc

REPO = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


class Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


def words(text, conf=0.95):
    return [{"w": w, "c": conf} for w in text.split()]


# ── phrases ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, command", [
    ("włącz grzanie foteli", ("seats", {"seat": "both", "function": "heat", "level": None})),
    ("włącz grzanie", ("seats", {"seat": "driver", "function": "heat", "level": None})),
    ("grzanie pasażera na trzy", ("seats", {"seat": "passenger", "function": "heat", "level": 3})),
    ("wyłącz grzanie foteli", ("seats", {"seat": "both", "function": "heat", "level": 0})),
    ("włącz chłodzenie oparcia", ("seats", {"seat": "driver", "function": "vent_back", "level": None})),
    ("wyłącz fotele", ("seats", {"seat": "both", "function": "all", "level": 0})),
    ("ścisz muzykę", ("music", {"action": "quieter"})),
    ("proszę ścisz mi muzykę", ("music", {"action": "quieter"})),
    ("czy jutro będzie padać", ("weather", {"day": "tomorrow", "topic": "rain"})),
    ("pokaż nawigację", ("show_screen", {"screen": "android_auto"})),
])
def test_phrases(text, command):
    assert phrases.match(words(text)) == command


def test_only_a_whole_certain_sentence_counts():
    assert phrases.match(words("włącz grzanie [unk]")) is None
    assert phrases.match(words("grzanie")) is None
    assert phrases.match(words("włącz grzanie foteli", conf=0.4)) is None
    assert phrases.match([]) is None and phrases.match("x") is None


def test_every_phrase_leads_to_a_tool_with_valid_arguments():
    tools = set(act.Actions(Cfg(), EventBus())._tools) | {"nothing"}
    enums = {t["name"]: t.get("parameters", {}).get("properties", {}) for t in gm.TOOLS}
    assert set(enums) == tools - {"nothing"}        # Gemini has exactly these tools
    for tool, args in phrases.COMMANDS.values():
        assert tool in tools
        for name, value in args.items():
            allowed = enums.get(tool, {}).get(name, {}).get("enum")
            assert allowed is None or value in allowed, (tool, args)


def test_words_the_model_lacks_are_spelled_and_read_back():
    known = " ".join(phrases.grammar()).split()
    assert not set(phrases.SPELLINGS) & set(known)
    assert phrases.match(words("ś cisz muzykę")) == ("music", {"action": "quieter"})
    assert phrases.match(words("przy cisz")) == ("music", {"action": "quieter"})
    assert phrases.match(words("z głośni")) == phrases.match(words("pod głośniej")) \
        == ("music", {"action": "louder"})
    assert phrases.match(words("znów muzykę")) == ("music", {"action": "play"})


# ── free sentences ────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, command", [
    ("zimno mi w plecy", ("seats", {"seat": "driver", "function": "heat", "level": None})),
    ("żona marznie", ("seats", {"seat": "passenger", "function": "heat", "level": None})),
    ("strasznie tu gorąco", ("seats", {"seat": "driver", "function": "vent", "level": None})),
    ("ustaw brzanie pasażera na dwójkę",
     ("seats", {"seat": "passenger", "function": "heat", "level": 2})),
    ("nam jest zimno", ("seats", {"seat": "both", "function": "heat", "level": None})),
    ("zrób trochę ciszej", ("music", {"action": "quieter"})),
    ("nie podoba mi się ta piosenka", ("music", {"action": "next"})),
    ("prowadzi do gdańska", ("plan_route", {"destination": "Gdańsk"})),
    ("zaplanuj trasę do nowego sącza proszę", ("plan_route", {"destination": "Nowy Sącz"})),
    ("jedziemy do wrocławia na ulicę legnicką",
     ("plan_route", {"destination": "Wrocław legnicką"})),
    ("czy brać parasol", ("weather", {"day": "today", "topic": "rain"})),
    ("jaka będzie jutro pogoda w krakowie",
     ("weather", {"day": "tomorrow", "topic": "weather", "place": "Kraków"})),
    ("czy na dworze jest zimno", ("weather", {"day": "now", "topic": "weather"})),
    ("ile jeszcze zostało do celu", ("route_status", {})),
    ("starczy mi paliwa czy nie", ("car_info", {"topic": "range"})),
    ("podkręć grzanie", ("seats", {"seat": "driver", "function": "heat", "step": 1})),
    ("zmniejsz wentylację oparcia pasażera",
     ("seats", {"seat": "passenger", "function": "vent_back", "step": -1})),
    ("zwiększ grzanie na trzy", ("seats", {"seat": "driver", "function": "heat", "level": 3})),
    ("podkręcić grzanie", ("seats", {"seat": "driver", "function": "heat", "step": 1})),
    ("podkręć muzykę", ("music", {"action": "louder"})),
    ("czy grzanie jest włączone", ("car_info", {"topic": "seats"})),
    ("jak ustawione są fotele", ("car_info", {"topic": "seats"})),
    ("włącz ekran główny", ("show_screen", {"screen": "home"})),
    ("łącz serwis", ("show_screen", {"screen": "service"})),
    ("przejdź do ekranu z danymi auta", ("show_screen", {"screen": "service"})),
    ("włącz planowanie tras", ("show_screen", {"screen": "trip"})),
    ("włącz pogodę", ("show_screen", {"screen": "weather"})),
    ("wróć do nawigacji", ("show_screen", {"screen": "android_auto"})),
    ("pokaż pogodę na jutro", ("weather", {"day": "tomorrow", "topic": "weather"})),
    ("włącz nawigację do gdańska", ("plan_route", {"destination": "Gdańsk"})),
    ("włącz muzykę", ("music", {"action": "play"})),
    ("wyłącz ekran główny", None),
    ("jaki masz przebieg", ("car_info", {"topic": "odometer"})),
    ("ile kilometrów masz na liczniku", ("car_info", {"topic": "odometer"})),
    ("jaki był przebieg bitwy pod grunwaldem", None),
    ("ile spaliłem", ("car_info", {"topic": "trip"})),
    ("ile spaliłem od tankowania", ("car_info", {"topic": "refuel"})),
    ("kiedy ostatnio tam kowałem", ("car_info", {"topic": "refuel"})),
    ("jaki jest tu ładowanie", ("car_info", {"topic": "boost"})),
    ("jakie jest doładowanie", ("car_info", {"topic": "boost"})),
    ("ile spalę do domu", ("car_info", {"topic": "consumption"})),
    ("ile pali nowa toyota corolla", None), ("ile kosztuje litr paliwa", None),
    ("jakie będzie spalanie na trasie do chorzowa",
     ("drive_info", {"destination": "Chorzów", "topic": "fuel"})),
    ("ile spalę do chorzowa i z powrotem",
     ("drive_info", {"destination": "Chorzów", "topic": "fuel", "both_ways": True})),
    ("ile spaliłem ostatnio do chorzowa", ("drive_info", {"destination": "Chorzów", "topic": "last"})),
    ("ile kilometrów z katowic do krakowa",
     ("drive_info", {"destination": "Kraków", "origin": "Katowice", "topic": "distance"})),
    ("jedziemy do chorzowa", ("plan_route", {"destination": "Chorzów"})),
    ("jak daleko z ziemi do księżyca", None), ("ile kosztuje bilet do krakowa", None),
    ("prowadź do domu", None), ("nie jest mi zimno", None), ("jaka jest stolica portugalii", None),
    ("co zrobić gdy zaświeci się kontrolka oleju", None), ("", None), (None, None),
])
def test_understand(text, command):
    assert understand(text) == command


def test_weekend_forecast_is_refused_not_guessed():
    tool, args = understand("czy w weekend będzie padać")
    assert "tylko na dziś i jutro" in act.Actions(Cfg(), EventBus()).run(tool, args)


def test_every_offline_question_is_understood_from_the_free_text_too():
    for phrase, command in phrases.COMMANDS.items():
        if command[0] in ("weather", "car_info", "route_status"):
            assert understand(phrase) == command, phrase


def test_decide_weighs_both_transcripts():
    # The phrase list cut the sentence down to something it knows.
    assert decide(words("anuluj trasę"), "zaplanuj trasę do nowego sącza")[0] == "plan_route"
    assert decide(words("jaka jest pogoda"), "jaka jest stolica portugalii") is None
    assert decide(words("włącz grzanie foteli"), "łącz grzanie foteli")[1]["seat"] == "both"


# ── the recognizer's state machine ────────────────────────────────────────

class FakeRecognizer:
    """Each fed chunk is one word (or b'.' = the end of the sentence)."""

    def __init__(self, known):
        self.known = known
        self.heard = []

    def accept(self, pcm):
        for token in pcm.decode().split("|"):
            token = token.strip()
            if token == ".":
                return True
            if token:
                self.heard.append(token)
        return False

    def partial(self):
        return " ".join(self.heard)

    def result(self):
        out, self.heard = self.heard, []
        return [{"w": w, "c": 0.9, "s": 0.0 if w in ("[unk]", "hej", "alfa") else 1.0} for w in out]

    final = result

    def close(self):
        pass


def make_engine():
    out = []
    return worker.Engine(FakeRecognizer, ["x"], out.append), out


def last_text(out):
    return out[-1]["text"]


def say(engine, *tokens):
    for token in tokens:
        engine.feed((token + "|").encode())


def test_command_in_one_breath():
    e, out = make_engine()
    say(e, "[unk]", "hej", "alfa", "ścisz", "muzykę", ".")
    assert [m["t"] for m in out] == ["wake", "final"]
    assert [w["w"] for w in out[1]["words"]] == ["ścisz", "muzykę"]
    assert last_text(out) == "ścisz muzykę" and out[1]["sure"] is True
    with wave.open(io.BytesIO(base64.b64decode(out[1]["wav"]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    say(e, "hej", "alfa", "ścisz", ".")             # deaf until BCM has answered
    assert len(out) == 2
    e.control("U")
    say(e, "hej", "alfa", "ścisz", ".")
    assert len(out) == 4


def test_pause_after_the_wake_words():
    e, out = make_engine()
    say(e, "hej", "alfa", ".", ".", "ścisz", ".")
    assert [m["t"] for m in out] == ["wake", "listening", "final"]


def test_no_new_word_ends_the_sentence_in_noise():
    e, out = make_engine()
    say(e, "hej", "alfa", "ścisz")
    for _ in range(13):
        e.feed(b" " * worker.CHUNK)
    assert [m["t"] for m in out] == ["wake", "final"]


def test_a_command_ended_early_waits_for_the_free_recognizer():
    class Impatient(FakeRecognizer):
        """The one with the phrases takes unknown words for silence."""
        def accept(self, pcm):
            ended = super().accept(pcm)
            return ended or (self.known not in (None, [worker.WAKE, "[unk]"]) and len(self.heard) > 2)
    out = []
    e = worker.Engine(Impatient, ["x"], out.append)
    say(e, "hej", "alfa", "zaplanuj", "trasę", "do", "gdańska", ".")
    assert last_text(out) == "zaplanuj trasę do gdańska"


def test_audio_without_the_wake_words_never_leaves():
    e, out = make_engine()
    say(e, "włącz", "grzanie", ".", "alfa", "hej", ".")
    assert out == []


def test_follow_up_needs_no_wake_words_and_times_out():
    e, out = make_engine()
    e.control("L")
    say(e, "gdańsk", ".")
    assert out[0]["t"] == "final"
    e.control("L")
    for _ in range(80):                             # 8 s of silence
        e.feed(b" " * worker.CHUNK)
    assert [m["t"] for m in out] == ["final", "cancel"]
    say(e, "gdańsk", ".")
    assert len(out) == 2


def test_uncertain_wake_words_are_a_false_alarm(monkeypatch):
    e, out = make_engine()
    monkeypatch.setattr(worker, "WAKE_CONFIDENCE", 0.95)
    say(e, "hej", "alfa", "ścisz", ".")
    assert [m["t"] for m in out] == ["wake", "cancel"]


# ── tools ─────────────────────────────────────────────────────────────────

@pytest.fixture
def seats(monkeypatch):
    module = sc.SeatClimate(Cfg(), EventBus(), serial_factory=lambda: None)
    module._set_status("ok")
    monkeypatch.setattr(sc, "_instance", module)
    return module


def test_seats(seats):
    a = act.Actions(Cfg(), EventBus())
    assert a.run("seats", {"seat": "both", "function": "heat"}) == "Grzanie obu foteli, poziom dwa."
    assert seats._want["left"]["heat"] == seats._want["right"]["heat"] == 2
    a.run("seats", {"seat": "driver", "function": "vent_back", "level": 3.0})
    assert seats._want["left"] == {"heat": 0, "back": 3, "cushion": 0}
    a.run("seats", {"seat": "both", "function": "all", "level": 0})
    assert not any(v for s in seats._want.values() for v in s.values())
    for bad in ({"seat": "x", "function": "heat"}, {"seat": "driver", "function": "heat", "level": 9},
                {"seat": "driver", "function": "all", "level": 3}, {"seat": ["driver"]}):
        a.run("seats", bad)
    assert not any(v for s in seats._want.values() for v in s.values())
    seats._set_status("offline")
    assert "nie odpowiada" in a.run("seats", {"seat": "driver", "function": "heat", "level": 1})


def test_right_hand_drive(seats):
    act.Actions(Cfg({"voice_assistant.driver_seat": "right"}), EventBus()).run(
        "seats", {"seat": "driver", "function": "heat", "level": 1})
    assert seats._want["right"]["heat"] == 1 and seats._want["left"]["heat"] == 0


def test_music_presses_only_what_changes_something():
    bus, seen = EventBus(), []
    for topic in ("input.volume_down", "input.mute", "bt.cmd.media"):
        bus.subscribe(topic, lambda t, v, ts: seen.append((t, v)))
    a = act.Actions(Cfg(), bus)
    a.run("music", {"action": "quieter"})
    a.run("music", {"action": "unmute"})            # not muted
    a.run("music", {"action": "pause"})             # nothing plays
    bus.publish("bt.media_playing", True)
    a.run("music", {"action": "pause"})
    a.run("music", {"action": "mute"})
    assert seen == [("input.volume_down", 10), ("bt.cmd.media", "pause"), ("input.mute", True)]


NOON = time.mktime((2026, 12, 28, 12, 0, 0, 0, 0, -1))


def weather_bus(slot):
    bus = EventBus()
    manager = SimpleNamespace(forecast_at=lambda lat, lon, eta: slot(NOON + eta * 60))
    bus.publish("weather._internals", {"manager": manager})
    bus.publish("weather.status", {"source": "live"})
    bus.publish("weather.lat", 52.2)
    bus.publish("weather.lon", 21.0)
    bus.publish("weather.city", "Warszawa, PL")
    bus.publish("weather.current", {"temp": -3.2, "weather_id": 600, "wind_speed": 12})
    return bus


def test_weather():
    def slot(ts):
        hour = time.localtime(ts).tm_hour
        return {"slot_ts": ts, "temp": hour / 3, "weather_id": 803, "pop": 0.1,
                "rain_mm": 1.5 if hour == 15 else 0}
    a = act.Actions(Cfg(), weather_bus(slot), wall=lambda: NOON)
    assert a.run("weather", {"day": "now"}) == "Warszawa: minus 3 stopnie, lekki śnieg."
    assert a.run("weather", {"day": "tomorrow", "topic": "rain"}) == \
        "Tak, jutro deszcz od około godziny 15."
    assert a.run("weather", {"day": "tomorrow"}) == \
        "Warszawa: jutro od 2 do 7 stopni, deszcz od około godziny 15."
    a._bus.publish("weather.status", {"source": "demo"})
    assert "Nie mam" in a.run("weather", {"day": "now"})        # never the sample data


def geocoder(label="Gdańsk, PM, Polska", coords=(18.65, 54.35), status=200):
    calls = []

    def http(method, url, headers, timeout):
        calls.append(url)
        return status, json.dumps({"features": [{"geometry": {"coordinates": list(coords)},
                                                 "properties": {"label": label}}]}).encode()
    return http, calls


def test_plan_route():
    bus = EventBus()
    planner = SimpleNamespace(plan=lambda start, dest, avg_consumption: {
        "distance_km": 341.6, "duration_min": 221, "geometry": [[52.2, 21.0], [54.35, 18.65]]})
    trip = TripComputer(bus, planner)
    trip._start_worker = lambda target, name: target()
    bus.publish("gps.fix", True)
    bus.publish("gps.lat", 52.2)
    bus.publish("gps.lon", 21.0)
    http, calls = geocoder()
    a = act.Actions(Cfg({"travel.openrouteservice_key": "k"}), bus, http=http, sleep=lambda s: None)
    answer = a.run("plan_route", {"destination": "Gdańsk"})
    assert answer.startswith("Gdańsk: 342 kilometry") and "3 godziny 41 minut" in answer
    assert "focus.point.lat=52.20" in calls[0] and "k" not in calls[0].split("?")[0][-1:]
    assert bus.get_last(act.TOPIC_SHOW_SCREEN)[0] == "a3"
    assert a.run("route_status", {}).startswith("Do celu, Gdańsk: 342")
    assert a.run("cancel_route", {}) == "Trasa usunięta."
    assert trip.destination_name is None
    assert a.run("route_status", {}) == "Nie ma ustawionej trasy."


def test_plan_route_failures():
    http, _ = geocoder(status=500)
    assert "klucza" in act.Actions(Cfg(), EventBus(), http=http).run("plan_route", {"destination": "Gdańsk"})
    cfg = Cfg({"travel.openrouteservice_key": "k"})
    assert "nie odpowiada" in act.Actions(cfg, EventBus(), http=http).run(
        "plan_route", {"destination": "Gdańsk"})
    http, _ = geocoder(coords=(999, 999))
    assert "Nie znalazłem" in act.Actions(cfg, EventBus(), http=http).run(
        "plan_route", {"destination": "Gdańsk"})


def test_trip_computer_ignores_bad_commands():
    bus = EventBus()
    trip = TripComputer(bus, SimpleNamespace(plan=None))
    trip._start_worker = lambda target, name: pytest.fail("planned")
    for bad in (None, {"lat": "x", "lon": 1, "name": "a"}, {"lat": 1, "lon": 2, "name": ""}):
        bus.publish(TOPIC_SET_DESTINATION, bad)
    bus.publish(TOPIC_CLEAR, True)
    assert trip.destination_name is None


def test_remaining_share():
    line = [[50.0, 20.0], [51.0, 20.0], [52.0, 20.0]]
    assert act.remaining_share(line, (51.01, 20.0)) == pytest.approx(0.5, abs=0.01)
    assert act.remaining_share(line, (51.0, 25.0)) is None
    assert act.remaining_share([], (51.0, 20.0)) is None


def test_car_info():
    bus = EventBus()
    a = act.Actions(Cfg(), bus)
    assert "Nie mam" in a.run("car_info", {"topic": "engine_temp"})
    bus.publish("obd.coolant_temp", 88.4)
    bus.publish("obd.battery_voltage", 14.12)
    bus.publish("obd.dtc.codes", [{"code": "P0401", "name": "EGR: za mały przepływ"}])
    bus.publish("fuel.stats", {"est_range_km": 512, "fuel_left_est_l": 33.6,
                               "avg_l100_effective": 6.53})
    bus.publish("service.plan", {"items": [{"id": "oil", "km_left": 2300, "days_left": 90,
                                            "by": "km", "level": "ok"}]})
    say_ = lambda topic: a.run("car_info", {"topic": topic})
    assert say_("engine_temp") == "Silnik ma 88 stopni."
    assert say_("voltage") == "Napięcie to 14,1 wolta."
    assert say_("faults") == "1 błąd: EGR: za mały przepływ."
    assert say_("range") == "Około 512 kilometrów, w baku około 34 litry."
    assert say_("consumption") == "Średnio 6,5 litra na sto kilometrów."
    assert say_("service") == "Olej: za 2300 kilometrów."
    a._wall = lambda: time.time() + 300
    assert "Nie mam" in say_("engine_temp")         # an old reading is not "now"


def test_unknown_tools_and_crashes_are_answered():
    a = act.Actions(Cfg(), EventBus())
    assert a.run("unlock_doors", {}) == a.run(["x"], {}) == "Tego nie potrafię."
    a._tools["music"] = lambda args: 1 / 0
    assert a.run("music", {}) == "Coś poszło nie tak."


# ── Gemini ────────────────────────────────────────────────────────────────

KEY = "AIza" + "x" * 35


def client(*answers, run=lambda n, a: "zrobione", **cfg):
    sent = []

    def http(url, headers, body, timeout):
        sent.append((url, headers, json.loads(body)))
        status, content = answers[len(sent) - 1]
        return status, json.dumps({"candidates": [{"content": content}]}).encode() if content else b""
    cfg = {"voice_assistant.gemini.key": KEY, **cfg}
    return gm.Gemini(Cfg(cfg), run, http=http, clock=lambda: 0.0), sent


def text(value):
    return 200, {"role": "model", "parts": [{"text": value}]}


def test_gemini_tool_round_trip_and_memory():
    call = (200, {"role": "model", "parts": [
        {"functionCall": {"name": "seats", "args": {"seat": "driver"}, "id": "7"},
         "thoughtSignature": "sig"}]})
    ran = []
    g, sent = client(call, text("**Grzeję** fotel."), text("Jutro też."),
                     run=lambda n, a: ran.append((n, a)) or "ok")
    assert g.ask("UklGRg==", "Warszawa") == "Grzeję fotel."
    assert ran == [("seats", {"seat": "driver"})]
    url, headers, body = sent[1]
    assert KEY not in url and headers["x-goog-api-key"] == KEY
    assert body["contents"][1]["parts"][0]["thoughtSignature"] == "sig"
    assert body["contents"][2]["parts"][0]["functionResponse"] == \
        {"name": "seats", "response": {"result": "ok"}, "id": "7"}
    g.ask("UklGRg==")
    assert len(sent[2][2]["contents"]) == 5         # the first exchange went along
    g._clock = lambda: gm.MEMORY_S + 1
    g._http = lambda *a: sent.append(json.loads(a[2])) or (0, b"")
    assert g.ask("UklGRg==") == "Nie mam połączenia z internetem."
    assert len(sent[-1]["contents"]) == 1


def test_gemini_errors_limits_and_bad_answers():
    assert "Limit" in client((429, None))[0].ask("")
    assert "Klucz" in client((403, None))[0].ask("")
    assert client((200, {"parts": "x"}))[0].ask("") == "Nie zrozumiałem."
    loop = (200, {"parts": [{"functionCall": {"name": "x"}}]})
    g, sent = client(*[loop] * 10)
    assert "Nie udało" in g.ask("") and len(sent) == gm.MAX_ROUNDS
    g, sent = client(text("a"), **{"voice_assistant.gemini.max_per_day": 1})
    g.ask("")
    assert "limit" in g.ask("") and len(sent) == 1


def test_gemini_settings_are_checked():
    g = gm.Gemini(Cfg({"voice_assistant.gemini.key": "zły klucz",
                       "voice_assistant.gemini.model": "../x"}), None)
    assert not g.ready and g.model == gm.DEFAULT_MODEL


# ── the module ────────────────────────────────────────────────────────────

class FakeListener:
    def __init__(self):
        self.running = False
        self.sent = []
        self.trouble = ""

    def problem(self):
        return self.trouble

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def send(self, byte):
        self.sent.append(byte)


@pytest.fixture
def env():
    bus, clock = EventBus(), SimpleNamespace(t=0.0)
    bus.publish("voice.status", {"enabled": True})
    said = []
    bus.subscribe(announce_api.TOPIC, lambda t, v, ts: said.append(v))
    actions = SimpleNamespace(run=lambda tool, args: {"music": ""}.get(tool, "Grzanie włączone."))
    gemini = SimpleNamespace(ready=False, model="m", ask=lambda wav, city: "Z Gemini.")
    chat = SimpleNamespace(ask=lambda text, facts: "Dokąd jedziemy?")
    cfg = Cfg()
    m = va.VoiceAssistant(cfg, bus, listener=FakeListener(), actions=actions, chat=chat, gemini=gemini,
                          clock=lambda: clock.t)
    m.handle({"t": "check"})
    return SimpleNamespace(m=m, bus=bus, clock=clock, said=said, cfg=cfg, gemini=gemini, chat=chat,
                           state=lambda: bus.get_last(va.TOPIC)[0],
                           low=lambda: (bus.get_last(va.LISTENING_TOPIC) or (None,))[0])


def test_command_is_answered_aloud(env):
    env.m.handle({"t": "wake"})
    assert env.state()["state"] == "listening" and env.low() is True
    env.m.handle({"t": "final", "words": words("włącz grzanie foteli"), "wav": ""})
    assert env.state() == {"state": "answer", "text": "Grzanie włączone."} and env.low() is False
    assert [(r["category"], r["text"]) for r in env.said] == [("assistant", "Grzanie włączone.")]
    env.m.handle({"t": "voice", "on": True})
    env.m.handle({"t": "voice", "on": False})
    assert env.m.listener.sent == ["M", "U"]        # deaf only while it speaks
    env.clock.t += va.SHOW_S
    env.m.handle({"t": "check"})
    assert env.state()["state"] == "idle"


def test_music_needs_no_words(env):
    env.m.handle({"t": "final", "words": words("ścisz"), "wav": ""})
    assert env.said == [] and env.state()["state"] == "idle" and env.m.listener.sent == ["U"]


def test_a_question_opens_the_microphone(env):
    env.m.handle({"t": "final", "words": words("[unk]"), "text": "jedźmy gdzieś", "sure": True,
                  "wav": "UklGRg=="})
    env.m.handle({"t": "voice", "on": True})
    env.m.handle({"t": "voice", "on": False})
    assert env.m.listener.sent[-1] == "L"
    assert env.state() == {"state": "listening", "text": "Dokąd jedziemy?"}
    env.m.handle({"t": "cancel"})
    assert env.state()["state"] == "idle" and env.low() is False


def test_who_answers_a_question(env):
    question = {"t": "final", "words": [], "text": "kto to był", "sure": True, "wav": "UklGRg=="}
    env.chat.ask = lambda text, facts: ""                  # no internet, no Bielik
    env.m.handle(question)
    assert env.state()["text"] == va.NOT_UNDERSTOOD
    env.gemini.ready = True
    env.m.handle(question)
    assert env.state()["text"] == "Z Gemini."


def test_talk_that_only_sounded_like_the_wake_words_is_dropped(env):
    env.chat.ask = None
    env.m.handle({"t": "final", "words": [], "text": "chodź tutaj", "sure": False, "wav": "x"})
    assert env.said == [] and env.state()["state"] == "idle" and env.m.listener.sent == ["U"]
    env.chat.ask = lambda text, facts: "Lizbona."          # a clear question counts in noise too
    env.m.handle({"t": "final", "words": [], "text": "jaka jest stolica portugalii", "sure": False})
    assert env.state()["text"] == "Lizbona."


# ── web search and Bielik ─────────────────────────────────────────────────

def chat(tavily=(0, b""), wikipedia=(0, b""), bielik="", **cfg):
    """→ ``(Chat, requests)``; ``bielik`` '' = not running."""
    seen = []

    def http(url, headers, body, timeout):
        seen.append((url, headers, json.loads(body) if body else None))
        if url == ch.TAVILY:
            return tavily
        if url.startswith(ch.WIKIPEDIA):
            return wikipedia
        assert url.startswith("http://127.0.0.1:")
        return (200, json.dumps({"choices": [{"message": {"content": bielik},
                                              "finish_reason": "stop"}]}).encode()) if bielik else (0, b"")
    return ch.Chat(Cfg(cfg), http=http, clock=lambda: 0.0), seen


def tavily(answer, *texts):
    return 200, json.dumps({"answer": answer, "results": [{"content": t} for t in texts]}).encode()


WIKI = (200, json.dumps({"query": {"pages": {
    "1": {"index": 2, "extract": "Coimbra – miasto."},
    "2": {"index": 1, "extract": "Lizbona (port. Lisboa) – stolica Portugalii."}}}}).encode())


def test_a_ready_answer_from_the_web_is_read():
    c, seen = chat(tavily("**Lizbona** jest stolicą."))
    assert c.ask("jaka jest stolica portugalii") == "Lizbona jest stolicą."
    assert len(seen) == 1 and seen[0][1]["X-Tavily-Access-Mode"] == "keyless"
    key = "tvly-dev-" + "a" * 24
    c, seen = chat(tavily("Tak."), **{"voice_assistant.web_search.key": key})
    c.ask("czy")
    assert seen[0][1]["Authorization"] == f"Bearer {key}" and "X-Tavily-Access-Mode" not in seen[0][1]
    assert key not in json.dumps(seen[0][2]) + seen[0][0]


def test_an_english_answer_is_put_into_polish_by_bielik():
    c, seen = chat(tavily("The capital is Lisbon.", "Lisbon is…"), bielik="Lizbona.")
    assert c.ask("jaka jest stolica portugalii") == "Lizbona."
    assert "The capital is Lisbon." in seen[-1][2]["messages"][-1]["content"]


def test_wikipedia_when_the_search_refuses():
    c, seen = chat((429, b""), WIKI, "Lizbona.")
    assert c.ask("jaka jest stolica portugalii") == "Lizbona."
    assert "gsrsearch=stolica+portugalii" in seen[1][0]
    text = seen[2][2]["messages"][-1]["content"]
    assert text.index("Lizbona – stolica") < text.index("Coimbra")
    assert chat((429, b""), (429, b""), "Lizbona.")[0].ask("jaka jest stolica") == ch.REFUSED
    assert chat((429, b""), WIKI)[0].ask("jaka jest stolica portugalii") == ch.NO_ANSWER


def test_offline_and_small_talk():
    assert chat()[0].ask("kto to był") == ch.OFFLINE
    assert chat(bielik="Nie wiem.")[0].ask("kto to był") == "Nie wiem."
    c, seen = chat(bielik="Żart.")
    assert c.ask("opowiedz dowcip") == "Żart." and len(seen) == 1
    c.ask("opowiedz żart")
    assert [m["role"] for m in seen[1][2]["messages"]] == ["system", "user", "assistant", "user"]
    c, seen = chat(**{"voice_assistant.web_search.enabled": False,
                      "voice_assistant.bielik.enabled": False})
    assert c.ask("kto to był") == "" and c.ask(None) == "" and seen == []


def test_warning_lights_are_never_left_to_a_model():
    c, seen = chat(tavily("Jedź dalej."), bielik="Jedź dalej.")
    assert "wyłącz silnik" in c.ask("co zrobić gdy zaświeci się kontrolka oleju") and seen == []


def test_an_order_it_cannot_carry_out_is_not_confirmed():
    c, seen = chat(tavily("Tak."), bielik="Okno otwarte.")
    assert c.ask("otwórz okno") == ch.CANNOT and seen == []
    assert c.ask("zmieniłem zdanie") != ch.CANNOT


def test_broken_replies_and_a_bad_key():
    assert chat((200, b"[]"), (200, b"x"))[0].ask("kto to był") == ch.NO_ANSWER
    assert chat(**{"voice_assistant.web_search.key": "zły"})[0]._key == ""


# ── installers ────────────────────────────────────────────────────────────

def test_installers_pin_every_download_and_bielik_stays_local():
    scripts = REPO / "config" / "scripts"
    for name in ("vosk", "bielik"):
        script = (scripts / f"install-{name}.sh").read_text(encoding="utf-8")
        assert subprocess.run(["bash", "-n", str(scripts / f"install-{name}.sh")]).returncode == 0
        rows = [line.split() for line in (scripts / f"{name}-sha256.txt").read_text().splitlines()
                if line and not line.startswith("#")]
        assert len(rows) == 2
        for digest, file in rows:
            assert len(digest) == 64 and file.removesuffix(".zip") in script
    unit = (REPO / "config/systemd/bcm-bielik.service").read_text(encoding="utf-8")
    assert f"--host 127.0.0.1 --port {ch.DEFAULT_PORT} " in unit and "IPAddressDeny=any" in unit


def test_silent_voice_module_does_not_leave_it_deaf(env):
    env.m.handle({"t": "final", "words": words("włącz grzanie"), "wav": ""})
    env.clock.t += va.SPEECH_START_S
    env.m.handle({"t": "check"})
    assert env.m.listener.sent == ["U"]
    env.bus.publish("voice.status", {"enabled": False})
    env.m.handle({"t": "final", "words": words("włącz grzanie"), "wav": ""})
    assert len(env.said) == 1 and env.m.listener.sent == ["U", "U"]


@pytest.mark.parametrize("topic, value", [
    ("bt.call_state", "active"), ("audio.phone_call", True), ("audio.mic_state", {"state": "none"})])
def test_microphone_is_closed(env, topic, value):
    for t, cb in env.m._subs:
        env.bus.subscribe(t, cb)
    assert env.m.listener.running
    env.m.handle({"t": "wake"})
    env.bus.publish(topic, value)
    env.m.handle({"t": "check"})
    assert not env.m.listener.running and env.state()["state"] == "idle"
    env.m.handle({"t": "final", "words": words("włącz grzanie"), "wav": ""})
    assert env.said == []


def test_switched_off_live_and_missing_engine(env):
    env.cfg["voice_assistant.enabled"] = False
    env.m.handle({"t": "check"})
    assert not env.m.listener.running
    env.cfg["voice_assistant.enabled"] = True
    env.m.listener.trouble = "no_engine"
    env.m.handle({"t": "check"})
    env.m.handle({"t": "check"})
    notes = env.bus.get_last("system.notifications")[0]
    assert len(notes) == 1 and "install-vosk.sh" in notes[0]["desc"]


def test_stop_while_the_answer_is_read(env):
    cancelled = []
    env.bus.subscribe(announce_api.CANCEL_TOPIC, lambda t, v, ts: cancelled.append(v))
    env.m.handle({"t": "final", "words": words("włącz grzanie foteli"), "text": "", "sure": True})
    env.m.handle({"t": "voice", "on": True})
    env.m._on_stop(va.STOP_TOPIC, True)
    env.m.handle(env.m._events.get_nowait())
    env.m.handle({"t": "voice", "on": False})
    assert cancelled == ["assistant"] and env.state()["state"] == "idle"
    assert env.m.listener.sent[-1] == "U" and env.m._deadline is None


def test_stop_while_the_answer_is_looked_up(env):
    def ask(text, facts):
        env.m._on_stop(va.STOP_TOPIC, True)
        assert env.state()["state"] == "idle" and not env.low()      # at once, not after the search
        return "Długa zła odpowiedź?"
    env.chat.ask = ask
    env.m.handle({"t": "final", "words": [], "text": "kto to był", "sure": True})
    env.m.handle(env.m._events.get_nowait())
    assert env.said == [] and env.state()["state"] == "idle"
    env.chat.ask = lambda text, facts: "Mieszko."
    env.m.handle({"t": "final", "words": [], "text": "kto to był", "sure": True})
    assert env.said[-1]["text"] == "Mieszko."       # only that one was stopped


def test_seats_stronger_weaker_and_status(seats):
    a = act.Actions(Cfg(), EventBus())
    ask = lambda **args: a.run("seats", {"seat": "driver", "function": "heat", **args})
    assert ask(step=-1) == "Grzanie fotela kierowcy: już wyłączone."
    assert ask(step=1) == "Grzanie fotela kierowcy, poziom jeden."
    ask(level=3)
    assert ask(step=1) == "Grzanie fotela kierowcy: to już najwyższy poziom."
    assert ask(step=-1) == "Grzanie fotela kierowcy, poziom dwa."
    a.run("seats", {"seat": "passenger", "function": "vent_back", "level": 1})
    status = "Fotel kierowcy: grzanie dwa. Fotel pasażera: chłodzenie oparcia jeden."
    assert a.run("car_info", {"topic": "seats"}) == status
    seats._status = "simulation"
    assert "symulacja" in ask(level=1) and "symulacja" in a.run("car_info", {"topic": "seats"})
    seats._status = "offline"
    assert "Nie mam połączenia" in a.run("car_info", {"topic": "seats"})
    assert ask(level=2) == "Sterownik foteli nie odpowiada."


def test_split_speech():
    long = " ".join(f"To jest zdanie numer {i} o Alfie Romeo." for i in range(30))
    parts = va.split_speech(long)
    assert len(parts) == va.MAX_CHUNKS
    assert all(len(p) <= announce_api.MAX_TEXT and p.endswith(".") for p in parts)


# ── listener, voice queue, ducking, dashboard ─────────────────────────────

def test_listener_children_get_no_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("BCM_GEMINI_API_KEY", "secret")
    started, events = [], []

    class Proc:
        def __init__(self, argv, env, **kw):
            started.append((argv, env))
            self.stdout = io.BytesIO(b'{"t": "ready"}\nnot json\n[1]\n')

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0
    lis = ln.Listener(events.append, popen=Proc, which=lambda name: "/usr/bin/" + name)
    lis._session(__import__("threading").Event(), str(tmp_path / "g.json"))
    assert events == [{"t": "ready"}]
    assert started[0][0][0] == "pw-record" and started[1][0][2] == ln.WORKER
    assert all("BCM_GEMINI_API_KEY" not in env for _, env in started)
    assert lis._control_fd is None and lis._procs == []
    assert lis.problem() == "no_engine"


def test_answers_skip_dedupe_and_rate_limit():
    q = AnnounceQueue(Settings(max_per_min=1, min_gap_s=60), clock=lambda: 10.0, wall=time.time)
    for _ in range(3):
        req = announce_api.make_request("assistant", "Jest dziesiąta.", priority="high")
        assert announce_api.validate_request(req) and q.offer(req) == "queued"
        item = q.next(False)
        assert item is not None
        q.mark_spoken(item)


def test_music_is_low_while_listening():
    bus = EventBus()
    d = DuckingManager(bus)
    bus.publish("audio.voice_listening", True)
    assert d.current_duck_db == -18.0
    bus.publish("audio.voice_announcement", True)
    bus.publish("audio.voice_listening", False)
    assert d.current_duck_db == -12.0


def test_dashboard_payload():
    assert wv._show_screen("a4") == "a4"
    assert wv._show_screen("x") is None and wv._show_screen(None) is None
    assert wv._assistant_summary({"state": "idle", "text": ""}) is None
    assert wv._assistant_summary("x") is None
    assert wv._assistant_summary({"state": "answer", "text": "a\nb", "x": 1}) == \
        {"state": "answer", "text": "a b"}


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_bubble_view():
    script = ("const B=require(process.argv[1]);console.log(JSON.stringify(["
              "B.viewOf(null),B.viewOf({state:'idle'}),B.viewOf({state:'answer',text:''}),"
              "B.viewOf({state:'answer',text:'Tak.'}).text,B.viewOf({state:'listening'}).label[1]]))")
    res = subprocess.run([NODE, "-e", script,
                          str(REPO / "src/dashboard/web/js/components/assistant_bubble.js")],
                         capture_output=True, text=True, timeout=30)
    assert json.loads(res.stdout) == [None, None, None, "Tak.", "Słucham…"], res.stderr


@pytest.fixture
def setup_run(tmp_path):
    """Runs setup-voice-assistant.sh on a copy with stubbed installers."""
    root = tmp_path / "bcm"
    scripts = root / "config" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(REPO / "config/scripts/setup-voice-assistant.sh", scripts)
    shutil.copy(REPO / "config/bcm_config.yaml", root / "config")
    (root / "src").symlink_to(REPO / "src")
    (scripts / "install-vosk.sh").write_text('mkdir -p "$BCM_VOSK_DIR/lib" "$BCM_VOSK_DIR/model"\n'
                                             'touch "$BCM_VOSK_DIR/lib/libvosk.so"\n')
    (scripts / "install-bielik.sh").write_text("exit 1\n")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, body in (("systemctl", f'echo "$1" >> {tmp_path}/systemctl'), ("id", "echo 0")):
        (stubs / name).write_text(f"#!/bin/sh\n{body}\n")
        (stubs / name).chmod(0o755)
    env_file = tmp_path / "bcm.env"

    def run(key):
        res = subprocess.run(
            ["bash", str(scripts / "setup-voice-assistant.sh")], input=key + "\n", text=True,
            capture_output=True, timeout=60,
            env={"PATH": f"{stubs}:{Path(sys.executable).parent}:/usr/bin:/bin",
                 "BCM_ENV_FILE": str(env_file), "BCM_VOSK_DIR": str(tmp_path / "vosk"),
                 "BCM_SETUP_STDIN": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        return res, env_file, root / "config" / "local.yaml", tmp_path / "systemctl"
    return run


def test_setup_script_does_everything(setup_run, tmp_path):
    (tmp_path / "bcm.env").write_text("BCM_OWM_API_KEY=abc\nBCM_TAVILY_API_KEY=")
    key = "tvly-dev-" + "a" * 24
    res, env_file, local, calls = setup_run(key)
    assert res.returncode == 0, res.stdout + res.stderr
    assert env_file.read_text() == f"BCM_OWM_API_KEY=abc\nBCM_TAVILY_API_KEY={key}\n"
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert key not in res.stdout + res.stderr
    assert "voice_assistant: true" in local.read_text()
    assert calls.read_text().split() == ["stop", "start"]       # and Bielik failed: no matter
    assert "Bielik: NIE działa" in res.stdout
    assert "już jest" in setup_run("")[0].stdout


def test_setup_script_refuses_a_wrong_key_and_goes_on(setup_run):
    res, env_file, local, _ = setup_run("haslo; rm -rf /")
    assert res.returncode == 0 and not env_file.exists() and local.exists()


def test_the_car_tells_its_mileage_and_this_drive():
    bus = EventBus()
    a = act.Actions(Cfg(), bus)
    say_ = lambda topic: a.run("car_info", {"topic": topic})
    assert "Nie mam" in say_("odometer") and "Nie masz" in say_("refuel") and "Nie mam" in say_("trip")
    bus.publish("obd.odometer", 262206.3)
    assert say_("odometer") == "Według sterownika 262206 kilometrów."
    bus.publish("fuel.stats", {
        "odometer_now_est": 258001, "last_refuel": {"ts": time.time(), "litres": 41.2},
        "ecu_since_refuel": {"km": 122.0, "litres": 7.9, "l100": 6.5}})
    assert say_("odometer") == "Według sterownika 262206 kilometrów, na liczniku około 258001 kilometrów."
    assert say_("refuel") == "Ostatnie tankowanie: dzisiaj, 41 litrów. " \
                             "Od tamtej pory 122 kilometry, średnio 6,5 litra na sto."
    for key, value in (("distance", 24.0), ("avg_speed", 48.0), ("avg_consumption", 6.6)):
        bus.publish(f"trip.{key}", value)
    assert say_("trip") == "W tej jeździe 24 kilometry, 30 minut, średnio 6,6 litra na sto, " \
                           "razem około 1,6 litra."
    bus.publish("obd.boost", 0.93)
    assert say_("boost") == "Doładowanie 0,9 bara."


CHORZOW = (50.30, 18.95)


def driver(road=True, stats=None, trips=()):
    """Actions of a car parked in Kraków, by its last recorded journey."""
    bus = EventBus()
    bus.publish("fuel.stats", {"avg_l100_effective": 6.5, "fuel_left_est_l": 30.0, "reserve_l": 8.0,
                               "recent": [{"price_per_l": 6.0}], **(stats or {})})
    bus.publish("tracking._internals", {"tracker": SimpleNamespace(
        trips_between=lambda lo, hi: list(trips))})
    answer = {"distance_km": 82.4, "duration_min": 65.0} if road else None
    planner = SimpleNamespace(road=lambda start, dest: answer)
    http, _ = geocoder("Chorzów, SL, Polska", (CHORZOW[1], CHORZOW[0]))
    return act.Actions(Cfg({"travel.openrouteservice_key": "k"}), bus, http=http,
                       planner=planner, sleep=lambda s: None), bus


def journey(start, end, days_ago, km=81.0, **more):
    t0 = time.time() - days_ago * 86400
    return {"start_ts": t0, "end_ts": t0 + 4000, "distance_km": km, "start": start, "end": end,
            "open": False, **more}


def test_fuel_for_a_drive():
    krakow = (50.06, 19.94)
    a, bus = driver(trips=[journey(krakow, CHORZOW, 1), journey(CHORZOW, krakow, 0.5)])
    ask = lambda **args: a.run("drive_info", {"destination": "Chorzów", "topic": "fuel", **args})
    basis = "Chorzów: 82 kilometry. Przy średnim spalaniu 6,5 to około 5,4 litra, czyli 32 złote."
    assert ask().startswith(basis + " Ostatnio, ") and ask().endswith(": 81 kilometrów.")
    assert ask(topic="last").startswith("Chorzów. Ostatnio, ")
    assert ask(topic="distance") == "Chorzów: 82 kilometry, około 1 godzina 5 minut."
    assert "tam i z powrotem: 165 kilometrów" in ask(both_ways=True)
    assert bus.get_last("trip.set_destination") is None and bus.get_last(act.TOPIC_SHOW_SCREEN) is None


def test_fuel_for_a_drive_without_all_the_data():
    a, bus = driver()                               # no fix, no journey
    ask = lambda act_=None, **args: (act_ or a).run(
        "drive_info", {"destination": "Chorzów", "topic": "fuel", **args})
    assert ask() == "Nie znam pozycji auta, więc nie policzę drogi."
    assert ask(topic="last") == "Nie mam zapisanej jazdy: Chorzów."
    for topic, value in (("fix", True), ("lat", 50.06), ("lon", 19.94)):
        bus.publish(f"gps.{topic}", value)
    assert ask().endswith("czyli 32 złote.")
    bus.publish("fuel.stats", {"avg_l100_effective": 6.5, "fuel_left_est_l": 9.0, "reserve_l": 8.0})
    assert ask().endswith("5,4 litra. Paliwa może nie wystarczyć, w baku około 9 litrów.")
    bus.publish("fuel.stats", {})
    assert ask() == "Chorzów: 82 kilometry. Nie znam jeszcze spalania tego auta."
    nowhere, _ = driver(road=False, trips=[journey(CHORZOW, (50.06, 19.94), 1)])
    assert ask(nowhere) == "Nie udało się policzyć drogi: Chorzów."


def test_the_last_journey_there_uses_the_litres_of_the_ecu():
    from src.trip.trip_history import TripHistory
    there = journey((50.06, 19.94), CHORZOW, 3)
    around = journey((50.31, 18.96), CHORZOW, 1)    # within the town: not "to Chorzów"
    running = journey((50.06, 19.94), CHORZOW, 0.1, open=True)
    tracker = SimpleNamespace(trips_between=lambda lo, hi: [there, around, running])
    ecu = [(there["start_ts"] + i * 400, 8.1, 0.5) for i in range(1, 11)]
    stats = {"avg_l100_effective": 9.0}
    found = TripHistory(lambda: tracker, lambda: ([], stats, ecu)).last_to(CHORZOW, act.TOWN_KM)
    assert found["start_ts"] == there["start_ts"] and found["litres"] == pytest.approx(5.0, abs=0.1)
    assert TripHistory(lambda: None).last_to(CHORZOW, 7) is None


def test_other_questions_about_the_car_use_only_its_data():
    assert about_car("jaki masz silnik") and not about_car("jaki silnik ma ferrari")
    assert not about_car("ile masz lat")
    bus = EventBus()
    bus.publish("obd.odometer", 262206.3)
    facts = act.Actions(Cfg(), bus).facts()
    assert "1.9 JTD" in facts and "262206" in facts and "Nie mam" not in facts
    c, seen = chat(bielik="Diesel 1.9 JTD.")
    assert c.ask("jaki masz silnik", facts) == "Diesel 1.9 JTD."
    assert len(seen) == 1 and seen[0][0].startswith("http://127.0.0.1")     # never the web
    assert chat(bielik="Mam 19 litrów.")[0].ask("jaki masz bak", facts) == ch.NOT_IN_CAR
    assert chat(bielik="Nie wiem.")[0].ask("jaki masz silnik", facts) == ch.NOT_IN_CAR
    assert chat()[0].ask("jaki masz silnik", facts) == ch.NOT_IN_CAR
