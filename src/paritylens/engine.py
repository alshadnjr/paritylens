"""Compare two versions of a Python file by running both and watching what they do."""

from __future__ import annotations

import ast
import math
import random
import time

from .inputs import OMIT, Maker, Module, cannot_build, class_params, params, simpler, size, src
from .runner import Runner

CASES = 500  # Inputs tried per function.
FEW = 20  # "No difference" on fewer inputs than this says so in the headline.
SECONDS = 4.0  # Time spent per function, at most.
EXAMPLES = 3  # Examples shown for each kind of difference.
PRIORITY = ("hang", "new_error", "type", "value", "error_gone", "error_changed", "message", "mutation", "output", "unhang")
_DEF = (ast.FunctionDef, ast.AsyncFunctionDef)


# --- Reading the change ------------------------------------------------------------------------


def _strip(node: ast.AST) -> str:
    """The code without docstrings, comments or layout."""
    copy = ast.parse(ast.unparse(node))
    for item in ast.walk(copy):
        body = getattr(item, "body", None)
        if isinstance(item, (*_DEF, ast.ClassDef)) and ast.get_docstring(item, clean=False) is not None:
            item.body = body[1:] or [ast.Pass()]
    return ast.dump(copy)


def _pieces(tree: ast.Module) -> dict[str, list[ast.AST]]:
    """Every top-level name, and Class.method, with the code that defines it."""
    found: dict[str, list[ast.AST]] = {}

    def add(name, node):
        found.setdefault(name, []).append(node)

    for node in tree.body:
        if isinstance(node, _DEF):
            add(node.name, node)
        elif isinstance(node, ast.ClassDef):
            shell = ast.ClassDef(node.name, node.bases, node.keywords, [], node.decorator_list)
            if hasattr(node, "type_params"):
                shell.type_params = node.type_params
            for item in node.body:
                if isinstance(item, _DEF):
                    add(f"{node.name}.{item.name}", item)
                else:
                    shell.body.append(item)
            shell.body = shell.body or [ast.Pass()]
            add(node.name, shell)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                add((alias.asname or alias.name).split(".")[0], node)
        else:
            for item in ast.walk(node):
                if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store):
                    add(item.id, node)
    return found


def _loose(source: str) -> list[str]:
    """Top-level statements that define no name, such as a bare print(...)."""
    tree = ast.parse(source)
    named = {id(node) for nodes in _pieces(tree).values() for node in nodes}
    plain = (*_DEF, ast.ClassDef, ast.Pass)
    is_text = lambda n: isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)  # noqa: E731
    return [_strip(n) for n in tree.body if id(n) not in named and not isinstance(n, plain) and not is_text(n)]


def _uses(nodes: list[ast.AST], owner: str | None, names) -> set[str]:
    """Which of `names` this code relies on."""
    out = set()
    for root in nodes:
        for node in ast.walk(root):
            if isinstance(node, ast.Name):
                out.add(node.id)
            elif isinstance(node, ast.Attribute):
                out |= {n for n in names if n.endswith("." + node.attr)}
    if owner:
        out |= {owner, f"{owner}.__init__", f"{owner}.__post_init__"}
    return out & set(names)


def _reach(name: str, pieces) -> set[str]:
    """A name and everything it relies on, however far down."""
    seen, todo = set(), [name]
    while todo:
        now = todo.pop()
        if now in seen or now not in pieces:
            continue
        seen.add(now)
        owner = now.split(".")[0] if "." in now else None
        todo += _uses(pieces[now], owner, pieces)
    return seen


def _constants(names, pieces):
    for name in sorted(names):
        for root in pieces[name]:
            for node in ast.walk(root):
                if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str)):
                    yield node.value


