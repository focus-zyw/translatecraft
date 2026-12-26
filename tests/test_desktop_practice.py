"""Exercise both Python desktop practice entry points without a window or audio."""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import Mock, patch

from translatecraft import learning, practice, speech_config
from translatecraft.desktop_speech import DesktopSpeech
with patch.dict(sys.modules, {"translatecraft.win32_integration": Mock()}):
    from translatecraft import wpf_host
    from translatecraft.hud_ui import GhostHudApp


class DesktopPracticeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rate = patch.object(speech_config, "RATE_FILE", Path(tmp.name) / "rate")
        rate.start()
        self.addCleanup(rate.stop)
        self.options = dict(order="both", rounds=2, gap=0)
        self.key = practice.material_id("en-US", "Hello", "你好")
        self.emit = Mock()
        self.speech = Mock()
        self.hud = object.__new__(GhostHudApp)
        self.hud._practice_material = lambda: ("Hello", "你好", "en-US", self.key)
        self.hud._refresh_rate = Mock()
        self.hud._speech = self.speech
        self.hud._training = False
        self.hud._resume_offer = None
        self.hud._speech_provider = "local"
        self.hud._speech_rate = 1
        self.hud.practice_options = self.options.copy()
        self.hud._ui_queue = Queue()
        for name in ("practice_bar", "speech_label", "gap_controls", "resume_btn"):
            setattr(self.hud, name, Mock())

    def start(self, client, resume=False):
        if client == "host":
            command = dict(source="Hello", target="你好", lang="en-US", options=self.options,
                           provider="local", resume=resume)
            wpf_host.start_practice(self.speech, command, self.emit)
        else:
            self.hud._start_practice(resume)
        return self.speech.practice.call_args.kwargs["checkpoint"]

    def read(self):
        return practice.exchange({"key": self.key})

    def test_superseded_host(self):
        self.check_restart("host", "hud")

    def test_superseded_hud(self):
        self.check_restart("hud", "host")

    def check_restart(self, first, second):
        self.start(first)(1)
        original = self.read()["session"]
        if first == "hud":
            self.hud._stop_speech()
        late = self.start(first, resume=True)
        self.assertEqual(self.speech.practice.call_args.kwargs["offset"], 1)
        self.assertEqual(self.read()["session"], original)
        active = self.start(second)
        self.assertNotEqual(self.read()["session"], original)
        late(2)
        late(3)
        # Keep the last completed side until the replacement completes one.
        self.assertEqual(self.read()["progress"]["done"], 1)
        if first == "host":
            self.emit.assert_called_once()
        else:
            self.assertEqual(self.hud._ui_queue.qsize(), 1)
        for done in (1, 2, 3, 4, 4):
            active(done)
        self.assertEqual(learning.summary(None)["lifetime"], 5)

    @patch("translatecraft.desktop_speech.subprocess.Popen")
    @patch("translatecraft.desktop_speech.synthesize", return_value=("audio/wav", b"mock"))
    def test_stop_during_playback_does_not_checkpoint(self, synth, popen):
        callback = self.start("host")
        player = DesktopSpeech(Queue())
        popen.return_value.returncode = 0
        popen.return_value.communicate.side_effect = lambda _: player.stop()
        player._run(player.generation, [(("Hello",), "en-US", "原文")],
                    "local", 1, 1, 0, checkpoint=callback)
        popen.return_value.communicate.assert_called_once()
        self.assertEqual(self.read()["progress"]["done"], 0)
        self.assertEqual(learning.summary(None)["lifetime"], 0)

    def test_failed_start_cannot_advance_previous_run(self):
        self.start("host")(1)
        before = self.read()
        exchange = practice.exchange

        def fail_start(body, **kwargs):
            if "progress" in body:
                raise OSError("simulated write failure")
            return exchange(body, **kwargs)

        with patch.object(practice, "exchange", side_effect=fail_start):
            late = self.start("host")
        late(2)
        self.assertEqual(self.read(), before)
        self.emit.assert_called_once()

    def test_rejected_host_resume_keeps_shared_preferences(self):
        checkpoint = self.start("host")
        checkpoint(1)
        before = self.read()
        self.speech.reset_mock()
        self.options = dict(order="source", rounds=3, gap=6)
        with self.assertRaisesRegex(ValueError, "未完成训练"):
            self.start("host", resume=True)
        self.assertEqual(self.read(), before)
        self.speech.stop.assert_not_called()
        self.speech.practice.assert_not_called()
        self.options = dict(order="both", rounds=2, gap=6)
        self.start("host", resume=True)
        self.assertEqual(self.read()["prefs"]["gap"], 6)
        self.assertEqual(self.read()["session"], before["session"])

    def test_hud_does_not_resume_a_replacement_run_without_confirmation(self):
        self.start("host")(1)
        self.assertEqual(self.hud._refresh_practice(), 1)
        self.start("host")(1)  # Same label and offset, different run.
        self.speech.reset_mock()
        self.hud._start_practice(resume=True)
        self.speech.practice.assert_not_called()
        self.hud._start_practice(resume=True)
        self.assertEqual(self.speech.practice.call_args.kwargs["offset"], 1)

    @patch("translatecraft.desktop_speech.subprocess.Popen")
    @patch("translatecraft.desktop_speech.synthesize", return_value=("audio/wav", b"mock"))
    def test_failed_first_playback_keeps_previous_resume_point(self, synth, popen):
        previous = self.start("host")
        previous(1)
        previous(2)
        restart = self.start("hud")
        events = Queue()
        player = DesktopSpeech(events)
        popen.return_value.returncode = 1
        player._run(player.generation, [(("Hello",), "en-US", "原文")],
                    "local", 1, 1, 0, checkpoint=restart)
        self.assertIn("播放失败", list(events.queue)[-1][1][1])
        self.assertEqual(learning.summary(None)["lifetime"], 2)
        self.assertEqual(self.read()["progress"]["done"], 2)
        self.start("host", resume=True)(3)
        self.assertEqual(learning.summary(None)["lifetime"], 3)
        restart(1)
        self.assertEqual(self.read()["progress"]["done"], 3)

    @patch("translatecraft.desktop_speech.subprocess.Popen")
    @patch("translatecraft.desktop_speech.synthesize", return_value=("audio/wav", b"mock"))
    def test_final_status_preserves_save_failure_and_explicit_resume_recovers(self, synth, popen):
        callback = self.start("host")
        for done in (1, 2, 3):
            callback(done)
        events = Queue()
        player = DesktopSpeech(events)
        popen.return_value.returncode = 0
        plan = [(("Hello",), "en-US", "原文"), (("你好",), "zh-CN", "译文")]
        with patch.object(practice, "exchange", side_effect=OSError("private detail")):
            player._run(player.generation, plan, "local", 1, 2, 0, offset=3, checkpoint=callback)
        kind, (_, message) = list(events.queue)[-1]
        self.assertEqual(kind, "speech_end")
        self.assertIn("未保存", message)
        self.assertNotIn("private detail", message)
        self.assertEqual(self.read()["progress"]["done"], 3)
        self.assertEqual(learning.summary(None)["lifetime"], 3)
        retry = self.start("host", resume=True)
        self.assertEqual(self.speech.practice.call_args.kwargs["offset"], 3)
        player._run(player.generation, plan, "local", 1, 2, 0, offset=3, checkpoint=retry)
        self.assertIn("训练完成", list(events.queue)[-1][1][1])
        self.assertEqual(learning.summary(None)["lifetime"], 4)
