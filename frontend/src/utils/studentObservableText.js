const OBJECTIVE_MARKER = /(?:(?<![A-Za-z])(?:HR|RR|BP|SpO2|SpO₂|GCS|MEWS)(?![A-Za-z])|mmHg|次\/分|心率|脉搏|血压|血氧(?:饱和度)?|循环不稳定|血流动力学|休克|低氧|低血压|高血压|低血糖|高血糖|高热|低体温|需要(?:进一步)?复评|需要复测确认|提示.{0,18}风险|规则引擎|标准答案|评分依据|严重错误|[ⅠⅡⅢⅣ]级|II级|红区|黄区|绿区)/i;
const OBJECTIVE_VALUE = /(?:\d{2,3}\s*\/\s*\d{2,3}|\d+(?:\.\d+)?\s*%|\d{2,3}\s*次\/分)/i;
const PAIN_SCORE = /(?:疼痛|胸痛|腹痛)?\s*从?\s*NRS\s*\d+(?:\s*(?:升至|到|至|-|~)\s*\d+)?\s*分?|(?:疼痛|胸痛|腹痛)?\s*(?:加重至|评分(?:为)?|NRS)?\s*\d+\s*\/\s*10/gi;

export function sanitizeObservableStateText(value) {
  const source = String(value || "").trim();
  if (!source) return "";
  const clauses = [];
  source.split(/[，,；;。]+/).forEach((rawClause) => {
    const worsening = /加重|升至|越来越|更疼|增至/.test(rawClause);
    const painLabel = rawClause.includes("胸痛") ? "胸痛" : rawClause.includes("腹痛") ? "腹痛" : "疼痛";
    let clause = rawClause.replace(PAIN_SCORE, worsening ? `${painLabel}明显加重` : `${painLabel}明显`).trim();
    if (!clause || OBJECTIVE_MARKER.test(clause) || OBJECTIVE_VALUE.test(clause)) return;
    clause = clause.replace(/^[、\s]+|[、\s]+$/g, "").replace(/([、，])\1+/g, "$1");
    if (clause && !clauses.includes(clause)) clauses.push(clause);
  });
  return clauses.join("，").replace(/^[，、\s]+|[，、\s]+$/g, "");
}

export function getStateCardPresentation(snapshot = {}) {
  const cues = (Array.isArray(snapshot.visual_state?.observable_cues)
    ? snapshot.visual_state.observable_cues
    : [])
    .map(sanitizeObservableStateText)
    .filter(Boolean);
  const expression = sanitizeObservableStateText(snapshot.expression)
    || sanitizeObservableStateText(snapshot.state_name);
  const appearance = cues.join("、") || sanitizeObservableStateText(snapshot.appearance);
  return { expression, appearance };
}
