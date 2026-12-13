"""Opt-in object views, executable edits and unlabelled contrast probes."""

from .arc_dev import (
    Inapplicable,
    box,
    colors,
    components,
    crop,
    dims,
    lines,
    mode,
    need,
    residual,
    rotate,
)
from .crucible_relations import joins, render_join
from .crucible_synthesis import Constructor
from .specialist import digest


def objects(g, view):
    ink = colors(g)
    del ink[mode(g)]
    if view == "color":
        return list(ink.values())
    if view.startswith("mixed"):
        return list(components(set().union(*ink.values()), view.endswith("8")))
    return [s for points in ink.values() for s in components(points, view.endswith("8"))]


def pick(groups, role):
    def key(s):
        y, x, b, r = box(s)
        return {
            "large": -len(s),
            "small": len(s),
            "top": y,
            "bottom": -b,
            "left": x,
            "right": -r,
            "sparse": len(s) - (b - y) * (r - x),
        }[role]

    ordered = sorted(groups, key=lambda s: (key(s), min(s)))
    need(ordered and (len(ordered) == 1 or key(ordered[0]) != key(ordered[1])))
    return ordered[0]


def render(g, rule):
    _, view, role, output, edit = rule.split(":")
    if view == "relation":
        return render_join(g, role, output, edit)
    s = pick(objects(g, view), role)
    y, x, b, r = box(s)
    bg = mode(g)
    if output == "crop":
        out = crop(g, (y, x, b, r))
    elif output == "erase":
        out = [list(line) for line in g]
        for i, j in s:
            out[i][j] = bg
        out = lines(out)
    elif output == "fill":
        out = [list(line) for line in g]
        paint = {g[i][j] for i, j in s}
        need(len(paint) == 1)
        c = next(iter(paint))
        for i in range(y, b):
            for j in range(x, r):
                if g[i][j] == bg:
                    out[i][j] = c
        out = lines(out)
    else:
        out = [
            "".join(c if (i, j) in s else bg for j, c in enumerate(line))
            for i, line in enumerate(g)
        ]
        if output == "isolate":
            out = crop(out, (y, x, b, r))
    if edit == "transpose":
        return lines(zip(*out))
    if edit == "mirror":
        return [row[::-1] for row in out]
    if edit == "flip":
        return out[::-1]
    if edit == "rotate":
        return rotate(out)
    return out


def discover(examples):
    """Infer extents without rendering candidate outputs. Cache only input groups."""
    resized = any(dims(e["x"]) != dims(e["y"]) for e in examples)
    outputs = ["crop", "isolate"] if resized else ["erase", "fill", "mask"]
    candidates = []
    for view in ("mono4", "mixed4", "color", "mono8", "mixed8"):
        groups = [objects(e["x"], view) for e in examples]
        for role in ("large", "small", "left", "right", "top", "bottom", "sparse"):
            try:
                matches = [pick(s, role) for s in groups]
            except Inapplicable:
                continue
            signatures = tuple(tuple(sorted(s)) for s in matches)
            shapes = []
            for s in matches:
                y, x, b, r = box(s)
                shapes.append((b - y, r - x))
            target = [dims(e["y"]) for e in examples]
            edits = ["same", "mirror", "flip", "transpose", "rotate"]
            for output in outputs:
                for edit in edits:
                    extents = shapes if resized else [dims(e["x"]) for e in examples]
                    if edit in ("transpose", "rotate"):
                        extents = [(w, h) for h, w in extents]
                    delta = sum(abs(h - a) + abs(w - b) for (h, w), (a, b) in zip(extents, target))
                    candidates.append((delta, signatures, f"evo:{view}:{role}:{output}:{edit}"))
    # Diversify before revisiting duplicate selections. Keep all distinct hypotheses.
    seen = set()
    ranked = []
    for delta, signature, rule in candidates:
        key = signature, rule.split(":")[-1]
        ranked.append((delta, key in seen, rule))
        seen.add(key)
    return joins(examples) + [r for _, _, r in sorted(ranked, key=lambda row: row[:2])]


