"""Local music library: folders on the BCM disk, import from a USB stick,
downloads from jw.org.

Everything here works on ONE directory, ``music.library_dir`` (default
``data/music``). Paths that come from the network (the Pilot WWW page on a
phone) or from the kiosk are always RELATIVE to a root (the library or a
mounted stick) and go through :func:`safe_join`: no ``..``, no absolute
paths, no NUL, and the resolved path (symlinks followed) must stay inside
the root. Nothing outside the library is ever written or deleted.

USB stick (:class:`UsbSticks`)
------------------------------
BCM runs as root and the kiosk has no desktop automounter, so a stick is
found with ``lsblk`` (transport ``usb``, a known file system) and mounted
READ-ONLY (``ro,nosuid,nodev,noexec``) under ``/run/bcm-usb/<name>`` only
when the driver opens it. The device name is checked against the lsblk
list and a strict pattern before it reaches ``mount``; the argv is a list
(no shell). "Wysuń" unmounts it again. A stick the system already mounted
somewhere is browsed where it is.

Copy and download jobs (:class:`Jobs`)
--------------------------------------
One job at a time, in a background thread, with progress for the UI:
copying audio files (folders keep their structure) from the stick, or
downloading tracks from jw.org. Existing files of the same size are
skipped, free space is checked first (plus :data:`FREE_MARGIN_BYTES`), a
file is written to ``.<name>.part`` and renamed when complete, and a job
can be cancelled.

jw.org (:class:`JwOrg`)
-----------------------
The site's own public media API (``b.jw-cdn.org/apis/pub-media/
GETPUBMEDIALINKS``, the one the site's download buttons and tools such as
Meeting Media Manager use) lists the MP3 files of a publication — e.g.
``sjjm``, the songbook "Radośnie śpiewajmy Jehowie" — per language (``P`` = Polish).
Only ``https`` files on jw.org's own CDN hosts are downloaded, each file's
MD5 from the API is verified, and the files only go into the driver's own
library (jw.org's terms allow downloading for personal use; nothing is
redistributed).

Browser downloads (:class:`DownloadInbox`)
------------------------------------------
On the BCM screen jw.org itself opens in a Chromium popup of the kiosk
(``music_overlay.js``). The kiosk Chromium runs as the desktop user, not
root, and the managed policy points its downloads at one folder
(:data:`DEFAULT_INBOX`). BCM sweeps that folder: finished audio files are
moved into ``<library>/jw.org/Pobrane``, the audio inside a ``.zip`` (jw.org
offers whole albums as ZIP) is unpacked into a folder named after the
archive. The folder is writable by an unprivileged process, so root never
follows a link there (``O_NOFOLLOW`` + regular-file check), copies the
bytes instead of renaming, and takes only flat, size-capped ZIP entries.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat as _stat
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlencode, urlsplit

from src.core.logger import get_logger

log = get_logger("multimedia.music_library")

AUDIO_EXTS = frozenset({".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wav"})
DEFAULT_LIBRARY = "data/music"
#: A listing shows at most this many entries per folder.
MAX_LIST = 2000
#: "Play all" / a copy walks at most this many files.
MAX_WALK = 10000
#: The folder tree (left column of the player screen) lists at most this many folders.
MAX_TREE_DIRS = 1000
#: A search text is cut to this many characters / words.
MAX_QUERY = 80
MAX_QUERY_WORDS = 8
#: Space left free on the BCM disk after a copy/download.
FREE_MARGIN_BYTES = 500 * 1024 * 1024
MAX_NAME = 120
#: ext4 allows 255 BYTES per name; the rest is room for ".", " (999)", ".part".
MAX_NAME_BYTES = 235
COPY_CHUNK = 1024 * 1024

# ── paths ────────────────────────────────────────────────────────────────
_BAD_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


def clean_filename(name: Any, fallback: str = "plik") -> str:
    """A safe single file/folder name: no separators or control characters,
    no leading dots (hidden files, ``..``), at most :data:`MAX_NAME` chars and
    :data:`MAX_NAME_BYTES` bytes.

    A long name is cut BEFORE its audio extension: a file saved without
    ".mp3" would sit on the disk but never show up in the library."""
    text = _BAD_NAME.sub(" ", str(name or ""))
    text = " ".join(text.split()).strip(". ")
    ext = os.path.splitext(text)[1]
    if ext.lower() not in AUDIO_EXTS:
        ext = ""
    stem = text[:len(text) - len(ext)][:MAX_NAME - len(ext)]
    # Cut on a character boundary: "ignore" drops a half of a UTF-8 letter.
    stem = stem.encode("utf-8", "ignore")[:MAX_NAME_BYTES - len(ext)].decode("utf-8", "ignore")
    return (stem.strip() + ext).strip() or fallback


def safe_join(root: Path, rel: Any) -> Optional[Path]:
    """``root / rel`` if it stays inside ``root`` (symlinks resolved), else None.

    ``rel`` is the client's text: "" = the root itself; "/" separators;
    ``..``, absolute paths and NUL are refused outright.
    """
    if rel is None:
        rel = ""
    if not isinstance(rel, str) or "\x00" in rel or len(rel) > 1024:
        return None
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or rel.startswith(("/", "\\")):
        return None
    try:
        base = root.resolve()
        target = base.joinpath(*parts).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if target != base and base not in target.parents:
        return None
    return target


def rel_of(root: Path, path: Path) -> str:
    """``path`` relative to ``root`` with "/" separators ("" = the root)."""
    rel = path.resolve().relative_to(root.resolve())
    return "" if str(rel) == "." else rel.as_posix()


def _natural_key(name: str) -> list:
    """"2 Pieśń" before "10 Pieśń" (numbers compared as numbers)."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _query_words(query: Any) -> list[str]:
    """A search text from the client → lower-case words (capped; a non-text
    value = no filter). Only ever compared with ``in`` — never a regex."""
    if not isinstance(query, str):
        return []
    text = "".join(ch if ch.isprintable() else " " for ch in query[:MAX_QUERY])
    return [w.casefold() for w in text.split()][:MAX_QUERY_WORDS]


