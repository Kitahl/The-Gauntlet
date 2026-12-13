"""Opt-in grid experiments. Only the embedding host can dispatch a selected point."""

from copy import deepcopy
from itertools import combinations
from pathlib import Path

from gauntlet_host.specialist import digest

from .contrast_plan import _id, plan
from .progress import Progress


def _components(frame):
    if not isinstance(frame, dict) or set(frame) != {"grid", "levels", "state"}:
        raise ValueError("need visible state")
    grid = frame["grid"]
    if (
        type(frame["levels"]) is not int
        or frame["levels"] < 0
        or frame["state"] not in ("ACTIVE", "NOT_FINISHED", "WIN", "GAME_OVER")
        or not isinstance(grid, list)
        or not 1 <= len(grid) <= 96
        or any(
            not isinstance(r, str)
            or not 1 <= len(r) <= 96
            or len(r) != len(grid[0])
            or not r.isascii()
            or not r.isalnum()
            for r in grid
        )
    ):
        raise ValueError("invalid grid")
    width, height = len(grid[0]), len(grid)
    seen = set()
    regions = []
    for y, line in enumerate(grid):
        for x, color in enumerate(line):
            if (x, y) in seen:
                continue
            cells = [(x, y)]
            seen.add((x, y))
            for u, v in cells:
                for a, b in ((u - 1, v), (u + 1, v), (u, v - 1), (u, v + 1)):
                    if (
                        0 <= a < width
                        and 0 <= b < height
                        and (a, b) not in seen
                        and grid[b][a] == color
                    ):
                        seen.add((a, b))
                        cells.append((a, b))
            n = len(cells)
            sx = sum(u for u, v in cells)
            sy = sum(v for u, v in cells)
            # Pick an actual interior pixel even for a hollow or concave object.
            cx, cy = min(
                cells, key=lambda p: ((p[0] * n - sx) ** 2 + (p[1] * n - sy) ** 2, p[1], p[0])
            )
            edge = any(a in (0, width - 1) or b in (0, height - 1) for a, b in cells)
            regions.append(dict(x=cx, y=cy, color=color, size=n, edge=edge))
    return regions


def _validate(rules):
    if not isinstance(rules, dict) or len(rules) > 16:
        raise ValueError
    for name, rule in rules.items():
        _id(name)
        if rule is None:
            continue
        if (
            not isinstance(rule, dict)
            or not rule
            or set(rule) - {"color", "size", "edge", "x", "y"}
        ):
            raise ValueError
        for k, v in rule.items():
            if k == "color":
                if not isinstance(v, str) or len(v) != 1 or not v.isascii() or not v.isalnum():
                    raise ValueError
            elif k == "edge":
                if type(v) is not bool:
                    raise ValueError
            elif not (
                isinstance(v, list)
                and len(v) == 2
                and all(type(i) is int for i in v)
                and 0 <= v[0] <= v[1] <= 9216
            ):
                raise ValueError


def _predict(rule, region):
    if rule is None:
        return "UNKNOWN"
    for k, v in rule.items():
        if not (region[k] == v if k in ("edge", "color") else v[0] <= region[k] <= v[1]):
            return "NOT_MET"
    return "MET"


def propose(spec):
    """Rules predict a level increase iff the candidate has all specified properties."""
    if not isinstance(spec, dict) or set(spec) != {
        "frame",
        "rules",
        "excluded",
        "remaining_budget",
    }:
        raise ValueError
    frame, rules = spec["frame"], spec["rules"]
    regions = _components(frame)
    _validate(rules)
    budget = spec["remaining_budget"]
    excluded = spec["excluded"]
    if (
        type(budget) is not int
        or not 0 <= budget <= 64
        or not isinstance(excluded, list)
        or len(excluded) > 128
        or any(
            not isinstance(p, list)
            or len(p) != 2
            or any(type(i) is not int or not 0 <= i < 96 for i in p)
            for p in excluded
        )
    ):
        raise ValueError
    out = dict(
        status="NO_ACTION",
        choice=None,
        revision=digest(spec),
        region_count=len(regions),
        implementation=digest(Path(__file__).read_text(encoding="utf8")),
    )
    if frame["state"] in {"WIN", "GAME_OVER"} or not budget:
        return dict(out, status="TERMINAL" if budget else "BUDGET")
    blocked = set(map(tuple, excluded))
    pairs = list(combinations(sorted(rules), 2))
    choices = []
    for r in regions:
        if (r["x"], r["y"]) in blocked:
            continue
        predictions = {h: _predict(v, r) for h, v in rules.items()}
        values = list(predictions.values())
        cuts = values.count("MET") * values.count("NOT_MET")
        # Prefer a discriminating probe, then a positive prediction, then novel interior objects.
        score = (
            -cuts,
            -sum(v == "MET" for v in predictions.values()),
            r["edge"],
            -r["size"],
            r["y"],
            r["x"],
        )
        if (
            not cuts
            and "MET" not in predictions.values()
            and r["size"] * 2 > len(frame["grid"]) * len(frame["grid"][0])
        ):
            continue
        choices.append(
            (
                score,
                dict(
                    point=[r["x"], r["y"]],
                    region=r,
                    cost=1,
                    predictions=predictions,
                    separated_pairs=cuts,
                    target="LEVEL_ADVANCE",
                ),
            )
        )
    if not choices:
        return out
    choices.sort(key=lambda p: p[0])
    tied = sum(s[:2] == choices[0][0][:2] for s, _ in choices)
    winner = choices[0][1]
    kind = (
        "DISCRIMINATE"
        if winner["separated_pairs"]
        else "TEST_SUPPORT"
        if "MET" in winner["predictions"].values()
        else "EXPLORE"
    )
    missing = [
        list(p)
        for p in pairs
        if not any({c["predictions"][k] for k in p} == {"MET", "NOT_MET"} for _, c in choices)
    ]
    winner.update(kind=kind, request=digest([out["revision"], winner]))
    return dict(
        out,
        status="PROPOSED",
        choice=winner,
        tied=tied,
        need_distinction=missing[0] if missing else None,
    )


