import unittest

from gauntlet_host.arc_dev import Inapplicable
from gauntlet_host.crucible_evolution import discover, render, replay


class RelationTests(unittest.TestCase):
    def test_distinct_sources_keep_bindings(self):
        x = ["00200", "00000", "30880", "00880"]
        y = ["00200", "00000", "30280", "00880"]
        key = "evo:relation:largest:stamp:source"
        with self.assertRaises(Inapplicable):
            render(x, key)  # two rays claim the same destination
        x[0] = y[0] = "00020"
        y[2] = "30320"
        self.assertIn(key, discover([dict(x=x, y=y)]))
        self.assertEqual(render(x, key), y)
        self.assertIsNone(replay([dict(x=x, y=y), dict(x=x, y=x)], x, key)["prediction"])

    def test_slide_and_reject_ties(self):
        key = "evo:relation:smallest:move:source"
        self.assertEqual(render(["3300002", "0300000"], key), ["0000332", "0000030"])
        for x in (["30002"], ["33000", "00002"], ["3300102"]):
            with self.assertRaises(Inapplicable):
                render(x, key)
