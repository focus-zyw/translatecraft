import unittest
from importlib.util import find_spec

from translatecraft.grammar import analyze


def patterns(sentence):
    def walk(node):
        if node.get("category"):
            yield node
        for child in node["children"]:
            yield from walk(child)
    return list(walk(sentence["structure"]))


def phrase(sentence, node):
    return " ".join(t["text"] for t in sentence["tokens"][node["start"]:node["end"]])


@unittest.skipUnless(find_spec("en_core_web_sm") and find_spec("spacy"), "optional English parser")
class PatternTests(unittest.TestCase):
    def test_patterns_and_ranges(self):
        examples = [
            ("To save time, we took a taxi.", "不定式", "To save time"),
            ("It is the book that I want to read.", "不定式", "to read"),
            ("I enjoy reading books.", "动名词", "reading books"),
            ("Reading books helps me relax.", "动名词", "Reading books"),
            ("Walking down the street, I saw a cat.", "现在分词", "Walking down the street"),
            ("The book written by John was popular.", "过去分词", "written by John"),
            ("I saw him cross the street.", "省 to 不定式", "cross the street"),
            ("I had my car repaired.", "过去分词", "repaired"),
            ("Weather permitting, we will go hiking.", "独立主格", "Weather permitting"),
            ("The work finished, we went home.", "独立主格", "The work finished"),
            ("With his arms folded, he stood there.", "with 复合结构", "With his arms folded"),
            ("I do like this book.", "强调谓语", "do like"),
            ("Never have I seen such beauty.", "部分倒装", "Never have I seen such beauty"),
            ("Here comes the bus.", "完全倒装", "Here comes the bus"),
            ("There goes the bus.", "完全倒装", "There goes the bus"),
            ("Were I you, I would go.", "条件倒装", "Were I you"),
            ("I wish I knew the answer.", "虚拟语气", "I knew the answer"),
            ("I suggest that he be present.", "虚拟语气", "that he be present"),
            ("It is important that he be here.", "虚拟语气", "that he be here"),
            ("If necessary, call me.", "状语从句省略", "If necessary"),
            ("When young, he lived in Paris.", "状语从句省略", "When young"),
            ("While walking home, I saw him.", "状语从句省略", "While walking home"),
            ("She can swim, and I can too.", "动词短语省略", "I can too"),
            ("John likes coffee, and Mary tea.", "并列谓语省略", "Mary tea"),
            ("She works harder than he does.", "比较从句省略", "than he does"),
        ]
        for text, label, expected in examples:
            with self.subTest(text=text):
                sentence = analyze(text)[0]
                readings = patterns(sentence)
                self.assertTrue(any(n["label"].startswith(label) and phrase(sentence, n) == expected
                                    for n in readings), readings)
                for n in readings:
                    self.assertTrue(n["note"])
                    for child in n["children"]:
                        self.assertTrue(n["start"] <= child["start"] < child["end"] <= n["end"])

    def test_simultaneous_readings(self):
        sentence = analyze("Had I known the truth, I would have helped.")[0]
        nodes = {n["category"]: n for n in patterns(sentence)}
        self.assertEqual(set(nodes), {"倒装句", "虚拟语气"})
        self.assertEqual([phrase(sentence, c) for c in nodes["虚拟语气"]["children"]],
                         ["Had I known the truth", "I would have helped"])
        self.assertNotIn("宾语从句", [c["label"] for c in sentence["clauses"]])
        self.assertEqual([t["text"] for t in sentence["tokens"] if not t["level"]],
                         ["I", "would", "have", "helped", "."])
        for text in ("If I were you, I would go.", "If he had studied harder, he would have passed."):
            self.assertIn("虚拟语气", [n["category"] for n in patterns(analyze(text)[0])])

    def test_focus_and_nested_pattern(self):
        sentence = analyze("It was John who broke the window.")[0]
        self.assertEqual(phrase(sentence, patterns(sentence)[0]["children"][0]), "John")
        self.assertNotIn("主语从句", [c["label"] for c in sentence["clauses"]])
        sentence = analyze("I know that he wants to learn English.")[0]
        clause = next(n for n in sentence["structure"]["children"] if n.get("clause"))
        self.assertIn(patterns(sentence)[0], clause["children"])

    def test_counterexamples(self):
        for text in ("Do you like tea?", "He does not like tea.", "The book was written by Tom.",
                     "She has finished her work.", "He is reading a book.", "It is obvious that he lied.",
                     "If it rains, we will stay home.", "She likes coffee and tea.", "When he arrived, we left."):
            with self.subTest(text=text):
                self.assertFalse(patterns(analyze(text)[0]))
