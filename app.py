#!/usr/bin/env python3
"""Spotify -> MP3 Mixtape Maker.

A local Windows app: paste Spotify track/album/playlist links, resolve the
track list via the Spotify Web API, find matching audio on YouTube with
yt-dlp, encode MP3 with ffmpeg (bundled via imageio-ffmpeg), tag the files,
and zip up a mixtape ready to share with friends.

Run:  python app.py   (then open http://127.0.0.1:8742)
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import webbrowser
import zipfile
from pathlib import Path

import requests
from flask import Flask, jsonify, request, send_file

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------

if getattr(sys, "frozen", False):
    # PyInstaller onefile: persistent state lives next to the .exe; bundled
    # resources (static/) are unpacked to a temporary _MEIPASS dir at runtime.
    APP_DIR = Path(sys.executable).resolve().parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", str(APP_DIR)))
else:
    APP_DIR = Path(__file__).resolve().parent
    RES_DIR = APP_DIR
CONFIG_FILE = APP_DIR / "config.json"
TOKENS_FILE = APP_DIR / "tokens.json"
MUSIC_DIR = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Music"

HOST = "127.0.0.1"
PORT = 8742
APP_VERSION = "1.3.0"

MAX_ACTIVE_JOBS = 3
MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB — far more than any track list needs

SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_TOKEN_URL_LEGACY = "https://accounts.spotify.com/api/client"
SPOTIFY_API = "https://api.spotify.com/v1"

app = Flask(__name__, static_folder=str(RES_DIR / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES  # oversized bodies -> 413

# In-memory job store (this is a single-user local app)
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()

# ---------------------------------------------------------------------------
# Optional dependencies (imported late so the UI still loads if one is missing)
# ---------------------------------------------------------------------------

yt_dlp = None
MP3 = APIC = TIT2 = TPE1 = TALB = TCON = TRCK = None
imageio_ffmpeg = None


def _import_deps() -> None:
    global yt_dlp, MP3, APIC, TIT2, TPE1, TALB, TCON, TRCK, imageio_ffmpeg
    try:
        import yt_dlp as _y
        yt_dlp = _y
    except ImportError:
        yt_dlp = None
    try:
        from mutagen.mp3 import MP3 as _MP3
        from mutagen.id3 import (
            APIC as _APIC, TIT2 as _TIT2, TPE1 as _TPE1,
            TALB as _TALB, TCON as _TCON, TRCK as _TRCK,
        )
        MP3, APIC, TIT2, TPE1, TALB, TCON, TRCK = _MP3, _APIC, _TIT2, _TPE1, _TALB, _TCON, _TRCK
    except ImportError:
        pass
    try:
        import imageio_ffmpeg as _i
        imageio_ffmpeg = _i
    except ImportError:
        imageio_ffmpeg = None


_import_deps()


def deps_ok() -> tuple[bool, list[str]]:
    missing = []
    if yt_dlp is None:
        missing.append("yt-dlp")
    if MP3 is None:
        missing.append("mutagen")
    if imageio_ffmpeg is None:
        missing.append("imageio-ffmpeg")
    return (not missing, missing)


# ---------------------------------------------------------------------------
# Config (Spotify client credentials)
# ---------------------------------------------------------------------------

def load_defaults() -> dict:
    """Baked-in default config (defaults.json bundled with the app).

    Used so a distributed build can ship with credentials pre-configured and
    hide the setup card entirely. A user-saved config.json always wins.
    In a frozen onefile build this file lives in the _MEIPASS unpack dir;
    during development it sits next to app.py.
    """
    defaults_file = RES_DIR / "defaults.json"
    if defaults_file.exists():
        try:
            return json.loads(defaults_file.read_text("utf-8"))
        except Exception:
            pass
    return {}


def load_config() -> dict:
    cfg = load_defaults()
    if CONFIG_FILE.exists():
        try:
            user_cfg = json.loads(CONFIG_FILE.read_text("utf-8"))
            cfg.update(user_cfg)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), "utf-8")


# ---------------------------------------------------------------------------
# Spotify account login (Authorization Code + PKCE)
#
# Spotify blocks anonymous (client-credentials) reads of playlist track
# lists — even for public playlists (403). A signed-in account token can
# read them, including the user's private playlists. Login is one-time in
# the browser; the refresh token is stored locally in tokens.json.
# ---------------------------------------------------------------------------

def load_tokens() -> dict:
    if TOKENS_FILE.exists():
        try:
            return json.loads(TOKENS_FILE.read_text("utf-8"))
        except Exception:
            pass
    return {}


def save_tokens(t: dict) -> None:
    TOKENS_FILE.write_text(json.dumps(t, indent=2), "utf-8")


class SpotifyLoginRequired(Exception):
    """Playlist access needs a signed-in Spotify account."""


_user_token_lock = threading.Lock()


def get_user_token() -> str | None:
    """A valid user-context access token, or None if not signed in.

    Refreshes via the stored refresh token when the access token has
    expired. Raises on hard failures (revoked refresh token, bad client ID).
    """
    with _user_token_lock:
        t = load_tokens()
        if t.get("access_token") and time.time() < t.get("expires_at", 0) - 60:
            return t["access_token"]
        if not t.get("refresh_token"):
            return None
        cfg = load_config()
        resp = requests.post(
            SPOTIFY_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": t["refresh_token"],
                "client_id": cfg.get("client_id", ""),
            },
            timeout=20,
        )
        resp.raise_for_status()
        d = resp.json()
        t["access_token"] = d["access_token"]
        t["expires_at"] = time.time() + d.get("expires_in", 3600)
        if d.get("refresh_token"):  # Spotify rotates refresh tokens
            t["refresh_token"] = d["refresh_token"]
        save_tokens(t)
        return t["access_token"]


# Pending PKCE logins: state -> {"verifier": ..., "created": ...}
_pkce_pending: dict[str, dict] = {}


def make_auth_url() -> str:
    cfg = load_config()
    if not cfg.get("client_id"):
        raise RuntimeError("Save your Spotify Client ID first (step 1).")
    now = time.time()
    for k in [k for k, v in _pkce_pending.items() if now - v["created"] > 900]:
        _pkce_pending.pop(k, None)
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    state = uuid.uuid4().hex
    _pkce_pending[state] = {"verifier": verifier, "created": now}
    q = urllib.parse.urlencode({
        "client_id": cfg["client_id"],
        "response_type": "code",
        "redirect_uri": f"http://{HOST}:{PORT}/callback",
        "scope": "playlist-read-private playlist-read-collaborative",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "show_dialog": "true",
    })
    return f"https://accounts.spotify.com/authorize?{q}"


def _callback_page(ok: bool, msg: str) -> str:
    mark = "✓" if ok else "✗"
    color = "#1db954" if ok else "#f85149"
    title = "Signed in" if ok else "Sign-in failed"
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>Spotify sign-in</title>"
        "<style>body{font:16px/1.6 'Segoe UI',sans-serif;background:#0d1117;color:#e6edf3;"
        "display:grid;place-items:center;min-height:100vh;margin:0}"
        ".card{background:#161b22;border:1px solid #2b3442;border-radius:12px;"
        "padding:32px 40px;max-width:440px;text-align:center}"
        "p{color:#8b98a9;margin:0}"
        "button{margin-top:18px;font:inherit;font-weight:600;cursor:pointer;border:none;"
        "border-radius:8px;padding:10px 22px;background:#1db954;color:#04140a}</style>"
        f"</head><body><div class='card'><div style='font-size:40px;color:{color}'>{mark}</div>"
        f"<h2 style='margin:12px 0 6px'>{title}</h2><p>{html.escape(msg)}</p>"
        "<button onclick='window.close()'>Close this window</button></div></body></html>"
    )


_token_cache: dict = {"token": None, "expires_at": 0.0}
_token_lock = threading.Lock()


def spotify_token() -> str:
    cfg = load_config()
    if not cfg.get("client_id") or not cfg.get("client_secret"):
        raise RuntimeError("Spotify client credentials are not configured yet.")
    with _token_lock:
        if _token_cache["token"] and time.time() < _token_cache["expires_at"] - 60:
            return _token_cache["token"]
        last_err: Exception | None = None
        for url in (SPOTIFY_TOKEN_URL, SPOTIFY_TOKEN_URL_LEGACY):
            try:
                resp = requests.post(
                    url,
                    auth=(cfg["client_id"], cfg["client_secret"]),
                    data={"grant_type": "client_credentials"},
                    timeout=15,
                )
                resp.raise_for_status()
                data = resp.json()
                _token_cache["token"] = data["access_token"]
                _token_cache["expires_at"] = time.time() + data.get("expires_in", 3600)
                return _token_cache["token"]
            except requests.HTTPError as e:
                # Spotify retired /api/client (404) — fall back to the other
                # endpoint. Real auth errors (400/401) raise as-is.
                if e.response is not None and e.response.status_code == 404:
                    last_err = e
                    continue
                raise
        raise last_err or RuntimeError("Spotify token request failed")


def _spotify_get(path: str, token: str | None = None, **params):
    if token is None:
        token = spotify_token()
    resp = requests.get(
        SPOTIFY_API + path,
        headers={"Authorization": f"Bearer {token}"},
        params=params or None,
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Spotify URL / track resolution
# ---------------------------------------------------------------------------

def parse_spotify_url(url: str):
    url = url.strip()
    m = re.search(
        r"spotify\.com/(?:[a-z]{2,3}/)?(track|album|playlist|artist)/([A-Za-z0-9]+)", url
    )
    if m:
        return m.group(1), m.group(2)
    m = re.search(r"spotify:(track|album|playlist|artist):([A-Za-z0-9]+)", url)
    if m:
        return m.group(1), m.group(2)
    if re.fullmatch(r"[A-Za-z0-9]{22}", url):
        return "track", url
    return None, None


def _norm_track(item: dict):
    """Normalize a Spotify track object (or playlist item wrapper) to our shape."""
    t = item.get("track") or item
    if not t or not t.get("id") or t.get("is_local"):
        return None
    artists = ", ".join(a.get("name", "") for a in t.get("artists", []))
    album_obj = t.get("album") or {}
    images = album_obj.get("images") or []
    return {
        "id": t["id"],
        "title": t.get("name", "Unknown"),
        "artist": artists or "Unknown Artist",
        "album": album_obj.get("name", ""),
        "duration_ms": t.get("duration_ms"),
        "image": images[0]["url"] if images else None,
    }


def _playlist_tracks_via_embed(ident: str) -> list[dict]:
    """Fallback reader: public playlist pages embed the full track list in
    the __NEXT_DATA__ JSON of https://open.spotify.com/embed/playlist/{id}.
    No API token needed. Album/cover may be empty — convert_track enriches
    those lazily via /tracks/{id}."""
    resp = requests.get(
        f"https://open.spotify.com/embed/playlist/{ident}",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        timeout=25,
    )
    resp.raise_for_status()
    m = re.search(
        r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>',
        resp.text, re.S,
    )
    if not m:
        raise RuntimeError("Could not read the playlist page.")
    entity = (
        json.loads(m.group(1))
        .get("props", {}).get("pageProps", {}).get("state", {})
        .get("data", {}).get("entity", {})
    )
    tracks = []
    for t in entity.get("trackList") or []:
        if t.get("entityType") != "track":
            continue
        uri_m = re.search(r"spotify:track:([A-Za-z0-9]+)", t.get("uri") or "")
        tracks.append({
            "id": uri_m.group(1) if uri_m else None,
            "title": t.get("title") or "Unknown",
            "artist": t.get("subtitle") or "Unknown Artist",
            "album": "",
            "duration_ms": t.get("duration"),
            "image": None,
        })
    if not tracks:
        raise RuntimeError("That playlist page had no tracks — private playlists "
                           "need the one-time Spotify sign-in.")
    return tracks


def resolve_url(url: str) -> dict:
    kind, ident = parse_spotify_url(url)
    if kind == "track":
        t = _norm_track(_spotify_get(f"/tracks/{ident}"))
        return {"kind": "track", "tracks": [t] if t else []}

    if kind == "album":
        data = _spotify_get(f"/albums/{ident}")
        tracks = []
        for i in data.get("tracks", {}).get("items", []):
            t = _norm_track(i)
            if t:
                tracks.append(t)
        return {"kind": "album", "tracks": tracks}

    if kind == "playlist":
        # Preferred: Web API with a signed-in account (best metadata, works
        # for private playlists too). Spotify is currently 403-ing this
        # endpoint even for signed-in users, so fall back to the public
        # playlist page, which embeds the full track list.
        token = None
        try:
            token = get_user_token()
        except Exception:
            token = None
        if token is not None:
            try:
                tracks, offset = [], 0
                while True:
                    data = _spotify_get(f"/playlists/{ident}/tracks", token=token, limit=100, offset=offset)
                    for i in data.get("items", []):
                        t = _norm_track(i)
                        if t:
                            tracks.append(t)
                    if not data.get("next") or offset >= 1000:
                        break
                    offset += 100
                if tracks:
                    return {"kind": "playlist", "tracks": tracks}
            except Exception:
                pass  # endpoint blocked/empty — try the page fallback
        try:
            return {"kind": "playlist", "tracks": _playlist_tracks_via_embed(ident)}
        except Exception as e:
            if token is None:
                raise SpotifyLoginRequired(
                    "Couldn't read that playlist without an account sign-in. "
                    "Use the “Sign in with Spotify” button, then load this link again."
                ) from e
            raise

    if kind == "artist":
        data = _spotify_get(f"/artists/{ident}/top", market="US")
        tracks = []
        for i in data.get("tracks", []):
            t = _norm_track(i)
            if t:
                tracks.append(t)
            if len(tracks) >= 50:
                break
        return {"kind": "artist", "tracks": tracks}

    raise ValueError(f"Unrecognized Spotify link: {url}")


# ---------------------------------------------------------------------------
# YouTube search + MP3 conversion
# ---------------------------------------------------------------------------

def _sanitize(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', " ", name)
    return re.sub(r"\s+", " ", name).strip() or "untitled"


# ---------------------------------------------------------------------------
# YouTube cookies
# YouTube increasingly demands sign-in ("Sign in to confirm you're not a bot").
# Cookies from a browser where YouTube works (ideally signed in) get us past
# it. We probe each candidate once per process and cache the winner.
# ---------------------------------------------------------------------------

_cookie_source: dict | None = None
_cookie_lock = threading.Lock()
_YT_BROWSERS = ("edge", "chrome", "firefox", "brave", "opera", "vivaldi", "chromium")


def invalidate_cookie_source() -> None:
    """Forget the cached cookie source (e.g. before a bot-check retry)."""
    global _cookie_source
    with _cookie_lock:
        _cookie_source = None


def cookie_source() -> dict:
    """Extra yt-dlp opts: cookies.txt (if present) or the first browser whose
    cookies let us talk to YouTube. {} = proceed without cookies."""
    global _cookie_source
    with _cookie_lock:
        if _cookie_source is not None:
            return _cookie_source
        if yt_dlp is None:
            _cookie_source = {}
            return _cookie_source
        cfg = load_config()
        candidates: list[dict] = []
        p = (cfg.get("cookies_file") or "").strip()
        if p and Path(p).expanduser().is_file():
            candidates.append({"cookiefile": str(Path(p).expanduser())})
        local = APP_DIR / "cookies.txt"
        if local.is_file():
            candidates.append({"cookiefile": str(local)})
        pref = (cfg.get("youtube_browser") or "").strip().lower()
        order = [pref] if pref in _YT_BROWSERS else []
        order += [b for b in _YT_BROWSERS if b not in order]
        for b in order:
            candidates.append({"cookiesfrombrowser": (b,)})
        if not candidates:
            _cookie_source = {}
            return _cookie_source
        # probe with a stable, embeddable video
        probe = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        for src in candidates:
            try:
                with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, **src}) as y:
                    y.extract_info(probe, download=False)
                _cookie_source = src
                return src
            except Exception:
                continue
        _cookie_source = {}  # nothing worked; proceed without cookies
        return _cookie_source


def _is_bot_check(e: Exception) -> bool:
    msg = str(e).lower()
    return ("not a bot" in msg or "sign in to confirm" in msg
            or "unusual traffic" in msg or "please sign in to continue" in msg)


def _ydl_opts(tmp: Path, quality: str) -> dict:
    opts = {
        "outtmpl": str(tmp / "%(id)s.%(ext)s"),
        "format": "bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": quality,
            }
        ],
    }
    if imageio_ffmpeg is not None:
        try:
            # full path to the binary — imageio-ffmpeg ships a renamed exe
            # (ffmpeg-win-x86_64-vN.exe) so a directory won't be found
            opts["ffmpeg_location"] = str(imageio_ffmpeg.get_ffmpeg_exe())
        except Exception:
            pass
    opts.update(cookie_source())
    return opts


def _score_entry(entry: dict, title: str, artist: str, duration_ms: int | None) -> float:
    score = 0.0
    views = entry.get("view_count") or 0
    score += min(views, 20_000_000) / 1_000_000

    dur = entry.get("duration") or 0
    if duration_ms and dur:
        diff = abs(dur - duration_ms / 1000)
        if diff > 120:
            score -= 500
        else:
            score -= diff / 20

    etitle = (entry.get("title") or "").lower()
    words = [w for w in re.findall(r"[a-z0-9']{3,}", (title or "").lower())][:4]
    if words:
        hits = sum(1 for w in words if w in etitle)
        score += hits * 0.5
    ea = (entry.get("uploader") or "") + " " + (entry.get("channel") or "")
    ea = ea.lower()
    if artist and artist.lower() in ea:
        score += 2.0
    if re.search(r"\b(live|karaoke|cover|slowed|sped|123|lyrics video|visualizer)\b", etitle):
        score -= 1.5
    return score


def find_best_video(title: str, artist: str, duration_ms: int | None) -> dict:
    query = f"{artist} {title} official audio"
    opts = {"quiet": True, "no_warnings": True}
    if imageio_ffmpeg is not None:
        try:
            opts["ffmpeg_location"] = str(imageio_ffmpeg.get_ffmpeg_exe())
        except Exception:
            pass
    opts.update(cookie_source())
    with yt_dlp.YoutubeDL(opts) as ydl:
        data = ydl.extract_info(f"ytsearch5:{query}", download=False)
    entries = [e for e in (data.get("entries") or [])
             if e and (e.get("webpage_url") or e.get("url"))]
    if not entries:
        raise RuntimeError("No YouTube results for this track.")
    best = max(entries, key=lambda e: _score_entry(e, title, artist, duration_ms))
    return best


def convert_track(track: dict, index: int, total: int, outdir: Path, quality: str) -> Path:
    """Find, download, convert and tag one track. Returns the final .mp3 path."""
    workdir = outdir / "_work"
    workdir.mkdir(parents=True, exist_ok=True)
    tmp = workdir / f"track_{index:03d}"
    tmp.mkdir(exist_ok=True)

    # 0) best-effort enrichment (album + cover) for tracks that came from the
    #    playlist-page fallback, which only has title/artist/length. /tracks/{id}
    #    still works with client credentials, so this is cheap and optional.
    if track.get("id") and not (track.get("album") and track.get("image")):
        try:
            full = _norm_track(_spotify_get(f"/tracks/{track['id']}"))
            if full:
                if not track.get("album"):
                    track["album"] = full.get("album") or ""
                if not track.get("image"):
                    track["image"] = full.get("image")
        except Exception:
            pass  # album/cover are optional — the YouTube match still works

    # 1+2) find the best matching video, then download + extract MP3.
    #      Pass the URL (not the search entry) so yt-dlp re-extracts fresh with
    #      our "bestaudio/best" selector and the MP3 postprocessor. Handing it
    #      the search entry would reuse the video+audio merge the search step
    #      picked and download the whole video stream.
    def _fetch_once() -> None:
        entry = find_best_video(track["title"], track["artist"], track.get("duration_ms"))
        video_url = entry.get("webpage_url") or entry.get("url")
        opts = _ydl_opts(tmp, quality)
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([video_url])

    try:
        _fetch_once()
    except Exception as e:
        if not _is_bot_check(e):
            raise
        # YouTube's bot check: re-probe browser cookies (the user may have
        # signed in to a browser since the last attempt) and retry once.
        invalidate_cookie_source()
        try:
            _fetch_once()
        except Exception as e2:
            raise RuntimeError(
                "YouTube asked for a sign-in (bot check) and the browser "
                "cookies didn't get through. Make sure YouTube works in one of "
                "your browsers (Edge/Chrome/Firefox) — ideally while signed in — "
                "then retry this track."
            ) from e2

    produced = list(tmp.glob("*.mp3"))
    if not produced:
        raise RuntimeError("Download finished but no MP3 was produced.")
    raw = max(produced, key=lambda p: p.stat().st_size)

    # 3) move into place with a friendly name
    final_name = f"{index:02d} - {track['artist']} - {track['title']}.mp3"
    final = outdir / _sanitize(final_name)
    os.replace(raw, final)

    # 4) tag
    if MP3 is not None:
        mp3 = MP3(str(final))
        if mp3.tags is None:
            mp3.add_tags()
        mp3.tags["TIT2"] = TIT2(encoding=3, text=track["title"])
        mp3.tags["TPE1"] = TPE1(encoding=3, text=track["artist"])
        if track.get("album"):
            mp3.tags["TALB"] = TALB(encoding=3, text=track["album"])
        mp3.tags["TCON"] = TCON(encoding=3, text=track["artist"])
        mp3.tags["TRCK"] = TRCK(encoding=3, text=f"{index}/{total}")
        if track.get("image"):
            try:
                img = requests.get(track["image"], timeout=20)
                if img.ok:
                    mime = img.headers.get("Content-Type", "image/jpeg")
                    mp3.tags["APIC"] = APIC(
                        encoding=3, mime=mime, type=3, desc="cover", data=img.content
                    )
            except Exception:
                pass  # cover art is optional
        mp3.save()

    return final


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

def _job_update(job: dict, **fields) -> None:
    with JOBS_LOCK:
        job.update(fields)


def _run_job(job: dict, tracks: list[dict], mixtape_name: str, quality: str) -> None:
    outdir = MUSIC_DIR / "Mixtapes" / _sanitize(mixtape_name)
    outdir.mkdir(parents=True, exist_ok=True)
    _job_update(job, status="running", outdir=str(outdir),
                total=len(tracks), done=0,
                results=[{"title": t["title"], "artist": t["artist"],
                          "status": "pending", "error": None, "file": None}
                         for t in tracks])
    failed = 0
    try:
        for i, t in enumerate(tracks, start=1):
            _job_update(job, current=f"{i}/{len(tracks)}: {t['artist']} - {t['title']}")
            res = job["results"][i - 1]
            res["status"] = "working"
            try:
                final = convert_track(t, i, len(tracks), outdir, quality)
                res["status"] = "done"
                res["file"] = final.name
            except Exception as e:  # keep going on per-track failures
                failed += 1
                res["status"] = "error"
                res["error"] = str(e) or e.__class__.__name__
            _job_update(job, done=i)
        # tidy work dir
        workdir = outdir / "_work"
        if workdir.exists():
            import shutil
            shutil.rmtree(workdir, ignore_errors=True)
        # zip for easy sharing
        if any(r["status"] == "done" for r in job["results"]):
            zip_path = outdir.with_suffix(".zip")
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for r in job["results"]:
                    if r["status"] == "done" and r["file"]:
                        p = outdir / r["file"]
                        if p.exists():
                            zf.write(p, arcname=f"{_sanitize(mixtape_name)}/{r['file']}")
            _job_update(job, zip=str(zip_path))
        status = "done" if failed < len(tracks) else "error"
        _job_update(job, status=status,
                    message=(f"{len(tracks) - failed} of {len(tracks)} tracks converted"
                             if failed else f"{len(tracks)} tracks converted"))
    except Exception as e:
        _job_update(job, status="error", message=str(e),
                    detail=traceback.format_exc(limit=5))


# ---------------------------------------------------------------------------
# CSRF guard
#
# Browsers always send an Origin header on cross-site POSTs, so a malicious
# web page can never call our mutating endpoints. Our own UI sends the
# loopback origin (allowed), and non-browser clients (curl, local scripts)
# send no Origin header at all (allowed).
# ---------------------------------------------------------------------------

_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _origin_allowed() -> bool:
    origin = request.headers.get("Origin")
    if not origin:
        return True
    try:
        p = urllib.parse.urlsplit(origin)
    except ValueError:
        return False
    return (
        p.scheme == "http"
        and (p.hostname or "").lower() in _ALLOWED_HOSTS
        and p.port == PORT
    )


@app.before_request
def _csrf_guard():
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not _origin_allowed():
        return jsonify(error="Blocked: cross-origin request (CSRF guard)."), 403


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return app.send_static_file("index.html")


@app.route("/api/health")
def health():
    ok, missing = deps_ok()
    return jsonify(ok=True, deps_ok=ok, missing=missing)


@app.route("/api/version")
def version():
    return jsonify(version=APP_VERSION)


@app.route("/api/config", methods=["GET"])
def get_config():
    cfg = load_config()
    return jsonify(
        configured=bool(cfg.get("client_id") and cfg.get("client_secret")),
        youtube_browser=cfg.get("youtube_browser") or "",
        has_cookies_file=(APP_DIR / "cookies.txt").is_file(),
    )


@app.route("/api/config", methods=["POST"])
def set_config():
    data = request.get_json(force=True) or {}
    client_id = (data.get("client_id") or "").strip()
    client_secret = (data.get("client_secret") or "").strip()
    yt_browser = (data.get("youtube_browser") or "").strip().lower()
    if yt_browser not in ("", "edge", "chrome", "firefox", "brave", "opera", "vivaldi", "chromium"):
        yt_browser = ""
    cfg = load_config()
    if not (client_id and client_secret) and not (cfg.get("client_id") and cfg.get("client_secret")):
        return jsonify(error="Both Client ID and Client Secret are required."), 400
    if client_id:
        cfg["client_id"] = client_id
    if client_secret:
        cfg["client_secret"] = client_secret
    if yt_browser:
        cfg["youtube_browser"] = yt_browser
    else:
        cfg.pop("youtube_browser", None)
    save_config(cfg)
    invalidate_cookie_source()  # browser preference may have changed
    # verify before we claim success
    try:
        spotify_token()
    except Exception as e:
        return jsonify(error=f"Spotify rejected those credentials: {e}"), 400
    return jsonify(ok=True)


@app.route("/api/auth_url")
def auth_url():
    """Start a Spotify account sign-in (needed for playlists)."""
    try:
        url = make_auth_url()
    except Exception as e:
        return jsonify(error=str(e)), 400
    return jsonify(url=url)


@app.route("/api/auth_status")
def auth_status():
    return jsonify(logged_in=bool(load_tokens().get("refresh_token")))


@app.route("/api/auth_logout", methods=["POST"])
def auth_logout():
    if TOKENS_FILE.exists():
        try:
            TOKENS_FILE.unlink()
        except Exception:
            pass
    return jsonify(ok=True)


@app.route("/callback")
def spotify_callback():
    """Spotify redirects here after the user approves the sign-in."""
    code = request.args.get("code", "")
    state = request.args.get("state", "")
    err = request.args.get("error", "")
    entry = _pkce_pending.pop(state, None)
    if err or not code or not entry:
        return _callback_page(
            False,
            err or "Spotify sign-in did not complete. Click the button again and approve access.",
        )
    cfg = load_config()
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": f"http://{HOST}:{PORT}/callback",
        "client_id": cfg.get("client_id", ""),
        "code_verifier": entry["verifier"],
    }
    try:
        try:
            resp = requests.post(SPOTIFY_TOKEN_URL, data=payload, timeout=20)
            resp.raise_for_status()
        except requests.HTTPError:
            # Some Spotify app setups expect the client secret — retry with it.
            if not cfg.get("client_secret"):
                raise
            resp = requests.post(
                SPOTIFY_TOKEN_URL,
                auth=(cfg["client_id"], cfg["client_secret"]),
                data=payload,
                timeout=20,
            )
            resp.raise_for_status()
        d = resp.json()
        t = load_tokens()
        t["access_token"] = d["access_token"]
        t["expires_at"] = time.time() + d.get("expires_in", 3600)
        if d.get("refresh_token"):
            t["refresh_token"] = d["refresh_token"]
        save_tokens(t)
    except Exception as e:
        return _callback_page(False, f"Could not finish the sign-in: {e}")
    return _callback_page(
        True,
        "Your Spotify account is connected. Close this window and go back to Mixtape Maker.",
    )


@app.route("/api/resolve", methods=["POST"])
def resolve():
    data = request.get_json(force=True) or {}
    raw_urls = data.get("urls") or []
    if isinstance(raw_urls, str):
        raw_urls = [u for u in raw_urls.splitlines() if u.strip()]
    tracks: list[dict] = []
    seen: set[str] = set()
    sources: list[dict] = []
    errors: list[str] = []
    needs_login = False
    for url in raw_urls:
        try:
            res = resolve_url(url)
            for t in res["tracks"]:
                if t["id"] in seen:
                    continue
                seen.add(t["id"])
                t["source"] = url
                t["sourceKind"] = res["kind"]
                tracks.append(t)
            sources.append({"url": url, "kind": res["kind"], "count": len(res["tracks"])})
        except SpotifyLoginRequired as e:
            needs_login = True
            errors.append(str(e))
        except Exception as e:
            errors.append(f"{url}: {e}")
    if not tracks and not errors:
        return jsonify(error="No valid Spotify links found. Paste links like "
                             "https://open.spotify.com/track/... or a playlist URL."), 400
    return jsonify(tracks=tracks, sources=sources, errors=errors, needs_login=needs_login)


@app.route("/api/convert", methods=["POST"])
def convert():
    ok, missing = deps_ok()
    if not ok:
        return jsonify(error="Missing dependencies: " + ", ".join(missing)
                       + ". Run: pip install -r requirements.txt"), 400
    data = request.get_json(force=True) or {}
    tracks = data.get("tracks") or []
    tracks = [t for t in tracks if t.get("title")]
    if not tracks:
        return jsonify(error="Nothing to convert — select at least one track."), 400
    mixtape_name = (data.get("mixtape_name") or "My Mixtape").strip() or "My Mixtape"
    quality = str(data.get("quality") or "320")
    if quality not in ("128", "192", "256", "320"):
        quality = "320"
    with JOBS_LOCK:
        # count + register in ONE lock acquisition so two simultaneous
        # requests can't both squeeze under the limit
        active = sum(1 for j in JOBS.values() if j.get("status") in ("starting", "running"))
        if active >= MAX_ACTIVE_JOBS:
            return jsonify(error=f"{active} mixtapes are already running — max {MAX_ACTIVE_JOBS} at a time. Wait for one to finish."), 429
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "status": "starting", "total": len(tracks), "done": 0,
               "results": [], "current": "", "message": None}
        JOBS[job_id] = job
    threading.Thread(
        target=_run_job, args=(job, tracks, mixtape_name, quality), daemon=True
    ).start()
    return jsonify(job_id=job_id)


@app.route("/api/job/<job_id>")
def job_status(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return jsonify(error="Unknown job"), 404
        return jsonify({**job, "results": [dict(r) for r in job["results"]]})


@app.route("/api/download/<job_id>")
def download(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        zip_path = job.get("zip") if job else None
    if not job or not zip_path or not Path(zip_path).exists():
        return jsonify(error="No mixtape available to download yet."), 404
    return send_file(zip_path, as_attachment=True,
                     download_name=Path(zip_path).name)


@app.route("/api/open_folder/<job_id>", methods=["POST"])
def open_folder(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        outdir = job.get("outdir") if job else None
    if not outdir or not Path(outdir).exists():
        return jsonify(error="Folder does not exist yet."), 404
    start = getattr(os, "startfile", None)
    if start is None:
        os.system(f'xdg-open "{outdir}" >/dev/null 2>&1')
    else:
        start(outdir)
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def main():
    ok, missing = deps_ok()
    if not ok:
        print("=" * 62)
        print("  Mixtape Maker needs extra packages: " + ", ".join(missing))
        print("  Install them with:  pip install -r requirements.txt")
        print("=" * 62)
    url = f"http://{HOST}:{PORT}"
    if not os.environ.get("NO_BROWSER"):
        t = threading.Timer(1.0, lambda: webbrowser.open(url))
        t.daemon = True
        t.start()
    print(f"  Mixtape Maker running at {url}")
    print("  Ctrl+C to stop.")
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
