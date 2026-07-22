import { describe, expect, it } from "vitest";
import { getStateCardPresentation, sanitizeObservableStateText } from "../utils/studentObservableText";

describe("候诊状态卡可观察信息边界", () => {
  it("保留主观症状和外观，移除未测生命体征与规则判断", () => {
    expect(sanitizeObservableStateText("疼痛从NRS 5升至7，恶心加重，心率、血压开始下降"))
      .toBe("疼痛明显加重，恶心加重");
    expect(sanitizeObservableStateText("面色苍白，BP 92/60 mmHg，额部冷汗"))
      .toBe("面色苍白，额部冷汗");
    expect(sanitizeObservableStateText("明显恶化伴循环不稳定表现")).toBe("");
  });

  it("优先使用结构化可观察线索，不把旧记录中的内部字段带回页面", () => {
    const presentation = getStateCardPresentation({
      state_name: "明显恶化伴循环不稳定表现",
      appearance: "BP 92/60 mmHg，面色苍白",
      expression: "我头晕，疼得受不了了",
      visual_state: { observable_cues: ["面色苍白", "明显汗湿", "血压下降"] },
    });
    expect(presentation).toEqual({
      appearance: "面色苍白、明显汗湿",
      expression: "我头晕，疼得受不了了",
    });
  });
});
