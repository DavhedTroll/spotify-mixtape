# 🎧 Mixtape Maker

You know how you can't hand someone a Spotify link and expect them to enjoy it? They'll
lose it, or it'll die with a paywall, or they'll never click it. So: **paste a Spotify
link, get real MP3 files back.** The old-school mixtape, except the Sharpie doesn't run out.

## How to use it (the easy way)

1. Download **`SpotifyMixtape.exe`** from the [latest release](https://github.com/DavhedTroll/spotify-mixtape/releases/latest).
2. Double-click it. A console window opens and your browser shows the app.
   *(Windows may ask "Are you sure?" — click **More info → Run anyway**. It's an
   unsigned program, so Windows is just being cautious. It's fine. Probably.)*
3. First time only: paste in your Spotify API keys (see below) and hit **Save**.
4. Paste your track / album / playlist links, pick what you want, click **Build mixtape**.
5. Your MP3s land in `Music\Mixtapes\<name>\` — song titles, artist names, and cover
   art already filled in. Grab the zip from the app and send it to someone who needs
   good music in their life.

That's it. Everything runs on your own computer — nothing is uploaded anywhere, no
account required beyond the one-time key setup below.

## Getting the Spotify keys (one-time, ~2 minutes)

The app needs a free "app key" from Spotify to look up song details. Think of it as a
library card for the song info:

1. Go to <https://developer.spotify.com/dashboard> and log in with your Spotify account.
2. Click **Create app**. Name it anything (e.g. "Mixtape Maker").
3. In the redirect URI box, add exactly: `http://127.0.0.1:8742/callback`
4. Copy the **Client ID** and **Client Secret** into the app and hit **Save & test connection**.

You only do this once — the keys live on your computer and never leave it.

## When something goes wrong

- **"Sign in to confirm you're not a bot"** — YouTube thinks *you're* the bot. Make
  sure YouTube videos play in one of your browsers (ideally while signed in), then retry.
- **A playlist won't load** — public playlists work with zero setup. Private ones need
  a one-time *Sign in with Spotify* — just approve it in the browser when asked.
- **"Spotify rejected those credentials"** — double-check the ID and secret from step 3 above.
- **Downloads suddenly stop working** — YouTube changes things often, and this app leans
  on a tireless helper called yt-dlp to keep up. If you run it from source,
  `pip install -U yt-dlp` fixes it. (The exe bundles its own copy; rebuild if you must.)
- **A track just fails** — occasionally an obscure track has no good match on YouTube.
  Skip it; the rest of the mixtape still plays.

## Running from source (if you're a developer)

```bat
pip install -r requirements.txt
python app.py        :: or just double-click run.bat
```

Building your own exe: run `build_exe.bat` — the result lands in `dist\`.

| File | What it is |
|---|---|
| `app.py` | The whole backend (Flask + conversion logic) |
| `static/index.html` | The whole frontend (no build step, no framework — on purpose) |
| `config.json` | Your Spotify keys — created on first save, never shared |
| `tokens.json` | Spotify sign-in token — created after you sign in |

## A note on this — personal use only

This is a personal project. It is **not affiliated with, endorsed by, or connected to
Spotify or YouTube** in any way.

Making mixtapes for yourself, family, and friends is the whole point — that's what
mixtapes are *for*. But let's be honest about what this does: downloading Spotify's
audio isn't allowed by Spotify's terms, and the audio here is matched from public
YouTube uploads (the same trick online converters use), which YouTube's terms also
don't allow. So keep it personal: don't sell it, don't redistribute it commercially,
and remember the artists and labels own the music. If you love a track, buy it or
stream it — the artists would much rather you did.

Use it at your own discretion and risk, and don't hold the author responsible for how
anyone uses it. Now go make someone's week better. 🎵