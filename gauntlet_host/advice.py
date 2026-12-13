"""Opt-in parent-side advice for a single bound task. No receipt imports."""

import json
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .constants import REPO_ROOT
from .diagnose.decision import render, unique
from .ipc import WorkerStatus
from .specialist import digest


def options(parser):
    parser.add_argument("--specialist-input", type=Path)
    parser.add_argument("--advice-log", type=Path, help="New file for full local evidence")
    parser.add_argument("--specialist-lean", type=Path)
    for name in (
        "construct-actions",
        "selective",
        "compact-advice",
        "consistent-answer",
        "local-project",
        "local-chain",
    ):
        parser.add_argument("--" + name, action="store_true")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read(path):
    with path.open("rb") as f:
        raw = f.read(65537)
    if len(raw) > 65536:
        raise ValueError
    packet = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    if not isinstance(packet, dict):
        raise ValueError
    return packet


def call(packet, argv):
    # Pass a frozen snapshot through the same parser and validators as standalone use.
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "packet.json"
        p.write_text(encode(packet), encoding="utf8")
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "gauntlet_host.cli",
                *argv,
                "--input",
                str(p),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            encoding="utf8",
            timeout=165,
        )
        if proc.returncode:
            raise ValueError("specialist rejected packet")
        doc = json.loads(proc.stdout, object_pairs_hook=unique)
        ev = doc["evidence"]
        if (
            ev["revision"] != digest(packet)
            or ev["result"] != doc["advice"]
            or ev["authority"] != "ADVISORY_ONLY"
            or any(ev[k] is not False for k in ("can_execute", "can_clear_soul", "can_release"))
        ):
            raise ValueError("invalid specialist response")
        return doc


def compact_action(log):
    """A short per-turn display handle. Never look up or verify evidence with it."""
    action = log["summary"]["action"]
    if not isinstance(action, dict):
        return action
    return {k: v for k, v in action.items() if k != "input_digest"} | {"ref": digest(log)[:16]}


def attach(prompt, log, compact):
    """Render two projections of exactly the same local receipt."""
    if not compact:
        return prompt + "\n\nAdvisory data only. Receipt " + digest(log) + "\n" + encode(log)
    s = log["summary"]
    action = compact_action(log)
    view = dict(action=action, ms=s["cost"]["wall_ns"] / 1000000, state=s["state"])
    if not isinstance(action, dict):
        view["ref"] = digest(log)[:16]
    if s["reason"] != s["state"]:
        view["reason"] = s["reason"]
    for key in (
        "model",
        "unknown",
        "unavailable",
        "spent_probe_units",
        "remaining",
        "check",
        "fallback",
        "feedback",
    ):
        if key in s and s[key] != []:
            view[key] = s[key]
    return prompt + "\n" + s["caveat"] + "\n" + encode(view)


