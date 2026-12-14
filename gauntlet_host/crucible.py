"""Crucible: opt-in, bounded construction and replay for merged.solve."""

from .crucible_pairs import Pairs
from .foundry.joint_routes import joint_acquire
from .joint_lean import Lean
from .specialist import digest


def horn(statement):
    """Compile a positive implication chain to an explicit proof or a missing-premise frontier."""
    bound = []
    inputs = []
    term = statement
    while isinstance(term, list) and len(term) == 4 and term[0] == "∀" and term[2] == "Prop":
        if term[1] in bound or len(term[1]) != 1:
            return None
        bound.append(term[1])
        term = term[3]

    def is_pair(e, op):
        return isinstance(e, list) and len(e) == 3 and e[0] == op

    def goal(e):
        return e in bound or (is_pair(e, "∧") and goal(e[1]) and goal(e[2]))

    while is_pair(term, "→"):
        inputs.append(term[1])
        term = term[2]
    if not goal(term) or not inputs or len(inputs) + len(bound) > 48:
        return None
    rules = []
    names = [f"premise{i}" for i in range(len(inputs))]
    for name, e in zip(names, inputs, strict=True):
        args = []
        while is_pair(e, "→"):
            args.append(e[1])
            e = e[2]
        if not goal(e) or not all(map(goal, args)):
            return None
        rules.append((name, args, e))

    def atoms(e):
        if e in bound:
            return [e]
        return atoms(e[1]) + atoms(e[2])

    # Use Foundry's ground Horn search only for shortlisting. Proof construction
    # still projects conjunctions and shares the actual hypothesis variables.
    graph = {}
    for name, args, head in rules:
        body = [x for arg in args for x in atoms(arg)]
        for i, x in enumerate(atoms(head)):
            graph[f"{name}.{i}"] = (x, body)
    graph["target"] = ("goal", atoms(term))
    support, search = joint_acquire("goal", graph, len(graph), max_steps=2000, max_labels=300)
    chosen = {key.split(".")[0] for key in support}
    rules.sort(key=lambda r: r[0] not in chosen)
    known = {}
    pieces = []

    def make(e):
        if e in bound:
            return known.get(e)
        a, b = make(e[1]), make(e[2])
        return f"(And.intro {a} {b})" if a and b else None

    def expose(e, expr):
        if e in bound:
            if e not in known:
                known[e] = expr
        else:
            expose(e[1], f"(And.left {expr})")
            expose(e[2], f"(And.right {expr})")

    todo = rules[:]
    while todo and not make(term):
        for rule in todo:
            name, args, head = rule
            refs = list(map(make, args))
            if all(refs):
                todo.remove(rule)
                local = f"part{len(pieces)}"
                pieces.append(
                    dict(
                        name=local,
                        from_rule=name,
                        requires=args,
                        produces=head,
                        value=" ".join([name, *refs]),
                    )
                )
                expose(head, local)
                break
        else:
            break
    result = make(term)
    lines = ["intro " + " ".join(bound + names)]
    lines.extend(f"have {p['name']} := {p['value']}" for p in pieces)
    if result:
        lines.append("exact " + result)
    return dict(
        goal=term,
        known=sorted(known),
        pieces=pieces,
        support=support,
        complete=search["frontier_complete"],
        missing_atoms=sorted(set(atoms(term)) - known.keys()),
        missing=[
            dict(rule=n, needs=[a for a in args if not make(a)], head=h) for n, args, h in todo
        ],
        tactic="\n  ".join(lines) if result else None,
    )


def shared_input_tactic(statement):
    """One closed native tactic for a consumer of a shared-input conjunction."""
    bound = []
    term = statement
    while isinstance(term, list) and len(term) == 4 and term[0] == "∀" and term[2] == "Prop":
        if term[1] in bound:
            return None
        bound.append(term[1])
        term = term[3]
    inputs = []
    while isinstance(term, list) and len(term) == 3 and term[0] == "→":
        inputs.append(term[1])
        term = term[2]
    if term not in bound or len(inputs) + len(bound) > 48:
        return None
    consumers = []
    for i, item in enumerate(inputs):
        match item:
            case ["→", ["→", source, ["∧", left, right]], result] if result == term:
                if all(x in bound for x in (source, left, right)) and all(
                    ["→", source, x] in inputs for x in (left, right)
                ):
                    consumers.append(i)
    if len(consumers) != 1:
        return None
    names = [f"premise{i}" for i in range(len(inputs))]
    return "\n  ".join(
        [
            "intro " + " ".join(bound + names),
            "apply " + names[consumers[0]],
            "intro shared",
            "constructor <;> solve_by_elim",
        ]
    )


class Blueprint(Lean):
    def __init__(self, statement, compiler):
        super().__init__(statement, compiler)
        self.replay = "#print axioms originalGoal\n" + self.replay
        self.plan = None
        self.statement = statement

    def generate(self, history, adaptive):
        base = super().generate(history, False)
        if history and self.plan is None:
            self.plan = horn(self.statement)
            if self.plan is None:
                tactic = shared_input_tactic(self.statement)
                if tactic:
                    self.plan = dict(method="native_shared_input", tactic=tactic)
        if (
            self.plan
            and self.plan["tactic"]
            and not any(r["selected"] == "compose" for r in history)
        ):
            return ["compose", *base] if adaptive else [*base, "compose"]
        return base

    def declaration(self, tactic):
        if tactic == "compose":
            return f"theorem originalGoal : {self.target} := by\n  {self.plan['tactic']}\n"
        return super().declaration(tactic)

    def finish(self, history, status):
        f = super().finish(history, status)
        return dict(f, blueprint=self.plan, proof_digest=digest(f["proof"]) if f["proof"] else None)


def build(p, lean, symmetry):
    from .crucible_grid import grid_adapter

    keys = set(p)
    if symmetry:
        raise ValueError("reflection is not an assumed invariant in Crucible")
    if p.get("domain") == "rational_equation":
        from .crucible_rational import RationalEquation

        return RationalEquation(p)
    if p.get("domain") == "lean" and keys == {"domain", "statement"} and lean:
        if len(str(p["statement"])) > 2500:
            raise ValueError("oversized term")
        if isinstance(p["statement"], dict):
            from .crucible_order_adapter import OrderBlueprint

            return OrderBlueprint(p["statement"], lean)
        return Blueprint(p["statement"], lean)
    if p.get("domain") == "pairs" and keys - {"candidate"} == {"domain", "max_value", "offsets"}:
        return Pairs(p)
    if p.get("domain") == "grid" and keys - {"incumbent", "synthesize", "evolve"} == {
        "domain",
        "examples",
        "query",
    }:
        if type(p.get("synthesize", False)) is not bool:
            raise ValueError("expected boolean synthesize")
        base = grid_adapter(p)
        if "evolve" in p:
            if not p.get("synthesize") or p["evolve"] not in ("independent", "guided"):
                raise ValueError("invalid evolution policy")
            from .crucible_evolution import Evolution

            return Evolution(base, p["evolve"])
        if p.get("synthesize"):
            from .crucible_synthesis import Constructor

            return Constructor(base)
        return base
    raise ValueError("unsupported Crucible input")
