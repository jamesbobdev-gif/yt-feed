"""Daily practice lock for My Feed: say today's paragraph out loud N times.

The paragraphs live in practice.txt and the progress in practice-log.json, both
next to the server and both git-ignored, so nothing you are learning is ever
published. Speech is turned into text by the browser; this module only compares
that text with the paragraph and keeps count.
"""
import json
import os
import re
import threading
import time
import urllib.request
from datetime import timedelta

DEFAULTS = {"enabled": False, "rounds": 10, "match": 0.8, "typed_worth": 2}
MAX_RECORDINGS = 5
MAX_ROUNDS = 50
MAX_TEXT = 60_000
MIN_WORDS = 8          # a paragraph shorter than this isn't worth a lock
SKIP_WAIT = 600        # seconds between asking to skip and the feed opening
SKIP_REASON_MIN = 10   # characters
KEEP_DAYS = 60
SIGNAL_TTL = 15        # seconds between looks at the signal list
# Nobody really speaks faster than 6 words a second or types faster than 3.
FASTEST = {"voice": 6.0, "typed": 3.0}

# ---------------------------------------------------------------- comparing words

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: (i + 2) * 10 for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}
_WHOLE = {"cannot": "can not", "can't": "can not", "won't": "will not", "gonna": "going to",
          "wanna": "want to", "gotta": "got to", "cause": "because", "'cause": "because",
          "ok": "okay", "let's": "let us", "y'all": "you all"}
_ENDINGS = (("n't", " not"), ("'ll", " will"), ("'re", " are"), ("'ve", " have"),
            ("'m", " am"), ("'d", " would"))
_IS = {"it's", "that's", "what's", "he's", "she's", "who's", "there's", "here's", "where's",
       "how's", "name's", "everything's"}
_IGNORED = {"dollar", "dollars", "buck", "bucks"}  # "$100" and "100 bucks" are the same thing


