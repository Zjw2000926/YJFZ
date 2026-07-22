import { useState } from "react";
import {
  Accessibility,
  Armchair,
  AudioLines,
  Clock3,
  Droplets,
  MessageCircle,
  PersonStanding,
  Wind,
} from "lucide-react";
import "./PatientObservationStage.css";

const BREATHING_LABELS = {
  regular: "呼吸节律平稳",
  rapid: "呼吸较快",
  labored: "呼吸费力",
};

const SPEECH_LABELS = {
  full_sentences: "可完整交流",
  short_phrases: "只能短句交流",
  delayed: "回答较慢",
  none: "暂不能交流",
};

const MOVEMENT_LABELS = {
  still: "体位相对稳定",
  guarding: "保护性体位",
  restless: "反复变换体位",
  weak: "活动显得乏力",
};

const SKIN_LABELS = {
  normal: "面色无明显改变",
  pale: "面色苍白",
  flushed: "面色潮红",
  cyanotic: "口唇颜色异常",
};

function cueRows(visual) {
  const explicit = Array.isArray(visual?.observable_cues) ? visual.observable_cues : [];
  if (explicit.length) return explicit.slice(0, 5);
  return [
    BREATHING_LABELS[visual?.breathing],
    MOVEMENT_LABELS[visual?.movement],
    SPEECH_LABELS[visual?.speech],
  ].filter(Boolean);
}

function derivePatientVisual(patientState = {}, caseData = {}) {
  const explicit = patientState?.visual_state || caseData?.visual_state || {};
  const source = [
    patientState.appearance,
    patientState.expression,
    patientState.symptom_description,
    patientState.state_name,
    caseData?.patient_profile?.appearance,
  ].filter(Boolean).join("；");
  const includes = (...terms) => terms.some((term) => source.includes(term));
  const inferred = {
    scene: String(caseData?.patient_profile?.arrival_mode || "").includes("轮椅") ? "wheelchair" : "triage_chair",
    pose: includes("捂胸", "按住胸", "胸前") ? "clutching_chest"
      : includes("捂右下腹", "护着腹", "蜷曲") ? "guarding_abdomen"
        : includes("头晕", "乏力", "站立不稳") ? "supported_sitting" : "seated",
    movement: includes("坐立不安", "反复变换", "烦躁") ? "restless"
      : includes("乏力", "虚弱", "头晕") ? "weak"
        : includes("捂", "护着") ? "guarding" : "still",
    breathing: includes("呼吸费力", "喘不上气", "只能短句") ? "labored"
      : includes("气促", "呼吸较快", "喘") ? "rapid" : "regular",
    skin: includes("发绀", "口唇紫") ? "cyanotic"
      : includes("苍白", "面色白") ? "pale"
        : includes("潮红", "面红") ? "flushed" : "normal",
    perspiration: includes("大汗", "冷汗", "汗湿") ? "marked" : includes("出汗") ? "mild" : "none",
    speech: includes("无法回答", "不能交流") ? "none"
      : includes("只能短句", "说话费力") ? "short_phrases"
        : includes("回答较慢", "反应变慢") ? "delayed" : "full_sentences",
    severity: includes("发绀", "呼吸费力", "意识模糊", "冷汗", "苍白") ? 3
      : includes("气促", "出汗", "痛苦", "坐立不安") ? 2 : 1,
  };
  return { ...inferred, ...explicit };
}

function safeAssetKey(value) {
  return String(value || "").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[-.]+|[-.]+$/g, "");
}

