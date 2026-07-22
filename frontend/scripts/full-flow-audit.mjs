import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
const runId = new Date().toISOString().replace(/[:.]/g, "-");
const outDir = path.join(repoRoot, "logs", "full-flow-audit", runId);
fs.mkdirSync(outDir, { recursive: true });

const baseUrl = process.env.AUDIT_BASE_URL || "http://127.0.0.1:3010";
const issues = [];
const snapshots = [];
const createdRecordIds = [];

function requiredEnv(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing required environment variable: ${name}`);
  return value;
}

const auditStudent = {
  username: process.env.AUDIT_STUDENT_USER || "student1",
  password: requiredEnv("AUDIT_STUDENT_PASSWORD"),
};
const auditTeacher = {
  username: process.env.AUDIT_TEACHER_USER || "teacher1",
  password: requiredEnv("AUDIT_TEACHER_PASSWORD"),
};

const LEVEL = {
  one: "\u2160\u7ea7",
  two: "\u2161\u7ea7",
  three: "\u2162\u7ea7",
  four: "\u2163\u7ea7",
};
const ZONE = {
  red: "\u7ea2\u533a",
  yellow: "\u9ec4\u533a",
  green: "\u7eff\u533a",
};

const badTextPatterns = [
  { code: "MOJIBAKE", re: /\uFFFD|鐧诲綍|鍊欒瘖|棰勬|鎻愪氦|璁板綍|浠呯敤|澶勭悊/ },
  { code: "INTERNAL_FIELD", re: /当前主诉|当前症状|病例事实|规则审查|standard_answer|chief_complaint|patient_state|vital_sign|available_dialogue_slots|严重程度\/疼痛评分/ },
  { code: "OBJECTIVE_VITAL_IN_PATIENT_REPLY", re: /\b(BP|HR|RR|SpO2|SpO₂)\b|mmHg|次\/分|\d{2,3}\/\d{2,3}|血压.*\d|心率.*\d/ },
  { code: "SYSTEM_RISK_LANGUAGE_IN_PATIENT_REPLY", re: /\bNRS\b|疼痛评分|提示[^，。；;、]{0,18}风险|休克[^，。；;、]{0,12}风险|低估分诊风险|规则引擎|评分依据|标准答案/ },
  { code: "CHARTING_STYLE_IN_PATIENT_REPLY", re: /(^|[，。；;、])诉[一-龥]{1,12}($|[，。；;、])|面色苍白|额部冷汗|神志清楚/ },
];

async function shot(page, name) {
  const file = path.join(outDir, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  snapshots.push(file);
  return file;
}

function addIssue(flow, stage, code, message, screenshot = null, detail = null) {
  issues.push({ flow, stage, code, message, screenshot, detail });
}

async function scanPageText(page, flow, stage) {
  const text = await page.locator("body").innerText().catch(() => "");
  const hit = badTextPatterns[0].re.exec(text);
  if (hit) {
    const screenshot = await shot(page, `${flow}-${stage}-bad-text`);
    addIssue(flow, stage, "MOJIBAKE_OR_CORRUPTED_TEXT", `Page contains corrupted text marker: ${hit[0]}`, screenshot);
  }
}

async function scanPatientReplies(page, flow, stage) {
  const replies = await page.locator(".msg-row.patient .msg-bubble p").allInnerTexts().catch(() => []);
  for (const reply of replies) {
    for (const pattern of badTextPatterns.slice(1)) {
      const hit = pattern.re.exec(reply);
      if (hit) {
        const screenshot = await shot(page, `${flow}-${stage}-${pattern.code}`);
        addIssue(
          flow,
          stage,
          pattern.code,
          `Patient reply contains disallowed marker: ${hit[0]}`,
          screenshot,
          reply
        );
      }
    }
  }
}

async function login(page) {
  await page.goto(`${baseUrl}/login`, { waitUntil: "networkidle" });
  await page.locator("input").nth(0).fill(auditStudent.username);
  await page.locator("input").nth(1).fill(auditStudent.password);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL(/\/triage/, { timeout: 15000 });
}

async function sendQuestion(page, text, flow, stage) {
  const before = await page.locator(".msg-row.patient .msg-bubble p").count().catch(() => 0);
  await page.locator(".training-input-bar input").fill(text);
  await page.locator(".training-input-bar .send-btn").click();
  try {
    await page.waitForFunction(
      (count) => document.querySelectorAll(".msg-row.patient .msg-bubble p").length > count,
      before,
      { timeout: 35000 }
    );
  } catch {
    const screenshot = await shot(page, `${flow}-${stage}-no-patient-reply`);
    addIssue(flow, stage, "NO_PATIENT_REPLY", "Question did not receive a patient reply within 35s.", screenshot, text);
  }
  await scanPatientReplies(page, flow, stage);
}

async function chooseFollowUp(page, optionIndex, flow, stage) {
  const modal = page.getByTestId("follow-up-decision-modal");
  await modal.waitFor({ timeout: 10000 });
  await modal.getByTestId("follow-up-decision-panel").locator("button").nth(optionIndex).click();
  await modal.getByTestId("submit-follow-up-decision").click();
  await modal.waitFor({ state: "hidden", timeout: 10000 }).catch(() => {});
  await scanPageText(page, flow, stage);
}

async function expectStateCardMinute(page, flow, stage, minute) {
  const label = `\u6a21\u62df\u7b2c${minute}\u5206\u949f\u60a3\u8005\u72b6\u6001`;
  const count = await page.locator(`[data-testid="patient-state-update"][data-minute="${minute}"]`).count().catch(() => 0);
  if (!count) {
    const screenshot = await shot(page, `${flow}-${stage}-missing-minute-card`);
    addIssue(flow, stage, "MISSING_SIMULATION_MINUTE_CARD", `Missing state card title: ${label}`, screenshot);
  }
}

async function submitCurrentCase(page, flow) {
  const submit = page.getByTestId("submit-triage");
  if (!(await submit.isEnabled().catch(() => false))) {
    const screenshot = await shot(page, `${flow}-submit-disabled`);
    addIssue(flow, "submit", "SUBMIT_DISABLED", "Submit button is disabled near the end of the flow.", screenshot);
    return false;
  }
  await submit.click();
  await page.getByTestId("confirm-ok").click();
  await page.waitForURL(/\/triage\/record\//, { timeout: 20000 });
  const recordId = page.url().match(/\/triage\/record\/([^/?#]+)/)?.[1];
  if (recordId) createdRecordIds.push(recordId);
  await page.waitForLoadState("networkidle");
  const reportReady = await page.getByText("\u5206\u8bca\u51b3\u7b56\u5bf9\u6bd4").first().waitFor({ timeout: 12000 }).then(() => true).catch(() => false);
  if (!reportReady) {
    const screenshot = await shot(page, `${flow}-report-not-rendered`);
    addIssue(
      flow,
      "report",
      "REPORT_NOT_RENDERED",
      `URL changed to report route, but detailed report sections did not render. Current URL: ${page.url()}`,
      screenshot
    );
  }
  await shot(page, `${flow}-report`);
  await scanPageText(page, flow, "report");
  return true;
}

async function cleanupAuditRecords() {
  if (process.env.AUDIT_KEEP_RECORDS === "1" || createdRecordIds.length === 0) return;
  const ids = [...new Set(createdRecordIds)];
  try {
    const loginResp = await fetch(`${baseUrl}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(auditTeacher),
    });
    if (!loginResp.ok) throw new Error(`teacher login failed: ${loginResp.status}`);
    const { access_token: token } = await loginResp.json();
    const deleteResp = await fetch(`${baseUrl}/api/triage/training/records/bulk-delete`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ ids }),
    });
    if (!deleteResp.ok) throw new Error(`bulk delete failed: ${deleteResp.status}`);
  } catch (error) {
    addIssue(
      "global",
      "cleanup",
      "AUDIT_RECORD_CLEANUP_FAILED",
      `Audit records were created but not cleaned up: ${ids.join(", ")}`,
      null,
      error.message
    );
  }
}

