<div align="center">

# ParityLens

**See what a code change really does.**

ParityLens runs the old and the new version of your Python on the same inputs.<br>
Then it shows you the simplest input where they differ.

[**Try it in your browser**](https://alshadnjr.github.io/paritylens/) · [Install](#install) · [GitHub check](#check-every-pull-request) · [How it works](#how-it-works) · [Limits](#what-it-cant-tell-you)

[![CI](https://github.com/alshadnjr/paritylens/actions/workflows/ci.yml/badge.svg)](https://github.com/alshadnjr/paritylens/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-51544c)
![No dependencies](https://img.shields.io/badge/dependencies-0-51544c)
[![MIT licence](https://img.shields.io/badge/licence-MIT-51544c)](LICENSE)

<img src="docs/strip.svg" width="100%" alt="Two rows of bars, before and after a small change. They differ at one place: a total of 500, which used to ship free and now costs 40.">

</div>

A diff shows which lines changed. It does not show what the program now does differently. That gap is wide when an AI tool rewrites forty lines and says "no change in behaviour".

ParityLens checks that sentence by running the code:

```text
shipping  changed
  surprise, seen on 2 of 500 inputs
    With total = 500, it used to return 0. Now it returns 40.
```

There is no model behind it, no API key and no account. Nothing leaves your computer.

## Try it

Open [the website](https://alshadnjr.github.io/paritylens/), paste two versions of a function and press **Compare**. Python itself runs inside the page, so your code stays in your browser tab.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/result-dark.png">
  <img src="docs/result-light.png" alt="The website with two versions of a checkout file side by side. Below them: 2 of 3 changed functions now behave differently.">
</picture>

## Install

You need Python 3.11 or newer.

```bash
pipx install git+https://github.com/alshadnjr/paritylens
paritylens demo
```

Then, inside any Git project:

```bash
paritylens                          # compare your work with the branch it started from
paritylens old.py new.py            # or compare two files
```

## Say what you meant to change

A difference is only a problem if you didn't mean it. Tell ParityLens what you meant, and it sorts the differences into **expected** and **surprise**. Surprises make the command fail, so scripts can rely on it.

| You meant to | Run |
|---|---|
| Change nothing | `paritylens --refactor` |
| Change some inputs | `paritylens --expect "total > 1000"` |
| Change one function's inputs | `paritylens --expect "refund: amount > paid"` |
| Change all of one function | `paritylens --expect "refund:"` |

A rule is a Python expression that uses the function's own parameter names.

Here a discount was meant for orders over 1000. The rule holds, and ParityLens still finds that small totals are now rounded too:

```text
surprise, seen on 72 of 500 inputs
  With total = 4.996, it used to return 4.996. Now it returns 5.0.
expected, seen on 6 of 500 inputs
  With total = 1001.0, it used to return 1001.0. Now it returns 950.95.
```

## Check every pull request

Add one file, `.github/workflows/paritylens.yml`:

```yaml
name: ParityLens
on: pull_request
permissions:
  contents: read
jobs:
  compare:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          persist-credentials: false
      # Install your project here if its code needs other packages.
      - uses: alshadnjr/paritylens@main
```

Each run gets a report, and each changed function that behaves differently gets a note in the pull request. The check only fails if you ask it to:

| Input | What it does |
|---|---|
| `refactor: true` | Any difference fails the check |
| `expect: \|` and one rule per line | Any difference outside the rules fails the check |
| `base` | Branch or commit to compare with. The default is the branch the pull request goes into |
| `python` | Python that has your project's packages. The default is the one on the path |

It needs read access only. To hold it to one version, use a commit id in place of `main`.

## Use it with an AI coding tool

Put this in `AGENTS.md`, `CLAUDE.md` or the file your tool reads:

```text
After you edit Python code, run `paritylens --refactor`.
If I asked for a change in behaviour, run
`paritylens --expect "RULE"` instead, where RULE says
which inputs should change.
Show me every surprise before you call the work done.
```

`--json` gives the full result to a script. `--tests kept.py` saves a test for each surprise that holds the old behaviour in place.

## What it found in real releases

We ran it on published versions of three packages, with nothing set up by hand.

| Package | Input | Before | Now |
|---|---|---|---|
| humanize 4.9.0 to 4.12.3 | `metric(0.0, precision=0)` | stopped with `ValueError` | returned `'0'` |
| humanize 4.9.0 to 4.12.3 | `activate('en')` | stopped with `FileNotFoundError` | returned a translation object |
| packaging 23.2 to 24.2 | `_have_compatible_abi('', ['riscv64'])` | returned `False` | returned `True` |
| packaging 23.2 to 24.2 | `_version_split('')` | returned `['']` | returned `['0', '']` |
| inflection 0.4.0 to 0.5.1 | every changed function | | no difference found |

These are changes, not bugs. Some are clearly fixes. The point is that you can see them without reading the diff.

## How it works

1. **Read the change.** It compares the two versions as code, not as text, so comments and formatting don't count. If a limit moves from 500 to 499, every function that uses the limit is checked too.
2. **Make inputs.** They come from your type hints, from calls already in your project, and from the numbers and words in the code. Values next to a limit are tried first. Inputs that reach new lines are used to make more.
3. **Run both versions.** Each gets its own process and its own copy of every input. It compares what was returned, what was raised, what was printed and whether the input itself was changed.
4. **Leave out noise.** If a function gives different answers to the same input, because of the time for example, it is reported as unsteady and not as changed. Random numbers get the same start in both versions.
5. **Find the simplest proof.** It keeps removing parts of the input while the two versions still disagree.

It reads functions, methods, dataclasses, async functions and generators. Results say how many inputs were tried and which lines were never reached.

## What it can't tell you

- **That code is right.** It compares two versions. If both have the same fault, it sees no difference.
- **That nothing changed, for certain.** Inputs are samples. "No difference" is good evidence, not proof.
- **What a script prints.** Only functions are compared. When code outside them changed, it says so.
- **What a database or a website would do.** Calls that write files or use the network are stopped, and the function is marked as not checked.
- **Anything about code you don't trust.** Your functions really run. The stop on files and network prevents accidents, not attacks. For a stranger's code, use the website, which runs it inside the browser's own sandbox.

## Other tools

Comparing two versions by running them is an old idea, called differential testing, and other tools do it too. [Hypothesis](https://github.com/HypothesisWorks/hypothesis) is the better choice when you can write down what must always be true. ParityLens is for the moment before that: you have a change in front of you and want to know what it does, with no tests to write first.

## Work on it

```bash
git clone https://github.com/alshadnjr/paritylens && cd paritylens
PYTHONPATH=src python -m unittest discover tests    # engine and command

cd site && npm ci
npm run dev                                         # website
npm run build && npm test                           # website, in five browsers
```

| Folder | What is in it |
|---|---|
| `src/paritylens` | The engine and the command. Standard library only |
| `site` | The website. TypeScript, CodeMirror and Pyodide, no framework |
| `examples` | The three examples shown on the website |
| `tools/record.py` | Records the results the website shows first. CI fails if they stop matching the engine |

Found a wrong result? Please [open an issue](https://github.com/alshadnjr/paritylens/issues) with both versions of the function. A link from the website's **Copy link** button holds everything needed, including the code, so use it only for code you can share.

## Licence

[MIT](LICENSE). Made by [Alshadh](https://github.com/alshadnjr).
