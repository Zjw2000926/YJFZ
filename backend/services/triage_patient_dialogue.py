"""统一虚拟患者回答服务 — 拟人化对话整改

职责:
1. 意图识别
2. slot 匹配（支持多slot合并，最多2个）
3. 操作类回应
4. LLM 自然化
5. 分层 fallback（操作→模糊匹配→语义→LLM兜底→角色化不知道）
6. 安全过滤
7. 事件记录
"""

import os, re, random
from typing import Optional
from services.triage_intent import match_intent, get_intent_slot_mapping
from services.triage_guard import sanitize_triage_reply
from services.llm_service import call_llm
from services.patient_speech_quality import deduplicate_patient_speech

# ── 操作类回应 ──
OPERATION_REPLIES = [
    "嗯，你量吧。",
    "好，您快点，我有点难受。",
    "可以，我配合。",
    "行，我现在还是不舒服，你先测吧。",
    "好的，我尽量配合。",
    "嗯…现在就测吗？",
    "好，您测吧，我就是有点紧张。",
]

# ── 角色化不知道（不破坏沉浸感）──
ROLE_FALLBACKS = {
    "medication": [
        "具体药名我记不太清了，我只能把自己记得的用药情况告诉您。",
        "药叫什么我一下想不起来，平时有没有固定吃药我得再仔细想想。",
        "具体药物我记不清，不能乱说。",
    ],
    "time_detail": [
        "我说不太清楚具体几点开始的，大概就是刚才那一阵。",
        "差不多就刚才吧，具体什么时间我记不太清。",
    ],
    "history": [
        "这个我记不太清，不能乱说。",
        "以前有没有明确诊断我不确定，得再核实一下。",
    ],
    "general": [
        "这个我确实不太清楚，就是现在这点不舒服让我有点担心。",
        "我说不好，就是人很不对劲。",
        "这个我不太懂，您看我这个情况严重吗？",
    ],
}

QUESTION_TYPES = {
    "factual_question",
    "subjective_question",
    "trigger_question",
    "diagnostic_question",
    "out_of_scope_question",
}


def classifyQuestionType(userInput: str) -> str:
    """Classify the nurse's question before choosing an answer policy.

    Facts stay grounded in the case. The classification only decides whether
    unknown information may be answered with natural patient uncertainty.
    """
    text = str(userInput or "").strip()
    if not text:
        return "out_of_scope_question"

    trigger_terms = [
        "什么原因", "什么引起", "什么导致", "为什么", "诱因", "原因",
        "吃坏", "吃东西", "吃完", "饭后", "有没有什么引起", "怎么引起",
        "什么情况下", "哪种情况下", "什么情形", "什么场景", "当时在做什么",
        "发作前在做什么", "怎么会出现", "什么时候容易发作", "什么活动后",
        "撞击", "撞到", "碰撞", "碰到", "撞伤", "搬东西", "搬重物", "扭伤", "扭到", "外伤",
    ]
    if any(term in text for term in trigger_terms):
        return "trigger_question"

    diagnostic_terms = [
        "是不是", "会不会是", "是不是得了", "是不是患了", "能不能诊断",
        "阑尾炎", "心梗", "心肌梗死", "胃穿孔", "宫外孕", "异位妊娠",
        "脑卒中", "中风", "休克", "败血症", "诊断",
    ]
    if any(term in text for term in diagnostic_terms):
        return "diagnostic_question"

    current_anchors = ("现在", "目前", "刚才", "此刻", "这会儿", "之前", "相比")
    historical_anchors = ("以前", "过去", "往常", "平时")
    historical_only = any(term in text for term in historical_anchors) and not any(
        term in text for term in current_anchors
    )
    subjective_terms = [
        "怎么疼", "什么感觉", "感觉怎么样", "厉害吗", "难受吗", "舒服点",
        "变化", "加重", "减轻", "现在怎么样", "疼得怎么样", "怎么样了",
        "相比", "比刚才", "比之前", "新的不舒服", "新症状", "有没有好些",
        "你还好吗", "您还好吗", "现在还好吗", "目前还好吗", "还好吗", "还好么",
        "还好吧", "感觉如何", "情况怎么样", "情况如何", "症状怎么样",
        "舒服些了吗", "好点了吗", "有没有好一点", "还难受吗", "还疼吗", "还痛吗",
    ]
    if not historical_only and any(term in text for term in subjective_terms):
        return "subjective_question"

    factual_terms = [
        "什么时候", "多久", "多长时间", "几点", "开始", "哪里", "哪个位置",
        "部位", "性质", "性状", "疼法", "几分", "多少分", "有没有", "是否", "以前", "过去",
        "病史", "过敏", "吃药", "吃什么药", "吃的什么药", "服药", "服用", "药名", "用药",
        "目前在吃", "现在在吃", "正在吃药", "月经", "怀孕", "阴道流血",
        "高血压", "糖尿病", "心脏病", "冠心病", "基础病", "慢性病",
        "抽烟", "吸烟", "喝酒", "饮酒",
    ]
    if any(term in text for term in factual_terms):
        return "factual_question"

    return "out_of_scope_question"


def _answer_policy(question_type: str) -> dict:
    return {
        "question_type": question_type,
        "allow_natural_uncertainty": question_type in {
            "subjective_question", "trigger_question", "out_of_scope_question"
        },
        "must_not_diagnose": question_type == "diagnostic_question",
        "prefer_trigger_answer": question_type == "trigger_question",
    }


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


def _inline_llm_draft_enabled(record: dict) -> bool:
    if (record or {}).get("_defer_final_llm"):
        return False
    return _env_flag("TRIAGE_USE_LLM", True)


def _is_operation_input(text):
    """判断是否为操作类输入"""
    if classifyQuestionType(text) in {"trigger_question", "diagnostic_question", "subjective_question"}:
        return False
    kw = ["测","量","检查","看一下","听一下","测一下","我来","给你测","给你量",
          "测生命体征","量血压","测血氧","测体温","测心率","测血糖"]
    return any(k in text for k in kw)

def _get_role_fallback(category="general"):
    pool = ROLE_FALLBACKS.get(category, ROLE_FALLBACKS["general"])
    return random.choice(pool)

def _fuzzy_match_slot(query, slots):
    """slot label 模糊匹配"""
    best = None
    best_score = 0
    for s in slots:
        label = s.get("label","")
        score = sum(1 for c in query if c in label) / max(len(query), 1)
        if score > 0.4 and score > best_score:
            best = s
            best_score = score
    return best

def _clean_fact(fact):
    return str(fact or "").strip()


def _first_fact(slot, case_data=None):
    for fact in _validated_slot_facts(slot, case_data):
        cleaned = _naturalize_fact_text(fact)
        if cleaned:
            return cleaned
    return ""


def _is_placeholder_fact(fact):
    cleaned = _clean_fact(fact)
    return not cleaned or cleaned in {
        "根据病例资料回答。",
        "根据病例资料回答",
        "根据病例资料回答该项内容。",
        "根据病例资料回答该项内容",
    }


def _is_non_informative_fact(fact):
    cleaned = _clean_fact(fact)
    return _is_placeholder_fact(cleaned) or cleaned in {"儿童", "老年人", "成人", "育龄女性", "孕产妇"}


def _case_initial_texts(case_data):
    initial = case_data.get("initial_exposure", {}) or {}
    return {
        _clean_fact(initial.get("chief_complaint")),
        _clean_fact(initial.get("opening_line")),
    } - {""}


def _is_generic_initial_fact(fact, case_data):
    def comparison_key(value):
        return re.sub(r"[\s“”\"'。，,！？!?；;：:]+", "", _clean_fact(value))

    fact_key = comparison_key(fact)
    if not fact_key:
        return False
    initial_keys = {comparison_key(item) for item in _case_initial_texts(case_data)} - {""}
    return any(fact_key == initial or initial in fact_key for initial in initial_keys)


MUSCULOSKELETAL_MODIFIER_RE = re.compile(
    r"(按压|按着|压着|局部按压|动一动|活动|走动|深呼吸).{0,14}(更痛|更疼|疼痛加重|加重|难受)"
    r"|(?:安静)?不动.{0,10}(好|缓解|稍好)",
)

MUSCULOSKELETAL_SUPPORT_RE = re.compile(
    r"胸壁|肋间|肌肉|搬重物|搬东西|搬箱子|搬完|扭伤|撞伤|外伤|局部按压|按着更痛|按压痛|按压.*痛|刺痛.*按"
)

TRUSTED_FACT_SKIP_KEYS = {
    "dialogue_state_machine",
    "dialogue_slots",
    "patient_variants",
}


def _trusted_case_text(case_data):
    """Case text used to verify facts that may change triage reasoning.

    Some generated case files contain broad dialogue slots that are not always
    compatible with the actual case. We therefore verify high-impact patient
    statements against core case fields, excluding the dialogue state machine
    itself so a bad slot cannot authorize its own fact.
    """
    pieces = []

    def walk(value, key=""):
        if key in TRUSTED_FACT_SKIP_KEYS:
            return
        if isinstance(value, str):
            if value.strip():
                pieces.append(value)
        elif isinstance(value, dict):
            for child_key, child_value in value.items():
                walk(child_value, child_key)
        elif isinstance(value, list):
            for child in value:
                walk(child, key)

    walk(case_data or {})
    return "\n".join(pieces)


def _case_supports_musculoskeletal_modifier(case_data):
    return bool(MUSCULOSKELETAL_SUPPORT_RE.search(_trusted_case_text(case_data)))


def _is_unsupported_musculoskeletal_fact(text, case_data):
    if not MUSCULOSKELETAL_MODIFIER_RE.search(str(text or "")):
        return False
    return not _case_supports_musculoskeletal_modifier(case_data)


def _matching_required_question_facts(slot, case_data):
    """Use reviewed required-question answers when a generated slot is unsafe."""
    if not case_data:
        return []
    label = str(slot.get("label") or "")
    slot_terms = set(slot.get("canonical_intents") or []) | set(slot.get("keywords") or [])
    results = []
    for question in case_data.get("required_questions") or []:
        q_label = str(question.get("label") or "")
        q_terms = set(question.get("keywords") or [])
        same_label = label and q_label and (label == q_label or label in q_label or q_label in label)
        same_terms = bool(slot_terms and q_terms and slot_terms.intersection(q_terms))
        if not (same_label or same_terms):
            continue
        answer = _clean_fact(question.get("answer"))
        if answer and not _is_non_informative_fact(answer):
            results.append(answer)
    return results


