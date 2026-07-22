import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PatientObservationStage from "../components/triage/PatientObservationStage";
import PatientTimelineReplay from "../components/triage/PatientTimelineReplay";
import VitalMeasurementExperience from "../components/triage/VitalMeasurementExperience";
import BedsideMonitor, { BedsideMonitorQuickBar } from "../components/triage/BedsideMonitor";
import ClinicalActionFeedback from "../components/triage/ClinicalActionFeedback";
import TimeAdvanceTransition from "../components/triage/TimeAdvanceTransition";
import { buildMonitorReadings } from "../components/triage/bedsideMonitorModel";

afterEach(() => {
  vi.useRealTimers();
});

const t30Visual = {
  state_key: "T30_worse",
  minute: 30,
  scene: "triage_chair",
  pose: "supported_sitting",
  breathing: "rapid",
  movement: "weak",
  skin: "pale",
  perspiration: "marked",
  speech: "short_phrases",
  severity: 3,
  observable_cues: ["面色苍白", "明显汗湿", "活动显得乏力"],
  summary: "患者扶住座椅，面色苍白",
};

describe("患者动态观察舞台", () => {
  it("显示模拟时间和结构化可观察表现，不显示生命体征答案", () => {
    render(
      <PatientObservationStage
        patientState={{ visual_state: t30Visual, appearance: "患者扶住座椅，面色苍白" }}
        caseData={{ patient_profile: { age: "34岁", gender: "女", arrival_mode: "自行步入" } }}
        minute={30}
      />,
    );

    expect(screen.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "30");
    expect(screen.getByText("模拟第30分钟")).toBeInTheDocument();
    expect(screen.getAllByText("面色苍白").length).toBeGreaterThan(0);
    expect(screen.queryByText(/mmHg|次\/分|Ⅱ级/)).not.toBeInTheDocument();
  });

  it("未扩展病例字段时也会从现有状态文字派生患者动态表现", () => {
    render(
      <PatientObservationStage
        patientState={{ appearance: "患者面色苍白、出冷汗，呼吸费力，活动显得乏力" }}
        caseData={{ patient_profile: { age: "56岁", gender: "男", arrival_mode: "自行步入" } }}
        minute={8}
        responding
      />,
    );
    const stage = screen.getByTestId("patient-observation-stage");
    expect(stage.querySelector(".skin-pale.breathing-labored")).toBeInTheDocument();
    expect(screen.getByText("患者正在组织回答")).toBeInTheDocument();
    expect(screen.getAllByText("面色苍白").length).toBeGreaterThan(0);
  });

  it("只加载当前病例节点的专属GIF，并在时间推进时切换资源", () => {
    const caseData = {
      external_id: "TRIAGE-002",
      patient_profile: { age: "72岁", gender: "男", arrival_mode: "轮椅" },
    };
    const { rerender } = render(
      <PatientObservationStage
        patientState={{ visual_state: { ...t30Visual, state_key: "T0", minute: 0, state_index: 0, asset_key: "TRIAGE-002", asset_panel: 0 } }}
        caseData={caseData}
        minute={0}
      />,
    );

    expect(screen.getByTestId("patient-observation-gif")).toHaveAttribute("src", "/patient-gifs/TRIAGE-002/state-0.gif");
    expect(screen.getByTestId("patient-observation-webp")).toHaveAttribute("srcset", "/patient-gifs/TRIAGE-002/state-0.webp");
    expect(document.body.innerHTML).not.toContain("state-1.gif");

    rerender(
      <PatientObservationStage
        patientState={{ visual_state: { ...t30Visual, state_key: "T8", minute: 8, state_index: 1, asset_key: "TRIAGE-002", asset_panel: 1 } }}
        caseData={caseData}
        minute={8}
      />,
    );
    expect(screen.getByTestId("patient-observation-gif")).toHaveAttribute("src", "/patient-gifs/TRIAGE-002/state-1.gif");
    expect(screen.getByTestId("patient-observation-webp")).toHaveAttribute("srcset", "/patient-gifs/TRIAGE-002/state-1.webp");
    expect(document.body.innerHTML).not.toContain("state-2.gif");
  });

  it("GIF加载失败时回退到结构化患者动画，不让观察窗空白", () => {
    render(
      <PatientObservationStage
        patientState={{ visual_state: { ...t30Visual, asset_src: "/patient-gifs/missing.gif" } }}
        caseData={{ external_id: "TRIAGE-002", patient_profile: { age: "72岁", gender: "男" } }}
        minute={30}
      />,
    );

    fireEvent.error(screen.getByTestId("patient-observation-gif"));
    expect(screen.getByTestId("patient-observation-fallback")).toBeInTheDocument();
  });

  it("时间节点内嵌观察窗使用独立标识并呈现该节点GIF", () => {
    render(
      <PatientObservationStage
        embedded
        testIdPrefix="patient-state-observation"
        patientState={{ visual_state: { ...t30Visual, state_key: "T15", minute: 15, state_index: 1, asset_key: "TRIAGE-002", asset_panel: 1 } }}
        caseData={{ external_id: "TRIAGE-002", patient_profile: { age: "72岁", gender: "男" } }}
        minute={15}
      />,
    );

    expect(screen.getByTestId("patient-state-observation-stage")).toHaveAttribute("data-minute", "15");
    expect(screen.getByTestId("patient-state-observation-gif")).toHaveAttribute("src", "/patient-gifs/TRIAGE-002/state-1.gif");
    expect(screen.queryByTestId("patient-observation-stage")).not.toBeInTheDocument();
  });
});

