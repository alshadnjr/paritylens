"""Work out what each parameter accepts, and make inputs for it.

Everything here reads source code. Nothing is imported or run, so it is safe on any file.

A "spec" is a small tuple that says what a value looks like, such as ("int",) or ("list", spec).
Generated values are plain Python values, plus `New` for objects that must be built by a call.
`src` turns any of them back into code, which is what both versions are given to run.
"""

from __future__ import annotations

import ast
import math
from dataclasses import dataclass


class _Omit:
    """Leave the argument out, so the default is used."""

    def __repr__(self) -> str:
        return "OMIT"


OMIT = _Omit()


@dataclass(frozen=True)
class New:
    """A value that is made by calling something, such as Item(price=1)."""

    name: str
    args: tuple = ()
    kwargs: tuple = ()  # ((name, value), ...)


@dataclass(frozen=True)
class Raw:
    """A value that is written exactly like this in code, such as Color.RED."""

    code: str


ANY = ("union", (("int",), ("float",), ("str",), ("list", ("int",)), ("none",), ("bool",)))
SIMPLE = {"int", "float", "str", "bool", "bytes"}
LISTS = {"list", "List", "Sequence", "Iterable", "Collection", "MutableSequence", "Iterator"}
DICTS = {"dict", "Dict", "Mapping", "MutableMapping", "DefaultDict", "OrderedDict"}
SETS = {"set", "Set", "frozenset", "FrozenSet", "AbstractSet"}
EXTERNAL = {
    "Decimal": ("Decimal('0')", "Decimal('1')", "Decimal('-1')", "Decimal('0.1')", "Decimal('99.99')"),
    "date": ("date(2024, 1, 1)", "date(2024, 2, 29)", "date(2023, 12, 31)", "date(2000, 6, 15)", "date(2024, 6, 1)"),
    "datetime": ("datetime(2024, 1, 1, 0, 0)", "datetime(2024, 2, 29, 23, 59, 59)", "datetime(2000, 6, 15, 12, 30)", "datetime(2024, 6, 1, 9, 0)"),
    "timedelta": ("timedelta(0)", "timedelta(days=1)", "timedelta(days=-1)", "timedelta(seconds=90)"),
    "Fraction": ("Fraction(0, 1)", "Fraction(1, 3)", "Fraction(-1, 2)"),
    "Path": ("Path('a.txt')", "Path('')", "Path('folder/b.csv')"),
}
STR_METHODS = {name for name in dir(str) if not name.startswith("_")} - {"count", "index"}
LIST_METHODS = {"append", "extend", "insert", "pop", "remove", "sort", "reverse"}
DICT_METHODS = {"items", "keys", "values", "get", "setdefault", "update"}


class Module:
    """The parts of a source file that matter for making inputs."""

    def __init__(self, tree: ast.Module, find=None, depth: int = 0):
        """`find(module, level)` returns the source of another file in the same project, or None."""
        self.tree = tree
        self.classes, self.aliases, self.homes = {}, {}, {}
        todo = list(tree.body)
        while todo:
            node = todo.pop(0)
            if isinstance(node, (ast.If, ast.Try)):
                todo += [*node.body, *node.orelse]
            elif isinstance(node, ast.ClassDef):
                self.classes[node.name] = node
            elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.aliases[node.targets[0].id] = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and _last_name(node.annotation) == "TypeAlias":
                self.aliases[node.target.id] = node.value
            elif type(node).__name__ == "TypeAlias":
                self.aliases[node.name.id] = node.value
            elif isinstance(node, ast.ImportFrom) and find and depth < 2 and (text := find(node.module or "", node.level)):
                try:
                    other = Module(ast.parse(text), find, depth + 1)
                except (SyntaxError, ValueError, RecursionError):
                    continue
                for alias in node.names:
                    name = alias.asname or alias.name
                    if alias.name in other.classes:
                        self.classes[name], self.homes[name] = other.classes[alias.name], other.home(alias.name)
                    elif alias.name in other.aliases:
                        self.aliases[name] = other.aliases[alias.name]

    def home(self, name: str) -> Module:
        """The file a class was written in, which is where its own type hints make sense."""
        return self.homes.get(name, self)


