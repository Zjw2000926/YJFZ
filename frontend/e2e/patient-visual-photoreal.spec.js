import { expect, test } from "@playwright/test";
import process from "node:process";

const password = process.env.AUDIT_STUDENT_PASSWORD;
if (!password) throw new Error("Missing required environment variable: AUDIT_STUDENT_PASSWORD");

async function openStaticCase(page) {
  await page.goto("/login");
  await page.fill('input[placeholder="用户名"]', process.env.AUDIT_STUDENT_USER || "student1");
  await page.fill('input[placeholder="密码"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/\/triage/, { timeout: 10000 });
  await page.goto("/triage/training/start?case=TRIAGE-STATIC-CHEST-II-001");
  await expect(page.getByTestId("patient-observation-stage")).toBeVisible({ timeout: 10000 });
}

async function verifyPhotoAnimation(page) {
  const stage = page.getByTestId("patient-observation-stage");
  const image = page.getByTestId("patient-observation-gif");
  await expect.poll(() => image.evaluate((node) => node.currentSrc)).toContain("state-0.webp");
  await expect.poll(() => image.evaluate((node) => [node.naturalWidth, node.naturalHeight])).toEqual([480, 270]);

  const stageBox = await stage.boundingBox();
  const imageBox = await image.boundingBox();
  const viewport = page.viewportSize();
  expect(stageBox.x).toBeGreaterThanOrEqual(0);
  expect(stageBox.x + stageBox.width).toBeLessThanOrEqual(viewport.width + 1);
  expect(imageBox.x).toBeGreaterThanOrEqual(stageBox.x);
  expect(imageBox.x + imageBox.width).toBeLessThanOrEqual(stageBox.x + stageBox.width + 1);

  await page.waitForTimeout(250);
  const firstFrame = await image.screenshot();
  await page.waitForTimeout(430);
  const laterFrame = await image.screenshot();
  expect(Buffer.compare(firstFrame, laterFrame)).not.toBe(0);
}

test("写实患者动效在桌面端实际播放且不越界", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await openStaticCase(page);
  await verifyPhotoAnimation(page);
  await page.getByTestId("patient-observation-stage").screenshot({ path: testInfo.outputPath("desktop-stage.png") });
});

test("写实患者动效在手机端保持完整布局", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openStaticCase(page);
  await verifyPhotoAnimation(page);
  await page.getByTestId("patient-observation-stage").screenshot({ path: testInfo.outputPath("mobile-stage.png") });
});