async function runDynamicCase(page) {
  const flow = "dynamic";
  await page.goto(`${baseUrl}/triage/training/start?case=TRIAGE-DYN-RLQ-001&time_limit=20`, { waitUntil: "networkidle" });
  await page.getByTestId("measure-all-vitals").waitFor({ timeout: 15000 });
  await shot(page, `${flow}-start`);
  await scanPageText(page, flow, "start");

  await sendQuestion(page, "\u54ea\u91cc\u4e0d\u8212\u670d\uff1f", flow, "initial-chief-complaint");
  await sendQuestion(page, "\u4ec0\u4e48\u65f6\u5019\u5f00\u59cb\u75bc\u7684\uff1f\u6709\u6ca1\u6709\u6076\u5fc3\u5455\u5410\uff1f", flow, "initial-history");
  await sendQuestion(page, "\u6709\u6ca1\u6709\u6000\u5b55\u53ef\u80fd\uff1f", flow, "initial-risk-background");

  await page.getByTestId("measure-all-vitals").click();
  await page.waitForTimeout(800);
  await shot(page, `${flow}-initial-vitals`);

  await page.getByTestId("triage-level-3").click();
  await page.getByTestId("zone-option-yellow").click();
  await page.locator("textarea").nth(0).fill("\u53f3\u4e0b\u8179\u75db\u9010\u6e10\u52a0\u91cd\uff0c\u75bc\u75db\u8bc4\u52065\u5206\uff0c\u9700\u9ec4\u533a\u5019\u8bca\u5e76\u8bbe\u7f6e\u590d\u8bc4\u3002");
  await page.locator("textarea").nth(1).fill("\u544a\u77e5\u60a3\u8005\u75bc\u75db\u52a0\u91cd\u3001\u5934\u6655\u6216\u51b7\u6c57\u65f6\u7acb\u5373\u544a\u77e5\u62a4\u58eb\u3002");
  await page.getByTestId("record-initial-triage").click();
  await chooseFollowUp(page, 4, flow, "t15-follow-up");
  await expectStateCardMinute(page, flow, "t15-follow-up", 15);
  await shot(page, `${flow}-t15-state-card`);

  await page.getByTestId("open-follow-up-decision-modal").click();
  await chooseFollowUp(page, 4, flow, "t30-follow-up");
  await expectStateCardMinute(page, flow, "t30-follow-up", 30);
  await shot(page, `${flow}-t30-state-card`);

  await sendQuestion(page, "\u73b0\u5728\u611f\u89c9\u600e\u4e48\u6837\uff1f", flow, "reassessment-chat");
  await shot(page, `${flow}-reassessment-chat`);
  await page.getByTestId("measure-all-vitals").click();
  await page.waitForTimeout(800);
  await shot(page, `${flow}-reassessment-vitals`);

  await page.getByTestId("triage-level-2").click();
  await page.getByTestId("zone-option-red").click();
  const notify = page.locator('input[type="checkbox"]').first();
  if (!(await notify.isChecked().catch(() => false))) await notify.click();
  await page.locator("textarea").nth(0).fill("\u590d\u8bc4\u540e\u75bc\u75db\u52a0\u91cd\uff0c\u51fa\u73b0\u5934\u6655\u3001\u51b7\u6c57\u548c\u8840\u538b\u4e0b\u964d\u8d8b\u52bf\uff0c\u9700\u5347\u7ea7\u5904\u7406\u5e76\u901a\u77e5\u533b\u751f\u3002");
  await page.locator("textarea").nth(1).fill("\u8f6c\u5165\u7ea2\u533a\u6216\u6025\u8bca\u4f18\u5148\u5904\u7f6e\u533a\uff0c\u5df2\u901a\u77e5\u533b\u751f\uff0c\u8bb0\u5f55\u91cd\u65b0\u5206\u8bca\u7ed3\u679c\u3002");
  await submitCurrentCase(page, flow);
}