def _plain(token):
    """One written token -> the words you'd hear, lower case, no punctuation."""
    t = token.lower().replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)
    out = []
    for piece in re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+(?:'[^\W\d_]+)*", t):
        if piece in _WHOLE:
            piece = _WHOLE[piece]
        elif piece in _IS:
            piece = piece[:-2] + " is"
        else:
            for end, full in _ENDINGS:
                if piece.endswith(end) and len(piece) > len(end):
                    piece = piece[:-len(end)] + full
                    break
            else:
                piece = piece.removesuffix("'s").replace("'", "")
        out += piece.split()
    return out


def _join_numbers(words):
    """[(word, {token indexes})] with spoken numbers turned into digits:
    "three hundred sixty nine", "three sixty nine" and "369" all become 369."""
    out, i = [], 0
    while i < len(words):
        w = words[i][0]
        if w not in _UNITS and w not in _TENS:
            out.append(words[i])
            i += 1
            continue
        total, last, idx, j = 0, None, set(), i
        while j < len(words):
            w = words[j][0]
            if w == "and" and last == "hundred" and j + 1 < len(words) \
                    and (words[j + 1][0] in _UNITS or words[j + 1][0] in _TENS):
                idx |= words[j][1]
                j += 1
                continue
            if w in _TENS and last in (None, "hundred"):
                total, last = total + _TENS[w], "tens"
            elif w in _TENS and last == "unit" and 0 < total < 10:
                total, last = total * 100 + _TENS[w], "tens"   # "three sixty nine"
            elif w in _UNITS and (last in (None, "hundred") or (last == "tens" and 0 < _UNITS[w] < 10)):
                total, last = total + _UNITS[w], "unit" if last is None else "end"
            elif w == "hundred" and last == "unit" and 0 < total < 10:
                total, last = total * 100, "hundred"
            else:
                break
            idx |= words[j][1]
            j += 1
        out.append((str(total), idx))
        i = j
    return [x for x in out if x[0] not in _IGNORED]


def heard_words(text):
    return [w for w, _ in _join_numbers([(w, {0}) for t in text.split() for w in _plain(t)])]


def split_tokens(text):
    """The paragraph as display tokens. Cues like "(fist bump)" and blanks like
    "____" are shown but never have to be said."""
    tokens, depth = [], 0
    for raw in text.split():
        opens, closes = len(re.findall(r"[(\[]", raw)), len(re.findall(r"[)\]]", raw))
        cue = depth > 0 or opens > 0
        depth = max(0, depth + opens - closes)
        tokens.append({"t": raw, "cue": cue or not _plain(raw)})
    if depth:  # an unclosed bracket must not swallow the rest of the paragraph
        for tok in tokens:
            tok["cue"] = not _plain(tok["t"])
    return tokens


def expected_words(tokens):
    return _join_numbers([(w, {i}) for i, tok in enumerate(tokens) if not tok["cue"]
                          for w in _plain(tok["t"])])


def score(tokens, transcript):
    """(share of the words said in the right order, indexes of the missed tokens)."""
    want = expected_words(tokens)
    got = heard_words(transcript)[:max(400, len(want) * 5)]
    if not want:
        return 0.0, []
    n, m = len(want), len(got)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = best[i + 1][j + 1] + 1 if want[i][0] == got[j] \
                else max(best[i + 1][j], best[i][j + 1])
    missed, i, j = set(), 0, 0
    while i < n:
        if j < m and want[i][0] == got[j]:
            i, j = i + 1, j + 1
        elif j < m and best[i][j + 1] >= best[i + 1][j]:
            j += 1
        else:
            missed |= want[i][1]
            i += 1
    return best[0][0] / n, sorted(missed)


def parse_paragraphs(text):
    """Blank lines separate paragraphs. A first line starting with # is a title."""
    out, title = [], None
    for block in re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n").replace("\r", "\n")):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if lines and lines[0].startswith("#"):
            title = lines.pop(0).lstrip("# ").strip() or None
        if not lines:
            continue  # a title on its own belongs to the next block
        tokens = split_tokens(" ".join(lines))
        out.append({"title": title or f"Paragraph {len(out) + 1}", "tokens": tokens,
                    "words": len(expected_words(tokens))})
        title = None
    return out


# ---------------------------------------------------------------- daily recordings
# Recordings made on a page this server can't read. A page can prove a take was
# saved by showing the day's code (below); without that, you tick it off yourself.

def day_code(url, day):
    """The six digits a recorder page shows for `day` (YYYY-MM-DD) once a take is
    saved. No secret: it stops an absent-minded tick, not someone who reads this.
    The page works it out the same way, see README.md."""
    h = 0x811C9DC5
    for b in f"{url}|{day}".encode("utf-8"):
        h = (h ^ b) * 0x01000193 & 0xFFFFFFFF
    h = (h ^ h >> 16) * 0x85EBCA6B & 0xFFFFFFFF
    h = (h ^ h >> 13) * 0xC2B2AE35 & 0xFFFFFFFF
    h ^= h >> 16
    return f"{h % 1_000_000:06d}"


def signal_address(link):
    """Where to fetch a signal list. A Google Sheets link becomes its CSV export."""
    m = re.match(r"https://docs\.google\.com/spreadsheets/d/([\w-]+)", link)
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" if m else link


def fetch_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "my-feed"})
    with urllib.request.urlopen(req, timeout=8) as r:
        if "html" in r.headers.get("Content-Type", ""):  # a sign-in page, not the list
            raise ValueError("it isn't open to anyone with the link")
        return r.read(1_000_000).decode("utf-8", "replace")


