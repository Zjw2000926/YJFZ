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

async function loginAsTeacher(page) {
  await page.goto("/login");
  await page.fill('input[placeholder="用户名"]', TEACHER.username);
  await page.fill('input[placeholder="密码"]', TEACHER.password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/, { timeout: 10000 });
}

test.describe("教师端核心入口 E2E 烟测", () => {
  test("教师登录后可以进入管理首页和核心标签页，不出现错误边界", async ({ page }) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => consoleErrors.push(err.message));

    await loginAsTeacher(page);
    await page.goto("/triage/admin");

    await expect(page.getByText("预检分诊管理")).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: /教师首页|管理首页/ })).toBeVisible();
    await expect(page.getByText("页面出错了")).toHaveCount(0);
    await expect(page.getByText("训练总次数")).toBeVisible({ timeout: 10000 });

    for (const tabName of ["班级管理", "任务发布", "成绩报告", "病例库"]) {
      await page.getByRole("button", { name: new RegExp(tabName) }).click();
      await expect(page.getByText("页面出错了")).toHaveCount(0);
      await expect(page.getByRole("button", { name: new RegExp(tabName) })).toBeVisible();
    }

    await page.getByRole("button", { name: "详情", exact: true }).first().click();
    await expect(page.getByText("六支柱训练就绪度", { exact: true })).toBeVisible({ timeout: 10000 });
    await expect(page.getByText("以分诊胜任力为核心", { exact: true })).toBeVisible();
    await expect(page.getByText("由临床规则负责判定", { exact: true })).toBeVisible();
    await expect(page.getByText("以结构化复盘促进能力迁移", { exact: true })).toBeVisible();

    expect(consoleErrors).toEqual([]);
  });
});
