import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const runId = new Date().toISOString().replace(/[:.]/g, "-");
const outDir = path.join(repoRoot, "logs", "assignment-workflow-audit", runId);
fs.mkdirSync(outDir, { recursive: true });

const baseUrl = process.env.AUDIT_BASE_URL || "http://127.0.0.1:3010";
const apiBaseUrl = process.env.AUDIT_API_BASE_URL || "http://127.0.0.1:8010/api";
const issues = [];
const snapshots = [];
const created = { cohortIds: [], taskIds: [], recordIds: [] };

function requiredEnv(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing required environment variable: ${name}`);
  return value;
}

const teacher = { username: process.env.AUDIT_TEACHER_USER || "teacher1", password: requiredEnv("AUDIT_TEACHER_PASSWORD") };
const student = { username: process.env.AUDIT_STUDENT_USER || "student1", password: requiredEnv("AUDIT_STUDENT_PASSWORD") };
const caseIds = ["TRIAGE-006", "TRIAGE-002"];
const taskTitle = `端到端任务闭环巡检-${runId.slice(-8)}`;

const reportSections = [
  "\u5206\u8bca\u51b3\u7b56\u5bf9\u6bd4",
  "\u8bad\u7ec3\u6d41\u7a0b\u6982\u89c8",
  "\u5206\u9879\u8bc4\u5206",
  "\u4e13\u5bb6\u53cd\u9988",
  "\u539f\u59cb\u64cd\u4f5c\u8bb0\u5f55",
];

function addIssue(stage, code, message, detail = null, screenshot = null) {
  issues.push({ stage, code, message, detail, screenshot });
}

async function shot(page, name) {
  const file = path.join(outDir, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  snapshots.push(file);
  return file;
}

async function api(pathname, { method = "GET", token, body } = {}) {
  const res = await fetch(`${apiBaseUrl}${pathname}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    throw new Error(`${method} ${pathname} -> ${res.status}: ${JSON.stringify(data).slice(0, 500)}`);
  }
  return data;
}

async function loginApi(account) {
  const data = await api("/auth/login", { method: "POST", body: account });
  return data.access_token;
}

async function setupAssignment() {
  const teacherToken = await loginApi(teacher);
  const users = await api("/triage/users?role=student", { token: teacherToken });
  const studentUser = users.items.find((item) => item.username === student.username);
  if (!studentUser) throw new Error(`${student.username} not found in /triage/users`);

  const cohort = await api("/triage/cohorts", {
    method: "POST",
    token: teacherToken,
    body: { name: `巡检班级-${runId.slice(-8)}`, description: "端到端巡检自动创建，结束后自动清理" },
  });
  created.cohortIds.push(cohort.id);

  await api(`/triage/cohorts/${cohort.id}/members`, {
    method: "POST",
    token: teacherToken,
    body: { user_id: studentUser.id },
  });

  const task = await api("/triage/tasks", {
    method: "POST",
    token: teacherToken,
    body: {
      title: taskTitle,
      description: "验证教师发布任务、学员选病例、进入训练、提交报告的完整链路",
      cohort_id: cohort.id,
      mode: "practice",
      case_external_ids: caseIds,
      time_limit_minutes: 12,
      show_feedback_immediately: true,
      show_standard_answer: false,
      attempt_limit: 2,
      allow_retry: true,
    },
  });
  created.taskIds.push(task.id);
  return { teacherToken, task, cohort };
}

async function loginPage(page, account) {
  await page.goto(`${baseUrl}/login`, { waitUntil: "networkidle" });
  await page.locator("input").nth(0).fill(account.username);
  await page.locator("input").nth(1).fill(account.password);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL(/\/triage/, { timeout: 15000 });
}

