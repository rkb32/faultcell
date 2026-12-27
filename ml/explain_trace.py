"""Non-AI baseline for explain.py: a static backward dependency trace over the obfuscated structured text.

It never executes the code. From the wanted value of the target it walks back through the assignments that
could produce it (textually earlier ones, plus: later assignments to the target must not overwrite it),
AND-ing guards with right-hand sides, OR-ing alternatives, and keeps the smallest set of candidate inputs
that would have to be inverted. FB calls are inlined and FOR loops with constant bounds unrolled.
"""
import itertools
import re

TOKEN = re.compile(r"\s*(:=|<>|<=|>=|\.\.|\d+\.\d+|\d+|[A-Za-z_]\w*|[^\s])")
LEVELS = [("OR",), ("XOR",), ("AND",), ("=", "<>"), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "MOD")]


class Parser:
    def __init__(self, text):
        self.t = TOKEN.findall(text) + ["<eof>"] * 3
        self.i = 0

    def peek(self):
        return self.t[self.i]

    def next(self):
        self.i += 1
        return self.t[self.i - 1]

    def take(self, word):
        if self.peek().upper() == word:
            self.i += 1
            return True
        return False

    def expect(self, word):
        got = self.next()
        if got.upper() != word:
            raise SyntaxError(f"expected {word}, got {got}")

    def expr(self, level=0):
        if level == len(LEVELS):
            return self.unary()
        e = self.expr(level + 1)
        while self.peek().upper() in LEVELS[level]:
            op = self.next().upper()
            e = ("bin", op, e, self.expr(level + 1))
        return e

    def unary(self):
        if self.take("NOT"):
            return ("not", self.unary())
        if self.take("-"):
            return ("bin", "-", ("lit", 0), self.unary())
        if self.take("("):
            e = self.expr()
            self.expect(")")
            return e
        word = self.next()
        if word[0].isdigit():
            return ("lit", float(word) if "." in word else int(word))
        if word.upper() in ("TRUE", "FALSE"):
            return ("lit", word.upper() == "TRUE")
        if self.peek() == "(":
            self.next()
            args = []
            while not self.take(")"):
                args.append(self.expr())
                self.take(",")
            return ("call", word.upper(), args)
        return self.ref(word)

    def ref(self, word):
        parts, index = [word], None
        while True:
            if self.take("."):
                parts.append(self.next())
            elif self.take("["):
                index = self.expr()
                self.expect("]")
            else:
                return ("ref", parts, index)

    def block(self, ends):
        out = []
        while self.peek().upper() not in ends:
            if self.peek() == "<eof>":
                raise SyntaxError("unclosed block")
            if self.take(";"):
                continue
            out.append(self.statement(ends))
        return out

    def statement(self, ends):
        if self.take("IF"):
            arms = []
            while True:
                cond = self.expr()
                self.expect("THEN")
                arms.append((cond, self.block(("ELSIF", "ELSE", "END_IF"))))
                if not self.take("ELSIF"):
                    break
            other = self.block(("END_IF",)) if self.take("ELSE") else []
            self.expect("END_IF")
            return ("if", arms, other)
        if self.take("CASE"):
            selector = self.expr()
            self.expect("OF")
            arms = []
            while not self.take("END_CASE"):
                label = self.expr()
                self.expect(":")
                body = []
                while not (self.peek().upper() == "END_CASE" or self.at_label()):
                    if not self.take(";"):
                        body.append(self.statement(ends))
                arms.append((label, body))
            return ("case", selector, arms)
        if self.take("FOR"):
            var = self.next()
            self.expect(":=")
            first = self.expr()
            self.expect("TO")
            last = self.expr()
            step = self.expr() if self.take("BY") else ("lit", 1)
            self.expect("DO")
            body = self.block(("END_FOR",))
            self.expect("END_FOR")
            return ("for", var, first, last, step, body)
        word = self.next()
        if self.peek() == "(":
            self.next()
            args = []
            while not self.take(")"):
                name = self.next()
                self.expect(":=")
                args.append((name, self.expr()))
                self.take(",")
            return ("fbcall", word, args)
        target = self.ref(word)
        self.expect(":=")
        return ("assign", target, self.expr())

    def at_label(self):
        """A CASE label is `number:` or `Name.Name:`."""
        j = self.i + 1
        while self.t[j] == ".":
            j += 2
        return self.t[j] == ":"


def declarations(body):
    """{name: type} and {name: initial expression} from the VAR sections of one block."""
    types, initial = {}, {}
    for section in re.findall(r"\bVAR(?:_INPUT|_OUTPUT|_GLOBAL)?\b(?:\s+CONSTANT\b)?(.*?)\bEND_VAR\b", body, re.S):
        for names, kind, init in re.findall(r"([\w\s,]+):\s*(ARRAY\s*\[[^\]]*\]\s*OF\s+\w+|\w+)\s*(?::=\s*([^;]+))?;",
                                            section):
            for name in names.replace(",", " ").split():
                types[name] = kind
                if init:
                    initial[name] = Parser(init).expr()
    return types, initial