def changed(old_source: str, new_source: str) -> dict:
    """What a change touches: functions to run, and ones that were added or removed."""
    old, new = _pieces(ast.parse(old_source)), _pieces(ast.parse(new_source))
    same = {n for n in old.keys() & new.keys() if [_strip(x) for x in old[n]] == [_strip(x) for x in new[n]]}
    is_fn = lambda pieces, n: isinstance(pieces[n][-1], _DEF)  # noqa: E731
    skip = lambda n: (n.split(".")[-1].startswith("__") and not n.endswith(".__init__")) or n == "main"  # noqa: E731
    functions = {}
    for name in new:
        if name not in old or not is_fn(new, name) or not is_fn(old, name) or skip(name):
            continue
        touched = {n for n in _reach(name, old) | _reach(name, new) if n not in same}
        if touched:
            functions[name] = "edited" if name in touched else "affected"
    added = [n for n in new if n not in old and is_fn(new, n) and not skip(n)]
    removed = [n for n in old if n not in new and is_fn(old, n) and not skip(n)]
    # What changed, but is not part of any function that gets compared or listed.
    told = set().union(*(_reach(n, pieces) for pieces in (old, new) for n in (*functions, *added, *removed)))
    outside = bool((old.keys() | new.keys()) - same - told) or _loose(old_source) != _loose(new_source)
    return {
        "functions": functions,
        "added": added,
        "removed": removed,
        "outside": outside,
        "old": old,
        "new": new,
    }


# --- Comparing what happened ---------------------------------------------------------------------


def same(a, b) -> bool:
    """Do two pictures of a value match? Floats may differ by rounding noise."""
    if isinstance(a, list) and isinstance(b, list):
        if len(a) == 2 and len(b) == 2 and a[0] == b[0] == "float" and isinstance(a[1], str):
            x, y = float(a[1]), float(b[1])
            return x == y or (math.isnan(x) and math.isnan(y)) or math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-12)
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def difference(old: dict, new: dict) -> str | None:
    """The kind of difference between two calls, or None. "blocked" means it can't be judged."""
    ends = old["end"], new["end"]
    if "blocked" in ends:
        return "blocked"
    if not (old["ready"] or new["ready"]):
        return None  # The input itself could not be made, so the function never ran.
    if "endless" in ends:
        return None if ends[0] == ends[1] else ("hang" if ends[1] == "endless" else "unhang")
    if ends == ("return", "raise"):
        return "new_error"
    if ends == ("raise", "return"):
        return "error_gone"
    if ends == ("raise", "raise"):
        if old["type"] != new["type"]:
            return "error_changed"
        # Python words its own type errors after the operator used, so those are not a change of behaviour.
        return None if old["show"] == new["show"] or old["type"] in ("TypeError", "AttributeError") else "message"
    if old["type"] != new["type"]:
        return "value" if _numbers_differ(old, new) else "type"
    if not same(old["value"], new["value"]):
        return "value"
    if not same(old["after"], new["after"]):
        return "mutation"
    return None if old["out"] == new["out"] else "output"


def _numbers_differ(old: dict, new: dict) -> bool:
    """1 and 1.0 differ only in type. 1 and 2.0 differ in value, which matters more."""
    if not {old["type"], new["type"]} <= {"int", "float", "bool"}:
        return False
    a, b = (float(ast.literal_eval(s["value"][1])) if s["type"] != "float" else float(s["value"][1]) for s in (old, new))
    return a != b


def _ending(seen: dict) -> str:
    if seen["end"] == "endless":
        return "never finished"
    if seen["end"] == "raise":
        return f"stopped with {seen['type']}" + (f": {seen['show']}" if seen["show"] else "")
    return f"returned {seen['show']}"


def _now(seen: dict) -> str:
    text = _ending(seen)
    for past, present in (("never finished", "never finishes"), ("stopped", "stops"), ("returned", "returns")):
        if text.startswith(past):
            return present + text[len(past):]
    return text