def _last_name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _literal(node: ast.AST | None):
    """The value of a literal, or None if it is not a plain one."""
    try:
        return ast.literal_eval(node) if node is not None else None
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def from_annotation(node: ast.AST | None, mod: Module, depth: int = 0):
    """Turn a type hint into a spec. None means the hint says nothing useful."""
    if node is None or depth > 6:
        return None
    if isinstance(node, ast.Constant):
        if node.value is None:
            return ("none",)
        if isinstance(node.value, str):
            try:
                return from_annotation(ast.parse(node.value, mode="eval").body, mod, depth + 1)
            except SyntaxError:
                return None
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _union([from_annotation(node.left, mod, depth + 1), from_annotation(node.right, mod, depth + 1)])
    if isinstance(node, ast.Subscript):
        return _generic(node, mod, depth)
    name = _last_name(node)
    if name in SIMPLE:
        return (name,)
    if name in ("Any", "object", ""):
        return None
    if name in LISTS:
        return ("list", None)
    if name in DICTS:
        return ("dict", ("str",), None)
    if name in SETS:
        return ("set", ("int",))
    if name in ("tuple", "Tuple"):
        return ("tuple", None)
    if name in ("Number", "Real"):
        return ("float",)
    if name in mod.classes:
        return ("class", name)
    if name in mod.aliases:
        return from_annotation(mod.aliases[name], mod, depth + 1)
    if name in EXTERNAL:
        return ("raw", EXTERNAL[name])
    return ("unknown", ast.unparse(node))


def _generic(node: ast.Subscript, mod: Module, depth: int):
    name = _last_name(node.value)
    parts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
    if name == "Literal":
        return ("literal", tuple(_literal(p) for p in parts))
    if name in ("Annotated", "Final", "ClassVar"):
        return from_annotation(parts[0], mod, depth + 1)
    inner = [from_annotation(p, mod, depth + 1) for p in parts]
    if name == "Optional":
        return _union([inner[0], ("none",)])
    if name == "Union":
        return _union(inner)
    if name in LISTS:
        return ("list", inner[0])
    if name in SETS:
        return ("set", inner[0] or ("int",))
    if name in DICTS and len(inner) == 2:
        return ("dict", inner[0] or ("str",), inner[1])
    if name in ("tuple", "Tuple"):
        if len(parts) == 2 and isinstance(parts[1], ast.Constant) and parts[1].value is Ellipsis:
            return ("tuple", None, inner[0] or ("int",))
        return ("tuple", tuple(i or ANY for i in inner))
    return ("unknown", ast.unparse(node))


def _union(specs):
    flat = []
    for spec in specs:
        if spec is None:
            return None
        for part in spec[1] if spec[0] == "union" else (spec,):
            if part not in flat:
                flat.append(part)
    return flat[0] if len(flat) == 1 else ("union", tuple(flat))


# --- Guessing, for parameters with no type hint ---------------------------------------------


