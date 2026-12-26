import unittest
from types import SimpleNamespace
from unittest.mock import patch

from translatecraft import flow, speech


class FlowTests(unittest.TestCase):
    def test_connected_speech_drills(self):
        for sentence, kind, phrase in [
            ("Black coffee tastes good.", "失爆", "Black coffee"),
            ("Did you see the moon?", "同化", "Did you"),
            ("Ten bikes.", "同化", "Ten bikes"),
            ("We left last night.", "省音", "last night"),
            ("The water tastes better.", "美式闪音", "water"),
        ]:
            with self.subTest(sentence=sentence):
                cues = flow.analyze(sentence)["cues"]
                self.assertIn((kind, phrase), [(c["kind"], c["phrase"]) for c in cues])

    def test_no_rules_across_pauses_or_before_stress(self):
        cues = flow.analyze("Black, coffee. Did, you? Last, night. Attack.").get("cues")
        self.assertFalse(any(c["kind"] in ("失爆", "同化", "省音", "美式闪音") for c in cues))

    def test_examples(self):
        data = flow.analyze("I can meet you at the station.")
        self.assertEqual(data["words"][1]["ipa"], "kən")
        self.assertEqual([x["phrase"] for x in data["cues"][:3]], ["can", "you at", "station"])
        self.assertEqual(data["cues"][1]["count"], 2)
        self.assertEqual(data["words"][6]["offset"], 22)
        self.assertEqual([w["beat"] for w in data["words"]],
                         ["light", "weak", "strong", "light", "weak", "weak", "focus"])

    def test_no_cross_pause_or_final_reduction(self):
        data = flow.analyze("Yes, I can.")
        self.assertFalse(any(c["kind"] == "弱读" for c in data["cues"]))
        self.assertFalse(any(c["phrase"] == "Yes, I" for c in data["cues"]))
        self.assertEqual(data["words"][-1]["ipa"], "kæn")

    def test_unknown_and_utf16(self):
        data = flow.analyze("🌲 Qzxvb won't go.")
        self.assertEqual(data["words"][0]["offset"], 3)
        self.assertEqual(data["words"][0]["ipa"], "")
        self.assertEqual(data["words"][1]["text"], "won't")

    def test_limits(self):
        for text in [" ", "中文", "a " * 46, 4, None, "X" * 601]:
            with self.assertRaises(ValueError):
                flow.analyze(text)

    @patch("translatecraft.speech.subprocess.run")
    def test_word_times_order(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout=b"RIFF"+bytes(64),
                                           stderr=b"4:380\r\n0:90\r\ninvalid\r\n")
        marks = []
        speech.synthesize("The cat", "en-US", "local", wav=True, marks=marks)
        self.assertEqual(marks, [(0, 90), (4, 380)])