describe("生命体征采集体验", () => {
  it("采集过程中隐藏数值并按顺序揭示", () => {
    vi.useFakeTimers();
    const onComplete = vi.fn();
    const measurements = [
      { id: "heart_rate", label: "心率", value: 108, unit: "次/分" },
      { id: "spo2", label: "SpO₂", value: 96, unit: "%" },
    ];
    render(
      <VitalMeasurementExperience
        session={{ id: "measure-1", status: "reading", requestedItems: measurements, measurements }}
        onComplete={onComplete}
      />,
    );

    expect(screen.queryByText(/108/)).not.toBeInTheDocument();
    act(() => vi.advanceTimersByTime(430));
    expect(screen.getByText(/108/)).toBeInTheDocument();
    expect(screen.queryByText(/96/)).not.toBeInTheDocument();
    act(() => vi.advanceTimersByTime(430));
    expect(screen.getByText(/96/)).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(270));
    expect(onComplete).toHaveBeenCalledWith(measurements);
  });

  it("允许跳过展示动画，但仍由测量完成回调统一提交结果", () => {
    vi.useFakeTimers();
    const onComplete = vi.fn();
    const measurements = [{ id: "heart_rate", label: "心率", value: 108, unit: "次/分" }];
    render(
      <VitalMeasurementExperience
        session={{ id: "measure-skip", status: "reading", requestedItems: measurements, measurements }}
        onComplete={onComplete}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "立即完成采集动画" }));
    expect(screen.getByText(/108/)).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(270));
    expect(onComplete).toHaveBeenCalledWith(measurements);
  });
});

