"""Opt-in local Mastermind proposal / Foundry check loop. No provider dispatch."""

import argparse
import json
from pathlib import Path

from .diagnose.actions import _components
from .diagnose.decision import unique
from .joint import run
from .joint_game import Game
from .joint_lean import Lean
from .merged_grid import Synthesis
from .specialist import digest


class FeedbackGame(Game):
    """Explore changed regions first. A visible change is not a level reward."""

    def __init__(self, frame, moves, step):
        _components(frame)
        if (
            not callable(step)
            or not isinstance(moves, list)
            or len(moves) > 64
            or any(
                not isinstance(p, list)
                or len(p) != 2
                or any(type(v) is not int or not 0 <= v < 96 for v in p)
                for p in moves
            )
        ):
            raise ValueError("need local host callback and bounded moves")
        super().__init__(frame, moves, step)
        self.delta = []

    def generate(self, history, adaptive):
        base = super().generate(history, adaptive)
        if not adaptive or self.frame["state"] not in ("ACTIVE", "NOT_FINISHED"):
            return base
        used = [r["selected"] for r in history]
        return [p for p in self.delta if p not in used and p not in base] + base

    def check(self, choice, remaining):
        before = self.frame
        grid = before["grid"]
        x, y = choice
        if y >= len(grid) or x >= len(grid[0]):
            return dict(state="UNKNOWN", reason="OUT_OF_FRAME", actions=0)
        try:
            obs = super().check(choice, remaining)
            regions = _components(self.frame)
            if self.frame["levels"] < before["levels"]:
                raise ValueError
        except Exception as exc:
            self.frame = before
            return dict(
                state="UNKNOWN",
                reason="TIMEOUT" if isinstance(exc, TimeoutError) else "INVALID_OBSERVATION",
                actions=1,
            )
        new = self.frame["grid"]
        same = (len(grid), len(grid[0])) == (len(new), len(new[0]))
        self.delta = []
        if same:
            for r in sorted(regions, key=lambda r: (r["edge"], -r["size"])):
                a, b = r["x"], r["y"]
                if not r["edge"] and new[b][a] != grid[b][a]:
                    self.delta.append([a, b])
        return dict(obs, actions=1, changed_regions=self.delta)

    def finish(self, history, status):
        actions = sum(r["observation"].get("actions", 1) for r in history)
        confirmed = [
            r["observation"]["levels"] for r in history if r["observation"]["state"] == "OBSERVED"
        ]
        return dict(
            levels=confirmed[-1] - self.initial if confirmed else 0,
            actions=actions,
            hidden_state="UNKNOWN",
            outcome="UNKNOWN"
            if history and history[-1]["observation"]["state"] == "UNKNOWN"
            else "OBSERVED",
        )


def solve(
    packet,
    *,
    adaptive=True,
    slots=16,
    seconds=60,
    lean=None,
    step=None,
    symmetry=False,
    crucible=False,
):
    if not isinstance(packet, dict) or type(symmetry) is not bool or type(crucible) is not bool:
        raise ValueError("invalid packet")
    domain = packet.get("domain")
    fields = set(packet)
    if crucible:
        from .crucible import build

        adapter = build(packet, lean, symmetry)
    elif domain == "grid" and fields - {"incumbent"} == {"domain", "examples", "query"}:
        adapter = Synthesis(
            packet["examples"], packet["query"], packet.get("incumbent"), symmetry=symmetry
        )
    elif domain == "lean" and fields == {"domain", "statement"} and lean and not symmetry:
        adapter = Lean(packet["statement"], lean)
    elif domain == "game" and fields == {"domain", "frame", "moves"} and not symmetry:
        adapter = FeedbackGame(packet["frame"], packet["moves"], step)
    else:
        raise ValueError("unsupported input or missing host adapter")
    receipt = run(adapter, adaptive=adaptive, slots=slots, seconds=seconds)
    receipt.update(
        schema="crucible.v1" if crucible else "merged.v1",
        domain=domain,
        input_digest=digest(packet),
        model_calls=0,
        policy=dict(reflection=symmetry),
    )
    receipt["receipt_digest"] = digest(receipt)
    return receipt


def command(argv):
    parser = argparse.ArgumentParser(prog="merged")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--lean", type=Path)
    parser.add_argument("--fixed", action="store_true")
    parser.add_argument("--symmetry", action="store_true")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--crucible", action="store_true")
    parser.add_argument("--slots", type=int, default=16)
    parser.add_argument("--seconds", type=float, default=60)
    args = parser.parse_args(argv)
    try:
        if args.input.stat().st_size > 131072:
            raise ValueError("oversized input")
        packet = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        if args.lean and (not args.lean.is_absolute() or not args.lean.is_file()):
            raise ValueError("need absolute path to trusted Lean")
        row = solve(
            packet,
            adaptive=not args.fixed,
            slots=args.slots,
            seconds=args.seconds,
            lean=args.lean,
            symmetry=args.symmetry,
            crucible=args.crucible,
        )
    except (OSError, ValueError, RecursionError, TypeError) as exc:
        parser.error(str(exc) or "invalid input")
    if not args.trace:
        if args.crucible:
            row["full_digest"] = row.pop("receipt_digest")
            row["history_digest"] = digest(row.pop("history"))
            row["receipt_digest"] = digest(row)
        else:
            del row["history"]
    print(json.dumps(row))
    return 0
