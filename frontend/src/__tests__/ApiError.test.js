import { describe, expect, it } from "vitest";
import { getApiErrorMessage, isTriagePatientLlmUnavailable } from "../api";

describe("API error normalization", () => {
  it("reads structured backend error messages", () => {
    const error = {
      response: {
        status: 503,
        data: {
          detail: {
            code: "TRIAGE_PATIENT_LLM_UNAVAILABLE",
            message: "虚拟患者暂时无法回应，问题未记录，请稍后重试。",
            retryable: true,
          },
        },
      },
    };

    expect(getApiErrorMessage(error, "发送失败")).toBe("虚拟患者暂时无法回应，问题未记录，请稍后重试。");
    expect(isTriagePatientLlmUnavailable(error)).toBe(true);
  });

  it("falls back for unknown error shapes", () => {
    expect(getApiErrorMessage({}, "发送失败")).toBe("发送失败");
    expect(isTriagePatientLlmUnavailable({ response: { status: 503, data: { detail: "服务不可用" } } })).toBe(false);
  });

  it("does not expose non-string backend detail payloads", () => {
    const validationError = {
      response: {
        status: 422,
        data: {
          detail: {
            code: "CASE_VALIDATION_FAILED",
            errors: [{ path: "timeline_events.0.patient_state_id", message: "state not found" }],
          },
        },
      },
    };

    expect(getApiErrorMessage(validationError, "病例校验失败")).toBe("病例校验失败");
  });

  it("uses nested readable messages when available", () => {
    const error = {
      response: {
        status: 400,
        data: {
          detail: {
            detail: "任务已结束，不能继续提交。",
          },
        },
      },
    };

    expect(getApiErrorMessage(error, "提交失败")).toBe("任务已结束，不能继续提交。");
  });
});
