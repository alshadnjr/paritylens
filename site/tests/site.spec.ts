import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const problems = new WeakMap<Page, string[]>();
test.beforeEach(async ({ page }) => {
  const list: string[] = [];
  problems.set(page, list);
  page.on("pageerror", (e) => list.push(e.message));
  page.on("console", (m) => m.type() === "error" && list.push(m.text()));
  page.on("request", (r) => {
    if (!/^(http:\/\/localhost:4173\/|data:|blob:)/.test(r.url())) list.push(`outside request: ${r.url()}`);
  });
  await page.goto("./");
  await expect(page.locator("#headline")).toBeVisible();
});
test.afterEach(({ page }) => expect(problems.get(page)).toEqual([]));

async function type(page: Page, side: "before" | "after", code: string) {
  await page.locator(`#${side} .cm-content`).fill(code);
}
async function compare(page: Page) {
  await page.locator("#run").click();
  await expect(page.locator("#results.fresh #headline")).toBeVisible({ timeout: 50_000 });
}

test("shows a recorded result at once, and the real one matches it", async ({ page }) => {
  const rows = page.locator(".fn > summary");
  await expect(page.locator("#headline")).toHaveText("2 of 3 changed functions now behave differently.");
  const before = await rows.allInnerTexts();
  await compare(page);
  expect(await rows.allInnerTexts()).toEqual(before);
  await expect(page.locator(".sentence").first()).toHaveText("With total = 500, it used to return 0. Now it returns 40.");
});

test("filters, opens rows and copies the test", async ({ page, context, browserName }) => {
  await expect(page.locator(".fn")).toHaveCount(3);
  await page.getByRole("button", { name: "No difference 1" }).click();
  await expect(page.locator(".fn:visible")).toHaveCount(1);
  await expect(page.locator(".fn:visible code").first()).toHaveText("average");
  await page.getByRole("button", { name: "All 3" }).click();
  await expect(page.locator(".fn:visible")).toHaveCount(3);
  await page.locator(".fn > summary").nth(1).click();
  await expect(page.locator(".fn").nth(1)).toHaveAttribute("open", "");
  if (browserName === "chromium") await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.locator(".fn .copy").first().click();
  await expect(page.locator(".fn .copy").first()).toHaveText(/Copied|Selected/);
  if (browserName === "chromium") expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("assert shipping(500) == 0");
});

test("a rule splits expected from surprise", async ({ page }) => {
  await page.getByRole("button", { name: "A new discount" }).click();
  await expect(page.locator("#rule")).toHaveValue("total > 1000");
  await compare(page);
  await expect(page.locator(".found-item h4").filter({ hasText: /^Surprise/ })).toHaveCount(1);
  await expect(page.locator(".found-item h4").filter({ hasText: /^Expected/ })).toHaveCount(1);
  await page.locator("#rule").fill(" ");
  await page.locator("#run").click();
  await expect(page.locator("#status")).toContainText("Write when the change is expected");
});

test("bad code, unsafe text and code that never ends are all handled", async ({ page }) => {
  await type(page, "before", "def f(s: str):\n    return '<img src=x onerror=alert(1)>' + s\n");
  await type(page, "after", "def f(s: str):\n    return (\n");
  await compare(page);
  await expect(page.locator("#headline")).toContainText("The new version is not valid Python on line 2");
  await type(page, "after", "def f(s: str):\n    return '<b>hi</b>' + s\n");
  await page.locator("#run").click();
  await expect(page.locator(".fn")).toHaveCount(1, { timeout: 20_000 });
  await expect(page.locator("#results img, #results b:not(.chip b)")).toHaveCount(0);
  await expect(page.locator(".cards")).toContainText("<img src=x onerror=alert(1)>");

  // Nothing inside Python can interrupt this one, so only Stop can.
  await type(page, "after", "def f(s: str):\n    return sum(iter(int, 1))\n");
  await page.locator("#run").click();
  await expect(page.locator("#status")).toContainText("Running both versions of f", { timeout: 20_000 });
  await page.locator("#stop").click();
  await expect(page.locator("#status")).toHaveText("Stopped.");
  await expect(page.locator("#run")).toBeEnabled();
  await type(page, "after", "def f(s: str):\n    return 1\n");
  await page.locator("#run").click();
  await expect(page.locator(".cards")).toContainText("returned 1", { timeout: 50_000 });
});

test("pasted code can't reach the network", async ({ page }) => {
  const call = (n: number) => `def f():\n    try:\n        import js\n        js.fetch("https://example.com/${n}")\n        return "sent"\n    except Exception:\n        return ${n}\n`;
  await type(page, "before", call(1));
  await type(page, "after", call(2));
  await compare(page);
  await expect(page.locator(".cards")).toContainText("returned 2");
});

test("a link brings the code but does not run it", async ({ page, context, browserName }) => {
  test.skip(browserName !== "chromium", "Reading the clipboard needs Chromium");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await type(page, "before", "def é(n):\n    return n\n");
  await type(page, "after", "def é(n):\n    return n + 1\n");
  await page.getByText("Nothing (refactor)").click();
  await page.locator("#share").click();
  await expect(page.locator("#status")).toContainText("holds both versions of your code");
  const link = await page.evaluate(() => navigator.clipboard.readText());
  await page.goto("about:blank");
  await page.goto(link);
  await expect(page.locator("#notice")).toContainText("Read it first");
  await expect(page.locator("#before .cm-content")).toContainText("def é(n)");
  await expect(page.locator("#intent input[value=none]")).toBeChecked();
  await expect(page.locator(".fn")).toHaveCount(0);
  await page.goto("about:blank");
  await page.goto(link.slice(0, -20));
  await expect(page.locator("#notice")).toContainText("damaged");
  await expect(page.locator(".fn")).toHaveCount(3);
});

