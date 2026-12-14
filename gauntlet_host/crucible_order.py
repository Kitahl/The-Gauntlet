"""Closed, bounded Nat-order transport. No supplied tactics or Lean source.

The caller names variables by telescope position. The compiler's independently
elaborated operand vector must match before any bridge is proposed.
"""

from .crucible_vm import require
from .specialist import digest

SCHEMA = "crucible.order.v1"
CAST = "Int.ofNat"


def render(t):
    if type(t) is not list:
        return str(t)
    if t[0] == CAST:
        return f"({CAST} {render(t[1])})"
    return f"({render(t[1])} {t[0]} {render(t[2])})"


def unpack(s):
    require(type(s) is dict and set(s) == {"schema", "variables", "assumptions", "goal"})
    require(s["schema"] == SCHEMA and type(s["variables"]) is int and 1 <= s["variables"] <= 12)
    names = [f"v{i}" for i in range(s["variables"])]
    facts = s["assumptions"]
    require(type(facts) is list and len(facts) <= 32)

    def operand(x):
        if type(x) is int:
            return 0 <= x <= 4096
        if type(x) is str:
            return x in names
        return (
            type(x) is list
            and len(x) == 3
            and x[0] in ("%", "+")
            and x[1] in names
            and type(x[2]) is int
            and 1 <= x[2] <= 4096
        )

    for t in [*facts, s["goal"]]:
        require(type(t) is list and len(t) == 3 and t[0] in ("<", "≤"))
        if casted(t):
            require(
                all(
                    type(x) is list and len(x) == 2 and x[0] == CAST and operand(x[1])
                    for x in t[1:]
                )
            )
        else:
            require(all(operand(x) for x in t[1:]))
    labels = [render(t) for t in [*facts, s["goal"]]]
    target = f"∀ ({' '.join(names)} : Nat), " + " → ".join(labels)
    return names, target


def casted(t):
    return type(t[1]) is list and t[1][:1] == [CAST]


def native(t):
    return [t[0], t[1][1], t[2][1]] if casted(t) else t


def rem(x):
    return type(x) is list and x[0] == "%"


def bridge(op):
    return "strict" if op == "<" else "order"


def shift(op):
    return "shiftLt" if op == "<" else "shift"


def interval_lemma(modulus, offset):
    # A finite, checked identity on [offset, offset + modulus). Splitting
    # on the upper bound avoids relying on propext in the library mod lemmas.
    name = f"window{modulus}at{offset}"
    last = offset + modulus - 1
    body = [
        f"have {name} (z : Nat) (lo : {offset} ≤ z) (hi : z < {last + 1}) : z % {modulus} + {offset} = z := by",
        f"  have u{last} : z ≤ {last} := Nat.le_of_lt_succ hi",
    ]

    def split(i, indent):
        if i == offset:
            return [
                f"exact (Nat.le_antisymm u{offset} lo) ▸ (by rfl : {offset} % {modulus} + {offset} = {offset})"
            ]
        sub = split(i - 1, indent + 2)
        return [
            f"rcases Nat.le_or_eq_of_le_succ u{i} with u{i - 1} | e",
            " " * indent + "· " + sub[0],
            *sub[1:],
            " " * indent + "· subst z; rfl",
        ]

    cases = split(last, 2)
    return name, body + ["  " + cases[0], *cases[1:]]


class Graph:
    """Edges are proofs. A strict path needs at least one strict edge."""

    def __init__(self):
        self.edges = {}
        self.lines = []

    def add(self, x, y, op, term):
        key = render(x), render(y)
        if key in self.edges and (op == "≤" or self.edges[key][0] == "<"):
            return
        label = f"edge{len(self.lines)}"
        self.lines.append(f"have {label} : {key[0]} {op} {key[1]} := {term}")
        self.edges[key] = op, label

    def get(self, x, y, op):
        if x == y and op == "≤":
            return f"(Nat.le_refl {render(x)})"
        edge = self.edges.get((render(x), render(y)))
        if edge:
            if op == edge[0]:
                return edge[1]
            if op == "≤":
                return f"(Nat.le_of_lt {edge[1]})"

    def close(self, names):
        for via in names:
            before = [(x, e) for (x, y), e in self.edges.items() if y == via]
            after = [(y, e) for (x, y), e in self.edges.items() if x == via]
            for x, (p, h) in before:
                for y, (q, k) in after:
                    if x == y and p == q == "≤":
                        continue
                    lemma = {
                        ("≤", "≤"): "le_trans",
                        ("≤", "<"): "lt_of_le_of_lt",
                        ("<", "≤"): "lt_of_lt_of_le",
                        ("<", "<"): "lt_trans",
                    }[p, q]
                    self.add(x, y, "<" if "<" in (p, q) else "≤", f"Nat.{lemma} {h} {k}")
        for (x, y), (op, _) in self.edges.items():
            if (x == y and op == "<") or (
                x.isdigit() and y.isdigit() and int(x) + (op == "<") > int(y)
            ):
                return False
        return len(self.lines) <= 180

    def window(self, x, m):
        if m > 32:
            return None
        for (a, b), (op, lo) in self.edges.items():
            if b != x or not a.isdigit():
                continue
            start = int(a) + (op == "<")
            offset = start // m * m
            for (v, end), (cmp, hi) in self.edges.items():
                if v != x or not end.isdigit():
                    continue
                stop = int(end) + (cmp == "≤")
                if start >= stop or stop > offset + m:
                    continue
                if start > offset:
                    lo = f"(Nat.le_trans (by decide : {offset} ≤ {start}) {lo})"
                if cmp == "≤":
                    hi = f"(Nat.lt_succ_of_le {hi})"
                if stop < offset + m:
                    hi = f"(Nat.lt_of_lt_of_le {hi} (by decide : {stop} ≤ {offset + m}))"
                return offset, lo, hi


