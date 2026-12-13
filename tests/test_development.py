"""Deterministic checks for the development-only loop."""

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gauntlet_host.development import Journal, step, validate
from gauntlet_host.research_dev import ResearchDev


def case():
    return dict(
        schema="bastion.d.v1",
        id="test",
        obligation="checked result",
        target="a" * 40,
        host="b" * 40,
        entry="research.ps1",
        acceptance="exact",
        actions=["check", "expensive", "patch"],
        budget=dict(actions=3, seconds=60, model_tokens=0),
        split="development",
        inputs={},
        baseline="c" * 64,
        blueprint="d" * 64,
    )


class Local:
    calls = 0

    def is_patch(self, action):
        return action == "patch"

    def prepare(self, case, action, previous, decision):
        return dict(revision=case["target"], argv=["local", action])

    def dispatch(self, p, seconds):
        self.calls += 1
        assert self.j.read()[-1]["kind"] == "RESERVED"
        return "OBSERVED", dict(answer=True), dict(proof=b"exact\r\n")


class Development(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "journal"
        self.local = Local()
        self.j = self.local.j = Journal(self.path, case(), create=True)

    def decision(self):
        return dict(
            head=self.j.read()[-1]["hash"],
            changes="which blocker",
            contrast=dict(
                hypotheses=["missing", "present"],
                probes=[
                    dict(
                        id=name,
                        cost=cost,
                        applicable=True,
                        predictions=dict(missing="NOT_MET", present="MET"),
                    )
                    for name, cost in [("expensive", 2), ("check", 1)]
                ],
                observations=[],
                remaining_budget=2,
            ),
        )

    def test_one_cheapest_and_preserved(self):
        r = step(self.j, self.local, self.decision())
        self.assertEqual(r["test"], "check")
        self.assertFalse(r["can_clear_soul"] or r["can_release"] or r["can_execute"])
        read = Journal(self.path, case()).query("check")
        self.assertEqual(len(read), 2)
        path = self.path / "objects" / read[-1]["body"]["artifacts"]["proof"]
        self.assertEqual(path.read_bytes(), b"exact\r\n")
        path.write_bytes(b"rewritten")
        with self.assertRaises(ValueError):
            self.j.read()

    def test_ambiguous_and_unknown_predictions(self):
        for value in ("UNKNOWN", "MET"):
            d = self.decision()
            for p in d["contrast"]["probes"]:
                p["predictions"]["missing"] = value
            with self.assertRaises(ValueError):
                step(self.j, self.local, d)
        self.assertEqual(self.local.calls, 0)

    def test_append_only(self):
        for cmd in ["DELETE FROM events", "UPDATE events SET kind='x'"]:
            with self.assertRaises(sqlite3.IntegrityError), self.j.lock() as db:
                db.execute(cmd)

    def test_stale_or_duplicate(self):
        d = self.decision()
        step(self.j, self.local, d)
        for old in (d, self.decision()):
            with self.assertRaises(ValueError):
                step(self.j, self.local, old)
        with self.assertRaises(ValueError):
            Journal(self.path, dict(case(), target="c" * 40))
        self.assertEqual(self.local.calls, 1)

    def test_crash_not_retried(self):
        with (
            patch.object(self.local, "dispatch", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            step(self.j, self.local, self.decision())
        with self.assertRaises(ValueError):
            step(Journal(self.path, case()), self.local, self.decision())
        self.assertEqual(self.j.read()[-1]["kind"], "RESERVED")

    def test_timeout_not_evidence(self):
        with patch.object(self.local, "dispatch", side_effect=TimeoutError):
            r = step(self.j, self.local, self.decision())
        self.assertEqual(r["state"], "UNKNOWN")
        head = self.j.read()[-1]["hash"]
        with self.assertRaises(ValueError):
            step(
                self.j, self.local, dict(head=head, action="patch", basis=[head], changes="repair")
            )
        self.assertEqual(self.local.calls, 0)

    def test_manifest(self):
        for c in [
            dict(case(), extra="key"),
            dict(case(), target="stale"),
            dict(case(), budget=dict(case()["budget"], model_tokens=1)),
        ]:
            with self.assertRaises(ValueError):
                validate(c)

    def test_patch_refuses_missing_native_receipts(self):
        adapter = ResearchDev(
            self.path / "dev", self.path / "kit", self.path / "tree", self.path / "lean"
        )
        with self.assertRaises((KeyError, ValueError)):
            adapter.prepare_patch(case(), {}, dict(basis=[]))

    def test_comparison(self):
        from test_benchmark_budget import Fake

        from gauntlet_host.benchmark_budget import ARMS, SessionBudget
        from gauntlet_host.development import compare
        from gauntlet_host.specialist import digest

        caps = dict(tokens_including_retries=90, actions=6, wall_seconds=5)
        freeze = dict(model="fixture", effort="low", permissions=["local"], caps_per_arm=caps)
        self.assertEqual(compare(freeze, {})["status"], "NOT_RUN")
        runs = {}
        for arm, n in (("ordinary_codex", 1), ("codex_with_D", 2)):
            b = SessionBudget.create(
                self.path / (arm + ".db"),
                arm,
                model="fixture",
                effort="low",
                cases=["one"],
                total=90,
                closed=False,
            )
            fake = Fake()
            for i in range(n):
                fake.reply["ok"] = i == n - 1
                b.call(
                    fake,
                    request=str(i),
                    arm=ARMS[0],
                    problem="one",
                    role="attempt",
                    payload="x",
                    output_limit=6,
                )
            runs[arm] = dict(
                session=arm,
                freeze=digest(freeze),
                model="fixture",
                permissions=["local"],
                caps=caps,
                accepted_patches=1,
                protected_regressions=0,
                interventions=0,
                actions=n,
                wall_ms=200,
                ledger=b.report(),
            )
        result = compare(freeze, runs)
        self.assertEqual(result["status"], "KEEP_CHECKS_ONLY")
        self.assertEqual(result["metrics"]["codex_with_D"]["tokens"], 20)
        runs["ordinary_codex"]["model"] = "other"
        with self.assertRaises(ValueError):
            compare(freeze, runs)

    def test_cli_query(self):
        import contextlib
        import io
        import json

        from gauntlet_host.cli import main

        step(self.j, self.local, self.decision())
        root = self.path.parent
        (root / "case.json").write_text(json.dumps(case()))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["development", "query", str(root), "--action", "check"]), 0)
        self.assertEqual(
            [json.loads(line)["kind"] for line in out.getvalue().splitlines()],
            ["RESERVED", "RESULT"],
        )

    def test_manifest_action_cap(self):
        c = case()
        c["budget"]["actions"] = 1
        self.j = self.local.j = Journal(self.path.parent / "capped", c, create=True)
        step(self.j, self.local, self.decision())
        d = self.decision()
        d["contrast"]["probes"].pop()
        with self.assertRaisesRegex(ValueError, "action budget"):
            step(self.j, self.local, d)

    def test_duplicate_request_alias(self):
        step(self.j, self.local, self.decision())
        d = self.decision()
        d["contrast"]["probes"].pop()
        with patch.object(
            self.local,
            "prepare",
            return_value=dict(revision=case()["target"], argv=["local", "check"]),
        ):
            with self.assertRaisesRegex(ValueError, "duplicate request"):
                step(self.j, self.local, d)

    def test_wall(self):
        with patch(
            "gauntlet_host.development.time.time",
            return_value=self.j.read()[0]["body"]["created"] + 61,
        ):
            with self.assertRaises(ValueError):
                step(self.j, self.local, self.decision())
        self.assertEqual(self.local.calls, 0)
