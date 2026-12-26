import base64
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

from translatecraft.assessment import assess
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.speech import SpeechError
from translatecraft.web_server import WorkbenchServer


def request_body():
    return dict(text="Ship", lang="en-US", consent=True,
                pcm=base64.b64encode(b"\xff\x01" * 3200).decode())


class AssessmentTests(unittest.TestCase):
    @patch("translatecraft.assessment.credentials")
    def test_reject_invalid_before_auth(self, auth):
        for update in (dict(consent=False), dict(consent=1), dict(text=" "),
                       dict(lang="xx"), dict(pcm="bad!"), dict(pcm="AAAA"),
                       dict(pcm="A" * 12800), dict(pcm="A" * 860000)):
            with self.assertRaises(SpeechError):
                assess(request_body() | update)
        auth.assert_not_called()

    @patch("translatecraft.assessment.credentials", return_value=("test", "eastasia"))
    @patch("translatecraft.assessment.http.client.HTTPSConnection")
    def test_request_and_score(self, connect, auth):
        conn = connect.return_value
        resp = conn.getresponse.return_value
        resp.status = 200
        best = dict(AccuracyScore=77, Words=[dict(Word="ship", Phonemes=[
            dict(Phoneme="ɪ", AccuracyScore=62, Offset=350000)])])
        resp.read.return_value = json.dumps(dict(RecognitionStatus="Success", NBest=[best])).encode()
        self.assertEqual(assess(request_body()), best)
        args = conn.request.call_args.kwargs
        options = json.loads(base64.b64decode(args["headers"]["Pronunciation-Assessment"]))
        self.assertEqual(options["ReferenceText"], "Ship")
        self.assertEqual(options["Granularity"], "Phoneme")
        with wave.open(io.BytesIO(args["body"])) as wav:
            self.assertEqual(wav.getparams()[:4], (1, 2, 16000, 3200))
        resp.read.return_value = b'{"RecognitionStatus":"NoMatch"}'
        with self.assertRaises(SpeechError):
            assess(request_body())
        resp.status = 429
        with self.assertRaises(SpeechError):
            assess(request_body())

    @patch("translatecraft.assessment._request", return_value={"AccuracyScore": 88})
    @patch("translatecraft.assessment.credentials", return_value=("test", "eastasia"))
    def test_full_length_same_origin_only(self, auth, send):
        with TemporaryDirectory() as tmp:
            cfg = AppConfig.load(Path(tmp)/"config.json", db_path=Path(tmp)/"test.db")
            engine = TranslationEngine(cfg)
            server = WorkbenchServer(cfg, engine, port=0, icon_path=Path(tmp)/"test.ico")
            origin = server.start()
            try:
                url = origin + "/api/speech/assess"
                headers = {"Content-Type": "application/json"}
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(url, json.dumps(request_body()).encode(), headers), timeout=5)
                self.assertEqual(err.exception.code, 403)
                send.assert_not_called()
                headers["Origin"] = origin
                data = request_body()
                data["pcm"] = base64.b64encode(b"\xff\x01" * 320000).decode()
                with urlopen(Request(url, json.dumps(data).encode(), headers), timeout=5) as resp:
                    self.assertEqual(json.load(resp)["AccuracyScore"], 88)
                self.assertEqual(len(send.call_args.args[2]), 640000)
            finally:
                server.stop()
                engine.close()
