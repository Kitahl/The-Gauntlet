import unittest
from itertools import permutations

from gauntlet_host.foundry.ordering import solve


class Scales(unittest.TestCase):
    def check(self, clues, asked, names=("pens", "pads", "cases")):
        s = (
            "An office shop offers three products: "
            + ", ".join(names[:-1])
            + ", and "
            + names[-1]
            + ". "
        )
        s += (
            ". ".join(clues)
            + ".\nOptions:\n"
            + "\n".join(
                f"({letter}) The {item} are the {asked}" for letter, item in zip("ABC", names)
            )
        )
        return solve({"ordering": {"question": s}})

    def test_permutations(self):
        for x, y, z in permutations(["pens", "pads", "cases"]):
            clues = [
                f"The {y} are more expensive than the {x}",
                f"The {y} are less expensive than the {z}",
            ]
            for word, want in [
                ("cheapest", x),
                ("second-most expensive", y),
                ("most expensive", z),
                ("third-cheapest", z),
            ]:
                self.assertEqual(self.check(clues, word)["answer"], want)

    def test_other_scalars(self):
        self.assertEqual(
            self.check(["The pens are the second-heaviest"], "second-lightest")["answer"], "pens"
        )
        self.assertEqual(
            self.check(["The pads are the tallest"], "third-shortest")["answer"], "pads"
        )
        self.assertEqual(
            self.check(
                ["The pens are the priciest", "The cases are the most expensive"], "cheapest"
            )["status"],
            "UNSAT",
        )
        self.assertEqual(
            self.check(["The cases are the most expensive"], "cheapest")["status"], "AMBIGUOUS"
        )

    def test_abstain_mixed_or_incomplete(self):
        for clue in [
            "The pens are cheaper than the cases sometimes",
            "The cases are the lightest",
            "The pads are as expensive as the pens",
        ]:
            with self.assertRaises(ValueError):
                self.check([clue], "most expensive")
