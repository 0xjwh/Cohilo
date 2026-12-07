import unittest

from research_workspace.features.hub.domain.summary import BUDGET, summarize


class ExtractiveSummaryTests(unittest.TestCase):
    def test_long_article_includes_result_and_uncertainty_in_source_order(self):
        introduction = [
            "The team began with a morning tour of the building.",
            "Visitors passed the notice board and the newly painted doors.",
            "The room was warm and everyone found a chair on arrival.",
            "Coffee and tea arrived while the projector was warming up.",
            "After the break, the new group started taking questions.",
        ]
        finding = "Solar panels cut the building's grid purchases by 24% in the trial."
        caveat = "However, the trial covered only summer, so winter savings remain unknown."
        result = summarize(" ".join([*introduction, finding, caveat]), "Solar panel trial results")
        self.assertIn(finding, result)
        self.assertIn(caveat, result)
        self.assertLess(result.index(finding), result.index(caveat))
        self.assertNotIn(introduction[1], result)
        self.assertLessEqual(len(result), BUDGET)

    def test_short_posts_and_punctuation(self):
        text = "样本共有38份。仍不确定有多少发芽。"
        self.assertEqual(summarize(text, "种子样本"), text)
        english = "Dr. Ortiz observed a 2.8% decrease. The cause is still unknown."
        self.assertEqual(summarize(english, "Trial"), english)

    def test_timestamps_and_quoted_author(self):
        text = ("[00:01.000] We compared the two\n[00:04.000] samples before drying.\n"
                "[Quoted post by @lab, 2026-11-21, https://x.com/lab/status/12]\nThe later batch had 14 seeds.")
        result = summarize(text, "Seed trial")
        self.assertEqual(result, "We compared the two samples before drying.\n\n[Quoted post by @lab] The later batch had 14 seeds.")

    def test_single_long_unpunctuated_paragraph_is_a_marked_excerpt(self):
        text = " ".join(["Sample observation"] * 100)
        result = summarize(text, "Field notes")
        self.assertLessEqual(len(result), BUDGET)
        self.assertTrue(result.endswith("…"))
        self.assertTrue(text.startswith(result[:-1]))
