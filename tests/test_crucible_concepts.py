import unittest
from time import monotonic

from gauntlet_host.crucible_concepts import synthesize
from gauntlet_host.crucible_writer import evaluate


def make(lengths, key, reverse, turn=False):
    # Build labels directly by sorting, independent of the generator and its VM.
    lines = ["6" * key + "8" * (12 - key)]
    selected = sorted(lengths, reverse=reverse)[key - 1]
    for n in lengths:
        lines.append("8" * (10 - n) + "6" + "4" * n + "6")

    def render(cols):
        return cols if turn else ["".join(line) for line in zip(*cols)]

    return dict(
        x=render(lines),
        y=render(
            [line.replace("4", "6") if line.count("4") == selected else line for line in lines]
        ),
    )


class ConceptTests(unittest.TestCase):
    def test_learn_opposite_orders_and_transpose(self):
        for reverse in (False, True):
            demos = [make([4, 2, 5], 1, reverse), make([4, 6, 2, 3], 2, reverse, True)]
            test = make([4, 3, 1, 2, 5], 2, reverse, True)
            deadline = monotonic() + 5
            candidates = list(synthesize(demos, deadline))
            self.assertTrue(candidates)
            for source, rule in candidates:
                self.assertEqual(rule["feature"], "long" if reverse else "short")
                self.assertEqual(
                    evaluate(source, demos, test["x"], True, deadline)["prediction"], test["y"]
                )

    def test_same_input_cannot_require_opposite_orders(self):
        self.assertFalse(
            list(synthesize([make([3, 1, 5], 1, b) for b in (True, False)], monotonic() + 5))
        )

    def test_period_skips_unaligned_color(self):
        demos = [
            dict(
                x=["909000600", "000000000", "110000000"], y=["606060600", "000000000", "111111111"]
            ),
            dict(
                x=["202005000", "000000000", "000000000"], y=["202025202", "000000000", "000000000"]
            ),
        ]
        deadline = monotonic() + 5
        candidates = list(synthesize(demos, deadline))
        self.assertTrue(candidates)
        for source, rule in candidates:
            self.assertEqual(rule["stop"], "aligned")
            self.assertEqual(
                evaluate(source, demos, ["300300400", "000000000"], True, deadline)["prediction"],
                ["400400400", "000000000"],
            )

    def test_resize_and_timeout(self):
        self.assertFalse(list(synthesize([dict(x=["0"], y=["00"])], monotonic() + 1)))
        with self.assertRaises(TimeoutError):
            list(synthesize([make([1, 3], 1, True)], 0))
