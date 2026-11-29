import { test, expect, type Page } from "@playwright/test";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
const credentials = JSON.parse(
  readFileSync(
    process.env.AIRR_E2E_CREDENTIAL_FILE ??
      fileURLToPath(
        new URL("../../../.local/preview-credentials.json", import.meta.url),
      ),
    "utf8",
  ),
) as { email: string; password: string; url: string };

async function login(page: Page, reviewer = false, emailOverride?: string) {
  await page.goto("/app");
  await page
    .getByLabel("Email", { exact: true })
    .fill(
      emailOverride ??
        (reviewer ? "reviewer@preview.invalid" : credentials.email),
    );
  await page.getByLabel("Password", { exact: true }).fill(credentials.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Overview", exact: true }),
  ).toBeVisible();
}

async function reauthenticate(page: Page) {
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Password", { exact: true })
    .fill(credentials.password);
  await dialog.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(dialog).not.toBeVisible();
}

test("business guide, account settings and subject queue are reachable", async ({
  page,
}) => {
  await login(page);
  await page.goto("/demo");
  await expect(
    page.getByRole("heading", { name: "Getting started", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Developer hub", exact: true }),
  ).toHaveCount(0);
  await page.goto("/account");
  await expect(
    page.getByLabel("Current password", { exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("New password", { exact: true })).toBeVisible();
  await page.goto("/requests");
  await expect(
    page.getByRole("columnheader", { name: "Subject", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "العربية", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "تصدير CSV", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "عرض منقسم", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByLabel("البحث في الطلبات", { exact: true }),
  ).toBeVisible();
});

test("administrator saves model capabilities without exposing the key", async ({
  page,
}) => {
  await login(page, false, "profiles-admin@preview.invalid");
  await page.goto("/admin/providers");
  await page
    .getByRole("button", { name: "Add provider profile", exact: true })
    .click();
  const name = "Browser profile " + Date.now();
  await page.getByLabel("Profile name", { exact: true }).fill(name);
  await page
    .getByLabel("API base URL", { exact: true })
    .fill("https://provider.example.com/v1");
  await page
    .getByLabel("Model identifier", { exact: true })
    .fill("synthetic-model");
  const key = "synthetic-browser-provider-key-never-persist";
  await page.getByLabel("New API key", { exact: true }).fill(key);
  await page
    .getByLabel("Capabilities and intended tasks", { exact: true })
    .fill("Routine billing classification");
  await page
    .getByLabel("Instructions sent to this model", { exact: true })
    .fill("Keep explanations concise.");
  await page.getByRole("button", { name: "Save changes", exact: true }).click();
  await reauthenticate(page);
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  expect(
    await page.evaluate(() => JSON.stringify([localStorage, sessionStorage])),
  ).not.toContain(key);
  const response = await page.request.get("/api/v1/system/provider-profiles");
  expect(await response.text()).not.toContain(key);
});

test("administrator previews and activates automatic review, refund guard and pause through the UI", async ({
  page,
}) => {
  await login(page, false, "policy-admin@preview.invalid");
  await page.goto("/admin/sources");
  const source = "policy-browser-" + Date.now();
  await page.getByLabel("Identifier", { exact: true }).fill(source);
  await page.getByLabel("Name", { exact: true }).fill("Policy browser source");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await reauthenticate(page);
  const sourceKey = await page.locator(".credential input").inputValue();
  await page.getByRole("button", { name: "Dismiss", exact: true }).click();
  await page.goto("/admin/automation");
  await page
    .getByRole("button", { name: "Add review rule", exact: true })
    .click();
  await page
    .getByLabel("Review rule name", { exact: true })
    .fill("Automatic routine invoices");
  await page
    .getByRole("combobox", { name: "Decision", exact: true })
    .selectOption("auto_approve");
  await page
    .getByRole("listbox", { name: "Categories", exact: true })
    .selectOption("billing");
  await page
    .getByRole("listbox", { name: "Priorities", exact: true })
    .selectOption("normal");
  await page
    .getByRole("listbox", { name: "Allowed classifier modes", exact: true })
    .selectOption("rules");
  await page
    .getByRole("button", { name: "Add review rule", exact: true })
    .click();
  await page
    .getByLabel("Review rule name", { exact: true })
    .nth(1)
    .fill("Refunds need a person");
  await page
    .getByLabel("Any of these words or phrases", { exact: true })
    .nth(1)
    .fill("refund");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await reauthenticate(page);
  await expect(page.getByText("Draft saved", { exact: true })).toBeVisible();
  await page
    .getByRole("combobox", { name: "Simulated classifier", exact: true })
    .selectOption("rules");
  await page
    .getByRole("button", {
      name: "Simulate supplied classification",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Would automatically approve",
      exact: true,
    }),
  ).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page
    .getByRole("button", { name: "Activate reviewed policy", exact: true })
    .click();
  await expect(
    page.getByText("A policy is active", { exact: true }),
  ).toBeVisible();
  async function intake(message: string) {
    const response = await page.request.post("/api/v1/requests", {
      headers: { "X-Source-Key": sourceKey },
      data: {
        external_id: "browser-auto-" + Date.now(),
        subject: "Invoice copy",
        message,
      },
    });
    expect(response.status()).toBe(202);
    return (await response.json()).request_id as string;
  }
  const approved = await intake("Please send a copy of my invoice.");
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/v1/requests/" + approved)).json())
          .status,
      { timeout: 20000 },
    )
    .toBe("COMPLETED");
  await page.goto("/requests/" + approved);
  await expect(
    page.getByText("Automatically approved by policy", { exact: false }),
  ).toBeVisible();
  const manual = await intake("Please refund this invoice.");
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/v1/requests/" + manual)).json())
          .status,
      { timeout: 20000 },
    )
    .toBe("PENDING_REVIEW");
  await page.goto("/admin/automation");
  page.once("dialog", (dialog) => dialog.accept());
  await page
    .getByRole("button", { name: "Pause automation and routing", exact: true })
    .click();
  await reauthenticate(page);
  await expect(
    page.getByText("Human review is the default", { exact: true }),
  ).toBeVisible();
});

test("reviewer inspects analytics, split-view queue, CSV export, and rejects a pending request", async ({
  page,
}) => {
  await login(page, true);
  await expect(
    page.getByText("AI agreement rate", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Average time to approval", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("img", {
      name: "Requests by intake day · latest 14 UTC days",
    }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  await page.goto("/requests");
  await page.getByRole("button", { name: "Split view", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Open full page", exact: true }),
  ).toBeVisible();
  await expect(page.locator("tbody tr.row-selected")).toHaveCount(1);
  await page.keyboard.press("j");
  await expect(page.locator("tbody tr").nth(1)).toHaveClass(/row-selected/);

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export CSV", exact: true }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("airr-requests.csv");
  const csvPath = await download.path();
  expect(csvPath).toBeTruthy();
  expect(readFileSync(csvPath!, "utf8")).toContain("request_id,external_id");

  await page.getByRole("button", { name: "Table view", exact: true }).click();
  await page
    .locator("tbody tr")
    .filter({ hasText: "Awaiting review" })
    .first()
    .getByRole("button", { name: "View" })
    .click();
  const path = new URL(page.url()).pathname;
  await page
    .getByLabel("Reason", { exact: true })
    .fill("Synthetic rejection from browser acceptance");
  page.once("dialog", (dialog) => dialog.accept());
  await page
    .getByRole("button", { name: "Reject request", exact: true })
    .click();
  await expect(page).toHaveURL(/\/requests$/);
  await page.goto(path);
  await expect(page.getByText("Rejected", { exact: true })).toBeVisible();
});

test("administrator creates, disables and enables a named user", async ({
  page,
}) => {
  await login(page);
  await page.goto("/admin/users");
  const email = `browser-${Date.now()}@preview.invalid`;
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page
    .getByLabel("Password", { exact: true })
    .first()
    .fill("SyntheticOnlyAccountPassphrase!123");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await reauthenticate(page);
  const row = page.locator("tbody tr").filter({ hasText: email });
  await expect(row).toContainText("Enabled");
  await row.getByRole("button", { name: "Disable", exact: true }).click();
  await expect(row).toContainText("Disabled");
  await row.getByRole("button", { name: "Enable", exact: true }).click();
  await expect(row).toContainText("Enabled");
});

test("administrator creates and disables an external destination without sending to it", async ({
  page,
}) => {
  await login(page);
  await page.goto("/admin/destinations");
  const name = `Synthetic destination ${Date.now()}`;
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page
    .getByLabel("HTTPS destination URL", { exact: true })
    .fill("https://example.com/synthetic-webhook");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await reauthenticate(page);
  const row = page.locator("tbody tr").filter({ hasText: name });
  await expect(row).toContainText("Disabled");
  await row.getByRole("button", { name: "Enable", exact: true }).click();
  await expect(row).toContainText("Enabled");
  await row.getByRole("button", { name: "Disable", exact: true }).click();
  await expect(row).toContainText("Disabled");
});

test("named reviewer can inspect and approve a real request; worker completes internal delivery", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await login(page);
  await page
    .getByRole("button", { name: "Requests", exact: true })
    .first()
    .click();
  await expect(page.locator("tbody tr").first()).toBeVisible();
  await page
    .locator("tbody tr")
    .filter({ hasText: "Awaiting review" })
    .first()
    .getByRole("button", { name: "View" })
    .click();
  const path = new URL(page.url()).pathname;
  page.once("dialog", (dialog) => dialog.accept());
  await page
    .getByRole("button", { name: "Approve and route", exact: true })
    .click();
  await expect(page).toHaveURL(/\/requests$/);
  await page.goto(path);
  await expect(async () => {
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(page.getByText("Completed", { exact: true })).toBeVisible();
  }).toPass({ timeout: 10000 });
  expect(errors).toEqual([]);
});

test("all administrative pages load directly and Arabic changes actual text", async ({
  page,
}) => {
  test.setTimeout(100000);
  // Respect the real fixed-window IP limit; do not weaken application throttling.
  await page.waitForTimeout(60000 - (Date.now() % 60000) + 1200);
  const external: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== new URL(credentials.url).origin)
      external.push(request.url());
  });
  await login(page);
  for (const [route, heading] of [
    ["users", "Users"],
    ["sources", "Sources"],
    ["destinations", "Destinations"],
    ["deliveries", "Deliveries"],
    ["jobs", "Background work"],
    ["audit", "Activity log"],
    ["health", "System health"],
    ["categories", "Categories & rules"],
    ["settings", "Settings"],
  ]) {
    await page.goto(`/admin/${route}`);
    await expect(
      page.getByRole("heading", { name: heading, exact: true }),
    ).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  }
  await page.getByRole("button", { name: "العربية", exact: true }).click();
  await page.getByRole("button", { name: "الطلبات", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "الطلبات", exact: true }),
  ).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await page.screenshot({
    path: fileURLToPath(
      new URL("../../../.local/test-results/interface-ar.png", import.meta.url),
    ),
    fullPage: true,
  });
  expect(external).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("heading", { name: "الطلبات", exact: true }),
  ).toBeVisible();
});

