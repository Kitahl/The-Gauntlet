"""Opt-in spatial programs. Discovery sees demonstrations only.
A view binds source coordinates. A renderer consumes that same binding.
Each full program goes through one charged joint.run check.
"""

from collections import Counter
from itertools import product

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
    pts,
    residual,
    rotate,
)


def rect(b):
    y, x, u, v = b
    return set(product(range(y, u), range(x, v)))


def bounds(g):
    return 0, 0, *dims(g)


def frame(g, bg, diagonal=False):
    return sorted(components(pts(g) - colors(g).get(bg, set()), diagonal), key=box)


def canvas(h, w, bg):
    need(0 < h <= 30 and 0 < w <= 30)
    return [[bg] * w for _ in range(h)]


def paste(out, part, y, x, transparent=None):
    h, w = dims(part)
    need(0 <= y <= len(out) - h and 0 <= x <= len(out[0]) - w)
    for i, row in enumerate(part):
        for j, c in enumerate(row):
            if c != transparent:
                out[y + i][x + j] = c


def depth(g, wall):
    # Erode each connected domain simultaneously. Read a repeated palette
    # from marked layers, including implicit background layers.
    bg = mode(g)
    a = list(map(list, g))
    for domain in components(pts(g) - colors(g)[wall]):
        layers = []
        while domain:
            edge = {
                (y, x)
                for y, x in domain
                if any((y + dy, x + dx) not in domain for dy, dx in product((-1, 0, 1), repeat=2))
            }
            layers.append(edge)
            domain = domain - edge
        palette = []
        for edge in layers:
            marks = {g[y][x] for y, x in edge} - {bg}
            need(len(marks) <= 1)
            palette.append(next(iter(marks), bg))
        while len(palette) > 1 and palette[-1] == bg:
            palette.pop()
        for i, edge in enumerate(layers):
            for y, x in edge:
                a[y][x] = palette[i % len(palette)]
    return lines(a)


def subtract_masks(g, bg, diagonal):
    parts = frame(g, bg, diagonal)
    blocks = [s for s in parts if len(s) == len(rect(box(s))) and len(s) > 1]
    need(blocks)
    a = list(map(list, g))
    for s in blocks:
        y, x, u, v = box(s)
        c = g[y][x]
        need(min(u - y, v - x) > 2)
        rest = colors(g)[c] - s
        i, j, b, d = box(rest)
        need(b - i == u - y - 2 and d - j == v - x - 2)
        for m, n in rest:
            a[y + 1 + m - i][x + 1 + n - j] = bg
    i, j, b, d = box(set.union(*blocks))
    return crop(lines(a), (max(0, i - 1), max(0, j - 1), min(len(g), b + 1), min(len(g[0]), d + 1)))


