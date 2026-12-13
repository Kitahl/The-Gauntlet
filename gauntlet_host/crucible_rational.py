"""Dot transformation port: exact rational equations of degree at most two."""

import re
from fractions import Fraction as Q
from math import isqrt

from .crucible_pairs import product
from .specialist import digest


def trim(p):
    p = tuple(p)
    return p[: next((i for i in range(len(p), 0, -1) if p[i - 1]), 0)]


def coordinate(p, i):
    return p[i] if i < len(p) else 0


def parse(packet):
    if (
        not isinstance(packet, dict)
        or packet.get("domain") != "rational_equation"
        or set(packet) != {"domain", "numerator", "denominator", "rhs"}
    ):
        raise ValueError("unsupported rational-equation clause")

    def coefficients(field):
        raw = packet[field]
        if (
            not isinstance(raw, list)
            or not 1 <= len(raw) <= 3
            or any(type(x) is not int or abs(x) > 10**9 for x in raw)
        ):
            raise ValueError("expected ascending integer coefficients, degree at most two")
        return trim(raw)

    rhs = packet["rhs"]
    if type(rhs) is not int or abs(rhs) > 10**9:
        raise ValueError("expected bounded integer right side")
    n, d = coefficients("numerator"), coefficients("denominator")
    return n, d, rhs


def evaluate(p, x):
    y = 0
    for c in reversed(p):
        y = y * x + c
    return y


def square(n):
    r = isqrt(n)
    return r if r * r == n else None


def verify(packet, certificate):
    """Check a factorization or no-rational-root witness, then exact original equation."""
    try:
        if certificate["input_digest"] != digest(packet):
            return False
        n, d, rhs = parse(packet)
        if not d:
            return certificate == dict(
                input_digest=digest(packet), kind="empty-denominator", solutions=[]
            )
        if set(certificate) != {
            "kind",
            "input_digest",
            "candidates",
            "solutions",
            "excluded_by_guard",
        }:
            return False
        p = trim(coordinate(n, i) - rhs * coordinate(d, i) for i in range(max(len(n), len(d))))
        raws = certificate["candidates"]
        if (
            not isinstance(raws, list)
            or len(raws) > 2
            or any(type(s) is not str or len(s) > 80 for s in raws)
        ):
            return False
        if any(not re.fullmatch(r"-?[0-9]+(?:/[1-9][0-9]*)?", x) for x in raws):
            return False
        roots = [Q(x) for x in raws]
        if list(map(str, roots)) != raws:
            return False
        kind = certificate["kind"]
        if kind == "factorization":
            if not p or len(roots) != len(p) - 1:
                return False
            test = (p[-1],)
            for r in roots:
                test = tuple(product(test, (-r, 1)))
            if test != p:
                return False
        elif kind == "irrational-or-nonreal":
            if len(p) != 3 or roots:
                return False
            discriminant = p[1] ** 2 - 4 * p[2] * p[0]
            if discriminant >= 0 and square(discriminant) is not None:
                return False
        else:
            return False
        good, excluded = set(), set()
        for r in roots:
            value = evaluate(d, r)
            if not value:
                excluded.add(r)
            elif evaluate(n, r) / value == rhs:
                good.add(r)
            else:
                return False
        return certificate["solutions"] == [str(x) for x in sorted(good)] and certificate[
            "excluded_by_guard"
        ] == [str(x) for x in sorted(excluded)]
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        return False


class RationalEquation:
    def __init__(self, packet):
        self.n, self.d, self.rhs = parse(packet)
        self.packet = packet

    def generate(self, history, adaptive):
        return [] if history else ["clear-denominator"]

    def select(self, candidates, history):
        return candidates[0]

    def check(self, choice, remaining):
        n, d, rhs = self.n, self.d, self.rhs
        p = trim(coordinate(n, i) - rhs * coordinate(d, i) for i in range(max(len(n), len(d))))
        chart = dict(
            representation="POLYNOMIAL_OVER_Q",
            direction="EXACT_UNDER_GUARD",
            obligations=[
                dict(kind="NONZERO_DENOMINATOR", expression=list(d)),
                dict(kind="REPLAY_ORIGINAL_EQUATION"),
            ],
            polynomial=list(p),
        )
        chart["source_node"] = digest(self.packet)
        chart["destination_node"] = digest(chart)
        if not d:
            cert = dict(kind="empty-denominator", solutions=[])
        elif not p:
            return dict(
                state="UNKNOWN", reason="INFINITE_GUARDED_FAMILY_UNREPRESENTED", chart=chart
            )
        else:
            kind, roots = "factorization", []
            if len(p) == 2:
                roots = [Q(-p[0], p[1])]
            if len(p) == 3:
                c, b, a = p
                delta = b * b - 4 * a * c
                s = square(delta) if delta >= 0 else None
                if s is None:
                    kind = "irrational-or-nonreal"
                else:
                    roots = [Q(-b - s, 2 * a), Q(-b + s, 2 * a)]
            good = sorted({r for r in roots if evaluate(d, r)})
            excluded = sorted(set(roots) - set(good))
            cert = dict(
                kind=kind,
                candidates=list(map(str, roots)),
                solutions=list(map(str, good)),
                excluded_by_guard=list(map(str, excluded)),
            )
        cert["input_digest"] = digest(self.packet)
        if not verify(self.packet, cert):
            raise ValueError("rational certificate did not replay")
        return dict(
            state="VERIFIED_RATIONAL_SOLUTION_SET", certificate=cert, chart=chart, terminal=True
        )

    def finish(self, history, status):
        if status == "VERIFIED_RATIONAL_SOLUTION_SET":
            return dict(outcome=status, certificate=history[-1]["observation"]["certificate"])
        return dict(outcome="UNKNOWN", certificate=None, reason=status)
