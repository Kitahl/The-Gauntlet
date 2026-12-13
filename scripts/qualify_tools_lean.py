"""Local deterministic regression. No provider, hidden set, or production state."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
F = ROOT / "gauntlet_host/foundry"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lean", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    log = []

    def run(name, cmd, timeout=165):
        start = time.monotonic()
        proc = subprocess.run(cmd, encoding="utf8", capture_output=True, timeout=timeout, cwd=ROOT)
        log.append(
            dict(
                case=name,
                command=list(map(str, cmd)),
                exit=proc.returncode,
                wall=time.monotonic() - start,
                out=proc.stdout,
                err=proc.stderr,
            )
        )
        args.out.write_text(json.dumps(log, indent=2), encoding="utf8")
        print(name, proc.returncode, round(log[-1]["wall"], 2), flush=True)
        return proc

    if not __debug__:
        raise RuntimeError("Assertions required")
    run("pin", ["git", "rev-parse", "HEAD"])
    run("lean", [args.lean, "--version"])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.json"
        fixture = Path(tmp) / "Test.lean"

        def check(name, body, expected):
            src = (
                (F / "FoundryStep.lean").read_text(encoding="utf8")
                + "\n"
                + body
                + "\n"
                + (F / "Replay.lean").read_text(encoding="utf8")
            )
            fixture.write_text(src, encoding="utf8")
            log.append(dict(source_sha256=hashlib.sha256(src.encode()).hexdigest(), source=body))
            proc = run(name, [args.lean, fixture])
            if expected:
                assert (
                    proc.returncode == 0
                    and "FOUNDRY_REPLAY_OK" in proc.stdout
                    and expected in proc.stdout
                ), proc.stdout
            else:
                assert proc.returncode != 0 and "FOUNDRY_REPLAY_OK" not in proc.stdout, proc.stdout
            return proc.stdout

        def prove(name, stmt, lemmas, flags, expected):
            packet = dict(statement=stmt, lemmas=lemmas)
            if expected:
                flags = [*flags, "--export-proof"]
            path.write_text(json.dumps(packet))
            log.append(dict(input=packet))
            proc = run(
                name,
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "gauntlet_host.cli",
                    "foundry",
                    "prove",
                    "--input",
                    path,
                    "--lean",
                    args.lean,
                    "--replay",
                    *flags,
                ],
            )
            assert proc.returncode == 0, proc.stderr
            obj = json.loads(proc.stdout)
            assert not obj["evidence"]["can_release"]
            result = obj["advice"]
            assert result["status"] != "TIMEOUT" and result["winner"] == expected, result
            if expected:
                assert result["independent_replay"] == "PASSED"
                assert result["proof"]["replay"] == "PASSED"
                assert result["proof"]["declaration"].startswith("theorem originalGoal : ")
            else:
                assert result["status"] == "UNKNOWN" and "error:" in result["diagnostics"]
            return result

        def forall(names, body):
            for n in reversed(names):
                body = ["∀", n, "Prop", body]
            return body

        def arrow(*terms):
            t = terms[-1]
            for a in reversed(terms[:-1]):
                t = ["→", a, t]
            return t

        nested = forall("ABC", arrow(["∧", "A", ["∧", "B", "C"]], ["∧", "C", ["∧", "A", "B"]]))
        chained = forall(
            "ABCDE",
            arrow(
                arrow("A", "B"),
                arrow("C", "D"),
                arrow("B", "D", "E"),
                "A",
                "C",
                ["∧", "E", ["∨", "D", "A"]],
            ),
        )
        for name, s, lemmas, flag in [
            ("FO-01", nested, ["And.intro", "And.left", "And.right"], "--project"),
            ("FO-02", chained, ["And.intro", "Or.inl", "Or.inr"], "--chain"),
        ]:
            prove(name + "-stock", s, lemmas, ["--stock"], None)
            r = prove(name, s, lemmas, [flag], "fallback")
            assert "backtracked" not in r["diagnostics"] and "derived" in r["diagnostics"]
        prove(
            "ROUTE-01",
            forall("AB", arrow("A", "B", ["∧", "B", "A"])),
            ["And.intro"],
            ["--project", "--chain"],
            "stock",
        )
        prove(
            "FO-02-converse", forall("AB", arrow(arrow("A", "B"), "B", "A")), [], ["--chain"], None
        )
        check(
            "FO-03",
            (ROOT / "tests/lean/Shared.lean").read_text(encoding="utf8"),
            "localFact:backtracked",
        )
        check(
            "FO-04",
            (ROOT / "tests/lean/Budget.lean").read_text(encoding="utf8"),
            "FOUNDRY_BUDGET_RESTORED_4",
        )
        check(
            "EV-02-changed",
            "theorem originalGoal : True := True.intro\ndef frozenTarget : Prop := False",
            None,
        )
        check(
            "EV-02-axiom",
            "axiom bad : False\ntheorem originalGoal : False := bad\ndef frozenTarget : Prop := False",
            None,
        )
        check(
            "EV-02-wrapper",
            "theorem wrapper : True := True.intro\ntheorem originalGoal : True := wrapper\ndef frozenTarget : Prop := True",
            None,
        )
        check(
            "EV-02-hole",
            "theorem originalGoal : False := by sorry\ndef frozenTarget : Prop := False",
            None,
        )
        check(
            "EV-02-cycle",
            "theorem wrapper : False := originalGoal\ntheorem originalGoal : False := wrapper\ndef frozenTarget : Prop := False",
            None,
        )
        check(
            "FO-03-incompatible",
            "theorem originalGoal : ∀ P Q : Type → Prop, P Nat → Q Int → ∃ T : Type, P T ∧ Q T := by\n  intro P Q n q\n  foundry_goal_search both 32 [Exists.intro,And.intro]\ndef frozenTarget : Prop := ∀ P Q : Type → Prop, P Nat → Q Int → ∃ T : Type, P T ∧ Q T",
            None,
        )


if __name__ == "__main__":
    main()