def _validated_slot_facts(slot, case_data=None):
    """Return slot facts after removing data-template facts that conflict with the case."""
    raw_facts = [
        _clean_fact(fact)
        for fact in (slot.get("answer_facts", []) or [])
        if _clean_fact(fact) and not _is_non_informative_fact(fact)
    ]
    if not case_data:
        return raw_facts

    # required_questions are the reviewed, case-level source of truth. Older
    # dialogue slots may still contain generated/template facts, so prefer the
    # reviewed answer whenever this slot can be mapped to one.
    replacement = [
        fact for fact in _matching_required_question_facts(slot, case_data)
        if not _is_unsupported_musculoskeletal_fact(fact, case_data)
    ]
    if replacement:
        return replacement

    valid = [
        fact for fact in raw_facts
        if not _is_unsupported_musculoskeletal_fact(fact, case_data)
    ]
    return valid


def _slot_quality(slot, case_data):
    """给同一 intent 下的候选 slot 排序，优先选病例内更具体的事实。"""
    fact = _first_fact(slot, case_data)
    score = 0
    if not _is_placeholder_fact(fact):
        score += 20
    if fact and not _is_generic_initial_fact(fact, case_data):
        score += 15
    if not str(slot.get("slot_id", "")).startswith("slot_"):
        score += 8
    if slot.get("is_required"):
        score += 2
    if slot.get("label"):
        score += 1
    return score


def _select_best_slot(intent_id, all_slots, disclosed, case_data):
    candidates = [
        slot for slot in all_slots
        if intent_id in slot.get("canonical_intents", [])
        and slot.get("slot_id") not in disclosed
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda slot: _slot_quality(slot, case_data))


def _direct_slot_for_question(query, all_slots, case_data):
    """Map obvious history/medication questions when wording misses an intent keyword."""
    text = str(query or "")
    domain = None
    if _is_similar_episode_question(text):
        candidates = []
        for slot in all_slots or []:
            slot_id = str(slot.get("slot_id") or slot.get("id") or "").lower()
            label = str(slot.get("label") or "")
            facts = " ".join(map(str, slot.get("answer_facts") or []))
            intents = set(slot.get("canonical_intents") or [])
            if (
                "similar" in slot_id
                or any(term in label for term in ("类似发作", "类似情况", "既往发作", "近期是否"))
                or "ask_similar_episode" in intents
                or ("发作" in facts and any(term in facts for term in ("最近", "以前", "之前", "几回")))
            ):
                candidates.append(slot)
        if candidates:
            return max(candidates, key=lambda slot: _slot_quality(slot, case_data))

    # Focused symptom questions must keep working after a slot has already
    # been disclosed. Disclosure controls scoring, not whether a patient may
    # answer the nurse's follow-up question again.
    focus = _question_focus(text, classifyQuestionType(text))
    focused_domains = {
        "quality": {
            "intents": {"ask_pain_nature", "ask_pain_quality", "ask_pain_character"},
            "slot_ids": ("pain_quality", "pain_nature", "pain_character"),
            "labels": ("疼痛性质", "疼痛性状", "性质", "性状", "疼法"),
        },
        "location": {
            "intents": {"ask_pain_location", "ask_location"},
            "slot_ids": ("pain_location", "location"),
            "labels": ("疼痛部位", "疼痛位置", "部位", "位置"),
        },
        "severity": {
            "intents": {"ask_severity", "ask_pain_score"},
            "slot_ids": ("severity", "pain_score"),
            "labels": ("严重程度", "疼痛评分", "程度", "评分"),
        },
    }
    focused_domain = focused_domains.get(focus)
    if focused_domain:
        candidates = []
        for slot in all_slots or []:
            slot_id = str(slot.get("slot_id") or slot.get("id") or "").lower()
            label = str(slot.get("label") or "")
            intents = set(slot.get("canonical_intents") or [])
            id_match = any(term in slot_id for term in focused_domain["slot_ids"])
            label_match = any(term in label for term in focused_domain["labels"])
            intent_match = bool(intents.intersection(focused_domain["intents"]))
            if id_match or label_match or intent_match:
                precision = (120 if label_match else 0) + (90 if id_match else 0) + (30 if intent_match else 0)
                candidates.append((precision + _slot_quality(slot, case_data), slot))
        if candidates:
            return max(candidates, key=lambda item: item[0])[1]
    if "过敏" in text:
        domain = {
            "intents": {"ask_allergy"},
            "slot_ids": ("allergy",),
            "labels": ("过敏",),
        }
    elif any(term in text for term in (
        "药", "服用", "服药", "吃药", "在服", "用药", "药名",
    )):
        domain = {
            "intents": {"ask_medication", "ask_medication_history"},
            "slot_ids": ("medication", "medicine", "drug"),
            "labels": ("用药", "服药", "药物", "药名"),
        }

    if domain:
        candidates = []
        for slot in all_slots or []:
            slot_id = str(slot.get("slot_id") or slot.get("id") or "").lower()
            label = str(slot.get("label") or "")
            intents = set(slot.get("canonical_intents") or [])
            if (
                intents.intersection(domain["intents"])
                or any(term in slot_id for term in domain["slot_ids"])
                or any(term in label for term in domain["labels"])
            ):
                candidates.append(slot)
        if candidates:
            return max(candidates, key=lambda slot: _slot_quality(slot, case_data))

    disease_terms = (
        "高血压", "糖尿病", "心脏病", "冠心病", "心梗", "基础病", "既往", "病史",
        "抽烟", "吸烟", "房颤", "卒中", "脑梗", "用药史", "过敏史",
    )
    if not any(term in text for term in disease_terms):
        return None
    candidates = []
    for slot in all_slots or []:
        slot_id = str(slot.get("slot_id") or slot.get("id") or "")
        label = str(slot.get("label") or "")
        intents = set(slot.get("canonical_intents") or [])
        if (
            "past_history" in slot_id
            or "既往" in label
            or "基础病" in label
            or "病史" in label
            or intents.intersection({"ask_past_history", "ask_cardiovascular_history", "ask_medication", "ask_medication_history", "ask_allergy"})
        ):
            candidates.append(slot)
    if not candidates:
        return None
    return max(candidates, key=lambda slot: _slot_quality(slot, case_data))


def _is_similar_episode_question(text):
    value = str(text or "")
    historical = any(term in value for term in ("以前", "之前", "过去", "曾经", "既往"))
    episode = any(term in value for term in ("这种情况", "类似", "这样", "发作过", "出现过"))
    return historical and episode


def _unique_list(items):
    result = []
    seen = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _append_disclosed(disclosed, slot_ids):
    for sid in slot_ids:
        if sid and sid not in disclosed:
            disclosed.append(sid)
    return disclosed


def _normalize_reply_text(reply):
    reply = re.sub(r"。{2,}", "。", reply or "")
    reply = reply.replace("。，", "，").replace("。；", "；")
    reply = reply.replace("。”。", "。”")
    return reply.strip()


INTERNAL_FACT_LABELS = (
    "当前主诉",
    "目前主诉",
    "主诉",
    "当前症状",
    "目前症状",
    "症状描述",
    "当前外观",
    "目前外观",
    "初始主诉",
    "当前风险表现",
    "风险表现",
    "疼痛评分",
    "严重程度/疼痛评分",
    "规则审查中已表达的病例事实",
    "规则审查中已经表达的病例事实",
    "规则草稿中已经表达的病例事实",
    "已表达的病例事实",
    "允许披露的病例事实",
    "病例事实",
    "病例字段",
    "patient_state",
    "patient_state_id",
    "current_patient_state_id",
    "state_id",
    "state_name",
    "chief_complaint",
    "symptom_description",
    "appearance",
    "mental_status",
    "consciousness",
    "risk_signals",
    "vital_signs",
    "pain_score",
    "standard_triage_level",
    "standard_area",
    "recommended_actions",
    "available_dialogue_slots",
    "initial_scene",
    "patient_profile",
)


