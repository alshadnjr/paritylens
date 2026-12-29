import ast
import random
import unittest

from paritylens import compare
from paritylens.engine import changed
from paritylens.inputs import Maker, Module, New, infer, params, src


def check(old, new, **options):
    report = compare(old, new, **{"cases": 200, "seconds": 5, **options})
    return report["functions"][0] if report["functions"] else report


def kinds(result):
    return {f["kind"] for f in result["findings"]}


class WhatChanged(unittest.TestCase):
    def test_layout_comments_and_docstrings_are_not_changes(self):
        old = "def f(a):\n    return a + 1\n"
        new = 'def f(a):\n    """Adds one."""\n    # simple\n    return (a\n            + 1)\n'
        self.assertEqual(changed(old, new)["functions"], {})
        self.assertIn("No function changed", compare(old, new)["headline"])

    def test_what_was_not_compared_is_said(self):
        script = compare("x = 5\nprint(x * 2)\n", "x = 5\nprint(x * 3)\n")
        self.assertIn("Not compared", script["headline"])
        for body in ("def main():\n    return 1\n", "LIMIT = 1\n"):
            self.assertIn("Not compared", compare(body, body.replace("1", "2"))["headline"])
        both = compare("def f(a: int):\n    return a\nprint(1)\n", "def f(a: int):\n    return a + 0\nprint(2)\n")
        self.assertTrue(both["outside"])
        grown = "import re\nN = 2\ndef f(a):\n    return a\ndef g(a):\n    return re.sub('a', 'b', a) * N\n"
        self.assertFalse(compare("def f(a):\n    return a\n", grown)["outside"])

    def test_few_inputs_are_said_in_the_headline(self):
        old = "class Cart:\n    def __init__(self):\n        self.items = []\n    def total(self):\n        return sum(self.items)\n"
        report = compare(old, old.replace("sum(self.items)", "round(sum(self.items))"))
        self.assertEqual(report["headline"], "No difference found, but only 1 input could be tried.")

    def test_dates_include_a_weekend(self):
        old = "from datetime import date\ndef weekend(d: date):\n    return d.weekday() >= 5\n"
        self.assertEqual(check(old, old.replace(">=", ">"))["verdict"], "changed")

    def test_a_changed_constant_reaches_the_functions_that_use_it(self):
        old = "LIMIT = 5\ndef low(n):\n    return n < LIMIT\ndef top(n):\n    return low(n)\ndef other(n):\n    return n\n"
        self.assertEqual(changed(old, old.replace("5", "6"))["functions"], {"low": "affected", "top": "affected"})

    def test_a_changed_method_reaches_its_callers(self):
        old = "class A:\n    def x(self):\n        return 1\n    def y(self):\n        return self.x()\n"
        self.assertEqual(changed(old, old.replace("1", "2"))["functions"], {"A.x": "edited", "A.y": "affected"})

    def test_added_and_removed(self):
        report = compare("def a(): pass\n", "def b(): pass\n")
        self.assertEqual((report["added"], report["removed"]), (["b"], ["a"]))

    def test_broken_code_is_reported_not_raised(self):
        self.assertIn("new version is not valid Python on line 1", compare("a = 1", "a = (")["headline"])
        self.assertIn("old version is not valid Python", compare("a = (", "a = 1")["headline"])
        self.assertIn("new version stopped while loading: ZeroDivisionError", compare("def f(): return 1", "def f(): return 2\n1/0")["headline"])


