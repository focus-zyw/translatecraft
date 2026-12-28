"""Build from tracked sources and smoke-test a fresh offline install outside the checkout."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def check_install():
    from urllib.request import build_opener, ProxyHandler, Request

    if Path.home() != Path.cwd() or sys.prefix == sys.base_prefix or not sys.flags.isolated:
        raise RuntimeError("Run python -m tools.check_installed_wheel without arguments")
    blocked = []

    def local_only(event, args):
        if event == "subprocess.Popen" or (event == "socket.connect" and args[1][0] != "127.0.0.1"):
            blocked.append(event)
            raise AssertionError(event)

    sys.addaudithook(local_only)
    from translatecraft import web_server
    from translatecraft.config import AppConfig
    from translatecraft.engine import TranslationEngine
    from translatecraft.workbench_utils import parse_hotkey

    assert parse_hotkey("Alt+Shift+Q") == (0x4005, ord("Q"))

    assert Path(web_server.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    root = Path.cwd()
    cfg = AppConfig(config_path=root/"config.json", glossary_path=root/"terms.json", db_path=root/"test.db")
    engine = TranslationEngine(cfg)
    server = web_server.WorkbenchServer(cfg, engine, port=0)
    http = build_opener(ProxyHandler({}))

    def get(path, **fields):
        req = Request(origin + path, data=json.dumps(fields).encode() if fields else None,
                      headers={"Origin": origin, "Content-Type": "application/json"})
        with http.open(req, timeout=8) as response:
            data = response.read()
            assert data
            return json.loads(data) if path.startswith("/api/") else data

    try:
        origin = server.start()
        assert get("/api/status")["protocol"] == web_server.WORKBENCH_PROTOCOL
        assert b"/static/app.js" in get("/")
        assert get("/favicon.ico").startswith(b"\x00\x00\x01\x00")
        assets = json.loads(Path("assets.json").read_text())
        for name in assets:
            data = get("/static/" + name)
            if name.endswith(".wasm"):
                assert data.startswith(b"\x00asm")
        assert get("/api/dictionary", text="hello")["meaning"]
        assert get("/api/pronunciation", word="hello")["readings"]
        assert get("/api/materials", action="wordbooks", exam="cet4")["count"] > 0
        item = get("/api/materials", action="save", kind="word", source_text="hello", content="你好", base=0)
        assert get("/api/materials", action="get", kind="word", id=item["material"]["id"]) == item
    finally:
        server.stop()
        engine.close()
    assert not blocked
    print(f"Installed HTTP checks passed: {len(assets)} assets, ECDICT, CMUdict, wordbooks and SQLite")


def run():
    repo = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as temp:
        root = Path(temp)
        src, env, work = root/"src", root/"venv", root/"run"
        work.mkdir()
        tracked = subprocess.check_output(["git", "ls-files", "-z", "translatecraft", "README.md",
                                           "LICENSE", "pyproject.toml"], cwd=repo).decode().split("\0")
        for name in filter(None, tracked):
            (src/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo/name, src/name)
        assets = [p.name for p in (src/"translatecraft/static").iterdir()]
        (work/"assets.json").write_text(json.dumps(assets))
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-index", "--no-build-isolation",
                        "--no-deps", "--no-cache-dir", "-w", root, src], cwd=root, check=True)
        wheel, = root.glob("translatecraft-*.whl")
        subprocess.run(["uv", "venv", "--offline", "--no-python-downloads", "--python", sys.executable, env],
                       cwd=root, check=True)
        windows = os.name == "nt"
        bin_dir = env / ("Scripts" if windows else "bin")
        python = bin_dir / ("python.exe" if windows else "python")
        subprocess.run(["uv", "pip", "install", "--offline", "--no-python-downloads", "--link-mode=copy",
                        "--python", python, wheel], cwd=root, check=True)
        isolated = dict(os.environ, HOME=str(work), USERPROFILE=str(work), PYTHONPATH="", PYTHONNOUSERSITE="1")
        for cmd in ([python, "-I", "-m", "translatecraft"], [bin_dir/("translatecraft.exe" if windows else "translatecraft")]):
            help_text = subprocess.check_output([*cmd, "--help"], cwd=work, env=isolated)
            assert b"--web" in help_text
        shutil.copyfile(__file__, work/"probe.py")
        subprocess.run([python, "-I", "probe.py", "--probe"], cwd=work, env=isolated, check=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        check_install()
    else:
        run()
