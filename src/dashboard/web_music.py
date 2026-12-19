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

import re
import threading
import time
from typing import Any, Callable, Optional

from src.core.logger import get_logger
from src.multimedia import music_library as ml
from src.multimedia.jw_video import JwVideo

log = get_logger("dashboard.web_music")

#: Endpoint names (for the network policy and the readonly classification).
GET_ENDPOINTS = frozenset({"api_music_state", "api_music_list", "api_music_usb",
                           "api_music_usb_browse", "api_music_jw", "api_music_tree",
                           "api_music_tracks", "api_music_queue", "api_music_jwvideo"})
POST_ENDPOINTS = frozenset({"api_music_play", "api_music_control", "api_music_delete",
                            "api_music_usb_copy", "api_music_usb_eject",
                            "api_music_jw_download", "api_music_job_cancel",
                            "api_music_jwvideo_play", "api_music_jwvideo_stop"})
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
                 video: Optional[JwVideo] = None):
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
        #: (``jw_video``), so either can start it. The URL always comes
        #: from the server's own catalogue answer, never from the client.
        self.video_now: Optional[dict] = None
        self._video_epoch = 0
        self._video_lock = threading.Lock()

    def play_video(self, cat: Any, vid: Any, lang: Any = "P") -> dict:
        """Look ``vid`` up in category ``cat`` and make it the screen's video."""
        if not isinstance(vid, str) or not vid:
            return {"ok": False, "error": "not_found"}
        listing = self.video.category(cat, lang)
        if not listing.get("ok"):
            return listing
        hit = next((v for v in listing["videos"] if v["id"] == vid), None)
        if hit is None:
            return {"ok": False, "error": "not_found"}
        with self._video_lock:
            # Wall-clock ms: still grows after a BCM restart, so the kiosk
            # never takes a new video for one it already closed.
            self._video_epoch = max(self._video_epoch + 1, int(time.time() * 1000))
            self.video_now = {"epoch": self._video_epoch, "id": hit["id"], "title": hit["title"],
                              "url": hit["url"], "poster": hit["poster"],
                              "height": hit["height"]}
        # The local MP3 player would play over the video: pause it.
        if self.player is not None:
            try:
                if self.player.state().get("playing"):
                    self.player.control("pause")
            except Exception:
                log.debug("Pausing the local player failed", exc_info=True)
        log.info("jw.org video on the BCM screen: %s", hit["id"])
        return {"ok": True, "video": self.video_now}

    def stop_video(self) -> None:
        with self._video_lock:
            self.video_now = None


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

    # -- jw.org video (streamed by the kiosk, split screen with AA) --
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

    @app.route("/api/music/job/cancel", methods=["POST"])
    def api_music_job_cancel():
        refused = gate()
        if refused:
            return refused
        service.jobs.cancel()
        return reply({"ok": True})