class Differences(unittest.TestCase):
    def test_boundary(self):
        first = check("def f(n):\n    return n >= 500", "def f(n):\n    return n > 500")["findings"][0]["examples"][0]
        self.assertEqual((first["call"], first["old"], first["new"]), ("f(500)", "returned True", "returned False"))
        self.assertEqual(first["text"], "With n = 500, it used to return True. Now it returns False.")
        self.assertIn("assert f(500) is True", first["test"])

    def test_error_gone_and_new_error(self):
        guard = "def f(a: int):\n    if a < 0:\n        raise ValueError('no')\n    return a"
        plain = "def f(a: int):\n    return a"
        self.assertEqual(kinds(check(guard, plain)), {"error_gone"})
        self.assertEqual(kinds(check(plain, guard)), {"new_error"})

    def test_kinds(self):
        cases = {
            "type": ("def f(a: int): return a", "def f(a: int): return float(a)"),
            "value": ("def f(a: int): return a", "def f(a: int): return a + 0.5"),
            "error_changed": ("def f(a: int): raise ValueError('x')", "def f(a: int): raise KeyError('x')"),
            "message": ("def f(a: int): raise ValueError('x')", "def f(a: int): raise ValueError('y')"),
            "mutation": ("def f(a: list[int]): return len(a)", "def f(a: list[int]):\n    a.sort()\n    return len(a)"),
            "output": ("def f(a: int): print('hi')", "def f(a: int): print('yo')"),
            "hang": ("def f(a: int): return 1", "def f(a: int):\n    while a > 5: pass\n    return 1"),
        }
        for kind, (old, new) in cases.items():
            with self.subTest(kind):
                self.assertEqual(kinds(check(old, new)), {kind})

    def test_equal_rewrites_show_no_difference(self):
        pairs = [
            ("def f(xs: list[int]):\n    t = 0\n    for x in xs:\n        t += x\n    return t", "def f(xs: list[int]):\n    return sum(xs)"),
            ("def f(a: float, b: float): return a + b + 0.1", "def f(a: float, b: float): return 0.1 + b + a"),
            ("def f(a: set[int]): return {x for x in a}", "def f(a: set[int]): return set(sorted(a))"),
            ("def f(n: int):\n    for i in range(3): yield i * n", "def f(n: int):\n    return iter([0, n, n * 2])"),
            ("async def f(n: int): return n", "async def f(n: int):\n    return +n"),
        ]
        for old, new in pairs:
            with self.subTest(new):
                result = check(old, new)
                self.assertEqual((result["verdict"], result["findings"]), ("same", []))
                self.assertGreater(result["worked"], 0)

    def test_lines_that_were_not_reached_are_named(self):
        result = check("def f(n: int): return n", "def f(n: int):\n    if n == 123456 * 7 + 1:\n        return 0\n    return n")
        self.assertEqual((result["verdict"], result["missed"]), ("same", [3]))

    def test_signatures(self):
        old = "def f(a, b): return a"
        for new, text in [
            ("def f(a, b, c): return a", "must now pass c"),
            ("def f(a): return a", "no longer accepts b"),
            ("def f(b, a): return a", "order of its parameters"),
            ("def f(a, z): return a", "b was renamed to z"),
        ]:
            with self.subTest(new):
                self.assertIn(text, check(old, new)["signature"])
        self.assertIsNone(check(old, "def f(a, b, c=1): return a")["signature"])
        self.assertEqual(compare(old, "def f(a, b, c): return a")["surprises"], 1)

    def test_methods_properties_and_dataclasses(self):
        old = (
            "from dataclasses import dataclass\n@dataclass\nclass Item:\n    price: float\n    qty: int = 1\n"
            "    @property\n    def total(self): return self.price * self.qty\n"
            "    @staticmethod\n    def half(n: int): return n / 2\n"
            "    @classmethod\n    def one(cls, price: float): return cls(price, 1)\n"
            "def bill(items: list[Item]): return sum(i.price for i in items)\n"
        )
        new = old.replace("self.price * self.qty", "self.price * max(self.qty, 0)").replace("n / 2", "n // 2")
        new = new.replace("(price, 1)", "(price, 2)").replace("i.price for", "i.total for")
        found = {f["name"]: f for f in compare(old, new, cases=300)["functions"]}
        self.assertEqual({n for n, f in found.items() if f["verdict"] == "changed"}, {"Item.total", "Item.half", "Item.one", "bill"})
        self.assertRegex(found["Item.total"]["findings"][0]["examples"][0]["call"], r"^Item\(price=.*\)\.total$")
        self.assertRegex(found["Item.half"]["findings"][0]["examples"][0]["call"], r"^Item\.half\(")


class Rules(unittest.TestCase):
    old = "def f(amount, vip=False): return amount"
    new = "def f(amount, vip=False): return amount - 10 if amount > 100 else (amount - 1 if vip else amount)"

    def test_a_rule_splits_expected_from_surprise(self):
        by = {f["expected"]: f["examples"][0]["call"] for f in check(self.old, self.new, expect="amount > 100")["findings"]}
        self.assertEqual(set(by), {True, False})
        self.assertIn("True", by[False])

    def test_rule_covering_everything(self):
        self.assertEqual(compare(self.old, self.new, expect="amount > 100 or vip")["surprises"], 0)
        self.assertEqual(compare(self.old, self.new, expect={"f": True})["surprises"], 0)
        self.assertEqual(compare(self.old, self.new, expect={"g": True})["surprises"], 1)

    def test_a_rule_that_does_not_fit_never_hides_a_difference(self):
        for rule in ("nope > 1", "amount >", "1/0"):
            with self.subTest(rule):
                self.assertEqual(compare(self.old, self.new, expect=rule)["surprises"], 1)

    def test_rule_on_self(self):
        old = "class A:\n    def __init__(self, n: int): self.n = n\n    def x(self): return self.n"
        self.assertEqual(compare(old, old.replace("return self.n", "return abs(self.n)"), expect="self.n < 0")["surprises"], 0)