describe("床旁监测数据边界", () => {
  const options = [
    { id: "heart_rate", label: "心率", unit: "次/分" },
    { id: "blood_pressure", label: "血压", unit: "mmHg" },
    { id: "spo2", label: "SpO₂", unit: "%" },
  ];

  it("未完成测量前只显示占位符，不泄露病例生命体征", () => {
    render(<BedsideMonitor measurementHistory={[]} measurementOptions={options} currentMinute={0} />);
    expect(screen.getByText("设备待连接，完成测量后显示读数")).toBeInTheDocument();
    expect(screen.queryByText(/94|118\/74|98%/)).not.toBeInTheDocument();
    expect(document.querySelectorAll(".monitor-waveform.is-disconnected")).toHaveLength(3);
    expect(document.querySelectorAll(".monitor-waveform path")).toHaveLength(0);
  });

  it("时间推进后把旧读数标为需复测，复测后采用当前节点结果", () => {
    const t0 = [{
      simulation_minute: 0,
      measurements: [
        { id: "heart_rate_bpm", value: 94, unit: "次/分" },
        { id: "blood_pressure", value: "118/74", unit: "mmHg" },
      ],
    }];
    const { rerender } = render(
      <BedsideMonitor measurementHistory={t0} measurementOptions={options} currentMinute={0} />,
    );
    expect(screen.getByTestId("monitor-heart_rate")).toHaveTextContent("94");
    rerender(<BedsideMonitor measurementHistory={t0} measurementOptions={options} currentMinute={15} />);
    expect(screen.getByText(/T15需重新测量/)).toBeInTheDocument();
    expect(screen.getByTestId("monitor-heart_rate")).toHaveClass("is-stale");

    const withReassessment = [...t0, {
      simulation_minute: 15,
      measurements: [{ id: "heart_rate", value: 108, unit: "次/分" }],
    }];
    rerender(<BedsideMonitor measurementHistory={withReassessment} measurementOptions={options} currentMinute={15} continuousMonitoring />);
    expect(screen.getByTestId("monitor-heart_rate")).toHaveTextContent("108");
    expect(screen.getByTestId("monitor-heart_rate")).not.toHaveClass("is-stale");
    expect(screen.getAllByText("持续监测已选择").length).toBeGreaterThan(0);
    expect(document.querySelectorAll(".monitor-waveform.is-live").length).toBe(1);
  });

  it("可将分开的收缩压和舒张压合并为NIBP，且使用最近一次别名读数", () => {
    const readings = buildMonitorReadings([
      { simulation_minute: 0, measurements: [{ id: "heart_rate_bpm", value: 94 }] },
      { simulation_minute: 15, measurements: [
        { id: "heart_rate", value: 108 },
        { id: "blood_pressure_systolic", value: 108 },
        { id: "blood_pressure_diastolic", value: 68 },
      ] },
    ], options, 15);
    expect(readings.heart_rate.value).toBe(108);
    expect(readings.blood_pressure.value).toBe("108/68");
    expect(readings.blood_pressure.stale).toBe(false);
  });

  it("完整呈现已测读数并让当前时间点的三条模拟波形持续滚动", () => {
    const allOptions = [
      { id: "heart_rate", label: "心率", unit: "次/分" },
      { id: "respiratory_rate", label: "呼吸", unit: "次/分" },
      { id: "spo2", label: "SpO₂", unit: "%" },
      { id: "blood_pressure", label: "血压", unit: "mmHg" },
      { id: "temperature", label: "体温", unit: "℃" },
      { id: "pain_score", label: "疼痛", unit: "分" },
      { id: "consciousness", label: "意识", unit: "" },
    ];
    render(
      <BedsideMonitor
        measurementOptions={allOptions}
        currentMinute={0}
        measurementHistory={[{
          simulation_minute: 0,
          measurements: [
            { id: "heart_rate", value: 96, unit: "次/分" },
            { id: "respiratory_rate", value: 22, unit: "次/分" },
            { id: "spo2", value: 95, unit: "%" },
            { id: "blood_pressure", value: "158/92", unit: "mmHg" },
            { id: "temperature", value: 36.7, unit: "℃" },
            { id: "pain_score", value: 8, unit: "分" },
            { id: "consciousness", value: "清醒" },
          ],
        }]}
      />,
    );

    expect(screen.getByTestId("monitor-heart_rate")).toHaveTextContent("96");
    expect(screen.getByTestId("monitor-respiratory_rate")).toHaveTextContent("22");
    expect(screen.getByTestId("monitor-spo2")).toHaveTextContent("95");
    expect(screen.getByTestId("monitor-blood_pressure")).toHaveTextContent("158/92");
    expect(screen.getByTestId("monitor-temperature")).toHaveTextContent("36.7");
    expect(screen.getByTestId("monitor-pain_score")).toHaveTextContent("8");
    expect(screen.getByTestId("monitor-consciousness")).toHaveTextContent("清醒");
    expect(document.querySelectorAll('.monitor-waveform[data-animated="true"]')).toHaveLength(3);
    expect(screen.getByText("测量波形演示")).toBeInTheDocument();
  });

  it("固定监测摘要显示当前时间点、旧读数状态并可原位打开完整波形", () => {
    const onOpen = vi.fn();
    render(
      <BedsideMonitorQuickBar
        currentMinute={15}
        measurementOptions={options}
        measurementHistory={[{
          simulation_minute: 0,
          measurements: [
            { id: "heart_rate", value: 94, unit: "次/分" },
            { id: "blood_pressure", value: "118/74", unit: "mmHg" },
            { id: "spo2", value: 98, unit: "%" },
          ],
        }]}
        onOpen={onOpen}
      />,
    );

    expect(screen.getByTestId("bedside-monitor-quick-dock")).toHaveTextContent("T15 监测");
    expect(screen.getByText("旧读数，需复测")).toBeInTheDocument();
    expect(screen.getByTestId("monitor-quick-heart_rate")).toHaveTextContent("94");
    expect(screen.getByTestId("monitor-quick-blood_pressure")).toHaveTextContent("118/74");
    fireEvent.click(screen.getByTestId("monitor-quick-open"));
    expect(onOpen).toHaveBeenCalledOnce();
  });
});

