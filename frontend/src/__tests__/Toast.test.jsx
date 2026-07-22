import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ToastProvider } from "../components/Toast";
import { useToast } from "../components/useToast";

function ToastHarness() {
  const toast = useToast();
  return (
    <div>
      <button type="button" onClick={() => toast.success("保存成功")}>duplicate</button>
      <button type="button" onClick={() => toast.info("提示一")}>one</button>
      <button type="button" onClick={() => toast.info("提示二")}>two</button>
      <button type="button" onClick={() => toast.info("提示三")}>three</button>
      <button type="button" onClick={() => toast.info("提示四")}>four</button>
    </div>
  );
}

function renderToastHarness() {
  return render(
    <ToastProvider>
      <ToastHarness />
    </ToastProvider>,
  );
}

describe("全局提示 Toast", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  it("相同类型和文案的提示会去重，避免训练页重复刷屏", () => {
    renderToastHarness();

    fireEvent.click(screen.getByText("duplicate"));
    fireEvent.click(screen.getByText("duplicate"));

    expect(screen.getAllByText("保存成功")).toHaveLength(1);
  });

  it("最多保留三条提示，避免遮挡训练操作区", () => {
    renderToastHarness();

    fireEvent.click(screen.getByText("one"));
    fireEvent.click(screen.getByText("two"));
    fireEvent.click(screen.getByText("three"));
    fireEvent.click(screen.getByText("four"));

    expect(screen.queryByText("提示一")).not.toBeInTheDocument();
    expect(screen.getByText("提示二")).toBeInTheDocument();
    expect(screen.getByText("提示三")).toBeInTheDocument();
    expect(screen.getByText("提示四")).toBeInTheDocument();
  });
});
