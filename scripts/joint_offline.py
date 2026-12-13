"""Run from the Bastion root with PYTHONPATH set to the checkout. No provider imports."""

import argparse
import json
import logging
import subprocess
import sys
import zipfile
from pathlib import Path

from gauntlet_host.merged import solve
from gauntlet_host.specialist import digest


def main(a, out):
    out.mkdir(parents=True, exist_ok=False)

    def save(name, r):
        with (out / name).open("x", encoding="utf8") as f:
            json.dump(r, f, indent=2)

    def read(name):
        return json.loads((a / name).read_text(encoding="utf8"))

    def grid(g):
        return ["".join(map(str, row)) for row in g]

    cfg = read("locked.json")
    import hashlib

    for k, v in cfg["files"].items():
        if hashlib.sha256((a / k).read_bytes()).hexdigest() != v:
            raise ValueError(k)
    sys.path.insert(0, str(a / ".deps"))
    import arc_agi
    from arcengine import GameAction

    def frame(obs):
        return dict(
            grid=["".join(format(int(v), "X") for v in row) for row in obs.frame[-1]],
            state=obs.state.name,
            levels=obs.levels_completed,
        )

    def play(moves, adaptive):
        arc = arc_agi.Arcade(
            operation_mode=arc_agi.OperationMode.OFFLINE,
            logger=logging.getLogger("offline"),
            environments_dir=str(a / "environment_files"),
            recordings_dir=str(out / "local"),
        )
        game = arc.make(cfg["game"], seed=cfg["seed"])
        frames = [frame(game.observation_space)]

        def click(x, y):
            frames.append(frame(game.step(GameAction.ACTION6, data={"x": x, "y": y})))
            return frames[-1]

        result = solve(
            dict(domain="game", frame=frames[0], moves=moves),
            step=click,
            adaptive=adaptive,
            slots=12,
            seconds=60,
        )
        return result, frames

    games = {}
    for effort in ["low", "high"]:
        old = [
            json.loads(line)
            for line in (a / ("live-" + effort + ".jsonl")).read_text().splitlines()
        ]
        old = [x for x in old if x["name"] == "game_step"]
        moves = [[x["args"]["x"], x["args"]["y"]] for x in old[1:]]
        result, frames = play(moves, False)
        if not all(
            all(old[i]["result"][k] == v for k, v in state.items())
            for i, state in enumerate(frames)
        ):
            raise ValueError
        games[effort] = result
    games["adaptive"], frames = play([], True)
    save("game.json", games)
    print([(k, v["status"], v["final"]) for k, v in games.items()])
    z = zipfile.ZipFile(a / "arc2.zip")

    def task(k):
        return json.loads(
            z.read(next(n for n in z.namelist() if n.endswith("/evaluation/" + k + ".json")))
        )

    rows = {}
    sealed = {effort: read("sealed-" + effort + ".json")["answers"] for effort in ("low", "high")}
    for k in cfg["ids"]:
        puzzle = task(k)
        demos = [dict(x=grid(r["input"]), y=grid(r["output"])) for r in puzzle["train"]]
        rows[k] = []
        resize = any((len(d["x"]), len(d["x"][0])) != (len(d["y"]), len(d["y"][0])) for d in demos)
        for i, test in enumerate(puzzle["test"]):
            packet = dict(domain="grid", examples=demos, query=grid(test["input"]))
            by_arm = {"crucible": solve(packet, crucible=True, slots=24, seconds=60)}
            for arm in ("fixed", "adaptive", "reflection"):
                if resize:
                    by_arm[arm] = dict(
                        status="UNSUPPORTED_SIZE_CHANGE", final=dict(submission=None)
                    )
                else:
                    by_arm[arm] = solve(
                        packet,
                        adaptive=arm != "fixed",
                        symmetry=arm == "reflection",
                        slots=24,
                        seconds=60,
                    )
            for effort, answers in sealed.items():
                drafts = answers.get(k, [])
                draft = drafts[i] if i < len(drafts) else None
                if draft is None:
                    by_arm["draft_" + effort] = dict(status="NO_DRAFT", final=dict(submission=None))
                    continue
                by_arm["draft_" + effort] = solve(
                    dict(packet, incumbent=draft), crucible=resize, slots=24, seconds=60
                )
                if by_arm["draft_" + effort]["final"]["submission"] != draft:
                    raise ValueError("submission changed")
            rows[k].append(by_arm)
    save("frozen.json", rows)
    result = dict(
        seal=digest(rows),
        model_calls=0,
        revision=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        cases={},
        test_scope="ALL_INPUTS",
    )
    for k, queries in rows.items():
        tests = [dict(input=grid(t["input"]), output=grid(t["output"])) for t in task(k)["test"]]
        summary = {
            arm: score_inputs(tests, [q[arm]["final"]["submission"] for q in queries])
            for arm in queries[0]
        }
        for effort, answers in sealed.items():
            drafts = answers.get(k, [])
            summary[effort] = score_inputs(tests, drafts + [None] * (len(tests) - len(drafts)))
        result["cases"][k] = summary
    save("scores.json", result)


def score_inputs(tests, predictions):
    """A task earns exact credit only if every first submission matches."""
    if not tests or len(predictions) != len(tests):
        raise ValueError("one prediction or explicit abstention per input required")
    inputs = [
        grid_errors(t["input"], t["output"], p) for t, p in zip(tests, predictions, strict=True)
    ]
    return dict(exact=all(t["exact"] for t in inputs), inputs=inputs)


def grid_errors(initial, gold, prediction):
    """Compare exact outputs even when the task changes dimensions."""
    if prediction is None:
        return dict(exact=False, abstained=True)

    def shape(grid):
        return tuple(map(len, grid))

    result = dict(exact=prediction == gold)
    if shape(prediction) != shape(gold):
        return dict(result, dimension_mismatch=True, edit_breakdown_available=False)
    if shape(initial) != shape(gold):
        return dict(
            result,
            dimension_mismatch=False,
            edit_breakdown_available=False,
            wrong_output_cells=sum(
                a != b for ra, rb in zip(prediction, gold) for a, b in zip(ra, rb)
            ),
        )
    triples = [
        (i, a, b) for ri, ra, rb in zip(initial, prediction, gold) for i, a, b in zip(ri, ra, rb)
    ]
    return dict(
        result,
        missed=sum(i == a != b for i, a, b in triples),
        extra=sum(i == b != a for i, a, b in triples),
        wrong_value=sum(len({i, a, b}) == 3 for i, a, b in triples),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.archive.resolve(), args.output.resolve())
