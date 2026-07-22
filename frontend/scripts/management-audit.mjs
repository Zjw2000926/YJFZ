import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const runId = new Date().toISOString().replace(/[:.]/g, "-");
const outDir = path.join(repoRoot, "logs", "management-audit", runId);
fs.mkdirSync(outDir, { recursive: true });

const baseUrl = process.env.AUDIT_BASE_URL || "http://127.0.0.1:3010";
const issues = [];
const snapshots = [];

const badPagePatterns = [
  { code: "PAGE_ERROR_TEXT", re: /页面出错了|Method Not Allowed|Internal Server Error|Network Error|Cannot read properties|undefined is not/ },
  { code: "MOJIBAKE", re: /\uFFFD|鐧诲綍|鍊欒瘖|棰勬|鎻愪氦|璁板綍|浠呯敤|澶勭悊/ },
];

function requiredEnv(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing required environment variable: ${name}`);
  return value;
}

const accounts = {
  teacher: { username: process.env.AUDIT_TEACHER_USER || "teacher1", password: requiredEnv("AUDIT_TEACHER_PASSWORD") },
  admin: { username: process.env.AUDIT_ADMIN_USER || "admin", password: requiredEnv("AUDIT_ADMIN_PASSWORD") },
  reviewer: { username: process.env.AUDIT_REVIEWER_USER || "reviewer1", password: requiredEnv("AUDIT_REVIEWER_PASSWORD") },
  student: { username: process.env.AUDIT_STUDENT_USER || "student1", password: requiredEnv("AUDIT_STUDENT_PASSWORD") },
};

function addIssue(flow, stage, code, message, screenshot = null, detail = null) {
  issues.push({ flow, stage, code, message, screenshot, detail });
}

async function shot(page, name) {
  const file = path.join(outDir, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  snapshots.push(file);
  return file;
}

async function scanPage(page, flow, stage) {
  const text = await page.locator("body").innerText().catch(() => "");
  for (const pattern of badPagePatterns) {
    const hit = pattern.re.exec(text);
    if (hit) {
      const screenshot = await shot(page, `${flow}-${stage}-${pattern.code}`);
      addIssue(flow, stage, pattern.code, `Page contains disallowed text: ${hit[0]}`, screenshot, text.slice(0, 2000));
    }
  }
  if (!text.trim()) {
    const screenshot = await shot(page, `${flow}-${stage}-blank`);
    addIssue(flow, stage, "BLANK_PAGE", "Page body is blank.", screenshot);
  }
  return text;
}

async function makePage(browser, flow) {
  const page = await browser.newPage();
  page.on("pageerror", async (error) => {
    const screenshot = await shot(page, `${flow}-pageerror`);
    addIssue(flow, "runtime", "PAGE_EXCEPTION", error.message, screenshot);
  });
  page.on("console", async (message) => {
    if (!["error", "warning"].includes(message.type())) return;
    const text = message.text();
    if (/React DevTools|vite/i.test(text)) return;
    const screenshot = await shot(page, `${flow}-console-${message.type()}`);
    addIssue(flow, "runtime", `CONSOLE_${message.type().toUpperCase()}`, text, screenshot);
  });
  page.on("response", async (response) => {
    if (!response.url().includes("/api/") || response.status() < 400) return;
    let body = "";
    try {
      body = await response.text();
    } catch {
      body = "";
    }
    const screenshot = await shot(page, `${flow}-api-${response.status()}`);
    addIssue(flow, "network", "API_FAILURE", `${response.status()} ${response.url()}`, screenshot, body.slice(0, 600));
  });
  return page;
}

async function login(page, account) {
  await page.goto(`${baseUrl}/login`, { waitUntil: "networkidle" });
  await page.locator("input").nth(0).fill(account.username);
  await page.locator("input").nth(1).fill(account.password);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL(/\/triage/, { timeout: 15000 });
}

async function assertTexts(page, flow, stage, expectedTexts) {
  const text = await scanPage(page, flow, stage);
  for (const expected of expectedTexts) {
    if (!text.includes(expected)) {
      const screenshot = await shot(page, `${flow}-${stage}-missing-${expected}`);
      addIssue(flow, stage, "MISSING_EXPECTED_TEXT", `Missing text: ${expected}`, screenshot, text.slice(0, 2000));
    }
  }
  return text;
}

async function clickTab(page, label) {
  const tab = page.getByRole("button", { name: label }).first();
  if (await tab.count().catch(() => 0)) {
    await tab.click();
  } else {
    await page.getByText(label).first().click();
  }
  await page.waitForTimeout(900);
}

async function auditCaseReviewDetail(page, flow) {
  const detailButton = page.getByRole("button", { name: "详情" }).first();
  const detailCount = await detailButton.count().catch(() => 0);
  if (!detailCount) {
    const screenshot = await shot(page, `${flow}-case-detail-button-missing`);
    addIssue(flow, "case-review-detail", "CASE_DETAIL_BUTTON_MISSING", "Case library does not expose a detail button for review.", screenshot);
    return;
  }
  await detailButton.click();
  await page.getByText("病例审核详情").first().waitFor({ timeout: 12000 });
  await page.waitForTimeout(600);
  await shot(page, `${flow}-case-review-detail`);
  await assertTexts(page, flow, "case-review-detail", [
    "病例审核详情",
    "基础信息",
    "患者资料与初始场景",
    "标准答案与处置依据",
    "评分规则、严重错误与校验结果",
    "评分维度",
    "严重错误",
    "数据校验",
  ]);
  const detailText = await page.locator("body").innerText();
  if (/暂无\s*\n?\s*暂无\s*\n?\s*暂无/.test(detailText)) {
    const screenshot = await shot(page, `${flow}-case-review-detail-too-empty`);
    addIssue(flow, "case-review-detail", "CASE_DETAIL_SECTIONS_EMPTY", "Case review detail appears to contain multiple empty audit sections.", screenshot, detailText.slice(0, 2000));
  }
  const closeButton = page.getByRole("button", { name: "关闭" }).last();
  if (await closeButton.count().catch(() => 0)) {
    await closeButton.click();
    await page.waitForTimeout(300);
  }
}

async function auditAdminLike(browser, role, account) {
  const flow = `${role}-admin`;
  const page = await makePage(browser, flow);
  await login(page, account);
  await page.goto(`${baseUrl}/triage/admin`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  await shot(page, `${flow}-landing`);

  if (role === "reviewer") {
    const landingText = await assertTexts(page, flow, "landing", ["预检分诊管理", "审核员端", "病例库", "审核状态"]);
    for (const forbidden of ["教师首页", "管理首页", "班级管理", "任务发布", "成绩报告", "数据看板", "导出"]) {
      if (landingText.includes(forbidden)) {
        const screenshot = await shot(page, `${flow}-forbidden-${forbidden}`);
        addIssue(flow, "landing", "FORBIDDEN_REVIEWER_TAB_VISIBLE", `Reviewer can see forbidden tab: ${forbidden}`, screenshot, landingText.slice(0, 2000));
      }
    }
  } else {
    await assertTexts(page, flow, "overview", ["预检分诊管理", role === "admin" ? "管理首页" : "教师首页", "训练总次数"]);
  }

  const tabs = role === "reviewer"
    ? [
        ["cases", "病例库", ["病例库", "审核状态"]],
        ["reviews", "专家复核", ["专家复核"]],
      ]
    : [
        ["cohorts", "班级管理", ["创建班级", "显示"]],
        ["cases", "病例库", ["病例库", "审核状态"]],
        ["tasks", "任务发布", ["发布", "任务"]],
        ["records", "成绩报告", ["成绩报告", "导出"]],
        ["reviews", "专家复核", ["专家复核"]],
        ["analytics", "数据看板", ["数据看板", "平均分"]],
        ["export", "导出", ["导出"]],
      ];

  for (const [stage, label, expected] of tabs) {
    await clickTab(page, label);
    await shot(page, `${flow}-${stage}`);
    await assertTexts(page, flow, stage, expected);
    if (stage === "cases") {
      await auditCaseReviewDetail(page, flow);
    }
  }
  await page.close();
}

async function auditStudent(browser) {
  const page = await makePage(browser, "student");
  await login(page, accounts.student);
  await page.goto(`${baseUrl}/triage`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1000);
  await shot(page, "student-case-list");
  await assertTexts(page, "student", "case-list", ["病例", "仅用于教学训练"]);

  await page.goto(`${baseUrl}/triage/tasks`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1200);
  await shot(page, "student-tasks");
  await assertTexts(page, "student", "tasks", ["我的任务"]);
  await page.close();
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  try {
    await auditStudent(browser);
    await auditAdminLike(browser, "teacher", accounts.teacher);
    await auditAdminLike(browser, "admin", accounts.admin);
    await auditAdminLike(browser, "reviewer", accounts.reviewer);
  } finally {
    await browser.close();
  }

  const result = { runId, outDir, issueCount: issues.length, issues, snapshots };
  fs.writeFileSync(path.join(outDir, "audit-result.json"), JSON.stringify(result, null, 2), "utf-8");
  console.log(JSON.stringify(result, null, 2));
  if (issues.length) process.exitCode = 2;
}

main().catch((error) => {
  const result = { runId, outDir, fatal: error.message, stack: error.stack, issues, snapshots };
  fs.writeFileSync(path.join(outDir, "audit-result.json"), JSON.stringify(result, null, 2), "utf-8");
  console.error(JSON.stringify(result, null, 2));
  process.exit(1);
});
