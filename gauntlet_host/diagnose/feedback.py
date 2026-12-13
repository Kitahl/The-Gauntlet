"""Bounded, host-observed discrimination. No candidate-supplied executable tests."""

import re
from copy import deepcopy
from fractions import Fraction
from itertools import combinations

from gauntlet_host.specialist import digest

from .contrast_plan import MEASURED, NO_SIGNAL, _id, plan
from .progress import Progress


def _ref(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("invalid observation reference")
    return value


def _number(value):
    return type(value) is int and abs(value) <= 10**9


def _generate(params, features):
    """Synthesize binary questions only at boundaries between declared predictions."""
    if not isinstance(features, list) or len(features) > 4:
        raise ValueError
    names = set()
    generated = {}
    for f in features:
        if not isinstance(f, dict) or set(f) != {"id", "cost", "values"}:
            raise ValueError
        label = _id(f["id"])
        vals = f["values"]
        if (
            label in names
            or type(f["cost"]) is not int
            or not 1 <= f["cost"] <= 100000
            or not isinstance(vals, dict)
            or set(vals) != set(params["hypotheses"])
            or any(x is not None and not _number(x) for x in vals.values())
        ):
            raise ValueError
        names.add(label)
        for threshold in sorted({x for x in vals.values() if x is not None})[1:]:
            test = dict(feature=label, at_least=threshold)
            key = "cut." + digest(test)[:32]
            predictions = {
                h: "UNKNOWN" if v is None else "MET" if v >= threshold else "NOT_MET"
                for h, v in vals.items()
            }
            generated[key] = (
                dict(id=key, cost=f["cost"], predictions=predictions, applicable=True),
                test,
            )
    return generated


def _rank(params, generated, used, guard, actions):
    def blocked(p):
        return guard.blocked(actions[p["id"]])

    current = dict(
        params,
        probes=[
            dict(p, applicable=False) if blocked(p) and p["id"] not in used else p
            for p in params["probes"]
        ],
    )
    base = plan(current, audit=True)
    first = base["next_probe"]
    n = len(base["surviving_hypotheses"])

    def score(choice):
        return Fraction(choice["separated_pairs"], choice["cost"])

    tied = (
        first
        and sum(Fraction(*p["ratio"]) == score(first) for p in base["choices"] if not p["skip"]) > 1
    )
    trigger = (
        "STOP"
        if n < 2
        else "NO_SPLIT"
        if not first
        else "TIE"
        if tied
        else "WEAK"
        if first["separated_pairs"] < n * n // 4
        else "NONE"
    )
    winner = first
    candidates = []
    if trigger not in ("NONE", "STOP") and len(params["probes"]) < 64:
        for key, (probe, test) in sorted(generated.items()):
            if key in used or blocked(probe) or probe["cost"] > params["remaining_budget"]:
                continue
            predictions = [probe["predictions"][h] for h in base["surviving_hypotheses"]]
            pairs = predictions.count("MET") * predictions.count("NOT_MET")
            if not pairs:
                continue
            choice = dict(id=key, cost=probe["cost"], separated_pairs=pairs, test=test)
            candidates.append(choice)
            if (
                not winner
                or score(choice) > score(winner)
                or (score(choice) == score(winner) and choice["cost"] < winner["cost"])
            ):
                winner = choice
    base.update(trigger=trigger, baseline=first, alternatives=candidates, next_probe=winner)
    if winner:
        base["status"] = "RECOMMEND_PROBE"
    base["choices"].extend(
        dict(id=c["id"], cost=c["cost"], ratio=[c["separated_pairs"], c["cost"]], skip=None)
        for c in candidates
    )
    # A tie may just be two descriptions of the same partition. Ask for
    # a missing distinction instead of pretending another sensor exists.
    offered = {c["id"] for c in base["choices"] if not c["skip"]}
    predictions = [p["predictions"] for p in current["probes"] if p["id"] in offered]
    predictions.extend(generated[c["id"]][0]["predictions"] for c in candidates)
    base["uncovered_pairs"] = [
        [a, b]
        for a, b in combinations(base["surviving_hypotheses"], 2)
        if not any({p[a], p[b]} == MEASURED for p in predictions)
    ]
    return base


def feedback(packet):
    """Replay only a contiguous chain of host-reported observations for this input."""
    if set(packet) != {"contrast_plan", "feedback"}:
        raise ValueError
    params = deepcopy(packet["contrast_plan"])
    plan(params)
    spec = packet["feedback"]
    if (
        not isinstance(spec, dict)
        or set(spec) != {"features", "initial", "events", "actions"}
        or not isinstance(spec["events"], list)
        or len(spec["events"]) > 64
    ):
        raise ValueError
    initial = _ref(spec["initial"])
    actions = deepcopy(spec["actions"])
    original = {p["id"]: p for p in params["probes"]}
    if not isinstance(actions, dict) or set(actions) != set(original):
        raise ValueError
    for key in original:
        if key.startswith("cut."):
            raise ValueError
        _id(actions[key])
    generated = _generate(params, spec["features"])
    for key, (_, test) in generated.items():
        actions[key] = test["feature"]
    revision = digest([params, dict(spec, events=[])])
    guard = Progress(initial)
    history = []
    used = {o["id"] for o in params["observations"]}
    costs = {k: p["cost"] for k, p in original.items()}
    for i in range(len(spec["events"]) + 1):
        result = _rank(params, generated, used, guard, actions)
        choice = result["next_probe"]
        if len(params["observations"]) >= 64 and choice:
            result.update(status="SEARCH_BOUND", next_probe=None)
            choice = None
        if guard.state is None:
            result.update(status="OBSERVATION_UNKNOWN", next_probe=None)
            choice = None
        if choice:
            key = choice["id"]
            choice = dict(
                choice, action=actions[key], request=digest([revision, choice, guard.state])
            )
            result["next_probe"] = choice
        if i == len(spec["events"]):
            break
        e = spec["events"][i]
        if (
            not choice
            or not isinstance(e, dict)
            or set(e) != {"request", "reading", "after", "reference"}
            or e["request"] != choice["request"]
        ):
            raise ValueError("stale or unsolicited observation")
        reading = e["reading"]
        reference = _ref(e["reference"])
        after = _ref(e["after"]) if e["after"] is not None else None
        if reference != digest([choice["request"], reading, after]):
            raise ValueError("observation digest mismatch")
        if key in generated:
            probe, test = generated[key]
            params["probes"].append(probe)
            costs[key] = probe["cost"]
            if _number(reading):
                outcome = "MET" if reading >= test["at_least"] else "NOT_MET"
            elif isinstance(reading, str) and reading in NO_SIGNAL:
                outcome = reading
            else:
                raise ValueError("numeric reading required")
        elif isinstance(reading, str) and reading in MEASURED | NO_SIGNAL:
            outcome = reading
        else:
            raise ValueError
        if after is None and outcome in MEASURED:
            raise ValueError
        before = guard.state
        progress = guard.update(actions[key], after)
        used.add(key)
        params["remaining_budget"] -= costs[key]
        params["observations"].append(dict(id=key, outcome=outcome))
        revision = digest([revision, e])
        history.append(
            dict(
                id=key,
                cost=costs[key],
                outcome=outcome,
                progress=progress,
                before=before,
                after=after,
                reference=reference,
                survivors_before=result["surviving_hypotheses"],
                survivors_after=plan(params)["surviving_hypotheses"],
            )
        )
    result.update(
        observations=params["observations"],
        remaining_budget=params["remaining_budget"],
        spent=sum(costs[k] for k in used),
        history=history,
        stalled=sorted(guard.stalled),
        need_distinction=result["uncovered_pairs"][0]
        if result["uncovered_pairs"]
        and guard.state is not None
        and params["remaining_budget"] > 0
        and result["trigger"] in {"TIE", "WEAK", "NO_SPLIT"}
        else None,
        revision=revision,
    )
    return result


def run_observed(packet, initial, observe, *, steps):
    """Call a host-owned sensor one test at a time. No shell, imports, or model routing."""
    if type(steps) is not int or not 0 <= steps <= 64:
        raise ValueError
    packet = deepcopy(packet)
    events = packet["feedback"]["events"]
    if initial is None or events or digest(initial) != packet["feedback"]["initial"]:
        raise ValueError("fresh state required")
    result = feedback(packet)
    for _ in range(steps):
        choice = result["next_probe"]
        if not choice:
            break
        try:
            reading, state = observe(deepcopy(choice))
            ref = digest(state) if state is not None else None
            if not (
                isinstance(reading, str)
                and reading in NO_SIGNAL
                or ref
                and (
                    _number(reading)
                    if "test" in choice
                    else isinstance(reading, str) and reading in MEASURED
                )
            ):
                reading = "NOT_MEASURED"
        except TimeoutError:
            reading, ref = "TIMEOUT", None
        except Exception:
            reading, ref = "ERROR", None
        events.append(
            dict(
                request=choice["request"],
                reading=reading,
                after=ref,
                reference=digest([choice["request"], reading, ref]),
            )
        )
        result = feedback(packet)
    return packet, result
