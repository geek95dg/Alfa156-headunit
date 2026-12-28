"""YAML configuration loader with platform auto-detection.

Configuration is assembled from layers, lowest priority first:

1. **Base YAML** (``--config``, e.g. ``config/bcm_config_test.yaml``) —
   tracked in git and *never written* by BCM. Keeping it pristine is what
   lets ``git pull`` update the car without merge conflicts, and keeps the
   comments in it.
2. **Local overlay** (``local_path``, normally ``config/local.yaml``) —
   git-ignored, written by :meth:`BCMConfig.save` as the *difference*
   against the base (atomically, mode 0600). Runtime choices made in the UI
   (theme, module toggles, last Bluetooth device …) end up here. The header
   records the base file name; under a different base the overlay is still
   applied but never rewritten (see ``BCMConfig._check_overlay_base``).
3. **Secrets from the environment** (:data:`SECRET_ENV_MAP`) — on the car
   systemd loads them from ``/etc/bcm/bcm.env``; on a laptop a repo-level
   ``.env`` works too (the real environment wins). They are never written
   to the overlay, so an API key cannot leak into a file by accident.
4. **Platform resolution** (``system.platform``) — never persisted either.

Backwards compatibility: ``BCMConfig()`` / ``BCMConfig(platform_override=...)``
/ ``BCMConfig(config_path=...)`` behave as before — without ``local_path``
there is no overlay and without ``env``/``dotenv_path`` no secrets are
injected. The only behavioural change for such callers is that ``save()``
no longer rewrites the base file (it logs and returns ``False``).
"""

from __future__ import annotations

import copy
import os
import platform
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import yaml

from src.core.fsutil import (
    atomic_write_bytes,
    atomic_write_text,
    cleanup_stale_tmp,
    fsync_dir,
)
from src.core.logger import get_logger

log = get_logger("config")

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "bcm_config.yaml"

#: Default file name of the local overlay, placed next to the base YAML.
LOCAL_CONFIG_NAME = "local.yaml"

#: Secret config values and the environment variables that provide them.
#: Only non-empty values are applied. A value coming from the environment is
#: never written to the local overlay (env stays the single source).
SECRET_ENV_MAP: dict[str, str] = {
    "weather.api_key": "BCM_OWM_API_KEY",
    "travel.openrouteservice_key": "BCM_ORS_API_KEY",
    "travel.tomtom_key": "BCM_TOMTOM_API_KEY",
    "wifi.password": "BCM_WIFI_PASSWORD",
    "wifi.alfa_net.password": "BCM_ALFA_NET_PASSWORD",
    # HMAC secret shared with the Termux agent on the car phone
    # (src/network/car_phone_agent.py) — env only, never local.yaml.
    "network.car_phone.agent.secret": "BCM_CAR_PHONE_AGENT_SECRET",
    # Traccar device id (docs/TRACCAR_SERWER.md §5) — the only protection of
    # the OsmAnd protocol, so env only; the agent gets it through the signed
    # config push (src/network/traccar.py).
    "traccar.device_id": "BCM_TRACCAR_DEVICE_ID",
    # Azure Neural voice for the spoken announcements (src/audio/tts.py).
    "voice_announce.azure.key": "BCM_AZURE_TTS_KEY",
    # Free conversation with the voice assistant (src/assistant/gemini.py).
    "voice_assistant.gemini.key": "BCM_GEMINI_API_KEY",
    # Web search of the voice assistant (src/assistant/chat.py).
    "voice_assistant.web_search.key": "BCM_TAVILY_API_KEY",
}

#: Secrets whose absence silently disables a feature — main.py logs ONE
#: warning per missing one at start (name only), so "weather shows demo
#: data" can be traced to the key in the journal. Wi-Fi passwords are not
#: here: an empty one has its own, louder handling in wifi_ap.
EXPECTED_SECRETS: dict[str, str] = {
    "weather.api_key": "pogoda (OpenWeatherMap) pokaże dane przykładowe",
    "travel.openrouteservice_key": "planer trasy liczy tylko linię prostą",
    "travel.tomtom_key": "planer trasy bez utrudnień drogowych",
    "network.car_phone.agent.secret": "agent w telefonie (SMS, alarm) nie zadziała",
    "traccar.device_id": "telefon nie wyśle pozycji auta na serwer Traccar",
    "voice_announce.azure.key": "komunikaty głosowe mówi Piper zamiast głosu Azure",
}


#: The module (``modules.<name>``) that uses each EXPECTED_SECRETS key. A
#: missing key of a module that is off is not worth a warning — it would
#: only be noise in the journalctl check the docs (§10.1) tell the driver
#: to run.
SECRET_MODULES: dict[str, str] = {
    "weather.api_key": "weather",
    "travel.openrouteservice_key": "route_planner",
    "travel.tomtom_key": "route_planner",
    "network.car_phone.agent.secret": "car_phone_agent",
    "traccar.device_id": "traccar",
    "voice_announce.azure.key": "voice_announce",
}