def is_audio(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_EXTS


def list_dir(root: Path, rel: Any) -> Optional[dict]:
    """Folders and audio files in ``root/rel`` (None = not a folder there).

    Hidden entries (``.name``, including our ``.part`` files) are skipped;
    a symlink pointing outside the root is skipped too.
    """
    folder = safe_join(root, rel)
    if folder is None or not folder.is_dir():
        return None
    dirs, files = [], []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: _natural_key(e.name))
    except OSError:
        return None
    base = root.resolve()
    for entry in entries[:MAX_LIST * 2]:
        if entry.name.startswith("."):
            continue
        try:
            real = Path(entry.path).resolve()
            if real != base and base not in real.parents:
                continue
            if entry.is_dir():
                dirs.append({"name": entry.name})
            elif entry.is_file() and is_audio(Path(entry.name)):
                files.append({"name": entry.name, "size": entry.stat().st_size})
        except OSError:
            continue
        if len(dirs) + len(files) >= MAX_LIST:
            break
    return {"path": rel_of(root, folder), "dirs": dirs, "files": files}


def walk_audio(root: Path, rel: Any, recursive: bool = True) -> list[Path]:
    """Audio files under ``root/rel`` in natural order (a file: itself)."""
    start = safe_join(root, rel)
    if start is None:
        return []
    if start.is_file():
        return [start] if is_audio(start) else []
    out: list[Path] = []
    base = root.resolve()
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        dirnames[:] = sorted((d for d in dirnames if not d.startswith(".")), key=_natural_key)
        for name in sorted(filenames, key=_natural_key):
            p = Path(dirpath) / name
            if name.startswith(".") or not is_audio(p):
                continue
            try:
                real = p.resolve()
            except OSError:
                continue
            if base in real.parents:
                out.append(p)
            if len(out) >= MAX_WALK:
                return out
        if not recursive:
            break
    return out


