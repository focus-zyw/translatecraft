"""Exercise the production C# material editor across same-port database replacement."""
import argparse
from pathlib import Path
from queue import Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlparse

from tools.check_desktop_favorite_review import backend, web_server

ROUTE = "/api/materials/edit"
ENROLL = "/api/materials/enroll"


def seed(store, word):
    first = store.material_request(dict(action="save", kind="word", base=0,
                                        source_text=word, content="First revision"))["material"]
    assert first["id"] == 1
    second = store.material_request(dict(action="save", kind="word", id=1, base=1,
                                         content="Second revision"))["material"]
    assert second["current_version"] == 2
    return second


def check(root, dotnet, assembly):
    handler = web_server._WorkbenchHandler
    post, read, send = handler.do_POST, handler._read_json_body, handler._send_json
    mode = "restart"
    requests = []

    def observe(self, *args):
        body = read(self, *args)
        requests.append((self.path, body.get("action")))
        return body

    def intercept(self):
        if self.path == ENROLL and mode in ("enroll-old", "preview-old"):
            self._read_json_body()
            return self.send_error(404)
        if self.path == ROUTE and mode == "old":
            return self.send_error(404)
        if self.path == ROUTE and mode in ("redirect", "old-after") and requests == [(ROUTE, "get")]:
            self._read_json_body()
            if mode == "old-after":
                return self.send_error(404)
            self.send_response(307)
            self.send_header("Location", "/api/materials")
            self.end_headers()
            return
        return post(self)

    def respond(self, data, status=200):
        if self.path == ENROLL and status == 200 and mode in ("enroll-lost", "preview-lost"):
            self.close_connection = True
            return
        if self.path == "/api/materials" and status == 200:
            if mode == "preview-missing":
                data.pop("generation")
            if mode == "preview-no-token":
                data["items"][0].pop("revision_token")
        if self.path == ROUTE and status == 200:
            if mode == "missing":
                data["material"].pop("revision_token")
            if mode == "null-token":
                data["material"]["revision_token"] = None
            if mode == "missing-content":
                data["material"].pop("versions")
            if mode == "missing-inspect" and len(requests) == 2:
                data.pop("material")
            if mode == "bad-ack" and requests[-1][1] == "save":
                data = dict(generation=data["generation"], material={"id": 1, "current_version": 2})
            if mode == "lost" and requests[-1][1] == "save":
                self.close_connection = True
                return
        return send(self, data, status)

    def command(origin):
        return [dotnet, str(assembly), origin, "material-" + mode]

    with (patch.object(web_server, "azure_available", return_value=False), patch.object(web_server, "warm_azure"),
          patch.object(handler, "do_POST", intercept), patch.object(handler, "_send_json", respond),
          patch.object(handler, "_read_json_body", observe)):
        for mode in ("restart", "enroll-restart", "preview-restart"):
            requests.clear()
            proc = None
            try:
                with backend(root, mode + "-original", pending=False) as (origin, engine, _):
                    seed(engine.store, "original")
                    proc = subprocess.Popen(command(origin), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                    ready = Queue()
                    Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True).start()
                    assert ready.get(timeout=15).strip() == "ready"
                with backend(root, mode + "-replacement", port=urlparse(origin).port, pending=False) as (new, engine, _):
                    assert new == origin
                    seed(engine.store, "replacement")
                    out, _ = proc.communicate("\n", timeout=35)
                    assert proc.returncode == 0 and f"{mode} passed" in out
                    if mode == "restart":
                        assert not engine.store.material_request(dict(action="get", kind="word", id=1))["material"]
                        assert all(path == ROUTE for path, _ in requests), requests
                        assert [action for _, action in requests if action != "get"] == [
                            "save", "restore", "delete", "save", "restore", "delete"]
                    else:
                        lessons = engine.store.material_request(dict(action="lessons"))["items"]
                        assert {item["mode"] for item in lessons} == {"recall", "dictation"}
                        reads = "/api/materials" if mode.startswith("preview") else ROUTE
                        operation = "library" if mode.startswith("preview") else "get"
                        assert requests == [(reads, operation)] * 2 + [(ENROLL, "enroll")] * 2 + [
                            (reads, operation), (ENROLL, "enroll"), (ENROLL, "enroll")]
                    print(out.strip())
            finally:
                if proc and proc.poll() is None:
                    proc.kill()
                    proc.wait()
        for mode in ("missing", "null-token", "missing-content", "old", "pre-token", "noop",
                     "stale-revision", "lost", "bad-ack", "redirect", "old-after", "missing-inspect"):
            requests.clear()
            with backend(root, mode, pending=False) as (origin, engine, _):
                original = seed(engine.store, "original")
                if mode == "pre-token":
                    with engine.store._conn as db:
                        db.execute("DELETE FROM study_revisions")
                subprocess.run(command(origin), check=True, timeout=35)
                actual = engine.store.material_request(dict(action="get", kind="word", id=1))["material"]
                if mode in ("pre-token", "lost", "bad-ack", "stale-revision"):
                    assert actual["current_version"] == 3
                else:
                    assert original == actual
                counts = {"missing": 0, "null-token": 0, "missing-content": 0, "old": 0, "missing-inspect": 0, "stale-revision": 2}
                assert len([action for _, action in requests if action != "get"]) == counts.get(mode, 1)
                assert all(path == ROUTE for path, _ in requests), (mode, requests)

        for mode in ("enroll-old", "enroll-lost", "preview-missing", "preview-no-token", "preview-old", "preview-lost"):
            requests.clear()
            with backend(root, mode, pending=False) as (origin, engine, _):
                original = seed(engine.store, "original")
                subprocess.run(command(origin), check=True, timeout=35)
                expected = [("/api/materials", "library")] if mode.startswith("preview") else [(ROUTE, "get")]
                if mode not in ("preview-missing", "preview-no-token"):
                    expected.append((ENROLL, "enroll"))
                assert requests == expected, requests
                lessons = engine.store.material_request(dict(action="lessons"))["items"]
                assert [item["mode"] for item in lessons] == (["recall"] if mode.endswith("-lost") else [])
                assert engine.store.material_request(dict(action="get", kind="word", id=1))["material"] == original


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--assembly", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        check(Path(folder), args.dotnet, args.assembly.resolve(strict=True))
