"""Run-local progress on task-visible snapshots. Never use timing or spend as state."""

from copy import deepcopy

from gauntlet_host.specialist import digest


class Progress:
    """A repeated no-op is a reason to reconsider, never a logical refutation."""

    def __init__(self, state):
        self.state = state
        self.stalled = set()

    def blocked(self, action):
        return action in self.stalled

    def update(self, action, after):
        if after is None or self.state is None:
            self.stalled.clear()
            flag = "UNKNOWN"
        elif self.state == after:
            self.stalled.add(action)
            flag = "NO_VISIBLE_CHANGE"
        else:
            self.stalled.clear()
            flag = "CHANGED"
        self.state = after
        return flag


def guarded_batch(actions, initial, observe, *, budget, replan=None):
    """Host adapter for already authorized unit-cost operations, never an RPC.

    observe(action) returns only the next comparable task state. The optional
    policy sees every transition and replaces the unused tail (empty = stop).
    """
    if type(budget) is not int or not 0 <= budget <= 64 or initial is None:
        raise ValueError
    state = deepcopy(initial)
    guard = Progress(digest(state))
    steps = []

    def queue(seq):
        if not isinstance(seq, list) or len(seq) > 64:
            raise ValueError
        return deepcopy(seq)

    pending = queue(actions)
    reason = "COMPLETE"
    while pending:
        action = pending.pop(0)
        key = digest(action)
        if guard.blocked(key):
            reason = "REPLAN_NO_PROGRESS"
            break
        if not budget:
            reason = "BUDGET"
            break
        budget -= 1
        before = guard.state
        try:
            after = deepcopy(observe(deepcopy(action)))
            ref = digest(after) if after is not None else None
        except Exception:
            after = ref = None
        flag = guard.update(key, ref)
        row = dict(action=key, before=before, after=ref, progress=flag, cost=1)
        steps.append(row)
        if flag == "UNKNOWN":
            reason = "OBSERVATION_UNKNOWN"
            break
        if replan is not None:
            pending = queue(replan(deepcopy(row), state, deepcopy(after), budget))
        state = after
    return dict(status=reason, steps=steps, remaining=budget, authority="ADVISORY_ONLY")