class Signal:
    """A list elsewhere on the web that holds the day codes of finished recordings
    (each written as c123456), so nobody has to type them. Read in the background:
    a slow or missing connection never holds up the feed."""

    def __init__(self, fetch=fetch_text, clock=time.time):
        self.fetch, self.clock = fetch, clock
        self.link, self.at, self.codes, self.problem, self.job = None, 0.0, set(), None, None

    def _read(self, link):
        try:
            found, problem = set(re.findall(r"\bc(\d{6})\b", self.fetch(signal_address(link)))), None
        except Exception as e:  # offline, refused, not shared: the typed code still works
            found, problem = None, str(e) or type(e).__name__
        if link == self.link:
            self.codes = self.codes if found is None else found
            self.problem = problem

    def check(self, link, wait=2.5):
        """The codes in the list, at most SIGNAL_TTL seconds old when the web allows."""
        if link != self.link:
            self.link, self.at, self.codes, self.problem, self.job = link, 0.0, set(), None, None
        if not (self.job and self.job.is_alive()) and self.clock() - self.at >= SIGNAL_TTL:
            self.at = self.clock()
            self.job = threading.Thread(target=self._read, args=(link,), daemon=True)
            self.job.start()
        if self.job:
            self.job.join(wait)
        return self.codes


def parse_recordings(text):
    """One per line: name | link | code. The link and the word "code" are optional."""
    out = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        parts = [x.strip() for x in line.split("|")]
        title, url = parts[0], parts[1] if len(parts) > 1 else ""
        last = parts[2].lower() if len(parts) > 2 else ""
        if not title or len(parts) > 3 or last not in ("", "code"):
            raise PracticeError(f"\u201c{line.strip()[:60]}\u201d should look like: name | link | code")
        if url and not re.match(r"https?://[^\s]+$", url):
            raise PracticeError(f"The link for \u201c{title}\u201d has to start with https://")
        if last and not url:
            raise PracticeError(f"\u201c{title}\u201d needs its link, because the code depends on it")
        if any(x["title"] == title for x in out):
            raise PracticeError(f"\u201c{title}\u201d is there twice")
        out.append({"title": title, "url": url, "code": bool(last)})
    if len(out) > MAX_RECORDINGS:
        raise PracticeError(f"Up to {MAX_RECORDINGS} recordings a day")
    return out


class PracticeError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- the daily count

