import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const baseUrl = process.env.AUDIT_BASE_URL || "http://127.0.0.1:3010";
const username = process.env.AUDIT_STUDENT_USER || "student1";
const password = process.env.AUDIT_STUDENT_PASSWORD || "123456";
const outputDir = path.resolve("test-results", "full-flow-quality-audit");

fs.mkdirSync(outputDir, { recursive: true });

async function login(page) {
  await page.goto(`${baseUrl}/login`);
  await page.getByPlaceholder("用户名").fill(username);
  await page.getByPlaceholder("密码").fill(password);
  await page.getByRole("button", { name: "登录" }).click();
  await page.waitForURL(/\/triage/, { timeout: 15_000 });
}

async function ask(page, question) {
  const input = page.getByPlaceholder("输入你的问题...");
  await input.fill(question);
  const responsePromise = page.waitForResponse((response) => (
    response.request().method() === "POST"
    && /\/api\/triage\/training\/[^/]+\/message$/.test(response.url())
  ));
  await page.locator(".send-btn").click();
  const response = await responsePromise;
  const payload = await response.json();
  if (!response.ok()) throw new Error(`Dialogue failed: ${response.status()} ${JSON.stringify(payload)}`);
  await page.locator(".typing-dots").waitFor({ state: "detached", timeout: 30_000 }).catch(() => {});
  return payload;
}

async function observeAll(page) {
  const recordButton = page.getByRole("button", { name: "记录观察" });
  if (!(await recordButton.isVisible().catch(() => false))) return;
  const section = recordButton.locator("..");
  const buttons = section.locator("button");
  const count = await buttons.count();
  for (let index = 0; index < count - 1; index += 1) await buttons.nth(index).click();
  await recordButton.click();
  await page.getByText(/本轮已观察\s*·\s*T\d+/).waitFor({ timeout: 10_000 });
}

async function measureAll(page) {
  await page.getByTestId("measure-all-vitals").click();
  await page.getByTestId("vital-measurement-experience").waitFor({ timeout: 10_000 });
  await page.getByTestId("vital-measurement-experience").waitFor({ state: "detached", timeout: 30_000 });
}

async function selectDisposition(page, name) {
  const checkbox = page.getByLabel(name, { exact: true });
  if (!(await checkbox.isChecked())) await checkbox.check();
}

async function fillDecisionEvidence(page, reason, note) {
  const textareas = page.locator(".training-decision-panel textarea");
  await textareas.nth(0).fill(reason);
  await textareas.nth(1).fill(note);
}

async function selectFollowUp(page, label) {
  const modal = page.getByTestId("follow-up-decision-modal");
  await modal.waitFor({ timeout: 10_000 });
  await modal.getByRole("button", { name: label, exact: true }).click();
  await modal.getByTestId("submit-follow-up-decision").click();
  await modal.waitFor({ state: "detached", timeout: 15_000 });
}

async function waitForSimulationMinute(page, expectedMinute) {
  await page.waitForFunction(
    (minute) => document.querySelector('[data-testid="patient-observation-stage"]')?.dataset.minute === String(minute),
    expectedMinute,
    { timeout: 15_000 },
  );
}

