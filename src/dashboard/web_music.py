"""HTTP API of the local music player and library (``/api/music/*``).

Used by the "Muzyka" tab of the Pilot WWW page — on a paired phone, and in
the kiosk (the same page in an overlay, ``/pilot?kiosk=1``). Who may call:

* the kiosk on this machine (web_viewer ``_kiosk_request``: loopback with a
  loopback Host/Origin), or
* a phone paired with the pilot (``Authorization: Bearer <token>``,
  src/dashboard/web_pilot.py).

The network policy lets these routes through only when the pilot is
enabled (they are in web_viewer ``_PILOT_ENDPOINTS``), and every view
checks one of the two above itself. POSTs must be JSON (CORS preflight =
no CSRF from a foreign page). Every path in a request is relative to the
library or to a mounted stick and goes through
:func:`src.multimedia.music_library.safe_join`.

Configuration (``music``)::

    enabled: true
    library_dir: data/music
    inbox_dir: /var/lib/bcm-pobrane   # downloads of the kiosk browser (jw.org)
"""

from __future__ import annotations

import math
import re
import threading
import time
from typing import Any, Callable, Optional

from src.core.logger import get_logger
from src.multimedia import music_library as ml
from src.multimedia import now_playing
from src.multimedia.jw_video import JwVideo

log = get_logger("dashboard.web_music")

#: Endpoint names (for the network policy and the readonly classification).
GET_ENDPOINTS = frozenset({"api_music_state", "api_music_list", "api_music_usb",
                           "api_music_usb_browse", "api_music_jw", "api_music_tree",
                           "api_music_tracks", "api_music_queue", "api_music_jwvideo"})
POST_ENDPOINTS = frozenset({"api_music_play", "api_music_control", "api_music_delete",
                            "api_music_usb_copy", "api_music_usb_eject",
                            "api_music_jw_download", "api_music_job_cancel",
                            "api_music_jwvideo_play", "api_music_jwvideo_stop",
                            "api_music_jwvideo_state"})
ENDPOINTS = GET_ENDPOINTS | POST_ENDPOINTS
CONTROL_ACTIONS = ("play", "pause", "playpause", "next", "previous", "stop",
                   "seek:-30", "seek:-10", "seek:10", "seek:30", "shuffle", "repeat")
#: "seekto:<s>" — tap on the progress bar (absolute position, whole seconds).
_SEEKTO = re.compile(r"seekto:[0-9]{1,5}")


def load_settings(cfg: Any) -> dict:
    def get(key, default):
        try:
            v = cfg.get(key, default) if cfg is not None else default
        except Exception:
            return default
        return default if v is None else v

    path = get("music.library_dir", ml.DEFAULT_LIBRARY)
    if not isinstance(path, str) or not path.strip():
        path = ml.DEFAULT_LIBRARY
    inbox = get("music.inbox_dir", ml.DEFAULT_INBOX)
    if not isinstance(inbox, str) or not inbox.strip():
        inbox = ""      # "" = no sweeping of browser downloads
    return {"enabled": get("music.enabled", False) is True, "library_dir": path.strip(),
            "inbox_dir": inbox.strip()}


