"""Local music: library, USB sticks, jw.org, jobs, mpv player, /api/music/*."""

import hashlib
import io
import json
import socket
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.config import BCMConfig
from src.core.event_bus import EventBus
from src.dashboard import web_music as wm
from src.dashboard import web_viewer as wv
from src.dashboard.web_viewer import WebViewer
from src.multimedia import local_player as lp
from src.multimedia import music_library as ml
from src.multimedia import now_playing


def _write(p: Path, data=b"x" * 10):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


# ── paths and listing ────────────────────────────────────────────────────
class TestPaths:
    def test_safe_join(self, tmp_path):
        root = tmp_path / "lib"
        root.mkdir()
        assert ml.safe_join(root, "") == root.resolve()
        assert ml.safe_join(root, "a/b.mp3") == (root / "a" / "b.mp3").resolve()
        for bad in ("../x", "a/../../x", "/etc/passwd", "\\etc", "a\x00b", 5, "x" * 2000):
            assert ml.safe_join(root, bad) is None, bad

    def test_symlink_out_is_refused(self, tmp_path):
        root = tmp_path / "lib"
        root.mkdir()
        outside = tmp_path / "secret"
        outside.mkdir()
        _write(outside / "s.mp3")
        (root / "link").symlink_to(outside)
        assert ml.safe_join(root, "link/s.mp3") is None
        assert ml.list_dir(root, "")["dirs"] == []          # the link is not listed
        assert ml.walk_audio(root, "") == []

    def test_clean_filename(self):
        assert ml.clean_filename("a/b\\c:d*?\"<>|e") == "a b c d e"
        assert ml.clean_filename("..") == "plik"
        assert ml.clean_filename(".hidden") == "hidden"
        assert len(ml.clean_filename("x" * 500)) == ml.MAX_NAME

    def test_long_names_keep_the_audio_extension(self):
        name = ml.clean_filename("Kazanie " + "bardzo długi tytuł " * 12 + ".MP3")
        assert name.endswith(".MP3") and len(name) <= ml.MAX_NAME
        # ext4 counts bytes: 4 bytes per emoji, cut on a character boundary.
        emoji = ml.clean_filename("🎵" * 119 + ".mp3")
        assert emoji.endswith("🎵.mp3") and len(emoji.encode()) <= ml.MAX_NAME_BYTES
        assert len(ml.clean_filename("x" * 300)) == ml.MAX_NAME

    def test_list_and_walk_natural_order(self, tmp_path):
        root = tmp_path / "lib"
        for n in ("10 Ten.mp3", "2 Two.mp3", "1 One.MP3", "notes.txt", ".part.mp3"):
            _write(root / "Album" / n)
        _write(root / "Album" / "CD2" / "1 x.flac")
        lib = ml.MusicLibrary(str(root))
        out = lib.list("Album")
        assert [f["name"] for f in out["files"]] == ["1 One.MP3", "2 Two.mp3", "10 Ten.mp3"]
        assert out["dirs"] == [{"name": "CD2"}] and out["path"] == "Album"
        assert lib.tracks("Album") == ["Album/1 One.MP3", "Album/2 Two.mp3", "Album/10 Ten.mp3"]
        assert lib.tracks("Album", recursive=True)[-1] == "Album/CD2/1 x.flac"
        assert lib.list("nope") is None and lib.list("../") is None

    def test_tree_counts_and_skips_hidden_and_links(self, tmp_path):
        root = tmp_path / "lib"
        _write(root / "Rap" / "Artist" / "1 a.mp3")
        _write(root / "Rap" / "Artist" / "2 b.mp3")
        _write(root / "Rap" / "intro.mp3")
        _write(root / "jw.org" / "x.mp3")
        _write(root / ".hidden" / "y.mp3")
        _write(root / "loose.mp3")
        (root / "link").symlink_to(root / "Rap", target_is_directory=True)
        t = ml.MusicLibrary(str(root)).tree()
        assert t["path"] == "" and t["total"] == 5 and t["tracks"] == 1
        assert [c["name"] for c in t["children"]] == ["jw.org", "Rap"]
        rap = t["children"][1]
        assert (rap["path"], rap["tracks"], rap["total"]) == ("Rap", 1, 3)
        assert rap["children"][0]["path"] == "Rap/Artist" and not t["truncated"]

    def test_search_is_flat_and_filtered(self, tmp_path):
        root = tmp_path / "lib"
        _write(root / "Rap" / "Kaczmarski" / "Mury.mp3")
        _write(root / "Rap" / "Other" / "Song.mp3")
        _write(root / "Pop" / "Mury cover.mp3")
        lib = ml.MusicLibrary(str(root))
        out = lib.search("")
        assert out["total"] == 3 and not out["truncated"]
        assert [t["path"] for t in out["tracks"]] == [
            "Pop/Mury cover.mp3", "Rap/Kaczmarski/Mury.mp3", "Rap/Other/Song.mp3"]
        assert out["tracks"][1]["folder"] == "Rap/Kaczmarski"
        out = lib.search("Rap", "  KACZMARSKI   mury ")
        assert [t["path"] for t in out["tracks"]] == ["Rap/Kaczmarski/Mury.mp3"]
        assert out["query"] == "kaczmarski mury"
        # The scope folder's own name does not match ("rap" in "Rap/...").
        assert lib.search("Rap", "rap")["total"] == 0
        assert [p.name for p in lib.playlist("", "mury")] == ["Mury cover.mp3", "Mury.mp3"]
        assert lib.search("", "x", limit=0)["truncated"] is False
        assert lib.search("", "", limit=1)["truncated"] is True
        assert lib.search("../") is None and lib.search("nope") is None
        assert lib.playlist("../") == [] and lib.search("", 123)["total"] == 3

    def test_delete(self, tmp_path):
        root = tmp_path / "lib"
        _write(root / "A" / "1.mp3")
        lib = ml.MusicLibrary(str(root))
        assert lib.delete("") is False and lib.delete("..") is False
        assert lib.delete("A/1.mp3") is True and not (root / "A" / "1.mp3").exists()
        assert lib.delete("A") is True and not (root / "A").exists()
        assert root.exists()


