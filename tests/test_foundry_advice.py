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


class FoundryTests(unittest.TestCase):
    def test_partial(self):
        p = dict(features=["a"], effect="x", worlds=[dict(bits="1", observed=None)])
        self.assertEqual(invoke(p, "foundry", "feature-causes")["status"], "PARTIAL_EFFECT_LEDGER")

    def test_route(self):
        from unittest.mock import patch

        q = ["w", "goal"]
        a = ["w", "a"]
        p = dict(
            goal=q, catalog=[dict(id="top", head=q, body=[a]), dict(id="base", head=a, body=[])]
        )
        args = ("foundry", "recall-premises", "--lean", str(Path.cwd() / "lean"))
        with patch(
            "gauntlet_host.foundry.premise_recall._check", return_value={"status": "TIMEOUT"}
        ) as check:
            self.assertEqual(invoke(p, *args)["mode"], "typed")
            r = invoke(p, *args, "--joint")
            self.assertEqual(set(r["route"]), {"top", "base"})
            self.assertEqual(r["status"], "UNKNOWN_CHECK_NOT_PASSED")
            self.assertIn("#check (recallProof :", check.call_args.args[1])
            p["goal"] = ["other", "goal"]
            self.assertEqual(invoke(p, *args, "--joint")["checker_calls"], 0)
            self.assertEqual(check.call_count, 2)