def stacks(g, bg, transpose, reverse):
    # Find the two ordered border axes, then read the foreground in
    # major/minor runs and centre each tile in a common frame.
    h, w = dims(g)
    axes = []
    for y, x in product((0, h - 1), (0, w - 1)):
        row = set(g[y][:x] + g[y][x + 1 :])
        col = {g[i][x] for i in range(h) if i != y}
        if len(row) == len(col) == 1 and len(row | col | {g[y][x]}) == 3:
            axes.append((y, x, min(row), min(col)))
    need(len(axes) == 1)
    y, x, a, b = axes[0]
    grid = [row[1:] if x == 0 else row[-2::-1] for row in (g[1:] if y == 0 else g[-2::-1])]
    swap = (a > b) ^ transpose
    if swap:
        grid = lines(zip(*grid))
    occ = frame(grid, mode(grid))
    need(len(occ) >= 2)
    pieces = []
    for s in sorted(occ, key=box, reverse=reverse):
        need(s == rect(box(s)))
        pieces.append(crop(grid, box(s))[::-1] if swap and x == 0 else crop(grid, box(s)))
    width = max(len(p[0]) for p in pieces)
    out = canvas(sum(map(len, pieces)), width, mode(grid))
    i = 0
    for p in pieces:
        paste(out, p, i, (width - len(p[0])) // 2)
        i += len(p)
    return lines(out)


def pack(g, bg, directions):
    # Detect square frames even when adjacent borders touch.
    h, w = dims(g)
    remaining = pts(g) - colors(g)[bg]
    blocks = []
    while remaining:
        y, x = min(remaining)
        c = g[y][x]
        need(c in directions)
        for n in range(3, min(h - y, w - x) + 1):
            s = rect((y, x, y + n, x + n))
            inner = rect((y + 1, x + 1, y + n - 1, x + n - 1))
            if (
                s <= remaining
                and all(g[i][j] == c for i, j in s - inner)
                and len({g[i][j] for i, j in inner}) == 1
                and g[y + 1][x + 1] != c
            ):
                blocks.append((y, x, n, c))
                remaining -= s
                break
        else:
            raise Inapplicable
    need(len(blocks) > 1)
    out = canvas(h, w, bg)
    occupied = set()
    for y, x, n, c in sorted(blocks, key=lambda p: p[1] if directions[p[3]] < 0 else w - p[1]):
        options = range(w - n + 1) if directions[c] < 0 else range(w - n, -1, -1)
        for j in options:
            s = rect((y, j, y + n, j + n))
            if not s & occupied:
                paste(out, crop(g, (y, x, y + n, x + n)), y, j)
                occupied.update(s)
                break
        else:
            raise Inapplicable
    return lines(out)


def diagonal_regions(g, bg, paint, flip):
    if flip:
        g = g[::-1]
    strokes = []
    for part in frame(g, bg, True):
        need(len({i + j for i, j in part}) == 1)
        offsets = [i - j for i, j in part]
        strokes.append((sum(min(part)), min(offsets), max(offsets)))
    need(2 <= len(strokes) <= 40)
    out = list(map(list, g))
    for y, x in colors(g)[bg]:
        u, v = y + x, y - x
        if any(k < u and lo <= v <= hi for k, lo, hi in strokes) and any(
            k > u and lo <= v <= hi for k, lo, hi in strokes
        ):
            out[y][x] = paint
    return lines(out[::-1] if flip else out)


def expand(g, bg, n, reverse):
    # A dictionary of shapes, one placement mask per shape, and a palette.
    h, w = dims(g)
    need(h >= 2 * n + 3)
    cols = []
    for j in range(0, w - n + 1, n + 1):
        top = crop(g, (0, j, n, j + n))
        role = set("".join(top)) - {bg}
        if not role:
            break
        need(len(role) == 1)
        ink = min(role)
        key = set("".join(row[j : j + n] for row in g[2 * n + 2 :])) - {bg}
        need(len(key) == 1)
        cols.append((ink, top, min(key), crop(g, (n + 1, j, 2 * n + 1, j + n))))
    need(len(cols) >= 2)
    out = canvas(n * n, n * n, bg)
    for _, _, _, pattern in cols[::-1] if reverse else cols:
        for i, j in pts(pattern):
            if pattern[i][j] == bg:
                continue
            found = [(tile, c) for ink, tile, c, _ in cols if ink == pattern[i][j]]
            need(len(found) == 1)
            tile, c = found[0]
            paste(out, [[c if v != bg else bg for v in row] for row in tile], n * i, n * j)
    return lines(out)


def legend(g, bg, reverse):
    groups = frame(g, bg)
    keys = [
        s
        for s in groups
        if box(s)[3] - box(s)[1] == 2 and len(s) >= 3 and len({g[i][j] for i, j in s}) >= 2
    ]
    need(len(keys) == 1)
    key = keys[0]
    pairs = crop(g, box(key))
    out = list(map(list, g))
    for c, d in pairs[::-1] if reverse else pairs:
        if d == "0":
            d = bg
        marks = colors(g).get(c, set()) - key
        if not marks:
            continue
        need(len(marks) >= 2)
        for i, j in rect(box(marks)):
            if len(marks) == len(rect(box(marks))) or (i, j) not in marks:
                out[i][j] = d
        if len(marks) < len(rect(box(marks))):
            for i, j in marks:
                out[i][j] = c
    return lines(out)


def sweep(g, bg, marker):
    h, w = dims(g)
    ink = pts(g) - colors(g)[bg] - colors(g)[marker]
    out = canvas(h, w, bg)
    groups = {}
    for y, x in colors(g)[marker]:
        need(y in (0, h - 1) or x in (0, w - 1))
        vertical = y in (0, h - 1)
        pos = [i if vertical else j for i, j in ink if (j == x if vertical else i == y)]
        need(pos)
        boundary = max(pos) if y + x == (x if vertical else y) else min(pos)
        for z in range(
            min(boundary, y if vertical else x), max(boundary, y if vertical else x) + 1
        ):
            i, j = (z, x) if vertical else (y, z)
            out[i][j] = g[i][j] if (i, j) in ink else marker
    verticals = [j for i, j in colors(g)[marker] if i in (0, h - 1)]
    horizontals = [i for i, j in colors(g)[marker] if j in (0, w - 1)]
    need(len(verticals) <= 1 and len(horizontals) <= 1)
    for i, j in ink:
        if i in horizontals or j in verticals:
            continue
        dy = -1 if (i < horizontals[0] if horizontals else y == 0) else 1
        dx = -1 if (j < verticals[0] if verticals else x == 0) else 1
        groups.setdefault((dy, dx), set()).add((i, j))
    for (dy, dx), region in groups.items():
        if len(colors(g)[marker]) > 1 and not any(
            (dy < 0 and i == 0)
            or (dy > 0 and i == h - 1)
            or (dx < 0 and j == 0)
            or (dx > 0 and j == w - 1)
            for i, j in colors(g)[marker]
        ):
            continue
        y, x, b, d = box(region)
        for i, j in region:
            out[i - y if dy < 0 else h - b + i][j - x if dx < 0 else w - d + j] = g[i][j]
    return lines(out)


def dock(g, bg, connector):
    # Align equal contact sets by translation. Retain both original objects.
    parts = frame(g, bg, True)
    need(len(parts) == 2)
    sets = [s & colors(g)[connector] for s in parts]
    need(len(sets[0]) == len(sets[1]) > 0)
    i, j = min(sets[0])
    y, x = min(sets[1])
    moved = {(a + i - y, b + j - x) for a, b in parts[1]}
    need(moved & parts[0] == sets[0] and {(a + i - y, b + j - x) for a, b in sets[1]} == sets[0])
    sides = []
    for s, key in zip(parts, sets):
        sides.append(
            {
                (a, b)
                for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if all((i + a, j + b) in s - key for i, j in key)
            }
        )
    options = [v for v in sides[0] if (-v[0], -v[1]) in sides[1]]
    need(len(options) == 1)
    dy, dx = options[0]
    total = (parts[0] - sets[0]) | {(i + dy, j + dx) for i, j in moved - sets[0]}
    t, left, u, v = box(total)
    ink = {g[a][b] for a, b in set.union(*parts)} - {connector}
    need(len(ink) == 1)
    out = canvas(u - t, v - left, bg)
    for a, b in total:
        out[a - t][b - left] = min(ink)
    return lines(out)


def holes(g, bg):
    groups = frame(g, bg, True)
    need(len(groups) == 2)
    wall = Counter("".join(g)).most_common(2)[1][0]
    donor, receiver = sorted(groups, key=lambda s: len(s - colors(g)[wall]), reverse=True)
    need(not receiver - colors(g)[wall])

    def cavities(s):
        y, x, u, v = box(s)
        return [
            q
            for q in components(rect(box(s)) - (s & colors(g)[wall]))
            if all(y < i < u - 1 and x < j < v - 1 for i, j in q)
        ]

    src = cavities(donor)
    dst = cavities(receiver)
    need(0 < len(src) == len(dst) <= 40)

    def center(s, p):
        y, x, u, v = box(s)
        i, j, b, d = box(p)
        return ((i + b - 2 * y) / (u - y), (j + d - 2 * x) / (v - x))

    pairs = sorted(
        (
            sum((a - b) ** 2 for a, b in zip(center(donor, p), center(receiver, q))),
            box(p),
            box(q),
            i,
            j,
        )
        for i, p in enumerate(src)
        for j, q in enumerate(dst)
    )
    out = canvas(*dims(g), bg)
    for i, j in receiver:
        out[i][j] = wall
    used = set()
    assigned = set()
    for _, _, _, i, j in pairs:
        if i in used or j in assigned:
            continue
        used.add(i)
        assigned.add(j)
        inks = {g[y][x] for y, x in src[i]}
        need(len(inks) == 1)
        for y, x in dst[j]:
            out[y][x] = min(inks)
    return crop(lines(out), box(receiver))


def assemble(g, bg):
    from itertools import permutations

    parts = frame(g, bg)
    need(len(parts) == 4)
    width = int(sum(map(len, parts)) ** 0.5)
    need(width * width == sum(map(len, parts)))
    codes = [s for s in parts if len({g[i][j] for i, j in s}) > 1]
    need(len(codes) == 1)
    source = codes[0]
    main = Counter(g[i][j] for i, j in source).most_common(1)[0][0]
    palette = crop(g, box({p for p in source if g[p[0]][p[1]] != main}))
    need(dims(palette) == (2, 2))
    # Retain all non-overlapping orientations and require a unique cover.
    choices = {}
    for idx, s in enumerate(parts):
        y, x, b, d = box(s)
        if s is source:
            mask = {(i - y, j - x) for i, j in s}
            choices[idx, 0] = [mask]
            continue
        options = []
        for t in range(4):
            mask = frozenset((i - y, j - x) for i, j in s)
            if mask not in options:
                options.append(mask)
            s = {(j, -i) for i, j in s}
            y, x, b, d = box(s)
        for corner in range(1, 4):
            choices[idx, corner] = []
            for shape in options:
                dy = width - 1 - max(i for i, j in shape) if corner >= 2 else 0
                dx = width - 1 - max(j for i, j in shape) if corner % 2 else 0
                if min(dx, dy) >= 0 and max(max(i + dy, j + dx) for i, j in shape) < width:
                    choices[idx, corner].append({(i + dy, j + dx) for i, j in shape})
    results = set()
    for ids in permutations(range(4)):
        if parts[ids[0]] is not source:
            continue
        for masks in product(*(choices[idx, corner] for corner, idx in enumerate(ids))):
            if len(set().union(*masks)) != width**2:
                continue
            out = canvas(width, width, bg)
            for k, s in enumerate(masks):
                for i, j in s:
                    out[i][j] = palette[k // 2][k % 2]
            results.add(tuple(lines(out)))
    need(len(results) == 1)
    return list(min(results))


def bars(g, bg, add, repaint, paint):
    parts = frame(g, bg)
    out = list(map(list, g))
    counts = Counter(box(s)[1] for s in parts if box(s)[2] != len(g))
    for marker in parts:
        y, x, b, d = box(marker)
        if b != len(g) or b - y != 1:
            continue
        paste(out, [[bg] * (d - x)], y, x)
        objs = [s for s in parts if s != marker and box(s)[1] == x and box(s)[3] == d]
        need(objs)
        if g[y][x] == repaint:
            for s in objs:
                for i, j in s:
                    out[i][j] = paint
        elif g[y][x] == add:
            shape = min(objs, key=box)
            t, left, u, v = box(shape)
            pitch = y - max(i for s in objs for i, j in s) - 1 + u - t
            for k in range(
                1,
                1
                + sum(
                    counts[j]
                    for j in counts
                    if j != x and any(g[i][j] == repaint for i in [len(g) - 1])
                ),
            ):
                need(t >= k * pitch)
                for i, j in shape:
                    out[i - k * pitch][j] = g[i][j]
        else:
            raise Inapplicable
    return lines(out)


def route(g, bg, ink, tick, body):
    # Normalize travel to increasing row. A barrier's tick count sets
    # clearance before and after the crossing.
    need(len(colors(g)[ink]) == 1)
    for turn in range(4):
        a = rotate(g, turn)
        start, j = min(colors(a)[ink])
        if start == 0:
            break
    need(start == 0)
    out = list(map(list, a))
    i = 0
    for y, row in enumerate(a):
        indices = [k for k, v in enumerate(row) if v in (tick, body)]
        if not indices:
            continue
        for k in indices:
            out[y][k] = body
        space = row.count(tick) + 1
        dest = min(indices) - space if max(indices) == len(row) - 1 else max(indices) + space
        need(i <= y - space and 0 <= dest < len(row))
        while i < y - space:
            i += 1
            out[i][j] = ink
        for k in range(min(j, dest), max(j, dest) + 1):
            out[i][k] = ink
        j = dest
    for t in range(i, len(a)):
        out[t][j] = ink
    return rotate(lines(out), (-turn) % 4)


def match_symbols(g, bg, highlight, success, failure):
    div = [i for i, row in enumerate(g) if len(set(row)) == 1 and row[0] != bg]
    need(len(div) == 2)
    y, b = div
    n = y
    need(n >= 3 and (b - y - 2) % n == 0 and (len(g[0]) - 2) % n == 0)

    def shape(t, left):
        return crop(g, (t + 1, left + 1, t + n - 1, left + n - 1))

    cols = list(range(1, len(g[0]) - 1, n))
    choices = [(i, j) for i in range(y + 2, b - 1, n) for j in cols]
    out = list(map(list, g))
    for j in cols:
        ref = shape(0, j)
        for i, left in choices:
            if shape(i, left) != ref:
                continue
            for u, v in rect((i, left, i + n, left + n)):
                if g[u][v] == bg:
                    out[u][v] = highlight
    complete = any(
        all(out[i][j] == highlight for j in cols) for i in range(y + 2, b - 1, n)
    ) or any(all(out[i][j] == highlight for i in range(y + 2, b - 1, n)) for j in cols)
    for i in range(len(g)):
        if i < y and complete or i > b:
            for j, c in enumerate(g[i]):
                if c == bg:
                    out[i][j] = success if complete else failure
    return lines(out)


def junction(g, bg):
    wire = Counter("".join(g)).most_common(2)[1][0]
    mask = colors(g)[wire]
    centers = [(y, x) for y, x in mask if rect((y - 1, x - 1, y + 2, x + 2)) <= mask]
    need(len(centers) == 1)
    y, x = centers[0]
    hub = rect((y - 1, x - 1, y + 2, x + 2))
    out = list(map(list, g))

    def majority(s):
        tally = Counter(g[i][j] for i, j in s - mask)
        need(tally and list(tally.values()).count(max(tally.values())) == 1)
        return tally.most_common(1)[0][0]

    cells = pts(g) - colors(g)[bg]
    votes = Counter()
    for s in components(cells - hub):
        c = majority(s)
        votes[c] += len(s & mask)
        for i, j in s & mask:
            out[i][j] = c
    need(votes and list(votes.values()).count(max(votes.values())) == 1)
    out[y][x] = votes.most_common(1)[0][0]
    return lines(out)


def insert(g, bg):
    # Choose a connected scaffold, then cover all gaps using the remaining
    # components exactly once. Translation only, no scaling or recoloring.
    parts = frame(g, bg, True)
    need(2 <= len(parts) <= 16)
    for code, s in colors(g).items():
        if code != bg and len(s) >= len(max(parts, key=len)):
            parts = [s] + [q for q in parts if not s & q]
            break
    source = max(parts, key=len)
    y, x, u, v = box(source)
    need((u - y) * (v - x) == sum(map(len, parts)))
    pieces = [s for s in parts if s != source]
    gaps = rect((y, x, u, v)) - source
    pieces.sort(key=lambda s: (-len(s), box(s)))
    steps = 0

    def cover(n, left):
        nonlocal steps
        if n == len(pieces):
            return {} if not left else None
        s = pieces[n]
        i, j = min(s)
        for a, b in sorted(left):
            steps += 1
            need(steps <= 8000)
            placed = {(a + p - i, b + q - j): g[p][q] for p, q in s}
            if placed.keys() <= left:
                rest = cover(n + 1, left - placed.keys())
                if rest is not None:
                    return placed | rest

    result = cover(0, gaps)
    need(result is not None)
    out = list(map(list, crop(g, (y, x, u, v))))
    for (a, b), c in result.items():
        out[a - y][b - x] = c
    return lines(out)


def follow(g, bg):
    h, w = dims(g)
    if len(colors(g)) > 2:
        cuts = [j for j in range(w) if g[0][j] != bg and len({row[j] for row in g}) == 1]
        need(cuts and cuts[-1] < w - 1)
        g = [row[cuts[-1] + 1 :] for row in g]
        h, w = dims(g)
    need(len(colors(g)) == 2 and bg in colors(g))
    (c,) = colors(g).keys() - {bg}
    dots = colors(g)[c]
    need(3 <= len(dots) <= 40)
    steps = 0

    def walk(p, left):
        nonlocal steps
        steps += 1
        need(steps <= 3000)
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for k in range(1, max(h, w)):
                q = p[0] + a * k, p[1] + b * k
                if q in left:
                    if len(left) == 1:
                        yield q, a, b
                    else:
                        yield from walk(q, left - {q})
                    break

    answers = []
    for i, j in sorted(dots):
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):

            def point(k, t):
                return i - k * a + t * b, j - k * b - t * a

            if any(point(0, t) in dots for t in (-1, 1)):
                continue
            body = {(0, 0)}
            for k in range(1, max(h, w)):
                row = {(k, t) for t in (-1, 0, 1) if point(k, t) in dots and point(k, -t) in dots}
                if not row:
                    break
                body.update(row)
                if (k, 1) not in row:
                    continue
                left = dots - {point(*p) for p in body}
                for (y, x), u, v in walk((i, j), left):
                    final = {(y - d * u + t * v, x - d * v - t * u) for d, t in body}
                    if final <= rect(bounds(g)):
                        answers.append(
                            (
                                len(body),
                                lines(
                                    [
                                        [c if (p, q) in final else bg for q in range(w)]
                                        for p in range(h)
                                    ]
                                ),
                            )
                        )
    need(answers)
    size, best = max(answers)
    need(all(shape == best for n, shape in answers if n == size))
    return best


def arrows(g, marker, bend):
    # Infer region replacements from directed glyphs before applying any
    # substitutions. The value in a hollow arrow is a literal payload.
    h, w = dims(g)
    original = list(map(list, g))
    changes = {}
    seen = set()
    cells = pts(g)
    for i, j in sorted(cells):
        missing = [
            (a, b)
            for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))
            if (i + a, j + b) not in cells or g[i + a][j + b] != marker
        ]
        if len(missing) != 1:
            continue
        a, b = missing[0]
        tip = {(i - a + b, j - b - a), (i - a - b, j - b + a)}
        if not tip <= cells:
            continue
        inks = {g[y][x] for y, x in tip}
        if marker in inks or len(inks) != 1:
            continue
        c = min(inks)
        ti, tj = i - 2 * a, j - 2 * b
        if (ti, tj) not in cells:
            continue
        value = g[i][j] if g[i][j] != marker else c
        changes[ti, tj] = value
        for y, x in {(i, j), (i - a, j - b), (i + b, j - a), (i - b, j + a)}:
            original[y][x] = c
            seen.add((y, x))
    need(colors(g)[marker] <= seen and changes)
    rotation = 0
    for s in components(colors(g).get(bend, set()) - seen):
        if len(s) != 5:
            continue
        for turn in (1, 3):
            y, x, u, v = box(s)
            if (
                u - y == v - x == 3
                and {(y, x), (y, x + 1), (y, x + 2), (y + 1, x + turn - 1), (y + 2, x + turn - 1)}
                == s
            ):
                rotation = turn
                surround = [g[i][j] for i, j in rect(box(s)) - s]
                fill = Counter(surround).most_common(1)[0][0]
                for i, j in s:
                    original[i][j] = fill
    out = [row[:] for row in original]
    for pixels in colors(lines(original)).values():
        for region in components(pixels):
            payload = {changes[p] for p in region & changes.keys()}
            need(len(payload) <= 1)
            if payload:
                for y, x in region:
                    out[y][x] = min(payload)
    return rotate(lines(out), rotation)