def sentence(kind: str, given: str, old: dict, new: dict) -> str:
    """One finding in words anyone can read."""
    start = f"With {given}, it" if given else "It"
    if kind == "mutation":
        for before, after in zip(old["after_show"], new["after_show"]):
            if before != after:
                return f"{start} still returns {new['show']}, but what it leaves behind changed: {before} before, {after} now."
        return f"{start} still returns {new['show']}, but it changes its input in a different way."
    if kind == "output":
        return f"{start} still returns {new['show']}, but prints {_quote(new['out'])} instead of {_quote(old['out'])}."
    if kind == "message":
        return f"{start} still stops with {new['type']}, but the message changed from {_quote(old['show'])} to {_quote(new['show'])}."
    if kind == "type" and old["show"] == new["show"]:
        return f"{start} used to return {old['show']} as {old['type']}. Now it is {new['type']}."
    return f"{start} used to {_used(old)}. Now it {_now(new)}."


def _used(seen: dict) -> str:
    text = _now(seen)
    for word, base in (("never finishes", "run forever"), ("stops", "stop"), ("returns", "return")):
        if text.startswith(word):
            return base + text[len(word):]
    return text


def _quote(text: str) -> str:
    text = text.strip()
    return f"“{text[:80]}{'…' if len(text) > 80 else ''}”" if text else "nothing"


# --- Checking one function -------------------------------------------------------------------------