describe("流程动态回执", () => {
  it("时间推进画面仅呈现模拟时间，不在考核模式泄露状态提示", () => {
    render(<TimeAdvanceTransition transition={{ fromMinute: 0, toMinute: 15, examMode: true }} />);
    expect(screen.getByTestId("time-advance-transition")).toHaveTextContent("T0 → T15");
    expect(screen.getByText("模拟时间正在推进")).toBeInTheDocument();
    expect(screen.queryByText("患者可观察表现正在变化")).not.toBeInTheDocument();
  });

  it("操作回执只保留最近三项并标注模拟分钟", () => {
    render(<ClinicalActionFeedback events={[
      { id: "1", type: "observe", title: "观察已记录", minute: 0 },
      { id: "2", type: "measurement", title: "测量完成", minute: 0 },
      { id: "3", type: "triage", title: "初始分诊已记录", minute: 0 },
      { id: "4", type: "reassessment", title: "复评计划已记录", minute: 15 },
    ]} />);
    expect(screen.queryByText("观察已记录")).not.toBeInTheDocument();
    expect(screen.getByText("复评计划已记录")).toBeInTheDocument();
    expect(screen.getByText("T15")).toBeInTheDocument();
  });
});

describe("训练过程回放", () => {
  it("可以切换时间节点并同步患者状态", () => {
    render(
      <PatientTimelineReplay
        caseId="TRIAGE-DYN-RLQ-001"
        nodes={[
          { minute: 0, label: "T0 初诊", event: "右下腹痛", visual_state: { ...t30Visual, state_key: "T0", minute: 0, severity: 1, skin: "normal" } },
          { minute: 30, label: "T30 恶化", event: "面色苍白并头晕", visual_state: t30Visual, student_action: "完成复评" },
        ]}
        vitalLog={[]}
      />,
    );

    fireEvent.click(screen.getByRole("tab", { name: /T30 恶化/ }));
    expect(screen.getByTestId("patient-observation-stage")).toHaveAttribute("data-minute", "30");
    expect(screen.getByText("面色苍白并头晕")).toBeInTheDocument();
    expect(screen.getByText("完成复评")).toBeInTheDocument();
  });
});
