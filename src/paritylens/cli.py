"""The `paritylens` command."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import __version__
from .project import Problem, compare_files, compare_project

DEMO_OLD = '''def refund(amount, paid):
    """How much money goes back to the customer."""
    if amount > paid:
        raise ValueError("Refund is larger than the payment")
    return amount


def shipping(total):
    if total >= 500:
        return 0
    return 40
'''
DEMO_NEW = '''def refund(amount, paid):
    """How much money goes back to the customer."""
    return amount


def shipping(total):
    return 0 if total > 500 else 40
'''


def rules(refactor: bool, expect: list[str]):
    """--expect "amount > 100" is for every function, --expect "name: rule" for one, "name:" for all of it."""
    if refactor or not expect:
        return None
    out = {}
    for text in expect:
        named = re.match(r"^\s*([A-Za-z_][\w.]*)\s*:(?!=)\s*(.*)$", text, re.S)
        name, rule = named.groups() if named else ("*", text)
        rule = rule.strip() or True
        if name in out and rule is not True and out[name] is not True:
            rule = f"({out[name]}) or ({rule})"
        out[name] = rule
    return out


# --- Showing results ---------------------------------------------------------------------------------

OUTSIDE = "Code outside functions also changed. It was not compared."


def _tag(finding, strict) -> str:
    """Only a promise can be broken, so without one a difference is just a difference."""
    return "expected" if finding["expected"] else "surprise" if strict else "difference"


def as_text(reports, color: bool, strict: bool) -> str:
    paint = lambda code, text: f"\033[{code}m{text}\033[0m" if color else text  # noqa: E731
    out = []
    for file, report in reports:
        out += ["", paint("1", file), "  " + report["headline"]]
        for f in report["functions"]:
            word = "changed" if f["verdict"] == "signature" else f["verdict"]
            mark = paint({"same": "32", "changed": "33"}.get(word, "2"), word)
            out += ["", f"  {paint('1', f['name'])}  {mark}"]
            if f["signature"]:
                out.append(f"    Its parameters changed: {f['signature']}.")
            for finding in f["findings"]:
                out.append(f"    {paint('2' if finding['expected'] else '31', _tag(finding, strict))}, {_count(finding, f)}")
                out += [f"      {e['text']}" for e in finding["examples"]]
            if f["note"]:
                out.append(f"    {f['note']}")
            if f["compared"]:
                out.append("    " + paint("2", _reach(f)))
        for word in ("added", "removed"):
            if report[word]:
                out += ["", f"  {word.capitalize()}: {', '.join(report[word])}"]
        if report["outside"] and report["functions"]:
            out += ["", f"  {OUTSIDE}"]
    return "\n".join(out).lstrip("\n") + "\n"


def _count(finding, f) -> str:
    return f"seen on {finding['count']} of {f['compared']} inputs"


def _reach(f) -> str:
    text = f"Compared on {f['compared']} input{'' if f['compared'] == 1 else 's'}, which ran {f['reached']} of the {f['lines']} lines in the new version."
    if f["missed"]:
        text += f" Not reached: line {', '.join(map(str, f['missed'][:8]))}{' and more' if len(f['missed']) > 8 else ''}."
    return text


def _code(text) -> str:
    """Inline code that can't break out of a Markdown table, whatever the text holds."""
    text = re.sub(r"\s+", " ", str(text)).replace("|", "\\|")
    fence = "`" * (max((len(m) for m in re.findall("`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") or not text.strip() else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def as_markdown(reports, strict: bool) -> str:
    out = ["## ParityLens"]
    if not reports:
        out.append("No Python file changed.")
    for file, report in reports:
        out += ["", f"### {_code(file)}", _code(report["error"]) if report["error"] else report["headline"]]
        rows, notes, tests = [], [], []
        for f in report["functions"]:
            if f["signature"]:
                notes.append(f"- {_code(f['name'])}: its parameters changed, {f['signature']}.")
            for finding in f["findings"]:
                first = finding["examples"][0]
                tag = "expected" if finding["expected"] else f"**{_tag(finding, strict)}**"
                rows.append(f"| {tag} | {_code(first['call'])} | {_code(first['old'])} | {_code(first['new'])} |")
                tests += [e["test"] for e in finding["examples"] if e["test"]]
            if f["note"]:
                notes.append(f"- {_code(f['name'])}: {_code(f['note'])}")
            if f["compared"]:
                notes.append(f"- {_code(f['name'])}: {_reach(f)}")
        if report["outside"] and report["functions"]:
            notes.append(f"- {OUTSIDE}")
        if rows:
            out += ["", "| | Input | Before | Now |", "|---|---|---|---|", *rows]
        if notes:
            out += ["", *notes]
        if tests:
            body = "import pytest\n\n\n" + "\n\n".join(tests)
            fence = "`" * max(3, *(len(m) + 1 for m in re.findall("`+", body)), 3)
            out += ["", "<details><summary>Tests that keep the old behaviour</summary>", "", f"{fence}python", body.rstrip(), fence, "", "</details>"]
    out += ["", "<sub>No difference found is good evidence, not proof. Inputs are samples.</sub>"]
    return "\n".join(out) + "\n"


def annotations(reports):
    """GitHub shows these on the changed lines of the pull request."""
    safe = lambda t: str(t).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")  # noqa: E731
    prop = lambda t: safe(t).replace(":", "%3A").replace(",", "%2C")  # noqa: E731
    for file, report in reports:
        if report["error"]:
            yield f"::warning file={prop(file)},title=ParityLens::{safe(report['error'])}"
        for f in report["functions"]:
            for finding in f["findings"]:
                if not finding["expected"]:
                    yield f"::warning file={prop(file)},line={f['line']},title={prop(f['name'])} behaves differently::{safe(finding['examples'][0]['text'])}"


def tests_file(reports) -> str:
    out = ['"""Written by ParityLens. Each test holds the old behaviour in place."""', "", "import pytest", ""]
    for file, report in reports:
        tests = [e["test"] for f in report["functions"] for x in f["findings"] if not x["expected"] for e in x["examples"] if e["test"]]
        if tests:
            module = ".".join(Path(file).with_suffix("").parts).removeprefix("src.")
            private = sorted({name for f in report["functions"] if (name := f["name"].split(".")[0]).startswith("_") and f["findings"]})
            out += [f"from {module} import *  # noqa: F403  Check this path"]
            out += [f"from {module} import {', '.join(private)}"] if private else []
            out += ["", "", "\n\n".join(tests)]
    return "\n".join(out)


# --- Running -----------------------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="paritylens",
        description="Runs the old and new version of your Python code on the same inputs and shows where they differ.",
        epilog="With no files, compares your work with the branch it started from. Your functions really run, so use it on code you trust.",
    )
    p.add_argument("files", nargs="*", metavar="FILE", help="two files, old then new. Or the word: demo")
    p.add_argument("--base", metavar="REF", help="branch or commit to compare with")
    p.add_argument("--refactor", action="store_true", help="nothing should change: any difference fails")
    p.add_argument("--expect", action="append", default=[], metavar="RULE",
                   help='where change is expected, such as "amount > 100" or "refund: amount > paid". Any other difference fails')
    p.add_argument("--only", action="append", metavar="NAME", help="check only this function")
    p.add_argument("--json", action="store_true", help="print the full result as JSON")
    p.add_argument("--markdown", action="store_true", help="print a Markdown report")
    p.add_argument("--github", action="store_true", help="write the report into a GitHub Actions run")
    p.add_argument("--tests", metavar="FILE", help="save tests that hold the old behaviour in place")
    p.add_argument("--python", metavar="PATH", help="Python that has your project's packages")
    p.add_argument("--cases", type=int, default=500, help="inputs per function (default 500)")
    p.add_argument("--seconds", type=float, default=4, help="most time per function (default 4)")
    p.add_argument("--version", action="version", version=f"paritylens {__version__}")
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = parser()
    args = p.parse_args(argv)
    if args.refactor and args.expect:
        p.error("use --refactor or --expect, not both")
    if args.cases < 1 or args.seconds <= 0:
        p.error("--cases and --seconds must be more than 0")
    strict = bool(args.refactor or args.expect)
    live = sys.stderr.isatty()

    def progress(file, name):
        if live:
            print(f"\r\033[KChecking {name}", end="", file=sys.stderr, flush=True)

    options = {"expect": rules(args.refactor, args.expect), "only": args.only, "cases": args.cases, "seconds": args.seconds}
    try:
        if args.files == ["demo"]:
            from .engine import compare

            reports = [("shop.py", compare(DEMO_OLD, DEMO_NEW, **options))]
        elif len(args.files) == 2:
            reports = compare_files(Path(args.files[0]), Path(args.files[1]), args.python, progress, **options)
        elif args.files:
            p.error("give two files, old then new, or none to compare your Git changes")
        else:
            reports = compare_project(Path.cwd(), args.base, args.python, progress, **options)
    except Problem as problem:
        print(f"paritylens: {problem}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        if live:
            print("\r\033[K", end="", file=sys.stderr, flush=True)

    if args.json:
        print(json.dumps([{"file": str(f), **r} for f, r in reports], indent=2, ensure_ascii=False))
    elif args.markdown:
        print(as_markdown(reports, strict), end="")
    elif reports:
        print(as_text(reports, sys.stdout.isatty() and "NO_COLOR" not in os.environ, strict), end="")
    else:
        print("No Python file changed, so there is nothing to compare.")
    if args.github:
        for line in annotations(reports):
            print(line)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf-8") as file:
                file.write(as_markdown(reports, strict)[:900_000])
    if args.tests:
        Path(args.tests).write_text(tests_file(reports), encoding="utf-8")
    return 1 if strict and any(r["surprises"] or r["error"] for _, r in reports) else 0
