"""Local, contextual US/UK transcriptions from Misaki's English G2P."""

from copy import copy
from functools import lru_cache
import re
from threading import Lock
from types import SimpleNamespace

from .pronunciation import _CLUSTERS, cmu_readings

_lock = Lock()
_EXPAND = str.maketrans({
    "A": "eɪ", "I": "aɪ", "O": "oʊ", "Q": "əʊ", "W": "aʊ", "Y": "ɔɪ",
    "ʤ": "dʒ", "ʧ": "tʃ", "ᵊ": "ə", "ᵻ": "ɪ", "ɐ": "ə",
})
_VOWELS = set("AIOQWYaiuæɑɒɔəɛɜɪʊʌᵊᵻɐ")
_PAST = re.compile(r"\byesterday\b|\blast (?:night|week|month|year|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\bago\b")
_HABIT = re.compile(r"\bevery (?:day|week|night|morning|evening|month|year)\b|\b(?:usually|often|daily|always|regularly)\b")


class Unavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _engines():
    import spacy
    from misaki import en

    # G2P would otherwise launch a model download from the HTTP worker.
    if not spacy.util.is_package("en_core_web_sm"):
        raise ImportError("en_core_web_sm")
    us = en.G2P(version="2.0", british=False)
    uk = copy(us)
    uk.british = True
    uk.lexicon = en.Lexicon(british=True)
    return us, uk


def _ipa(raw):
    if not raw or "❓" in raw:
        return None
    # Misaki places stress immediately before the vowel. Move it before
    # the onset, before expanding its single-character diphthong symbols.
    def word(part):
        if sum(c in _VOWELS for c in part) <= 1:
            return part.replace("ˈ", "").replace("ˌ", "")
        out = []
        for c in part:
            if c not in "ˈˌ":
                out.append(c)
                continue
            pos = len(out)
            if pos and out[-1] not in _VOWELS and out[-1] not in "ŋː":
                pos -= 1
                for n in (3, 2):
                    if len(out) >= n and "".join(out[-n:]) in _CLUSTERS:
                        pos = len(out) - n
                        break
            out.insert(pos, c)
        return "".join(out)
    return " ".join(word(p) for p in raw.split()).translate(_EXPAND)


def _read_tag(tokens, i):
    # Misaki 0.9.4 maps VBP to /ɹɛd/ even when present tense is unambiguous.
    tag = tokens[i].tag
    for previous in reversed(tokens[max(i - 4, 0):i]):
        word = previous.text.lower().replace("’", "'")
        if word in {"not", "never", "just", "already", "ever", "really", "yet"}:
            continue
        if word in {"to", "will", "can", "could", "should", "would", "must", "may",
                    "might", "do", "does", "did", "didn't", "don't", "doesn't", "can't",
                    "won't", "couldn't", "shouldn't", "wouldn't"} or word.endswith("'ll"):
            return "VB"
        if word in {"have", "has", "had", "haven't", "hasn't", "hadn't"} or word.endswith("'ve"):
            return "VBN"
        break
    if tag in ("VBN", "JJ"):
        return "VBN"
    left, right = i, i + 1
    def boundary(t):
        return t.text.lower() in {".", "!", "?", ";", ",", "but", "and", "read"}

    while left > max(0, i - 10) and not boundary(tokens[left-1]):
        left -= 1
    while right < min(len(tokens), i + 11) and not boundary(tokens[right]):
        right += 1
    clause = " ".join(t.text.lower() for t in tokens[left:right])
    if _PAST.search(clause):
        return "VBD"
    if _HABIT.search(clause):
        return "VB"
    return "VBD" if tag == "VBD" else "VB"


@lru_cache(maxsize=2)
def _espeak(dialect):
    # Use Misaki's adapter to locate the packaged library and normalize the
    # native phonemes. All calls run under _lock (the DLL has shared state).
    try:
        from misaki.espeak import EspeakFallback
        return EspeakFallback(british=dialect == "uk", version="2.0")
    except (ImportError, OSError, RuntimeError, ValueError):
        return None


@lru_cache(maxsize=4096)
def _predict(word, dialect):
    engine = _espeak(dialect)
    if engine is None:
        return None
    try:
        raw, _ = engine(SimpleNamespace(text=word))
        return _ipa(raw)
    except (OSError, RuntimeError, ValueError, IndexError):
        return None


def _split_identifier(word):
    """Break before capitals, preserving acronym runs such as HTTP in getHTTPResponse."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{1,99}", word):
        return []
    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+", word)
    return parts if len(parts) > 1 and "".join(parts) == word else []


def _complete(word, dialect, ipa):
    if ipa:
        return ipa, "Misaki"
    if dialect == "us":
        readings = cmu_readings(word)
        if readings:
            return readings[0]["ipa"], "CMUdict"
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9'’-]{0,99}", word):
        guess = _predict(word, dialect)
        if guess:
            return guess, "eSpeak NG"
    return None, None


def _component(word, engines):
    result = {"text": word, "sources": {}}
    for key, engine in zip(("us", "uk"), engines):
        if word.isupper():
            phones, _ = engine.lexicon.get_NNP(word)
        elif engine.lexicon.is_known(word.lower(), None):
            phones, _ = engine.lexicon.lookup(word.lower(), None, None, None)
        else:
            # A raw lookup of an unknown component spells out every letter.
            phones = None
        result[key], result["sources"][key] = _complete(word, key, _ipa(phones))
    return result


def _transcribe(text):
    engines = _engines()
    # Disable Misaki's inline pronunciation overrides for untrusted pasted text.
    pairs = [engine(text, preprocess=False)[1] for engine in engines]
    result = []
    for i, (us, uk) in enumerate(zip(*pairs, strict=True)):
        if us.text != uk.text:
            raise ValueError("unaligned dialect tokens")
        token = {"text": us.text, "space": us.whitespace, "tag": us.tag, "sources": {}}
        punct = not any(c.isalnum() for c in us.text)
        token["punct"] = punct
        parts = _split_identifier(us.text)
        if parts:
            token["parts"] = [_component(part, engines) for part in parts]
        read_tag = _read_tag(pairs[0], i) if us.text.lower() == "read" else None
        for key, tk, engine in zip(("us", "uk"), (us, uk), engines):
            phones = tk.phonemes
            if read_tag:
                phones, _ = engine.lexicon.lookup("read", read_tag, None, None)
                token["tag"] = read_tag
            if punct:
                token[key] = us.text
            elif parts and all(part[key] for part in token["parts"]):
                token[key] = " ".join(part[key] for part in token["parts"])
                sources = dict.fromkeys(part["sources"][key] for part in token["parts"])
                token["sources"][key] = " + ".join(sources)
            else:
                token[key], token["sources"][key] = _complete(us.text, key, _ipa(phones))
        result.append(token)
    return result


def transcribe(text: str) -> list[dict]:
    if len(text) > 6000 or not re.search("[a-zA-Z]", text):
        raise ValueError("请输入英文，或先将中文译成英文（最多 6000 字）。")
    text = " ".join(text.split())
    with _lock:
        try:
            return _transcribe(text)
        except (ImportError, OSError) as exc:
            raise Unavailable("请按 README 安装 Misaki 和 en_core_web_sm，仍可使用美式词典。") from exc
        except (ValueError, KeyError, IndexError, AssertionError, RuntimeError, TypeError) as exc:
            raise Unavailable("当前文本无法转写，请尝试缩短句子或移除特殊符号。") from exc