# ── library ──────────────────────────────────────────────────────────────
class MusicLibrary:
    """The library folder: listing, deleting, free space."""

    def __init__(self, root: str = DEFAULT_LIBRARY):
        self.root = Path(root)

    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def list(self, rel: Any = "") -> Optional[dict]:
        self.ensure()
        out = list_dir(self.root, rel)
        if out is not None:
            out["free_bytes"] = self.free_bytes()
        return out

    def tracks(self, rel: Any = "", recursive: bool = False) -> list[str]:
        """Relative paths of the audio files of a folder (or one file)."""
        self.ensure()
        return [rel_of(self.root, p) for p in walk_audio(self.root, rel, recursive)]

    def tree(self) -> dict:
        """The folder tree of the library, for the left column of the
        player screen: ``{name, path, tracks, total, children}``, where
        ``tracks`` counts the audio files directly in a folder and
        ``total`` those in it and all its subfolders.

        Hidden folders and symlinked folders are left out (the same rule
        as :func:`walk_audio`, so a folder's ``total`` is exactly what
        "play this folder" would queue). At most :data:`MAX_TREE_DIRS`
        folders are listed; ``truncated`` says the cap was hit.
        """
        self.ensure()
        base = self.root.resolve()
        count = 0
        truncated = False

        def node(folder: Path, name: str) -> dict:
            nonlocal count, truncated
            out = {"name": name, "path": rel_of(base, folder), "tracks": 0, "total": 0,
                   "children": []}
            try:
                entries = sorted(os.scandir(folder), key=lambda e: _natural_key(e.name))
            except OSError:
                return out
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                try:
                    if entry.is_symlink():
                        continue        # walk_audio does not follow them either
                    if entry.is_dir():
                        if count >= MAX_TREE_DIRS:
                            truncated = True
                            continue
                        count += 1
                        child = node(Path(entry.path), entry.name)
                        out["children"].append(child)
                        out["total"] += child["total"]
                    elif entry.is_file() and is_audio(Path(entry.name)):
                        out["tracks"] += 1
                        out["total"] += 1
                except OSError:
                    continue
            return out

        root = node(base, "")
        root["truncated"] = truncated
        return root

    def search(self, rel: Any = "", query: Any = "", limit: int = MAX_LIST) -> Optional[dict]:
        """All audio files under ``rel`` (subfolders too) as ONE flat list —
        the library without digging through folders.

        ``query`` (optional, case-insensitive) keeps only files whose path
        relative to ``rel`` contains every word of it ("kaczmarski mury"
        finds "Kaczmarski/Mury.mp3"). Returns ``{path, query, total,
        tracks: [{path, name, folder, size}], truncated}`` or None when
        ``rel`` is not a folder of the library. The SAME filter is used by
        :meth:`playlist`, so "play from here" queues exactly what is shown.
        """
        self.ensure()
        folder = safe_join(self.root, rel)
        if folder is None or not folder.is_dir():
            return None
        base = self.root.resolve()
        scope = rel_of(base, folder)
        words = _query_words(query)
        files = self._filtered(folder, words)
        tracks = []
        for p in files[:max(0, int(limit))]:
            # Lexical paths (walk_audio starts from the resolved folder):
            # a symlinked file keeps its own name, like in the folder view.
            path = p.relative_to(base).as_posix()
            parent = p.parent.relative_to(base).as_posix()
            parent = "" if parent == "." else parent
            try:
                size = p.stat().st_size
            except OSError:
                size = None
            tracks.append({"path": path, "name": p.name, "folder": parent, "size": size})
        return {"path": scope, "query": " ".join(words), "total": len(files),
                "tracks": tracks, "truncated": len(files) > len(tracks)}

    def playlist(self, rel: Any = "", query: Any = "") -> list[Path]:
        """What :meth:`search` lists for ``rel`` + ``query``, as absolute
        paths for the player (at most :data:`MAX_WALK`)."""
        self.ensure()
        folder = safe_join(self.root, rel)
        if folder is None or not folder.is_dir():
            return []
        return self._filtered(folder, _query_words(query))

    def _filtered(self, folder: Path, words: list[str]) -> list[Path]:
        base = self.root.resolve()
        files = walk_audio(self.root, rel_of(base, folder), recursive=True)
        if not words:
            return files
        out = []
        for p in files:
            # Match on the path below the scope folder: artist/album
            # folder names count, the scope's own name does not.
            # The extension is left out (".mp3" would match "3" everywhere).
            hay = p.relative_to(folder).with_suffix("").as_posix().casefold()
            if all(w in hay for w in words):
                out.append(p)
        return out

    def path(self, rel: Any) -> Optional[Path]:
        p = safe_join(self.root, rel)
        return p if p is not None and p.is_file() and is_audio(p) else None

    def delete(self, rel: Any) -> bool:
        """Delete a file or a folder of the library (never the root)."""
        target = safe_join(self.root, rel)
        if target is None or target == self.root.resolve() or not target.exists():
            return False
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError:
            log.exception("Deleting %s from the library failed", rel)
            return False
        log.info("Library: deleted %s", rel)
        return True

    def free_bytes(self) -> Optional[int]:
        try:
            return shutil.disk_usage(self.root).free
        except OSError:
            return None


# ── USB sticks ───────────────────────────────────────────────────────────
USB_FSTYPES = frozenset({"vfat", "exfat", "ntfs", "ntfs3", "ext2", "ext3", "ext4", "iso9660",
                         "udf", "hfsplus"})
_DEV_NAME = re.compile(r"sd[a-z]{1,2}[0-9]{0,3}")
USB_MOUNT_BASE = "/run/bcm-usb"


