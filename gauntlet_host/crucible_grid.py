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


def layers(grid):
    groups = {}
    for x, y in positions(grid):
        groups.setdefault(grid[y][x], set()).add((x, y))
    return groups


def layer_program(examples):
    """Infer rigid per-color motions only when a shared translation is insufficient."""
    moves = {}
    for example in examples:
        before, after = layers(example["x"]), layers(example["y"])
        if before.keys() != after.keys():
            return None
        for color, points in before.items():
            targets = after[color]
            x, y = min(points)
            u, v = min(targets)
            delta = (u - x, v - y)
            if moves.setdefault(color, delta) != delta:
                return None
            if {(i + delta[0], j + delta[1]) for i, j in points} != targets:
                return None
    if len(set(moves.values())) < 2:
        return None
    return "layers:" + ";".join(f"{c},{dx},{dy}" for c, (dx, dy) in sorted(moves.items()))


def render(grid, moves):
    """Check the inverse at each destination before merging individual placements."""
    target = [["0"] * len(grid[0]) for _ in grid]
    origin = {}
    for x, y in positions(grid):
        c = grid[y][x]
        if c not in moves:
            return None, dict(kind="UNSEEN_LAYER", at=[x, y], color=c)
        dx, dy = moves[c]
        i, j = x + dx, y + dy
        if not (0 <= j < len(grid) and 0 <= i < len(grid[0])):
            return None, dict(kind="OUT_OF_BOUNDS", source=[x, y], destination=[i, j])
        if (i, j) in origin:
            return None, dict(
                kind="NONINJECTIVE", sources=[origin[i, j], [x, y]], destination=[i, j]
            )
        origin[i, j] = [x, y]
        target[j][i] = c
    return ["".join(row) for row in target], None


def check_layers(rule, examples, query):
    entries = rule.removeprefix("layers:").split(";")
    moves = {c: (int(x), int(y)) for c, x, y in (s.split(",") for s in entries)}
    conflicts = []
    errors = []
    for i, example in enumerate(examples):
        out, failure = render(example["x"], moves)
        if failure:
            raise ArithmeticError("invalid training placement")
        start = len(conflicts)
        conflicts.extend(
            [i, y, x]
            for y, row in enumerate(out)
            for x, c in enumerate(row)
            if example["y"][y][x] != c
        )
        errors.append(len(conflicts) - start)
    prediction, obligation = render(query, moves)
    return dict(
        state="OBSERVED",
        conflicts=conflicts,
        errors=errors,
        stress_failures={},
        requires=["same motion per layer", "unique inverse for each occupied destination"],
        unresolved=obligation,
        prediction=None if conflicts else prediction,
    )


class Composition(Synthesis):
    def __init__(self, p):
        super().__init__(p["examples"], p["query"], p.get("incumbent"))
        self.route = None

    def generate(self, history, adaptive):
        base = super().generate(history, True)
        if history and history[0]["observation"]["conflicts"]:
            if len(history) == 1:
                self.route = propose(self.examples) or layer_program(self.examples)
            if self.route and not any(r["selected"] == self.route for r in history):
                return [self.route, *base] if adaptive else [*base, self.route]
        return base

    def check(self, rule, remaining):
        if rule.startswith("layers:"):
            return check_layers(rule, self.examples, self.query)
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
        unresolved = [
            dict(rule=r["selected"], witness=r["observation"]["unresolved"])
            for r in history
            if r["observation"].get("unresolved")
        ]
        return dict(
            result, candidates=list(groups.values()), scope="DEMOS_ONLY", unresolved=unresolved
        )
