import { Clock3, Hourglass, MoonStar } from "lucide-react";
import "./TimeAdvanceTransition.css";

export default function TimeAdvanceTransition({ transition }) {
  if (!transition) return null;
  const fromMinute = Number(transition.fromMinute || 0);
  const toMinute = Number(transition.toMinute || 0);
  return (
    <div className="time-advance-overlay" data-testid="time-advance-transition" role="status" aria-live="assertive">
      <div className="time-advance-panel">
        <div className="time-advance-icon" aria-hidden="true">
          <Clock3 size={30} />
          <span><Hourglass size={14} /></span>
        </div>
        <div className="time-advance-copy">
          <span>候诊观察中</span>
          <strong>T{fromMinute} <i>→</i> T{toMinute}</strong>
          <small>{transition.examMode ? "模拟时间正在推进" : "模拟环境与患者可观察表现正在变化"}</small>
        </div>
        <MoonStar className="time-advance-ambient" size={22} aria-hidden="true" />
      </div>
    </div>
  );
}
