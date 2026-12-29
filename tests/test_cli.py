import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from paritylens.cli import _code, as_markdown, main, rules

OLD = "from .limits import FREE\n\n\ndef shipping(total):\n    return 0 if total >= FREE else 40\n"


def run(*args, cwd=None):
    out, err = io.StringIO(), io.StringIO()
    before = os.getcwd()
    os.chdir(cwd or before)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
    finally:
        os.chdir(before)
    return code, out.getvalue(), err.getvalue()


class Project(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "a@b.c")
        self.git("config", "user.name", "a")
        self.git("config", "commit.gpgsign", "false")
        self.write("src/shop/__init__.py", "")
        self.write("src/shop/limits.py", "FREE = 500\n")
        self.write("src/shop/price.py", OLD)
        self.write("tests/test_price.py", "from shop.price import shipping\ndef test(): assert shipping(500) == 0\n")
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        self.git("checkout", "-qb", "work")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True, text=True).stdout

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")

    def test_nothing_changed(self):
        self.assertEqual(run(cwd=self.root), (0, "No Python file changed, so there is nothing to compare.\n", ""))

    def test_a_change_in_a_package_seen_from_a_sub_folder(self):
        self.write("src/shop/price.py", OLD.replace(">=", ">"))
        code, out, _ = run("--refactor", cwd=self.root / "tests")
        self.assertEqual(code, 1)
        self.assertIn("With total = 500, it used to return 0. Now it returns 40.", out)
        self.assertEqual(self.git("status", "--porcelain").strip(), "M src/shop/price.py")
        self.assertEqual(run(cwd=self.root)[0], 0)

    def test_committed_renamed_and_json(self):
        self.git("mv", "src/shop/price.py", "src/shop/cost.py")
        self.write("src/shop/cost.py", OLD.replace(">=", ">"))
        self.git("add", ".")
        self.git("commit", "-qm", "second")
        code, out, _ = run("--json", "--base", "main", cwd=self.root)
        report = json.loads(out)[0]
        self.assertEqual((code, report["file"], report["surprises"]), (0, "src/shop/cost.py", 1))

    def test_expect(self):
        self.write("src/shop/price.py", OLD.replace(">=", ">"))
        self.assertEqual(run("--expect", "shipping: total == 500", cwd=self.root)[0], 0)
        self.assertEqual(run("--expect", "total == 501", cwd=self.root)[0], 1)

    def test_code_that_does_not_load_fails_a_strict_check(self):
        self.write("src/shop/price.py", "import not_a_real_package\n" + OLD.replace(">=", ">"))
        code, out, _ = run("--refactor", cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("ModuleNotFoundError", out)

    def test_a_crash_of_python_itself(self):
        self.write("src/shop/price.py", "import os\n\n\ndef stop(n: bool):\n    return 1\n")
        self.git("commit", "-qam", "x")
        self.write("src/shop/price.py", "import os\n\n\ndef stop(n: bool):\n    if n:\n        os._exit(1)\n    return 1\n")
        _, out, _ = run("--base", "HEAD", cwd=self.root)
        self.assertIn("With n = True, it used to return 1. Now it stops with Crash: Python itself stopped.", out)

    def test_messages(self):
        self.assertIn("can't find “nope”", run("--base", "nope", cwd=self.root)[2])
        self.assertEqual(run("--base=--output=x", cwd=self.root)[0], 2)
        with tempfile.TemporaryDirectory() as empty:
            self.assertIn("not a Git project", run(cwd=empty)[2])
            subprocess.run(["git", "init", "-q", empty], check=True)
            self.assertIn("no commits yet", run(cwd=empty)[2])

    def test_github_and_tests_file(self):
        self.write("src/shop/price.py", OLD.replace(">=", ">"))
        summary = self.root / "summary.md"
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
            _, out, _ = run("--github", "--tests", "kept.py", cwd=self.root)
        self.assertIn("::warning file=src/shop/price.py,line=4,title=shipping behaves differently::With total = 500", out)
        self.assertIn("| **difference** | `shipping(500)` | `returned 0` | `returned 40` |", summary.read_text("utf-8"))
        kept = (self.root / "kept.py").read_text("utf-8")
        self.assertIn("from shop.price import *", kept)
        self.assertIn("assert shipping(500) == 0", kept)


class Files(unittest.TestCase):
    def test_two_files_and_demo(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder, "a.py"), Path(folder, "b.py")
            a.write_text("def f(n: int): return n\n")
            b.write_text("def f(n: int): return abs(n)\n")
            self.assertIn("With n = -1, it used to return -1. Now it returns 1.", run(str(a), str(b))[1])
            self.assertIn("Can't read", run(str(a), str(Path(folder, "c.py")))[2])
            b.write_bytes(b"\xff\xfe\x00")
            self.assertIn("not UTF-8", run(str(a), str(b))[2])
        code, out, _ = run("demo", "--refactor")
        self.assertEqual(code, 1)
        self.assertIn("2 of 2", out)
        self.assertIn("shipping(500)", run("demo", "--markdown")[1])

    def test_rules(self):
        self.assertIsNone(rules(False, []))
        self.assertEqual(rules(False, ["a > 1", "f: b", "f: c", "g:"]), {"*": "a > 1", "f": "(b) or (c)", "g": True})
        self.assertEqual(rules(False, ["(x := a) > 1"]), {"*": "(x := a) > 1"})

    def test_markdown_can_not_be_broken_by_values(self):
        self.assertEqual(_code("a|b\n`c`"), "`` a\\|b `c` ``")
        evil = {"headline": "", "error": "`</details>`\n# hi", "functions": [], "added": [], "removed": [], "outside": False, "surprises": 0}
        self.assertNotIn("\n# hi", as_markdown([("a.py", evil)], True))


if __name__ == "__main__":
    unittest.main()
