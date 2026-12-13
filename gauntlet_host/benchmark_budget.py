"""One durable pre-dispatch budget for a whole comparison. No provider built in."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .specialist import digest

ARMS = ("no_tool", "fixed_probe", "live_feedback")


class Stop(RuntimeError):
    pass


def _tokens(n):
    if type(n) is not int or not 0 <= n <= 10**12:
        raise ValueError("invalid token count")
    return n


class SessionBudget:
    """Never reset on retry, arm switch, worker restart or provider failure."""

    def __init__(self, path, run):
        self.path = Path(path).resolve(strict=True)
        self.run = run
        with self._transaction() as db:
            self._read(db)

    @classmethod
    def create(cls, path, run, *, model, effort, cases, total, prior=0, closed=True):
        """One host-issued budget file. Default closed. No reopen or top-up."""
        if (
            not all(isinstance(x, str) and x for x in [run, model, effort])
            or type(closed) is not bool
            or not isinstance(cases, list)
            or not cases
            or any(not isinstance(k, str) or not k for k in cases)
            or len(set(cases)) != len(cases)
        ):
            raise ValueError
        policy = dict(
            run=run,
            model=model,
            effort=effort,
            cases=cases,
            total=_tokens(total),
            prior=_tokens(prior),
        )
        path = Path(path)
        path.touch(exist_ok=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE policy(config TEXT NOT NULL, stopped INTEGER NOT NULL)")
            db.execute(
                "INSERT INTO policy VALUES (?,?)",
                (json.dumps(policy), int(closed or prior >= total)),
            )
            db.execute("""CREATE TABLE attempts(
                request TEXT PRIMARY KEY, arm TEXT, problem TEXT, role TEXT, payload_hash TEXT,
                input_bound INTEGER, output_bound INTEGER, charged INTEGER, status TEXT,
                input_tokens INTEGER, output_tokens INTEGER)""")
        return cls(path, run)

    @contextmanager
    def _transaction(self):
        with (
            closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=10)) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _read(self, db):
        (row,) = db.execute("SELECT * FROM policy")
        policy = json.loads(row["config"])
        if policy["run"] != self.run:
            raise Stop("wrong run")
        charged = (
            policy["prior"]
            + db.execute("SELECT coalesce(sum(charged),0) FROM attempts").fetchone()[0]
        )
        return policy, charged, bool(row["stopped"])

    def report(self):
        with self._transaction() as db:
            policy, charged, closed = self._read(db)
            return dict(
                policy=policy,
                charged=charged,
                closed=closed,
                available=0 if closed else max(0, policy["total"] - charged),
                attempts=[dict(r) for r in db.execute("SELECT * FROM attempts ORDER BY rowid")],
            )

    def call(self, adapter, *, request, arm, problem, role, payload, output_limit):
        """One bounded request. Adapter must count the complete wire input and enforce
        the aggregate output cap including reasoning, with no implicit tools or retries.
        """
        if (
            not _tokens(output_limit)
            or arm not in ARMS
            or not all(isinstance(x, str) and x for x in (role, request))
            or not isinstance(payload, str)
        ):
            raise ValueError
        with self._transaction() as db:
            policy, _, closed = self._read(db)
            if closed or problem not in policy["cases"]:
                raise Stop("closed or unknown case")
        if getattr(adapter, "hard_single_request", None) is not True:
            raise Stop("unbounded transport")
        # Local and side-effect free. The caller cannot submit a guessed prompt size.
        model, effort = policy["model"], policy["effort"]
        bound = _tokens(adapter.bound_input(model, effort, payload))
        if not bound:
            raise Stop("unknown input bound")
        reserve = bound + output_limit
        with self._transaction() as db:
            current, charged, closed = self._read(db)
            if closed or current != policy or charged + reserve > policy["total"]:
                raise Stop("shared limit")
            allowance = (policy["total"] - policy["prior"]) // (len(ARMS) * len(policy["cases"]))
            used = db.execute(
                "SELECT coalesce(sum(charged),0) FROM attempts WHERE arm=? AND problem=?",
                (arm, problem),
            ).fetchone()[0]
            if used + reserve > allowance:
                raise Stop("matched case limit")
            if db.execute("SELECT 1 FROM attempts WHERE request=?", (request,)).fetchone():
                raise Stop("duplicate attempt")
            db.execute(
                "INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,NULL,NULL)",
                (
                    request,
                    arm,
                    problem,
                    role,
                    digest(payload),
                    bound,
                    output_limit,
                    reserve,
                    "PENDING",
                ),
            )
        # Reservation has committed. A crash, cancellation or unknown usage retains it.
        try:
            reply = adapter.send_once(model, effort, payload, output_limit)
            incoming = _tokens(reply["input_tokens"])
            outgoing = _tokens(reply["output_tokens"])
            if not incoming or type(reply["ok"]) is not bool:
                raise ValueError
        except Exception:
            with self._transaction() as db:
                db.execute("UPDATE attempts SET status='UNKNOWN' WHERE request=?", (request,))
            raise
        breach = incoming > bound or outgoing > output_limit
        with self._transaction() as db:
            if breach:
                db.execute("UPDATE policy SET stopped=1")
            db.execute(
                """UPDATE attempts SET charged=?,status=?,input_tokens=?,output_tokens=?
                WHERE request=? AND status='PENDING'""",
                (
                    incoming + outgoing,
                    "BREACH" if breach else "OK" if reply["ok"] else "FAILED",
                    incoming,
                    outgoing,
                    request,
                ),
            )
        if breach:
            raise Stop("provider violated bounds; ledger locked")
        return reply
