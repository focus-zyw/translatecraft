"""Optional local English dependency analysis for the reading tutor."""

from threading import Lock

from .clauses import analyze_clauses
from .patterns import analyze_patterns
from .structure import structure_tree


class Unavailable(RuntimeError):
    """The optional parser or model is missing."""


_pipeline = None
_lock = Lock()
_parser = None
_tree_lock = Lock()


def _tree_spans(tree) -> dict:
    """Index leaves in input order, even for repeated or PTB-escaped words."""
    cursor = 0

    def visit(branch):
        nonlocal cursor
        start = cursor
        children = []
        for child in branch:
            if isinstance(child, str):
                cursor += 1
            else:
                children.append(visit(child))
        return {"label": branch.label(), "start": start, "end": cursor, "children": children}

    if tree.label() in {"TOP", "ROOT"} and len(tree) == 1 and not isinstance(tree[0], str):
        tree = tree[0]
    return visit(tree)


def parse_tree(tokens: list[dict]) -> dict:
    """Parse a single sentence, sharing the exact spaCy word boundaries."""
    global _parser
    if len(tokens) > 256:
        raise Unavailable("这句话超过 256 个词及标点，请分段后再查看句法树。")
    with _tree_lock:
        try:
            import benepar

            if _parser is None:
                _parser = benepar.Parser("benepar_en3")
        except (ImportError, LookupError, ValueError, OSError, RuntimeError) as exc:
            raise Unavailable(
                "无法加载 benepar_en3，请按 README 的句法树安装步骤检查模型和依赖。仍可使用主干分析和 AI 精讲。"
            ) from exc
        sentence = benepar.InputSentence(
            words=[t["text"] for t in tokens],
            space_after=[bool(t["space"]) for t in tokens],
        )
        try:
            result = _tree_spans(_parser.parse(sentence))
        except (ValueError, IndexError, AssertionError, RuntimeError, RecursionError) as exc:
            raise Unavailable("模型无法解析本句，请尝试缩短句子或使用 AI 精讲。") from exc
        if result["end"] != len(tokens):
            raise Unavailable("句法树与原文分词不一致，请重新分析。")
        return result


def analyze(text: str) -> list[dict]:
    global _pipeline
    # The workbench serves requests on separate threads. Load once on first use.
    with _lock:
        if _pipeline is None:
            try:
                import spacy

                _pipeline = spacy.load("en_core_web_sm", exclude=["ner"])
            except (ImportError, OSError, ValueError, RuntimeError) as exc:
                raise Unavailable(
                    "本地分析需要 spaCy 和 en_core_web_sm。请按 README 的本地语法分析步骤安装，"
                    "也可以直接使用 AI 精讲。"
                ) from exc
        try:
            doc = _pipeline(text)
            sentences = list(doc.sents)
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            raise Unavailable(
                "本地分析失败，请尝试缩短句子。若仍失败，请按 README 检查 spaCy 和 en_core_web_sm 的版本并重启工作台。"
            ) from exc
        return [_sentence(sent, text) for sent in sentences if sent.text.strip()]


_ROLES = {
    "nsubj": "subject", "nsubjpass": "subject", "csubj": "subject",
    "csubjpass": "subject", "expl": "subject",
    "dobj": "object", "dative": "object", "iobj": "object",
    "attr": "complement", "acomp": "complement", "oprd": "complement",
    "ccomp": "complement", "xcomp": "complement",
}
_CLAUSES = {"relcl": "relative", "acl": "relative", "advcl": "adverbial"}
_MODIFIERS = {"amod", "advmod", "npadvmod", "prep", "appos", "agent", "nummod"}


def _sentence(sent, text: str) -> dict:
    # Keep arguments, auxiliaries, particles and negation with their governing
    # phrase. Each optional branch adds one level, including inside clauses.
    tags = {}
    stack = [(sent.root, "verb", 0)]
    while stack:
        token, role, level = stack.pop()
        tags[token.i] = (role, level)
        for child in token.children:
            dep = child.dep_
            if dep in _CLAUSES:
                stack.append((child, _CLAUSES[dep], level + 1))
            elif role != "modifier" and dep in _MODIFIERS and child.lower_ not in {"never", "not"}:
                stack.append((child, "modifier", level + 1))
            else:
                stack.append((child, role if level else _ROLES.get(dep, role), level))

    words = [t for t in sent if not t.is_space]
    parts = []
    for i, token in enumerate(words):
        role, level = tags[token.i]
        if token.is_punct:
            role = "punct"
            # Reveal separators with the adjacent optional phrase.
            if token.text in {",", ";", ":", "—"}:
                # A comma closing a relative clause may follow a deeper modifier.
                adjacent = words[max(0, i-1):i+2]
                level = max(tags[t.i][1] for t in adjacent)
                for neighbor in adjacent:
                    clause = next((a for a in (neighbor, *neighbor.ancestors) if a.dep_ in _CLAUSES), None)
                    if clause is not None and token.i not in range(clause.left_edge.i, clause.right_edge.i + 1):
                        level = tags[clause.i][1]
                        break
            elif i == len(words) - 1:
                level = 0
        end = words[i+1].idx if i+1 < len(words) else token.idx + len(token)
        parts.append({
            "text": token.text, "space": text[token.idx + len(token):end],
            "role": role, "level": level, "lemma": token.lemma_, "pos": token.pos_,
            "dep": token.dep_, "head": token.head.text,
        })
    # DOM selection ranges count UTF-16 code units, including surrogate pairs.
    clauses = analyze_clauses(words)
    patterns = analyze_patterns(words, clauses)
    for c in clauses:
        if c.get("inverted"):
            for part in parts[:c["end"] + 1]:
                part["level"] = max(1, part["level"])
    return {"tokens": parts, "clauses": clauses, "structure": structure_tree(words, clauses, patterns),
            "offset": len(text[:words[0].idx].encode("utf-16-le")) // 2}
