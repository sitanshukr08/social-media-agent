"""Keep trial eligibility and the SLT/CLB tie-break independent of held-out results."""
import unittest

from freeze import decide


def condition(correct, errors, margin, slt, clb):
    return {"clone": {"all": {"correct": correct, "errors": errors, "margin": margin},
                      "slt": {"correct": slt}, "clb": {"correct": clb}}}


class Selection(unittest.TestCase):
    def test_prioritize_slt_while_preserving_clb(self):
        decision = decide({"baseline": condition(10, 2, .15, 1, 3),
                           "gain": condition(11, 2, .14, 2, 3),
                           "margin": condition(10, 2, .16, 1, 3),
                           "word_regression": condition(12, 3, .19, 3, 3)})
        self.assertEqual(decision["challenger"], "gain")
        self.assertEqual(decision["eligible"], ["gain", "margin"])

    def test_no_eligible_model_keeps_exploratory_label(self):
        decision = decide({"baseline": condition(10, 2, .16, 1, 3),
                           "first": condition(10, 4, .15, 1, 3),
                           "second": condition(10, 5, .14, 1, 3)})
        self.assertEqual(decision["status"], "exploratory challenge only")
        self.assertEqual(decision["variants"], ["baseline", "first"])


if __name__ == "__main__":
    unittest.main()
