"""Bounded terms built from demonstration constraints. No code evaluation or hidden labels."""

from collections import Counter
from dataclasses import dataclass
from itertools import product
from math import gcd

from .arc_dev import Inapplicable, box, colors, components, dims, lines, mode, need, residual


@dataclass(frozen=True)
class Layout:
    marks: tuple
    anchors: tuple
    mask: tuple
    size: tuple
    background: str


def layout(g):
    """Split isolated marks from translated copies of a common connected mask."""
    bg = mode(g)
    counts = Counter("".join(g))
    need(list(counts.values()).count(counts[bg]) == 1)
    marks, anchors = [], []
    mask = None
    for color, pixels in colors(g).items():
        if color == bg:
            continue
        for obj in components(pixels):
            y, x, bottom, right = box(obj)
            if len(obj) == 1:
                marks.append((y, x, color))
            else:
                shape = tuple(sorted((i - y, j - x) for i, j in obj))
                need(mask is None or shape == mask)
                mask = shape
                size = bottom - y, right - x
                anchors.append((y, x, color))
    need(mask and 2 <= len(marks) <= 64 and 1 <= len(anchors) < len(marks))
    return Layout(tuple(sorted(marks)), tuple(sorted(anchors)), mask, size, bg)


def axis_values(values, method):
    ordered = sorted(set(values))
    if method == "rank":
        return {v: i for i, v in enumerate(ordered)}
    stride = gcd(*(v - ordered[0] for v in ordered)) or 1
    return {v: (v - ordered[0]) // stride for v in ordered}


def bind(scene, index, pitch, palette):
    """Solve for one origin consistent with every observed anchor."""
    ys, xs, _ = zip(*scene.marks)
    rows = axis_values(ys, index)
    cols = axis_values(xs, index)
    h, w = scene.size
    if pitch == "spacing":
        steps = []
        for axis in (0, 1):
            coords = sorted({p[axis] for p in scene.anchors})
            steps.extend(b - a for a, b in zip(coords, coords[1:]))
        need(steps)
        h = w = gcd(*steps)
        need(h >= max(scene.size))
    if palette == "exchange":
        ink = sorted({p[2] for p in scene.marks})
        need(len(ink) == 2)
        paint = dict(zip(ink, reversed(ink)))
    else:
        paint = {}
    relative = [(rows[i] * h, cols[j] * w, c) for i, j, c in scene.marks]
    origins = None
    for y, x, c in scene.anchors:
        possible = {(y - i, x - j) for i, j, v in relative if v == c}
        origins = possible if origins is None else origins & possible
        need(origins)
    need(len(origins) == 1)
    a, b = next(iter(origins))
    return [(a + i, b + j, paint.get(v, v)) for i, j, v in relative]


def place(g, scene, placements, canvas):
    h, w = dims(g)
    reserved = {(y, x) for y, x, _ in scene.marks}
    out = [list(row) for row in g] if canvas == "keep" else [[scene.background] * w for _ in g]
    used = set()
    for y, x, c in placements:
        for i, j in scene.mask:
            r, s = y + i, x + j
            need(0 <= r < h and 0 <= s < w and (r, s) not in used and (r, s) not in reserved)
            need(out[r][s] in (scene.background, c))
            out[r][s] = c
            used.add((r, s))
    return lines(out)


def placement_terms(examples, stats):
    if any(dims(e["x"]) != dims(e["y"]) for e in examples):
        return
    try:
        scenes = [layout(e["x"]) for e in examples]
    except Inapplicable:
        return
    for pitch, palette, index in product(
        ("extent", "spacing"), ("direct", "exchange"), ("gcd", "rank")
    ):
        stats["partial_terms"] += 1
        try:
            for scene, e in zip(scenes, examples):
                placements = bind(scene, index, pitch, palette)
                # A necessary witness at the first occupied pixel of each copy.
                i, j = scene.mask[0]
                h, w = dims(e["y"])
                for y, x, c in placements:
                    stats["constraints"] += 1
                    need(0 <= y + i < h and 0 <= x + j < w and e["y"][y + i][x + j] == c)
        except Inapplicable:
            continue
        for canvas in ("keep", "clear"):
            if any(
                e["y"][i][j] != (c if canvas == "keep" else scene.background)
                for e, scene in zip(examples, scenes)
                for i, j, c in scene.marks
            ):
                continue
            yield f"synth:place:{index}:{pitch}:{palette}:{canvas}"


def profile(g, axis):
    rows = g if axis == "row" else lines(zip(*g))
    need(all(len(set(row)) == 1 for row in rows))
    return "".join(row[0] for row in rows)


def indices(i, j, h, w, n):
    return {"i": i, "j": j, "b": h - i - 1, "r": w - j - 1, "n": n}


def scalar(term, env):
    """Postfix tree. Only internal, finite grammar symbols are executable."""
    stack = []
    for token in term:
        if token in env:
            stack.append(env[token])
        else:
            b, a = stack.pop(), stack.pop()
            stack.append({"m": min(a, b), "M": max(a, b), "+": a + b, "d": abs(a - b)}[token])
    return stack[0] % env["n"]


def expressions():
    atoms = "ijbr"
    yield from atoms
    pairs = [a + b + op for a in atoms for b in atoms if a < b for op in "mM+d"]
    yield from pairs
    for a in pairs:
        for b in pairs:
            if a < b and len(set(a[:2] + b[:2])) == 4:
                for op in "mM+d":
                    yield a + b + op


def coordinate_terms(examples, stats):
    for axis in ("row", "column"):
        try:
            seq = [profile(e["x"], axis) for e in examples]
        except Inapplicable:
            continue
        if any(len(set(s)) < 2 for s in seq):
            continue
        for scale in (1, 2):
            offsets = {
                tuple(v - scale * len(s) for v in dims(e["y"])) for s, e in zip(seq, examples)
            }
            if len(offsets) != 1:
                continue
            dy, dx = next(iter(offsets))
            if max(abs(dy), abs(dx)) > 2:
                continue
            samples = []
            for s, e in zip(seq, examples):
                h, w = dims(e["y"])
                for t in range(min(h * w - 1, 12)):
                    i, j = divmod(t * (h * w - 1) // min(h * w - 1, 12), w)
                    samples.append((indices(i, j, h, w, len(s)), s, e["y"][i][j]))
            for expr in expressions():
                stats["partial_terms"] += 1
                directions = {1, -1}
                for env, s, expected in samples:
                    stats["constraints"] += 1
                    pos = scalar(expr, env)
                    directions = {k for k in directions if s[::k][pos] == expected}
                    if not directions:
                        break
                for k in sorted(directions, reverse=True):
                    yield f"synth:index:{axis}:{scale}:{dy}:{dx}:{k}:{expr}"


def execute_term(g, program):
    _, kind, *parts = program.split(":")
    if kind == "place":
        index, pitch, palette, canvas = parts
        scene = layout(g)
        anchors = bind(scene, index, pitch, palette)
        return place(g, scene, anchors, canvas), dict(placements=anchors, mask=scene.mask)
    axis, scale, dy, dx, direction, expr = parts
    s = profile(g, axis)[:: int(direction)]
    n = int(scale) * len(s)
    h, w = n + int(dy), n + int(dx)
    need(1 <= h <= 30 and 1 <= w <= 30)
    return [
        "".join(s[scalar(expr, indices(i, j, h, w, len(s)))] for j in range(w)) for i in range(h)
    ], dict(sequence=s, extent=[h, w], expression=expr)


def check_term(examples, query, program):
    errors = []
    for e in examples:
        try:
            g, _ = execute_term(e["x"], program)
            errors.append(residual(g, e["y"]))
        except Inapplicable:
            errors.append(sum(map(len, e["y"])))
    record = dict(state="OBSERVED", errors=errors, conflicts=[], prediction=None)
    if not any(errors):
        try:
            record["prediction"], record["bindings"] = execute_term(query, program)
        except Inapplicable:
            record["unresolved"] = dict(kind="UNBOUND_OR_INVALID_QUERY")
    return record


class Constructor:
    """Share the existing check loop. Never rerun or displace an existing proposal."""

    def __init__(self, base):
        self.base = base
        self.terms = None
        self.stats = dict(partial_terms=0, constraints=0)

    def generate(self, history, adaptive):
        if self.terms is None:
            original = self.base.generate(history, adaptive)
            if original or any(r["observation"].get("prediction") for r in history):
                return original
            self.terms = [
                *placement_terms(self.base.examples, self.stats),
                *coordinate_terms(self.base.examples, self.stats),
            ]
        tried = {r["selected"] for r in history}
        return [t for t in self.terms if t not in tried]

    def select(self, candidates, history):
        return candidates[0] if self.terms is not None else self.base.select(candidates, history)

    def check(self, rule, remaining):
        if self.terms is None:
            return self.base.check(rule, remaining)
        return check_term(self.base.examples, self.base.query, rule)

    def finish(self, history, status):
        result = self.base.finish(history, status)
        result["synthesis"] = dict(
            entered=self.terms is not None,
            proposed=len(self.terms or []),
            checked=sum(r["selected"].startswith("synth:") for r in history),
            pending=sorted(set(self.terms or []) - {r["selected"] for r in history}),
            **self.stats,
        )
        return result
