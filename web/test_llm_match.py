import sys
import tempfile
import unittest
from pathlib import Path

import llm_match
import matcher

# Fake model: answers alarm 2 for lines mentioning a gate, E for smoke, 0 otherwise, plus a stray line
FAKE = """import sys
lines = sys.stdin.read().split("Lines:\\n")[1].splitlines()
for line in lines:
    n, _, text = line.partition(": ")
    print(f"{n}: {'2' if 'gate' in text else 'E' if 'smoke' in text else '0'}")
print("99: 3")
"""


class LlmMatch(unittest.TestCase):
    def test_fake_model_answers_return_in_phrase_order(self):
        texts = [f"box {i}" for i in range(45)]
        texts[3], texts[30] = "gate open", "smoke"
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "fake.py"
            fake.write_text(FAKE, encoding="utf-8")
            answers, replies = llm_match.ask([sys.executable, str(fake)], matcher.load_alarms(), texts)
        self.assertEqual(len(replies), 3)
        self.assertEqual((answers[3], answers[30], answers[0]), ("2", "E", "0"))
        self.assertEqual(answers.count("0"), 43)

    def test_prompt_has_names_but_no_steps(self):
        text = llm_match.prompt(matcher.load_alarms(), ["x"])
        self.assertIn("14. Servo drive not responding", text)
        self.assertNotIn("HMI_CLEAR", text)

    def test_score(self):
        cases = [("2", "gate is open"), ("3", "zzz"), ("0", "zzz"), ("E", "zzz")]
        result = llm_match.score(cases, ["2", "3", "5", "E"])
        self.assertEqual((result["model"]["correct"], result["matcher"]["correct"]), (2, 1))
        self.assertEqual(len(result["model"]["wrong"]), 1)
        self.assertTrue(result["pass"])
        self.assertFalse(llm_match.score(cases, ["2", "3", "0", None])["pass"])


if __name__ == "__main__":
    unittest.main()
