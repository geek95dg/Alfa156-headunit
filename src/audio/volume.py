"""Volume control — master and per-source volume management.

Handles volume up/down from BT remote and SWC button inputs.
Publishes volume changes to event bus for status bar display.

Also serves as the module entry point (start_audio) called from main.py.
"""

import threading
import time
from typing import Any, Callable, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.audio import audio_state as _as
from src.audio.audio_state import (
    AudioStateSaver, compute_startup_volume, ensure_output_mode_applied,
)
from src.audio.pipewire_ctrl import PipeWireController
from src.audio.source_manager import SourceManager
from src.audio.ducking import DuckingManager
from src.audio.spectrum import SpectrumAnalyzer

log = get_logger("audio.volume")

#: Default percentage per step. The live value is ``audio.volume_step``
#: (one of audio_state.VOLUME_STEPS), read on every press.
VOLUME_STEP = _as.DEFAULT_VOLUME_STEP
VOLUME_MIN = 0
VOLUME_MAX = 100

#: AVRCP absolute volume range of bt.phone_volume (MediaTransport1.Volume).
PHONE_VOLUME_MAX = 127
#: Dragging the phone slider sends a burst of values; at most one master
#: volume change per this interval, the latest value always wins.
PHONE_VOLUME_MIN_INTERVAL_S = 0.1


def phone_volume_to_percent(value: Any) -> Optional[int]:
    """AVRCP 0..127 → master volume 0..100 % (0→0, 64→50, 127→100);
    None for anything that is not an int in range (bool too)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if not 0 <= value <= PHONE_VOLUME_MAX:
        return None
    return int(round(value * VOLUME_MAX / PHONE_VOLUME_MAX))


def _clamp_volume(value: Any, default: Any) -> Any:
    """``value`` clamped to 0..100; ``default`` for non-numbers (bool too)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return default
        value = int(round(value))
    return max(VOLUME_MIN, min(VOLUME_MAX, value))


