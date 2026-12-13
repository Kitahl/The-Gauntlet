"""A small interpreted Python subset for proposed integer algorithms.

No dynamic execution, imports, attributes, host callbacks or access to examples.
All array constructors allocate fresh, rectangular arrays. Indexed writes are
scalar only, so aliasing cannot create cycles or inflate a returned value.
"""

import ast
import operator
from time import monotonic

BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
CMP = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.Gt: operator.gt,
    ast.LtE: operator.le,
    ast.GtE: operator.ge,
}
BUILTINS = {"array", "matrix", "clone", "len", "min", "max", "abs"}
ALLOWED = (
    ast.Module,
    ast.FunctionDef,
    ast.arguments,
    ast.arg,
    ast.Return,
    ast.For,
    ast.If,
    ast.Assign,
    ast.Name,
    ast.Load,
    ast.Store,
    ast.Subscript,
    ast.Call,
    ast.Constant,
    ast.BinOp,
    ast.UnaryOp,
    ast.USub,
    ast.Not,
    ast.Compare,
    ast.BoolOp,
    ast.And,
    ast.Or,
    *BIN,
    *CMP,
)


def require(condition, reason="invalid program"):
    if not condition:
        raise ValueError(reason)


def integer(x):
    require(type(x) is int and abs(x) < 2**53, "integer bound")
    return x


def index(a, i):
    require(type(a) is list and 0 <= integer(i) < len(a), "index outside array")
    return i


class Program:
    def __init__(self, source):
        require(type(source) is str and 0 < len(source) <= 8192)
        require(source.count("\n") <= 512 and len(source) <= 8192)
        tree = ast.parse(source)
        nodes = list(ast.walk(tree))
        require(
            len(nodes) <= 1200 and all(isinstance(n, ALLOWED) for n in nodes), "unsupported syntax"
        )
        self.functions = {}
        for f in tree.body:
            require(
                isinstance(f, ast.FunctionDef)
                and not f.decorator_list
                and not f.returns
                and not getattr(f, "type_params", [])
                and f.name not in BUILTINS | {"range"}
                and f.name not in self.functions
            )
            p = f.args
            require(not (p.vararg or p.kwarg or p.posonlyargs or p.kwonlyargs or p.defaults))
            names = [a.arg for a in p.args]
            require(
                1 <= len(set(names)) == len(names) <= 8 and not any(a.annotation for a in p.args)
            )
            self.functions[f.name] = (names, f.body)
        require("solve" in self.functions and len(self.functions["solve"][0]) == 1)
        for n in nodes:
            if isinstance(n, ast.Constant):
                integer(n.value)
            elif isinstance(n, ast.Call):
                require(
                    isinstance(n.func, ast.Name)
                    and not n.keywords
                    and n.func.id in BUILTINS | {"range"} | self.functions.keys()
                )
            elif isinstance(n, ast.For):
                require(
                    isinstance(n.target, ast.Name)
                    and not n.orelse
                    and isinstance(n.iter, ast.Call)
                    and n.iter.func.id == "range"
                    and 1 <= len(n.iter.args) <= 3
                )
            elif isinstance(n, ast.Assign):
                require(len(n.targets) == 1 and isinstance(n.targets[0], (ast.Name, ast.Subscript)))
            elif isinstance(n, ast.Compare):
                require(len(n.ops) == 1)

    def run(self, x, deadline, limit=350000):
        self.deadline = deadline
        self.left = limit
        self.cells = 32768
        self.depth = 0
        if monotonic() >= deadline:
            raise TimeoutError
        return self.call("solve", [self.copy(x)])

    def tick(self):
        self.left -= 1
        if self.left < 0:
            raise ValueError("step limit")
        if self.left % 256 == 0 and monotonic() >= self.deadline:
            raise TimeoutError

    def reserve(self, n):
        self.cells -= n
        require(self.cells >= 0, "array budget")

    def copy(self, x):
        if type(x) is int:
            return integer(x)
        require(type(x) is list)
        self.reserve(len(x) + 1)
        return [self.copy(v) for v in x]

    def call(self, name, args):
        if name in self.functions:
            names, body = self.functions[name]
            require(len(names) == len(args) and self.depth < 12, "call depth or arity")
            self.depth += 1
            result = self.block(body, dict(zip(names, args)))
            self.depth -= 1
            require(result is not None, "missing return")
            return result
        if name == "len":
            require(len(args) == 1 and type(args[0]) is list)
            return len(args[0])
        if name == "clone":
            require(len(args) == 1)
            return self.copy(args[0])
        args = list(map(integer, args))
        if name == "array" and len(args) == 2:
            n, v = args
            require(1 <= n <= 4096)
            self.reserve(n + 1)
            return [v] * n
        if name == "matrix" and len(args) == 3:
            h, w, v = args
            require(1 <= h <= 96 and 1 <= w <= 96)
            self.reserve(h * (w + 1) + 1)
            return [[v] * w for _ in range(h)]
        if name in ("min", "max") and len(args) >= 2:
            return min(args) if name == "min" else max(args)
        if name == "abs" and len(args) == 1:
            return abs(args[0])
        raise ValueError("unknown function or arity")

    def expr(self, n, env):
        self.tick()
        if isinstance(n, ast.Name):
            require(n.id in env, "undefined variable")
            return env[n.id]
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Subscript):
            a = self.expr(n.value, env)
            return a[index(a, self.expr(n.slice, env))]
        if isinstance(n, ast.Call):
            return self.call(n.func.id, [self.expr(a, env) for a in n.args])
        if isinstance(n, ast.UnaryOp):
            x = integer(self.expr(n.operand, env))
            return -x if isinstance(n.op, ast.USub) else int(not x)
        if isinstance(n, ast.BoolOp):
            for part in n.values:
                x = integer(self.expr(part, env))
                if bool(x) == isinstance(n.op, ast.Or):
                    break
            return x
        if isinstance(n, ast.Compare):
            return int(
                CMP[type(n.ops[0])](
                    integer(self.expr(n.left, env)), integer(self.expr(n.comparators[0], env))
                )
            )
        if isinstance(n, ast.BinOp):
            return integer(
                BIN[type(n.op)](integer(self.expr(n.left, env)), integer(self.expr(n.right, env)))
            )
        raise ValueError("expression")

    def block(self, body, env):
        for n in body:
            self.tick()
            if isinstance(n, ast.Return):
                return self.expr(n.value, env)
            if isinstance(n, ast.Assign):
                x = self.expr(n.value, env)
                t = n.targets[0]
                if isinstance(t, ast.Name):
                    env[t.id] = x
                else:
                    a = self.expr(t.value, env)
                    i = index(a, self.expr(t.slice, env))
                    integer(a[i])
                    a[i] = integer(x)
            elif isinstance(n, ast.If):
                result = self.block(n.body if integer(self.expr(n.test, env)) else n.orelse, env)
                if result is not None:
                    return result
            elif isinstance(n, ast.For):
                for i in range(*(integer(self.expr(v, env)) for v in n.iter.args)):
                    self.tick()
                    env[n.target.id] = i
                    result = self.block(n.body, env)
                    if result is not None:
                        return result
            else:
                raise ValueError("statement")
        return None
