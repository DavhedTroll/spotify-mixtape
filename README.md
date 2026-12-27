# 🎧 Mixtape Maker

A local Windows app that turns **Spotify links** (tracks, albums, playlists) into a
folder of tagged **MP3s** you can zip up and send to friends — no web services,
no accounts, no per-use fees.

```
Spotify link ──▶ Spotify Web API (metadata) ──▶ YouTube match (yt-dlp) ──▶ MP3 + ID3 tags ──▶ mixtape folder / zip
```

## Quick start

1. Install [Python 3.10+](https://python.org) (tick “Add to PATH” during install), or just
   double-click **`run.bat`** — it installs everything for you.
2. Double-click **`run.bat`** (or run `python app.py`). Your browser opens
   `http://127.0.0.1:8742`.
3. **One-time setup:** get free API credentials at
   <https://developer.spotify.com/dashboard> → *Create app* (name it anything) →
   under *Redirect URIs* add `http://127.0.0.1:8742/callback`. Copy the **Client ID**
   and **Client Secret** into the app and hit *Save & test connection*. They’re
   stored in `config.json` on your machine.
4. **Optional:** *Sign in with Spotify* (one-time) if you want to load **private**
   playlists. Public tracks/albums/playlists work without it. If you do sign in,
   approve in the browser — the refresh token is stored locally in `tokens.json`
   and keeps working as long as you keep using the app.
5. Paste Spotify track/album/playlist links (one per line), pick the tracks,
   name the mixtape, and hit **Build mixtape**.
6. Finished MP3s (with cover art + ID3 tags) land in
   `Music\Mixtapes\<name>\` — download the zip from the app, or open the folder.

## How it works

- **Metadata** comes from Spotify’s official Web API. Tracks/albums use anonymous
  (client-credentials) mode. **Playlists** are tried via the signed-in account
  first; Spotify currently 403s that endpoint even for signed-in users, so the app
  falls back to the public playlist page (which embeds the full track list).
  Public playlists work with no sign-in at all; private ones need it.
  Missing album/cover info is filled in lazily per track via `/tracks/{id}`.
- **Audio** is matched on YouTube by searching “`artist + title`”, scoring candidates
  by view count, runtime similarity, and title match, then downloaded with
  [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) and converted to MP3 (128–320 kbps)
  with the ffmpeg binary bundled by `imageio-ffmpeg` — **no separate ffmpeg install needed**.
- Files are named `01 - Artist - Title.mp3` and tagged (title, artist, album, track no., cover).

## Project layout

```
spotify-mixtape/
├── app.py            # Flask server + all conversion logic
├── static/index.html # the whole UI (HTML/CSS/JS, no build step)
├── requirements.txt
├── run.bat           # one-click launcher on Windows
├── config.json       # created on first save (Spotify credentials)
└── tokens.json       # created after Spotify sign-in (refresh token)
```

## Troubleshooting

| Problem | Fix |
|---|---|
| A track fails with “Sign in to confirm you're not a bot” | YouTube is asking for sign-in. Make sure YouTube works in one of your browsers (Edge/Chrome/Firefox — ideally while signed in), then just retry the track; the app automatically uses that browser's cookies. You can force a specific browser in the setup card, or drop a `cookies.txt` export into the app folder. |
| A playlist won't load | Public playlists load from Spotify's public page (no sign-in needed). Private ones need the one-time *Sign in with Spotify* — approve once in the browser. If the redirect fails, check the app has redirect URI `http://127.0.0.1:8742/callback` in the Spotify dashboard. |
| Sign-in works but the app says “not signed in” again | The refresh token was revoked (Spotify account → settings → connected apps). Sign in again. |
| `Spotify rejected those credentials` | Re-check ID/secret in the Spotify dashboard; secrets are single-line. |
| `Missing dependencies` | `pip install -r requirements.txt` (or re-run `run.bat`). |
| A track fails with “No YouTube results” | Rare — try a different spelling or skip that track; the rest still convert. |
| YouTube changes something and downloads break | `pip install -U yt-dlp` (yt-dlp tracks YouTube changes constantly). |
| Port 8742 in use | Change `PORT` at the top of `app.py`. |

## Making a single .exe (optional)

```bat
pip install pyinstaller
pyinstaller --onefile --name MixtapeMaker --collect-submodules yt_dlp app.py
```

`dist\MixtapeMaker.exe` is self-contained (ffmpeg included). Your friends would need
their own Spotify client credentials if they run it — credentials never leave your PC.

## A note on this — personal use only

This project is intended for **personal use only**. It is not affiliated with, endorsed
by, or connected to Spotify or YouTube in any way.

Spotify’s ToS doesn’t allow downloading its audio, and the audio here is sourced from
public YouTube uploads (the same technique as the online converters) — which YouTube’s
ToS also doesn’t allow. That’s fine for making personal mixtapes for friends and family;
it is **not** a license to redistribute tracks commercially or publish the files. Artists
and labels own the masters — support the music.

If you found this repo: use it at your own discretion and risk, keep it personal, and don’t
hold the author responsible for how anyone uses it.
