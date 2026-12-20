"""CMUdict transcription, normalization and local API behavior."""

import json
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft.pronunciation import lookup
from translatecraft import phonetics
from translatecraft.web_server import WorkbenchServer
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine


class PronunciationTests(unittest.TestCase):
    def test_identifier_boundaries(self):
        for text, parts in [
            ("getHTTPResponse", ["get", "HTTP", "Response"]),
            ("XMLParser", ["XML", "Parser"]),
            ("ChatGPT", ["Chat", "GPT"]),
            ("OpenAI", ["Open", "AI"]),
            ("Vector3D", ["Vector", "3", "D"]),
            ("Read", []), ("HTTP", []), ("don't", []),
        ]:
            self.assertEqual(phonetics._split_identifier(text), parts)
        self.assertEqual(lookup("Vector3D")["word"], "Vector3D")

    def test_only_fill_missing_dialects(self):
        with patch.object(phonetics, "_predict", return_value="wɔːtə") as predict:
            self.assertEqual(phonetics._complete("water", "uk", "known"), ("known", "Misaki"))
            self.assertEqual(phonetics._complete("water", "us", None)[1], "CMUdict")
            predict.assert_not_called()
            self.assertEqual(phonetics._complete("water", "uk", None), ("wɔːtə", "eSpeak NG"))
            predict.assert_called_once_with("water", "uk")
        with patch.object(phonetics, "_predict", return_value=None):
            self.assertEqual(phonetics._complete("zzzyyxx", "us", None), (None, None))

    @unittest.skipUnless(find_spec("misaki") and find_spec("en_core_web_sm") and
                         find_spec("espeakng_loader"), "optional eSpeak NG")
    def test_real_inference_and_camel_case(self):
        text = "Use getHTTPResponse with Quorblax and ScriptableObject."
        tokens = phonetics.transcribe(text)
        self.assertEqual("".join(t["text"] + t["space"] for t in tokens), text)
        tech = tokens[1]
        self.assertEqual([p["text"] for p in tech["parts"]], ["get", "HTTP", "Response"])
        for dialect in ("us", "uk"):
            self.assertTrue(tech[dialect])
            self.assertEqual(tokens[3]["sources"][dialect], "eSpeak NG")
            self.assertTrue(tokens[3][dialect])
            self.assertNotIn("❓", tokens[3][dialect])
            self.assertIn("eSpeak NG", tokens[5]["sources"][dialect])
        self.assertNotEqual(tokens[3]["us"], tokens[3]["uk"])

    def test_phonetics_validation_and_symbols(self):
        for text in ("", "你好", "a" * 6001):
            with self.assertRaises(ValueError):
                phonetics.transcribe(text)
        self.assertEqual(phonetics._ipa("klˈQz"), "kləʊz")
        self.assertEqual(phonetics._ipa("wˈɔːtə"), "ˈwɔːtə")
        self.assertEqual(phonetics._ipa("ʤˈY"), "dʒɔɪ")
        self.assertIsNone(phonetics._ipa("❓"))

    @unittest.skipUnless(find_spec("misaki") and find_spec("en_core_web_sm"), "optional Misaki")
    def test_dialects_and_context(self):
        text = ("I read books every day. I read a book yesterday. I have read it. "
                "I did not read it yesterday. I didn't read it yesterday. "
                "I read it last year, but now I read every day. "
                "I will record a record. Please close the door. We are close friends. Water.")
        tokens = phonetics.transcribe(text)
        self.assertEqual("".join(t["text"] + t["space"] for t in tokens), text)
        self.assertEqual([t["us"] for t in tokens if t["text"] == "read"],
                         ["ɹid", "ɹɛd", "ɹɛd", "ɹid", "ɹid", "ɹɛd", "ɹid"])
        self.assertEqual([t["uk"] for t in tokens if t["text"] == "close"], ["kləʊz", "kləʊs"])
        verb, noun = [t for t in tokens if t["text"] == "record"]
        for key in ("us", "uk"):
            self.assertFalse(verb[key].startswith("ˈ"))
            self.assertTrue(noun[key].startswith("ˈ"))
        water = next(t for t in tokens if t["text"] == "Water")
        self.assertNotEqual(water["us"], water["uk"])

    def test_multiple_readings_and_stress(self):
        self.assertEqual({r["ipa"] for r in lookup(" READ ")["readings"]}, {"ɹid", "ɹɛd"})
        self.assertIn({"ipa": "ˌɪnfɚˈmeɪʃən", "stress": [2, 0, 1, 0]},
                      lookup("information")["readings"])
        self.assertEqual({tuple(r["stress"]) for r in lookup("record")["readings"]},
                         {(0, 1), (1, 0)})
        self.assertTrue(lookup("can't")["readings"])
        self.assertEqual(lookup("can’t"), lookup("can't"))

    def test_unknown_and_invalid(self):
        self.assertEqual(lookup("zzzyyxx")["readings"], [])
        for word in ("", "two words", "<script>", "a" * 101, "中文"):
            with self.assertRaises(ValueError):
                lookup(word)

    def test_local_endpoint(self):
        with TemporaryDirectory() as tmp:
            engine = TranslationEngine(AppConfig(glossary_path=Path(tmp) / "glossary.json"))
            server = WorkbenchServer(engine.config, engine, port=0, icon_path=Path(tmp) / "tc.ico")
            url = server.start() + "/api/pronunciation"

            def query(word):
                req = Request(url, data=json.dumps({"word": word}).encode(),
                              headers={"Content-Type": "application/json"})
                with urlopen(req, timeout=5) as response:
                    return json.load(response)

            try:
                self.assertEqual(query("water")["readings"][0]["ipa"], "ˈwɔtɚ")
                self.assertEqual(query("zzzyyxx")["readings"], [])
                with self.assertRaises(HTTPError) as error:
                    query(["word"])
                self.assertEqual(error.exception.code, 400)
            finally:
                server.stop()
                engine.close()