class UsbSticks:
    """Find, mount read-only, browse and unmount USB sticks.

    ``runner`` is ``subprocess.run`` (test seam). Every command is a fixed
    argv; a device name only gets in after :data:`_DEV_NAME` and the lsblk
    list agree.
    """

    def __init__(self, runner: Callable[..., Any] = subprocess.run,
                 mount_base: str = USB_MOUNT_BASE):
        self._run = runner
        self.mount_base = Path(mount_base)
        self._lock = threading.Lock()

    def _lsblk(self) -> list[dict]:
        try:
            res = self._run(["lsblk", "-J", "-b", "-o",
                             "NAME,TYPE,TRAN,RM,FSTYPE,LABEL,SIZE,MOUNTPOINT"],
                            capture_output=True, text=True, timeout=10, check=False)
            data = json.loads(res.stdout or "{}")
        except (OSError, ValueError, subprocess.SubprocessError):
            log.debug("lsblk failed", exc_info=True)
            return []
        devs = data.get("blockdevices") if isinstance(data, dict) else None
        return devs if isinstance(devs, list) else []

    def scan(self) -> list[dict]:
        """USB partitions with a known file system (never the system disk)."""
        out = []
        for disk in self._lsblk():
            if not isinstance(disk, dict) or disk.get("tran") != "usb":
                continue
            parts = disk.get("children") or []
            candidates = [p for p in parts if isinstance(p, dict)] or [disk]
            if any(isinstance(p, dict) and p.get("mountpoint") in ("/", "/boot", "/boot/efi")
                   for p in candidates):
                continue        # a USB system disk is not a music stick
            for p in candidates:
                name = p.get("name")
                if not isinstance(name, str) or not _DEV_NAME.fullmatch(name):
                    continue
                if p.get("fstype") not in USB_FSTYPES:
                    continue
                size = p.get("size")
                mp = p.get("mountpoint")
                out.append({
                    "id": name,
                    "label": str(p.get("label") or disk.get("label") or name)[:40],
                    "size": int(size) if isinstance(size, (int, float)) else None,
                    "fstype": p.get("fstype"),
                    "mounted": isinstance(mp, str) and bool(mp),
                    "mountpoint": mp if isinstance(mp, str) and mp else None,
                })
        return out

    def _find(self, dev_id: Any) -> Optional[dict]:
        if not isinstance(dev_id, str) or not _DEV_NAME.fullmatch(dev_id):
            return None
        return next((s for s in self.scan() if s["id"] == dev_id), None)

    def root(self, dev_id: Any) -> Optional[Path]:
        """The stick's mount point, mounting it read-only if needed."""
        with self._lock:
            stick = self._find(dev_id)
            if stick is None:
                return None
            if stick["mountpoint"]:
                return Path(stick["mountpoint"])
            mp = self.mount_base / dev_id
            try:
                mp.mkdir(parents=True, exist_ok=True)
                res = self._run(["mount", "-o", "ro,nosuid,nodev,noexec",
                                 f"/dev/{dev_id}", str(mp)],
                                capture_output=True, text=True, timeout=20, check=False)
            except (OSError, subprocess.SubprocessError):
                log.exception("Mounting /dev/%s failed", dev_id)
                return None
            if getattr(res, "returncode", 1) != 0:
                log.warning("mount /dev/%s: rc=%s %s", dev_id, getattr(res, "returncode", "?"),
                            (getattr(res, "stderr", "") or "").strip()[:200])
                return None
            log.info("USB stick /dev/%s mounted read-only at %s", dev_id, mp)
            return mp

    def eject(self, dev_id: Any) -> bool:
        """Unmount a stick WE mounted (under :attr:`mount_base`)."""
        with self._lock:
            stick = self._find(dev_id)
            if stick is None or not stick["mountpoint"]:
                return stick is not None
            mp = Path(stick["mountpoint"])
            if mp.parent != self.mount_base:
                return False        # mounted by someone else: not ours to unmount
            try:
                res = self._run(["umount", str(mp)], capture_output=True, text=True,
                                timeout=30, check=False)
            except (OSError, subprocess.SubprocessError):
                return False
            if getattr(res, "returncode", 1) == 0:
                try:
                    mp.rmdir()
                except OSError:
                    pass
                return True
            return False

    def browse(self, dev_id: Any, rel: Any = "") -> Optional[dict]:
        root = self.root(dev_id)
        return list_dir(root, rel) if root is not None else None


# ── jw.org ───────────────────────────────────────────────────────────────
JW_API = "https://b.jw-cdn.org/apis/pub-media/GETPUBMEDIALINKS"
#: Hosts the MP3 files may come from (jw.org's CDN).
JW_FILE_HOSTS = ("jw-cdn.org", "jw.org", "akamaihd.net")
_PUB_RE = re.compile(r"[a-z0-9_-]{1,24}")
_LANG_RE = re.compile(r"[A-Z]{1,4}")
#: Publications offered in the UI (any other symbol can be typed in).
JW_PRESETS = (
    # Checked live against the pub-media API (language P), 2026-12-17.
    {"pub": "sjjm", "name": "Radośnie śpiewajmy Jehowie (pieśni)"},
    {"pub": "sjjc", "name": "Radośnie śpiewajmy Jehowie (nagrania wokalne)"},
    {"pub": "sjji", "name": "Radośnie śpiewajmy Jehowie (instrumentalne)"},
    {"pub": "osg", "name": "Piosenki"},
    {"pub": "pksjj", "name": "Zostań przyjacielem Jehowy (piosenki dla dzieci)"},
    {"pub": "nwt", "name": "Pismo Święte (Przekład Nowego Świata, audio)"},
    {"pub": "lff", "name": "Już zawsze ciesz się życiem! (audio)"},
    {"pub": "bt", "name": "Składajmy dokładne świadectwo (audio)"},
)
MAX_API_BYTES = 4 * 1024 * 1024
MAX_FILE_BYTES = 300 * 1024 * 1024


