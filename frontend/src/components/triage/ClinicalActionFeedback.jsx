import { Activity, CheckCircle2, ClipboardCheck, Clock3, Eye, FileCheck2, MapPin, Radio, Stethoscope } from "lucide-react";
import "./ClinicalActionFeedback.css";

const ICONS = {
  observe: Eye,
  measurement: Activity,
  triage: ClipboardCheck,
  reassessment: Clock3,
  notify: Stethoscope,
  transfer: MapPin,
  monitor: Radio,
  record: FileCheck2,
};

export default function ClinicalActionFeedback({ events = [] }) {
  if (!events.length) return null;
  return (
    <section className="clinical-action-feedback" data-testid="clinical-action-feedback" aria-label="临床操作回执" aria-live="polite">
      <div className="clinical-action-heading"><CheckCircle2 size={14} />临床操作回执</div>
      <div className="clinical-action-list">
        {events.slice(-3).map((event) => {
          const Icon = ICONS[event.type] || CheckCircle2;
          return (
            <div className="clinical-action-item" key={event.id} data-action-type={event.type || "general"}>
              <span className="clinical-action-icon"><Icon size={15} /></span>
              <span className="clinical-action-copy">
                <strong>{event.title}</strong>
                {event.detail && <small>{event.detail}</small>}
              </span>
              <time>T{Number(event.minute || 0)}</time>
            </div>
          );
        })}
      </div>
    </section>
  );
}