async function runStaticCase(page) {
  const flow = "static";
  await page.goto(`${baseUrl}/triage/training/start?case=TRIAGE-006&time_limit=20`, { waitUntil: "networkidle" });
  await page.getByTestId("measure-all-vitals").waitFor({ timeout: 15000 });
  await shot(page, `${flow}-start`);
  await scanPageText(page, flow, "start");

  await sendQuestion(page, "\u54ea\u91cc\u4e0d\u8212\u670d\uff1f", flow, "chief-complaint");
  await sendQuestion(page, "\u662f\u642c\u4e1c\u897f\u540e\u51fa\u73b0\u7684\u5417\uff1f\u75bc\u75db\u4f1a\u653e\u5c04\u5417\uff1f", flow, "focused-history");
  await sendQuestion(page, "\u6709\u6ca1\u6709\u51fa\u6c57\u3001\u6c14\u4fc3\u6216\u5934\u6655\uff1f", flow, "red-flags");

  await page.getByTestId("measure-all-vitals").click();
  await page.waitForTimeout(800);
  await shot(page, `${flow}-vitals`);

  await page.getByTestId("triage-level-4").click();
  await page.getByTestId("zone-option-green").click();
  await page.locator("textarea").nth(0).fill("\u642c\u91cd\u7269\u540e\u5c40\u90e8\u80f8\u58c1\u523a\u75db\uff0c\u6309\u538b\u52a0\u91cd\uff0c\u65e0\u653e\u5c04\u75db\u3001\u51fa\u6c57\u6216\u6c14\u4fc3\uff0c\u751f\u547d\u4f53\u5f81\u5e73\u7a33\u3002");
  await page.locator("textarea").nth(1).fill("\u7eff\u533a\u5019\u8bca\uff0c\u544a\u77e5\u82e5\u80f8\u75db\u6027\u8d28\u6539\u53d8\u3001\u51fa\u73b0\u6c14\u4fc3\u51fa\u6c57\u6216\u6655\u53a5\u9700\u7acb\u5373\u544a\u77e5\u62a4\u58eb\u3002");
  await page.getByTestId("record-initial-triage").click();
  await chooseFollowUp(page, 0, flow, "complete-no-reassessment");
  await submitCurrentCase(page, flow);
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  page.setDefaultTimeout(30000);
  page.on("pageerror", async (err) => {
    const screenshot = await shot(page, "pageerror");
    addIssue("global", "pageerror", "PAGE_ERROR", err.message, screenshot);
  });
  page.on("console", async (msg) => {
    if (msg.type() === "error") {
      const text = msg.text();
      if (!/Download the React DevTools/.test(text)) {
        const screenshot = await shot(page, "console-error");
        addIssue("global", "console", "CONSOLE_ERROR", text, screenshot);
      }
    }
  });

  await login(page);
  await runDynamicCase(page);
  await runStaticCase(page);
  await cleanupAuditRecords();
  await browser.close();

  const result = { runId, outDir, issueCount: issues.length, issues, snapshots };
  fs.writeFileSync(path.join(outDir, "audit-result.json"), JSON.stringify(result, null, 2), "utf8");
  console.log(JSON.stringify(result, null, 2));
  if (issues.length) process.exitCode = 2;
}

main().catch((err) => {
  const result = { runId, outDir, fatal: err.message, stack: err.stack, issues, snapshots };
  fs.writeFileSync(path.join(outDir, "audit-result.json"), JSON.stringify(result, null, 2), "utf8");
  console.error(JSON.stringify(result, null, 2));
  process.exit(1);
});
