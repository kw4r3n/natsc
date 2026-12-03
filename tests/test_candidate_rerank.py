import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "experiments/candidate-rerank/benchmark.py"
spec = importlib.util.spec_from_file_location("candidate_rerank", path)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class CandidateRerankTests(unittest.TestCase):
    def test_candidates_come_from_extractor_and_cover_exact_reading(self):
        rows = [{"id": "case", "reading": "カミ", "expected": ["紙"]}]
        parsed = benchmark.parse_candidates("case\tbaseline\tかみ\t神\t0\t1.5\ncase\tcandidate\tかみ\t髪\t10\t1.5\n", rows)
        self.assertEqual([c["value"] for c in parsed["case"]], ["神", "髪"])
        self.assertNotIn("紙", [c["value"] for c in parsed["case"]])
        with self.assertRaisesRegex(ValueError, "full reading"):
            benchmark.parse_candidates("case\tbaseline\tか\t神\t0\t1\n", rows)

    def test_normalization_deduplicates_without_rewriting_display(self):
        rows = [{"id": "case", "reading": "エーアイ"}]
        parsed = benchmark.parse_candidates("case\tbaseline\tえーあい\tＡＩ\t0\t1\ncase\tcandidate\tえーあい\tAI\t1\t1\n", rows)
        self.assertEqual([c["value"] for c in parsed["case"]], ["ＡＩ"])
        self.assertEqual(benchmark.hiragana("ｶﾞｽ"), "がす")

    def test_ranking_uses_highest_log_probability_and_stable_ties(self):
        candidates = [{"value": "紙"}, {"value": "髪"}]
        self.assertEqual(benchmark.select_candidate(candidates, [-3, -1]), "髪")
        self.assertEqual(benchmark.select_candidate(candidates, [-1, -1]), "紙")
        with self.assertRaisesRegex(ValueError, "scores"):
            benchmark.select_candidate(candidates, [float("nan"), -1])

    def test_hybrid_keeps_greedy_without_claiming_dictionary_reading(self):
        candidates = [{"value": "ＡＩ", "normalized": "AI", "key": "えーあい"}]
        self.assertIs(benchmark.with_greedy(candidates, "AI"), candidates)
        hybrid = benchmark.with_greedy(candidates, "人工知能")
        self.assertEqual(len(candidates), 1)
        self.assertEqual(len(hybrid), 2)
        self.assertIsNone(hybrid[-1]["key"])


if __name__ == "__main__":
    unittest.main()
