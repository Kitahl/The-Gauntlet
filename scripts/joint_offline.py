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
    for k in cfg["ids"]:
        demos = [dict(x=grid(r["input"]), y=grid(r["output"])) for r in task(k)["train"]]
        query = grid(task(k)["test"][0]["input"])
        packet = dict(domain="grid", examples=demos, query=query)
        rows[k] = {
            arm: solve(
                packet, adaptive=arm != "fixed", symmetry=arm == "reflection", slots=24, seconds=60
            )
            for arm in ("fixed", "adaptive", "reflection")
        }
        # Preservation controls. Never supply the frozen draft to candidate generation.
        for effort in ("low", "high"):
            draft = read("sealed-" + effort + ".json")["answers"][k][0]
            rows[k]["draft_" + effort] = solve(dict(packet, incumbent=draft), slots=24, seconds=60)
            if rows[k]["draft_" + effort]["final"]["submission"] != draft:
                raise ValueError("submission changed")
    save("frozen.json", rows)
    score(rows, task, read, save, grid)


def score(rows, task, read, save, grid):
    result = dict(
        seal=digest(rows),
        model_calls=0,
        revision=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        cases={},
    )
    for k, arms in rows.items():
        test = task(k)["test"][0]
        gold = grid(test["output"])
        initial = grid(test["input"])

        def errors(g):
            if g is None:
                return {"exact": False, "abstained": True}
            triples = [
                (i, a, b)
                for ri, ra, rb in zip(initial, g, gold, strict=True)
                for i, a, b in zip(ri, ra, rb, strict=True)
            ]
            return dict(
                exact=g == gold,
                missed=sum(i == a != b for i, a, b in triples),
                extra=sum(i == b != a for i, a, b in triples),
                wrong_value=sum(len({i, a, b}) == 3 for i, a, b in triples),
            )

        summary = {arm: errors(row["final"]["submission"]) for arm, row in arms.items()}
        for effort in ["low", "high"]:
            summary[effort] = errors(read("sealed-" + effort + ".json")["answers"][k][0])
        result["cases"][k] = summary
        print(
            k,
            summary,
            [(r["selected"], r["observation"]["errors"]) for r in arms["adaptive"]["history"]],
        )
    save("scores.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.archive.resolve(), args.output.resolve())
