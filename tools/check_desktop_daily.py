"""Run the desktop daily client with a same-port restart and controlled HTTP faults."""

import argparse
from pathlib import Path
from queue import Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch
from urllib.parse import urlparse

from tools.check_desktop_favorite_review import backend, web_server

RATE = "/api/materials/rate"


def seed(engine, word):
    store = engine.store
    store.material_request(dict(action="save", kind="word", base=0, source_text=word, content="测试"))
    card = store.material_request(dict(action="daily"))["card"]
    assert (card["id"], card["current_version"], card["attempts"]) == (1, 1, 0)


def check(root, dotnet, assembly):
    cls = web_server._WorkbenchHandler
    post, read, send = cls.do_POST, cls._read_json_body, cls._send_json
    writes, reads = [], []
    committed, release = Event(), Event()
    mode = "restart"

    def intercept(handler):
        if handler.path == RATE:
            writes.append(handler.path)
            if mode == "legacy":
                return handler.send_error(404)
            if mode == "redirect":
                handler.send_response(307)
                handler.send_header("Location", "/api/materials")
                handler.end_headers()
                return
            if mode in ("before", "competing"):
                if mode == "competing":
                    handler.server.engine.store.material_request(dict(
                        action="rate", id=1, base=1, attempts=0, rating="good", request_id="b"*32))
                handler.close_connection = True
                return
        return post(handler)

    def observe(handler, *args):
        body = read(handler, *args)
        if handler.path != RATE and body.get("action") == "rate":
            writes.append(handler.path)
        if body.get("action") == "daily" and "request_id" in body:
            reads.append(body["request_id"])
        return body

    def reply(handler, payload, status=200):
        if handler.path == RATE and status == 200:
            if mode == "cancel":
                committed.set()
                assert release.wait(15)
                handler.close_connection = True
                return
            if mode in ("lost", "receipt-restart"):
                handler.close_connection = True
                return
            if mode == "wrong-ack":
                payload = dict(payload, receipt="c"*32)
        if handler.path == "/api/materials" and status == 200:
            if mode == "missing":
                payload.pop("generation")
            if mode == "no-receipts":
                payload.pop("receipt")
            if mode in ("lost", "receipt-restart") and len(reads) == 1:
                return send(handler, {"error": "fixture read failed"}, 503)
        return send(handler, payload, status)

    def command(origin):
        return [dotnet, str(assembly), origin, "daily-" + mode]

    with (patch.object(web_server, "azure_available", return_value=False), patch.object(web_server, "warm_azure"),
          patch.object(cls, "do_POST", intercept), patch.object(cls, "_read_json_body", observe),
          patch.object(cls, "_send_json", reply)):
        for mode in ("restart", "receipt-restart"):
            writes.clear()
            reads.clear()
            proc = None
            try:
                with backend(root, mode + "-old", pending=False) as (origin, engine, _):
                    seed(engine, "original")
                    proc = subprocess.Popen(command(origin), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                    ready = Queue()
                    Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True).start()
                    assert ready.get(timeout=15).strip() == "ready"
                    assert list(engine.store.learning_counts()[0].values()) == ([(1, 0)] if mode == "receipt-restart" else [])
                with backend(root, mode + "-new", port=urlparse(origin).port, pending=False) as (new, engine, _):
                    assert new == origin
                    seed(engine, "replacement")
                    stdout, _ = proc.communicate("\n", timeout=30)
                    assert proc.returncode == 0 and f"{mode} passed" in stdout
                    if mode == "receipt-restart":
                        assert writes == [RATE] and len(reads) == 2 and reads[0] == reads[1]
                        assert not engine.store.learning_counts()[0]
                    else:
                        assert writes == [RATE, RATE] and not reads
                        assert list(engine.store.learning_counts()[0].values()) == [(1, 0)]
                    print(stdout.strip())
            finally:
                if proc and proc.poll() is None:
                    proc.kill()
                    proc.wait()

        for mode in ("missing", "no-receipts", "legacy", "redirect", "before", "competing", "lost",
                     "wrong-ack", "cancel", "temporary"):
            writes.clear()
            reads.clear()
            with backend(root, mode, temporary=mode == "temporary", pending=False) as (origin, engine, _):
                if mode != "temporary":
                    seed(engine, "original")
                if mode == "cancel":
                    with subprocess.Popen(command(origin), stdin=subprocess.PIPE, text=True) as proc:
                        try:
                            assert committed.wait(15)
                            proc.communicate("\n", timeout=10)
                            assert proc.returncode == 0
                        finally:
                            release.set()
                            if proc.poll() is None:
                                proc.kill()
                else:
                    subprocess.run(command(origin), check=True, timeout=35)
                expected = [(1, 0)] if mode in ("lost", "wrong-ack", "competing", "cancel") else []
                counts = list(engine.store.learning_counts()[0].values()) if engine.store else []
                assert counts == expected, (mode, counts)
                assert writes == ([] if mode in ("missing", "no-receipts", "temporary") else [RATE]), (mode, writes)
                checks = {"lost": 2, "wrong-ack": 1, "before": 2, "competing": 2, "redirect": 2}
                assert len(reads) == checks.get(mode, 0) and len(set(reads)) <= 1, (mode, reads)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--assembly", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        check(Path(folder), args.dotnet, args.assembly.resolve(strict=True))
