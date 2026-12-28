"""Build from tracked sources and smoke-test a fresh offline install outside the checkout."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def check_install(restart):
    from urllib.error import HTTPError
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
    cfg = AppConfig.load(db_path=root/"test.db")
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
        terms = {"Fixture": "样例"}
        if restart:
            assert get("/api/settings")["auto_copy_gear1"] is True
            saved = get("/api/glossary")
            assert saved["terms"] == terms and saved["do_not_translate"] == ["KeepMe"]
            print("Fresh process read saved preferences and glossary")
            return
        assert not get("/api/settings")["auto_copy_gear1"]
        assert not get("/api/glossary")["terms"]
        broken = b'{"terms":{"sample":null}}'
        cfg.glossary_path.write_bytes(broken)
        try:
            get("/api/glossary")
        except HTTPError as exc:
            assert exc.code == 503 and "glossary.json" in json.load(exc)["error"]
        else:
            raise AssertionError("Invalid glossary was accepted")
        assert cfg.glossary_path.read_bytes() == broken
        cfg.glossary_path.write_text("{}", encoding="utf-8")
        assert get("/api/settings", auto_copy_gear1=True)["ok"]
        assert get("/api/glossary", terms=terms, do_not_translate=["KeepMe"])["terms"] == terms
        assert cfg.config_path == AppConfig().config_path == root/".translatecraft"/"config.json"
        assert cfg.glossary_path == AppConfig().glossary_path == root/".translatecraft"/"glossary.json"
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
        site = Path(subprocess.check_output(
            [python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            cwd=work, env=isolated, text=True).strip())
        assert site.resolve().is_relative_to(env.resolve())
        modes = {path: path.stat().st_mode for path in (site, site/"translatecraft")}
        try:
            if not windows:
                for path, mode in modes.items():
                    path.chmod(mode & ~0o222)
            probe = [python, "-I", "-B", "probe.py"]
            subprocess.run([*probe, "--probe"], cwd=work, env=isolated, check=True)
            cfg = work/".translatecraft"/"config.json"
            good = cfg.read_bytes()
            broken = b'{"web_port":"private-marker"}'
            cfg.write_bytes(broken)
            check = [python, "-I", "-m", "translatecraft", "--check-config"]
            result = subprocess.run(check, cwd=work, env=isolated, capture_output=True)
            assert result.returncode == 2 and b"web_port" in result.stderr
            assert b"private-marker" not in result.stderr + result.stdout and cfg.read_bytes() == broken
            cfg.write_bytes(good)
            subprocess.run(check, cwd=work, env=isolated, check=True)
            subprocess.run([*probe, "--restart"], cwd=work, env=isolated, check=True)
        finally:
            if not windows:
                for path, mode in modes.items():
                    path.chmod(mode)


if __name__ == "__main__":
    if sys.argv[1:] in (["--probe"], ["--restart"]):
        check_install(sys.argv[1] == "--restart")
    else:
        run()