async function completeOneCaseFromTask(page, task) {
  await loginPage(page, student);
  await page.goto(`${baseUrl}/triage/tasks`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1000);
  await shot(page, "student-task-list");
  const pageText = await page.locator("body").innerText();
  if (!pageText.includes(taskTitle)) {
    addIssue("student-task-list", "TASK_NOT_VISIBLE", "Teacher-created task is not visible to the assigned student.", pageText.slice(0, 2000), await shot(page, "task-not-visible"));
    return null;
  }
  if (!pageText.includes("2") || !pageText.includes("0/2")) {
    addIssue("student-task-list", "CASE_COUNT_NOT_CLEAR", "Task card does not clearly show two assigned cases and completion progress.", pageText.slice(0, 2000), await shot(page, "task-progress-unclear"));
  }

  await page.getByRole("button", { name: /选择病例|查看病例/ }).first().click();
  await page.waitForTimeout(500);
  let modalText = await page.locator("body").innerText();
  if (!modalText.includes(caseIds[0]) || !modalText.includes(caseIds[1])) {
    addIssue("case-selection", "ASSIGNED_CASES_NOT_LISTED", "Task modal did not list both assigned cases before entering training.", modalText.slice(0, 2000), await shot(page, "case-selection-missing"));
    return null;
  }
  await shot(page, "student-case-selection");

  await page.getByRole("button", { name: /开始|重新开始|继续/ }).first().click();
  await page.waitForURL(/\/triage\/training\/start/, { timeout: 20000 });
  await page.getByTestId("measure-all-vitals").waitFor({ timeout: 20000 });
  await shot(page, "training-start-from-task");

  await page.getByTestId("measure-all-vitals").click();
  await page.waitForTimeout(700);
  await page.getByTestId("triage-level-4").click();
  await page.getByTestId("zone-option-green").click();
  await page.locator("textarea").nth(0).fill("胸壁疼痛，按压加重，无明显心源性胸痛表现，记录候诊观察和复评要求。");
  await page.locator("textarea").nth(1).fill("绿区候诊，告知症状变化及时报告护士。");
  await page.getByTestId("record-initial-triage").click();
  const followUpModal = page.getByTestId("follow-up-decision-modal");
  await followUpModal.waitFor({ timeout: 10000 });
  await followUpModal.getByTestId("follow-up-decision-panel").locator("button").first().click();
  await followUpModal.getByTestId("submit-follow-up-decision").click();
  await followUpModal.waitFor({ state: "hidden", timeout: 10000 }).catch(() => {});

  await page.getByTestId("submit-triage").click();
  await page.getByTestId("confirm-ok").click();
  await page.waitForURL(/\/triage\/record\//, { timeout: 20000 });
  const recordId = page.url().match(/\/triage\/record\/([^/?#]+)/)?.[1];
  if (recordId) created.recordIds.push(recordId);
  await page.waitForLoadState("networkidle");
  const reportReady = await page
    .getByText(reportSections[0])
    .first()
    .waitFor({ timeout: 12000 })
    .then(() => true)
    .catch(() => false);
  if (!reportReady) {
    addIssue(
      "student-report",
      "REPORT_NOT_RENDERED_AFTER_SUBMIT",
      "URL changed to the report route, but the detailed report did not render within 12 seconds.",
      { url: page.url(), text: (await page.locator("body").innerText()).slice(0, 2000) },
      await shot(page, "report-not-rendered-after-submit"),
    );
  }
  await shot(page, "student-task-report");
  const reportText = await page.locator("body").innerText();
  const reportUrl = page.url();
  for (const expected of reportSections) {
    if (!reportText.includes(expected)) {
      addIssue("student-report", "REPORT_SECTION_MISSING", `Report missing section: ${expected}`, { url: reportUrl, text: reportText.slice(0, 2000) }, await shot(page, `report-missing-${expected}`));
    }
  }

  await page.goto(`${baseUrl}/triage/tasks`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1000);
  await shot(page, "student-task-progress-after-submit");
  const afterText = await page.locator("body").innerText();
  if (!afterText.includes("1/2")) {
    addIssue("student-task-progress", "TASK_PROGRESS_NOT_UPDATED", "Task progress did not update to 1/2 after submitting one assigned case.", afterText.slice(0, 2000), await shot(page, "progress-not-updated"));
  }
  return recordId;
}

async function verifyTeacherRecord(teacherToken, task, recordId) {
  const attempts = await api(`/triage/tasks/${task.id}/attempts`, { token: teacherToken });
  if (!attempts.items.some((item) => item.record_id === recordId)) {
    addIssue("teacher-attempts", "ATTEMPT_NOT_LINKED", "Submitted student record is not linked to the teacher task attempts list.", attempts);
  }
  const records = await api("/triage/training/records/all", { token: teacherToken });
  if (!records.items.some((item) => item.id === recordId)) {
    addIssue("teacher-records", "RECORD_NOT_VISIBLE_TO_TEACHER", "Teacher cannot see submitted training record after task completion.", records.items.slice(0, 5));
  }
}

async function cleanup() {
  const teacherToken = await loginApi(teacher).catch(() => null);
  if (!teacherToken) return;
  if (created.recordIds.length) {
    await api("/triage/training/records/bulk-delete", {
      method: "POST",
      token: teacherToken,
      body: { ids: [...new Set(created.recordIds)] },
    }).catch((error) => {
      if (!error.message.includes("No matching")) addIssue("cleanup", "RECORD_CLEANUP_FAILED", error.message);
    });
  }
  if (created.taskIds.length) {
    await api("/triage/tasks/bulk-delete", {
      method: "POST",
      token: teacherToken,
      body: { ids: [...new Set(created.taskIds)] },
    }).catch((error) => {
      if (!error.message.includes("No matching")) addIssue("cleanup", "TASK_CLEANUP_FAILED", error.message);
    });
  }
  if (created.cohortIds.length) {
    await api("/triage/cohorts/bulk-delete", {
      method: "POST",
      token: teacherToken,
      body: { ids: [...new Set(created.cohortIds)] },
    }).catch((error) => {
      if (!error.message.includes("No matching")) addIssue("cleanup", "COHORT_CLEANUP_FAILED", error.message);
    });
  }
}

async function main() {
  let teacherToken;
  let task;
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  page.setDefaultTimeout(30000);
  page.on("pageerror", async (error) => {
    addIssue("runtime", "PAGE_EXCEPTION", error.message, null, await shot(page, "page-exception"));
  });
  page.on("console", async (message) => {
    if (!["error", "warning"].includes(message.type())) return;
    const text = message.text();
    if (/React DevTools|vite/i.test(text)) return;
    addIssue("runtime", `CONSOLE_${message.type().toUpperCase()}`, text);
  });
  page.on("response", async (response) => {
    if (!response.url().includes("/api/") || response.status() < 400) return;
    const body = await response.text().catch(() => "");
    addIssue("network", "API_FAILURE", `${response.status()} ${response.url()}`, body.slice(0, 600), await shot(page, `api-${response.status()}`));
  });

  try {
    ({ teacherToken, task } = await setupAssignment());
    const recordId = await completeOneCaseFromTask(page, task);
    if (recordId) await verifyTeacherRecord(teacherToken, task, recordId);
  } finally {
    await browser.close();
    await cleanup();
  }

  const result = { runId, outDir, issueCount: issues.length, issues, snapshots, created };
  fs.writeFileSync(path.join(outDir, "audit-result.json"), JSON.stringify(result, null, 2), "utf-8");
  console.log(JSON.stringify(result, null, 2));
  if (issues.length) process.exitCode = 2;
}

main().catch(async (error) => {
  await cleanup();
  const result = { runId, outDir, fatal: error.message, stack: error.stack, issues, snapshots, created };
  fs.writeFileSync(path.join(outDir, "audit-result.json"), JSON.stringify(result, null, 2), "utf-8");
  console.error(JSON.stringify(result, null, 2));
  process.exit(1);
});
