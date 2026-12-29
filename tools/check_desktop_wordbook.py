"""Exercise the WPF vocabulary client on synthetic same-port replacement databases."""
import argparse
from pathlib import Path
from queue import Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlparse

from tools.check_desktop_favorite_review import backend, web_server
from translatecraft import wordbooks

READ = "/api/materials"
WRITE = "/api/materials/wordbooks"
CATALOG = {"focus": ("测试释义", ["cet4"], 1, "FRQ")}


def check(root, dotnet, assembly):
    cls = web_server._WorkbenchHandler
    post, read, send = cls.do_POST, cls._read_json_body, cls._send_json
    mode = "restart"
    calls = []

    def track(handler, *args):
        body = read(handler, *args)
        calls.append((handler.path, body.get("action")))
        return body

    def intercept(handler):
        if handler.path == WRITE and mode in ("legacy-write", "redirect"):
            handler._read_json_body()
            if mode == "legacy-write":
                handler.send_error(404)
            else:
                handler.send_response(307)
                handler.send_header("Location", READ)
                handler.end_headers()
            return
        return post(handler)

    def reply(handler, data, status=200):
        if status == 200 and handler.path == READ and mode == "legacy-read":
            data = {key: value for key, value in data.items() if key != "generation"}
        if status == 200 and handler.path == WRITE:
            if mode == "lost":
                handler.close_connection = True
                return
            if mode == "wrong-ack":
                data = dict(data, generation="0" * 32)
            if mode == "echo":
                data["items"][0]["saved"] = False
        return send(handler, data, status)

    def command(origin):
        return [dotnet, str(assembly), origin, "wordbook-" + mode]

    def state(store):
        item, = store.material_request(dict(action="wordbooks", query="focus"))["items"]
        return item["known"], item["saved"]

    with (patch.object(wordbooks, "_catalog", return_value=CATALOG),
          patch.object(web_server, "azure_available", return_value=False), patch.object(web_server, "warm_azure"),
          patch.object(cls, "do_POST", intercept), patch.object(cls, "_read_json_body", track),
          patch.object(cls, "_send_json", reply)):
        proc = None
        try:
            with backend(root, "original", pending=False) as (origin, engine, _):
                assert state(engine.store) == (False, False)
                proc = subprocess.Popen(command(origin), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                ready = Queue()
                Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True).start()
                assert ready.get(timeout=15).strip() == "ready"
            with backend(root, "replacement", port=urlparse(origin).port, pending=False) as (new, engine, _):
                assert origin == new and state(engine.store) == (False, False)
                out, _ = proc.communicate("\n", timeout=35)
                assert proc.returncode == 0 and "restart passed" in out
                assert calls == [(READ, "wordbooks")] * 2 + [(WRITE, "mastery"), (WRITE, "book_save"),
                        (READ, "wordbooks"), (WRITE, "mastery"), (WRITE, "book_save")], calls
                assert state(engine.store) == (True, True)
                print(out.strip())
        finally:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()

        for mode in ("legacy-read", "legacy-write", "redirect", "lost", "wrong-ack", "echo", "filter"):
            calls.clear()
            with backend(root, mode, pending=False) as (origin, engine, _):
                subprocess.run(command(origin), check=True, timeout=35)
                assert state(engine.store) == (mode == "filter", mode in ("lost", "wrong-ack", "echo"))
                expected = [(READ, "wordbooks")]
                if mode == "filter":
                    expected += [(READ, "wordbooks"), (WRITE, "mastery")]
                elif mode != "legacy-read":
                    expected += [(WRITE, "book_save"), (READ, "wordbooks")]
                assert calls == expected, (mode, calls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--assembly", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        check(Path(folder), args.dotnet, args.assembly.resolve(strict=True))
