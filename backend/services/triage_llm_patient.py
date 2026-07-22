"""V2 LLM 虚拟患者控制器

回答生成流程：
学生问题 → 意图识别 → 状态机找可披露slot → LLM生成自然语言 → 安全检查 → 保存

LLM 只能收到：
1. 固定患者角色规则
2. 当前病例已允许披露的信息槽
3. 患者表达风格
4. 当前学生问题 + 最近少量对话上下文

不能给 LLM 完整病例底稿（尤其是分诊等级、诊断、评分标准）
"""

import os
import re
from typing import Optional
from services.triage_intent import match_intent
from services.triage_guard import sanitize_triage_reply
from services.llm_service import call_llm
from services.patient_speech_quality import deduplicate_patient_speech


CONTROLLED_FACT_PROMPT = """【受控事实包规则】
你只是把【已允许披露的信息】改写成患者口吻，不是自由问答。
事实层必须严格：不得新增未列出的症状、病史、检查值、诊断、处置、分诊等级或病情判断。
表达层可以自然：允许使用“我也说不太清楚”“好像”“有点担心”“就是突然不舒服”等语气和情绪，只要不增加新的关键医学事实。
如果护士问原因/诱因而事实包没有明确诱因，不要编造吃饭、运动、外伤等具体诱因；应自然回答“不确定为什么，就是那会儿开始不舒服，好像没有特别明显的诱因”。
如果护士问“是不是某个病/诊断”，患者不能给医学判断，只能说“不清楚，需要你们帮我看看”。
不要说“根据病例资料”“病例显示”“资料中写着”“系统未提供”等破坏沉浸感的话。
输出 1-2 句，口语化，像真实患者。"""


CONTROLLED_FACT_PROMPT = """
【事实受控、表达自然规则】
你扮演真实患者或家属，不是系统、医生、教师或评分员。

1. 医学事实层必须严格基于【已允许披露的信息】：
- 年龄、性别、起病时间、疼痛部位、症状、既往史、用药、过敏、检查/生命体征等关键事实，只能使用已列出的内容。
- 不得新增诊断、检查结果、治疗方案、分诊等级、就诊区域或评分依据。

2. 患者表达层必须自然：
- 不要逐字照抄字段，必须改写成普通患者会说的话。
- 可以使用“嗯”“大概”“我记得”“好像”“说不太准”“有点担心”“就是挺难受的”等自然语气。
- 可以表达焦虑、疼痛、犹豫、记不清，但不能借此新增关键病情。

3. 问到原因/诱因：
- 已允许信息里有诱因，就用患者口吻说出来，并可补一句“具体是不是这个引起的我也不确定”。
- 没有诱因信息，只能说“不太清楚/没注意到明显诱因”，不能编造饮食、外伤、运动等。

4. 问到诊断：
- 患者不能判断“是不是某某病”，只能说“不清楚，需要你们帮我看看”。

5. 禁止输出：
- “病例信息中”“系统未提供”“根据资料”“无法回答”“你还是问医生吧”等破坏沉浸感的话。
- “NRS”“疼痛评分”“提示休克风险”“低估分诊风险”等系统/医护判读语言。
- “诉头晕”“面色苍白”等病历书写口吻；要改成“我有点头晕”“别人说我脸色有点白”。
- 同一个症状、疼痛分数或情绪不要重复表达。

输出 1-2 句，口语化，像真实患者正在回答护士。
"""


def _normalize_slot_ids(new_slot_id) -> list:
    if not new_slot_id:
        return []
    if isinstance(new_slot_id, (list, tuple, set)):
        return [str(sid) for sid in new_slot_id if sid]
    return [str(new_slot_id)]


def _clean_fact(fact):
    return str(fact or "").strip()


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


