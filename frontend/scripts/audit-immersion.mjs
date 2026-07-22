import { chromium } from "@playwright/test";
import fs from "node:fs/promises";
import path from "node:path";

const baseUrl = process.env.AUDIT_BASE_URL || "http://127.0.0.1:3010";
const apiBaseUrl = process.env.AUDIT_API_BASE_URL || "http://127.0.0.1:8010/api";
const student = {
  username: process.env.AUDIT_STUDENT_USER || "student1",
  password: process.env.AUDIT_STUDENT_PASSWORD,
};
const teacher = {
  username: process.env.AUDIT_TEACHER_USER || "teacher1",
  password: process.env.AUDIT_TEACHER_PASSWORD,
};

if (!student.password) throw new Error("AUDIT_STUDENT_PASSWORD is required");

const outputDir = path.resolve("test-results", "immersion-audit");
await fs.mkdir(outputDir, { recursive: true });

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
let recordId = "";

async function screenshot(name) {
  await page.screenshot({ path: path.join(outputDir, name), fullPage: true });
}

async function cleanup() {
  if (!recordId || !teacher.password) return;
  const loginResponse = await fetch(`${apiBaseUrl}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(teacher),
  });
  if (!loginResponse.ok) return;
  const { access_token: token } = await loginResponse.json();
  await fetch(`${apiBaseUrl}/triage/training/records/bulk-delete`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ ids: [recordId] }),
  });
}

try {
  await page.goto(`${baseUrl}/login`);
  await page.fill('input[placeholder="用户名"]', student.username);
  await page.fill('input[placeholder="密码"]', student.password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/);
  await page.goto(`${baseUrl}/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001`);
  await page.getByTestId("bedside-monitor").waitFor({ state: "visible" });
  recordId = new URL(page.url()).searchParams.get("record_id") || "";

  await screenshot("01-desktop-unmeasured.png");
  await page.getByTestId("measure-all-vitals").click();
  await page.getByTestId("monitor-heart_rate").getByText("94", { exact: true }).waitFor({ timeout: 15000 });
  await screenshot("02-desktop-measured.png");

  await page.getByTestId("triage-level-3").click();
  await page.getByTestId("zone-option-yellow").click();
  await page.getByLabel("心电监护", { exact: true }).check();
  await page.getByTestId("record-initial-triage").click();
  const modal = page.getByTestId("follow-up-decision-modal");
  await modal.getByRole("button", { name: "15分钟后复评", exact: true }).click();
  await modal.getByTestId("submit-follow-up-decision").click();
  await page.getByTestId("time-advance-transition").waitFor({ state: "visible" });
  await screenshot("03-time-advance.png");
  await page.locator('[data-testid="patient-state-update"][data-minute="15"]').waitFor({ state: "visible" });
  await screenshot("04-desktop-stale-at-t15.png");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByTestId("bedside-monitor").scrollIntoViewIfNeeded();
  await screenshot("05-mobile-t15.png");
  const metrics = await page.evaluate(() => {
    const stage = document.querySelector('[data-testid="patient-observation-stage"]')?.getBoundingClientRect();
    const monitor = document.querySelector('[data-testid="bedside-monitor"]')?.getBoundingClientRect();
    return {
      viewportWidth: window.innerWidth,
      documentWidth: document.documentElement.scrollWidth,
      horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
      stage: stage && { left: stage.left, right: stage.right, width: stage.width },
      monitor: monitor && { left: monitor.left, right: monitor.right, width: monitor.width },
    };
  });
  console.log(JSON.stringify({ outputDir, recordId, metrics }, null, 2));
} finally {
  await cleanup().catch(() => {});
  await browser.close();
}
