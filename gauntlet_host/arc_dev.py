"""Experimental grid programs. Only demonstrations can constrain a query."""

import itertools
from collections import Counter

from .development import plan
from .joint import run
from .merged_grid import Synthesis, apply
from .specialist import digest


class Inapplicable(Exception):
    pass


def need(test):
    if not test:
        raise Inapplicable


def dims(g):
    return len(g), len(g[0])


def lines(a):
    return ["".join(row) for row in a]


def mode(g):
    return Counter("".join(g)).most_common(1)[0][0]


def pts(g):
    return {(i, j) for i, r in enumerate(g) for j in range(len(r))}


def colors(g):
    groups = {}
    for y, row in enumerate(g):
        for x, c in enumerate(row):
            groups.setdefault(c, set()).add((y, x))
    return groups


def box(s):
    need(s)
    y, x = zip(*s)
    return min(y), min(x), max(y) + 1, max(x) + 1


def crop(g, b):
    y, x, h, w = b
    return [r[x:w] for r in g[y:h]]


def rotate(g, n=1):
    for _ in range(n % 4):
        g = lines(zip(*g[::-1]))
    return g


def near(p, diagonal=False):
    y, x = p
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            if abs(i) + abs(j) == 1 or (diagonal and i * j):
                yield y + i, x + j


def components(s, diagonal=False):
    rest = set(s)
    while rest:
        q = [rest.pop()]
        for p in q:
            for n in near(p, diagonal):
                if n in rest:
                    rest.remove(n)
                    q.append(n)
        yield set(q)


def unique(s):
    s = set(s)
    need(len(s) == 1)
    return next(iter(s))


