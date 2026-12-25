import { randomUUID } from "node:crypto";

import { expect, request as pwRequest, test, type Page } from "@playwright/test";

// The API is reached two ways, on purpose:
// - through the web proxy at baseURL, exactly like the browser;
// - directly (API_INTERNAL_URL), for administrator calls, because an
//   administrator account can only be created outside the API (CLI) and the
//   test must not depend on the browser accepting a Secure cookie over http.
const API = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";
const WEB = process.env.E2E_WEB_URL ?? "http://127.0.0.1:3100";
const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL;
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD;
const PASSWORD = "correct horse battery staple";

const PDF = Buffer.from("%PDF-1.7\nverification document\n%%EOF\n");

function uniqueEmail(): string {
  return `s9-${randomUUID()}@example.com`;
}

async function registerAgent(page: Page, name: string): Promise<string> {
  const email = uniqueEmail();
  const response = await page.request.post("/api/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      display_name: name,
      role: "agent",
      business_name: "Lakeview Homes",
    },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return email;
}

async function loginWithUi(page: Page, email: string, password: string = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
}

async function csrfViaPage(page: Page): Promise<string> {
  const response = await page.request.get("/api/v1/auth/me");
  expect(response.ok(), await response.text()).toBeTruthy();
  const body: { csrf_token: string } = await response.json();
  return body.csrf_token;
}

interface AdminApi {
  headers: Record<string, string>;
  decide: (
    kind: string,
    subjectId: string,
    decision: string,
    documentIds: string[],
  ) => Promise<void>;
  approveListing: (listingId: string) => Promise<void>;
  dispose: () => Promise<void>;
}

async function adminApi(): Promise<AdminApi> {
  const context = await pwRequest.newContext();
  const login = await context.post(`${API}/api/v1/auth/login`, {
    data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD },
  });
  expect(login.ok(), await login.text()).toBeTruthy();
  const cookie = (login.headers()["set-cookie"] ?? "").split(";")[0];
  const body: { csrf_token: string } = await login.json();
  const headers = { Cookie: cookie, "X-CSRF-Token": body.csrf_token };

  return {
    headers,
    async decide(kind, subjectId, decision, documentIds) {
      const response = await context.post(
        `${API}/api/v1/admin/verifications/${kind}/${subjectId}/${decision}`,
        { headers, data: { reason: null, document_ids: documentIds } },
      );
      expect(response.ok(), await response.text()).toBeTruthy();
    },
    async approveListing(listingId) {
      const queue = await context.get(
        `${API}/api/v1/admin/listings?status=pending_review&limit=100`,
        { headers },
      );
      expect(queue.ok(), await queue.text()).toBeTruthy();
      const rows: { id: string; version: number }[] = await queue.json();
      const row = rows.find((r) => r.id === listingId);
      expect(row, "listing is in the pending queue").toBeTruthy();
      const response = await context.post(
        `${API}/api/v1/admin/listings/${listingId}/approve`,
        { headers, data: { version: row?.version, reason: null } },
      );
      expect(response.ok(), await response.text()).toBeTruthy();
    },
    dispose: () => context.dispose(),
  };
}

async function agentMe(page: Page): Promise<{ id: string; identity_status: string }> {
  const agents = await page.request.get("/api/v1/agents/me");
  expect(agents.ok(), await agents.text()).toBeTruthy();
  return agents.json();
}

test("login page rejects a wrong password", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill(uniqueEmail());
  await page.getByLabel("Password").fill("definitely the wrong password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText("Invalid email or password")).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});

test("signed-out visitors are sent to login from both dashboards", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Agent dashboard" }).click();
  await expect(page).toHaveURL(/\/login\?next=\/agent/);
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/login\?next=\/admin/);
});

