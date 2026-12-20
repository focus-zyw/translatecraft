"""Local grammar patterns. All ranges address the original non-space tokens."""
from bisect import bisect_left, bisect_right

_SUBJECT = {"nsubj", "nsubjpass"}
_AUX = {"aux", "auxpass"}
_REDUCED = {"if", "when", "while", "though", "although", "unless", "once", "until", "whenever"}
_DEMAND = {"suggest", "insist", "demand", "recommend", "propose", "request", "require", "order"}
_MODAL = {"would", "could", "might", "should", "'d", "’d"}
_BARE = {"make", "let", "help", "see", "hear", "watch", "feel", "notice", "have"}


def _part(label, start, end):
    return dict(label=label, start=start, end=end, role="modifier", children=[])


class _Analysis:
    def __init__(self, words, clauses):
        self.words = words
        self.lower = [w.lower_ for w in words]
        self.indices = [w.i for w in words]
        self.clauses = clauses
        self.nodes = []
        self.end = len(words)
        while self.end and words[self.end - 1].is_punct:
            self.end -= 1
        self.comma = self.lower.index(",") if "," in self.lower else self.end

    def span(self, token):
        start = bisect_left(self.indices, token.left_edge.i)
        end = bisect_right(self.indices, token.right_edge.i)
        while start < end and self.words[start].is_punct:
            start += 1
        while start < end and self.words[end - 1].is_punct:
            end -= 1
        return start, end

    def add(self, category, label, start, end, note, *parts):
        if start >= end:
            return
        node = _part(label, start, end)
        node.update(role="pattern", category=category, note=note,
                    children=[_part(*p) for p in parts if start <= p[1] < p[2] <= end])
        self.nodes.append(node)

    def discard_complement(self, i):
        self.clauses[:] = [c for c in self.clauses if c["root"] != i or c["kind"] != "nominal"]

    def nonfinite(self):
        for i, verb in enumerate(self.words):
            if verb.dep_ in _AUX or verb.dep_ == "ROOT":
                continue
            if verb.dep_ == "nsubj" and verb.tag_ == "NN" and verb.lower_ in {
                    "swimming", "reading", "running", "writing", "learning", "traveling", "travelling"}:
                self.add("非谓语动词", "动名词 · 主语（推测）", i, i + 1,
                         "这里的 -ing 形式表示一项活动，作主语，也可能已名词化。")
                continue
            aux = [t for t in verb.children if t.dep_ in _AUX]
            if any(t.tag_ not in {"TO", "VB", "VBG", "VBN"} for t in aux):
                continue
            to = next((t for t in aux if t.tag_ == "TO"), None)
            ing = verb.tag_ == "VBG" or any(t.tag_ == "VBG" for t in aux)
            bare = (verb.tag_ == "VB" and verb.dep_ in {"xcomp", "ccomp"}
                    and verb.head.lemma_ in _BARE and not aux)
            if not (to or ing or bare or verb.tag_ == "VBN"):
                continue
            a, b = self.span(verb)
            if a >= b:
                continue
            subject = next((t for t in verb.children if t.dep_ in _SUBJECT), None)
            object_participle = verb.dep_ == "ccomp" and verb.head.lemma_ in _BARE | {"get", "find", "keep"}
            if subject is not None and not (to or bare or object_participle):
                if verb.dep_ in {"advcl", "ccomp", "parataxis"} and (
                        a == 0 or self.lower[a - 1] == ",") and self.lower[a] not in _REDUCED:
                    self.discard_complement(i)
                    s, e = self.span(subject)
                    label = "with 复合结构" if self.lower[a] == "with" else "独立主格"
                    self.add("独立主格", label, a, b, "分词有自己的逻辑主语，整个短语交代背景或伴随情况。",
                             ("逻辑主语", s, e), ("分词部分", e, b))
                continue
            if self.lower[a] in _REDUCED and not to:
                a += 1
            if subject is not None:
                a = max(a, self.span(subject)[1])
            if to:
                # A fronted relative object may be attached to the infinitive.
                a = bisect_left(self.indices, to.i)
                if a and self.lower[a - 1] == "not":
                    a -= 1
            if a >= b:
                continue
            self.discard_complement(i)
            dep = verb.dep_
            function = {"csubj": "主语", "pcomp": "介词宾语", "dobj": "宾语", "acl": "后置定语",
                        "relcl": "后置定语", "advcl": "状语", "amod": "前置定语",
                        "ccomp": "宾语补足语", "xcomp": "补足语"}.get(dep, "修饰语")
            if to or bare:
                form = "不定式" if to else "省 to 不定式"
                if self.lower[a:b] in (["to", "be", "honest"], ["to", "be", "frank"]):
                    function = "插入语"
                elif dep == "advcl" and a == 0:
                    function = "目的状语"
            elif ing and (dep in {"csubj", "pcomp", "dobj"} or
                          dep == "xcomp" and verb.head.lemma_ in {"like", "love", "hate", "prefer", "enjoy", "avoid", "finish", "mind",
                                                                 "practice", "consider", "suggest", "keep", "stop"}):
                form = "动名词"
                if dep == "xcomp":
                    function = "宾语"
            else:
                form = "现在分词" if ing else "过去分词"
            detail = "非谓语动词不独立表示时态。"
            if any(t.lower_ == "having" for t in aux):
                detail = "having + 过去分词表示该动作先于主句动作。"
            self.add("非谓语动词", form + " · " + function, a, b,
                     f"这里的{form}短语作{function}。" + detail, ("动词中心", i, i + 1))

    def absolute_fallback(self):
        # Some short introductory phrases receive noun or finite-verb tags.
        k = self.comma
        if not 2 <= k < self.end or any(n["category"] == "独立主格" for n in self.nodes):
            return
        if self.lower[k - 1] not in {"permitting", "finished", "done", "over", "completed", "considered", "folded", "closed"}:
            return
        if self.words[k - 2].pos_ not in {"NOUN", "PROPN"} or self.words[0].pos_ in {"SCONJ", "ADP"}:
            return
        if not any(t.dep_ in _SUBJECT for t in self.words[k + 1:]):
            return
        self.discard_complement(k - 1)
        self.add("独立主格", "独立主格（推测）", 0, k, "句首名词短语与后面的状态或动作构成背景，需结合语境确认。",
                 ("逻辑主语", 0, k - 1), ("动作或状态", k - 1, k))

    def emphasis(self):
        w, x = self.words, self.lower
        if self.end >= 5 and x[0] == "it" and w[1].lemma_ == "be":
            marker = next((j for j in range(3, self.end - 1) if x[j] in {"who", "that", "whom"}), None)
            if (marker and not any(t.dep_ == "acomp" or t.pos_ == "VERB" for t in w[2:marker])
                    and x[marker - 1] not in {"fact", "pity", "shame", "surprise", "wonder", "truth"}
                    and any(t.pos_ in {"VERB", "AUX"} for t in w[marker + 1:])):
                self.add("强调句", "强调句 · It is / was", 0, self.end,
                         "be 和 that / who 之间是强调焦点。去掉强调框架后，可尝试还原普通语序。",
                         ("强调焦点", 2, marker), ("强调句后半部分", marker, self.end))
                for c in self.clauses:
                    if c["start"] == marker:
                        c.update(kind="emphasis", label="强调句后半部分", omission="通常保留连接词，标明强调结构。")
                        c.pop("antecedent", None)
        for i, t in enumerate(w):
            if t.lemma_ != "do" or t.dep_ != "aux" or t.head.tag_ != "VB" or t.head.i <= t.i:
                continue
            if any(c.dep_ == "neg" or c.dep_ in _SUBJECT and c.i > t.i for c in t.head.children):
                continue
            self.add("强调句", "强调谓语 · do", i, bisect_left(self.indices, t.head.i) + 1,
                     "肯定句中用 do / does / did 加动词原形，强调动作确实发生。")

    def inversion(self):
        x, w, k = self.lower, self.words, self.comma
        if w[-1].text == "?":
            return
        for i, t in enumerate(w[1:-2], 1):
            if x[i] in {"so", "neither", "nor"} and w[i + 1].pos_ == "AUX" and w[i + 2].dep_ in _SUBJECT:
                self.add("倒装句", "附和倒装", i, i + 3, "用 so / neither / nor 加助动词和主语，说明前面的情况也适用于另一主语。")
        if x[0] in {"had", "were", "should"} and 1 < k < self.end and any(t.dep_ in _SUBJECT for t in w[1:k]):
            self.add("倒装句", "条件倒装", 0, k, "省去 if，将 had、were 或 should 提到主语前。", ("前置动词", 0, 1))
            condition = next((c for c in self.clauses if c["start"] == 0 and c["end"] == k), None)
            if condition is None:
                root = w[0].head if w[0].dep_ in _AUX else w[0]
                condition = dict(start=0, end=k, linkEnd=0, root=bisect_left(self.indices, root.i),
                                 predicate=root.text, head=root.head.text)
                self.clauses.insert(0, condition)
            condition.update(kind="adverbial", label="条件状语从句", role="省略 if", inverted=True,
                             omission="采用倒装语序时省去 if。")
            if x[0] != "should" and any(v in _MODAL for v in x[k + 1:]):
                self.counterfactual(0, k, x[0] == "had")
            return
        if x[0] in {"never", "rarely", "seldom", "little", "hardly", "scarcely", "barely",
                    "only", "nor", "neither", "not", "no", "under", "nowhere"}:
            for j, t in enumerate(w[1:self.end], 1):
                if t.dep_ not in _AUX and t.pos_ != "AUX":
                    continue
                head = t.head if t.dep_ in _AUX else t
                subject = next((s for s in head.children if s.dep_ in _SUBJECT and s.i > t.i), None)
                if subject is not None:
                    a, b = self.span(subject)
                    end = next((p for p in range(j, self.end) if x[p] == ","), self.end)
                    self.add("倒装句", "部分倒装", 0, end, "否定或限制成分前置，助动词、情态动词或系动词位于主语之前。",
                             ("前置成分", 0, j), ("前置动词", j, j + 1), ("主语", a, b))
                    break
        root = next((i for i, t in enumerate(w) if t.dep_ == "ROOT"), 0)
        if root and x[0] in {"here", "there", "out", "down", "up", "away", "on", "in", "at", "under"}:
            if w[root].lemma_ in {"come", "go", "stand", "lie", "hang", "sit", "run", "rush", "live"} and not any(
                    t.dep_ in _SUBJECT for t in w[:root]) and any(t.dep_ in _SUBJECT | {"dobj", "attr"} for t in w[root + 1:]):
                self.add("倒装句", "完全倒装", 0, self.end, "地点或方向成分放在句首，实义动词位于名词主语之前。",
                         ("地点或方向", 0, root), ("谓语", root, root + 1), ("后置主语", root + 1, self.end))

    def counterfactual(self, a, b, past):
        label = "过去非真实条件" if past else "假设条件"
        detail = "过去完成时表示对过去的相反假设。" if past else "过去式或 were 表示与现实有距离的假设。"
        start, end = (b, self.end) if a == 0 else (0, a)
        while start < end and self.words[start].is_punct:
            start += 1
        while start < end and self.words[end - 1].is_punct:
            end -= 1
        self.add("虚拟语气", "虚拟语气 · " + label, 0, self.end, detail + "主句用情态动词说明假设结果。",
                 ("假设条件", a, b), ("假设结果", start, end))

    def mood(self):
        x = self.lower
        for c in self.clauses:
            a, b = c["start"], c["end"]
            verb = self.words[c["root"]]
            aux = [t.lower_ for t in verb.children if t.dep_ in _AUX]
            if x[a] == "if" and c["kind"] == "adverbial" and any(v in _MODAL for v in x[:a] + x[b:]):
                if verb.tag_ == "VBD" or "had" in aux or "could" in aux:
                    self.counterfactual(a, b, "had" in aux)
            if verb.head.lemma_ == "wish" and (verb.tag_ == "VBD" or set(aux) & {"had", "would", "could"}):
                self.add("虚拟语气", "虚拟语气 · wish", a, b, "wish 后用过去式、过去完成时或情态动词表达与现实有距离的愿望。")
            if x[a:a + 2] in (["as", "if"], ["as", "though"]) and (verb.lower_ == "were" or "had" in aux):
                self.add("虚拟语气", "虚拟语气 · 方式假设（推测）", a, b, "as if / as though 后的 were 或过去完成时可能表示非真实的比拟。")
            mandatory = verb.head.lemma_ in _DEMAND or (verb.head.lemma_ == "be" and any(
                t.lower_ in {"important", "essential", "necessary", "vital", "crucial"} for t in verb.head.children))
            base = verb.tag_ == "VB" or verb.lower_ == "be" or (verb.tag_ == "VBP" and any(
                t.dep_ in _SUBJECT and (t.lower_ in {"he", "she", "it"} or t.tag_ in {"NN", "NNP"})
                for t in verb.children))
            if mandatory and base and not aux:
                self.add("虚拟语气", "虚拟语气 · 建议或要求", a, b, "表示建议或要求时，that 从句中的谓语可用动词原形，主语为第三人称单数时也不加 s。")

    def ellipsis(self):
        w, x = self.words, self.lower
        for c in self.clauses:
            verb = w[c["root"]]
            if c["kind"] == "relative" and c["linkEnd"] == c["start"] and c["label"].startswith("限制"):
                self.add("省略句", "关系词省略（推测）", c["start"], c["end"], c["omission"])
            if c["label"] == "比较状语从句" and (verb.lemma_ == "do" or verb.tag_ == "MD"):
                self.add("省略句", "比较从句省略", c["start"], c["end"],
                         "比较从句保留助动词或情态动词，省去与主句重复的动作。")
        for i, t in enumerate(w[:-1]):
            if x[i] in _REDUCED and (i == 0 or t.dep_ in {"mark", "advmod"}):
                following = w[i + 1]
                adjective = following.pos_ == "ADJ" and following.dep_ == "advcl"
                if adjective or following.tag_ in {"VBN", "VBG"} or following.lower_ in {"necessary", "possible", "needed", "so", "not", "ready", "available"}:
                    end = next((c["end"] for c in self.clauses if c["start"] == i), self.span(following)[1])
                    if i == 0:
                        end = min(end, self.comma)
                    note = "可理解为省去了与主句一致的主语和相应的 be，具体形式取决于时态。"
                    if following.lower_ in {"necessary", "possible"}:
                        note = f"可展开为 {t.text} it is {following.text}，省去 it is。"
                    elif following.lower_ in {"so", "not"}:
                        note = "这里省去了前文可推知的条件内容。"
                    self.add("省略句", "状语从句省略", i, end, note)
            if x[i] not in {"and", "but", "or"} or not any(v.pos_ == "VERB" for v in w[:i]):
                continue
            tail = w[i + 1:self.end]
            if any(v.dep_ in _SUBJECT for v in tail) and any(
                    v.lemma_ == "do" or v.tag_ == "MD" for v in tail) and not any(
                    v.pos_ == "VERB" and v.lemma_ != "do" for v in tail):
                self.add("省略句", "动词短语省略", i + 1, self.end, "后半句保留助动词或情态动词，重复的动词短语可从前半句补出。")
            elif (len(tail) >= 2 and tail[0].pos_ in {"PRON", "PROPN"} and tail[-1].pos_ == "NOUN"
                  and not any(v.pos_ in {"VERB", "AUX"} for v in tail)
                  and (i and x[i - 1] == "," or tail[0].dep_ in _SUBJECT)):
                self.add("省略句", "并列谓语省略（推测）", i + 1, self.end, "后半句可能沿用前半句的谓语，需结合并列关系确认。")


def analyze_patterns(words, clauses):
    analysis = _Analysis(words, clauses)
    analysis.nonfinite()
    analysis.absolute_fallback()
    analysis.emphasis()
    analysis.inversion()
    analysis.mood()
    analysis.ellipsis()
    return sorted(analysis.nodes, key=lambda n: (n["start"], -n["end"]))
