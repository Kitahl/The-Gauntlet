"""Finite grid hypotheses. Inputs contain only demonstrations and the query."""

from collections import Counter

from .specialist import digest


def transform(grid, rule, *, direction="forward"):
    h, w = len(grid), len(grid[0])
    out = [list(row) for row in grid]
    if rule == "identity":
        return grid
    if rule.startswith("line"):
        for y, row in enumerate(grid):
            for x, c in enumerate(row):
                votes = []
                for dx, dy in [(1, 0), (0, 1)]:
                    if 0 <= x - dx and x + dx < w and 0 <= y - dy and y + dy < h:
                        v = grid[y - dy][x - dx]
                        if v == grid[y + dy][x + dx] and v != "0" and v != c:
                            votes.append(v)
                if votes and (c == "0" or rule == "line-cross"):
                    out[y][x] = votes[0]
    else:
        # An isolated two-row or two-column rectangular legend. Try both axes.
        seen = set()
        legend = {}
        vertical = rule.endswith("vertical")
        for y, row in enumerate(grid):
            for x, c in enumerate(row):
                if c == "0" or (x, y) in seen:
                    continue
                component = [(x, y)]
                seen.add((x, y))
                for u, v in component:
                    for a, b in ((u + 1, v), (u - 1, v), (u, v + 1), (u, v - 1)):
                        if 0 <= a < w and 0 <= b < h and grid[b][a] != "0" and (a, b) not in seen:
                            seen.add((a, b))
                            component.append((a, b))
                xs = sorted({i for i, j in component})
                ys = sorted({j for i, j in component})
                if len(component) != len(xs) * len(ys) or min(len(xs), len(ys)) != 2:
                    continue
                vertical = len(xs) < len(ys) or (len(xs) == len(ys) and rule.endswith("vertical"))
                pairs = (
                    [(grid[j][xs[0]], grid[j][xs[1]]) for j in ys]
                    if vertical
                    else [(grid[ys[0]][i], grid[ys[1]][i]) for i in xs]
                )
                if direction == "support":
                    counts = Counter(c for line in grid for c in line)
                    counts.subtract(c for pair in pairs for c in pair)
                    reverse = sum(counts[b] - counts[a] for a, b in pairs) > 0
                elif direction == "edge":
                    reverse = xs[0] > w - 1 - xs[-1] if vertical else ys[0] > h - 1 - ys[-1]
                else:
                    reverse = direction == "reverse"
                if reverse:
                    pairs = [(b, a) for a, b in pairs]
                if len(pairs) >= 2 and len(dict(pairs)) == len(pairs):
                    legend.update(pairs)
        seen = set()
        for y, row in enumerate(grid):
            for x, c in enumerate(row):
                if c != "0" or (x, y) in seen:
                    continue
                component = [(x, y)]
                seen.add((x, y))
                border = Counter()
                for u, v in component:
                    neighbors = [(u - 1, v), (u + 1, v)]
                    if rule.startswith("enclosed"):
                        neighbors.extend([(u, v - 1), (u, v + 1)])
                    for a, b in neighbors:
                        if not (0 <= a < w and 0 <= b < h):
                            border["outside"] += 1
                        elif grid[b][a] != "0":
                            border[grid[b][a]] += 1
                        elif (a, b) not in seen:
                            seen.add((a, b))
                            component.append((a, b))
                if len(border) == 1 and next(iter(border)) in legend:
                    for a, b in component:
                        out[b][a] = legend[next(iter(border))]
    return ["".join(r) for r in out]


class Grid:
    def __init__(self, examples, query):
        self.examples = examples
        self.query = query
        if not examples or any(set(e) != {"x", "y"} for e in examples):
            raise ValueError
        for g in [query] + [g for e in examples for g in e.values()]:
            if not 1 <= len(g) <= 30 or any(
                not isinstance(r, str) or not r.isdigit() or not 1 <= len(r) == len(g[0]) <= 30
                for r in g
            ):
                raise ValueError
        if any((len(e["x"]), len(e["x"][0])) != (len(e["y"]), len(e["y"][0])) for e in examples):
            raise ValueError

    def generate(self, history, adaptive):
        rules = [
            "identity",
            "line",
            "line-cross",
            "span-horizontal",
            "span-vertical",
            "enclosed-horizontal",
            "enclosed-vertical",
        ]
        return [k for k in rules if k not in [r["selected"] for r in history]]

    def select(self, candidates, history):
        if not history:
            return candidates[0]
        # Use only the last observed residuals. No unmetered trial of other rules.
        last = history[-1]
        conflicts = last["observation"]["conflicts"]
        if not conflicts:
            return candidates[0]
        overwrite = any(self.examples[i]["x"][y][x] != "0" for i, y, x in conflicts)
        wide = any(
            self.examples[i]["x"][y][max(0, x - 1) : x + 2].count("0") >= 2 for i, y, x in conflicts
        )
        preferred = "line-cross" if overwrite else "span-horizontal" if wide else "line"
        if last["selected"].startswith("span-"):
            preferred = last["selected"].replace("span-", "enclosed-")
        return preferred if preferred in candidates else candidates[0]

    def check(self, rule, remaining):
        conflicts = []
        errors = []
        for i, e in enumerate(self.examples):
            g = transform(e["x"], rule)
            before = len(conflicts)
            conflicts.extend(
                [i, y, x] for y, row in enumerate(g) for x, c in enumerate(row) if c != e["y"][y][x]
            )
            errors.append(len(conflicts) - before)
        return dict(
            state="OBSERVED",
            conflicts=conflicts,
            errors=errors,
            prediction=None if conflicts else transform(self.query, rule),
        )

    def finish(self, history, status):
        matches = [
            r["observation"]["prediction"] for r in history if r["observation"].get("prediction")
        ]
        disagree = len({digest(x) for x in matches}) > 1
        return dict(
            submission=matches[0] if matches and not disagree else None,
            foil_advisory="DISAGREEMENT"
            if disagree
            else "NO_MATCH"
            if not matches
            else "DEMO_CONSISTENT",
            exact_rules=len(matches),
        )
