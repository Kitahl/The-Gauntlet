"""Bounded MCR-style next observation. Advisory, no execution authority."""

import itertools
import re
from fractions import Fraction

KEY = re.compile(r"[A-Za-z0-9_.-]{1,64}", re.ASCII)
MEASURED = {"MET", "NOT_MET"}
NO_SIGNAL = {"TIMEOUT", "ERROR", "NOT_MEASURED"}


def _id(x):
    if not isinstance(x, str) or not KEY.fullmatch(x):
        raise ValueError("INVALID_ID")
    return x


def plan(packet, *, audit=False):
    if not isinstance(packet, dict) or set(packet) != {
        "hypotheses",
        "probes",
        "observations",
        "remaining_budget",
    }:
        raise ValueError("INVALID_CONTRAST_PACKET")
    hs = packet["hypotheses"]
    ps = packet["probes"]
    obs = packet["observations"]
    budget = packet["remaining_budget"]
    if not isinstance(hs, list) or not 2 <= len(hs) <= 16 or len(set(map(_id, hs))) != len(hs):
        raise ValueError("INVALID_HYPOTHESES")
    if (
        not isinstance(ps, list)
        or not 1 <= len(ps) <= 64
        or not isinstance(obs, list)
        or len(obs) > 64
        or type(budget) is not int
        or not 0 <= budget <= 100000
    ):
        raise ValueError("INVALID_PROBE_BUDGET")
    probes = {}
    for p in ps:
        if not isinstance(p, dict) or set(p) != {"id", "cost", "applicable", "predictions"}:
            raise ValueError("INVALID_PROBE")
        key = _id(p["id"])
        cost = p["cost"]
        predictions = p["predictions"]
        if (
            key in probes
            or type(cost) is not int
            or not 1 <= cost <= 100000
            or type(p["applicable"]) is not bool
        ):
            raise ValueError("INVALID_PROBE")
        if (
            not isinstance(predictions, dict)
            or set(predictions) != set(hs)
            or any(v not in MEASURED | {"UNKNOWN"} for v in predictions.values())
        ):
            raise ValueError("INCOMPLETE_PREDICTIONS")
        probes[key] = p
    surviving = set(hs)
    seen = set()
    receipt = {
        "authority": "PRE_REVIEW_ONLY",
        "selection": "ONE_STEP_MAX_SEPARATED_PAIRS_PER_COST",
        "elimination_receipts": [],
        "unmeasured": [],
    }
    for o in obs:
        if not isinstance(o, dict) or set(o) != {"id", "outcome"}:
            raise ValueError("INVALID_OBSERVATION")
        oid = _id(o["id"])
        s = o["outcome"]
        if (
            oid in seen
            or oid not in probes
            or not probes[oid]["applicable"]
            or s not in MEASURED | NO_SIGNAL
        ):
            raise ValueError("ILLEGAL_OR_DUPLICATE_OBSERVATION")
        seen.add(oid)
        if s not in MEASURED:
            receipt["unmeasured"].append(oid)
            continue
        preds = probes[oid]["predictions"]
        eliminate = sorted(h for h in surviving if preds[h] in MEASURED and preds[h] != s)
        surviving.difference_update(eliminate)
        receipt["elimination_receipts"].append(
            {"id": oid, "observed": s, "contradicted": eliminate}
        )
    receipt["surviving_hypotheses"] = sorted(surviving)
    choices = []
    for key, p in probes.items():
        if key in seen or not p["applicable"] or p["cost"] > budget:
            continue
        preds = p["predictions"]
        pairs = sum(
            {preds[a], preds[b]} == MEASURED for a, b in itertools.combinations(surviving, 2)
        )
        if pairs:
            choices.append((-Fraction(pairs, p["cost"]), p["cost"], key, pairs))
    if audit:
        pairs_by_id = {key: pairs for _, _, key, pairs in choices}
        receipt["choices"] = []
        for key, p in probes.items():
            blocked = (
                "used"
                if key in seen
                else "unavailable"
                if not p["applicable"]
                else "over_budget"
                if p["cost"] > budget
                else None
            )
            pairs = pairs_by_id.get(key, 0)
            receipt["choices"].append(
                dict(
                    id=key,
                    cost=p["cost"],
                    ratio=None if blocked else [pairs, p["cost"]],
                    skip=blocked or ("no_split" if not pairs else None),
                )
            )
    winner = min(choices, default=None)
    receipt["next_probe"] = (
        None
        if winner is None
        else {"id": winner[2], "cost": winner[1], "separated_pairs": winner[3]}
    )
    receipt["status"] = (
        "MODEL_MISSPECIFIED"
        if not surviving
        else "ONE_SURVIVOR_NOT_PROVEN"
        if len(surviving) == 1
        else "RECOMMEND_PROBE"
        if winner
        else "UNRESOLVED"
    )
    return receipt
