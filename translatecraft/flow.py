"""Possible connected-speech readings, thought groups, and focus suggestions.

All outputs here are rule-based teaching inferences ("possible readings"),
never forced alignment or acoustic phoneme measurements.
"""
from __future__ import annotations

import re

from .pronunciation import cmu_readings

_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
_VOWELS = set("iɪɛæɑɔʊuʌəɚɝaeo")
_FRONT_GLIDE = set("iɪ")
_BACK_GLIDE = set("uʊ")
_STOPS = set("ptkbdɡ")
_VOICELESS_OBSTRUENTS = set("ptkfθsʃ")
_CONSONANTS = set("pbtdkɡfvθðszʃʒhtʃdʒmnŋlɹjw")

# Restrict word-internal flapping to stressed nucleus + alveolar stop + unstressed vowel.
_FLAP = re.compile(r"ˈ[^iɪɛæɑɔʊuʌəɚɝaeoˈˌ]*[iɪɛæɑɔʊuʌəɚɝaeo]+([td])(?=[iɪɛæɑɔʊuʌəɚɝaeo])")
_NASAL_PLOSION = re.compile(r"([td])(?:ə)?n$")
_LATERAL_PLOSION = re.compile(r"([td])(?:ə)?l$")

_WEAK_MODAL_AUX = {
    "can": ("kæn", "kən"), "was": ("wʌz", "wəz"), "are": ("ɑɹ", "ɚ"),
    "could": ("kʊd", "kəd"), "would": ("wʊd", "wəd"), "should": ("ʃʊd", "ʃəd"),
    "were": ("wɝ", "wɚ"), "have": ("hæv", "həv"), "has": ("hæz", "həz"),
    "had": ("hæd", "həd"), "do": ("du", "də"), "does": ("dʌz", "dəz"),
    "must": ("mʌst", "məst"),
}
_WEAK_PREP = {
    "at": ("æt", "ət"), "for": ("fɔɹ", "fɚ"), "to": ("tu", "tə"),
    "of": ("ʌv", "əv"), "from": ("fɹʌm", "fɹəm"),
}
_WEAK_ART_CONJ = {
    "a": ("eɪ", "ə"), "an": ("æn", "ən"), "and": ("ænd", "ənd"),
    "the": ("ði", "ðə"), "but": ("bʌt", "bət"), "as": ("æz", "əz"),
    "than": ("ðæn", "ðən"), "that": ("ðæt", "ðət"),
}
_WEAK_PRONOUN = {
    "them": ("ðɛm", "ðəm"), "him": ("hɪm", "ɪm"), "her": ("hɝ", "ɚ"),
    "his": ("hɪz", "ɪz"), "us": ("ʌs", "əs"),
}
_WEAK = {**_WEAK_MODAL_AUX, **_WEAK_PREP, **_WEAK_ART_CONJ, **_WEAK_PRONOUN}

_CORE_WEAK_LEGACY = {
    "can", "at", "a", "an", "and", "for", "to", "of", "was", "are", "from", "the", "but", "as", "them"
}

_FUNCTION = (
    set("i we he she they you it his her our their my your this that these those is am be do did have will would should could might may in on with or by not so if when while because although though since until unless where who what which whose how".split())
    | _WEAK.keys()
)

# Common non-verb destinations/determiners after "going to" where "gonna" is ungrammatical.
_GOING_TO_BLOCK = set(
    "the a an my your his her our their this that these those some any every each one two three "
    "school work home bed class church town city market office hospital prison college university "
    "london paris china tokyo beijing shanghai europe america japan germany france "
    "hell heaven sleep lunch dinner breakfast jail court camp".split()
)
# Common base verbs allowed after "going to" / "want to" for colloquial reduction notes.
_COMMON_BASE_VERBS = set(
    "be have do say get make go know take see come think look want give use find tell ask work "
    "seem feel try leave call keep let begin help talk turn start show hear play run move live "
    "believe hold bring happen write provide sit stand lose pay meet include continue set learn "
    "change lead understand watch follow stop create speak read allow add spend grow open walk "
    "win offer remember love consider appear buy wait serve die send expect build stay fall "
    "cut reach kill remain check test fix push pull ship deploy run merge build finish eat drink "
    "sleep study practice review retry restart close save".split()
)

_SYNCOPE_WORDS = {
    "camera": ("ˈkæmɚə", "ˈkæmɹə"),
    "chocolate": ("ˈtʃɑkələt", "ˈtʃɑklət"),
    "different": ("ˈdɪfɚənt", "ˈdɪfɹənt"),
    "every": ("ˈɛvɚi", "ˈɛvɹi"),
    "family": ("ˈfæməli", "ˈfæmli"),
    "memory": ("ˈmɛmɚi", "ˈmɛmɹi"),
    "probably": ("ˈpɹɑbəbli", "ˈpɹɑbli"),
    "interesting": ("ˈɪntɚəstɪŋ", "ˈɪntɹəstɪŋ"),
    "comfortable": ("ˈkʌmfɚtəbəl", "ˈkʌmftɚbəl"),
    "vegetable": ("ˈvɛdʒətəbəl", "ˈvɛdʒtəbəl"),
    "several": ("ˈsɛvɚəl", "ˈsɛvɹəl"),
    "general": ("ˈdʒɛnɚəl", "ˈdʒɛnɹəl"),
    "separate": ("ˈsɛpɚət", "ˈsɛpɹət"),
    "favorite": ("ˈfeɪvɚət", "ˈfeɪvɹət"),
    "business": ("ˈbɪzɪnəs", "ˈbɪznəs"),
}

