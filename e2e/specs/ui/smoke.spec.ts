import { test, expect } from "@playwright/test";

// M1 UI smoke spec (mock-first demo). Requires the frontend dev server / preview to be served.
// The E2E harness/config is owned by M4; this spec only declares M1 UI expectations.
test.describe("ANDAAZ SE mock demo", () => {
  test("landing -> app -> new upload -> processing -> recipe flow has key test ids", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("link", { name: /try andaaz se/i }).first()).toBeVisible();

    await page.goto("/app");
    await expect(page.getByRole("link", { name: /new recipe/i }).first()).toBeVisible();

    await page.goto("/new");
    await expect(page.getByTestId("upload")).toBeVisible();
    await expect(page.getByTestId("start")).toBeVisible();

    // Navigate to seeded demo recipe (mock data)
    await page.goto("/recipes/job_gajar_01");
    await expect(page.getByTestId("recipe")).toBeVisible();
    await expect(page.getByTestId("export")).toBeVisible();
    await expect(page.getByTestId("edit")).toBeVisible();

    await page.goto("/review/job_gajar_01");
    await expect(page.getByTestId("review")).toBeVisible();
  });
});