class Practice:
    def __init__(self, folder, clock=time.time, signal=None):
        self.signal = signal or Signal()
        self.text_file = os.path.join(folder, "practice.txt")
        self.log_file = os.path.join(folder, "practice-log.json")
        self.clock = clock
        self.lock = threading.RLock()
        self.round = None  # (mode, started_at) of the round being said right now

    @staticmethod
    def config(gate):
        c = {**DEFAULTS, **(gate.get("practice") or {})}
        c["rounds"] = min(MAX_ROUNDS, max(1, int(c["rounds"])))
        c["match"] = min(1.0, max(0.3, float(c["match"])))
        c["typed_worth"] = max(1, int(c["typed_worth"]))
        return c

    @staticmethod
    def daily(gate):
        """The recordings asked for every day: [{title, url, code}], or []."""
        if "daily_recordings" in gate:
            return gate["daily_recordings"] or []
        old = gate.get("shorts") or {}  # the first version had one, without a code
        if not old.get("enabled"):
            return []
        return [{"title": old.get("title") or "Today's Short", "url": old.get("url", ""), "code": False}]

    def text(self):
        try:
            with open(self.text_file, encoding="utf-8-sig") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def _write(self, path, content):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp, path)

    def _log(self):
        try:
            with open(self.log_file, encoding="utf-8") as f:
                log = json.load(f)
        except (OSError, ValueError):  # missing or damaged: start a fresh log
            log = {}
        if not isinstance(log, dict):
            log = {}
        log.setdefault("next", 0)
        log.setdefault("days", {})
        return log

    def _save(self, log, today):
        oldest = (today - timedelta(days=KEEP_DAYS)).isoformat()
        log["days"] = {d: v for d, v in log["days"].items() if d >= oldest}
        self._write(self.log_file, json.dumps(log, indent=2, ensure_ascii=False))

    def _today(self, log, today):
        return log["days"].setdefault(today.isoformat(), {})

    def _paragraph(self, log, day, paras):
        index = day.get("index", log["next"]) % len(paras)
        return index, paras[index]

    @staticmethod
    def _level(count, rounds, fails):
        """0 all words, 1 every third word hidden, 2 first letters, 3 from memory.
        Two misses in a row bring some words back."""
        share = count / rounds
        base = 0 if share < .3 else 1 if share < .6 else 2 if share < .8 else 3
        return max(0, base - fails // 2)

    def status(self, gate, today):
        """What the lock screen shows, or None when the practice lock is off."""
        cfg = self.config(gate)
        if not cfg["enabled"]:
            return None
        with self.lock:
            log = self._log()
            day = self._today(log, today)
            paras = parse_paragraphs(self.text())
            since = (today - timedelta(days=30)).isoformat()
            st = {"count": day.get("count", 0), "rounds": cfg["rounds"], "match": cfg["match"],
                  "typed_worth": cfg["typed_worth"], "done": bool(day.get("done")),
                  "skipped": day.get("skipped"), "paragraph": None, "skip_wait": None,
                  "skips": sum(1 for d, v in log["days"].items() if d >= since and v.get("skipped"))}
            if day.get("skip_at"):
                st["skip_wait"] = max(0, round(day["skip_at"] - self.clock()))
            if paras:
                index, p = self._paragraph(log, day, paras)
                st["paragraph"] = {"number": index + 1, "of": len(paras), "title": p["title"],
                                   "tokens": p["tokens"]}
                st["level"] = self._level(st["count"], cfg["rounds"], day.get("fails", 0))
            return st

    def row(self, gate, today):
        """The practice line of the lock's checklist, or None when it's off."""
        st = self.status(gate, today)
        if st is None:
            return None
        row = {"id": "practice", "kind": "practice", "title": "Say today's paragraph",
               "done": st["done"], "video": None, "error": None, "detail": ""}
        if st["skipped"]:
            row["detail"] = "Skipped today: " + st["skipped"]
        elif not st["paragraph"]:
            row["detail"] = "No paragraphs yet. Press Daily lock at the top and paste them in."
        else:
            row["detail"] = (f"{st['paragraph']['title']}, {min(st['count'], st['rounds'])} "
                             f"of {st['rounds']} times")
        return row

    def recording_rows(self, gate, today):
        """One checklist line for each daily recording."""
        with self.lock:
            log = self._log()
            day = self._today(log, today)
        rows, link = [], gate.get("signal")
        for item in self.daily(gate):
            saved = (day.get("recorded") or {}).get(item["title"]) or {}
            code = bool(item.get("code"))
            wait = max(0, round(saved["skip_at"] - self.clock())) if saved.get("skip_at") else None
            if saved.get("skipped"):
                detail = "Skipped today: " + saved["skipped"]
            elif saved.get("done"):
                detail = "Done today" if saved.get("code") else "You said it's done"
            elif code and link:
                detail = "Ticks itself off about a minute after you finish."
                if self.signal.problem and self.signal.link == link:
                    detail = f"Couldn't check by itself ({self.signal.problem}). Type the code instead."
            else:
                detail = "Finish it there, then type the code it shows." if code \
                    else "Do it, then mark it here."
            rows.append({"id": "daily:" + item["title"], "kind": "daily", "title": item["title"],
                         "done": bool(saved.get("done")), "video": None, "error": None,
                         "url": item.get("url", ""), "code": code, "skip_wait": wait,
                         "auto": bool(code and link and not self.signal.problem),
                         "detail": detail})
        return rows

    def start(self, gate, today, mode):
        if mode not in FASTEST:
            raise PracticeError("Unknown way to practice")
        st = self.status(gate, today)
        if st is None or st["done"]:
            raise PracticeError("Nothing to practice right now", 409)
        if not st["paragraph"]:
            raise PracticeError("Add your paragraphs first", 409)
        with self.lock:
            # A typed round stays open while mistakes are fixed, so its clock keeps running.
            if not (mode == "typed" and self.round and self.round[0] == "typed"):
                self.round = (mode, self.clock())
        return st

    def finish(self, gate, today, transcript):
        """Score the round that start() opened and count it when it's good enough."""
        cfg = self.config(gate)
        with self.lock:
            started = self.round
            if started and started[0] == "voice":
                self.round = None  # a spoken round is one try
            if not cfg["enabled"] or started is None:
                raise PracticeError("Start a round first", 409)
            log = self._log()
            day = self._today(log, today)
            paras = parse_paragraphs(self.text())
            if day.get("done") or not paras:
                raise PracticeError("Nothing to practice right now", 409)
            index, p = self._paragraph(log, day, paras)
            mode, began = started
            if self.clock() - began < p["words"] / FASTEST[mode]:
                raise PracticeError("That was too fast to count. Take it at a normal pace.", 409)
            share, missed = score(p["tokens"], str(transcript))
            passed = share >= cfg["match"]
            day["index"] = index  # today's paragraph is fixed from the first try on
            if passed:
                self.round = None
                day["count"] = day.get("count", 0) + (cfg["typed_worth"] if mode == "typed" else 1)
                day["fails"] = 0
                if day["count"] >= cfg["rounds"]:
                    day["done"] = True
                    log["next"] = (index + 1) % len(paras)
            else:
                day["fails"] = day.get("fails", 0) + 1
            self._save(log, today)
            return {"passed": passed, "score": round(share, 3), "missed": missed,
                    "detail": self.row(gate, today)["detail"], "practice": self.status(gate, today)}

    def skip(self, gate, today, reason):
        """The emergency way out: give a reason, wait ten minutes, then ask again.
        The same paragraph comes back tomorrow."""
        st = self.status(gate, today)
        if st is None or st["done"]:
            raise PracticeError("Nothing to skip right now", 409)
        with self.lock:
            log = self._log()
            day = self._today(log, today)
            if self._skip_step(day, reason):
                day["done"] = True
            self._save(log, today)
        return self.status(gate, today)

    def _recording(self, gate, log, today, title):
        """(the recording's settings, its saved state for today) of one not done yet."""
        item = next((x for x in self.daily(gate) if x["title"] == title), None)
        if item is None:
            raise PracticeError("That recording isn't part of your lock", 409)
        saved = self._today(log, today).setdefault("recorded", {}).setdefault(title, {})
        if saved.get("done"):
            raise PracticeError("That one is already done", 409)
        return item, saved

    def mark_recorded(self, gate, today, title, code=""):
        with self.lock:
            log = self._log()
            item, saved = self._recording(gate, log, today, title)
            if item.get("code"):
                if re.sub(r"\D", "", str(code)) != day_code(item["url"], today.isoformat()):
                    raise PracticeError("That isn't today's code. The page shows it once today's is done.")
                saved["code"] = True
            saved["done"] = True
            self._save(log, today)

    def look_for_recordings(self, gate, today, wait=2.5):
        """Tick off every recording whose code for today is in the signal list."""
        link = gate.get("signal")
        waiting = [r for r in self.recording_rows(gate, today) if r["code"] and not r["done"]] if link else []
        if not waiting:
            return
        codes = self.signal.check(link, wait)
        for r in waiting:
            code = day_code(r["url"], today.isoformat())
            if code in codes:
                self.mark_recorded(gate, today, r["title"], code)

    def skip_recording(self, gate, today, title, reason):
        """Same way out as skip(), for one recording."""
        with self.lock:
            log = self._log()
            _, saved = self._recording(gate, log, today, title)
            if self._skip_step(saved, reason):
                saved["done"] = True
            self._save(log, today)

    def _skip_step(self, state, reason):
        """First call: note the reason and start the wait. After the wait: skip."""
        if not state.get("skip_at"):
            reason = " ".join(str(reason).split())[:200]
            if len(reason) < SKIP_REASON_MIN:
                raise PracticeError("Write a few words on why, so you'll see it later.")
            state["skip_at"], state["skip_reason"] = self.clock() + SKIP_WAIT, reason
            return False
        if self.clock() < state["skip_at"]:
            raise PracticeError("The wait isn't over yet", 409)
        state["skipped"] = state.get("skip_reason") or "no reason given"
        return True

    def settings(self, gate):
        cfg = self.config(gate)
        lines = (" | ".join(x for x in (i["title"], i.get("url"), "code" if i.get("code") else "") if x)
                 for i in self.daily(gate))
        return {"enabled": cfg["enabled"], "rounds": cfg["rounds"], "text": self.text(),
                "signal": gate.get("signal") or "",
                "recordings": "\n".join(lines), "folders": bool(gate.get("recordings")),
                "has_folders": bool(gate.get("recordings") or gate.get("recordings_off"))}

    def update(self, gate, today, new):
        """Change the settings in `gate` (the caller saves it). Making today's
        lock easier has to wait until today's lock is done."""
        cfg, old_text = self.config(gate), self.text()
        enabled = bool(new.get("enabled"))
        text = str(new.get("text", ""))
        try:
            rounds = int(new.get("rounds", cfg["rounds"]))
        except (TypeError, ValueError):
            raise PracticeError("How many times has to be a number")
        if not 1 <= rounds <= MAX_ROUNDS:
            raise PracticeError(f"Pick between 1 and {MAX_ROUNDS} times")
        if len(text) > MAX_TEXT:
            raise PracticeError("That's too much text")
        daily = parse_recordings(str(new.get("recordings", "")))
        signal = str(new.get("signal", gate.get("signal") or "")).strip()
        if signal and not re.match(r"https://[^\s]+$", signal):
            raise PracticeError("The link that ticks recordings off has to start with https://")
        paras = parse_paragraphs(text)
        if enabled and not paras:
            raise PracticeError("Paste at least one paragraph first")
        for p in paras:
            if p["words"] < MIN_WORDS:
                raise PracticeError(f"\u201c{p['title']}\u201d has fewer than {MIN_WORDS} words to say. "
                                    "Join it to another paragraph.")
        folders = bool(new.get("folders", bool(gate.get("recordings"))))
        with self.lock:
            st = self.status(gate, today)
            # Practicing on another page instead is a swap, not a way out: its code is asked for today.
            before = {x["title"] for x in self.daily(gate)}
            swapped = not enabled and any(x["code"] and x["title"] not in before for x in daily)
            if st and not st["done"] and st["paragraph"] and not swapped:
                if not enabled or rounds < cfg["rounds"] or (st["count"] and text != old_text):
                    raise PracticeError("Finish today's practice first, then you can change this.", 409)
            kept = {x["title"]: x for x in daily}
            for row in self.recording_rows(gate, today):
                now = kept.get(row["title"])
                if not row["done"] and (now is None or (row["code"] and not now["code"])):
                    raise PracticeError(f"Finish \u201c{row['title']}\u201d for today first, "
                                        "then you can change it.", 409)
            if gate.get("recordings") and not folders and not daily:
                raise PracticeError("Add something to finish every day before you turn the folder check off.", 409)
            if not (enabled or daily or folders or gate.get("channels")):
                raise PracticeError("Keep at least one thing to do before videos open. "
                                    "To switch the whole lock off, use gate.json.")
            self._write(self.text_file, text)
        gate["practice"] = {**(gate.get("practice") or {}), "enabled": enabled, "rounds": rounds}
        gate["daily_recordings"] = daily
        gate["signal"] = signal
        gate.pop("shorts", None)
        if folders and not gate.get("recordings"):
            gate["recordings"] = gate.pop("recordings_off", None) or []
        elif not folders and gate.get("recordings"):
            gate["recordings_off"], gate["recordings"] = gate["recordings"], []
        return gate
