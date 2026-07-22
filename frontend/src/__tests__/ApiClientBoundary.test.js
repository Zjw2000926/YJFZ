import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const srcDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const allowedAxiosFiles = new Set([path.join(srcDir, "api.js")]);

function listSourceFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) return listSourceFiles(fullPath);
    return /\.(js|jsx|ts|tsx)$/.test(entry.name) ? [fullPath] : [];
  });
}

describe("API client boundary", () => {
  it("keeps axios usage centralized in src/api.js", () => {
    const offenders = listSourceFiles(srcDir)
      .filter((file) => !allowedAxiosFiles.has(file))
      .filter((file) => {
        const text = fs.readFileSync(file, "utf-8");
        return /from\s+["']axios["']|axios\.create|axios\./.test(text);
      })
      .map((file) => path.relative(srcDir, file));

    expect(offenders).toEqual([]);
  });
});
