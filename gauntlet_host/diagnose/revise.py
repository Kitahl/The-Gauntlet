"""Generate minimal compound failures under an explicit binary fault model."""

from itertools import combinations

from .contrast_plan import MEASURED, _id, plan


def revise(params, model, *, audit=False):
    # Positive probe means at least one listed component has failed.
    if set(model) != {"components", "detects"}:
        raise ValueError
    parts = model["components"]
    probes = params["probes"]
    if (
        not isinstance(parts, list)
        or not 1 <= len(parts) <= 10
        or len(set(map(_id, parts))) != len(parts)
    ):
        raise ValueError
    detects = model["detects"]
    if set(detects) != {p["id"] for p in probes} or any(
        not isinstance(v, list) or not set(v) <= set(parts) for v in detects.values()
    ):
        raise ValueError
    observed = {o["id"]: o["outcome"] for o in params["observations"] if o["outcome"] in MEASURED}

    def prediction(parts, key):
        return "MET" if parts.intersection(detects[key]) else "NOT_MET"

    candidates = {}
    for n in range(len(parts) + 1):
        for combo in combinations(sorted(parts), n):
            group = set(combo)
            if any(set(v) <= group for v in candidates.values()):
                continue
            if all(prediction(group, key) == out for key, out in observed.items()):
                candidates[f"candidate{len(candidates)}"] = combo
                if len(candidates) > 16:
                    return dict(status="SEARCH_BOUND", unexplained=observed, next_probe=None)
    result = dict(status="UNRESOLVED", proposed=candidates, unexplained=observed, next_probe=None)
    if len(candidates) >= 2:
        fresh = [
            dict(p, predictions={k: prediction(set(v), p["id"]) for k, v in candidates.items()})
            for p in probes
        ]
        proposal = plan(dict(params, hypotheses=list(candidates), probes=fresh), audit=audit)
        if audit:
            result["choices"] = proposal["choices"]
        winner = proposal["next_probe"]
        if winner:
            result.update(
                status="PROPOSED",
                next_probe=winner,
                predictions=next(p["predictions"] for p in fresh if p["id"] == winner["id"]),
            )
    return result
