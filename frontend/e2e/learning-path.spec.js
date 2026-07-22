import { test, expect } from "@playwright/test";
import process from "node:process";

const STUDENT = {
  username: process.env.AUDIT_STUDENT_USER || "student1",
  password: process.env.AUDIT_STUDENT_PASSWORD || "",
};

test("学员学习路径由胜任力证据生成并显示达标标准", async ({ page }) => {
  if (!STUDENT.password) throw new Error("Missing required environment variable: AUDIT_STUDENT_PASSWORD");
  await page.goto("/login");
  await page.fill('input[placeholder="用户名"]', STUDENT.username);
  await page.fill('input[placeholder="密码"]', STUDENT.password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/, { timeout: 10000 });

  await page.goto("/triage/learning-path");
  await expect(page.getByText("个性化学习路径", { exact: true })).toBeVisible({ timeout: 10000 });
  await expect(page.getByText("推荐训练", { exact: true })).toBeVisible();
  await expect(page.getByText(/练习动作：/).first()).toBeVisible({ timeout: 10000 });
  await expect(page.getByText(/达标证据：/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /刷新建议/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /开始推荐病例|选择病例/ }).first()).toBeVisible();
});
