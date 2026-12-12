"""Development-only native bounded Horn acquisition and Lean replay.

Ground atoms are (world, proposition); names do not coerce between worlds.
A row is an immutable input declaration, not evidence that its hypothesis is true.
Only structured input is accepted; no Lean scripts are executed from the corpus.
"""

import json
import os
import re
import subprocess
import tempfile
import time
from collections import defaultdict, deque
from hashlib import sha256
from itertools import chain
from pathlib import Path

IDENT = re.compile(r"[a-z][a-z0-9_]{0,47}", re.ASCII)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _name(value):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise ValueError("INVALID_IDENTIFIER")
    return value


def _atom(value):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("EXPECTED_GROUND_ATOM")
    return tuple(_name(x) for x in value)


def load(packet):
    if not isinstance(packet, dict) or set(packet) != {"goal", "catalog"}:
        raise ValueError("INVALID_PACKET")
    raw = packet["catalog"]
    if not isinstance(raw, list) or len(raw) > 512:
        raise ValueError("INVALID_CATALOG_SIZE")
    rows = {}
    for row in raw:
        if not isinstance(row, dict) or set(row) != {"id", "head", "body"}:
            raise ValueError("INVALID_ROW")
        key = _name(row["id"])
        if key in rows or not isinstance(row["body"], list) or len(row["body"]) > 8:
            raise ValueError("DUPLICATE_ID_OR_INVALID_BODY")
        body = tuple(map(_atom, row["body"]))
        head = _atom(row["head"])
        if any(x[0] != head[0] for x in body):
            raise ValueError("CROSS_WORLD_RULE_UNSUPPORTED")
        rows[key] = (head, body)
    return _atom(packet["goal"]), rows


def acquire(goal, rows, k, mode):
    if type(k) is not int or not (1 <= k <= 32) or mode not in ("one-hop", "typed"):
        raise ValueError("INVALID_ACQUISITION_POLICY")
    if mode == "one-hop":
        matching = [key for key, (head, _) in rows.items() if head[1] == goal[1]]
        return matching[:k]
    by_head = defaultdict(list)
    for key, (head, _) in rows.items():
        by_head[head].append(key)
    pending = deque([goal])
    seen = set()
    out = []
    while pending and len(out) < k:
        atom = pending.popleft()
        if atom in seen:
            continue
        seen.add(atom)
        for key in by_head[atom]:
            out.append(key)
            pending.extend(rows[key][1])
            if len(out) == k:
                break
    return out


def derive(goal, rows, pool):
    known = {}
    for _ in range(len(pool) + 1):
        changed = False
        for key in pool:
            head, body = rows[key]
            if head not in known and all(atom in known for atom in body):
                known[head] = key
                changed = True
        if not changed or goal in known:
            break
    if goal not in known:
        return []
    ordered, done = [], set()

    def visit(atom):
        key = known[atom]
        if key in done:
            return
        for dep in rows[key][1]:
            visit(dep)
        done.add(key)
        ordered.append(key)

    visit(goal)
    return ordered


def _lean_source(goal, rows, route):
    atoms = sorted({goal} | {x for key in route for x in chain([rows[key][0]], rows[key][1])})
    variables = {atom: f"p{i}" for i, atom in enumerate(atoms)}
    names = {key: f"h{i}" for i, key in enumerate(route)}
    pv = " ".join(variables.values())
    premises = []
    known = {}
    lines = ["set_option autoImplicit false"]
    for key in route:
        head, body = rows[key]
        premises.append(" → ".join(map(variables.__getitem__, (*body, head))))
    # Exact target type is emitted as a separate check, with no inferred result.
    ty = " → ".join([*(f"({s})" for s in premises), variables[goal]])
    lines.append(f"theorem recallProof ({pv} : Prop) : {ty} := by")
    lines.append("  intro " + " ".join(names.values()))
    for key in route:
        head, body = rows[key]
        bound = "d" + names[key][1:]
        expr = " ".join([names[key], *(known[x] for x in body)])
        lines.append(f"  have {bound} : {variables[head]} := {expr}")
        known[head] = bound
    lines += [
        f"  exact {known[goal]}",
        f"#check (recallProof : ∀ ({pv} : Prop), {ty})",
        "#print axioms recallProof",
    ]
    return "\n".join(lines) + "\n"


def _check(lean, source, timeout):
    exe = Path(lean).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="foundry-ground-proof-") as tmp:
        Path(tmp, "Recall.lean").write_text(source, encoding="utf-8")
        try:
            proc = subprocess.run(
                [str(exe), "Recall.lean"],
                cwd=tmp,
                env={"HOME": tmp, "PATH": os.defpath},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "TIMEOUT"}
    accepted = proc.returncode == 0 and "'recallProof' does not depend on any axioms" in proc.stdout
    return {
        "status": "CHECKED" if accepted else "REJECTED",
        "returncode": proc.returncode,
        "diagnostics": proc.stdout,
        "source_sha256": sha256(source.encode()).hexdigest(),
        "source": source,
    }


def run(packet, *, k, mode, lean, timeout):
    start = time.monotonic()
    goal, rows = load(packet)
    if mode == "joint":
        if type(k) is not int or not 1 <= k <= 32:
            raise ValueError("INVALID_ACQUISITION_POLICY")
        from .joint_routes import joint_acquire

        keys, joint = joint_acquire(goal, rows, k)
    else:
        keys = acquire(goal, rows, k, mode)
        joint = None
    route = derive(goal, rows, keys)
    report = {
        "schema": "mathfoundry/ground-premise-recall/dev1",
        "assurance": "DEVELOPMENT_ONLY",
        "goal": goal,
        "input_digest": digest(packet),
        "mode": mode,
        "limit": k,
        "catalog_rows": len(rows),
        "acquired": keys,
        "route": route,
        "checker_calls": 0,
        "status": "UNKNOWN_NO_COMPLETE_ROUTE_IN_ACQUIRED_POOL",
    }
    if joint is not None:
        report["joint_search"] = joint
        if not route and not joint["frontier_complete"]:
            report["status"] = "UNKNOWN_SEARCH_BOUND"
        if route and joint["frontier_complete"] and set(route) != set(keys):
            # A proved route must exactly match the certificate's chosen support.
            raise ValueError("JOINT_ROUTE_IDENTITY_MISMATCH")
    if route:
        report["route_declarations"] = [
            {
                "id": key,
                "head": rows[key][0],
                "body": rows[key][1],
                "digest": digest([key, *rows[key]]),
            }
            for key in route
        ]
        report["checker_calls"] = 1
        check = _check(lean, _lean_source(goal, rows, route), timeout)
        report["check"] = check
        report["status"] = (
            "VERIFIED_SCOPED_IMPLICATION"
            if check["status"] == "CHECKED"
            else "UNKNOWN_CHECK_NOT_PASSED"
        )
    report["wall_seconds"] = time.monotonic() - start
    return report