def _strip_structured_patient_labels(text):
    """Remove internal case-data labels if the LLM echoes them to the learner."""
    cleaned = str(text or "")
    label_pattern = "|".join(re.escape(label) for label in INTERNAL_FACT_LABELS)
    cleaned = re.sub(rf"(?:{label_pattern})\s*(?:[:：=]|为)\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^[，,。；;\s]+", "", cleaned)
    cleaned = re.sub(r"[，,]\s*[，,]+", "，", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


OBJECTIVE_VITAL_PATTERNS = (
    r"\bBP\s*(?:降至|下降到|下降至|为|是|[:：])?\s*\d{2,3}\s*/\s*\d{2,3}\s*(?:mmHg|毫米汞柱)?",
    r"(?<!高)血压(?:降至|下降到|下降至|为|是|[:：])?\s*\d{2,3}\s*/\s*\d{2,3}\s*(?:mmHg|毫米汞柱)?",
    r"\bHR\s*(?:升至|为|是|[:：])?\s*\d{2,3}\s*(?:次/分|次每分|bpm)?",
    r"心率(?:明显)?(?:增快|加快|升至|为|是|[:：])?\s*\d{2,3}\s*(?:次/分|次每分|bpm)?",
    r"\bRR\s*(?:为|是|[:：])?\s*\d{1,2}\s*(?:次/分|次每分|bpm)?",
    r"(?:呼吸频率|呼吸次数|呼吸)(?:为|是|[:：])?\s*\d{1,2}\s*(?:次/分|次每分)?",
    r"\bSpO[₂2]\s*(?:下降|降低|为|是|[:：])?\s*\d{2,3}\s*%?",
    r"(?:血氧|氧饱和度|血氧饱和度)(?:下降|降低|为|是|[:：])?\s*\d{2,3}\s*%?",
    r"\bT\s*(?:为|是|[:：])?\s*\d{2}(?:\.\d+)?\s*℃",
    r"体温(?:为|是|[:：])?\s*\d{2}(?:\.\d+)?\s*℃",
    r"(?<!高)血压(?:下降|降低|偏低|情况需要复测确认|下降趋势)",
    r"心率(?:明显)?(?:增快|加快|偏快|升高)",
    r"SpO[₂2](?:下降|降低)",
    r"血氧(?:下降|降低|偏低)",
)


def _strip_objective_vital_text(text):
    """Remove objective vital-sign values from patient-spoken text.

    Exact HR/BP/RR/SpO2/T values belong to measurement results or observation
    panels. A virtual patient may describe dizziness, pain or dyspnea, but
    should not self-report "BP 92/60 mmHg" as a feeling.
    """
    cleaned = str(text or "")
    for pattern in OBJECTIVE_VITAL_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("疼痛评分", "疼痛")
    cleaned = re.sub(r"[，,；;、\s]*(?:，|,|；|;|、)[，,；;、\s]*", "，", cleaned)
    cleaned = re.sub(r"[，,；;、\s]+([。！？!?])", r"\1", cleaned)
    cleaned = re.sub(r"^[，,。；;、\s]+|[，,；;、\s]+$", "", cleaned)
    return cleaned.strip()


def _patientize_system_language(text):
    """Rewrite clinical/system shorthand into ordinary patient speech.

    The case facts can contain authoring labels such as NRS, risk prompts, or
    charting verbs like "诉". Those are useful internally but should never be
    spoken by the virtual patient.
    """
    cleaned = str(text or "")
    cleaned = re.sub(
        r"(?<![A-Za-z0-9_])NRS\s*(?:评分)?\s*[:：]?\s*(\d{1,2})(?:\s*/\s*10|\s*分)?",
        r"疼得大概有\1分",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:疼痛评分|疼痛分数|疼痛程度)\s*[:：]?\s*(\d{1,2})(?:\s*/\s*10|\s*分)?",
        r"疼得大概有\1分",
        cleaned,
    )
    cleaned = re.sub(r"(?:提示|考虑|存在|出现|属于)?[^，。；;、]{0,18}(?:休克|低氧|危重|分诊|循环|高危)[^，。；;、]{0,12}风险", "", cleaned)
    cleaned = re.sub(r"(?:提示|考虑|存在|出现|属于)[^，。；;、]{0,12}风险(?:升高|增加)?", "", cleaned)
    cleaned = re.sub(r"(?:规则|系统|评分|标准答案|病例)[^，。；;、]{0,18}(?:提示|判断|显示|记录)", "", cleaned)
    cleaned = re.sub(r"(?<!主)诉([一-龥]{1,12})(?=[，。；;、]|$)", r"我\1", cleaned)
    cleaned = re.sub(
        r"(?:患者|我)?由[^，。；;]{1,20}陪同(?:到|来|进入)?(?:分诊台|急诊|医院)[，,。；;]*",
        "",
        cleaned,
    )
    cleaned = re.sub(r"(?:能|可)完整回答[，,。；;]*", "", cleaned)
    replacements = [
        ("胸闷胸痛", "胸口又闷又痛"),
        ("面色稍苍白", "脸色好像有点发白"),
        ("面色苍白", "脸色好像有点发白"),
        ("额部冷汗", "出了冷汗"),
        ("神志清楚", "脑子还清楚"),
        ("意识清楚", "脑子还清楚"),
        ("患者", "我"),
    ]
    for old, new in replacements:
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"(，\s*){2,}", "，", cleaned)
    cleaned = re.sub(r"(有点担心[，,。；;、\s]*){2,}", "有点担心。", cleaned)
    cleaned = re.sub(r"(有点不舒服[，,。；;、\s]*){2,}", "有点不舒服。", cleaned)
    cleaned = re.sub(r"我现在主要就是我", "我", cleaned)
    cleaned = re.sub(r"我现在我", "我现在", cleaned)
    cleaned = re.sub(r"^[，,。；;、\s]+|[，,；;、\s]+$", "", cleaned)
    return cleaned.strip()


def _final_patient_cleanup(text):
    cleaned = _strip_structured_patient_labels(_humanize_case_text(text))
    cleaned = _strip_objective_vital_text(cleaned)
    cleaned = _patientize_system_language(cleaned)
    cleaned = _remove_contradictory_negative_prefix(cleaned)
    cleaned = _strip_structured_patient_labels(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return deduplicate_patient_speech(_normalize_reply_text(cleaned))


def _strip_patient_leading_prefix(text):
    cleaned = str(text or "").strip()
    stripped = re.sub(
        r"^(我)?(现在|目前|这会儿|此刻)\s*(主要就是|主要是|就是|感觉|觉得)?",
        "",
        cleaned,
    ).strip("，,。；;、 \t")
    return stripped or cleaned


def _patient_fragment(text):
    return _strip_patient_leading_prefix(_strip_sentence_end(_patientize_system_language(_strip_objective_vital_text(text))))


def _naturalize_fact_text(fact):
    text = _strip_sentence_end(_humanize_case_text(fact))
    text = _strip_structured_patient_labels(text)
    text = _strip_objective_vital_text(text)
    text = _patientize_system_language(text)
    text = _strip_patient_leading_prefix(text)
    text = text.strip("“”\"'")
    return text


def _is_negative_fact(text):
    return any(term in text for term in ("没有", "无", "否认", "不明显", "未见"))


def _question_has_any(text, terms):
    return any(term in str(text or "") for term in terms)


def _patientize_facts(facts, question="", case_data=None, record=None):
    cleaned = []
    seen = set()
    for fact in facts:
        text = _naturalize_fact_text(fact)
        if not text:
            continue
        key = re.sub(r"\s+", "", text)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)

    if not cleaned:
        return _subjective_reply(case_data or {}, record)

    q = str(question or "")
    first = cleaned[0]
    second = cleaned[1] if len(cleaned) > 1 else ""
    joined = "，".join(cleaned[:2])

    if _question_has_any(q, ("撞击", "撞到", "碰撞", "碰到", "撞伤", "外伤")) and "搬" in joined:
        return _normalize_reply_text(f"不是被东西撞到，我记得是{joined}。")

    if _question_has_any(q, ("搬东西", "搬重物", "搬箱子", "扭伤", "扭到")) and "搬" in joined:
        return _normalize_reply_text(f"对，就是{joined}。")

    if _question_has_any(q, (
        "什么情况下", "哪种情况下", "什么情形", "什么场景", "当时在做什么",
        "发作前在做什么", "什么时候容易发作", "什么活动后",
    )):
        return _normalize_reply_text(f"就是{joined}。")

    if "过敏" in q:
        return _normalize_reply_text(joined)

    if _question_has_any(q, (
        "药", "服用", "服药", "吃药", "在服", "用药", "药名",
    )):
        return _normalize_reply_text(joined)

    if _question_has_any(q, ("有没有", "有无", "是否", "是吗", "的吗", "吗")):
        if _is_negative_fact(joined):
            return _normalize_reply_text(f"没有，我目前能说清的就是{joined}。")
        return _normalize_reply_text(f"嗯，有的，{joined}。")

    if _question_has_any(q, ("多久", "多长时间")):
        return _normalize_reply_text(f"{first}，具体有多久我没看时间，只能说个大概。")

    if _question_has_any(q, ("什么时候", "几点", "开始", "起病")):
        return _normalize_reply_text(f"就是{first}，具体几点我没留意。")

    if _question_has_any(q, ("哪里", "哪个位置", "部位", "位置", "哪儿")):
        return _normalize_reply_text(f"主要就是{first}，我自己感觉这个地方最明显。")

    if _question_has_any(q, ("几分", "多少分", "厉害", "严重", "难受")):
        return _normalize_reply_text(f"现在感觉{joined}，挺不舒服的。")

    if second:
        return _normalize_reply_text(f"我现在主要就是{first}，另外{second}。")
    return _normalize_reply_text(f"我现在主要就是{first}，有点不舒服，也有点担心。")


def _current_patient_state(case_data, record=None):
    """Return the current dynamic patient state, falling back to T0/current case text."""
    record = record or {}
    timeline_state = record.get("timeline_state") or {}
    current_id = timeline_state.get("current_patient_state_id")
    current_minute = timeline_state.get("current_simulated_minute", 0)
    states = case_data.get("patient_states") or []
    by_id = None
    if current_id:
        for state in states:
            if state.get("state_id") == current_id:
                by_id = state
                break
    by_minute = None
    for state in sorted(states, key=lambda item: item.get("time_minute", 0)):
        if state.get("time_minute", 0) <= current_minute:
            by_minute = state
    if by_id and by_minute:
        if int(by_minute.get("time_minute") or 0) > int(by_id.get("time_minute") or 0):
            return by_minute
        return by_id
    return by_minute or by_id or {}