def _strip_internal_fact_labels(text: str) -> str:
    cleaned = str(text or "")
    pattern = "|".join(re.escape(label) for label in INTERNAL_FACT_LABELS)
    cleaned = re.sub(rf"(?:{pattern})\s*(?:[:：=]|为)\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^[，,。；;\s]+", "", cleaned)
    cleaned = re.sub(r"[，,]\s*[，,]+", "，", cleaned)
    return cleaned.strip()


def _patientize_system_language(text: str) -> str:
    cleaned = str(text or "")
    cleaned = re.sub(
        r"\bNRS\s*(?:评分)?\s*[:：]?\s*(\d{1,2})(?:\s*/\s*10|\s*分)?",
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
    for old, new in [
        ("面色稍苍白", "脸色好像有点发白"),
        ("面色苍白", "脸色好像有点发白"),
        ("额部冷汗", "出了冷汗"),
        ("神志清楚", "脑子还清楚"),
        ("意识清楚", "脑子还清楚"),
        ("患者", "我"),
    ]:
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"(，\s*){2,}", "，", cleaned)
    cleaned = re.sub(r"(有点担心[，,。；;、\s]*){2,}", "有点担心。", cleaned)
    cleaned = re.sub(r"(有点不舒服[，,。；;、\s]*){2,}", "有点不舒服。", cleaned)
    cleaned = re.sub(r"我现在主要就是我", "我", cleaned)
    cleaned = re.sub(r"我现在我", "我现在", cleaned)
    cleaned = re.sub(r"^[，,。；;、\s]+|[，,；;、\s]+$", "", cleaned)
    return cleaned.strip()


