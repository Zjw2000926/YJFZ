import { useEffect, useMemo, useState } from "react";
import { Activity, Check, Gauge, SkipForward, Thermometer, Wind } from "lucide-react";
import "./VitalMeasurementExperience.css";

const PROCESS_LABELS = {
  blood_pressure: "袖带正在充气并缓慢放气",
  blood_pressure_systolic: "袖带正在充气并缓慢放气",
  blood_pressure_diastolic: "袖带正在充气并缓慢放气",
  heart_rate: "正在计数脉搏",
  heart_rate_bpm: "正在计数脉搏",
  respiratory_rate: "正在观察呼吸起伏",
  respiratory_rate_bpm: "正在观察呼吸起伏",
  spo2: "指夹传感器信号稳定中",
  spo2_percent: "指夹传感器信号稳定中",
  temperature: "体温探头读取中",
  temperature_c: "体温探头读取中",
  pain_score: "正在确认患者疼痛评分",
  consciousness: "正在观察患者应答",
  gcs: "正在完成意识评估",
  gcs_score: "正在完成意识评估",
  blood_glucose: "血糖仪正在读取",
};

function processLabel(item) {
  return PROCESS_LABELS[item?.id] || `正在采集${item?.label || "评估项目"}`;
}

function InstrumentIcon({ id }) {
  if (String(id).includes("temperature")) return <Thermometer size={17} />;
  if (String(id).includes("respiratory") || String(id).includes("spo2")) return <Wind size={17} />;
  if (String(id).includes("pressure")) return <Gauge size={17} />;
  return <Activity size={17} />;
}

export default function VitalMeasurementExperience({ session, onComplete }) {
  const measurements = useMemo(() => session?.measurements || [], [session?.measurements]);
  const requested = useMemo(() => session?.requestedItems || [], [session?.requestedItems]);
  const [revealed, setRevealed] = useState(0);
  const ready = session?.status === "reading" && measurements.length > 0;

  useEffect(() => {
    if (!ready) return undefined;
    if (revealed >= measurements.length) {
      const completionTimer = window.setTimeout(() => onComplete?.(measurements), 260);
      return () => window.clearTimeout(completionTimer);
    }
    const revealTimer = window.setTimeout(() => {
      setRevealed((current) => Math.min(measurements.length, current + 1));
    }, 420);
    return () => window.clearTimeout(revealTimer);
  }, [measurements, onComplete, ready, revealed, session?.id]);

  const activeItem = measurements[Math.min(revealed, Math.max(0, measurements.length - 1))] || requested[0] || {};
  const total = Math.max(measurements.length, requested.length, 1);
  const progress = session?.status === "connecting" ? 12 : Math.min(96, Math.round((revealed / total) * 100));

  return (
    <div className="vital-measurement-experience" data-testid="vital-measurement-experience" data-phase={session?.status || "connecting"} aria-live="polite">
      <div className="vital-process-head">
        <span className="vital-instrument-icon"><InstrumentIcon id={activeItem.id} /></span>
        <div>
          <strong>{session?.status === "connecting" ? "准备测量设备" : processLabel(activeItem)}</strong>
          <div>测量结果将按采集顺序显示</div>
        </div>
        {ready && revealed < measurements.length && (
          <button type="button" className="vital-skip-button" onClick={() => setRevealed(measurements.length)} title="立即完成采集动画" aria-label="立即完成采集动画">
            <SkipForward size={14} />
          </button>
        )}
      </div>
      <div className={`vital-device-simulation device-${String(activeItem.id || "generic").replace(/_/g, "-")}`} aria-hidden="true">
        <span className="vital-device-sensor" />
        <span className="vital-device-signal" />
        <span className="vital-device-signal delay" />
        <span className="vital-device-readout">{session?.status === "connecting" ? "连接设备" : "采集信号"}</span>
      </div>
      <div className="vital-process-track"><span style={{ width: `${progress}%` }} /></div>
      <div className="vital-process-list">
        {(measurements.length ? measurements : requested).map((item, index) => {
          const visible = index < revealed;
          const valueText = item.display_value || `${item.value ?? ""}${item.unit ? ` ${item.unit}` : ""}`;
          return (
            <div key={`${item.id}-${index}`} className={visible ? "is-revealed" : "is-pending"}>
              <span>{visible ? <Check size={13} /> : <span className="vital-pending-dot" />}{item.label || item.id}</span>
              <strong>{visible ? valueText : "采集中"}</strong>
            </div>
          );
        })}
      </div>
    </div>
  );
}
