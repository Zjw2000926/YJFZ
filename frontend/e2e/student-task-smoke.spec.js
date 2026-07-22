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

async function loginAsStudent(page) {
  await page.goto("/login");
  await page.fill('input[placeholder="用户名"]', STUDENT.username);
  await page.fill('input[placeholder="密码"]', STUDENT.password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/, { timeout: 10000 });
}

test.describe("学员端任务入口 E2E 烟测", () => {
  test("学员可以打开我的任务页，空任务状态不白屏", async ({ page }) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await loginAsStudent(page);
    await page.goto("/triage/tasks");

    await expect(page.getByText("我的预检分诊任务")).toBeVisible({ timeout: 10000 });
    await expect(page.getByText("仅用于教学训练，不用于真实临床分诊。")).toBeVisible();
    await expect(page.getByText("页面出错了")).toHaveCount(0);
    const emptyStateCount = await page.getByText("暂无任务").count();
    const taskListHeadingCount = await page.locator("h3", { hasText: "我的任务" }).count();
    expect(emptyStateCount + taskListHeadingCount).toBeGreaterThan(0);

    expect(consoleErrors).toEqual([]);
  });
});
