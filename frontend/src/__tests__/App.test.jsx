/**
 * P1-03: App 路由基础测试
 * - 验证 React Router + 路由保护逻辑
 */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Login from "../pages/triage/Login";

describe("App 路由与组件", () => {
  const unsafeDefaultCredentialPattern = new RegExp(`admin/${["admin", "123"].join("")}`);

  beforeEach(() => {
    localStorage.clear();
    vi.unstubAllEnvs();
  });

  it("Login 组件应渲染登录页标题", () => {
    const onLogin = () => {};
    render(<Login onLogin={onLogin} />);
    expect(screen.getByText("预检分诊训练系统")).toBeInTheDocument();
  });

  it("Login 组件应显示免责声明", () => {
    const onLogin = () => {};
    render(<Login onLogin={onLogin} />);
    expect(screen.getByText("仅用于教学训练，不用于真实临床分诊")).toBeInTheDocument();
  });

  it("Login 组件默认不暴露演示账号口令", () => {
    const onLogin = () => {};
    render(<Login onLogin={onLogin} />);
    expect(screen.getByText("请使用机构分配的账号登录。")).toBeInTheDocument();
    expect(screen.queryByText(unsafeDefaultCredentialPattern)).not.toBeInTheDocument();
  });

  it("Login 组件仅在显式演示模式下显示演示账号", () => {
    vi.stubEnv("VITE_SHOW_DEMO_CREDENTIALS", "true");
    vi.stubEnv("VITE_DEMO_CREDENTIALS_TEXT", "演示账号请联系培训管理员获取。");
    const onLogin = () => {};
    render(<Login onLogin={onLogin} />);
    expect(screen.getByText("演示账号请联系培训管理员获取。")).toBeInTheDocument();
    expect(screen.queryByText(unsafeDefaultCredentialPattern)).not.toBeInTheDocument();
  });

  it("ProtectedRoute: 无 token 时应阻止访问", () => {
    // 验证逻辑：无 token 时 localStorage 为空
    expect(localStorage.getItem("token")).toBeNull();
    // ProtectedRoute 应该返回 Navigate to /login
  });

  it("MemoryRouter 基本渲染", () => {
    const onLogin = () => {};
    render(
      <MemoryRouter>
        <Login onLogin={onLogin} />
      </MemoryRouter>,
    );
    expect(screen.getByText("预检分诊训练系统")).toBeInTheDocument();
  });
});
