import { expect, test } from "@playwright/test";

const services = ["API", "PostgreSQL", "Redis"];

test("web health endpoint responds", async ({ request }) => {
  const response = await request.get("/api/health");
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ status: "ok" });
});

test("home page reports every service operational", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Property Marketplace" })).toBeVisible();
  for (const service of services) {
    await expect(page.getByTestId(`status-${service}`)).toBeVisible();
    await expect(page.getByTestId(`status-${service}`)).toHaveText("Operational");
  }
  await expect(page.getByText("Checking", { exact: true })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("home page still renders when the API is unreachable", async ({ page }) => {
  const response = await page.goto("http://127.0.0.1:3101/");
  expect(response?.status()).toBe(200);
  for (const service of services) {
    await expect(page.getByTestId(`status-${service}`)).toBeVisible();
    await expect(page.getByTestId(`status-${service}`)).toHaveText("Unavailable");
  }
});

test("home page sends hardening headers", async ({ request }) => {
  const response = await request.get("/");
  expect(response.headers()["x-content-type-options"]).toBe("nosniff");
  expect(response.headers()["referrer-policy"]).toBe("strict-origin-when-cross-origin");
});