export default function PatientObservationStage({
  patientState = {},
  caseData,
  minute = 0,
  embedded = false,
  responding = false,
  testIdPrefix = "patient-observation",
}) {
  const visual = derivePatientVisual(patientState, caseData);
  const stageMinute = visual.minute ?? patientState.minute ?? minute ?? 0;
  const stateKey = visual.state_key || patientState.state_id || `minute-${stageMinute}`;
  const cues = cueRows(visual);
  const scene = visual.scene || "triage_chair";
  const severity = Math.max(1, Math.min(3, Number(visual.severity) || 1));
  const PersonIcon = scene === "wheelchair" ? Accessibility : PersonStanding;
  const summary = visual.summary || patientState.appearance || caseData?.patient_profile?.appearance || "患者正在分诊区域等待评估";
  const assetKey = safeAssetKey(visual.asset_key || caseData?.external_id || caseData?.case_id);
  const assetPanel = Math.max(0, Number(visual.asset_panel ?? visual.state_index ?? 0) || 0);
  const assetSrc = visual.asset_src || (assetKey ? `/patient-gifs/${assetKey}/state-${assetPanel}.gif` : "");
  const assetWebpSrc = visual.asset_webp_src || (assetKey ? `/patient-gifs/${assetKey}/state-${assetPanel}.webp` : "");
  const assetPosterSrc = visual.asset_poster_src || (assetKey ? `/patient-gifs/${assetKey}/state-${assetPanel}.png` : "");
  const [failedAssetSrc, setFailedAssetSrc] = useState("");
  const imageFailed = Boolean(assetSrc) && failedAssetSrc === assetSrc;

  return (
    <section
      key={`${stateKey}-${stageMinute}`}
      className={`patient-observation-stage severity-${severity}${embedded ? " is-embedded" : ""}${responding ? " is-responding" : ""}`}
      data-testid={`${testIdPrefix}-stage`}
      data-minute={stageMinute}
      data-state-key={stateKey}
      aria-label={`模拟第${stageMinute}分钟患者观察状态`}
    >
      <div className="patient-stage-header">
        <div>
          <div className="patient-stage-kicker">患者观察窗</div>
          <div className="patient-stage-title">{caseData?.patient_profile?.age || ""}{caseData?.patient_profile?.gender || ""}患者 · {caseData?.patient_profile?.arrival_mode || "分诊评估"}</div>
        </div>
        <div className="patient-stage-time"><Clock3 size={14} />模拟第{stageMinute}分钟</div>
      </div>

      <div className="patient-stage-scene">
        <div className="patient-stage-media">
          {assetSrc && !imageFailed ? (
            <picture key={`${assetSrc}-${stageMinute}`} className="patient-case-picture">
              {assetPosterSrc && <source media="(prefers-reduced-motion: reduce)" srcSet={assetPosterSrc} />}
              {assetWebpSrc && <source type="image/webp" srcSet={assetWebpSrc} data-testid={`${testIdPrefix}-webp`} />}
              <img
                className="patient-case-gif"
                src={assetSrc}
                alt={`模拟第${stageMinute}分钟患者表现：${summary}`}
                data-testid={`${testIdPrefix}-gif`}
                onError={() => setFailedAssetSrc(assetSrc)}
              />
            </picture>
          ) : (
            <div className="patient-stage-fallback" data-testid={`${testIdPrefix}-fallback`}>
              <div className="patient-stage-room" aria-hidden="true">
                <div className="patient-stage-wall-line" />
                <div className="patient-stage-door" />
                <div className="patient-stage-floor" />
              </div>
              <div
                className={`patient-figure pose-${visual.pose || "seated"} movement-${visual.movement || "still"} breathing-${visual.breathing || "regular"} skin-${visual.skin || "normal"}`}
                aria-hidden="true"
              >
                <span className="patient-breathing-halo" />
                <PersonIcon size={112} strokeWidth={1.35} />
                {scene === "triage_chair" && <Armchair className="patient-chair" size={88} strokeWidth={1.2} />}
                {visual.perspiration !== "none" && (
                  <span className={`patient-sweat sweat-${visual.perspiration || "mild"}`}><Droplets size={22} /></span>
                )}
                {visual.breathing === "labored" && <span className="patient-breath-indicator"><Wind size={24} /></span>}
                {responding && <span className="patient-voice-indicator"><AudioLines size={21} /></span>}
              </div>
            </div>
          )}
          {responding && !imageFailed && <span className="patient-gif-response-indicator" aria-hidden="true"><AudioLines size={18} /></span>}
        </div>
        <div className="patient-stage-observation">
          <div className="patient-stage-summary">{summary}</div>
          <div className="patient-stage-cues">
            {cues.map((cue) => <span key={cue}>{cue}</span>)}
          </div>
        </div>
      </div>

      <div className="patient-stage-footer">
        <span><Wind size={13} />{BREATHING_LABELS[visual.breathing] || "观察呼吸表现"}</span>
        <span><MessageCircle size={13} />{SPEECH_LABELS[visual.speech] || "观察交流状态"}</span>
        <span className={`skin-swatch skin-${visual.skin || "normal"}`} />
        <span>{SKIN_LABELS[visual.skin] || "观察皮肤灌注"}</span>
        {responding && <span className="patient-response-status"><AudioLines size={13} />患者正在组织回答</span>}
      </div>
    </section>
  );
}
