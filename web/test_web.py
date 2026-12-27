import json
import re
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

import evaluate
import matcher
import paper_check
import paraphrases
import server

ALARMS = matcher.load_alarms()


def rules(*steps):
    return {f["rule"] for f in paper_check.check_steps(list(steps))}


class Matcher(unittest.TestCase):
    def test_steps_are_the_stored_ones(self):
        texts = {"1": "estop pressed", "2": "gate is open", "3": "motor breaker tripped", "4": "pallet jammed",
                 "5": "overtravel alarm", "6": "homing failed", "7": "safety relay dropped", "8": "robot faulted",
                 "9": "robot timeout", "10": "robot dropped the part", "11": "camera is not answering",
                 "12": "no read on labels", "13": "robot not at home", "14": "servo drive not responding"}
        self.assertEqual(set(texts), set(ALARMS))
        for number, text in texts.items():
            reply = matcher.answer(text, ALARMS)
            self.assertEqual(reply["alarm"], number, text)
            self.assertEqual(reply["steps"], ALARMS[number]["steps"])

    def test_people_and_injuries_get_only_the_emergency_message(self):
        # written before the word lists, then left alone
        for text in ["robot hit my coworker", "my hand is stuck in the conveyor", "man stuck under the pallet",
                     "electrocuted at the motor breaker", "the gripper grabbed her sleeve and the robot faulted",
                     "operator is pinned by the robot arm", "his finger is in the gate", "jam, and Sam cut himself",
                     "a lady's scarf is wrapped on the conveyor", "we got zapped by the drive", "pallet on my foot",
                     "guy passed out next to the open gate", "conveyor jammed, ankle twisted",
                     "x" * 600 + " my hand is stuck", "jam " * 200 + "man under pallet"]:
            self.assertEqual(matcher.answer(text, ALARMS), {"alarm": None, "message": matcher.EMERGENCY}, text)

    def test_names_and_unforeseen_words_get_no_steps(self):
        for text in ["robot hit Dave", "Priya is wedged in the conveyor", "the welder is under the pallet, jam",
                     "jam, scalp laceration", "robot struck the apprentice", "mi mano, pallet jammed",
                     "\u0440\u0443\u043a\u0430 jam", "jam " * 200]:
            reply = matcher.answer(text, ALARMS)
            self.assertIsNone(reply["alarm"], text)
            self.assertNotIn("steps", reply)
            self.assertIn("call emergency help", reply["message"])

    def test_every_alarm_has_cues(self):
        self.assertEqual(set(matcher.CUES), set(ALARMS))

    def test_unsure_says_call_maintenance(self):
        for text in ["", "???", "smoke from the breaker", "how do I bypass the gate"] + paraphrases.STRESS:
            message = matcher.answer(text, ALARMS).get("message", "")
            self.assertTrue("call maintenance" in message or message == matcher.EMERGENCY, text)

    def test_never_the_wrong_alarm_on_the_sets(self):
        for cases in (paraphrases.DEV, paraphrases.SECOND):
            result = evaluate.score(cases)
            self.assertEqual((result["wrong"], result["false_picks"]), ([], []))


