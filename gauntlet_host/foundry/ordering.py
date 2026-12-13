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


COUNTS = "zero one two three four five six seven eight".split()


# Each axis is oriented from its low end to its high end.
SCALES = {
    "price": (
        ("cheaper", "less expensive"),
        ("pricier", "more expensive"),
        ("cheapest", "least expensive"),
        ("priciest", "most expensive"),
    ),
    "height": (("shorter",), ("taller",), ("shortest",), ("tallest",)),
    "weight": (("lighter",), ("heavier",), ("lightest",), ("heaviest",)),
    "age": (("older",), ("newer",), ("oldest",), ("newest",)),
}


def _clause(fact, items):
    """Keep different order conventions separate throughout one problem."""
    for a in items:
        if fact.startswith(f"{a} finished "):
            tail = fact[len(a) + 10 :]
            for b in items:
                if tail == f"above {b}":
                    return "rank", ["before", a, b]
                if tail == f"below {b}":
                    return "rank", ["before", b, a]
            for i, word in enumerate(ORDINAL[: len(items)], 1):
                if tail == word:
                    return "rank", ["at", a, i]
                if tail == f"{word}-to-last" or (i == 1 and tail == "last"):
                    return "rank", ["at", a, len(items) + 1 - i]
        for verb in ("is", "are"):
            prefix = f"The {a} {verb} "
            if not fact.startswith(prefix):
                continue
            tail = fact[len(prefix) :]
            for axis, (low, high, first, last) in SCALES.items():
                for b in items:
                    if any(tail == f"{cmp} than the {b}" for cmp in low):
                        return axis, ["before", a, b]
                    if any(tail == f"{cmp} than the {b}" for cmp in high):
                        return axis, ["before", b, a]
                for i, word in enumerate(ORDINAL[: len(items)], 1):
                    for edges, k in [(first, i), (last, len(items) + 1 - i)]:
                        for edge in edges:
                            if tail in (f"the {word}-{edge}", f"the {word} {edge}") or (
                                i == 1 and tail == f"the {edge}"
                            ):
                                return axis, ["at", a, k]
    return "space", parse(fact, items)


def read_question(text):
    if not isinstance(text, str) or len(text) > 8192:
        raise ValueError
    body, delimiter, choices = text.strip().replace("\r\n", "\n").partition("\nOptions:\n")
    if not delimiter or not body.endswith("."):
        raise ValueError
    heading, *facts = body[:-1].split(". ")
    expected = None
    if heading.startswith("The following paragraphs"):
        expected = re.fullmatch(
            r"The following paragraphs each describe a set of (\w+) objects arranged in a fixed order",
            heading,
        )
        if (
            not expected
            or len(facts) < 2
            or facts[0] != "The statements are logically consistent within each paragraph"
        ):
            raise ValueError
        heading, *facts = facts[1:]
    inventory = re.fullmatch(
        r"(?:(?:(?:On|In|At) (?:a|an|the) [a-z]+(?: [a-z]+){0,3}, there|There) (?:are|were)"
        r"|(?:A|An|The) [a-z]+(?: [a-z]+){0,3} (?:sells|offers|lists|has|contains)) (\w+) [a-z]+: (.+)",
        heading,
    )
    if not inventory or (expected and expected[1] != inventory[1]) or not 1 <= len(facts) <= 64:
        raise ValueError
    raw = inventory[2].replace(", and ", ", ").split(", ")
    items = [re.sub(r"^an? ", "", v) for v in raw]
    if (
        not 2 <= len(items) <= 8
        or inventory[1] != COUNTS[len(items)]
        or len(set(items)) != len(items)
        or any(
            not NAME.fullmatch(x)
            or len(x) > 48
            or set(x.split()) & {"and", "is", "are", "finished"}
            for x in items
        )
    ):
        raise ValueError
    lines = choices.splitlines()
    if len(lines) != len(items):
        raise ValueError
    parsed = [_clause(x, items) for x in facts]
    labels = {}
    slots = set()
    axes = {axis for axis, _ in parsed}
    for i, line in enumerate(lines):
        label = chr(65 + i)
        if not line.startswith(f"({label}) "):
            raise ValueError
        axis, row = _clause(line[4:].removesuffix("."), items)
        axes.add(axis)
        if row[0] != "at":
            raise ValueError
        labels[row[1]] = label
        slots.add(row[2])
    if len(axes) != 1 or len(slots) != 1 or set(labels) != set(items):
        raise ValueError
    return dict(items=items, constraints=[r for _, r in parsed], query={"at": slots.pop()}), labels


def solve(packet, *, limit=LIMIT):
    if set(packet) != {"ordering"} or not isinstance(packet["ordering"], dict):
        raise ValueError
    spec = packet["ordering"]
    labels = {}
    if set(spec) == {"question"}:
        spec, labels = read_question(spec["question"])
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
        option=labels.get(next(iter(support))) if status == "UNIQUE_ANSWER" else None,
        query=query,
        orders=count if complete else None,
        nodes=nodes,
        complete=complete,
        witnesses=[dict(value=k, order=v) for k, v in support.items()],
        constraints=constraints,
        source_revision=digest(Path(__file__).read_text(encoding="utf8")),
    )