class Safety(unittest.TestCase):
    def test_calls_that_reach_outside_are_stopped(self):
        # Every target is a path or address that can't exist, so nothing happens even if the guard fails.
        nowhere = "'/no-such-folder-paritylens/x'"
        bodies = [
            f"import os; os.remove({nowhere})", f"open({nowhere}, 'w')", f"import subprocess; subprocess.run([{nowhere}])",
            "import socket; socket.create_connection(('127.0.0.1', 1), 0.1)", f"import pathlib; pathlib.Path({nowhere}).write_text('x')",
            "import urllib.request; urllib.request.urlopen('http://127.0.0.1:1', timeout=0.1)",
        ]
        for body in bodies:
            with self.subTest(body):
                code = f"def f(p: str):\n    try:\n        {body}\n    except Exception:\n        pass\n    return 1"
                result = check(code, code.replace("return 1", "return 2"))
                self.assertEqual(result["verdict"], "skipped")
                self.assertIn("ParityLens stops that", result["note"])

    def test_random_and_time(self):
        old = "import random\ndef f(): return random.random()"
        self.assertEqual(check(old, old.replace("return", "return +"))["verdict"], "same")
        old = "import uuid\ndef f(): return str(uuid.uuid4())"
        self.assertEqual(check(old, old + ".upper()")["verdict"], "unsteady")

    def test_exit_sleep_and_input_do_not_stop_the_check(self):
        old = "import sys, time\ndef f(n: int):\n    time.sleep(1000)\n    if n == 0: sys.exit(3)\n    return n"
        self.assertEqual(kinds(check(old, old.replace("return n", "return n + 1"))), {"value"})
        self.assertEqual(check("def f(): return input()", "def f():\n    x = input()\n    return x")["verdict"], "skipped")

    def test_types_it_cannot_make_are_skipped_with_the_reason(self):
        result = check("def f(a: 'x_y.Thing'): return 1", "def f(a: 'x_y.Thing'): return 2")
        self.assertEqual(result["verdict"], "skipped")
        self.assertIn("x_y.Thing", result["note"])

    def test_odd_results(self):
        old = (
            "class A:\n    def __repr__(self): raise ValueError\n"
            "def f(n: int):\n    a = []\n    a.append(a)\n    return [a, A(), 10 ** 5000, float('nan'), b'x', 1j, f, A]"
        )
        self.assertEqual(check(old, old.replace("a = []", "a = list()"))["verdict"], "same")

    def test_the_same_change_gives_the_same_report(self):
        old, new = "def f(a, b): return a * b", "def f(a, b): return a * b if b > 2 else 0"
        self.assertEqual(compare(old, new, cases=150), compare(old, new, cases=150))


class Inputs(unittest.TestCase):
    def test_guesses(self):
        tree = ast.parse(
            "def f(a, b, c, d, e, g, h=3):\n    a.strip()\n    b.append(1)\n    for x in c: x['n'] * 2\n"
            "    d > 2.5\n    e.items()\n    g.price * 2\n    return h"
        )
        got = {p.name: p.spec for p in params(tree.body[-1], Module(tree))}
        self.assertEqual([got["a"], got["d"], got["h"]], [("str",), ("float",), ("int",)])
        self.assertEqual([got["b"][0], got["e"][0], got["g"][0]], ["list", "dict", "object"])
        self.assertEqual((got["c"][0], got["c"][1][0], got["c"][1][1][0][0]), ("list", "record", "n"))
        self.assertIsNone(infer("z", []))

    def test_every_hint_makes_code_that_can_be_read_back(self):
        tree = ast.parse(
            "import enum, typing\nclass C(enum.Enum):\n    A = 1\nclass T(typing.TypedDict):\n    n: int\nP = int | None\n"
            "def f(a: int, b: 'float', c: str | None, d: list[dict[str, int]], e: tuple[int, ...], g: tuple[int, str], h: set[str],"
            " i: typing.Literal['x', 2], j: C, k: T, l: P, m: typing.Optional[bytes], n: typing.Union[int, str], o: list, p: dict, q: tuple, r: bool): pass"
        )
        mod = Module(tree)
        maker = Maker(mod, [5, 2.5, "key"], random.Random(1))
        for p in params(tree.body[-1], mod):
            for value in [*maker.edges(p.spec), *(maker.random(p.spec) for _ in range(30))]:
                ast.parse(src(value), mode="eval")
        self.assertEqual(src(New("A", (1,), (("b", float("inf")),))), "A(1, b=float('inf'))")

    def test_calls_already_in_the_code_are_tried(self):
        result = check("def f(s: str): return 0", "def f(s: str): return 1 if s == chr(113) * 7 else 0", examples=["f('qqqqqqq')"])
        self.assertEqual(result["findings"][0]["examples"][0]["call"], "f('qqqqqqq')")


if __name__ == "__main__":
    unittest.main()