test("the strip finds the difference and follows the keyboard", async ({ page }) => {
  await expect(page.locator("#reading")).toContainText("An order of exactly 500 now pays 40", { timeout: 8000 });
  await page.locator("#scrub").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#reading")).toContainText("Both versions agree");
  await expect(page.locator("#reading")).toContainText("501");
});

test("commands, theme, tabs and j/k work from the keyboard", async ({ page }) => {
  await page.keyboard.press("Control+k");
  await expect(page.locator("#commands")).toBeVisible();
  await page.keyboard.type("dark");
  await page.keyboard.press("Enter");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.locator("#theme").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.locator("#open-commands").click();
  await page.keyboard.type("zzz");
  await expect(page.locator("#command-list")).toHaveText("No command with that name.");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await expect(page.locator("#commands")).toBeHidden();
  await page.locator("#tab-0").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#panel-1")).toBeVisible();
  await expect(page.locator("#panel-0")).toBeHidden();
  await page.locator("#tab-2").click();
  await expect(page.locator("#panel-2")).toContainText("paritylens --refactor");
  await page.locator("#theme").focus();
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await expect(page.locator(".fn > summary").nth(1)).toBeFocused();
  await page.keyboard.press("k");
  await expect(page.locator(".fn > summary").first()).toBeFocused();
});

test("the story changes as you scroll, and every link goes somewhere", async ({ page }) => {
  for (let i = 0; i < 3; i++) {
    await page.locator("#steps li").nth(i).evaluate((li) => scrollTo({ top: li.getBoundingClientRect().top + scrollY - innerHeight * 0.45, behavior: "instant" }));
    await expect(page.locator("#stage")).toHaveAttribute("data-step", String(i));
  }
  for (const href of await page.locator("a[href^='#']").evaluateAll((all) => all.map((a) => a.getAttribute("href")!))) {
    await expect(page.locator(href)).toHaveCount(1);
  }
});

for (const theme of ["light", "dark"]) {
  test(`accessible and never wider than the screen, ${theme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme as "light" | "dark", reducedMotion: "reduce" });
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `at ${width}`).toBeLessThanOrEqual(0);
    }
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`)).toEqual([]);
  });
}

test("with reduced motion everything is simply there", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  await expect(page.locator("#reading")).toContainText("Here it is");
  await expect(page.locator("footer .big")).toHaveCSS("opacity", "1");
});

test("every example answers at once, and settings never move the buttons", async ({ page }) => {
  for (const name of ["A team’s best player", "A new discount", "A tidy-up at the checkout"]) {
    await page.getByRole("button", { name }).click();
    await expect(page.locator("#headline")).toBeVisible();
    await expect(page.getByRole("button", { name })).toHaveAttribute("aria-pressed", "true");
  }
  const place = async () => (await page.locator("#run").evaluate((e) => e.getBoundingClientRect().top + scrollY)).toFixed(0);
  const at = await place();
  await page.getByText("Nothing (refactor)").click();
  await expect(page.locator(".state.surprise").first()).toHaveText("Surprise");
  await expect(page.locator("#status")).toHaveText("");
  expect(await place()).toBe(at);
  await page.getByText("Some cases", { exact: true }).click();
  await expect(page.locator("#status")).toContainText("Your settings have changed");
  await expect(page.getByRole("button", { name: "A tidy-up at the checkout" })).toHaveAttribute("aria-pressed", "true");
  expect(await place()).toBe(at);
  await page.getByText("Show everything").click();
  await expect(page.locator("#status")).toHaveText("");
  await page.locator("#after .cm-content").fill("x = 1");
  await expect(page.locator("#status")).toContainText("The code has changed");
});

test("a refused copy still gives a link you can take", async ({ page }) => {
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { value: { writeText: () => Promise.reject(new Error("no")) } }));
  await page.locator("#share").click();
  await expect(page.locator("#link")).toBeFocused();
  await expect(page.locator("#link")).toHaveValue(/#c=/);
  await page.locator(".fn .copy").first().click();
  expect(await page.evaluate(() => getSelection()!.toString())).toContain("def test_shipping");
});

test("your own code starts from empty boxes", async ({ page }) => {
  await page.getByRole("button", { name: "Use my own code" }).click();
  await expect(page.locator("#before .cm-content")).toBeFocused();
  await expect(page.locator("#before .cm-placeholder")).toHaveText("Paste the old version here");
  await page.locator("#run").click();
  await expect(page.locator("#status")).toContainText("Paste both versions first");
  await type(page, "before", "import numpy\n\ndef f(n: int):\n    return n\n");
  await type(page, "after", "import numpy\n\ndef f(n: int):\n    return n + 1\n");
  await compare(page);
  await expect(page.locator("#headline")).toContainText("numpy");
  await expect(page.locator("#results")).toBeInViewport();
});
