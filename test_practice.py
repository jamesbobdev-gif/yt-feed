"""Run with: python -m unittest"""
import http.client
import json
import os
import tempfile
import threading
import unittest
from datetime import date, timedelta
from http.server import ThreadingHTTPServer

import practice
import server
from practice import Practice, PracticeError

ONE = "Hi there (wave), my name's ____ and I paint fences for $369 dollars around here."
TWO = "We treat three feet up and 3 feet out so that nothing gets inside the house."
TEXT = f"# Opening\n{ONE}\n\n# Middle\n{TWO}\n"
SAID_ONE = "hi there my name is and I paint fences for three hundred sixty nine around here"
SAID_TWO = "we treat 3 feet up and three feet out so that nothing gets inside the house"
DAY = date(2026, 12, 28)


class Words(unittest.TestCase):
    def test_numbers_and_contractions_match_however_they_are_written(self):
        for said in ("$369", "369 dollars", "three sixty nine", "three hundred and sixty-nine bucks"):
            self.assertEqual(practice.heard_words(said), ["369"], said)
        self.assertEqual(practice.heard_words("one hundred dollars eighteen months"), ["100", "18", "months"])
        self.assertEqual(practice.heard_words("we\u2019ll can't"), practice.heard_words("we will cannot"))

    def test_cues_and_blanks_do_not_have_to_be_said(self):
        tokens = practice.split_tokens(ONE)
        self.assertEqual([t["t"] for t in tokens if t["cue"]], ["(wave),", "____"])
        self.assertEqual(practice.score(tokens, SAID_ONE), (1.0, []))

    def test_unclosed_bracket_does_not_swallow_the_rest(self):
        self.assertGreater(len(practice.expected_words(practice.split_tokens("say (this whole thing out loud"))), 5)

    def test_missed_words_are_pointed_at(self):
        tokens = practice.split_tokens(TWO)
        share, missed = practice.score(tokens, SAID_TWO.replace("nothing gets ", ""))
        self.assertLess(share, 1)
        self.assertEqual([tokens[i]["t"] for i in missed], ["nothing", "gets"])

    def test_order_matters_and_other_words_do_not_help(self):
        tokens = practice.split_tokens(TWO)
        self.assertLess(practice.score(tokens, " ".join(reversed(SAID_TWO.split())))[0], .5)
        self.assertLess(practice.score(tokens, "I would like to watch some videos now please")[0], .3)
        self.assertEqual(practice.score(tokens, "")[0], 0)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = 1000.0
        self.p = Practice(self.tmp.name, clock=lambda: self.now)
        self.gate = {}

    def on(self, **more):
        self.p.update(self.gate, DAY, {"enabled": True, "rounds": 10, "text": TEXT, **more})

    def say(self, words, day=DAY, mode="voice", wait=60):
        self.p.start(self.gate, day, mode)
        self.now += wait
        return self.p.finish(self.gate, day, words)


