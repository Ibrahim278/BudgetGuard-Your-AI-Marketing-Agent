import { expect, test } from "@playwright/test";

test.describe.configure({ mode: "serial" });

test("home lists all clients and the evaluator result", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("500/500 pass")).toBeVisible();
  await expect(page.locator('a[href^="/clients/"]')).toHaveCount(30);
});

test("the home page links to the privacy policy", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Privacy policy" }).click();
  await expect(page.getByRole("heading", { name: "How we use Google user data" })).toBeVisible();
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