def propose(statement):
    """Generate advisory proof text from a structural packet, never from raw source."""
    names, target = unpack(statement)
    facts = statement["assumptions"]
    goal = statement["goal"]
    graph = Graph()
    deferred = []
    for i, t in enumerate(facts):
        op, x, y = native(t)
        proof = f"p{i}"
        if casted(t):
            proof = f"({bridge(op)} {render(x)} {render(y)}).mp p{i}"
        graph.add(x, y, op, proof)
        if rem(x) and rem(y):
            deferred.append((op, x, y))
    if not graph.close(names):
        return None
    windows = {}
    certificates = {}
    bindings = []

    def bind(t):
        _, x, m = t
        key = x, m
        if key not in windows:
            window = graph.window(x, m)
            if not window:
                return None
            offset, lo, hi = window
            name, body = interval_lemma(m, offset)
            certificates[name] = body
            tag = f"binding{len(windows)}"
            bindings.append(dict(variable=x, modulus=m, offset=offset, lower=lo, upper=hi))
            graph.lines.append(f"have {tag} := {name} {x} {lo} {hi}")
            windows[key] = offset, tag
        return windows[key]

    # Reflect observed residue comparisons only under checked translations.
    for op, x, y in deferred:
        left, right = bind(x), bind(y)
        if x == y or not left or not right or left[0] != right[0]:
            continue
        term = f"by have h := ({shift(op)} {render(x)} {render(y)} {left[0]}).mpr {graph.get(x, y, op)}; rw [{left[1]}, {right[1]}] at h; exact h"
        graph.add(x[1], y[1], op, term)
    if not graph.close(names):
        return None
    op, x, y = native(goal)
    final = graph.get(x, y, op)
    if not final and rem(x) and rem(y) and x[1] != y[1]:
        left, right = bind(x), bind(y)
        if not left or not right:
            return None
        delta = right[0] - left[0]
        a = ["+", x[1], delta] if delta > 0 else x[1]
        b = ["+", y[1], -delta] if delta < 0 else y[1]
        proof = graph.get(a, b, op)
        if not proof:
            return None
        k = max(left[0], right[0])
        final = f"by have h := {proof}; rw [← {left[1]}, ← {right[1]}] at h; exact ({shift(op)} {render(x)} {render(y)} {k}).mp h"
    if not final or sum(map(len, certificates.values())) > 260:
        return None
    args = names + [f"p{i}" for i in range(len(facts))]
    body = ["intro " + " ".join(args)]
    casts, shifts = CERTIFICATE.split("have shift (", 1)
    if any(casted(t) for t in [*facts, goal]):
        body.extend(casts.splitlines())
    if bindings:
        body.extend(("have shift (" + shifts).splitlines())
    for cert in certificates.values():
        body.extend(cert)
    body.extend(graph.lines)
    if casted(goal):
        body.append(f"apply ({bridge(op)} {render(x)} {render(y)}).mpr")
    body.append("exact " + final)
    return dict(
        method="guarded_order",
        origin="GENERATED",
        target_digest=digest(target),
        operands=statement,
        bindings=bindings,
        edges=len(graph.edges),
        tactic="\n  ".join(body),
    )


CERTIFICATE = """have zeroSub {x y : Nat} (h : x ≤ y) : x - y = 0 := by
  induction x generalizing y with
  | zero => exact Nat.zero_sub y
  | succ x ih =>
    cases y with
    | zero => cases h
    | succ y => exact (Nat.succ_sub_succ_eq_sub x y).trans (ih (Nat.le_of_succ_le_succ h))
have order (x y : Nat) : Int.ofNat x ≤ Int.ofNat y ↔ x ≤ y := by
  cases x with
  | zero => exact ⟨fun _ => Nat.zero_le y, fun _ => Int.NonNeg.mk y⟩
  | succ n =>
    change Int.NonNeg (Int.subNatNat y (Nat.succ n)) ↔ _
    unfold Int.subNatNat
    constructor
    · intro h
      cases e : n.succ - y with
      | zero => exact Nat.le_of_sub_eq_zero e
      | succ k => rw [e] at h; cases h
    · intro h
      rw [zeroSub h]
      constructor
have strict (x y : Nat) : Int.ofNat x < Int.ofNat y ↔ x < y := order (x+1) y
have shift (u v k : Nat) : u+k ≤ v+k ↔ u ≤ v := by
  induction k with
  | zero => exact Iff.rfl
  | succ n ih =>
    exact ⟨fun h => ih.mp (Nat.le_of_succ_le_succ h), fun h => Nat.succ_le_succ (ih.mpr h)⟩
have shiftLt (u v k : Nat) : u+k < v+k ↔ u < v := by
  change (u+k).succ ≤ v+k ↔ _
  rw [← Nat.succ_add]
  exact shift u.succ v k"""