def _jw_host_ok(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h)
                                           for h in JW_FILE_HOSTS)


def default_fetch(url: str, timeout: float = 15.0, limit: int = MAX_API_BYTES) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "BCM/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(limit + 1)


def default_stream(url: str, timeout: float = 30.0):
    req = urllib.request.Request(url, headers={"User-Agent": "BCM/1.0"})
    return urllib.request.urlopen(req, timeout=timeout)


class JwOrg:
    """The MP3 tracks of a jw.org publication (cached for 10 minutes)."""

    CACHE_S = 600.0

    def __init__(self, fetch: Callable[[str], bytes] = default_fetch,
                 clock: Callable[[], float] = time.monotonic):
        self._fetch = fetch
        self._clock = clock
        self._cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def tracks(self, pub: Any, lang: Any = "P") -> dict:
        """``{"ok": True, "pub", "name", "tracks": [{track, title, size,
        duration, url, md5}]}`` or ``{"ok": False, "error": ...}``."""
        if not isinstance(pub, str) or not _PUB_RE.fullmatch(pub):
            return {"ok": False, "error": "bad_pub"}
        if not isinstance(lang, str) or not _LANG_RE.fullmatch(lang):
            return {"ok": False, "error": "bad_lang"}
        key = (pub, lang)
        now = self._clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and 0 <= now - hit[0] < self.CACHE_S:
                return hit[1]
        url = JW_API + "?" + urlencode({"output": "json", "pub": pub, "fileformat": "MP3",
                                        "alllangs": "0", "langwritten": lang})
        try:
            body = self._fetch(url)
        except Exception as e:
            log.warning("jw.org: listing %s/%s failed: %s", pub, lang, type(e).__name__)
            return {"ok": False, "error": "network"}
        if len(body) > MAX_API_BYTES:
            return {"ok": False, "error": "too_big"}
        try:
            data = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            return {"ok": False, "error": "bad_response"}
        out = self.parse(data, pub, lang)
        if out.get("ok"):
            with self._lock:
                self._cache[key] = (now, out)
        return out

    @staticmethod
    def parse(data: Any, pub: str, lang: str) -> dict:
        files = (((data or {}).get("files") or {}).get(lang) or {}).get("MP3") \
            if isinstance(data, dict) else None
        if not isinstance(files, list):
            return {"ok": False, "error": "not_found"}
        seen: dict[int, dict] = {}
        for f in files:
            if not isinstance(f, dict):
                continue
            fobj = f.get("file") if isinstance(f.get("file"), dict) else {}
            url = fobj.get("url")
            if not _jw_host_ok(url):
                continue
            track = f.get("track")
            if isinstance(track, bool) or not isinstance(track, int) or track < 0:
                continue
            size = f.get("filesize")
            md5 = fobj.get("checksum")
            entry = {
                "track": track,
                "title": " ".join(str(f.get("title") or f"{pub} {track}").split())[:MAX_NAME],
                "size": int(size) if isinstance(size, (int, float)) and size > 0 else None,
                "duration": f.get("duration") if isinstance(f.get("duration"), (int, float)) else None,
                "url": url,
                "md5": md5.lower() if isinstance(md5, str) and re.fullmatch(r"[0-9a-fA-F]{32}", md5) else None,
            }
            # One file per track (the API can list several bitrates/labels).
            if track not in seen:
                seen[track] = entry
        name = data.get("pubName") if isinstance(data, dict) else None
        tracks = [seen[k] for k in sorted(seen)]
        if not tracks:
            return {"ok": False, "error": "not_found"}
        return {"ok": True, "pub": pub, "lang": lang,
                "name": " ".join(str(name or pub).split())[:MAX_NAME], "tracks": tracks}


# ── background jobs ──────────────────────────────────────────────────────
class JobBusy(Exception):
    pass