def infer(name: str, body: list[ast.AST], depth: int = 0):
    """Guess what a variable holds from how the code uses it. None means no idea."""
    votes: list = []
    keys: dict[str, object] = {}
    attrs: dict[str, object] = {}
    iterated = ordered = False
    element = None

    def is_it(node) -> bool:
        return isinstance(node, ast.Name) and node.id == name

    for root in body:
        for node in ast.walk(root):
            if isinstance(node, ast.Attribute) and is_it(node.value):
                if node.attr in LIST_METHODS:
                    votes.append("list")
                elif node.attr in DICT_METHODS:
                    votes.append("dict")
                elif node.attr in STR_METHODS:
                    votes.append("str")
                else:
                    attrs.setdefault(node.attr, None)
            elif isinstance(node, ast.Subscript) and is_it(node.value):
                key = _literal(node.slice)
                if isinstance(key, str):
                    keys.setdefault(key, None)
                else:
                    votes.append("sized")
            elif isinstance(node, (ast.For, ast.comprehension)) and is_it(node.iter):
                iterated = True
                inside = node.body if isinstance(node, ast.For) else [root]
                if isinstance(node.target, ast.Name) and depth < 3 and element is None:
                    element = infer(node.target.id, inside, depth + 1)
            elif isinstance(node, ast.BinOp):
                for side, other in ((node.left, node.right), (node.right, node.left)):
                    if is_it(side):
                        value = _literal(other)
                        if isinstance(value, str):
                            votes.append("str")
                        elif isinstance(node.op, ast.Mod) and side is node.left and not isinstance(value, (int, float)):
                            continue
                        elif not isinstance(node.op, ast.Add) or isinstance(value, (int, float)):
                            votes.append("float" if isinstance(value, float) or isinstance(node.op, ast.Div) else "int")
            elif isinstance(node, (ast.AugAssign, ast.UnaryOp)):
                inner, plain = (node.value, ast.Add) if isinstance(node, ast.AugAssign) else (node.operand, ast.Not)
                if is_it(inner) and not isinstance(node.op, plain):
                    votes.append("int")
            elif isinstance(node, ast.Compare):
                sides = [node.left, *node.comparators]
                for i, op in enumerate(node.ops):
                    left, right = sides[i], sides[i + 1]
                    if isinstance(op, (ast.In, ast.NotIn)):
                        if is_it(left):
                            options = _literal(right)
                            if isinstance(options, str):
                                votes.append("str")
                            elif options:
                                votes.append(type(next(iter(options))).__name__)
                        elif is_it(right):
                            votes.append("str" if isinstance(_literal(left), str) else "list")
                        continue
                    ordered = ordered or ((is_it(left) or is_it(right)) and isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)))
                    if is_it(left) or is_it(right):
                        value = _literal(right if is_it(left) else left)
                        if value is not None and type(value).__name__ in SIMPLE:
                            votes.append(type(value).__name__)
            elif isinstance(node, ast.Call):
                called = _last_name(node.func)
                if any(is_it(a) for a in node.args):
                    if called in ("range", "chr", "abs", "round"):
                        votes.append("float" if called == "round" else "int")
                    elif called in ("sum", "sorted", "max", "min", "any", "all", "enumerate", "reversed"):
                        if len(node.args) == 1 or called in ("sorted", "enumerate"):
                            iterated = True
                    elif called == "len":
                        votes.append("sized")
                    elif called in ("ord", "match", "fullmatch", "search", "sub", "findall", "finditer", "strptime", "loads"):
                        votes.append("str")
    for key in keys:
        keys[key] = _infer_part(name, key, body, "key")
    if keys:
        return ("record", tuple(sorted(keys.items())))
    if "dict" in votes:
        return ("dict", ("str",), element)
    if "str" in votes:
        return ("str",)
    if "list" in votes or iterated:
        return ("list", element)
    if "sized" in votes:
        return ("union", (("str",), ("list", ("int",))))
    if attrs:
        return ("object", tuple(sorted((a, _infer_part(name, a, body, "attr")) for a in attrs)))
    if "float" in votes:
        return ("float",)
    if "int" in votes or (ordered and not votes):
        # Prices and rates reach code as both, and rounding faults only show with fractions.
        return ("union", (("int",), ("float",)))
    if "bool" in votes:
        return ("bool",)
    return None


class _Swap(ast.NodeTransformer):
    """Rewrite x["key"] or x.key to a plain name, so `infer` can look at it."""

    def __init__(self, name, part, how):
        self.name, self.part, self.how = name, part, how

    def _hit(self, value):
        return isinstance(value, ast.Name) and value.id == self.name

    def visit_Subscript(self, node):
        self.generic_visit(node)
        if self.how == "key" and self._hit(node.value) and _literal(node.slice) == self.part:
            return ast.Name("__part__", node.ctx)
        return node

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if self.how == "attr" and self._hit(node.value) and node.attr == self.part:
            return ast.Name("__part__", node.ctx)
        return node


def _infer_part(name, part, body, how):
    copies = [_Swap(name, part, how).visit(ast.parse(ast.unparse(n))) for n in body if isinstance(n, (ast.stmt, ast.expr))]
    return infer("__part__", copies, 2) or ("union", (("int",), ("float",)))


# --- Parameters ------------------------------------------------------------------------------


@dataclass
class Param:
    name: str
    spec: tuple
    required: bool
    keyword: bool
    default: ast.AST | None = None


