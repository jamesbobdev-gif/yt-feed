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
**Daily lock** at the top, tick practice, paste your paragraphs and switch it on.

- **One paragraph a day**, in order. It moves on only after a finished day.
- **Say it** in Chrome or Edge: press Start speaking, say it, press Done. A round
  counts when at least 80% of the words came through in the right order, and the
  ones you missed are marked. Words disappear as the count goes up, so the last
  rounds are from memory.
- **Or type it** when you can't speak. One typed round counts as 2. Pasting is off.
- **Daily recordings**: you can also require one or more recordings made on
  another page, one per line as `name | link | code`. Every one has to be done.
  With `code`, you type the six digits that page shows once a take is saved
  (see below). Without it you tick the recording off yourself.
- **Without typing the code**: give the app a link to a list it can read, such as
  a Google Sheet open to anyone with the link. When a recorder adds the day's
  code there as `c123456`, that recording ticks itself off within a minute. The
  list holds only numbers, and typing the code still works if it can't be read.
- **Practice somewhere else**: if another page of yours does the practicing and shows
  a code when you're done, untick practice here and add that page to the daily list.
  My Feed then shows no paragraph, only whether it's done.
- **Can't practice today?** Give a reason, wait 10 minutes, and practice is off
  for the day. The paragraph returns tomorrow and the skip is shown for 30 days.
- Practice also works during the nightly curfew, so it can be done before videos
  open. Until today's is done, the lock can't be made easier from the page.

Paragraphs live in `practice.txt` and the count in `practice-log.json`, next to
the server and git-ignored. Speech is turned into text by the browser, which
sends the audio to Google (Chrome) or Microsoft (Edge). More settings are under
`practice` in `gate.json`: `match` (share of words needed) and `typed_worth`.
`"enabled": false` at the top of `gate.json` still switches every lock off.

### The day's code

The server can't look into a recorder page, so a page can show a code instead:
`code("<its link>|<YYYY-MM-DD>")`, only once that day's take is saved. The link
must be written exactly as in the settings, and the date is the local one. It's
a nudge, not a secret.

```js
function code(text) {
  let h = 0x811C9DC5;
  for (const b of new TextEncoder().encode(text)) h = Math.imul(h ^ b, 0x01000193);
  h = Math.imul(h ^ h >>> 16, 0x85EBCA6B);
  h = Math.imul(h ^ h >>> 13, 0xC2B2AE35);
  return String(((h ^ h >>> 16) >>> 0) % 1000000).padStart(6, "0");
}
```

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