class Jobs:
    """One copy/download job at a time, with progress (thread-safe).

    ``stream`` opens a URL for a download (test seam); ``free_fn(path)``
    returns free bytes on the library's disk.
    """

    def __init__(self, library: MusicLibrary, *, stream: Callable[[str], Any] = default_stream,
                 free_fn: Optional[Callable[[Path], Optional[int]]] = None,
                 on_done: Optional[Callable[[dict], None]] = None):
        self._lib = library
        self._stream = stream
        self._free = free_fn or (lambda p: shutil.disk_usage(p).free)
        self._on_done = on_done
        self._lock = threading.Lock()
        self._state: dict = {"state": "idle"}
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _set(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)

    def cancel(self) -> None:
        self._cancel.set()

    def _start(self, kind: str, total_files: int, total_bytes: int, target: callable) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise JobBusy()
            self._cancel.clear()
            self._state = {"state": "running", "kind": kind, "files_total": total_files,
                           "files_done": 0, "bytes_total": total_bytes, "bytes_done": 0,
                           "skipped": 0, "current": "", "error": "", "started": time.time()}
            self._thread = threading.Thread(target=self._wrap, args=(target,),
                                            name=f"music-{kind}", daemon=True)
            self._thread.start()

    def _wrap(self, target) -> None:
        try:
            target()
            with self._lock:
                if self._state.get("state") == "running":
                    self._state["state"] = "cancelled" if self._cancel.is_set() else "done"
        except Exception as e:
            log.exception("Music job failed")
            self._set(state="failed", error=type(e).__name__)
        if self._on_done is not None:
            try:
                self._on_done(self.state())
            except Exception:
                log.debug("on_done failed", exc_info=True)

    def _space_ok(self, need: int) -> bool:
        try:
            free = self._free(self._lib.root)
        except OSError:
            return True
        return free is None or free - need >= FREE_MARGIN_BYTES

    def _dest(self, dest_rel: str) -> Path:
        self._lib.ensure()
        dest = safe_join(self._lib.root, dest_rel)
        if dest is None:
            raise ValueError("bad destination")
        dest.mkdir(parents=True, exist_ok=True)
        return dest

    # -- copy from a stick --
    def start_copy(self, src_root: Path, rels: list, dest_rel: str = "") -> dict:
        """Copy the audio files of ``rels`` (files or folders on the stick)
        into ``library/dest_rel``; a folder keeps its name and structure."""
        plan: list[tuple[Path, Path]] = []
        dest = self._dest(dest_rel)
        for rel in rels[:200]:
            start = safe_join(src_root, rel)
            if start is None or not start.exists():
                continue
            files = walk_audio(src_root, rel, recursive=True)
            base = start.parent
            for f in files:
                parts = [clean_filename(p) for p in f.relative_to(base).parts]
                plan.append((f, dest.joinpath(*parts)))
                if len(plan) >= MAX_WALK:
                    break
        if not plan:
            return {"ok": False, "error": "no_audio"}
        total = 0
        for src, _ in plan:
            try:
                total += src.stat().st_size
            except OSError:
                pass
        if not self._space_ok(total):
            return {"ok": False, "error": "no_space"}

        def run():
            for src, dst in plan:
                if self._cancel.is_set():
                    return
                self._set(current=dst.name)
                part = dst.with_name("." + dst.name + ".part")
                try:
                    size = src.stat().st_size
                    if dst.exists() and dst.stat().st_size == size:
                        with self._lock:
                            self._state["skipped"] += 1
                            self._state["files_done"] += 1
                            self._state["bytes_done"] += size
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    with open(src, "rb") as fin, open(part, "wb") as fout:
                        while True:
                            if self._cancel.is_set():
                                break
                            chunk = fin.read(COPY_CHUNK)
                            if not chunk:
                                break
                            fout.write(chunk)
                            with self._lock:
                                self._state["bytes_done"] += len(chunk)
                        fout.flush()
                        os.fsync(fout.fileno())
                    if self._cancel.is_set():
                        part.unlink(missing_ok=True)
                        return
                    os.replace(part, dst)
                except OSError as e:
                    log.warning("Copy %s failed: %s", src.name, e)
                    # The stick was pulled out / the disk is full: do not
                    # leave a hidden half of the file behind.
                    try:
                        part.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._set(error="io")
                with self._lock:
                    self._state["files_done"] += 1

        try:
            self._start("copy", len(plan), total, run)
        except JobBusy:
            return {"ok": False, "error": "busy"}
        return {"ok": True, "files": len(plan), "bytes": total}

    # -- download from jw.org --
    def start_download(self, listing: dict, track_numbers: list) -> dict:
        """Download the chosen tracks of a :meth:`JwOrg.tracks` listing into
        ``library/jw.org/<publication name>``."""
        if not listing.get("ok"):
            return {"ok": False, "error": "no_listing"}
        wanted = {t for t in track_numbers if isinstance(t, int) and not isinstance(t, bool)}
        tracks = [t for t in listing["tracks"] if not wanted or t["track"] in wanted]
        if not tracks:
            return {"ok": False, "error": "no_tracks"}
        dest = self._dest("jw.org/" + clean_filename(listing.get("name"), listing.get("pub", "jw")))
        total = sum(t["size"] or 0 for t in tracks)
        if not self._space_ok(total):
            return {"ok": False, "error": "no_space"}
        width = max(2, len(str(max(t["track"] for t in tracks))))

        def run():
            for t in tracks:
                if self._cancel.is_set():
                    return
                name = clean_filename(f"{t['track']:0{width}d} {t['title']}") + ".mp3"
                dst = dest / name
                self._set(current=name)
                if dst.exists() and t["size"] and dst.stat().st_size == t["size"]:
                    with self._lock:
                        self._state["skipped"] += 1
                        self._state["files_done"] += 1
                        self._state["bytes_done"] += t["size"]
                    continue
                if not _jw_host_ok(t.get("url")):
                    continue
                part = dest / ("." + name + ".part")
                md5 = hashlib.md5()
                got = 0
                try:
                    with self._stream(t["url"]) as resp, open(part, "wb") as fout:
                        limit = min(MAX_FILE_BYTES, int((t["size"] or MAX_FILE_BYTES) * 1.1) + 65536)
                        while True:
                            if self._cancel.is_set():
                                break
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            got += len(chunk)
                            if got > limit:
                                raise ValueError("file larger than announced")
                            md5.update(chunk)
                            fout.write(chunk)
                            with self._lock:
                                self._state["bytes_done"] += len(chunk)
                        fout.flush()
                        os.fsync(fout.fileno())
                    if self._cancel.is_set():
                        part.unlink(missing_ok=True)
                        return
                    # A dropped connection ends like a finished file; the
                    # listing does not always carry an md5 to catch it.
                    if t["size"] and got < t["size"]:
                        raise ValueError("truncated download")
                    if t.get("md5") and md5.hexdigest() != t["md5"]:
                        raise ValueError("checksum mismatch")
                    os.replace(part, dst)
                except Exception as e:
                    part.unlink(missing_ok=True)
                    log.warning("jw.org download of track %s failed: %s", t["track"],
                                type(e).__name__)
                    self._set(error="download")
                with self._lock:
                    self._state["files_done"] += 1

        try:
            self._start("download", len(tracks), total, run)
        except JobBusy:
            return {"ok": False, "error": "busy"}
        return {"ok": True, "files": len(tracks), "bytes": total,
                "folder": rel_of(self._lib.root, dest)}


