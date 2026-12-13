"""Unit-cost local game adapter. Replan from the current observable frame."""

from copy import deepcopy

from .diagnose.actions import propose
from .specialist import digest


class Game:
    def __init__(self, start, moves, step):
        self.frame = deepcopy(start)
        self.moves = deepcopy(moves)
        self.step = step
        self.visited = {digest(start)}
        self.initial = start["levels"]

    def generate(self, history, adaptive):
        if self.frame["state"] not in ("ACTIVE", "NOT_FINISHED"):
            return []
        if not adaptive:
            return self.moves[len(history) :]
        packet = dict(
            frame=self.frame,
            remaining_budget=1,
            rules={},
            excluded=[r["selected"] for r in history],
        )
        result = propose(packet)
        return [result["choice"]["point"]] if result["choice"] else []

    def select(self, candidates, history):
        return candidates[0]

    def check(self, choice, remaining):
        before = digest(self.frame)
        frame = deepcopy(self.step(*choice))
        after = digest(frame)
        reason = (
            "LEVEL_ADVANCED"
            if frame["levels"] > self.initial
            else "NO_VISIBLE_CHANGE"
            if before == after
            else "VISIBLE_CYCLE"
            if after in self.visited
            else "CHANGED"
        )
        self.visited.add(after)
        self.frame = frame
        return dict(
            state="OBSERVED",
            before=before,
            after=after,
            reason=reason,
            terminal=reason != "CHANGED",
            levels=frame["levels"],
            hidden_state="UNKNOWN",
        )

    def finish(self, history, status):
        return dict(
            levels=self.frame["levels"] - self.initial, actions=len(history), hidden_state="UNKNOWN"
        )