_PHRASAL_PARTICLES = {"up", "down", "out", "off", "in", "on", "away", "back", "over"}
_PHRASAL_VERBS = {"pick", "put", "turn", "check", "figure", "set", "take", "give", "bring", "look", "work", "find", "clean", "shut", "open", "close", "wake", "fill", "write", "carry", "break", "call"}
_STRESS_SHIFT_LEFT = {"thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "chinese", "japanese", "afternoon", "unknown", "online", "upstairs", "downstairs", "outside", "inside", "overnight", "overseas", "northeast", "southwest"}
_WH_WORDS = {"what", "where", "when", "why", "who", "whom", "whose", "which", "how"}
_YN_AUX = {"can", "could", "will", "would", "shall", "should", "do", "does", "did", "is", "are", "am", "was", "were", "have", "has", "had", "may", "might", "must"}
_CLAUSE_CONJ = {"because", "although", "though", "however", "while", "unless", "whereas", "before", "after", "when", "if", "since", "until", "but"}
_TAG_AUX = {"isn't", "aren't", "wasn't", "weren't", "don't", "doesn't", "didn't", "can't", "won't", "wouldn't", "shouldn't", "haven't", "hasn't", "hadn't", "is", "are", "do", "does", "did", "can", "will", "would", "have", "has"}

_MONEY_FOCUS = {
    0: "强调「不是我说的」——可能是别人说的，而非我。",
    1: "强调「我确实没说」——强烈否认曾说过这句话。",
    2: "强调「我没亲口说」——也许我只是暗示、写下来或默许了。",
    3: "强调「不是他偷的」——我说的拿钱人是另一个人。",
    4: "强调「不是偷的」——他可能只是借走、拿错或代管了钱。",
    5: "强调「不是那笔特定的钱」——可能涉及别的钱。",
    6: "中性焦点，或强调「偷的不是钱」——他偷的可能是别的东西。",
}

CATEGORIES = [
    {"key": "reduction", "label": "弱读与音节缩减"},
    {"key": "linking", "label": "连读"},
    {"key": "consonant", "label": "辅音变化"},
    {"key": "assimilation_elision", "label": "同化与省音"},
    {"key": "rhythm_stress", "label": "节奏与重音"},
    {"key": "intonation", "label": "语调与语气"},
]

RULE_CATALOG = [
    # 1. 弱读与音节缩减 (7)
    {"id": "reduction.weak_modal_aux", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "弱读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 90,
     "name": "助动词与情态动词弱读", "positiveExample": "I can meet you (/kən/)", "counterExample": "Yes, I can. (/kæn/ 句尾须强读)",
     "exception": "句尾、停顿前、否定形式或承担强调对比时恢复强读。"},
    {"id": "reduction.weak_prep", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "弱读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 82,
     "name": "介词弱读", "positiveExample": "at the station (/ət/), for you (/fɚ/)", "counterExample": "What are you looking at? (/æt/ 句尾强读)",
     "exception": "悬空在句尾、停顿前或对比强调时不用弱读；to 在元音前保留圆唇过渡。"},
    {"id": "reduction.weak_article_conj", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "弱读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 78,
     "name": "冠词与连词弱读", "positiveExample": "the station (/ðə/), black and white (/ənd/)", "counterExample": "the apple (/ði/ 元音前不读 /ðə/)",
     "exception": "the 在元音开头词前通常读 /ði/；对比强调时用强读。"},
    {"id": "reduction.weak_pronoun", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "弱读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 68,
     "name": "非句首代词弱读与轻 /h/", "positiveExample": "tell him (/tɛl ɪm/), ask her (/æsk ɚ/)", "counterExample": "Him? I asked him, not her. (句首或对比保留 /h/)",
     "exception": "位于句首、停顿后或对比强调时保留完整 /h/ 与重读元音。"},
    {"id": "reduction.going_to_verb", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "缩约",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 86,
     "name": "going to + 动词原形的口语缩约", "positiveExample": "I'm going to leave. (口语可读 gonna)", "counterExample": "I'm going to school. (to 表去向，不可读 gonna)",
     "exception": "仅限将来助动词 going to + 动词原形；介词 to + 地点名词绝对不可缩约。"},
    {"id": "reduction.want_to_verb", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "缩约",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 80,
     "name": "want to + 动词原形的口语缩约", "positiveExample": "I want to try. (自然口语常简化为 wanna)", "counterExample": "He wants to go. (三单 wants to 不读 wanna)",
     "exception": "仅限 want to + 动词原形（非三单 wants to），正式朗读可完整读出 /t/。"},
    {"id": "reduction.medial_syncope", "categoryKey": "reduction", "category": "弱读与音节缩减", "kind": "弱读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 72,
     "name": "词中弱元音省略（音节缩减）", "positiveExample": "different (/ˈdɪfɹənt/), every (/ˈɛvɹi/)", "counterExample": "慢速清晰分读时可保留原弱元音音节",
     "exception": "并非强制吞音；极慢语速或强调拼写时可保留完整音节。"},

    # 2. 连读 (6 detectable + 1 teaching-only)
    {"id": "linking.cv_catenation", "categoryKey": "linking", "category": "连读", "kind": "连读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 92,
     "name": "辅音 + 元音连读", "positiveExample": "pick it up (/pɪk‿ɪt‿ʌp/)", "counterExample": "Yes, I can. (逗号停顿阻断连读)",
     "exception": "标点停顿、意群边界或刻意强调后词开头时不强行连读。"},
    {"id": "linking.glide_j", "categoryKey": "linking", "category": "连读", "kind": "连读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 85,
     "name": "前高元音 + 元音的轻 /j/ 滑音", "positiveExample": "the apple (/ði‿jæpəl/), I am (/aɪ‿jæm/)", "counterExample": "不需刻意重读出独立的 y 辅音",
     "exception": "有明显停顿或喉塞隔离时不产生滑音。"},
    {"id": "linking.glide_w", "categoryKey": "linking", "category": "连读", "kind": "连读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 88,
     "name": "后圆元音 + 元音的轻 /w/ 滑音", "positiveExample": "you at (/ju‿wət/), go out (/ɡoʊ‿waʊt/)", "counterExample": "切勿把滑音读成重读的 /w/ 音节",
     "exception": "意群停顿处不连读。"},
    {"id": "linking.geminate", "categoryKey": "linking", "category": "连读", "kind": "连音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 84,
     "name": "相同辅音相邻合读（叠音延长）", "positiveExample": "black cat (/blækːæt/), good day (/ɡʊdːeɪ/)", "counterExample": "不要在中间补元音读成两下爆破",
     "exception": "塞擦音如 orange juice 需各自保持起音释放，不合并成单音。"},
    {"id": "linking.r_link", "categoryKey": "linking", "category": "连读", "kind": "连读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 81,
     "name": "词尾 r 音连读（Linking /ɹ/）", "positiveExample": "far away (/fɑɹ‿əweɪ/), for a (/fɚ‿ə/)", "counterExample": "far from (后接辅音，英式不发词尾 /ɹ/)",
     "exception": "停顿后不连读；非卷舌英音仅在后接元音时才发词尾 /ɹ/。"},
    {"id": "linking.to_before_vowel", "categoryKey": "linking", "category": "连读", "kind": "连读",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 74,
     "name": "to 在元音前保留圆唇滑音", "positiveExample": "to open (/tu‿woʊpən/), to eat (/tu‿wit/)", "counterExample": "to practice (/tə/ 辅音前才弱读成央元音)",
     "exception": "后接辅音时通常弱读为 /tə/。"},
    {"id": "linking.intrusive_r", "categoryKey": "linking", "category": "连读", "kind": "连读",
     "locales": ["en-GB"], "detectable": False, "priority": 40,
     "name": "英式增音 /ɹ/（教学认知项）", "positiveExample": "idea of (部分非卷舌英音过渡可能出现轻 [ɹ])", "counterExample": "美式卷舌口音与规范慢读一般不加增音 /ɹ/",
     "exception": "仅作听力辨识知识，不要求主动模仿，不作自动检测。"},

    # 3. 辅音变化 (6)
    {"id": "consonant.flap_internal", "categoryKey": "consonant", "category": "辅音变化", "kind": "美式闪音",
     "locales": ["en-US"], "detectable": True, "priority": 89,
     "name": "词内美式闪音 [ɾ]", "positiveExample": "water (/ˈwɔtɚ/ → [ˈwɔɾɚ]), better", "counterExample": "attack (后接重读元音不闪化); 英式通常保留清晰 /t/",
     "exception": "仅适用美式口语；/t, d/ 后接重读元音或切到英式朗读时不触发。"},
    {"id": "consonant.flap_cross_word", "categoryKey": "consonant", "category": "辅音变化", "kind": "美式闪音",
     "locales": ["en-US"], "detectable": True, "priority": 83,
     "name": "跨词美式闪音 [ɾ]", "positiveExample": "at eight, put it, lot of (连贯美式常闪化)", "counterExample": "at, eight (停顿阻断); 英式常保留 /t/",
     "exception": "仅适用美式连贯语流；停顿处或英式口音中不触发。"},
    {"id": "consonant.unreleased_stop", "categoryKey": "consonant", "category": "辅音变化", "kind": "失爆",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 87,
     "name": "塞音相邻失爆（不完全爆破）", "positiveExample": "Black coffee ([k̚]), good time ([d̚])", "counterExample": "Black, coffee (停顿阻断失爆)",
     "exception": "有明显标点停顿或缓慢分读时可各自释放。"},
    {"id": "consonant.nasal_plosion", "categoryKey": "consonant", "category": "辅音变化", "kind": "爆破",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 75,
     "name": "鼻腔爆破（/t, d/ + /n/）", "positiveExample": "button, didn't, good night", "counterExample": "不要在 /t/ 和 /n/ 之间插明显的“特”音",
     "exception": "慢速逐字清晰读时可释放口腔爆破。"},
    {"id": "consonant.lateral_plosion", "categoryKey": "consonant", "category": "辅音变化", "kind": "爆破",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 74,
     "name": "舌侧爆破（/t, d/ + /l/）", "positiveExample": "little, bottle, at least, bad luck", "counterExample": "舌尖不必离开齿龈另起元音",
     "exception": "跨词存在停顿时不发生舌侧连贯爆破。"},
    {"id": "consonant.dark_l_coda", "categoryKey": "consonant", "category": "辅音变化", "kind": "辅音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 64,
     "name": "音节尾暗 L [ɫ]", "positiveExample": "table, feel, small, will", "counterExample": "light (词首元音前为清晰 /l/)",
     "exception": "后紧跟元音连读时（如 feel it）尾 /l/ 会转为较清晰的亮 /l/。"},

    # 4. 同化与省音 (6)
    {"id": "assimilation.yod_coalescence", "categoryKey": "assimilation_elision", "category": "同化与省音", "kind": "同化",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 89,
     "name": "腭化同化（/t, d, s, z/ + /j/）", "positiveExample": "Did you ([dʒ]), meet you ([tʃ]), miss you ([ʃ])", "counterExample": "Did, you? (停顿阻断同化)",
     "exception": "正式慢速分读或中间有停顿时可分开清晰读出。"},
    {"id": "assimilation.bilabial_n", "categoryKey": "assimilation_elision", "category": "同化与省音", "kind": "同化",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 84,
     "name": "双唇同化（/n/ → [m]）", "positiveExample": "Ten bikes, can meet, in public", "counterExample": "Ten, bikes (停顿处不发生同化)",
     "exception": "仅为自然语速下的协同发音倾向，不是必须改读。"},
    {"id": "assimilation.velar_n", "categoryKey": "assimilation_elision", "category": "同化与省音", "kind": "同化",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 79,
     "name": "软腭同化（/n/ → [ŋ]）", "positiveExample": "in case, can go, one cup", "counterExample": "in, case (停顿阻断)",
     "exception": "缓慢清晰分读时保持舌尖鼻音 /n/。"},
    {"id": "assimilation.regressive_voicing", "categoryKey": "assimilation_elision", "category": "同化与省音", "kind": "同化",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 83,
     "name": "逆向清化同化（have to / used to）", "positiveExample": "have to (/hæf tə/), used to (/jus tə/)", "counterExample": "I have two books. (实义动词 have 保留浊音 /v/)",
     "exception": "仅限半助动词搭配 have to / has to / used to，不适用于实义动词 have。"},
    {"id": "elision.cluster_td", "categoryKey": "assimilation_elision", "category": "同化与省音", "kind": "省音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 86,
     "name": "辅音群尾 /t, d/ 省音", "positiveExample": "last night, next week, left last", "counterExample": "last evening (后接元音不省音，反而连读)",
     "exception": "后接元音、位于句尾停顿或需要区分过去时态清晰度时保留 /t, d/。"},
    {"id": "elision.of_v", "categoryKey": "assimilation_elision", "category": "同化与省音", "kind": "省音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 76,
     "name": "of 在辅音前的轻化省 /v/", "positiveExample": "a lot of time, copy of the report", "counterExample": "a lot of apples (元音前保留 /v/ 并连读)",
     "exception": "后接元音或句尾重读时保留 /v/。"},

    # 5. 节奏与重音 (6)
    {"id": "rhythm.default_focus", "categoryKey": "rhythm_stress", "category": "节奏与重音", "kind": "句子重音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 91,
     "name": "中性信息焦点", "positiveExample": "I can meet you at the STATION.", "counterExample": "对比场景下焦点可前移到任意词",
     "exception": "如果末实词为重复已知信息，自然焦点可能前移。"},
    {"id": "rhythm.contrastive_focus", "categoryKey": "rhythm_stress", "category": "节奏与重音", "kind": "句子重音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 98,
     "name": "对比信息焦点（可交互切换）", "positiveExample": "I didn't say HE stole the money.", "counterExample": "中性无对比语境通常落回末实词",
     "exception": "语音合成引擎不会随焦点自动改重音，需由学习者模仿提示主动加重。"},
    {"id": "rhythm.thought_group", "categoryKey": "rhythm_stress", "category": "节奏与重音", "kind": "意群",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 88,
     "name": "意群切分与自然停顿", "positiveExample": "When the server restarts, │ clients retry automatically.", "counterExample": "不要在冠词/介词和名词之间强行断气",
     "exception": "极短句可一口气读完，不必生硬停顿。"},
    {"id": "rhythm.stress_timed", "categoryKey": "rhythm_stress", "category": "节奏与重音", "kind": "节奏",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 70,
     "name": "重音等时与功能词压缩", "positiveExample": "We have a LOT of TIME to PRACtice.", "counterExample": "避免像节拍器一样给每个词相同重音",
     "exception": "列举或逐字强调时节奏会放缓变均。"},
    {"id": "rhythm.phrasal_particle", "categoryKey": "rhythm_stress", "category": "节奏与重音", "kind": "重音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 82,
     "name": "短语动词小品词重读", "positiveExample": "Pick it UP and put it ON the table.", "counterExample": "代词宾语 it/them 通常轻读，不抢小品词重音",
     "exception": "当刻意对比代词宾语时重音才会移到代词。"},
    {"id": "rhythm.stress_shift", "categoryKey": "rhythm_stress", "category": "节奏与重音", "kind": "重音",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 80,
     "name": "重音冲突前移（Thirteen-Men Rule）", "positiveExample": "FOURteen YEARS, CHI-nese FOOD, AFternoon TEA", "counterExample": "She is fourTEEN. (句尾无冲突时保持后重)",
     "exception": "仅当后词首音节重读导致双强音相撞时发生前移。"},

    # 6. 语调与语气 (5 detectable + 1 teaching-only)
    {"id": "intonation.statement_fall", "categoryKey": "intonation", "category": "语调与语气", "kind": "语调",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 62,
     "name": "陈述句句末降调 ↘", "positiveExample": "I can meet you at the station. ↘", "counterExample": "表达犹豫或核实确认时句末可略微上扬",
     "exception": "反问、未完待续或口语确认语气可能不降。"},
    {"id": "intonation.yes_no_rise", "categoryKey": "intonation", "category": "语调与语气", "kind": "语调",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 85,
     "name": "一般疑问句句末升调 ↗", "positiveExample": "Did you see the moon? ↗", "counterExample": "Where did you go? ↘ (特殊疑问句通常用降调)",
     "exception": "带不耐烦或强烈预期答案的一般疑问句也可能读降调。"},
    {"id": "intonation.wh_question_fall", "categoryKey": "intonation", "category": "语调与语气", "kind": "语调",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 85,
     "name": "特殊疑问句降调 ↘", "positiveExample": "Where is the station? ↘", "counterExample": "Where did you say? ↗ (没听清请对方重复时用升调)",
     "exception": "请求重复（echo question）或格外亲切寒暄时可改升调。"},
    {"id": "intonation.list_or_continuation", "categoryKey": "intonation", "category": "语调与语气", "kind": "语调",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 81,
     "name": "非末意群延续升调 ↗", "positiveExample": "When the server restarts ↗, clients retry automatically ↘.", "counterExample": "句末结束意群通常回落降调 ↘",
     "exception": "独立长分句有时也可用平调或微降停顿。"},
    {"id": "intonation.choice_or_tag", "categoryKey": "intonation", "category": "语调与语气", "kind": "语调",
     "locales": ["en-US", "en-GB"], "detectable": True, "priority": 86,
     "name": "选择疑问句（先升后降）与反意疑问句", "positiveExample": "Would you prefer coffee ↗ or tea ↘?", "counterExample": "It's ready, isn't it? (降调=确认，升调=真不确定)",
     "exception": "若把 coffee or tea 当作整体询问“要喝点什么吗”，句末可整体升调。"},
    {"id": "intonation.sarcasm_implicature", "categoryKey": "intonation", "category": "语调与语气", "kind": "语调",
     "locales": ["en-US", "en-GB"], "detectable": False, "priority": 40,
     "name": "降升调 ↘↗（委婉保留/弦外之音，教学项）", "positiveExample": "It's interesting ↘↗ (言下之意：但还有问题)", "counterExample": "单纯陈述事实用直接降调 ↘",
     "exception": "高度依赖对话语境与说话人态度，系统不做自动推测。"},
]

_RULE_BY_ID = {r["id"]: r for r in RULE_CATALOG}
_CATALOG_DETECTABLE = sum(1 for r in RULE_CATALOG if r["detectable"])
_CATALOG_TEACHING_ONLY = sum(1 for r in RULE_CATALOG if not r["detectable"])


def catalog() -> dict:
    return {
        "categories": CATEGORIES,
        "rules": RULE_CATALOG,
        "summary": {
            "catalogTotal": len(RULE_CATALOG),
            "detectableCatalogCount": _CATALOG_DETECTABLE,
            "teachingOnlyCount": _CATALOG_TEACHING_ONLY,
        },
    }


def _segment_thought_groups(text: str, words: list[dict], matches: list[re.Match]) -> list[dict]:
    if not words:
        return []
    breaks: list[tuple[int, str]] = []
    for i in range(len(words) - 1):
        gap = text[matches[i].end():matches[i + 1].start()]
        if any(p in gap for p in ".!?;:"):
            breaks.append((i + 1, "句末或分号停顿"))
        elif "," in gap or "—" in gap or "--" in gap:
            breaks.append((i + 1, "逗号/破折号意群边界"))

    # If no punctuation breaks on a longer sentence (>= 8 words), consider clause conjunction boundary.
    if not breaks and len(words) >= 8:
        for i in range(3, len(words) - 3):
            if words[i]["key"] in _CLAUSE_CONJ:
                breaks.append((i, f"从句引导词 {words[i]['text']} 前"))
                break

    boundaries = [0] + [b[0] for b in breaks] + [len(words)]
    reasons = [b[1] for b in breaks] + ["句尾收束"]
    trimmed = text.strip()
    is_question = trimmed.endswith("?")
    first_key = words[0]["key"]
    has_or_choice = is_question and any(w["key"] == "or" for w in words[1:-1])

    groups = []
    for idx in range(len(boundaries) - 1):
        start, end = boundaries[idx], boundaries[idx + 1]
        if start >= end:
            continue
        is_last = idx == len(boundaries) - 2
        span_end = matches[end - 1].end()
        if span_end < len(text) and text[span_end] in ",.!?;:":
            span_end += 1
        span_text = text[matches[start].start():span_end].strip()
        if not is_last:
            tone = "↗"
        elif has_or_choice:
            tone = "↗ / ↘"
        elif is_question:
            tone = "↘" if first_key in _WH_WORDS else "↗"
        else:
            tone = "↘"
        groups.append({
            "index": len(groups),
            "start": start,
            "end": end,
            "text": span_text,
            "boundaryReason": reasons[idx],
            "tone": tone,
        })
    return groups


def _focus_explanation(words: list[dict], focus_index: int, default_focus: int) -> str:
    keys = [w["key"] for w in words]
    if keys == ["i", "didn't", "say", "he", "stole", "the", "money"] and focus_index in _MONEY_FOCUS:
        return _MONEY_FOCUS[focus_index]
    word = words[focus_index]["text"]
    if focus_index == default_focus:
        return f"当前为中性默认焦点「{word}」：陈述核心新信息时突出该词重音与音高；点击句中其他词可观察对比重音如何改变语意侧重。"
    return f"已将对比焦点移至「{word}」：朗读时提高该词音高、拉长重读音节并减弱其余词的突出度，用于强调或反驳「{word}」这一信息点。"


def analyze(text, *, lang: str = "en-US", focus: int | None = None):
    if not isinstance(text, str) or len(text) > 600:
        raise ValueError("每次最多分析 600 个字符")
    if lang not in ("en-US", "en-GB"):
        raise ValueError("口音参数仅支持 en-US 或 en-GB")
    matches = list(_WORD.finditer(text))
    if not matches or len(matches) > 45:
        raise ValueError("请选择 1 至 45 个英文单词")
    if focus is not None:
        if type(focus) is not int or not 0 <= focus < len(matches):
            raise ValueError("无效的焦点词索引")

    words, cues = [], []
    for match in matches:
        key = match[0].lower().replace("’", "'")
        readings = cmu_readings(key)
        offset = len(text[:match.start()].encode("utf-16-le")) // 2
        words.append(dict(
            text=match[0], offset=offset, key=key,
            ipa=readings[0]["ipa"] if readings else "",
            readings=[r["ipa"] for r in readings],
        ))

    default_focus = next((i for i in reversed(range(len(words))) if words[i]["key"] not in _FUNCTION), len(words) - 1)
    active_focus = default_focus if focus is None else focus
    focus_changed = active_focus != default_focus

    def cue(rule_id: str, index: int, title: str, hint: str, tip: str, count: int = 1,
            *, reason: str | None = None, kind_override: str | None = None, priority_bonus: int = 0):
        meta = _RULE_BY_ID[rule_id]
        cues.append(dict(
            kind=kind_override or meta["kind"],
            ruleId=rule_id,
            category=meta["category"],
            categoryKey=meta["categoryKey"],
            locales=meta["locales"],
            detectable=True,
            evidence="rule-inference",
            priority=meta["priority"] + priority_bonus,
            index=index,
            count=count,
            title=title,
            hint=hint,
            tip=tip,
            reason=reason or hint,
            exception=meta["exception"],
            positiveExample=meta["positiveExample"],
            counterExample=meta["counterExample"],
            action=tip,
            phrase=text[matches[index].start():matches[index + count - 1].end()],
        ))

    def adjacent(i: int) -> bool:
        return i + 1 < len(words) and not text[matches[i].end():matches[i + 1].start()].strip()

    def clause_initial(i: int) -> bool:
        if i == 0:
            return True
        gap = text[matches[i - 1].end():matches[i].start()]
        return bool(gap.strip())

    # 1. Weak forms & reductions (never weak-reduce the user-focused word!)
    weak_indices: set[int] = set()
    for i, w in enumerate(words):
        key = w["key"]
        if key in _SYNCOPE_WORDS and w["ipa"]:
            full_ipa, reduced_ipa = _SYNCOPE_WORDS[key]
            cue("reduction.medial_syncope", i, f"/{full_ipa}/  →  /{reduced_ipa}/",
                f"{w['text']} 在自然语流中常省去中间非重读弱元音，听起来更紧凑。",
                f"先慢读完整音节，再轻带中间弱元音自然连贯读出 {w['text']}。",
                reason=f"常见词中非重读央元音（{w['text']}）在自然语速下容易缩减。")
        if key not in _WEAK or not adjacent(i):
            continue
        if focus_changed and i == active_focus:
            continue
        if key in _WEAK_PRONOUN and key != "them" and clause_initial(i):
            continue
        strong, weak = _WEAK[key]
        next_ipa = words[i + 1]["ipa"].lstrip("ˈˌ")
        if key in ("the", "to") and next_ipa[:1] in _VOWELS:
            if key == "the":
                w["ipa"] = "ði"
            elif key == "to":
                w["ipa"] = "tu"
                cue("linking.to_before_vowel", i, f"/tu‿w{next_ipa}/",
                    f"{w['text']} 后接元音开头词 {words[i + 1]['text']}，通常保持圆唇 /tu/ 并带轻 /w/ 过渡，不弱读为 /tə/。",
                    f"保持圆唇轻读 {w['text']}，顺滑滑入 {words[i + 1]['text']}。", 2,
                    reason="介词/不定式 to 位于元音前时保持圆唇音色，防止元音碰撞。")
            continue
        if key in _CORE_WEAK_LEGACY or key in _WEAK_MODAL_AUX or key in _WEAK_PREP or key in _WEAK_ART_CONJ or key in _WEAK_PRONOUN:
            rule_id = (
                "reduction.weak_modal_aux" if key in _WEAK_MODAL_AUX
                else "reduction.weak_prep" if key in _WEAK_PREP
                else "reduction.weak_article_conj" if key in _WEAK_ART_CONJ
                else "reduction.weak_pronoun"
            )
            w["ipa"] = weak
            weak_indices.add(i)
            bonus = 6 if key in _CORE_WEAK_LEGACY else 0
            cue(rule_id, i, f"/{strong}/  →  /{weak}/",
                f"如果 {w['text']} 不承担强调，可以把元音读得轻而短。强调或对比时可用强读。",
                f"先单独读 {w['text']}，再连着 {words[i + 1]['text']} 读，比较音色与时长。",
                reason=f"功能词 {w['text']} 位于非句尾且无停顿阻断，自然语流中可能弱读为 /{weak}/。",
                priority_bonus=bonus)

    # Contextual colloquial contractions ("going to" + base verb, "want to" + base verb)
    for i in range(len(words) - 2):
        if not (adjacent(i) and adjacent(i + 1)):
            continue
        k0, k1, k2 = words[i]["key"], words[i + 1]["key"], words[i + 2]["key"]
        if k0 == "going" and k1 == "to":
            if k2 in _COMMON_BASE_VERBS and k2 not in _GOING_TO_BLOCK:
                cue("reduction.going_to_verb", i, "going to + V  →  可能缩约 [ˈɡʌnə]",
                    f"此处 going to 后接动词原形 {words[i + 2]['text']} 表将来打算，口语中可能缩约；若是去某地（如 going to school）则不可缩约。",
                    f"先清晰读 {words[i]['text']} {words[i + 1]['text']} {words[i + 2]['text']}，再体会快速口语中的弱化节奏。", 3,
                    reason=f"结构为将来助动词 going to + 动词原形 {words[i + 2]['text']}。")
        elif k0 == "want" and k1 == "to":
            if k2 in _COMMON_BASE_VERBS and k2 not in _GOING_TO_BLOCK:
                cue("reduction.want_to_verb", i, "want to + V  →  可能弱化 [ˈwɑnə]",
                    f"want to 后接动词原形 {words[i + 2]['text']}，在非正式快语速中可能弱化 /t/。",
                    f"保持 {words[i + 2]['text']} 的重音清晰，把 want to 轻快带过。", 3,
                    reason=f"结构为 want to + 动词原形 {words[i + 2]['text']}（非三单 wants to）。")

    # 2. Linking (C+V, j/w glides, geminates, linking-r)
    for i, w in enumerate(words[:-1]):
        if not adjacent(i) or not w["ipa"]:
            continue
        right = words[i + 1]["ipa"].lstrip("ˈˌ")
        if not right:
            continue
        end = w["ipa"][-1]
        if right[0] in _VOWELS:
            if w["key"].endswith(("r", "re")) and (end == "ɹ" or end == "ɚ" or end == "ɝ"):
                cue("linking.r_link", i, f"/{w['ipa']}‿ɹ{right}/" if end != "ɹ" else f"/{w['ipa']}‿{right}/",
                    f"{w['text']} 词尾含 r 音且后接元音 {words[i + 1]['text']}，英美自然语流均可用 /ɹ/ 顺滑连读。",
                    "直接把词尾 /ɹ/ 当作后一个词的起音轻轻过渡，不要停顿。", 2,
                    reason="词尾 r 音紧接元音开头词且无停顿。")
            elif end in _FRONT_GLIDE:
                cue("linking.glide_j", i, f"/{w['ipa']}‿j{right}/",
                    "元音相接时，过渡中可能听到很轻的 /j/ 滑音。",
                    "先分词读一次，再连贯地读两个词。不要额外增加一个音节。", 2,
                    reason=f"前词以高前元音 /{end}/ 收尾，后词以元音开头，口型过渡自然带出轻 /j/。")
            elif end in _BACK_GLIDE:
                cue("linking.glide_w", i, f"/{w['ipa']}‿w{right}/",
                    "元音相接时，过渡中可能听到很轻的 /w/ 滑音。",
                    "先分词读一次，再连贯地读两个词。不要额外增加一个音节。", 2,
                    reason=f"前词以圆唇元音 /{end}/ 收尾，后词以元音开头，双唇展开时带出轻 /w/。")
            elif end not in _VOWELS:
                cue("linking.cv_catenation", i, f"/{w['ipa']}‿{right}/",
                    "前一个词以辅音结尾，后一个词以元音开头。没有停顿时，可以把它们连起来读。",
                    "先分词读一次，再连贯地读两个词。不要额外增加一个音节。", 2,
                    reason="前词尾辅音紧接后词首元音，且中间无标点停顿。")
        elif end == right[0] and end in _CONSONANTS and end not in _STOPS and not (w["ipa"].endswith(("tʃ", "dʒ")) or right.startswith(("tʃ", "dʒ"))):
            cue("linking.geminate", i, f"/{end}/ + /{end}/  →  [{end}ː]",
                f"相邻两词首尾同为 /{end}/，连贯朗读时通常合为一次稍长的持续发音，无需断开重起。",
                f"保持 /{end}/ 的口型略延长半拍后直接过渡到 {words[i + 1]['text']}，中间不补元音。", 2,
                reason=f"同音连续辅音 /{end}/ 在词边界直接相邻且无停顿。")

    # 3. Rhythm, thought groups & information focus
    for i, word in enumerate(words):
        if i == active_focus:
            word["beat"] = "focus"
        elif i in weak_indices:
            word["beat"] = "weak"
        elif word["key"] in _FUNCTION:
            word["beat"] = "light"
        else:
            word["beat"] = "strong"

    focus_expl = _focus_explanation(words, active_focus, default_focus)
    if focus_changed:
        cue("rhythm.contrastive_focus", active_focus, f"焦点 → {words[active_focus]['text']}",
            focus_expl,
            f"朗读整句时刻意提高「{words[active_focus]['text']}」的音高与力度，并把其他词压轻。",
            reason="用户手动切换了信息焦点（仅更新教学重音建议，语音引擎不会自动改重读）。",
            priority_bonus=10)
    else:
        cue("rhythm.default_focus", active_focus, words[active_focus]["text"],
            "在中性语境中，可以把这个词作为信息焦点。要表达对比时，重音也可以移到别处。",
            "试着改变一个词的突出程度，听听句子强调的内容有什么不同。",
            reason=f"中性语境下句子最后一个实词（{words[active_focus]['text']}）通常承担主要信息焦点。")

    thought_groups = _segment_thought_groups(text, words, matches)
    if len(thought_groups) >= 2:
        first_g = thought_groups[0]
        cue("rhythm.thought_group", first_g["start"],
            f"意群切分 · 共 {len(thought_groups)} 段",
            f"长句可按意群分 {len(thought_groups)} 段换气，第一段在「{first_g['text']}」后略作停顿（{first_g['boundaryReason']}）。",
            "先逐段点击意群分段循环跟读，再把整句串起来保持停顿节奏。",
            count=first_g["end"] - first_g["start"],
            reason=f"检测到 {first_g['boundaryReason']}，可将句子自然切分为 {len(thought_groups)} 个意群。")

    # Stress-timed compression cue (2+ adjacent weak/light words between strong beats)
    for i in range(1, len(words) - 2):
        if words[i - 1]["beat"] in ("strong", "focus") and words[i]["beat"] in ("weak", "light") and words[i + 1]["beat"] in ("weak", "light"):
            end_run = i + 2
            while end_run < len(words) and words[end_run]["beat"] in ("weak", "light"):
                end_run += 1
            if end_run < len(words) and words[end_run]["beat"] in ("strong", "focus"):
                cue("rhythm.stress_timed", i, "轻读功能词压缩",
                    "两个重读实词之间夹着多个功能词时，英语倾向于把中间功能词快速压缩带过，保持重音拍稳定。",
                    f"先只打拍子读前后实词 {words[i - 1]['text']} 和 {words[end_run]['text']}，再把中间功能词轻快塞进去。",
                    count=end_run - i,
                    reason="两个重读实词间存在连续非重读功能词。")
                break

    # Phrasal verb particle stress ("pick it up", "put it on")
    for i in range(len(words) - 2):
        if words[i]["key"] in _PHRASAL_VERBS and words[i + 1]["key"] in ("it", "them", "him", "her", "me", "us", "you") and words[i + 2]["key"] in _PHRASAL_PARTICLES:
            if words[i + 2]["beat"] != "focus":
                words[i + 2]["beat"] = "strong"
            cue("rhythm.phrasal_particle", i, f"{words[i]['text']} {words[i + 1]['text']} {words[i + 2]['text'].upper()}",
                f"动副短语夹代词宾语时，代词 {words[i + 1]['text']} 轻读，重音通常落在后面的小品词 {words[i + 2]['text']} 上。",
                f"把 {words[i + 1]['text']} 轻带过去，清晰重读 {words[i + 2]['text']}。", 3,
                reason="短语动词 + 代词宾语 + 副词小品词结构。")

    # Stress-clash shift ("fourteen years", "Chinese food", "afternoon tea")
    for i in range(len(words) - 1):
        if adjacent(i) and words[i]["key"] in _STRESS_SHIFT_LEFT and words[i + 1]["beat"] in ("strong", "focus"):
            next_ipa = words[i + 1]["ipa"]
            if next_ipa and (next_ipa.startswith("ˈ") or ("ˈ" not in next_ipa and len(words[i + 1]["readings"]) > 0)):
                cue("rhythm.stress_shift", i, f"{words[i]['text']} + {words[i + 1]['text']} 重音前移",
                    f"为避免相邻两个重读音节相撞，{words[i]['text']} 的主重音可能向前移到第一音节。",
                    f"先单读 {words[i]['text']}（重音偏后），再连读 {words[i]['text']} {words[i + 1]['text']} 感受重音前移。", 2,
                    reason="后词首音节重读，触发英语节奏防撞前移。")

    # 4. Consonant changes, assimilation, and elision
    for i, w in enumerate(words):
        ipa = w["ipa"]
        if not ipa:
            continue
        # Word-internal US flapping (en-US only!)
        if lang == "en-US":
            flap = _FLAP.search(ipa)
            if flap:
                pos = flap.start(1)
                cue("consonant.flap_internal", i, f"/{ipa}/  →  [{ipa[:pos]}ɾ{ipa[pos + 1:]}]",
                    "美式口语中，重读元音之后、非重读元音之前的 /t/ 或 /d/ 可能变成一次很短的舌尖轻触。",
                    "舌尖在上齿龈轻点一下，立即进入后面的元音。慢读时也可以保留原音。",
                    reason="美式口音词内重读元音 + /t, d/ + 非重读元音环境。")

        # Word-internal nasal / lateral plosion
        if _NASAL_PLOSION.search(ipa) and len(ipa) >= 3:
            cue("consonant.nasal_plosion", i, f"/{ipa}/ · 鼻腔爆破",
                f"{w['text']} 结尾的 /t, d/ 直接进入鼻音 /n/，舌尖保持贴住齿龈由鼻腔释气即可。",
                f"读 {w['text']} 结尾时舌尖不松开，让气流顺畅转入鼻音 /n/。",
                reason="词尾存在齿龈塞音 /t, d/ + 鼻音 /n/ 组合。")
        elif _LATERAL_PLOSION.search(ipa) and len(ipa) >= 3:
            cue("consonant.lateral_plosion", i, f"/{ipa}/ · 舌侧爆破",
                f"{w['text']} 结尾的 /t, d/ 直接过渡到边音 /l/，保持舌尖抵住齿龈，从舌两侧放气。",
                f"读 {w['text']} 结尾时舌尖不动，直接放开舌两侧发出 /l/。",
                reason="词尾存在齿龈塞音 /t, d/ + 边音 /l/ 组合。")

        # Coda dark L (only when not followed by linked vowel)
        next_starts_vowel = adjacent(i) and bool(words[i + 1]["ipa"].lstrip("ˈˌ")[:1] in _VOWELS)
        if ipa.endswith("l") and len(ipa) >= 2 and ipa[-2] in _VOWELS and not next_starts_vowel:
            cue("consonant.dark_l_coda", i, f"/{ipa}/ · 词尾暗 [ɫ]",
                f"{w['text']} 以元音后的 /l/ 结尾且后无元音连读，常带舌后部微抬的暗 L [ɫ] 色彩。",
                f"发 {w['text']} 结尾时同时轻抬舌后部与舌尖，不要补出多余元音。",
                reason="元音后音节尾 /l/ 且后无元音连读。")

        if not adjacent(i):
            continue
        right = words[i + 1]["ipa"].lstrip("ˈˌ")
        if not right:
            continue
        final, initial = ipa[-1], right[0]

        # Cross-word US flapping (en-US only!)
        if lang == "en-US" and final in "td" and len(ipa) >= 2 and (ipa[-2] in _VOWELS or ipa[-2] == "ɹ") and right[0] in _VOWELS:
            cue("consonant.flap_cross_word", i, f"/{final}/ + 元音  →  [ɾ]",
                f"美式连贯语流中，{w['text']} 词尾的 /{final}/ 夹在元音之间可能闪化为轻快的 [ɾ]。",
                f"把 {w['text']} {words[i + 1]['text']} 连成一拍，舌尖轻弹齿龈即刻滑入后词元音。", 2,
                reason="美式口音跨词元音间 /t, d/ 且无停顿阻断。")

        # Cross-word nasal / lateral plosion
        if final in "td" and initial == "n":
            cue("consonant.nasal_plosion", i, f"/{final}/ + /n/ · 鼻腔爆破",
                f"{w['text']} 尾音 /{final}/ 紧接 /n/，可保持舌尖接触齿龈直接转鼻腔释放。",
                f"连读 {w['text']} {words[i + 1]['text']} 时不必在中间额外喷气。", 2,
                reason="跨词 /t, d/ 紧接鼻音 /n/ 且无停顿。")
        elif final in "td" and initial == "l":
            cue("consonant.lateral_plosion", i, f"/{final}/ + /l/ · 舌侧爆破",
                f"{w['text']} 尾音 /{final}/ 紧接 /l/，舌尖可留在齿龈处直接由舌侧释气。",
                f"连读 {w['text']} {words[i + 1]['text']}，体会舌尖不动、舌侧放气。", 2,
                reason="跨词 /t, d/ 紧接边音 /l/ 且无停顿。")

        # Assimilations
        if final in "tdsz" and initial == "j":
            merged = {"t": "tʃ", "d": "dʒ", "s": "ʃ", "z": "ʒ"}[final]
            cue("assimilation.yod_coalescence", i, f"/{final}/ + /j/  →  [{merged}]",
                "在连贯口语中，前一个词的尾音和后面的 /j/ 可能合成一个擦音或塞擦音。",
                "先把两个词分开读，再缩短间隔，试着让两处动作合成一次。", 2,
                reason=f"齿龈音 /{final}/ 后紧跟硬腭近音 /j/ 且无停顿。")
        elif final == "n" and initial in "pbm":
            cue("assimilation.bilabial_n", i, "/n/  →  [m]",
                "后面紧跟双唇音时，前面的鼻音可能提前合唇。",
                "比较分读和连读，试试在鼻音还没结束时就合起双唇。", 2,
                reason=f"/n/ 后紧跟双唇音 /{initial}/，发声部位提前同化。")
        elif final == "n" and initial in "kɡ":
            cue("assimilation.velar_n", i, "/n/  →  [ŋ]",
                "后面紧跟软腭塞音 /k, ɡ/ 时，前面的 /n/ 可能提前后移成软腭鼻音 [ŋ]。",
                f"连贯读 {w['text']} {words[i + 1]['text']}，体会舌后部提前贴近软腭。", 2,
                reason=f"/n/ 后紧跟软腭塞音 /{initial}/，发声部位提前同化。")

        # Lexicalized regressive voicing assimilation (have to / has to / used to)
        if (w["key"], words[i + 1]["key"]) in (("have", "to"), ("has", "to"), ("used", "to")):
            shift = "/v/ → [f]" if w["key"] == "have" else "/z/ → [s]"
            cue("assimilation.regressive_voicing", i, f"{w['text']} {words[i + 1]['text']} · {shift}",
                f"在半助动词搭配 {w['text']} to 中，受后面清音 /t/ 影响，前词尾浊擦音常清化为清擦音。",
                f"连贯轻读 {w['text']} to，避免把尾音拖得过重。", 2,
                reason="半助动词搭配后接清音 /t/，触发逆向清化同化。")

        # Unreleased stops (including identical stops like "Black coffee")
        if final in _STOPS and initial in _STOPS:
            cue("consonant.unreleased_stop", i, f"/{final}/  →  [{final}̚]",
                "两个塞音相邻时，第一个可能只有闭塞动作，听不到单独的爆破声。",
                "先做出前一个音的闭塞，再转到后一个音。中间不要补元音。", 2,
                reason=f"前词塞音 /{final}/ 紧接后词塞音 /{initial}/ 且无停顿。")

        # Elisions
        if (len(ipa) > 1 and final in "td" and ipa[-2] in "snlfkʃ"
                and initial in "pbtdkɡfvsʃθmn" and initial != final):
            cue("elision.cluster_td", i, f"/{ipa[-2:]}/  →  [{ipa[-2]}]",
                "辅音群末尾的 /t/ 或 /d/ 在下一个辅音前可能省去，尤其在较快的语流中。",
                "先清楚读出完整辅音群，再加快语速。保留词义清晰度，不必刻意吞音。", 2,
                reason="词尾辅音群末 /t, d/ 夹在两个辅音之间且无停顿。")
        if w["key"] == "of" and initial not in _VOWELS:
            cue("elision.of_v", i, "/əv/  →  [ə]",
                f"of 位于辅音开头的 {words[i + 1]['text']} 前时，在较快语流中尾音 /v/ 可能极轻或省去。",
                f"把 of 轻短带过，重点放在前后实词上；若后接元音则必须保留 /v/。", 2,
                reason="介词 of 后接辅音开头词且无停顿。")

    # 5. Intonation & mood cues
    trimmed = text.strip()
    if trimmed.endswith("?"):
        has_tag = len(words) >= 3 and "," in text and words[-2]["key"] in _TAG_AUX
        has_choice = any(w["key"] == "or" for w in words[1:-1])
        if has_choice or has_tag:
            or_idx = next((idx for idx, w in enumerate(words) if w["key"] == "or"), len(words) - 2)
            cue("intonation.choice_or_tag", max(0, or_idx - 1),
                "选择问句 · 先升 ↗ 后降 ↘" if has_choice else "反意疑问句 · 降调确认 / 升调询问",
                "选择疑问句通常在 or 前选项上扬 ↗，最后一个选项回落降调 ↘。" if has_choice
                else "反意疑问句读降调表示寻求对方赞同，读升调表示真正不确定并请求核实。",
                "先慢速夸大前半段升调与句尾降调的落差，再回到自然语调。",
                count=min(3, len(words) - max(0, or_idx - 1)),
                reason="检测到选择疑问句（含 or）或逗号后的反意疑问尾句。")
        elif words[0]["key"] in _WH_WORDS:
            cue("intonation.wh_question_fall", active_focus, "特殊疑问句 · 句末降调 ↘",
                f"以 {words[0]['text']} 开头的特殊疑问句在正常询问信息时，通常在焦点词后采用自然降调 ↘。",
                "句首疑问词清晰起音，在句末焦点词处平稳回落收尾。",
                reason=f"疑问句由特殊疑问词 {words[0]['text']} 引导。")
        elif words[0]["key"] in _YN_AUX:
            cue("intonation.yes_no_rise", active_focus, "一般疑问句 · 句末升调 ↗",
                f"以助动词/情态动词 {words[0]['text']} 开头的一般疑问句，通常在句末焦点词处上扬 ↗。",
                f"从焦点词「{words[active_focus]['text']}」开始让音高自然上扬，避免平收。",
                reason=f"疑问句由助动词或情态动词 {words[0]['text']} 引导。")
    elif len(thought_groups) >= 2:
        first_g = thought_groups[0]
        cue("intonation.list_or_continuation", first_g["end"] - 1, "延续升调 ↗（话未说完）",
            f"在第一个意群末尾「{words[first_g['end'] - 1]['text']}」处略微上扬或平托，提示听者后面还有主句内容。",
            "前一段结尾轻托不落地，停顿半拍后再在句尾平稳降落。",
            reason="存在逗号或从句分隔的非句末意群。")
    elif trimmed.endswith("."):
        cue("intonation.statement_fall", active_focus, "陈述句 · 句末降调 ↘",
            f"普通陈述句在焦点词「{words[active_focus]['text']}」后音高自然回落 ↘，传递完整结束感。",
            "焦点词略抬音高，随后顺势向下收尾。",
            reason="陈述句以句号结尾，无疑问或列举结构。")

    # Preserve canonical first-occurrence ordering for primary phenomena (keeps legacy top-3 order!)
    seen = set()
    first, rest = [], []
    for item in cues:
        (rest if item["kind"] in seen else first).append(item)
        seen.add(item["kind"])
    ordered = first + sorted(rest, key=lambda c: (-c["priority"], c["index"]))

    return dict(
        lang=lang,
        words=words,
        cues=ordered,
        focusIndex=active_focus,
        defaultFocusIndex=default_focus,
        focusChanged=focus_changed,
        focusExplanation=focus_expl,
        thoughtGroups=thought_groups,
        evidenceNote="音标来自本地词典与弱读规则，语流、意群与语调提示均属规则推测（可能的读法），不是实际录音的音素检测结果。",
        stats=dict(
            detectedCount=len(ordered),
            uniqueRuleCount=len({c["ruleId"] for c in ordered}),
            catalogTotal=len(RULE_CATALOG),
            detectableCatalogCount=_CATALOG_DETECTABLE,
            teachingOnlyCount=_CATALOG_TEACHING_ONLY,
        ),
    )
