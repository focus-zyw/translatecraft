"""Teaching labels over spaCy dependencies. All indices address non-space tokens."""
from bisect import bisect_left, bisect_right

_ADVERBS = {
    "时间": "when|whenever|before|after|until|till|once|while|as soon as|by the time|since|as",
    "原因": "because|now that|given that|seeing that|inasmuch as",
    "条件": "if|unless|as long as|provided that|providing that|on condition that|in case",
    "让步": "although|though|even though|even if|whereas|no matter what|no matter how|however",
    "目的": "so that|in order that|lest",
    "结果": "so",
    "比较": "than",
    "方式": "as if|as though",
    "地点": "where|wherever",
}
_TYPES = {key: name for name, keys in _ADVERBS.items() for key in keys.split("|")}
_LINKS = set(_TYPES) | set("that whether who whom whose which why how what whoever whatever whichever".split())
_CONTENT = set("fact news idea belief hope claim evidence possibility question promise suggestion "
               "rumor rumour doubt theory thought assumption decision report fear truth".split())
_SUBJECT = {"nsubj", "nsubjpass", "csubj", "csubjpass"}
_ROLES = {**dict.fromkeys(_SUBJECT, "主语"), "dobj": "宾语", "pobj": "介词宾语",
          "poss": "所有格定语", "attr": "表语", "det": "定语", "advmod": "状语"}


def _link(words, start, end):
    """Match a compound linker even if its first words attach to the matrix verb."""
    for length in (3, 2, 1):
        for i in range(max(0, start - length + 1), min(start + 1, end - length + 1)):
            key = " ".join(t.lower_ for t in words[i:i + length])
            if key in _LINKS:
                return key, i, i + length
    if start + 1 < end and words[start].dep_ == "prep" and words[start + 1].lower_ in {"whom", "which"}:
        return words[start + 1].lower_, start, start + 2
    return "", start, start


def _classify(root, key, before, nonrestrictive):
    dep, head = root.dep_, root.head
    if dep in {"csubj", "csubjpass"}:
        return "nominal", "主语从句"
    if key == "that" and (head.pos_ in {"ADJ", "ADV"} and "so" in before[-3:]
                          or "such" in before[-4:] and head.pos_ == "NOUN"):
        return "adverbial", "结果状语从句"
    if key == "in order that":
        return "adverbial", "目的状语从句"
    if dep in {"relcl", "acl"}:
        if head.lemma_.lower() in _CONTENT and key in {"that", "whether"} and (
                dep == "acl" or any(t.dep_ == "mark" for t in root.children)
                or root.lemma_ in {"be", "win", "leave", "arrive", "come", "happen", "die", "exist"}):
            return "nominal", "同位语从句"
        if dep == "relcl" or key in {"who", "whose", "whom", "which", "where", "when", "why"}:
            return "relative", ("非限制性" if nonrestrictive else "限制性") + "定语从句"
        return None
    if dep == "advcl" or (key in _TYPES and key != "if" and (
            key not in {"where", "when"} or head.lemma_ in {"stay", "go", "sit", "stand", "put", "live"})):
        label = _TYPES.get(key)
        if key == "as":
            label = "比较" if "as" in before[-4:] else "方式" if head.lemma_ in {"do", "act", "say"} else "时间"
        if key == "since" and not any(t.lemma_ == "have" and t.dep_ == "aux" for t in head.children):
            label = "原因"
        if key == "so that" and before[-1:] == [","]:
            label = "结果"
        if label:
            return "adverbial", label + "状语从句"
        return None
    if dep in {"ccomp", "pcomp"}:
        if any(t.lower_ == "it" and t.dep_ in _SUBJECT for t in head.children) and head.lemma_ in {"be", "seem", "appear"}:
            return "nominal", "主语从句"
        if head.lemma_ == "be":
            return "nominal", "表语从句"
        if head.pos_ in {"VERB", "ADP", "AUX"}:
            return "nominal", "宾语从句"
    return None