test("registering from the UI lands on the agent dashboard", async ({ page }) => {
  await page.goto("/register");
  await page.getByLabel("Your name").fill("New Agent");
  await page.getByLabel("Email").fill(uniqueEmail());
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Business name (optional)").fill("New Homes Ltd");
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page).toHaveURL(/\/agent$/);
  await expect(
    page.getByRole("heading", { name: "Agent dashboard" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Identity verification" }),
  ).toBeVisible();
  await expect(page.getByLabel(/Business name/)).toHaveValue("New Homes Ltd");
});

test("agent journey: property and listing forms, identity gate on submit", async ({ page }) => {
  test.setTimeout(120_000);
  const email = await registerAgent(page, "Journey Agent");
  await loginWithUi(page, email);
  await expect(page).toHaveURL(/\/agent$/);

  await page.getByLabel("Local government area (LGA)").fill("Ikeja");
  await page.getByLabel("City / town").fill("Ikeja");
  await page.getByLabel("Bedrooms").fill("2");
  await page.getByLabel("Bathrooms").fill("2");
  await page.getByRole("button", { name: "Add property" }).click();
  await expect(page.getByText("Apartment · Ikeja, Ikeja, Lagos")).toBeVisible();

  await page.getByLabel("Title", { exact: true }).fill("Sunny Ikeja flat");
  await page.getByLabel("Price").fill("1500000");
  await page
    .getByLabel(/Description/)
    .fill("A bright two bedroom flat near the expressway, tiled throughout.");
  await page.getByRole("button", { name: "Create draft listing" }).click();

  const listingCard = page.locator("li", { hasText: "Sunny Ikeja flat" });
  await expect(listingCard.getByText("Draft").first()).toBeVisible();

  // Unverified identity: the API refuses, and the dashboard says why.
  await listingCard.getByRole("button", { name: "Submit for review" }).first().click();
  await expect(
    page.locator("p[role='alert']").filter({ hasText: "identity must be verified" }),
  ).toBeVisible();

  // Upload an identity document (the first file input is identity's),
  // then submit it for review.
  await page.locator('input[type="file"]').first().setInputFiles({
    name: "id.pdf",
    mimeType: "application/pdf",
    buffer: PDF,
  });
  await page.getByRole("button", { name: "Upload" }).first().click();
  await expect(page.getByText("Submitted").first()).toBeVisible();

  await page.getByRole("button", { name: "Submit for review" }).first().click();
  await expect(page.getByText("Pending", { exact: true }).first()).toBeVisible();
});

test("a non-admin account cannot open the admin dashboard", async ({ page }) => {
  const email = await registerAgent(page, "Ordinary Agent");
  await loginWithUi(page, email);
  await expect(page).toHaveURL(/\/agent$/);
  await page.goto("/admin");
  await expect(page.getByText("Administrators only")).toBeVisible();
});

test("verified agent: listing is submitted in the UI, approved, paused and resumed", async ({
  page,
}) => {
  test.skip(!ADMIN_EMAIL || !ADMIN_PASSWORD, "needs E2E_ADMIN_EMAIL / E2E_ADMIN_PASSWORD");
  test.setTimeout(180_000);
  const admin = await adminApi();
  try {
    const email = await registerAgent(page, "Verified Agent");
    await loginWithUi(page, email);
    await expect(page).toHaveURL(/\/agent$/);
    const csrf = await csrfViaPage(page);
    const headers = { "X-CSRF-Token": csrf };

    const propertyResponse = await page.request.post("/api/v1/properties", {
      headers,
      data: {
        category: "apartment",
        location: { state: "Lagos", lga: "Ikeja", city: "Ikeja" },
        bedrooms: 2,
        bathrooms: 2,
      },
    });
    expect(propertyResponse.ok(), await propertyResponse.text()).toBeTruthy();
    const property: { id: string } = await propertyResponse.json();

    const listingResponse = await page.request.post("/api/v1/listings", {
      headers,
      data: {
        property_id: property.id,
        title: "Approved journey flat",
        description: "A calm two bedroom flat with steady water and parking.",
        transaction_type: "rent",
        price: "1800000",
        currency: "NGN",
        payment_frequency: "annual",
      },
    });
    expect(listingResponse.ok(), await listingResponse.text()).toBeTruthy();
    const listing: { id: string } = await listingResponse.json();

    const upload = async (url: string) => {
      const response = await page.request.post(url, {
        headers,
        multipart: { file: { name: "evidence.pdf", mimeType: "application/pdf", buffer: PDF } },
      });
      expect(response.ok(), await response.text()).toBeTruthy();
      return response.json() as Promise<{ id: string }>;
    };

    const identityDoc = await upload("/api/v1/verification/documents?kind=identity");
    const submitIdentity = await page.request.post("/api/v1/verification/identity/submit", {
      headers,
      data: {},
    });
    expect(submitIdentity.ok(), await submitIdentity.text()).toBeTruthy();
    const me = await agentMe(page);
    await admin.decide("identity", me.id, "verify", [identityDoc.id]);

    const authorityDoc = await upload(
      `/api/v1/verification/documents?kind=listing_authority&listing_id=${listing.id}`,
    );
    const submitAuthority = await page.request.post(
      `/api/v1/verification/listing_authority/submit?listing_id=${listing.id}`,
      { headers, data: {} },
    );
    expect(submitAuthority.ok(), await submitAuthority.text()).toBeTruthy();
    await admin.decide("listing_authority", listing.id, "verify", [authorityDoc.id]);

    await page.reload();
    const card = page.locator("li", { hasText: "Approved journey flat" });
    await expect(card.getByText("Verified").first()).toBeVisible();

    await card.getByRole("button", { name: "Submit for review" }).first().click();
    await expect(card.getByText("Pending Review").first()).toBeVisible({
      timeout: 15_000,
    });

    await admin.approveListing(listing.id);
    await page.reload();
    await expect(card.getByText("Approved").first()).toBeVisible();

    await card.getByRole("button", { name: "Pause" }).click();
    await expect(card.getByText("Paused")).toBeVisible();

    await card.getByRole("button", { name: "Resume" }).click();
    await expect(card.getByText("Paused")).toHaveCount(0);
  } finally {
    await admin.dispose();
  }
});

test("admin dashboard: verify an identity and suspend a user in the UI", async ({ browser }) => {
  test.skip(!ADMIN_EMAIL || !ADMIN_PASSWORD, "needs E2E_ADMIN_EMAIL / E2E_ADMIN_PASSWORD");
  test.setTimeout(180_000);
  const agentContext = await browser.newContext({ baseURL: WEB });
  const agentPage = await agentContext.newPage();
  const email = await registerAgent(agentPage, "Moderated Agent");
  await loginWithUi(agentPage, email);
  await expect(agentPage).toHaveURL(/\/agent$/);
  const csrf = await csrfViaPage(agentPage);
  const headers = { "X-CSRF-Token": csrf };
  const doc = await agentPage.request.post("/api/v1/verification/documents?kind=identity", {
    headers,
    multipart: { file: { name: "id.pdf", mimeType: "application/pdf", buffer: PDF } },
  });
  expect(doc.ok(), await doc.text()).toBeTruthy();
  const submitted = await agentPage.request.post("/api/v1/verification/identity/submit", {
    headers,
    data: {},
  });
  expect(submitted.ok(), await submitted.text()).toBeTruthy();
  await agentContext.close();

  const adminContext = await browser.newContext({ baseURL: WEB });
  const adminPage = await adminContext.newPage();
  try {
    await loginWithUi(adminPage, ADMIN_EMAIL ?? "", ADMIN_PASSWORD ?? "");
    await expect(adminPage).toHaveURL(/\/admin$/);
    await expect(
      adminPage.getByRole("heading", { name: "Admin dashboard" }),
    ).toBeVisible();

    // Verifications tab (the default): tick the document and verify.
    const item = adminPage.locator("li", { hasText: "Moderated Agent" });
    await expect(item).toBeVisible({ timeout: 15_000 });
    await item.getByLabel(/PDF/).check();
    await item.getByRole("button", { name: "Verify" }).click();
    await expect(item).toHaveCount(0, { timeout: 15_000 });

    // Users tab: suspend the account with a reason.
    await adminPage.getByRole("button", { name: "Users" }).click();
    const row = adminPage.locator("li", { hasText: email });
    await expect(row).toBeVisible({ timeout: 15_000 });
    await row.getByLabel("Reason for Moderated Agent").fill("Verification abuse");
    await row.getByRole("button", { name: "Suspend" }).click();
    await expect(row.getByText("Suspended")).toBeVisible({ timeout: 15_000 });
  } finally {
    await adminContext.close();
  }
});