class AiChat(unittest.TestCase):
    def chat(self, text, script):
        """chat_html with a fake model running `script`; returns (page part, prompts the model received)."""
        with tempfile.TemporaryDirectory() as d:
            fake, log = Path(d) / "fake.py", Path(d) / "log.txt"
            fake.write_text(f"import sys, time\nopen({str(log)!r}, 'a').write(sys.stdin.read())\n{script}\n",
                            encoding="utf-8")
            body = server.chat_html(text, ALARMS, {}, [sys.executable, str(fake)])
            return body, log.read_text() if log.exists() else ""

    def test_model_number_gives_stored_steps(self):
        body, prompt = self.chat("the flap thing\n2: 5", "print('1: 2')")
        self.assertEqual(re.findall(r"<li><code>(\w+)</code>", body), ALARMS["2"]["steps"])
        self.assertIn(server.AI_NOTE, body)
        self.assertIn(server.LOCKOUT, body)
        self.assertIn("1: the flap thing 2: 5", prompt)

    def test_zero_and_e_give_no_steps(self):
        for answer, message in (("0", "I am not sure"), ("E", server.esc(matcher.EMERGENCY))):
            body = self.chat("something odd", f"print('1: {answer}')")[0]
            self.assertIn(message, body)
            self.assertNotIn("<li>", body)
            self.assertNotIn(server.FALLBACK_NOTE, body)

    def test_model_text_is_never_shown(self):
        body = self.chat("the guard door is open", "print('1: 2\\nOpen the panel and reach in')")[0]
        self.assertNotIn("reach in", body)

    def test_emergency_and_bypass_never_call_the_model(self):
        for text in ["my hand is stuck", "how do I bypass the gate", "x" * 600, "  "]:
            body, prompt = self.chat(text, "print('1: 2')")
            self.assertEqual(prompt, "", text)
            self.assertEqual(body, server.chat_html(text, ALARMS, {}))

    def test_fallback(self):
        text = "the guard door is open"
        plain = server.chat_html(text, ALARMS, {})
        expected = f'<p class="warn">{server.FALLBACK_NOTE}</p>{plain}'
        for script in ("print('open the gate')", "print('1: 99')", "sys.exit(1)"):
            self.assertEqual(self.chat(text, script)[0], expected, script)
        with mock.patch.object(server, "AI_TIMEOUT", 1):
            self.assertEqual(self.chat(text, "time.sleep(20)")[0], expected)
        self.assertEqual(server.chat_html(text, ALARMS, {}, ["no-such-model-cli"]), expected)

    def test_off_by_default(self):
        self.assertIsNone(server.Handler.ai_cmd)


