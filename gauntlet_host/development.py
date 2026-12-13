"""Opt-in development controller. No provider, deployment, or release path."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .diagnose.contrast_plan import plan
from .specialist import digest, evidence


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def validate(case):
    require(
        set(case)
        == {
            "schema",
            "id",
            "obligation",
            "target",
            "host",
            "entry",
            "acceptance",
            "actions",
            "budget",
            "split",
            "inputs",
            "baseline",
            "blueprint",
        },
        "case fields",
    )
    require(
        case["schema"] == "bastion.d.v1"
        and case["split"] in ("development", "transfer", "holdout"),
        "schema or split",
    )
    for k in ("target", "host", "baseline", "blueprint"):
        s = case[k]
        require(
            len(s) == (40 if k in ("target", "host") else 64)
            and all(c in "0123456789abcdef" for c in s),
            "pin",
        )
    require(
        all(
            isinstance(case[k], str) and case[k].strip()
            for k in ("id", "obligation", "entry", "acceptance")
        ),
        "empty case",
    )
    b = case["budget"]
    require(
        set(b) == {"actions", "seconds", "model_tokens"}
        and all(type(n) is int for n in b.values())
        and b["model_tokens"] == 0
        and 0 < b["seconds"] <= 3600
        and 0 < b["actions"] <= 64,
        "offline budget",
    )
    require(
        isinstance(case["actions"], list)
        and case["actions"]
        and len(set(case["actions"])) == len(case["actions"])
        and all(isinstance(k, str) and k.isidentifier() for k in case["actions"]),
        "actions",
    )
    return digest(case)


class Journal:
    """Single writer reservations. Crash between dispatch and observation blocks retries."""

    def __init__(self, root, case, *, create=False):
        self.root = Path(root).resolve()
        self.case = case
        self.pin = validate(case)
        self.path = self.root / "journal.sqlite"
        if create:
            self.root.mkdir(exist_ok=False, parents=True)
            (self.root / "objects").mkdir()
            self.path.touch(exist_ok=False)
            with self.lock() as db:
                db.executescript("""
                CREATE TABLE events(seq INTEGER PRIMARY KEY,kind TEXT,action TEXT,body TEXT,prior TEXT,hash TEXT UNIQUE);
                CREATE TRIGGER immutable BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
                CREATE TRIGGER retain BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
                """)
                self.append(db, [], "CASE", "freeze", dict(case=case, created=time.time()))
        self.read()

    @contextmanager
    def lock(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def store(self, data):
        h = sha(data)
        path = self.root / "objects" / h
        if not path.exists():
            with path.open("xb") as out:
                out.write(data)
        require(sha(path.read_bytes()) == h, "artifact mismatch")
        return h

    def append(self, db, rows, kind, action, body):
        prior = rows[-1]["hash"] if rows else self.pin
        seq = len(rows)
        key = digest([seq, kind, action, body, prior])
        db.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?)",
            (seq, kind, action, json.dumps(body), prior, key),
        )
        return key

    def read(self, db=None):
        if db is None:
            with self.lock() as conn:
                return self.read(conn)
        rows = []
        prev = self.pin
        for seq, kind, action, raw, prior, key in db.execute("SELECT * FROM events ORDER BY seq"):
            body = json.loads(raw)
            require(
                seq == len(rows)
                and prev == prior
                and digest([seq, kind, action, body, prior]) == key,
                "broken journal",
            )
            require(
                kind == ("CASE" if not seq else "RESERVED" if seq % 2 else "RESULT"),
                "broken sequence",
            )
            for h in body.get("artifacts", {}).values():
                require(sha((self.root / "objects" / h).read_bytes()) == h, "lost artifact")
            rows.append(dict(seq=seq, kind=kind, action=action, body=body, hash=key))
            prev = key
        require(rows and rows[0]["body"]["case"] == self.case, "missing or stale case")
        return rows

    def query(self, action=None):
        return [r for r in self.read() if action is None or r["action"] == action]


def compare(frozen, runs):
    """Require matched, independent, metered trials. Never impute a missing arm."""
    require(set(runs) <= {"ordinary_codex", "codex_with_D"}, "wrong arm")
    if len(runs) != 2 or frozen["caps_per_arm"]["tokens_including_retries"] == 0:
        return {"status": "NOT_RUN", "winner": None}
    require(len({v["session"] for v in runs.values()}) == 2, "shared session")
    metrics = {}
    for arm, r in runs.items():
        require(
            r["freeze"] == digest(frozen)
            and r["model"] == frozen["model"]
            and r["permissions"] == frozen["permissions"]
            and r["caps"] == frozen["caps_per_arm"],
            "unmatched policy",
        )
        for key in (
            "accepted_patches",
            "protected_regressions",
            "interventions",
            "actions",
            "wall_ms",
        ):
            require(type(r[key]) is int and r[key] >= 0, "missing measurement")
        # Consume the existing SessionBudget report, including failed attempts.
        ledger = r["ledger"]
        require(
            ledger["policy"]["model"] == r["model"]
            and ledger["policy"]["effort"] == frozen["effort"]
            and ledger["policy"]["total"] == r["caps"]["tokens_including_retries"]
            and ledger["policy"]["prior"] == 0
            and ledger["attempts"]
            and ledger["charged"] == sum(t["charged"] for t in ledger["attempts"]),
            "missing accounting",
        )
        require(
            ledger["charged"] <= r["caps"]["tokens_including_retries"]
            and r["actions"] <= r["caps"]["actions"]
            and r["wall_ms"] <= 1000 * r["caps"]["wall_seconds"],
            "over budget",
        )
        if any(t["status"] not in ("OK", "FAILED") for t in ledger["attempts"]):
            return {"status": "INCOMPLETE", "winner": None}
        metrics[arm] = {
            key: r[key]
            for key in ("accepted_patches", "protected_regressions", "interventions", "wall_ms")
        } | dict(tokens=ledger["charged"], calls=len(ledger["attempts"]))
    left, right = metrics["ordinary_codex"], metrics["codex_with_D"]
    drop = (
        not right["accepted_patches"]
        or right["protected_regressions"]
        or right["accepted_patches"] < left["accepted_patches"]
        or (
            right["accepted_patches"] == left["accepted_patches"]
            and (
                right["tokens"] >= left["tokens"]
                or right["wall_ms"] > left["wall_ms"]
                or right["interventions"] > left["interventions"]
            )
        )
    )
    return dict(
        status="KEEP_CHECKS_ONLY" if drop else "REVIEW_TRANSFER", metrics=metrics, winner=None
    )


def step(journal, adapter, decision):
    """One prepared action only. Predictions and exact argv persist before dispatch."""
    case = journal.case
    with journal.lock() as db:
        rows = journal.read(db)
        require(validate(case) == journal.pin, "manifest changed")
        require(rows[-1]["kind"] != "RESERVED", "unknown prior dispatch")
        require(rows[-1]["hash"] == decision["head"], "stale decision")
        require(decision["changes"].strip(), "decision must be material")
        previous = {r["hash"]: r for r in rows if r["kind"] == "RESULT"}
        for ref in decision.get("basis", []):
            require(
                ref in previous and previous[ref]["body"]["evidence"]["state"] != "UNKNOWN",
                "unknown basis",
            )
        if "contrast" in decision:
            packet = decision["contrast"]
            require(
                not packet["observations"] and len(packet["hypotheses"]) == 2,
                "use raw evidence as basis",
            )
            result = plan(packet, audit=True)
            require(result["next_probe"], "need distinguishing evidence")
            action = result["next_probe"]["id"]
            require(
                result["next_probe"]["cost"]
                == min(
                    p["cost"]
                    for p in packet["probes"]
                    if p["applicable"] and set(p["predictions"].values()) == {"MET", "NOT_MET"}
                ),
                "not cheapest",
            )
        else:
            require(decision.get("basis"), "prior evidence required")
            action = decision["action"]
        require(
            action in case["actions"] and not any(r["action"] == action for r in rows),
            "unavailable or repeated action",
        )
        require(case["split"] != "holdout" or not adapter.is_patch(action), "no holdout edits")
        require(len(previous) < case["budget"]["actions"], "action budget")
        prepared = adapter.prepare(case, action, previous, decision)
        require(prepared["revision"] == case["target"], "wrong revision")
        if adapter.is_patch(action):
            require(decision.get("basis") and "contrast" not in decision, "unevidenced patch")
        require(
            not any(r["body"].get("request") == digest(prepared) for r in rows), "duplicate request"
        )
        start = time.time()
        elapsed = start - rows[0]["body"]["created"]
        remaining = case["budget"]["seconds"] - elapsed
        require(
            remaining > 0 and start >= rows[-1]["body"].get("ended", rows[0]["body"]["created"]),
            "wall budget",
        )
        key = journal.append(
            db,
            rows,
            "RESERVED",
            action,
            dict(
                decision=decision,
                prepared=prepared,
                request=digest(prepared),
                started=start,
                remaining=remaining,
            ),
        )
    tick = time.monotonic_ns()
    try:
        state, result, files = adapter.dispatch(prepared, remaining)
    except Exception as exc:
        state, result, files = (
            "UNKNOWN",
            {"reason": type(exc).__name__},
            {"error": str(exc).encode()},
        )
    refs = {k: journal.store(v) for k, v in files.items()}
    if (time.monotonic_ns() - tick) / 1e9 > remaining:
        state, result = "UNKNOWN", {"reason": "timeout"}
    record = evidence(case["id"], prepared["revision"], action, state, result, tick, 1)
    with journal.lock() as db:
        rows = journal.read(db)
        require(rows[-1]["hash"] == key, "stale observation")
        journal.append(
            db,
            rows,
            "RESULT",
            action,
            dict(evidence=record, artifacts=refs, ended=time.time(), model_tokens=0),
        )
    return record