class MusicService:
    """Library + USB + jw.org + jobs + player, built once per viewer."""

    def __init__(self, library: ml.MusicLibrary, player: Any, *,
                 usb: Optional[ml.UsbSticks] = None, jw: Optional[ml.JwOrg] = None,
                 jobs: Optional[ml.Jobs] = None,
                 inbox: Optional[ml.DownloadInbox] = None,
                 video: Optional[JwVideo] = None, event_bus: Any = None):
        self.library = library
        self.player = player
        self.usb = usb or ml.UsbSticks()
        self.jw = jw or ml.JwOrg()
        self.jobs = jobs or ml.Jobs(library)
        #: Browser downloads (jw.org opened on the BCM screen), or None.
        self.inbox = inbox
        #: jw.org video catalogue (the kiosk streams the chosen file).
        self.video = video or JwVideo()
        #: The video the BCM screen should play — ``{"epoch", "id", "title",
        #: "url", "poster", "height"}`` or None. Set from the kiosk OR a
        #: paired phone, read by the kiosk from the dashboard payload
        #: (``jw_video``, :meth:`video_payload`), so either can start it. The URL always comes
        #: from the server's own catalogue answer, never from the client.
        self.video_now: Optional[dict] = None
        self._video_epoch = 0
        self._video_lock = threading.Lock()
        #: The category it was picked from (NEXT / PREVIOUS walk it).
        self._video_list: list = []
        self._video_index = 0
        self._video_cmd: Optional[dict] = None
        self._video_seq = 0
        self._video_playing = False
        self._video_owns = False        # it is the music source now
        self._video_by_call = False     # paused by a phone call
        self._video_pos = self._video_dur = 0.0
        self._video_pos_at: Optional[float] = None      # monotonic of the report
        self._bus = event_bus
        if event_bus is not None:
            event_bus.subscribe("bt.cmd.media", self._on_media_cmd)
            event_bus.subscribe("bt.media_playing", self._on_phone_playing)
            event_bus.subscribe("audio.phone_call", self._on_phone_call)

    # -- jw.org video ---------------------------------------------------
    # The picture is drawn by the kiosk (components/jw_video.js); this side
    # decides WHAT plays and who owns the media keys. ``video.state`` on the
    # bus (now_playing.py) is active while the video is the music source:
    # from play_video() until it is stopped, or until the phone starts
    # playing — then the video only pauses and stays on the player screen,
    # and "play" there takes the music back.

    def play_video(self, cat: Any, vid: Any, lang: Any = "P") -> dict:
        """Look ``vid`` up in category ``cat`` and make it the screen's video."""
        if not isinstance(vid, str) or not vid:
            return {"ok": False, "error": "not_found"}
        listing = self.video.category(cat, lang)
        if not listing.get("ok"):
            return listing
        videos = listing["videos"]
        idx = next((i for i, v in enumerate(videos) if v["id"] == vid), None)
        if idx is None:
            return {"ok": False, "error": "not_found"}
        return {"ok": True, "video": self._start_video(videos, idx)}

    def _start_video(self, videos: list, idx: int) -> dict:
        hit = videos[idx]
        with self._video_lock:
            # Wall-clock ms: still grows after a BCM restart, so the kiosk
            # never takes a new video for one it already closed.
            self._video_epoch = max(self._video_epoch + 1, int(time.time() * 1000))
            now = {"epoch": self._video_epoch, "id": hit["id"], "title": hit["title"],
                   "url": hit["url"], "poster": hit["poster"], "height": hit["height"]}
            self.video_now = now
            self._video_list, self._video_index = list(videos), idx
            self._video_cmd = None
            self._video_playing, self._video_owns = True, True
            self._video_by_call = False
            self._video_pos, self._video_dur = 0.0, float(hit.get("duration") or 0)
            self._video_pos_at = None       # nothing plays before the first report
        self._silence_others()
        self._publish_video()
        log.info("jw.org video on the BCM screen: %s", hit["id"])
        return now

    def _silence_others(self) -> None:
        """The video starts: the MP3 player and the phone pause."""
        if self.player is not None:
            try:
                if self.player.state().get("playing"):
                    self.player.control("pause")
            except Exception:
                log.debug("Pausing the local player failed", exc_info=True)
        if self._bus is not None:
            self._bus.publish(now_playing.TOPIC_PHONE_CMD, "pause")

    def stop_video(self) -> None:
        with self._video_lock:
            self.video_now = None
            self._video_cmd = None
            self._video_playing = self._video_owns = self._video_by_call = False
        self._publish_video()

    def video_state(self, live: bool = False) -> Optional[dict]:
        """The video for the player page's "Teraz gra" card, or None. ``live``
        carries the position on since the kiosk's last report (every 5 s)."""
        with self._video_lock:
            if self.video_now is None:
                return None
            pos = self._video_pos
            if live and self._video_playing and self._video_pos_at is not None:
                pos += max(0.0, time.monotonic() - self._video_pos_at)
                if self._video_dur > 0:
                    pos = min(pos, self._video_dur)
            return {"id": self.video_now["id"], "title": self.video_now["title"],
                    "active": self._video_owns, "playing": self._video_playing,
                    "position": round(pos, 1), "duration": self._video_dur}

    def video_payload(self) -> Optional[dict]:
        """``jw_video`` of the dashboard payload: the video, the last command
        for its player (``cmd``: ``{"seq", "action"}`` or None), and where a
        reloaded kiosk page should pick it up (``play`` / ``pos``)."""
        with self._video_lock:
            if self.video_now is None:
                return None
            return {**self.video_now, "cmd": self._video_cmd,
                    "play": self._video_playing, "pos": self._video_pos}

    def video_command(self, action: str) -> bool:
        """play / pause / playpause / stop / next / previous / seek:±N /
        seekto:N for the video. False = nothing to control, or the action
        makes no sense for a video (shuffle, repeat)."""
        with self._video_lock:
            if self.video_now is None:
                return False
            videos, idx, pos = self._video_list, self._video_index, self._video_pos
            playing = self._video_playing
        if action == "stop":
            self.stop_video()
            return True
        if action == "playpause":
            action = "pause" if playing else "play"
        if action == "next":
            if idx + 1 >= len(videos):
                return False
            self._start_video(videos, idx + 1)
            return True
        if action == "previous":
            # Like the MP3 player: more than 3 s in → back to the start.
            if pos <= 3 and idx > 0:
                self._start_video(videos, idx - 1)
                return True
            action = "seekto:0"
        if action not in ("play", "pause") and not action.startswith(("seek:", "seekto:")):
            return False
        with self._video_lock:
            if self.video_now is None:
                return False
            self._video_by_call = False
            self._send_video_locked(action)
        self._publish_video()
        return True

    def _send_video_locked(self, action: str) -> None:
        # Shown at once; what really plays comes back through video_report().
        if action in ("play", "pause"):
            self._video_playing = action == "play"
        self._video_seq += 1
        self._video_cmd = {"seq": self._video_seq, "action": action}

    def video_report(self, epoch: Any, playing: Any, position: Any, duration: Any,
                     seq: Any = 0) -> bool:
        """The kiosk's player says what it does. ``seq`` = the last command it
        has carried out: a report sent before the newest one (say "playing",
        while the phone has just taken over) only updates the position.
        False = not this video."""
        def num(v: Any) -> float:
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) \
                and math.isfinite(v) and 0 <= v < 360000
            return round(float(v), 1) if ok else 0.0

        with self._video_lock:
            if self.video_now is None or isinstance(epoch, bool) \
                    or epoch != self.video_now["epoch"]:
                return False
            fresh = self._video_cmd is None or seq == self._video_cmd["seq"]
            started = fresh and playing is True and not self._video_owns
            if fresh:
                self._video_playing = playing is True
            if started:
                self._video_owns = True        # "play" pressed after the phone took over
            self._video_pos, self._video_dur = num(position), num(duration) or self._video_dur
            self._video_pos_at = time.monotonic()
        if started:
            self._silence_others()
        self._publish_video()
        return True

    def _publish_video(self) -> None:
        if self._bus is None:
            return
        st = self.video_state() or {}
        self._bus.publish(now_playing.TOPIC_VIDEO, {
            "active": st.get("active", False),
            "playing": st.get("active", False) and st.get("playing", False),
            "title": st.get("title", ""), "artist": "jw.org" if st else "", "album": "",
            "position": st.get("position", 0.0), "duration": st.get("duration", 0.0)})

    def _on_media_cmd(self, topic: str, value: Any, timestamp: float) -> None:
        # The steering wheel / A1 buttons, while the video owns the music.
        with self._video_lock:
            owns = self._video_owns
        if owns and isinstance(value, str):
            self.video_command(value.strip().lower())

    def _on_phone_playing(self, topic: str, value: Any, timestamp: float) -> None:
        # The phone starts playing: the video pauses and hands the keys back.
        if value is not True:
            return
        with self._video_lock:
            if not self._video_owns:
                return
            self._video_owns = self._video_by_call = False
            self._send_video_locked("pause")
        self._publish_video()

    def _on_phone_call(self, topic: str, value: Any, timestamp: float) -> None:
        # A call: nobody wants the video over the caller; resume afterwards.
        with self._video_lock:
            if value and self._video_owns and self._video_playing:
                self._video_by_call = True
                self._send_video_locked("pause")
            elif not value and self._video_by_call:
                self._video_by_call = False
                self._send_video_locked("play")
            else:
                return
        self._publish_video()