class Program:
    def __init__(self, source, top):
        self.constants, self.blocks, self.structs = {}, {}, {}
        for name, body in re.findall(r"TYPE\s+(\w+)\s*:\s*\((.*?)\)\s*;", source, re.S):
            for member, value in re.findall(r"(\w+)\s*:=\s*(\d+)", body):
                self.constants[f"{name}.{member}"] = int(value)
        for section in re.findall(r"VAR_GLOBAL\s+CONSTANT(.*?)END_VAR", source, re.S):
            for name, value in re.findall(r"(\w+)\s*:\s*\w+\s*:=\s*([\d.]+)\s*;", section):
                self.constants[name] = float(value) if "." in value else int(value)
        for name, body in re.findall(r"\bFUNCTION_BLOCK\s+(\w+)(.*?)END_FUNCTION_BLOCK", source, re.S):
            sections = list(re.finditer(r"\bEND_VAR\b", body))
            code = body[sections[-1].end():] if sections else body
            types, initial = declarations(body)
            self.blocks[name] = (types, initial, Parser(code).block(("<EOF>",)))
        self.defs = {}  # key -> [(position, guards [(expr, wanted)], rhs, scope)]
        self.initial = {}
        self.alias = {}  # struct or array parameter of an inlined block -> the variable passed in
        self.counter = itertools.count()
        self.walk(self.blocks[top][2], (top, ""), [], {})

    # --- flattening ---
    def key(self, ref, scope, loop):
        _, parts, index = ref
        block, prefix = scope
        head = parts[0]
        name = ".".join(parts)
        if head in self.blocks[block][0]:
            if prefix + head in self.alias:
                name = ".".join([self.alias[prefix + head], *parts[1:]])
            else:
                name = prefix + name
        if index is not None:
            name += f"[{self.constant(index, scope, loop)}]"
        return name

    def constant(self, e, scope, loop):
        if e[0] == "lit":
            return e[1]
        if e[0] == "ref":
            name = ".".join(e[1])
            return loop.get(name, self.constants.get(name))
        if e[0] == "bin" and e[1] == "-":
            return self.constant(e[2], scope, loop) - self.constant(e[3], scope, loop)
        raise SyntaxError("not a constant")

    def bind(self, e, scope, loop):
        """Replace names by global keys or literals."""
        kind = e[0]
        if kind == "lit":
            return e
        if kind == "ref":
            name = ".".join(e[1])
            if name in loop:
                return ("lit", loop[name])
            if name in self.constants:
                return ("lit", self.constants[name])
            return ("var", self.key(e, scope, loop))
        if kind == "not":
            return ("not", self.bind(e[1], scope, loop))
        if kind == "bin":
            return ("bin", e[1], self.bind(e[2], scope, loop), self.bind(e[3], scope, loop))
        return ("call", e[1], [self.bind(a, scope, loop) for a in e[2]])

    def emit(self, key, rhs, guards, scope):
        self.defs.setdefault(key, []).append((next(self.counter), list(guards), rhs))

    def walk(self, body, scope, guards, loop):
        for s in body:
            if s[0] == "assign":
                self.emit(self.key(s[1], scope, loop), self.bind(s[2], scope, loop), guards, scope)
            elif s[0] == "if":
                before = []
                for cond, inner in s[1]:
                    cond = self.bind(cond, scope, loop)
                    self.walk(inner, scope, guards + before + [(cond, True)], loop)
                    before.append((cond, False))
                self.walk(s[2], scope, guards + before, loop)
            elif s[0] == "case":
                selector = self.bind(s[1], scope, loop)
                for label, inner in s[2]:
                    match = ("bin", "=", selector, self.bind(label, scope, loop))
                    self.walk(inner, scope, guards + [(match, True)], loop)
            elif s[0] == "for":
                _, var, first, last, step, inner = s
                first, last, step = (self.constant(x, scope, loop) for x in (first, last, step))
                for i in range(first, last + (1 if step > 0 else -1), step):
                    self.walk(inner, scope, guards, {**loop, var: i})
            else:
                _, instance, args = s
                block, prefix = scope
                kind = self.blocks[block][0][instance]
                child = (kind, prefix + instance + ".")
                for name, value in args:
                    declared = self.blocks[kind][0][name]
                    if declared not in ("BOOL", "DINT", "LREAL") and value[0] == "ref" and value[2] is None:
                        self.alias[child[1] + name] = self.key(value, scope, loop)
                    else:
                        self.emit(child[1] + name, self.bind(value, scope, loop), guards, scope)
                for name, init in self.blocks[kind][1].items():
                    self.initial[child[1] + name] = self.constant(init, child, loop)
                self.walk(self.blocks[kind][2], child, guards, {})


