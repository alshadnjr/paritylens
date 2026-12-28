"""Find what changed in a Git project, and run each version in its own process."""

from __future__ import annotations

import functools
import io
import json
import os
import queue
import subprocess
import sys
import tarfile
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .engine import changed, compare
from .runner import __file__ as RUNNER

ANSWER_SECONDS = 10
LOAD_SECONDS = 60


class Problem(Exception):
    """Something the person has to fix. The text is shown as it is."""


class ProcessSide:
    """One version of the code, in its own Python process."""

    def __init__(self, python: str, cwd: str, setup: dict):
        self.python, self.cwd, self.setup = python, cwd, setup
        self.process = None

    def load(self):
        env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
        self.process = subprocess.Popen(
            [self.python, RUNNER], cwd=self.cwd, env=env, text=True, encoding="utf-8",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.answers = queue.Queue()
        threading.Thread(target=self._listen, args=(self.process, self.answers), daemon=True).start()
        answer = self._ask(self.setup, LOAD_SECONDS)
        return {"slow": "it took more than a minute to load", "gone": "Python itself stopped"}.get(answer, answer)

    @staticmethod
    def _listen(process, answers):
        for line in process.stdout:
            answers.put(line)
        answers.put(None)

    def _ask(self, question, seconds):
        try:
            self.process.stdin.write(json.dumps(question) + "\n")
            self.process.stdin.flush()
            line = self.answers.get(timeout=seconds)
        except queue.Empty:
            return "slow"
        except OSError:
            return "gone"
        return "gone" if line is None else json.loads(line)

    def _again(self):
        self.close()
        self.load()

    def call(self, request):
        answer = self._ask(request, ANSWER_SECONDS)
        if isinstance(answer, dict):
            return answer
        self._again()
        end = {"ready": True, "end": "endless"} if answer == "slow" else {"ready": True, "end": "raise", "type": "Crash", "show": "Python itself stopped"}
        return {"type": None, "show": "", "value": None, "after": None, "after_show": [], "out": "", "lines": [], **end}

    def test(self, code):
        answer = self._ask({"test": code}, ANSWER_SECONDS)
        if answer in ("slow", "gone"):
            self._again()
        return answer

    def close(self):
        if self.process:
            self.process.kill()
            self.process.stdin.close()
            self.process.wait()
            self.process.stdout.close()
            self.process = None


def _git(root, *args, binary=False):
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    except FileNotFoundError:
        raise Problem("Git is not installed, or not on your PATH.") from None
    return done.stdout if binary else done.stdout.decode("utf-8", "surrogateescape").strip()


def _try_git(root, *args):
    try:
        return _git(root, *args)
    except subprocess.CalledProcessError:
        return None


def find_base(root, wanted: str | None) -> str:
    """The commit to compare with."""
    if wanted:
        if wanted.startswith("-") or not _try_git(root, "rev-parse", "--verify", "--quiet", f"{wanted}^{{commit}}"):
            raise Problem(f"Git can't find “{wanted}”. Fetch it first, or pass another --base.")
        return _try_git(root, "merge-base", "HEAD", wanted) or _git(root, "rev-parse", f"{wanted}^{{commit}}")
    if not _try_git(root, "rev-parse", "--verify", "--quiet", "HEAD"):
        raise Problem("This Git project has no commits yet, so there is no old version to compare with.")
    for name in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        if base := _try_git(root, "merge-base", "HEAD", name):
            return base
    return _git(root, "rev-parse", "HEAD")


def _is_test(path: str) -> bool:
    parts = Path(path).parts
    name = parts[-1]
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py" or bool({"tests", "test"} & set(parts[:-1]))


def changed_files(root, base) -> list[tuple[str, str]]:
    """Python files that exist in both versions and differ: (old path, new path)."""
    fields = _git(root, "diff", "--name-status", "-M", "-z", base, "--", "*.py", binary=True).decode("utf-8", "surrogateescape").split("\0")
    pairs, i = [], 0
    while i < len(fields) - 1:
        state = fields[i]
        if state[0] in "RC":
            pairs.append((fields[i + 1], fields[i + 2]))
            i += 3
        else:
            if state[0] == "M":
                pairs.append((fields[i + 1], fields[i + 1]))
            i += 2
    return [(old, new) for old, new in pairs if not _is_test(new)]


def _setup(tree: Path, file: str) -> dict:
    """How to import a file by its proper name."""
    path = (tree / file).resolve()
    tree = tree.resolve()
    parts, folder = [path.stem] if path.stem != "__init__" else [], path.parent
    while (folder / "__init__.py").exists() and folder != tree:
        parts.insert(0, folder.name)
        folder = folder.parent
    paths = dict.fromkeys([str(folder), str(tree), str(tree / "src")])
    roots = dict.fromkeys([str(tree), str((tree / file).parent)[: len(str(tree))]])
    return {"module": ".".join(parts) or path.stem, "paths": list(paths), "roots": list(roots)}


def _finder(tree: Path, file: str):
    """Reads the files that `file` imports from, if they belong to the project."""
    setup = _setup(tree, file)
    here = (tree / file).resolve().parent

    @functools.cache
    def find(module: str, level: int):
        folders = [here.joinpath(*[".."] * (level - 1))] if level else [Path(p) for p in setup["paths"]]
        for folder in folders:
            path = folder.joinpath(*module.split(".")) if module else folder
            for option in (path.with_suffix(".py") if module else path, path / "__init__.py"):
                if option.is_file():
                    try:
                        return option.read_text("utf-8")
                    except (OSError, UnicodeDecodeError):
                        return None
        return None

    return find


def find_python(root: Path) -> str:
    """The project's own Python, so its packages can be imported."""
    places = [os.environ.get("VIRTUAL_ENV"), root / ".venv", root / "venv"]
    for place in filter(None, places):
        for name in ("bin/python", "Scripts/python.exe"):
            if (Path(place) / name).exists():
                return str(Path(place) / name)
    return sys.executable


def _examples(root: Path, names: set[str]) -> list[str]:
    """Project files that call one of these functions, as a source of realistic inputs."""
    listed = _git(root, "ls-files", "-z", "--", "*.py", binary=True).decode("utf-8", "surrogateescape").split("\0")
    found = []
    for file in filter(None, listed[:3000]):
        try:
            text = (root / file).read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(f"{name}(" in text for name in names):
            try:
                compile(text, file, "exec", dont_inherit=True)
            except (SyntaxError, ValueError):
                continue
            found.append(text)
        if len(found) == 40:
            break
    return found


def compare_project(root: Path, base: str | None, python: str | None, progress, **options) -> list[tuple[str, dict]]:
    """Compare every changed Python file with its version in the base commit."""
    top = _try_git(root, "rev-parse", "--show-toplevel")
    if not top:
        raise Problem("This folder is not a Git project. Go to one, or give two files: paritylens old.py new.py")
    root = Path(top)
    commit = find_base(root, base)
    pairs = changed_files(root, commit)
    if not pairs:
        return []
    python = python or find_python(root)
    with tempfile.TemporaryDirectory(prefix="paritylens-") as folder:
        before = Path(folder)
        with tarfile.open(fileobj=io.BytesIO(_git(root, "archive", "--format=tar", commit, binary=True))) as archive:
            archive.extractall(before, filter="data")

        def one(pair):
            old, new = pair
            texts = [_read(before / old), _read(root / new)]
            setups = {"old": (before, _setup(before, old)), "new": (root, _setup(root, new))}

            def start(version, setups=setups):
                tree, setup = setups[version]
                return ProcessSide(python, str(tree), {**setup, "label": version})

            try:
                names = {n.split(".")[-1] for n in changed(*texts)["functions"]}
            except (SyntaxError, ValueError, RecursionError):
                names = set()
            examples = _examples(root, names) if names else []
            find = _finder(before, old)
            return new, compare(*texts, start=start, examples=examples, find=find, progress=lambda n: progress(new, n), **options)

        # The work happens in the child processes, so a few files can go at once.
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            return list(pool.map(one, pairs))


def compare_files(old: Path, new: Path, python: str | None, progress, **options) -> list[tuple[str, dict]]:
    """Compare two files on disk."""
    texts = {"old": _read(old), "new": _read(new)}
    folders = {"old": old.resolve().parent, "new": new.resolve().parent}

    def start(version):
        folder = str(folders[version])
        return ProcessSide(python or sys.executable, folder, {"source": texts[version], "paths": [folder], "label": version})

    return [(str(new), compare(texts["old"], texts["new"], start=start, progress=lambda n: progress(new, n), **options))]


def _read(path: Path) -> str:
    try:
        return path.read_text("utf-8-sig")
    except OSError as error:
        raise Problem(f"Can't read {path}: {error.strerror}.") from None
    except UnicodeDecodeError:
        raise Problem(f"Can't read {path}: it is not UTF-8 text.") from None
