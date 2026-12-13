"""Single bounded evidence loop. Adapters own the observations, never release."""

from copy import deepcopy
from time import monotonic

from gauntlet_host.specialist import digest


def run(adapter, *, adaptive, slots, seconds):
    if (
        type(slots) is not int
        or type(adaptive) is not bool
        or not 1 <= slots <= 64
        or type(seconds) not in (float, int)
        or not 0 < seconds <= 900
    ):
        raise ValueError
    start = monotonic()
    history = []
    status = "LIMIT"
    for _ in range(slots):
        candidates = adapter.generate(deepcopy(history), adaptive)
        if not candidates:
            status = "EXHAUSTED"
            break
        choice = adapter.select(candidates, deepcopy(history)) if adaptive else candidates[0]
        if choice not in candidates:
            raise ValueError
        remaining = seconds - (monotonic() - start)
        if remaining <= 0:
            status = "TIMEOUT"
            break
        tick = monotonic()
        try:
            result = adapter.check(choice, remaining)
        except TimeoutError:
            result = dict(state="UNKNOWN", reason="TIMEOUT")
        elapsed = monotonic() - tick
        if monotonic() - start > seconds:
            result = dict(state="UNKNOWN", reason="TIMEOUT")
        history.append(
            dict(generated=candidates, selected=choice, observation=result, seconds=elapsed)
        )
        if result["state"] == "UNKNOWN" or result.get("terminal"):
            status = result.get("reason", result["state"])
            break
    if status != "TIMEOUT" and monotonic() - start > seconds:
        status = "TIMEOUT"
    final = adapter.finish(deepcopy(history), status)
    wall = monotonic() - start
    if status != "TIMEOUT" and wall > seconds:
        status = "TIMEOUT"
        final = dict(outcome="UNKNOWN", reason="FINISH_TIMEOUT", submission=None, proof=None)
        wall = monotonic() - start
    return dict(
        adaptive=adaptive,
        limits=dict(slots=slots, seconds=seconds),
        attempts=len(history),
        wall=wall,
        status=status,
        history=history,
        final=final,
        authority="ADVISORY_ONLY",
        can_release=False,
        can_execute=False,
        can_clear_soul=False,
        seal=digest(final),
    )
