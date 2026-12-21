"""BlueZ Bluetooth configuration — A2DP sink + HFP for phone audio.

Manages Bluetooth pairing, A2DP audio streaming (phone -> PipeWire -> DAC),
and HFP hands-free calling with mic + speaker routing.

Uses bluetoothctl CLI for device management and a D-Bus pairing agent
for handling phone-initiated pairing requests.

On x86, works with built-in or USB Bluetooth adapter.
On OPi, uses onboard or USB BT.
"""

import queue
import re
import subprocess
import threading
import time
from typing import Any, Optional

from src.core.event_bus import EventBus
from src.core.logger import get_logger
from src.multimedia import now_playing
from src.multimedia.contact_lookup import DIAL_SEPARATORS_RE, ContactResolver

log = get_logger("multimedia.bluetooth")

# D-Bus pairing agent — optional, only works when dbus is available
try:
    import dbus
    import dbus.service
    import dbus.mainloop.glib
    HAS_DBUS = True
except ImportError:
    HAS_DBUS = False

    # Provide minimal stubs so the _PairingAgent class body can be defined
    # without NameError even when dbus-python is not installed.
    class _DbusServiceStub:
        Object = object

        @staticmethod
        def method(*args, **kwargs):
            def decorator(f):
                return f
            return decorator

    class _DbusExceptionsStub:
        DBusException = Exception

    class _DbusStub:
        service = _DbusServiceStub
        exceptions = _DbusExceptionsStub

        @staticmethod
        def UInt32(v):
            return v

        @staticmethod
        def String(v):
            return v

        @staticmethod
        def Boolean(v):
            return v

        @staticmethod
        def ObjectPath(v):
            return v

        @staticmethod
        def Interface(*args, **kwargs):
            return None

        @staticmethod
        def SystemBus():
            return None

    dbus = _DbusStub()

AGENT_PATH = "/org/bluez/bcm_agent"
_agent_registered = False  # Guard against double registration


def _device_path_to_addr(device_path: str) -> str:
    """Convert D-Bus device path to BT address.

    Example: /org/bluez/hci0/dev_AA_BB_CC_DD_EE_01 → AA:BB:CC:DD:EE:01
    """
    node = device_path.split("/")[-1]  # dev_AA_BB_CC_DD_EE_01
    if node.startswith("dev_"):
        node = node[4:]  # AA_BB_CC_DD_EE_01
    return node.replace("_", ":")
AGENT_CAPABILITY = "DisplayYesNo"

# Bluetooth service UUIDs
AA_SERVICE_UUID = "4de17a00-52cb-11e6-bdf4-0800200c9a66"  # Android Auto
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"   # A2DP Sink
HFP_HF_UUID = "0000111e-0000-1000-8000-00805f9b34fb"      # HFP Hands-Free

# D-Bus object paths for profiles
AA_PROFILE_PATH = "/org/bluez/bcm_aa_profile"
A2DP_PROFILE_PATH = "/org/bluez/bcm_a2dp_profile"
HFP_PROFILE_PATH = "/org/bluez/bcm_hfp_profile"

# Phone Book Access Profile (PBAP) — Client (PCE) UUID. Phones surface
# the "Share contacts & call history with car" prompt during pairing
# only when the headunit advertises this UUID in its SDP record. The
# Carkit Class-of-Device alone is not enough — Android checks for the
# PCE service before offering the toggle.
PBAP_PCE_UUID = "0000112e-0000-1000-8000-00805f9b34fb"
PBAP_PROFILE_PATH = "/org/bluez/bcm_pbap_pce"
# Message Access Profile — Client (MCE) UUID. Same story for SMS/MMS
# sharing; we advertise it so the phone offers the toggle, but the
# actual message-pull is optional and disabled by default.
MAP_MCE_UUID = "00001134-0000-1000-8000-00805f9b34fb"
MAP_PROFILE_PATH = "/org/bluez/bcm_map_mce"

# Explicit SDP service records for PBAP-PCE / MAP-MCE.
# BlueZ's ProfileManager auto-generates a minimal record from just the
# UUID, but the auto-generated record is missing the
# BluetoothProfileDescriptorList — Android only flips on the
# "share contacts/call history" pairing prompt when it sees a full
# descriptor list with a recognised version, so we pass an explicit XML
# blob. PCE/MCE are client-side so no protocol-channel attribute is
# needed (we don't accept inbound connections), only the UUID list +
# profile version that Android's SDP scan keys on.
_PBAP_PCE_SDP = """<?xml version="1.0" encoding="UTF-8"?>
<record>
  <attribute id="0x0001">
    <sequence>
      <uuid value="0x112e"/>
    </sequence>
  </attribute>
  <attribute id="0x0005">
    <sequence>
      <uuid value="0x1002"/>
    </sequence>
  </attribute>
  <attribute id="0x0009">
    <sequence>
      <sequence>
        <uuid value="0x1130"/>
        <uint16 value="0x0102"/>
      </sequence>
    </sequence>
  </attribute>
  <attribute id="0x0100">
    <text value="Phonebook Access PCE"/>
  </attribute>
</record>"""

_MAP_MCE_SDP = """<?xml version="1.0" encoding="UTF-8"?>
<record>
  <attribute id="0x0001">
    <sequence>
      <uuid value="0x1133"/>
    </sequence>
  </attribute>
  <attribute id="0x0005">
    <sequence>
      <uuid value="0x1002"/>
    </sequence>
  </attribute>
  <attribute id="0x0009">
    <sequence>
      <sequence>
        <uuid value="0x1134"/>
        <uint16 value="0x0104"/>
      </sequence>
    </sequence>
  </attribute>
  <attribute id="0x0100">
    <text value="Message Access MCE"/>
  </attribute>
</record>"""


class _PairingRequest:
    """Holds a pending pairing confirmation request."""

    def __init__(self, device_path: str, passkey: int):
        addr = _device_path_to_addr(device_path)
        self.device_path = device_path
        self.address = addr
        self.passkey = passkey
        self.event = threading.Event()
        self.accepted = False
        self.timestamp = time.time()

    def accept(self):
        self.accepted = True
        self.event.set()

    def reject(self):
        self.accepted = False
        self.event.set()


# Global pending pairing request — only one at a time
_pending_pairing: Optional[_PairingRequest] = None
_pairing_lock = threading.Lock()


def get_pending_pairing() -> Optional[dict]:
    """Get the current pending pairing request, if any."""
    with _pairing_lock:
        if _pending_pairing and not _pending_pairing.event.is_set():
            return {
                "address": _pending_pairing.address,
                "passkey": f"{_pending_pairing.passkey:06d}",
                "timestamp": _pending_pairing.timestamp,
            }
    return None


def confirm_pairing(accept: bool) -> bool:
    """Confirm or reject the pending pairing request."""
    with _pairing_lock:
        req = _pending_pairing
    if req and not req.event.is_set():
        if accept:
            req.accept()
            log.info("Pairing ACCEPTED by user for %s", req.address)
        else:
            req.reject()
            log.info("Pairing REJECTED by user for %s", req.address)
        return True
    return False