# ── USB ──────────────────────────────────────────────────────────────────
LSBLK = {"blockdevices": [
    {"name": "nvme0n1", "type": "disk", "tran": "nvme", "children": [
        {"name": "nvme0n1p2", "fstype": "ext4", "mountpoint": "/"}]},
    {"name": "sdb", "type": "disk", "tran": "usb", "label": None, "children": [
        {"name": "sdb1", "fstype": "vfat", "label": "MUZYKA", "size": 16_000_000_000,
         "mountpoint": None},
        {"name": "sdb2", "fstype": "swap", "mountpoint": None}]},
    {"name": "sdc", "type": "disk", "tran": "usb", "fstype": "exfat", "label": "BIG",
     "size": 64, "mountpoint": "/media/big"},
    {"name": "sdd", "type": "disk", "tran": "usb", "children": [
        {"name": "sdd1", "fstype": "ext4", "mountpoint": "/"}]},
    {"name": "sde; rm -rf /", "type": "disk", "tran": "usb", "fstype": "vfat"},
]}


class FakeRun:
    def __init__(self, mount_rc=0):
        self.calls = []
        self.mount_rc = mount_rc
        self.data = json.loads(json.dumps(LSBLK))

    def __call__(self, argv, **kw):
        assert not kw.get("shell")
        self.calls.append(list(argv))
        if argv[0] == "lsblk":
            return SimpleNamespace(returncode=0, stdout=json.dumps(self.data), stderr="")
        if argv[0] == "mount":
            if self.mount_rc == 0:
                self.data["blockdevices"][1]["children"][0]["mountpoint"] = argv[-1]
            return SimpleNamespace(returncode=self.mount_rc, stdout="", stderr="bad")
        if argv[0] == "umount":
            self.data["blockdevices"][1]["children"][0]["mountpoint"] = None
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(argv)


class TestUsb:
    def test_scan_skips_system_and_bad_names(self, tmp_path):
        usb = ml.UsbSticks(runner=FakeRun(), mount_base=str(tmp_path / "m"))
        ids = [s["id"] for s in usb.scan()]
        assert ids == ["sdb1", "sdc"]
        assert usb.scan()[0]["label"] == "MUZYKA"

    def test_mount_readonly_browse_eject(self, tmp_path):
        run = FakeRun()
        usb = ml.UsbSticks(runner=run, mount_base=str(tmp_path / "m"))
        root = usb.root("sdb1")
        mount = [c for c in run.calls if c[0] == "mount"][0]
        assert mount == ["mount", "-o", "ro,nosuid,nodev,noexec", "/dev/sdb1",
                         str(tmp_path / "m" / "sdb1")]
        _write(root / "Pop" / "a.mp3")
        assert usb.browse("sdb1", "")["dirs"] == [{"name": "Pop"}]
        assert usb.eject("sdb1") is True
        assert ["umount", str(root)] in run.calls

    def test_foreign_mount_is_not_ejected(self, tmp_path):
        run = FakeRun()
        usb = ml.UsbSticks(runner=run, mount_base=str(tmp_path / "m"))
        assert usb.root("sdc") == Path("/media/big")
        assert usb.eject("sdc") is False
        assert not any(c[0] in ("mount", "umount") for c in run.calls)

    @pytest.mark.parametrize("dev", ["sda", "../sdb1", "sdb1; reboot", None, "nvme0n1p2"])
    def test_unknown_devices_refused(self, tmp_path, dev):
        run = FakeRun()
        usb = ml.UsbSticks(runner=run, mount_base=str(tmp_path / "m"))
        assert usb.root(dev) is None
        assert not any(c[0] == "mount" for c in run.calls)

    def test_mount_failure(self, tmp_path):
        usb = ml.UsbSticks(runner=FakeRun(mount_rc=32), mount_base=str(tmp_path / "m"))
        assert usb.root("sdb1") is None


# ── jw.org ───────────────────────────────────────────────────────────────
def _jw_body(lang="P", extra=None):
    files = [
        {"title": "Pieśń 2", "track": 2, "filesize": 5, "duration": 120.5,
         "file": {"url": "https://cfp2.jw-cdn.org/a/sjjm_P_002.mp3",
                  "checksum": hashlib.md5(b"22222").hexdigest()}},
        {"title": "Pieśń 1", "track": 1, "filesize": 5,
         "file": {"url": "https://cfp2.jw-cdn.org/a/sjjm_P_001.mp3",
                  "checksum": hashlib.md5(b"11111").hexdigest()}},
        {"title": "dup", "track": 1, "file": {"url": "https://cfp2.jw-cdn.org/dup.mp3"}},
        {"title": "evil", "track": 3, "file": {"url": "https://evil.example/x.mp3"}},
        {"title": "http", "track": 4, "file": {"url": "http://cfp2.jw-cdn.org/x.mp3"}},
    ] + (extra or [])
    return json.dumps({"pubName": "Śpiewajmy z radością", "files": {lang: {"MP3": files}}}).encode()


class TestJwOrg:
    def test_parse_filters_hosts_and_dupes(self):
        seen = []
        jw = ml.JwOrg(fetch=lambda url: (seen.append(url), _jw_body())[1])
        out = jw.tracks("sjjm", "P")
        assert out["ok"] and out["name"] == "Śpiewajmy z radością"
        assert [t["track"] for t in out["tracks"]] == [1, 2]
        assert out["tracks"][0]["url"].endswith("sjjm_P_001.mp3")
        assert "pub=sjjm" in seen[0] and "langwritten=P" in seen[0] and "fileformat=MP3" in seen[0]
        jw.tracks("sjjm", "P")
        assert len(seen) == 1                                 # cached

    @pytest.mark.parametrize("pub,lang,err", [("SJJM", "P", "bad_pub"), ("a/b", "P", "bad_pub"),
                                              ("sjjm", "p", "bad_lang"), (None, "P", "bad_pub")])
    def test_bad_input(self, pub, lang, err):
        assert ml.JwOrg(fetch=lambda u: b"").tracks(pub, lang)["error"] == err

    def test_errors(self):
        def boom(url):
            raise OSError("down")
        assert ml.JwOrg(fetch=boom).tracks("sjjm")["error"] == "network"
        assert ml.JwOrg(fetch=lambda u: b"<html>").tracks("sjjm")["error"] == "bad_response"
        assert ml.JwOrg(fetch=lambda u: _jw_body("E")).tracks("sjjm", "P")["error"] == "not_found"