class _Check:
    def __init__(self, name, change, mods, sides, fresh, seeds, expect, cases, seconds):
        self.name, self.change, self.sides, self.fresh = name, change, sides, fresh
        self.expect, self.cases, self.seconds = expect, cases, seconds
        self.old_fn, self.new_fn = change["old"][name][-1], change["new"][name][-1]
        self.owner, _, self.short = name.rpartition(".")
        self.mod = mods[0]
        marks = {getattr(d, "id", getattr(d, "attr", "")) for d in self.old_fn.decorator_list}
        self.static = "staticmethod" in marks
        self.bound = bool(self.owner) and not self.static
        self.makes = self.short == "__init__"
        self.needs_self = self.bound and "classmethod" not in marks and not self.makes
        self.params = params(self.old_fn, self.mod, skip_first=self.bound, also=self.new_fn.body)
        self.new_params = params(self.new_fn, mods[1], skip_first=self.bound)
        self.build = (class_params(self.owner, self.mod) if self.needs_self else []) or []
        self.unbuildable = self.needs_self and class_params(self.owner, self.mod) is None
        reach = [(n, change[v]) for v in ("old", "new") for n in _reach(name, change[v])]
        constants = [c for n, pieces in reach for c in _constants([n], pieces)]
        self.rng = random.Random(0)
        self.maker = Maker(self.mod, constants, self.rng)
        self.seeds = seeds
        self.rule_error = None

    def problem(self) -> str | None:
        """Why this function can't be run, if it can't."""
        if self.unbuildable:
            return f"it needs a {self.owner} object, and ParityLens can't tell how to make one"
        for p in [*self.build, *self.params]:
            if p.required and (bad := cannot_build(p.spec, self.mod)):
                return f"“{p.name}” needs a {bad} object, and ParityLens can't make one"
        return None

    def signature(self) -> str | None:
        """How callers must change, if the parameters no longer match."""
        old, new = [p for p in self.params], {p.name: p for p in self.new_params}
        has_rest = self.new_fn.args.vararg or self.new_fn.args.kwarg
        gone = [p.name for p in old if p.name not in new]
        needed = [p.name for p in self.new_params if p.required and p.name not in {o.name for o in old}]
        if len(needed) > len(gone):
            return f"every caller must now pass {_join(needed)}"
        if gone and not has_rest and len(self.new_params) < len(old):
            return f"it no longer accepts {_join(gone)}"
        if gone and not has_rest:
            return f"{_join(gone)} was renamed to {_join(needed) or 'something else'}, so callers that use the name will fail"
        order = [p.name for p in self.new_params if p.name in {o.name for o in old} and not p.keyword]
        if order != [p.name for p in old if p.name in order]:
            return "the order of its parameters changed"
        return None

    # A case maps ("self" or "arg", parameter name) to a value.

    def base(self) -> dict:
        case = {}
        for where, group in (("self", self.build), ("arg", self.params)):
            for p in group:
                case[where, p.name] = self.maker.random(p.spec) if p.required else OMIT
        return case

    def generate(self, interesting: list):
        yield from self.seeds
        slots = [((where, p.name), p) for where, group in (("arg", self.params), ("self", self.build)) for p in group]
        slots = [(key, p) for key, p in slots if p.required or not cannot_build(p.spec, self.mod)]
        if not slots:
            yield {}
            return
        rows = [(key, p, self.maker.edges(p.spec)) for key, p in slots]
        for i in range(max(len(edges) for *_, edges in rows)):
            case = self.base()
            case.update({key: edges[i % len(edges)] for key, p, edges in rows if p.required})
            yield case
        for key, _, edges in rows:
            for edge in edges:
                yield {**self.base(), key: edge}
        while True:
            if interesting and self.rng.random() < 0.6:
                case = dict(self.rng.choice(interesting))
                picked = self.rng.sample(slots, min(len(slots), self.rng.choice([1, 1, 2])))
            else:
                case, picked = self.base(), slots
            for key, p in picked:
                leave_out = not p.required and self.rng.random() < 0.3
                case[key] = OMIT if leave_out else self.maker.random(p.spec)
            yield case

    def request(self, case: dict) -> dict:
        args, kwargs, by_name = [], {}, False
        for p in self.params:
            value = case.get(("arg", p.name), OMIT)
            if value is OMIT:
                by_name = True
            elif p.keyword or by_name:
                kwargs[p.name] = src(value)
            else:
                args.append(src(value))
        request = {"name": self.owner if self.makes else self.short if self.needs_self else self.name, "args": args, "kwargs": kwargs}
        if self.needs_self:
            made = [(p.name, case.get(("self", p.name), OMIT)) for p in self.build]
            request["self"] = f"{self.owner}({', '.join(f'{n}={src(v)}' for n, v in made if v is not OMIT)})"
        return request

    def code(self, case: dict) -> str:
        """The call, as you would type it."""
        r = self.request(case)
        head = f"{r['self']}.{r['name']}" if r.get("self") else r["name"]
        if any(getattr(d, "id", "") == "property" for d in self.old_fn.decorator_list):
            return head
        return f"{head}({', '.join([*r['args'], *(f'{k}={v}' for k, v in r['kwargs'].items())])})"

    def given(self, case: dict) -> str:
        parts = [f"{p.name} = {src(v)}" for p in self.params if (v := case.get(("arg", p.name), OMIT)) is not OMIT]
        parts += [f"{self.owner}.{p.name} = {src(v)}" for p in self.build if (v := case.get(("self", p.name), OMIT)) is not OMIT]
        return _join(parts)

    def run(self, case, sides=None):
        request = self.request(case)
        old, new = sides or self.sides
        return old.call(request), new.call(request)

    def expected(self, case: dict) -> bool:
        """Does the person's own rule cover this input?"""
        if self.expect is None:
            return False
        if self.expect is True:
            return True
        r = self.request(case)
        names = ["self"] if self.needs_self else []
        for p in self.params:
            names.append(p.name if p.default is None else f"{p.name}={ast.unparse(p.default)}")
            # Everything is passed by name below, so the order of required ones does not matter.
        given = [f"{p.name}={v}" for p, v in zip(self.params, r["args"])] + [f"{k}={v}" for k, v in r["kwargs"].items()]
        if self.needs_self:
            given.insert(0, f"self={r['self']}")
        star = "*, " if names else ""
        answer = self.sides[0].test(f"(lambda {star}{', '.join(names)}: ({self.expect}\n))({', '.join(given)})")
        if isinstance(answer, str):
            if answer.startswith("NameError"):
                self.rule_error = "it uses a name this function does not have"
            elif answer.startswith("SyntaxError"):
                self.rule_error = "it is not valid Python"
            return False
        return answer

    def shrink(self, case, kind, expected):
        """Find a simpler input that still shows the same kind of difference."""
        best, tries, until = case, 0, time.monotonic() + self.seconds / 4
        weight = lambda c: sum(map(size, c.values()))  # noqa: E731
        going = True
        while going:
            going = False
            for key in list(best):
                options = [OMIT] if best[key] is not OMIT and self._optional(key) else []
                for less in [*options, *simpler(best[key])]:
                    if tries > 400 or time.monotonic() > until:
                        return best
                    trial = {**best, key: less}
                    if weight(trial) >= weight(best):
                        continue
                    tries += 1
                    if difference(*self.run(trial)) == kind and self.expected(trial) == expected:
                        best, going = trial, True
                        break
        return best

    def _optional(self, key):
        group = self.build if key[0] == "self" else self.params
        return any(p.name == key[1] and not p.required for p in group)

    def steady(self, case, kind, clean) -> bool:
        """Does it happen again in newly started copies, with the old version agreeing with itself?"""
        old, new, again = clean
        request = self.request(case)
        first = old.call(request)
        return difference(first, new.call(request)) == kind and difference(first, again.call(request)) is None

    def go(self) -> dict:
        groups: dict = {}
        interesting: list = []
        reached: tuple = (set(), set())
        tried = started = worked = blocked = endless = 0
        why = ""
        seen = set()
        until = time.monotonic() + self.seconds
        repeats = 0
        for case in self.generate(interesting):
            if tried >= self.cases or time.monotonic() > until or repeats > 200 or endless > 5:
                break
            code = self.code(case)
            if code in seen:
                repeats += 1
                continue
            seen.add(code)
            repeats = 0
            old, new = self.run(case)
            tried += 1
            worked += "return" in (old["end"], new["end"])
            started += old["ready"] or new["ready"]
            endless += "endless" in (old["end"], new["end"])
            if not (reached[0].issuperset(old["lines"]) and reached[1].issuperset(new["lines"])):
                interesting.append(case)
            reached[0].update(old["lines"])
            reached[1].update(new["lines"])
            kind = difference(old, new)
            if kind == "blocked":
                blocked += 1
                why = old["show"] if old["end"] == "blocked" else new["show"]
                if blocked >= 25 and blocked == tried:
                    break
            elif kind:
                groups.setdefault((kind, self.expected(case)), []).append(case)
        findings, unsteady = self._findings(groups)
        lines = _lines(self.new_fn, self.change["new_code"])
        hit = lines & reached[1]
        out = {
            "tried": tried, "compared": started - blocked, "worked": worked, "blocked": blocked,
            "lines": len(lines), "reached": len(hit), "missed": sorted(lines - hit),
            "findings": findings, "note": None,
        }
        if self.rule_error:
            out["note"] = f"Your rule does not fit here, because {self.rule_error}. Every difference counts as a surprise."
        if findings:
            out["verdict"] = "changed"
        elif unsteady:
            out.update(verdict="unsteady", note="Its answers change from run to run, even in the old version, so they can't be compared.")
        elif tried and blocked == tried:
            out.update(verdict="skipped", note=f"It tries to {why}. ParityLens stops that, so there was nothing to compare.")
        elif not worked:
            out.update(verdict="skipped", note="Every input we made ended in an error in both versions, so this says little. Type hints would help.")
        else:
            out["verdict"] = "same"
            if started - blocked < min(FEW, self.cases):
                out["note"] = "So few different inputs could be made that a real difference may have been missed."
        return out

    def _findings(self, groups):
        if not groups:
            return [], False
        clean = self.fresh()
        try:
            return self._examples(groups, clean)
        finally:
            for side in clean:
                side.close()

    def _examples(self, groups, clean):
        findings, unsteady = [], False
        for (kind, expected), cases in sorted(groups.items(), key=lambda g: (g[0][1], PRIORITY.index(g[0][0]))):
            examples, shown = [], set()
            for case in sorted(cases, key=lambda c: sum(map(size, c.values())))[: EXAMPLES * 4]:
                if len(examples) == EXAMPLES:
                    break
                if not self.steady(case, kind, clean):
                    unsteady = True
                    continue
                small = self.shrink(case, kind, expected) if not examples else case
                if small is not case and not self.steady(small, kind, clean):
                    small = case
                old, new = self.run(small)
                # A second example earns its place by saying something else. The same error with another text does not.
                story = tuple(s["type"] if s["end"] == "raise" else _ending(s) if kind != "error_gone" else "" for s in (old, new))
                if story in shown:
                    continue
                shown.add(story)
                examples.append({
                    "call": self.code(small), "old": _ending(old), "new": _ending(new),
                    "text": sentence(kind, self.given(small), old, new),
                    "test": None if examples else self._test(small, kind, old, len(findings)),
                })
            if examples:
                findings.append({"kind": kind, "expected": expected, "count": len(cases), "examples": examples})
        return findings, unsteady

    def _test(self, case, kind, old, number) -> str | None:
        """A pytest check that holds the old behaviour in place, where one line can say it."""
        call = self.code(case)
        name = f"test_{self.name.replace('.', '_').lower()}_keeps_its_behaviour{f'_{number + 1}' if number else ''}"
        if old["end"] == "raise" and kind in ("error_gone", "error_changed") and old["type"].isidentifier():
            return f"def {name}():\n    with pytest.raises({old['type']}):\n        {call}\n"
        if old["end"] == "return" and kind in ("value", "type", "new_error", "hang"):
            try:
                value = ast.literal_eval(old["show"])
            except (ValueError, SyntaxError):
                return None
            if isinstance(value, float):
                return f"def {name}():\n    assert {call} == pytest.approx({old['show']})\n"
            word = "is" if value is None or isinstance(value, bool) else "=="
            return f"def {name}():\n    assert {call} {word} {old['show']}\n"
        return None