def trace(program, values, candidates, target, wanted):
    """Return the candidate the trace blames for `target` not being `wanted`."""
    seen, memo, active = [], {}, set()
    end = float("inf")

    def join(*sets):
        if any(s is None for s in sets):
            return None
        return frozenset().union(*sets)

    def best(options):
        options = [o for o in options if o is not None]
        return min(options, key=lambda o: (len(o), sorted(o))) if options else None

    def leaf(key):
        return values.get(key, program.initial.get(key, 0))

    def value(e):
        """Value of an expression read straight from the given values."""
        if e[0] == "lit":
            return e[1]
        if e[0] == "var":
            return leaf(e[1])
        if e[0] == "not":
            return not value(e[1])
        if e[0] == "call":
            args = [value(a) for a in e[2]]
            if e[1] == "ABS":
                return abs(args[0])
            if e[1] == "SEL":
                return args[2] if args[0] else args[1]
            return {"MIN": min, "MAX": max}[e[1]](args)
        a, b, op = value(e[2]), value(e[3]), e[1]
        ops = {"=": lambda: a == b, "<>": lambda: a != b, "<": lambda: a < b, ">": lambda: a > b,
               "<=": lambda: a <= b, ">=": lambda: a >= b, "+": lambda: a + b, "-": lambda: a - b,
               "*": lambda: a * b, "/": lambda: a / b if b else 0, "MOD": lambda: a % b if b else 0,
               "AND": lambda: bool(a and b), "OR": lambda: bool(a or b), "XOR": lambda: bool(a) != bool(b)}
        return ops[op]()

    def var(key, want, pos):
        defs = [d for d in program.defs.get(key, []) if d[0] < pos]
        if key in candidates and key not in seen:
            seen.append(key)
        if not defs:
            if leaf(key) == want:
                return frozenset()
            return frozenset([key]) if key in candidates else None
        state = (key, want, pos)
        if state in memo:
            return memo[state]
        if state in active or len(active) > 60:
            return frozenset() if leaf(key) == want else None
        active.add(state)
        options = [site(d, want) for d in defs]
        if all(d[1] for d in defs) and leaf(key) == want:
            options.append(frozenset())  # no assignment has to fire
        active.discard(state)
        memo[state] = best(options)
        return memo[state]

    def site(d, want):
        position, guards, rhs = d
        return join(*[expr(g, w, position) for g, w in guards], expr(rhs, want, position))

    def expr(e, want, pos):
        kind = e[0]
        if kind == "lit":
            return frozenset() if e[1] == want else None
        if kind == "var":
            return var(e[1], want, pos)
        if kind == "not":
            return expr(e[1], not want, pos)
        if kind == "call" and e[1] == "SEL":
            cond, low, high = e[2]
            return best([join(expr(cond, False, pos), expr(low, want, pos)),
                         join(expr(cond, True, pos), expr(high, want, pos))])
        if kind == "bin" and e[1] in ("AND", "OR"):
            both = (e[1] == "AND") == bool(want)
            parts = [expr(e[2], want, pos), expr(e[3], want, pos)]
            return join(*parts) if both else best(parts)
        if kind == "bin" and e[1] in ("=", "<>"):
            equal = (e[1] == "=") == bool(want)
            a, b = e[2], e[3]
            if a[0] == "lit":
                a, b = b, a
            if b[0] == "lit" and isinstance(b[1], bool):
                return expr(a, b[1] if equal else not b[1], pos)
            if b[0] == "lit" and a[0] == "var" and equal:
                return var(a[1], b[1], pos)
        if kind in ("bin", "call"):
            try:
                holds = value(e) == want
            except (TypeError, KeyError):
                return frozenset()
            return frozenset() if holds else None
        raise ValueError(e)

    defs, limit = program.defs.get(target, []), end
    while len(defs) == 1 and not defs[0][1] and defs[0][2][0] == "var":  # a plain copy: trace the source
        limit, target = defs[0][0], defs[0][2][1]
        defs = [d for d in program.defs.get(target, []) if d[0] < limit]
    options = []
    for i, d in enumerate(defs):
        later = [best([expr(g, not w, x[0]) for g, w in x[1]])
                 for x in defs[i + 1:] if x[1] and x[2] != ("lit", wanted)]
        options.append(join(site(d, wanted), *later))
    if not defs or all(d[1] for d in defs):
        options.append(var(target, wanted, -1))
    found = best(options)
    if found:
        return next((k for k in seen if k in found), sorted(found)[0])
    return seen[0] if seen else sorted(candidates)[0]