class Count(Base):
    def test_off_until_switched_on(self):
        self.assertIsNone(self.p.status({}, DAY))
        self.assertIsNone(self.p.row({}, DAY))
        self.assertEqual(self.p.recording_rows({}, DAY), [])

    def test_ten_rounds_open_the_day_and_the_next_paragraph_comes_tomorrow(self):
        self.on()
        levels = []
        for i in range(10):
            self.assertFalse(self.p.row(self.gate, DAY)["done"])
            levels.append(self.p.status(self.gate, DAY)["level"])
            self.assertEqual(self.say(SAID_ONE)["practice"]["count"], i + 1)
        self.assertEqual(levels, [0, 0, 0, 1, 1, 1, 2, 2, 3, 3])
        self.assertTrue(self.p.row(self.gate, DAY)["done"])
        tomorrow = self.p.status(self.gate, DAY + timedelta(days=1))
        self.assertEqual((tomorrow["paragraph"]["title"], tomorrow["count"], tomorrow["done"]), ("Middle", 0, False))

    def test_a_day_off_does_not_move_on(self):
        self.on()
        self.say(SAID_ONE)
        later = self.p.status(self.gate, DAY + timedelta(days=3))
        self.assertEqual((later["paragraph"]["title"], later["count"]), ("Opening", 0))

    def test_a_poor_round_does_not_count_and_two_bring_words_back(self):
        self.on()
        for _ in range(4):
            self.say(SAID_ONE)
        for _ in range(2):
            self.assertFalse(self.say("hi there I paint")["passed"])
        st = self.p.status(self.gate, DAY)
        self.assertEqual((st["count"], st["level"]), (4, 0))

    def test_a_round_counts_once_and_not_in_a_blink(self):
        self.on()
        self.say(SAID_ONE)
        with self.assertRaises(PracticeError):
            self.p.finish(self.gate, DAY, SAID_ONE)
        with self.assertRaises(PracticeError):
            self.say(SAID_ONE, wait=1)
        self.assertEqual(self.p.status(self.gate, DAY)["count"], 1)

    def test_typing_counts_double_and_mistakes_can_be_fixed(self):
        self.on()
        self.assertFalse(self.say("hi there", mode="typed")["passed"])
        self.now += 1
        self.assertEqual(self.p.finish(self.gate, DAY, SAID_ONE)["practice"]["count"], 2)
        with self.assertRaises(PracticeError):  # the next one needs its own round
            self.p.finish(self.gate, DAY, SAID_ONE)

    def test_the_count_survives_a_restart_and_a_damaged_log(self):
        self.on()
        self.say(SAID_ONE)
        self.assertEqual(Practice(self.tmp.name).status(self.gate, DAY)["count"], 1)
        with open(self.p.log_file, "w") as f:
            f.write("{oops")
        self.assertEqual(self.p.status(self.gate, DAY)["count"], 0)


class WaysOut(Base):
    def test_skip_needs_a_reason_and_a_wait_and_the_paragraph_returns(self):
        self.on()
        with self.assertRaises(PracticeError):
            self.p.skip(self.gate, DAY, "no")
        self.assertEqual(self.p.skip(self.gate, DAY, "I lost my voice")["skip_wait"], practice.SKIP_WAIT)
        with self.assertRaises(PracticeError):
            self.p.skip(self.gate, DAY, "")
        self.now += practice.SKIP_WAIT
        self.assertTrue(self.p.skip(self.gate, DAY, "")["done"])
        self.assertIn("I lost my voice", self.p.row(self.gate, DAY)["detail"])
        tomorrow = self.p.status(self.gate, DAY + timedelta(days=1))
        self.assertEqual((tomorrow["paragraph"]["title"], tomorrow["skips"], tomorrow["done"]), ("Opening", 1, False))

    def test_todays_lock_cannot_be_made_easier(self):
        self.on(recordings=TWO_RECORDINGS)
        same = {"enabled": True, "rounds": 10, "text": TEXT, "recordings": TWO_RECORDINGS}
        for change in ({"enabled": False}, {"rounds": 2}, {"recordings": ""}, {"recordings": "Medicare"},
                       {"recordings": TWO_RECORDINGS.replace(" | code", "")}):
            with self.assertRaises(PracticeError, msg=change):
                self.p.update(self.gate, DAY, {**same, **change})
        self.p.update(self.gate, DAY, {**same, "text": TEXT + "\nOne more paragraph to learn that is long enough here.\n"})
        self.p.update(self.gate, DAY, {**same, "recordings": TWO_RECORDINGS.replace("example.com/a", "example.com/b")})
        self.say(SAID_ONE)
        with self.assertRaises(PracticeError):
            self.p.update(self.gate, DAY, {**same, "text": "A b c d e f g h i j k."})

    def test_practice_can_move_to_a_page_with_a_code_the_same_day(self):
        self.on(recordings=TWO_RECORDINGS)
        moved = TWO_RECORDINGS.strip() + "\nPitch | https://example.com/p"
        off = {"enabled": False, "rounds": 10, "text": ""}
        for not_a_swap in (TWO_RECORDINGS, moved):  # nothing new, or nothing that proves it
            with self.assertRaises(PracticeError):
                self.p.update(self.gate, DAY, {**off, "recordings": not_a_swap})
        self.p.update(self.gate, DAY, {**off, "recordings": moved + " | code"})
        self.assertIsNone(self.p.status(self.gate, DAY))   # no paragraph reaches the page
        self.assertEqual(self.p.settings(self.gate)["text"], "")
        row = self.p.recording_rows(self.gate, DAY)[-1]
        self.assertEqual((row["title"], row["done"], row["code"]), ("Pitch", False, True))
        self.p.mark_recorded(self.gate, DAY, "Pitch", practice.day_code("https://example.com/p", DAY.isoformat()))
        self.assertTrue(self.p.recording_rows(self.gate, DAY)[-1]["done"])

    def test_bad_settings_are_refused(self):
        for bad in ({"text": ""}, {"text": "Too short."}, {"rounds": 0}, {"rounds": "x"},
                    {"recordings": "A | javascript:alert(1)"}, {"recordings": "A | https://x.y | codes"},
                    {"recordings": "A | code"}, {"recordings": "A\nA"}, {"recordings": "| https://x.y"},
                    {"recordings": "a\nb\nc\nd\ne\nf"}):
            with self.assertRaises(PracticeError, msg=bad):
                self.on(**bad)
        self.assertEqual(self.gate, {})

    def test_folder_check_can_be_swapped_for_daily_recordings_and_back(self):
        folders = [{"title": "Rec", "folder": "~/x"}]
        self.gate["recordings"] = folders
        self.on()
        self.assertEqual(self.gate["recordings"], folders)
        with self.assertRaises(PracticeError):  # not without something in its place
            self.on(folders=False)
        self.on(folders=False, recordings=TWO_RECORDINGS)
        self.assertEqual(self.gate["recordings"], [])
        self.assertEqual(self.p.settings(self.gate)["recordings"], TWO_RECORDINGS)
        self.on(folders=True, recordings=TWO_RECORDINGS)
        self.assertEqual(self.gate["recordings"], folders)


