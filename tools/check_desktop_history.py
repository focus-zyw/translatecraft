"""Run the production desktop history client against replaced and failing loopback services."""

import argparse
from pathlib import Path
from queue import Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch
from urllib.parse import urlparse

from tools.check_desktop_favorite_review import backend, web_server
from translatecraft.cache import TranslationResult


def check(root, dotnet, assembly):
    cls = web_server._WorkbenchHandler
    post, delete, send_json = cls.do_POST, cls.do_DELETE, cls._send_json
    mode = None
    writes = []
    filter_read = Event()

    def post_with_fault(handler):
        writes.append((handler.command, handler.path))
        if handler.path == "/api/history/commit":
            if mode == "legacy":
                handler.send_error(404)
                return
            if mode == "before":
                handler.close_connection = True
                return
            if mode == "filter-race":
                assert filter_read.wait(5), "Expected the filter read before commit"
        return post(handler)

    def track_delete(handler):
        writes.append((handler.command, handler.path))
        return delete(handler)

    def reply(handler, payload, status=200):
        if mode == "missing" and handler.path.startswith("/api/history?"):
            payload = {key: value for key, value in payload.items() if key != "generation"}
        if mode == "lost" and handler.path == "/api/history/commit":
            assert status == 200
            handler.close_connection = True
            return
        if mode == "wrong-ack" and handler.path == "/api/history/commit":
            payload = dict(payload, generation="unexpected-generation")
        if mode == "filter-race" and handler.path.endswith("starred=1"):
            filter_read.set()
        return send_json(handler, payload, status)

    def command(origin, scenario):
        return [dotnet, str(assembly), origin, "history-" + scenario]

    def restart(action, *, temporary=False):
        writes.clear()
        proc = None
        try:
            with backend(root, f"{action}-old", source="Old history row", temporary=temporary,
                         pending=False) as (origin, engine, _):
                assert engine.set_history_starred(1, False)
                proc = subprocess.Popen(command(origin, action), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True)
                ready = Queue()
                Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True).start()
                assert ready.get(timeout=15).strip() == "ready"
            with backend(root, f"{action}-new", source="Replacement history row", temporary=temporary,
                         pending=False, port=urlparse(origin).port) as (restarted, engine, _):
                assert origin == restarted and engine.set_history_starred(1, False)
                if action == "clear":
                    engine._record_history(TranslationResult("Protected favorite", "en2zh", 1, "fixture", "例", "例"),
                                           stamp=2, forced=False)
                    assert engine.set_history_starred(2, True)
                stdout, _ = proc.communicate("\n", timeout=35)
                assert proc.returncode == 0 and f"{action} passed" in stdout
                assert writes == [("POST", "/api/history/commit")] * 2
                records = [(row["source_text"], row["starred"]) for row in engine.history()]
                assert records == {"star": [("Replacement history row", True)], "delete": [],
                                   "clear": [("Protected favorite", True)]}[action]
                print(stdout.strip())
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait()

    with (patch.object(web_server, "warm_azure"), patch.object(web_server, "azure_available", return_value=False),
          patch.object(cls, "do_POST", post_with_fault), patch.object(cls, "do_DELETE", track_delete),
          patch.object(cls, "_send_json", reply)):
        restart("star")
        restart("delete")
        restart("clear", temporary=True)
        for mode in ("missing", "legacy", "before", "lost", "wrong-ack", "temporary", "filter-race"):
            writes.clear()
            with backend(root, mode, temporary=mode == "temporary", pending=False) as (origin, engine, _):
                if mode == "temporary":
                    assert engine.set_history_starred(1, False)
                subprocess.run(command(origin, mode), check=True, timeout=40)
                expected = {"missing": 0, "temporary": 4}.get(mode, 1)
                assert writes == [("POST", "/api/history/commit")] * expected, (mode, writes)
                assert bool(engine.history()) == (mode not in ("lost", "wrong-ack", "temporary"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--assembly", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        check(Path(folder), args.dotnet, args.assembly.resolve(strict=True))
