"""Small, author-written development controls. Never invokes a model."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--lean", required=True, type=Path)
    a = p.parse_args()
    log = {
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "runs": [],
    }

    def goal(names, *terms):
        result = terms[-1]
        for t in reversed(terms[:-1]):
            result = ["→", t, result]
        for n in reversed(names):
            result = ["∀", n, "Prop", result]
        return result

    ands = ["And.intro", "And.left", "And.right"]
    cases = [
        ("pair", goal("XYZ", ["∧", ["∧", "X", "Y"], "Z"], ["∧", "Z", "Y"]), ands, True),
        (
            "forward",
            goal("WXYZ", "W", ["→", "W", "X"], ["→", "X", "Y"], ["→", "Y", "Z"], ["∧", "Z", "X"]),
            ["And.intro"],
            True,
        ),
        (
            "joint",
            goal("PQRS", ["∧", "P", "Q"], ["→", "P", "R"], ["→", "Q", "S"], ["∧", "R", "S"]),
            ands,
            True,
        ),
        ("simple", goal("PQ", "P", ["∨", "Q", "P"]), ["Or.inr"], True),
        ("invalid", goal("XYZ", ["∧", "X", "Z"], ["→", "Y", "Z"], "Y"), ands, False),
    ]
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "p.json"

        def run(case, arm, packet, argv):
            path.write_text(json.dumps(packet))
            cmd = [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "gauntlet_host.cli",
                *argv,
                "--input",
                str(path),
            ]
            start = time.monotonic()
            r = subprocess.run(cmd, capture_output=True, encoding="utf8", timeout=165, cwd=ROOT)
            elapsed = time.monotonic() - start
            row = dict(
                case=case,
                arm=arm,
                input=packet,
                cmd=cmd,
                seconds=elapsed,
                code=r.returncode,
                err=r.stderr,
                result=json.loads(r.stdout) if r.stdout else None,
            )
            log["runs"].append(row)
            a.out.write_text(json.dumps(log, indent=2), encoding="utf8")
            assert r.returncode == 0, r.stderr
            doc = row["result"]
            assert not doc["evidence"]["can_release"]
            return doc

        hs = list("uvwxyz")

        def probe(k, count, cost):
            return dict(
                id=k,
                cost=cost,
                applicable=True,
                predictions={h: "MET" if i < count else "NOT_MET" for i, h in enumerate(hs)},
            )

        for cost, expected in [(1, "left"), (3, "right")]:
            packet = dict(
                contrast_plan=dict(
                    hypotheses=hs,
                    probes=[probe("left", 1, cost), probe("right", 3, 2)],
                    observations=[],
                    remaining_budget=3,
                )
            )
            for arm in ("baseline", "bound"):
                doc = run(
                    "cost" + str(cost),
                    arm,
                    packet,
                    ["diagnose"] + ([] if arm == "baseline" else ["--consistent"]),
                )
                choice = (
                    doc["advice"]["contrast_plan"]["next_probe"]
                    if arm == "baseline"
                    else doc["final_answer"]["choice"]
                )
                assert choice["id"] == expected and choice["separated_pairs"] == (
                    5 if cost == 1 else 9
                )
        for i, (name, stmt, lemmas, valid) in enumerate(cases):
            arms = [("stock", ["--stock"]), ("both", ["--project", "--chain"])]
            if i % 2:
                arms.reverse()
            for arm, flags in arms:
                doc = run(
                    name,
                    arm,
                    dict(statement=stmt, lemmas=lemmas),
                    ["foundry", "prove", "--lean", str(a.lean), "--replay", *flags],
                )
                info = doc["advice"]
                print(name, arm, info["status"], info.get("winner"), flush=True)
                if info["status"] == "CHECKED":
                    assert valid and info["independent_replay"] == "PASSED"
                else:
                    assert info["status"] in ("UNKNOWN", "TIMEOUT")


if __name__ == "__main__":
    main()