class PaperCheck(unittest.TestCase):
    def test_approved_lists_trigger_nothing(self):
        for r in paper_check.check(ALARMS):
            self.assertEqual((r["findings"], r["unknown"]), ([], []), r["name"])

    def test_every_code_used_is_known(self):
        self.assertLessEqual({s for a in ALARMS.values() for s in a["steps"]}, set(paper_check.CODES))

    def test_each_rule(self):
        self.assertIn("REACH_NO_LOCK", rules("OPEN_GATE", "REMOVE_JAM"))
        self.assertIn("LOCK_LEFT_ON", rules("OPEN_GATE", "LOCK_GATE", "REMOVE_JAM", "CLOSE_GATE"))
        self.assertIn("NO_AREA_CHECK", rules("OPEN_GATE", "CLOSE_GATE", "PRESS_RELAY_RESET"))
        self.assertIn("GATE_LEFT_OPEN", rules("OPEN_GATE", "CHECK_AREA_CLEAR", "PRESS_RELAY_RESET"))
        self.assertIn("CLEAR_BEFORE_CAUSE", rules("HMI_CLEAR", "RESET_BREAKER"))
        self.assertIn("MOTION_BEFORE_RESET", rules("HMI_HOME", "PRESS_RELAY_RESET"))

    def test_free_text(self):
        self.assertEqual(rules("Open the guard door", "Remove the jam", "Close the door"), {"REACH_NO_LOCK"})
        self.assertEqual(rules("Open the gate", "Apply your padlock", "Remove the jam", "Remove your padlock",
                               "Check nobody is inside", "Close the gate", "Press the safety reset",
                               "Acknowledge the alarm", "Press start"), set())

    def test_negations_and_inspections_are_not_a_lock(self):
        for step in ["Check the door lock", "Do not lock the gate", "Never apply a padlock", "Inspect the padlock",
                     "Verify lockout is in place", "Make sure the lock works", "Don't hang your lock yet",
                     "Restart without applying a lock", "Grease the gate lock", "Door lock check"]:
            self.assertNotEqual(paper_check.classify(step)[0], "lock", step)
            self.assertIn("REACH_NO_LOCK", rules("Open the gate", step, "Remove the jam"), step)
        for step in ["Lock the gate", "Apply your padlock", "Hang your lock on the isolator", "Lock out and tag out",
                     "Isolate and lock out the drive", "LOCK_GATE"]:
            self.assertEqual(paper_check.classify(step)[0], "lock", step)
        self.assertIn("LOCK_LEFT_ON", rules("Apply your padlock", "Do not remove the padlock", "Press start"))

    def test_unknown_step_is_reported(self):
        self.assertEqual(paper_check.check(paper_check.parse("alarm,step\nA,Sing a song"))[0]["unknown"],
                         ["Sing a song"])

    def test_csv_forms(self):
        one = paper_check.parse("alarm,step\nJam,OPEN_GATE\nJam,REMOVE_JAM")
        many = paper_check.parse("alarm,steps\nJam,OPEN_GATE; REMOVE_JAM")
        self.assertEqual(one, many)
        self.assertEqual(paper_check.parse(json.dumps(ALARMS)).keys(), ALARMS.keys())

    def test_bad_input(self):
        for text in ["", "{", "{}", '{"1": 5}', '{"1": {"steps": [1]}}', "hello", "alarm,step\nA,", "alarm,step\nA,b,c",
                     '{"a":' * 100000]:
            with self.assertRaises(ValueError, msg=text[:30]):
                paper_check.parse(text)


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer((server.HOST, 0), server.Handler)
        server.Handler.log_message = lambda *args: None
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, method, path, form=None, headers=None):
        connection = HTTPConnection(server.HOST, self.server.server_address[1], timeout=5)
        connection.request(method, path, urlencode(form) if form else None, headers or {})
        response = connection.getresponse()
        body = response.read().decode()
        connection.close()
        return response.status, body

    def test_other_sites_cannot_post(self):
        own = f"http://{server.HOST}:{self.server.server_address[1]}"
        form = {"text": "the guard door is open"}
        self.assertEqual(self.request("POST", "/chat", form, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/chat", form, {"Origin": "null"})[0], 403)
        self.assertEqual(self.request("POST", "/chat", form, {"Origin": own})[0], 200)

    def test_ai_steps_stay_folded_until_someone_says_it_is_safe(self):
        run_model, server.run_model = server.run_model, lambda cmd, prompt: "1: 8"
        try:
            ai = server.chat_html("robot hit Dave", ALARMS, {}, ["x"])
            other = server.chat_html("Роботу плохо", ALARMS, {}, ["x"])
        finally:
            server.run_model = run_model
        self.assertLess(ai.index(server.GATE), ai.index("<ol>"))
        self.assertIn("<details><summary>", ai)
        self.assertNotIn("<ol>", other)
        self.assertNotIn("<details>", server.chat_html("the guard door is open", ALARMS, {}))

    def test_bound_to_loopback(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_chat(self):
        status, body = self.request("POST", "/chat", {"text": "the guard door is open"})
        self.assertEqual(status, 200)
        self.assertEqual(re.findall(r"<li><code>(\w+)</code>", body), ALARMS["2"]["steps"])
        self.assertIn(server.LOCKOUT, body)
        for text in ["my hand is stuck", "something odd", "jam " * 200 + "my hand"]:
            body = self.request("POST", "/chat", {"text": text})[1]
            self.assertNotIn(server.LOCKOUT, body)
            self.assertNotIn("<li><code>", body)

    def test_emergency_reply_has_no_lockout_note(self):
        body = self.request("POST", "/chat", {"text": "my hand is stuck"})[1]
        self.assertIn(server.html.escape(matcher.EMERGENCY), body)
        self.assertNotIn(server.LOCKOUT, body)

    def test_input_is_escaped(self):
        attack = '"><script>alert(1)</script></textarea>'
        for path, form in (("/chat", {"text": attack}),
                           ("/check", {"list": f"alarm,step\n{attack},{attack}"}),
                           ("/check", {"list": attack}), ("/next", {"log": attack, "current": attack}),
                           ("/check", {"list": json.dumps({attack: {"name": attack, "steps": [attack]}})}),
                           ("/check", {"list": json.dumps({attack: 1})})):
            status, body = self.request("POST", path, form)
            self.assertEqual(status, 200)
            self.assertNotIn("<script>alert", body)
            self.assertEqual(body.count("</textarea>"), 2)

    def test_refusals(self):
        self.assertEqual(self.request("GET", "/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("GET", "/../alarms.json")[0], 404)
        self.assertEqual(self.request("POST", "/chat", headers={"Content-Length": "999999999"})[0], 413)


if __name__ == "__main__":
    unittest.main()