def missing_secrets(config: Any, only_enabled: bool = False) -> list[tuple[str, str, str]]:
    """``[(env var, dot-path, consequence)]`` for each EXPECTED_SECRETS entry
    with no non-blank value in ``config`` (env or YAML). Names only.
    ``only_enabled``: skip keys whose module (SECRET_MODULES) is off."""
    out = []
    for dotpath, why in EXPECTED_SECRETS.items():
        if only_enabled:
            # Lazy import: modules_catalog is a leaf module, but config.py
            # is imported by nearly everything — keep its import list flat.
            from src.core.modules_catalog import is_enabled
            module = SECRET_MODULES.get(dotpath)
            if module and is_enabled(config, module) is not True:
                continue
        value = config.get(dotpath)
        if not (isinstance(value, str) and value.strip()):
            out.append((SECRET_ENV_MAP[dotpath], dotpath, why))
    return out


#: Dot-paths that are never persisted, whatever their value.
NEVER_PERSIST_PATHS = frozenset({"system.platform"})

#: Any key (at any depth) whose name ends with this suffix is runtime state
#: (e.g. ``wifi.password_runtime`` — the Wi-Fi Direct PSK regenerated for
#: every P2P group) and is never persisted.
RUNTIME_SUFFIX = "_runtime"

#: First line of every overlay BCM writes.
LOCAL_HEADER = "# Generated by BCM — do not commit\n"

#: Second header line: the base YAML the overlay is a difference against.
#: The overlay sits next to its base, so bcm_config.yaml, bcm_config_test.yaml
#: and the rollback target bcm_config_temp.yaml all share config/local.yaml.
#: Saving it against a *different* base than it was written for would drop
#: every override that happens to equal that base — rolling back and forth
#: would then silently lose settings. See BCMConfig._check_overlay_base.
BASE_MARKER = "# base: "

#: The overlay can hold the Wi-Fi password and the paired phone's address.
LOCAL_FILE_MODE = 0o600

#: Planned base changes: new base file name → the older bases an overlay may
#: still be written for. An overlay from one of them is frozen like any other
#: base mismatch (see BCMConfig._check_overlay_base), but instead of the
#: generic hint the log, bcm-harden.sh and Settings → Moduły give the exact
#: tools/migrate_local_config.py command. The reverse direction (the car
#: rolled back to an old base through BCM_CONFIG) is deliberately missing:
#: a rollback is temporary and must not invite a migration.
FORWARD_BASES: dict[str, tuple[str, ...]] = {
    "bcm_config.yaml": ("bcm_config_test.yaml", "bcm_config_temp.yaml"),
}

#: How many ``local.yaml.broken-<ts>`` copies are kept for post-mortem.
BROKEN_KEEP = 3

_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# Conservative on purpose: the name goes into a YAML comment line, so
# anything that could end the line or the comment is not recorded at all.
_BASE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_BASE_LINE_RE = re.compile(r"^# base: ([A-Za-z0-9._-]{1,128})\s*$")
_EXPORT_RE = re.compile(r"^export\s+")
_MISSING = object()


# ── Platform detection ────────────────────────────────────────────────────

def _detect_platform() -> str:
    """Detect whether we're running on x86, Orange Pi 5 Pro/Plus, or OPi PC.

    Detection order:
      1. armv7l with Allwinner H3 → opi_pc (Orange Pi PC 1.2, bench rig)
      2. aarch64 (RK3588 / RK3588S / etc.) → opi (Orange Pi 5 Pro / 5 Plus,
         production)
      3. Fallback → x86 (development / simulation)
    """
    machine = platform.machine().lower()
    if machine in ("aarch64", "armv7l", "armv8l"):
        # Distinguish OPi PC (H3, armv7l) from OPi 5 Pro / 5 Plus (aarch64)
        if machine == "armv7l" and _is_allwinner_h3():
            return "opi_pc"
        return "opi"
    return "x86"


def _is_allwinner_h3() -> bool:
    """Check if running on Allwinner H3 SoC (Orange Pi PC / PC Plus / One)."""
    try:
        dt_model = Path("/proc/device-tree/model")
        if dt_model.exists():
            model = dt_model.read_text().lower()
            if "orange pi pc" in model or "sun8i-h3" in model:
                return True
        # Fallback: check /proc/cpuinfo for sun8i
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            text = cpuinfo.read_text().lower()
            if "sun8i" in text or "allwinner" in text:
                return True
    except Exception:
        pass
    return False


# ── Pure helpers (shared with tools/migrate_local_config.py) ──────────────

def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base, returning a new dict.

    Dicts merge key by key; any other value (lists included) is replaced
    as a whole.
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def get_path(data: Mapping, dotpath: str, default: Any = None) -> Any:
    """Read ``a.b.c`` from nested dicts; ``default`` when any part is missing."""
    node: Any = data
    for key in dotpath.split("."):
        if isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return default
    return node


def set_path(data: dict, dotpath: str, value: Any) -> None:
    """Write ``a.b.c`` into nested dicts, creating (or replacing non-dict)
    intermediate nodes."""
    keys = dotpath.split(".")
    node = data
    for key in keys[:-1]:
        if key not in node or not isinstance(node[key], dict):
            node[key] = {}
        node = node[key]
    node[keys[-1]] = value


def compute_overlay(base: Mapping, current: Mapping) -> dict:
    """Return the part of ``current`` that differs from ``base``.

    Dicts are compared key by key (recursively); lists and scalars by
    equality, so a changed list is stored whole — exactly what
    :func:`_deep_merge` replaces on load. Keys missing from ``base`` are
    included. Keys *removed* from ``current`` cannot be expressed by an
    overlay and are ignored (the base value comes back on the next load).
    """
    out: dict = {}
    for key, value in current.items():
        if key not in base:
            out[key] = copy.deepcopy(value)
            continue
        base_value = base[key]
        if isinstance(value, dict) and isinstance(base_value, dict):
            sub = compute_overlay(base_value, value)
            if sub:
                out[key] = sub
        elif value != base_value:
            out[key] = copy.deepcopy(value)
    return out


