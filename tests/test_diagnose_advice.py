import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from gauntlet_host.cli import main


def invoke(packet, *args):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "packet.json"
        path.write_text(json.dumps(packet), encoding="utf8")
        output = StringIO()
        with redirect_stdout(output):
            assert main([*args, "--input", str(path)]) == 0
        result = json.loads(output.getvalue())
        assert result["authority"] == "ADVISORY_ONLY"
        assert result["can_execute"] is result["can_clear_soul"] is False
        assert list(Path(tmp).iterdir()) == [path]
        return result["advice"]


class DiagnosisTests(unittest.TestCase):
    def test_distinguish(self):
        def probe(name, cost, b):
            return dict(id=name, cost=cost, applicable=True, predictions={"a": "MET", "b": b})

        p = dict(
            hypotheses=["a", "b"],
            remaining_budget=3,
            observations=[],
            probes=[probe("x", 2, "NOT_MET"), probe("y", 1, "NOT_MET"), probe("z", 1, "MET")],
        )

        def check(rows):
            p["observations"] = rows
            r = invoke({"contrast_plan": p}, "diagnose")
            self.assertEqual(r["diagnosis"]["diagnosis"], "UNKNOWN_BLOCKED")
            return r["contrast_plan"]

        self.assertEqual(check([])["next_probe"]["id"], "y")
        for outcome in ("TIMEOUT", "NOT_MEASURED", "ERROR"):
            r = check([dict(id="y", outcome=outcome)])
            self.assertEqual(r["observations"][0]["outcome"], outcome)
            self.assertEqual(r["surviving_hypotheses"], ["a", "b"])
        self.assertEqual(check([dict(id="z", outcome="NOT_MET")])["status"], "MODEL_MISSPECIFIED")
