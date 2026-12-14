"""Bounded search over executable intermediates. Only training pairs supervise edits."""

from time import monotonic
from itertools import product
from .crucible_induction import pixel_tree
from .arc_dev import dims
from .specialist import digest


def dimensions(examples, axis):
    pairs = [(dims(e["x"])[axis], dims(e["y"])[axis]) for e in examples]
    a, b = pairs[0]
    if all(n * b == m * a for n, m in pairs):
        from math import gcd

        d = gcd(a, b)
        return f"{'hw'[axis]}*{b // d}//{a // d}"
    if all(m == b for _, m in pairs):
        return str(b)


def frames(examples, deadline, adaptive):
    H, W = (dimensions(examples, k) for k in range(2))
    if not H or not W:
        return
    names = ("periodic", "scaled", "mirror")
    pool = []
    for r, c in product(range(3), repeat=2):
        if monotonic() >= deadline:
            raise TimeoutError

        def axis(i, n, m, k):
            return (i % n, i * n // m, n - 1 - i % n)[k]

        def expr(i, n, m, k):
            return (f"{i}%{n}", f"{i}*{n}//{m}", f"{n}-1-{i}%{n}")[k]

        samples = []
        for e in examples:
            x = e["x"]
            h, w = dims(x)
            u, v = dims(e["y"])
            samples.append(
                [
                    x[axis(i, h, u, r)][axis(j, w, v, c)] == e["y"][i][j]
                    for i in range(u)
                    for j in range(v)
                    if (i * v + j) % max(1, u * v // 32) == 0
                ]
            )
        src = f"""def solve(x):
    h=len(x)
    w=len(x[0])
    H={H}
    W={W}
    a=matrix(H,W,0)
    for i in range(H):
        for j in range(W):
            a[i][j]=x[{expr("i", "h", "H", r)}][{expr("j", "w", "W", c)}]
    return a"""
        hits = sum(map(sum, samples))
        pool.append(
            (
                src,
                dict(
                    kind="frame",
                    axes=[names[r], names[c]],
                    sample_hits=hits,
                    sampled=sum(map(len, samples)),
                ),
            )
        )
    if adaptive:
        pool.sort(key=lambda t: -t[1]["sample_hits"])
    yield from pool


def compose(examples, row, deadline):
    o = row["observation"]
    mid = o.get("intermediate", [])
    if len(mid) != len(examples) or not any(o["errors"]):
        return
    if any(dims(x) != dims(e["y"]) for x, e in zip(mid, examples)):
        return
    pairs = [dict(x=x, y=e["y"]) for x, e in zip(mid, examples)]
    for src, meta in pixel_tree(pairs, deadline, alternate_boundaries=True):
        base = o["source"]
        if "def stage" in base or "def solve(x):" not in base:
            return
        program = (
            base.replace("def solve(x):", "def stage(x):", 1)
            + "\n"
            + src.replace("def solve(x):", "def solve(x):\n    x = stage(x)", 1)
        )
        if len(program) <= 8192:
            yield (
                program,
                dict(
                    kind="compose",
                    parent=row["selected"],
                    intermediate_digest=digest(mid),
                    operation=meta,
                    trigger=o.get("conflicts", [])[:1],
                ),
            )


def contrast(history):
    fits = [r for r in history if r["observation"].get("prediction")]
    for a, b in product(fits, fits):
        x, y = (r["observation"]["prediction"] for r in (a, b))
        if x == y:
            continue
        test = dict(
            pair=[a["selected"], b["selected"]],
            status="UNKNOWN",
            dimensions=[dims(x), dims(y)],
        )
        if dims(x) == dims(y):
            test["cell"] = next(
                [i, j, u, v]
                for i, line in enumerate(x)
                for j, u in enumerate(line)
                if u != (v := y[i][j])
            )
        return test