async function submit(page) {
  await page.getByTestId("submit-triage").click();
  await page.getByTestId("confirm-ok").click();
  await page.waitForURL(/\/triage\/record\//, { timeout: 30_000 });
  await page.getByText("分项评分", { exact: true }).waitFor({ timeout: 30_000 });
}

async function fetchRecord(page, recordId) {
  return page.evaluate(async (id) => {
    const token = window.localStorage.getItem("token");
    const response = await fetch(`/api/triage/training/records/${id}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    return response.json();
  }, recordId);
}

function recordIdFromUrl(url) {
  return url.match(/[?&]record_id=([^&#]+)/)?.[1]
    || url.match(/\/triage\/record\/([^/?#]+)/)?.[1]
    || "";
}

async function runStatic(page) {
  await page.goto(`${baseUrl}/triage/training/start?case=TRIAGE-STATIC-CHEST-II-001`);
  await page.getByTestId("patient-observation-stage").waitFor({ timeout: 15_000 });
  const recordId = recordIdFromUrl(page.url());
  await page.screenshot({ path: path.join(outputDir, "static-01-start.png"), fullPage: true });

  await observeAll(page);
  const dialogue = [];
  for (const question of [
    "你哪里不舒服，是什么时候开始的，疼在哪里？",
    "胸痛是什么性质，会往肩膀、手臂或下颌放射吗？",
    "有没有出冷汗、恶心、气短或者晕厥？",
    "以前有心脏病、高血压、糖尿病吗？平时抽烟吗？",
    "平时吃什么药？",
    "有没有药物或食物过敏？",
  ]) dialogue.push({ question, reply: (await ask(page, question)).reply });
  await measureAll(page);
  await page.getByTestId("triage-level-2").click();
  await page.getByTestId("zone-option-red").click();
  for (const item of ["通知医生", "立即处理", "心电监护"]) await selectDisposition(page, item);
  await fillDecisionEvidence(
    page,
    "胸骨后压榨样疼痛并向左肩左臂放射，伴冷汗、恶心和气促，高血压史，疼痛8分，属于高危胸痛。",
    "立即安排红区胸痛优先处置，通知医生并持续监护，向患者及家属说明需优先评估。",
  );
  await page.getByTestId("record-initial-triage").click();
  await selectFollowUp(page, "立即升级处理/通知医生");
  await submit(page);
  await page.screenshot({ path: path.join(outputDir, "static-02-report.png"), fullPage: true });
  return { recordId, dialogue, report: await fetchRecord(page, recordId), reportText: (await page.locator("body").innerText()).slice(0, 30_000) };
}

async function runDynamic(page) {
  await page.goto(`${baseUrl}/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001`);
  await page.getByTestId("patient-observation-stage").waitFor({ timeout: 15_000 });
  const recordId = recordIdFromUrl(page.url());
  await page.screenshot({ path: path.join(outputDir, "dynamic-01-t0.png"), fullPage: true });

  await observeAll(page);
  const dialogue = [];
  for (const question of [
    "你哪里疼，什么时候开始的？",
    "疼痛是什么感觉，是越来越重吗？",
    "有没有恶心、呕吐、腹泻或发热？",
    "最近月经怎么样，有没有怀孕可能或阴道流血？",
    "以前有什么疾病或手术史？",
    "平时吃什么药，有没有过敏？",
  ]) dialogue.push({ minute: 0, question, reply: (await ask(page, question)).reply });
  await measureAll(page);
  await page.getByTestId("triage-level-3").click();
  await page.getByTestId("zone-option-yellow").click();
  await fillDecisionEvidence(
    page,
    "右下腹痛6小时并逐渐加重，伴恶心，育龄女性需警惕急腹症及妊娠相关风险，目前生命体征尚稳定。",
    "安排黄区候诊，30分钟内复评；疼痛加重、头晕或出冷汗时立即报告。",
  );
  await page.getByTestId("record-initial-triage").click();
  await selectFollowUp(page, "15分钟后复评");
  await waitForSimulationMinute(page, 15);
  await page.screenshot({ path: path.join(outputDir, "dynamic-02-t15.png"), fullPage: true });

  await observeAll(page);
  dialogue.push({ minute: 15, question: "现在和刚才相比怎么样，有没有新的不舒服？", reply: (await ask(page, "现在和刚才相比怎么样，有没有新的不舒服？")).reply });
  await measureAll(page);
  await page.getByTestId("open-follow-up-decision-modal").click();
  await selectFollowUp(page, "15分钟后复评");
  await waitForSimulationMinute(page, 30);
  await page.screenshot({ path: path.join(outputDir, "dynamic-03-t30.png"), fullPage: true });

  await observeAll(page);
  dialogue.push({ minute: 30, question: "你现在感觉怎么样，头晕、冷汗和疼痛有没有加重？", reply: (await ask(page, "你现在感觉怎么样，头晕、冷汗和疼痛有没有加重？")).reply });
  await measureAll(page);
  await page.getByTestId("triage-level-2").click();
  await page.getByTestId("zone-option-red").click();
  for (const item of ["通知医生", "立即处理"]) await selectDisposition(page, item);
  await fillDecisionEvidence(
    page,
    "T30出现面色苍白、冷汗、头晕，疼痛增至8分，心率122次/分且血压降至96/60 mmHg，存在循环不稳定和病情恶化风险。",
    "立即升级Ⅱ级转红区并通知医生，记录复评生命体征、病情变化和重新分诊结果。",
  );
  await submit(page);
  await page.screenshot({ path: path.join(outputDir, "dynamic-04-report.png"), fullPage: true });
  return { recordId, dialogue, report: await fetchRecord(page, recordId), reportText: (await page.locator("body").innerText()).slice(0, 30_000) };
}

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const browserErrors = [];
page.on("console", (message) => {
  if (message.type() === "error") browserErrors.push(`console: ${message.text()}`);
});
page.on("pageerror", (error) => browserErrors.push(`pageerror: ${error.message}`));
page.on("requestfailed", (request) => {
  const errorText = request.failure()?.errorText || "";
  const isViteNavigationAbort = errorText === "net::ERR_ABORTED" && request.url().includes("/src/");
  if (!isViteNavigationAbort) {
    browserErrors.push(`requestfailed: ${request.method()} ${request.url()} ${errorText}`);
  }
});

try {
  await login(page);
  const requestedFlow = process.env.AUDIT_FLOW || "both";
  const staticResult = requestedFlow === "dynamic" ? null : await runStatic(page);
  const dynamicResult = requestedFlow === "static" ? null : await runDynamic(page);
  const output = { generatedAt: new Date().toISOString(), browserErrors, staticResult, dynamicResult };
  fs.writeFileSync(path.join(outputDir, "audit-result.json"), JSON.stringify(output, null, 2), "utf8");
  console.log(JSON.stringify({
    outputDir,
    browserErrors,
    staticRecordId: staticResult?.recordId || null,
    dynamicRecordId: dynamicResult?.recordId || null,
  }, null, 2));
} finally {
  await browser.close();
}
