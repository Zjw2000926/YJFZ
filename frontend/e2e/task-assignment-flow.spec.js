import { test, expect } from "@playwright/test";
import process from "node:process";

function requiredEnv(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing required environment variable: ${name}`);
  return value;
}

const TEACHER = {
  username: process.env.AUDIT_TEACHER_USER || "teacher1",
  password: requiredEnv("AUDIT_TEACHER_PASSWORD"),
};

const STUDENT = {
  username: process.env.AUDIT_STUDENT_USER || "student1",
  password: requiredEnv("AUDIT_STUDENT_PASSWORD"),
};

async function apiLogin(request, credentials) {
  const response = await request.post("/api/auth/login", { data: credentials });
  expect(response.ok()).toBeTruthy();
  const data = await response.json();
  return { Authorization: `Bearer ${data.access_token}` };
}

async function loginAsStudent(page) {
  await page.goto("/login");
  await page.fill('input[placeholder="用户名"]', STUDENT.username);
  await page.fill('input[placeholder="密码"]', STUDENT.password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/, { timeout: 10000 });
}

async function createAssignedTask(request, teacherHeaders, { title, caseIds, mode = "exam" }) {
  const usersResponse = await request.get("/api/triage/users?role=student", { headers: teacherHeaders });
  expect(usersResponse.ok()).toBeTruthy();
  const users = (await usersResponse.json()).items || [];
  const student = users.find((item) => item.username === STUDENT.username);
  expect(student).toBeTruthy();

  const cohortResponse = await request.post("/api/triage/cohorts", {
    headers: teacherHeaders,
    data: {
      name: `E2E任务发布班级-${Date.now()}`,
      description: "自动化端到端测试临时班级",
    },
  });
  expect(cohortResponse.ok()).toBeTruthy();
  const cohort = await cohortResponse.json();

  const memberResponse = await request.post(`/api/triage/cohorts/${cohort.id}/members`, {
    headers: teacherHeaders,
    data: { user_id: student.id },
  });
  expect(memberResponse.ok()).toBeTruthy();

  const taskResponse = await request.post("/api/triage/tasks", {
    headers: teacherHeaders,
    data: {
      title,
      description: "自动化端到端测试临时任务",
      mode,
      cohort_id: cohort.id,
      case_external_ids: caseIds,
      time_limit_minutes: 8,
      attempt_limit: 1,
      allow_hints: false,
      allow_retry: false,
      show_feedback_immediately: false,
      show_standard_answer: false,
      randomize_case_order: false,
      pass_score: 60,
    },
  });
  expect(taskResponse.ok()).toBeTruthy();
  const task = await taskResponse.json();
  expect(task.assignments?.some((item) => Number(item.user_id) === Number(student.id))).toBeTruthy();

  return { cohortId: cohort.id, taskId: task.id };
}

async function cleanupAssignedTask(request, teacherHeaders, created) {
  if (created.recordId) {
    await request.post("/api/triage/training/records/bulk-delete", {
      headers: teacherHeaders,
      data: { ids: [created.recordId] },
    });
  }
  if (created.taskId) {
    await request.delete(`/api/triage/tasks/${created.taskId}`, { headers: teacherHeaders });
  }
  if (created.cohortId) {
    await request.delete(`/api/triage/cohorts/${created.cohortId}`, { headers: teacherHeaders });
  }
}

test.describe("任务发布到学员端闭环 E2E", () => {
  test("教师发布多病例任务后，学生端显示任务并先进入病例选择", async ({ page, request }) => {
    const teacherHeaders = await apiLogin(request, TEACHER);
    const created = {};
    const title = `E2E多病例考核-${Date.now()}`;
    const caseIds = ["TRIAGE-001", "TRIAGE-006"];

    try {
      Object.assign(created, await createAssignedTask(request, teacherHeaders, { title, caseIds }));

      await loginAsStudent(page);
      await page.goto("/triage/tasks");

      await expect(page.getByTestId(`task-card-${created.taskId}`)).toBeVisible({ timeout: 10000 });
      await expect(page.getByText(title)).toBeVisible();
      await page.getByTestId(`open-task-${created.taskId}`).click();
      await expect(page.getByText(`选择病例：${title}`)).toBeVisible();
      for (const caseId of caseIds) {
        await expect(page.getByTestId(`task-case-${caseId}`)).toBeVisible();
      }
      await expect(page).toHaveURL(/\/triage\/tasks/);
    } finally {
      await cleanupAssignedTask(request, teacherHeaders, created);
    }
  });

  test("单病例任务也先进入病例选择弹窗，而不是直接跳训练页", async ({ page, request }) => {
    const teacherHeaders = await apiLogin(request, TEACHER);
    const created = {};
    const title = `E2E单病例考核-${Date.now()}`;

    try {
      Object.assign(created, await createAssignedTask(request, teacherHeaders, { title, caseIds: ["TRIAGE-006"] }));

      await loginAsStudent(page);
      await page.goto("/triage/tasks");

      await expect(page.getByTestId(`task-card-${created.taskId}`)).toBeVisible({ timeout: 10000 });
      await page.getByTestId(`open-task-${created.taskId}`).click();
      await expect(page.getByText(`选择病例：${title}`)).toBeVisible();
      await expect(page.getByTestId("task-case-TRIAGE-006")).toBeVisible();
      await expect(page).toHaveURL(/\/triage\/tasks/);
    } finally {
      await cleanupAssignedTask(request, teacherHeaders, created);
    }
  });

  test("OSCE续训以服务端记录模式为准，修改URL也不会显示练习提示", async ({ page, request }) => {
    const teacherHeaders = await apiLogin(request, TEACHER);
    const created = {};
    const title = `E2E-OSCE边界-${Date.now()}`;

    try {
      Object.assign(created, await createAssignedTask(request, teacherHeaders, {
        title,
        caseIds: ["TRIAGE-006"],
        mode: "osce",
      }));

      await loginAsStudent(page);
      await page.goto("/triage/tasks");
      await page.getByTestId(`open-task-${created.taskId}`).click();
      const caseRow = page.getByTestId("task-case-TRIAGE-006");
      await caseRow.getByRole("button", { name: "开始", exact: true }).click();
      await page.waitForURL(/\/triage\/training\/start/, { timeout: 10000 });
      created.recordId = page.url().match(/[?&]record_id=([^&#]+)/)?.[1] || "";

      const tamperedUrl = new URL(page.url());
      tamperedUrl.searchParams.set("mode", "practice");
      await page.goto(tamperedUrl.toString());

      await expect(page.getByText("考核模式")).toBeVisible({ timeout: 10000 });
      await expect(page.getByText("采集进度 (已覆盖/总需采集)")).toHaveCount(0);
    } finally {
      await cleanupAssignedTask(request, teacherHeaders, created);
    }
  });
});
