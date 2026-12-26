"""Possible connected-speech readings, not forced alignment or acoustic measurements."""
import re

from .pronunciation import cmu_readings

_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
_VOWELS = set("iɪɛæɑɔʊuʌəɚɝaeo")
_STOPS = set("ptkbdɡ")
# Restrict flapping to a stressed nucleus followed immediately by an
# alveolar stop and an unstressed vowel in the dictionary transcription.
_FLAP = re.compile(r"ˈ[^iɪɛæɑɔʊuʌəɚɝaeoˈˌ]*[iɪɛæɑɔʊuʌəɚɝaeo]+([td])(?=[iɪɛæɑɔʊuʌəɚɝaeo])")
_WEAK = {
    "can": ("kæn", "kən"), "at": ("æt", "ət"), "a": ("eɪ", "ə"),
    "an": ("æn", "ən"), "and": ("ænd", "ənd"), "for": ("fɔɹ", "fɚ"),
    "to": ("tu", "tə"), "of": ("ʌv", "əv"), "was": ("wʌz", "wəz"),
    "are": ("ɑɹ", "ɚ"), "from": ("fɹʌm", "fɹəm"), "the": ("ði", "ðə"),
    "but": ("bʌt", "bət"), "as": ("æz", "əz"), "them": ("ðɛm", "ðəm"),
}
_FUNCTION = set("i we he she they you it his her our their my your this that is am be do did have will would should could in on with or by".split()) | _WEAK.keys()


def analyze(text):
    if not isinstance(text, str) or len(text) > 600:
        raise ValueError("每次最多分析 600 个字符")
    matches = list(_WORD.finditer(text))
    if not matches or len(matches) > 45:
        raise ValueError("请选择 1 至 45 个英文单词")
    words, cues = [], []
    for match in matches:
        key = match[0].lower().replace("’", "'")
        readings = cmu_readings(key)
        offset = len(text[:match.start()].encode("utf-16-le")) // 2
        words.append(dict(text=match[0], offset=offset, key=key, ipa=readings[0]["ipa"] if readings else "",
                          readings=[r["ipa"] for r in readings]))

    def cue(kind, index, title, hint, tip, count=1):
        cues.append(dict(kind=kind, index=index, count=count, title=title, hint=hint, tip=tip,
                         phrase=text[matches[index].start():matches[index+count-1].end()]))

    def adjacent(i):
        return i+1 < len(words) and not text[matches[i].end():matches[i+1].start()].strip()

    for i, w in enumerate(words):
        key = w["key"]
        if key not in _WEAK or not adjacent(i):
            continue
        strong, weak = _WEAK[key]
        if key in ("the", "to") and words[i+1]["ipa"].lstrip("ˈˌ")[:1] in _VOWELS:
            continue
        w["ipa"] = weak
        cue("弱读", i, f"/{strong}/  →  /{weak}/",
            f"如果 {w['text']} 不承担强调，可以把元音读得轻而短。强调或对比时可用强读。",
            f"先单独读 {w['text']}，再连着 {words[i+1]['text']} 读，比较音色与时长。")

    for i, w in enumerate(words[:-1]):
        if not adjacent(i) or not w["ipa"]:
            continue
        right = words[i+1]["ipa"].lstrip("ˈˌ")
        if right[:1] not in _VOWELS:
            continue
        end = w["ipa"][-1]
        glide = {"u": "w", "ʊ": "w", "i": "j", "ɪ": "j"}.get(end)
        if end in _VOWELS and not glide:
            continue
        cue("连读", i, f"/{w['ipa']}‿{glide or ''}{right}/",
            f"元音相接时，过渡中可能听到很轻的 /{glide}/ 滑音。" if glide else
            "前一个词以辅音结尾，后一个词以元音开头。没有停顿时，可以把它们连起来读。",
            "先分词读一次，再连贯地读两个词。不要额外增加一个音节。", 2)

    focus = next((i for i in reversed(range(len(words))) if words[i]["key"] not in _FUNCTION), len(words)-1)
    weak_indices = {c["index"] for c in cues if c["kind"] == "弱读"}
    for i, word in enumerate(words):
        word["beat"] = ("focus" if i == focus else "weak" if i in weak_indices
                        else "light" if word["key"] in _FUNCTION else "strong")
    cue("句子重音", focus, words[focus]["text"],
        "在中性语境中，可以把这个词作为信息焦点。要表达对比时，重音也可以移到别处。",
        "试着改变一个词的突出程度，听听句子强调的内容有什么不同。")

    for i, w in enumerate(words):
        ipa = w["ipa"]
        if not ipa:
            continue
        flap = _FLAP.search(ipa)
        if flap:
            pos = flap.start(1)
            cue("美式闪音", i, f"/{ipa}/  →  [{ipa[:pos]}ɾ{ipa[pos+1:]}]",
                "美式口语中，重读元音之后、非重读元音之前的 /t/ 或 /d/ 可能变成一次很短的舌尖轻触。",
                "舌尖在上齿龈轻点一下，立即进入后面的元音。慢读时也可以保留原音。")
        if not adjacent(i):
            continue
        right = words[i+1]["ipa"].lstrip("ˈˌ")
        if not right:
            continue
        final, initial = ipa[-1], right[0]
        if final in "td" and initial == "j":
            merged = "tʃ" if final == "t" else "dʒ"
            cue("同化", i, f"/{final}/ + /j/  →  [{merged}]",
                "在连贯口语中，前一个词的尾音和后面的 /j/ 可能合成一个塞擦音。",
                "先把两个词分开读，再缩短间隔，试着让两处动作合成一次。", 2)
        elif final == "n" and initial in "pbm":
            cue("同化", i, "/n/  →  [m]", "后面紧跟双唇音时，前面的鼻音可能提前合唇。",
                "比较分读和连读，试试在鼻音还没结束时就合起双唇。", 2)
        if final in _STOPS and initial in _STOPS:
            cue("失爆", i, f"/{final}/  →  [{final}̚]",
                "两个塞音相邻时，第一个可能只有闭塞动作，听不到单独的爆破声。",
                "先做出前一个音的闭塞，再转到后一个音。中间不要补元音。", 2)
        if (len(ipa) > 1 and final in "td" and ipa[-2] in "snlfkʃ"
                and initial in "pbtdkɡfvsʃθmn" and initial != final):
            cue("省音", i, f"/{ipa[-2:]}/  →  [{ipa[-2]}]",
                "辅音群末尾的 /t/ 或 /d/ 在下一个辅音前可能省去，尤其在较快的语流中。",
                "先清楚读出完整辅音群，再加快语速。保留词义清晰度，不必刻意吞音。", 2)

    # Put one example of each phenomenon first.
    seen = set()
    first, rest = [], []
    for item in cues:
        (rest if item["kind"] in seen else first).append(item)
        seen.add(item["kind"])
    return dict(words=words, cues=first+rest)
