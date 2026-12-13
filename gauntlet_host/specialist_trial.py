"""Matched comparison. No provider, keys or automatic retries in this module."""

from copy import deepcopy
from time import monotonic_ns

from .benchmark_budget import ARMS, Stop
from .diagnose.actions import propose, run_actions
from .specialist import digest


def compare(ledger, adapter, problems, *, environment, output_limit):
    """Prompt-only packs, one shared cap. The judge receives sealed answers separately.

    environment(problem_id) starts an independent, authorized local sandbox with
    read() and click(x,y). The baseline sees only the initial state. The fixed
    arm receives at most one observation. Live feedback replans after each step.
    All arms get one final model call with the same output maximum.
    """
    report = ledger.report()
    if report["closed"] or report["attempts"]:
        raise Stop("need a fresh authorized comparison")
    pol = report["policy"]
    if (
        not isinstance(problems, list)
        or not problems
        or any(
            not isinstance(x, dict)
            or set(x) != {"id", "prompt", "spec"}
            or not isinstance(x["prompt"], str)
            or not x["prompt"]
            for x in problems
        )
        or [digest(x) for x in problems] != pol["cases"]
        or len(set(x["id"] for x in problems)) != len(problems)
    ):
        raise ValueError("unmatched pack")
    for item in problems:
        propose(item["spec"])
    rows = []
    for index, item in enumerate(problems):
        for arm in ARMS[index % 3 :] + ARMS[: index % 3]:
            problem = digest(item)
            spec = deepcopy(item["spec"])
            observations = []
            started = monotonic_ns()
            if arm != "no_tool":
                sandbox = environment(item["id"])
                if digest(sandbox.read()) != digest(spec["frame"]):
                    raise Stop("unmatched start state")

                def observe(x, y, env=sandbox, obs=observations):
                    frame = deepcopy(env.click(x, y))
                    obs.append(dict(point=[x, y], frame=frame))
                    return frame

                trace = run_actions(
                    spec, observe, steps=1 if arm == "fixed_probe" else spec["remaining_budget"]
                )
            else:
                trace = None
            local_ns = monotonic_ns() - started
            import json

            payload = json.dumps(
                dict(
                    prompt=item["prompt"],
                    initial=spec["frame"],
                    rules=spec["rules"],
                    observations=observations,
                ),
                separators=(",", ":"),
                sort_keys=True,
            )
            started = monotonic_ns()
            answer = ledger.call(
                adapter,
                request=digest([ledger.run, arm, problem]),
                arm=arm,
                problem=problem,
                role="final",
                payload=payload,
                output_limit=output_limit,
            )
            rows.append(
                dict(
                    problem=problem,
                    arm=arm,
                    trace=trace,
                    local_ns=local_ns,
                    provider_ns=monotonic_ns() - started,
                    answer=answer.get("text") if answer["ok"] else None,
                )
            )
    return dict(rows=rows, seal=digest(rows), budget=ledger.report())
