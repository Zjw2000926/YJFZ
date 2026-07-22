import { useEffect, useMemo, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import Button from "../ui/Button";
import PatientObservationStage from "./PatientObservationStage";
import "./PatientTimelineReplay.css";

function minuteOf(item) {
  return Number(item?.minute ?? item?.simulation_minute ?? 0) || 0;
}

function vitalText(log) {
  const entries = log?.measurements || log?.values || log?.results || [];
  if (Array.isArray(entries)) {
    return entries.map((item) => `${item.label || item.id}: ${item.display_value || `${item.value ?? ""}${item.unit || ""}`}`).join("；");
  }
  if (entries && typeof entries === "object") {
    return Object.entries(entries).map(([key, value]) => `${key}: ${value}`).join("；");
  }
  return "";
}

export default function PatientTimelineReplay({ nodes = [], vitalLog = [], caseId = "" }) {
  const usableNodes = useMemo(() => nodes.filter(Boolean), [nodes]);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const node = usableNodes[Math.min(index, Math.max(0, usableNodes.length - 1))] || {};
  const minute = minuteOf(node);
  const nearbyVitals = vitalLog.filter((item) => Math.abs(minuteOf(item) - minute) <= 1);

  useEffect(() => {
    if (!playing || usableNodes.length <= 1) return undefined;
    const timer = window.setInterval(() => {
      setIndex((current) => {
        if (current >= usableNodes.length - 1) {
          setPlaying(false);
          return current;
        }
        return current + 1;
      });
    }, 1800);
    return () => window.clearInterval(timer);
  }, [playing, usableNodes.length]);

  if (!usableNodes.length) return null;

  return (
    <div className="patient-timeline-replay" data-testid="patient-timeline-replay">
      <div className="timeline-replay-toolbar">
        <div>
          <strong>训练过程回放</strong>
          <span>患者表现、学员操作和测量记录按同一模拟时间对齐</span>
        </div>
        <div className="timeline-replay-actions">
          <Button size="sm" variant="outline" onClick={() => setIndex(0)} title="回到起点"><RotateCcw size={14} /></Button>
          <Button size="sm" onClick={() => setPlaying((value) => !value)}>{playing ? <Pause size={14} /> : <Play size={14} />}{playing ? "暂停" : "播放"}</Button>
        </div>
      </div>

      <div className="timeline-replay-steps" role="tablist" aria-label="病例回放时间点">
        {usableNodes.map((item, itemIndex) => (
          <button
            type="button"
            role="tab"
            aria-selected={itemIndex === index}
            key={`${item.label || "T"}-${itemIndex}`}
            className={itemIndex === index ? "is-active" : itemIndex < index ? "is-past" : ""}
            onClick={() => { setIndex(itemIndex); setPlaying(false); }}
          >
            <span>{item.label || `T${minuteOf(item)}`}</span>
            <small>{item.had_reassessment ? "已复评" : itemIndex === 0 ? "初始评估" : "状态节点"}</small>
          </button>
        ))}
      </div>

      <input
        className="timeline-replay-range"
        type="range"
        min="0"
        max={Math.max(0, usableNodes.length - 1)}
        step="1"
        value={index}
        onChange={(event) => { setIndex(Number(event.target.value)); setPlaying(false); }}
        aria-label="拖动回放时间点"
      />

      <div className="timeline-replay-body">
        <PatientObservationStage
          embedded
          patientState={{ visual_state: node.visual_state || {}, appearance: node.visual_state?.summary || node.event }}
          caseData={{ display_name: caseId, patient_profile: { arrival_mode: "训练回放" } }}
          minute={minute}
        />
        <div className="timeline-replay-evidence">
          <div><span>患者状态</span><strong>{node.event || "未记录状态说明"}</strong></div>
          <div><span>学员操作</span><strong>{node.student_action || (node.had_reassessment ? "已完成复评" : "该节点未记录关键操作")}</strong></div>
          <div>
            <span>测量记录</span>
            <strong>{nearbyVitals.map(vitalText).filter(Boolean).join("；") || "该时间点未记录生命体征测量"}</strong>
          </div>
        </div>
      </div>
    </div>
  );
}