def is_never_persisted(dotpath: str, secret_paths=()) -> bool:
    """True for config paths that must never be written to the overlay.

    That is ``system.platform`` (resolved at start-up), any key whose last
    segment ends with ``_runtime`` (live Wi-Fi Direct credentials and the
    like) and every path in ``secret_paths`` (values provided by env).
    """
    if dotpath in NEVER_PERSIST_PATHS or dotpath in secret_paths:
        return True
    return dotpath.rsplit(".", 1)[-1].endswith(RUNTIME_SUFFIX)


def prune_overlay(overlay: Mapping, secret_paths=(), _prefix: str = "") -> tuple[dict, list[str]]:
    """Remove never-persisted entries from ``overlay``.

    Returns ``(pruned_copy, dropped_dotpaths)``. A dict that becomes empty
    only because its children were dropped is removed too; a dict that was
    empty to begin with is kept.
    """
    out: dict = {}
    dropped: list[str] = []
    for key, value in overlay.items():
        dotpath = f"{_prefix}{key}"
        if is_never_persisted(dotpath, secret_paths):
            dropped.append(dotpath)
            continue
        if isinstance(value, dict):
            sub, sub_dropped = prune_overlay(value, secret_paths, f"{dotpath}.")
            dropped.extend(sub_dropped)
            if sub or not value:
                out[key] = sub
        else:
            out[key] = copy.deepcopy(value)
    return out, dropped


def iter_leaves(data: Mapping, _prefix: str = "") -> Iterator[tuple[str, Any]]:
    """Yield ``(dotpath, value)`` for every non-dict value (and empty dict)."""
    for key, value in data.items():
        dotpath = f"{_prefix}{key}"
        if isinstance(value, dict) and value:
            yield from iter_leaves(value, f"{dotpath}.")
        else:
            yield dotpath, value


def count_leaves(data: Mapping) -> int:
    """Number of individual overridden values in an overlay."""
    return sum(1 for _ in iter_leaves(data))


def to_plain(obj: Any) -> Any:
    """Normalise to what YAML round-trips: tuples become lists, recursively."""
    if isinstance(obj, dict):
        return {k: to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_plain(v) for v in obj]
    return obj


def render_overlay(overlay: Mapping, base_name: Optional[str] = None) -> str:
    """Serialise an overlay exactly the way :meth:`BCMConfig.save` writes it.

    Sorted keys make the output deterministic, so an unchanged overlay
    renders to identical text. ``base_name`` (file name of the base YAML)
    is recorded as a ``# base:`` header line when it is a plain file name.
    """
    header = LOCAL_HEADER
    if base_name and _BASE_NAME_RE.match(base_name):
        header += f"{BASE_MARKER}{base_name}\n"
    body = yaml.safe_dump(to_plain(dict(overlay)), sort_keys=True,
                          allow_unicode=True, default_flow_style=False)
    return header + body


def overlay_base_name(raw: bytes) -> Optional[str]:
    """Base file name recorded in an overlay's ``# base:`` header, or None.

    Only the leading comment block is looked at, so a ``# base:`` comment
    further down in a hand-edited file is not mistaken for the header.
    """
    for line in raw.decode("utf-8", "replace").splitlines():
        if not line.startswith("#"):
            break
        match = _BASE_LINE_RE.match(line)
        if match:
            return match.group(1)
    return None


