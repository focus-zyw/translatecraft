"""Run the production desktop favorite review client against isolated loopback SQLite."""

import argparse
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch
from urllib.parse import urlparse

from translatecraft import web_server
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine


def add_favorite(engine, source, *, pending):
    result = TranslationResult(source, "en2zh", 1, "fixture", "例", "例")
    engine._record_history(result, stamp=1, forced=False)
    assert engine.history()[0]["id"] == 1
    assert engine.set_history_starred(1, True)
    if pending:
        return engine.store.save_review([dict(id=1, grade="pending")])


@contextmanager
def backend(root, name, *, port=0, source="Synthetic desktop favorite", temporary=False, pending=True):
    db = None if temporary else root/f"{name}.db"
    cfg = AppConfig(config_path=root/"config.json", glossary_path=root/"terms.json", db_path=db)
    engine = TranslationEngine(cfg)
    server = web_server.WorkbenchServer(cfg, engine, port=port, icon_path=root/"test.ico")
    try:
        revision = add_favorite(engine, source, pending=pending)
        yield server.start(), engine, revision
    finally:
        server.stop()
        engine.close()


def check(root, dotnet, assembly):
    cls = web_server._WorkbenchHandler
    send_json, post = cls._send_json, cls.do_POST
    mode = None
    writes, failed_reads = [], []

    def post_with_fault(handler):
        if handler.path.startswith("/api/review"):
            writes.append(handler.path)
        if handler.path == "/api/review/commit" and mode == "legacy":
            handler.send_error(404)
            return
        if handler.path == "/api/review/commit" and mode == "before" and len(writes) == 1:
            handler.close_connection = True
            return
        return post(handler)

    def respond(handler, payload, status=200):
        if mode == "missing" and handler.path == "/api/review" and handler.command == "GET":
            payload = {key: value for key, value in payload.items() if key != "generation"}
        if mode == "mismatch" and handler.path == "/api/history?starred=1":
            payload = dict(payload, generation="replacement-history")
        if mode == "cancel" and handler.path == "/api/review/commit":
            assert status == 200
            Event().wait(3)
        if mode == "receipt":
            if handler.path == "/api/review/commit" and len(writes) == 1:
                assert status == 200
                handler.close_connection = True
                return
            if writes and handler.path == "/api/review" and handler.command == "GET" and not failed_reads:
                failed_reads.append(True)
                return send_json(handler, {"error": "temporary read failure"}, 503)
        return send_json(handler, payload, status)

    def command(origin, scenario):
        return [dotnet, str(assembly), origin, scenario]

    def restart(scenario, pending):
        writes.clear()
        proc = None
        try:
            with backend(root, f"{scenario}-old", source="Old desktop favorite",
                         pending=pending) as (origin, _, old_revision):
                proc = subprocess.Popen(command(origin, scenario), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True)
                ready = Queue()
                waiter = Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True)
                waiter.start()
                assert ready.get(timeout=15).strip() == "ready"
            with backend(root, f"{scenario}-new", source="New desktop favorite", pending=pending,
                         port=urlparse(origin).port) as (restarted, engine, revision):
                assert origin == restarted and revision == old_revision
                stdout, _ = proc.communicate("\n", timeout=25)
                assert proc.returncode == 0 and f"{scenario} passed" in stdout
                assert writes == ["/api/review/commit"] * (2 if pending else 3)
                assert list(engine.store.learning_counts()[0].values()) == [(1, 0)]
                print(stdout.strip())
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait()

    with (patch.object(web_server, "azure_available", return_value=False), patch.object(web_server, "warm_azure"),
          patch.object(cls, "do_POST", post_with_fault), patch.object(cls, "_send_json", respond)):
        restart("restart", pending=True)
        restart("start-restart", pending=False)
        for mode in ("missing", "mismatch", "legacy", "receipt", "before", "cancel", "temporary"):
            writes.clear()
            with backend(root, mode, temporary=mode == "temporary",
                         pending=mode not in ("mismatch", "temporary")) as (origin, engine, _):
                result = subprocess.run(command(origin, mode), check=True, timeout=45, text=True,
                                        stdout=subprocess.PIPE)
                counts = list(engine.store.learning_counts()[0].values()) if engine.store else []
                expected = {"receipt": [(1, 1)], "before": [(1, 0)], "cancel": [(1, 0)]}.get(mode, [])
                assert counts == expected, (mode, counts)
                expected_writes = {"legacy": 1, "receipt": 3, "before": 2, "cancel": 1}.get(mode, 0)
                assert writes == ["/api/review/commit"] * expected_writes, (mode, writes)
                print(mode, result.stdout.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--assembly", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        check(Path(folder), args.dotnet, args.assembly.resolve(strict=True))
