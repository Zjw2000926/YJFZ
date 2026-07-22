/**
 * P2-2: 动态预检分诊平台 MVP E2E 验收测试
 *
 * 前置条件: 后端运行在 http://127.0.0.1:8010
 * 运行: npx playwright test
 *
 * 说明: 动态病例训练入口 /triage/dynamic/start 由统一训练页 TriageTraining 承载。
 * 流程为: 问诊/测量 → 初始分诊 → 候诊与复评决策(弹窗, 15分钟复评推进时间轴) →
 * 复评测量(恶化生命体征) → 升级分诊 → 提交。
 */
import { test, expect } from "@playwright/test";
import process from "node:process";

function requiredEnv(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing required environment variable: ${name}`);
  return value;
}

const STUDENT = {
  username: process.env.AUDIT_STUDENT_USER || "student1",
  password: requiredEnv("AUDIT_STUDENT_PASSWORD"),
};

const TEACHER = {
  username: process.env.AUDIT_TEACHER_USER || "teacher1",
  password: process.env.AUDIT_TEACHER_PASSWORD || "",
};

async function login(page) {
  await page.goto("/login");
  await page.fill('input[placeholder="用户名"]', STUDENT.username);
  await page.fill('input[placeholder="密码"]', STUDENT.password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/, { timeout: 10000 });
}

async function cleanupRecord(recordId) {
  if (!recordId || !TEACHER.password) return;
  const apiBaseUrl = process.env.AUDIT_API_BASE_URL || "http://127.0.0.1:8010/api";
  const loginResponse = await fetch(`${apiBaseUrl}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(TEACHER),
  });
  if (!loginResponse.ok) return;
  const { access_token: token } = await loginResponse.json();
  await fetch(`${apiBaseUrl}/triage/training/records/bulk-delete`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ ids: [recordId] }),
  }).catch(() => {});
}

async function chooseFollowUp(page, label = "15分钟后复评") {
  const modal = page.getByTestId("follow-up-decision-modal");
  await expect(modal).toBeVisible({ timeout: 5000 });
  await modal.getByRole("button", { name: label, exact: true }).click();
  await expect(modal.getByTestId("submit-follow-up-decision")).toBeEnabled({ timeout: 5000 });
  await modal.getByTestId("submit-follow-up-decision").click();
  await expect(page.getByTestId("time-advance-transition")).toBeVisible({ timeout: 5000 });
  await expect(page.locator('input[placeholder="模拟时间推进中..."]')).toBeDisabled();
  await expect(modal).toBeHidden({ timeout: 10000 });
}