def _join(parts) -> str:
    parts = list(parts)
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}" if parts else ""


def _lines(fn, code) -> set[int]:
    """The lines of a function that can run."""
    out, todo = set(), [code]
    while todo:
        now = todo.pop()
        inner = [c for c in now.co_consts if hasattr(c, "co_lines")]
        todo += inner
        if now is not code and fn.lineno <= now.co_firstlineno <= fn.end_lineno:
            out |= {line for *_, line in now.co_lines() if line and line > now.co_firstlineno}
        elif now is not code and fn.decorator_list and now.co_firstlineno == fn.decorator_list[0].lineno:
            out |= {line for *_, line in now.co_lines() if line and line > fn.lineno}
    if not out and fn.lineno == fn.end_lineno:
        out = {fn.lineno}
    return out


# --- The whole file --------------------------------------------------------------------------------


def _seeds(name: str, sources, check) -> list[dict]:
    """Calls to this function that are already written somewhere, with plain values."""
    found = []
    for tree in sources:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or check.owner:
                continue
            if getattr(node.func, "id", getattr(node.func, "attr", None)) != name:
                continue
            try:
                values = [ast.literal_eval(a) for a in node.args]
                named = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
            except (ValueError, TypeError, SyntaxError):
                continue
            slots = [p.name for p in check.params if not p.keyword]
            known = {p.name for p in check.params}
            if len(values) <= len(slots) and None not in named and set(named) <= known:
                given = {**dict(zip(slots, values)), **named}
                if all(p.name in given for p in check.params if p.required):
                    found.append({("arg", k): v for k, v in given.items()})
    return found[:50]