def _humanize_case_text(text):
    """Remove authoring phrases that sound like a rubric rather than a patient."""
    text = _clean_fact(text)
    if not text:
        return ""
    replacements = [
        ("患者说不清；女儿代述", "家属说"),
        ("患者说不清;女儿代述", "家属说"),
        ("患者说不清楚；女儿代述", "家属说"),
        ("患儿不能完整表达；母亲说", "妈妈说"),
        ("患儿不能完整表达;母亲说", "妈妈说"),
        ("患儿不能完整表达", "孩子现在说不太清"),
        ("患者说不清", "我现在说不太清"),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    text = re.sub(r"^(儿童|老年人|育龄女性|成人)\s*[，,。；;：:]*\s*", "", text)
    return text.replace("。。", "。").replace("，，", "，").strip()


def _patient_context_phrase(case_data, record=None):
    state = _current_patient_state(case_data, record)
    candidates = [
        state.get("symptom_description"),
        state.get("chief_complaint"),
        state.get("appearance"),
        (case_data.get("initial_exposure") or {}).get("chief_complaint"),
        (case_data.get("initial_exposure") or {}).get("opening_line"),
    ]
    for candidate in candidates:
        cleaned = _humanize_case_text(candidate)
        if cleaned:
            return _strip_sentence_end(cleaned)
    return "不太舒服"


def _subjective_reply(case_data, record=None):
    state = _current_patient_state(case_data, record)
    appearance = _humanize_case_text(state.get("appearance"))
    symptom = _humanize_case_text(state.get("symptom_description") or state.get("chief_complaint"))
    pain_score = state.get("pain_score")
    risk_signals = state.get("risk_signals") or []

    fragments = []
    if symptom:
        symptom_text = _patient_fragment(symptom)
        if symptom_text:
            fragments.append(symptom_text)
    if appearance and appearance not in symptom:
        appearance_text = _patient_fragment(appearance)
        if appearance_text:
            fragments.append(appearance_text)
    if pain_score not in (None, ""):
        fragments.append(f"疼痛大概有{pain_score}分")
    if risk_signals:
        risk_text = _patient_fragment("，".join(str(item) for item in risk_signals[:2]))
        if risk_text:
            fragments.append(risk_text)

    if not fragments:
        context = _patient_context_phrase(case_data, record)
        return f"我现在主要就是{context}，有点担心，想让你们帮我看看。"
    return "我现在" + "，".join(fragments[:3]) + "，有点难受，也有点担心。"


def _asks_current_state_detail(text):
    text = re.sub(r"\s+", "", str(text or ""))
    current_anchors = ("现在", "目前", "刚才", "此刻", "这会儿", "之前", "相比")
    historical_anchors = ("以前", "过去", "往常", "平时")
    historical_only = any(anchor in text for anchor in historical_anchors) and not any(
        anchor in text for anchor in current_anchors
    )
    wellbeing_phrases = (
        "你还好吗", "您还好吗", "现在还好吗", "目前还好吗", "还好吗", "还好么",
        "还好吧", "你怎么样", "您怎么样", "感觉如何", "现在感觉", "目前感觉",
        "感觉怎么样", "现在怎么样", "怎么样了", "好点了吗", "好些了吗",
        "舒服些了吗", "有没有好一点", "有没有好些", "情况怎么样", "情况如何",
        "现在情况", "目前情况", "症状怎么样", "还难受吗", "还疼吗", "还痛吗",
        "有没有缓一点", "有没有缓解", "有没有减轻",
    )
    if not historical_only and any(phrase in text for phrase in wellbeing_phrases):
        return True
    anchors = ("现在", "目前", "刚才", "还", "还能", "此刻", "这会儿", "之前", "相比")
    state_terms = (
        "头晕", "坐不住", "坐得住", "冷汗", "出汗", "面色", "苍白", "意识", "清醒",
        "嗜睡", "说话", "听懂", "抬手", "抽搐", "呕吐", "发绀", "呼吸", "GCS",
        "疼", "痛", "疼得", "难受", "加重", "变严重", "恶化", "怎么样", "变化", "好些",
        "新的不舒服", "新症状",
    )
    return not historical_only and any(anchor in text for anchor in anchors) and any(term in text for term in state_terms)


def _current_state_targeted_reply(case_data, record=None):
    state = _current_patient_state(case_data, record)
    if not state:
        return _subjective_reply(case_data, record)

    symptom = _humanize_case_text(state.get("symptom_description") or state.get("chief_complaint"))
    appearance = _humanize_case_text(state.get("appearance"))
    mental = _humanize_case_text(state.get("mental_status") or state.get("consciousness"))
    risk_signals = [_patient_fragment(_humanize_case_text(item)) for item in (state.get("risk_signals") or []) if item]
    pain_score = state.get("pain_score")

    fragments = []
    for item in (symptom, appearance, mental):
        cleaned = _patient_fragment(item)
        if cleaned and cleaned not in fragments:
            fragments.append(cleaned)
    for item in risk_signals[:2]:
        cleaned = _strip_sentence_end(item)
        if cleaned and cleaned not in fragments:
            fragments.append(cleaned)
    if pain_score not in (None, ""):
        fragments.append(f"疼痛大概{pain_score}分")

    if not fragments:
        return _subjective_reply(case_data, record)
    return _normalize_reply_text("我现在" + "，".join(fragments[:4]) + "，有点难受，也有点担心。")


def _finalize_reply(reply, case_data, record=None, question_type=""):
    """Last-mile cleanup: keep facts grounded while removing mechanical system prose."""
    cleaned = _final_patient_cleanup(reply)
    cleaned = _remove_contradictory_negative_prefix(cleaned)
    if _is_unsupported_musculoskeletal_fact(cleaned, case_data):
        current_message = (record or {}).get("_current_student_message", "")
        if question_type == "trigger_question" or _is_mechanical_trigger_question(current_message):
            cleaned = _natural_trigger_reply(case_data, (record or {}).get("disclosed_slots", []), current_message)
        elif _asks_current_state_detail(current_message) or question_type == "subjective_question":
            cleaned = _current_state_targeted_reply(case_data, record)
        else:
            cleaned = _patient_context_phrase(case_data, record)
        cleaned = _final_patient_cleanup(cleaned)
    mechanical_terms = ("病例信息中", "系统未提供", "无法回答", "您还是问医生吧", "还是问医生吧", "问得具体一点")
    if any(term in cleaned for term in mechanical_terms):
        current_message = (record or {}).get("_current_student_message", "")
        if _asks_current_state_detail(current_message):
            return _final_patient_cleanup(_current_state_targeted_reply(case_data, record))
        if question_type == "subjective_question":
            return _final_patient_cleanup(_subjective_reply(case_data, record))
        if question_type != "diagnostic_question":
            context = _patient_context_phrase(case_data, record)
            return _final_patient_cleanup(f"这个我一下说不太准，我现在主要就是{context}，有点担心。")
    if question_type != "diagnostic_question":
        cleaned = cleaned.replace("您还是问医生吧。", "").replace("还是问医生吧。", "")
    return _final_patient_cleanup(cleaned)


def _remove_contradictory_negative_prefix(text):
    """Avoid replies like '没有，我有高血压' when a positive fact is present."""
    cleaned = str(text or "").strip()
    # Mask explicit negative clauses before looking for positive history. The
    # character "有" inside "没有" must never be treated as a positive fact.
    positive_scan = re.sub(
        r"(?:没有|没得过|未患|无|否认).{0,18}(?:高血压|糖尿病|冠心病|心脏病|房颤|脑卒中|中风|哮喘|肾病)",
        "",
        cleaned,
    )
    positive_history = re.search(
        r"(有|以前有|既往有|诊断过|一直|平时).{0,12}(高血压|糖尿病|冠心病|心脏病|房颤|脑卒中|中风|哮喘|肾病)",
        positive_scan,
    )
    if positive_history:
        cleaned = re.sub(r"^(没有啊?|无[，,。；;\s]*)(我目前能说清的就是|我能说清的就是)?", "", cleaned).strip()
    return cleaned


def _fact_polarity_conflicts(reply, facts):
    """Detect high-impact yes/no inversions introduced during naturalization."""
    conflicts = []
    for concept in ("高血压", "糖尿病", "冠心病", "心脏病", "手术"):
        expected = _concept_polarity(" ".join(str(item) for item in facts or []), concept)
        actual = _concept_polarity(reply, concept)
        if expected and actual and expected != actual:
            conflicts.append(concept)
    return conflicts


COMPOUND_HISTORY_CONCEPTS = {
    "心脏病": ("心脏病", "冠心病", "心梗", "心肌梗死", "心脏"),
    "高血压": ("高血压", "血压高"),
    "糖尿病": ("糖尿病", "血糖高"),
    "吸烟": ("抽烟", "吸烟", "烟瘾"),
    "饮酒": ("喝酒", "饮酒"),
    "手术史": ("手术", "开刀"),
}


def _asked_compound_history_concepts(question):
    question_text = str(question or "")
    return [
        name for name, aliases in COMPOUND_HISTORY_CONCEPTS.items()
        if any(alias in question_text for alias in aliases)
    ]


def _compound_history_reply_gaps(question, reply):
    """Find unanswered items in a multi-part risk-history question.

    A vague opening such as “有的” is unsafe when the nurse asked about four
    different risk factors. Missing case facts must be expressed as uncertain,
    not silently skipped or invented.
    """
    question_text = str(question or "")
    reply_text = str(reply or "")
    asked = _asked_compound_history_concepts(question_text)
    if len(asked) < 2:
        return []
    # “这两种都有/都没有”在只问两个项目时指代清楚，不应被机械地
    # 判为遗漏并让已经成功的 LLM 回答变成 503。
    if len(asked) == 2 and re.search(
        r"(?:这|那)?(?:两|2)(?:种|个|项|样)(?:病|情况)?[^，,。；;！？!?]{0,10}都",
        reply_text,
    ):
        return []
    gaps = []
    for name in asked:
        aliases = COMPOUND_HISTORY_CONCEPTS[name]
        if not any(alias in reply_text for alias in aliases):
            gaps.append(name)
    return gaps


def _facts_for_compound_history_question(case_data, question):
    """Collect all disclosed-safe slot facts needed by a multi-part history question."""
    asked = _asked_compound_history_concepts(question)
    if len(asked) < 2:
        return []
    facts = []
    seen = set()
    slots = (case_data.get("dialogue_state_machine") or {}).get("slots") or []
    for slot in slots:
        validated = _validated_slot_facts(slot, case_data)
        searchable = " ".join([
            str(slot.get("label") or ""),
            *[str(item) for item in validated],
        ])
        if not any(
            alias in searchable
            for name in asked
            for alias in COMPOUND_HISTORY_CONCEPTS[name]
        ):
            continue
        for fact in validated:
            text = _naturalize_fact_text(fact)
            key = re.sub(r"\s+", "", text)
            if text and key not in seen:
                seen.add(key)
                facts.append(text)
    return facts


def _relevant_history_clauses(facts, concept):
    aliases = COMPOUND_HISTORY_CONCEPTS.get(concept, ())
    clauses = []
    seen = set()
    for fact in facts or []:
        for clause in re.split(r"[；;。]", str(fact or "")):
            cleaned = _strip_sentence_end(clause)
            if not cleaned or not any(alias in cleaned for alias in aliases):
                continue
            key = re.sub(r"\s+", "", cleaned)
            if key not in seen:
                seen.add(key)
                clauses.append(cleaned)
    return clauses


def _grounded_compound_history_reply(question, facts, preferred_reply=""):
    """Complete a reviewed LLM answer without inventing missing history facts.

    The LLM has already been called. This last-mile guard only appends exact case
    clauses or an explicit patient uncertainty for fields absent from the case.
    """
    asked = _asked_compound_history_concepts(question)
    if len(asked) < 2:
        return _normalize_reply_text(preferred_reply)

    preferred = _normalize_reply_text(preferred_reply)
    gaps = _compound_history_reply_gaps(question, preferred)
    if not gaps and not _fact_polarity_conflicts(preferred, facts):
        return preferred

    parts = []
    seen = set()
    for concept in asked:
        clauses = _relevant_history_clauses(facts, concept)
        if clauses:
            clause = clauses[0]
        else:
            clause = f"{concept}这方面我以前没特别查过，不太确定"
        key = re.sub(r"\s+", "", clause)
        if key not in seen:
            seen.add(key)
            parts.append(clause)
    return _normalize_reply_text("护士，" + "；".join(parts))


def _unsupported_history_assertions(question, reply, facts):
    """Return history concepts asserted despite having no case fact support."""
    question_text = str(question or "")
    reply_text = str(reply or "")
    fact_text = " ".join(str(item) for item in facts or [])
    uncertainty_terms = (
        "不太确定", "不确定", "不清楚", "不知道", "说不清楚", "说不太清楚", "没特别查过",
        "没有特别查过", "没专门查过", "没有专门查过", "记不清", "不太了解",
    )
    unsupported = []
    for name, aliases in COMPOUND_HISTORY_CONCEPTS.items():
        if not any(alias in question_text for alias in aliases):
            continue
        if any(alias in fact_text for alias in aliases):
            continue
        positions = [reply_text.find(alias) for alias in aliases if alias in reply_text]
        if not positions:
            continue
        position = min(pos for pos in positions if pos >= 0)
        clause_start = max(
            [reply_text.rfind(mark, 0, position) for mark in "，,。；;！？!?"],
            default=-1,
        ) + 1
        clause_ends = [reply_text.find(mark, position) for mark in "，,。；;！？!?" if reply_text.find(mark, position) >= 0]
        clause_end = min(clause_ends) if clause_ends else len(reply_text)
        clause = reply_text[clause_start:clause_end]
        if not any(term in clause for term in uncertainty_terms):
            unsupported.append(name)
    return unsupported


def _concept_polarity(text, concept):
    text = str(text or "")
    position = text.find(concept)
    if position < 0:
        return None
    escaped = re.escape(concept)
    unknown_before = re.search(
        rf"(?:不太确定|不确定|不清楚|不知道|没(?:有)?(?:专门|特别)?查过|未(?:专门|特别)?查过)[^，,。；;！？!?]{{0,16}}{escaped}",
        text,
    )
    unknown_after = re.search(
        rf"{escaped}[^，,。；;！？!?]{{0,16}}(?:不太确定|不确定|不清楚|不知道|没(?:有)?(?:专门|特别)?查过|未(?:专门|特别)?查过)",
        text,
    )
    if unknown_before or unknown_after:
        return "unknown"
    negative_before = re.search(
        rf"(?:没有|无|否认|未患|没得过|没查出)[^，,。；;！？!?]{{0,16}}{escaped}",
        text,
    )
    negative_after = re.search(
        rf"{escaped}(?:[、和以及或/\s]|我|都|也|这些|相关|什么)*[^，,。；;！？!?]{{0,8}}(?:没有|无|否认|未患|没得过|没查出)",
        text,
    )
    if negative_before or negative_after:
        return "negative"
    if concept == "手术":
        if re.search(r"(?:做过|开过刀).{0,12}手术|手术.{0,12}(?:做过|开过刀)", text):
            return "positive"
    return "positive"


def _strip_sentence_end(text):
    return re.sub(r"[。！？.!?；;，,、\s]+$", "", _clean_fact(text))


def _combine_slot_facts(slots, question="", case_data=None, record=None):
    """把命中的病例事实合成患者回答；不使用占位事实，不重复同一句。"""
    facts = []
    seen = set()
    for slot in slots[:3]:
        fact = _first_fact(slot, case_data)
        if _is_non_informative_fact(fact):
            continue
        key = re.sub(r"\s+", "", fact)
        if key in seen:
            continue
        seen.add(key)
        facts.append(fact)
    if not facts:
        return "这个我说不太清楚。"
    return _patientize_facts(facts, question, case_data, record)
    sentences = []
    for fact in facts:
        if fact.endswith(("。", "！", "？", "…", ".", "!", "?")):
            sentences.append(fact)
        else:
            sentences.append(f"{fact}。")
    return _normalize_reply_text("".join(sentences))


def _all_text_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _all_text_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _all_text_values(item)


def _find_trigger_fact(case_data):
    """Find an explicit trigger/inducement fact without inventing one."""
    state_machine = case_data.get("dialogue_state_machine", {}) or {}
    slots = state_machine.get("slots", []) or []
    trigger_slot_words = (
        "诱因", "原因", "饭后", "进食", "吃东西", "运动", "搬重物",
        "接触", "油腻", "外伤", "诱发"
    )
    negative_words = ("无明显诱因", "没有明显诱因", "无诱因", "未见明显诱因")

    for slot in slots:
        searchable = " ".join([
            str(slot.get("slot_id", "")),
            str(slot.get("label", "")),
            " ".join(slot.get("canonical_intents", []) or []),
            " ".join(slot.get("keywords", []) or []),
        ])
        facts = [
            _clean_fact(f)
            for f in _validated_slot_facts(slot, case_data)
            if _clean_fact(f) and not _is_non_informative_fact(f)
        ]
        if not facts:
            continue
        combined = searchable + " " + " ".join(facts)
        if any(word in combined for word in negative_words):
            return facts[0]
        if any(word in searchable for word in trigger_slot_words):
            return facts[0]

    for text in _all_text_values(case_data):
        cleaned = _clean_fact(text)
        if not cleaned or len(cleaned) > 120:
            continue
        if any(word in cleaned for word in negative_words):
            return cleaned
        if "诱因" in cleaned and any(word in cleaned for word in trigger_slot_words):
            return cleaned
    return ""


def _get_onset_hint(case_data, disclosed=None):
    disclosed = set(disclosed or [])
    state_machine = case_data.get("dialogue_state_machine", {}) or {}
    for slot in state_machine.get("slots", []) or []:
        sid = slot.get("slot_id")
        if sid in disclosed:
            continue
        searchable = " ".join([
            str(sid or ""),
            str(slot.get("label", "")),
            " ".join(slot.get("canonical_intents", []) or []),
        ])
        if any(word in searchable for word in ["onset", "起病", "开始", "时间"]):
            fact = _first_fact(slot, case_data)
            if fact and not _is_placeholder_fact(fact):
                return fact
    initial = case_data.get("initial_exposure", {}) or {}
    return _clean_fact(initial.get("chief_complaint")) or _clean_fact(initial.get("opening_line"))


def _natural_trigger_reply(case_data, disclosed=None, question=""):
    if any(word in str(question or "") for word in ["为什么现在才来", "为什么才来", "现在才来医院", "才来医院"]):
        onset = _get_onset_hint(case_data, disclosed)
        if onset:
            return _normalize_reply_text(f"一开始我想着先忍一忍，后来越来越不舒服才赶紧来医院。{onset}")
        return "一开始我想着先忍一忍，后来越来越不舒服才赶紧来医院。"

    fact = _find_trigger_fact(case_data)
    if fact:
        if any(word in fact for word in ["无明显诱因", "没有明显诱因", "无诱因", "未见明显诱因"]):
            return "我也不知道什么原因，就是突然开始不舒服的，好像没有特别明显的诱因。"
        if any(word in str(question or "") for word in [
            "什么情况下", "哪种情况下", "什么情形", "什么场景", "当时在做什么",
            "发作前在做什么", "什么时候容易发作", "什么活动后",
        ]):
            return _normalize_reply_text(f"就是{_strip_sentence_end(fact)}。")
        return f"{fact} 具体是不是这个引起的，我也不确定。"

    onset = _get_onset_hint(case_data, disclosed)
    if onset:
        return _normalize_reply_text(f"我也说不清楚是什么原因，只知道{_strip_sentence_end(onset)}，之前没有特别注意到什么明显诱因。")
    return "我也说不清楚是什么原因，好像没有特别明显的诱因。"


def _is_mechanical_trigger_question(question):
    text = str(question or "")
    terms = ("撞击", "撞到", "碰撞", "碰到", "撞伤", "外伤", "搬东西", "搬重物", "扭伤", "扭到")
    return any(term in text for term in terms)


def _mechanical_trigger_reply(case_data, question):
    text = str(question or "")
    fact = _find_trigger_fact(case_data) or _get_onset_hint(case_data)
    fact_text = _strip_sentence_end(_humanize_case_text(fact))
    if not fact_text:
        return "我不太确定具体诱因，只知道当时开始不舒服了。"

    collision_terms = ("撞击", "撞到", "碰撞", "碰到", "撞伤", "外伤")
    lifting_terms = ("搬东西", "搬重物", "搬箱子", "搬")
    fact_has_lifting = any(term in fact_text for term in lifting_terms)
    fact_has_collision = any(term in fact_text for term in collision_terms)

    if any(term in text for term in collision_terms) and fact_has_lifting and not fact_has_collision:
        return _normalize_reply_text(f"不是被东西撞到，我记得是{fact_text}。")
    if any(term in text for term in lifting_terms) and fact_has_lifting:
        return _normalize_reply_text(f"对，是{fact_text}。")
    return _normalize_reply_text(f"我记得主要是{fact_text}。")


def _slots_by_ids(case_data, slot_ids):
    all_slots = (case_data.get("dialogue_state_machine") or {}).get("slots", []) or []
    by_id = {slot.get("slot_id"): slot for slot in all_slots}
    return [by_id[sid] for sid in (slot_ids or []) if sid in by_id]


def _facts_for_slots(case_data, slot_ids):
    slots = _slots_by_ids(case_data, slot_ids or [])
    facts = []
    seen = set()
    for slot in slots:
        label = slot.get("label") or slot.get("slot_id") or "病例事实"
        for fact in _validated_slot_facts(slot, case_data):
            text = _naturalize_fact_text(fact)
            if not text or _is_non_informative_fact(text):
                continue
            key = re.sub(r"\s+", "", f"{label}:{text}")
            if key in seen:
                continue
            seen.add(key)
            facts.append(text)
    return [_strip_structured_patient_labels(item) for item in facts if _strip_structured_patient_labels(item)]


def _current_state_facts(case_data, record=None):
    state = _current_patient_state(case_data, record)
    initial = case_data.get("initial_exposure") or {}
    candidates = [
        ("当前主诉", state.get("chief_complaint")),
        ("当前症状", state.get("symptom_description")),
        ("当前外观", state.get("appearance")),
        ("意识状态", state.get("mental_status") or state.get("consciousness")),
    ]
    facts = []
    seen = set()
    for _label, value in candidates:
        text = _naturalize_fact_text(value)
        if not text:
            continue
        key = re.sub(r"\s+", "", text)
        if key in seen:
            continue
        seen.add(key)
        facts.append(text)
    for signal in (state.get("risk_signals") or [])[:3]:
        text = _naturalize_fact_text(signal)
        if text:
            facts.append(text)
    if state.get("pain_score") not in (None, ""):
        facts.append(f"疼痛大概{state.get('pain_score')}分")
    if not facts:
        initial_text = _naturalize_fact_text(initial.get("chief_complaint") or initial.get("opening_line"))
        if initial_text:
            facts.append(initial_text)
    return [_strip_structured_patient_labels(item) for item in facts if _strip_structured_patient_labels(item)]


def _allowed_fact_pack(case_data, record, dialog_result, student_message=""):
    slot_facts = _facts_for_slots(case_data, dialog_result.get("matched_slots") or [])
    compound_history_facts = _facts_for_compound_history_question(case_data, student_message)
    direct_slot = _direct_slot_for_question(
        student_message,
        (case_data.get("dialogue_state_machine") or {}).get("slots", []) or [],
        case_data,
    )
    direct_facts = _validated_slot_facts(direct_slot, case_data) if direct_slot else []
    draft = _naturalize_fact_text(dialog_result.get("content"))
    if _asks_current_state_detail(student_message):
        facts = _current_state_facts(case_data, record)
    elif slot_facts or compound_history_facts:
        facts = [*slot_facts, *compound_history_facts]
    elif direct_facts:
        facts = direct_facts
    elif draft:
        facts = [draft]
    else:
        facts = _current_state_facts(case_data, record)
    seen = set()
    unique = []
    for item in facts:
        key = re.sub(r"\s+", "", item)
        if key and key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _question_focus(student_message, question_type=""):
    text = str(student_message or "")
    if _asks_current_state_detail(text):
        return "current_state"
    if "过敏" in text:
        return "allergy"
    if any(term in text for term in (
        "吃什么药", "吃的什么药", "用什么药", "服什么药", "服用什么药",
        "目前在吃", "现在在吃", "正在吃药", "正在服药", "正在服用",
        "平时吃药", "平时用药", "长期服药", "药名", "用药情况", "药物",
    )):
        return "medication"
    if any(term in text for term in (
        "什么情况下", "哪种情况下", "什么情形", "什么场景", "当时在做什么",
        "发作前在做什么", "怎么会出现", "什么时候容易发作", "什么活动后",
    )) or question_type == "trigger_question":
        return "trigger"
    if any(term in text for term in ("多久", "多长时间", "持续多长", "持续多久")):
        return "duration"
    if any(term in text for term in ("哪里", "哪儿", "哪个部位", "什么部位", "哪个位置", "具体位置")):
        return "location"
    if any(term in text for term in ("什么时候", "何时", "几点", "开始", "起病")):
        return "onset"
    if any(term in text for term in (
        "怎么疼", "怎样疼", "什么性质", "疼痛性质", "疼痛性状", "什么性状",
        "哪种疼法", "什么疼法", "什么感觉", "压榨", "刺痛", "胀痛",
    )):
        return "quality"
    if any(term in text for term in ("几分", "多少分", "多严重", "多厉害", "疼得厉害")):
        return "severity"
    return "general"


QUESTION_FOCUS_INSTRUCTIONS = {
    "current_state": "先直接说此刻与上一阶段相比有什么变化，只谈当前时间节点，不复述初始发作经过。",
    "trigger": "直接回答发作时正在做什么、明确诱因或加重/缓解场景；不要只重复哪里疼、怎么疼。",
    "duration": "直接回答从何时开始、到现在大约持续多久；不要重新复述疼痛部位和性质。如果病例只写“刚才/一阵”，必须保持模糊，严禁自行换算成几分钟或几小时。",
    "location": "先直接指出不适部位；最多补充一个与该部位紧密相关的感觉，不复述完整起病经过。",
    "onset": "直接回答何时开始或当时的时间线索，不复述整段主诉。",
    "quality": "直接用普通人的话描述不适性质，不重复无关病史。",
    "severity": "直接回答程度或病例已有评分，不额外重复整段主诉。",
    "medication": "直接回答目前或平时是否用药、药物类别及是否记得药名；不得转回主诉或重复疼痛经过。",
    "allergy": "直接回答病例已有的过敏情况；不清楚时自然说明不确定，不得转回主诉。",
    "general": "先正面回答护士当前这一个问题，再按需要补充一个紧密相关的病例事实。",
}


def _recent_student_questions(record, limit=3):
    questions = []
    for message in (record or {}).get("messages", []) or []:
        if message.get("role") == "student" and str(message.get("content") or "").strip():
            questions.append(str(message.get("content")).strip())
    return questions[-limit:]


def _normalized_reply_for_comparison(value):
    text = re.sub(r"[\s，,。！？!?；;：:“”\"'（）()]+", "", str(value or ""))
    return re.sub(r"^(?:护士|您|嗯|呃|啊)+", "", text)


def _repeats_recent_patient_reply(reply, record):
    current = _normalized_reply_for_comparison(reply)
    if len(current) < 8:
        return False
    for message in reversed((record or {}).get("messages", []) or []):
        if message.get("role") != "patient":
            continue
        previous = _normalized_reply_for_comparison(message.get("content"))
        if len(previous) < 8:
            continue
        if current == previous:
            return True
        shorter, longer = sorted((current, previous), key=len)
        if len(shorter) >= 12 and shorter in longer and len(shorter) / max(len(longer), 1) >= 0.82:
            return True
    return False


def _answer_focus_gaps(student_message, reply, facts, question_type=""):
    """Return only high-confidence cases where an answer missed the asked dimension."""
    focus = _question_focus(student_message, question_type)
    answer = str(reply or "")
    fact_text = " ".join(str(item or "") for item in (facts or []))
    gaps = []

    if focus == "trigger":
        trigger_groups = (
            ("活动/用力场景", ("上楼", "爬楼", "楼梯", "活动", "走快", "快走", "运动", "使劲", "用力", "劳累")),
            ("进食场景", ("饭后", "吃完", "进食", "吃东西", "油腻")),
            ("外伤场景", ("撞", "碰", "摔", "跌", "扭", "搬重物", "搬东西", "受伤", "外伤")),
            ("体位/动作场景", ("翻身", "弯腰", "起身", "躺下", "站起", "深呼吸", "咳嗽")),
            ("无明显诱因", ("无明显诱因", "没有明显诱因", "没什么明显原因", "突然", "说不清原因", "不清楚原因")),
        )
        supported = [aliases for _, aliases in trigger_groups if any(term in fact_text for term in aliases)]
        if supported and not any(any(term in answer for term in aliases) for aliases in supported):
            gaps.append("发作场景或诱因")

    if focus in {"duration", "onset"}:
        time_groups = (
            ("活动时点", ("上楼", "爬楼", "楼梯", "活动时", "用力时", "运动时")),
            ("进食时点", ("饭后", "吃完", "进食后", "吃东西后")),
            ("明确时长", ("分钟", "小时", "半天", "一天", "两天", "几天", "一周", "一个月")),
            ("日内时点", ("刚才", "刚刚", "今天", "上午", "中午", "下午", "晚上", "夜里", "昨晚", "那会儿")),
        )
        supported = [aliases for _, aliases in time_groups if any(term in fact_text for term in aliases)]
        if supported and not any(any(term in answer for term in aliases) for aliases in supported):
            gaps.append("起病时点或持续时间")

    if focus == "location":
        location_groups = (
            ("胸部", ("胸口", "胸骨", "胸前", "心口", "胸部")),
            ("腹部", ("腹", "肚子", "上腹", "下腹", "肚脐")),
            ("头颈", ("头", "颈", "脖子")),
            ("腰背", ("腰", "背", "肩胛")),
            ("四肢", ("手臂", "胳膊", "肩", "腿", "大腿", "小腿", "脚")),
        )
        supported = [aliases for _, aliases in location_groups if any(term in fact_text for term in aliases)]
        if supported and not any(any(term in answer for term in aliases) for aliases in supported):
            gaps.append("不适部位")

    if focus == "quality":
        quality_groups = (
            ("压迫或闷痛", ("压着", "压迫", "压榨", "闷痛", "闷闷", "发闷", "紧缩", "憋闷")),
            ("刺痛", ("刺痛", "针扎", "扎着", "锐痛")),
            ("胀痛", ("胀痛", "发胀", "胀着")),
            ("绞痛", ("绞痛", "绞着", "拧着", "阵发")),
            ("灼痛", ("烧灼", "灼痛", "火烧")),
            ("隐痛", ("隐痛", "隐隐", "钝痛", "酸痛")),
        )
        supported = [aliases for _, aliases in quality_groups if any(term in fact_text for term in aliases)]
        if supported and not any(any(term in answer for term in aliases) for aliases in supported):
            gaps.append("疼痛性质")

    if focus == "medication":
        medication_groups = (
            ("降压药", ("降压", "血压药")),
            ("降糖药", ("降糖", "糖尿病药", "胰岛素")),
            ("抗凝药", ("抗凝", "华法林", "利伐沙班", "达比加群")),
            ("抗血小板药", ("抗血小板", "阿司匹林", "氯吡格雷")),
            ("止痛药", ("止痛", "镇痛")),
            ("退热药", ("退烧", "退热")),
            ("抗感染药", ("抗生素", "消炎药", "抗感染")),
            ("激素", ("激素",)),
        )
        supported_groups = [
            (label, aliases) for label, aliases in medication_groups
            if any(term in fact_text for term in aliases)
        ]
        missing_groups = [
            label for label, aliases in supported_groups
            if not any(term in answer for term in aliases)
        ]
        if missing_groups:
            gaps.append("用药类别：" + "、".join(missing_groups))
        elif not any(term in answer for term in (
            "药", "服用", "服药", "降压", "降糖", "胰岛素", "阿司匹林",
            "抗凝", "抗血小板", "记不清", "想不起来", "不清楚",
        )):
            gaps.append("当前用药情况")

    if focus == "allergy" and not any(term in answer for term in ("过敏", "敏感", "不清楚", "没注意", "记不清")):
        gaps.append("过敏情况")

    return gaps


_DURATION_ASSERTION_RE = re.compile(
    r"(?P<number>\d+(?:\.\d+)?|半|[零〇一二两三四五六七八九十百]+)"
    r"(?:来|多|左右)?(?:个)?(?P<unit>分钟|小时|天|周|个月|月|年)"
)


def _chinese_number_value(value):
    text = str(value or "")
    if text == "半":
        return 0.5
    try:
        return float(text)
    except ValueError:
        pass
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if "百" in text:
        left, _, right = text.partition("百")
        hundreds = digits.get(left, 1) * 100
        return hundreds + (_chinese_number_value(right) if right else 0)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = digits.get(left, 1) * 10
        return tens + digits.get(right, 0)
    if text and all(char in digits for char in text):
        return float("".join(str(digits[char]) for char in text))
    return None


def _duration_values(text):
    unit_minutes = {
        "分钟": 1,
        "小时": 60,
        "天": 1440,
        "周": 10080,
        "月": 43200,
        "个月": 43200,
        "年": 525600,
    }
    values = []
    for match in _DURATION_ASSERTION_RE.finditer(str(text or "")):
        number = _chinese_number_value(match.group("number"))
        if number is None:
            continue
        values.append((match.group(0), number * unit_minutes[match.group("unit")]))
    return values


def _unsupported_duration_assertions(reply, facts):
    """Reject precise durations inferred from vague case wording."""
    reply_values = _duration_values(reply)
    if not reply_values:
        return []
    fact_values = [value for _, value in _duration_values(" ".join(str(item or "") for item in (facts or [])))]
    return [
        token for token, value in reply_values
        if not any(abs(value - allowed) < 0.001 for allowed in fact_values)
    ]


async def require_llm_patient_reply(case_data, record, student_message, dialog_result):
    """Force the final patient-facing answer through the LLM API.

    Rule code only decides the allowed fact boundary. The returned content must
    be generated by the API so the virtual patient sounds like a person while
    keeping triage-critical facts grounded in the case.
    """
    current_state_question = _asks_current_state_detail(student_message)
    facts = _allowed_fact_pack(case_data, record or {}, dialog_result or {}, student_message)
    fact_pack = "\n".join(f"- {item}" for item in facts) or "- 暂无可新增披露的病例事实"
    draft_source = (
        _current_state_targeted_reply(case_data, record or {})
        if current_state_question
        else (dialog_result or {}).get("content")
    )
    draft = _naturalize_fact_text(draft_source)
    question_type = (dialog_result or {}).get("question_type") or classifyQuestionType(student_message)
    if current_state_question:
        question_type = "subjective_question"
    question_focus = _question_focus(student_message, question_type)
    focus_instruction = QUESTION_FOCUS_INSTRUCTIONS[question_focus]
    recent_questions = _recent_student_questions(record or {})
    recent_question_text = "；".join(recent_questions) if recent_questions else "无"
    mode = (record or {}).get("mode", "practice")
    current_minute = int(((record or {}).get("timeline_state") or {}).get("current_simulated_minute") or 0)
    temporal_instruction = (
        f"当前模拟时间为T{current_minute}。护士询问的是患者此刻状态，只能使用当前时间节点事实；"
        "不得回到初始诱因、初始缓解方式或先前阶段的固定回答。"
        if current_state_question
        else "按护士实际问题选择相关病例事实回答。"
    )

    system_prompt = """你是急诊预检分诊训练系统中的真实患者或家属。
你的任务不是判断分诊，也不是给医学建议，而是用普通患者口吻回答护士问题。

硬性边界：
1. 关键医学事实只能来自【允许披露的病例事实】和【规则草稿】。
2. 不得新增诊断、治疗、检查结果、生命体征、分诊等级、就诊区域或病例没有的高危信息。
3. 必须把有助于护士预检分诊判断的核心信息说出来，例如起病时间、部位、诱因、伴随症状、否认项、疼痛程度、当前变化等。
4. 允许自然表达：可以使用“嗯”“大概”“我记得”“好像”“有点担心”“就是挺难受的”等语气和情绪。
5. 禁止说“病例信息中”“系统未提供”“根据资料”“无法回答”“你还是问医生吧”“请问具体一点”。
6. 如果护士问诊断，患者不能下诊断，只能说自己不知道，需要医护帮忙看看。
7. 可以偶尔称呼对方为“护士”或“您”，但不要每句话都以称呼开头；连续问答通常直接回答。不要称呼“医生”。
8. 同一个症状、疼痛分数或情绪只说一次，不要用同义短句重复凑字数。
9. 病例事实中的否定词必须原样保持："没有/否认/未见"不得改成"有"，"做过手术"不得改成"没做过"，反之亦然。
10. 如果护士一次询问多个疾病或危险因素，必须逐项清楚回应；不能用“有的/没有”笼统代替整组回答。病例没有明确说明的项目只能自然表达“不太确定/没特别查过”，不得擅自肯定或否定。
11. 时间轴病例中，若护士询问“现在怎样、还好吗、有没有好点”等当前状态，只能回答当前时间节点；不得重复初始阶段的诱因、缓解方式或旧症状模板。
12. 必须先正面回答护士当前问的维度，不得用重复主诉代替持续时间、部位、诱因或当前变化。
13. 不要重复此前已经回答过的整句话，除非当前问题确实需要引用其中一个短事实。
14. 病例只提供模糊时间时必须保持模糊，不得把“刚才/一阵/一会儿”自行换算成具体分钟、小时、天数或年数。
15. 输出 1-2 句，只输出患者/家属说的话。"""

    user_prompt = f"""护士问题：
{student_message}

问题类型：{question_type}
本题回答焦点：{question_focus}
回答要求：{focus_instruction}
此前护士已经问过：{recent_question_text}
训练模式：{mode}
时间节点要求：{temporal_instruction}

允许披露的病例事实：
{fact_pack}

规则草稿：
{draft or "患者不确定，但仍需围绕当前不适自然回答。"}

请基于上述事实，先直接回答本题焦点，再生成一句或两句拟人化患者回答；不要重复此前问答。"""

    content = await call_llm(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        temperature=0.72,
        max_tokens=180,
        timeout=20,
        max_retries=1,
        purpose="triage_patient_required",
        log_meta={
            "case_id": case_data.get("case_id") or case_data.get("id") or case_data.get("external_id"),
            "record_id": (record or {}).get("id"),
            "base_reply_mode": (dialog_result or {}).get("reply_mode"),
            "question_type": question_type,
        },
    )
    sanitized, violations = sanitize_triage_reply(content)
    pre_guard_focus_gaps = _answer_focus_gaps(student_message, sanitized, facts, question_type)
    pre_guard_repetition = _repeats_recent_patient_reply(sanitized, record or {})
    fact_violations = []
    try:
        from services.triage_llm_patient import _guard_against_unsupported_medical_facts
        sanitized, fact_violations = _guard_against_unsupported_medical_facts(
            sanitized,
            facts,
            student_message,
        )
        violations.extend(fact_violations)
    except Exception:
        pass
    polarity_conflicts = _fact_polarity_conflicts(sanitized, facts)
    compound_gaps = _compound_history_reply_gaps(student_message, sanitized)
    unsupported_assertions = _unsupported_history_assertions(student_message, sanitized, facts)
    focus_gaps = _unique_list([
        *pre_guard_focus_gaps,
        *_answer_focus_gaps(student_message, sanitized, facts, question_type),
    ])
    repeated_reply = pre_guard_repetition or _repeats_recent_patient_reply(sanitized, record or {})
    unsupported_durations = _unsupported_duration_assertions(sanitized, facts)
    if (
        polarity_conflicts or compound_gaps or unsupported_assertions
        or focus_gaps or repeated_reply or unsupported_durations or fact_violations
    ):
        if polarity_conflicts:
            violations.append("FACT_POLARITY_CONFLICT:" + ",".join(polarity_conflicts))
        if compound_gaps:
            violations.append("COMPOUND_HISTORY_OMISSION:" + ",".join(compound_gaps))
        if unsupported_assertions:
            violations.append("UNSUPPORTED_HISTORY_ASSERTION:" + ",".join(unsupported_assertions))
        if focus_gaps:
            violations.append("ANSWER_FOCUS_OMISSION:" + ",".join(focus_gaps))
        if repeated_reply:
            violations.append("RECENT_REPLY_REPETITION")
        if unsupported_durations:
            violations.append("UNSUPPORTED_DURATION_ASSERTION:" + ",".join(unsupported_durations))
        unsupported_items = [
            name for name, aliases in COMPOUND_HISTORY_CONCEPTS.items()
            if any(alias in student_message for alias in aliases)
            and not any(alias in " ".join(str(item) for item in facts) for alias in aliases)
        ]
        repair_prompt = f"""上一版患者回答存在病例事实关系错误或遗漏了护士同一句中询问的项目，请重写。

护士问题：{student_message}
允许披露的病例事实：
{fact_pack}
上一版错误回答：{sanitized}
有/无关系冲突：{'、'.join(polarity_conflicts) or '无'}
尚未明确回应的项目：{'、'.join(compound_gaps) or '无'}
病例没有提供、只能表达“不确定”的项目：{'、'.join(unsupported_items) or '无'}
上一版擅自肯定或否定的未知项目：{'、'.join(unsupported_assertions) or '无'}
上一版出现的病例外医学事实：{'、'.join(fact_violations) or '无'}
本题必须直接回答但上一版遗漏的焦点：{'、'.join(focus_gaps) or '无'}
是否与此前患者回答高度重复：{'是' if repeated_reply else '否'}
病例没有提供却被具体化的时长：{'、'.join(unsupported_durations) or '无'}
本题回答要求：{focus_instruction}

必须保留病例原有的“没有/否认/做过”等肯定或否定关系。对上面列出的未知项目，只能用患者口吻明确说“不太确定”“不清楚”或“以前没特别查过”；严禁说“有/没有、抽/不抽、喝/不喝”。先正面回应本题焦点，不重复此前整句回答；只输出1-2句自然的患者回答。"""
        repaired = await call_llm(
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": repair_prompt}],
            temperature=0.35,
            max_tokens=180,
            timeout=20,
            max_retries=1,
            purpose="triage_patient_fact_repair",
            log_meta={
                "case_id": case_data.get("case_id") or case_data.get("id") or case_data.get("external_id"),
                "record_id": (record or {}).get("id"),
                "conflicts": polarity_conflicts,
                "omissions": compound_gaps,
                "unsupported_assertions": unsupported_assertions,
                "fact_violations": fact_violations,
                "focus_gaps": focus_gaps,
                "repeated_reply": repeated_reply,
                "unsupported_durations": unsupported_durations,
            },
        )
        repaired, repair_violations = sanitize_triage_reply(repaired)
        violations.extend(repair_violations)
        repaired_fact_violations = []
        try:
            repaired, repaired_fact_violations = _guard_against_unsupported_medical_facts(
                repaired,
                facts,
                student_message,
            )
            violations.extend(repaired_fact_violations)
        except Exception:
            pass
        remaining_conflicts = _fact_polarity_conflicts(repaired, facts)
        remaining_gaps = _compound_history_reply_gaps(student_message, repaired)
        remaining_unsupported = _unsupported_history_assertions(student_message, repaired, facts)
        remaining_focus = _answer_focus_gaps(student_message, repaired, facts, question_type)
        remaining_repetition = _repeats_recent_patient_reply(repaired, record or {})
        remaining_durations = _unsupported_duration_assertions(repaired, facts)
        if remaining_conflicts or remaining_gaps or remaining_unsupported:
            repaired = _grounded_compound_history_reply(student_message, facts, repaired)
            violations.append("COMPOUND_HISTORY_GROUNDED_COMPLETION")
        elif remaining_focus or remaining_repetition or remaining_durations or repaired_fact_violations:
            repaired = _patientize_facts(facts, student_message, case_data, record)
            violations.append("ANSWER_FOCUS_GROUNDED_COMPLETION")
        sanitized = repaired
    finalized = _finalize_reply(sanitized, case_data, record, question_type)
    if not finalized:
        raise RuntimeError("LLM returned empty patient reply")
    result = dict(dialog_result or {})
    result["content"] = finalized
    result["reply_mode"] = f"{result.get('reply_mode', 'patient')}_llm_api"
    result["llm_called"] = True
    result["llm_violations"] = violations
    return result


def _diagnostic_reply(case_data):
    complaint = _clean_fact((case_data.get("initial_exposure") or {}).get("chief_complaint"))
    if complaint:
        return f"这个我不清楚，我只是觉得{complaint}，需要你们帮我看看。"
    return "这个我不清楚，我只是觉得不舒服，需要你们帮我看看。"


def _out_of_scope_reply(case_data):
    complaint = _clean_fact((case_data.get("initial_exposure") or {}).get("chief_complaint"))
    if complaint:
        return f"这个我不太清楚，我现在主要是{complaint}。"
    return "这个我不太清楚，我现在就是觉得不舒服。"

async def generate_triage_patient_reply(case_data, record, student_message):
    """统一回答入口

    Returns: {
        "content": str, "reply_mode": str, "matched_intents": list,
        "matched_slots": list, "disclosed_slots": list,
        "should_append_disclosed": bool, "violations": list
    }
    """
    record = dict(record or {})
    record["_current_student_message"] = student_message
    disclosed = record.get("disclosed_slots", [])
    state_machine = case_data.get("dialogue_state_machine", {})
    all_slots = state_machine.get("slots", [])
    policy = state_machine.get("disclosure_policy", {})
    variant_id = record.get("variant_id", "default")

    intents = match_intent(student_message)
    intent_ids = [i["intent_id"] for i in intents] if intents else []
    question_type = classifyQuestionType(student_message)
    answer_policy = _answer_policy(question_type)

    if answer_policy["must_not_diagnose"]:
        reply = _finalize_reply(_diagnostic_reply(case_data), case_data, record, question_type)
        return {"content": reply, "reply_mode": "diagnostic_policy",
                "matched_intents": intent_ids, "matched_slots": [],
                "disclosed_slots": disclosed, "should_append_disclosed": False,
                "violations": [], "question_type": question_type}

    if _is_mechanical_trigger_question(student_message):
        matched_trigger_slots = []
        for intent_id in ["ask_trauma_detail", "ask_aggravating_relieving"]:
            slot = _select_best_slot(intent_id, all_slots, disclosed, case_data)
            if slot:
                matched_trigger_slots.append(slot.get("slot_id"))
                break
        if matched_trigger_slots:
            disclosed = _append_disclosed(disclosed, _unique_list(matched_trigger_slots))
        reply = _finalize_reply(_mechanical_trigger_reply(case_data, student_message), case_data, record, "trigger_question")
        return {"content": reply, "reply_mode": "mechanical_trigger_policy",
                "matched_intents": _unique_list(intent_ids + ["ask_trauma_detail"]),
                "matched_slots": matched_trigger_slots,
                "disclosed_slots": disclosed,
                "should_append_disclosed": bool(matched_trigger_slots),
                "violations": [], "question_type": "trigger_question"}

    if answer_policy["prefer_trigger_answer"]:
        reply = _finalize_reply(_natural_trigger_reply(case_data, disclosed, student_message), case_data, record, question_type)
        matched_trigger_slots = []
        for intent in intents[:3]:
            slot = _select_best_slot(intent["intent_id"], all_slots, disclosed, case_data)
            if slot:
                matched_trigger_slots.append(slot.get("slot_id"))
        if matched_trigger_slots:
            disclosed = _append_disclosed(disclosed, _unique_list(matched_trigger_slots))
        return {"content": reply, "reply_mode": "trigger_policy",
                "matched_intents": intent_ids, "matched_slots": matched_trigger_slots,
                "disclosed_slots": disclosed, "should_append_disclosed": bool(matched_trigger_slots),
                "violations": [], "question_type": question_type}

    if _asks_current_state_detail(student_message):
        reply = _current_state_targeted_reply(case_data, record)
        return {"content": _finalize_reply(reply, case_data, record, "subjective_question"),
                "reply_mode": "current_state_policy",
                "matched_intents": intent_ids, "matched_slots": [],
                "disclosed_slots": disclosed, "should_append_disclosed": False,
                "violations": [], "question_type": question_type}

    if question_type == "subjective_question" and not intent_ids:
        reply = _subjective_reply(case_data, record)
        return {"content": reply, "reply_mode": "subjective_policy",
                "matched_intents": intent_ids, "matched_slots": [],
                "disclosed_slots": disclosed, "should_append_disclosed": False,
                "violations": [], "question_type": question_type}

    # ── 第1层：操作类回应 ──
    if _is_operation_input(student_message):
        reply = random.choice(OPERATION_REPLIES)
        return {"content": reply, "reply_mode": "operation", "matched_intents": ["ask_vital_measure_permission"],
                "matched_slots": [], "disclosed_slots": disclosed,
                "should_append_disclosed": False, "violations": [], "question_type": question_type}

    # ── 第2层：slot 精准匹配 + LLM 自然化 ──
    matched = []
    seen_slot_ids = set()
    direct_slot = _direct_slot_for_question(student_message, all_slots, case_data)
    if direct_slot:
        matched.append(direct_slot)
        seen_slot_ids.add(direct_slot.get("slot_id"))
    focused_intents = {
        "quality": {"ask_pain_nature", "ask_pain_quality", "ask_pain_character"},
        "location": {"ask_pain_location", "ask_location"},
        "severity": {"ask_severity", "ask_pain_score"},
        "onset": {"ask_onset", "ask_onset_time"},
        "duration": {"ask_duration", "ask_onset_time"},
    }.get(_question_focus(student_message, question_type), set())
    if intents:
        for intent in intents:
            if direct_slot and intent["intent_id"] in focused_intents:
                continue
            slot = _select_best_slot(intent["intent_id"], all_slots, disclosed, case_data)
            if slot and slot.get("slot_id") not in seen_slot_ids:
                matched.append(slot)
                seen_slot_ids.add(slot.get("slot_id"))
            if len(matched) >= 3:
                break

    if not matched:
        direct_slot = _direct_slot_for_question(student_message, all_slots, case_data)
        if direct_slot:
            matched.append(direct_slot)

    if question_type == "subjective_question" and not matched:
        reply = _subjective_reply(case_data, record)
        return {"content": reply, "reply_mode": "subjective_policy",
                "matched_intents": intent_ids, "matched_slots": [],
                "disclosed_slots": disclosed, "should_append_disclosed": False,
                "violations": [], "question_type": question_type}

    if matched:
        new_slots = _unique_list([m.get("slot_id") for m in matched])
        use_llm = _inline_llm_draft_enabled(record)

        if use_llm:
            try:
                from services.triage_llm_patient import generate_patient_reply
                llm_result = await generate_patient_reply(
                    case_data, disclosed, variant_id, student_message,
                    record.get("messages", []), new_slots)
                content = llm_result.get("content", "")
                if content and content not in ("这个我说不太清楚。",):
                    sanitized, violations = sanitize_triage_reply(content)
                    violations = list(llm_result.get("violations", []) or []) + violations
                    sanitized = _finalize_reply(sanitized, case_data, record, question_type)
                    disclosed = _append_disclosed(disclosed, new_slots)
                    return {"content": sanitized, "reply_mode": "slot_llm",
                            "matched_intents": intent_ids, "matched_slots": new_slots,
                            "disclosed_slots": disclosed, "should_append_disclosed": True,
                            "violations": violations, "question_type": question_type}
            except Exception:
                pass

        # LLM失败或关闭 → 规则自然化
        reply = _finalize_reply(_combine_slot_facts(matched, student_message, case_data, record), case_data, record, question_type)
        disclosed = _append_disclosed(disclosed, new_slots)
        return {"content": reply, "reply_mode": "slot_rule", "matched_intents": intent_ids,
                "matched_slots": new_slots, "disclosed_slots": disclosed,
                "should_append_disclosed": True, "violations": [], "question_type": question_type}

    # ── 第3层：slot label 模糊匹配 ──
    fuzzy = _fuzzy_match_slot(student_message, all_slots)
    if fuzzy and fuzzy["slot_id"] not in disclosed:
        reply = _finalize_reply(_combine_slot_facts([fuzzy], student_message, case_data, record), case_data, record, question_type)
        disclosed = _append_disclosed(disclosed, [fuzzy["slot_id"]])
        return {"content": reply, "reply_mode": "fuzzy_match", "matched_intents": [],
                "matched_slots": [fuzzy["slot_id"]], "disclosed_slots": disclosed,
                "should_append_disclosed": True, "violations": [], "question_type": question_type}

    # ── 第4层：V1兜底 (旧 required_questions) ──
    from services.triage_patient_v1 import match_question
    asked = record.get("asked_questions", [])
    v1_result = match_question(case_data, student_message, asked)
    if v1_result.get("matched") and not v1_result.get("already_asked"):
        reply = v1_result["answer"]
        # 过滤占位答案，避免返回"根据病例资料回答。"
        if _is_placeholder_fact(reply) or _is_generic_initial_fact(reply, case_data):
            reply = _get_role_fallback("general")
        reply = _finalize_reply(reply, case_data, record, question_type)
        return {"content": reply, "reply_mode": "v1_fallback", "matched_intents": [],
                "matched_slots": [], "disclosed_slots": disclosed,
                "should_append_disclosed": False, "violations": [], "question_type": question_type}

    # ── 第5层：LLM 受控兜底 ──
    use_llm = _inline_llm_draft_enabled(record)
    if use_llm:
        try:
            from services.triage_llm_patient import generate_patient_reply
            llm_result = await generate_patient_reply(
                case_data, disclosed, variant_id, student_message,
                record.get("messages", []), None)
            content = llm_result.get("content", "")
            if content and len(content) > 3:
                sanitized, violations = sanitize_triage_reply(content)
                violations = list(llm_result.get("violations", []) or []) + violations
                sanitized = _finalize_reply(sanitized, case_data, record, question_type)
                return {"content": sanitized, "reply_mode": "llm_semantic", "matched_intents": [],
                        "matched_slots": [], "disclosed_slots": disclosed,
                        "should_append_disclosed": False, "violations": violations, "question_type": question_type}
        except Exception:
            pass

    # ── 第6层：角色化不知道（最后兜底）──
    category = "general"
    if any(kw in student_message for kw in ["药","吃药","降压","降糖"]):
        category = "medication"
    elif any(kw in student_message for kw in ["什么时候","多久","几点","开始"]):
        category = "time_detail"
    elif any(kw in student_message for kw in ["以前","过去","病史","得过","诊断"]):
        category = "history"
    if question_type == "out_of_scope_question":
        reply = _out_of_scope_reply(case_data)
    else:
        reply = _get_role_fallback(category)
    reply = _finalize_reply(reply, case_data, record, question_type)
    return {"content": reply, "reply_mode": "role_fallback", "matched_intents": [],
            "matched_slots": [], "disclosed_slots": disclosed,
            "should_append_disclosed": False, "violations": [], "question_type": question_type}