test("source credentials are shown once and not persisted in browser storage", async ({
  page,
}) => {
  await login(page);
  await page.goto("/admin/sources");
  await page
    .getByLabel("Identifier", { exact: true })
    .fill("browser-" + Date.now());
  await page
    .getByLabel("Name", { exact: true })
    .fill("Synthetic browser source");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Password", { exact: true })
    .fill(credentials.password);
  await dialog.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  const secret = await page.locator(".credential input").inputValue();
  expect(secret.length).toBeGreaterThan(20);
  expect(
    await page.evaluate(() => JSON.stringify([localStorage, sessionStorage])),
  ).not.toContain(secret);
  await page.getByRole("button", { name: "Dismiss", exact: true }).click();
  await expect(page.locator(".credential")).toHaveCount(0);
});

test("reviewer cannot obtain administrative UI or API data", async ({
  page,
}) => {
  await login(page, true);
  await page.goto("/developers");
  await expect(
    page.getByRole("heading", { name: "Developer hub", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  await page.goto("/admin/users");
  await expect(page.getByRole("alert")).toContainText("permission");
  const response = await page.request.get("/api/v1/users");
  expect(response.status()).toBe(403);
});

test("administrator uses Developer hub snippets and HMAC-SHA-256 signature verifier", async ({
  page,
}) => {
  await login(page);
  await page
    .locator("nav")
    .getByRole("button", { name: "Developer hub", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Developer hub", exact: true }),
  ).toBeVisible();

  await page
    .getByRole("combobox", {
      name: "Prefill from configured source (non-secret)",
      exact: true,
    })
    .selectOption("default");
  await page
    .getByRole("tab", {
      name: "Mapped JSON webhook (n8n / Make / Forms)",
      exact: true,
    })
    .click();
  await page
    .getByLabel("Subject dot-path", { exact: true })
    .fill("nested.topic");
  await expect(page.locator("pre.code-block")).toContainText(
    "/api/v1/requests/mapped",
  );
  await expect(page.locator("pre.code-block")).toContainText('"topic"');

  await page.getByRole("tab", { name: "Python", exact: true }).click();
  await expect(page.locator("pre.code-block")).toContainText(
    "import json, os, urllib.request",
  );
  await page
    .getByRole("tab", {
      name: "Signed inbound webhook (POST /api/v1/webhooks/{source_id})",
      exact: true,
    })
    .click();
  await page.getByRole("tab", { name: "Node.js", exact: true }).click();
  await expect(page.locator("pre.code-block")).toContainText(
    "/api/v1/webhooks/default",
  );
  await expect(page.locator("pre.code-block")).toContainText("node:crypto");

  const testSecret = "synthetic-hmac-test-secret-01234567";
  const testTimestamp = "1700000000";
  const testNonce = "whnonce_synthetic_123456";
  const testBody = '{"external_id":"r1","subject":"Test","message":"Hello"}';
  const expectedSig =
    "sha256=" +
    createHmac("sha256", testSecret)
      .update(`${testTimestamp}.${testNonce}.${testBody}`)
      .digest("hex");

  await page
    .getByLabel("Unix timestamp (X-Timestamp)", { exact: true })
    .fill(testTimestamp);
  await page
    .getByLabel("Replay nonce (X-Nonce)", { exact: true })
    .fill(testNonce);
  await page
    .getByLabel("Test signing secret (memory only)", { exact: true })
    .fill(testSecret);
  await page
    .getByLabel("Exact raw JSON payload body", { exact: true })
    .fill(testBody);
  await page
    .getByLabel("Expected X-Signature to verify (optional)", { exact: true })
    .fill(expectedSig);
  await page
    .getByRole("button", { name: "Compute & verify signature", exact: true })
    .click();

  await expect(
    page.getByLabel("Computed X-Signature", { exact: true }),
  ).toHaveValue(expectedSig);
  await expect(page.getByText("Valid", { exact: true })).toBeVisible();

  await page
    .getByLabel("Expected X-Signature to verify (optional)", { exact: true })
    .fill(`sha256=${"0".repeat(64)}`);
  await page
    .getByRole("button", { name: "Compute & verify signature", exact: true })
    .click();
  await expect(page.getByText("Invalid", { exact: true })).toBeVisible();

  expect(
    await page.evaluate(() => JSON.stringify([localStorage, sessionStorage])),
  ).not.toContain(testSecret);

  await page.getByRole("button", { name: "العربية", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "مركز المطورين", exact: true }),
  ).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("public core screens expose only supported connectors", async ({page}) => {
  await login(page);
  await page.goto("/admin/sources");
  await expect(page.getByRole("option", {name: /IMAP/i})).toHaveCount(0);
  await page.goto("/admin/destinations");
  await expect(page.getByRole("option", {name: /SMTP|Slack|Teams/i})).toHaveCount(0);
  const output = process.env.AIRR_PUBLIC_SCREENSHOT_DIR;
  if (output) {
    await page.goto("/overview");
    await expect(page.getByRole("heading", {name:"Overview",exact:true})).toBeVisible();
    await page.screenshot({path: output + "/core-overview.png",fullPage:true});
    await page.goto("/admin/automation");
    await expect(page.getByRole("heading", {name:"Review & routing policies",exact:true})).toBeVisible();
    await page.screenshot({path: output + "/core-policies.png",fullPage:true});
    await page.goto("/admin/providers");
    await page.screenshot({path: output + "/core-providers.png",fullPage:true});
  }
});

test("administrator submits and approves a synthetic request through the developer UI", async ({page}) => {
  await login(page,false,"intake-admin@preview.invalid");
  await page.goto("/admin/sources");
  await page.getByLabel("Identifier",{exact:true}).fill("ui-intake-"+Date.now());
  await page.getByLabel("Name",{exact:true}).fill("UI intake source");
  const response=page.waitForResponse(r=>r.url().endsWith("/api/v1/sources")&&r.request().method()==="POST");
  await page.getByRole("button",{name:"Create",exact:true}).click();
  await reauthenticate(page);
  const source=await (await response).json();
  expect(typeof source.api_key).toBe("string");
  await page.goto("/developers");
  await page.getByLabel("Source API key",{exact:true}).fill(source.api_key);
  await page.getByLabel("Test subject",{exact:true}).fill("Public UI invoice copy");
  await page.getByRole("button",{name:"Submit test request",exact:true}).click();
  await expect(page.getByRole("link",{name:"Inspect submitted request",exact:true})).toBeVisible();
  await expect(page.getByLabel("Source API key",{exact:true})).toHaveValue("");
  expect(await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]))).not.toContain(source.api_key);
  await page.getByRole("link",{name:"Inspect submitted request",exact:true}).click();
  await expect(page.getByText("Public UI invoice copy",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Approve and route",exact:true})).toBeVisible();
  page.once("dialog",d=>d.accept());
  await page.getByRole("button",{name:"Approve and route",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Requests",exact:true})).toBeVisible();
});
