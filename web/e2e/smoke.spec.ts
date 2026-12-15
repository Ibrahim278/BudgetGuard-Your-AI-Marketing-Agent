import { expect, test } from "@playwright/test";

test.describe.configure({ mode: "serial" });

test("home lists all clients and the evaluator result", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("500/500 pass")).toBeVisible();
  await expect(page.locator('a[href^="/clients/"]')).toHaveCount(30);
});

test("what-if re-plans and updates the URL", async ({ page }) => {
  await page.goto("/cases/case_37");
  await expect(page.getByText("Recommended budget split")).toBeVisible();
  await page.locator('input[type="range"]').first().fill("400");
  await expect(page.getByText("what-if scenario")).toBeVisible();
  await expect(page).toHaveURL(/b=400/);
  await expect(page.getByText("$300", { exact: true })).toBeVisible();
});

test("the budget request page fits laptop and phone screens", async ({ page }) => {
  for (const width of [1024, 1280, 390]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/cases/case_37");
    await expect(page.getByText("Evidence behind each funded amount")).toBeVisible();
    const over = await page.evaluate(() => {
      const main = document.querySelector("main")!;
      const edge = main.getBoundingClientRect().right - parseFloat(getComputedStyle(main).paddingRight);
      return Math.max(...[...main.querySelectorAll("section, .card")].map((e) => e.getBoundingClientRect().right)) - edge;
    });
    expect(over, `overflow at ${width}px`).toBeLessThanOrEqual(1);
  }
});

test("dashboard, compare, tests and requests render", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page.getByText("Budget review")).toBeVisible();
  await expect(page.getByText("Closest to their guardrail")).toBeVisible();
  await page.goto("/compare?case=case_37&a=130,10,2026-10-15&b=400,10,2026-10-15");
  await expect(page.getByText("Held-back money rises by $270.")).toBeVisible();
  await page.goto("/tests");
  await expect(page.getByText("A/B test gallery")).toBeVisible();
  await page.goto("/requests");
  await page.getByPlaceholder("Search questions or case id…").fill("case_643");
  await expect(page.getByText("1 matching")).toBeVisible();
});

test("ask in plain English", async ({ page }) => {
  await page.goto("/ask");
  await page.getByText("Where should Nike put $300").click();
  await expect(page.getByText("Client: Nike")).toBeVisible();
  await expect(page.getByText("Budget: $300")).toBeVisible();
});

test("sign in, approve a plan and see it in history", async ({ page }) => {
  await page.goto("/account");
  await page.getByPlaceholder("you@agency.com").fill("e2e@example.com");
  await page.getByText("Email me a link").click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await page.goto("/cases/case_41");
  await page.getByPlaceholder("Add a note for the team").fill("Ship it");
  await page.getByRole("button", { name: "Approve plan" }).click();
  await expect(page.getByText("Ship it")).toBeVisible();
  await page.goto("/account");
  await expect(page.getByRole("link", { name: "case_41" })).toBeVisible();
});

test("upload a CSV and get a plan", async ({ page }) => {
  await page.goto("/upload");
  await expect(page.locator("textarea")).toHaveValue(/ad_id,market/);
  await page.getByRole("button", { name: "Plan it" }).click();
  await expect(page.getByText("Enter the client's name")).toBeVisible();
  await page.getByLabel("Client", { exact: true }).fill("Acme Shoes");
  await page.getByRole("button", { name: "Plan it" }).click();
  await expect(page.getByText("Fund ad_1 in California")).toBeVisible();
  // the same results counted a day after delivery are too new to fund
  const csv = await page.locator("textarea").inputValue();
  await page.locator("textarea").fill(csv.replaceAll("2026-11-01", "2026-11-19"));
  await page.getByRole("button", { name: "Plan it" }).click();
  await expect(page.getByText("Some results are too new to fund.")).toBeVisible();
  await expect(page.getByText("Fund ad_1 in California")).toHaveCount(0);
});

test("team workspace: invite a teammate who joins and sees the review queue", async ({ browser }) => {
  const owner = await browser.newPage();
  await owner.goto("/account");
  await owner.getByPlaceholder("you@agency.com").fill("lead@agency.test");
  await owner.getByText("Email me a link").click();
  await owner.getByRole("button", { name: "Team" }).click();
  await owner.getByPlaceholder("Agency or team name").fill("North Agency");
  await owner.getByRole("button", { name: "Create and switch" }).click();
  await expect(owner.getByText("You are working in")).toContainText("North Agency");
  await owner.getByRole("button", { name: "Create invite link" }).click();
  const link = await owner.locator('input[readonly]').inputValue();
  expect(link).toContain("/join?token=");

  const ctx = await browser.newContext();
  const mate = await ctx.newPage();
  await mate.goto("/account");
  await mate.getByPlaceholder("you@agency.com").fill("mate@agency.test");
  await mate.getByText("Email me a link").click();
  await expect(mate.getByRole("button", { name: "Sign out" })).toBeVisible();
  await mate.goto(new URL(link).pathname + new URL(link).search);
  await mate.getByRole("button", { name: "Join workspace" }).click();
  await mate.getByRole("button", { name: "Team" }).click();
  await expect(mate.getByText("You are working in")).toContainText("North Agency");
  await expect(mate.getByText("lead@agency.test")).toBeVisible();
  await mate.goto("/review");
  await expect(mate.getByRole("heading", { name: "Review queue" })).toBeVisible();
  await expect(mate.getByText("Awaiting a decision").first()).toBeVisible();
});

