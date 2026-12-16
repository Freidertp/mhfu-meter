import unittest

from mhfu_meter import history


def rec(i, species, dur, outcome="clear", **kw):
    return {"id": i, "target_species": species, "duration_s": dur, "outcome": outcome, **kw}


class BestClear(unittest.TestCase):
    def test_only_the_fastest_clear_is_best(self):
        recs = [rec("a", [1], 90), rec("b", [1], 41), rec("c", [1], 71), rec("d", [2], 99)]
        best = history.best_clear_ids(recs)
        self.assertEqual(best, {1: "b", 2: "d"})
        self.assertEqual(history.history_word(recs[1], best), ("best", "Best"))
        self.assertIsNone(history.history_word(recs[0], best))

    def test_partial_and_failed_runs_never_win(self):
        recs = [rec("a", [1], 100), rec("p", [1], 10, partial="end"), rec("f", [1], 20, "fail"), rec("z", [1], 0)]
        best = history.best_clear_ids(recs)
        self.assertEqual(best, {1: "a"})
        self.assertEqual(history.history_word(recs[1], best), ("partial", "Partial"))

    def test_outcome_words(self):
        best = {}
        self.assertEqual(history.history_word(rec("a", [1], 5, "fail"), best), ("fail", "Failed"))
        self.assertEqual(history.history_word(rec("a", [1], 5, captured=True), best), ("clear", "Captured"))
        self.assertEqual(history.history_word(rec("a", [1], 5, "abandoned"), best), ("abandoned", "Abandoned"))
        self.assertEqual(history.history_word(rec("a", [1], 5, "ended"), best), ("ended", "Ended"))
        self.assertIsNone(history.history_word(rec("a", [1], 5), best))

    def test_no_species_no_best(self):
        self.assertEqual(history.best_clear_ids([rec("a", [], 5)]), {})


if __name__ == "__main__":
    unittest.main()
