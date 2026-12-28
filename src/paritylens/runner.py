"""Runs one version of the code and writes down everything it did.

This file stands alone on purpose. The command starts it as a separate process with the
Python of the project being checked, so it can't import the rest of ParityLens.
"""

import contextlib
import datetime
import decimal
import enum
import fractions
import importlib
import io
import json
import os
import pathlib
import random
import re
import sys
import time
import types
import warnings

STEPS = 100_000  # Lines of code one call may run before we say it never finishes.
NODES = 3_000  # Parts of one result that are compared.
SHOW = 160  # Characters of a result that are shown.
EXTRAS = {
    "Decimal": decimal.Decimal,
    "Fraction": fractions.Fraction,
    "date": datetime.date,
    "datetime": datetime.datetime,
    "timedelta": datetime.timedelta,
    "Path": pathlib.PurePosixPath,
    "SimpleNamespace": types.SimpleNamespace,
}


class TooLong(BaseException):
    """The call ran more lines than allowed."""


class Blocked(Exception):
    """The call tried to touch something outside itself."""


# --- The guard -------------------------------------------------------------------------------
# Functions are called with made-up inputs, so one that deletes a file or sends a request must
# not get through. This stops accidents. It is not a wall against code that means harm.

BLOCK = (
    "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.remove", "os.rename",
    "os.rmdir", "os.mkdir", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.chown", "os.chflags", "os.kill",
    "os.killpg", "os.startfile", "os.utime", "os.setxattr", "os.removexattr", "os.lockf", "shutil.", "subprocess.",
    "socket.", "signal.pthread_kill", "tempfile.", "sqlite3.connect", "ftplib.", "smtplib.", "imaplib.", "poplib.",
    "nntplib.", "telnetlib.", "urllib.Request", "http.client.", "webbrowser.", "winreg.", "msvcrt.", "syslog.", "pty.",
)
_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_guard = {"on": False, "hit": None, "installed": False}


def _audit(event, args):
    if not _guard["on"]:
        return
    if event == "open":
        path, mode, flags = args
        writes = any(c in mode for c in "wax+") if isinstance(mode, str) else bool((flags or 0) & _WRITE)
        if not writes or path == os.devnull:
            return
        what = "write a file"
    elif event == "socket.__new__" or not event.startswith(BLOCK):
        return
    else:
        what = "use the network" if event.startswith(("socket.", "urllib", "http", "ftp", "smtp")) else f"use {event}"
    _guard["hit"] = what
    raise Blocked(f"ParityLens stopped this call: it tried to {what}")


@contextlib.contextmanager
def guarded():
    if not _guard["installed"]:
        sys.addaudithook(_audit)
        _guard["installed"] = True
    saved = sys.stdout, sys.stderr, sys.stdin, time.sleep
    out = io.StringIO()
    sys.stdout = sys.stderr = out
    sys.stdin = io.StringIO("")
    time.sleep = lambda seconds: None
    _guard.update(on=True, hit=None)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield out
    finally:
        _guard["on"] = False
        sys.stdout, sys.stderr, sys.stdin, time.sleep = saved


# --- Describing results ------------------------------------------------------------------------


def describe(value):
    """A plain, comparable picture of a value: nested lists that start with a type name."""
    left = [NODES]
    open_now = set()

    def walk(v):
        left[0] -= 1
        if left[0] < 0:
            return ["cut"]
        kind = type(v)
        name = kind.__qualname__
        if v is None or kind in (bool, str, bytes, complex):
            return [name, repr(v)]
        if kind is int:
            return [name, repr(v) if v.bit_length() < 4000 else hex(v)]
        if kind is float:
            return ["float", repr(v)]
        if isinstance(v, enum.Enum):
            return [name, v.name]
        if isinstance(v, (type, types.FunctionType, types.BuiltinFunctionType, types.MethodType, types.ModuleType)):
            return ["reference", getattr(v, "__qualname__", None) or getattr(v, "__name__", name)]
        if id(v) in open_now:
            return ["loop"]
        open_now.add(id(v))
        try:
            if isinstance(v, (list, tuple)):
                return [name, [walk(i) for i in v]]
            if isinstance(v, (set, frozenset)):
                return [name, sorted((walk(i) for i in v), key=json.dumps)]
            if isinstance(v, dict):
                return [name, sorted(([walk(k), walk(i)] for k, i in v.items()), key=lambda p: json.dumps(p[0]))]
            if isinstance(v, BaseException):
                return [name, str(v)]
            if hasattr(kind, "__next__"):
                return ["iterator", [walk(i) for i in v]]
            slots = {s for k in kind.__mro__ for s in getattr(k, "__slots__", ()) if isinstance(s, str)}
            state = {**getattr(v, "__dict__", {}), **{s: getattr(v, s) for s in slots if s != "__dict__" and hasattr(v, s)}}
            if state and kind.__module__ not in ("decimal", "fractions", "datetime", "pathlib"):
                return [name, [[["str", repr(k)], walk(state[k])] for k in sorted(state, key=str)]]
            return [name, plain(v)]
        finally:
            open_now.discard(id(v))

    return walk(value)


def no_address(text):
    return re.sub(r" at 0x[0-9a-fA-F]+", "", text)


def plain(value):
    try:
        return no_address(repr(value))
    except Exception:
        return f"a {type(value).__qualname__} object"


