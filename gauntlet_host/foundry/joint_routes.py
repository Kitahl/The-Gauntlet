"""Exact antichains for positive ground Horn premises, resource bounded.

Every label is a set of enabled declaration IDs, not an ordered proof. With
positive rules, a strict superset label cannot improve a later union. Once a
minimal goal label is picked, the existing checker reconstructs an actual route.
"""

from collections import defaultdict
from itertools import product


class SearchBound(Exception):
    pass


def joint_acquire(goal, rows, k, max_steps=150_000, max_labels=20_000):
    by_head = defaultdict(list)
    for key, (head, body) in sorted(rows.items()):
        by_head[head].append((key, body))
    frontier, relevant = [goal], set()
    while frontier:
        head = frontier.pop()
        if head in relevant:
            continue
        relevant.add(head)
        frontier.extend(a for _, body in by_head.get(head, ()) for a in body)
    rules = [(head, key, body) for head in sorted(relevant) for key, body in by_head.get(head, ())]
    labels = {head: set() for head in relevant}
    steps, active, complete = 0, 0, True
    try:
        changed = True
        while changed:
            changed = False
            for head, key, body in rules:
                alts = [sorted(labels[a], key=_sort_key) for a in body]
                for operands in product(*alts):
                    steps += 1
                    if steps > max_steps:
                        raise SearchBound
                    new = frozenset([key]).union(*operands)
                    if len(new) > k:
                        continue
                    current = labels[head]
                    if any(old <= new for old in current):
                        continue
                    redundant = {old for old in current if new < old}
                    active += 1 - len(redundant)
                    if active > max_labels:
                        raise SearchBound
                    current.difference_update(redundant)
                    current.add(new)
                    changed = True
    except SearchBound:
        complete = False
    routes = [sorted(label) for label in sorted(labels[goal], key=_sort_key)]
    return (routes[0] if routes else []), {
        "frontier_complete": complete,
        "rule_applications_attempted": steps,
        "relevant_rules": len(rules),
        "minimal_supports_within_cap": routes if complete else None,
        "goal_supports_found": routes if not complete else None,
    }


def _sort_key(route):
    return len(route), tuple(sorted(route))