# ── browser downloads (jw.org on the BCM screen) ─────────────────────────
#: Chromium's download folder (``DownloadDirectory`` in chromium-policy.json).
DEFAULT_INBOX = "/var/lib/bcm-pobrane"
#: Where swept files land, relative to the library.
INBOX_DEST = "jw.org/Pobrane"
#: A file must be this old (s, mtime) — Chromium has finished renaming it.
INBOX_SETTLE_S = 5.0
#: ZIP guards: entries, one entry, the whole archive (uncompressed).
ZIP_MAX_ENTRIES = 500
ZIP_MAX_ENTRY = MAX_FILE_BYTES
ZIP_MAX_TOTAL = 4 * 1024 * 1024 * 1024
#: Chromium's partial-download suffixes (never touched).
_PARTIAL = (".crdownload", ".part", ".tmp")


class DownloadInbox:
    """Moves files the kiosk browser downloaded into the library.

    ``sweep()`` is cheap and idempotent; :meth:`start` runs it every
    ``interval`` seconds in a daemon thread. Non-audio files are left
    alone (the driver may delete them from a file manager; nothing here
    deletes what it did not import)."""

    def __init__(self, library: MusicLibrary, inbox: str = DEFAULT_INBOX, *,
                 clock: Callable[[], float] = time.time):
        self._lib = library
        self.inbox = Path(inbox)
        self._clock = clock
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        #: Names of the last imported files (newest last), for the UI.
        self.recent: list[str] = []

    # -- public ------------------------------------------------------------
    def start(self, interval: float = 5.0) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, args=(interval,),
                                        name="music-inbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def sweep(self) -> list[str]:
        """Import every settled file; returns library paths of new tracks."""
        with self._lock:
            try:
                entries = list(os.scandir(self.inbox))
            except OSError:
                return []
            dest = safe_join(self._lib.root, INBOX_DEST)
            if dest is None:
                return []
            added: list[str] = []
            now = self._clock()
            for e in sorted(entries, key=lambda x: x.name):
                name = e.name
                if name.startswith(".") or name.lower().endswith(_PARTIAL):
                    continue
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                # Only regular files, never a link someone planted.
                if not _stat.S_ISREG(st.st_mode) or now - st.st_mtime < INBOX_SETTLE_S:
                    continue
                ext = Path(name).suffix.lower()
                if ext in AUDIO_EXTS:
                    added += self._import_file(Path(e.path), dest)
                elif ext == ".zip":
                    added += self._import_zip(Path(e.path), dest)
            if added:
                self.recent = (self.recent + added)[-20:]
                log.info("Browser downloads: %d track(s) added to the library", len(added))
            return added

    # -- internals ---------------------------------------------------------
    def _loop(self, interval: float) -> None:
        while not self._stop.wait(interval):
            try:
                self.sweep()
            except Exception:
                log.exception("Download inbox sweep failed")

    def _space_ok(self, need: int) -> bool:
        free = self._lib.free_bytes()
        return free is None or free - need >= FREE_MARGIN_BYTES

    @staticmethod
    def _open_regular(path: Path):
        """A read handle on ``path`` only if it is a regular file (no link)."""
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            if not _stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("not a regular file")
            return os.fdopen(fd, "rb")
        except Exception:
            os.close(fd)
            raise

    @staticmethod
    def _park(path: Path) -> None:
        """Hide a file that cannot be imported (``.name.pominiety``), so the
        sweep does not retry it every few seconds."""
        try:
            os.replace(path, path.with_name(f".{path.name}.pominiety"))
        except OSError:
            pass

    @staticmethod
    def _free_name(folder: Path, name: str) -> Path:
        """``name`` in ``folder``, or ``stem (2).ext`` … if it exists."""
        target = folder / name
        stem, ext = Path(name).stem, Path(name).suffix
        n = 2
        while target.exists() and n < 1000:
            target = folder / f"{stem} ({n}){ext}"
            n += 1
        return target

    def _write(self, src, folder: Path, name: str, limit: int) -> Path:
        """Copy the stream ``src`` into ``folder/name`` via a ``.part`` file."""
        folder.mkdir(parents=True, exist_ok=True)
        dst = self._free_name(folder, name)
        part = folder / f".{dst.name}.part"
        got = 0
        try:
            with open(part, "wb") as out:
                while True:
                    chunk = src.read(COPY_CHUNK)
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > limit:
                        raise ValueError("file too large")
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            os.replace(part, dst)
        except Exception:
            part.unlink(missing_ok=True)
            raise
        return dst

    def _import_file(self, path: Path, dest: Path) -> list[str]:
        try:
            with self._open_regular(path) as src:
                size = os.fstat(src.fileno()).st_size
                if size > MAX_FILE_BYTES or not self._space_ok(size):
                    log.warning("Browser download %s skipped (size/space)", path.name)
                    self._park(path)
                    return []
                dst = self._write(src, dest, clean_filename(path.name), MAX_FILE_BYTES)
            path.unlink()
        except (OSError, ValueError) as e:
            log.warning("Importing %s failed: %s", path.name, type(e).__name__)
            self._park(path)
            return []
        return [rel_of(self._lib.root, dst)]

    def _import_zip(self, path: Path, dest: Path) -> list[str]:
        import zipfile
        added: list[str] = []
        try:
            with self._open_regular(path) as fh, zipfile.ZipFile(fh) as zf:
                infos = [i for i in zf.infolist()
                         if not i.is_dir() and Path(i.filename).suffix.lower() in AUDIO_EXTS]
                total = sum(i.file_size for i in infos)
                if (not infos or len(infos) > ZIP_MAX_ENTRIES or total > ZIP_MAX_TOTAL
                        or any(i.file_size > ZIP_MAX_ENTRY for i in infos)
                        or not self._space_ok(total)):
                    log.warning("Browser ZIP %s skipped (no audio, too big or no space)",
                                path.name)
                    raise ValueError("zip refused")
                folder = dest / clean_filename(Path(path.name).stem, "album")
                for info in infos:
                    # Flatten: only the entry's own file name, cleaned — a
                    # ZIP path ("../x", "/etc/x") never reaches the disk.
                    name = clean_filename(info.filename.replace("\\", "/").rsplit("/", 1)[-1])
                    with zf.open(info) as src:
                        # The header's size may lie: cap the real bytes too.
                        dst = self._write(src, folder, name, info.file_size)
                    added.append(rel_of(self._lib.root, dst))
            path.unlink()
        except Exception as e:
            # Broad on purpose: a damaged archive also raises zlib.error,
            # EOFError, lzma.LZMAError… Any of them left unparked meant a new
            # copy of every readable track on each sweep (5 s), until the
            # disk was full.
            log.warning("Unpacking %s failed: %s", path.name, type(e).__name__)
            self._park(path)
        return added
