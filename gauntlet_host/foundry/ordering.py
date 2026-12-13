"""Finite all-different orders. One-based positions. No partial prose extraction."""

import re
from pathlib import Path

from gauntlet_host.specialist import digest

ORDINAL = "first second third fourth fifth sixth seventh eighth".split()
NAME = re.compile("[a-zA-Z0-9_-]+(?: [a-zA-Z0-9_-]+){0,4}")
LIMIT = 120000


def parse(fact, items):
    """Controlled clauses only. Reject ambiguous parses and unconsumed suffixes."""
    matches = []
    for a in items:
        prefix = f"The {a} is "
        if not fact.startswith(prefix):
            continue
        desc = fact[len(prefix) :]
        for b in items:
            for direction in ("left", "right"):
                if desc == f"to the {direction} of the {b}":
                    matches.append(["before", a, b] if direction == "left" else ["before", b, a])
            if desc == f"next to the {b}":
                matches.append(["distance", a, b, 1])
        for i, word in enumerate(ORDINAL[: len(items)], 1):
            for direction, pos in (("left", i), ("right", len(items) + 1 - i)):
                if desc == f"the {word} from the {direction}" or (
                    i == 1 and desc == f"the {direction}most"
                ):
                    matches.append(["at", a, pos])
    if len(matches) != 1:
        raise ValueError("unsupported order clause")
    return matches[0]


def solve(packet, *, limit=LIMIT):
    if set(packet) != {"ordering"} or not isinstance(packet["ordering"], dict):
        raise ValueError
    spec = packet["ordering"]
    if set(spec) != {"items", "constraints", "query"}:
        raise ValueError
    items, clauses, query = spec["items"], spec["constraints"], spec["query"]
    if (
        not isinstance(items, list)
        or not 2 <= len(items) <= 8
        or any(not isinstance(i, str) or len(i) > 48 or not NAME.fullmatch(i) for i in items)
        or len(set(items)) != len(items)
        or not isinstance(clauses, list)
        or len(clauses) > 64
        or not isinstance(query, dict)
    ):
        raise ValueError
    n = len(items)

    def index(i):
        return type(i) is int and 1 <= i <= n

    if not (
        set(query) == {"at"}
        and index(query["at"])
        or set(query) == {"position"}
        and query["position"] in items
    ):
        raise ValueError
    constraints = []
    for row in clauses:
        if isinstance(row, str):
            row = parse(row, items)
        match row:
            case ["at", a, i] if a in items and index(i):
                pass
            case ["before", a, b] if a in items and b in items:
                pass
            case ["distance", a, b, d] if a in items and b in items and index(d):
                pass
            case ["offset", a, b, d] if a in items and b in items and type(d) is int and -n < d < n:
                pass
            case _:
                raise ValueError("invalid relation")
        constraints.append(row)

    def holds(row):
        match row:
            case ["at", a, i]:
                return a not in pos or pos[a] == i
            case [_, a, b, *_] if a not in pos or b not in pos:
                return True
            case ["before", a, b]:
                return pos[a] < pos[b]
            case ["distance", a, b, d]:
                return abs(pos[a] - pos[b]) == d
            case ["offset", a, b, d]:
                return pos[b] - pos[a] == d

    pos = {}
    support = {}
    count = nodes = 0

    def visit():
        nonlocal nodes, count
        if nodes >= limit:
            return False
        nodes += 1
        if len(pos) == n:
            order = list(pos)
            choice = order[query["at"] - 1] if "at" in query else pos[query["position"]]
            support.setdefault(choice, order)
            count += 1
            return True
        for a in items:
            if a in pos:
                continue
            pos[a] = len(pos) + 1
            if all(map(holds, constraints)) and not visit():
                return False
            del pos[a]
        return True

    complete = visit()
    status = (
        "SEARCH_BOUND"
        if not complete
        else "UNSAT"
        if not count
        else "UNIQUE_ANSWER"
        if len(support) == 1
        else "AMBIGUOUS"
    )
    return dict(
        status=status,
        answer=next(iter(support)) if status == "UNIQUE_ANSWER" else None,
        orders=count if complete else None,
        nodes=nodes,
        complete=complete,
        witnesses=[dict(value=k, order=v) for k, v in support.items()],
        constraints=constraints,
        source_revision=digest(Path(__file__).read_text(encoding="utf8")),
    )
