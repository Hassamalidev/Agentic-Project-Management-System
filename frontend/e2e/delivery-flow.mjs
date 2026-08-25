/**
 * Drives the Phase 2 UI in a real browser.
 *
 * Two things only a browser can verify: that drag-and-drop actually moves a
 * card (dnd-kit needs real pointer events with intermediate moves, so this
 * simulates them), and that a Developer's board is genuinely read-only for
 * cards that are not theirs.
 *
 *   node e2e/delivery-flow.mjs ./shots <path-to-server.log>
 */

import { chromium } from "playwright";
import { readFile } from "node:fs/promises";

const SPA = "http://localhost:5173";
const API = `${SPA}/api/v1`;
const OUT = process.argv[2] ?? "./shots";
const LOG = process.argv[3];
const suffix = Math.random().toString(36).slice(2, 8);
const PASSWORD = "correct-horse-battery-staple-1";

const adminEmail = `ada.${suffix}@example.com`;
const devEmail = `alan.${suffix}@example.com`;
const results = { steps: [], consoleErrors: [] };

function record(label, ok, detail = "") {
  results.steps.push({ label, ok, detail });
  console.log(`${ok ? "  PASS" : "  FAIL"}  ${label}${detail ? " - " + detail : ""}`);
}

async function findToken(email, marker) {
  const content = await readFile(LOG, "utf8").catch(() => "");
  const lines = content.split("\n").filter((l) => l.includes(email) && l.includes(marker));
  if (!lines.length) return null;
  const last = lines[lines.length - 1];
  const start = last.lastIndexOf(marker) + marker.length;
  return last.slice(start).match(/^[A-Za-z0-9_-]+/)?.[0] ?? null;
}

/**
 * dnd-kit listens for pointerdown, a sequence of pointermoves past the
 * activation distance, then pointerup. A single mouse.move() is not enough -
 * the library needs intermediate frames to start and track the drag.
 */
async function dragCard(page, cardSelector, targetSelector) {
  const card = await page.locator(cardSelector).first();
  const target = await page.locator(targetSelector).first();
  const from = await card.boundingBox();
  const to = await target.boundingBox();
  if (!from || !to) throw new Error("Could not locate drag source or target.");

  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  const steps = 12;
  for (let i = 1; i <= steps; i++) {
    await page.mouse.move(
      from.x + from.width / 2 + ((to.x + to.width / 2 - from.x - from.width / 2) * i) / steps,
      from.y + from.height / 2 + ((to.y + 70 - from.y - from.height / 2) * i) / steps,
    );
    await page.waitForTimeout(20);
  }
  await page.waitForTimeout(120);
  await page.mouse.up();
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1500, height: 950 } });
const page = await context.newPage();
page.on("pageerror", (e) => results.consoleErrors.push(String(e)));
page.on("console", (m) => {
  const text = m.text();
  const infra = text.includes("401") || text.includes("ws://") || text.includes("WebSocket");
  if (m.type() === "error" && !infra) results.consoleErrors.push(text);
});

