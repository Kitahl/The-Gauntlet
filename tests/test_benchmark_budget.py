import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from gauntlet_host.benchmark_budget import ARMS, SessionBudget, Stop


class Fake:
    hard_single_request = True

    def __init__(self):
        self.sent = []
        self.reply = dict(input_tokens=4, output_tokens=6, ok=True)

    def bound_input(self, *args):
        return 4

    def send_once(self, *args):
        self.sent.append(args)
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


class BudgetTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.p = Path(d.name) / "limit.db"
        self.args = dict(model="fixture", effort="low", cases=["x"], total=60)
        self.adapter = Fake()

    def open(self):
        return SessionBudget.create(self.p, "run", closed=False, **self.args)

    def send(self, b, key="1", arm=ARMS[0], role="solve"):
        return b.call(
            self.adapter,
            request=key,
            arm=arm,
            problem="x",
            role=role,
            payload="ask",
            output_limit=6,
        )

    def test_current_session_locked(self):
        b = SessionBudget.create(self.p, "run", **self.args, prior=75)
        with self.assertRaises(Stop):
            self.send(b)
        self.assertEqual(b.report()["available"], 0)
        self.assertFalse(self.adapter.sent)
        with self.assertRaises(FileExistsError):
            self.open()
        with self.assertRaises(Stop):
            SessionBudget(self.p, "other")

    def test_integrations_and_retry(self):
        b = self.open()
        self.adapter.reply = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.send(b, role="integration")
        self.adapter.reply = dict(input_tokens=4, output_tokens=6, ok=False)
        self.send(SessionBudget(self.p, "run"), "2", role="retry")
        with self.assertRaises(Stop):
            self.send(b, "3")
        for i, arm in enumerate(ARMS[1:]):
            for n in range(2):
                self.send(b, f"{i}-{n}", arm)
        with self.assertRaises(Stop):
            self.send(b, "another", ARMS[-1])
        self.assertEqual(len(self.adapter.sent), 6)
        self.assertEqual(b.report()["charged"], 60)
        self.assertEqual(b.report()["attempts"][0]["status"], "UNKNOWN")

    def test_parallel(self):
        b = self.open()

        def attempt(i):
            try:
                self.send(SessionBudget(self.p, "run"), str(i))
            except Stop:
                return 0
            return 1

        with ThreadPoolExecutor(max_workers=5) as pool:
            self.assertEqual(sum(pool.map(attempt, range(12))), 2)
        self.assertEqual(b.report()["charged"], 20)

    def test_matched_offline_dry_run(self):
        import json

        from gauntlet_host.specialist import digest
        from gauntlet_host.specialist_trial import compare

        class Local:
            def read(self):
                return dict(grid=["00000", "01200", "00000"], levels=0, state="ACTIVE")

            def click(self, x, y):
                result = self.read()
                result["grid"][1] = "00200"
                return result

        case = dict(
            id="fixture",
            prompt="fixture",
            spec=dict(
                frame=Local().read(),
                excluded=[],
                rules={"a": {"color": "1"}, "b": {"color": "2"}},
                remaining_budget=2,
            ),
        )
        self.args["cases"] = [digest(case)]
        b = self.open()
        trial = compare(b, self.adapter, [case], environment=lambda k: Local(), output_limit=6)
        self.assertEqual(
            [len(json.loads(x[2])["observations"]) for x in self.adapter.sent], [0, 1, 2]
        )
        self.assertEqual(trial["budget"]["charged"], 30)
        self.assertEqual([x["arm"] for x in trial["budget"]["attempts"]], list(ARMS))
        with self.assertRaises(Stop):
            compare(b, self.adapter, [case], environment=lambda k: Local(), output_limit=6)

    def test_duplicate_and_caps(self):
        b = self.open()
        self.send(b)
        with self.assertRaises(Stop):
            self.send(b)
        self.adapter.hard_single_request = False
        with self.assertRaises(Stop):
            self.send(b, "retry")
        self.assertEqual(len(self.adapter.sent), 1)

    def test_malformed_usage_crash(self):
        b = self.open()
        self.adapter.reply = dict(input_tokens=True, output_tokens=2, ok=True)
        with self.assertRaises(ValueError):
            self.send(b)
        self.adapter.reply = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.send(b, "2")
        self.assertEqual(SessionBudget(self.p, "run").report()["charged"], 20)

    def test_breach_locks_all(self):
        b = self.open()
        self.adapter.reply = dict(input_tokens=5, output_tokens=6, ok=True)
        with self.assertRaises(Stop):
            self.send(b)
        with self.assertRaises(Stop):
            self.send(b, "2", ARMS[1])
        self.assertEqual(b.report()["charged"], 11)

    def test_fewer_tokens_and_subsets(self):
        b = self.open()
        self.adapter.reply = dict(
            input_tokens=4,
            cached_input_tokens=3,
            output_tokens=2,
            reasoning_output_tokens=2,
            ok=True,
        )
        self.send(b)
        self.assertEqual(b.report()["charged"], 6)
