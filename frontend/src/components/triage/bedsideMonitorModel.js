export const MONITOR_VITAL_DEFINITIONS = {
  heart_rate: { label: "HR", unit: "次/分", color: "green" },
  respiratory_rate: { label: "RR", unit: "次/分", color: "amber" },
  spo2: { label: "SpO₂", unit: "%", color: "cyan" },
  blood_pressure: { label: "NIBP", unit: "mmHg", color: "white" },
  temperature: { label: "TEMP", unit: "℃", color: "amber" },
  pain_score: { label: "NRS", unit: "分", color: "white" },
  consciousness: { label: "意识", unit: "", color: "white" },
};

const ID_ALIASES = {
  heart_rate: "heart_rate",
  heart_rate_bpm: "heart_rate",
  pulse: "heart_rate",
  respiratory_rate: "respiratory_rate",
  respiratory_rate_bpm: "respiratory_rate",
  spo2: "spo2",
  spo2_percent: "spo2",
  blood_pressure: "blood_pressure",
  blood_pressure_systolic: "blood_pressure_systolic",
  systolic_bp_mmhg: "blood_pressure_systolic",
  blood_pressure_diastolic: "blood_pressure_diastolic",
  diastolic_bp_mmhg: "blood_pressure_diastolic",
  temperature: "temperature",
  temperature_c: "temperature",
  pain_score: "pain_score",
  nrs: "pain_score",
  consciousness: "consciousness",
  mental_status: "consciousness",
};

function canonicalId(id) {
  return ID_ALIASES[String(id || "").toLowerCase()] || String(id || "").toLowerCase();
}

function hasValue(value) {
  return value !== undefined && value !== null && value !== "" && value !== "--";
}

function normalizeMeasurement(measurement, minute, optionMap) {
  const id = canonicalId(measurement?.id);
  const option = optionMap.get(measurement?.id) || optionMap.get(id) || {};
  return {
    ...measurement,
    id,
    minute,
    label: measurement?.label || option.label || MONITOR_VITAL_DEFINITIONS[id]?.label || measurement?.id,
    unit: measurement?.unit || option.unit || MONITOR_VITAL_DEFINITIONS[id]?.unit || "",
  };
}

export function buildMonitorReadings(measurementHistory = [], measurementOptions = [], currentMinute = 0) {
  const optionMap = new Map();
  measurementOptions.forEach((item) => {
    optionMap.set(item.id, item);
    optionMap.set(canonicalId(item.id), item);
  });

  const latest = new Map();
  measurementHistory.forEach((entry, historyIndex) => {
    const minute = Number(entry?.simulation_minute ?? entry?.minute ?? 0);
    const measurements = Array.isArray(entry?.measurements) ? entry.measurements : [];
    measurements.forEach((measurement, measurementIndex) => {
      const normalized = normalizeMeasurement(measurement, minute, optionMap);
      if (!hasValue(normalized.value)) return;
      const previous = latest.get(normalized.id);
      const order = historyIndex * 100 + measurementIndex;
      if (!previous || minute > previous.minute || (minute === previous.minute && order > previous.order)) {
        latest.set(normalized.id, { ...normalized, order });
      }
    });
  });

  if (!latest.has("blood_pressure")) {
    const systolic = latest.get("blood_pressure_systolic");
    const diastolic = latest.get("blood_pressure_diastolic");
    if (systolic && diastolic) {
      latest.set("blood_pressure", {
        id: "blood_pressure",
        label: "血压",
        value: `${systolic.value}/${diastolic.value}`,
        unit: "mmHg",
        minute: Math.max(systolic.minute, diastolic.minute),
        is_abnormal: Boolean(systolic.is_abnormal || diastolic.is_abnormal),
      });
    }
  }

  return Object.fromEntries(
    Object.keys(MONITOR_VITAL_DEFINITIONS).map((id) => {
      const reading = latest.get(id);
      return [id, reading ? { ...reading, stale: reading.minute < Number(currentMinute || 0) } : null];
    }),
  );
}
