"""LTE stick (Huawei E3372, 12d1:1506): setup / dial scripts and udev rules.

The scripts run against fake nmcli / mmcli / ip / curl; no modem, no root.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SETUP = REPO / "config" / "scripts" / "bcm-lte-setup.sh"
DIAL = REPO / "config" / "scripts" / "bcm-lte-up.sh"
RULES = REPO / "config" / "udev" / "99-bcm-lte.rules"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")

FAKES = {
    # FAKE_GSM = control port of the modem ("" = none); profiles in a file.
    "nmcli": r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write(json.dumps(["nmcli", *a]) + "\n")
state = os.environ["FAKE_LOG"] + ".profile"
gsm = os.environ.get("FAKE_GSM", "")
if a[:4] == ["-t", "-f", "DEVICE,TYPE", "device"]:
    print("eno1:ethernet")
    if gsm: print(gsm + ":gsm")
elif a[:2] == ["-g", "GENERAL.IP-IFACE"]:
    print("wwx001e101f0000")
elif a[:2] == ["con", "add"]:
    open(state, "w").write("{}")
elif a[:3] == ["con", "modify", "bcm-lte"]:
    p = json.load(open(state)); p.update(zip(a[3::2], a[4::2])); json.dump(p, open(state, "w"))
elif a[:3] == ["-t", "-f", "NAME"]:
    if os.path.exists(state) and ("--active" not in a or os.environ.get("FAKE_ACTIVE")):
        print("bcm-lte")
elif a[:2] == ["-s", "-g"]:
    if not os.path.exists(state): sys.exit(10)
    p = json.load(open(state)); print("\n".join(p.get(f, "") for f in a[2].split(",")))
''',
    "mmcli": '#!/bin/sh\nprintf "%s" "$FAKE_MM"\n',
    "ip": '#!/bin/sh\ncase "$*" in *"addr show"*) [ -n "$FAKE_IP" ] && echo "    inet $FAKE_IP scope global x";;'
          ' *"route get"*) echo "1.1.1.1 via 10.0.0.1 dev wwx001e101f0000 src 10.0.0.2";; esac\nexit 0\n',
    "curl": '#!/bin/sh\nprintf 200\n',
    "dpkg-query": '#!/bin/sh\nprintf installed\n',
}
QUIET = ("systemctl", "udevadm", "logger", "sleep", "usb_modeswitch")

MM_OK = """modem.generic.state                             : connected
modem.generic.state-failed-reason               : --
modem.generic.unlock-required                   : sim-pin2
modem.generic.signal-quality.value              : 61
modem.3gpp.registration-state                   : home
modem.3gpp.operator-name                        : T-Mobile.pl
"""


@pytest.fixture
def env(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in FAKES.items():
        (bin_dir / name).write_text(body)
    for name in QUIET:
        (bin_dir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "$FAKE_LOG.sys"\n')
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    for d in ("rules", "units", "sbin", "usb"):
        (tmp_path / d).mkdir()
    return dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}",
                FAKE_LOG=str(tmp_path / "log"), FAKE_MM=MM_OK, FAKE_IP="10.0.0.2/30",
                FAKE_GSM="cdc-wdm0", BCM_LTE_CONF=str(tmp_path / "etc" / "lte.conf"),
                BCM_UDEV_DIR=str(tmp_path / "rules"), BCM_UNIT_DIR=str(tmp_path / "units"),
                BCM_BIN_DIR=str(tmp_path / "sbin"), BCM_USB_ROOT=str(tmp_path / "usb"),
                BCM_LTE_WAIT="6", MODEM_WAIT="1", BCM_LTE_ALLOW_NONROOT="1")


def _plug(tmp_path, product):
    dev = tmp_path / "usb" / "1-3"
    dev.mkdir(exist_ok=True)
    (dev / "idVendor").write_text("12d1\n")
    (dev / "idProduct").write_text(product + "\n")


def _run(script, env, *args):
    return subprocess.run(["bash", str(script), *args], env=env, capture_output=True,
                          text=True, timeout=60)


# ── --check ──────────────────────────────────────────────────────────────


def test_check_ok(env, tmp_path):
    _plug(tmp_path, "1506")
    out = _run(SETUP, env, "--check").stdout
    assert "T-Mobile.pl, sygnał: 61%" in out
    assert "internet działa" in out and "BCM używa teraz modemu" in out
    assert "✗" not in out.split("==> 5/5")[0]


@pytest.mark.parametrize("product,mm,expected", [
    (None, MM_OK, "nie widzę modemu"),
    ("14fe", MM_OK, "udaje pendrive"),
    ("1506", "", "ModemManager nie widzi"),
    ("1506", MM_OK.replace("sim-pin2", "ph-net-pin"), "SIMLOCK (ph-net-pin)"),
    ("1506", MM_OK.replace("sim-pin2", "sim-pin"), "włączony PIN"),
    ("1506", MM_OK.replace(": connected", ": failed").replace(": --", ": sim-missing"),
     "brak karty SIM"),
])
def test_check_names_the_problem(env, tmp_path, product, mm, expected):
    if product:
        _plug(tmp_path, product)
    res = _run(SETUP, dict(env, FAKE_MM=mm), "--check")
    assert res.returncode == 1
    assert expected in res.stdout


def test_check_without_address(env, tmp_path):
    _plug(tmp_path, "1506")
    res = _run(SETUP, dict(env, FAKE_IP=""), "--check")
    assert res.returncode == 1 and "Sprawdź APN" in res.stdout


# ── installation ─────────────────────────────────────────────────────────


def test_setup_installs_and_keeps_custom_kline_rule(env, tmp_path):
    _plug(tmp_path, "1506")
    kline = tmp_path / "rules" / "99-bcm-kline.rules"
    kline.write_text("# moja\n")
    out = _run(SETUP, env, "--operator", "t-mobile").stdout
    assert "internet działa" in out
    assert kline.read_text() == "# moja\n"
    assert (tmp_path / "rules" / RULES.name).read_text() == RULES.read_text()
    assert (tmp_path / "units" / "bcm-lte.service").exists()
    assert (tmp_path / "sbin" / "bcm-lte-up.sh").stat().st_mode & 0o111
    conf = (tmp_path / "etc" / "lte.conf").read_text()
    assert "APN=internet\nLTE_USER=\nLTE_PASS=\nAUTH=0\n" in conf

    # Without operator options the saved ones stay.
    _run(SETUP, env)
    assert (tmp_path / "etc" / "lte.conf").read_text() == conf


def test_orange_preset_equals_the_shipped_default(env, tmp_path):
    # The car's SIM is Orange; lte.conf.example is what a fresh install gets.
    def settings(text):
        return dict(x.split("=", 1) for x in text.splitlines() if x and x[0] != "#")
    _run(SETUP, dict(env, FAKE_GSM=""), "--operator", "orange")
    saved = settings((tmp_path / "etc" / "lte.conf").read_text())
    assert saved == settings((REPO / "config" / "lte.conf.example").read_text())
    assert (saved["APN"], saved["LTE_USER"], saved["AUTH"]) == ("internet", "internet", "1")
    _run(DIAL, dict(env, FAKE_GSM=""))      # systemd is a fake here
    p = _profile(tmp_path)
    assert (p["gsm.apn"], p["gsm.username"], p["ppp.refuse-chap"]) == ("internet", "internet", "yes")


def test_setup_without_modem_is_not_an_error(env):
    res = _run(SETUP, dict(env, FAKE_GSM=""))
    assert res.returncode == 0 and "połączy się sam" in res.stdout


@pytest.mark.parametrize("args", [
    ("--apn", "x; reboot"), ("--apn", "$(id)"), ("--apn", ""), ("--apn",),
    ("--apn", "ok", "--pass", "a b"), ("--apn", "ok", "--user", "`id`"),
    ("--operator", "nieznany"), ("--operator",),
])
def test_operator_values_cannot_become_shell_code(env, tmp_path, args):
    # lte.conf is sourced by a root shell.
    assert _run(SETUP, env, *args).returncode == 2
    assert not (tmp_path / "etc").exists()


# ── dialling ─────────────────────────────────────────────────────────────


def _profile(tmp_path):
    return json.loads((tmp_path / "log.profile").read_text())


def _calls(tmp_path):
    return [json.loads(x) for x in (tmp_path / "log").read_text().splitlines()]


def test_profile_exists_even_when_the_modem_comes_later(env, tmp_path):
    # Mode switch takes longer than the script waits: NM must have the
    # autoconnect profile by then.
    res = _run(DIAL, dict(env, FAKE_GSM=""))
    assert res.returncode == 0
    p = _profile(tmp_path)
    assert p["connection.autoconnect"] == "yes" and p["connection.autoconnect-retries"] == "0"
    assert ["nmcli", "con", "up", "bcm-lte"] not in _calls(tmp_path)


def test_no_redial_when_already_online_with_the_same_settings(env, tmp_path):
    _run(DIAL, dict(env, FAKE_GSM=""))
    down = ["nmcli", "con", "down", "bcm-lte"]
    res = _run(DIAL, dict(env, FAKE_ACTIVE="1"))
    assert "already active" in res.stdout and down not in _calls(tmp_path)
    # A changed APN has to be dialled again.
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "lte.conf").write_text("APN=inny\n")
    res = _run(DIAL, dict(env, FAKE_ACTIVE="1"))
    assert "starting nmcli con up" in res.stdout
    assert _profile(tmp_path)["gsm.apn"] == "inny"


# ── udev, setup-x86 ──────────────────────────────────────────────────────


def test_udev_rules():
    rules = [x for x in RULES.read_text().splitlines() if x and not x.startswith("#")]
    assert 'SYMLINK+="ttyBCM_LTE$env{ID_USB_INTERFACE_NUM}"' in rules[0]
    ignored = {re.search(r'idVendor}=="(\w+)"', r).group(1)
               for r in rules if "ID_MM_DEVICE_IGNORE" in r}
    # K-Line, GPS, Nano, Pro Micro, ESP32 — and never the modem itself.
    assert ignored == {"0403", "10c4", "1a86", "2341", "303a"}


def test_setup_x86_installs_the_same_pieces():
    text = (REPO / "config" / "scripts" / "setup-x86.sh").read_text()
    assert "usb-modeswitch usb-modeswitch-data" in text
    assert "config/udev/99-bcm-lte.rules" in text
