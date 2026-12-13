"""Induce relations on directed grid lines, then lower them to the existing VM.

All synthesis operates on demonstrations. The compiled program reconstructs
its own coordinate frame, groups and measurements from the new input.
"""

from collections import Counter
from itertools import product
from time import monotonic


def lines(grid, side):
    rows = grid if side < 2 else list(zip(*grid))
    return list(zip(*(rows[::-1] if side % 2 else rows)))


def table(grid, background, relation):
    """Pick the frame with the largest set of bound objects."""
    best = []
    for side in range(4):
        records = []
        for j, line in enumerate(lines(grid, side)):
            c = line[0]
            if c == background:
                continue
            hits = [i for i, v in enumerate(line) if i and v == c]
            if not hits:
                continue
            span = hits[0]
            if relation == "interval":
                if span < 2 or background in line[1:span]:
                    continue
            elif any(v != background for v in line[1:span]):
                continue
            records.append((j, c, span))
        if len(records) > len(best):
            best = records
            frame = side
    if best:
        return frame, best
    return None, []


def observations(example, relation):
    grid = example["x"]
    bg = Counter("".join(grid)).most_common(1)[0][0]
    side, records = table(grid, bg, relation)
    if not records:
        return None
    before, after = (lines(example[k], side) for k in ("x", "y"))
    changed = {i for i, (u, v) in enumerate(zip(before, after)) if u != v}
    if not changed or not changed <= {j for j, _, _ in records}:
        return None
    keys = {}
    for line in before:
        c = line[-1]
        if c != bg:
            length = next((t for t, v in enumerate(reversed(line)) if v != c), len(line))
            keys.setdefault(c, []).append(length)
    rows = []
    for j, c, span in records:
        u, v = before[j], after[j]
        group = [b for b in records if b[1] == c]
        measures = keys.get(c, [])
        features = dict(
            length=span - 1,
            position=j + 1,
            short=1 + sum(b[2] < span for b in group),
            long=1 + sum(b[2] > span for b in group),
            left=1 + sum(b[0] < j for b in group),
            right=1 + sum(b[0] > j for b in group),
        )
        targets = dict(
            unit=1,
            count=len(measures),
            extent=max(measures, default=0),
            total=sum(measures),
            size=len(group),
        )
        rows.append((features, targets, j in changed, u, v, span, bg))
    return rows


def infer(rows, relation):
    """Intersect feature constraints on changed AND unchanged objects."""
    choices = [
        (k, t)
        for k, t in product(rows[0][0], rows[0][1])
        if all((f[k] == g[t]) == changed for f, g, changed, *_ in rows)
    ]
    if all(row[2] for row in rows):
        choices = [("all", "unit")]
    for k, t in choices:
        for paint, stop in product(("anchor", "marker"), ("marker", "edge", "aligned")):
            if relation == "interval" and stop != "marker":
                continue
            for _, _, changed, u, v, span, bg in rows:
                if not changed:
                    continue
                limit = next(
                    (
                        i
                        for i in range(span + 1, len(u))
                        if u[i] != bg and (stop != "aligned" or i % span == 0)
                    ),
                    len(u),
                )
                color = u[limit] if limit < len(u) else u[0]
                indices = (
                    range(1, span)
                    if relation == "interval"
                    else range(0, limit if stop != "edge" else len(u), span)
                )
                if any(
                    v[i] != ((u[0] if paint == "anchor" else color) if i in indices else u[i])
                    for i in range(len(u))
                ):
                    break
            else:
                yield dict(
                    kind="relation", relation=relation, feature=k, target=t, paint=paint, stop=stop
                )


def compile_rule(rule):
    """Emit only fixed language fragments. No row or demonstration constants."""
    interval = rule["relation"] == "interval"
    predicate = "v==bg" if interval else "v!=bg"
    measure = dict(length="span-1", position="j+1", all="1").get(rule["feature"], "rank")
    compare = dict(short="sizes[k]<span", long="sizes[k]>span", left="k<j", right="k>j").get(
        rule["feature"], "0"
    )
    target = dict(unit="1", size="size", count="count[c]", extent="extent[c]", total="total[c]")[
        rule["target"]
    ]
    indices = "1,span" if interval else ("0,limit,span" if rule["stop"] != "edge" else "0,n,span")
    paint = "c" if rule["paint"] == "anchor" else "color"
    return f"""def read(x,s,i,j):
    if s==0:
        return x[i][j]
    if s==1:
        return x[len(x)-1-i][j]
    if s==2:
        return x[j][i]
    return x[j][len(x[0])-1-i]

def solve(x):
    a=clone(x)
    freq=array(10,0)
    for i in range(len(x)):
        for j in range(len(x[0])):
            v=x[i][j]
            freq[v]=freq[v]+1
    bg=x[0][0]
    for i in range(len(x)):
        for j in range(len(x[0])):
            v=x[i][j]
            if freq[v]>freq[bg]:
                bg=v
    best=0
    side=0
    for step in range(5):
        s=step
        if step==4:
            s=side
        n=len(x)
        m=len(x[0])
        if s>=2:
            n=len(x[0])
            m=len(x)
        sizes=array(m,0)
        hits=0
        for j in range(m):
            c=read(x,s,0,j)
            active=c!=bg
            for i in range(1,n):
                if active:
                    v=read(x,s,i,j)
                    if v==c:
                        active=0
                        if i>={2 if interval else 1}:
                            sizes[j]=i
                            hits=hits+1
                    else:
                        if {predicate}:
                            active=0
        if hits>best:
            best=hits
            side=s
    if best==0:
        return 0
    extent=array(10,0)
    count=array(10,0)
    total=array(10,0)
    for j in range(m):
        c=read(x,s,n-1,j)
        if c!=bg:
            length=0
            for i in range(n):
                if i==length and read(x,s,n-1-i,j)==c:
                    length=length+1
            extent[c]=max(extent[c],length)
            total[c]=total[c]+length
            count[c]=count[c]+1
    for j in range(m):
        span=sizes[j]
        if span>0:
            c=read(x,s,0,j)
            rank=1
            size=0
            for k in range(m):
                if sizes[k]>0 and read(x,s,0,k)==c:
                    size=size+1
                    if {compare}:
                        rank=rank+1
            if {measure}=={target}:
                limit=n
                color=c
                for i in range(span+1,n):
                    v=read(x,s,i,j)
                    if limit==n and v!=bg{" and i%span==0" if rule["stop"] == "aligned" else ""}:
                        limit=i
                        color=v
                for i in range({indices}):
                    if s==0:
                        a[i][j]={paint}
                    if s==1:
                        a[n-1-i][j]={paint}
                    if s==2:
                        a[j][i]={paint}
                    if s==3:
                        a[j][n-1-i]={paint}
    return a"""


def synthesize(examples, deadline):
    if any(len(e["x"]) != len(e["y"]) or len(e["x"][0]) != len(e["y"][0]) for e in examples):
        return
    for relation in ("interval", "period"):
        rows = []
        for example in examples:
            if monotonic() >= deadline:
                raise TimeoutError
            batch = observations(example, relation)
            if not batch:
                break
            rows.extend(batch)
        else:
            for rule in infer(rows, relation):
                if monotonic() >= deadline:
                    raise TimeoutError
                yield compile_rule(rule), rule