def parse_dotenv(text: str) -> dict[str, str]:
    """Parse a ``.env`` / systemd ``EnvironmentFile`` style file.

    Supported, deliberately minimal (the same file must mean the same thing
    to systemd and to this parser): ``KEY=VALUE`` lines, whole-line comments
    starting with ``#`` or ``;``, an optional ``export `` prefix and an
    optional pair of matching single or double quotes around the value.
    There is no interpolation, no escape processing and no inline comment —
    ``KEY=abc # x`` yields ``abc # x``. Malformed lines are skipped.
    """
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        line = _EXPORT_RE.sub("", line, count=1)
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        if not _ENV_NAME_RE.match(key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        result[key] = value
    return result


def _join_repeated_blocks(node: Any, joined: list[str], prefix: str = "") -> None:
    """Join blocks written twice under the same key of a composed YAML node.

    Plain YAML keeps only the last one, so pasting ``modules: {...}`` at the
    end of local.yaml silently dropped every module toggle saved above it.
    Repeated single values keep the YAML rule: the last one wins."""
    if not isinstance(node, yaml.MappingNode):
        return
    blocks: dict[str, yaml.MappingNode] = {}
    pairs = []
    for key, value in node.value:
        name = key.value if isinstance(key, yaml.ScalarNode) else None
        if name is not None and isinstance(value, yaml.MappingNode):
            first = blocks.get(name)
            if first is not None and first is not value:
                first.value.extend(value.value)
                joined.append(prefix + name)
                continue
            blocks[name] = value
        pairs.append((key, value))
    node.value = pairs
    for name, block in blocks.items():
        _join_repeated_blocks(block, joined, f"{prefix}{name}.")


def _load_overlay_yaml(text: str) -> tuple[Any, list[str]]:
    """``yaml.safe_load`` that joins repeated blocks → (data, their keys)."""
    loader = yaml.SafeLoader(text)
    try:
        node = loader.get_single_node()
        if node is None:
            return None, []
        joined: list[str] = []
        _join_repeated_blocks(node, joined)
        return loader.construct_document(node), joined
    finally:
        loader.dispose()


def _read_overlay_file(path: Path) -> tuple[str, Optional[dict], str, bytes]:
    """Read and validate an overlay file.

    Returns ``(status, data, reason, raw)`` where status is ``"ok"``,
    ``"broken"`` (empty, not YAML, not a mapping, not UTF-8) or
    ``"unreadable"`` (I/O error — the content itself may be fine). With
    ``"ok"`` a non-empty reason is a remark: blocks written twice, joined.

    "Empty" means what a power cut or truncation leaves behind: zero bytes,
    only whitespace, or NUL-filled blocks. A file that holds only comments
    (every override commented out by hand — the natural way to drop them)
    is a valid, *empty* overlay: treating it as broken would quarantine it
    and resurrect the older ``.bak`` behind the user's back.
    """
    try:
        raw = path.read_bytes()
    except OSError as e:
        return "unreadable", None, str(e), b""
    try:
        data, joined = _load_overlay_yaml(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return "broken", None, "not valid UTF-8", raw
    except yaml.YAMLError as e:
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        return "broken", None, f"YAML error: {first}", raw
    if data is None:
        if not raw.strip() or b"\0" in raw:
            return "broken", None, "empty file", raw
        return "ok", {}, "", raw      # comments only (or an explicit `~`)
    if not isinstance(data, dict):
        return "broken", None, f"top level is a {type(data).__name__}, not a mapping", raw
    remark = f"blocks written twice, joined: {', '.join(joined)}" if joined else ""
    return "ok", data, remark, raw


# Public names for the helpers shared with tools/migrate_local_config.py.
deep_merge = _deep_merge
read_overlay_file = _read_overlay_file


def resolve_base_path(config_path: Optional[str] = None,
                      platform_override: Optional[str] = None) -> Path:
    """Path of the base YAML that :class:`BCMConfig` would load."""
    if config_path:
        return Path(config_path)
    return BCMConfig._pick_default_config(platform_override)


def default_local_path(base_path: Path) -> Path:
    """Default overlay location: ``local.yaml`` next to the base YAML."""
    return Path(base_path).parent / LOCAL_CONFIG_NAME


def migration_command(local_path: Path, base_path: Path, recorded: str = "") -> str:
    """The dry-run command that rewrites ``local_path`` for ``base_path``.

    Paths inside the repository are given relative to it (the docs and
    bcm-harden.sh print the same ``cd /opt/bcm && …`` form); anything else
    stays absolute. Only file paths go in — never a value from the overlay.

    ``recorded`` = the overlay's ``# base:``. For ``bcm_config_temp.yaml``
    the source is the temp FILE (``--merge-existing`` keeps the overlay):
    the car's real settings (USB sink …) sit in the temp file itself and an
    overlay-only migration — which never reads the old base — drops them.
    """
    repo = DEFAULT_CONFIG_PATH.parent.parent

    def rel(p: Path) -> str:
        p = Path(os.path.abspath(os.fspath(p)))
        try:
            return str(p.relative_to(repo))
        except ValueError:
            return str(p)

    if recorded == "bcm_config_temp.yaml":
        temp = Path(base_path).with_name(recorded)
        return (f"cd {repo} && sudo .venv/bin/python tools/migrate_local_config.py "
                f"--source {rel(temp)} --base {rel(base_path)} --out {rel(local_path)} "
                f"--merge-existing")
    cmd = (f"cd {repo} && sudo .venv/bin/python tools/migrate_local_config.py "
           f"--source {rel(local_path)} --base {rel(base_path)}")
    # The tool's default --out is local.yaml next to --base. With the overlay
    # elsewhere (BCM_LOCAL_CONFIG / --local-config) that would create a second
    # file and leave the one BCM reads frozen — so name it explicitly and the
    # rewrite happens in place.
    if Path(local_path).resolve() != default_local_path(base_path).resolve():
        cmd += f" --out {rel(local_path)}"
    return cmd


def rollback_backup_path(local_path: Path, base_name: str) -> Path:
    """``local.yaml.bcm_config_test.bak`` — the copy tools/migrate_local_config.py
    keeps of an overlay it rewrote away from ``base_name`` (same naming)."""
    local_path = Path(local_path)
    return local_path.with_name(f"{local_path.name}.{Path(base_name).stem}.bak")


# ── BCMConfig ─────────────────────────────────────────────────────────────

class BCMConfig:
    """Loads and provides access to the BCM configuration.

    Usage:
        cfg = BCMConfig()                           # auto-detect platform
        cfg = BCMConfig(platform_override="x86")    # force platform
        cfg = BCMConfig(config_path="other.yaml")   # custom config file
        cfg = BCMConfig(config_path="config/bcm_config_test.yaml",
                        local_path="config/local.yaml",
                        env=os.environ, dotenv_path=".env")  # what main.py does

        value = cfg.get("display.dashboard.width")  # dot-notation access
        value = cfg["display"]["dashboard"]["width"] # dict-style access

    Attributes:
        config_path: resolved path of the base YAML (never written).
        local_path: path of the local overlay, or ``None`` (saving disabled).
        platform: resolved ``system.platform``.
        secret_sources: dot-path → name of the env variable that provided it.
        load_warnings: human-readable problems found while loading (broken
            overlay recovered from backup, unreadable ``.env`` …). main.py
            logs them once logging is configured.

    Thread safety: ``set()``/``save()`` are serialised by a lock. ``get()``
    returns *live* references (callers such as the SWC learn mode mutate
    the returned dict in place and rely on that), so ``save()`` copies the
    data under the lock and retries once if a concurrent in-place mutation
    interrupts the copy.
    """

    def __init__(
        self,
        config_path: Optional[str] = None,
        platform_override: Optional[str] = None,
        *,
        local_path: Optional[os.PathLike | str] = None,
        env: Optional[Mapping[str, str]] = None,
        dotenv_path: Optional[os.PathLike | str] = None,
    ):
        self._lock = threading.RLock()
        # Separate lock for the snapshot→write sequence: two concurrent
        # saves must not land on disk in the opposite order of their
        # snapshots, but set() must not wait for an fsync either.
        self._write_lock = threading.Lock()
        self.load_warnings: list[str] = []
        self.secret_sources: dict[str, str] = {}
        self._secret_values: dict[str, Any] = {}
        self._warned_secrets: set[str] = set()
        self._warned_no_local = False
        # Overlay content currently on disk (as plain data), used to skip
        # rewriting an identical file. None = unknown → next save writes.
        self._last_overlay: Optional[dict] = None
        self._save_disabled_reason = ""
        self._warned_save_disabled = False
        #: Set when the overlay was written for an older base of a planned
        #: change (FORWARD_BASES): ``{"recorded", "base", "command"}`` —
        #: file names and the migrate command only, never overlay values.
        #: Settings → Moduły shows it (GET /api/modules).
        self.base_migration: Optional[dict] = None

        path = resolve_base_path(config_path, platform_override)
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")

        with open(path, "r", encoding="utf-8") as f:
            base = yaml.safe_load(f) or {}
        if not isinstance(base, dict):
            raise ValueError(f"Config root must be a mapping: {path}")
        # Pristine copy of the base file. Never handed out and never
        # mutated: _deep_merge deep-copies it, so in-place edits of live
        # references obtained via get() cannot leak back into it.
        self._base: dict = base
        self.config_path: Path = path.resolve()
        self.local_path: Optional[Path] = (
            Path(os.path.abspath(os.fspath(local_path))) if local_path else None
        )
        if self.local_path is not None and self.local_path == self.config_path:
            # Writing the overlay over the base would destroy it.
            self._warn(f"local overlay path equals the base config ({self.local_path}) "
                       "— local overlay disabled")
            self.local_path = None

        local = self._load_local() if self.local_path is not None else {}
        data = _deep_merge(base, local)
        self._apply_secrets(data, env, dotenv_path)

        # Resolve platform
        system = data.get("system")
        if not isinstance(system, dict):
            system = {}
            data["system"] = system
        if platform_override:
            system["platform"] = platform_override
        elif system.get("platform") in ("auto", None):
            system["platform"] = _detect_platform()

        self._data: dict = data
        self.platform: str = system["platform"]

    # ── Loading ───────────────────────────────────────────────────────

    def _warn(self, message: str) -> None:
        """Record a load-time problem.

        Logged at INFO here (logging is usually not configured yet while the
        config loads); main.py re-logs ``load_warnings`` as WARNINGs.
        """
        self.load_warnings.append(message)
        log.info("config: %s", message)

    def _load_local(self) -> dict:
        """Load the local overlay with fallback to its backup.

        missing or comments only → fine (empty overlay); empty (0 bytes,
        whitespace, NULs) / not YAML / not a mapping →
        quarantined as ``local.yaml.broken-<ts>`` and ``local.yaml.bak`` is
        tried (and restored as ``local.yaml`` when good); both unusable →
        base config only, plus a load warning. Never raises for a bad file:
        a typo in the overlay must not keep BCM from booting.
        """
        p = self.local_path
        assert p is not None
        cleanup_stale_tmp(p.parent, f".{p.name}.")
        self._last_overlay = {}
        if not p.exists():
            return {}

        status, data, reason, raw = _read_overlay_file(p)
        if status == "ok":
            if reason:
                self._warn(f"local overlay {p}: {reason}")
            self._check_overlay_base(raw, p)
            data = self._sanitize_local(data, p)
            self._last_overlay = to_plain(data)
            return data
        if status == "unreadable":
            # Do not quarantine or overwrite a file we merely failed to
            # read — its content may be perfectly good.
            self._save_disabled_reason = f"{p} unreadable ({reason})"
            self._warn(f"local overlay {p} unreadable ({reason}) — using base config "
                       "only; saving disabled")
            self._last_overlay = None
            return {}

        moved = self._quarantine(p)
        msg = f"local overlay {p} is broken ({reason})"
        if moved is not None:
            msg += f", moved to {moved.name}"
        bak = p.with_name(p.name + ".bak")
        if bak.exists():
            b_status, b_data, b_reason, b_raw = _read_overlay_file(bak)
            if b_status == "ok":
                restored = False
                try:
                    atomic_write_bytes(p, b_raw, mode=LOCAL_FILE_MODE)
                    restored = True
                except OSError as e:
                    msg += f" (restoring {bak.name} failed: {e})"
                self._warn(f"{msg}; recovered from {bak.name}")
                self._check_overlay_base(b_raw, bak)
                b_data = self._sanitize_local(b_data, bak)
                self._last_overlay = to_plain(b_data) if restored else None
                return b_data
            msg += f"; backup {bak.name} unusable too ({b_reason})"
        self._warn(f"{msg} — using base config only")
        self._last_overlay = {} if moved is not None else None
        return {}

    def _check_overlay_base(self, raw: bytes, origin: Path) -> None:
        """Freeze an overlay that was written against a different base YAML.

        Its overrides are still applied (they are absolute values, so they
        mean the same over any base), but saving is disabled: a save would
        store the difference against *this* base and drop every override
        that happens to equal it — after a rollback to bcm_config_temp.yaml
        and back, those settings would be gone. An overlay without the
        ``# base:`` line (hand-written, older) is adopted as is.
        """
        recorded = overlay_base_name(raw)
        current = self.config_path.name
        if recorded is None or recorded == current:
            return
        self._save_disabled_reason = (f"{origin.name} holds overrides for base {recorded}, "
                                      f"but BCM runs with {current}")
        if recorded in FORWARD_BASES.get(current, ()) and self.local_path is not None:
            # Planned move to a new base (bcm_config_test.yaml → bcm_config.yaml):
            # one line with the exact command. Saving stays disabled until the
            # overlay is rewritten — the same rollback safety as below.
            command = migration_command(self.local_path, self.config_path, recorded)
            self.base_migration = {"recorded": recorded, "base": current,
                                   "command": command}
            self._warn(f"{origin.name} jest zapisany dla bazy {recorded}, a BCM działa "
                       f"z {current} — ustawienia są stosowane, ale zapis zmian jest "
                       f"wyłączony do migracji; podgląd: {command} — potem to samo "
                       f"z --write i restart BCM")
            return
        if (current in FORWARD_BASES.get(recorded, ()) and self.local_path is not None
                and rollback_backup_path(self.local_path, current).is_file()):
            # Rollback (BCM_CONFIG back to the old base) after a migration: the
            # migrated overlay lost every value the new base holds, so on the
            # old base the car would run almost without its settings (sink,
            # car_phone…). The pre-migration copy is right there — say how to
            # put it back. Only paths go into the line, never a value.
            bak = rollback_backup_path(self.local_path, current)
            self._warn(f"{origin.name} jest zapisany dla bazy {recorded}, a BCM działa "
                       f"z {current} (powrót?) — bez kopii sprzed migracji większości "
                       f"ustawień auta brak, a zapis zmian jest wyłączony; przy "
                       f"zatrzymanym BCM: sudo cp -p {os.path.abspath(bak)} "
                       f"{os.path.abspath(self.local_path)}, potem "
                       f"restart BCM")
            return
        self._warn(f"{origin.name} was written for base config {recorded} but BCM runs "
                   f"with {current} — its overrides are applied, but saving is disabled "
                   f"so they are not rewritten against the wrong base. To save changes "
                   f"for {current}, point BCM_LOCAL_CONFIG / --local-config at a separate "
                   f"file, or delete the '{BASE_MARKER.strip()}' line in {origin.name} "
                   f"to adopt it")

    def _sanitize_local(self, local: dict, origin: Path) -> dict:
        """Ignore overlay values that would replace a whole base section.

        Commenting out every child of a section in a hand-edited overlay
        leaves ``audio:`` = null behind, which would otherwise wipe the
        whole ``audio`` block of the base config. Likewise a scalar or list
        typed where the base has a section (``weather: true`` instead of
        ``modules.weather: true``) would replace it, and code doing
        ``config.get("weather", {}).get(...)`` would crash on the bool.
        Such keys are skipped with a load warning.
        """
        def walk(node: dict, base: Any, prefix: str) -> dict:
            out = {}
            for key, value in node.items():
                base_value = base.get(key) if isinstance(base, dict) else None
                if isinstance(base_value, dict) and not isinstance(value, dict):
                    if value is None:
                        self._warn(f"{origin.name}: '{prefix}{key}' is empty — ignored "
                                   "(would erase the whole section)")
                    else:
                        self._warn(f"{origin.name}: '{prefix}{key}' is a "
                                   f"{type(value).__name__}, but the base config has a "
                                   "section there — ignored")
                    continue
                if isinstance(value, dict):
                    out[key] = walk(value, base_value, f"{prefix}{key}.")
                else:
                    out[key] = value
            return out
        return walk(local, self._base, "")

    def _quarantine(self, path: Path) -> Optional[Path]:
        """Rename a broken overlay aside, keeping the newest BROKEN_KEEP copies."""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = path.with_name(f"{path.name}.broken-{stamp}")
        n = 1
        while dest.exists():
            dest = path.with_name(f"{path.name}.broken-{stamp}-{n}")
            n += 1
        try:
            os.replace(path, dest)
        except OSError as e:
            self._warn(f"could not move broken {path.name} aside: {e}")
            return None
        fsync_dir(path.parent)

        prefix = f"{path.name}.broken-"
        try:
            copies = sorted(q for q in path.parent.iterdir()
                            if q.name.startswith(prefix) and q.is_file())
        except OSError:
            copies = []
        for old in copies[:-BROKEN_KEEP]:
            if old == dest:
                continue
            try:
                old.unlink()
            except OSError:
                pass
        return dest

    def _read_dotenv(self, path: Path) -> dict[str, str]:
        try:
            st = path.stat()
        except FileNotFoundError:
            return {}
        except OSError as e:
            self._warn(f"cannot read {path}: {e}")
            return {}
        if st.st_mode & 0o077:
            self._warn(f"{path} is readable by group/others — run: chmod 600 {path}")
        try:
            return parse_dotenv(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            self._warn(f"cannot read {path}: {e}")
            return {}

    def _apply_secrets(self, data: dict, env: Optional[Mapping[str, str]],
                       dotenv_path: Optional[os.PathLike | str]) -> None:
        """Inject SECRET_ENV_MAP values; the real environment wins over .env.

        Precedence is per variable and only non-empty values count, so an
        empty ``BCM_OWM_API_KEY=`` line in bcm.env does not mask a key set
        in a developer's ``.env``.
        """
        if env is None and dotenv_path is None:
            return
        dotenv = self._read_dotenv(Path(dotenv_path)) if dotenv_path is not None else {}
        sources = (env or {}, dotenv)
        for dotpath, var in SECRET_ENV_MAP.items():
            for source in sources:
                value = source.get(var)
                if isinstance(value, str) and value.strip():
                    # Stripped: "KEY= abc" or a key pasted with a trailing
                    # space/CR (systemd keeps a CR from a file edited on
                    # Windows) is sent verbatim and the API answers 401 —
                    # indistinguishable from a wrong key. No API key or
                    # password here has meaningful outer whitespace.
                    value = value.strip()
                    set_path(data, dotpath, value)
                    self.secret_sources[dotpath] = var
                    self._secret_values[dotpath] = value
                    break

    @staticmethod
    def _pick_default_config(platform_override: Optional[str]) -> Path:
        """No --config given: pick the YAML matching the platform.

        A bench rig booted without --config used to silently load the
        x86-targeted bcm_config.yaml (wrong GPIO/serial values). Now the
        opi_pc-specific file is selected automatically when the hardware
        (or an explicit override) says opi_pc.

        The OPi PC bench rig was retired when the build moved to the
        Lenovo M910q, so its YAML now lives in Archive/orange-pi-pc/.
        Both locations are probed — config/ first, so restoring the file
        to its old home keeps working — and the archived rig still boots
        without having to un-archive anything.
        """
        plat = platform_override or _detect_platform()
        if plat == "opi_pc":
            repo_root = DEFAULT_CONFIG_PATH.parent.parent
            candidates = (
                DEFAULT_CONFIG_PATH.parent / "bcm_config_opi_pc.yaml",
                repo_root / "Archive" / "orange-pi-pc" / "bcm_config_opi_pc.yaml",
            )
            for candidate in candidates:
                if candidate.exists():
                    return candidate
        return DEFAULT_CONFIG_PATH

    # ── Access ────────────────────────────────────────────────────────

    def get(self, dotpath: str, default: Any = None) -> Any:
        """Access a nested config value using dot notation.

        Returns the live object (not a copy) for dicts and lists.

        Example: cfg.get("display.dashboard.width") -> 800
        """
        return get_path(self._data, dotpath, default)

    def set(self, dotpath: str, value: Any) -> None:
        """Set a nested config value using dot notation (in memory; call
        :meth:`save` to persist it to the local overlay)."""
        with self._lock:
            set_path(self._data, dotpath, value)

    def unset(self, dotpath: str) -> bool:
        """Remove a value set at runtime or by the overlay (in memory; call
        :meth:`save` to persist). An overlay cannot express a removal, so
        the base value — if the base has one — comes back; a key the base
        does not have disappears from config/local.yaml on the next save.
        Returns True if something was removed."""
        keys = dotpath.split(".")
        with self._lock:
            node: Any = self._data
            for key in keys[:-1]:
                if not isinstance(node, dict) or key not in node:
                    return False
                node = node[key]
            if not isinstance(node, dict) or keys[-1] not in node:
                return False
            del node[keys[-1]]
            base_value = get_path(self._base, dotpath, _MISSING)
            if base_value is not _MISSING:
                set_path(self._data, dotpath, copy.deepcopy(base_value))
            return True

    def _snapshot(self) -> dict:
        """Deep copy of the live data, taken under the lock.

        In-place mutations through references returned by get() do not take
        the lock; if one changes a dict's size mid-copy, deepcopy raises
        RuntimeError — retry once, a second collision propagates.
        """
        with self._lock:
            try:
                return copy.deepcopy(self._data)
            except RuntimeError:
                return copy.deepcopy(self._data)

    def overlay(self) -> dict:
        """What :meth:`save` would persist: the difference against the base,
        without platform, ``*_runtime`` and env-provided secrets."""
        overlay, _dropped = prune_overlay(compute_overlay(self._base, self._snapshot()),
                                          self.secret_sources)
        return overlay

    # ── Saving ────────────────────────────────────────────────────────

    def save(self, path: Optional[str] = None) -> bool:
        """Persist runtime changes to the local overlay.

        Writes only the difference against the base YAML; the base file is
        never touched. If the rendered overlay equals what is already on
        disk nothing is written, so frequent callers (every Bluetooth
        connect) cost nothing. Otherwise the previous good file is copied to
        ``local.yaml.bak`` and the new one is written atomically with mode
        0600.

        Args:
            path: Kept only for signature compatibility — no caller passes
                it. Writing the full merged config to an arbitrary file is
                what used to strip comments and leak ``*_runtime`` values and
                API keys into tracked YAMLs, so an explicit path is refused
                (logged, returns ``False``).

        Returns:
            ``True`` when the overlay on disk matches the in-memory state
            (written now or already up to date), ``False`` when nothing was
            persisted (no ``local_path``, refused path, or an error — logged).
            Expected errors are never raised: a failing save must not take
            down a Bluetooth or UI handler.
        """
        if path is not None:
            log.error("BCMConfig.save(path=%s) is not supported — runtime changes go to "
                      "the local overlay only (%s)", path, self.local_path)
            return False
        if self.local_path is None:
            if not self._warned_no_local:
                self._warned_no_local = True
                log.warning("Config change not persisted: no local overlay configured "
                            "(base %s is never written)", self.config_path)
            else:
                log.debug("Config change not persisted (no local overlay)")
            return False
        if self._save_disabled_reason:
            # Once at WARNING, then DEBUG: save() runs on every Bluetooth
            # connect and the reason does not change until restart.
            if not self._warned_save_disabled:
                self._warned_save_disabled = True
                log.warning("Config change not persisted: %s", self._save_disabled_reason)
            else:
                log.debug("Config change not persisted: %s", self._save_disabled_reason)
            return False

        with self._write_lock:
            try:
                snapshot = self._snapshot()
            except RuntimeError as e:
                log.error("Config save skipped — data changed during copy: %s", e)
                return False
            overlay, _dropped = prune_overlay(compute_overlay(self._base, snapshot),
                                              self.secret_sources)
            self._warn_changed_secrets(snapshot)
            plain = to_plain(overlay)

            exists = self.local_path.exists()
            if plain == self._last_overlay and (exists or not plain):
                return True
            if not plain and not exists:
                # Nothing overridden and no file yet — do not create one.
                self._last_overlay = {}
                return True
            try:
                text = render_overlay(plain, base_name=self.config_path.name)
            except Exception as e:  # unserialisable value set by some module
                log.error("Config save failed — overlay cannot be serialised: %s", e)
                return False
            if exists:
                self._backup_current()
            try:
                atomic_write_text(self.local_path, text, mode=LOCAL_FILE_MODE)
            except OSError as e:
                log.error("Config save to %s failed: %s", self.local_path, e)
                return False
            self._last_overlay = plain
            log.info("Config overlay saved: %d override(s) → %s",
                     count_leaves(plain), self.local_path)
            return True

    def _backup_current(self) -> None:
        """Copy the current overlay to ``.bak`` if it is valid.

        A broken current file is not backed up — that would replace the last
        good backup with garbage. Failure here does not block the save.
        """
        p = self.local_path
        assert p is not None
        bak = p.with_name(p.name + ".bak")
        status, _data, reason, raw = _read_overlay_file(p)
        if status != "ok":
            log.warning("Not backing up %s (%s) — keeping previous %s", p.name, reason, bak.name)
            return
        try:
            atomic_write_bytes(bak, raw, mode=LOCAL_FILE_MODE)
        except OSError as e:
            log.warning("Backup of %s to %s failed: %s", p.name, bak.name, e)

    def _changed_secret_paths(self, data: Mapping) -> list[str]:
        """Env-provided secret paths whose value in ``data`` differs from env."""
        return [dotpath for dotpath in self.secret_sources
                if get_path(data, dotpath, _MISSING) != self._secret_values.get(dotpath)]

    def unpersisted_secret_changes(self) -> list[str]:
        """Dot-paths of env-provided secrets that were changed at runtime.

        Such a value is in effect now but is never written to the overlay
        (env stays the single source), so it reverts on the next restart.
        The Settings UI uses this to say "managed by /etc/bcm/bcm.env"
        instead of a misleading "Saved".
        """
        with self._lock:
            return self._changed_secret_paths(self._data)

    def _warn_changed_secrets(self, snapshot: dict) -> None:
        """Env-provided secrets are not persisted; say so (once per key) when
        something changed one at runtime, e.g. Wi-Fi password in the UI."""
        for dotpath in self._changed_secret_paths(snapshot):
            var = self.secret_sources[dotpath]
            if dotpath not in self._warned_secrets:
                self._warned_secrets.add(dotpath)
                log.warning("%s was changed at runtime but is provided by env %s — the new "
                            "value lasts until restart; update %s in bcm.env to keep it",
                            dotpath, var, var)

    # ── Misc ──────────────────────────────────────────────────────────

    def is_module_enabled(self, module_name: str) -> bool:
        """Check if a module is enabled in the config.

        Reads ``modules.<name>``. Falls back to the legacy
        ``modules_v85.<name>`` block (pre-v8.5.2 configs kept the v8.5
        modules there, but no code ever read it — so alarm, crash_detect,
        battery etc. were silently disabled). ``battery`` was historically
        spelled ``battery_backup`` in that block.
        """
        val = self.get(f"modules.{module_name}")
        if val is None:
            legacy_name = {"battery": "battery_backup"}.get(module_name, module_name)
            val = self.get(f"modules_v85.{legacy_name}")
        return bool(val)

    @property
    def data(self) -> dict:
        """Return the raw config dict (read-only copy)."""
        return self._snapshot()

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def __repr__(self) -> str:
        return (f"BCMConfig(platform={self.platform!r}, path={self.config_path}, "
                f"local={self.local_path})")
