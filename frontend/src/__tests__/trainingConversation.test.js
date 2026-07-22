import { describe, expect, it } from "vitest";
import { observationsForSimulationMinute, restoreTrainingConversation } from "../utils/trainingConversation";

describe("restoreTrainingConversation", () => {
  it("restores persisted patient-state cards at their original conversation position", () => {
    const restored = restoreTrainingConversation({
      messages: [
        { role: "patient", content: "开场", created_at: "2026-06-21T08:00:00.000Z" },
        { role: "student", content: "现在怎么样？", created_at: "2026-06-21T08:15:05.000Z" },
        { role: "patient", content: "更难受了。", created_at: "2026-06-21T08:15:06.000Z" },
      ],
      state_updates: [
        { minute: 15, state_name: "疼痛加重", created_at: "2026-06-21T08:15:00.000Z" },
      ],
    });

    expect(restored.map((item) => item.role)).toEqual(["patient", "state_update", "student", "patient"]);
    expect(restored[1].state_update.minute).toBe(15);
  });
});

describe("observationsForSimulationMinute", () => {
  it("does not restore a T0 first-look snapshot into a T15 reassessment", () => {
    const details = [
      { id: "appearance", value: "T0外观", simulation_minute: 0 },
      { id: "appearance", value: "T15外观", simulation_minute: 15 },
    ];

    expect(observationsForSimulationMinute(details, 15)).toEqual([details[1]]);
    expect(observationsForSimulationMinute([{ id: "appearance", value: "旧记录" }], 15)).toEqual([]);
  });
});
