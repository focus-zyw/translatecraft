import io
from http.client import IncompleteRead
import json
import os
import queue
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave
from xml.etree import ElementTree

from translatecraft import speech, speech_config
from translatecraft.desktop_speech import DesktopSpeech, chunks
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


class SpeechTests(unittest.TestCase):
    @patch("translatecraft.desktop_speech.subprocess.Popen")
    @patch("translatecraft.desktop_speech.synthesize")
    def test_desktop_practice_reverses_and_reuses_audio(self, synth, playback):
        synth.side_effect = lambda text, *a, **kw: ("audio/wav", text.encode())
        playback.return_value.returncode = 0
        events = queue.Queue()
        player = DesktopSpeech(events)
        player.practice("Hello", "你好", "en-US", "local", 1, "reverse", 2, 0)
        while True:
            _, (_, message) = events.get(timeout=2)
            if message.startswith("训练完成"):
                break
        self.assertEqual([call.args[1] for call in synth.call_args_list], ["zh-CN", "en-US"])
        self.assertEqual([call.args[0] for call in playback.return_value.communicate.call_args_list],
                         ["你好".encode(), b"Hello"] * 2)

    def test_desktop_stop_wakes_paused_gap(self):
        events = queue.Queue()
        player = DesktopSpeech(events)
        worker = threading.Thread(target=player._gap, args=(0, 6, "test"), daemon=True)
        worker.start()
        self.assertEqual(events.get(timeout=2)[0], "speech_gap")
        player.pause_gap()
        self.assertTrue(events.get(timeout=2)[1][-1])
        player.stop()
        worker.join(1)
        self.assertFalse(worker.is_alive())

    @patch("translatecraft.desktop_speech.subprocess.Popen")
    @patch("translatecraft.desktop_speech.synthesize")
    def test_cloud_failure_replays_only_interrupted_segment(self, synth, playback):
        def render(text, lang, provider, **kwargs):
            if text.startswith("b") and provider == "azure":
                raise speech.SpeechError("unavailable")
            return "audio/wav", text.encode()

        synth.side_effect = render
        proc = playback.return_value
        proc.returncode = 0
        player = DesktopSpeech(queue.Queue())
        player._read(0, "a" * 105 + "b" * 450 + "c" * 20, "en-US", "azure", 1)
        self.assertEqual([call.args[2] for call in synth.call_args_list], ["azure", "azure", "local", "local"])
        self.assertEqual([call.args[0] for call in proc.communicate.call_args_list],
                         [b"a" * 105, b"b" * 450, b"c" * 20])

    def test_cloud_congestion_does_not_block_local(self):
        with speech._slots["azure"], speech._slots["azure"], patch.object(speech, "_windows", return_value=b"ok"):
            self.assertEqual(speech.synthesize("Hello", "en-US", "local"), ("audio/wav", b"ok"))

    @patch("translatecraft.desktop_speech.synthesize", return_value=("audio/wav", b"data"))
    def test_desktop_prefetch_and_replay(self, synth):
        player = DesktopSpeech(queue.Queue())
        second = threading.Event()
        calls = []

        def render(text, *args, **kwargs):
            calls.append(text)
            if len(calls) == 2:
                second.set()
            return "audio/wav", text.encode()

        synth.side_effect = render
        with patch("translatecraft.desktop_speech.subprocess.Popen") as playback:
            proc = playback.return_value
            proc.returncode = 0
            proc.communicate.side_effect = lambda data: self.assertTrue(second.wait(2))
            for _ in range(2):
                player._read(0, "a" * 105 + "b" * 40, "en-US", "azure", 1)
            self.assertEqual(calls, ["a" * 105, "b" * 40])
            self.assertEqual(proc.communicate.call_count, 4)
            player._read(0, "a" * 105, "en-US", "local", 1)
            player._read(0, "a" * 105, "en-US", "azure", 1.25)
            self.assertEqual(len(calls), 4)

    def test_rate_preferences(self):
        with TemporaryDirectory() as tmp, patch.object(speech_config, "RATE_FILE", Path(tmp) / "rate"):
            self.assertIsNone(speech_config.load_rate())
            for rate in speech_config.RATES:
                speech_config.save_rate(rate)
                self.assertEqual(speech_config.load_rate(), rate)
            for rate in [True, None, {}, "azure", 9]:
                with self.assertRaises(ValueError):
                    speech_config.save_rate(rate)
            speech_config.RATE_FILE.write_text("invalid")
            self.assertIsNone(speech_config.load_rate())

    def test_desktop_chunks_skip_fenced_code(self):
        parts = list(chunks("Hello ```code``` " + "好" * 1000))
        self.assertTrue(all(0 < len(p) <= 450 for p in parts))
        self.assertEqual("".join(parts), "Hello" + "好" * 1000)

    @patch("translatecraft.desktop_speech.subprocess.Popen")
    def test_stop_discards_late_synthesis(self, playback):
        player = DesktopSpeech(queue.Queue())
        ready, resume = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            ready.set()
            resume.wait(2)
            return "audio/wav", b"RIFF"

        with patch("translatecraft.desktop_speech.synthesize", side_effect=delayed):
            thread = threading.Thread(target=player._read, args=(0, "Hello", "en-US", "local", 1))
            thread.start()
            self.assertTrue(ready.wait(2))
            player.stop()
            resume.set()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            playback.assert_not_called()

    @unittest.skipUnless(os.getenv("TC_AZURE_SPEECH_TEST") == "1", "Requires Azure Speech")
    def test_online_neural_audio(self):
        for lang, text in [("zh-CN", "编辑器会保存文档。"), ("en-US", "The editor saves the document.")]:
            mime, data = speech.synthesize(text, lang, "azure", wav=True, rate=1.25)
            self.assertEqual(mime, "audio/wav")
            with wave.open(io.BytesIO(data)) as audio:
                self.assertEqual(audio.getframerate(), 24000)
                self.assertGreater(audio.getnframes(), 12000)
                self.assertGreater(len(set(audio.readframes(audio.getnframes()))), 20)

    def test_rejects_invalid_requests_before_launch(self):
        for args in [("", "en-US", "local"), ("x" * 601, "en-US", "local"),
                     ("x", "en-US", "other"), ("x", "fr-FR", "azure"), ("\x00", "zh-CN", "local")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                speech.synthesize(*args)

    @patch("translatecraft.speech.HTTPSConnection")
    def test_azure_opt_in_and_safe_ssml(self, connection):
        with patch("translatecraft.speech.credentials", return_value=("", "")):
            with self.assertRaises(speech.SpeechError):
                speech.synthesize("hello", "en-US", "azure")
        connection.assert_not_called()
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"mp3"
        with patch("translatecraft.speech.credentials", return_value=("demo-key", "eastasia")):
            for lang, voice in speech.AZURE_VOICES.items():
                text = 'A & B <break time="10s"/>'
                self.assertEqual(speech.synthesize(text, lang, "azure"), ("audio/mpeg", b"mp3"))
                connection.assert_called_with("eastasia.tts.speech.microsoft.com", timeout=20)
                args = connection.return_value.request.call_args.kwargs
                self.assertEqual(args["headers"]["Ocp-Apim-Subscription-Key"], "demo-key")
                root = ElementTree.fromstring(args["body"])
                self.assertEqual(root[0].get("name"), voice)
                self.assertEqual(root[0].text, text)
                self.assertEqual(len(root[0]), 0)
            for code in (302, 401, 403, 429, 500):
                response.status = code
                with self.assertRaises(speech.SpeechError) as error:
                    speech.synthesize("hello", "en-US", "azure")
                self.assertNotIn("demo-key", str(error.exception))

    def test_region_cannot_override_azure_host(self):
        with patch.dict(os.environ, {"SPEECH_KEY": "example", "SPEECH_REGION": "unsafe.example/"}, clear=True):
            self.assertFalse(speech.azure_available())

    @patch("translatecraft.web_server.synthesize", return_value=("audio/wav", b"RIFF"))
    @patch("translatecraft.speech.credentials", return_value=("only-on-server", "eastasia"))
    def test_workbench_audio_and_origin_boundary(self, _, synth):
        with TemporaryDirectory() as tmp:
            cfg = AppConfig(glossary_path=Path(tmp) / "terms.json")
            engine = TranslationEngine(cfg)
            server = WorkbenchServer(cfg, engine, port=0, icon_path=Path(tmp) / "test.ico")
            origin = server.start()
            url = origin + "/api/speech"
            try:
                with urlopen(url, timeout=3) as resp:
                    self.assertEqual(json.load(resp), {"azure": True})
                for source in (None, "https://example.com", "chrome-extension://" + "a"*32, origin):
                    headers = {"Content-Type": "application/json"}
                    if source:
                        headers["Origin"] = source
                    req = Request(url, data=b'{"text":"hello","lang":"en-US"}', headers=headers)
                    if source != origin:
                        with self.assertRaises(HTTPError) as error:
                            urlopen(req, timeout=3)
                        self.assertEqual(error.exception.code, 403)
                        synth.assert_not_called()
                    else:
                        with urlopen(req, timeout=3) as resp:
                            self.assertEqual(resp.read(), b"RIFF")
                            self.assertEqual(resp.headers["Cache-Control"], "no-store")
                            self.assertEqual(resp.headers["Content-Type"], "audio/wav")
                        synth.assert_called_once_with("hello", "en-US", "local")
                headers = {"Origin": origin, "Content-Type": "application/json"}
                req = Request(url, data=b'{"provider":"azure","stream":true,"lang":"en-US","text":"Hello"}',
                              headers=headers)

                def stream(*args, on_audio):
                    on_audio(b"abc")
                    on_audio(b"def")

                synth.side_effect = stream
                with urlopen(req, timeout=3) as resp:
                    self.assertEqual(resp.headers["Transfer-Encoding"], "chunked")
                    self.assertEqual(resp.read(), b"abcdef")

                def interrupted(*args, on_audio):
                    on_audio(b"abc")
                    raise speech.SpeechError("interrupted")

                synth.side_effect = interrupted
                with urlopen(req, timeout=3) as resp, self.assertRaises(IncompleteRead):
                    resp.read()
                with patch.object(speech_config, "RATE_FILE", Path(tmp) / "rate"):
                    headers["Origin"] = "chrome-extension://" + "a" * 32
                    with urlopen(Request(url + "/rate", data=b'{"rate":0.9}', headers=headers), timeout=3) as resp:
                        self.assertEqual(json.load(resp), {"rate": 0.9})
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(Request(url + "/warm", data=b'{}', headers=headers), timeout=3)
                    self.assertEqual(denied.exception.code, 403)
            finally:
                server.stop()
                engine.close()

    @unittest.skipUnless(os.getenv("TC_WINDOWS_SPEECH_TEST") == "1", "Requires Windows user session")
    def test_windows_audio_and_encrypted_configuration(self):
        with TemporaryDirectory() as tmp, patch.object(speech_config, "SETTINGS", Path(tmp) / "demo.bin"):
            speech_config.save_credentials("test-only-secret", "EastAsia")
            self.assertNotIn(b"test-only-secret", speech_config.SETTINGS.read_bytes())
            with patch.dict(os.environ, {"SPEECH_KEY": "", "SPEECH_REGION": "",
                                         "AZURE_SPEECH_KEY": "", "AZURE_SPEECH_REGION": ""}):
                self.assertEqual(speech_config.credentials(), ("test-only-secret", "eastasia"))
        for lang, text in [("zh-CN", "编辑器会保存文档。"), ("en-US", "The editor saves the document.")]:
            mime, data = speech.synthesize(text, lang, "local")
            self.assertEqual(mime, "audio/wav")
            with wave.open(io.BytesIO(data)) as audio:
                self.assertGreater(audio.getnframes(), audio.getframerate() // 2)
                self.assertGreater(len(set(audio.readframes(audio.getnframes()))), 20)
