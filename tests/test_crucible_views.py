import unittest

from gauntlet_host.crucible_views import Inapplicable, execute, replay
from gauntlet_host.merged import solve


class ViewTests(unittest.TestCase):
    def test_advance(self):
        # Down-facing wedge moves to the left. Preserve its two wings.
        with self.assertRaises(Inapplicable):
            execute(["00000", "00000", "00202", "02020", "00000"], ("follow",))
        g = ["0000000", "0000000", "0000202", "0200020", "0000000"]
        y = ["0000000", "0000000", "0020000", "0200000", "0020000"]
        self.assertEqual(execute(g, ("follow",)), y)
        self.assertIsNone(replay([dict(x=g, y=y), dict(x=g, y=g)], g, ("follow",))["prediction"])

    def test_multi_piece_gap(self):
        g = ["7777000", "7007000", "7777000", "0000000", "0300030"]
        y = ["7777", "7337", "7777"]
        self.assertEqual(execute(g, ("inlay",)), y)
        packet = dict(
            domain="grid",
            examples=[dict(x=g, y=y)],
            query=[u.replace("3", "4") for u in g],
            synthesize=True,
            evolve="guided",
            writer="discover",
        )
        result = solve(packet, crucible=True, slots=24, seconds=15)
        self.assertEqual(result["final"]["submission"], ["7777", "7447", "7777"])
        self.assertFalse(result["final"]["verified"])
        self.assertFalse(result["can_clear_soul"] or result["can_execute"] or result["can_release"])
        self.assertEqual(result["model_calls"], 0)
        self.assertLessEqual(result["attempts"], 24)

    def test_thin_tile(self):
        with self.assertRaises(Inapplicable):
            execute(["00", "00", "10"], ("tiles", "auto", False))
