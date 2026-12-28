"""Independent workbench processes editing one temporary glossary."""
import json
import time
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from translatecraft import config


def writer(path, base, name, pipe):
    publish = config._publish_json

    def paused(*args):
        pipe.send("checked")
        if not pipe.poll(10):
            raise TimeoutError("test writer was not released")
        publish_now = pipe.recv()
        if not publish_now:
            raise PermissionError
        publish(*args)

    notified = False

    def wait(seconds):
        nonlocal notified
        # Signal actual contention, independent of process scheduling speed.
        if not notified:
            pipe.send("waiting")
            notified = True
        time.sleep(seconds)

    glossary = config.HotReloadGlossary(path)
    pipe.send("ready")
    with patch.object(config, "_publish_json", paused), patch.object(config, "time", wraps=time) as clock:
        clock.sleep.side_effect = wait
        try:
            result = glossary.update({"seed": "original", name: "edit"}, ["Keep"], expected_fingerprint=base)
            pipe.send(("saved", result.terms))
        except config.GlossaryConflict as exc:
            pipe.send(("conflict", exc.current.terms))
        except PermissionError:
            pipe.send(("failed", None))


class GlossaryWriterTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"glossary.json"
        self.glossary = config.HotReloadGlossary(self.path)
        self.base = self.glossary.update({"seed": "original"}, ["Keep"]).fingerprint

    def start(self, name):
        ctx = get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=writer, args=(self.path, self.base, name, child))
        process.start()
        child.close()

        def cleanup():
            parent.close()
            process.join(2)
            if process.is_alive():
                process.terminate()
                process.join()
            self.assertEqual(process.exitcode, 0)

        self.addCleanup(cleanup)
        self.assertEqual(self.receive(parent), "ready")
        return parent

    def receive(self, pipe):
        self.assertTrue(pipe.poll(8))
        return pipe.recv()

    def test_same_base_cannot_publish_twice(self):
        first = self.start("first")
        self.assertEqual(self.receive(first), "checked")
        second = self.start("second")
        # Without exclusion both enter publication. Let the second finish
        # first in that case, exposing its acknowledged but lost edit.
        stage = self.receive(second)
        if stage == "checked":
            second.send(True)
            result = self.receive(second)
        first.send(True)
        saved, terms = self.receive(first)
        self.assertEqual(saved, "saved")
        if stage == "waiting":
            result = self.receive(second)
        self.assertEqual(stage, "waiting")
        self.assertEqual(result, ("conflict", terms))
        self.assertEqual(terms, {"seed": "original", "first": "edit"})
        self.assertEqual(self.glossary.snapshot().terms, terms)
        current = self.glossary.snapshot()
        merged = self.glossary.update({**terms, "second": "edit"}, ["Keep"],
                                      expected_fingerprint=current.fingerprint)
        self.assertEqual(merged.terms, {**terms, "second": "edit"})

    def test_failed_writer_releases_lock_without_overwriting(self):
        before = self.path.read_bytes()
        first = self.start("first")
        self.assertEqual(self.receive(first), "checked")
        with patch.object(config.time, "monotonic", side_effect=[0, 4]):
            with self.assertRaises(config.GlossaryBusy):
                self.glossary.update({}, [], expected_fingerprint=self.base)
        first.send(False)
        self.assertEqual(self.receive(first)[0], "failed")
        self.assertEqual(self.path.read_bytes(), before)
        self.path.write_bytes(b'{"terms":{"seed":null}}')
        with self.assertRaises(ValueError):
            self.glossary.update({}, [], expected_fingerprint=self.base)
        self.assertEqual(self.path.read_bytes(), b'{"terms":{"seed":null}}')
        self.path.write_bytes(before)
        self.glossary.update({"retry": "ok"}, [], expected_fingerprint=self.base)
        self.assertEqual(json.loads(self.path.read_bytes())["terms"], {"retry": "ok"})
