"""Bound roles on the input, then plan all contacts before mutating a copy."""

from .arc_dev import Inapplicable, colors, components, lines, mode, need


def bind(g, role):
    ink = colors(g)
    del ink[mode(g)]
    groups = [s for cells in ink.values() for s in components(cells, False)]
    need(2 <= len(groups) <= 48)
    sizes = [len(s) for s in groups]
    key = {"largest": max, "smallest": min}[role](sizes)
    need(sizes.count(key) == 1)
    target = groups[sizes.index(key)]
    return target, [s for s in groups if s is not target]


def contact(source, target):
    # A unique axis and direction must witness the first contact.
    hits = {}
    for i, j in source:
        for y, x in target:
            if i != y and j != x:
                continue
            distance = abs(i - y) + abs(j - x)
            direction = ((y - i) // distance, (x - j) // distance)
            hits.setdefault(direction, []).append((distance, (y, x)))
    need(len(hits) == 1)
    (dy, dx), rays = next(iter(hits.items()))
    gap = min(d for d, _ in rays) - 1
    return (gap * dy, gap * dx), {p for d, p in rays if d == gap + 1}


def render_join(g, role, action, paint):
    need(role in ("largest", "smallest") and paint in ("source", "background"))
    need(action == "stamp" or (action == "move" and paint == "source"))
    target, sources = bind(g, role)
    bg = mode(g)
    writes = {}
    clear = set()
    for source in sources:
        (dy, dx), hits = contact(source, target)
        a, b = min(source)
        if action == "stamp":
            destinations = hits
        else:
            clear.update(source)
            destinations = {(i + dy, j + dx) for i, j in source}
            for i, j in source:
                for k in range(1, abs(dy) + abs(dx) + 1):
                    p = i + k * ((dy > 0) - (dy < 0)), j + k * ((dx > 0) - (dx < 0))
                    y, x = p
                    need(0 <= y < len(g) and 0 <= x < len(g[0]))
                    need(p in source or g[y][x] == bg)
        for p in destinations:
            need(p not in writes)
            writes[p] = g[a][b] if paint == "source" else bg
    out = list(map(list, g))
    for i, j in clear:
        out[i][j] = bg
    for (i, j), value in writes.items():
        out[i][j] = value
    return lines(out)


def joins(examples):
    if not examples or any(len(e["x"]) != len(e["y"]) or len(e["x"][0]) != len(e["y"][0])
                           for e in examples):
        return []
    terms = []
    for role in ("largest", "smallest"):
        try:
            for e in examples:
                target, sources = bind(e["x"], role)
                for source in sources:
                    contact(source, target)
        except Inapplicable:
            continue
        for action, paint in (("stamp", "source"), ("move", "source"), ("stamp", "background")):
            terms.append(f"evo:relation:{role}:{action}:{paint}")
    return terms
