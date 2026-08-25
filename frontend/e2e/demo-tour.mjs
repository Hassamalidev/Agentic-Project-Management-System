/** Signs in as each demo role and captures what that role actually sees. */
import { chromium } from "playwright";

const SPA = "http://localhost:5173";
const OUT = process.argv[2] ?? "./shots";
const PASSWORD = "demo-password-2026";
const ROLES = [
  ["admin@example.com", "admin"],
  ["pm@example.com", "pm"],
  ["dev@example.com", "developer"],
  ["client@example.com", "client"],
  ["hr@example.com", "hr"],
];

const browser = await chromium.launch();
const summary = [];

for (const [email, label] of ROLES) {
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 950 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));

  await page.goto(`${SPA}/login`, { waitUntil: "domcontentloaded" });
  await page.fill('input[name="email"]', email);
  await page.fill('input[name="password"]', PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL(`${SPA}/`, { timeout: 25000 });
  await page.waitForSelector(".stat-value", { timeout: 25000 });

  const nav = await page.$$eval(".nav-link", (els) => els.map((e) => e.textContent.trim()));
  // Effective-permission count now lives on the access page.
  await page.goto(`${SPA}/access`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(".stat-value", { timeout: 25000 });
  const permCount = await page.$eval(
    ".grid-3 .stat:nth-child(2) .stat-value",
    (e) => e.textContent.trim(),
  );

  let boardCards = "n/a";
  let draggable = "n/a";
  if (nav.includes("Projects")) {
    await page.goto(`${SPA}/projects`, { waitUntil: "domcontentloaded" });
    // Wait for the list to settle rather than guessing: a card, or the empty
    // state that means this role genuinely has no projects.
    await page
      .waitForFunction(
        () =>
          document.querySelector(".project-card") !== null ||
          document.querySelector(".empty-state") !== null,
        { timeout: 25000 },
      )
      .catch(() => {});
    const projects = await page.locator(".project-card").count();
    if (projects > 0) {
      await page.locator(".project-card").first().click();
      await page.waitForSelector(".board", { timeout: 25000 });
      await page.waitForTimeout(900);
      boardCards = String(await page.locator(".task-card").count());
      draggable = String(await page.locator(".task-card.is-draggable").count());
      await page.screenshot({ path: `${OUT}/20-${label}-board.png`, fullPage: true });
    } else {
      boardCards = "0 projects visible";
      await page.screenshot({ path: `${OUT}/20-${label}-board.png`, fullPage: true });
    }
  } else {
    await page.screenshot({ path: `${OUT}/20-${label}-board.png`, fullPage: true });
  }

  summary.push({ role: label, nav: nav.join(", "), permissions: permCount, boardCards, draggable, errors: errors.length });
  await ctx.close();
}

await browser.close();
console.log("\nrole        nav                                     perms  cards  draggable  js-errors");
console.log("-".repeat(96));
for (const r of summary) {
  console.log(
    `${r.role.padEnd(11)} ${r.nav.padEnd(39)} ${String(r.permissions).padEnd(6)} ${String(r.boardCards).padEnd(6)} ${String(r.draggable).padEnd(10)} ${r.errors}`,
  );
}