def _finalize_patient_speech(text: str) -> str:
    cleaned = _strip_internal_fact_labels(text)
    cleaned = _patientize_system_language(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return deduplicate_patient_speech(_normalize_reply_text(cleaned))


def _is_placeholder_fact(fact):
    cleaned = _clean_fact(fact)
    return not cleaned or cleaned in {
        "根据病例资料回答。",
        "根据病例资料回答",
        "根据病例资料回答该项内容。",
        "根据病例资料回答该项内容",
    }


MUSCULOSKELETAL_MODIFIER_RE = re.compile(
    r"(按压|按着|压着|局部按压|动一动|活动|走动|深呼吸).{0,14}(更痛|更疼|疼痛加重|加重|难受)"
    r"|(?:安静)?不动.{0,10}(好|缓解|稍好)",
)
MUSCULOSKELETAL_SUPPORT_RE = re.compile(
    r"胸壁|肋间|肌肉|搬重物|搬东西|搬箱子|搬完|扭伤|撞伤|外伤|局部按压|按着更痛|按压痛|按压.*痛|刺痛.*按"
)
TRUSTED_FACT_SKIP_KEYS = {"dialogue_state_machine", "dialogue_slots", "patient_variants"}


def _trusted_case_text(case_data):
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


def _is_unsupported_musculoskeletal_fact(text, case_data):
    if not MUSCULOSKELETAL_MODIFIER_RE.search(str(text or "")):
        return False
    return not MUSCULOSKELETAL_SUPPORT_RE.search(_trusted_case_text(case_data))


def _matching_required_question_facts(slot, case_data):
    if not case_data:
        return []
    label = str(slot.get("label") or "")
    slot_terms = set(slot.get("canonical_intents") or []) | set(slot.get("keywords") or [])
    facts = []
    for question in case_data.get("required_questions") or []:
        q_label = str(question.get("label") or "")
        q_terms = set(question.get("keywords") or [])
        same_label = label and q_label and (label == q_label or label in q_label or q_label in label)
        same_terms = bool(slot_terms and q_terms and slot_terms.intersection(q_terms))
        if same_label or same_terms:
            answer = _clean_fact(question.get("answer"))
            if answer and not _is_placeholder_fact(answer):
                facts.append(answer)
    return facts


def _validated_slot_facts(slot, case_data=None) -> list:
    raw = [
        _clean_fact(fact)
        for fact in slot.get("answer_facts", []) or []
        if _clean_fact(fact) and not _is_placeholder_fact(fact)
    ]
    if not case_data:
        return raw
    valid = [fact for fact in raw if not _is_unsupported_musculoskeletal_fact(fact, case_data)]
    if valid:
        return valid
    return [
        fact for fact in _matching_required_question_facts(slot, case_data)
        if not _is_unsupported_musculoskeletal_fact(fact, case_data)
    ]


def _facts_from_slot(slot, case_data=None) -> list:
    facts = []
    for fact in _validated_slot_facts(slot, case_data):
        cleaned = _strip_internal_fact_labels(_clean_fact(fact))
        if cleaned and not _is_placeholder_fact(cleaned):
            facts.append(cleaned)
    return facts


def _case_initial_texts(case_data):
    initial = case_data.get("initial_exposure", {}) or {}
    return {
        _clean_fact(initial.get("chief_complaint")),
        _clean_fact(initial.get("opening_line")),
    } - {""}


def _slot_quality(slot, case_data):
    facts = _facts_from_slot(slot, case_data)
    first_fact = facts[0] if facts else ""
    score = 0
    if facts:
        score += 20
    if first_fact and first_fact not in _case_initial_texts(case_data):
        score += 15
    if not str(slot.get("slot_id", "")).startswith("slot_"):
        score += 8
    if slot.get("is_required"):
        score += 2
    if slot.get("label"):
        score += 1
    return score


def _select_best_slot(intent_id, all_slots, disclosed_slots, case_data):
    candidates = [
        slot for slot in all_slots
        if intent_id in slot.get("canonical_intents", [])
        and slot.get("slot_id") not in disclosed_slots
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda slot: _slot_quality(slot, case_data))


def _slots_by_ids(case_data, slot_ids):
    state_machine = case_data.get("dialogue_state_machine", {})
    all_slots = state_machine.get("slots", [])
    by_id = {slot.get("slot_id"): slot for slot in all_slots}
    return [by_id[sid] for sid in slot_ids if sid in by_id]


def _unique_facts(slots, case_data=None) -> list:
    facts = []
    seen = set()
    for slot in slots:
        for fact in _facts_from_slot(slot, case_data):
            key = re.sub(r"\s+", "", fact)
            if key in seen:
                continue
            seen.add(key)
            facts.append(fact)
    return facts


def _normalize_reply_text(reply):
    reply = re.sub(r"。{2,}", "。", reply or "")
    reply = reply.replace("。”。", "。”")
    return reply.strip()


def _strip_sentence_end(text):
    return re.sub(r"[。！？.!?；;，,、\s]+$", "", _clean_fact(text))


def _patientize_facts(facts, question="") -> str:
    cleaned = []
    seen = set()
    for fact in facts:
        text = _strip_sentence_end(_finalize_patient_speech(_clean_fact(fact))).strip("“”\"'")
        if not text:
            continue
        key = re.sub(r"\s+", "", text)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    if not cleaned:
        return "这个我一时说不太清楚，就是现在不太舒服。"

    q = str(question or "")
    joined = "，".join(cleaned[:2])
    first = cleaned[0]
    if any(term in q for term in ("撞击", "撞到", "碰撞", "碰到", "撞伤", "外伤")) and "搬" in joined:
        return _finalize_patient_speech(f"不是被东西撞到，我记得是{joined}。")
    if any(term in q for term in ("搬东西", "搬重物", "搬箱子", "扭伤", "扭到")) and "搬" in joined:
        return _finalize_patient_speech(f"对，就是{joined}。")
    if any(term in q for term in ("有没有", "有无", "是否", "是吗", "的吗", "吗")):
        if any(term in joined for term in ("没有", "无", "否认", "未见")):
            return _finalize_patient_speech(f"没有，我目前能说清的就是{joined}。")
        return _finalize_patient_speech(f"嗯，有的，{joined}。")
    if any(term in q for term in ("什么时候", "多久", "多长时间", "几点", "开始", "起病")):
        return _finalize_patient_speech(f"大概就是{first}，具体时间我也只能按感觉说个大概。")
    if any(term in q for term in ("哪里", "哪个位置", "部位", "位置", "哪儿")):
        return _finalize_patient_speech(f"主要就是{first}，我自己感觉这个地方最明显。")
    if len(cleaned) > 1:
        return _finalize_patient_speech(f"我现在主要就是{cleaned[0]}，另外{cleaned[1]}。")
    return _finalize_patient_speech(f"我现在主要就是{first}，有点不舒服，也有点担心。")


GUARDED_FACT_TERMS = (
    "阑尾手术", "开过刀", "做过手术", "切除", "冠心病", "心脏病", "心梗",
    "高血压", "糖尿病", "哮喘", "脑卒中", "中风", "宫外孕", "异位妊娠",
    "青霉素过敏", "头孢过敏", "药物过敏", "降压药", "降糖药", "阿司匹林",
    "抗凝药", "吸烟", "抽烟", "饮酒", "喝酒", "头晕", "发晕", "冷汗", "冒冷汗",
    "出冷汗", "大汗", "气短", "喘不上气", "呼吸困难", "血压下降", "血压掉",
    "心跳很快", "心率快", "恶心", "呕吐", "放射痛",
    "按着更疼", "按压更疼", "压着更疼", "动一动更疼", "活动后更疼",
    "活动加重", "走动加重", "不动好点", "不动会好", "深呼吸更疼",
    "上楼", "爬楼", "使劲", "用点力", "用力", "劳累", "休息后缓解",
)


def _guard_against_unsupported_medical_facts(reply: str, grounding_facts: list[str], question: str = "") -> tuple[str, list[str]]:
    """Prevent natural LLM wording from adding new key triage facts."""
    text = _finalize_patient_speech(reply)
    allowed = "\n".join(str(f) for f in grounding_facts or [])
    violations: list[str] = []

    for term in GUARDED_FACT_TERMS:
        if term in text and term not in allowed:
            violations.append(f"unsupported_medical_fact:{term}")

    if re.search(r"(月经|例假).{0,12}(\d+\s*(天|周|个月)|规律|不规律|推迟)", text):
        if not re.search(r"(月经|例假).{0,20}(\d+\s*(天|周|个月)|规律|不规律|推迟)", allowed):
            violations.append("unsupported_medical_fact:menstrual_detail")

    if re.search(r"(以前|之前|过去).{0,12}(手术|开刀|切除|阑尾)", text):
        if not re.search(r"(以前|之前|过去|否认|没有).{0,12}(手术|开刀|切除|阑尾)", allowed):
            violations.append("unsupported_medical_fact:surgery_history")

    exertion_pattern = (
        r"(按|压|活动|走动|走路|上楼|爬楼|使劲|用点力|用力|劳累|动一动|深呼吸)"
        r".{0,10}(疼|明显|加重|难受|发作)|(?:不动|休息|坐下|歇).{0,8}(好|缓解|减轻|能缓)"
    )
    allowed_exertion_pattern = (
        r"(按|压|活动|走动|走路|上楼|爬楼|使劲|用点力|用力|劳累|动一动|深呼吸)"
        r".{0,14}(疼|明显|加重|难受|发作)|(?:不动|休息|坐下|歇).{0,10}(好|缓解|减轻|能缓)"
    )
    if re.search(exertion_pattern, text):
        if not re.search(allowed_exertion_pattern, allowed):
            violations.append("unsupported_medical_fact:aggravating_relieving")

    if not violations:
        return text, []

    if grounding_facts:
        return _patientize_facts(grounding_facts, question), violations
    return _finalize_patient_speech("这个我记不太清楚，我现在主要就是不舒服，有点担心。"), violations


def _fallback_from_slots(slots, question="", case_data=None) -> str:
    facts = _unique_facts(slots, case_data)
    if not facts:
        return "这个我说不太清楚。"
    return _patientize_facts(facts, question)
    sentences = []
    for fact in facts[:2]:
        if fact.endswith(("。", "！", "？", "…", ".", "!", "?")):
            sentences.append(fact)
        else:
            sentences.append(f"{fact}。")
    return _normalize_reply_text("".join(sentences))


def _build_allowed_info(disclosed_slots: list, case_data: dict,
                        new_slot_id: Optional[str] = None) -> str:
    """构建【已允许披露的信息】文本（仅供 LLM 参考）"""
    state_machine = case_data.get("dialogue_state_machine", {})
    all_slots = state_machine.get("slots", [])
    allowed_slot_ids = set(disclosed_slots or []) | set(_normalize_slot_ids(new_slot_id))

    lines = []
    for slot in all_slots:
        sid = slot.get("slot_id")
        if sid in allowed_slot_ids:
            facts = _facts_from_slot(slot, case_data)
            facts_text = "；".join(facts) if facts else "患者未提供更多具体信息"
            # Do not expose slot labels such as "严重程度/疼痛评分" to the LLM;
            # they are data-field names, not patient-facing language.
            lines.append(f"- {facts_text}")

    if not lines:
        return "暂无新增可披露信息"

    return "\n".join(lines)


def build_triage_llm_messages(
    case_data: dict,
    disclosed_slots: list,
    variant_id: str,
    student_message: str,
    history_messages: list = None,
    new_slot_id: Optional[str] = None,
) -> list:
    """构建预检分诊 LLM messages。

    与虚拟患者提示词体系（backend/prompts/）设计原则一致：
    - messages[0]: system = 固定角色规则 + 已允许披露信息 + 表达风格
    - messages[1..]: user/assistant 对话历史
    - messages[-1]: user = 当前学生问题
    """
    from prompts.triage_patient_system_prompt import TRIAGE_PATIENT_SYSTEM_PROMPT, VARIANT_STYLES

    # System prompt
    system = TRIAGE_PATIENT_SYSTEM_PROMPT

    # 已允许披露的信息
    allowed = _build_allowed_info(disclosed_slots, case_data, new_slot_id)
    system += f"\n\n【已允许披露的信息】\n{allowed}"
    system += f"\n\n{CONTROLLED_FACT_PROMPT}"

    # 表达风格
    variant = case_data.get("patient_variants") or [{"variant_id": "default"}]
    style = VARIANT_STYLES.get(variant_id, VARIANT_STYLES["default"])
    active_variant = next((v for v in variant if v.get("variant_id") == variant_id), variant[0])
    comm_style = active_variant.get("communication_style", "")
    speaker = active_variant.get("speaker_role", "patient")
    system += f"\n\n【表达风格】\n{style}"
    if comm_style:
        system += f" {comm_style}"
    if speaker == "family":
        system += "\n重要：你当前以家属身份代述，不确定的信息用'好像''可能'。"

    messages = [{"role": "system", "content": system}]

    # 对话历史（最近 4 轮）
    if history_messages:
        recent = history_messages[-8:] if len(history_messages) > 8 else history_messages
        for msg in recent:
            role = msg.get("role", "")
            content = msg.get("content", "")
            if role == "student":
                messages.append({"role": "user", "content": content})
            elif role == "patient":
                messages.append({"role": "assistant", "content": content})

    # 当前问题
    messages.append({"role": "user", "content": student_message})

    return messages


async def generate_patient_reply(
    case_data: dict,
    disclosed_slots: list,
    variant_id: str,
    student_message: str,
    history_messages: list = None,
    new_slot_id: Optional[str] = None,
) -> dict:
    """生成虚拟患者自然语言回答。

    Returns:
        {
            "content": "患者回答文本",
            "matched_intents": [...],
            "disclosed_slot": "slot_id" or None,
            "disclosure_layer": "L0"|"L1"|"L2"|"L3"|None,
            "violations": []
        }
    """
    # 1. 意图识别
    intents = match_intent(student_message)

    # 2. 状态机：找可披露的 slot
    state_machine = case_data.get("dialogue_state_machine", {})
    all_slots = state_machine.get("slots", [])
    policy = state_machine.get("disclosure_policy", {})

    explicit_slot_ids = _normalize_slot_ids(new_slot_id)
    matched_slots = _slots_by_ids(case_data, explicit_slot_ids)

    if not matched_slots and intents:
        # 意图 → slot 映射
        seen_slot_ids = set()
        for intent in intents:
            iid = intent["intent_id"]
            slot = _select_best_slot(iid, all_slots, disclosed_slots, case_data)
            if slot and slot.get("slot_id") not in seen_slot_ids:
                matched_slots.append(slot)
                seen_slot_ids.add(slot.get("slot_id"))
            if len(matched_slots) >= 2:
                break

    # 3. 生成回答
    if matched_slots:
        # 从 answer_facts 直接生成（规则模式，不调 LLM 也能用）
        facts = _unique_facts(matched_slots, case_data)
        if not facts:
            reply_content = _fallback_from_slots(matched_slots, student_message, case_data)
        elif not _should_use_llm(case_data):
            reply_content = _fallback_from_slots(matched_slots, student_message, case_data)
        else:
            # LLM 模式
            try:
                selected_ids = [slot.get("slot_id") for slot in matched_slots if slot.get("slot_id")]
                messages = build_triage_llm_messages(
                    case_data, disclosed_slots, variant_id,
                    student_message, history_messages, selected_ids)
                reply_content = await call_llm(
                    messages, temperature=0.68, max_tokens=160, timeout=20,
                    purpose="triage_patient", max_retries=1)
                if not _clean_fact(reply_content):
                    reply_content = _fallback_from_slots(matched_slots, student_message, case_data)
            except Exception:
                reply_content = _fallback_from_slots(matched_slots, student_message, case_data)
    else:
        # 未命中：温和兜底
        if policy.get("unknown_policy") == "patient_uncertain":
            reply_content = "这个我不太清楚，您能再问得具体一点吗？"
        else:
            reply_content = "这方面我说不太准，您还是问医生吧。"

    # 4. 安全检查
    sanitized, violations = sanitize_triage_reply(reply_content)
    grounding_slots = _slots_by_ids(
        case_data,
        list(disclosed_slots or []) + [slot.get("slot_id") for slot in matched_slots if slot.get("slot_id")],
    )
    grounded, fact_violations = _guard_against_unsupported_medical_facts(
        sanitized,
        _unique_facts(grounding_slots, case_data),
        student_message,
    )
    sanitized = _finalize_patient_speech(grounded)
    violations.extend(fact_violations)

    # 5. 返回结果
    return {
        "content": sanitized,
        "matched_intents": [i["intent_id"] for i in intents] if intents else [],
        "disclosed_slot": matched_slots[0].get("slot_id") if matched_slots else None,
        "disclosed_slots": [slot.get("slot_id") for slot in matched_slots if slot.get("slot_id")],
        "disclosure_layer": matched_slots[0].get("layer") if matched_slots else None,
        "grounding_slot_ids": [slot.get("slot_id") for slot in matched_slots if slot.get("slot_id")],
        "grounding_facts": _unique_facts(matched_slots, case_data),
        "violations": violations,
    }


def _should_use_llm(case_data: dict) -> bool:
    """Use LLM automatically when a key exists, while keeping an explicit off switch."""
    flag = os.getenv("TRIAGE_USE_LLM", "auto").lower()
    if flag in ("0", "false", "no", "off"):
        return False
    if flag in ("1", "true", "yes", "on"):
        return True
    return bool(os.getenv("DEEPSEEK_API_KEY")) or bool(case_data.get("_use_llm", False))