def run_actions(spec, observe, *, steps):
    """Host-only, unit-cost observations. No text commands, retries or implicit calls."""
    if type(steps) is not int or not 0 <= steps <= 64:
        raise ValueError
    current = deepcopy(spec)
    propose(current)
    guard = Progress(digest(current["frame"]))
    history = []
    reason = "STEP_BOUND"
    for _ in range(steps):
        proposal = propose(current)
        choice = proposal["choice"]
        if choice is None:
            reason = proposal["status"]
            break
        point = choice["point"]
        if guard.blocked(tuple(point)):
            reason = "NO_VISIBLE_CHANGE"
            break
        before = current["frame"]
        current["remaining_budget"] -= 1
        row = dict(
            proposal=proposal,
            cost=1,
            before=digest(before),
            survivors_before=sorted(current["rules"]),
        )
        history.append(row)
        try:
            after = deepcopy(observe(*point))
            _components(after)
            if after["levels"] < before["levels"]:
                raise ValueError
        except Exception as exc:
            row.update(
                outcome="TIMEOUT" if isinstance(exc, TimeoutError) else "ERROR",
                progress="UNKNOWN",
                after=None,
            )
            reason = "OBSERVATION_UNKNOWN"
            break
        flag = guard.update(tuple(point), digest(after))
        reading = "MET" if after["levels"] > before["levels"] else "NOT_MET"
        row.update(progress=flag, after=digest(after), outcome=reading)
        # The explicit level predicate, never an unchanged frame, supplies evidence.
        predictions = choice["predictions"]
        if len(predictions) >= 2 and choice["separated_pairs"]:
            params = dict(
                hypotheses=sorted(predictions),
                probes=[dict(id="point", cost=1, applicable=True, predictions=predictions)],
                observations=[dict(id="point", outcome=reading)],
                remaining_budget=current["remaining_budget"],
            )
            keep = plan(params)["surviving_hypotheses"]
        else:
            keep = [k for k, v in predictions.items() if v in (reading, "UNKNOWN")]
        current["rules"] = {k: current["rules"][k] for k in keep}
        row["survivors_after"] = sorted(keep)
        current["frame"] = after
        if reading == "MET":
            reason = "LEVEL_ADVANCED"
            break
        if after["state"] in ("WIN", "GAME_OVER"):
            reason = "TERMINAL"
            break
        if flag == "NO_VISIBLE_CHANGE":
            reason = "NO_VISIBLE_CHANGE"
            break
        if predictions and not keep:
            reason = "MODEL_MISSPECIFIED"
            break
        if len(current["excluded"]) >= 128:
            reason = "HISTORY_BOUND"
            break
        current["excluded"].append(point)
    return dict(
        status=reason,
        history=history,
        remaining=current["remaining_budget"],
        surviving=sorted(current["rules"]),
        authority="ADVISORY_ONLY",
        can_execute=False,
        can_release=False,
        can_clear_soul=False,
    )


def from_feedback(packet, frame, rules, excluded):
    """Bind the next experiment to the actual state and remaining hypothesis IDs."""
    from .feedback import feedback

    report = feedback(packet)
    spec = packet["feedback"]
    last = spec["events"][-1]["after"] if spec["events"] else spec["initial"]
    if (
        digest(frame) != last
        or not report["surviving_hypotheses"]
        or set(rules) != set(report["surviving_hypotheses"])
    ):
        raise ValueError("state or hypothesis mismatch")
    return dict(
        frame=deepcopy(frame),
        rules=deepcopy(rules),
        excluded=deepcopy(excluded),
        remaining_budget=report["remaining_budget"],
    )