def symmetry(g, project=False):
    """Find an occluder. Use only symmetries supported outside the gap."""
    h, w = dims(g)
    options = []
    for c, s in colors(g).items():
        a, b, u, v = box(s)
        if len(s) == (u - a) * (v - b) and 1 < len(s) < h * w // 2:
            options.append((c, a, b, u, v))
    c, a, b, u, v = unique(options)
    others = sorted(pts(g) - colors(g)[c])
    maps = []
    for axis, size in enumerate((h, w)):
        for k in sorted(range(size // 2, 2 * size - size // 2), key=lambda x: abs(x - size + 1)):
            if all(
                not 0 <= k - p[axis] < size
                or (g[k - y][x] if axis == 0 else g[y][k - x]) in (c, g[y][x])
                for p in others
                for y, x in [p]
            ):
                maps.append((axis, k))
                break
    need(maps)
    out = list(map(list, g))
    for y in range(a, u):
        for x in range(b, v):
            ys = {y} | {k - y for d, k in maps if d == 0}
            xs = {x} | {k - x for d, k in maps if d == 1}
            votes = {g[i][j] for i in ys for j in xs if 0 <= i < h and 0 <= j < w} - {c}
            if not votes and h == w:
                # A transposed band may supply additional evidence at clipped edges.
                sources = [
                    (i, j) for i in ys for j in xs if 0 <= i < w and 0 <= j < h and g[j][i] != c
                ]

                def support(i, j):
                    return sum(
                        1 if g[z][t] == g[t][z] else -1
                        for z in range(min(w, h))
                        for t in [j]
                        if c not in (g[z][t], g[t][z])
                    )

                votes = {g[j][i] for i, j in sources if support(i, j) > 0 or support(j, i) > 0}
            out[y][x] = unique(votes)
    return lines(out) if project else crop(lines(out), (a, b, u, v))


def spin(g):
    """Detached strokes give quarter-turn counts for matching color layers."""
    bg = mode(g)
    blobs = sorted(components(pts(g) - colors(g)[bg], True), key=len, reverse=True)
    need(len(blobs) > 1)

    # Find the densest square cluster separated by an empty row or column.
    def spans(seq):
        parts = []
        for x in sorted(set(seq)):
            if not parts or x > parts[-1][-1] + 1:
                parts.append([])
            parts[-1].append(x)
        return parts

    ink = pts(g) - colors(g)[bg]
    choices = []
    for d in (0, 1):
        for span in spans(p[d] for p in ink):
            cluster = {p for p in ink if p[d] in span}
            y, x, u, v = box(cluster)
            if u - y == v - x and cluster != ink:
                choices.append((len(cluster), (y, x, u, v)))
    # Interior empty rows can split the object into several components.
    # Detached commands are single straight strokes on the opposite side.
    for axis in (0, 1):
        for cut in range(1, len(g) if axis == 0 else len(g[0])):
            if any(p[axis] == cut for p in ink):
                continue
            for less in (True, False):
                subset = {p for p in ink if (p[axis] < cut) == less}
                if not subset or subset == ink:
                    continue
                a, b, u, v = box(subset)
                if u - a == v - b:
                    choices.append((len(subset), (a, b, u, v)))
    need(choices)
    _, (y, x, u, v) = max(choices)
    side = u - y
    art = crop(g, (y, x, u, v))
    count = Counter("".join(g)) - Counter("".join(art))
    out = [[bg] * side for _ in art]
    for c in sorted(set("".join(art)) - {bg}):
        for i, j in colors(rotate(art, count[c]))[c]:
            need(out[i][j] == bg)
            out[i][j] = c
    return lines(out)


def framed(g):
    """Find complete rectangular borders even in a striped background."""
    h, w = dims(g)
    if len(colors(g)) < 2:
        return
    for a in range(h - 3):
        for b in range(w - 3):
            c = g[a][b]
            if g[a + 1][b] != c or g[a][b + 1] != c or g[a + 1][b + 1] == c:
                continue
            for u in range(a + 3, h):
                if g[u][b] != c or g[u][b + 1] != c:
                    continue
                for v in range(b + 3, w):
                    if g[a][v] != c or g[u][v] != c:
                        continue
                    if g[a][b : v + 1] == g[u][b : v + 1] == c * (v - b + 1) and all(
                        g[i][b] == g[i][v] == c for i in range(a, u + 1)
                    ):
                        q = crop(g, (a, b, u + 1, v + 1))
                        if mode([r[1:-1] for r in q[1:-1]]) != c:
                            yield q


def stamp(g):
    panels = sorted(framed(g), key=lambda q: len(q) * len(q[0]), reverse=True)[:2]
    need(len(panels) == 2)
    answers = []
    for source, target in [panels, panels[::-1]]:

        def markers(q):
            interior = [s[1:-1] for s in q[1:-1]]
            return {(i + 1, j + 1) for i, j in pts(interior) if interior[i][j] != mode(interior)}

        marks = markers(target)
        if not marks:
            continue
        groups = list(components(markers(source), True))
        tiles = {}
        for color in sorted({target[i][j] for i, j in marks}):
            patterns = set()
            for group in groups:
                anchors = [p for p in group if source[p[0]][p[1]] == color]
                if len(anchors) == 1 and len(group) > 1:
                    i, j = anchors[0]
                    patterns.add(tuple(sorted((y - i, x - j, source[y][x]) for y, x in group)))
            if len(patterns) == 1:
                tiles[color] = patterns.pop()
        if not all(target[i][j] in tiles for i, j in marks):
            continue
        out = list(map(list, target))
        for i, j in sorted(marks):
            tile = tiles[target[i][j]]
            for dy, dx, c in tile:
                need(0 < i + dy < len(out) - 1 and 0 < j + dx < len(out[0]) - 1)
                out[i + dy][j + dx] = c
        answers.append(tuple(lines(out)))
    return list(unique(answers))


def counts(g):
    """Count enclosed partitions per frame. Restore occluded line segments."""
    groups = colors(g)
    bg = mode(g)
    bars = []
    noise = []
    for c, s in groups.items():
        if c == bg:
            continue
        y, x, u, v = box(s)
        h, w = u - y, v - x
        if (
            min(h, w) < 3
            or sum(g[y][j] == c for j in range(x, v)) < w * 0.45
            or sum(g[i][x] == c for i in range(y, u)) < h * 0.45
        ):
            noise.append(c)
            continue
        interior = {(i, j) for i in range(y + 1, u - 1) for j in range(x + 1, v - 1)}
        wall = s & interior
        for axis in [0, 1]:
            for pos in sorted({p[axis] for p in wall}):
                seq = sorted(p for p in interior if p[axis] == pos)
                flags = [p in s for p in seq]
                if sum(flags) < 2:
                    continue
                for k, (i, j) in enumerate(seq):
                    if g[i][j] == bg:
                        continue
                    if (k == 0 or flags[k - 1]) and (k == len(seq) - 1 or flags[k + 1]):
                        wall.add((i, j))
        num = len(list(components(interior - wall)))
        need(num > 0)
        bars.append((num, c))
    filler = unique(noise)
    need(bars and max(bars)[0] <= 30)
    return [(c * n).ljust(max(bars)[0], filler) for n, c in sorted(bars)]


def tile(g, arg):
    """Periodically repeat a binary motif and mark the central panel."""
    bg = mode(g)
    pattern = crop(g, box(pts(g) - colors(g)[bg]))
    h, w = dims(pattern)
    H, W, ink, middle = arg.split(",")
    H, W = int(H), int(W)
    return [
        "".join(
            bg
            if pattern[(i + h // 2) % h][(j + w // 2) % w] == bg
            else middle
            if H // 3 <= i < H - H // 3 and W // 3 <= j < W - W // 3
            else ink
            for j in range(W)
        )
        for i in range(H)
    ]


def panels(g):
    """Decode side panels as a tile, occupancy mask, anchor and rotation key."""
    separators = [
        j
        for j, r in enumerate(zip(*g))
        if len(set(r)) == 1
        and 0 < j < len(g[0]) - 1
        and sum(s[:j] == r[0] * j or s[j + 1 :] == r[0] * (len(s) - j - 1) for s in g) == 2
    ]
    need(1 <= len(separators) <= 2)
    a = separators[0]
    b = separators[-1] if len(separators) > 1 else len(g[0])
    out = [list(r[a + 1 : b]) for r in g]
    need(out[0])
    for side in [[r[:a] for r in g]] + ([[r[b + 1 :] for r in g]] if b < len(g[0]) else []):
        bg = mode([r for r in side[: len(g) // 2]])
        borders = [i for i, row in enumerate(side) if len(set(row)) == 1 and row[0] == g[0][a]]
        need(len(borders) == 2)
        top, bot = borders

        def areas(part, bg=bg):
            data = [i for i, r in enumerate(part) if r.strip(bg)]
            runs = []
            for i in data:
                if not runs or runs[-1][-1] + 1 != i:
                    runs.append([])
                runs[-1].append(i)
            return [
                crop(
                    part,
                    box({p for p in pts(part) if p[0] in indices and part[p[0]][p[1]] != bg}),
                )
                for indices in runs
            ]

        blocks = areas(side[:top])
        need(len(blocks) == 2)
        patch, mask = blocks
        keys = [crop(side, (top + 1, 0, bot, len(side[0]))), side[bot + 1 :]]
        coords = []
        for key in keys:
            need(key)
            c = unique(set("".join(key)) - {g[0][a], bg})
            coords.append(colors(key)[c])
        valid = [j for j in range(len(keys[1][0])) if any(r[j] != g[0][a] for r in keys[1])]
        need(valid)
        center = (len(keys[1]) // 2, (min(valid) + max(valid)) // 2)
        end = unique(coords[1] - {center})
        turns = {(-1, 0): 0, (0, 1): 1, (1, 0): 2, (0, -1): 3}.get(
            (end[0] - center[0], end[1] - center[1])
        )
        need(turns is not None)
        mask = rotate(mask, turns)
        inverse = dict(zip(sorted(colors(patch)), sorted(colors(patch), reverse=True)))
        anchor = unique(coords[0])
        y = 0 if anchor[0] == 0 else len(out) - len(mask) * len(patch)
        x = 0 if anchor[1] < center[1] else len(out[0]) - len(mask[0]) * len(patch[0])
        need(min(y, x) >= 0)
        for i, j in pts(mask):
            if mask[i][j] != bg:
                for u, v in pts(patch):
                    out[y + i * len(patch) + u][x + j * len(patch[0]) + v] = inverse[patch[u][v]]
    return lines(out)


def path(g):
    """Infer a unique path through aligned tiles spelling a detached color key."""
    bg = mode(g)
    objs = list(components(pts(g) - colors(g)[bg]))
    blocks = []
    key = []
    for group in objs:
        a, b, u, v = box(group)
        if len(group) == 1:
            key.append((a, b, g[a][b]))
        else:
            need((u - a) * (v - b) == len(group))
            label = group - colors(g)[g[a][b]]
            c = unique(g[i][j] for i, j in label)
            blocks.append((a, b, u, v, box(label), c))
    need(2 <= len(key) <= len(blocks) <= 24)
    need(len({i for i, j, c in key}) == 1 or len({j for i, j, c in key}) == 1)
    routes = [([], set(range(len(blocks))))]
    for i, j, c in sorted(key):
        nxt = []
        for order, unused in routes:
            for index in sorted(unused):
                a, b, u, v, _, name = blocks[index]
                if name != c:
                    continue
                if order:
                    y, x, h, w, _, _ = blocks[order[-1]]
                    if a != y and b != x:
                        continue
                    if any(
                        (a == y == r and min(b, x) < s < max(b, x))
                        or (b == x == s and min(a, y) < r < max(a, y))
                        for r, s, *_ in blocks
                    ):
                        continue
                nxt.append((order + [index], unused - {index}))
                need(len(nxt) <= 256)
        routes = nxt
    need(len(routes) == 1)
    chain = [blocks[i] for i in routes[0][0]]
    out = list(map(list, g))
    for (a, b, u, v, (r, s, t, right), c), (y, x, h, w, _, _) in itertools.pairwise(chain):
        for i in range(r, t) if a == y else range(min(u, h), max(a, y)):
            for j in range(s, right) if b == x else range(min(v, w), max(b, x)):
                out[i][j] = c
    return lines(out)


def rays(g):
    """A thin launch stroke and components with a colored exit face."""
    bg = mode(g)
    groups = list(components(pts(g) - colors(g)[bg]))

    def heading(s, marks):
        y, x, u, v = box(s)
        return unique(
            (di, dj)
            for di, dj in ((0, 1), (0, -1), (1, 0), (-1, 0))
            if (x != v - 1 or not dj)
            and (y != u - 1 or not di)
            and all(
                (i == y if di == -1 else i == u - 1 if di else j == x if dj == -1 else j == v - 1)
                for i, j in marks
            )
        )

    start = unique(k for k, s in enumerate(groups) if 1 in dims(crop(g, box(s))) and len(s) >= 3)
    ray = groups[start]
    count = Counter(g[i][j] for i, j in ray)
    need(len(count) == 2)
    paint = count.most_common()[0][0]
    out = [[bg] * len(g[0]) for _ in g]
    todo = [(start, {p for p in ray if g[p[0]][p[1]] != paint})]
    seen = set()
    while todo:
        k, marks = todo.pop()
        need(k not in seen)
        seen.add(k)
        di, dj = heading(groups[k], marks)
        for i, j in groups[k]:
            out[i][j] = paint
        while marks:
            marks = {
                (i + di, j + dj)
                for i, j in marks
                if 0 <= i + di < len(g) and 0 <= j + dj < len(g[0])
            }
            hit = {idx for idx, s in enumerate(groups) if marks & s}
            if hit:
                idx = unique(hit)
                s = groups[idx]
                counts = Counter(g[i][j] for i, j in s)
                need(len(counts) == 2)
                port = counts.most_common()[-1][0]
                todo.append((idx, {p for p in s if g[p[0]][p[1]] == port}))
                break
            for i, j in marks:
                out[i][j] = paint
    return lines(out)


def radial(g):
    """Extend a square ring by a half-turn per tile. Copy inward tips to its center."""
    bg = mode(g)
    y, x, u, v = box(pts(g) - colors(g)[bg])
    need(u - y == v - x and (u - y) % 3 == 0)
    n = (u - y) // 3
    need(n >= 3 and n % 2 == 1)
    out = list(map(list, g))
    blocks = []
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            if not (i or j):
                continue
            a, b = y + (1 + i) * n, x + (1 + j) * n
            q = crop(g, (a, b, a + n, b + n))
            need(bg not in "".join(q))
            blocks.extend(q)
            for r, line in enumerate(rotate(q, 2)):
                for s, c in enumerate(line):
                    m, k = a + i * n + r, b + j * n + s
                    if 0 <= m < len(g) and 0 <= k < len(g[0]):
                        out[m][k] = c
    for i in range(n):
        for j in range(n):
            a, b = y + n + i, x + n + j
            need(g[a][b] == bg)
            r = i - 1 if i == 0 else i + 1 if i == n - 1 else i
            s = j - 1 if j == 0 else j + 1 if j == n - 1 else j
            out[a][b] = g[y + n + r][x + n + s] if (i, j) != (r, s) else mode(blocks)
    return lines(out)


def connected(g):
    """Trace a wire from a singleton color key to adjacent enclosed regions."""
    bg = mode(g)
    groups = colors(g)
    wires = {}
    holes = []
    for c, s in groups.items():
        if c == bg or len(s) != 1:
            continue
        p = next(iter(s))
        for r in near(p):
            if r in groups[bg]:
                continue
            i, j = r
            if 0 <= i < len(g) and 0 <= j < len(g[0]) and len(groups[g[i][j]]) > 1:
                wires.setdefault(g[i][j], set()).add(c)
    need(wires)
    for region in components(groups[bg]):
        edge = {
            p
            for q in region
            for p in near(q)
            if p not in region and 0 <= p[0] < len(g) and 0 <= p[1] < len(g[0])
        }
        border = {g[i][j] for i, j in edge}
        if len(border) != 1 or len(edge) < 4 or next(iter(border)) in wires:
            continue
        holes.append((region, edge))
    out = list(map(list, g))
    # Follow circuits. Wires can pass through a ring, but two touching
    # rings alone cannot transmit a signal.
    reach = {}
    for c, keys_for_wire in wires.items():
        wire = groups[c]
        seen = {p for p in wire if any(q in groups[k] for q in near(p) for k in keys_for_wire)}
        q = list(seen)
        for p in q:
            if p in wire:
                for di, dj in [
                    (1, 1),
                    (1, -1),
                    (-1, 1),
                    (-1, -1),
                    (1, 0),
                    (-1, 0),
                    (0, 1),
                    (0, -1),
                ]:
                    i, j = p
                    for n in near((i + di, j + dj), True):
                        if (
                            n in wire
                            and n not in seen
                            and 0 <= i + di < len(g)
                            and 0 <= j + dj < len(g[0])
                            and g[i + di][j + dj] in wires
                        ):
                            seen.add(n)
                            q.append(n)
            for n in near(p, True):
                i, j = n
                if n in seen or not (0 <= i < len(g) and 0 <= j < len(g[0])):
                    continue
                if g[i][j] == bg or (g[i][j] in wires and n not in wire):
                    continue
                if n in wire or p in wire or g[p[0]][p[1]] == g[i][j]:
                    seen.add(n)
                    q.append(n)
        reach[c] = seen & wire
    for region, edge in holes:
        around = {q for p in edge for q in near(p, True)}
        keys = {v for c, values in wires.items() if reach[c] & around for v in values}
        if len(keys) == 1:
            for i, j in region:
                out[i][j] = next(iter(keys))
    return lines(out)


def basic(g, rule):
    bg = mode(g)
    if rule.startswith("repeat:"):
        m, n = map(int, rule.split(":")[1].split(","))
        need(m * len(g) <= 30 and n * len(g[0]) <= 30)
        return [r * n for r in g] * m
    if rule == "trim":
        return crop(g, box(pts(g) - colors(g)[bg]))
    if rule == "compress":
        for _ in range(2):
            g = lines(zip(*[r for i, r in enumerate(g) if not i or r != g[i - 1]]))
        return g
    if rule.startswith("object"):
        groups = list(components(pts(g) - colors(g)[bg], True))
        need(groups)
        return crop(
            g,
            box((max if rule == "objectLarge" else min)(groups, key=lambda s: (len(s), min(s)))),
        )
    if rule.startswith("rot"):
        return rotate(g, int(rule[-1]))
    if rule == "flipX":
        return [r[::-1] for r in g]
    if rule == "flipY":
        return g[::-1]
    if rule == "transpose":
        return lines(zip(*g))
    if rule.startswith("expand:"):
        h, w = map(int, rule.split(":")[1].split(","))
        need(h * len(g) <= 30 and w * len(g[0]) <= 30)
        return ["".join(c * w for c in r) for r in g for _ in range(h)]
    if rule.startswith("tile:"):
        return tile(g, rule.split(":")[1])
    functions = {
        "reconstruct": symmetry,
        "repair": lambda r: symmetry(r, True),
        "spin": spin,
        "stamp": stamp,
        "counts": counts,
        "panels": panels,
        "path": path,
        "rays": rays,
        "radial": radial,
        "connected": connected,
    }
    if rule in functions:
        return functions[rule](g)
    return apply(g, rule)


def execute(g, rule):
    for op in rule.split("|"):
        g = basic(g, op)
        need(g and g[0] and max(dims(g)) <= 30 and all(len(r) == len(g[0]) for r in g))
    return g


def propose(examples, resize):
    if resize:
        yield from [
            "trim",
            "objectLarge",
            "objectSmall",
            "compress",
            "reconstruct",
            "spin",
            "stamp",
            "counts",
            "panels",
        ]
        scales = set()
        for e in examples:
            a, b = dims(e["x"])
            u, v = dims(e["y"])
            if u % a == v % b == 0:
                scales.add((u // a, v // b))
        if len(scales) == 1:
            h, w = scales.pop()
            yield f"expand:{h},{w}"
            yield f"repeat:{h},{w}"
        sizes = {dims(e["y"]) for e in examples}
        if len(sizes) == 1:
            h, w = sizes.pop()
            y = examples[0]["y"]
            palette = set("".join(y)) - {mode(examples[0]["x"])}
            if len(palette) == 2:
                fg, mid = sorted(palette, key=lambda c: (-"".join(y).count(c), c))
                yield f"tile:{h},{w},{fg},{mid}"
    else:
        yield from [
            "identity",
            "path",
            "rays",
            "radial",
            "connected",
            "repair",
            "line",
            "line-cross",
            "span-horizontal",
            "span-vertical",
            "enclosed-horizontal",
            "enclosed-vertical",
        ]
    yield from ["rot1", "rot2", "rot3", "flipX", "flipY", "transpose"]
    if resize:
        for r in ["rot1", "rot2", "rot3", "flipX", "flipY", "transpose"]:
            yield "trim|" + r


def residual(a, b):
    return (
        sum(c != d for x, y in zip(a, b) for c, d in zip(x, y))
        + len(a) * len(a[0])
        + len(b) * len(b[0])
        - 2 * min(len(a), len(b)) * min(len(a[0]), len(b[0]))
    )


class Programs(Synthesis):
    """Bounded grid checking under the existing joint loop and advisory gate."""

    def __init__(self, examples, query, incumbent=None):
        # Reuse all grid validation while allowing differently sized targets.
        if (
            not isinstance(examples, list)
            or not 1 <= len(examples) <= 16
            or any(not isinstance(e, dict) or set(e) != {"x", "y"} for e in examples)
        ):
            raise ValueError("invalid examples")
        super().__init__([{"x": g, "y": g} for g in [e["x"] for e in examples]], query, incumbent)
        Synthesis([{"x": e["y"], "y": e["y"]} for e in examples], query)
        self.examples = examples
        self.resize = any(dims(e["x"]) != dims(e["y"]) for e in examples)
        self.decisions = []

    def generate(self, history, adaptive):
        tried = {r["selected"] for r in history}
        base = list(propose(self.examples, self.resize))
        if adaptive and history:
            if not self.resize:
                base = super().generate(history, True) + base
            for h in history:
                o = h["observation"]
                if not o.get("aligned") or sum(o["errors"]) == 0 or "|" in h["selected"]:
                    continue
                changes = o["recolor"]
                if changes and h["selected"] != "identity":
                    base.insert(0, h["selected"] + "|recolor:" + changes)
        return [r for r in dict.fromkeys(base) if r not in tried]

    def select(self, candidates, history):
        # Compare rival representative programs against the no-fit hypothesis.
        # Costs are ordering priors, never evidence. Exact checks consume slots.
        window = candidates[:15]
        names = [f"p{i:02}" for i in range(len(window))]

        def cost(r):
            if r == "identity":
                return 1
            if "recolor:" in r:
                return 2
            if r in ("trim", "transpose", "rot1", "rot2", "rot3", "flipX", "flipY"):
                return 3
            if r.startswith(("span", "enclosed")):
                return 9
            return 5

        probes = [
            {
                "id": name,
                "cost": cost(rule),
                "applicable": True,
                "predictions": {s: ("MET" if s == name else "NOT_MET") for s in names + ["none"]},
            }
            for name, rule in zip(names, window)
        ]
        chosen = plan(
            {
                "hypotheses": names + ["none"],
                "probes": probes,
                "observations": [],
                "remaining_budget": 100,
            }
        )["next_probe"]
        rule = window[names.index(chosen["id"])]
        self.decisions.append(
            {
                "candidates": window,
                "expected": "Exact only under this representative; otherwise reject this program",
                "probe": chosen,
                "rule": rule,
            }
        )
        return rule

    def check(self, rule, remaining):
        outputs = []
        try:
            for e in self.examples:
                outputs.append(execute(e["x"], rule))
        except Inapplicable:
            return {
                "state": "OBSERVED",
                "errors": [sum(len(r) for r in e["y"]) for e in self.examples],
                "prediction": None,
                "applicable": False,
                "conflicts": [],
            }
        errors = [residual(o, e["y"]) for o, e in zip(outputs, self.examples)]
        aligned = all(dims(o) == dims(e["y"]) for o, e in zip(outputs, self.examples))
        conflicts = []
        table = {}
        if aligned:
            for n, (o, e) in enumerate(zip(outputs, self.examples)):
                for i, j in sorted(pts(o)):
                    a, b = o[i][j], e["y"][i][j]
                    table.setdefault(a, set()).add(b)
                    if a != b and rule == "identity":
                        conflicts.append([n, i, j])
        recolor = (
            ",".join(a + min(s) for a, s in sorted(table.items()) if a not in s)
            if all(len(s) == 1 for s in table.values())
            else ""
        )
        prediction = None
        if not any(errors):
            try:
                prediction = execute(self.query, rule)
            except Inapplicable:
                pass
        return {
            "state": "OBSERVED",
            "errors": errors,
            "aligned": aligned,
            "conflicts": conflicts,
            "recolor": recolor,
            "prediction": prediction,
            "applicable": True,
        }


def solve(examples, query, *, slots=24, seconds=15, incumbent=None):
    """Explicit local research arm. No provider, storage or action execution."""
    adapter = Programs(examples, query, incumbent)
    result = run(adapter, adaptive=True, slots=slots, seconds=seconds)
    result.update(
        decisions=adapter.decisions,
        model_calls=0,
        input_digest=digest([examples, query, incumbent]),
    )
    return result
