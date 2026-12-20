import unittest
from importlib.util import find_spec

from translatecraft.grammar import analyze


@unittest.skipUnless(find_spec("en_core_web_sm") and find_spec("spacy"), "optional English parser")
class ClauseTests(unittest.TestCase):
    def test_labels(self):
        cases = [
            ("When he arrived, we left.", "时间状语从句", "When"),
            ("I left because it was late.", "原因状语从句", "because"),
            ("If it rains, we will stay home.", "条件状语从句", "If"),
            ("Even if it rains, we will go.", "让步状语从句", "Even if"),
            ("He studied hard so that he could pass.", "目的状语从句", "so that"),
            ("He was so tired that he fell asleep.", "结果状语从句", "that"),
            ("She runs faster than I do.", "比较状语从句", "than"),
            ("He talks as if he knew everything.", "方式状语从句", "as if"),
            ("Stay where you are.", "地点状语从句", "where"),
            ("What he said is true.", "主语从句", "What"),
            ("What he said surprised me.", "主语从句", "What"),
            ("I don't know if he will come.", "宾语从句", "if"),
            ("The problem is that we need time.", "表语从句", "that"),
            ("The fact that he lied shocked me.", "同位语从句", "that"),
            ("The news that he had won surprised us.", "同位语从句", "that"),
            ("The news that he passed the exam made me happy.", "同位语从句", "that"),
            ("As soon as he arrived, we left.", "时间状语从句", "As soon as"),
            ("He worked hard in order that he might succeed.", "目的状语从句", "in order that"),
        ]
        for text, label, marker in cases:
            with self.subTest(text=text):
                sent = analyze(text)[0]
                self.assertEqual([c["label"] for c in sent["clauses"]], [label])
                c = sent["clauses"][0]
                self.assertEqual(" ".join(t["text"] for t in sent["tokens"][c["start"]:c["linkEnd"]]), marker)

    def test_nested_spans(self):
        sentence = analyze("I know that the engineer who designed the system left because he was unhappy.")[0]
        outer, inner, reason = sentence["clauses"]
        self.assertEqual([c["label"] for c in (outer, inner, reason)], ["宾语从句", "限制性定语从句", "原因状语从句"])
        self.assertEqual(inner["antecedent"], [3, 5])
        self.assertEqual((inner["start"], inner["end"]), (5, 9))
        self.assertEqual(inner["role"], "主语")
        self.assertIn("不可", inner["omission"])
        self.assertEqual(outer["end"], reason["end"])
        self.assertIn("可省略", outer["omission"])

    def test_relative_omission(self):
        cases = [
            ("The book that I read was good.", "宾语", "可以省略"),
            ("The book I bought is good.", "疑似省略关系词", "已省略"),
            ("The girl whose father is a doctor lives here.", "所有格定语", "不可"),
            ("My brother, who lives in Paris, is a teacher.", "主语", "非限制性"),
            ("I know the man to whom you spoke.", "介词宾语", "介词前置"),
        ]
        for text, role, hint in cases:
            with self.subTest(text=text):
                clause = analyze(text)[0]["clauses"][0]
                self.assertEqual(clause["role"], role)
                self.assertIn(hint, clause["omission"])

    def test_no_clause(self):
        self.assertEqual(analyze("She wants to learn English.")[0]["clauses"], [])

    def test_structure_nested_subjects(self):
        sent = analyze("I know that the engineer who designed the system left because he was unhappy.")[0]

        def roles(node):
            return [(c["label"], " ".join(t["text"] for t in sent["tokens"][c["start"]:c["end"]]))
                    for c in node["children"]]

        root = sent["structure"]
        self.assertEqual(roles(root)[:2], [("主语", "I"), ("谓语", "know")])
        outer = root["children"][2]
        self.assertEqual(roles(outer), [("引导词", "that"), ("主语", "the engineer"), ("谓语", "left"),
                                        ("原因状语从句", "because he was unhappy")])
        inner = outer["children"][1]["children"][0]
        self.assertEqual(roles(inner), [("主语", "who"), ("谓语", "designed"), ("宾语", "the system")])
        self.assertTrue(inner["children"][0]["link"])
        self.assertEqual(roles(outer["children"][-1]), [("引导词", "because"), ("主语", "he"),
                                                        ("系动词", "was"), ("表语", "unhappy")])

    def test_structure_recursive_objects(self):
        sent = analyze("She said that he knew that Mary liked music.")[0]
        first = sent["structure"]["children"][-1]
        second = first["children"][-1]
        self.assertEqual(first["label"], "宾语从句")
        self.assertEqual(second["label"], "宾语从句")
        self.assertEqual([(c["label"], c["start"], c["end"]) for c in second["children"]],
                         [("引导词", 5, 6), ("主语", 6, 7), ("谓语", 7, 8), ("宾语", 8, 9)])

    def test_structure_verb_phrase_and_relative_object(self):
        sent = analyze("I know that she has not finished the work.")[0]
        predicate = sent["structure"]["children"][-1]["children"][2]
        self.assertEqual((predicate["label"], predicate["start"], predicate["end"]), ("谓语", 4, 7))
        sent = analyze("The book that the professor who teaches physics recommended is fascinating.")[0]
        outer = sent["structure"]["children"][0]["children"][0]
        self.assertEqual(outer["children"][0]["label"], "宾语")
        inner = outer["children"][1]["children"][0]
        self.assertEqual(inner["children"][0]["label"], "主语")
        self.assertEqual((inner["start"], inner["end"]), (5, 8))