test("download a client PDF and a CSV of a plan", async ({ page }) => {
  await page.goto("/cases/case_41");
  const [pdf] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download PDF" }).click()]);
  expect(pdf.suggestedFilename()).toBe("Cadbury-case_41-plan.pdf");
  const [csv] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export CSV" }).click()]);
  expect(csv.suggestedFilename()).toBe("Cadbury-case_41-plan.csv");
});

test("a Meta export is matched, gets its returns from the store and is planned", async ({ page }) => {
  await page.goto("/upload");
  await expect(page.locator("textarea")).toHaveValue(/ad_id,market/);
  await page.getByLabel("Client", { exact: true }).fill("Acme Shoes");
  const meta = "Reporting starts,Reporting ends,Ad name,Region,Placement,Purchases,Amount spent (USD)\n2026-11-02,2026-11-15,Holiday gift,California,Feed,80,1200\n2026-11-02,2026-11-15,Trade in,New York,Stories,40,800\n";
  await page.locator('input[type="file"]').first().setInputFiles({ name: "meta.csv", mimeType: "text/csv", buffer: Buffer.from("﻿" + meta, "utf16le") });
  await expect(page.getByText("This looks like a Meta Ads export with 2 rows.")).toBeVisible();
  await expect(page.getByLabel("Market", { exact: true })).toHaveValue("Region");
  await page.getByRole("button", { name: "Use these columns" }).click();
  await expect(page.getByText("no return counts here")).toBeVisible();
  const store = "UTM content,Shipping region,Orders,Returns\nHoliday gift,California,80,4\nTrade in,New York,40,2\n";
  await page.locator('input[type="file"]').nth(1).setInputFiles({ name: "store.csv", mimeType: "text/csv", buffer: Buffer.from(store) });
  await expect(page.getByText("Added returns to 2 of 2 rows.")).toBeVisible();
  await page.getByRole("button", { name: "Plan it" }).click();
  await expect(page.getByText("Fund Holiday gift in California")).toBeVisible();
  await expect(page.getByText("Meta · Feed").first()).toBeVisible();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/upload.png`, fullPage: true });
  await expect(page.getByText("Holiday_gift")).toHaveCount(1); // only in the CSV box
});

test("a client approves a shared plan, then real results are compared with it", async ({ page, browser }) => {
  await page.goto("/account");
  await page.getByPlaceholder("you@agency.com").fill("share@example.com");
  await page.getByText("Email me a link").click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await page.goto("/upload");
  // Wait for the page to load its sample CSV first; typing before that lets the sample overwrite our rows.
  await expect(page.locator("textarea")).toHaveValue(/ad_id,market/);
  await page.locator("textarea").fill(
    "ad_id,market,platform,spend_usd,outcomes,guardrail_numerator,guardrail_denominator,delivery_date,reported_on\ngift,California,facebook,1200,80,4,80,2025-11-02,2025-11-30\n",
  );
  await page.getByLabel("Client", { exact: true }).fill("Acme Shoes");
  await page.getByLabel("Results as of").fill("2025-12-01");
  await page.getByRole("button", { name: "Plan it" }).click();
  await page.getByRole("button", { name: "Save to my account" }).click();
  await page.getByText("Saved. Open it").click();
  await page.getByRole("button", { name: "Create client link" }).click();
  const link = await page.getByLabel("Client link").inputValue();
  expect(link).toContain("/share#");

  const ctx = await browser.newContext({ viewport: { width: 390, height: 800 } });
  const guest = await ctx.newPage();
  await guest.goto(link);
  await expect(guest.getByRole("heading", { name: "Acme Shoes" })).toBeVisible();
  await expect(guest.getByRole("link", { name: "Dashboard" })).toHaveCount(0);
  expect(await guest.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  if (process.env.SHOTS) await guest.screenshot({ path: `${process.env.SHOTS}/client.png`, fullPage: true });
  await guest.getByLabel("Your name").fill("Dana");
  await guest.getByRole("button", { name: "Approve this plan" }).click();
  await expect(guest.getByRole("status")).toContainText("Approved by Dana");
  await expect(guest.getByRole("button", { name: "Approve this plan" })).toHaveCount(0);

  await page.reload();
  await expect(page.getByText("Approved by Dana", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Enter results" }).click();
  await page.getByLabel("First day").fill("2025-12-02");
  await page.getByLabel("Last day").fill("2025-12-10");
  await page.getByLabel("Counted on").fill("2026-01-10");
  for (const [label, v] of [["Spent ($), gift", "300"], ["fulfilled orders, gift", "21"], ["return rate: count", "1"], ["out of", "21"]]) await page.getByLabel(label).fill(v);
  await page.getByRole("button", { name: "Compare with the plan" }).click();
  await expect(page.getByText("21 fulfilled orders for $300, against about 20 expected")).toBeVisible();
  await expect(page.getByText("● In line").first()).toBeVisible();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/results.png`, fullPage: true });
  await page.goto("/account");
  await page.getByRole("button", { name: "Track record" }).click();
  await expect(page.getByText("1 of 1").first()).toBeVisible();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/track.png`, fullPage: true });
});

test("every page fits a phone screen without sideways scrolling", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 375, height: 800 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  const pages = [
    "/", "/clients/campaign_18", "/cases/case_37", "/evaluation", "/dashboard",
    "/compare?case=case_37&a=130,10,2026-10-15&b=400,10,2026-10-15", "/tests", "/requests",
    "/ask", "/account", "/upload", "/review", "/about",
  ];
  for (const path of pages) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, `${path} scrolls sideways by ${over}px at 375px`).toBeLessThanOrEqual(0);
  }
  // the menu replaces the nav links on a phone
  await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("link", { name: "Dashboard" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await ctx.close();
});
