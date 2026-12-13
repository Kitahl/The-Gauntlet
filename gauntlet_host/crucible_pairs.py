"""Exact feasibility for nonempty multisets admitting all requested translated splits.

F = (1+x**i) B_i for every offset i. The common LCM only ensures division.
Impose positivity on each B_i, then reconstruct and recount in the original domain.
"""

from collections import Counter
from fractions import Fraction
from math import gcd, lcm
from time import monotonic

from .diagnose.contrast_plan import plan


def probe(counts, offsets):
    """Ask which offset is blocked at the least member before reconstructing all splits."""
    start = min(counts)
    ids = ["minimum_clear"] + [f"first_gap{i}" for i in offsets]

    def expected(h, i):
        if h == "minimum_clear":
            return "MET"
        first = int(h.removeprefix("first_gap"))
        return "NOT_MET" if first == i else "UNKNOWN" if first < i else "MET"

    probes = [
        dict(id=f"first{i}", cost=1, applicable=True, predictions={h: expected(h, i) for h in ids})
        for i in offsets
    ]
    packet = dict(hypotheses=ids, probes=probes, observations=[], remaining_budget=len(offsets))
    while True:
        next_test = plan(packet)["next_probe"]
        if not next_test:
            break
        test = next_test["id"]
        step = int(test[5:])
        outcome = "MET" if counts.get(start + step, 0) >= counts[start] else "NOT_MET"
        packet["observations"].append(dict(id=test, outcome=outcome))
        packet["remaining_budget"] -= 1
        if outcome == "NOT_MET":
            return packet, dict(
                offset=step, lower=start, need=counts[start], available=counts.get(start + step, 0)
            )
    return packet, None


def product(a, b):
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def divide(a, b):
    # All factors here are monic.
    work = a[:]
    q = [0] * (len(a) - len(b) + 1)
    for i in reversed(range(len(q))):
        q[i] = work[i + len(b) - 1]
        for j, v in enumerate(b):
            work[i + j] -= q[i] * v
    if any(work):
        raise ArithmeticError("non-exact factor")
    return q


def factors(offsets):
    # x^i + 1 contains precisely Phi_d with d | 2i and d not dividing i.
    phi = {}
    for d in range(1, 2 * max(offsets) + 1):
        f = [-1] + [0] * (d - 1) + [1]
        for k, v in phi.items():
            if d % k == 0:
                f = divide(f, v)
        phi[d] = f
    common = [1]
    for d, v in phi.items():
        if any((2 * i) % d == 0 and i % d for i in offsets):
            common = product(common, v)
    return common


def check(counts, offsets):
    """Independent original-domain check. The smallest unmatched value must be a lower endpoint."""
    pairs = {}
    for step in offsets:
        rest = Counter(counts)
        lower = {}
        for key in sorted(counts):
            n = rest[key]
            if not n:
                continue
            if rest[key + step] < n:
                return None, dict(offset=step, lower=key, need=n, available=rest[key + step])
            lower[key] = n
            rest[key + step] -= n
        reconstructed = Counter(lower)
        reconstructed.update({k + step: n for k, n in lower.items()})
        if reconstructed != Counter(counts):
            raise ArithmeticError("pair replay")
        pairs[str(step)] = {str(k): n for k, n in lower.items()}
    return pairs, None


class Bound(Exception):
    pass


