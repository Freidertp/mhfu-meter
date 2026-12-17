import unittest

from mhfu_meter.visibility import Visibility, food_open, has_boss


def snap(status, boss=False, kitchen=False):
    return {
        "status": status,
        "monsters": [{"large": boss}],
        "kitchen": {"open": kitchen},
    }


class HelperTests(unittest.TestCase):
    def test_food_open_requires_open_kitchen_outside_quest_and_offline(self):
        self.assertTrue(food_open(snap("village", kitchen=True)))
        self.assertFalse(food_open(snap("quest", kitchen=True)))
        self.assertFalse(food_open(snap("no_game", kitchen=True)))
        self.assertFalse(food_open(snap("village")))
        self.assertFalse(food_open(None))
        self.assertFalse(food_open({"kitchen": "x"}))

    def test_has_boss(self):
        self.assertTrue(has_boss(snap("quest", boss=True)))
        self.assertFalse(has_boss(snap("quest")))
        self.assertFalse(has_boss([]))
        self.assertFalse(has_boss({"monsters": ["x", None]}))
        self.assertFalse(has_boss({"monsters": None}))


class VisibilityTests(unittest.TestCase):
    def test_live_while_boss_in_quest_then_lingers_then_hides(self):
        v = Visibility(linger_s=10)
        self.assertTrue(v.update(snap("quest", boss=True), 0))
        self.assertEqual(v.mode, "live")
        self.assertTrue(v.update(snap("ended"), 5))
        self.assertTrue(v.update(snap("ended"), 14))
        self.assertFalse(v.update(snap("ended"), 15.5))
        self.assertIsNone(v.mode)

    def test_quest_resuming_cancels_linger(self):
        v = Visibility(linger_s=10)
        v.update(snap("quest", boss=True), 0)
        v.update(snap("ended"), 1)
        v.update(snap("quest", boss=True), 5)
        self.assertTrue(v.update(snap("ended"), 12))
        self.assertTrue(v.update(snap("ended"), 21))
        self.assertFalse(v.update(snap("ended"), 23))

    def test_hidden_without_boss_or_when_game_gone(self):
        v = Visibility()
        self.assertFalse(v.update(snap("quest"), 0))
        self.assertFalse(v.update(snap("village"), 1))
        v.update(snap("quest", boss=True), 2)
        self.assertFalse(v.update(snap("no_emulator"), 3))
        self.assertFalse(v.update(None, 4))

    def test_idle_history_shows_while_history_exists(self):
        have = [True]
        v = Visibility(linger_s=0, idle_history=True, has_history=lambda: have[0])
        self.assertTrue(v.update(snap("village"), 0))
        self.assertEqual(v.mode, "history")
        have[0] = False
        self.assertFalse(v.update(snap("village"), 1))
        have[0] = True
        v.update(snap("village"), 2)
        self.assertFalse(v.update(snap("quest"), 3))

    def test_history_checker_failure_counts_as_empty(self):
        def boom():
            raise RuntimeError

        v = Visibility(idle_history=True, has_history=boom)
        self.assertFalse(v.update(snap("village"), 0))

    def test_food_mode_enters_and_leaves(self):
        v = Visibility(idle_history=False)
        self.assertTrue(v.update(snap("village", kitchen=True), 0))
        self.assertEqual(v.mode, "food")
        self.assertFalse(v.update(snap("village"), 1))
        v.update(snap("village", kitchen=True), 2)
        self.assertTrue(v.update(snap("quest", boss=True), 3))
        self.assertEqual(v.mode, "live")
        v.update(snap("village", kitchen=True), 4)
        self.assertFalse(v.update(snap("no_game"), 5))

    def test_food_leaving_to_idle_history(self):
        v = Visibility(idle_history=True, has_history=lambda: True)
        v.update(snap("village", kitchen=True), 0)
        self.assertTrue(v.update(snap("village"), 1))
        self.assertEqual(v.mode, "history")

    def test_live_lingers_into_history(self):
        v = Visibility(linger_s=5, idle_history=True, has_history=lambda: True)
        v.update(snap("quest", boss=True), 0)
        v.update(snap("ended"), 1)
        self.assertTrue(v.update(snap("ended"), 7))
        self.assertEqual(v.mode, "history")


if __name__ == "__main__":
    unittest.main()