try {
  // ---- Admin registers, verifies, invites a developer --------------------
  await page.goto(`${SPA}/register`, { waitUntil: "domcontentloaded" });
  await page.fill('input[name="organization_name"]', `Delivery Co ${suffix}`);
  await page.fill('input[name="full_name"]', "Ada Lovelace");
  await page.fill('input[name="email"]', adminEmail);
  await page.fill('input[name="password"]', PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL(`${SPA}/`, { timeout: 20000 });
  record("admin registered through the UI", true);

  const verifyToken = await findToken(adminEmail, "/verify-email?token=");
  if (!verifyToken) throw new Error(`No verification link for ${adminEmail} in ${LOG}`);
  await page.evaluate(
    async ([api, token]) =>
      fetch(`${api}/auth/verify-email`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      }),
    [API, verifyToken],
  );

  await page.goto(`${SPA}/people`, { waitUntil: "domcontentloaded" });
  await page.click("text=Invite person");
  await page.fill('input[name="email"]', devEmail);
  await page.fill('input[name="full_name"]', "Alan Turing");
  await page.selectOption("#invite-role", "developer");
  await page.click('form.card button[type="submit"]');
  await page.waitForSelector(".toast-success", { timeout: 20000 });
  record("developer invited", true);

  // ---- Admin creates a project -------------------------------------------
  await page.click('a[href="/projects"]');
  await page.waitForSelector("h1", { timeout: 20000 });
  await page.click("text=New project");
  await page.fill('input[name="name"]', "Payments Platform");
  await page.fill('input[name="client_name"]', "Northwind Bank");
  await page.click('form.card button[type="submit"]');
  // Toasts stack, and the invite one may still be on screen, so match on the
  // text rather than assuming the newest node is the only one.
  const created = page.locator('.toast-success:has-text("Created")');
  await created.waitFor({ timeout: 20000 });
  const bannerText = await created.first().textContent();
  record("project created", bannerText.includes("PP"), bannerText.trim().slice(0, 60));
  await page.screenshot({ path: `${OUT}/10-projects.png`, fullPage: true });

  await page.click(".project-card");
  await page.waitForSelector(".board", { timeout: 20000 });
  const projectUrl = page.url();
  record("board renders", (await page.locator(".board-column").count()) === 5, "5 columns");

  // ---- Create tasks -------------------------------------------------------
  const tasks = [
    { title: "Implement card capture", type: "story", points: "5", priority: "high" },
    { title: "Handle 3DS challenge", type: "task", points: "3", priority: "medium" },
    { title: "Refund API returns 500", type: "bug", points: "2", priority: "urgent" },
  ];
  for (const t of tasks) {
    await page.click("text=New task");
    // The form unmounts on submit and remounts on the next click. Waiting for a
    // fresh, empty title field avoids filling the outgoing copy of the form.
    const title = page.locator('input[name="title"]');
    await title.waitFor({ state: "visible", timeout: 20000 });
    await page.waitForFunction(
      () => document.querySelector('input[name="title"]')?.value === "",
      { timeout: 20000 },
    );
    await title.fill(t.title);
    await page.selectOption("#task-type", t.type);
    await page.selectOption("#task-priority", t.priority);
    await page.fill('input[name="story_points"]', t.points);
    await page.click('form.card button[type="submit"]');
    await title.waitFor({ state: "detached", timeout: 20000 });
  }
  await page
    .waitForFunction(() => document.querySelectorAll(".task-card").length === 3, {
      timeout: 20000,
    })
    .catch(() => {});
  const cardCount = await page.locator(".task-card").count();
  record("three tasks created", cardCount === 3, `${cardCount} cards on the board`);
  await page.screenshot({ path: `${OUT}/11-board-populated.png`, fullPage: true });

  // ---- Drag a card across columns ----------------------------------------
  const backlogBefore = await page.locator(".board-column").first().locator(".task-card").count();
  await dragCard(page, ".task-card", ".board-column:nth-child(3)");
  await page.waitForTimeout(1400);

  const columns = await page.locator(".board-column").all();
  const backlogAfter = await columns[0].locator(".task-card").count();
  const inProgressAfter = await columns[2].locator(".task-card").count();
  record(
    "drag and drop moves a card between columns",
    backlogAfter === backlogBefore - 1 && inProgressAfter === 1,
    `backlog ${backlogBefore} -> ${backlogAfter}, in progress ${inProgressAfter}`,
  );

  // Reload proves the move was persisted, not just optimistic local state.
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForSelector(".task-card", { timeout: 20000 });
  const persisted = await (await page.locator(".board-column").all())[2]
    .locator(".task-card")
    .count();
  record("the move survived a reload", persisted === 1, `${persisted} card(s) still in progress`);
  await page.screenshot({ path: `${OUT}/12-board-after-drag.png`, fullPage: true });

  // ---- Task drawer --------------------------------------------------------
  await page.click(".task-card");
  await page.waitForSelector(".drawer .drawer-body", { timeout: 20000 });
  await page.waitForSelector(".drawer .task-key-large", { timeout: 20000 });
  const drawerText = await page.textContent(".drawer");
  record("task drawer opens", drawerText.includes("PP-"), "shows the task key");
  record(
    "admin sees an editable drawer",
    (await page.locator(".drawer select:not([disabled])").count()) > 0,
    "controls enabled",
  );
  await page.screenshot({ path: `${OUT}/13-task-drawer.png` });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300);

  // ---- Sprints ------------------------------------------------------------
  await page.click("button.tab:has-text('Sprints')");
  await page.waitForTimeout(400);
  await page.fill('input[aria-label="New sprint name"]', "Sprint 1");
  await page.click("text=Add sprint");
  await page.waitForSelector("text=Start sprint", { timeout: 20000 });
  await page.click("text=Start sprint");
  await page.waitForSelector("text=Complete sprint", { timeout: 20000 });
  record("sprint created and started", true, "commitment snapshotted server-side");
  await page.screenshot({ path: `${OUT}/14-sprints.png`, fullPage: true });

  // ---- Sign in as the developer -------------------------------------------
  const inviteToken = await findToken(devEmail, "/accept-invite?token=");
  if (!inviteToken) throw new Error(`No invite link for ${devEmail}`);

  const devContext = await browser.newContext({ viewport: { width: 1500, height: 950 } });
  const devPage = await devContext.newPage();
  devPage.on("pageerror", (e) => results.consoleErrors.push(String(e)));

  await devPage.goto(`${SPA}/accept-invite?token=${encodeURIComponent(inviteToken)}`, {
    waitUntil: "domcontentloaded",
  });
  await devPage.fill('input[name="password"]', PASSWORD);
  await devPage.click('button[type="submit"]');
  await devPage.waitForURL(`${SPA}/`, { timeout: 20000 });

  await devPage.goto(`${SPA}/projects`, { waitUntil: "domcontentloaded" });
  await devPage.waitForTimeout(600);
  const devProjectCount = await devPage.locator(".project-card").count();
  record(
    "developer sees no projects before being added",
    devProjectCount === 0,
    "project scope resolves through membership",
  );
  await devPage.screenshot({ path: `${OUT}/15-developer-no-projects.png`, fullPage: true });

  // Admin adds them through the Team tab. Driving the UI rather than calling
  // the API from page.evaluate matters here: the access token lives in a JS
  // module variable, so an in-page fetch would be unauthenticated.
  await page.goto(projectUrl, { waitUntil: "domcontentloaded" });
  await page.click("button.tab:has-text('Team')");
  await page.waitForSelector('select[aria-label="Add a team member"]', { timeout: 20000 });
  // The select renders immediately with just its placeholder; the directory
  // query resolves a moment later. Wait for real options before reading them.
  await page.waitForFunction(
    () => {
      const sel = document.querySelector('select[aria-label="Add a team member"]');
      return sel && sel.options.length > 1;
    },
    { timeout: 20000 },
  );
  // selectOption only accepts an exact string label, and the option text
  // includes the person's role, so resolve the value by substring instead.
  const devOption = await page.$eval('select[aria-label="Add a team member"]', (sel) => {
    const opt = Array.from(sel.options).find((o) => o.textContent.includes("Alan Turing"));
    return opt ? opt.value : "";
  });
  if (!devOption) throw new Error("Developer not offered in the add-member list.");
  await page.selectOption('select[aria-label="Add a team member"]', devOption);
  await page.click("text=Add to project");
  await page
    .waitForFunction(
      () => document.querySelectorAll(".card table.table tbody tr").length === 2,
      { timeout: 20000 },
    )
    .catch(() => {});
  const teamRows = await page.locator(".card table.table tbody tr").count();
  const teamError =
    (await page.locator(".notice-error, .toast-error").first().textContent().catch(() => "")) || "";
  record(
    "admin adds the developer to the project",
    teamRows === 2,
    teamRows === 2 ? "2 members" : `${teamRows} members ${teamError.trim().slice(0, 90)}`,
  );
  await page.screenshot({ path: `${OUT}/17-team.png`, fullPage: true });

  await devPage.reload({ waitUntil: "domcontentloaded" });
  // The session is restored from the refresh cookie before the project list is
  // fetched, so poll for the card rather than assuming a fixed delay covers
  // both round trips.
  await devPage
    .waitForFunction(() => document.querySelectorAll(".project-card").length > 0, {
      timeout: 20000,
    })
    .catch(() => {});
  const devProjectAfter = await devPage.locator(".project-card").count();
  record(
    "developer sees the project once added as a member",
    devProjectAfter === 1,
    `${devProjectAfter} project(s)`,
  );

  await devPage.click(".project-card");
  await devPage.waitForSelector(".board", { timeout: 20000 });
  const devBoardCards = await devPage.locator(".task-card").count();
  record("developer reads the whole board", devBoardCards === 3, `${devBoardCards} cards visible`);

  const noticeText = (await devPage.locator(".notice-info").allTextContents()).join(" ");
  record(
    "developer is told which cards they can move",
    noticeText.includes("assigned"),
    "explains task:update is assigned-scoped",
  );

  // Cards that are not theirs must not even be draggable, rather than being
  // draggable and then refused with a 403.
  const draggable = await devPage.locator(".task-card.is-draggable").count();
  const totalCards = await devPage.locator(".task-card").count();
  record(
    "unassigned cards are not draggable for the developer",
    draggable === 0 && totalCards === 3,
    `${draggable} of ${totalCards} draggable`,
  );

  // The read-only notice above the board shifts layout as it renders, so settle
  // first and click a specific element rather than a moving target.
  await devPage.waitForTimeout(600);
  const devCard = devPage.locator(".task-card").first();
  await devCard.scrollIntoViewIfNeeded();
  await devCard.click();
  await devPage.waitForSelector(".drawer .drawer-body", { timeout: 20000 });
  await devPage.waitForTimeout(400);
  const disabledSelects = await devPage.locator(".drawer select[disabled]").count();
  record(
    "developer gets a read-only drawer for an unassigned task",
    disabledSelects > 0,
    `${disabledSelects} controls disabled by can_edit`,
  );
  await devPage.screenshot({ path: `${OUT}/16-developer-readonly.png`, fullPage: true });

  const devNav = await devPage.$$eval(".nav-link", (els) => els.map((e) => e.textContent.trim()));
  results.devNav = devNav;
  const adminNav = await page.$$eval(".nav-link", (els) => els.map((e) => e.textContent.trim()));
  results.adminNav = adminNav;
} catch (err) {
  record("run completed without throwing", false, String(err).slice(0, 900));
  await page.screenshot({ path: `${OUT}/99-failure.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}

const failed = results.steps.filter((s) => !s.ok);
console.log("\nnav (admin):", results.adminNav?.join(", "));
console.log("nav (developer):", results.devNav?.join(", "));
if (results.consoleErrors.length) {
  console.log("console errors:", JSON.stringify(results.consoleErrors.slice(0, 5), null, 2));
}
console.log(failed.length ? `\nFAILED: ${failed.length} step(s)` : "\nAll steps passed.");
process.exit(failed.length ? 1 : 0);
