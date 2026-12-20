"""Offline CMUdict lookup and broad American IPA transcription."""

import gzip
from functools import lru_cache
from pathlib import Path
import re

from . import ecdict

_PHONES = {
    "AA": "ɑ", "AE": "æ", "AH": "ʌ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ",
    "EH": "ɛ", "ER": "ɝ", "EY": "eɪ", "IH": "ɪ", "IY": "i", "OW": "oʊ",
    "OY": "ɔɪ", "UH": "ʊ", "UW": "u",
    "B": "b", "CH": "tʃ", "D": "d", "DH": "ð", "F": "f", "G": "ɡ",
    "HH": "h", "JH": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n",
    "NG": "ŋ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ", "T": "t",
    "TH": "θ", "V": "v", "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ",
}
# CMUdict marks stress on vowels, but has no syllable boundaries. Approximate
# the onset with the longest common English initial cluster before each vowel.
_CLUSTERS = set("""
bl bɹ bj dɹ dw dj fl fɹ fj ɡl ɡɹ ɡw ɡj hj kl kɹ kw kj mj nj pl pɹ pj
sk sl sm sn sp st sw sj skɹ skw skl skj spl spɹ spj stɹ tj tɹ tw θɹ θw ʃɹ vj
""".split())


@lru_cache(maxsize=1)
def _dictionary() -> dict[str, str]:
    path = Path(__file__).with_name("data") / "cmudict.tsv.gz"
    with gzip.open(path, "rt", encoding="utf-8") as data:
        return dict(line.rstrip("\n").split("\t", 1) for line in data)


def _transcribe(reading: str) -> dict:
    phones = reading.split()
    symbols = [_PHONES[p.rstrip("012")] for p in phones]
    vowels = [i for i, p in enumerate(phones) if p[-1].isdigit()]
    stress = []
    previous = -1
    for i in vowels:
        degree = int(phones[i][-1])
        stress.append(degree)
        if not degree:
            symbols[i] = {"AH0": "ə", "ER0": "ɚ"}.get(phones[i], symbols[i])
        elif len(vowels) > 1:
            onset = 0 if previous < 0 else i
            if previous >= 0 and i > previous + 1 and phones[i - 1] != "NG":
                onset = i - 1
                for size in (3, 2):
                    if i - size > previous and "".join(symbols[i-size:i]) in _CLUSTERS:
                        onset = i - size
                        break
            symbols[onset] = ("ˈ" if degree == 1 else "ˌ") + symbols[onset]
        previous = i
    return {"ipa": "".join(symbols), "stress": stress}


def cmu_readings(word: str) -> list[dict]:
    entry = _dictionary().get(word.lower())
    readings = []
    for phones in entry.split("\t") if entry else ():
        result = _transcribe(phones)
        if result not in readings:
            readings.append(result)
    return readings


def lookup(word: str) -> dict:
    word = word.strip().replace("’", "'")
    if len(word) > 100 or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?:['-][A-Za-z0-9]+)*", word):
        raise ValueError("请输入一个英文单词，可含数字、撇号或连字符。")
    vocabulary = ecdict.study_word(word)
    return {"word": word, "readings": cmu_readings(word), "vocabulary": vocabulary,
            "meaning": ecdict.lookup(word) or vocabulary["lemma_meaning"]}