def execute(g, rule):
    op, *args = rule
    need(len(colors(g)) > 1)
    if op in ("contact", "sweep", "path"):
        need(set(args) <= colors(g).keys())
    bg = mode(g)
    if op == "follow":
        return follow(g, bg)
    if op == "inlay":
        return insert(g, bg)
    if op == "arrows":
        need(args[0] in colors(g))
        return arrows(g, *args)
    if op == "junction":
        return junction(g, bg)
    if op == "erosion":
        return depth(g, Counter("".join(g)).most_common(2)[1][0])
    if op == "subtraction":
        return subtract_masks(g, bg, *args)
    if op == "stack":
        return stacks(g, bg, *args)
    if op == "pack":
        return pack(g, bg, dict(args))
    if op == "diagonal":
        return diagonal_regions(g, bg, *args)
    if op == "palette":
        return legend(g, bg, *args)
    if op == "sweep":
        return sweep(g, bg, *args)
    if op == "contact":
        return dock(g, *args)
    if op == "cover":
        return assemble(g, bg)
    if op == "cavity":
        return holes(g, bg)
    if op == "tiles":
        n = next(
            (
                i
                for i in range(2, 6)
                if i < min(dims(g))
                and len(set(g[i])) == 2
                and g[i][0] != bg
                and all(g[j][i] in (bg, g[i][0]) for j in range(i))
                and g[i][i] == g[i][0]
            ),
            0,
        )
        need(n > 0)
        return expand(g, bg, n, args[1])
    if op == "stacks":
        return bars(g, bg, *args)
    if op == "path":
        return route(g, bg, *args)
    if op == "symbols":
        return match_symbols(g, bg, *args)
    raise Inapplicable


