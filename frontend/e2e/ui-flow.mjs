import { chromium } from "playwright";

const SPA = "http://localhost:5173";
const API = `${SPA}/api/v1`;
const OUT = process.argv[2];
const LOG = process.argv[3];
const suffix = Math.random().toString(36).slice(2, 8);
const password = "correct-horse-battery-staple-1";
const adminEmail = `ada.${suffix}@example.com`;

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1360, height: 900 } });
const page = await context.newPage();

const consoleErrors = [];
page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
page.on("pageerror", (e) => consoleErrors.push(String(e)));

// --- Register through the real UI -----------------------------------------
await page.goto(`${SPA}/register`, { waitUntil: "domcontentloaded" });
await page.fill('input[name="organization_name"]', `Acme Software ${suffix}`);
await page.fill('input[name="full_name"]', "Ada Lovelace");
await page.fill('input[name="email"]', adminEmail);
await page.fill('input[name="password"]', password);
await page.screenshot({ path: `${OUT}/01-register.png` });
await page.click('button[type="submit"]');
await page.waitForURL(`${SPA}/`, { timeout: 15000 });
await page.waitForSelector(".stat-value", { timeout: 15000 });

// The permission probe lives on /access now; the root is the work queue.
await page.goto(`${SPA}/access`, { waitUntil: "domcontentloaded" });
await page.waitForSelector(".stat-value", { timeout: 15000 });
await page.click("text=Run check");
await page.waitForSelector(".badge-ok, .badge-denied", { timeout: 15000 });
await page.waitForTimeout(600);
await page.screenshot({ path: `${OUT}/02-dashboard-admin.png`, fullPage: true });

const adminNav = await page.$$eval(".nav-link", (els) => els.map((e) => e.textContent.trim()));

// --- Invite a developer ----------------------------------------------------
// The invite button is gated on a verified email, so verify first via the API
// using the token the console email backend logged.
const verifyToken = await findToken(adminEmail, "/verify-email?token=");
if (!verifyToken) throw new Error(`Could not find a verification link for ${adminEmail} in ${LOG}`);
if (verifyToken) {
  await page.evaluate(
    async ([api, token]) => {
      await fetch(`${api}/auth/verify-email`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      });
    },
    [API, verifyToken],
  );
}

await page.click('a[href="/people"]');
await page.waitForSelector("table.table", { timeout: 15000 });
await page.reload({ waitUntil: "domcontentloaded" });
await page.waitForSelector("table.table", { timeout: 15000 });
await page.click("text=Invite person");
const devEmail = `grace.${suffix}@example.com`;
await page.fill('input[name="email"]', devEmail);
await page.fill('input[name="full_name"]', "Grace Hopper");
await page.fill('input[name="job_title"]', "Backend Engineer");
await page.selectOption("#invite-role", "developer");
await page.click('form.card button[type="submit"]');
await page.waitForSelector(".toast", { timeout: 15000 });
const banner = await page.textContent(".toast");
if (!(await page.$(".toast-success"))) throw new Error(`Invite failed: ${banner}`);
await page.waitForTimeout(500);
await page.screenshot({ path: `${OUT}/03-people-admin.png`, fullPage: true });

// --- Roles / permission matrix --------------------------------------------
await page.click('a[href="/roles"]');
await page.waitForSelector("table.matrix", { timeout: 15000 });
await page.waitForTimeout(400);
await page.screenshot({ path: `${OUT}/04-permission-matrix.png`, fullPage: true });

// --- Audit log -------------------------------------------------------------
await page.click('a[href="/audit"]');
await page.waitForSelector("table.table", { timeout: 15000 });
await page.waitForTimeout(400);
await page.screenshot({ path: `${OUT}/05-audit-log.png`, fullPage: true });

// --- Sign in as the developer and compare what the UI offers ---------------
const inviteToken = await findToken(devEmail, "/accept-invite?token=");
if (!inviteToken) throw new Error(`Could not find an invite link for ${devEmail}`);
const dev = await browser.newContext({ viewport: { width: 1360, height: 900 } });
const devPage = await dev.newPage();
devPage.on("pageerror", (e) => consoleErrors.push(String(e)));

await devPage.goto(`${SPA}/accept-invite?token=${encodeURIComponent(inviteToken)}`, {
  waitUntil: "domcontentloaded",
});
await devPage.fill('input[name="password"]', password);
await devPage.click('button[type="submit"]');
await devPage.waitForURL(`${SPA}/`, { timeout: 15000 });
await devPage.waitForSelector(".stat-value", { timeout: 15000 });
await devPage.goto(`${SPA}/access`, { waitUntil: "domcontentloaded" });
await devPage.waitForSelector(".stat-value", { timeout: 15000 });
await devPage.click("text=Run check");
await devPage.waitForSelector(".badge-ok, .badge-denied", { timeout: 15000 });
await devPage.waitForTimeout(600);
await devPage.screenshot({ path: `${OUT}/06-dashboard-developer.png`, fullPage: true });

const devNav = await devPage.$$eval(".nav-link", (els) => els.map((e) => e.textContent.trim()));

// A Developer typing the URL directly must still be refused by the UI guard,
// and the API would refuse it independently.
await devPage.goto(`${SPA}/audit`, { waitUntil: "domcontentloaded" });
await devPage.waitForTimeout(600);
await devPage.screenshot({ path: `${OUT}/07-developer-blocked.png` });
const blockedText = await devPage.textContent("body");

console.log(JSON.stringify({
  adminNav,
  devNav,
  developerBlockedFromAudit: blockedText.includes("Not available to your role"),
  consoleErrors,
}, null, 2));

await browser.close();

async function findToken(email, marker) {
  const fs = await import("node:fs/promises");
  const content = await fs.readFile(LOG, "utf8").catch(() => "");
  const lines = content.split("\n").filter((l) => l.includes(email) && l.includes(marker));
  if (!lines.length) return null;
  const last = lines[lines.length - 1];
  const start = last.lastIndexOf(marker) + marker.length;
  return last.slice(start).match(/^[A-Za-z0-9_-]+/)?.[0] ?? null;
}