def params(fn: ast.FunctionDef | ast.AsyncFunctionDef, mod: Module, skip_first: bool = False, also: tuple = ()) -> list[Param]:
    """The parameters of a function, each with a spec. *args and **kwargs are left empty.

    `also` is more code that uses the same names, such as the other version of the function.
    """
    a = fn.args
    positional = [*a.posonlyargs, *a.args]
    defaults = [None] * (len(positional) - len(a.defaults)) + list(a.defaults)
    rows = [(arg, default, False) for arg, default in zip(positional, defaults, strict=True)]
    rows += [(arg, default, True) for arg, default in zip(a.kwonlyargs, a.kw_defaults, strict=True)]
    if skip_first:
        rows = rows[1:]
    out = []
    for arg, default, keyword in rows:
        spec = from_annotation(arg.annotation, mod)
        guess = None
        if spec is None or (spec[0] in ("list", "dict") and spec[-1] is None):
            guess = infer(arg.arg, [*fn.body, *also])
        if spec is None:
            value = _literal(default)
            if guess is None and default is not None and type(value).__name__ in SIMPLE:
                guess = (type(value).__name__,)
            spec = guess
            if spec is not None and isinstance(default, ast.Constant) and default.value is None:
                spec = _union([spec, ("none",)])
        elif guess is not None and (guess[0] == spec[0] or (spec[0] == "dict" and guess[0] == "record")):
            spec = guess
        out.append(Param(arg.arg, _fill(spec), default is None, keyword, default))
    return out


def _fill(spec):
    """Replace every "no idea" with something to try."""
    if spec is None:
        return ANY
    if spec[0] == "list":
        return ("list", _fill(spec[1]) if spec[1] else ("int",))
    if spec[0] == "dict":
        return ("dict", spec[1], _fill(spec[2]) if spec[2] else ("int",))
    if spec[0] == "tuple" and spec[1] is None:
        return ("tuple", None, _fill(spec[2]) if len(spec) > 2 else ("int",))
    if spec[0] == "union":
        return ("union", tuple(_fill(s) for s in spec[1]))
    if spec[0] in ("record", "object"):
        return (spec[0], tuple((k, _fill(s)) for k, s in spec[1]))
    return spec


