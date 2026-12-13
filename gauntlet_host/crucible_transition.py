"""Replay a recorded trajectory before proposing one action in a finite vector world."""

from collections import deque
from time import monotonic

from .crucible_vm import Program, require
from .crucible_writer import Writer, values
from .specialist import digest


class Transition(Writer):
    def __init__(self, p, seconds):
        require(
            set(p) - {"programs"}
            == {"domain", "writer", "states", "actions", "moves", "goal", "depth"}
        )
        states, actions = p["states"], p["actions"]
        require(
            type(states) is list
            and type(actions) is list
            and 1 <= len(actions) <= 32
            and len(states) == len(actions) + 1
        )
        self.moves = values(p["moves"])
        require(type(self.moves) is list and 1 <= len(set(self.moves)) == len(self.moves) <= 12)
        require(all(type(a) is int and a in self.moves for a in actions))
        self.goal = values(p["goal"])
        require(type(self.goal) is list and 1 <= len(self.goal) <= 12)
        require(all(type(values(s)) is list and len(s) == len(self.goal) for s in states))
        self.depth = p["depth"]
        require(type(self.depth) is int and 1 <= self.depth <= 8)
        self.current = states[-1]
        self.history_digest = digest([states, actions])
        packet = dict(
            p,
            examples=[dict(x=s + [a], y=t) for s, a, t in zip(states, actions, states[1:])],
            query=self.current + [self.moves[0]],
        )
        super().__init__(packet, seconds)

    def check(self, rule, remaining):
        obs = super().check(rule, remaining)
        if obs["prediction"] is None:
            return obs
        obs["prediction"] = None
        obs["history_digest"] = self.history_digest
        model = Program(obs["source"])
        queue = deque([(self.current, [])])
        seen = {tuple(self.current)}
        obs["simulations"] = 0
        deadline = min(self.deadline, monotonic() + remaining)
        while queue:
            state, path = queue.popleft()
            if state == self.goal:
                obs["prediction"] = path
                return obs
            if len(path) >= self.depth:
                continue
            for move in self.moves:
                if obs["simulations"] >= 256:
                    obs["unresolved"] = "simulation limit"
                    return obs
                obs["simulations"] += 1
                try:
                    future = values(model.run(state + [move], deadline, limit=12000))
                    require(type(future) is list and len(future) == len(self.goal))
                except (ValueError, ArithmeticError, RecursionError, TypeError) as exc:
                    obs["unresolved"] = str(exc)
                    return obs
                finally:
                    obs["steps"] += 12000 - model.left
                if tuple(future) not in seen:
                    seen.add(tuple(future))
                    queue.append((future, path + [move]))
        obs["unresolved"] = "no plan in horizon"
        return obs

    def finish(self, history, status):
        result = super().finish(history, status)
        plans = result["candidates"]
        incomplete = any(
            "unresolved" in r["observation"] or "failure" in r["observation"] for r in history
        )
        first = {p[0] for p in plans if p}
        result.update(
            submission=None,
            history_digest=self.history_digest,
            predicted_plans=plans,
            real_progress="UNKNOWN",
            actions_executed=0,
            next_move=next(iter(first))
            if len(first) == 1 and not incomplete and not self.pending and status != "TIMEOUT"
            else None,
        )
        return result
