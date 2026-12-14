"""Opt-in program writer. A proposal never supplies its own verdict."""

from copy import deepcopy
from time import monotonic

from .arc_dev import dims, residual
from .crucible_induction import numbers, proposals
from .crucible_vm import Program, integer, require
from .specialist import digest


def values(x):
    if type(x) is list:
        require(1 <= len(x) <= 96)
        for v in x:
            integer(v)
    else:
        integer(x)
    return x


def encode(x, grid):
    return [list(map(int, row)) for row in x] if grid else x


def decode(x, grid):
    if not grid:
        return values(x)
    require(
        type(x) is list and 1 <= len(x) <= 30 and type(x[0]) is list, "expected matrix"
    )
    require(
        all(
            type(r) is list
            and 1 <= len(r) == len(x[0]) <= 30
            and all(type(v) is int and 0 <= v <= 9 for v in r)
            for r in x
        ),
        "invalid grid",
    )
    return ["".join(map(str, r)) for r in x]


def evaluate(source, examples, query, grid, deadline, *, detailed=False, capture=False):
    record = dict(
        state="OBSERVED",
        errors=[],
        conflicts=[],
        prediction=None,
        steps=0,
        source=source,
        source_digest=digest(source),
    )
    try:
        program = Program(source)

        def execute(x):
            try:
                return decode(program.run(encode(x, grid), deadline), grid)
            finally:
                record["steps"] += 350000 - program.left

        for i, e in enumerate(examples):
            out = execute(e["x"])
            if capture:
                record.setdefault("intermediate", []).append(out)
            expected = e["y"]
            if grid:
                err = residual(out, expected)
                if detailed and err:
                    mismatch = dict(example=i)
                    if dims(out) != dims(expected):
                        mismatch.update(actual=out, expected=expected)
                    else:
                        mismatch["cells"] = [
                            [y, x, c, d]
                            for y, (a, b) in enumerate(zip(out, expected))
                            for x, (c, d) in enumerate(zip(a, b))
                            if c != d
                        ]
                    record.setdefault("exact", []).append(mismatch)
                if err:
                    if dims(out) != dims(expected):
                        record.setdefault(
                            "dimension_failure", [i, dims(out), dims(expected)]
                        )
                    else:
                        for y, (a, b) in enumerate(zip(out, expected)):
                            for x, (u, v) in enumerate(zip(a, b)):
                                if u != v and len(record["conflicts"]) < 16:
                                    record["conflicts"].append([i, y, x, u, v])
            else:
                err = int(out != expected)
                if err:
                    record.setdefault("first_failure", [i, out, expected])
            record["errors"].append(err)
        if not any(record["errors"]):
            record["prediction"] = execute(query)
    except (
        ValueError,
        TypeError,
        SyntaxError,
        RecursionError,
        ArithmeticError,
        KeyError,
    ) as exc:
        record["failure"] = type(exc).__name__ + ": " + str(exc)[:180]
        record["failed_at"] = len(record["errors"])
    return record


def artifact(source):
    return dict(
        schema="crucible.source.v1", source=source, source_digest=digest(source)
    )


def validate_source(row):
    require(isinstance(row, dict) and set(row) == {"schema", "source", "source_digest"})
    src = row["source"]
    require(
        type(src) is str and 0 < len(src) <= 8192 and row == artifact(src),
        "source mismatch",
    )
    return src