def class_params(name: str, mod: Module, seen: tuple = ()) -> list[Param] | None:
    """What is needed to build an object of a class in this file. None if we can't tell."""
    node, mod = mod.classes.get(name), mod.home(name)
    if node is None or name in seen:
        return None
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "__init__":
            return params(item, mod, skip_first=True)
    bases = [_last_name(b) for b in node.bases]
    inherited: list[Param] = []
    for base in bases:
        if base in mod.classes:
            inherited += class_params(base, mod, (*seen, name)) or []
        elif base not in ("object", "NamedTuple", "Protocol", "ABC", "Generic", ""):
            return None
    marks = {_last_name(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list}
    if "dataclass" not in marks and "NamedTuple" not in bases:
        return inherited
    fields = {p.name: p for p in inherited}
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            if isinstance(item.annotation, ast.Subscript) and _last_name(item.annotation.value) == "ClassVar":
                continue
            required = item.value is None
            if isinstance(item.value, ast.Call) and _last_name(item.value.func) == "field":
                words = {k.arg: k.value for k in item.value.keywords}
                if _literal(words.get("init")) is False:
                    continue
                required = "default" not in words and "default_factory" not in words
            spec = _fill(from_annotation(item.annotation, mod))
            fields[item.target.id] = Param(item.target.id, spec, required, True)
    return list(fields.values())


def _enum_members(name: str, mod: Module) -> list[str]:
    node = mod.classes[name]
    if not any(_last_name(b) in ("Enum", "IntEnum", "StrEnum", "Flag", "IntFlag") for b in node.bases):
        return []
    return [
        t.id for item in node.body if isinstance(item, ast.Assign) for t in item.targets
        if isinstance(t, ast.Name) and not t.id.startswith("_")
    ]


def _typed_dict(name: str, mod: Module):
    node = mod.classes[name]
    if not any(_last_name(b) == "TypedDict" for b in node.bases):
        return None
    return ("record", tuple(
        (i.target.id, _fill(from_annotation(i.annotation, mod)))
        for i in node.body if isinstance(i, ast.AnnAssign) and isinstance(i.target, ast.Name)
    ))


def cannot_build(spec, mod: Module, depth: int = 0) -> str | None:
    """The name of a type we have no way to make, or None if all is well."""
    if depth > 5:
        return None
    kind = spec[0]
    if kind == "unknown":
        return spec[1]
    if kind == "class":
        if _enum_members(spec[1], mod) or _typed_dict(spec[1], mod):
            return None
        needs = class_params(spec[1], mod)
        if needs is None:
            return spec[1]
        return next((bad for p in needs if p.required and (bad := cannot_build(p.spec, mod, depth + 1))), None)
    if kind == "union":
        found = [cannot_build(s, mod, depth + 1) for s in spec[1]]
        return None if None in found else found[0]
    inner = spec[1:] if kind in ("list", "set", "dict") else ()
    if kind == "tuple":
        inner = spec[1] or spec[2:]
    if kind in ("record", "object"):
        inner = [s for _, s in spec[1]]
    return next((bad for s in inner if (bad := cannot_build(s, mod, depth + 1))), None)


# --- Values ----------------------------------------------------------------------------------


class Maker:
    """Makes values for specs. Constants from the code are tried first, because limits hide there."""

    def __init__(self, mod: Module, constants, rng):
        self.mod, self.rng = mod, rng
        ints, floats, strs = {0: 0, 1: 0, -1: 0, 2: 0, 10: 0, 100: 0}, {0.0: 0, 1.0: 0, -1.0: 0, 0.5: 0, 0.1: 0, 99.99: 0}, {}
        for value in constants:
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, (int, float)):
                if not math.isfinite(value) or abs(value) > 1_000_000:
                    continue
                if value == int(value):
                    whole = int(value)
                    ints.update({whole - 1: 0, whole: 0, whole + 1: 0, -whole: 0})
                floats.update({float(value): 0, float(value) - 1: 0, float(value) + 1: 0, float(value) + 0.01: 0, round(float(value) - 0.01, 6): 0})
            elif isinstance(value, str) and len(value) <= 40:
                strs.update({value: 0, value.upper(): 0, value + "x": 0, f" {value} ": 0})
        strs.update(dict.fromkeys(["", "a", " ", "abc", "Hello World", "0", "-1", "3.5", "a,b", "é", "  a  ", "A"]))
        self.ints, self.floats, self.strs = list(ints), list(floats), list(strs)

    def edges(self, spec, depth: int = 0) -> list:
        """The values worth trying one by one."""
        kind = spec[0]
        if kind == "int":
            return list(self.ints)
        if kind == "float":
            return list(self.floats)
        if kind == "str":
            return list(self.strs)
        if kind == "bool":
            return [False, True]
        if kind == "bytes":
            return [b"", b"a", b"\x00\xff"]
        if kind == "none":
            return [None]
        if kind == "literal":
            return list(spec[1])
        if kind == "raw":
            return [Raw(code) for code in spec[1]]
        if kind == "union":
            return [v for s in spec[1] if s[0] != "unknown" for v in self.edges(s, depth)]
        if depth > 3:
            return [self.random(spec, depth)]
        if kind == "list":
            some = self.edges(spec[1], depth + 1)[:12]
            return [[], *([v] for v in some), some[:2], some[1:4], [some[0]] * 2]
        if kind == "class" and (members := _enum_members(spec[1], self.mod)):
            return [Raw(f"{spec[1]}.{m}") for m in members]
        return [self.random(spec, depth) for _ in range(8)]

    def random(self, spec, depth: int = 0):
        kind, rng = spec[0], self.rng
        if kind == "int":
            return rng.choice(self.ints) if rng.random() < 0.6 else rng.randint(-1000, 1000)
        if kind == "float":
            return rng.choice(self.floats) if rng.random() < 0.6 else round(rng.uniform(-1000, 1000), rng.choice([0, 1, 2, 3]))
        if kind == "str":
            if rng.random() < 0.7:
                return rng.choice(self.strs)
            return "".join(rng.choice("abAB01 -_.,é") for _ in range(rng.randint(0, 8)))
        if kind == "union":
            return self.random(rng.choice([s for s in spec[1] if s[0] != "unknown"]), depth)
        if kind in ("bool", "bytes", "none", "literal", "raw"):
            return rng.choice(self.edges(spec))
        size = 0 if depth > 3 else rng.choice([0, 1, 1, 2, 2, 3, 4])
        if kind == "list":
            return [self.random(spec[1], depth + 1) for _ in range(size)]
        if kind == "set":
            values = [self.random(spec[1], depth + 1) for _ in range(size)]
            return {v for v in values if not isinstance(v, (list, dict, set, New))}
        if kind == "dict":
            keys = [self.random(spec[1], depth + 1) for _ in range(size)]
            return {k: self.random(spec[2], depth + 1) for k in keys if not isinstance(k, (list, dict, set, New))}
        if kind == "tuple":
            parts = spec[1] if spec[1] is not None else (spec[2],) * size
            return tuple(self.random(s, depth + 1) for s in parts)
        if kind == "record":
            return {k: self.random(s, depth + 1) for k, s in spec[1]}
        if kind == "object":
            return New("SimpleNamespace", (), tuple((k, self.random(s, depth + 1)) for k, s in spec[1]))
        if kind == "class":
            if members := _enum_members(spec[1], self.mod):
                return Raw(f"{spec[1]}.{rng.choice(members)}")
            if record := _typed_dict(spec[1], self.mod):
                return self.random(record, depth)
            made = []
            for p in class_params(spec[1], self.mod) or []:
                if p.required or (rng.random() < 0.6 and depth < 3 and not cannot_build(p.spec, self.mod)):
                    made.append((p.name, self.random(p.spec, depth + 1)))
            return New(spec[1], (), tuple(made))
        raise ValueError(f"no way to make {spec}")


