"""Infer a shared motion and pointwise substitution. Keep every tied hypothesis."""

from .arc_dev import Programs, box, colors, components, lines, residual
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
    def __init__(self, p, programs):
        super().__init__(p["examples"], p["query"], p.get("incumbent"))
        self.route = None
        self.programs = programs

    structural = ("path", "rays", "radial", "connected", "repair")

    def generate(self, history, adaptive):
        base = super().generate(history, True)
        if history and history[0]["observation"]["conflicts"]:
            tried = {r["selected"] for r in history}
            if not any(
                r["observation"].get("prediction") and r["selected"] not in self.structural
                for r in history
            ):
                base.extend(rule for rule in self.structural if rule not in tried)
            if len(history) == 1:
                self.route = propose(self.examples) or layer_program(self.examples)
            if self.route and not any(r["selected"] == self.route for r in history):
                return [self.route, *base] if adaptive else [*base, self.route]
        return base

    def check(self, rule, remaining):
        if rule in self.structural:
            return self.programs.check(rule, remaining)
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
        return grouped(result, history, status)


def grouped(result, history, status):
    groups = {}
    for row in history:
        prediction = row["observation"].get("prediction")
        if prediction and status != "TIMEOUT":
            groups.setdefault(digest(prediction), dict(grid=prediction, rules=[]))["rules"].append(
                row["selected"]
            )
    unresolved = [
        dict(rule=r["selected"], witness=r["observation"]["unresolved"])
        for r in history
        if r["observation"].get("unresolved")
    ]
    return dict(result, candidates=list(groups.values()), scope="DEMOS_ONLY", unresolved=unresolved)


def match_regions(grid):
    """Match four-connected, enclosed void counts across two nested rectangle scales."""
    # A background may occupy fewer cells than a single destination panel.
    outcomes = [_match_regions(grid, bg) for bg in sorted(colors(grid))]
    fits = [r for r in outcomes if r[0]]
    if len(fits) != 1:
        return None, dict(
            kind="AMBIGUOUS_BACKGROUND" if fits else "NO_MATCH",
            reasons=[d["kind"] for g, d in outcomes if not g],
        )
    return fits[0]


def _match_regions(grid, bg):
    parts = []
    for c, points in colors(grid).items():
        if c == bg:
            continue
        for part in components(points):
            y, x, u, v = box(part)
            rect = {(i, j) for i in range(y, u) for j in range(x, v)}
            voids = rect - part
            if any(grid[i][j] != bg or i in (y, u - 1) or j in (x, v - 1) for i, j in voids):
                return None, dict(kind="OPEN_OR_MIXED_BORDER")
            parts.append((u - y, v - x, y, x, c, part, sum(1 for _ in components(voids))))
    if len(parts) < 2 or len(parts) % 2:
        return None, dict(kind="UNPAIRED_REGIONS")
    h, w = max(p[:2] for p in parts)
    targets = [p for p in parts if p[:2] == (h, w)]
    sources = [p for p in parts if p[:2] == (h - 2, w - 2)]
    if len(sources) != len(targets) or len(targets) * 2 != len(parts):
        return None, dict(kind="INCOMPATIBLE_SIZES")
    tiles = {s[-1]: s for s in sources}
    if len(tiles) != len(sources) or sorted(tiles) != sorted(t[-1] for t in targets):
        return None, dict(kind="NO_UNIQUE_REGION_MATCH")
    top = min(t[2] for t in targets)
    left = min(t[3] for t in targets)
    height = max(t[2] for t in targets) - top + h
    width = max(t[3] for t in targets) - left + w
    if height * width != len(targets) * h * w:
        return None, dict(kind="INCOMPLETE_LAYOUT")
    out = [[None] * width for _ in range(height)]
    bindings = []
    for _, _, y, x, base, _, key in targets:
        _, _, sy, sx, ink, shape, _ = tiles[key]
        for dy in range(h):
            for dx in range(w):
                i, j = y - top + dy, x - left + dx
                if out[i][j] is not None:
                    return None, dict(kind="OVERLAPPING_DESTINATIONS")
                out[i][j] = ink if (sy + dy - 1, sx + dx - 1) in shape else base
        bindings.append(dict(regions=key, source=[sy, sx], destination=[y - top, x - left]))
    return lines(out), bindings


def _stripes(grid, axis):
    rows = grid if axis == "row" else lines(zip(*grid))
    if any(len(set(row)) != 1 for row in rows):
        return None
    return "".join(row[0] for row in rows)


def _ring_rules(examples):
    """Infer the geometry from demonstrations. Each direction uses its own check."""
    for axis in ("row", "column"):
        offsets = set()
        for example in examples:
            profile = _stripes(example["x"], axis)
            if not profile or len(set(profile)) < 2:
                break
            target = example["y"]
            n = 2 * len(profile)
            offsets.add((len(target) - n, len(target[0]) - n))
        else:
            if len(offsets) == 1:
                dy, dx = offsets.pop()
                # Allow a shared center line or one unused terminal stripe.
                if -2 <= dy <= 0 and -2 <= dx <= 0:
                    for order in ("forward", "reverse"):
                        yield f"rings:{axis}:{order}:{dy}:{dx}"


def _rings(grid, rule):
    _, axis, order, dy, dx = rule.split(":")
    profile = _stripes(grid, axis)
    if not profile:
        return None
    if order == "reverse":
        profile = profile[::-1]
    h, w = 2 * len(profile) + int(dy), 2 * len(profile) + int(dx)
    if not (1 <= h <= 30 and 1 <= w <= 30):
        return None
    return ["".join(profile[min(i, j, h - i - 1, w - j - 1)] for j in range(w)) for i in range(h)]


class Resize(Programs):
    """Reuse the existing shape-changing program bank under Crucible's budget."""

    def generate(self, history, adaptive):
        rules = super().generate(history, adaptive)
        tried = {r["selected"] for r in history}
        extra = ["match-regions", *_ring_rules(self.examples)]
        return [rule for rule in extra if rule not in tried] + rules

    def check(self, rule, remaining):
        if rule.startswith("rings:"):
            errors = [residual(_rings(e["x"], rule), e["y"]) for e in self.examples]
            prediction = None if any(errors) else _rings(self.query, rule)
            return dict(state="OBSERVED", errors=errors, conflicts=[], prediction=prediction)
        if rule != "match-regions":
            return super().check(rule, remaining)
        errors = []
        for example in self.examples:
            g, _ = match_regions(example["x"])
            errors.append(residual(g, example["y"]) if g else sum(map(len, example["y"])))
        result = dict(state="OBSERVED", errors=errors, conflicts=[], prediction=None)
        if not any(errors):
            prediction, detail = match_regions(self.query)
            result["prediction"] = prediction
            result["bindings" if prediction else "unresolved"] = detail
        return result

    def finish(self, history, status):
        return grouped(super().finish(history, status), history, status)


def grid_adapter(packet):
    resize = Resize(packet["examples"], packet["query"], packet.get("incumbent"))
    return resize if resize.resize else Composition(packet, resize)
