import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import TriageAdmin from "../pages/triage/TriageAdmin";
import { ToastProvider } from "../components/Toast";

vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }) => <div data-testid="chart">{children}</div>,
  ComposedChart: ({ children }) => <div>{children}</div>,
  BarChart: ({ children }) => <div>{children}</div>,
  LineChart: ({ children }) => <div>{children}</div>,
  PieChart: ({ children }) => <div>{children}</div>,
  Pie: ({ children }) => <div>{children}</div>,
  Cell: () => <div />,
  Bar: () => <div />,
  Line: () => <div />,
  XAxis: () => <div />,
  YAxis: () => <div />,
  CartesianGrid: () => <div />,
  Tooltip: () => <div />,
  Legend: () => <div />,
}));

const apiMocks = vi.hoisted(() => ({
  getTriageStatsOverview: vi.fn(),
  getAllTriageRecords: vi.fn(),
  getTriageCases: vi.fn(),
  getTriageCohorts: vi.fn(),
  createTriageCohort: vi.fn(),
  getTriageTasks: vi.fn(),
  createTriageTask: vi.fn(),
  deleteTriageTask: vi.fn(),
  bulkDeleteTriageTasks: vi.fn(),
  bulkDeleteTriageCohorts: vi.fn(),
  releaseTriageTaskResults: vi.fn(),
  bulkDeleteTriageRecords: vi.fn(),
  getTriageCaseReviews: vi.fn(),
  getTriageCaseReviewDetail: vi.fn(),
  reviewTriageCase: vi.fn(),
  getTriageScenarios: vi.fn(),
  getTriageUsers: vi.fn(),
  addTriageCohortMember: vi.fn(),
  exportTriageScoresCsv: vi.fn(),
  exportTriageRecordPdf: vi.fn(),
  exportTriageRecordsPdf: vi.fn(),
}));

vi.mock("../api", () => apiMocks);

const teacher = {
  id: 1,
  username: "teacher1",
  display_name: "预检分诊教师",
  role: "teacher",
};

function renderAdmin() {
  return render(
    <MemoryRouter initialEntries={["/triage/admin"]}>
      <ToastProvider>
        <TriageAdmin user={teacher} onLogout={() => {}} />
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("教师端首页稳定性", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("统计接口返回空数据时仍显示教师首页和核心指标卡片", async () => {
    apiMocks.getTriageStatsOverview.mockResolvedValue({
      data: {
        total_records: 0,
        scored_records: 0,
        avg_score: 0,
        triage_accuracy: 0,
        critical_recognition_rate: 0,
        under_triage_rate: 0,
        reassessment_rate: 0,
        recent_trend: [],
        pass_distribution: [],
      },
    });

    renderAdmin();

    expect(await screen.findByText("教师首页")).toBeInTheDocument();
    expect(screen.getByText("训练总次数")).toBeInTheDocument();
    expect(screen.getByText("平均分")).toBeInTheDocument();
    expect(screen.getByText("暂无趋势")).toBeInTheDocument();
    expect(screen.getByText("暂无分诊数据")).toBeInTheDocument();
  });

  it("统计接口失败时只显示局部失败提示，不让教师端整页白屏", async () => {
    apiMocks.getTriageStatsOverview.mockRejectedValue(new Error("stats unavailable"));

    renderAdmin();

    expect(await screen.findByText("教师首页加载失败")).toBeInTheDocument();
    expect(screen.getByText("预检分诊管理")).toBeInTheDocument();
    expect(screen.getByText("重新加载")).toBeInTheDocument();
    await waitFor(() => expect(apiMocks.getTriageStatsOverview).toHaveBeenCalledTimes(1));
  });

  it("统计字段形状异常时仍能渲染首页并保留0分统计值", async () => {
    apiMocks.getTriageStatsOverview.mockResolvedValue({
      data: {
        total_records: 1,
        scored_records: 1,
        avg_score: 0,
        triage_accuracy: "0",
        critical_recognition_rate: null,
        under_triage_rate: undefined,
        reassessment_rate: 0,
        recent_trend: {},
        pass_distribution: {},
      },
    });

    renderAdmin();

    expect(await screen.findByText("教师首页")).toBeInTheDocument();
    expect(screen.getByText("平均分")).toBeInTheDocument();
    expect(screen.getByText("暂无趋势")).toBeInTheDocument();
    expect(screen.getByText("暂无分诊数据")).toBeInTheDocument();
    expect(screen.queryByText("教师首页加载失败")).not.toBeInTheDocument();
    expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  });
});