class _PairingAgent(dbus.service.Object):
    """BlueZ D-Bus pairing agent with interactive confirmation.

    Implements org.bluez.Agent1 interface. When a phone requests pairing,
    the passkey is exposed via get_pending_pairing() so the web UI can
    show a confirmation popup. The agent blocks until the user responds
    or a 30-second timeout expires.
    """

    AGENT_INTERFACE = "org.bluez.Agent1"
    CONFIRMATION_TIMEOUT = 30  # seconds to wait for user response

    def __init__(self, bus, path):
        super().__init__(bus, path)
        log.info("BT pairing agent registered at %s", path)

    @dbus.service.method(AGENT_INTERFACE, in_signature="", out_signature="")
    def Release(self):
        log.debug("Agent released")

    @dbus.service.method(AGENT_INTERFACE, in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        log.info("Agent: authorizing service %s for %s", uuid, device)
        addr = _device_path_to_addr(device)
        _run_btctl(["trust", addr])
        return

    @dbus.service.method(AGENT_INTERFACE, in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        log.info("Agent: PIN requested for %s → 0000", device)
        return "0000"

    @dbus.service.method(AGENT_INTERFACE, in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        log.info("Agent: passkey requested for %s → 0", device)
        return dbus.UInt32(0)

    @dbus.service.method(AGENT_INTERFACE, in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        log.info("Agent: display passkey %06d for %s", passkey, device)

    @dbus.service.method(AGENT_INTERFACE, in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pincode):
        log.info("Agent: display PIN %s for %s", pincode, device)

    @dbus.service.method(AGENT_INTERFACE, in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        global _pending_pairing
        addr = _device_path_to_addr(device)
        log.info("Agent: pairing confirmation requested — passkey %06d for %s",
                 passkey, addr)

        # Create pending request and wait for user response via web UI
        req = _PairingRequest(device, passkey)
        with _pairing_lock:
            _pending_pairing = req

        # Block until user responds or timeout
        responded = req.event.wait(timeout=self.CONFIRMATION_TIMEOUT)

        with _pairing_lock:
            _pending_pairing = None

        if not responded:
            log.warning("Agent: pairing timed out for %s (no user response in %ds)",
                        addr, self.CONFIRMATION_TIMEOUT)
            raise dbus.exceptions.DBusException(
                "org.bluez.Error.Rejected",
                "Pairing confirmation timed out")

        if not req.accepted:
            log.info("Agent: pairing rejected by user for %s", addr)
            raise dbus.exceptions.DBusException(
                "org.bluez.Error.Rejected",
                "Pairing rejected by user")

        # Accepted — trust the device
        _run_btctl(["trust", addr])
        log.info("Agent: pairing confirmed for %s", addr)
        return

    @dbus.service.method(AGENT_INTERFACE, in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        log.info("Agent: auto-authorizing %s", device)
        addr = _device_path_to_addr(device)
        _run_btctl(["trust", addr])
        return

    @dbus.service.method(AGENT_INTERFACE, in_signature="", out_signature="")
    def Cancel(self):
        global _pending_pairing
        log.debug("Agent: pairing cancelled")
        with _pairing_lock:
            if _pending_pairing:
                _pending_pairing.reject()
                _pending_pairing = None


def _register_bt_profile(bus, path: str, uuid: str, name: str,
                         role: str = "server",
                         service_record: Optional[str] = None) -> bool:
    """Register a Bluetooth profile with BlueZ ProfileManager1.

    Passing ``service_record`` overrides BlueZ's auto-generated SDP entry.
    PBAP-PCE / MAP-MCE need this — the auto-generated record is missing
    the BluetoothProfileDescriptorList that Android's SDP scan keys on
    to flip the "share contacts/call history" pairing prompt.
    """
    try:
        profile_mgr = dbus.Interface(
            bus.get_object("org.bluez", "/org/bluez"),
            "org.bluez.ProfileManager1",
        )

        opts = {
            "Name": dbus.String(name),
            "Role": dbus.String(role),
            "RequireAuthentication": dbus.Boolean(False),
            "RequireAuthorization": dbus.Boolean(False),
            "AutoConnect": dbus.Boolean(True),
        }
        if service_record:
            opts["ServiceRecord"] = dbus.String(service_record)

        profile_mgr.RegisterProfile(
            dbus.ObjectPath(path),
            uuid,
            opts,
        )
        log.info("BT profile registered: %s (UUID=%s)", name, uuid)
        return True
    except dbus.exceptions.DBusException as e:
        if "AlreadyExists" in str(e):
            log.debug("BT profile already registered: %s", name)
            return True
        log.warning("Failed to register BT profile %s: %s", name, e)
        return False
    except Exception:
        log.exception("Failed to register BT profile %s", name)
        return False


def _register_all_profiles(bus) -> None:
    """Register Bluetooth profiles with BlueZ.

    A2DP Sink and HFP profiles are NOT registered here — they are
    managed by PipeWire/WirePlumber via libspa-0.2-bluetooth. Registering
    them here would block PipeWire (BlueZ: NotPermitted) and break audio.

    The Android Auto BT service is NOT registered here — it is handled
    by autoapp's built-in btservice (Qt Bluetooth RFCOMM server) which
    properly implements the AA wireless protocol handshake. Registering
    the AA UUID here would conflict with autoapp's btservice and cause
    "Server start failed" errors.

    PBAP-PCE and MAP-MCE ARE registered here — these are client-side
    "we want to consume your phonebook/messages" advertisements that
    flip on the Android-side "Share contacts & call history with car"
    pairing prompt. They don't conflict with autoapp because autoapp
    doesn't touch PBAP/MAP. The actual data pull happens through obexd
    in src/multimedia/phonebook.py.
    """
    _register_bt_profile(bus, PBAP_PROFILE_PATH, PBAP_PCE_UUID,
                         "BCM Phonebook Client", role="client",
                         service_record=_PBAP_PCE_SDP)
    _register_bt_profile(bus, MAP_PROFILE_PATH, MAP_MCE_UUID,
                         "BCM Message Client", role="client",
                         service_record=_MAP_MCE_SDP)
    log.info("BT profile registration: PBAP-PCE + MAP-MCE; "
             "A2DP/HFP=PipeWire, AA=autoapp")


def _find_adapter_dbus_path() -> str:
    """Find the D-Bus path of the preferred BT adapter (hci0/hci1/...)."""
    adapter_addr = _get_adapter_addr()
    if not adapter_addr:
        return "/org/bluez/hci0"  # fallback
    try:
        result = subprocess.run(
            ["hciconfig"],
            capture_output=True, text=True, timeout=5.0,
        )
        if result.returncode == 0:
            current_hci = None
            for line in result.stdout.splitlines():
                if line and not line[0].isspace() and line.startswith("hci"):
                    current_hci = line.split(":")[0].strip()
                if adapter_addr in line and current_hci:
                    log.info("Preferred adapter %s mapped to %s",
                             adapter_addr, current_hci)
                    return f"/org/bluez/{current_hci}"
    except Exception:
        pass
    return "/org/bluez/hci0"


def _force_carkit_cod(adapter_path: str) -> None:
    """Re-stamp Class-of-Device 0x620420 (AV + Carkit + Audio/Tel/Net).

    bluetoothd auto-synthesises CoD from registered Media/Profile
    plugins, which means PipeWire registering A2DP/HFP endpoints
    overwrites the carkit class with ``0x006c0104`` ("Computer with
    Audio/Rendering") — even when ``main.conf`` has ``Class=0x620420``.
    Phones use the CoD bits to gate the Android Auto carkit detection
    path; with "Computer" set, AA never offers wireless even though
    the dongle is pairable. Re-apply via hciconfig after every
    profile/plugin registration storm.
    """
    hci = adapter_path.rsplit("/", 1)[-1] if adapter_path else ""
    if not hci.startswith("hci"):
        return
    try:
        subprocess.run(
            ["hciconfig", hci, "class", "0x620420"],
            capture_output=True, timeout=5,
        )
        log.info("BT CoD pinned to carkit (0x620420) on %s", hci)
    except Exception:
        log.debug("hciconfig class set failed on %s (non-critical)", hci)


def _configure_adapter(bus) -> None:
    """Configure BT adapter name + persistent pairable/discoverable.

    Class-of-Device is also re-pinned to 0x620420 here because
    bluetoothd resynthesises it whenever a media/profile plugin
    registers (PipeWire's A2DP/HFP endpoints land ~10s after our
    setup script's hciconfig set, clobbering it).
    """
    adapter_path = _find_adapter_dbus_path()
    try:
        adapter = dbus.Interface(
            bus.get_object("org.bluez", adapter_path),
            "org.freedesktop.DBus.Properties",
        )
        # Friendly name so phones see "Alfa156 Headunit"
        adapter.Set("org.bluez.Adapter1", "Alias",
                     dbus.String("Alfa156 Headunit"))
        # Persistent pairable + discoverable so the head unit always
        # accepts the phone's first connect attempt after a cold boot.
        # Combined with main.conf AlwaysPairable=true this survives the
        # post-boot DiscoverableTimeout that otherwise drops the radio
        # into "no, you can't see me" mode after 3 minutes.
        try:
            adapter.Set("org.bluez.Adapter1", "Pairable", dbus.Boolean(True))
            adapter.Set("org.bluez.Adapter1", "Discoverable",
                        dbus.Boolean(True))
        except Exception:
            pass
        log.info("BT adapter alias set + pairable/discoverable on %s",
                 adapter_path)
    except Exception:
        log.debug("Could not configure adapter on %s (non-critical)",
                  adapter_path)
    _force_carkit_cod(adapter_path)


def _is_autoapp_available() -> bool:
    """Check if OpenAuto (autoapp) binary is installed."""
    import os
    for path in ["/usr/local/bin/autoapp", "/opt/openauto/bin/autoapp",
                 "/usr/bin/autoapp"]:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return True
    return False


def _start_pairing_agent() -> bool:
    """Register the D-Bus pairing agent and BT profiles with BlueZ.

    Always claims default-agent — the BCM popup is the user-visible PIN
    confirmation, so pairing requests must land here. autoapp's btservice
    handles AA-specific RFCOMM via its own profile registration, which is
    independent of the agent that confirms pairing PINs.

    Safe to call multiple times — only registers once.
    """
    global _agent_registered

    if _agent_registered:
        log.debug("D-Bus pairing agent already registered — skipping")
        return True

    if not HAS_DBUS:
        log.warning("dbus-python not available — pairing agent disabled")
        return False

    try:
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        bus = dbus.SystemBus()

        _PairingAgent(bus, AGENT_PATH)

        manager = dbus.Interface(
            bus.get_object("org.bluez", "/org/bluez"),
            "org.bluez.AgentManager1",
        )
        # Unregister any stale agent at our path before registering anew —
        # avoids "AlreadyExists" after a service restart.
        try:
            manager.UnregisterAgent(AGENT_PATH)
        except dbus.exceptions.DBusException:
            pass
        manager.RegisterAgent(AGENT_PATH, AGENT_CAPABILITY)
        try:
            manager.RequestDefaultAgent(AGENT_PATH)
            log.info("BT pairing agent active as default")
        except dbus.exceptions.DBusException as e:
            # Another agent (e.g. autoapp's) already holds default — log
            # but continue. Pairing requests routed to autoapp will not
            # surface in our UI; user can stop autoapp and retry.
            log.warning("Could not claim default BT agent (%s) — popup may not "
                        "appear until other agents release it", e)

        # Configure adapter name for discovery
        _configure_adapter(bus)

        # Register profiles (AA only if OpenAuto installed)
        _register_all_profiles(bus)

        # PBAP/MAP registration above triggers a bluetoothd CoD
        # resynthesis that clobbers the carkit class we just stamped;
        # pin it again now, and schedule one more pin 20s out to cover
        # the late PipeWire endpoint registrations.
        adapter_path = _find_adapter_dbus_path()
        _force_carkit_cod(adapter_path)
        def _late_cod_pin() -> None:
            time.sleep(20)
            _force_carkit_cod(adapter_path)
        threading.Thread(target=_late_cod_pin, daemon=True,
                         name="bt-cod-pin").start()

        # Run GLib main loop in background thread for D-Bus signal handling
        from gi.repository import GLib
        loop = GLib.MainLoop()
        t = threading.Thread(target=loop.run, daemon=True)
        t.start()

        _agent_registered = True
        return True
    except Exception:
        log.exception("Failed to start D-Bus pairing agent")
        return False


def _find_preferred_adapter() -> str:
    """Find the BT adapter address for headunit use.

    With the MT7921 combo card there is only one hci device. An explicit
    ``bluetooth.preferred_adapter`` MAC in config still wins, in case a
    USB dongle is added later and the user wants to pin a specific one.
    """
    try:
        result = subprocess.run(
            ["bluetoothctl", "list"],
            capture_output=True, text=True, timeout=5.0,
        )
        if result.returncode != 0:
            return ""
        controllers: list[str] = []
        for line in result.stdout.strip().splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0] == "Controller":
                controllers.append(parts[1])
        if not controllers:
            return ""
        return controllers[0]
    except Exception:
        pass
    return ""


_PREFERRED_ADAPTER = ""
_ADAPTER_OVERRIDE = ""


def set_adapter_override(addr: str) -> None:
    """Pin a specific BT controller MAC. Empty string clears the override."""
    global _ADAPTER_OVERRIDE, _PREFERRED_ADAPTER
    _ADAPTER_OVERRIDE = (addr or "").strip().upper()
    _PREFERRED_ADAPTER = ""  # force re-resolve on next call


def _get_adapter_addr() -> str:
    """Get cached preferred adapter address."""
    global _PREFERRED_ADAPTER
    if _ADAPTER_OVERRIDE:
        return _ADAPTER_OVERRIDE
    if not _PREFERRED_ADAPTER:
        _PREFERRED_ADAPTER = _find_preferred_adapter()
    return _PREFERRED_ADAPTER


_btctl_lock = threading.Lock()


def _run_btctl(args: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    """Run a bluetoothctl command in argv (non-interactive) form.

    Serialised process-wide via ``_btctl_lock`` because bluetoothd
    serialises D-Bus calls anyway and overlapping subprocesses just
    fight each other.

    History / why plain argv rather than stdin: feeding
    ``select <addr>\\n<cmd>\\nexit\\n`` into bluetoothctl's stdin races
    the daemon — bluetoothctl reads the piped lines and hits ``exit``/EOF
    *before* its async D-Bus connection to bluetoothd lands, so the
    command never runs yet rc=0 with stdout ``Waiting to connect to
    bluetoothd...`` looks fine. Every connect/info/trust then silently
    no-ops, the phone never links, and wireless AA never bootstraps.
    Passing the command as argv (``bluetoothctl <cmd>``) instead waits
    for the daemon connection and runs the command for real, returning
    promptly (~10ms for reads). We do NOT use ``--timeout``: that flag
    keeps bluetoothctl alive for the *whole* duration even after a read
    completes, which would make every verify-loop poll block for the
    full timeout. ``connect`` may resolve more slowly, but the caller's
    verify loop (``_connect_locked``) polls ``info`` for the real
    Connected state, so a fast-returning connect is fine.

    Adapter targeting: ``connect``/``info``/``pair``/``trust``/
    ``power``/``discoverable`` all act on the **default** controller and
    bluetoothctl has no per-command adapter argv flag. There is a single
    [default] controller on the MT7921 hardware, so the default is
    correct. A pinned ``bluetooth.preferred_adapter`` (future second BT
    dongle) still routes the D-Bus *adapter setup* path
    (``_find_adapter_dbus_path``); but per-command routing for a true
    multi-controller box would need D-Bus device objects
    (``/org/bluez/hciX/dev_...``) — cross-process ``select`` does not
    persist, so we deliberately do not emit a useless one here.
    """
    adapter = _get_adapter_addr()
    cmd_str = "bluetoothctl " + " ".join(args)
    if adapter:
        cmd_str = f"bluetoothctl (adapter={adapter}) " + " ".join(args)
    log.debug("btctl >>> %s", cmd_str)
    with _btctl_lock:
        try:
            result = subprocess.run(
                ["bluetoothctl"] + args,
                capture_output=True, text=True, timeout=timeout,
            )
            if result.stdout.strip():
                log.debug("btctl <<< rc=%d stdout=%s", result.returncode,
                          result.stdout.strip()[:200])
            if result.stderr.strip():
                log.debug("btctl <<< stderr=%s", result.stderr.strip()[:200])
            return result.returncode, result.stdout, result.stderr
        except FileNotFoundError:
            log.error("btctl: bluetoothctl not found on system")
            return -1, "", "bluetoothctl not found"
        except subprocess.TimeoutExpired:
            log.warning("btctl: command timed out after %.1fs: %s",
                        timeout, cmd_str)
            return -2, "", "bluetoothctl timed out"


# ─── oFono call tracking ──────────────────────────────────────────────────
#
# oFono (HFP backend, see config/wireplumber/.../51-bcm-hfp-ofono.conf) tells
# us about calls with D-Bus signals; nothing listened before, so bt.call_state
# only ever changed when the dashboard itself dialled/answered/hung up, and an
# incoming call never showed the A8 overlay. The mapping below is pure (no
# D-Bus), so it is unit-tested; _start_ofono_monitor() only feeds it.

OFONO_SERVICE = "org.ofono"
OFONO_VCM_IFACE = "org.ofono.VoiceCallManager"

#: oFono VoiceCall.State -> bt.call_state (what screens/phone.js shows).
#: "disconnected" maps to nothing: the call is on its way out (CallRemoved).
_OFONO_STATE_MAP = {
    "incoming": "incoming", "waiting": "incoming",
    "dialing": "ringing", "alerting": "ringing",
    "active": "active", "held": "active",
}
#: When several calls exist, the one needing the driver's attention wins:
#: a ringing/waiting call over an outgoing one over the running one.
_CALL_STATE_PRIORITY = {"incoming": 3, "ringing": 2, "active": 1}

_CALL_NUMBER_MAX = 32
_CALL_NAME_MAX = 64
#: VoiceCall.LineIdentification of a call whose number the caller withheld.
_OFONO_WITHHELD = "withheld"


def map_ofono_call_state(state: Any) -> Optional[str]:
    """oFono call State -> ``incoming`` | ``ringing`` | ``active`` | None."""
    if not isinstance(state, str):
        return None
    return _OFONO_STATE_MAP.get(state.strip().lower())


def sanitize_call_text(value: Any, limit: int) -> str:
    """Caller number/name from the phone network: untrusted text.

    Control and bidi-override characters are removed (a spoofed caller name
    must not reorder or break the UI), whitespace collapsed, length capped.
    The UI escapes it as well.
    """
    from src.core.notifications import clean_text
    if value is None or isinstance(value, (bytes, bytearray)):
        return ""
    return clean_text(value, limit)


#: What a dial string may contain after separators are dropped: digits and
#: the keypad's + * # (oFono validates the number itself as well).
_DIAL_NUMBER_RE = re.compile(r"^[0-9+*#]{1,%d}$" % _CALL_NUMBER_MAX)
#: Visual separators phonebooks use ("+48 600-123-456", "(22) 123 45 67");
#: shared with contact_lookup so the dialer and caller ID agree.
_DIAL_SEPARATORS_RE = DIAL_SEPARATORS_RE


def normalize_dial_number(value: Any) -> str:
    """A dial string from the browser -> ``+48600123456`` or ``''`` if invalid.

    Spaces, dashes, dots, slashes and parentheses are dropped (contacts from
    PBAP carry them); what is left must be 1-32 of ``0-9 + * #``. Anything
    else — control characters, letters, an overlong payload — is refused.
    """
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ""
    text = str(value)
    if len(text) > 4 * _CALL_NUMBER_MAX:
        return ""
    number = _DIAL_SEPARATORS_RE.sub("", text)
    return number if _DIAL_NUMBER_RE.match(number) else ""


# ── Emergency numbers (POST /api/phone/dial from the network) ────────────
# web_viewer refuses these for every client that is not the kiosk on this
# machine: with dashboard.remote_access "full" (the code default) any device
# on the LAN / AP / PAN could otherwise make the driver's phone call 112.
# The kiosk's own dialer (A8) may still dial them — witnessing another
# accident is a legitimate reason.

#: EU 112, US 911; Poland: 997 police, 998 fire brigade, 999 ambulance,
#: 984 water rescue, 985 mountain/sea rescue, 986 municipal guard,
#: 987 crisis management. oFono's VoiceCallManager.EmergencyNumbers
#: (SIM/network list, when known) is added on top.
BUILTIN_EMERGENCY_NUMBERS = frozenset(
    {"112", "911", "997", "998", "999", "984", "985", "986", "987"})
#: Supplementary-service (MMI, 3GPP TS 22.030) prefixes a dial string may
#: carry in front of the number: ``*31#`` / ``#31#`` (show / hide the caller
#: ID) and the forms with info fields — ``*31*#``, ``*31*1#``, ``#31*#``.
#: Same shape as Android's GsmMmiCode pattern
#: ``((\*|#|\*#|\*\*|##)(\d{2,3})(\*[^*#]*){0,4}#)(.*)``: the phone dials
#: whatever follows (``*31*#112`` calls 112), so the check must see it too.
_SS_PREFIX_RE = re.compile(r"^(?:(?:\*\*|\*#|##|\*|#)[0-9]{2,3}(?:\*[^*#]*){0,4}#)+")
#: What an emergency number from oFono may look like (they are short codes).
_EMERGENCY_ENTRY_RE = re.compile(r"^[0-9]{2,8}$")
_EMERGENCY_MAX_ENTRIES = 32


def clean_emergency_numbers(value: Any) -> frozenset:
    """oFono ``EmergencyNumbers`` (array of strings) → frozenset of digit
    strings; anything malformed is skipped, the list is capped."""
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set, frozenset)):
        return frozenset()
    out = set()
    for item in value:
        text = str(item).strip() if isinstance(item, str) else ""
        if _EMERGENCY_ENTRY_RE.match(text):
            out.add(text)
        if len(out) >= _EMERGENCY_MAX_ENTRIES:
            break
    return frozenset(out)


def emergency_candidates(number: Any) -> set[str]:
    """The forms of a dial string an emergency number could hide behind.

    ``"*31#+48 112#"`` → {"+48112", "48112", "8112", "112", …}: separators
    dropped (normalize_dial_number), supplementary-service prefixes
    (_SS_PREFIX_RE, also ``*31*#``) and trailing ``#``/``*`` removed, and
    for an international form (``+`` or ``00``) the number without a 1-3
    digit country code — 112 works as +48 112 too. The part after the last
    ``#`` is checked as well: a phone treats it as the number to dial for
    any MMI code, not only the ones the prefix pattern knows.
    Empty for anything that is not a dial string.
    """
    n = normalize_dial_number(number)
    if not n:
        return set()
    bases = {_SS_PREFIX_RE.sub("", n).rstrip("#*")}
    if "#" in n.rstrip("#*"):
        bases.add(n.rstrip("#*").rsplit("#", 1)[1])
    out = set()
    for base in bases:
        if not base:
            continue
        out.add(base)
        rest = base[1:] if base.startswith("+") else base[2:] if base.startswith("00") else None
        if rest:
            out.add(rest)
            for cc in (1, 2, 3):
                if len(rest) > cc:
                    out.add(rest[cc:])
    return out


def is_emergency_number(number: Any, extra: Any = ()) -> bool:
    """True if ``number`` dials an emergency service (built-in list ∪ extra)."""
    known = BUILTIN_EMERGENCY_NUMBERS | clean_emergency_numbers(list(extra or ()))
    return any(c in known for c in emergency_candidates(number))


# ── bt.dial_result ───────────────────────────────────────────────────────
#: ``bt.dial_result`` errors: no oFono modem with a VoiceCallManager (phone
#: not connected over HFP), any other D-Bus/oFono failure, a dial already
#: in flight, the phone has no network, the number was refused — and
#: "unknown": oFono did not answer Dial() in time, the call may well be going
#: out (``ok`` is None then; oFono's real call state decides, no toast).
DIAL_ERRORS = ("no_modem", "dbus", "busy", "netdown", "invalid", "unknown")
#: What the driver sees (toast, key "dial_result") per error ("unknown" has
#: none: telling the driver to retry while the first call rings is wrong).
_DIAL_ERROR_TEXT = {
    "no_modem": ("Nie można zadzwonić", "Telefon nie jest połączony do rozmów (HFP)."),
    "dbus": ("Nie można zadzwonić", "Błąd połączenia z oFono — spróbuj ponownie."),
    "busy": ("Wybieranie już trwa", "Poczekaj na poprzednie połączenie."),
    "netdown": ("Nie można zadzwonić", "Telefon nie ma zasięgu sieci komórkowej."),
    "invalid": ("Nie można zadzwonić", "Nieprawidłowy numer."),
}
#: "Zadzwoń 112" (src/safety/call112.py, plan H, path A) dials over HFP only
#: through :meth:`BluetoothManager.dial_call112`: exactly this number, or — in
#: its test mode — an E.164 test number from local.yaml. ``bt.dial_result``
#: of such a dial carries ``origin: "call112"``.
CALL112_NUMBER = "112"
CALL112_ORIGIN = "call112"
_E164_RE = re.compile(r"^\+[1-9][0-9]{7,14}$")


def _log_number(number: str, origin: str = "") -> str:
    """A dialled number as it may go into the log (written to disk).

    Every real number is masked like call112.mask_number (``+48...599``):
    the 112 button's test number is a private person's number kept only in
    local.yaml, and an ordinary dial from the phone screen is usually one of
    the driver's contacts. Short codes (112, 997, ``*100#``) stay readable —
    they identify nobody and matter when a dial is debugged."""
    if number == CALL112_NUMBER or (origin != CALL112_ORIGIN and len(number) < 7):
        return number
    return mask_call_number(number)
#: A Bluetooth address as authenticated_peers() returns it.
_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
#: bt.phone_status registration states meaning "no cellular network".
_NO_NETWORK_STATES = ("searching", "denied", "unregistered")
#: D-Bus errors meaning "no answer in time" — not "refused".
_DBUS_TIMEOUT_ERRORS = (".NoReply", ".Timeout", ".TimedOut")
#: Dial() reply timeout. Android's HFP gateway answers ATD only once the call
#: reaches DIALING (HeadsetStateMachine waits up to 10 s for that), and an
#: emergency call set-up can be slow; it runs on the bt-call worker, so a
#: long wait blocks nothing else.
_DIAL_TIMEOUT_S = 15.0
#: HangupAll() refused with InProgress (oFono still busy with a Dial or
#: Answer whose reply it has not had yet): tries and the pause between them.
#: The hang-up must not be lost — the driver pressed it, maybe for an
#: accidental 112.
_HANGUP_TRIES = 4
_HANGUP_RETRY_S = 1.0
#: Call commands waiting for the bt-call worker; more are dropped (each one
#: can take seconds, a stuck oFono must not grow an unbounded backlog).
_CALL_QUEUE_MAX = 8
#: The bt-call worker exits after this long without work (started again by
#: the next command), so idle managers keep no thread.
_CALL_WORKER_IDLE_S = 30.0


def dial_error_of(dbus_name: Any, registration: Any = None, dial_sent: bool = True) -> str:
    """oFono's D-Bus error name from Dial() → a DIAL_ERRORS entry.

    oFono's manager_dial returns InProgress (a call operation is pending),
    InvalidFormat, NotAvailable (modem not online: -ENETDOWN) or Failed; a
    plain ``Failed`` while the phone reports no network (bt.phone_status) is
    "netdown" too. A reply timeout after Dial() was SENT (``dial_sent``) is
    "unknown" — oFono may be placing the call; before it (GetModems) no call
    can exist, so it is an ordinary "dbus" failure.
    """
    name = dbus_name if isinstance(dbus_name, str) else ""
    if name.endswith(".InProgress"):
        return "busy"
    if name.endswith((".InvalidFormat", ".InvalidArguments")):
        return "invalid"
    if name.endswith((".NotAvailable", ".NotRegistered", ".NoNetwork", ".NotAttached")):
        return "netdown"
    if name.endswith(".Failed") and registration in _NO_NETWORK_STATES:
        return "netdown"
    if name.endswith(_DBUS_TIMEOUT_ERRORS):
        return "unknown" if dial_sent else "dbus"
    return "dbus"


def aggregate_calls(calls: dict[str, dict]) -> tuple[str, dict]:
    """``(bt.call_state, bt.call_info)`` for the current set of oFono calls.

    ``calls`` maps call object path -> oFono properties. No mappable call
    -> ``("idle", {})``.
    """
    best: Optional[tuple[str, dict]] = None
    for path in sorted(calls):
        props = calls[path] or {}
        mapped = map_ofono_call_state(props.get("State"))
        if mapped is None:
            continue
        if best is None or _CALL_STATE_PRIORITY[mapped] > _CALL_STATE_PRIORITY[best[0]]:
            best = (mapped, props)
    if best is None:
        return "idle", {}
    state, props = best
    number = sanitize_call_text(props.get("LineIdentification"), _CALL_NUMBER_MAX)
    info = {"number": number,
            "name": sanitize_call_text(props.get("Name"), _CALL_NAME_MAX)}
    if number.lower() == _OFONO_WITHHELD:
        # CLIR: oFono's literal text, not a number. The UI translates the
        # flag ("Numer zastrzeżony"); nothing must try to dial or resolve it.
        info["number"] = ""
        info["withheld"] = True
    return state, info


def mask_call_number(number: Any) -> str:
    """A caller/callee number as it may go into the log: ``+48...456``.

    The log is written to disk on the head unit; a full number of the
    driver's contacts is personal data (like _log_number for the 112 test
    number).
    """
    if not isinstance(number, str) or not number:
        return "?"
    return f"{number[:3]}...{number[-3:]}" if len(number) > 6 else "..."


class OfonoCallTracker:
    """oFono call/modem signals -> ``bt.call_*`` events. No D-Bus in here.

    Publishes on transitions only:

    * ``bt.call_state`` incoming|ringing|active|idle and ``bt.call_info``
      ``{number, name}`` (plus ``withheld: True`` for a CLIR call);
    * entering ``incoming``: ``bt.call_incoming``;
    * back to idle (last call gone): ``bt.call_ended`` and an empty
      ``bt.call_info``.

    ``bt.hfp_active`` / ``audio.phone_call`` (ducking) are NOT published
    here: BluetoothManager derives them from ``bt.call_state`` (see
    ``_on_call_state``), so a call started on the phone itself, an answered
    one and a reconciled one all keep ``BluetoothManager.hfp_active`` and
    the topics in step.

    ``live`` is True only while the D-Bus monitor actually feeds the tracker
    (receivers and name watch registered, GLib loop running). A tracker that
    is not fed must not "correct" the UI to idle — see reconcile().

    ``name_resolver`` (optional, ``number -> name``; ContactResolver.lookup)
    fills ``name`` from the phonebook when oFono has none — Android's HFP
    gateway sends no CNAP, so oFono's ``Name`` is nearly always empty. A
    non-empty oFono ``Name`` (real CNAP) wins. :meth:`refresh` re-resolves
    when the phonebook arrives during a call.

    Thread-safe: the GLib loop thread feeds it, the BluetoothManager's
    command handlers read it.
    """

    def __init__(self, event_bus: Any, name_resolver: Optional[Any] = None) -> None:
        self._bus = event_bus
        self._resolver = name_resolver
        self._lock = threading.Lock()
        # Serialises _update (snapshot -> resolve -> store) without holding
        # _lock while the resolver runs: modem/call bookkeeping never waits
        # on a phonebook lookup.
        self._update_lock = threading.Lock()
        self._calls: dict[str, dict] = {}
        self._modems: dict[str, list[str]] = {}
        # VoiceCallManager.EmergencyNumbers per modem (see emergency_numbers).
        self._emergency: dict[str, frozenset] = {}
        self._state = "idle"
        self._info: dict = {}
        self.live = False

    # ── state ─────────────────────────────────────────────────────────────

    @property
    def state(self) -> str:
        return self._state

    @property
    def info(self) -> dict:
        return dict(self._info)

    def has_voice_modem(self) -> bool:
        with self._lock:
            return any(OFONO_VCM_IFACE in ifaces for ifaces in self._modems.values())

    def voice_modems(self) -> list[str]:
        with self._lock:
            return [p for p, ifaces in self._modems.items() if OFONO_VCM_IFACE in ifaces]

    # ── emergency numbers ────────────────────────────────────────────────

    def set_emergency_numbers(self, path: Any, value: Any) -> None:
        """VoiceCallManager ``EmergencyNumbers`` of one modem (validated)."""
        numbers = clean_emergency_numbers(value)
        with self._lock:
            if numbers:
                self._emergency[str(path)] = numbers
            else:
                self._emergency.pop(str(path), None)

    def vcm_property_changed(self, path: Any, name: Any, value: Any) -> None:
        if str(name) == "EmergencyNumbers":
            self.set_emergency_numbers(path, value)

    def emergency_numbers(self) -> frozenset:
        """Union of every modem's EmergencyNumbers known so far (may be empty)."""
        with self._lock:
            return frozenset().union(*self._emergency.values())

    # ── modems ────────────────────────────────────────────────────────────

    def modem_added(self, path: Any, props: Any) -> None:
        ifaces = []
        if isinstance(props, dict):
            ifaces = [str(i) for i in (props.get("Interfaces") or [])]
        with self._lock:
            self._modems[str(path)] = ifaces

    def modem_property_changed(self, path: Any, name: Any, value: Any) -> None:
        if str(name) != "Interfaces":
            return
        with self._lock:
            self._modems[str(path)] = [str(i) for i in (value or [])]
            gone = OFONO_VCM_IFACE not in self._modems[str(path)]
            if gone:
                self._drop_calls_of(str(path))
        if gone:
            self._update()

    def modem_removed(self, path: Any) -> None:
        with self._lock:
            self._modems.pop(str(path), None)
            self._emergency.pop(str(path), None)
            self._drop_calls_of(str(path))
        self._update()

    def _drop_calls_of(self, modem_path: str) -> None:
        """Caller holds the lock. Calls live under the modem's object path."""
        prefix = modem_path.rstrip("/") + "/"
        for call in [c for c in self._calls if c.startswith(prefix)]:
            del self._calls[call]

    # ── calls ─────────────────────────────────────────────────────────────

    def seed(self, modems: Any, calls_by_modem: Any = None) -> None:
        """Replace everything with a fresh GetModems/GetCalls snapshot."""
        with self._lock:
            self._modems.clear()
            self._calls.clear()
            self._emergency.clear()
            for path, props in modems or []:
                ifaces = props.get("Interfaces") if isinstance(props, dict) else None
                self._modems[str(path)] = [str(i) for i in (ifaces or [])]
            for calls in (calls_by_modem or {}).values():
                for call_path, call_props in calls or []:
                    self._calls[str(call_path)] = dict(call_props or {})
        self._update()

    def reset(self) -> None:
        """oFono went away: no modems, no calls."""
        self.seed([], {})

    def call_added(self, path: Any, props: Any) -> None:
        with self._lock:
            self._calls[str(path)] = dict(props or {}) if isinstance(props, dict) else {}
        self._update()

    def call_removed(self, path: Any) -> None:
        with self._lock:
            self._calls.pop(str(path), None)
        self._update()

    def call_property_changed(self, path: Any, name: Any, value: Any) -> None:
        if str(name) not in ("State", "LineIdentification", "Name"):
            return
        with self._lock:
            call = self._calls.get(str(path))
            if call is None:
                return  # PropertyChanged of a call we never saw added
            call[str(name)] = value
        self._update()

    # ── publishing ────────────────────────────────────────────────────────

    def _resolve_name(self, info: dict) -> dict:
        """Fill an empty ``name`` from the phonebook. Never raises: a lookup
        failure must not stop the call from being published."""
        resolver = self._resolver
        if resolver is None or info.get("name") or not info.get("number"):
            return info
        try:
            name = sanitize_call_text(resolver(info["number"]), _CALL_NAME_MAX)
        except Exception:
            log.debug("Caller ID lookup failed", exc_info=True)
            return info
        if name:
            info = dict(info, name=name)
        return info

    def refresh(self) -> None:
        """Re-resolve the caller's name (the phonebook changed). Publishes
        ``bt.call_info`` only when the name actually changed; nothing while
        idle."""
        if self.state == "idle":
            return
        self._update()

    def _update(self) -> None:
        with self._update_lock:
            with self._lock:
                calls = {p: dict(c) for p, c in self._calls.items()}
            state, info = aggregate_calls(calls)
            if state != "idle":
                # Outside _lock: the resolver takes its own lock and reads
                # the event bus.
                info = self._resolve_name(info)
            with self._lock:
                previous, previous_info = self._state, self._info
                self._state, self._info = state, info
            # Publish while still holding _update_lock: refresh() runs on the
            # event-bus thread and call_added/removed on the GLib thread, so
            # releasing first would let a stale publish land after a newer
            # one (e.g. caller info re-published after the hang-up).
            # EventBus.publish never blocks and no bt.call_* subscriber calls
            # back into the tracker, so this cannot deadlock.
            if state == previous and info == previous_info:
                return
            bus = self._bus
            if state == "idle":
                bus.publish("bt.call_state", "idle")
                bus.publish("bt.call_info", {})
                if previous != "idle":
                    log.info("Call ended (oFono)")
                    bus.publish("bt.call_ended", True)
                return
            bus.publish("bt.call_info", dict(info))
            if state != previous:
                bus.publish("bt.call_state", state)
                # Never the name or the full number: the log goes to disk.
                log.info("Call %s (oFono): %s%s", state,
                         "withheld" if info.get("withheld") else mask_call_number(info.get("number")),
                         " (contact)" if info.get("name") else "")
                if state == "incoming":
                    bus.publish("bt.call_incoming", True)

    def reconcile(self) -> None:
        """Re-publish the real state if an optimistic UI publish disagrees.

        The dashboard's dial/answer/hangup handlers publish the expected
        state at once (snappy UI). If the oFono action failed, the bus keeps
        that wrong guess; this puts oFono's truth back. Only while ``live``:
        a tracker nobody feeds says "idle" for a call that is really up
        (oFono's blocking Dial/Answer worked), and would kill the overlay.
        """
        if not self.live:
            return
        last = self._bus.get_last("bt.call_state")
        if last is not None and last[0] == self._state:
            return
        self._bus.publish("bt.call_info", self.info)
        self._bus.publish("bt.call_state", self._state)


class BluetoothManager:
    """Manages Bluetooth connections for audio streaming and calls.

    Capabilities:
        - A2DP Sink: phone streams music to headunit
        - HFP: hands-free phone calls with mic/speaker routing
        - Device scanning, pairing, and connection management

    Events published:
        - bt.connected: {address: str, name: str}
        - bt.disconnected: {address: str}
        - bt.a2dp_active: bool
        - bt.hfp_active: bool (triggers audio.phone_call for ducking)
        - bt.device_list: list of paired devices
        - bt.scan_result: list of discovered devices
        - bt.phone_volume: {volume: 0..127, address, initial} — the phone's
          media slider (MediaTransport1.Volume), see _on_transport_volume
    """

    def __init__(self, config: Any, event_bus: EventBus):
        self._config = config
        self._event_bus = event_bus
        self._available = False
        self._connected_device: Optional[dict[str, str]] = None
        self._a2dp_active = False
        self._hfp_active = False
        self._monitor_thread: Optional[threading.Thread] = None
        self._running = False
        self._scanning = False
        self._scan_thread: Optional[threading.Thread] = None
        self._discovered_devices: list[dict[str, str]] = []
        # Address the user explicitly disconnected from. The monitor
        # checks this before triggering auto-reconnect so a manual
        # Disconnect tap doesn't immediately bring the device back.
        # Cleared on connect() and on remove().
        self._user_disconnect_addr: Optional[str] = None
        # Serializes the boot thread, the wake hook and the monitor idle
        # sweep — all three can fire near-simultaneously and overlapping
        # bluetoothctl connect storms just fight each other.
        self._autoconnect_lock = threading.Lock()
        # Serializes connect() itself. The boot sweep, the monitor's
        # auto-reconnect and a manual UI tap can each call connect() on the
        # same device within seconds; without this they stack BlueZ Connect()
        # calls, collide with org.bluez.Error.InProgress and burn each other's
        # verify budget. Only one connect runs at a time; a second request for
        # an address already being connected returns immediately.
        self._connect_lock = threading.Lock()
        self._connecting_addr: Optional[str] = None

        # oFono call tracking (see _start_ofono_monitor). None until the
        # monitor is up — no D-Bus/oFono on dev machines and in tests.
        self._call_tracker: Optional[OfonoCallTracker] = None
        self._ofono_warned: set[str] = set()
        # Caller ID: number -> name from the latest bt.contacts (PBAP).
        self._contact_resolver = ContactResolver(event_bus)
        # Call commands (dial / answer / hangup, see _submit_call): oFono's
        # D-Bus calls run one after another on ONE worker thread ("bt-call"),
        # never on the event-bus dispatcher. One thread, in order: a hang-up
        # pressed while a Dial is still pending runs after it and ends the
        # new call (oFono refuses HangupAll during a pending Dial).
        self._call_queue: queue.Queue = queue.Queue(maxsize=_CALL_QUEUE_MAX)
        self._call_worker: Optional[threading.Thread] = None
        self._call_worker_lock = threading.Lock()
        self._call_sleep = time.sleep                 # hang-up retry pause (tests)
        # At most one dial queued or in flight (a second one is "busy").
        self._dial_lock = threading.Lock()
        self._dial_busy = False

        # AVRCP now-playing state (A1 card). Written by the D-Bus signal
        # thread, the poll in _monitor_loop and the post-command re-reads,
        # so compare-and-publish runs under one lock.
        self._media_lock = threading.Lock()
        self._media_track: dict = {}
        self._media_status: str = "stopped"
        self._media_position: int = 0
        # BlueZ path of the MediaPlayer1 we follow (commands go here first).
        self._media_player_path: Optional[str] = None
        self._media_poll_last = 0.0
        # Phone media slider (MediaTransport1.Volume, AVRCP absolute volume):
        # last value per transport path, written from the D-Bus thread and
        # the seed. A path not in here yet = first value of that connection.
        self._phone_vol_lock = threading.Lock()
        self._phone_vol_last: dict[str, int] = {}

        # Optional explicit adapter override from config — pin a specific
        # USB BT dongle MAC if auto-detect picks the wrong one.
        try:
            override = (config.get("bluetooth.preferred_adapter", "") or "").strip()
        except Exception:
            override = ""
        if override:
            set_adapter_override(override)
            log.info("BT: preferred adapter override = %s", override)

        self._check_availability()

        # Subscribe to call events for HFP routing. bt.call_state is the one
        # source for "a call is on" (_hfp_active, bt.hfp_active,
        # audio.phone_call), whoever published it: the oFono monitor, the
        # dashboard's provisional dial/answer/hangup, or a reconcile.
        self._event_bus.subscribe("bt.call_state", self._on_call_state)
        self._event_bus.subscribe("bt.call_incoming", self._on_call_incoming)
        self._event_bus.subscribe("bt.call_ended", self._on_call_ended)
        # Reconnect to the paired phone the instant the head unit wakes.
        # A full process restart (S3 resume restarts bcm-headunit) already
        # runs the boot auto-connect via _check_availability; this covers
        # in-process wakes — ignition re-asserted / display back on without
        # a service bounce — so the user never has to tap Connect manually.
        self._event_bus.subscribe("power.modules_start", self._on_power_wake)
        # Phonebook pulled (or served from cache) during a call: fill in the
        # caller's name now instead of only at the next oFono signal.
        self._event_bus.subscribe("bt.contacts", self._on_contacts_changed)

    def _check_availability(self) -> None:
        """Check if Bluetooth is available (retries up to 5 times)."""
        log.info("Checking Bluetooth availability...")
        for attempt in range(5):
            rc, out, err = _run_btctl(["show"])
            if rc == 0 and "Controller" in out:
                self._available = True
                for line in out.splitlines():
                    if line.strip().startswith("Controller"):
                        log.info("Bluetooth controller found: %s", line.strip())
                        break
                rc_pwr, out_pwr, _ = _run_btctl(["power", "on"])
                if rc_pwr == 0:
                    log.info("Bluetooth power ON")
                else:
                    log.warning("Bluetooth power on failed: %s", out_pwr)
                # Always re-assert pairable + discoverable on every start.
                # Phones look for the Pairable flag at the moment they
                # initiate the AA bootstrap and many BlueZ builds drop it
                # back to false after PairableTimeout regardless of the
                # main.conf setting.
                _run_btctl(["pairable", "on"])
                _run_btctl(["discoverable", "on"])
                _run_btctl(["discoverable-timeout", "0"])
                if not _start_pairing_agent():
                    log.warning("D-Bus pairing agent failed — falling back to bluetoothctl agent")
                    _run_btctl(["agent", "DisplayYesNo"])
                    _run_btctl(["default-agent"])
                else:
                    log.info("D-Bus pairing agent registered successfully")
                # Kick off background auto-connect to all paired+trusted
                # devices — the phone may already be in range when BCM
                # starts, and waiting for the user to tap Connect every
                # time defeats the purpose of "trusted".
                threading.Thread(
                    target=self._auto_connect_paired_on_boot,
                    kwargs={"rounds": 10, "gap": 6.0},
                    daemon=True, name="bt-boot-autoconnect",
                ).start()
                return
            if attempt < 4:
                log.info("Bluetooth not ready (attempt %d/5) — retrying in 2s...", attempt + 1)
                time.sleep(2)
        self._available = False
        log.warning("Bluetooth not available after 5 attempts (last rc=%d)", rc)

    def _on_power_wake(self, topic: str, value: Any, timestamp: float) -> None:
        """Kick a fresh auto-connect when the head unit wakes from sleep."""
        if not self._available:
            return
        threading.Thread(
            target=self._auto_connect_paired_on_boot,
            kwargs={"rounds": 10, "gap": 6.0},
            daemon=True, name="bt-wake-autoconnect",
        ).start()

    def _auto_connect_paired_on_boot(self, rounds: int = 1,
                                     gap: float = 4.0) -> None:
        """Try to (re)connect to a paired+trusted device after boot/wake.

        Phones that were paired before reboot expect the head unit to be
        the one that initiates the link, the same way a car carkit does.
        Walk the actual paired set and connect to whichever answers first.

        A phone usually isn't reachable in the first second or two after
        the head unit powers on (or wakes): the radio is still settling
        and the phone may be in BLE doze. Rather than give up after one
        pass — leaving the user to tap Connect — retry up to ``rounds``
        times, ``gap`` seconds apart, until a device links.
        """
        # Don't let the boot thread, the wake hook and the idle sweep
        # pile connect attempts on top of each other.
        if not self._autoconnect_lock.acquire(blocking=False):
            return
        try:
            # Give the adapter a moment to settle after power on.
            time.sleep(2)
            for attempt in range(max(1, rounds)):
                if not self._available or self._connected_device:
                    return
                if self._auto_connect_pass():
                    return
                if attempt < rounds - 1:
                    time.sleep(gap)
            log.info("BT auto-connect: nothing answered after %d round(s)",
                     max(1, rounds))
        finally:
            self._autoconnect_lock.release()

    def _auto_connect_pass(self) -> bool:
        """One sweep over the paired set. Returns True once a device links."""
        try:
            paired = self.get_paired_devices()
        except Exception:
            paired = []
        if not paired:
            log.info("BT auto-connect: no paired devices")
            return False

        # Bias toward the configured "last" device first, then everyone
        # else. The last-known device is the most likely match.
        try:
            last_addr = self._config.get("multimedia.last_bt_device", None)
        except Exception:
            last_addr = None
        ordered = sorted(
            paired,
            key=lambda d: 0 if last_addr and d.get("address") == last_addr else 1,
        )
        log.info("BT auto-connect: trying %d paired device(s)", len(ordered))
        for dev in ordered:
            addr = dev.get("address")
            if not addr or self._connected_device:
                break
            info = self.get_device_info(addr)
            if info.get("connected"):
                log.info("BT auto-connect: %s already connected", addr)
                self._publish_connected(addr, info.get("name", addr))
                return True
            # Make sure it's trusted so BlueZ accepts our outbound link.
            _run_btctl(["trust", addr])
            try:
                if self.connect(addr):
                    log.info("BT auto-connect: linked to %s", addr)
                    return True
            except Exception:
                log.exception("BT auto-connect to %s raised", addr)
        return False

    @property
    def available(self) -> bool:
        return self._available

    @property
    def connected(self) -> bool:
        return self._connected_device is not None

    @property
    def connected_device(self) -> Optional[dict[str, str]]:
        return self._connected_device

    @property
    def a2dp_active(self) -> bool:
        return self._a2dp_active

    @property
    def hfp_active(self) -> bool:
        return self._hfp_active

    @property
    def scanning(self) -> bool:
        return self._scanning

    def get_controller_info(self) -> dict[str, Any]:
        """Get BT controller info (address, name, powered, discoverable)."""
        if not self._available:
            return {
                "available": False,
                "address": "N/A",
                "name": "Simulated",
                "powered": False,
                "discoverable": False,
            }
        rc, out, _ = _run_btctl(["show"])
        if rc != 0:
            return {"available": True, "address": "?", "name": "?",
                    "powered": False, "discoverable": False}
        info: dict[str, Any] = {"available": True}
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("Controller"):
                info["address"] = line.split()[1] if len(line.split()) > 1 else "?"
            elif line.startswith("Name:"):
                info["name"] = line.split(":", 1)[1].strip()
            elif line.startswith("Powered:"):
                info["powered"] = "yes" in line.lower()
            elif line.startswith("Discoverable:"):
                info["discoverable"] = "yes" in line.lower()
        return info

    def enable_discoverable(self, timeout: int = 120) -> bool:
        """Make headunit discoverable for pairing.

        Sets the adapter as pairable and discoverable so phones can
        find it. The Android Auto profile UUID is already advertised
        via the D-Bus profile registered at startup.
        """
        if not self._available:
            log.info("BT discoverable (simulated, %ds)", timeout)
            return True

        _run_btctl(["pairable", "on"])
        _run_btctl(["discoverable", "on"])
        # Set discoverable timeout via bluetoothctl
        _run_btctl(["discoverable-timeout", str(timeout)])
        log.info("BT discoverable for %ds (AA profile active)", timeout)
        return True

    def set_powered(self, on: bool) -> bool:
        """Power the BT adapter on or off.

        Wraps `bluetoothctl power on/off` and `rfkill`. On baremetal
        ARM boards (and many laptops) the adapter is rfkill-soft-blocked
        until something explicitly unblocks it — `bluetoothctl power on`
        alone returns success but the radio stays dark, which is why
        the toggle "doesn't influence the modem". Always rfkill-unblock
        before powering on, and rfkill-block after powering off so the
        toggle actually mutes the radio.
        """
        if not self._available and on:
            # If we previously failed to find an adapter, give it another
            # try now that the user explicitly asked to power on — rfkill
            # may have been blocking the controller from showing up.
            try:
                subprocess.run(["rfkill", "unblock", "bluetooth"],
                               capture_output=True, timeout=3)
            except Exception:
                pass
            self._check_availability()

        action = "on" if on else "off"
        try:
            if on:
                subprocess.run(["rfkill", "unblock", "bluetooth"],
                               capture_output=True, timeout=3)
            rc, out, err = _run_btctl(["power", action])
            if rc != 0:
                log.warning("BT power %s failed: %s", action,
                            (err or out).strip())
                return False
            if not on:
                # Soft-block so the radio is actually dark — without
                # this BlueZ keeps the adapter usable internally even
                # though `Powered: no` is reported.
                subprocess.run(["rfkill", "block", "bluetooth"],
                               capture_output=True, timeout=3)
            log.info("BT power %s", action)
            return True
        except FileNotFoundError:
            log.warning("rfkill/bluetoothctl not installed — cannot toggle BT")
            return False
        except Exception:
            log.exception("BT power toggle failed")
            return False

    def disable_discoverable(self) -> None:
        """Disable discoverable mode."""
        if self._available:
            _run_btctl(["discoverable", "off"])

    def start_scan(self, duration: int = 15) -> bool:
        """Start scanning for nearby BT devices.

        Uses a long-running bluetoothctl subprocess so the discovery
        session stays alive for the full duration — `_run_btctl(["scan",
        "on"])` exits immediately and BlueZ stops the discovery as soon
        as the bluetoothctl client disconnects.
        """
        if self._scanning:
            return False

        self._scanning = True
        self._discovered_devices = []

        if not self._available:
            # Simulated scan
            self._discovered_devices = [
                {"address": "AA:BB:CC:DD:EE:01", "name": "iPhone (simulated)"},
                {"address": "AA:BB:CC:DD:EE:02", "name": "Samsung Galaxy (simulated)"},
            ]
            self._scanning = False
            self._event_bus.publish("bt.scan_result", self._discovered_devices)
            log.info("BT scan (simulated): %d devices", len(self._discovered_devices))
            return True

        adapter = _get_adapter_addr()

        def _scan_worker():
            proc = None
            try:
                # Keep bluetoothctl alive for the whole scan window so
                # BlueZ's StartDiscovery (per-client) does not get torn
                # down. We feed `select <adapter>` + `scan on`, then
                # close stdin via `exit` only AFTER `duration` seconds.
                stdin_input = ""
                if adapter:
                    stdin_input += f"select {adapter}\n"
                stdin_input += "scan on\n"
                log.debug("btctl: starting long scan (%ds)", duration)
                proc = subprocess.Popen(
                    ["bluetoothctl"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                proc.stdin.write(stdin_input)
                proc.stdin.flush()

                # Sleep in 1s chunks so stop_scan() can interrupt.
                for _ in range(duration):
                    if not self._scanning:
                        break
                    time.sleep(1)

                # Stop discovery cleanly.
                try:
                    proc.stdin.write("scan off\nexit\n")
                    proc.stdin.flush()
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)

                # Now query the device list (separate short-lived call).
                rc, out, _ = _run_btctl(["devices"])
                if rc == 0:
                    paired = {d["address"] for d in self.get_paired_devices()}
                    for line in out.strip().splitlines():
                        parts = line.strip().split(None, 2)
                        if len(parts) >= 3 and parts[0] == "Device":
                            addr = parts[1]
                            name = parts[2]
                            if addr not in paired:
                                self._discovered_devices.append(
                                    {"address": addr, "name": name}
                                )
                self._event_bus.publish("bt.scan_result", self._discovered_devices)
                log.info("BT scan complete: %d new devices found",
                         len(self._discovered_devices))
            except Exception as e:
                log.error("BT scan error: %s", e)
                if proc and proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            finally:
                self._scanning = False

        self._scan_thread = threading.Thread(target=_scan_worker, daemon=True)
        self._scan_thread.start()
        log.info("BT scan started (%ds)", duration)
        return True

    def stop_scan(self) -> None:
        """Stop an ongoing scan."""
        # Setting _scanning False lets the worker break out of its sleep
        # loop; the worker itself sends `scan off` to bluetoothctl.
        self._scanning = False

    @property
    def discovered_devices(self) -> list[dict[str, str]]:
        return self._discovered_devices

    def get_paired_devices(self) -> list[dict[str, str]]:
        """List paired Bluetooth devices."""
        if not self._available:
            return [
                {"address": "AA:BB:CC:DD:EE:01", "name": "iPhone (simulated)"},
                {"address": "AA:BB:CC:DD:EE:02", "name": "Samsung Galaxy (simulated)"},
            ]

        # BlueZ 5.72+: "paired-devices" was removed, use "devices Paired"
        rc, out, _ = _run_btctl(["devices", "Paired"])
        if rc != 0:
            # Fallback for older BlueZ versions
            rc, out, _ = _run_btctl(["paired-devices"])
            if rc != 0:
                log.warning("Cannot list paired devices (both 'devices Paired' "
                            "and 'paired-devices' failed)")
                return []

        devices = []
        for line in out.strip().splitlines():
            parts = line.strip().split(None, 2)
            if len(parts) >= 3 and parts[0] == "Device":
                devices.append({"address": parts[1], "name": parts[2]})

        log.debug("Paired devices: %d found", len(devices))
        self._event_bus.publish("bt.device_list", devices)
        return devices

    def get_device_info(self, address: str) -> dict[str, Any]:
        """Get detailed info about a specific device."""
        if not self._available:
            return {"address": address, "name": "Simulated", "connected": False,
                    "paired": False, "trusted": False}
        rc, out, _ = _run_btctl(["info", address])
        if rc != 0:
            return {"address": address, "error": "not found"}
        info: dict[str, Any] = {"address": address}
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("Name:"):
                info["name"] = line.split(":", 1)[1].strip()
            elif line.startswith("Connected:"):
                info["connected"] = "yes" in line.lower()
            elif line.startswith("Paired:"):
                info["paired"] = "yes" in line.lower()
            elif line.startswith("Trusted:"):
                info["trusted"] = "yes" in line.lower()
        return info

    def pair(self, address: str) -> bool:
        """Pair with a device.

        On success, trust + automatically connect — phones expect the
        head unit to come up immediately after the passkey is accepted,
        and asking the user to tap Connect again is friction we don't
        need. Falls through to the verify-then-trust connect path so
        a flaky link still surfaces honestly.
        """
        log.info("BT pair requested: %s", address)
        if not self._available:
            log.info("BT pair (simulated): %s", address)
            return True

        # DO NOT trust before pairing — trust defeats PIN confirmation
        rc, out, err = _run_btctl(["pair", address], timeout=30.0)
        combined = (out + err).lower()
        if rc == 0 or "already" in combined:
            _run_btctl(["trust", address])
            log.info("BT paired + trusted: %s", address)
            # Clear any stale user-disconnect so the auto-connect (and
            # the monitor's auto-reconnect) can actually run for this
            # address.
            if self._user_disconnect_addr == address:
                self._user_disconnect_addr = None
            # Run the verify-then-trust connect in a background thread
            # so the HTTP /bt/pair request returns as soon as pairing
            # itself succeeds. Without this, the request blocks for the
            # full pair (≤30s) + connect verify (≤10s) and risks browser
            # timeouts. The settings UI polls /bt/devices afterwards
            # and will surface the connected state when it lands.
            def _post_pair_connect():
                try:
                    if self.connect(address):
                        log.info("BT auto-connect after pair succeeded: %s",
                                 address)
                    else:
                        log.warning("BT paired but auto-connect did not "
                                    "verify: %s", address)
                except Exception:
                    log.exception("BT auto-connect after pair raised")

            threading.Thread(
                target=_post_pair_connect, daemon=True,
                name=f"bt-postpair-{address[-5:]}",
            ).start()
            return True
        if "org.bluez.error" in combined:
            log.error("BT pair failed (BlueZ error): %s — %s", address,
                      (out + err).strip()[:200])
        else:
            log.error("BT pair failed: rc=%d out=%s err=%s", rc,
                      out.strip()[:100], err.strip()[:100])
        return False

    def trust(self, address: str) -> bool:
        """Trust a device (auto-reconnect)."""
        if not self._available:
            return True
        rc, _, err = _run_btctl(["trust", address])
        if rc == 0:
            log.info("BT trusted: %s", address)
            return True
        log.error("BT trust failed: %s", err)
        return False

    def remove(self, address: str) -> bool:
        """Remove (unpair) a device."""
        if not self._available:
            log.info("BT remove (simulated): %s", address)
            return True

        # Disconnect first if connected
        if self._connected_device and self._connected_device["address"] == address:
            self.disconnect()

        _run_btctl(["untrust", address])
        rc, _, err = _run_btctl(["remove", address])
        if rc == 0:
            log.info("BT removed + untrusted: %s", address)
            return True
        log.error("BT remove failed: %s", err)
        return False

    def get_connected_devices(self) -> list[dict[str, Any]]:
        """Get all currently connected Bluetooth devices with detailed status."""
        connected = []
        if not self._available:
            if self._connected_device:
                connected.append({
                    **self._connected_device,
                    "connected": True,
                    "a2dp": self._a2dp_active,
                    "hfp": self._hfp_active,
                })
            return connected

        # BlueZ 5.72+: "devices Connected" lists only connected devices
        rc, out, _ = _run_btctl(["devices", "Connected"])
        if rc == 0 and out.strip():
            for line in out.strip().splitlines():
                parts = line.strip().split(None, 2)
                if len(parts) >= 3 and parts[0] == "Device":
                    addr = parts[1]
                    name = parts[2]
                    is_tracked = (self._connected_device
                                  and self._connected_device["address"] == addr)
                    connected.append({
                        "address": addr,
                        "name": name,
                        "connected": True,
                        "a2dp": self._a2dp_active and is_tracked,
                        "hfp": self._hfp_active and is_tracked,
                    })
                    # Sync internal state if device is connected but we
                    # didn't track it (e.g. phone auto-connected)
                    if not self._connected_device:
                        log.info("BT device %s (%s) connected externally — "
                                 "syncing internal state", addr, name)
                        self._connected_device = {"address": addr, "name": name}
                        self._a2dp_active = True
                        self._event_bus.publish("bt.connected",
                                                self._connected_device)
                        self._event_bus.publish("bt.a2dp_active", True)
                        self._event_bus.publish("audio.source_available", {
                            "source": "bluetooth", "available": True,
                        })

        log.debug("Connected devices: %d", len(connected))
        return connected

    def connect(self, address: str) -> bool:
        """Connect to a paired device.

        ``bluetoothctl connect`` exits rc=0 the moment it printed
        "Attempting to connect …" — long before the BlueZ link layer
        has actually finished. The previous "rc==0 → success" check
        produced a tight flap loop: optimistic success → monitor reads
        Connected:no 5 s later → disconnect → auto-reconnect → repeat.
        Verify the link with ``info`` polling before declaring success.
        """
        log.info("BT connect requested: %s", address)

        if not self._available:
            self._connected_device = {"address": address, "name": "Simulated"}
            self._a2dp_active = True
            self._event_bus.publish("bt.connected", self._connected_device)
            self._event_bus.publish("bt.a2dp_active", True)
            self._event_bus.publish("audio.source_available", {
                "source": "bluetooth", "available": True,
            })
            log.info("BT connected (simulated): %s", address)
            return True

        # Collapse duplicate in-flight requests for the same device so the
        # boot sweep, the monitor auto-reconnect and a manual tap don't stack
        # BlueZ Connect() calls on top of each other.
        if self._connecting_addr == address:
            log.info("BT connect: already connecting to %s — skipping duplicate",
                     address)
            return False
        # Only one real connect at a time. A connect to a *different* device
        # still serializes here (BlueZ handles one outbound link cleanly).
        with self._connect_lock:
            if (self._connected_device
                    and self._connected_device.get("address") == address):
                return True
            self._connecting_addr = address
            try:
                return self._connect_locked(address)
            finally:
                self._connecting_addr = None

    def _connect_locked(self, address: str) -> bool:
        """Real connect path — runs under ``_connect_lock`` (see connect())."""
        # Check if device is paired first
        info = self.get_device_info(address)
        if info.get("error"):
            log.error("BT connect: device %s not found — pair it first", address)
            return False

        if info.get("connected"):
            log.info("BT connect: device %s already connected", address)
            name = info.get("name", address)
            self._publish_connected(address, name)
            return True

        # Ensure device is trusted before connecting (needed for reconnection)
        log.debug("BT connect: trusting %s before connect", address)
        _run_btctl(["trust", address])

        max_attempts = 2
        verify_budget_seconds = 10.0
        verify_step = 0.5

        for attempt in range(1, max_attempts + 1):
            log.info("BT connect attempt %d/%d to %s",
                     attempt, max_attempts, address)
            rc, out, err = _run_btctl(["connect", address], timeout=15.0)
            combined = (out + err).lower()

            # Hard-fail conditions surface in bluetoothctl's stdout/stderr
            # even when rc=0; bail early so we don't burn the verify budget.
            if "not available" in combined:
                log.error("BT connect: device %s not available (out of range?)",
                          address)
                return False
            if "does not exist" in combined:
                log.error("BT connect: device %s does not exist — needs pairing",
                          address)
                return False
            # org.bluez.Error.InProgress means BlueZ already has a Connect()
            # in flight for this device (another thread, the wake hook, or the
            # [Policy] auto-reconnect). Re-issuing connect just collides again,
            # so DON'T fire a second attempt — fall through to the verify loop
            # and let the in-flight connect land. This is what kept the phone
            # from linking on boot when two initiators raced.
            in_progress = "in progress" in combined

            # Verify the connection actually came up. ``info`` is the
            # source of truth because BlueZ updates the Connected
            # property when the link layer settles.
            # Monotonic: bcm-timesync (started when the phone's PAN comes
            # up) may move the wall clock by hours, also backwards.
            deadline = time.monotonic() + verify_budget_seconds
            while time.monotonic() < deadline:
                v = self.get_device_info(address)
                if v.get("connected"):
                    name = v.get("name", address)
                    self._publish_connected(address, name)
                    log.info("BT connected: %s (%s) on attempt %d",
                             address, name, attempt)
                    return True
                time.sleep(verify_step)

            log.warning("BT connect attempt %d not verified within %.1fs "
                        "(rc=%d in_progress=%s out=%s err=%s)", attempt,
                        verify_budget_seconds, rc, in_progress,
                        out.strip()[:100], err.strip()[:100])
            if attempt < max_attempts:
                # When a connect is already in flight, give it longer to settle
                # instead of hammering a fresh attempt on top of it.
                time.sleep(4 if in_progress else 2)

        log.error("BT connect failed after %d attempts: %s",
                  max_attempts, address)
        return False

    def _publish_connected(self, address: str, name: str) -> None:
        """Common state-update path when a verified connect lands."""
        self._connected_device = {"address": address, "name": name}
        self._a2dp_active = True
        self._user_disconnect_addr = None
        self._event_bus.publish("bt.connected", self._connected_device)
        self._event_bus.publish("bt.a2dp_active", True)
        self._event_bus.publish("audio.source_available", {
            "source": "bluetooth", "available": True,
        })
        # Remember this address so the next cold boot can bias auto-
        # connect toward the phone that was actually being used. Best-
        # effort — failure here is harmless because we already iterate
        # the full paired set on boot.
        try:
            self._config.set("multimedia.last_bt_device", address)
            self._config.save()
        except Exception:
            log.debug("Could not persist last_bt_device (non-critical)")

    def disconnect(self) -> None:
        """Disconnect current device (user-initiated).

        Marks the address so the monitor's auto-reconnect logic skips
        it — the user just hit Disconnect, they don't want it to come
        back 5 s later.
        """
        if self._connected_device:
            addr = self._connected_device["address"]
            name = self._connected_device.get("name", "?")
            log.info("BT disconnect requested: %s (%s)", addr, name)
            self._user_disconnect_addr = addr
            if self._available:
                rc, out, err = _run_btctl(["disconnect", addr])
                if rc != 0:
                    log.warning("BT disconnect command failed: rc=%d %s",
                                rc, (out + err).strip()[:100])

            self._a2dp_active = False
            self._hfp_active = False
            self._event_bus.publish("bt.disconnected", {"address": addr})
            self._event_bus.publish("bt.a2dp_active", False)
            self._event_bus.publish("audio.source_available", {
                "source": "bluetooth", "available": False,
            })
            log.info("BT disconnected: %s (%s)", addr, name)
            self._connected_device = None
        else:
            log.debug("BT disconnect: no device connected")

    def start_monitor(self) -> None:
        """Start monitoring BT connection status and AVRCP media metadata."""
        if self._running:
            return
        self._running = True
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop, daemon=True
        )
        self._monitor_thread.start()
        # Start AVRCP media metadata monitor (D-Bus)
        self._start_media_monitor()
        # Follow calls from oFono (incoming call overlay, real call state)
        self._start_ofono_monitor()
        # Register HFP call command handlers
        self._init_hfp_commands()
        # Register AVRCP media transport command handlers (play/pause/skip)
        self._init_media_commands()

    def stop_monitor(self) -> None:
        """Stop the connection monitor."""
        self._running = False
        if self._monitor_thread:
            self._monitor_thread.join(timeout=2.0)

    def _monitor_loop(self) -> None:
        """Periodically check BT connection status and handle reconnection.

        A single ``Connected: no`` read is treated as a transient — BlueZ
        will momentarily report a stale state during AVRCP renegotiation,
        codec switches, or while the daemon is busy. We require two
        consecutive negative reads (with a short gap) before declaring
        an unexpected disconnect. This mirrors the verify-then-trust
        connect path so a single timing blip can't tear down a working
        link and trigger the auto-reconnect cascade.
        """
        _reconnect_attempts = 0
        _max_reconnect = 3
        _last_device_addr: Optional[str] = None
        _disconnect_strikes = 0
        _strike_threshold = 2
        # When fully idle (no connected device, no pending reconnect)
        # poll the paired-but-disconnected set every N ticks so a phone
        # that comes into range mid-drive gets picked up automatically.
        _idle_sweep_every = 12   # × 2.5s sleep below = ~30s
        _idle_ticks = 0

        while self._running:
            if self._available and self._connected_device:
                addr = self._connected_device["address"]
                rc, out, _ = _run_btctl(["info", addr])
                disconnected = (rc == 0 and "Connected: no" in out)
                if disconnected:
                    _disconnect_strikes += 1
                    if _disconnect_strikes >= _strike_threshold:
                        log.warning("BT device %s disconnected unexpectedly "
                                    "(%d strikes)", addr, _disconnect_strikes)
                        _last_device_addr = addr
                        _reconnect_attempts = 0
                        _disconnect_strikes = 0
                        # Drop internal state without calling disconnect()
                        # — the link is already gone, an extra
                        # bluetoothctl disconnect just generates noise.
                        self._a2dp_active = False
                        self._hfp_active = False
                        self._connected_device = None
                        self._event_bus.publish(
                            "bt.disconnected", {"address": addr},
                        )
                        self._event_bus.publish("bt.a2dp_active", False)
                        self._event_bus.publish("audio.source_available", {
                            "source": "bluetooth", "available": False,
                        })
                    else:
                        log.debug("BT %s transient Connected:no (strike %d)",
                                  addr, _disconnect_strikes)
                else:
                    if _disconnect_strikes:
                        log.debug("BT %s transient cleared", addr)
                    _reconnect_attempts = 0
                    _last_device_addr = None
                    _disconnect_strikes = 0
                    # Fallback for lost/missing AVRCP Track signals.
                    self._maybe_poll_media_player()

            elif (self._available and not self._connected_device
                  and _last_device_addr and _reconnect_attempts < _max_reconnect
                  and not self._user_disconnect_addr):
                # Try to reconnect to the last device. Skipped if the
                # user explicitly hit Disconnect for this address —
                # auto-reconnecting after a manual disconnect feels
                # like a bug to users.
                _reconnect_attempts += 1
                log.info("BT auto-reconnect attempt %d/%d to %s",
                         _reconnect_attempts, _max_reconnect, _last_device_addr)
                if self.connect(_last_device_addr):
                    log.info("BT auto-reconnect succeeded to %s",
                             _last_device_addr)
                    _last_device_addr = None
                    _reconnect_attempts = 0
                else:
                    log.warning("BT auto-reconnect failed (%d/%d)",
                                _reconnect_attempts, _max_reconnect)
                    if _reconnect_attempts >= _max_reconnect:
                        log.info("BT auto-reconnect exhausted — giving up "
                                 "for %s", _last_device_addr)
                        _last_device_addr = None

            elif (self._available and not self._connected_device
                  and not _last_device_addr):
                # Idle — periodically sweep the paired set so a phone
                # that powers on (or wakes from doze) inside range
                # auto-links without the user touching anything.
                _idle_ticks += 1
                if _idle_ticks >= _idle_sweep_every:
                    _idle_ticks = 0
                    try:
                        self._auto_connect_paired_on_boot()
                    except Exception:
                        log.exception("BT idle sweep raised")

            time.sleep(2.5)

    # --- HFP call handling via D-Bus / ofono / BlueZ ---

    def _init_hfp_commands(self) -> None:
        """Subscribe to HFP call command events from the dashboard."""
        self._event_bus.subscribe("bt.cmd.dial", self._on_cmd_dial)
        self._event_bus.subscribe("bt.cmd.answer", self._on_cmd_answer)
        self._event_bus.subscribe("bt.cmd.hangup", self._on_cmd_hangup)
        log.info("HFP call command handlers registered")

    # The bt.call_state publishes in _on_cmd_* are PROVISIONAL: they make the
    # UI react at once. The oFono monitor publishes the real state when the
    # phone confirms, and _schedule_call_reconcile() puts it back if the
    # oFono action failed and the guess was wrong.

    def emergency_numbers(self) -> frozenset:
        """oFono's EmergencyNumbers for the connected phone, if known.

        Used by web_viewer (POST /api/phone/dial) on top of
        BUILTIN_EMERGENCY_NUMBERS; empty without a live oFono monitor.
        """
        tracker = self._call_tracker
        return tracker.emergency_numbers() if tracker is not None else frozenset()

    def _on_cmd_dial(self, topic: str, value: Any, timestamp: float) -> None:
        """Initiate an outgoing call via BT HFP.

        ``value`` comes from the browser (POST /api/phone/dial validates it
        too): visual separators are dropped, anything but a plain dial
        string is refused — it goes into the log, the bus and oFono.

        Runs on the event-bus dispatcher, so it only validates, publishes the
        provisional "ringing" and queues the D-Bus work (GetModems + Dial,
        seconds) for the bt-call worker: blocking here stalled every other
        subscriber for up to ~10 s. One dial at a time — a second one while
        the first is queued or in flight is refused (``bt.dial_result`` busy).
        """
        self._begin_dial(value)

    def _begin_dial(self, value: Any, origin: str = "") -> bool:
        """Validate, publish the provisional "ringing" and queue the D-Bus
        dial for the bt-call worker (never blocks). ``origin`` ("" for the
        bus, :data:`CALL112_ORIGIN` for :meth:`dial_call112`) goes into
        ``bt.dial_result``. True when the dial was queued."""
        number = normalize_dial_number(value)
        if not number:
            # Only the length: a rejected value can still be a contact's full
            # number (e.g. with an extension) and the log goes to disk.
            log.warning("HFP dial refused: not a phone number (%d chars)",
                        len(value) if isinstance(value, str) else 0)
            self._dial_failed("", "invalid", revert=False, origin=origin)
            return False
        with self._dial_lock:
            busy = self._dial_busy
            self._dial_busy = True
        if busy:
            log.warning("HFP dial refused: the previous dial is still in progress")
            self._dial_failed(number, "busy", revert=False, origin=origin)
            return False
        log.info("HFP dial request%s: %s", " (112 button)" if origin else "",
                 _log_number(number, origin))
        self._hfp_active = True
        self._event_bus.publish("bt.hfp_active", True)
        self._event_bus.publish("bt.call_state", "ringing")
        self._event_bus.publish("bt.call_info",
                                {"number": number, "name": self._lookup_name(number)})
        if not self._submit_call("dial", (number, origin)):
            # Never stay "busy" when the dial cannot even be queued.
            self._dial_done()
            self._dial_failed(number, "dbus", origin=origin)
            return False
        return True

    # ── "Zadzwoń 112" (src/safety/call112.py, plan H, path A) ─────────────

    def dial_call112(self, number: str) -> bool:
        """The 112 button's way to dial over HFP — an internal entry point,
        deliberately NOT an event-bus topic: nothing that can publish
        ``bt.cmd.dial`` (the /api/phone/dial route with its block of
        emergency numbers from the network, the IPC socket) reaches it. Only
        call112 calls it, from its own worker, after the driver held the
        button in the crash window (loopback-only route).

        Accepts exactly :data:`CALL112_NUMBER` or, in call112's test mode,
        an E.164 test number; anything else is refused (False, logged). The
        dial runs on the bt-call worker like any other (one at a time);
        its ``bt.dial_result`` carries ``origin: "call112"``. Never blocks.
        True when the dial was queued."""
        if not isinstance(number, str) or (number != CALL112_NUMBER
                                           and not _E164_RE.fullmatch(number)):
            log.error("112 button: refusing to dial %r over HFP (only 112 or an E.164 "
                      "test number)", sanitize_call_text(number, _CALL_NUMBER_MAX))
            return False
        return self._begin_dial(number, origin=CALL112_ORIGIN)

    def hangup_call112(self) -> bool:
        """"Rozłącz" (held 1 s) in the crash window during a 112 call over
        HFP: the same HangupAll as bt.cmd.hangup, queued behind a dial that
        is still in flight (so it ends that call too). Never blocks."""
        self._on_cmd_hangup("bt.cmd.hangup", True, time.time())
        return True

    def call112_facts(self) -> dict:
        """What path A needs to be offered, without I/O (any thread):
        ``connected`` (a phone is connected over Bluetooth), ``voice_modem``
        (oFono has a modem with a VoiceCallManager — only known while the
        oFono monitor is live) and ``call_state`` (oFono's REAL call state,
        not the provisional one on the bus; None without a live monitor)."""
        tracker = self._call_tracker
        live = bool(tracker is not None and tracker.live)
        return {"connected": bool(self.connected),
                "voice_modem": bool(live and tracker.has_voice_modem()),
                "call_state": tracker.state if live else None}

    def authenticated_peers(self) -> frozenset:
        """Addresses (``AA:BB:CC:DD:EE:FF``) of phones with a live oFono HFP
        voice modem — no I/O, any thread. oFono gets the HFP connection
        (BlueZ Profile1 NewConnection) only once the RFCOMM channel is up,
        which the kernel opens only after link-key authentication and
        encryption; ``bt.connected`` / ``bluetoothctl … Connected`` is
        already true for a bare ACL link, which anyone presenting the
        owner's BD_ADDR can open (MAC spoofing). parking_guard treats this
        set, not ``bt.connected``, as the owner's Bluetooth proof. Empty
        without a live oFono monitor (then there is no Bluetooth proof)."""
        tracker = self._call_tracker
        if tracker is None or not tracker.live:
            return frozenset()
        out = set()
        for path in tracker.voice_modems():
            node = str(path).rstrip("/").rsplit("/", 1)[-1]
            if not node.startswith("dev_"):
                continue
            addr = _device_path_to_addr(node).upper()
            if _MAC_RE.fullmatch(addr):
                out.add(addr)
        return frozenset(out)

    # ── bt-call worker ────────────────────────────────────────────────────

    def _submit_call(self, kind: str, arg: Any = None) -> bool:
        """Queue a call command for the bt-call worker (bus thread, never
        blocks). False when it cannot run: queue full or no thread."""
        try:
            with self._call_worker_lock:
                # Under the lock with the worker's idle exit (_call_loop):
                # a command is never left in a queue nobody reads.
                worker = self._call_worker
                if worker is None or not worker.is_alive():
                    self._call_worker = self._spawn_call_thread()
                self._call_queue.put_nowait((kind, arg))
            return True
        except queue.Full:
            log.warning("HFP %s dropped: %d call commands are already waiting "
                        "(oFono not answering?)", kind, _CALL_QUEUE_MAX)
        except Exception:
            log.exception("HFP call worker could not be started (%s)", kind)
        return False

    def _spawn_call_thread(self) -> threading.Thread:
        thread = threading.Thread(target=self._call_loop, daemon=True, name="bt-call")
        thread.start()
        return thread

    def _call_loop(self) -> None:
        """bt-call worker: runs queued call commands in order. Never raises;
        exits after _CALL_WORKER_IDLE_S without work."""
        handlers = {"dial": self._run_dial, "answer": self._run_answer,
                    "hangup": self._run_hangup}
        while True:
            try:
                kind, arg = self._call_queue.get(timeout=_CALL_WORKER_IDLE_S)
            except queue.Empty:
                with self._call_worker_lock:
                    if self._call_queue.empty():
                        self._call_worker = None
                        return
                continue
            try:
                handler = handlers.get(kind)
                if handler is not None:
                    handler(arg)
            except Exception:
                log.exception("HFP %s failed", kind)
            finally:
                self._call_queue.task_done()

    def _dial_done(self) -> None:
        with self._dial_lock:
            self._dial_busy = False

    def _run_dial(self, arg: Any) -> None:
        """The D-Bus half of _begin_dial (bt-call worker). Never raises.
        ``arg``: the number, or ``(number, origin)``."""
        number, origin = arg if isinstance(arg, tuple) else (arg, "")
        error: Optional[str] = "dbus"
        try:
            if HAS_DBUS:
                error = self._hfp_dial_dbus(number)
            else:
                log.warning("HFP dial: dbus-python is not available — no call")
        except Exception as e:
            log.warning("HFP D-Bus dial failed: %s", e)
            error = "dbus"
        finally:
            # Free the slot before announcing: a retry right after the toast
            # must not be refused as "busy".
            self._dial_done()
        if error is None:
            self._publish_dial_result(True, None, origin)
            self._schedule_call_reconcile()
        elif error == "unknown":
            # No reply in time, but the phone may be dialling: no toast ("try
            # again" would make a second call), no revert of the provisional
            # "ringing" — oFono's call state (monitor / reconcile) decides.
            log.warning("HFP dial: oFono did not answer in %.0f s — the call may "
                        "still be going out: %s", _DIAL_TIMEOUT_S,
                        _log_number(number, origin))
            self._publish_dial_result(None, "unknown", origin)
            self._schedule_call_reconcile()
        else:
            self._dial_failed(number, error, origin=origin)

    def _run_answer(self, _arg: Any = None) -> None:
        if HAS_DBUS:
            try:
                self._hfp_answer_dbus()
            except Exception as e:
                log.warning("HFP D-Bus answer failed: %s", e)
        self._schedule_call_reconcile()

    def _run_hangup(self, _arg: Any = None) -> None:
        if HAS_DBUS:
            try:
                self._hfp_hangup_dbus()
            except Exception as e:
                log.warning("HFP D-Bus hangup failed: %s", e)
        self._schedule_call_reconcile()

    def _publish_dial_result(self, ok: Optional[bool], error: Optional[str],
                             origin: str = "") -> None:
        """``bt.dial_result {ok, path, error, ts}`` (+ ``origin`` for the 112
        button's dials); ok None = outcome unknown."""
        if ok is None:
            error = "unknown"
        result = {
            "ok": None if ok is None else bool(ok), "path": "hfp",
            "error": error if error in DIAL_ERRORS else (None if ok else "dbus"),
            "ts": time.time(),
        }
        if origin:
            result["origin"] = origin
        self._event_bus.publish("bt.dial_result", result)

    def _dial_failed(self, number: str, error: str, revert: bool = True,
                     origin: str = "") -> None:
        """A dial did not happen: bt.dial_result, a toast, and no fake call.

        ``revert``: the provisional "ringing" was published for ``number``;
        put the real state back — oFono's (reconcile) with a live monitor,
        else idle, but only while the bus still shows OUR provisional call
        (a call that came in meanwhile is not touched).
        """
        from src.core.notifications import publish_notification
        bus = self._event_bus
        self._publish_dial_result(False, error, origin)
        title, desc = _DIAL_ERROR_TEXT.get(error, _DIAL_ERROR_TEXT["dbus"])
        publish_notification(bus, title, desc, severity="warning", icon="call_end",
                             key="dial_result")
        log.warning("HFP dial failed (%s)%s", error,
                    f": {_log_number(number, origin)}" if number else "")
        if not revert:
            return
        tracker = self._call_tracker
        if tracker is not None and tracker.live:
            tracker.reconcile()
            return
        state = bus.get_last("bt.call_state")
        info = bus.get_last("bt.call_info")
        if state is not None and state[0] == "ringing" and info is not None \
                and isinstance(info[0], dict) and info[0].get("number") == number:
            bus.publish("bt.call_info", {})
            bus.publish("bt.call_state", "idle")

    def _on_cmd_answer(self, topic: str, value: Any, timestamp: float) -> None:
        """Answer an incoming call via BT HFP (D-Bus on the bt-call worker)."""
        log.info("HFP answer request")
        self._hfp_active = True
        self._event_bus.publish("bt.hfp_active", True)
        self._event_bus.publish("bt.call_state", "active")
        self._event_bus.publish("audio.phone_call", True)
        if not HAS_DBUS or not self._submit_call("answer"):
            self._schedule_call_reconcile()

    def _on_cmd_hangup(self, topic: str, value: Any, timestamp: float) -> None:
        """Hang up or reject a call via BT HFP (D-Bus on the bt-call worker).

        Queued behind a dial that is still in flight, so it ends that call
        too (A8 "Rozłącz" or the steering-wheel button right after a tap).
        """
        log.info("HFP hangup request")
        self._hfp_active = False
        self._event_bus.publish("bt.hfp_active", False)
        self._event_bus.publish("bt.call_state", "idle")
        self._event_bus.publish("bt.call_info", {})
        self._event_bus.publish("audio.phone_call", False)
        if not HAS_DBUS or not self._submit_call("hangup"):
            self._schedule_call_reconcile()

    def _schedule_call_reconcile(self, delay: float = 3.0) -> None:
        """After a provisional publish, re-assert oFono's state if it differs.

        Only with a LIVE monitor (see OfonoCallTracker.live): without one the
        provisional state is all we have and stays.
        """
        tracker = self._call_tracker
        if tracker is None or not tracker.live:
            return
        timer = threading.Timer(delay, tracker.reconcile)
        timer.daemon = True
        timer.start()

    def _warn_ofono_once(self, key: str, detail: str) -> None:
        """One WARNING per reason: calls are the one thing that must not fail
        silently (these used to be debug lines nobody saw)."""
        if key in self._ofono_warned:
            return
        self._ofono_warned.add(key)
        log.warning("oFono: %s — rozmowy nie trafią do headunitu (calls stay on "
                    "the phone). Check `systemctl status ofono` and "
                    "tools/bcm-audio-diag.sh.", detail)

    def _ofono_voice_modems(self, bus: Any) -> list:
        """Object paths of oFono modems that have a VoiceCallManager."""
        import dbus
        manager = bus.get_object(OFONO_SERVICE, "/")
        modems = dbus.Interface(manager, "org.ofono.Manager").GetModems(timeout=5.0)
        found = [path for path, props in modems
                 if OFONO_VCM_IFACE in props.get("Interfaces", [])]
        if not found:
            self._warn_ofono_once("no_vcm", "no modem with VoiceCallManager "
                                  "(phone not connected over HFP?)")
        return found

    def _hfp_dial_dbus(self, number: str) -> Optional[str]:
        """Dial via ofono VoiceCallManager (bt-call worker, see _run_dial).

        Returns None when oFono accepted the call, else a DIAL_ERRORS code.
        """
        import dbus
        dial_sent = False
        try:
            bus = dbus.SystemBus()
            for path in self._ofono_voice_modems(bus):
                vcm = dbus.Interface(bus.get_object(OFONO_SERVICE, path), OFONO_VCM_IFACE)
                dial_sent = True
                vcm.Dial(number, "", timeout=_DIAL_TIMEOUT_S)
                # The number is in the "HFP dial request" line (masked
                # there for the 112 button's test number).
                log.info("HFP dial accepted by oFono")
                return None
            return "no_modem"
        except dbus.DBusException as e:
            name = e.get_dbus_name()
            self._warn_ofono_once("dbus", f"D-Bus error ({name})")
            status = self._event_bus.get_last("bt.phone_status")
            registration = status[0].get("registration") \
                if status is not None and isinstance(status[0], dict) else None
            return dial_error_of(name, registration, dial_sent=dial_sent)

    def _hfp_answer_dbus(self) -> None:
        """Answer via ofono: Answer() an incoming call, HoldAndAnswer() a waiting one.

        A second call during a call is "waiting" in oFono (shown as
        "incoming" by the UI); VoiceCall.Answer() refuses it, the manager's
        HoldAndAnswer() puts the current call on hold and takes the new one.
        """
        import dbus
        bus = dbus.SystemBus()
        try:
            for path in self._ofono_voice_modems(bus):
                vcm = dbus.Interface(bus.get_object(OFONO_SERVICE, path), OFONO_VCM_IFACE)
                calls = vcm.GetCalls(timeout=5.0)
                states = {str(call_path): str(props.get("State", ""))
                          for call_path, props in calls}
                for call_path, state in states.items():
                    if state == "incoming":
                        dbus.Interface(bus.get_object(OFONO_SERVICE, call_path),
                                       "org.ofono.VoiceCall").Answer(timeout=5.0)
                        log.info("HFP answered via ofono")
                        return
                if "waiting" in states.values():
                    vcm.HoldAndAnswer(timeout=5.0)
                    log.info("HFP: held the current call and answered the waiting one")
                    return
            log.info("HFP answer: no incoming call in oFono")
        except dbus.DBusException as e:
            self._warn_ofono_once("dbus", f"D-Bus error ({e.get_dbus_name()})")

    def _hfp_hangup_dbus(self) -> None:
        """Hangup via ofono VoiceCallManager.HangupAll() (bt-call worker).

        oFono answers InProgress while a Dial/Answer of its own is still
        pending (e.g. Dial() timed out on our side, the phone has not
        answered ATD yet): retried a few times, a second apart, instead of
        being dropped — otherwise the call goes out after the driver pressed
        hang-up.
        """
        import dbus
        for attempt in range(1, _HANGUP_TRIES + 1):
            try:
                bus = dbus.SystemBus()
                for path in self._ofono_voice_modems(bus):
                    vcm = dbus.Interface(bus.get_object(OFONO_SERVICE, path), OFONO_VCM_IFACE)
                    vcm.HangupAll(timeout=5.0)
                    log.info("HFP hangup via ofono")
                    return
                return
            except dbus.DBusException as e:
                name = e.get_dbus_name()
                if isinstance(name, str) and name.endswith(".InProgress") \
                        and attempt < _HANGUP_TRIES:
                    log.info("HFP hangup: oFono busy (%s) — retry %d/%d in %.0f s",
                             name, attempt, _HANGUP_TRIES - 1, _HANGUP_RETRY_S)
                    self._call_sleep(_HANGUP_RETRY_S)
                    continue
                self._warn_ofono_once("dbus", f"D-Bus error ({name})")
                return

    # --- oFono call monitor ---

    def _start_ofono_monitor(self) -> bool:
        """Follow calls from oFono on a GLib loop thread (like the AVRCP monitor).

        Signals: Manager.ModemAdded/ModemRemoved, Modem.PropertyChanged
        (Interfaces: VoiceCallManager appears when the phone's HFP link is
        up), VoiceCallManager.CallAdded/CallRemoved and VoiceCall
        .PropertyChanged. They feed :class:`OfonoCallTracker`, which
        publishes bt.call_state / bt.call_info / bt.call_incoming /
        bt.call_ended. The org.ofono owner is watched, so a restarted ofonod
        is re-read and a vanished one ends any call shown.

        Without dbus-python / GLib (tests, dev machines) or without oFono this
        degrades to a log line; the dashboard's provisional states still work.
        Returns True if the monitor thread was started.
        """
        if not HAS_DBUS:
            log.debug("D-Bus not available — oFono call monitor disabled")
            return False
        if self._call_tracker is not None:
            return True
        tracker = OfonoCallTracker(self._event_bus,
                                   name_resolver=self._contact_resolver.lookup)
        self._call_tracker = tracker

        def _seed(bus) -> None:
            import dbus
            try:
                manager = dbus.Interface(bus.get_object(OFONO_SERVICE, "/"),
                                         "org.ofono.Manager")
                modems = manager.GetModems(timeout=5.0)
            except Exception as e:
                tracker.reset()
                name = getattr(e, "get_dbus_name", lambda: "")() or type(e).__name__
                self._warn_ofono_once("not_running", f"service not reachable ({name})")
                return
            calls_by_modem = {}
            emergency = {}
            for path, props in modems:
                if OFONO_VCM_IFACE not in props.get("Interfaces", []):
                    continue
                try:
                    vcm = dbus.Interface(bus.get_object(OFONO_SERVICE, path), OFONO_VCM_IFACE)
                    calls_by_modem[str(path)] = vcm.GetCalls(timeout=5.0)
                    emergency[str(path)] = vcm.GetProperties(timeout=5.0).get("EmergencyNumbers")
                except Exception:
                    log.debug("oFono GetCalls/GetProperties(%s) failed", path, exc_info=True)
            tracker.seed(modems, calls_by_modem)
            for path, numbers in emergency.items():
                tracker.set_emergency_numbers(path, numbers)
            log.info("oFono call monitor: %d modem(s), %d with VoiceCallManager",
                     len(modems), len(calls_by_modem))

        def _monitor() -> None:
            try:
                import dbus
                import dbus.mainloop.glib
                from gi.repository import GLib

                dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
                bus = dbus.SystemBus()

                # bus_name=OFONO_SERVICE on every receiver: the default system
                # bus policy lets ANY local process emit signals, so without a
                # sender filter a local user could fake CallAdded and make the
                # dashboard announce a call / switch screens. dbus-python
                # resolves the well-known name to its current owner (and
                # follows it across ofonod restarts).

                def _guard(fn):
                    # A malformed signal must not kill the GLib thread.
                    def wrapped(*args, **kwargs):
                        try:
                            fn(*args, **kwargs)
                        except Exception:
                            log.debug("oFono signal handler failed", exc_info=True)
                    return wrapped

                bus.add_signal_receiver(
                    _guard(lambda path, props: tracker.modem_added(path, props)),
                    dbus_interface="org.ofono.Manager", signal_name="ModemAdded",
                    bus_name=OFONO_SERVICE)
                bus.add_signal_receiver(
                    _guard(lambda path: tracker.modem_removed(path)),
                    dbus_interface="org.ofono.Manager", signal_name="ModemRemoved",
                    bus_name=OFONO_SERVICE)
                bus.add_signal_receiver(
                    _guard(lambda name, value, path=None:
                           tracker.modem_property_changed(path, name, value)),
                    dbus_interface="org.ofono.Modem", signal_name="PropertyChanged",
                    path_keyword="path", bus_name=OFONO_SERVICE)
                bus.add_signal_receiver(
                    _guard(lambda path, props: tracker.call_added(path, props)),
                    dbus_interface=OFONO_VCM_IFACE, signal_name="CallAdded",
                    bus_name=OFONO_SERVICE)
                bus.add_signal_receiver(
                    _guard(lambda path: tracker.call_removed(path)),
                    dbus_interface=OFONO_VCM_IFACE, signal_name="CallRemoved",
                    bus_name=OFONO_SERVICE)
                # EmergencyNumbers changes (SIM/network list) — kept for the
                # /api/phone/dial emergency check (web_viewer).
                bus.add_signal_receiver(
                    _guard(lambda name, value, path=None:
                           tracker.vcm_property_changed(path, name, value)),
                    dbus_interface=OFONO_VCM_IFACE, signal_name="PropertyChanged",
                    path_keyword="path", bus_name=OFONO_SERVICE)
                bus.add_signal_receiver(
                    _guard(lambda name, value, path=None:
                           tracker.call_property_changed(path, name, value)),
                    dbus_interface="org.ofono.VoiceCall", signal_name="PropertyChanged",
                    path_keyword="path", bus_name=OFONO_SERVICE)

                def _owner_changed(owner) -> None:
                    if owner:
                        _seed(bus)
                    else:
                        tracker.reset()
                        self._warn_ofono_once("not_running", "service is not running")

                # Called at once with the current owner ('' = not running), so
                # this also does the initial seed.
                bus.watch_name_owner(OFONO_SERVICE, _guard(_owner_changed))
                tracker.live = True
                log.info("oFono call monitor started (D-Bus)")
                GLib.MainLoop().run()
                log.warning("oFono call monitor loop ended — incoming calls will "
                            "not show on the dashboard")
            except Exception as e:
                log.warning("oFono call monitor unavailable (%s) — incoming calls "
                            "will not show on the dashboard", e)
            finally:
                # Not fed any more: never let reconcile() "correct" a live
                # call to idle from this tracker's stale view.
                tracker.live = False

        self._event_bus.subscribe("bt.connected", self._on_bt_connected_ofono)
        threading.Thread(target=_monitor, daemon=True, name="bt-ofono-monitor").start()
        return True

    def _lookup_name(self, number: str) -> str:
        """Phonebook name for a dialled number, ``''`` if unknown. Never raises."""
        try:
            return sanitize_call_text(self._contact_resolver.lookup(number), _CALL_NAME_MAX)
        except Exception:
            log.debug("Caller ID lookup failed", exc_info=True)
            return ""

    def _on_contacts_changed(self, topic: str, value: Any, timestamp: float) -> None:
        """bt.contacts arrived: re-resolve the name of a call in progress."""
        tracker = self._call_tracker
        if tracker is None or tracker.state == "idle":
            return
        try:
            tracker.refresh()
        except Exception:
            log.debug("Caller ID refresh failed", exc_info=True)

    def _on_bt_connected_ofono(self, topic: str, value: Any, timestamp: float) -> None:
        """Phone connected: oFono should have a voice modem shortly after."""
        if not value or self._call_tracker is None:
            return
        timer = threading.Timer(20.0, self._check_ofono_modem)
        timer.daemon = True
        timer.start()

    def _check_ofono_modem(self) -> None:
        tracker = self._call_tracker
        if tracker is not None and tracker.live and self._connected_device \
                and not tracker.has_voice_modem():
            self._warn_ofono_once("no_vcm", "phone connected, but no modem with "
                                  "VoiceCallManager after 20 s")
        self._refresh_emergency_numbers()

    def _refresh_emergency_numbers(self) -> None:
        """Read EmergencyNumbers of the voice modems (timer thread, 20 s after
        the phone connected): oFono sends no PropertyChanged for the initial
        list of a modem that appears after the monitor's seed. Never raises.
        """
        tracker = self._call_tracker
        if tracker is None or not tracker.live or not HAS_DBUS:
            return
        try:
            import dbus
            bus = dbus.SystemBus()
            for path in tracker.voice_modems():
                vcm = dbus.Interface(bus.get_object(OFONO_SERVICE, path), OFONO_VCM_IFACE)
                tracker.set_emergency_numbers(
                    path, vcm.GetProperties(timeout=5.0).get("EmergencyNumbers"))
        except Exception:
            log.debug("oFono EmergencyNumbers refresh failed", exc_info=True)

    # --- AVRCP media metadata ---
    #
    # Track info for the A1 now-playing card comes ONLY from BlueZ
    # org.bluez.MediaPlayer1 (Track / Status / Position). Three paths feed
    # it, all through _apply_media_props():
    #   1. PropertiesChanged signals (D-Bus monitor thread) — instant;
    #   2. a re-read ~0.8 s and ~2 s after every play/pause/next/previous
    #      we send (the media keys kept working while the title froze: the
    #      commands are direct method calls, the title depends on signals);
    #   3. a slow poll from _monitor_loop (bluetooth.avrcp_poll_s, default
    #      5 s, 0 = off) in case signals are lost or delayed in the shared
    #      GLib context.

    _AVRCP_REFRESH_DELAYS_S = (0.8, 2.0)
    _AVRCP_POLL_DEFAULT_S = 5.0

    @staticmethod
    def _track_dict_from_props(track) -> dict:
        return {
            "title": str(track.get("Title", "")),
            "artist": str(track.get("Artist", "")),
            "album": str(track.get("Album", "")),
            "duration": int(track.get("Duration", 0)),
            "track_number": int(track.get("TrackNumber", 0)),
        }

    def _publish_media_track(self, track_info: dict) -> None:
        self._media_track = track_info
        self._event_bus.publish("bt.media.track", track_info)
        self._event_bus.publish("bt.media_title", track_info.get("title", ""))
        self._event_bus.publish("bt.media_artist", track_info.get("artist", ""))
        self._event_bus.publish("bt.media_album", track_info.get("album", ""))
        self._event_bus.publish("bt.media_duration", track_info.get("duration", 0))

    def _publish_media_status(self, status: str) -> None:
        self._media_status = status
        self._event_bus.publish("bt.media.status", status)
        self._event_bus.publish("bt.media_playing", status == "playing")

    def _publish_media_position(self, position: int) -> None:
        self._media_position = position
        self._event_bus.publish("bt.media.position", position)
        self._event_bus.publish("bt.media_position", position)

    def _apply_media_props(self, props, only_changes: bool = True) -> bool:
        """Publish MediaPlayer1 ``Track``/``Status``/``Position`` from *props*.

        ``only_changes`` (poll and re-read paths): skip values equal to what
        was last published, so a 5 s poll does not spam the event bus.
        Returns True when the track changed.
        """
        track_changed = False
        with self._media_lock:
            if "Track" in props:
                info = self._track_dict_from_props(props["Track"])
                if not only_changes or info != self._media_track:
                    track_changed = info != self._media_track
                    self._publish_media_track(info)
            if "Status" in props:
                status = str(props["Status"]).lower()
                if not only_changes or status != self._media_status:
                    self._publish_media_status(status)
            if "Position" in props:
                position = int(props["Position"])
                if not only_changes or position != self._media_position:
                    self._publish_media_position(position)
        return track_changed

    def _device_dbus_fragment(self) -> Optional[str]:
        """``/dev_AA_BB_..`` of the connected phone, None when unknown."""
        dev = self._connected_device
        addr = (dev or {}).get("address") if isinstance(dev, dict) else None
        if not addr:
            return None
        return "/dev_" + str(addr).upper().replace(":", "_")

    def _media_path_is_ours(self, path: Optional[str]) -> bool:
        """A MediaPlayer1 path belongs to the connected phone (or we cannot tell)."""
        frag = self._device_dbus_fragment()
        if not frag or not path:
            return True
        return frag in str(path)

    def _select_media_player(self, objects: dict):
        """Pick the MediaPlayer1 to follow from a GetManagedObjects() result.

        Order: the player the connected phone's ``MediaControl1.Player``
        names; the one we followed before; any player of the connected phone;
        any player at all (no connected device known). Returns
        ``(path, props)`` or ``(None, None)``.
        """
        players = {str(p): ifaces["org.bluez.MediaPlayer1"]
                   for p, ifaces in objects.items()
                   if "org.bluez.MediaPlayer1" in ifaces}
        if not players:
            return None, None
        frag = self._device_dbus_fragment()
        ours = {p: v for p, v in players.items() if not frag or frag in p}
        if frag:
            for p, ifaces in objects.items():
                mc = ifaces.get("org.bluez.MediaControl1")
                if mc and str(p).endswith(frag):
                    named = str(mc.get("Player", "") or "")
                    if named in ours:
                        return named, ours[named]
        if self._media_player_path in ours:
            return self._media_player_path, ours[self._media_player_path]
        pool = ours or players
        path = sorted(pool)[0]
        return path, pool[path]

    def _refresh_media_from_bus(self, reason: str = "poll") -> None:
        """Read the followed MediaPlayer1 once and publish what changed.

        Never raises (runs on the monitor thread and on timer threads).
        """
        if not HAS_DBUS:
            return
        try:
            import dbus
            bus = dbus.SystemBus()
            om = dbus.Interface(
                bus.get_object("org.bluez", "/"),
                "org.freedesktop.DBus.ObjectManager",
            )
            path, props = self._select_media_player(om.GetManagedObjects(timeout=5.0))
            if path is None:
                return
            self._media_player_path = path
            if self._apply_media_props(props):
                info = self._media_track
                log.info("BT AVRCP track (%s): %s - %s",
                         reason, info.get("artist", ""), info.get("title", ""))
        except Exception:
            log.debug("BT AVRCP refresh (%s) failed", reason, exc_info=True)

    # --- Phone media volume (AVRCP absolute volume) ---
    #
    # The phone's media slider is BlueZ org.bluez.MediaTransport1.Volume
    # (uint16 0..127) on the A2DP transport. It used to be PipeWire's
    # hardware volume of the bluez_input node; 52-bcm-bt-volume.conf turns
    # that off (the stream enters at full level), and the slider is
    # forwarded here as ``bt.phone_volume`` {volume, address, initial} —
    # VolumeController maps it onto the master volume. One way only: BCM
    # never writes Volume back to the phone.

    _PHONE_VOLUME_MAX = 127
    _A2DP_TRANSPORT_UUIDS = (A2DP_SINK_UUID, "0000110a-0000-1000-8000-00805f9b34fb")
    _PHONE_VOL_PATHS_MAX = 16

    def _on_transport_volume(self, path: Any, volume: Any, uuid: Any = None) -> None:
        """Publish ``bt.phone_volume`` for a MediaTransport1 Volume value.

        ``initial`` is True for the first value seen on a transport (the
        level at connect). Repeated identical values are not published.
        Never raises (called from D-Bus signal handlers).
        """
        try:
            if uuid is not None and str(uuid).lower() not in self._A2DP_TRANSPORT_UUIDS:
                return                              # not A2DP (e.g. LE Audio)
            if not path or not self._media_path_is_ours(path):
                return                              # another device's transport
            if isinstance(volume, bool):
                return
            value = int(volume)
            if not 0 <= value <= self._PHONE_VOLUME_MAX:
                return
            path = str(path)
            with self._phone_vol_lock:
                initial = path not in self._phone_vol_last
                if not initial and self._phone_vol_last[path] == value:
                    return
                if initial and len(self._phone_vol_last) >= self._PHONE_VOL_PATHS_MAX:
                    self._phone_vol_last.clear()    # old transports, long gone
                self._phone_vol_last[path] = value
            dev_path = path.split("/fd")[0].split("/sep")[0]
            payload = {"volume": value, "address": _device_path_to_addr(dev_path),
                       "initial": initial}
            log.info("BT phone volume %d/127%s", value, " (connect)" if initial else "")
            self._event_bus.publish("bt.phone_volume", payload)
        except Exception:
            log.debug("BT phone volume handler failed", exc_info=True)

    def _seed_transport_volume(self, objects: Any) -> None:
        """Read Volume of every A2DP MediaTransport1 in a GetManagedObjects()
        result (a phone already connected when the monitor starts)."""
        try:
            for path, ifaces in objects.items():
                props = ifaces.get("org.bluez.MediaTransport1")
                if props and "Volume" in props:
                    self._on_transport_volume(path, props["Volume"], props.get("UUID"))
        except Exception:
            log.debug("BT phone volume seed failed", exc_info=True)

    def _refresh_transport_volume(self) -> None:
        """GetManagedObjects() + _seed_transport_volume(). Never raises."""
        if not HAS_DBUS:
            return
        try:
            import dbus
            bus = dbus.SystemBus()
            om = dbus.Interface(
                bus.get_object("org.bluez", "/"),
                "org.freedesktop.DBus.ObjectManager",
            )
            self._seed_transport_volume(om.GetManagedObjects(timeout=5.0))
        except Exception:
            log.debug("BT phone volume read failed", exc_info=True)

    def _media_poll_interval(self) -> float:
        """``bluetooth.avrcp_poll_s`` in seconds; 0 turns the poll off."""
        try:
            value = self._config.get("bluetooth.avrcp_poll_s",
                                     self._AVRCP_POLL_DEFAULT_S)
            value = float(self._AVRCP_POLL_DEFAULT_S if value is None else value)
        except (TypeError, ValueError):
            return self._AVRCP_POLL_DEFAULT_S
        return max(0.0, value)

    def _maybe_poll_media_player(self) -> None:
        """Rate-limited poll of the track (called each _monitor_loop tick
        while a phone is connected)."""
        interval = self._media_poll_interval()
        if interval <= 0 or not HAS_DBUS:
            return
        now = time.monotonic()
        if now - self._media_poll_last < interval:
            return
        self._media_poll_last = now
        self._refresh_media_from_bus("poll")

    def _schedule_media_refresh(self) -> None:
        """Re-read the track shortly after a transport command we sent."""
        for delay in self._AVRCP_REFRESH_DELAYS_S:
            timer = threading.Timer(delay, self._refresh_media_from_bus,
                                    args=("command",))
            timer.daemon = True
            timer.start()

    def _start_media_monitor(self) -> None:
        """Start monitoring AVRCP media metadata via D-Bus.

        Watches org.bluez.MediaPlayer1 properties for track info and
        playback status changes. Publishes:

          * ``bt.media.track`` (full dict for renderer.py)
          * ``bt.media_title`` / ``bt.media_artist`` / ``bt.media_album``
            / ``bt.media_duration`` / ``bt.media_playing`` / ``bt.media_position``
            (flat keys read by web_viewer.py — without these the A1
            now-playing card never receives anything)

        Also seeds the topics from the MediaPlayer1 that already exists
        when the monitor starts. ``PropertiesChanged`` only fires on
        deltas, so a phone that's already streaming when BCM connects
        would otherwise leave the card empty until the next track.
        """
        if not HAS_DBUS:
            log.debug("D-Bus not available — AVRCP media monitor disabled")
            return

        def _seed() -> None:
            self._refresh_media_from_bus("seed")
            self._refresh_transport_volume()

        def _media_monitor():
            try:
                import dbus
                import dbus.mainloop.glib
                from gi.repository import GLib

                dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
                bus = dbus.SystemBus()

                def _on_properties_changed(interface, changed, invalidated,
                                           path=None):
                    if interface == "org.bluez.MediaTransport1":
                        # Phone media slider (never raises).
                        if "Volume" in changed:
                            self._on_transport_volume(path, changed["Volume"])
                        return
                    if interface != "org.bluez.MediaPlayer1":
                        return
                    # Another device's player (e.g. a second phone still
                    # linked) must not overwrite the connected phone's track.
                    if not self._media_path_is_ours(path):
                        return
                    try:
                        if "Track" in changed and path:
                            # The player that reports a new track is the one
                            # in use: send the media keys there too.
                            self._media_player_path = str(path)
                        self._apply_media_props(changed, only_changes=False)
                        if "Track" in changed:
                            info = self._media_track
                            log.info("BT AVRCP track: %s - %s",
                                     info.get("artist", ""), info.get("title", ""))
                    except Exception:
                        # A malformed signal must not kill the GLib thread.
                        log.debug("BT AVRCP signal handler failed", exc_info=True)

                bus.add_signal_receiver(
                    _on_properties_changed,
                    dbus_interface="org.freedesktop.DBus.Properties",
                    signal_name="PropertiesChanged",
                    path_keyword="path",
                )
                # New MediaPlayer1 objects appear via InterfacesAdded after
                # a phone connects; re-seed when that fires so we don't
                # have to wait for the next Track delta.
                def _on_interfaces_added(_path, ifaces):
                    try:
                        if "org.bluez.MediaPlayer1" in ifaces:
                            _seed()
                        # A new A2DP transport (phone connected): its
                        # Volume is the slider level at connect.
                        tprops = ifaces.get("org.bluez.MediaTransport1")
                        if tprops and "Volume" in tprops:
                            self._on_transport_volume(
                                _path, tprops["Volume"], tprops.get("UUID"))
                    except Exception:
                        log.debug("BT InterfacesAdded handler failed",
                                  exc_info=True)

                bus.add_signal_receiver(
                    _on_interfaces_added,
                    dbus_interface="org.freedesktop.DBus.ObjectManager",
                    signal_name="InterfacesAdded",
                )

                _seed()
                log.info("BT AVRCP media monitor started (D-Bus)")

                loop = GLib.MainLoop()
                loop.run()
                log.warning("BT AVRCP media monitor loop ended — track info "
                            "only via polling")
            except Exception:
                # Was DEBUG: a dead monitor went unnoticed while the media
                # keys (direct method calls) kept working.
                log.warning("BT AVRCP media monitor failed — track info only "
                            "via polling", exc_info=True)

        t = threading.Thread(target=_media_monitor, daemon=True,
                             name="bt-avrcp-monitor")
        t.start()

    # --- AVRCP media transport control (play/pause/next/previous) ---

    def _init_media_commands(self) -> None:
        """Subscribe to media transport commands from the dashboard.

        The theme media cards (A1 now-playing) post play/pause/skip to
        ``/api/media/<action>`` which the web viewer republishes on the
        ``bt.cmd.media`` topic. Without this handler those buttons fire
        an event nobody listens to — exactly why they were dead.
        """
        self._event_bus.subscribe("bt.cmd.media", self._on_cmd_media)
        # Always for the phone, whoever owns the media keys.
        self._event_bus.subscribe(now_playing.TOPIC_PHONE_CMD, self._on_cmd_media_phone)
        log.info("AVRCP media command handlers registered")

    def _on_cmd_media(self, topic: str, value: Any, timestamp: float) -> None:
        # While BCM itself plays (the local MP3 player or the jw.org video,
        # src/multimedia/now_playing.py), that player takes the media keys.
        if now_playing.source(self._event_bus.get_last) != now_playing.SOURCE_PHONE:
            return
        self._avrcp_control(str(value).strip().lower())

    def _on_cmd_media_phone(self, topic: str, value: Any, timestamp: float) -> None:
        """BCM's own player starts: silence the phone (AVRCP pause)."""
        self._avrcp_control(str(value).strip().lower())

    def _avrcp_control(self, action: str) -> None:
        """Send an AVRCP transport command to the connected phone.

        Drives the phone's media player over the BlueZ
        ``org.bluez.MediaPlayer1`` interface (the player chosen by
        _select_media_player). ``playpause`` resolves to Play or Pause from
        the last status we saw. After a successful command the track is
        re-read twice (see _schedule_media_refresh) so the A1 title follows
        the skip even when no PropertiesChanged signal arrives.
        """
        if not HAS_DBUS:
            log.debug("AVRCP control unavailable — dbus-python missing")
            return
        if action == "playpause":
            action = ("pause" if getattr(self, "_media_status", "") == "playing"
                      else "play")
        method = {"play": "Play", "pause": "Pause",
                  "next": "Next", "previous": "Previous"}.get(action)
        if not method:
            log.debug("AVRCP: ignoring unknown action %r", action)
            return
        try:
            import dbus
            bus = dbus.SystemBus()
            om = dbus.Interface(
                bus.get_object("org.bluez", "/"),
                "org.freedesktop.DBus.ObjectManager",
            )
            # timeout= caps each call so a wedged BlueZ can't hang this
            # thread (dbus-python blocks indefinitely without it).
            path, _props = self._select_media_player(om.GetManagedObjects(timeout=5.0))
            if path is None:
                log.warning("AVRCP %s: no MediaPlayer1 found — is a phone "
                            "connected and an app in the foreground?", method)
                return
            player = dbus.Interface(
                bus.get_object("org.bluez", path),
                "org.bluez.MediaPlayer1",
            )
            getattr(player, method)(timeout=5.0)
            self._media_player_path = path
            log.info("AVRCP %s → %s", method, path)
        except Exception as e:
            log.warning("AVRCP %s failed: %s", method, e)
            return
        self._schedule_media_refresh()

    @property
    def media_track(self) -> dict:
        """Current AVRCP track metadata."""
        return getattr(self, "_media_track", {})

    @property
    def media_status(self) -> str:
        """Current AVRCP playback status (playing/paused/stopped)."""
        return getattr(self, "_media_status", "stopped")

    # --- HFP call handling ---

    def _publish_if_changed(self, topic: str, value: Any) -> None:
        """Publish unless the topic already holds ``value`` (no duplicate
        ducking toggles when several call events say the same thing)."""
        last = self._event_bus.get_last(topic)
        if last is None or last[0] != value:
            self._event_bus.publish(topic, value)

    def _on_call_state(self, topic: str, value: Any, timestamp: float) -> None:
        """Keep _hfp_active / bt.hfp_active / audio.phone_call in step with
        bt.call_state: incoming, ringing (also a call dialled on the phone)
        and active are "on", idle is "off". A reconcile that puts oFono's
        idle back after a failed answer therefore also un-ducks the music.
        """
        if not isinstance(value, str):
            return
        active = value != "idle"
        self._hfp_active = active
        self._publish_if_changed("bt.hfp_active", active)
        self._publish_if_changed("audio.phone_call", active)

    def _on_call_incoming(self, topic: str, value: Any, timestamp: float) -> None:
        self._hfp_active = True
        self._publish_if_changed("bt.hfp_active", True)
        self._publish_if_changed("audio.phone_call", True)
        log.info("HFP call active")

    def _on_call_ended(self, topic: str, value: Any, timestamp: float) -> None:
        self._hfp_active = False
        self._publish_if_changed("bt.hfp_active", False)
        self._publish_if_changed("audio.phone_call", False)
        log.info("HFP call ended")


class DemoMediaGenerator:
    """Simulates BT AVRCP media track cycling for x86 demo mode.

    Publishes bt.media.track, bt.media.status, and bt.media.position
    to the event bus, cycling through a playlist of Italian/themed tracks.
    """

    DEMO_PLAYLIST = [
        {"title": "Vivere la Vita", "artist": "Alessandro", "album": "Dolce Vita", "duration": 234000},
        {"title": "Nightcall (Drive OST)", "artist": "Kavinsky", "album": "OutRun", "duration": 258000},
        {"title": "Interstellar Overdrive", "artist": "The Psychedelic Sounds", "album": "Space Rock", "duration": 312000},
        {"title": "Nessun Dorma", "artist": "Pavarotti", "album": "Turandot", "duration": 198000},
        {"title": "La Gazza Ladra", "artist": "Rossini", "album": "Overtures", "duration": 276000},
    ]

    def __init__(self, event_bus: EventBus):
        self._bus = event_bus
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._track_index = 0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="demo-media")
        self._thread.start()
        log.info("DemoMediaGenerator started (%d tracks)", len(self.DEMO_PLAYLIST))

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        # Publish initial "playing" status — flat key is what web_viewer reads
        self._bus.publish("bt.media.status", "playing")
        self._bus.publish("bt.media_playing", True)
        position = 0

        while self._running:
            track = self.DEMO_PLAYLIST[self._track_index]
            track_info = {
                "title": track["title"],
                "artist": track["artist"],
                "album": track["album"],
                "duration": track["duration"],
                "track_number": self._track_index + 1,
            }
            self._bus.publish("bt.media.track", track_info)
            self._bus.publish("bt.media_title", track_info["title"])
            self._bus.publish("bt.media_artist", track_info["artist"])
            self._bus.publish("bt.media_album", track_info["album"])
            self._bus.publish("bt.media_duration", track_info["duration"])

            # Simulate playback — advance position every second
            duration_s = track["duration"] // 1000
            position = 0
            while self._running and position < duration_s:
                self._bus.publish("bt.media.position", position * 1000)
                self._bus.publish("bt.media_position", position * 1000)
                time.sleep(1)
                position += 1

            # Move to next track
            self._track_index = (self._track_index + 1) % len(self.DEMO_PLAYLIST)
