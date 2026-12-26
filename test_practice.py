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
        self.assertIsNone(self.p.shorts_row({}, DAY))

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
        self.on(shorts_enabled=True)
        easier = {"enabled": True, "rounds": 10, "text": TEXT, "shorts_enabled": True}
        for change in ({"enabled": False}, {"rounds": 2}, {"shorts_enabled": False}):
            with self.assertRaises(PracticeError):
                self.p.update(self.gate, DAY, {**easier, **change})
        self.p.update(self.gate, DAY, {**easier, "text": TEXT + "\nOne more paragraph to learn that is long enough here.\n"})
        self.say(SAID_ONE)
        with self.assertRaises(PracticeError):
            self.p.update(self.gate, DAY, {**easier, "text": "A b c d e f g h i j k."})

    def test_bad_settings_are_refused(self):
        for bad in ({"text": ""}, {"text": "Too short."}, {"rounds": 0}, {"rounds": "x"},
                    {"shorts_url": "javascript:alert(1)"}):
            with self.assertRaises(PracticeError, msg=bad):
                self.on(**bad)
        self.assertEqual(self.gate, {})

    def test_short_is_marked_for_one_day(self):
        self.on(shorts_enabled=True, shorts_url="https://example.com/recorder")
        self.p.mark_short(self.gate, DAY)
        self.assertTrue(self.p.shorts_row(self.gate, DAY)["done"])
        self.assertFalse(self.p.shorts_row(self.gate, DAY + timedelta(days=1))["done"])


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

    def test_feed_opens_only_after_practice_and_the_short(self):
        feed = "/api/feed?id=UC" + "a" * 22
        on = {"enabled": True, "rounds": 2, "text": TEXT, "shorts_enabled": True, "shorts_url": ""}
        self.assertEqual(self.call("POST", "/api/practice/settings", on)[0], 200)
        self.assertEqual(self.call("GET", feed)[0], 423)
        for _ in range(2):
            self.assertEqual(self.call("POST", "/api/practice/start", {"mode": "voice"})[0], 200)
            self.now += 60
            self.assertTrue(self.call("POST", "/api/practice/round", {"transcript": SAID_ONE})[1]["passed"])
        self.assertEqual(self.call("GET", feed)[0], 423)  # the Short is still missing
        self.assertEqual(self.call("POST", "/api/practice/short", {})[0], 200)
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
        self.assertEqual(self.call("POST", "/api/practice/short", {}, Origin="https://evil.example")[0], 403)
        for name in ("practice.txt", "practice-log.json", "practice.py", "gate.json"):
            self.assertEqual(self.call("GET", "/" + name)[0], 404, name)
        self.assertEqual(self.call("POST", "/api/practice/nope", {})[0], 404)
        self.assertEqual(self.call("POST", "/api/practice/round", [])[0], 400)


if __name__ == "__main__":
    unittest.main()
