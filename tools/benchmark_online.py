"""Run with python -m tools.benchmark_online. Uses the signed-in Codex account."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from time import perf_counter, sleep

from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


def benchmark(engine: TranslationEngine) -> None:
    def measure(text, gear=1, barrier=None):
        if barrier:
            barrier.wait(timeout=10)
        start = perf_counter()
        first = []

        def delta(partial):
            if not first and partial.strip():
                first.append(perf_counter() - start)

        result = engine.translate(text, gear=gear, on_delta=delta, record_history=False)
        elapsed = perf_counter() - start
        if not result.translation or (not first and not result.cached):
            raise RuntimeError("Missing translation or streaming preview")
        print(f"gear={gear} cached={result.cached} first_ms={round(first[0]*1000) if first else '-'} "
              f"total_ms={elapsed*1000:.2f}", flush=True)
        return first[0] if first else None

    print("Models:", engine.config.gear1_model, engine.config.gear2_model, flush=True)
    print("Cold start", flush=True)
    measure("The editor saves changes automatically.")
    print("Warm session", flush=True)
    times = [measure(text) for text in (
        "The server retries the request after a short delay.",
        "The application keeps a local copy of each document.",
        "The scheduler prioritizes tasks that are ready to run.",
    )]
    print(f"Warm median first_ms={median(times)*1000:.0f}", flush=True)
    print("Memory and SQLite", flush=True)
    measure("The editor saves changes automatically.")
    engine.cache.clear()
    measure("The editor saves changes automatically.")
    print("Concurrent distinct requests, spare not prewarmed", flush=True)
    gate = Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(measure, text, 1, gate) for text in (
            "The first task processes an image.", "The second task reads a file.",
        )]
        for future in futures:
            future.result()
    print("Cold polish", flush=True)
    measure("先验证核心流程，再逐步扩大测试范围。", 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="Serve a temporary workbench for 15 minutes instead")
    parser.add_argument("--extension", action="store_true", help="Serve on the extension port with a test article")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = AppConfig.load(db_path=root / "bench.db")
        config.config_path = root / "config.json"
        config.glossary_path = root / "glossary.json"
        engine = TranslationEngine(config)
        engine.sandbox_dir = root / "sandbox"
        try:
            if args.serve or args.extension:
                server = WorkbenchServer(config, engine, port=18765 if args.extension else 0, icon_path=root / "test.ico")
                article = None
                try:
                    print(server.start(), flush=True)
                    if args.extension:
                        if server.port != 18765:
                            raise RuntimeError("Port 18765 is already in use. Existing service left untouched.")
                        folder = root / "article"
                        folder.mkdir()
                        (folder / "index.html").write_text(
                            '<!doctype html><meta charset="utf-8"><title>Reading test</title>'
                            '<style>body{max-width:44em;margin:8vh auto;font:20px/1.6 Georgia}</style>'
                            '<article><h1>Local document editing</h1>'
                            '<p>The editor saves the document whenever the connection is restored.</p>'
                            '<p>Readers can compare two versions of a document before publishing their changes.</p>'
                            '<pre><code>save_document(version=2)</code></pre></article>', encoding="utf-8")
                        article = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=folder))
                        Thread(target=article.serve_forever, daemon=True).start()
                        print(f"Article: http://127.0.0.1:{article.server_port}/", flush=True)
                    engine.start_background_warmup()
                    sleep(900)
                finally:
                    if article:
                        article.shutdown()
                        article.server_close()
                    server.stop()
            else:
                benchmark(engine)
        finally:
            engine.close()


if __name__ == "__main__":
    main()