# ── jobs ─────────────────────────────────────────────────────────────────
def _wait(jobs, timeout=5.0):
    end = time.time() + timeout
    while jobs.state().get("state") == "running" and time.time() < end:
        time.sleep(0.02)
    return jobs.state()


class TestJobs:
    def test_copy_keeps_structure_and_skips_existing(self, tmp_path):
        stick = tmp_path / "stick"
        _write(stick / "Rock" / "1.mp3", b"a" * 100)
        _write(stick / "Rock" / "cover.jpg")
        _write(stick / "Rock" / "CD2" / "2.mp3", b"b" * 50)
        _write(stick / "single.mp3", b"c" * 10)
        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        jobs = ml.Jobs(lib, free_fn=lambda p: 10 ** 12)
        out = jobs.start_copy(stick, ["Rock", "single.mp3"], "")
        assert out == {"ok": True, "files": 3, "bytes": 160}
        st = _wait(jobs)
        assert st["state"] == "done" and st["files_done"] == 3
        assert (tmp_path / "lib" / "Rock" / "CD2" / "2.mp3").read_bytes() == b"b" * 50
        assert not (tmp_path / "lib" / "Rock" / "cover.jpg").exists()
        assert jobs.start_copy(stick, ["Rock"], "")["ok"]
        assert _wait(jobs)["skipped"] == 2

    def test_copy_refusals(self, tmp_path):
        stick = tmp_path / "stick"
        _write(stick / "a.mp3", b"x" * 100)
        _write(stick / "b.txt")
        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        assert ml.Jobs(lib, free_fn=lambda p: 10).start_copy(stick, ["a.mp3"])["error"] == "no_space"
        jobs = ml.Jobs(lib, free_fn=lambda p: 10 ** 12)
        assert jobs.start_copy(stick, ["b.txt", "../x"])["error"] == "no_audio"
        with pytest.raises(ValueError):
            jobs.start_copy(stick, ["a.mp3"], "../out")

    def test_download_verifies_md5_and_names(self, tmp_path):
        bodies = {"https://cfp2.jw-cdn.org/a/sjjm_P_001.mp3": b"11111",
                  "https://cfp2.jw-cdn.org/a/sjjm_P_002.mp3": b"XXXXX"}     # wrong md5

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        jobs = ml.Jobs(lib, stream=lambda url: Resp(bodies[url]), free_fn=lambda p: 10 ** 12)
        listing = ml.JwOrg(fetch=lambda u: _jw_body()).tracks("sjjm")
        out = jobs.start_download(listing, [])
        assert out["ok"] and out["folder"] == "jw.org/Śpiewajmy z radością"
        st = _wait(jobs)
        assert st["state"] == "done" and st["error"] == "download"
        folder = tmp_path / "lib" / "jw.org" / "Śpiewajmy z radością"
        assert sorted(p.name for p in folder.iterdir()) == ["01 Pieśń 1.mp3"]   # no .part left

    def test_copy_error_leaves_no_partial_file(self, tmp_path, monkeypatch):
        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        _write(tmp_path / "usb" / "a.mp3", b"a" * 50)

        def broken(_fd):
            raise OSError("stick pulled out")
        monkeypatch.setattr(ml.os, "fsync", broken)
        jobs = ml.Jobs(lib, free_fn=lambda p: 10**12)
        assert jobs.start_copy(tmp_path / "usb", ["a.mp3"])["ok"]
        assert _wait(jobs)["error"] == "io"
        assert [p for p in lib.root.rglob("*") if p.is_file()] == []

    def test_truncated_download_without_md5_is_refused(self, tmp_path):
        import io
        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        jobs = ml.Jobs(lib, stream=lambda url: io.BytesIO(b"polowa"), free_fn=lambda p: 10**12)
        track = {"track": 1, "title": "T", "size": 100, "md5": "",
                 "url": "https://b.jw-cdn.org/x.mp3"}
        assert jobs.start_download({"ok": True, "name": "S", "pub": "s", "tracks": [track]}, [])["ok"]
        assert _wait(jobs)["error"] == "download"
        assert [p for p in lib.root.rglob("*") if p.is_file()] == []

    def test_one_job_at_a_time(self, tmp_path):
        import threading
        gate = threading.Event()
        lib = ml.MusicLibrary(str(tmp_path / "lib"))

        class Slow(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def read(self, n=-1):
                gate.wait(2)
                return b""

        jobs = ml.Jobs(lib, stream=lambda url: Slow(), free_fn=lambda p: 10 ** 12)
        listing = ml.JwOrg(fetch=lambda u: _jw_body()).tracks("sjjm")
        assert jobs.start_download(listing, [1])["ok"]
        assert jobs.start_download(listing, [2]) == {"ok": False, "error": "busy"}
        jobs.cancel()
        gate.set()
        assert _wait(jobs)["state"] == "cancelled"


# ── player ───────────────────────────────────────────────────────────────
class FakeProc:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True


@pytest.fixture
def player(tmp_path):
    bus = EventBus()
    a, b = socket.socketpair()
    procs = []
    p = lp.LocalPlayer(bus, tmp_path, ipc_path=str(tmp_path / "mpv.sock"),
                       popen=lambda argv, **kw: (procs.append(argv), FakeProc())[1],
                       connect=lambda path: a)
    b.settimeout(2)
    yield SimpleNamespace(p=p, bus=bus, mpv=b, procs=procs, root=tmp_path)
    a.close()
    b.close()


def _commands(sock):
    data = b""
    sock.settimeout(0.3)
    try:
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    except OSError:
        pass
    return [json.loads(line)["command"] for line in data.splitlines() if line.strip()]


class TestPlayer:
    def test_play_takes_the_keys_and_pauses_the_phone(self, player):
        seen = []
        player.bus.subscribe("bt.cmd.media_phone", lambda t, v, ts: seen.append(v))
        f1, f2 = _write(player.root / "A" / "1.mp3"), _write(player.root / "A" / "2.mp3")
        assert player.p.play_files([f1, f2], 1, "A")
        argv = player.procs[0]
        assert argv[0] == "mpv" and "--no-video" in argv and "--idle=yes" in argv
        cmds = _commands(player.mpv)
        assert ["loadfile", str(f1), "replace"] in cmds and ["loadfile", str(f2), "append"] in cmds
        assert ["set_property", "playlist-pos", 1] in cmds
        assert seen == ["pause"]
        # The command for the phone never comes back to this player.
        assert ["set_property", "pause", True] not in cmds
        assert player.p.active
        # Now the wheel's NEXT goes to mpv.
        player.bus.publish("bt.cmd.media", "next")
        assert ["playlist-next", "weak"] in _commands(player.mpv)

    def test_state_from_mpv_events(self, player):
        f = _write(player.root / "Album" / "song.mp3")
        player.p.play_files([f])
        _commands(player.mpv)
        for name, data in (("path", str(f)), ("pause", False), ("duration", 200.0),
                           ("time-pos", 12.34), ("metadata", {"TITLE": "Pieśń", "Artist": "Chór"}),
                           ("playlist-pos", 0), ("playlist-count", 1), ("idle-active", False)):
            player.p.handle_event({"event": "property-change", "name": name, "data": data})
        st = player.bus.get_last(lp.TOPIC_STATE)[0]
        assert st["active"] and st["playing"] and st["title"] == "Pieśń"
        assert st["artist"] == "Chór" and st["album"] == "Album" and st["file"] == "Album/song.mp3"
        assert st["position"] == 12.3 and st["duration"] == 200.0

    def test_phone_playing_hands_keys_back(self, player):
        f = _write(player.root / "1.mp3")
        player.p.play_files([f])
        player.bus.publish("bt.media_playing", True)
        assert not player.p.active
        assert ["set_property", "pause", True] in _commands(player.mpv)

    def test_previous_restarts_track_after_3s(self, player):
        f = _write(player.root / "1.mp3")
        player.p.play_files([f])
        _commands(player.mpv)
        player.p.handle_event({"event": "property-change", "name": "time-pos", "data": 20})
        player.p.control("previous")
        assert ["seek", 0, "absolute"] in _commands(player.mpv)
        assert player.p.control("seek:abc") is False

    def test_seekto_shuffle_and_repeat(self, player):
        f = _write(player.root / "1.mp3")
        player.p.play_files([f])
        _commands(player.mpv)
        assert player.p.control("seekto:95")
        assert player.p.control("shuffle")
        st = player.bus.get_last(lp.TOPIC_STATE)[0]
        assert st["shuffle"] is True and st["repeat"] == "off"
        assert player.p.control("shuffle")
        modes = []
        for _ in range(3):
            assert player.p.control("repeat")
            modes.append(player.bus.get_last(lp.TOPIC_STATE)[0]["repeat"])
        assert modes == ["all", "one", "off"]
        cmds = _commands(player.mpv)
        assert ["seek", 95, "absolute"] in cmds
        assert ["playlist-shuffle"] in cmds and ["playlist-unshuffle"] in cmds
        assert ["set_property", "loop-playlist", "inf"] in cmds
        assert ["set_property", "loop-file", "inf"] in cmds
        assert player.p.control("seekto:x") is False

    def test_up_next(self, player):
        p = player.p
        files = [player.root / f"{i}.mp3" for i in range(4)]
        assert p.up_next() is None
        assert p.play_files(files, 0, "")
        p._props.update({"path": str(files[2]), "playlist-pos": 2, "idle-active": False})
        assert p.up_next() == {"shuffle": False, "items": [{"title": "3", "file": "3.mp3"}]}
        p._repeat = "all"
        assert [i["title"] for i in p.up_next(5)["items"]] == ["3", "0", "1"]
        p._shuffle = True
        assert p.up_next() == {"shuffle": True, "items": []}
        # A new list starts in order again.
        assert p.play_files(files, 0, "") and p.up_next()["shuffle"] is False

    def test_long_playlist_keeps_the_chosen_track(self, player, monkeypatch):
        monkeypatch.setattr(lp, "MAX_PLAYLIST", 4)
        files = [player.root / f"{i}.mp3" for i in range(10)]
        for start in (0, 5, 9):
            assert player.p.play_files(files, start)
            cmds = _commands(player.mpv)
            pos = [c[2] for c in cmds if c[:2] == ["set_property", "playlist-pos"]] or [0]
            assert len(player.p._queue) == 4
            assert player.p._queue[pos[0]] == str(files[start])

    def test_restarted_mpv_forgets_shuffle_and_repeat(self, player):
        assert player.p.play_files([player.root / "1.mp3"])
        assert player.p.control("shuffle") and player.p.control("repeat")
        assert player.p.state()["shuffle"] and player.p.state()["repeat"] == "all"
        with player.p._lock:
            player.p._close_locked()        # mpv died
        player.p._ensure()
        st = player.p.state()
        assert st["shuffle"] is False and st["repeat"] == "off"

    def test_inactive_player_ignores_media_keys(self, player):
        player.bus.publish("bt.cmd.media", "next")
        assert player.procs == []


class TestPlayerWithOthers:
    def test_async_bus_start_does_not_pause_itself(self, tmp_path):
        """main.py runs the bus with async_dispatch: the "pause" meant for the
        phone was delivered after the player had taken the keys — it paused
        itself and the phone played on."""
        import time
        bus = EventBus(async_dispatch=True)
        a, b = socket.socketpair()
        phone = []
        bus.subscribe("bt.cmd.media_phone", lambda t, v, ts: phone.append(v))
        p = lp.LocalPlayer(bus, tmp_path, ipc_path=str(tmp_path / "s"),
                           popen=lambda argv, **kw: FakeProc(), connect=lambda path: a)
        assert p.play_files([_write(tmp_path / "1.mp3")])
        deadline = time.monotonic() + 3
        while not phone and time.monotonic() < deadline:
            time.sleep(0.01)
        assert phone == ["pause"]
        assert ["set_property", "pause", True] not in _commands(b)
        a.close()
        b.close()

    def _playing(self, player):
        f = _write(player.root / "1.mp3")
        player.p.play_files([f])
        for name, data in (("path", str(f)), ("pause", False), ("idle-active", False)):
            player.p.handle_event({"event": "property-change", "name": name, "data": data})
        _commands(player.mpv)

    def test_phone_call_pauses_and_resumes(self, player):
        self._playing(player)
        player.bus.publish("audio.phone_call", True)
        assert _commands(player.mpv) == [["set_property", "pause", True]]
        player.bus.publish("audio.phone_call", False)
        assert _commands(player.mpv) == [["set_property", "pause", False]]
        # Paused by the driver: a call must not start it.
        player.p.handle_event({"event": "property-change", "name": "pause", "data": True})
        player.bus.publish("audio.phone_call", True)
        player.bus.publish("audio.phone_call", False)
        assert _commands(player.mpv) == []

    def test_video_has_the_keys_before_the_player(self, player):
        self._playing(player)
        player.bus.publish("video.state", {"active": True})
        player.bus.publish("bt.cmd.media", "next")
        assert _commands(player.mpv) == []


def test_play_button_reaches_the_phone():
    """input.play_pause had only the MP3 player as a listener."""
    from src.input.input_bridge import InputBridge
    bus, seen = EventBus(), []
    bus.subscribe("bt.cmd.media", lambda t, v, ts: seen.append(v))
    InputBridge(bus)
    bus.publish("input.play_pause", True)
    assert seen == ["playpause"]


class TestVideoSource:
    """MusicService: who owns the music while a jw.org video is on."""

    VIDEOS = [{"id": f"v{i}", "title": f"Film {i}", "url": f"https://cfp2.jw-cdn.org/{i}.mp4",
               "poster": "", "height": 720, "duration": 100} for i in range(3)]

    @pytest.fixture
    def svc(self, tmp_path):
        bus = EventBus()
        phone = []
        bus.subscribe("bt.cmd.media_phone", lambda t, v, ts: phone.append(v))
        s = wm.MusicService(ml.MusicLibrary(str(tmp_path)), None, event_bus=bus, video=SimpleNamespace(
            category=lambda cat, lang: {"ok": True, "videos": self.VIDEOS}))
        assert s.play_video("Cat", "v1")["ok"]
        return SimpleNamespace(s=s, bus=bus, phone=phone,
                               epoch=lambda: s.video_now["epoch"],
                               cmd=lambda: (s.video_payload()["cmd"] or {}).get("action"),
                               seq=lambda: (s.video_payload()["cmd"] or {}).get("seq", 0),
                               src=lambda: now_playing.snapshot(bus.get_last))

    def test_start_silences_the_phone_and_owns_the_cards(self, svc):
        assert svc.phone == ["pause"]
        now = svc.src()
        assert now["source"] == "video" and now["title"] == "Film 1" and now["playing"]
        assert svc.s.video_report(svc.epoch(), True, 12.34, 100.5)
        assert svc.src()["position"] == 12300 and svc.src()["duration"] == 100500
        svc.s.stop_video()
        assert svc.src()["source"] == "bt" and svc.s.video_payload() is None

    def test_wheel_commands(self, svc):
        svc.bus.publish("bt.cmd.media", "playpause")
        assert svc.cmd() == "pause" and svc.src()["playing"] is False
        svc.bus.publish("bt.cmd.media", "playpause")
        assert svc.cmd() == "play"
        svc.s.video_report(svc.epoch(), True, 50, 100, svc.seq())
        svc.bus.publish("bt.cmd.media", "previous")
        assert svc.cmd() == "seekto:0" and svc.s.video_now["id"] == "v1"
        svc.s.video_report(svc.epoch(), True, 1, 100, svc.seq())
        svc.bus.publish("bt.cmd.media", "previous")
        assert svc.s.video_now["id"] == "v0"
        svc.bus.publish("bt.cmd.media", "next")
        svc.bus.publish("bt.cmd.media", "next")
        svc.bus.publish("bt.cmd.media", "next")
        assert svc.s.video_now["id"] == "v2"          # the last one stays
        assert not svc.s.video_command("shuffle")

    def test_phone_takes_over_and_play_takes_back(self, svc):
        svc.bus.publish("bt.media_playing", True)
        assert svc.cmd() == "pause" and svc.src()["source"] == "bt"
        # A report sent before the pause got there must not take it back.
        assert svc.s.video_report(svc.epoch(), True, 20, 100, 0)
        assert svc.src()["source"] == "bt" and svc.phone == ["pause"]
        svc.s.video_report(svc.epoch(), False, 20, 100, svc.seq())
        # The wheel is the phone's now; the player card still has the video.
        seq = svc.seq()
        svc.bus.publish("bt.cmd.media", "next")
        assert svc.seq() == seq and svc.s.video_state()["active"] is False
        assert svc.s.video_command("play")
        svc.s.video_report(svc.epoch(), True, 20, 100, svc.seq())
        assert svc.src()["source"] == "video" and svc.phone == ["pause", "pause"]

    def test_phone_call(self, svc):
        svc.bus.publish("audio.phone_call", True)
        assert svc.cmd() == "pause"
        svc.bus.publish("audio.phone_call", False)
        assert svc.cmd() == "play"

    def test_report_is_checked(self, svc):
        for bad in (None, True, "x", svc.epoch() + 1):
            assert not svc.s.video_report(bad, True, 1, 1)
        assert svc.s.video_report(svc.epoch(), True, float("nan"), "x")
        assert svc.src()["position"] == 0 and svc.src()["duration"] == 100000


def test_every_consumer_sees_the_local_player():
    """The second display and the ESP32 showed the phone's track while the
    MP3 player played; the volume adjust was Android Auto's."""
    from src.audio import dsp
    from src.dashboard.esp32_link import Esp32DisplayLink
    from src.dashboard.small_viewer import SmallDisplayServer
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86")
    link = Esp32DisplayLink(cfg, bus)
    bus.publish("audio.source_changed", "android_auto")
    bus.publish("bt.media_title", "Z telefonu")
    assert "TITLE:Z telefonu\n" in link.pending_lines()
    bus.publish("music.state", {"active": True, "playing": True, "title": "Z BCM", "artist": "A",
                                "position": 61.0, "duration": 120.0})
    assert link.pending_lines() == ["SRC:BCM\n", "TITLE:Z BCM\n", "ARTIST:A\n", "PLAY:1\n",
                                    "DUR:120\n", "POS:61\n"]
    small = SmallDisplayServer.__new__(SmallDisplayServer)
    small._event_bus = bus
    small._config = cfg
    data = small._get_data()
    assert data["bt_media_title"] == "Z BCM" and data["media_source"] == "local"
    bus.publish("music.state", {"active": False})
    assert "SRC:AA\n" in link.pending_lines()
    assert dsp.resolve_active_source(True, True, None, own_playing=True) is None


def test_bluetooth_leaves_keys_to_active_local_player():
    from src.multimedia.bluetooth import BluetoothManager
    calls = []
    fake = SimpleNamespace(_event_bus=EventBus(), _avrcp_control=lambda a: calls.append(a))
    fake._event_bus.publish("music.state", {"active": True})
    BluetoothManager._on_cmd_media(fake, "bt.cmd.media", "next", 0)
    assert calls == []
    fake._event_bus.publish("music.state", {"active": False})
    BluetoothManager._on_cmd_media(fake, "bt.cmd.media", "next", 0)
    assert calls == ["next"]


# ── routes ───────────────────────────────────────────────────────────────
def _as(addr, host="10.0.0.1:5002"):
    return {"environ_base": {"REMOTE_ADDR": addr}, "environ_overrides": {"HTTP_HOST": host}}


KIOSK = _as("127.0.0.1", host="localhost:5002")
PHONE = _as("10.0.0.23")


class FakePlayer:
    def __init__(self):
        self.played = None
        self.actions = []

    def play_files(self, files, start, folder):
        self.played = ([Path(f).name for f in files], start, folder)
        return True

    def control(self, action):
        self.actions.append(action)
        return True

    def state(self):
        return {"active": False}


@pytest.fixture
def music_app(tmp_path, monkeypatch):
    monkeypatch.setattr(wv, "subprocess", SimpleNamespace(
        run=None, Popen=None, PIPE=-1, DEVNULL=-3, STDOUT=-2, TimeoutExpired=Exception))
    bus = EventBus()
    cfg = BCMConfig(platform_override="x86")
    cfg.save = lambda path=None: None
    cfg._data.pop("dashboard", None)
    cfg._data.pop("music", None)
    cfg.set("dashboard.remote_access", "tracking")
    cfg.set("dashboard.pilot", {"enabled": True, "devices_path": str(tmp_path / "p.json")})
    viewer = WebViewer(host="127.0.0.1", port=5099, event_bus=bus, config=cfg)
    lib = ml.MusicLibrary(str(tmp_path / "lib"))
    player = FakePlayer()
    viewer._music = wm.MusicService(lib, player, usb=ml.UsbSticks(runner=FakeRun(),
                                                                  mount_base=str(tmp_path / "m")),
                                    jw=ml.JwOrg(fetch=lambda u: _jw_body()),
                                    jobs=ml.Jobs(lib, free_fn=lambda p: 10 ** 12))
    client = viewer._build_app().test_client()
    viewer._pilot_pairing.start()
    token = viewer._pilot_pairing.pair(viewer._pilot_pairing.kiosk_pin()["pin"])["token"]
    return SimpleNamespace(client=client, viewer=viewer, player=player, root=tmp_path / "lib",
                           token=token, bus=bus)


def _post(c, url, body, who, token=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    return c.post(url, data=json.dumps(body), content_type="application/json",
                  headers=headers, **who)


class TestMusicRoutes:
    def test_auth(self, music_app):
        c = music_app.client
        assert c.get("/api/music/list", **KIOSK).status_code == 200
        assert c.get("/api/music/list", **PHONE).status_code == 401
        hdr = {"Authorization": "Bearer " + music_app.token}
        assert c.get("/api/music/list", headers=hdr, **PHONE).status_code == 200
        assert c.get("/api/music/list", headers=hdr, **_as("8.8.8.8")).status_code == 403

    def test_play_file_plays_its_folder(self, music_app):
        for n in ("1 a.mp3", "2 b.mp3", "3 c.mp3"):
            _write(music_app.root / "Album" / n)
        r = _post(music_app.client, "/api/music/play", {"path": "Album/2 b.mp3"}, KIOSK)
        assert r.status_code == 200 and r.get_json()["index"] == 1
        assert music_app.player.played == (["1 a.mp3", "2 b.mp3", "3 c.mp3"], 1, "Album")
        assert _post(music_app.client, "/api/music/play", {"path": "../x"}, KIOSK).status_code == 404
        r = _post(music_app.client, "/api/music/control", {"action": "rm -rf"}, KIOSK)
        assert r.status_code == 400
        assert _post(music_app.client, "/api/music/control", {"action": "next"},
                     PHONE, music_app.token).status_code == 200
        assert music_app.player.actions == ["next"]

    def test_tree_tracks_and_scoped_play(self, music_app):
        c = music_app.client
        for n in ("A/1 a.mp3", "A/CD2/2 b.mp3", "B/3 c.mp3"):
            _write(music_app.root / n)
        tree = c.get("/api/music/tree", **KIOSK).get_json()["tree"]
        assert tree["total"] == 3 and [x["name"] for x in tree["children"]] == ["A", "B"]
        out = c.get("/api/music/tracks?path=A", **KIOSK).get_json()
        assert [t["path"] for t in out["tracks"]] == ["A/1 a.mp3", "A/CD2/2 b.mp3"]
        assert "free_bytes" in out
        assert c.get("/api/music/tracks?path=../x", **KIOSK).status_code == 404
        assert c.get("/api/music/tree", **PHONE).status_code == 401
        # A track from the flat list: the whole visible list, from it.
        r = _post(c, "/api/music/play", {"path": "A/CD2/2 b.mp3", "scope": ""}, KIOSK)
        assert r.status_code == 200
        assert music_app.player.played == (["1 a.mp3", "2 b.mp3", "3 c.mp3"], 1, "")
        r = _post(c, "/api/music/play", {"path": "", "scope": "", "q": "3 c"}, KIOSK)
        assert music_app.player.played == (["3 c.mp3"], 0, "")
        # Not in the filtered list / scope outside the library: refused.
        r = _post(c, "/api/music/play", {"path": "A/1 a.mp3", "scope": "", "q": "3 c"}, KIOSK)
        assert r.status_code == 404
        r = _post(c, "/api/music/play", {"path": "A/1 a.mp3", "scope": "../"}, KIOSK)
        assert r.status_code == 404
        assert c.get("/api/music/queue", **KIOSK).get_json() == {"ok": True, "queue": None}

    def test_jw_video_play_and_stop(self, music_app):
        from src.multimedia import jw_video as jv
        from tests.test_jw_video import _cat, _media
        svc = music_app.viewer._music
        svc.video = jv.JwVideo(fetch=lambda url: _cat(media=[_media(1)]))
        c = music_app.client
        out = c.get("/api/music/jwvideo?cat=LatestVideos", **KIOSK).get_json()
        assert out["ok"] and out["now"] is None and out["videos"][0]["id"] == "pub-jwb_1_VIDEO"
        assert c.get("/api/music/jwvideo?cat=../x", **KIOSK).status_code == 404
        # Unknown id / a URL from the client is never used.
        r = _post(c, "/api/music/jwvideo/play",
                  {"cat": "LatestVideos", "id": "nope", "url": "https://evil"}, KIOSK)
        assert r.status_code == 404 and svc.video_now is None
        r = _post(c, "/api/music/jwvideo/play", {"cat": "LatestVideos", "id": "pub-jwb_1_VIDEO"},
                  PHONE, music_app.token)
        assert r.status_code == 200
        now = svc.video_now
        assert now["url"] == "https://cfp2.jw-cdn.org/a/1_r720P.mp4" and now["epoch"] > 0
        assert music_app.viewer._get_dashboard_data()["jw_video"] == {
            **now, "cmd": None, "play": True, "pos": 0.0}
        r = _post(c, "/api/music/jwvideo/play", {"cat": "LatestVideos", "id": "pub-jwb_1_VIDEO"},
                  KIOSK)
        assert svc.video_now["epoch"] > now["epoch"]
        # The card's buttons drive the video, not the MP3 player behind it.
        assert _post(c, "/api/music/control", {"action": "pause"}, KIOSK).status_code == 200
        assert svc.video_payload()["cmd"]["action"] == "pause"
        assert "pause" not in music_app.player.actions
        body = {"epoch": svc.video_now["epoch"], "playing": False, "position": 7, "duration": 90,
                "seq": svc.video_payload()["cmd"]["seq"]}
        assert _post(c, "/api/music/jwvideo/state", body, PHONE).status_code == 401
        assert _post(c, "/api/music/jwvideo/state", body, KIOSK).status_code == 200
        assert _post(c, "/api/music/jwvideo/state", {**body, "epoch": 1}, KIOSK).status_code == 409
        video = c.get("/api/music/state", **KIOSK).get_json()["video"]
        assert video["position"] == 7 and video["playing"] is False
        assert _post(c, "/api/music/jwvideo/stop", {}, PHONE).status_code == 401
        assert _post(c, "/api/music/jwvideo/stop", {}, KIOSK).status_code == 200
        assert svc.video_now is None
        assert music_app.viewer._get_dashboard_data()["jw_video"] is None

    def test_usb_copy_flow(self, music_app):
        c = music_app.client
        sticks = c.get("/api/music/usb", **KIOSK).get_json()["sticks"]
        assert [s["id"] for s in sticks] == ["sdb1", "sdc"] and "mountpoint" not in sticks[0]
        root = music_app.viewer._music.usb.root("sdb1")
        _write(root / "Pop" / "x.mp3")
        assert c.get("/api/music/usb/browse?id=sdb1", **KIOSK).get_json()["dirs"] == [{"name": "Pop"}]
        r = _post(c, "/api/music/usb/copy", {"id": "sdb1", "paths": ["Pop"]}, KIOSK)
        assert r.get_json()["ok"]
        _wait(music_app.viewer._music.jobs)
        assert (music_app.root / "Pop" / "x.mp3").exists()
        assert _post(c, "/api/music/usb/copy", {"id": "sdz9", "paths": ["Pop"]}, KIOSK).status_code == 404

    def test_jw_listing_hides_urls(self, music_app):
        r = music_app.client.get("/api/music/jw?pub=sjjm&lang=P", **KIOSK).get_json()
        assert r["ok"] and r["tracks"][0] == {"track": 1, "title": "Pieśń 1", "size": 5,
                                              "duration": None}
        presets = music_app.client.get("/api/music/jw", **KIOSK).get_json()["presets"]
        assert presets[0]["pub"] == "sjjm"

    def test_post_requires_json(self, music_app):
        r = music_app.client.post("/api/music/control", data='{"action":"next"}',
                                  content_type="text/plain", **KIOSK)
        assert r.status_code == 400

    def test_disabled_is_404(self, music_app):
        music_app.viewer._music = None
        c = music_app.viewer._build_app().test_client()
        assert c.get("/api/music/list", **KIOSK).status_code == 404

    def test_payload_uses_local_player_while_active(self, music_app):
        bus = music_app.bus
        bus.publish("bt.media_title", "Phone song")
        data = music_app.viewer._get_dashboard_data()
        assert data["bt_media_title"] == "Phone song" and data["media_source"] == "bt"
        assert data["music_enabled"] is True and data["music"] is None
        bus.publish("music.state", {"active": True, "playing": True, "title": "Lokalny",
                                    "artist": "<b>x</b>", "position": 3.0, "duration": 9.0})
        data = music_app.viewer._get_dashboard_data()
        assert data["bt_media_title"] == "Lokalny" and data["media_source"] == "local"
        assert data["bt_media_playing"] is True and data["music"]["duration"] == 9.0
        # bt_media_* are AVRCP milliseconds — mpv's seconds are converted
        # (seconds made the A1 progress bar race and jump back).
        assert data["bt_media_position"] == 3000 and data["bt_media_duration"] == 9000

    def test_seekto_shuffle_repeat_actions(self, music_app):
        c = music_app.client
        for action in ("seekto:95", "shuffle", "repeat"):
            assert _post(c, "/api/music/control", {"action": action}, KIOSK).status_code == 200
        for bad in ("seekto:-5", "seekto:999999", "seekto:1e3", "seekto:", 5):
            assert _post(c, "/api/music/control", {"action": bad}, KIOSK).status_code == 400
        assert music_app.player.actions == ["seekto:95", "shuffle", "repeat"]


def test_load_settings():
    cfg = BCMConfig(platform_override="x86")
    cfg._data.pop("music", None)
    assert wm.load_settings(cfg) == {"enabled": False, "library_dir": ml.DEFAULT_LIBRARY,
                                     "inbox_dir": ml.DEFAULT_INBOX}
    cfg.set("music", {"enabled": True, "library_dir": " /srv/m ", "inbox_dir": ""})
    assert wm.load_settings(cfg) == {"enabled": True, "library_dir": "/srv/m",
                                     "inbox_dir": ""}


# ── browser downloads (jw.org on the BCM screen) ────────────────────────
class TestDownloadInbox:
    @pytest.fixture
    def env(self, tmp_path):
        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        lib.ensure()
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        box = ml.DownloadInbox(lib, str(inbox), clock=lambda: time.time() + 60)
        return lib, inbox, box

    def test_moves_settled_audio(self, env):
        lib, inbox, box = env
        _write(inbox / "001 Pieśń.mp3", b"a" * 100)
        added = box.sweep()
        assert added == ["jw.org/Pobrane/001 Pieśń.mp3"]
        assert (lib.root / added[0]).read_bytes() == b"a" * 100
        assert not (inbox / "001 Pieśń.mp3").exists()
        assert box.recent == added

    def test_skips_partial_fresh_hidden_and_other(self, env, tmp_path):
        lib, inbox, _ = env
        _write(inbox / "a.mp3.crdownload")
        _write(inbox / ".ukryty.mp3")
        _write(inbox / "ulotka.pdf")
        fresh = ml.DownloadInbox(lib, str(inbox), clock=time.time)
        _write(inbox / "nowy.mp3")
        assert fresh.sweep() == []          # just written: not settled yet
        assert (inbox / "nowy.mp3").exists() and (inbox / "ulotka.pdf").exists()

    def test_never_follows_a_symlink(self, env, tmp_path):
        lib, inbox, box = env
        secret = _write(tmp_path / "secret.mp3", b"tajne")
        (inbox / "link.mp3").symlink_to(secret)
        assert box.sweep() == []
        assert secret.read_bytes() == b"tajne"
        assert not (lib.root / "jw.org" / "Pobrane" / "link.mp3").exists()

    def test_name_clash_gets_suffix(self, env):
        lib, inbox, box = env
        _write(lib.root / "jw.org" / "Pobrane" / "a.mp3", b"old")
        _write(inbox / "a.mp3", b"new")
        assert box.sweep() == ["jw.org/Pobrane/a (2).mp3"]
        assert (lib.root / "jw.org/Pobrane/a.mp3").read_bytes() == b"old"

    def test_zip_unpacks_audio_flat(self, env):
        import zipfile
        lib, inbox, box = env
        with zipfile.ZipFile(inbox / "sjjm_P.zip", "w") as zf:
            zf.writestr("sjjm_P_001.mp3", b"1")
            zf.writestr("../../evil.mp3", b"2")
            zf.writestr("sub/dir/003.mp3", b"3")
            zf.writestr("readme.txt", b"x")
        added = sorted(box.sweep())
        assert added == ["jw.org/Pobrane/sjjm_P/003.mp3", "jw.org/Pobrane/sjjm_P/evil.mp3",
                         "jw.org/Pobrane/sjjm_P/sjjm_P_001.mp3"]
        assert not (lib.root.parent / "evil.mp3").exists()
        assert not (inbox / "sjjm_P.zip").exists()

    def test_bad_zip_is_parked(self, env):
        _, inbox, box = env
        _write(inbox / "zly.zip", b"not a zip")
        assert box.sweep() == []
        assert (inbox / ".zly.zip.pominiety").exists()
        assert box.sweep() == []            # not retried

    def test_damaged_zip_entry_is_parked_not_retried(self, env):
        """zlib.error used to escape: a new copy of track 1 on every sweep."""
        import zipfile
        lib, inbox, box = env
        path = inbox / "album.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("1.mp3", b"dobry" * 100)
            zf.writestr("2.mp3", bytes(range(256)) * 40)
            offset = zf.getinfo("2.mp3").header_offset
        raw = bytearray(path.read_bytes())
        raw[offset + 35:offset + 60] = b"\xff" * 25       # inside the deflate stream
        path.write_bytes(raw)
        assert box.sweep() == ["jw.org/Pobrane/album/1.mp3"]
        assert not path.exists() and (inbox / ".album.zip.pominiety").exists()
        assert box.sweep() == []
        assert [p.name for p in lib.root.rglob("*.mp3")] == ["1.mp3"]

    def test_no_space_parks_file(self, env, monkeypatch):
        lib, inbox, box = env
        monkeypatch.setattr(lib, "free_bytes", lambda: 10)
        _write(inbox / "a.mp3")
        assert box.sweep() == []
        assert (inbox / ".a.mp3.pominiety").exists()

    def test_missing_inbox(self, tmp_path):
        lib = ml.MusicLibrary(str(tmp_path / "lib"))
        assert ml.DownloadInbox(lib, str(tmp_path / "brak")).sweep() == []