test.describe("动态预检分诊 MVP E2E", () => {

  test("登录页正常加载", async ({ page }) => {
    await page.goto("/login");
    await expect(page.locator("h1")).toContainText("预检分诊训练系统");
    // 捕获控制台错误
    const errors = [];
    page.on("console", (msg) => { if (msg.type() === "error") errors.push(msg.text()); });
    await page.fill('input[placeholder="用户名"]', STUDENT.username);
    await page.fill('input[placeholder="密码"]', STUDENT.password);
    await page.click('button[type="submit"]');
    // 应跳转到病例列表页
    await page.waitForURL(/\/triage/, { timeout: 10000 });
    expect(errors.length).toBe(0);
  });

  test("病例列表包含动态病例", async ({ page }) => {
    await login(page);
    await expect(page.getByRole("heading", { name: "预检分诊训练", exact: true })).toBeVisible({ timeout: 5000 });
  });

  test("静态胸痛病例也显示患者观察舞台和测量过程", async ({ page }) => {
    let recordId = "";
    await login(page);
    try {
      await page.goto("/triage/training/start?case=TRIAGE-STATIC-CHEST-II-001");
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible({ timeout: 10000 });
      recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "0");
      await expect(page.getByTestId("patient-observation-gif")).toHaveAttribute(
        "src",
        "/patient-gifs/TRIAGE-STATIC-CHEST-II-001/state-0.gif",
      );
      await expect(page.getByTestId("patient-observation-webp")).toHaveAttribute(
        "srcset",
        "/patient-gifs/TRIAGE-STATIC-CHEST-II-001/state-0.webp",
      );
      await expect.poll(() => page.getByTestId("patient-observation-gif").evaluate((image) => image.currentSrc))
        .toContain("/patient-gifs/TRIAGE-STATIC-CHEST-II-001/state-0.webp");
      await expect(page.getByTestId("patient-observation-stage")).toContainText("轮椅");
      await expect(page.getByTestId("bedside-monitor")).toContainText("设备待连接");
      await expect(page.getByTestId("monitor-heart_rate")).not.toContainText("108");

      await page.waitForTimeout(350);
      const stageBox = await page.getByTestId("patient-observation-stage").boundingBox();
      const emptyMonitorBox = await page.getByTestId("bedside-monitor").boundingBox();
      expect(stageBox.height).toBeGreaterThan(285);
      expect(emptyMonitorBox.height).toBeGreaterThan(315);
      expect(stageBox.y + stageBox.height).toBeLessThanOrEqual(emptyMonitorBox.y);

      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("vital-measurement-experience")).toBeVisible();
      await expect(page.getByText(/108\s*次\/分/)).toBeVisible({ timeout: 10000 });
      await expect(page.getByTestId("monitor-heart_rate")).toContainText("108");
      await expect(page.getByTestId("monitor-respiratory_rate")).toContainText("22");
      await expect(page.getByTestId("monitor-spo2")).toContainText("96");
      await expect(page.getByTestId("monitor-blood_pressure")).toContainText("158/96");
      await expect(page.getByTestId("monitor-temperature")).toContainText("36.7");
      await expect(page.locator('.monitor-waveform[data-animated="true"]')).toHaveCount(3);
      await expect(page.getByTestId("vital-measurement-experience")).toBeHidden({ timeout: 10000 });
      const animationNames = await page.locator(".monitor-wave-track").evaluateAll((nodes) => (
        nodes.map((node) => window.getComputedStyle(node).animationName)
      ));
      expect(animationNames.filter((name) => name === "monitor-wave-scroll")).toHaveLength(3);
      const firstWave = page.locator(".monitor-wave-track").first();
      const transformBefore = await firstWave.evaluate((node) => window.getComputedStyle(node).transform);
      await page.waitForTimeout(180);
      const transformAfter = await firstWave.evaluate((node) => window.getComputedStyle(node).transform);
      expect(transformAfter).not.toBe(transformBefore);
      await expect(page.locator(".monitor-status")).toBeVisible();

      const conversation = page.locator(".training-conversation");
      await conversation.evaluate((element) => element.scrollTo({ top: element.scrollHeight, behavior: "instant" }));
      const quickDock = page.getByTestId("bedside-monitor-quick-dock");
      await expect(quickDock).toBeVisible();
      await expect(page.getByTestId("monitor-quick-heart_rate")).toContainText("108");
      await expect(page.getByTestId("monitor-quick-blood_pressure")).toContainText("158/96");
      const scrollTopBeforeModal = await conversation.evaluate((element) => element.scrollTop);
      await page.getByTestId("monitor-quick-open").click();
      const monitorModal = page.getByTestId("monitor-detail-modal");
      await expect(monitorModal).toBeVisible();
      await expect(monitorModal.getByTestId("monitor-heart_rate")).toContainText("108");
      await page.keyboard.press("Escape");
      await expect(monitorModal).toBeHidden();
      expect(await conversation.evaluate((element) => element.scrollTop)).toBe(scrollTopBeforeModal);
    } finally {
      await cleanupRecord(recordId);
    }
  });

  test("动态病例完整流程: 初诊 -> 候诊复评决策 -> T15/T30 -> 复评升级 -> 提交", async ({ page }) => {
    let recordId = "";
    await login(page);

    try {
      // 直接进入指定动态病例，避免病例列表排序变化影响验收。
      await page.goto("/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001");
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible({ timeout: 10000 });
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "0");
      await expect(page.getByTestId("patient-observation-gif")).toHaveAttribute(
        "src",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-0.gif",
      );
      await expect(page.getByTestId("patient-observation-webp")).toHaveAttribute(
        "srcset",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-0.webp",
      );

      recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";

      // 问诊：训练回答必须由 LLM API 生成，规则层只提供事实边界。
      const inputBox = page.locator('input[placeholder*="输入"]').first();
      await inputBox.fill("哪里不舒服？");
      const initialReplyPromise = page.waitForResponse((response) => (
        response.request().method() === "POST" && /\/api\/triage\/training\/[^/]+\/message$/.test(response.url())
      ));
      await page.click('button[class*="send"]');
      const initialReplyResponse = await initialReplyPromise;
      expect(initialReplyResponse.ok()).toBeTruthy();
      const initialReply = await initialReplyResponse.json();
      expect(initialReply.llm_called).toBe(true);
      expect(initialReply.reply_mode).toContain("llm");
      await expect(page.locator(".typing-dots")).toHaveCount(0, { timeout: 20000 });

      // T0 测量生命体征
      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("vital-measurement-experience")).toBeVisible();
      await expect(page.locator("text=94次/分")).toBeVisible({ timeout: 10000 });
      await expect(page.getByTestId("monitor-heart_rate")).toContainText("94");

      // 初始分诊: Ⅲ级 + 黄区
      await page.getByTestId("triage-level-3").click();
      await page.getByTestId("zone-option-yellow").click();
      await page.getByTestId("record-initial-triage").click();

      // 候诊与复评决策弹窗自动打开: 选择 15 分钟后复评（首轮 T0 -> T15）
      await chooseFollowUp(page);
      const t15StateUpdate = page.locator('[data-testid="patient-state-update"][data-minute="15"]');
      await expect(t15StateUpdate).toBeVisible({ timeout: 5000 });
      await expect(t15StateUpdate.getByTestId("patient-state-observation-gif")).toHaveAttribute(
        "src",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-1.gif",
      );
      await expect.poll(async () => {
        const conversationBox = await page.locator(".training-conversation").boundingBox();
        const gifBox = await t15StateUpdate.getByTestId("patient-state-observation-gif").boundingBox();
        return Boolean(conversationBox && gifBox
          && gifBox.y >= conversationBox.y - 1
          && gifBox.y + gifBox.height <= conversationBox.y + conversationBox.height + 1);
      }).toBe(true);
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "15");
      await expect(page.getByTestId("patient-observation-gif")).toHaveAttribute(
        "src",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-1.gif",
      );
      await expect(page.getByTestId("patient-observation-webp")).toHaveAttribute(
        "srcset",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-1.webp",
      );
      await expect(page.getByTestId("bedside-monitor")).toContainText("T15需重新测量");
      await expect(page.getByTestId("monitor-heart_rate")).toHaveClass(/is-stale/);

      // 第二轮决策: 再次安排复评（T15 -> T30, 触发恶化事件）
      await page.getByTestId("open-follow-up-decision-modal").click();
      await chooseFollowUp(page);
      const t30StateUpdate = page.locator('[data-testid="patient-state-update"][data-minute="30"]');
      await expect(t30StateUpdate).toBeVisible({ timeout: 5000 });
      await expect(t30StateUpdate.getByTestId("patient-state-observation-gif")).toHaveAttribute(
        "src",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-2.gif",
      );
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "30");
      await expect(page.getByTestId("patient-observation-gif")).toHaveAttribute(
        "src",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-2.gif",
      );
      await expect(page.getByTestId("patient-observation-webp")).toHaveAttribute(
        "srcset",
        "/patient-gifs/TRIAGE-DYN-RLQ-001/state-2.webp",
      );
      await expect.poll(() => page.getByTestId("patient-observation-gif").evaluate((image) => image.currentSrc))
        .toContain("/patient-gifs/TRIAGE-DYN-RLQ-001/state-2.webp");

      // T30 复评测量: 生命体征恶化
      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("vital-measurement-experience")).toBeVisible();
      await expect(page.locator("text=122次/分")).toBeVisible({ timeout: 10000 });

      // T30 对话必须来自 LLM、使用当前恶化状态，并隐藏内部病例字段。
      await inputBox.fill("你现在感觉怎么样？");
      const t30ReplyPromise = page.waitForResponse((response) => (
        response.request().method() === "POST" && /\/api\/triage\/training\/[^/]+\/message$/.test(response.url())
      ));
      await page.click('button[class*="send"]');
      const t30ReplyResponse = await t30ReplyPromise;
      expect(t30ReplyResponse.ok()).toBeTruthy();
      const t30Reply = await t30ReplyResponse.json();
      expect(t30Reply.llm_called).toBe(true);
      expect(t30Reply.reply_mode).toContain("llm");
      expect(t30Reply.reply).toMatch(/头晕|冷汗|疼|难受|受不了/);
      for (const forbidden of ["patient_state", "state_id", "标准答案", "评分依据", "规则引擎", "分诊等级"]) {
        expect(t30Reply.reply).not.toContain(forbidden);
      }
      await expect(page.locator(".typing-dots")).toHaveCount(0, { timeout: 20000 });

      // 复评升级: Ⅱ级 + 红区 + 通知医生
      await page.getByTestId("triage-level-2").click();
      await page.getByTestId("zone-option-red").click();
      const notifyCheck = page.locator('input[type="checkbox"]').first();
      if (!(await notifyCheck.isChecked())) await notifyCheck.click({ force: true });

      // 提交分诊
      const submitBtn = page.getByTestId("submit-triage");
      await expect(submitBtn).toBeEnabled({ timeout: 5000 });
      await submitBtn.click();
      await page.getByTestId("confirm-ok").click();
      await page.waitForURL(/\/triage\/record\//, { timeout: 15000 });
      recordId = page.url().match(/\/triage\/record\/([^/?#]+)/)?.[1] || recordId;

      // URL 先切换，懒加载的报告组件稍后完成渲染；等待真实报告标题。
      await expect(page.getByText("评估版本与依据", { exact: true })).toBeVisible({ timeout: 15000 });
      await expect(page.getByText("胜任力复盘与迁移", { exact: true })).toBeVisible({ timeout: 15000 });
      await expect(page.getByTestId("patient-timeline-replay")).toBeVisible({ timeout: 15000 });
      const reportContent = await page.content();
      expect(reportContent).toContain("分");
      expect(reportContent).toContain("评估版本与依据");
      expect(reportContent).toContain("胜任力复盘与迁移");

      // 完整病例快照只用于后台复现当次训练，不得通过学员 API 泄露。
      const visibleRecord = await page.evaluate(async (id) => {
        const token = window.localStorage.getItem("token");
        const response = await fetch(`/api/triage/training/records/${id}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        return response.json();
      }, recordId);
      expect(visibleRecord.record?.assessment_case_snapshot).toBeUndefined();
      expect(visibleRecord.record?.assessment_provenance?.case?.content_sha256).toHaveLength(64);
      expect(visibleRecord.record?.competency_debrief?.dimensions?.length).toBeGreaterThan(0);
      console.log("E2E flow completed successfully");
    } finally {
      await cleanupRecord(recordId);
    }
  });

  test("动态病例退出再进入后保留倒计时和患者状态卡", async ({ page }) => {
    let recordId = "";
    await login(page);

    try {
      await page.goto("/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001");
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible({ timeout: 10000 });
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "0");
      recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";

      await page.getByTestId("measure-all-vitals").click();
      await page.getByTestId("triage-level-3").click();
      await page.getByTestId("zone-option-yellow").click();
      await page.getByTestId("record-initial-triage").click();
      await chooseFollowUp(page);
      await expect(page.locator('[data-testid="patient-state-update"][data-minute="15"]')).toBeVisible({ timeout: 5000 });

      await page.waitForTimeout(1200);
      await page.reload();
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible({ timeout: 10000 });
      await expect(page.locator('[data-testid="patient-state-update"][data-minute="15"]')).toBeVisible({ timeout: 5000 });
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "15");
      await expect(page.locator(".training-timer span")).not.toHaveText("00:00");
    } finally {
      await cleanupRecord(recordId);
    }
  });

  test("T0到T15复评时固定监测栏显示旧值并在复测后原位更新", async ({ page }) => {
    let recordId = "";
    await login(page);
    try {
      await page.goto("/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001");
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible({ timeout: 10000 });
      recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";

      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("monitor-heart_rate")).toContainText("94", { timeout: 10000 });
      await page.getByTestId("triage-level-3").click();
      await page.getByTestId("zone-option-yellow").click();
      await page.getByTestId("record-initial-triage").click();
      await chooseFollowUp(page);
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "15");

      const conversation = page.locator(".training-conversation");
      await conversation.evaluate((element) => element.scrollTo({ top: element.scrollHeight, behavior: "instant" }));
      const quickDock = page.getByTestId("bedside-monitor-quick-dock");
      await expect(quickDock).toBeVisible();
      await expect(quickDock).toContainText("T15 监测");
      await expect(quickDock).toContainText("旧读数，需复测");
      await expect(page.getByTestId("monitor-quick-heart_rate")).toContainText("94");

      const scrollTopBeforeMeasurement = await conversation.evaluate((element) => element.scrollTop);
      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("monitor-quick-heart_rate")).toContainText("108", { timeout: 10000 });
      await expect(page.getByTestId("monitor-quick-respiratory_rate")).toContainText("22");
      await expect(page.getByTestId("monitor-quick-blood_pressure")).toContainText("108/68");
      await expect(quickDock).toContainText("当前轮次");
      expect(await conversation.evaluate((element) => element.scrollTop)).toBeGreaterThanOrEqual(scrollTopBeforeMeasurement - 1);

      await page.getByTestId("monitor-quick-open").click();
      const monitorModal = page.getByTestId("monitor-detail-modal");
      await expect(monitorModal.getByTestId("monitor-heart_rate")).toContainText("108");
      await expect(monitorModal.getByTestId("monitor-blood_pressure")).toContainText("108/68");
    } finally {
      await cleanupRecord(recordId);
    }
  });

  test("记录心电监护后只自动更新已接入通道，且仍要求学员完成复评", async ({ page }) => {
    let recordId = "";
    await login(page);
    try {
      await page.goto("/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001");
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible({ timeout: 10000 });
      recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";
      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("monitor-heart_rate")).toContainText("94", { timeout: 10000 });
      await page.getByTestId("triage-level-3").click();
      await page.getByTestId("zone-option-yellow").click();
      await page.getByLabel("心电监护", { exact: true }).check();
      await page.getByTestId("record-initial-triage").click();
      await chooseFollowUp(page);
      await expect(page.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "15", { timeout: 10000 });
      await expect(page.getByTestId("monitor-heart_rate")).toContainText("108");
      await expect(page.getByTestId("monitor-respiratory_rate")).toContainText("22");
      await expect(page.getByTestId("monitor-spo2")).toContainText("98");
      await expect(page.getByText("持续监护通道已同步")).toBeVisible();
      await expect(page.getByText(/不计作学员复测/)).toBeVisible();
      await expect(page.getByTestId("submit-triage")).toBeDisabled();
    } finally {
      await cleanupRecord(recordId);
    }
  });

  test("患者观察舞台在手机宽度下不产生水平溢出", async ({ page }) => {
    let recordId = "";
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page);
    try {
      await page.goto("/triage/dynamic/start?case=TRIAGE-DYN-RLQ-001");
      const stage = page.getByTestId("patient-observation-stage");
      await expect(stage).toBeVisible({ timeout: 10000 });
      const monitor = page.getByTestId("bedside-monitor");
      await expect(monitor).toBeVisible({ timeout: 10000 });
      recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";
      const box = await stage.boundingBox();
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(391);
      const monitorBox = await monitor.boundingBox();
      expect(monitorBox.x).toBeGreaterThanOrEqual(0);
      expect(monitorBox.x + monitorBox.width).toBeLessThanOrEqual(391);
      const hasHorizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
      expect(hasHorizontalOverflow).toBe(false);
      await expect(page.getByTestId("measure-all-vitals")).toBeVisible();
      await page.getByTestId("measure-all-vitals").click();
      await expect(page.getByTestId("monitor-heart_rate")).toContainText("94", { timeout: 10000 });
      const conversation = page.locator(".training-conversation");
      await conversation.evaluate((element) => element.scrollTo({ top: element.scrollHeight, behavior: "instant" }));
      const quickDock = page.getByTestId("bedside-monitor-quick-dock");
      await expect(quickDock).toBeVisible();
      await expect(page.getByTestId("monitor-quick-heart_rate")).toContainText("94");
      const dockBox = await quickDock.boundingBox();
      expect(dockBox.x).toBeGreaterThanOrEqual(0);
      expect(dockBox.x + dockBox.width).toBeLessThanOrEqual(391);
      expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)).toBe(false);
    } finally {
      await cleanupRecord(recordId);
    }
  });

  test("动态胸痛和呼吸困难病例使用各自状态表现且不泄露未测数值", async ({ page }) => {
    const records = [];
    await login(page);
    try {
      for (const scenario of [
        { caseId: "TRIAGE-002", minutes: 8, expected: /胸痛加重|出汗增加/, forbidden: /112|HR/ },
        { caseId: "TRIAGE-013", minutes: 10, expected: /疲惫|反应变慢/, forbidden: /88|SpO/ },
      ]) {
        await page.goto(`/triage/dynamic/start?case=${scenario.caseId}`);
        await expect(page.getByTestId("patient-observation-stage")).toBeVisible({ timeout: 10000 });
        const recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";
        records.push(recordId);
        const response = await page.evaluate(async ({ id, minutes }) => {
          const token = window.localStorage.getItem("token");
          const result = await fetch(`/api/triage/training/${id}/timeline/advance`, {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
            body: JSON.stringify({ minutes }),
          });
          return { ok: result.ok, body: await result.json() };
        }, { id: recordId, minutes: scenario.minutes });
        expect(response.ok).toBe(true);
        await page.reload();
        const stage = page.getByTestId("patient-observation-stage");
        await expect(stage).toHaveAttribute("data-minute", String(scenario.minutes), { timeout: 10000 });
        await expect(stage).toContainText(scenario.expected);
        await expect(stage).not.toContainText(scenario.forbidden);
      }
    } finally {
      for (const recordId of records) await cleanupRecord(recordId);
    }
  });

});
