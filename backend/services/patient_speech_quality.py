"""Patient-speech quality filters that do not alter clinical fact content."""

from __future__ import annotations

import re
from difflib import SequenceMatcher


_CLAUSE_SPLIT = re.compile(r"[，,；;。！？!?]+")
_NEGATION = re.compile(r"(?:没有|没|不|否认|从未|并未)")
_LEXICALIZED_POSITIVE_PHRASES = (
    "不舒服",
    "不太舒服",
    "不适",
    "喘不上气",
    "呼吸不上来",
    "坐不住",
    "受不了",
    "吃不下",
)


def _normalized_clause(clause: str) -> str:
    text = re.sub(r"\s+", "", clause)
    text = re.sub(r"^(?:嗯+|啊+|呃+|护士|您|我现在主要就是|我现在主要是|我现在|目前|就是|另外|还有|也)", "", text)
    text = text.replace("疼痛", "疼").replace("分左右", "分").replace("大概", "")
    text = text.replace("好像", "").replace("感觉", "").replace("有一点", "有点")
    return re.sub(r"[“”\"'（）()\s]", "", text)


def _polarity(clause: str) -> str:
    # “不舒服”“喘不上气”等是阳性症状表达，不能因为包含“不”被
    # 判为阴性；真正的“没有不舒服”在移除固定短语后仍会保留“没有”。
    polarity_text = clause
    for phrase in _LEXICALIZED_POSITIVE_PHRASES:
        polarity_text = polarity_text.replace(phrase, "")
    return "negative" if _NEGATION.search(polarity_text) else "positive"


def _semantic_keys(clause: str) -> set[str]:
    polarity = _polarity(clause)
    keys: set[str] = set()
    pain_score = re.search(r"(?:疼|痛)[^，。；]{0,10}?(\d{1,2})\s*分", clause)
    if pain_score:
        keys.add(f"pain_score:{pain_score.group(1)}:{polarity}")

    symptom_terms = {
        "worry": ("担心", "害怕", "紧张"),
        "dizziness": ("头晕", "晕乎", "发晕"),
        "sweat": ("冷汗", "出汗", "冒汗"),
        "pallor": ("脸色白", "脸色发白", "面色白", "发白", "苍白"),
        "dyspnea": ("喘不上气", "气短", "呼吸困难", "憋气"),
        "nausea": ("恶心", "想吐"),
        "vomiting": ("呕吐", "吐了"),
        "bleeding": ("流血", "出血"),
    }
    for key, terms in symptom_terms.items():
        if any(term in clause for term in terms):
            keys.add(f"{key}:{polarity}")

    if any(term in clause for term in ("难受", "不舒服", "不太舒服")):
        keys.add(f"generic_discomfort:{polarity}")
    return keys


def deduplicate_patient_speech(text: str) -> str:
    """Remove repeated semantic clauses while preserving distinct case facts.

    LLMs sometimes restate the same pain score or emotion several times in one
    short answer.  This filter only removes duplicate clauses; it never invents,
    negates, or numerically changes a fact.
    """

    raw = str(text or "").strip()
    if not raw:
        return ""
    clauses = [item.strip(" ，,；;。！？!?\t") for item in _CLAUSE_SPLIT.split(raw) if item.strip(" ，,；;。！？!?\t")]
    if len(clauses) <= 1:
        return raw

    kept: list[str] = []
    normalized_kept: list[str] = []
    seen_semantics: set[str] = set()
    for clause in clauses:
        normalized = _normalized_clause(clause)
        if not normalized:
            # A short vocative is natural patient speech.  It becomes empty
            # after normalization, but should still be retained once.
            if clause in {"护士", "医生", "老师"} and "@vocative" not in normalized_kept:
                kept.append(clause)
                normalized_kept.append("@vocative")
            continue
        semantic = _semantic_keys(clause)
        if semantic and semantic.issubset(seen_semantics):
            continue
        if any(
            normalized == previous
            or (
                min(len(normalized), len(previous)) >= 4
                and SequenceMatcher(None, normalized, previous).ratio() >= 0.88
            )
            for previous in normalized_kept
        ):
            continue
        kept.append(clause)
        normalized_kept.append(normalized)
        seen_semantics.update(semantic)

    if not kept:
        return raw
    ending = "？" if raw.rstrip().endswith(("?", "？")) else "！" if raw.rstrip().endswith(("!", "！")) else "。"
    return "，".join(kept).rstrip("，,；;。！？!?") + ending
