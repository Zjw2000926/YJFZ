import { Activity, CircleDot, Gauge, Maximize2, Pause, Radio, RefreshCw, Thermometer } from "lucide-react";
import { buildMonitorReadings, MONITOR_VITAL_DEFINITIONS } from "./bedsideMonitorModel";
import "./BedsideMonitor.css";

const VITAL_DEFINITIONS = MONITOR_VITAL_DEFINITIONS;
const WAVE_VIEWBOX_WIDTH = 360;

function repeatPointPattern(points, cycleWidth, cycleCount) {
  const commands = [];
  for (let cycle = 0; cycle < cycleCount; cycle += 1) {
    points.forEach(([x, y], pointIndex) => {
      const command = cycle === 0 && pointIndex === 0 ? "M" : "L";
      commands.push(`${command}${x + cycle * cycleWidth} ${y}`);
    });
  }
  return commands.join(" ");
}

function buildRespiratoryPath() {
  const commands = ["M0 35"];
  for (let cycle = 0; cycle < 4; cycle += 1) {
    const x = cycle * 180;
    commands.push(
      `C${x + 28} 35 ${x + 36} 14 ${x + 82} 14`,
      `C${x + 128} 14 ${x + 140} 35 ${x + 180} 35`,
    );
  }
  return commands.join(" ");
}

const WAVE_PATHS = {
  ecg: repeatPointPattern([
    [0, 32], [18, 32], [24, 27], [30, 32], [35, 32], [39, 39],
    [43, 7], [48, 49], [54, 32], [66, 32], [73, 24], [81, 32], [90, 32],
  ], 90, 8),
  respiratory: buildRespiratoryPath(),
  pleth: repeatPointPattern([
    [0, 39], [10, 39], [15, 35], [20, 32], [24, 10], [30, 7],
    [36, 13], [42, 38], [54, 39], [62, 35], [67, 30], [72, 35], [78, 39], [90, 39],
  ], 90, 8),
};

function numericReading(reading, fallback) {
  const match = String(reading?.value ?? reading?.display_value ?? "").match(/\d+(?:\.\d+)?/);
  return match ? Number(match[0]) : fallback;
}

function waveformDuration(type, reading, paceReading) {
  if (type === "respiratory") {
    const respiratoryRate = Math.max(8, Math.min(40, numericReading(reading, 18)));
    return (2 * 60) / respiratoryRate;
  }
  const heartRate = Math.max(40, Math.min(180, numericReading(paceReading || reading, 72)));
  return (4 * 60) / heartRate;
}

function valueText(reading) {
  if (!reading) return "--";
  if (reading.display_value) return String(reading.display_value).replace(String(reading.unit || ""), "").trim();
  return String(reading.value);
}

function Waveform({ type, active, stale, connected, duration }) {
  if (!connected) {
    return (
      <svg className="monitor-waveform is-disconnected" viewBox={`0 0 ${WAVE_VIEWBOX_WIDTH} 58`} preserveAspectRatio="none" aria-hidden="true">
        <line className="monitor-disconnected-line" x1="0" y1="32" x2={WAVE_VIEWBOX_WIDTH} y2="32" />
      </svg>
    );
  }
  return (
    <svg
      className={`monitor-waveform${active ? " is-live" : ""}${stale ? " is-stale" : ""}`}
      viewBox={`0 0 ${WAVE_VIEWBOX_WIDTH} 58`}
      preserveAspectRatio="none"
      aria-hidden="true"
      data-animated={active ? "true" : "false"}
      style={{ "--wave-duration": `${duration.toFixed(2)}s` }}
    >
      <g className="monitor-wave-track">
        <path className="monitor-wave-glow" d={WAVE_PATHS[type]} />
        <path className="monitor-wave-trace" d={WAVE_PATHS[type]} />
      </g>
      {active && <line className="monitor-sweep" x1="6" y1="4" x2="6" y2="54" />}
    </svg>
  );
}

function Channel({ type, reading, paceReading, continuousMonitoring }) {
  const id = type === "ecg" ? "heart_rate" : type === "respiratory" ? "respiratory_rate" : "spo2";
  const definition = VITAL_DEFINITIONS[id];
  const active = Boolean(reading && !reading.stale);
  const duration = waveformDuration(type, reading, paceReading);
  return (
    <div
      className={`monitor-channel monitor-${definition.color}${reading?.stale ? " is-stale" : ""}${continuousMonitoring ? " is-continuous" : ""}`}
      data-testid={`monitor-${id}`}
    >
      <div className="monitor-channel-meta">
        <span>{definition.label}</span>
        <small>{reading ? `T${reading.minute}` : "未测量"}</small>
      </div>
      <Waveform type={type} active={active} stale={reading?.stale} connected={Boolean(reading)} duration={duration} />
      <div className="monitor-channel-value">
        <strong>{valueText(reading)}</strong>
        <span>{reading?.unit || definition.unit}</span>
      </div>
    </div>
  );
}

function Metric({ id, reading, icon }) {
  const definition = VITAL_DEFINITIONS[id];
  return (
    <div className={`monitor-metric${reading?.stale ? " is-stale" : ""}`} data-testid={`monitor-${id}`}>
      <span className="monitor-metric-label">{icon}{definition.label}</span>
      <span className="monitor-metric-reading">
        <strong>{valueText(reading)}</strong>
        <small>{reading?.unit || definition.unit}</small>
      </span>
      <span className="monitor-reading-time">{reading ? `T${reading.minute}` : "未测量"}</span>
    </div>
  );
}