def propose(examples):
    """Use shape and color obligations to shortlist typed return maps."""
    g = examples[0]["x"]
    ink = colors(g)
    bg = mode(g)
    changed = {
        (c, d) for e in examples for u, v in zip(e["x"], e["y"]) for c, d in zip(u, v) if c != d
    }
    if any(dims(e["x"]) != dims(e["y"]) for e in examples):
        if all(len(e["y"]) == len(e["y"][0]) for e in examples):
            yield ("cover",)
            if all(int(len(e["y"]) ** 0.5) ** 2 == len(e["y"]) for e in examples):
                for rev in (False, True):
                    yield ("tiles", "auto", rev)
        yield ("cavity",)
        yield ("inlay",)
        if len(ink) == 3 and all(len(e["x"]) == len(e["y"]) for e in examples):
            yield ("follow",)
        if all(dims(e["x"]) in (dims(e["y"]), dims(e["y"])[::-1]) for e in examples):
            for c in sorted(ink.keys() - colors(examples[0]["y"]).keys()):
                if len(ink[c]) >= 3:
                    for bend in sorted(ink.keys() - {c}):
                        if any(len(s) == 5 for s in components(ink[bend])):
                            yield ("arrows", c, bend)
        if all(set("".join(e["y"])) <= set("".join(e["x"])) for e in examples):
            for flip, rev in product((True, False), repeat=2):
                yield ("stack", flip, rev)
            for diagonal in (False, True):
                yield ("subtraction", diagonal)
            if len(ink) == 3:
                for c, b in product(sorted(ink), repeat=2):
                    if c != b:
                        yield ("contact", b, c)
        return
    targets = {d for c, d in changed}
    if len(ink) == 2 and len(targets) == 1 and all(c == bg for c, d in changed):
        for flip in (False, True):
            yield ("diagonal", min(targets), flip)
    if len(ink) > 3:
        yield ("erosion",)
        yield ("junction",)
        for rev in (False, True):
            yield ("palette", rev)
    if len(ink) == 3:
        for c in sorted(ink.keys() - {bg}):
            if all(i in (0, len(g) - 1) or j in (0, len(g[0]) - 1) for i, j in ink[c]):
                yield ("sweep", c)
    if len(ink) == 4:
        for c in sorted(ink.keys() - {bg}):
            if len(ink[c]) == 1:
                for t, b in product(sorted(ink.keys() - {bg, c}), repeat=2):
                    if t != b:
                        yield ("path", c, t, b)
    if len(ink) > 3:
        edge = set(g[-1]) - {bg}
        if len(edge) == 2:
            for c in sorted(targets):
                for add in sorted(edge):
                    yield ("stacks", add, min(edge - {add}), c)
        parts = frame(g, bg)
        borders = sorted({g[min(s)[0]][min(s)[1]] for s in parts})
        if len(borders) == 2:
            for side in (-1, 1):
                yield ("pack", (borders[0], side), (borders[1], -side))
        if len(targets) == 2 and all(mode(e["x"]) == bg for e in examples):
            for c in sorted(targets):
                yield ("symbols", c, c, min(targets - {c}))


def replay(examples, query, rule):
    result = dict(
        state="OBSERVED",
        errors=[],
        conflicts=[],
        prediction=None,
        proposal=dict(kind="representation", program=rule),
    )
    for e in examples:
        try:
            guess = execute(e["x"], rule)
            result["errors"].append(residual(guess, e["y"]))
        except Inapplicable:
            result["errors"].append(sum(map(len, e["y"])))
    if not any(result["errors"]):
        try:
            result["prediction"] = execute(query, rule)
        except Inapplicable:
            result["unresolved"] = "UNBOUND_QUERY"
    return result
