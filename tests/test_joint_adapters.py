import unittest

from gauntlet_host.joint import run
from gauntlet_host.joint_game import Game
from gauntlet_host.joint_grid import Grid


class Adapters(unittest.TestCase):
    def test_cycle(self):
        def f(c):
            return dict(grid=[c], state="ACTIVE", levels=0)

        states = iter([f("1"), f("0")])
        r = run(
            Game(f("0"), [[0, 0]] * 4, lambda x, y: next(states)),
            adaptive=False,
            slots=4,
            seconds=2,
        )
        self.assertEqual(r["status"], "VISIBLE_CYCLE")
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(r["final"]["hidden_state"], "UNKNOWN")

    def test_all_demos(self):
        d = [dict(x=["111"], y=["111"]), dict(x=["101"], y=["111"])]
        r = run(Grid(d, ["202"]), adaptive=True, slots=2, seconds=2)
        self.assertEqual(r["history"][0]["observation"]["errors"], [0, 1])
        self.assertEqual(r["final"]["submission"], ["222"])
        self.assertFalse(r["can_release"])

    def test_disagree(self):
        r = run(Grid([dict(x=["111"], y=["111"])], ["101"]), adaptive=True, slots=2, seconds=2)
        self.assertEqual(r["final"]["foil_advisory"], "DISAGREEMENT")
        self.assertIsNone(r["final"]["submission"])

    def test_key_rejected(self):
        with self.assertRaises(ValueError):
            Grid([dict(x=["0"], y=["1"], gold=["1"])], ["0"])