def prepare(args, task, prompt):
    search = getattr(args, "construct_actions", False)
    if not args.specialist_input:
        if any(
            (
                search,
                args.advice_log,
                args.selective,
                args.compact_advice,
                args.consistent_answer,
                args.specialist_lean,
                args.local_project,
                args.local_chain,
            )
        ):
            raise ValueError
        return prompt, None
    if not args.advice_log or args.advice_log.exists():
        raise ValueError("need fresh evidence path")
    packet = read(args.specialist_input)
    if search != (set(packet) == {"action_search"}):
        raise ValueError
    diag = "contrast_plan" in packet
    proof = set(packet) == {"statement", "lemmas"}
    order = set(packet) == {"ordering"}
    if args.consistent_answer and not (diag or proof or order):
        raise ValueError
    if not proof and (args.local_project or args.local_chain or args.specialist_lean):
        raise ValueError
    flags = [
        f
        for enabled, f in [(args.local_project, "--project"), (args.local_chain, "--chain")]
        if enabled
    ]
    skip = None
    tool = "diagnose" if diag else "prove" if proof else None
    if search:
        tool = "action_search"
        argv = ["diagnose", "--construct-actions"]
    elif order:
        tool = "order"
        argv = ["foundry", "order"]
    elif diag:
        argv = ["diagnose", "--consistent", "--task-id", task]
    elif proof:
        lean = args.specialist_lean
        if args.selective and args.kind != "PROOF":
            skip = "NONPROOF"
        elif not lean or not lean.is_file():
            skip = "LEAN_UNAVAILABLE"
        elif not lean.is_absolute() or lean.name not in ("lean", "lean.exe"):
            raise ValueError
        else:
            argv = ["foundry", "prove", "--replay", "--lean", str(lean), *(flags or ["--stock"])]
            if args.consistent_answer:
                argv.append("--export-proof")
    elif args.selective and packet == {}:
        skip = "NO_TYPED_REQUEST"
    else:
        raise ValueError

    from .foundry.ordering import LIMIT

    ctx = dict(
        schema="bastion.advice.v1",
        task_id=task,
        attempt=uuid4().hex,
        kind=args.kind,
        context_hash=digest([task, args.kind, prompt, args.claim]),
        input_digest=digest(packet),
        goal_hash=digest(packet.get("statement", packet.get("contrast_plan", packet))),
        unit="probe_units" if diag or search else "search_nodes" if order else "fallback_steps",
        policy="selective" if args.selective else "fixed",
        tool=tool,
        flags=flags,
        toolchain=sys.implementation.cache_tag,
        remaining_budget=packet["contrast_plan"]["remaining_budget"]
        if diag
        else packet["action_search"]["remaining_budget"]
        if search
        else LIMIT
        if order
        else (32 if flags else 0),
    )
    doc = None
    started = time.monotonic_ns()
    called = not skip
    if called:
        try:
            doc = call(packet, argv)
        except subprocess.TimeoutExpired:
            skip = "TIMEOUT"
        except OSError:
            skip = "UNAVAILABLE"
    cost = dict(calls=int(called), wall_ns=time.monotonic_ns() - started)
    view = dict(
        tool=tool,
        authority="ADVISORY_ONLY",
        cost=cost,
        state="UNKNOWN",
        reason=skip,
        action=None,
        caveat="Advice only for this input. No execution or release.",
    )
    bound = None
    if doc:
        advice = doc["advice"]
        ev = doc["evidence"]
        view.update(state=ev["state"], source=ev["evidence_ref"])
        if search:
            ctx.update(implementation=advice["implementation"])
            view.update(
                action=advice["choice"],
                reason=advice["status"],
                feedback=dict(
                    need_distinction=advice.get("need_distinction"), tied=advice.get("tied")
                ),
            )
        elif diag:
            bound = doc["decision"]
            if (
                bound["task_id"] != task
                or bound["input_digest"] != ctx["input_digest"]
                or bound["source"] != ev["evidence_ref"]
            ):
                raise ValueError
            ctx.update(implementation=bound["implementation"], attempt=bound["attempt_id"])
            view.update(
                action=render(bound)["choice"],
                reason=bound["status"],
                unknown=bound["unknown"],
                model=advice["contrast_plan"]["status"],
                spent_probe_units=bound["spent"],
                remaining=bound["remaining_budget"],
                unavailable=[p["id"] for p in bound["choices"] if p["skip"] == "unavailable"],
            )
            if "feedback" in packet:
                plan = advice["contrast_plan"]
                view.update(
                    feedback=dict(
                        trigger=plan["trigger"],
                        need_distinction=plan["need_distinction"],
                        stalled=plan["stalled"],
                        survivors=plan["surviving_hypotheses"],
                        last_progress=plan["history"][-1]["progress"] if plan["history"] else None,
                    )
                )
        elif order:
            ctx.update(implementation=advice["source_revision"])
            cost.update(nodes=advice["nodes"])
            if (
                ev["state"] == "VERIFIED"
                and advice["complete"]
                and advice["status"] == "UNIQUE_ANSWER"
            ):
                bound = dict(answer=advice["answer"], orders=advice["orders"])
                if advice.get("option"):
                    bound.update(option=advice["option"])
            view.update(action=bound, reason=advice["status"])
        else:
            ctx.update(implementation=advice["source_revision"], toolchain=str(lean))
            cost.update(lean_ns=advice["lean_ns"])
            if args.consistent_answer and ev["state"] == "VERIFIED":
                item = advice.get("proof")
                if (
                    advice["independent_replay"] != "PASSED"
                    or not item
                    or item["replay"] != "PASSED"
                    or digest(item["declaration"]) != item["digest"]
                ):
                    raise ValueError("unbound proof")
                bound = item
            view.update(
                action=advice.get("winner"),
                reason=advice["status"],
                check=advice["independent_replay"],
                fallback="STOCK_SOLVED"
                if advice.get("winner") == "stock"
                else "DISABLED"
                if not flags
                else "ATTEMPTED"
                if advice.get("fallback_attempted")
                else "UNCONFIRMED",
            )
    # Distinguish the observed computation from any proposed downstream action.
    observation = dict(
        context_ref=digest(ctx),
        outcome=view["reason"],
        cost=cost,
        state="UNKNOWN"
        if skip or view["state"] == "UNKNOWN"
        else "VERIFIED"
        if view["state"] == "VERIFIED"
        else "OBSERVED",
    )
    log = dict(context=ctx, receipt=doc, summary=view, observation=observation)
    ref = digest(log)
    with args.advice_log.open("x", encoding="utf8") as stream:
        stream.write(encode(log))
    if skip in ("NONPROOF", "NO_TYPED_REQUEST"):
        return prompt, None
    message = attach(prompt, log, args.compact_advice)
    if not args.consistent_answer:
        return message, None
    if order:
        message += "\nThe host returns only a unique answer to the declared constraints."
    elif proof:
        message += "\nThe host will return only a replayed declaration for the supplied target."
    else:
        message += "\nReturn only the proposed action object as JSON."

    def finish(worker):
        if worker.status is not WorkerStatus.OK or worker.task_id != task:
            return worker
        try:
            valid = bound is not None and digest(read(args.specialist_input)) == ctx["input_digest"]
        except (ValueError, OSError, RecursionError, TypeError):
            valid = False
        if proof or order:
            result = dict(
                status=view["reason"] if valid else "STALE_INPUT" if bound else view["reason"],
                choice=bound if valid else None,
                input_digest=ctx["input_digest"],
            )
        elif valid:
            try:
                proposal = json.loads(
                    worker.payload.get("final_response"), object_pairs_hook=unique
                )
                if (
                    args.compact_advice
                    and isinstance(proposal, dict)
                    and digest(proposal) == digest(compact_action(log))
                ):
                    proposal = view["action"]
                result = render(bound, proposal if isinstance(proposal, dict) else {})
            except (TypeError, ValueError, RecursionError):
                result = render(bound, {})
        else:
            result = dict(status=skip or "STALE_INPUT", choice=None)
        result.update(receipt=ref, authority="ADVISORY_ONLY")
        return replace(worker, payload={**worker.payload, "final_response": encode(result)})

    return message, finish
