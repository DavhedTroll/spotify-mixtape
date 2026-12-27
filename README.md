# 🎧 Mixtape Maker

Paste a Spotify link → get real MP3 files of the whole thing, ready to share.

## How to use it (the easy way)

1. Download **`SpotifyMixtape.exe`** from the [latest release](https://github.com/DavhedTroll/spotify-mixtape/releases/latest).
2. Double-click it. A console window opens and your browser shows the app.
   *(Windows may ask "Are you sure?" — click **More info → Run anyway**. It's an
   unsigned program, so Windows is just being cautious.)*
3. First time only: paste in your Spotify API keys (see below) and hit **Save**.
4. Paste your track / album / playlist links, pick what you want, click **Build mixtape**.
5. Your MP3s end up in `Music\Mixtapes\<name>\` — with song titles, artist names,
   and cover art already filled in. Grab the zip from the app and send it.

That's it. Everything runs on your own computer — nothing is uploaded anywhere.

## Getting the Spotify keys (one-time, ~2 minutes)

The app needs a free "app key" from Spotify to look up song details:

1. Go to <https://developer.spotify.com/dashboard> and log in with your Spotify account.
2. Click **Create app**. Name it anything (e.g. "Mixtape Maker").
3. In the redirect URI box, add exactly: `http://127.0.0.1:8742/callback`
4. Copy the **Client ID** and **Client Secret** into the app and hit **Save & test connection**.

You only do this once — the keys stay on your computer.

## When something goes wrong

- **"Sign in to confirm you're not a bot"** — YouTube is being suspicious. Make sure
  YouTube videos play in one of your browsers (ideally while signed in), then retry.
- **A playlist won't load** — public playlists work with no setup. Private ones need a
  one-time *Sign in with Spotify* — just approve it in the browser when asked.
- **"Spotify rejected those credentials"** — double-check the ID and secret from step 3 above.
- **Downloads suddenly stop working** — YouTube changes things often; this app reads it
  from a helper called yt-dlp. If you run it from source, `pip install -U yt-dlp` fixes it.
  (The exe bundles its own copy, so rebuild it with the latest yt-dlp.)
- **A track just fails** — occasionally there's no good match on YouTube for an obscure
  track. Skip it; everything else still converts.

## Running from source (if you're a developer)

```bat
pip install -r requirements.txt
python app.py        :: or just double-click run.bat
```

Building your own exe: run `build_exe.bat` — the result lands in `dist\`.

| File | What it is |
|---|---|
| `app.py` | The whole backend (Flask + conversion logic) |
| `static/index.html` | The whole frontend (no build step, no framework) |
| `config.json` | Your Spotify keys — created on first save, never shared |
| `tokens.json` | Spotify sign-in token — created after you sign in |

## A note on this — personal use only

This is a personal project. It is **not affiliated with, endorsed by, or connected to
Spotify or YouTube** in any way.

Making mixtapes for yourself, family, and friends is fine. But be aware: downloading
Spotify's audio isn't allowed by Spotify's terms, and the audio here is matched from
public YouTube uploads (the same trick online converters use), which YouTube's terms
also don't allow. So please keep it personal — don't sell it, don't redistribute it
commercially, and remember the artists and labels own the music. Support them if you can.

Use it at your own discretion and risk, and don't hold the author responsible for how
anyone uses it.