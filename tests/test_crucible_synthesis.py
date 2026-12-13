"""Behavior of opt-in executable expression construction."""

import unittest

from gauntlet_host.arc_dev import Inapplicable
from gauntlet_host.crucible_synthesis import (
    bind,
    check_term,
    coordinate_terms,
    execute_term,
    layout,
    place,
)
from gauntlet_host.merged import solve


def stripes(s):
    return [v * 2 for v in s]


def diagonal(s):
    return ["".join(s[(i + j) % len(s)] for j in range(len(s))) for i in range(len(s))]


def task():
    return dict(
        domain="grid",
        examples=[dict(x=stripes(s), y=diagonal(s)) for s in ("1234", "416827")],
        query=stripes("90512"),
        synthesize=True,
    )


def stamps(a, b, gap=2):
    blank = "0" * 12
    marks = a + "0" * (gap - 1) + b + "0" * (11 - gap)
    seed = "0" * 5 + a * 2 + "0" * 5
    expected = "0" * 5 + a * 2 + b * 2 + "0" * 3
    return dict(x=[marks, blank, seed, seed, blank], y=[marks, blank, expected, expected, blank])


def run(p, slots=24):
    return solve(p, crucible=True, slots=slots, seconds=15)


class SynthesisTests(unittest.TestCase):
    def test_index_expression(self):
        p = task()
        r = run(p)
        self.assertEqual(r["final"]["submission"], diagonal("90512"))
        self.assertTrue(r["final"]["synthesis"]["checked"])
        self.assertLessEqual(r["attempts"], 24)
        self.assertFalse(r["final"]["verified"])
        self.assertFalse(r["can_clear_soul"] or r["can_release"] or r["can_execute"])
        self.assertEqual(r["model_calls"], 0)
        for h in r["history"]:
            if h["observation"].get("prediction"):
                self.assertEqual(execute_term(p["query"], h["selected"])[0], diagonal("90512"))

    def test_recombine_without_ring_opcode(self):
        p = task()
        examples = [dict(x=stripes("123"), y=["11111", "12221", "12321", "12221", "11111"])]
        terms = list(coordinate_terms(examples, dict(partial_terms=0, constraints=0)))
        self.assertTrue(
            any(execute_term(examples[0]["x"], t)[0] == examples[0]["y"] for t in terms)
        )
        self.assertTrue(all("rings" not in t for t in terms))
        with self.assertRaises(Inapplicable):
            execute_term(stripes("12" * 9), next(t for t in terms if ":row:2:" in t))
        self.assertIsNone(run(dict(p, query=["12", "34"]))["final"]["submission"])

    def test_no_replacement_or_extra_slots(self):
        p = task()
        base = run(dict(p, synthesize=False))
        self.assertNotIn("synthesis", base["final"])
        self.assertIsNone(base["final"]["submission"])
        self.assertEqual(run(p, 1)["attempts"], 1)
        self.assertFalse(run(p, 1)["final"]["synthesis"]["entered"])
        self.assertEqual(run(dict(p, incumbent=["6"]))["final"]["submission"], ["6"])
        for invalid in (True, "true", 1):
            packet = dict(p, gold="8") if invalid is True else dict(p, synthesize=invalid)
            with self.assertRaises(ValueError):
                run(packet)

    def test_native_search_can_spend_the_full_budget(self):
        p = task()
        p["examples"][1] = dict(x=stripes("41682"), y=diagonal("41682"))
        r = run(p)
        self.assertEqual(r["status"], "LIMIT")
        self.assertFalse(r["final"]["synthesis"]["entered"])
        self.assertIsNone(r["final"]["submission"])
        self.assertEqual(run(p, 26)["final"]["submission"], diagonal("90512"))

    def test_query_never_selects_terms(self):
        p = task()
        a = run(p)
        b = run(dict(p, query=stripes("1092")))
        self.assertEqual(
            [x["selected"] for x in a["history"]], [x["selected"] for x in b["history"]]
        )
        self.assertNotEqual(a["final"]["submission"], b["final"]["submission"])

    def test_replay_rejects_unsampled_error(self):
        p = task()
        p["examples"][1]["y"][-1] = "111111"
        r = check_term(p["examples"], p["query"], "synth:index:row:1:0:0:1:ij+")
        self.assertEqual(r["errors"][0], 0)
        self.assertGreater(r["errors"][1], 0)
        self.assertIsNone(r["prediction"])

    def test_anchor_join_and_color_transport(self):
        demo = [stamps("2", "3"), stamps("7", "9", 3)]
        q = stamps("5", "1")
        r = run(dict(domain="grid", examples=demo, query=q["x"], synthesize=True))
        self.assertEqual(r["final"]["submission"], q["y"])
        self.assertTrue(r["final"]["synthesis"]["checked"])
        with self.assertRaises(Inapplicable):
            bind(layout(stamps("2", "2")["x"]), "rank", "extent", "direct")

    def test_invalid_placements(self):
        g = stamps("2", "4")["x"]
        scene = layout(g)
        for positions in ([(0, 0, "1")], [(4, 2, "1")], [(2, -1, "2")], [(1, 2, "1"), (1, 3, "2")]):
            with self.assertRaises(Inapplicable):
                place(g, scene, positions, "clear")