class Writer:
    """Preserve the ordinary prefix and spend remaining slots on executable alternatives."""

    def __init__(self, p, seconds, native=None, proposer=None):
        self.native = native
        self.grid = native is not None
        self.examples = p["examples"]
        self.query = p["query"]
        self.deadline = monotonic() + seconds
        self.mode = p["writer"]
        self.relations = None
        self.views = {}
        self.integrated = self.mode == "integrated"
        if self.integrated:
            require(self.grid and not getattr(native, "symmetry", False))
            self.mode = "discover"
            self.frames = None
            self.edited = set()
            self.exhausted = False
        self.discovery = self.mode == "discover"
        if self.discovery:
            require(
                self.grid
                and (self.integrated or (not p.get("programs") and proposer is None))
            )
            from .crucible_views import propose

            self.views = {
                "view:" + digest(rule): rule for rule in propose(self.examples)
            }
            self.mode = "concept"
        if self.mode == "concept":
            require(self.grid, "concept mode requires a grid")
            from .crucible_concepts import synthesize

            self.relations = synthesize(self.examples, self.deadline)
            self.mode = "feedback"
        require(self.mode in ("plain", "feedback", "external"))
        if not self.grid:
            require(isinstance(self.examples, list) and 1 <= len(self.examples) <= 32)
            values(self.query)
            for e in self.examples:
                require(isinstance(e, dict) and set(e) == {"x", "y"})
                require(type(values(e["x"])) is type(self.query))
                require(type(values(e["y"])) is type(self.examples[0]["y"]))
        else:
            require(
                all(
                    r.isascii()
                    for g in [self.query]
                    + [g for e in self.examples for g in e.values()]
                    for r in g
                )
            )
        self.pool = {}
        self.pending = []
        self.auto = None
        self.parent = None
        self.revisions = 0
        self.timed_out = False
        sources = p.get("programs", [])
        require(isinstance(sources, list) and len(sources) <= 12)
        for src in sources:
            self.add(validate_source(src), dict(kind="supplied"))
        if self.integrated:
            library = p.get("library", [])
            require(type(library) is list and len(library) <= 4)
            for item in library:
                self.add(validate_source(item), dict(kind="replay_untrusted"))
        self.proposer = proposer
        self.requests = []
        require(self.pending or self.mode != "external" or proposer, "no proposals")

    def add(self, src, why):
        key = "write:" + digest(src)
        if key not in self.pool:
            self.pool[key] = src, why
            self.pending.append(key)

    def generate(self, history, adaptive):
        try:
            return self.next_batch(history, adaptive)
        except TimeoutError:
            self.timed_out = True
            return ["writer-timeout"]

    def next_batch(self, history, adaptive):
        if self.pending:
            return self.pending[:1]
        if self.integrated:
            from .crucible_loop import frames, compose, contrast

            if monotonic()>=self.deadline:
                raise TimeoutError
            if self.frames is None:
                self.frames = frames(self.examples, self.deadline, adaptive)
            if (
                self.proposer
                and not self.exhausted
                and (
                    not history
                    or len(history) == 2
                    or (len(history) >= 4 and len(self.requests) < 2)
                )
            ):
                fits = [r for r in history if r["observation"].get("prediction")]
                if not fits or contrast(history):
                    request = dict(
                        schema="crucible.loop.v1",
                        examples=self.examples,
                        query=self.query,
                        attempts=[
                            dict(
                                id=r["selected"],
                                **{
                                    k: v
                                    for k, v in r["observation"].items()
                                    if k
                                    in (
                                        "errors",
                                        "exact",
                                        "failure",
                                        "source",
                                        "proposal",
                                    )
                                },
                            )
                            for r in history[-3:]
                        ],
                        disagreement=contrast(history),
                    )
                    self.requests.append(digest(request))
                    src = self.proposer(
                        deepcopy(request), max(0, self.deadline - monotonic())
                    )
                    if type(src) is str and 0 < len(src) <= 8192:
                        self.add(src, dict(kind="external", request=self.requests[-1]))
                        if self.pending:
                            return self.pending[:1]
                    self.exhausted = True

            def edits():
                for row in reversed(history) if adaptive else history:
                    key = row["selected"]
                    if key in self.edited or key not in self.pool:
                        continue
                    self.edited.add(key)
                    if self.pool[key][1]["kind"] != "compose":
                        yield from compose(self.examples, row, self.deadline)

            streams = (edits(), self.frames) if adaptive else (self.frames, edits())
            for stream in streams:
                for src, why in stream:
                    self.add(src, why)
                    if self.pending:
                        self.revisions += int(why["kind"] == "compose")
                        return self.pending[:1]
        if self.mode == "external":
            if self.proposer:
                last = history[-1] if history else None
                request = dict(
                    schema="crucible.request.v1",
                    attempt=len(history) + 1,
                    examples=self.examples,
                    query=self.query,
                    previous=last["observation"] if last else None,
                )
                self.requests.append(digest(request))
                src = self.proposer(deepcopy(request), self.deadline - monotonic())
                if src is not None:
                    if (
                        type(src) is not str
                        or len(src) > 8192
                        or any(code == src for code, _ in self.pool.values())
                    ):
                        src = ""
                    key = "reply:" + str(len(self.requests))
                    self.pool[key] = (
                        src,
                        dict(kind="external", request=self.requests[-1]),
                    )
                    self.pending.append(key)
                    return [key]
            return []
        if self.discovery:
            if self.relations is not None:
                for source, why in self.relations:
                    self.add(source, why)
                    if self.pending:
                        return self.pending[:1]
                self.relations = None
            used = {r["selected"] for r in history}
            for key in self.views:
                if key not in used:
                    return [key]
            if any(
                r["observation"].get("prediction")
                and (r["selected"] in self.views or r["selected"] in self.pool)
                for r in history
            ):
                return []
        native_rows = [
            r
            for r in history
            if r["selected"] not in self.pool and r["selected"] not in self.views
        ]
        if self.native:
            batch = self.native.generate(native_rows, adaptive)
            if (
                batch
                and not batch[0].startswith("evo:")
                and not (
                    len(native_rows) >= 16
                    and getattr(self.native.base, "resize", False)
                    and not any(r["observation"].get("prediction") for r in native_rows)
                )
            ):
                return batch
            if any(
                row["observation"].get("prediction") is not None for row in native_rows
            ):
                return batch
            if self.relations is not None:
                for source, why in self.relations:
                    self.add(source, why)
                    if self.pending:
                        return self.pending[:1]
        else:
            batch = []
        if self.auto is None:
            if self.grid:
                failed = next(
                    (r for r in native_rows if r["selected"] == "identity"), None
                )
                conflicts = failed["observation"]["conflicts"] if failed else []
                guided = self.mode == "feedback" and bool(conflicts)
                self.parent = "identity" if guided else None
                self.auto = proposals(self.examples, self.deadline, guided, conflicts)
            else:
                self.auto = numbers(self.examples, self.deadline)
        for src, why in self.auto:
            self.add(src, dict(why, parent=self.parent))
            if self.pending:
                return self.pending[:1]
        return batch

    def select(self, candidates, history):
        if candidates[0] in self.views or candidates[0] in self.pool or self.timed_out:
            return candidates[0]
        return self.native.select(
            candidates,
            [
                r
                for r in history
                if r["selected"] not in self.pool and r["selected"] not in self.views
            ],
        )

    def check(self, rule, remaining):
        if self.timed_out:
            raise TimeoutError
        if rule in self.views:
            from .crucible_views import replay

            return replay(self.examples, self.query, self.views[rule])
        if rule not in self.pool:
            return self.native.check(rule, remaining)
        require(self.pending.pop(0) == rule)
        source, why = self.pool[rule]
        result = evaluate(
            source,
            self.examples,
            self.query,
            self.grid,
            self.deadline,
            detailed=self.mode == "external" or self.integrated,
            capture=self.integrated,
        )
        result["proposal"] = why
        if (
            self.mode == "feedback"
            and result["conflicts"]
            and not result.get("failure")
            and self.revisions < 2
        ):
            self.revise(rule, source, result)
        return result

    def revise(self, rule, source, result):
        # Learn an input-side guard for false writes. It must hold at every
        # correctly changed cell; evaluate the entire patched artifact again.
        if (
            self.grid
            and "if " in source
            and self.pool[rule][1]["kind"] == "changed_set"
        ):
            n, y, x, actual, want = result["conflicts"][0]
            g = self.examples[n]["x"]
            if g[y][x] != want or actual == want:
                return
            for dy, dx in ((-1, 0), (0, 1), (1, 0), (0, -1)):
                if not (0 <= y + dy < len(g) and 0 <= x + dx < len(g[0])):
                    continue
                value = g[y + dy][x + dx]
                if any(
                    e["x"][i + dy][j + dx] == value
                    for e in self.examples
                    for i, row in enumerate(e["x"])
                    for j, c in enumerate(row)
                    if c != e["y"][i][j]
                    and 0 <= i + dy < len(e["x"])
                    and 0 <= j + dx < len(row)
                ):
                    continue
                ix = f"i{dy:+d}"
                jx = f"j{dx:+d}"
                guard = f"({ix}<0 or {ix}>=h or {jx}<0 or {jx}>=w or x[{ix}][{jx}]!={value})"
                patched = source.replace("if ", "if " + guard + " and ", 1)
                self.add(
                    patched,
                    dict(
                        kind="guard_repair", parent=rule, trigger=[n, y, x], guard=guard
                    ),
                )
                self.revisions += 1
                return

    def finish(self, history, status):
        # Native finish groups all hypotheses, including the writer proposals.
        if self.native:
            final = self.native.finish(history, status)
        else:
            guesses = {
                digest(o["prediction"]): o["prediction"]
                for row in history
                if (o := row["observation"]).get("prediction") is not None
            }
            final = dict(
                submission=next(iter(guesses.values()))
                if len(guesses) == 1 and status != "TIMEOUT"
                else None,
                candidates=list(guesses.values()),
                verified=False,
                candidate_disagreement=len(guesses) > 1,
            )
        if self.pending or self.timed_out:
            final.update(
                submission=getattr(self.native, "incumbent", None),
                suggestion=None,
                source="PENDING",
                foil_advisory="INCOMPLETE",
            )
        artifacts = [
            artifact(r["observation"]["source"])
            for r in history
            if r["selected"] in self.pool
            and r["observation"].get("prediction") is not None
            and status != "TIMEOUT"
        ]
        final["writer"] = dict(
            scope="DEMOS_ONLY",
            mode="discover" if self.discovery else self.mode,
            programs=artifacts,
            pending=list(self.pending),
            requests=self.requests,
            attempts=sum(r["selected"] in self.pool for r in history),
            revisions=self.revisions,
            steps=sum(r["observation"].get("steps", 0) for r in history),
        )
        if self.discovery:
            final["writer"]["views"] = [
                self.views[r["selected"]]
                for r in history
                if r["selected"] in self.views
            ]
        if self.integrated:
            from .crucible_loop import contrast

            final["writer"].update(
                mode="integrated", distinguishing_test=contrast(history)
            )
        return final
