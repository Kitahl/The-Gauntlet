"""Infer small programs from examples. No query or query labels enter induction."""

from collections import Counter
from itertools import product
from operator import add, mul, sub
from time import monotonic

from .arc_dev import components, dims


def arithmetic(samples, deadline):
    """Enumerate expression trees by observational equivalence on the examples."""
    xs, ys = zip(*samples)
    distinct = {}
    terms = []

    def push(v, expr):
        if v not in distinct and all(abs(x) < 2**53 for x in v):
            distinct[v] = expr
            terms.append((v, expr))

    if type(xs[0]) is int:
        push(xs, "x")
    else:
        for i in range(min(12, min(map(len, xs)))):
            push(tuple(x[i] for x in xs), f"x[{i}]")
        push(tuple(map(len, xs)), "len(x)")
        push(tuple(map(sum, xs)), "total(x)")
        push(tuple(x[-1] for x in xs), "x[len(x)-1]")
    for v in (0, 1, 2, 3, 5, 10, -1):
        push((v,) * len(xs), str(v))
    atoms = terms[:]
    if ys in distinct:
        return distinct[ys], len(terms)
    for _ in range(3):
        before = len(terms)
        for j, (a, u) in enumerate(terms[:before]):
            if j % 16 == 0 and monotonic() >= deadline:
                raise TimeoutError
            for b, v in atoms:
                for symbol, fn in (("+", add), ("-", sub), ("*", mul)):
                    val = tuple(map(fn, a, b))
                    push(val, f"({u}{symbol}{v})")
                if ys in distinct:
                    return distinct[ys], len(terms)
                if len(terms) >= 6000:
                    return None, len(terms)
    return None, len(terms)


def numbers(examples, deadline):
    samples = [(e["x"], e["y"]) for e in examples]
    vector = type(samples[0][1]) is list
    if vector and len({len(y) for _, y in samples}) != 1:
        return
    n = len(samples[0][1]) if vector else 1
    lines = ["def solve(x):"]
    if vector:
        lines.append(f"    a = array({n}, 0)")
    tested = 0
    for i in range(n):
        expr, count = arithmetic([(x, y[i] if vector else y) for x, y in samples], deadline)
        tested += count
        if expr is None:
            return
        lines.append(f"    a[{i}] = {expr}" if vector else f"    return {expr}")
    if vector:
        lines.append("    return a")
    body = "\n".join(lines)
    if "total(" in body:
        body = (
            "def total(a):\n    t = 0\n    for i in range(len(a)):\n        t = t + a[i]\n    return t\n"
            + body
        )
    yield body, dict(kind="expression", distinct_subterms=tested)


HEADER = """def solve(x):
    h = len(x)
    w = len(x[0])
    a = clone(x)
    for i in range(h):
        for j in range(w):
"""


def footprint(examples, source, dest):
    # A connected component of the changed cells supplies a candidate stencil.
    # Nonmembers are unconstrained. Do not erase neighbouring evidence.
    shapes = Counter()
    for e in examples:
        cells = {
            (i, j)
            for i, row in enumerate(e["x"])
            for j, c in enumerate(row)
            if c == source and e["y"][i][j] == dest
        }
        for part in components(cells, False):
            if 2 <= len(part) <= 18:
                y, x = min(part)
                shapes[tuple(sorted((i - y, j - x) for i, j in part))] += 1
    for shape, count in shapes.most_common(3):
        bottom = max(y for y, x in shape)
        left = min(x for y, x in shape)
        right = max(x for y, x in shape)
        cond = [f"i+{bottom}<h", f"j>={-left}", f"j+{right}<w"]
        cells = [f"[i{y:+d}][j{x:+d}]" for y, x in shape]
        cond.extend("x" + p + "==" + source for p in cells)
        src = HEADER + "            if " + " and ".join(cond) + ":\n"
        src += "\n".join("                a" + p + " = " + dest for p in cells)
        yield src + "\n    return a", dict(kind="changed_set", offsets=shape, occurrences=count)