def show(value, picture):
    if picture[0] == "iterator":
        return cut("the items " + ", ".join(p[1] if isinstance(p[1], str) else p[0] for p in picture[1]) if picture[1] else "no items")
    return cut(plain(value))


def cut(text):
    text = str(text)
    return text if len(text) <= SHOW else text[: SHOW - 1] + "…"


def finish(value):
    """Run a coroutine to its end. One that waits for the outside world is not run."""
    if not isinstance(value, types.CoroutineType):
        return value
    try:
        value.send(None)
    except StopIteration as done:
        return done.value
    value.close()
    _guard["hit"] = "wait for something outside"
    raise Blocked("it waits for something outside")


# --- One version of the code -------------------------------------------------------------------


class Runner:
    """Loads one version, then answers calls to it."""

    def __init__(self, source=None, module=None, label="subject"):
        self.source, self.module, self.label = source, module, label
        self.names, self.file = {}, f"<{label}>"

    def load(self):
        """Run the file once. Returns what went wrong, or None."""
        with guarded():
            try:
                if self.source is not None:
                    subject = types.ModuleType(f"_paritylens_{self.label}")
                    sys.modules[subject.__name__] = subject
                    self._trace_on()
                    exec(compile(self.source, self.file, "exec"), subject.__dict__)
                else:
                    subject = importlib.import_module(self.module)
                    self.file = subject.__file__
            except BaseException as error:
                return cut(f"{type(error).__name__}: {error}")
            finally:
                sys.settrace(None)
        self.names = {**EXTRAS, **subject.__dict__}
        return None

    def _trace_on(self):
        steps, file, lines = [0], self.file, set()

        def trace(frame, event, arg):
            if event == "line":
                steps[0] += 1
                if steps[0] > STEPS:
                    raise TooLong
                if frame.f_code.co_filename == file:
                    lines.add(frame.f_lineno)
            return trace

        sys.settrace(trace)
        return lines

    def call(self, request):
        """Make one call and return what it did, as plain data."""
        make = lambda code: eval(code, dict(self.names))  # noqa: E731
        seen = {"ready": False, "end": "return", "type": None, "show": "", "value": None, "after": None, "out": ""}
        random.seed(0)
        with guarded() as out:
            lines = self._trace_on()
            try:
                owner = make(request["self"]) if request.get("self") else None
                args = [make(code) for code in request["args"]]
                kwargs = {k: make(code) for k, code in request["kwargs"].items()}
                seen["ready"] = True
                target = make(request["name"]) if owner is None else getattr(type(owner), request["name"])
                if isinstance(target, property):
                    result = finish(target.fget(owner))
                elif owner is None:
                    result = finish(target(*args, **kwargs))
                else:
                    result = finish(getattr(owner, request["name"])(*args, **kwargs))
                picture = describe(result)
                sys.settrace(None)
                seen.update(type=picture[0], value=picture, show=show(result, picture))
                seen["after"] = describe([owner, args, kwargs])
                seen["after_show"] = [cut(plain(v)) for v in [*args, *kwargs.values()]]
                if owner is not None:
                    seen["after_show"].append(cut(plain(vars(owner) if hasattr(owner, "__dict__") else owner)))
            except TooLong:
                seen["end"] = "endless"
            except BaseException as error:
                try:
                    text = cut(no_address(str(error)))
                except Exception:
                    text = ""
                seen.update(end="raise", type=type(error).__qualname__, show=text)
            finally:
                sys.settrace(None)
            seen["out"] = out.getvalue()[:2000]
        if _guard["hit"]:
            seen.update(end="blocked", show=_guard["hit"])
        seen["lines"] = sorted(lines)
        return seen

    def test(self, code):
        """Is this rule true? Returns True, False, or a text that says why it can't be answered."""
        with guarded():
            try:
                self._trace_on()
                return bool(eval(code, dict(self.names)))
            except BaseException as error:
                return cut(f"{type(error).__name__}: {error}")
            finally:
                sys.settrace(None)

    def close(self):
        sys.modules.pop(f"_paritylens_{self.label}", None)


def _limit_memory():
    try:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = 4 * 1024**3
        if sys.platform == "linux" and (hard == resource.RLIM_INFINITY or hard > limit):
            resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    except (ImportError, ValueError, OSError):
        pass


def main():
    # Keep the real output for answers, so nothing the code prints can be mistaken for one.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    questions = os.fdopen(os.dup(0), "r", encoding="utf-8")
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(null, 1)
    setup = json.loads(questions.readline())
    sys.path[:] = setup["paths"] + [p for p in sys.path if p != os.path.dirname(os.path.abspath(__file__))]
    sys.dont_write_bytecode = True
    _limit_memory()
    runner = Runner(setup.get("source"), setup.get("module"), setup.get("label", "subject"))
    write, flush = answers.write, answers.flush
    # The two versions live in different folders. That alone is not a difference.
    roots = {form for root in setup.get("roots", ()) for form in (json.dumps(root)[1:-1], json.dumps(json.dumps(root)[1:-1])[1:-1])}

    def dumps(answer):
        text = json.dumps(answer)
        for root in sorted(roots, key=len, reverse=True):
            text = text.replace(root, "<project>")
        return text

    write(dumps(runner.load()) + "\n")
    flush()
    for line in questions:
        request = json.loads(line)
        answer = runner.test(request["test"]) if "test" in request else runner.call(request)
        write(dumps(answer) + "\n")
        flush()
    os._exit(0)


if __name__ == "__main__":
    main()