def _explicit_step(value: Any) -> Optional[int]:
    """A positive int payload of input.volume_up/down (a custom step, e.g.
    10), or None for "one press" — None, a bool (``True`` from a key-press
    event is "pressed", not a step of 1: bool is an int subclass, which is
    how a press used to move the volume by 1 instead of the step), zero,
    negatives, floats, strings."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= VOLUME_MAX:
        return value
    return None


def _step(value: Any, default: int = VOLUME_STEP) -> int:
    """Step size of an input.volume_up/down event: the explicit payload
    step (see :func:`_explicit_step`) or ``default`` (the configured step)."""
    explicit = _explicit_step(value)
    return explicit if explicit is not None else default


class VolumeController:
    """Master volume control with event bus integration.

    Subscribes to:
        - input.volume_up: increase volume by one step
        - input.volume_down: decrease volume by one step

    One step is ``audio.volume_step`` (1/2/3/4/5/10 %, default 5), read from
    ``config`` on every press, so a change on the Audio screen applies at
    once. A positive int payload is an explicit step and wins. The volume is
    not snapped to a grid: it stays an int 0..100 and the ends are clamped,
    so 3 - 5 reaches 0 and 98 + 5 reaches 100.

    Optional acceleration (``audio.volume_accel``, off by default): presses
    of the same direction closer than ``audio.volume_accel_ms`` form a
    streak and the step grows (audio_state.accel_step). Explicit payload
    steps are never accelerated.

    Publishes:
        - audio.volume: current volume percentage (0-100)
    """

    def __init__(self, pipewire: PipeWireController, event_bus: EventBus,
                 initial_volume: int = 70, saver: Any = None,
                 config: Any = None,
                 clock: Callable[[], float] = time.monotonic):
        self._pw = pipewire
        self._event_bus = event_bus
        self._volume = _clamp_volume(initial_volume, 70)
        self._muted = False
        # Debounced persistence of audio.last_volume (audio_state.py); None
        # = not saved. The initial level is not "the user's last volume".
        self._saver = saver
        # Live source of audio.volume_step / volume_accel (None = defaults).
        self._config = config
        self._clock = clock
        # Acceleration state: (direction, time) of the last press + streak.
        self._accel_lock = threading.Lock()
        self._last_press: Optional[tuple[int, float]] = None
        self._streak = 0
        # Serialises read-modify-write of the level: presses arrive from
        # several threads (evdev listener, /ws/input browser copy, Flask
        # /api/audio/volume), and an unlocked "read, add, write" could lose
        # a step or push a stale level to PipeWire after a newer one.
        # Re-entrant: the handlers hold it while calling set_volume().
        self._vol_lock = threading.RLock()

        # Subscribe to input events
        self._event_bus.subscribe("input.volume_up", self._on_volume_up)
        self._event_bus.subscribe("input.volume_down", self._on_volume_down)
        # SWC MUTE button (Arduino MEDIA_VOLUME_MUTE → KEY_MUTE → input.mute).
        # Nothing used to consume input.mute, so the wheel mute button did
        # nothing; make it a toggle.
        self._event_bus.subscribe("input.mute", self._on_mute)
        # Phone media slider (bt.phone_volume from bluetooth.py) drives the
        # master volume when audio.bt_volume_sync is on. One way only.
        self._phone_lock = threading.Lock()
        self._phone_pending: Optional[int] = None
        self._phone_busy = False
        self._phone_sleep: Callable[[float], None] = time.sleep
        self._phone_spawn: Callable[[Callable[[], None]], None] = (
            lambda fn: threading.Thread(target=fn, daemon=True,
                                        name="volume-phone").start())
        self._event_bus.subscribe("bt.phone_volume", self._on_phone_volume)

        # Set initial volume
        self._pw.set_volume(self._volume)
        self._event_bus.publish("audio.volume", self._volume)

        log.info("VolumeController initialized at %d%%", self._volume)

    @property
    def volume_step(self) -> int:
        """The configured step (percent), validated; read live."""
        return _as.volume_step_from_config(self._config)

    def _press_step(self, value: Any, direction: int) -> int:
        """Step of one input.volume_up/down event (see the class doc)."""
        explicit = _explicit_step(value)
        if explicit is not None:
            return explicit
        step = self.volume_step
        accel, window_s = _as.volume_accel_from_config(self._config)
        if not accel:
            return step
        with self._accel_lock:
            now = self._clock()
            last = self._last_press
            if (last is not None and last[0] == direction
                    and 0.0 <= now - last[1] < window_s):
                self._streak += 1
            else:
                self._streak = 0
            self._last_press = (direction, now)
            streak = self._streak
        return _as.accel_step(step, streak)

    def _on_volume_up(self, topic: str, value: Any, timestamp: float) -> None:
        if self._muted:
            self.unmute()
        step = self._press_step(value, 1)
        with self._vol_lock:
            self.set_volume(self._volume + step)

    def _on_volume_down(self, topic: str, value: Any, timestamp: float) -> None:
        if self._muted:
            self.unmute()
        step = self._press_step(value, -1)
        with self._vol_lock:
            self.set_volume(self._volume - step)

    def _on_mute(self, topic: str, value: Any, timestamp: float) -> None:
        # SWC MUTE is a toggle.
        self.unmute() if self._muted else self.mute()

    def _on_phone_volume(self, topic: str, value: Any, timestamp: float) -> None:
        """The phone's media slider moved (``{volume: 0..127, initial}``).

        Applied like a knob turn (set_volume: PipeWire, audio.volume for the
        UI/OSD, last_volume saved), on a worker thread: the event can come
        straight from the D-Bus signal thread. Never raises.

        * ``audio.bt_volume_sync: false`` — ignored.
        * The level at connect / stream reopen (``initial``) is never
          applied: only real slider moves are followed, so a phone left at
          0 or at max neither mutes nor blasts the car.
        * While the phone's A2DP input is still PipeWire hardware volume
          (52-bcm-bt-volume.conf not installed) the slider already scales
          the stream; following it here too would apply it twice.
        * Nothing is ever sent back to the phone.
        """
        try:
            cfg = self._config
            if cfg is not None and not cfg.get("audio.bt_volume_sync", True):
                return
            if not isinstance(value, dict):
                return
            pct = phone_volume_to_percent(value.get("volume"))
            if pct is None:
                return
            if getattr(self._pw, "bt_input_hw_volume", None) is True:
                log.debug("Phone volume ignored: BT input still on AVRCP "
                          "hardware volume (52-bcm-bt-volume.conf missing)")
                return
            if value.get("initial"):
                # The level reported when a stream (re)appears is NOT a
                # slider move: phones reopen the A2DP stream after every
                # pause, and the value may be 0 or the max. Following it
                # would mute or blast the car on connect / resume, so BCM
                # keeps its own level and follows only real slider moves.
                log.info("Phone volume at connect %d%% — not applied, "
                         "volume stays %d%%", pct, self._volume)
                return
            with self._phone_lock:
                self._phone_pending = pct
                if self._phone_busy:
                    return                      # the worker picks it up
                self._phone_busy = True
            self._phone_spawn(self._phone_worker)
        except Exception:
            log.warning("Phone volume event failed", exc_info=True)

    def _phone_worker(self) -> None:
        """Apply the latest pending phone level, at most once per
        PHONE_VOLUME_MIN_INTERVAL_S, until nothing is pending."""
        while True:
            with self._phone_lock:
                pct = self._phone_pending
                self._phone_pending = None
                if pct is None:
                    self._phone_busy = False
                    return
            try:
                if self._muted and pct > 0:
                    self.unmute()               # like a knob turn
                if pct != self._volume:
                    log.info("Volume from phone slider: %d%%", pct)
                self.set_volume(pct)
            except Exception:
                log.warning("Phone volume apply failed", exc_info=True)
            self._phone_sleep(PHONE_VOLUME_MIN_INTERVAL_S)

    def set_volume(self, volume: int) -> None:
        """Set master volume (0-100)."""
        volume = _clamp_volume(volume, None)
        if volume is None:
            return
        # Held across the PipeWire call too, so levels reach PipeWire in the
        # same order as they are stored (no stale level after a newer one).
        with self._vol_lock:
            if volume == self._volume:
                return
            self._volume = volume
            self._pw.set_volume(volume)
            self._event_bus.publish("audio.volume", volume)
            if self._saver is not None:
                try:
                    self._saver.update("last_volume", volume)
                except Exception:
                    log.debug("Saving last volume failed", exc_info=True)
        log.info("Volume: %d%%", volume)

    @property
    def volume(self) -> int:
        return self._volume

    def switch_output_mode(self, mode: Any) -> dict:
        """Switch the output mode (JVC (AUX) / TDA) — the web API's entry.

        Returns ``{"mode", "changed", "volume", "persisted"}`` (``mode`` = the
        mode active afterwards; ``changed`` False for the active mode or a
        failed switch, and for an unknown mode, which changes nothing).

        Never louder after a switch: BEFORE the graph changes, the volume is
        clamped to the new mode's start volume (its profile with the user's
        tweaks), synchronously through set_volume — not through an event,
        and not inside the PipeWire controller, which would leave
        ``self._volume`` stale and make the next knob click jump. A JVC ->
        TDA switch at 80 % therefore lands at 25 %: the same 80 % straight
        into a TDA would be ~12 dB louder in the car. Held under the volume
        lock, so no knob press slips in between the clamp and the switch.
        """
        pw = self._pw
        new = _as.valid_output_mode(mode)
        current = getattr(pw, "output_mode", _as.LEGACY_MODE)
        if new is None:
            return {"mode": current, "changed": False, "volume": self._volume,
                    "persisted": True}
        if new == current:
            return {"mode": new, "changed": False, "volume": self._volume,
                    "persisted": True}
        cfg = self._config if self._config is not None else getattr(pw, "_config", None)
        cap = _as.mode_values(cfg, new)["startup_volume"]
        with self._vol_lock:
            if self._volume > cap:
                log.info("Output mode %s: volume %d%% -> %d%% (the start volume of "
                         "the mode — never louder after a switch)", new, self._volume, cap)
                self.set_volume(cap)
            ok = bool(pw.set_output_mode(new))
        return {"mode": getattr(pw, "output_mode", new) if ok else current,
                "changed": ok, "volume": self._volume,
                "persisted": bool(getattr(pw, "output_mode_persisted", True))}

    def mute(self) -> None:
        """Mute audio output."""
        self._pw.set_mute(True)
        self._muted = True
        self._event_bus.publish("audio.mute_changed", True)
        log.info("Audio muted")

    def unmute(self) -> None:
        """Unmute audio output."""
        self._pw.set_mute(False)
        self._muted = False
        self._event_bus.publish("audio.mute_changed", False)
        log.info("Audio unmuted")


def _restore_duck_leftovers(config: Any, pw: Any, event_bus: EventBus):
    """See start_audio: the crash restore when modules.voice_announce is off."""
    if config.get("modules.voice_announce", False):
        return None
    try:
        from src.audio.pipewire_ctrl import restore_duck_leftovers
        return restore_duck_leftovers(pw, event_bus)
    except Exception:
        log.warning("Ducking leftovers restore not started", exc_info=True)
        return None


def start_audio(config: Any, event_bus: EventBus, hal: Any = None,
                **kwargs) -> None:
    """Entry point called from main.py to start the audio module.

    Initializes PipeWire controller, source manager, ducking, and volume.
    """
    # PipeWire controller.
    #
    # Order below is deliberate. start_output() waits for PipeWire, picks the
    # hardware sink, unmutes it and only then brings the EQ chain up pinned to
    # it. It has to run BEFORE VolumeController, which sets the initial level
    # on whatever is default at that moment — previously the EQ routing thread
    # was still racing and the level often landed on the wrong node.
    #
    # The constructor no longer applies the preset by itself; before v8.5.3 it
    # did, and start_audio() applied it a second time, so two routing threads
    # fought over the default sink.
    #
    # Debounced persistence of the user's audio settings (preset, custom EQ,
    # tones, fader/balance, last volume) into config/local.yaml — see
    # src/audio/audio_state.py. Attached before start_output() so nothing
    # set from now on is lost; flushed on power.shutting_down below.
    saver = AudioStateSaver(config)

    # Output mode (audio.output_mode, JVC (AUX) / TDA): bring the mode-owned
    # flat keys (channels, hw_volume, HPF front, startup volume …) to the
    # configured mode BEFORE the controller and the startup volume read them.
    # First start with the modes on an existing install: the TDA-era values
    # move to audio.output_mode_store.tda (one atomic save).
    try:
        ensure_output_mode_applied(config, saver)
    except Exception:
        log.exception("Output mode migration failed — keeping the flat audio keys")

    pw = PipeWireController(config, event_bus)
    try:
        pw.set_state_saver(saver)
    except Exception:
        log.debug("Controller takes no state saver", exc_info=True)

    # Microphone routing (default source for AA voice + HFP uplink). Inert
    # unless audio.mic_router is true; runs on its own thread so a slow or
    # missing PipeWire session never delays startup. Started before
    # start_output() on purpose: openauto's start() waits (up to 5 s) for the
    # first audio.mic_state, because autoapp picks its input device once per
    # AA session. The router itself waits briefly for the output sink choice.
    mic_router = None
    try:
        from src.audio.mic_router import MicRouter
        mic_router = MicRouter(config, event_bus, controller=pw)
        mic_router.start()
    except Exception:
        log.exception("Mic router failed to start (non-critical)")
        mic_router = None
        if config.get("audio.mic_router", False):
            # Say so on the bus: openauto's start() waits for the first
            # audio.mic_state, and a router that will never report must not
            # hold AA back. 'error' = unknown, VoiceCommandButton then
            # follows audio.mic_phone (see openauto._mic_available).
            event_bus.publish("audio.mic_state",
                              {"state": "error", "source": "", "aec": False})

    pw.start_output()

    # A music path a crashed BCM left ducked (MusicDucker, voice_announce) is
    # restored by the module's own ducker at its start. With the module OFF
    # nothing would — so do it here. Not while the module is on: two restores
    # racing could undo a real duck at start-up.
    _restore_duck_leftovers(config, pw, event_bus)

    # Source manager
    source_mgr = SourceManager(event_bus)

    # Ducking manager
    ducking = DuckingManager(event_bus)

    # Volume controller. The start level: audio.startup_volume, or the last
    # volume capped at audio.startup_volume_max (startup_volume_mode: last);
    # an old config with only audio.master_volume still works.
    initial_vol = compute_startup_volume(config)
    # The step (audio.volume_step) and the optional acceleration are read
    # from the config on every press: the Audio screen changes them live.
    volume = VolumeController(pw, event_bus, initial_volume=initial_vol,
                              saver=saver, config=config)

    # Nothing in the startup path used to unmute, so a card that came up muted
    # (a fresh Realtek usually does) stayed muted forever.
    volume.unmute()

    # Spectrum analyzer
    spectrum_enabled = config.get("audio.spectrum_enabled", True)
    spectrum = None
    if spectrum_enabled:
        # Listens to the monitor of the sink pw plays into (bcm_eq_sink or
        # the hardware sink), so it needs the controller, not a guess.
        spectrum = SpectrumAnalyzer(event_bus, controller=pw, config=config)
        spectrum.start()

    # Hand the output back and kill the filter-chain child on the way out.
    def _on_shutdown(topic: str, value: Any, timestamp: float) -> None:
        # Settings first: a power cut follows shortly, and the save is atomic
        # (a cut mid-write keeps the previous good local.yaml).
        try:
            saver.close()
        except Exception:
            log.exception("Flushing audio settings failed")
        # Router first, so it cannot retarget (= restart) the EQ child that
        # pw.stop() is about to kill. Its stop() never waits for a routing
        # pass in progress, so a wedged PipeWire cannot stall this handler.
        if mic_router is not None:
            mic_router.stop(restore_eq=False)
        # Spectrum before pw.stop(): its capture child is a client of the
        # EQ sink pw is about to remove; stop() terminates, waits and kills.
        if spectrum is not None:
            spectrum.stop()
        pw.stop()

    event_bus.subscribe("power.shutting_down", _on_shutdown)

    log.info("Audio module running (PipeWire %s, output=%s)",
             "active" if pw.available else "simulated",
             pw.hardware_sink or "unknown")

    # Store references for cleanup
    event_bus.publish("audio._internals", {
        "pipewire": pw,
        "source_manager": source_mgr,
        "ducking": ducking,
        "volume": volume,
        "spectrum": spectrum,
        "mic_router": mic_router,
        "state_saver": saver,
    })