def pixel_tree(examples, deadline, *, alternate_boundaries=False):
    """Synthesize a bounded conditional from cell tests and output actions."""
    rows = []
    for e in examples:
        g = e["x"]
        h, w = dims(g)
        for i, line in enumerate(g):
            for j, c in enumerate(line):
                rows.append((g, i, j, h, w, "copy" if e["y"][i][j] == c else e["y"][i][j]))
    if len(rows) > 4800:
        return
    features = []
    for y, x in sorted(product(range(-2, 3), repeat=2), key=lambda p: abs(p[0]) + abs(p[1])):
        vals = [
            g[i + y][j + x] if 0 <= i + y < h and 0 <= j + x < w else "-"
            for g, i, j, h, w, _ in rows
        ]
        expr = f"i{y:+d}>=0 and i{y:+d}<h and j{x:+d}>=0 and j{x:+d}<w and x[i{y:+d}][j{x:+d}]"
        features.append((expr, vals))
        if alternate_boundaries and (y or x):
            wrapped = [g[(i+y)%h][(j+x)%w] for g,i,j,h,w,_ in rows]
            features.append((f"x[(i{y:+d})%h][(j{x:+d})%w]", wrapped))
    for test, vals in [
        ("i", [i for g, i, j, h, w, t in rows]),
        ("j", [j for g, i, j, h, w, t in rows]),
        ("h-1-i", [h - 1 - i for g, i, j, h, w, t in rows]),
        ("w-1-j", [w - 1 - j for g, i, j, h, w, t in rows]),
    ]:
        features.append((test, vals))
    budget = [9]

    def branch(ids, level):
        pad = "    " * level
        counts = Counter(rows[i][-1] for i in ids)
        majority = counts.most_common(1)[0][0]
        leaf = pad + "a[i][j] = " + ("x[i][j]" if majority == "copy" else majority)
        if len(counts) == 1 or not budget[0] or level >= 10:
            return leaf
        best = None
        for expr, vals in features:
            if monotonic() >= deadline:
                raise TimeoutError
            freq = {}
            for i in ids:
                if vals[i] != "-":
                    freq.setdefault(vals[i], Counter())[rows[i][-1]] += 1
            for v, a in freq.items():
                n = sum(a.values())
                if n == len(ids):
                    continue
                gain = sum(
                    a[t] ** 2 / n + (c - a[t]) ** 2 / (len(ids) - n) - c * c / len(ids)
                    for t, c in counts.items()
                )
                if gain > 1e-7 and (best is None or gain > best[0]):
                    best = gain, expr, vals, v
        if not best:
            return leaf
        _, expr, vals, v = best
        budget[0] -= 1
        yes = branch([i for i in ids if vals[i] == v], level + 1)
        no = branch([i for i in ids if vals[i] != v], level + 1)
        return f"{pad}if {expr}=={v}:\n{yes}\n{pad}else:\n{no}"

    body = branch(list(range(len(rows))), 3)
    yield HEADER + body + "\n    return a", dict(kind="cell_partition", splits=9 - budget[0])


def projections(examples, deadline):
    """Find a map back to input coordinates. Test samples before a charged full replay."""
    sizes = [(*dims(e["x"]), *dims(e["y"])) for e in examples]
    envs = [(h, w) for h, w, _, _ in sizes]
    forms = {"1": lambda h, w: 1, "h": lambda h, w: h, "w": lambda h, w: w}
    for d in (2, 3, 4):
        for axis in ("h", "w"):
            for offset in (0, 1):
                forms[f"({axis}+{offset})//{d}"] = lambda h, w, a=axis, k=d, b=offset: (
                    ((h if a == "h" else w) + b) // k
                )

    def dimension(index):
        targets = [s[index] for s in sizes]
        for name, op in forms.items():
            if [op(h, w) for h, w in envs] == targets:
                return name
        if len(set(targets)) == 1:
            return str(targets[0])

    height, width = dimension(2), dimension(3)
    if not height or not width:
        return

    def coords(i, n, m):
        return (i, n - 1 - i, n - m + i, m - 1 - i, (n - m) // 2 + i, n * i // m, i % n)

    def expressions(i, n, m):
        return (
            i,
            f"{n}-1-{i}",
            f"{n}-{m}+{i}",
            f"{m}-1-{i}",
            f"({n}-{m})//2+{i}",
            f"{n}*{i}//{m}",
            f"{i}%{n}",
        )

    for swap in (False, True):
        a, b = (("j", "W"), ("i", "H")) if swap else (("i", "H"), ("j", "W"))
        for iy, ix in product(range(7), repeat=2):
            if monotonic() >= deadline:
                raise TimeoutError
            ok = True
            for e, (h, w, H, W) in zip(examples, sizes):
                for k in range(min(13, H * W)):
                    i, j = divmod(k * (H * W - 1) // max(1, min(12, H * W - 1)), W)
                    y = coords(j if swap else i, h, W if swap else H)[iy]
                    x = coords(i if swap else j, w, H if swap else W)[ix]
                    if not (0 <= y < h and 0 <= x < w and e["x"][y][x] == e["y"][i][j]):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                row = expressions(a[0], "h", a[1])[iy]
                col = expressions(b[0], "w", b[1])[ix]
                src = f"""def solve(x):
    h = len(x)
    w = len(x[0])
    H = {height}
    W = {width}
    a = matrix(H,W,0)
    for i in range(H):
        for j in range(W):
            a[i][j] = x[{row}][{col}]
    return a"""
                yield src, dict(kind="coordinate_map", row=row, column=col)


def proposals(examples, deadline, guided, failed):
    if any(dims(e["x"]) != dims(e["y"]) for e in examples):
        yield from projections(examples, deadline)
        return
    changes = Counter(
        (a, b) for e in examples for u, v in zip(e["x"], e["y"]) for a, b in zip(u, v) if a != b
    )
    if not changes:
        return
    if guided and failed:
        # Try to repair the first actual counterexample, preserving input roles.
        for error in failed:
            n, i, j = error[:3]
            a, b = examples[n]["x"][i][j], examples[n]["y"][i][j]
            if (a, b) in changes:
                yield from footprint(examples, a, b)
                break
    for (a, b), _ in changes.most_common(3):
        yield from footprint(examples, a, b)
    yield from projections(examples, deadline)
    yield from pixel_tree(examples, deadline)