def compare(old_source, new_source, *, start=None, expect=None, only=None, examples=(), find=None, cases=CASES, seconds=SECONDS, progress=None) -> dict:
    """Compare two versions of one file.

    `start(version)` returns something with load, call, test and close; by default both run right
    here. `find(module, level)` gives the source of a file the old one imports from.
    `expect` is None, True, a rule such as "amount > 100", or a dict of those per function.
    """
    try:
        change = changed(old_source, new_source)
    except (SyntaxError, ValueError, RecursionError) as error:
        side = "new"
        try:
            ast.parse(new_source)
            side = "old"
        except (SyntaxError, ValueError, RecursionError):
            pass
        line = f" on line {error.lineno}" if getattr(error, "lineno", None) else ""
        return _report([], [], [], f"The {side} version is not valid Python{line}: {getattr(error, 'msg', error)}.")
    names = [n for n in change["functions"] if only is None or n in only]
    if not names:
        return _report([], change["added"], change["removed"], None, change["outside"])
    change["new_code"] = compile(new_source, "<new>", "exec", dont_inherit=True)
    if start is None:
        start = lambda version: Runner(old_source if version == "old" else new_source, label=version)  # noqa: E731
    mods = Module(ast.parse(old_source), find), Module(ast.parse(new_source), find)
    trees = [mods[0].tree, mods[1].tree, *(ast.parse(e) for e in examples)]

    def ready(*versions):
        """Load each version. If one can't load, close them all: on Windows an open one locks its folder."""
        team = []
        try:
            for version in versions:
                team.append(start(version))
                if problem := team[-1].load():
                    raise _CannotLoad(version, problem)
        except BaseException:
            for side in team:
                side.close()
            raise
        return team

    results = []
    sides = []
    try:
        sides = ready("old", "new")
        for name in names:
            if progress:
                progress(name)
            wanted = expect.get(name, expect.get("*")) if isinstance(expect, dict) else expect
            check = _Check(name, change, mods, sides, lambda: ready("old", "new", "old"), [], wanted, cases, seconds)
            result = {"name": name.removesuffix(".__init__"), "why": change["functions"][name], "line": check.new_fn.lineno, "signature": check.signature()}
            problem = check.problem()
            if problem:
                result.update(verdict="skipped", note=f"Not run: {problem}.", findings=[], tried=0, compared=0)
            elif result["signature"] and "every caller" in result["signature"] or "no longer accepts" in (result["signature"] or ""):
                result.update(verdict="signature", note=None, findings=[], tried=0, compared=0)
            else:
                check.seeds = _seeds(name, trees, check)
                result.update(check.go())
            results.append(result)
    except _CannotLoad as error:
        return _report([], change["added"], change["removed"], f"The {error.args[0]} version stopped while loading: {error.args[1]}")
    finally:
        for side in sides:
            side.close()
    results.sort(key=lambda f: (_worry(f), f["why"] != "edited"))
    return _report(results, change["added"], change["removed"], None, change["outside"])


