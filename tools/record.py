"""Records what the engine really does, for the website to show before Python has loaded.

Run it after changing the engine or an example. With --check it only compares, which CI uses.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from paritylens import engine  # noqa: E402

OUT = ROOT / "site" / "src" / "recorded.json"
BILL_OLD = "def bill(items):\n    return sum(i['price'] * i['qty'] for i in items)\n"
BILL_NEW = "def bill(items):\n    return sum(i['price'] * max(i['qty'], 1) for i in items)\n"


def example(name):
    return [(ROOT / "examples" / f"{name}_{when}.py").read_text("utf-8") for when in ("before", "after")]


def story():
    """Every input tried on the discount example, and the way from a messy bill to a simple one."""
    tried, ladder = [], []
    run, shrink = engine._Check.run, engine._Check.shrink

    def watch_run(self, case, sides=None):
        old, new = run(self, case, sides)
        if self.name == "discount" and len(tried) < 240:
            tried.append(int(engine.difference(old, new) is not None))
        return old, new

    def watch_shrink(self, case, kind, expected):
        # A messy input picked by hand, so there is something to see. The steps are the engine's own.
        messy = {("arg", "items"): [{"price": 412.5, "qty": -87}, {"price": 0.1, "qty": 3}, {"price": -20, "qty": 0}]}
        ladder.append(self.code(messy))
        expected_answer = self.expected

        def note(trial):
            ladder.append(self.code(trial))
            return expected_answer(trial)

        self.expected = note
        try:
            return shrink(self, messy, kind, expected)
        finally:
            self.expected = expected_answer

    engine._Check.run = watch_run
    try:
        engine.compare(*example("discount"), seconds=60)
        engine._Check.shrink = watch_shrink
        report = engine.compare(BILL_OLD, BILL_NEW, cases=240, seconds=60)
    finally:
        engine._Check.run, engine._Check.shrink = run, shrink
    first = report["functions"][0]["findings"][0]["examples"][0]
    kept = [step for i, step in enumerate(ladder) if step not in ladder[:i]]
    if len(kept) > 6:
        kept = [*kept[:2], *kept[2:-2][:: max(1, (len(kept) - 4) // 2)][:2], *kept[-2:]]
    return {"tried": "".join(map(str, tried)), "ladder": kept, "old": first["old"], "new": first["new"], "call": first["call"]}


def record():
    # In the order the website lists them. The discount example comes with its rule.
    rules = {"checkout": None, "discount": "total > 1000", "roster": None}
    return {"reports": [engine.compare(*example(name), expect=rule, seconds=60) for name, rule in rules.items()], "story": story()}


def main():
    text = json.dumps(record(), indent=1, ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        if OUT.read_text("utf-8") != text:
            sys.exit("The website shows old results. Run: python tools/record.py")
        print("The website shows what the engine really does.")
    else:
        OUT.write_text(text, "utf-8")


if __name__ == "__main__":
    main()
