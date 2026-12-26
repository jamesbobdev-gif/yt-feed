# My Feed — personal YouTube channel feed

A local web app that shows only the latest videos from channels you choose.
No YouTube homepage, no recommendations, no Shorts, no API key.

## Setup

1. **Requirements**: Python 3.10+ (standard library only — no `pip install`).
2. **Create your channel list**: `cp channels.example.json channels.json`
   (Windows: `copy channels.example.json channels.json`), or just start the
   server and add channels from the UI.
3. **Run**: `python server.py`, then open <http://localhost:3007>.

### Optional: auto-start on Windows
Copy `Start My Feed.example.vbs` → `Start My Feed.vbs` and
`watchdog.example.vbs` → `watchdog.vbs`, edit the folder path inside each for
your machine, then double-click `Start My Feed.vbs` to launch — or point a Task
Scheduler job (at logon + every 5 min) / a Startup-folder shortcut at
`watchdog.vbs` to keep it alive. Errors land in `server.log`.

## Use it

- **Add a channel**: paste `@handle`, any channel/video URL, or a raw `UC...` id into the box. It's added to whichever tab (Videos / Music) is active; re-adding an existing channel moves it to the current tab.
- **Filter**: click a channel chip; click ✕ on a chip to remove the channel.
- **Play (Videos tab)**: click a card — plays in an embedded player (youtube-nocookie, `rel=0` so related videos stay on-channel). Watched videos are dimmed (stored in the browser's localStorage).
- **Music tab**: audio only — clicking a track plays it through an invisible player; a bottom bar gives play/pause/next/prev/stop and tracks auto-advance down the list. Music keeps playing while you browse the Videos tab (and pauses if you start a video). The music section is not limited to the 1-month window.

## Daily recording gate

The **Videos** feed stays locked until today's recording is saved: an audio or
video file (1 MB or more) created or saved today, local time, in
`~/Videos/My Channel/raw` (set your own in `gate.json`). Music stays playable. The lock screen re-checks
every 20 seconds, so the feed opens on its own once the file lands, and stays
open until midnight.

- **Change the folder or add another** (say, a second channel's recordings):
  edit `recordings` in `gate.json` (see `gate.example.json`). Every listed
  folder must have a recording today.
- **Optional YouTube check**: add channels on the lock screen (or `channels` in
  `gate.json`) to also require a public upload dated today on each one.
- **Emergency off switch**: set `"enabled": false` in `gate.json`.

## Practice lock (optional)

Learning a script? The Videos feed can also stay locked until you've said one
paragraph of it out loud, 10 times by default. It's **off** until you press
**Practice** at the top, paste your paragraphs and switch it on.

- **One paragraph a day**, in order. It moves on only after a finished day.
- **Say it** in Chrome or Edge: press Start speaking, say it, press Done. A round
  counts when at least 80% of the words came through in the right order, and the
  ones you missed are marked. Words disappear as the count goes up, so the last
  rounds are from memory.
- **Or type it** when you can't speak. One typed round counts as 2. Pasting is off.
- **The daily Short**: you can also require today's Short, with a link to where
  you record it. The app can't see that page, so you mark it done yourself.
- **Can't practice today?** Give a reason, wait 10 minutes, and practice is off
  for the day. The paragraph returns tomorrow and the skip is shown for 30 days.
- Practice also works during the nightly curfew, so it can be done before videos
  open. Until today's is done, the lock can't be made easier from the page.

Paragraphs live in `practice.txt` and the count in `practice-log.json`, next to
the server and git-ignored. Speech is turned into text by the browser, which
sends the audio to Google (Chrome) or Microsoft (Edge). More settings are under
`practice` in `gate.json`: `match` (share of words needed) and `typed_worth`.
`"enabled": false` at the top of `gate.json` still switches every lock off.

Tests: `python -m unittest`.

## How it works

YouTube shut down its public RSS feeds in 2026, so `server.py` fetches each
channel's `/videos` page and parses the embedded `ytInitialData` JSON
(`lockupViewModel` items). Shorts and livestreams are excluded. Results are
cached for 10 minutes per channel.
Only videos from the last ~1 month are shown (`MAX_AGE_DAYS` in `server.py`).
Your channel list lives in `channels.json` next to the server.

If YouTube changes its page markup again, the place to fix is
`parse_lockup()` / `find_video_renderers()` in `server.py`.

## License

[MIT](LICENSE).