def _guidance(kind, label, key, token, fronted):
    if kind == "adverbial":
        return "从属连词，不作句子成分", "通常保留，引导词标明两句的逻辑关系。"
    if not key:
        if kind == "relative":
            return "疑似省略关系词", "可能已省略作宾语的关系代词，需结合动词判断。"
        return "无显式引导词", "陈述性宾语从句常省略 that。"
    if kind == "nominal" and key in {"that", "if", "whether"}:
        if key == "that" and label == "宾语从句":
            return "连接词，不作句子成分", "通常可省略 that，并列或容易产生歧义时建议保留。"
        return "连接词，不作句子成分", "建议保留，以明确从句边界或疑问含义。"
    role = _ROLES.get(token.dep_, "成分待确认")
    if key in {"when", "where", "why", "how"}:
        role = "状语"
    if kind == "nominal":
        return role, "不可直接省略，引导词承载从句中的具体含义。"
    if label.startswith("非"):
        return role, "不可省略，非限制性定语从句须保留关系词。"
    if fronted:
        return "介词宾语", "不可省略，介词前置时需保留关系代词。"
    if role in {"宾语", "介词宾语"}:
        return role, "可以省略，关系代词在限制性定语从句中作宾语。"
    if key in {"when", "why"}:
        return role, "表示时间或原因的先行词后，关系副词有时可省略。"
    if role in {"主语", "所有格定语"}:
        return role, f"不可直接省略，关系词作{role}。"
    return role, "建议保留关系词。"


def analyze_clauses(words):
    indices = [t.i for t in words]
    result = []
    for root in words:
        if root.dep_ not in {"relcl", "acl", "advcl", "ccomp", "pcomp", "csubj", "csubjpass"}:
            continue
        start = bisect_left(indices, root.left_edge.i)
        end = bisect_right(indices, root.right_edge.i)
        while start < end and words[start].is_punct:
            start += 1
        while end > start and words[end - 1].is_punct:
            end -= 1
        if end <= start:
            continue
        key, start, stop = _link(words, start, end)
        has_subject = any(t.dep_ in _SUBJECT for t in root.children)
        # A finite matrix verb can be attached to a preceding free relative
        # as a subjectless complement ("What he said surprised me").
        if (not has_subject and root.dep_ == "ccomp" and root.head.dep_ == "ROOT"
                and words[0].lower_ == "what" and words[0].head == root.head
                and root.tag_ in {"VBD", "VBZ", "VBP"} and start > 1):
            role, omission = _guidance("nominal", "主语从句", "what", words[0], False)
            result.append(dict(start=0, end=start, linkEnd=1, kind="nominal", label="主语从句",
                               root=indices.index(root.head.i), matrix=indices.index(root.i),
                               role=role, omission=omission, head=root.text, predicate=root.head.text))
            continue
        if not key and (not has_subject or root.pos_ not in {"VERB", "AUX"}):
            continue
        before = [t.lower_ for t in words[max(0, start - 5):start]]
        classification = _classify(root, key, before, before[-1:] == [","])
        if not classification:
            continue
        kind, label = classification
        role, omission = _guidance(kind, label, key, words[max(start, stop - 1)],
                                   key in {"whom", "which"} and stop - start == 2)
        clause = dict(start=start, end=end, linkEnd=stop, kind=kind, label=label,
                      root=bisect_left(indices, root.i),
                      role=role, omission=omission, head=root.head.text, predicate=root.text)
        if kind == "relative" or label == "同位语从句":
            head = bisect_left(indices, root.head.i)
            left = head
            while left and words[left - 1].dep_ in {"det", "poss", "amod", "compound", "nummod"}:
                left -= 1
            clause["antecedent"] = [left, head + 1]
        if key in {"as", "since", "while", "so that"}:
            clause["note"] = "该引导词有多种用法，分类为上下文推测，可用 AI 精讲复核。"
        result.append(clause)
    return sorted(result, key=lambda c: (c["start"], -c["end"]))
