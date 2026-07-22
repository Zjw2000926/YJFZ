function timestampValue(value) {
  const parsed = Date.parse(value || "");
  return Number.isFinite(parsed) ? parsed : null;
}

export function restoreTrainingConversation(record = {}) {
  const entries = [];

  (record.messages || []).forEach((message, index) => {
    if (message?.role === "state_update" && message.state_update) {
      entries.push({
        role: "state_update",
        state_update: message.state_update,
        created_at: message.created_at,
        fallbackOrder: index,
      });
      return;
    }
    entries.push({
      role: message?.role,
      content: message?.content,
      created_at: message?.created_at,
      fallbackOrder: index,
    });
  });

  const messageCount = entries.length;
  (record.state_updates || []).forEach((stateUpdate, index) => {
    entries.push({
      role: "state_update",
      state_update: stateUpdate,
      created_at: stateUpdate?.created_at,
      fallbackOrder: messageCount + index,
    });
  });

  entries.sort((left, right) => {
    const leftTime = timestampValue(left.created_at);
    const rightTime = timestampValue(right.created_at);
    if (leftTime != null && rightTime != null && leftTime !== rightTime) return leftTime - rightTime;
    if (leftTime != null && rightTime == null) return -1;
    if (leftTime == null && rightTime != null) return 1;
    return left.fallbackOrder - right.fallbackOrder;
  });

  return entries.map((entry) => (
    entry.role === "state_update"
      ? { role: "state_update", state_update: entry.state_update }
      : { role: entry.role, content: entry.content }
  ));
}

export function observationsForSimulationMinute(observations = [], simulationMinute = 0) {
  const minute = Number(simulationMinute || 0);
  return (observations || []).filter((item) => {
    if (item?.simulation_minute == null) return minute === 0;
    return Number(item.simulation_minute) === minute;
  });
}