def _worry(result) -> int:
    """Surprises come first, then other changes, then what could not be checked."""
    if result["verdict"] == "signature" or any(not f["expected"] for f in result["findings"]):
        return 0
    return {"changed": 1, "same": 3}.get(result["verdict"], 2)


class _CannotLoad(Exception):
    pass


def _report(functions, added, removed, error, outside=False) -> dict:
    surprises = sum(1 for f in functions if f["verdict"] == "signature" or any(not x["expected"] for x in f["findings"]))
    count = lambda verdict: sum(f["verdict"] == verdict for f in functions)  # noqa: E731
    if error:
        headline = error
    elif not functions and outside:
        headline = "Not compared. Code outside functions changed, and ParityLens only compares functions."
    elif not functions:
        headline = "No function changed. Only comments, layout or new code differ." if not removed else "No function that exists in both versions changed."
    elif surprises or count("changed"):
        n = count("changed") + count("signature")
        headline = f"{n} of {len(functions)} changed {'function' if len(functions) == 1 else 'functions'} now {'behaves' if n == 1 else 'behave'} differently."
    elif count("same") == len(functions):
        few = [f["compared"] for f in functions if f["note"]]
        headline = "No difference found."
        if few and len(functions) == 1:
            headline = f"No difference found, but only {few[0]} input{'' if few[0] == 1 else 's'} could be tried."
        elif few:
            headline = f"No difference found, but {len(few)} of {len(functions)} functions ran on very few inputs."
    elif count("same"):
        headline = f"No difference found in {count('same')} of {len(functions)} functions. The rest could not be checked."
    else:
        headline = "Nothing could be compared."
    return {"headline": headline, "error": error, "surprises": surprises, "functions": functions, "added": added, "removed": removed, "outside": outside}
