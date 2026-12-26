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
from datetime import timedelta

DEFAULTS = {"enabled": False, "rounds": 10, "match": 0.8, "typed_worth": 2}
SHORTS_DEFAULTS = {"enabled": False, "title": "Say today's Short", "url": ""}
MAX_ROUNDS = 50
MAX_TEXT = 60_000
MIN_WORDS = 8          # a paragraph shorter than this isn't worth a lock
SKIP_WAIT = 600        # seconds between asking to skip and the feed opening
SKIP_REASON_MIN = 10   # characters
KEEP_DAYS = 60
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


class PracticeError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- the daily count

class Practice:
    def __init__(self, folder, clock=time.time):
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
    def shorts_config(gate):
        return {**SHORTS_DEFAULTS, **(gate.get("shorts") or {})}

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
            row["detail"] = "No paragraphs yet. Press Practice at the top and paste them in."
        else:
            row["detail"] = (f"{st['paragraph']['title']}, {min(st['count'], st['rounds'])} "
                             f"of {st['rounds']} times")
        return row

    def shorts_row(self, gate, today):
        cfg = self.shorts_config(gate)
        if not cfg["enabled"]:
            return None
        with self.lock:
            done = bool(self._today(self._log(), today).get("short"))
        return {"id": "shorts", "kind": "shorts", "title": cfg["title"], "done": done,
                "video": None, "error": None, "url": cfg["url"],
                "detail": "You said it's recorded" if done else "Record it, then mark it here."}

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
            if not day.get("skip_at"):
                reason = " ".join(str(reason).split())[:200]
                if len(reason) < SKIP_REASON_MIN:
                    raise PracticeError("Write a few words on why, so you'll see it later.")
                day["skip_at"], day["skip_reason"] = self.clock() + SKIP_WAIT, reason
            elif self.clock() < day["skip_at"]:
                raise PracticeError("The wait isn't over yet", 409)
            else:
                day["done"], day["skipped"] = True, day.get("skip_reason") or "no reason given"
            self._save(log, today)
        return self.status(gate, today)

    def mark_short(self, gate, today):
        if not self.shorts_config(gate)["enabled"]:
            raise PracticeError("The daily Short isn't part of your lock", 409)
        with self.lock:
            log = self._log()
            self._today(log, today)["short"] = True
            self._save(log, today)

    def settings(self, gate):
        cfg, shorts = self.config(gate), self.shorts_config(gate)
        return {"enabled": cfg["enabled"], "rounds": cfg["rounds"], "text": self.text(),
                "shorts_enabled": shorts["enabled"], "shorts_url": shorts["url"]}

    def update(self, gate, today, new):
        """Change the settings in `gate` (the caller saves it). Making today's
        lock easier has to wait until today's lock is done."""
        cfg, shorts = self.config(gate), self.shorts_config(gate)
        enabled = bool(new.get("enabled"))
        shorts_enabled = bool(new.get("shorts_enabled"))
        text = str(new.get("text", ""))
        url = str(new.get("shorts_url", "")).strip()
        try:
            rounds = int(new.get("rounds", cfg["rounds"]))
        except (TypeError, ValueError):
            raise PracticeError("How many times has to be a number")
        if not 1 <= rounds <= MAX_ROUNDS:
            raise PracticeError(f"Pick between 1 and {MAX_ROUNDS} times")
        if len(text) > MAX_TEXT:
            raise PracticeError("That's too much text")
        if url and not re.match(r"https?://[^\s]+$", url):
            raise PracticeError("The recorder link has to start with https://")
        paras = parse_paragraphs(text)
        if enabled and not paras:
            raise PracticeError("Paste at least one paragraph first")
        for p in paras:
            if p["words"] < MIN_WORDS:
                raise PracticeError(f"\u201c{p['title']}\u201d has fewer than {MIN_WORDS} words to say. "
                                    "Join it to another paragraph.")
        with self.lock:
            st = self.status(gate, today)
            if st and not st["done"] and st["paragraph"]:
                if not enabled or rounds < cfg["rounds"] or (st["count"] and text != self.text()):
                    raise PracticeError("Finish today's practice first, then you can change this.", 409)
            short = self.shorts_row(gate, today)
            if short and not short["done"] and not shorts_enabled:
                raise PracticeError("Do today's Short first, then you can turn this off.", 409)
            self._write(self.text_file, text)
        gate["practice"] = {**(gate.get("practice") or {}), "enabled": enabled, "rounds": rounds}
        gate["shorts"] = {**(gate.get("shorts") or {}), "enabled": shorts_enabled, "url": url}
        return gate
