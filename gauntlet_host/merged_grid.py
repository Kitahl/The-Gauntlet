"""Feedback-generated grid programs. Only demonstration pairs constrain synthesis."""

from collections import Counter

from .diagnose.contrast_plan import plan
from .joint_grid import Grid, transform
from .specialist import digest


def reflect(grid, axis):
    return grid[::-1] if axis == "rows" else [r[::-1] for r in grid]


def apply(grid, program):
    op, _, arg = program.partition(":")
    if op == "translate":
        dx, dy = map(int, arg.split(","))
        h, w = len(grid), len(grid[0])
        return [
            "".join(
                grid[y - dy][x - dx] if 0 <= y - dy < h and 0 <= x - dx < w else "0"
                for x in range(w)
            )
            for y in range(h)
        ]
    if op == "recolor":
        table = {a: b for a, b in arg.split(",")}
        return ["".join(table.get(c, c) for c in row) for row in grid]
    return transform(grid, op, direction=arg or "forward")


def infer(examples, conflicts):
    # Infer parameters once from the identity residual. Verification is charged separately.
    table = {}
    shifts = Counter()
    for i, y, x in conflicts:
        e = examples[i]
        a, b = e["x"][y][x], e["y"][y][x]
        table.setdefault(a, set()).add(b)
    if table and all(len(v) == 1 for v in table.values()):
        yield "recolor:" + ",".join(k + next(iter(v)) for k, v in sorted(table.items()))
    for e in examples:

        def points(key):
            return sorted(
                (c, x, y) for y, row in enumerate(e[key]) for x, c in enumerate(row) if c != "0"
            )

        src, dst = points("x"), points("y")
        if len(src) == len(dst):
            for (a, x, y), (b, u, v) in zip(src, dst):
                if a == b and (x, y) != (u, v):
                    shifts[u - x, v - y] += 1
    for (dx, dy), _ in shifts.most_common(3):
        yield f"translate:{dx},{dy}"


def distinguish(matches):
    """Select a separating reflection from cached checks, never use a query label.

    The expected invariance comes from the operator's assumption, not evidence.
    """
    # Collapse equivalent response patterns. The planner considers at most four classes.
    groups = {}
    for r in matches:
        signature = tuple(bool(r["observation"]["stress_failures"][a]) for a in ("rows", "columns"))
        groups.setdefault(signature, []).append(r["selected"])
    ids = [f"group{i}" for i in range(len(groups))]
    if len(ids) < 2:
        return None
    probes = []
    for pos, axis in enumerate(("rows", "columns")):
        predictions = {
            key: "NOT_MET" if signature[pos] else "MET"
            for key, signature in zip(ids, groups, strict=True)
        }
        probes.append(dict(id=axis, cost=1, applicable=True, predictions=predictions))
    packet = dict(hypotheses=ids, probes=probes, observations=[], remaining_budget=2)
    first = plan(packet)["next_probe"]
    result = plan(packet)
    while result["next_probe"]:
        packet["observations"].append(dict(id=result["next_probe"]["id"], outcome="MET"))
        packet["remaining_budget"] -= 1
        result = plan(packet)
    return dict(
        selected_test=first,
        assumption="REFLECTION_EQUIVARIANCE",
        conditional_only=True,
        hypotheses=dict(zip(ids, groups.values(), strict=True)),
        conditional_survivors=[
            rule
            for k, v in zip(ids, groups.values(), strict=True)
            if k in result["surviving_hypotheses"]
            for rule in v
        ],
        tests=probes,
    )


