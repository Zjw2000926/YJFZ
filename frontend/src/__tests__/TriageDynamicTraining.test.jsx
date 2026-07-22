/** MVP 动态训练页: 模块结构验证 */
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

// 验证 API 函数存在
import {
  startTriageTraining, advanceTriageTimeline, reassessTriagePatient,
  getTriageTimeline, recordInitialDecision, notifyDoctor, saveTrainingNotes,
  submitFollowUpDecision
} from "../api";
import TriageFollowUpDecisionPanel from "../components/triage/TriageFollowUpDecisionPanel";

describe("动态训练 API 函数", () => {
  it("startTriageTraining 存在", () => { expect(typeof startTriageTraining).toBe("function"); });
  it("advanceTriageTimeline 存在", () => { expect(typeof advanceTriageTimeline).toBe("function"); });
  it("reassessTriagePatient 存在", () => { expect(typeof reassessTriagePatient).toBe("function"); });
  it("getTriageTimeline 存在", () => { expect(typeof getTriageTimeline).toBe("function"); });
  it("recordInitialDecision 存在", () => { expect(typeof recordInitialDecision).toBe("function"); });
  it("notifyDoctor 存在", () => { expect(typeof notifyDoctor).toBe("function"); });
  it("saveTrainingNotes 存在", () => { expect(typeof saveTrainingNotes).toBe("function"); });
  it("submitFollowUpDecision 存在", () => { expect(typeof submitFollowUpDecision).toBe("function"); });
});

describe("动态训练组件结构", () => {
  it("TriageDynamicTraining 模块可导入", async () => {
    const mod = await import("../pages/triage/TriageDynamicTraining");
    expect(mod.default).toBeDefined();
  });
});

describe("候诊与复评决策面板", () => {
  it("不可见时不渲染，避免常驻在训练界面", () => {
    render(<TriageFollowUpDecisionPanel visible={false} selectedOption="" onSelect={() => {}} onSubmit={() => {}} />);
    expect(screen.queryByTestId("follow-up-decision-panel")).not.toBeInTheDocument();
  });

  it("选择后续管理策略后才能提交", () => {
    let selected = "";
    const onSubmit = vi.fn();
    const { rerender } = render(
      <TriageFollowUpDecisionPanel
        visible
        selectedOption={selected}
        onSelect={(value) => { selected = value; }}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getByTestId("submit-follow-up-decision")).toBeDisabled();
    fireEvent.click(screen.getByText("15分钟后复评"));
    rerender(
      <TriageFollowUpDecisionPanel
        visible
        selectedOption={selected}
        onSelect={(value) => { selected = value; }}
        onSubmit={onSubmit}
      />,
    );
    expect(screen.getByTestId("submit-follow-up-decision")).not.toBeDisabled();
    fireEvent.click(screen.getByTestId("submit-follow-up-decision"));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });
});