TWO_RECORDINGS = "Short | https://example.com/a | code\nMedicare"


class Recordings(Base):
    def done(self, day=DAY):
        return [r["done"] for r in self.p.recording_rows(self.gate, day)]

    def test_each_recording_is_its_own_line_and_lasts_one_day(self):
        self.on(recordings=TWO_RECORDINGS)
        self.assertEqual(self.done(), [False, False])
        self.p.mark_recorded(self.gate, DAY, "Medicare")
        self.assertEqual(self.done(), [False, True])
        for wrong in ("", "123456", practice.day_code("https://example.com/a", "2026-12-27"),
                      practice.day_code("https://example.com/b", "2026-12-28")):
            with self.assertRaises(PracticeError, msg=wrong):
                self.p.mark_recorded(self.gate, DAY, "Short", wrong)
        good = practice.day_code("https://example.com/a", "2026-12-28")
        self.p.mark_recorded(self.gate, DAY, "Short", f" {good[:3]} {good[3:]}")
        self.assertEqual(self.done(), [True, True])
        self.assertEqual(self.done(DAY + timedelta(days=1)), [False, False])
        with self.assertRaises(PracticeError):
            self.p.mark_recorded(self.gate, DAY, "Something else")

    def test_code_is_the_one_the_page_works_out(self):
        # The same values come out of the JavaScript in README.md.
        self.assertEqual(practice.day_code("https://example.com/a", "2026-12-28"), "821319")
        self.assertEqual(practice.day_code("https://example.com/a", "2026-12-29"), "223638")

    def test_one_recording_can_be_skipped_after_a_wait(self):
        self.on(recordings=TWO_RECORDINGS)
        with self.assertRaises(PracticeError):
            self.p.skip_recording(self.gate, DAY, "Short", "no")
        self.p.skip_recording(self.gate, DAY, "Short", "the page is down")
        self.assertEqual(self.p.recording_rows(self.gate, DAY)[0]["skip_wait"], practice.SKIP_WAIT)
        with self.assertRaises(PracticeError):
            self.p.skip_recording(self.gate, DAY, "Short", "")
        self.now += practice.SKIP_WAIT
        self.p.skip_recording(self.gate, DAY, "Short", "")
        self.assertEqual(self.done(), [True, False])
        self.assertIn("the page is down", self.p.recording_rows(self.gate, DAY)[0]["detail"])

    def test_the_first_versions_single_short_still_works(self):
        gate = {"shorts": {"enabled": True, "title": "Old", "url": "https://example.com"}}
        self.assertEqual([(r["title"], r["code"]) for r in self.p.recording_rows(gate, DAY)], [("Old", False)])


