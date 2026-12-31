"""Crash SMS and Traccar WITHOUT a phone in the car: the LTE modem sends.

Why this exists
---------------
The Termux agent on the car phone (``car_phone_agent``) used to own the crash
SMS and the Traccar reports. The phone left the car (its battery was always
flat); an LTE modem with its own SIM and a GPS receiver replaced it. The
agent's logic — countdown, retries, limits, "ODWOLANE" follow-up, the offline
Traccar queue — is proven and tested, so it is not rewritten here: BCM runs
the very same ``tools/car_phone/termux/bcm_agent.py`` inside its own process,
with :class:`ModemPhone` in place of Termux:API.

* **SMS** go through ModemManager (``mmcli``), never through the modem's
  serial ports: ModemManager holds those for the data connection, and a
  second reader would mix up the answers and could cut the internet.
* **Position** is BCM's own ``gps.position`` (the GPS receiver).
* **No pairing, no secret, no adb**: requests are plain method calls
  (:class:`LocalClient`), nothing listens anywhere.

:class:`ModemAgent` IS a ``CarPhoneAgent`` with another transport, so
crash_sms, call112 and traccar use it through ``car_phone_agent.get_agent()``
unchanged. If both modules are switched on, this one wins (two agents would
send every SMS twice).

What the modem cannot do — never offered, whatever the config says
------------------------------------------------------------------
* the alarm on the parked car, the cabin watch and the IR wake: they need a
  device with its own battery, sensors, camera and IR; BCM is off then;
* path B of "Zadzwoń 112" (the modem has no voice): the main phone over
  Bluetooth stays the way to call.

The deadline is held by BCM now. A BCM restart resumes it (state on disk in
``data/modem_agent``, at most 30 min late), but if the crash cuts the
computer's power, nothing is sent until the power is back.

The only switch is ``modules.modem_agent``. Published on
``net.car_phone_agent`` like the phone's agent, plus ``transport: "modem"``,
``modem_state`` (:data:`MODEM_STATES`) and ``signal`` (0..100 or None).
"""

from __future__ import annotations

import importlib.util
import json
import re
import threading
import time
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Optional

from src.core.logger import get_logger
from src.network import car_phone_agent as _cpa
from src.network._proc import clean_error

log = get_logger("network.modem_agent")

AGENT_PATH = Path(__file__).resolve().parents[2] / "tools" / "car_phone" / "termux" / \
    "bcm_agent.py"
STATE_DIR = "data/modem_agent"
#: ``unknown`` = not asked yet; ``no_mmcli`` = ModemManager is not installed.
MODEM_STATES = ("unknown", "ok", "searching", "no_modem", "no_sim", "pin", "denied", "error",
                "no_mmcli")
#: ModemManager states in which the SIM is registered, so SMS can go out.
REGISTERED = ("registered", "connecting", "connected", "disconnecting")
SMS_PATH_RE = re.compile(r"/org/freedesktop/ModemManager1/SMS/[0-9]{1,9}")
QUERY_TIMEOUT_S = 15.0
#: A crash SMS is up to 3 parts, each acknowledged by the network.
SEND_TIMEOUT_S = 60
STATUS_CACHE_S = 5.0
#: Forced off: see "What the modem cannot do".
PHONE_ONLY_TOGGLES = ("parking_guard", "cabin_watch", "remote_session")
#: Remembered SMS objects (only to look up how a timed-out send ended).
LEDGER_MAX = 64