def replay(examples, query, rule):
    errors = []
    failures = []
    for n, e in enumerate(examples):
        try:
            g = render(e["x"], rule)
        except Inapplicable:
            errors.append(sum(map(len, e["y"])))
            failures.append(dict(example=n, expected=dims(e["y"]), observed=None, reason="INAPPLICABLE"))
            continue
        y = e["y"]
        errors.append(residual(g, y))
        if errors[-1]:
            bad = [
                (i, j, a, b)
                for i, (u, v) in enumerate(zip(g, y))
                for j, (a, b) in enumerate(zip(u, v))
                if a != b
            ]
            failures.append(
                dict(
                    example=n,
                    expected=dims(y),
                    observed=dims(g),
                    cells=bad[:8],
                    mismatch_count=len(bad),
                    component_delta=len(objects(g, "mixed4")) - len(objects(y, "mixed4")),
                )
            )
    record = dict(state="OBSERVED", errors=errors, failures=failures, prediction=None, conflicts=[])
    if not any(errors):
        try:
            record["prediction"] = render(query, rule)
        except Inapplicable:
            record["unresolved"] = dict(kind="AMBIGUOUS_OR_MISSING_ROLE")
    return record


def contrast(examples, rules):
    """Seek one differing prediction. No labels, no votes, no effect on acceptance."""
    calls = 0
    for e in examples[:2]:
        g = e["x"]
        for altered in ([row[::-1] for row in g], g[::-1], lines(zip(*g)), [g[0], *g]):
            if altered == g or len(altered) > 30:
                continue
            predictions = {}
            for rule in rules[:4]:
                calls += 1
                try:
                    predictions.setdefault(digest(render(altered, rule)), rule)
                except Inapplicable:
                    continue
                if len(predictions) > 1:
                    return dict(
                        status="UNLABELLED_DIFFERENCE",
                        input=altered,
                        outputs=predictions,
                        calls=calls,
                    )
    return dict(status="UNKNOWN", calls=calls)


class Evolution(Constructor):
    def __init__(self, base, policy):
        super().__init__(base)
        self.policy = policy
        self.bank = None
        self.parent = None

    def generate(self, history, adaptive):
        if self.bank is None:
            original = super().generate(history, adaptive)
            if original or any(r["observation"].get("prediction") for r in history):
                return original
            self.bank = discover(self.base.examples)
        tried = {r["selected"] for r in history if r["selected"].startswith("evo:")}
        return (
            [r for r in self.bank if r not in tried][:1]
            if self.policy == "independent"
            else [r for r in self.bank if r not in tried]
        )

    def select(self, candidates, history):
        if self.bank is None:
            return super().select(candidates, history)
        if self.policy == "independent" or candidates[0].startswith("evo:relation:"):
            return candidates[0]
        parents = [r for r in history if r["selected"].startswith("evo:")]
        if not parents:
            # Failed identity provides changed cells, used only in the informed arm.
            failed = next((r for r in history if r["selected"] == "identity"), None)
            if failed:
                self.parent = failed["selected"]
                edits = failed["observation"]["conflicts"]
                erase = sum(
                    self.base.examples[n]["y"][i][j] == mode(self.base.examples[n]["x"])
                    for n, i, j in edits[:32]
                )
                action = "erase" if erase * 2 >= min(len(edits), 32) else "fill"
                return next((r for r in candidates if f":{action}:" in r), candidates[0])
            return candidates[0]
        best = min(parents, key=lambda r: sum(r["observation"]["errors"]))
        self.parent = best["selected"]
        p = self.parent.split(":")
        failures = best["observation"]["failures"]
        if not failures:
            return candidates[0]
        first = failures[0]
        if first["observed"] != first["expected"]:
            order = [2, 1, 4, 3]
        elif first.get("component_delta") != 0 or p[3] in ("fill", "mask", "erase"):
            order = [3, 2, 1, 4]
        else:
            order = [4, 3, 2, 1]

        def distance(rule):
            changed = [order.index(i) for i, (a, b) in enumerate(zip(p, rule.split(":"))) if a != b]
            return len(changed), min(changed)

        return min(candidates, key=distance)

    def check(self, rule, remaining):
        if not rule.startswith("evo:"):
            return super().check(rule, remaining)
        return dict(
            replay(self.base.examples, self.base.query, rule),
            parent=self.parent,
            origin=self.policy,
        )

    def finish(self, history, status):
        final = super().finish(history, status)
        fits = [
            r["selected"]
            for r in history
            if r["selected"].startswith("evo:") and not any(r["observation"]["errors"])
        ]
        probe = (
            contrast(self.base.examples, fits) if len(fits) > 1 and status != "TIMEOUT" else None
        )
        final["evolution"] = dict(
            policy=self.policy,
            entered=self.bank is not None,
            proposed=len(self.bank or []),
            checked=sum(r["selected"].startswith("evo:") for r in history),
            probe=probe,
        )
        return final
