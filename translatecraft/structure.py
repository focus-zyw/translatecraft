"""Build the Chinese teaching tree on the same token spans as the clause cards."""

_ROLES = {
    "nsubj": "主语", "nsubjpass": "主语", "csubj": "主语", "csubjpass": "主语",
    "expl": "形式主语", "dobj": "宾语", "pobj": "介词宾语", "dative": "间接宾语",
    "iobj": "间接宾语", "attr": "表语", "acomp": "表语", "oprd": "宾语补足语",
    "xcomp": "补足语", "ccomp": "补足语", "aux": "谓语", "auxpass": "谓语",
    "neg": "谓语", "prt": "谓语", "advmod": "状语", "advcl": "状语",
    "npadvmod": "状语", "prep": "介词短语", "agent": "施事短语",
    "cc": "并列连词", "mark": "引导词", "conj": "并列成分",
}
_COLORS = {"主语": "subject", "形式主语": "subject", "谓语": "verb", "系动词": "verb",
           "宾语": "object", "间接宾语": "object", "介词宾语": "object",
           "补足语": "complement", "表语": "complement", "宾语补足语": "complement"}


def _node(label, start, end, role=None):
    return dict(label=label, start=start, end=end, role=role or _COLORS.get(label, "modifier"), children=[])


def structure_tree(words, clauses, patterns=()):
    """Partition outermost-first clause spans, then analyze each scope independently."""
    index = {token.i: i for i, token in enumerate(words)}
    heads = [index.get(token.head.i, i) for i, token in enumerate(words)]
    matrix = next((i for i, token in enumerate(words) if token.dep_ == "ROOT"), 0)
    root = _node("全句", 0, len(words), "sentence")
    scopes = [(root, {"root": matrix})]
    stack = [root]
    for clause in clauses:
        if "matrix" in clause:
            scopes[0][1]["root"] = clause["matrix"]
        start, end = clause["start"], clause["end"]
        while len(stack) > 1 and start >= stack[-1]["end"]:
            stack.pop()
        if end > stack[-1]["end"]:
            continue  # Crossing dependencies cannot form a nested constituent.
        node = _node(clause["label"], start, end, clause["kind"])
        node["clause"] = True
        if "antecedent" in clause:
            node["antecedent"] = clause["antecedent"]
        stack[-1]["children"].append(node)
        stack.append(node)
        scopes.append((node, clause))

    for node, info in reversed(scopes):
        _components(words, heads, node, info)
    # Overlapping readings (e.g. inversion and counterfactual mood) are
    # annotations of the smallest containing clause, not competing parses.
    for pattern in patterns:
        for scope, _ in reversed(scopes):
            if scope["start"] <= pattern["start"] and pattern["end"] <= scope["end"]:
                scope["children"].append(pattern)
                break
    return root


def _components(words, heads, node, info):
    predicate = info["root"]
    nested = {child["start"]: child for child in node["children"]}
    parts = node["children"] = []
    link_end = info.get("linkEnd", node["start"])
    copula = any(t.dep_ in {"attr", "acomp"} for t in words[predicate].children)
    copula |= any(c["label"] == "表语从句" for c in nested.values())
    # Cache each token's direct branch under this predicate. A subject's
    # determiners and modifiers stay together, even with repeated words.
    branches = {predicate: predicate}

    def branch(i):
        path = []
        while i not in branches:
            parent = heads[i]
            if parent in (predicate, i) or not node["start"] <= parent < node["end"]:
                break
            path.append(i)
            i = parent
        result = branches.get(i, i)
        for j in path:
            branches[j] = result
        return result

    i = node["start"]
    while i < node["end"]:
        if i in nested:
            child = nested[i]
            # Attach a relative to its noun phrase without including the
            # relative's words in the phrase's own highlight.
            parent = parts
            if "antecedent" in child:
                head = child["antecedent"][1] - 1
                for part in reversed(parts):
                    if part["start"] <= head < part["end"]:
                        parent = part["children"]
                        break
            parent.append(child)
            i = child["end"]
            continue
        if words[i].is_punct:
            i += 1
            continue
        anchor = branch(i)
        label = _ROLES.get(words[anchor].dep_, "修饰语")
        if anchor == predicate:
            label = "谓语"
        if label == "谓语" and copula:
            label = "系动词"
        if info.get("inverted") and i == node["start"] and words[i].dep_ == "aux":
            label = "前置助动词"
        if i < link_end:
            if info["role"] in {"主语", "宾语", "介词宾语", "表语", "状语"}:
                label = info["role"]
            elif info["role"] not in {"所有格定语", "定语"}:
                label = "引导词"
        if parts and parts[-1]["label"] == label and parts[-1]["end"] == i:
            parts[-1]["end"] += 1
        else:
            parts.append(_node(label, i, i + 1))
        if i < link_end and label != "引导词":
            parts[-1]["link"] = True
        i += 1
