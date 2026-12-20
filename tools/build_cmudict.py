"""Rebuild the offline US pronunciation index with cmudict==1.1.3."""

import gzip
from importlib.resources import files
from pathlib import Path

import cmudict

if __name__ == "__main__":
    dest = Path(__file__).resolve().parents[1] / "translatecraft" / "data"
    dest.mkdir(exist_ok=True)
    with gzip.GzipFile(dest / "cmudict.tsv.gz", mode="wb", mtime=0) as output:
        for word, readings in sorted(cmudict.dict().items()):
            columns = [word, *(" ".join(phones) for phones in readings)]
            output.write(("\t".join(columns) + "\n").encode("utf-8"))
    (dest / "CMUdict-LICENSE.txt").write_bytes(files("cmudict").joinpath("data", "LICENSE").read_bytes())
