"""Infer a shared motion and pointwise substitution. Keep every tied hypothesis."""

from .merged_grid import Synthesis, apply
from .specialist import digest


def positions(g):
    return [(x, y) for y, row in enumerate(g) for x, c in enumerate(row) if c != "0"]


def propose(examples):
    # Each route preserves every foreground cell. Derive offsets from bounding boxes.
    offsets = set()
    palette = {}
    for e in examples:
        x, y = e["x"], e["y"]
        a, b = positions(x), positions(y)
        if not a and not b:
            continue
        if len(a) != len(b):
            return None
        dx, dy = (min(t[i] for t in b) - min(t[i] for t in a) for i in (0, 1))
        offsets.add((dx, dy))
        if len(offsets) > 1 or {(u + dx, v + dy) for u, v in a} != set(b):
            return None
        for u, v in a:
            c = x[v][u]
            target = y[v + dy][u + dx]
            if palette.setdefault(c, target) != target:
                return None
    if not offsets:
        return None
    dx, dy = offsets.pop()
    changes = ",".join(k + v for k, v in sorted(palette.items()) if k != v)
    if changes and (dx or dy):
        return f"translate:{dx},{dy}|recolor:{changes}"
    return None


class Composition(Synthesis):
    def __init__(self, p):
        super().__init__(p["examples"], p["query"], p.get("incumbent"))
        self.route = None

    def generate(self, history, adaptive):
        base = super().generate(history, True)
        if history and history[0]["observation"]["conflicts"]:
            if len(history) == 1:
                self.route = propose(self.examples)
            if self.route and not any(r["selected"] == self.route for r in history):
                return [self.route, *base] if adaptive else [*base, self.route]
        return base

    def check(self, rule, remaining):
        if "|" not in rule:
            return super().check(rule, remaining)
        shift, paint = rule.split("|")

        def execute(grid):
            return apply(apply(grid, shift), paint)

        conflicts = []
        errors = []
        for i, e in enumerate(self.examples):
            out = execute(e["x"])
            n = len(conflicts)
            conflicts.extend(
                [i, y, x]
                for y, row in enumerate(out)
                for x, c in enumerate(row)
                if c != e["y"][y][x]
            )
            errors.append(len(conflicts) - n)
        output = execute(self.query)
        clipped = len(positions(output)) != len(positions(self.query))
        seen = set("".join(r for e in self.examples for r in e["x"]))
        unseen = sorted(set("".join(self.query)) - seen - {"0"})
        return dict(
            state="OBSERVED",
            errors=errors,
            conflicts=conflicts,
            stress_failures={},
            requires=["same shift", "no clipping", "functional recoloring"],
            clipped=clipped,
            unseen=unseen,
            prediction=None if conflicts or clipped or unseen else output,
        )

    def finish(self, history, status):
        result = super().finish(history, status)
        groups = {}
        for row in history:
            prediction = row["observation"].get("prediction")
            if prediction and status != "TIMEOUT":
                groups.setdefault(digest(prediction), dict(grid=prediction, rules=[]))[
                    "rules"
                ].append(row["selected"])
        return dict(result, candidates=list(groups.values()), scope="DEMOS_ONLY")