class ByItself(Base):
    """Recordings that tick themselves off through a list on the web."""
    LINK = "https://docs.google.com/spreadsheets/d/AbC_-1/edit?usp=sharing"

    def setUp(self):
        super().setUp()
        self.page, self.asked = "", []
        self.p.signal = practice.Signal(self.fetch, clock=lambda: self.now)
        self.on(recordings="Short | https://example.com/a | code\nMed | https://example.com/b | code\nTick me",
                signal=self.LINK)

    def fetch(self, url):
        self.asked.append(url)
        if isinstance(self.page, Exception):
            raise self.page
        return self.page

    def look(self, day=DAY):
        self.now += practice.SIGNAL_TTL
        self.p.look_for_recordings(self.gate, day)
        return [r["done"] for r in self.p.recording_rows(self.gate, day)]

    def code(self, page, day=DAY):
        return "c" + practice.day_code(f"https://example.com/{page}", day.isoformat())

    def test_each_one_ticks_itself_off_on_its_own_day(self):
        yesterday = DAY - timedelta(days=1)
        self.page = f"day,code\n{yesterday},{self.code('a', yesterday)}\n"
        self.assertEqual(self.look(), [False, False, False])
        self.page += f"{DAY},{self.code('b')}\n"
        self.assertEqual(self.look(), [False, True, False])
        self.page += f"{DAY},{self.code('a')}\n"
        self.assertEqual(self.look(), [True, True, False])  # no code, no guessing
        self.assertEqual(self.look(DAY + timedelta(days=1)), [False, False, False])
        self.assertEqual(self.asked[0], "https://docs.google.com/spreadsheets/d/AbC_-1/export?format=csv")

    def test_it_stops_looking_when_done_and_does_not_look_too_often(self):
        self.page = self.code("a") + "," + self.code("b")
        self.look()
        n = len(self.asked)
        self.look()
        self.assertEqual(len(self.asked), n)
        self.p.look_for_recordings(self.gate, DAY + timedelta(days=1))
        self.p.look_for_recordings(self.gate, DAY + timedelta(days=1))
        self.assertEqual(len(self.asked), n + 1)

    def test_when_the_list_cannot_be_read_the_code_still_works(self):
        self.page = ValueError("it isn't open to anyone with the link")
        self.assertEqual(self.look(), [False, False, False])
        row = self.p.recording_rows(self.gate, DAY)[0]
        self.assertFalse(row["auto"])
        self.assertIn("isn't open to anyone", row["detail"])
        self.p.mark_recorded(self.gate, DAY, "Short", self.code("a")[1:])
        self.page = self.code("b")
        self.assertEqual(self.look(), [True, True, False])

    def test_a_slow_list_does_not_hold_up_the_feed(self):
        gate_open = threading.Event()
        self.addCleanup(gate_open.set)
        self.p.signal = practice.Signal(lambda url: gate_open.wait(5) and self.code("a"), clock=lambda: self.now)
        self.p.look_for_recordings(self.gate, DAY, wait=.05)
        self.assertFalse(self.p.recording_rows(self.gate, DAY)[0]["done"])
        gate_open.set()
        self.p.look_for_recordings(self.gate, DAY)
        self.assertTrue(self.p.recording_rows(self.gate, DAY)[0]["done"])

    def test_only_https_links(self):
        with self.assertRaises(PracticeError):
            self.on(signal="file:///etc/passwd")