def src(value) -> str:
    """The code that makes a value."""
    if isinstance(value, New):
        inside = [src(a) for a in value.args] + [f"{k}={src(v)}" for k, v in value.kwargs]
        return f"{value.name}({', '.join(inside)})"
    if isinstance(value, Raw):
        return value.code
    if isinstance(value, float) and not math.isfinite(value):
        return f"float('{value}')"
    if isinstance(value, list):
        return f"[{', '.join(map(src, value))}]"
    if isinstance(value, tuple):
        return f"({', '.join(map(src, value))}{',' if len(value) == 1 else ''})"
    if isinstance(value, set):
        return f"{{{', '.join(sorted(map(src, value)))}}}" if value else "set()"
    if isinstance(value, dict):
        return f"{{{', '.join(f'{src(k)}: {src(v)}' for k, v in value.items())}}}"
    return repr(value)


def size(value) -> float:
    """How hard a value is to read. Smaller is simpler."""
    if value is OMIT:
        return 0
    if value is None or isinstance(value, bool):
        return 1
    if isinstance(value, (int, float)):
        digits = len(repr(abs(value)).removesuffix(".0"))
        return 1 + digits + abs(value) / 1e7 + (0.5 if value < 0 else 0) + (0.1 if isinstance(value, float) else 0)
    if isinstance(value, (str, bytes)):
        odd = sum(1 for c in value if not (isinstance(c, str) and c.isascii() and c.isalnum())) if isinstance(value, str) else 0
        return 1 + len(value) + odd / 2
    if isinstance(value, dict):
        return 2 + sum(size(k) + size(v) for k, v in value.items())
    if isinstance(value, (list, tuple, set)):
        return 2 + sum(map(size, value))
    if isinstance(value, New):
        return 3 + sum(map(size, value.args)) + sum(1 + size(v) for _, v in value.kwargs)
    return 2


def simpler(value):
    """Simpler values of the same type, best first."""
    if isinstance(value, bool) or value is None or value is OMIT:
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return
        make = type(value)
        tries = [make(0), make(1), make(10), make(100), abs(value), make(int(value)), make(int(value / 2)), round(value, 1), value - 1, value + 1]
        yield from (t for t in tries if size(t) < size(value))
    elif isinstance(value, str):
        yield from (t for t in ("", "a") if size(t) < size(value))
        for i in range(min(len(value), 40)):
            yield value[:i] + value[i + 1:]
    elif isinstance(value, (list, tuple)):
        if isinstance(value, list):
            for i in range(len(value)):
                yield value[:i] + value[i + 1:]
        for i, item in enumerate(value):
            for less in simpler(item):
                yield type(value)([*value[:i], less, *value[i + 1:]])
    elif isinstance(value, set):
        for item in sorted(value, key=repr):
            yield value - {item}
    elif isinstance(value, dict):
        for key in value:
            yield {k: v for k, v in value.items() if k != key}
        for key, item in value.items():
            for less in simpler(item):
                yield {**value, key: less}
    elif isinstance(value, New):
        for i, (name, item) in enumerate(value.kwargs):
            yield New(value.name, value.args, value.kwargs[:i] + value.kwargs[i + 1:])
            for less in simpler(item):
                yield New(value.name, value.args, (*value.kwargs[:i], (name, less), *value.kwargs[i + 1:]))
