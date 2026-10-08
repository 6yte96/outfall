/**
 * Browser smoke test for the static export.
 *
 * Static pages fail in ways `next build` cannot see: tabs wired to the wrong
 * element, placeholders that never highlight, a layout that overflows on a
 * phone. This drives the built output in a real browser and exits non-zero on
 * regression.
 *
 *   npm run build
 *   python3 -m http.server 8099 --directory out &
 *   npm i --no-save playwright && npx playwright install chromium
 *   node tools/smoke.cjs
 */

const { chromium } = require("playwright");

const URL = process.env.SMOKE_URL || "http://127.0.0.1:8099/";

let failures = 0;

function check(label, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${label}${detail ? ` — ${detail}` : ""}`);
  if (!ok) failures += 1;
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    permissions: ["clipboard-read", "clipboard-write"],
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("requestfailed", (r) => errors.push("request failed: " + r.url()));

  await page.goto(URL, { waitUntil: "networkidle" });
  await page.waitForTimeout(300);

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();

  console.log("\n[content]");
  check(
    "hero headline renders",
    clean(await page.textContent("h1")).includes("Frontier capability"),
    clean(await page.textContent("h1"))
  );
  check(
    "webfonts resolve over http",
    (await page.evaluate(() => document.fonts.status)) === "loaded"
  );

  console.log("\n[simulator]");
  // Two .gate-body panels: [0]=on-your-machine, [1]=what the model receives.
  const after = page.locator(".gate-body").nth(1);
  const code = clean(await after.textContent());
  check("tab 1 shows the code scenario", code.includes("[file]"), code);

  await page.click('button:has-text("Infrastructure")');
  await page.waitForTimeout(200);
  const infra = clean(await after.textContent());
  check("tab 2 swaps the payload", infra.includes("[ip]"), infra);

  await page.click('button:has-text("Third-party PII")');
  await page.waitForTimeout(200);
  const pii = clean(await after.textContent());
  check("tab 3 swaps the payload", pii.includes("[REDACTED:phone]"), pii);
  // The honesty feature: values the gate does NOT remove must be marked.
  check(
    "unremoved values are labelled as kept",
    (await page.locator(".chip.stays").count()) > 0,
    `${await page.locator(".chip.stays").count()} kept chip(s)`
  );
  check(
    "placeholders are highlighted",
    (await page.locator(".ph").count()) > 0,
    `${await page.locator(".ph").count()} highlighted`
  );
  check(
    "credential-stage placeholders styled distinctly",
    (await page.locator(".ph.cred").count()) === 1,
    `${await page.locator(".ph.cred").count()} cred-styled`
  );

  console.log("\n[interaction]");
  await page.click('button[aria-label="Copy install command"]');
  await page.waitForTimeout(250);
  const clip = await page.evaluate(() =>
    navigator.clipboard.readText().catch((e) => "ERR:" + e.message)
  );
  check("copy button writes the install command", clip.startsWith("uvx --from alone-router"), clip);
  check("copy shows feedback", (await page.locator(".cmd .copied").count()) === 1);

  await page.click("summary:has-text('Is a model involved')");
  await page.waitForTimeout(200);
  check("faq opens", (await page.locator("details[open]").count()) > 0);

  console.log("\n[layout]");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  const diag = await page.evaluate(() => {
    const docW = document.documentElement.clientWidth;
    const bad = [];
    document.querySelectorAll("*").forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.right > docW + 1 || r.left < -1) {
        bad.push({
          tag: el.tagName.toLowerCase(),
          cls: (el.className || "").toString().slice(0, 45),
          left: Math.round(r.left),
          right: Math.round(r.right),
        });
      }
    });
    return { overflow: document.documentElement.scrollWidth - docW, bad: bad.slice(0, 12) };
  });
  check("no horizontal overflow at 390px", diag.overflow <= 0, `${diag.overflow}px`);
  if (diag.overflow > 0) console.table(diag.bad);

  check("no JS errors or failed requests", errors.length === 0, errors.join("; ") || "none");

  await browser.close();

  if (failures) {
    console.error(`\n${failures} check(s) failed.`);
    process.exit(1);
  }
  console.log("\nAll checks passed.");
})();