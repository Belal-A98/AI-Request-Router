import { chromium, expect } from "@playwright/test";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const temp = await mkdtemp(join(tmpdir(), "airr-public-test-"));
const output = resolve(process.env.AIRR_SHOWCASE_ARTIFACTS || "test-results");
const password = randomBytes(24).toString("base64url");
const port = Number(process.env.AIRR_SHOWCASE_TEST_PORT || 18129);
const base = `http://127.0.0.1:${port}`;
const server = spawn(
  process.env.AIRR_SHOWCASE_PYTHON || "python",
  [
    "-c",
    "import os,uvicorn;from pathlib import Path;from airr_showcase.app import create_app;uvicorn.run(create_app(Path(os.environ['AIRR_SHOWCASE_DB']),os.environ['AIRR_SHOWCASE_PASSWORD']),host='127.0.0.1',port=int(os.environ['AIRR_SHOWCASE_TEST_PORT']))",
  ],
  {
    cwd: root,
    stdio: ["ignore", "ignore", "pipe"],
    env: {
      ...process.env,
      PYTHONPATH: join(root, "src"),
      AIRR_SHOWCASE_DB: join(temp, "test.sqlite"),
      AIRR_SHOWCASE_PASSWORD: password,
      AIRR_SHOWCASE_TEST_PORT: String(port),
    },
  },
);
let startupError = false;
server.on("error", () => {
  startupError = true;
});
server.stderr.on("data", () => {});
let browser;
const receipt = {
  mocked_network: false,
  classifier: "rules",
  checks: [],
  javascript_errors: 0,
};
try {
  await mkdir(output, { recursive: true });
  let ready = false;
  for (let n = 0; n < 100; n++) {
    if (startupError || server.exitCode !== null)
      throw new Error("Sample server failed to start");
    try {
      if ((await fetch(base + "/health")).ok) {
        ready = true;
        break;
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 100));
  }
  if (!ready) throw new Error("Sample did not become ready");
  browser = await chromium.launch({
    ...(process.env.AIRR_BROWSER_EXECUTABLE_PATH
      ? { executablePath: process.env.AIRR_BROWSER_EXECUTABLE_PATH }
      : {}),
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  page.on("pageerror", () => receipt.javascript_errors++);
  await page.goto(base);
  await page.getByLabel("Demo password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(
    page.getByRole("heading", { name: "Every request. A clear next step." }),
  ).toBeVisible();
  receipt.checks.push("login");

  async function create(subject, message) {
    await page.getByRole("button", { name: "New request" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Subject", { exact: true }).fill(subject);
    await dialog.getByLabel("Message", { exact: true }).fill(message);
    await dialog.getByRole("button", { name: "Create and classify" }).click();
    await expect(
      page.getByRole("heading", { name: subject, exact: true }),
    ).toBeVisible();
  }
  async function close() {
    await page
      .getByRole("button", { name: "Close request inspection" })
      .click();
  }
  await create(
    "Invoice copy for the finance team",
    "Please send invoice 1001 for our records.",
  );
  await page
    .getByLabel("Decision reason", { exact: true })
    .fill("Invoice request verified by the reviewer.");
  await page
    .getByRole("button", { name: "Approve & record", exact: true })
    .click();
  await expect(
    page.getByText("Approved by a human reviewer.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Delivery recorded internally", { exact: true }),
  ).toBeVisible();
  receipt.checks.push("create_classify_human_approve_internal_delivery");
  await close();
  await create(
    "Duplicate subscription quote",
    "Please send a duplicate subscription quote.",
  );
  await page
    .getByLabel("Decision reason", { exact: true })
    .fill("Duplicate inquiry; no action needed.");
  await page
    .getByRole("button", { name: "Reject request", exact: true })
    .click();
  await expect(
    page.getByText("Rejected", { exact: true }).last(),
  ).toBeVisible();
  receipt.checks.push("human_reject_no_delivery");
  await close();

  await page.getByRole("button", { name: "Approval policy" }).click();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Draft saved");
  await page
    .getByRole("button", { name: "Preview saved draft", exact: true })
    .click();
  await expect(
    page.getByText("Would automatically approve", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Activate reviewed draft", exact: true })
    .click();
  await expect(page.locator("#policy-status")).toContainText("active");
  receipt.checks.push("save_preview_activate_policy");
  await page.screenshot({
    path: join(output, "showcase-policy.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Request inbox" }).click();
  await create("Monthly invoice copy", "Please send our monthly invoice.");
  await expect(
    page.getByText("Automatically approved by policy revision 1.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByText("Delivery recorded internally", { exact: true }),
  ).toBeVisible();
  receipt.checks.push("policy_automatic_approval");
  await page.screenshot({
    path: join(output, "showcase-inspection.png"),
    fullPage: true,
  });
  await close();
  await create(
    "Refund for a duplicate invoice",
    "Please refund the duplicate invoice charge.",
  );
  await expect(
    page.getByRole("heading", { name: "Human decision", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("A human-review phrase matched; manual review wins.", {
      exact: true,
    }),
  ).toBeVisible();
  receipt.checks.push("sensitive_request_manual_override");
  await close();
  await create(
    "Urgent login issue",
    "An urgent login error prevents access to our workspace.",
  );
  await close();
  await page.screenshot({
    path: join(output, "showcase-inbox.png"),
    fullPage: true,
  });

  for (const [state, count] of [
    ["PENDING_REVIEW", 2],
    ["COMPLETED", 2],
    ["REJECTED", 1],
  ]) {
    await page
      .getByRole("combobox", { name: "Status", exact: true })
      .selectOption(state);
    await expect(page.locator("#request-rows tr")).toHaveCount(count);
    await expect(page.locator("#request-rows tr td:nth-child(4)")).toHaveText(
      Array(count).fill(
        {
          PENDING_REVIEW: "Awaiting review",
          COMPLETED: "Completed",
          REJECTED: "Rejected",
        }[state],
      ),
    );
  }
  await page
    .getByRole("combobox", { name: "Status", exact: true })
    .selectOption("");
  await expect(page.locator("#request-rows tr")).toHaveCount(5);
  receipt.checks.push("status_filters");

  await create(
    "<img src=x onerror=alert(1)>",
    "This synthetic subject checks text-only rendering.",
  );
  await expect(
    page.getByRole("heading", {
      name: "<img src=x onerror=alert(1)>",
      exact: true,
    }),
  ).toBeVisible();
  expect(await page.locator("#detail-content img").count()).toBe(0);
  receipt.checks.push("untrusted_text_is_not_html");
  await close();
  await page.getByRole("button", { name: "Approval policy" }).click();
  await page.getByRole("button", { name: "Pause policy", exact: true }).click();
  await expect(page.locator("#policy-status")).toHaveText(
    "Human review is the default",
  );
  await page.getByRole("button", { name: "Request inbox" }).click();
  await create("Invoice after pause", "Please send invoice 2002.");
  await expect(
    page.getByRole("heading", { name: "Human decision", exact: true }),
  ).toBeVisible();
  receipt.checks.push("pause_restores_manual_default");
  await close();
  await page.getByRole("button", { name: "Activity journal" }).click();
  await expect(page.getByText("POLICY PAUSED", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Request inbox" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: join(output, "showcase-mobile.png"),
    fullPage: true,
  });
  receipt.mobile = await page.evaluate(() => ({
    viewport: innerWidth,
    width: document.documentElement.scrollWidth,
  }));
  expect(receipt.mobile.width <= receipt.mobile.viewport).toBe(true);
  receipt.checks.push("mobile_layout");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByLabel("Demo password", { exact: true })).toBeVisible();
  expect(receipt.javascript_errors).toBe(0);
  receipt.success = true;
} finally {
  if (browser) await browser.close();
  server.kill("SIGTERM");
  await new Promise((r) => {
    if (server.exitCode !== null || startupError) return r();
    server.once("exit", r);
    const timer = setTimeout(() => {
      server.kill("SIGKILL");
      r();
    }, 5000);
    timer.unref();
  });
  await rm(temp, { recursive: true, force: true });
  await mkdir(output, { recursive: true });
  await writeFile(
    join(output, "browser-receipt.json"),
    JSON.stringify(receipt, null, 2),
  );
}
console.log(JSON.stringify(receipt));