class OverHttp(unittest.TestCase):
    """The real server, on a spare port, with its files in a temporary folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = 1000.0
        old = (server.GATE_FILE, server.practice, server.ALLOWED_HOSTS, server.get_feed)
        self.addCleanup(lambda: [setattr(server, n, v) for n, v in zip(
            ("GATE_FILE", "practice", "ALLOWED_HOSTS", "get_feed"), old)])
        server.GATE_FILE = os.path.join(self.tmp.name, "gate.json")
        server.practice = Practice(self.tmp.name, clock=lambda: self.now)
        server.get_feed = lambda cid: []
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.srv.server_port
        server.ALLOWED_HOSTS = {f"127.0.0.1:{self.port}"}
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.write_gate({"recordings": []})

    def write_gate(self, gate):
        with open(server.GATE_FILE, "w") as f:
            json.dump(gate, f)

    def call(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, None if body is None else json.dumps(body),
                  {"Content-Type": "application/json", **headers})
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw[:1] in b"{[" else raw

    def test_feed_opens_only_after_practice_and_both_recordings(self):
        feed = "/api/feed?id=UC" + "a" * 22
        on = {"enabled": True, "rounds": 2, "text": TEXT, "recordings": TWO_RECORDINGS}
        self.assertEqual(self.call("POST", "/api/practice/settings", on)[0], 200)
        self.assertEqual(self.call("GET", feed)[0], 423)
        for _ in range(2):
            self.assertEqual(self.call("POST", "/api/practice/start", {"mode": "voice"})[0], 200)
            self.now += 60
            self.assertTrue(self.call("POST", "/api/practice/round", {"transcript": SAID_ONE})[1]["passed"])
        self.assertEqual(self.call("GET", feed)[0], 423)
        self.assertEqual(self.call("POST", "/api/practice/recorded", {"title": "Medicare"})[0], 200)
        self.assertEqual(self.call("GET", feed)[0], 423)  # one recording isn't enough
        short = {"title": "Short", "code": "000000"}
        self.assertEqual(self.call("POST", "/api/practice/recorded", short)[0], 400)
        short["code"] = practice.day_code("https://example.com/a", server.local_today().isoformat())
        self.assertEqual(self.call("POST", "/api/practice/recorded", short)[0], 200)
        self.assertEqual(self.call("GET", feed), (200, []))
        self.assertEqual(self.call("GET", feed + "&all=1")[0], 200)

    def test_gate_switch_still_turns_everything_off(self):
        self.call("POST", "/api/practice/settings", {"enabled": True, "rounds": 2, "text": TEXT})
        gate = server.load_gate()
        self.write_gate({**gate, "enabled": False})
        self.assertTrue(self.call("GET", "/api/gate")[1]["unlocked"])

    def test_practice_is_not_in_the_gate_until_it_is_on(self):
        with open(os.path.join(self.tmp.name, "voice.mp3"), "wb") as f:
            f.write(b"x" * 2_000_000)
        self.write_gate({"recordings": [{"title": "Rec", "folder": self.tmp.name}]})
        self.addCleanup(server._rec_done.clear)
        status = self.call("GET", "/api/gate")[1]
        self.assertTrue(status["unlocked"])
        self.assertIsNone(status["practice"])
        self.assertEqual([c["kind"] for c in status["channels"]], ["recording"])

    def test_other_websites_and_private_files_are_refused(self):
        self.assertEqual(self.call("POST", "/api/practice/recorded", {}, Origin="https://evil.example")[0], 403)
        for name in ("practice.txt", "practice-log.json", "practice.py", "gate.json"):
            self.assertEqual(self.call("GET", "/" + name)[0], 404, name)
        self.assertEqual(self.call("POST", "/api/practice/nope", {})[0], 404)
        self.assertEqual(self.call("POST", "/api/practice/round", [])[0], 400)


if __name__ == "__main__":
    unittest.main()