def eliminate(rows, dimension, deadline):
    """Fourier-Motzkin with exact back substitution. Rows encode c + a.x >= 0."""
    levels = []
    sizes = []
    # Carry a nonnegative combination of input inequalities through each projection.
    evidence = {r: {i: Fraction(1)} for i, r in enumerate(sorted(rows))}

    def conflict(r):
        return (
            None,
            sizes,
            [[i, v.numerator, v.denominator] for i, v in sorted(evidence[r].items())],
        )

    for _ in range(dimension):
        if monotonic() > deadline:
            raise TimeoutError
        for r in sorted(rows):
            if r[0] < 0 and not any(r[1:]):
                return conflict(r)
        levels.append(rows)
        pos = [r for r in rows if r[-1] > 0]
        neg = [r for r in rows if r[-1] < 0]
        sizes.append([len(pos), len(neg)])
        if len(pos) * len(neg) > 12000:
            raise Bound
        derived = {r[:-1]: evidence[r] for r in rows if not r[-1]}
        for a in pos:
            for b in neg:
                row = tuple(a[-1] * y - b[-1] * x for x, y in zip(a[:-1], b[:-1], strict=True))
                div = gcd(*row) or 1
                if div.bit_length() > 256 or any(v.bit_length() > 256 for v in row):
                    raise Bound
                key = tuple(v // div for v in row)
                if key not in derived:
                    left, right = evidence[a], evidence[b]
                    derived[key] = {
                        i: (a[-1] * right.get(i, Fraction()) - b[-1] * left.get(i, Fraction()))
                        / div
                        for i in left.keys() | right.keys()
                    }
            if monotonic() > deadline:
                raise TimeoutError
        evidence = derived
        rows = set(derived)
    for r in sorted(rows):
        if r[0] < 0:
            return conflict(r)
    sol = [Fraction(1)]
    for layer in reversed(levels):
        lo, hi = [], []
        for r in layer:
            if r[-1]:
                (lo if r[-1] > 0 else hi).append(
                    -sum(x * y for x, y in zip(sol, r[:-1], strict=True)) / r[-1]
                )
        sol.append(max(lo) if lo else min(hi) if hi else Fraction(0))
    scale = lcm(*(v.denominator for v in sol))
    return [int(v * scale) for v in sol], sizes, None


def check_conflict(rows, proof):
    """Verify that a positive weighted sum of original constraints yields a negative constant."""
    if not proof or not rows:
        return False
    total = [Fraction(0)] * len(rows[0])
    for i, n, d in proof:
        if not (0 <= i < len(rows) and n > 0 and d > 0):
            return False
        total = [x + Fraction(n, d) * y for x, y in zip(total, rows[i], strict=True)]
    return total[0] < 0 and not any(total[1:])


class Pairs:
    def __init__(self, p):
        self.top = p["max_value"]
        self.steps = p["offsets"]
        if (
            type(self.top) is not int
            or not 1 <= self.top <= 48
            or not isinstance(self.steps, list)
            or not 1 <= len(self.steps) <= 12
            or any(type(i) is not int or not 1 <= i <= 48 for i in self.steps)
            or len(set(self.steps)) != len(self.steps)
        ):
            raise ValueError("invalid bound or offsets")
        self.candidate = p.get("candidate", [])
        if "candidate" in p and (
            not isinstance(self.candidate, list)
            or not 1 <= len(self.candidate) <= 4096
            or any(type(x) is not int or not 1 <= x <= self.top for x in self.candidate)
        ):
            raise ValueError("invalid candidate")

    def generate(self, history, adaptive):
        routes = (["given"] if self.candidate else []) + ["product", "quotient_cone"]
        return [r for r in routes if r not in {h["selected"] for h in history}]

    def select(self, candidates, history):
        if candidates[0] == "product" and 1 + sum(self.steps) > self.top:
            return "quotient_cone"
        return candidates[0]

    def check(self, choice, remaining):
        deadline = monotonic() + remaining
        trace = dict(
            required_offsets=self.steps, bound=self.top, product_degree=1 + sum(self.steps)
        )

        def impossible(reason):
            return dict(
                state="VERIFIED",
                terminal=True,
                result="INFEASIBLE",
                certificate=reason,
                trace=trace,
            )

        if choice == "given":
            counts = Counter(self.candidate)
            trace["minimum_probes"], gap = probe(counts, self.steps)
            if gap:
                return dict(state="OBSERVED", reason="COUNTEREXAMPLE", gap=gap, trace=trace)
        elif choice == "product":
            degree = 1 + sum(self.steps)
            trace["product_degree"] = degree
            if degree > self.top:
                return dict(state="OBSERVED", reason="PRODUCT_TOO_LARGE", trace=trace)
            f = [0, 1]
            for i in self.steps:
                f = product(f, [1] + [0] * (i - 1) + [1])
            counts = {i: v for i, v in enumerate(f) if v}
        else:
            common = factors(self.steps)
            # Translate the minimum element to 1 and normalize its count to 1.
            # Feasibility over the rationals suffices since we can clear denominators.
            dim = self.top - len(common)
            trace.update(
                lcm=common,
                free_coefficients=dim,
                normalization="min=1, minimum multiplicity scaled to 1",
            )
            if dim < 0:
                return impossible("DEGREE")
            if dim > 10:
                return dict(state="UNKNOWN", reason="DIMENSION_CAP", trace=trace)
            rows = set()
            trace["quotient_bases"] = {}
            for step in self.steps:
                q = divide(common, [1] + [0] * (step - 1) + [1])
                trace["quotient_bases"][str(step)] = q
                for k in range(len(q) + dim):
                    rows.add(tuple(q[k - j] if 0 <= k - j < len(q) else 0 for j in range(dim + 1)))
            trace["inequalities"] = sorted(map(list, rows))
            try:
                h, sizes, certificate = eliminate(rows, dim, deadline)
            except Bound:
                return dict(state="UNKNOWN", reason="ELIMINATION_CAP", trace=trace)
            trace["elimination"] = sizes
            if h is None:
                if not check_conflict(trace["inequalities"], certificate):
                    raise ArithmeticError("invalid nonexistence certificate")
                trace["contradiction"] = certificate
                return impossible("INCONSISTENT_QUOTIENTS")
            trace["multiplier"] = h
            counts = {i: v for i, v in enumerate(product(common, h), 1) if v}
        if not counts or any(x < 1 or x > self.top or n <= 0 for x, n in counts.items()):
            raise ArithmeticError("invalid reconstruction")
        pairs, gap = check(counts, self.steps)
        if gap:
            if choice != "given":
                raise ArithmeticError("failed reconstruction")
            return dict(state="OBSERVED", reason="COUNTEREXAMPLE", gap=gap, trace=trace)
        return dict(
            state="VERIFIED",
            terminal=True,
            result="EXISTS",
            trace=trace,
            witness={str(x): v for x, v in counts.items()},
            lower_endpoints=pairs,
        )

    def finish(self, history, status):
        if status != "VERIFIED":
            return dict(result="UNKNOWN", reason=status)
        return {
            **history[-1]["observation"],
            "scope": "unbounded multiplicities, positive values up to max_value",
            "candidate_gap": history[0]["observation"].get("gap"),
        }