def register_routes(app: Any, *, service: Optional[MusicService],
                    authorized: Callable[[], bool]) -> None:
    """Add ``/api/music/*``. ``authorized()`` = kiosk or a paired phone
    (evaluated per request by web_viewer). ``service`` None = feature off:
    every route answers 404."""
    from flask import jsonify, request

    def gate():
        """None = go on; else the error response."""
        if service is None:
            return jsonify({"ok": False, "error": "disabled"}), 404
        if not authorized():
            return jsonify({"ok": False, "error": "unpaired"}), 401
        return None

    def body() -> Optional[dict]:
        if not request.is_json or (request.content_length or 0) > 64 * 1024:
            return None
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else None

    def reply(obj, status=200):
        resp = jsonify(obj)
        resp.headers["Cache-Control"] = "no-store"
        return resp, status

    @app.route("/api/music/state")
    def api_music_state():
        refused = gate()
        if refused:
            return refused
        return reply({"ok": True, "player": service.player.state() if service.player else None,
                      "video": service.video_state(live=True),
                      "job": service.jobs.state(),
                      "free_bytes": service.library.free_bytes(),
                      "inbox": ({"recent": service.inbox.recent[-5:]}
                                if service.inbox is not None else None)})

    @app.route("/api/music/list")
    def api_music_list():
        refused = gate()
        if refused:
            return refused
        out = service.library.list(request.args.get("path", ""))
        if out is None:
            return reply({"ok": False, "error": "not_found"}, 404)
        return reply({"ok": True, **out})

    @app.route("/api/music/tree")
    def api_music_tree():
        """Folder tree with track counts (left column of the player)."""
        refused = gate()
        if refused:
            return refused
        return reply({"ok": True, "tree": service.library.tree()})

    @app.route("/api/music/tracks")
    def api_music_tracks():
        """Every track under ``path`` (subfolders included) as one flat
        list, optionally filtered by ``q`` — no digging through folders."""
        refused = gate()
        if refused:
            return refused
        out = service.library.search(request.args.get("path", ""), request.args.get("q", ""))
        if out is None:
            return reply({"ok": False, "error": "not_found"}, 404)
        return reply({"ok": True, **out, "free_bytes": service.library.free_bytes()})

    @app.route("/api/music/queue")
    def api_music_queue():
        """The next tracks of the playing list ("Następne")."""
        refused = gate()
        if refused:
            return refused
        player = service.player
        nxt = player.up_next(6) if player is not None and hasattr(player, "up_next") else None
        return reply({"ok": True, "queue": nxt})

    @app.route("/api/music/play", methods=["POST"])
    def api_music_play():
        refused = gate()
        if refused:
            return refused
        b = body()
        if b is None:
            return reply({"ok": False, "error": "json"}, 400)
        rel = b.get("path", "")
        target = ml.safe_join(service.library.root, rel) if isinstance(rel, str) else None
        if target is None or not target.exists():
            return reply({"ok": False, "error": "not_found"}, 404)
        recursive = b.get("recursive") is True
        scope = b.get("scope")
        if isinstance(scope, str):
            # The flat list of the player screen: queue exactly what it
            # shows (``scope`` folder with subfolders, filtered by ``q``)
            # and start at ``path`` (a file) or at the top (the folder).
            scope_dir = ml.safe_join(service.library.root, scope)
            if scope_dir is None or not scope_dir.is_dir():
                return reply({"ok": False, "error": "not_found"}, 404)
            files = service.library.playlist(scope, b.get("q", ""))
            folder_rel = ml.rel_of(service.library.root, scope_dir)
            start = 0
            if target.is_file():
                start = next((i for i, f in enumerate(files) if f.resolve() == target), -1)
                if start < 0:
                    return reply({"ok": False, "error": "not_found"}, 404)
        elif target.is_file():
            # A file: play its whole folder, starting at it.
            folder_rel = ml.rel_of(service.library.root, target.parent)
            files = ml.walk_audio(service.library.root, folder_rel, recursive=False)
            start = next((i for i, f in enumerate(files) if f.resolve() == target), 0)
        else:
            folder_rel = ml.rel_of(service.library.root, target)
            files = ml.walk_audio(service.library.root, folder_rel, recursive=recursive)
            start = 0
        if not files:
            return reply({"ok": False, "error": "no_audio"}, 404)
        if service.player is None or not service.player.play_files(files, start, folder_rel):
            return reply({"ok": False, "error": "player"}, 503)
        service.stop_video()        # one of the two plays, never both
        return reply({"ok": True, "count": len(files), "index": start})

    @app.route("/api/music/control", methods=["POST"])
    def api_music_control():
        refused = gate()
        if refused:
            return refused
        b = body()
        action = b.get("action") if b else None
        if not isinstance(action, str) or not (
                action in CONTROL_ACTIONS or _SEEKTO.fullmatch(action)):
            return reply({"ok": False, "error": "action"}, 400)
        # The "Teraz gra" card shows the video while there is one, so its
        # buttons drive the video.
        if service.video_now is not None:
            ok = service.video_command(action)
        else:
            ok = bool(service.player and service.player.control(action))
        return reply({"ok": ok}, 200 if ok else 409)

    @app.route("/api/music/delete", methods=["POST"])
    def api_music_delete():
        refused = gate()
        if refused:
            return refused
        b = body()
        if b is None or not isinstance(b.get("path"), str) or not b["path"].strip("/ "):
            return reply({"ok": False, "error": "path"}, 400)
        return reply({"ok": service.library.delete(b["path"])})

    # -- USB stick --
    @app.route("/api/music/usb")
    def api_music_usb():
        refused = gate()
        if refused:
            return refused
        return reply({"ok": True, "sticks": [
            {k: s[k] for k in ("id", "label", "size", "fstype", "mounted")}
            for s in service.usb.scan()]})

    @app.route("/api/music/usb/browse")
    def api_music_usb_browse():
        refused = gate()
        if refused:
            return refused
        out = service.usb.browse(request.args.get("id"), request.args.get("path", ""))
        if out is None:
            return reply({"ok": False, "error": "not_found"}, 404)
        return reply({"ok": True, **out})

    @app.route("/api/music/usb/copy", methods=["POST"])
    def api_music_usb_copy():
        refused = gate()
        if refused:
            return refused
        b = body()
        paths = b.get("paths") if b else None
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths) or not paths:
            return reply({"ok": False, "error": "paths"}, 400)
        root = service.usb.root(b.get("id"))
        if root is None:
            return reply({"ok": False, "error": "no_stick"}, 404)
        dest = b.get("dest", "")
        if not isinstance(dest, str):
            return reply({"ok": False, "error": "dest"}, 400)
        try:
            out = service.jobs.start_copy(root, paths, dest)
        except ValueError:
            return reply({"ok": False, "error": "dest"}, 400)
        return reply(out, 200 if out.get("ok") else 409)

    @app.route("/api/music/usb/eject", methods=["POST"])
    def api_music_usb_eject():
        refused = gate()
        if refused:
            return refused
        b = body()
        if b is None:
            return reply({"ok": False, "error": "json"}, 400)
        if service.jobs.state().get("state") == "running" and \
                service.jobs.state().get("kind") == "copy":
            return reply({"ok": False, "error": "busy"}, 409)
        return reply({"ok": service.usb.eject(b.get("id"))})

    # -- jw.org --
    @app.route("/api/music/jw")
    def api_music_jw():
        refused = gate()
        if refused:
            return refused
        if not request.args.get("pub"):
            return reply({"ok": True, "presets": list(ml.JW_PRESETS)})
        out = service.jw.tracks(request.args.get("pub"), request.args.get("lang", "P"))
        if not out.get("ok"):
            return reply(out, 502 if out.get("error") in ("network", "bad_response") else 404)
        # The URLs stay on BCM: the phone downloads nothing itself.
        return reply({**out, "tracks": [{k: t[k] for k in ("track", "title", "size", "duration")}
                                        for t in out["tracks"]]})

    @app.route("/api/music/jw/download", methods=["POST"])
    def api_music_jw_download():
        refused = gate()
        if refused:
            return refused
        b = body()
        if b is None:
            return reply({"ok": False, "error": "json"}, 400)
        tracks = b.get("tracks", [])
        if not isinstance(tracks, list) or len(tracks) > 2000:
            return reply({"ok": False, "error": "tracks"}, 400)
        listing = service.jw.tracks(b.get("pub"), b.get("lang", "P"))
        if not listing.get("ok"):
            return reply(listing, 502)
        out = service.jobs.start_download(listing, tracks)
        return reply(out, 200 if out.get("ok") else 409)

    # -- jw.org video (streamed by the kiosk: player screen, A1, beside AA) --
    @app.route("/api/music/jwvideo")
    def api_music_jwvideo():
        refused = gate()
        if refused:
            return refused
        out = service.video.category(request.args.get("cat", ""), request.args.get("lang", "P"))
        if not out.get("ok"):
            status = 502 if out.get("error") in ("network", "bad_response") else 404
            return reply(out, status)
        return reply({**out, "now": service.video_now})

    @app.route("/api/music/jwvideo/play", methods=["POST"])
    def api_music_jwvideo_play():
        refused = gate()
        if refused:
            return refused
        b = body()
        if b is None:
            return reply({"ok": False, "error": "json"}, 400)
        out = service.play_video(b.get("cat"), b.get("id"), b.get("lang", "P"))
        if not out.get("ok"):
            return reply(out, 502 if out.get("error") in ("network", "bad_response") else 404)
        return reply(out)

    @app.route("/api/music/jwvideo/stop", methods=["POST"])
    def api_music_jwvideo_stop():
        refused = gate()
        if refused:
            return refused
        if body() is None:
            return reply({"ok": False, "error": "json"}, 400)
        service.stop_video()
        return reply({"ok": True})

    @app.route("/api/music/jwvideo/state", methods=["POST"])
    def api_music_jwvideo_state():
        """The kiosk's <video> reports play / pause / position."""
        refused = gate()
        if refused:
            return refused
        b = body()
        if b is None:
            return reply({"ok": False, "error": "json"}, 400)
        ok = service.video_report(b.get("epoch"), b.get("playing"),
                                  b.get("position"), b.get("duration"), b.get("seq", 0))
        return reply({"ok": ok}, 200 if ok else 409)

    @app.route("/api/music/job/cancel", methods=["POST"])
    def api_music_job_cancel():
        refused = gate()
        if refused:
            return refused
        service.jobs.cancel()
        return reply({"ok": True})