const QUICK_READING_IDS = [
  "heart_rate",
  "respiratory_rate",
  "spo2",
  "blood_pressure",
  "temperature",
  "pain_score",
];

export function BedsideMonitorQuickBar({
  measurementHistory = [],
  measurementOptions = [],
  currentMinute = 0,
  onBeforeOpen,
  onOpen,
}) {
  const readings = buildMonitorReadings(measurementHistory, measurementOptions, currentMinute);
  const measuredReadings = Object.values(readings).filter(Boolean);
  const hasReadings = measuredReadings.length > 0;
  const hasStaleReadings = measuredReadings.some((item) => item.stale);

  return (
    <section
      className={`monitor-quick-dock${hasStaleReadings ? " has-stale-readings" : ""}`}
      data-testid="bedside-monitor-quick-dock"
      aria-label="固定床旁监测摘要"
    >
      <div className="monitor-quick-heading">
        <Activity size={16} />
        <span>
          <strong>T{currentMinute} 监测</strong>
          <small>{!hasReadings ? "等待测量" : hasStaleReadings ? "旧读数，需复测" : "当前轮次"}</small>
        </span>
      </div>
      <div className="monitor-quick-readings">
        {QUICK_READING_IDS.map((id) => {
          const reading = readings[id];
          const definition = VITAL_DEFINITIONS[id];
          return (
            <span
              key={id}
              className={`monitor-quick-reading quick-${definition.color}${reading?.stale ? " is-stale" : ""}`}
              data-testid={`monitor-quick-${id}`}
              title={reading ? `${definition.label}，测量于T${reading.minute}` : `${definition.label}尚未测量`}
            >
              <small>{definition.label}</small>
              <strong>{valueText(reading)}</strong>
            </span>
          );
        })}
      </div>
      <button
        type="button"
        className="monitor-quick-open"
        onPointerDown={(event) => {
          // Keep focus from scrolling the nested conversation viewport before
          // the detail modal records its current position.
          event.preventDefault();
          onBeforeOpen?.();
        }}
        onClick={onOpen}
        data-testid="monitor-quick-open"
        aria-label="查看完整动态监测波形"
        title="查看完整动态监测波形"
      >
        <Maximize2 size={16} />
        <span>波形</span>
      </button>
    </section>
  );
}

export default function BedsideMonitor({
  measurementHistory = [],
  measurementOptions = [],
  currentMinute = 0,
  continuousMonitoring = false,
}) {
  const readings = buildMonitorReadings(measurementHistory, measurementOptions, currentMinute);
  const measuredReadings = Object.values(readings).filter(Boolean);
  const hasReadings = measuredReadings.length > 0;
  const hasStaleReadings = measuredReadings.some((item) => item.stale);

  return (
    <section className="bedside-monitor" data-testid="bedside-monitor" aria-label="床旁监测模拟">
      <header className="monitor-header">
        <div>
          <span className="monitor-title"><Activity size={15} />床旁监测</span>
          <small>模拟波形与读数仅来自学员已完成的测量</small>
        </div>
        <div className={`monitor-connection${continuousMonitoring ? " is-live" : ""}`}>
          {continuousMonitoring ? <Radio size={13} /> : hasReadings ? <Activity size={13} /> : <Pause size={13} />}
          {continuousMonitoring ? "持续监测已选择" : hasReadings ? "测量波形演示" : "等待测量"}
        </div>
      </header>

      <div className="monitor-screen">
        <div className="monitor-wave-stack">
          <Channel type="ecg" reading={readings.heart_rate} paceReading={readings.heart_rate} continuousMonitoring={continuousMonitoring} />
          <Channel type="respiratory" reading={readings.respiratory_rate} continuousMonitoring={continuousMonitoring} />
          <Channel type="pleth" reading={readings.spo2} paceReading={readings.heart_rate} continuousMonitoring={continuousMonitoring} />
        </div>
        <div className="monitor-metric-grid">
          <Metric id="blood_pressure" reading={readings.blood_pressure} icon={<Gauge size={12} />} />
          <Metric id="temperature" reading={readings.temperature} icon={<Thermometer size={12} />} />
          <Metric id="pain_score" reading={readings.pain_score} icon={<CircleDot size={12} />} />
          <Metric id="consciousness" reading={readings.consciousness} icon={<Activity size={12} />} />
        </div>
      </div>

      <footer className={`monitor-status${hasStaleReadings ? " is-stale" : ""}`}>
        {!hasReadings ? (
          <><CircleDot size={13} />设备待连接，完成测量后显示读数</>
        ) : hasStaleReadings && continuousMonitoring ? (
          <><RefreshCw size={13} />持续监护通道已更新；部分单次评估仍停留在旧时间点，需主动复测</>
        ) : hasStaleReadings ? (
          <><RefreshCw size={13} />模拟时间已推进，T{currentMinute}需重新测量；旧读数仅供回看</>
        ) : continuousMonitoring ? (
          <><Radio size={13} />监测通道已接入，显示最近一次实测读数</>
        ) : (
          <><CircleDot size={13} />T{currentMinute}单次测量完成，动态波形为训练演示</>
        )}
      </footer>
    </section>
  );
}