def load_agent_module(path: Path = AGENT_PATH) -> ModuleType:
    """``bcm_agent.py`` by path: it is one standalone file for the phone, not
    a package of BCM."""
    spec = importlib.util.spec_from_file_location("bcm_modem_agent_core", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.log = get_logger("network.modem_agent.core")
    return module


def parse_modem(rc: int, out: str, err: str) -> tuple[str, Optional[int]]:
    """``mmcli -m any -J`` → ``(modem_state, signal %)``."""
    if rc == 127:
        return "no_mmcli", None
    if rc != 0:
        low = f"{out} {err}".lower()
        return ("no_modem" if "find modem" in low or "no modems" in low else "error"), None
    try:
        modem = json.loads(out)["modem"]
        generic = modem["generic"]
        state = generic["state"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return "error", None
    signal = None
    try:
        signal = min(100, max(0, int(generic["signal-quality"]["value"])))
    except (ValueError, KeyError, TypeError):
        pass
    if state in REGISTERED:
        return "ok", signal
    if state == "locked":
        return "pin", signal
    if state == "failed":
        reason = generic.get("state-failed-reason")
        return ("no_sim" if isinstance(reason, str) and "sim" in reason else "error"), signal
    gsm = modem.get("3gpp")
    if isinstance(gsm, dict) and gsm.get("registration-state") == "denied":
        return "denied", signal
    return "searching", signal


def make_phone(core: ModuleType, runner: Callable, clock: Callable[[], float],
               fix: Callable[[], Optional[dict]],
               changed: Callable[[], None] = lambda: None) -> Any:
    """The agent's ``Phone`` interface on top of the modem and BCM's GPS."""

    def mmcli_only(argv: list, stdin: Optional[str], timeout: float) -> tuple[int, str, str]:
        # Everything Termux:API or Magisk (above all ``su``, which exists on
        # the head unit too) must never run here.
        if not argv or argv[0] != "mmcli":
            return 127, "", "not available without the car phone"
        return runner(argv, stdin, timeout)

    class ModemPhone(core.Phone):
        """No method raises (as in ``Phone``)."""

        def __init__(self) -> None:
            super().__init__(mmcli_only, clock)
            self.modem_state = "unknown"
            self.signal: Optional[int] = None
            self._asked_at: Optional[float] = None
            self._status_lock = threading.Lock()
            self._ledger: list[dict] = []

        def refresh(self) -> str:
            """The modem's state, asked at most every STATUS_CACHE_S."""
            with self._status_lock:
                now = clock()
                if self._asked_at is None or now - self._asked_at >= STATUS_CACHE_S:
                    rc, out, err = self._run(["mmcli", "-m", "any", "-J"], None,
                                             QUERY_TIMEOUT_S)
                    before = self.modem_state
                    self.modem_state, self.signal = parse_modem(rc, out, err)
                    self._asked_at = now
                    if self.modem_state != before:
                        (log.info if self.modem_state == "ok" else log.warning)(
                            "LTE modem for SMS: %s -> %s", before, self.modem_state)
                        changed()
                return self.modem_state

        def battery(self) -> Optional[dict]:
            return None

        def sim_ready(self) -> Optional[bool]:
            state = self.refresh()
            if state in ("ok", "searching", "denied"):
                return True
            return False if state in ("no_sim", "pin") else None

        def service_ok(self) -> Optional[bool]:
            """False makes the agent wait (up to 2 min) before it tries
            anyway — right for a modem still starting or out of coverage."""
            return self.refresh() == "ok"

        def send_sms(self, num: str, text: str, slot: Optional[int]) -> tuple[bool, str, bool]:
            """Create + send in ModemManager. Success = the network took every
            part. ``slot`` is the phone's; the modem has one SIM."""
            if not core.E164_RE.fullmatch(num):
                return False, "invalid number", False
            if '"' in text:         # mmcli has no escape for the quote
                return False, "invalid text", False
            rc, out, err = self._run(["mmcli", "-m", "any",
                                      f'--messaging-create-sms=number="{num}",text="{text}"'],
                                     None, QUERY_TIMEOUT_S)
            found = SMS_PATH_RE.search(out)
            if rc != 0 or found is None:
                return False, clean_error(err or out) or f"mmcli exit {rc}", False
            entry = {"num": num, "text": text, "path": found.group(0), "state": "unknown"}
            self._ledger = [*self._ledger, entry][-LEDGER_MAX:]
            rc, out, err = self._run(["mmcli", f"--timeout={SEND_TIMEOUT_S}", "-s",
                                      entry["path"], "--send"], None, SEND_TIMEOUT_S + 10.0)
            if rc == 0:
                entry["state"] = "sent"
                return True, "", True
            detail = clean_error(err or out) or f"mmcli exit {rc}"
            # A timeout says nothing about the network: the state is looked
            # up (sms_counts) before the agent would send it again.
            maybe = rc == core.RC_TIMEOUT or "timeout" in detail.lower() \
                or "timed out" in detail.lower()
            entry["state"] = "unknown" if maybe else "failed"
            return False, detail, maybe

        def sms_counts(self, num: str, text: str) -> Optional[dict]:
            """Sent / failed copies of this very SMS since BCM started."""
            out = {"sent": 0, "failed": 0}
            for entry in self._ledger:
                if entry["num"] != num or entry["text"] != text:
                    continue
                if entry["state"] == "unknown" and self._landed(entry["path"]):
                    entry["state"] = "sent"
                if entry["state"] in out:
                    out[entry["state"]] += 1
            return out

        def _landed(self, path: str) -> bool:
            obj = self._json(["mmcli", "-s", path, "-J"], timeout=QUERY_TIMEOUT_S)
            try:
                return obj["sms"]["properties"]["state"] == "sent"
            except (KeyError, TypeError):
                return False

        def sms_inbox(self) -> Optional[list]:
            return None

        def location(self, try_gps: bool = True) -> Optional[dict]:
            return fix()

        def location_steps(self, steps: Any, max_age_s: Optional[int] = None) -> Optional[dict]:
            pos = fix()
            if pos is None or (max_age_s is not None and pos["age_s"] > max_age_s):
                return None
            return pos

    return ModemPhone()


def fix_from_position(value: Any, age_s: float) -> Optional[dict]:
    """BCM's ``gps.position`` → the agent's fix, None when unusable (no fix,
    out of range, or the demo route — never on a real map)."""
    if not isinstance(value, dict) or value.get("fix") is False or value.get("source") == "demo":
        return None
    lat, lon = _cpa._num(value.get("lat"), -90, 90), _cpa._num(value.get("lon"), -180, 180)
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    out: dict[str, Any] = {"lat": float(lat), "lon": float(lon), "acc": None,
                           "age_s": max(0, int(age_s))}
    speed = _cpa._num(value.get("speed"), 0, 400)
    heading = _cpa._num(value.get("heading"), 0, 360)
    alt = _cpa._num(value.get("alt"), -500, 9000)
    if speed is not None:
        out["speed_ms"] = speed / 3.6
    if heading is not None:
        out["bearing"] = heading
    if alt is not None:
        out["alt"] = alt
    return out


class LocalClient:
    """``AgentClient``'s interface for an agent in this very process: the
    request is a method call, so there is nothing to sign or to pair."""

    proven = False

    def __init__(self, core_agent: Any) -> None:
        self._agent = core_agent

    def request(self, port: int, method: str, path: str, body: Optional[dict] = None,
                sign_key: Optional[bytes] = None) -> tuple[int, dict]:
        try:
            # Through JSON as over HTTP: no object is shared by both sides.
            obj = json.loads(_cpa.canonical_json(body)) if body is not None else None
            status, out = self._agent.call_local(method, path, obj)
            return status, json.loads(_cpa.canonical_json(out))
        except Exception as e:
            log.exception("Modem agent: %s %s failed", method, path)
            raise _cpa.AgentError("http", f"internal error: {type(e).__name__}") from e


class ModemAgent(_cpa.CarPhoneAgent):
    """See the module docstring. ``runner`` / ``traccar_get`` / ``core_clock``
    are for tests."""

    def __init__(self, config: Any, event_bus: Any, state_dir: str = STATE_DIR,
                 clock: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time,
                 runner: Optional[Callable] = None, traccar_get: Optional[Callable] = None,
                 core_clock: Optional[Callable[[], float]] = None) -> None:
        super().__init__(config, event_bus, clock=clock, wall_clock=wall_clock)
        self._core_mod = load_agent_module()
        self._pos_lock = threading.Lock()
        self._pos: Optional[tuple[dict, float]] = None
        core_clock = core_clock or self._core_mod.boot_clock
        self.phone = make_phone(self._core_mod, runner or self._core_mod.default_runner,
                                core_clock, self._fix, self.kick)
        self.core = self._core_mod.Agent(state_dir, clock=core_clock, wall=wall_clock,
                                         pillow=None, traccar_get=traccar_get, phone=self.phone)
        self._client = LocalClient(self.core)
        self._core_stop = threading.Event()

    def _make_client(self, state_path: str, connect: Callable) -> Any:
        return None                 # LocalClient, once the core exists

    # ── lifecycle ─────────────────────────────────────────────────────────

    def _subscriptions(self) -> tuple:
        return (("gps.position", self._on_position),
                ("power.shutting_down", self._on_shutdown))

    def start(self) -> None:
        if self._thread is not None:
            return
        # The threads of bcm_agent.main() that make sense here: SMS, the
        # modem's state, Traccar. Never parking / cabin / the phone's calls.
        for name, target in (("modem-sms", self.core.run_scheduler),
                             ("modem-status", self.core.run_status),
                             ("modem-traccar", self.core.run_traccar)):
            threading.Thread(target=target, args=(self._core_stop,), daemon=True,
                             name=name).start()
        super().start()

    def stop(self) -> None:
        super().stop()
        self._core_stop.set()
        for event in (self.core.wake, self.core.status_kick, self.core.traccar.wake):
            event.set()

    def _on_shutdown(self, topic: str, value: Any, timestamp: float) -> None:
        """BCM is going down — but a crash SMS that is counting down or being
        sent keeps its threads until the process really ends."""
        if value and self.core.health()["active_event"]:
            log.warning("Modem agent: shutdown with a crash SMS pending — sending goes on")
            return
        super()._on_shutdown(topic, value, timestamp)

    # ── what differs from the phone ───────────────────────────────────────

    def forward_spec(self) -> tuple[Optional[tuple[int, bool]], str]:
        return (1, True), ""        # always "up"; the port is not used

    def request_pair(self, code: Any, confirm: Any = False) -> dict:
        return _cpa._result(False, error="already_paired")

    def _desired(self) -> dict:
        out = super()._desired()
        for name in PHONE_ONLY_TOGGLES:
            if out["toggles"].get(name):
                self._warn_once(f"phone_only:{name}", f"modules.{name} needs the car phone — "
                                                      "not possible with the LTE modem")
        out["toggles"] = {k: v and k not in PHONE_ONLY_TOGGLES
                          for k, v in out["toggles"].items() if k != "remote_session"}
        return {k: v for k, v in out.items() if not k.startswith(("park_", "cabin_", "wake_"))}

    def _extra_payload(self) -> dict[str, Any]:
        # Steps of 10 %: the signal wobbles, and every change is published.
        signal = self.phone.signal
        return {"transport": "modem", "modem_state": self.phone.modem_state,
                "signal": None if signal is None else round(signal, -1)}

    # ── position ──────────────────────────────────────────────────────────

    def _on_position(self, topic: str, value: Any, timestamp: float) -> None:
        """Dispatcher: remember the fix (no I/O)."""
        if isinstance(value, dict):
            with self._pos_lock:
                self._pos = (dict(value), self._clock())

    def _fix(self) -> Optional[dict]:
        with self._pos_lock:
            pos = self._pos
        return None if pos is None else fix_from_position(pos[0], self._clock() - pos[1])


def start_modem_agent(config, event_bus, hal=None, **kwargs) -> ModemAgent:
    """Module entry point (``modules.modem_agent``)."""
    agent = ModemAgent(config, event_bus)
    _cpa.register_agent(agent)
    agent.start()
    return agent