class Synthesis(Grid):
    def __init__(self, examples, query, incumbent=None, *, symmetry=False):
        if (
            not isinstance(examples, list)
            or not 1 <= len(examples) <= 16
            or any(not isinstance(e, dict) or set(e) != {"x", "y"} for e in examples)
        ):
            raise ValueError("invalid examples")
        for g in (
            [query]
            + [g for e in examples for g in e.values()]
            + ([incumbent] if incumbent is not None else [])
        ):
            if (
                not isinstance(g, list)
                or not 1 <= len(g) <= 30
                or any(
                    not isinstance(r, str)
                    or not r.isascii()
                    or not r.isdigit()
                    or not 1 <= len(r) == len(g[0]) <= 30
                    for r in g
                )
            ):
                raise ValueError("invalid grid")
        super().__init__(examples, query)
        self.incumbent = incumbent
        self.symmetry = symmetry

    def generate(self, history, adaptive):
        base = super().generate(history, adaptive)
        if not adaptive or not history:
            return base
        tried = {r["selected"] for r in history}
        generated = []
        for row in history:
            rule = row["selected"]
            obs = row["observation"]
            if rule == "identity" and obs["conflicts"]:
                generated.extend(infer(self.examples, obs["conflicts"]))
            if rule.startswith(("span-", "enclosed-")) and ":" not in rule:
                # Challenge assumptions even after an exact fit. A partial improvement
                # also warrants reversing the key, including when no colors matched.
                if obs["prediction"] or rule.startswith("enclosed-"):
                    generated.extend(rule + ":" + d for d in ("edge", "support", "reverse"))
        return [k for k in dict.fromkeys(generated + base) if k not in tried]

    def select(self, candidates, history):
        if ":" in candidates[0]:
            return candidates[0]
        return super().select(candidates, history)

    def check(self, rule, remaining):
        conflicts = []
        errors = []
        for i, e in enumerate(self.examples):
            actual = apply(e["x"], rule)
            before = len(conflicts)
            conflicts.extend(
                [i, y, x]
                for y, row in enumerate(actual)
                for x, c in enumerate(row)
                if c != e["y"][y][x]
            )
            errors.append(len(conflicts) - before)
        stress = {}
        if not conflicts and self.symmetry:
            for axis in ("rows", "columns"):
                stress[axis] = sum(
                    apply(reflect(e["x"], axis), rule) != reflect(e["y"], axis)
                    for e in self.examples
                )
        return dict(
            state="OBSERVED",
            errors=errors,
            conflicts=conflicts,
            stress_failures=stress,
            prediction=None if conflicts else apply(self.query, rule),
        )

    def finish(self, history, status):
        result = super().finish(history, status)
        matches = [r for r in history if r["observation"].get("prediction")]
        contrast = distinguish(matches) if self.symmetry else None
        stable = {
            digest(p): p
            for r in matches
            if self.symmetry
            and not any(r["observation"]["stress_failures"].values())
            and (not contrast or r["selected"] in contrast["conditional_survivors"])
            for p in [r["observation"]["prediction"]]
        }
        choice = result["submission"]
        source = "DEMO_FIT" if choice else "WITHHELD"
        if self.symmetry and not stable:
            choice = None
            source = "WITHHELD"
        if self.symmetry and len(stable) == 1:
            choice = next(iter(stable.values()))
            source = "CONDITIONAL_REFLECTION"
        # Retain an external draft on disagreement. A hypothesis is not a proof.
        suggestion = choice if status != "TIMEOUT" else None
        if self.incumbent is not None:
            choice = self.incumbent
            source = "INCUMBENT"
        if status == "TIMEOUT" and self.incumbent is None:
            choice = None
            source = "WITHHELD"
        return dict(
            result,
            submission=choice,
            suggestion=suggestion if suggestion != choice else None,
            source=source,
            candidate_disagreement=result["foil_advisory"] == "DISAGREEMENT",
            conflicts_with_incumbent=self.incumbent is not None
            and any(r["observation"]["prediction"] != self.incumbent for r in matches),
            contrast=contrast,
            assumed_reflection=self.symmetry,
            stable_predictions=len(stable) if self.symmetry else None,
            search_complete=status == "EXHAUSTED",
            verified=False,
        )
