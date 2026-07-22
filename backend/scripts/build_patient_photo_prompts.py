"""Build one photorealistic image-generation job per teaching case.

Dynamic cases request a vertically stacked three-state sequence so identity,
clothing, camera position, and the emergency-department background stay
consistent across the timeline. Static cases request one landscape frame.
The generated JSONL is consumed by the bundled image generation CLI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
CASE_DIRS = (
    BACKEND_DIR / "triage_data" / "cases",
    BACKEND_DIR / "triage_data" / "cases_dynamic",
)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.patient_visual_service import build_visual_timeline  # noqa: E402


OUTFIT_COLORS = (
    "navy blue",
    "muted teal",
    "charcoal gray",
    "dark burgundy",
    "forest green",
    "slate blue",
    "muted plum",
    "dark olive",
)
CURTAIN_COLORS = ("clinical blue", "pale teal", "cool gray-blue", "muted green")

POSE_LABELS = {
    "guarding_abdomen": "protectively holding the painful abdomen",
    "clutching_chest": "pressing one hand against the center of the chest",
    "tripod": "leaning forward in a tripod breathing position with hands braced",
    "supported_sitting": "sitting weakly and needing support to remain upright",
    "lying": "lying on an emergency stretcher",
    "seated": "seated in a clinically natural posture",
}
EXPRESSION_LABELS = {
    "severe_discomfort": "a clearly painful, distressed facial expression",
    "anxious": "an anxious and worried facial expression",
    "discomfort": "a visibly uncomfortable expression",
    "altered": "a slowed or altered facial response",
    "attentive": "an alert but concerned expression",
}
BREATHING_LABELS = {
    "labored": "visible increased work of breathing",
    "rapid": "visibly rapid breathing",
    "regular": "no obvious breathing distress",
}
SKIN_LABELS = {
    "pale": "noticeably pale skin",
    "cyanotic": "subtle clinically believable bluish lip discoloration",
    "flushed": "flushed facial skin",
    "normal": "natural skin color",
}
MOVEMENT_LABELS = {
    "restless": "restless and repeatedly adjusting posture",
    "guarding": "a protective guarding posture",
    "weak": "weak, reduced movement and a slightly slumped posture",
    "still": "relatively still",
}
SPEECH_LABELS = {
    "short_phrases": "appearing able to speak only in short phrases",
    "delayed": "responding slowly",
    "none": "unable to engage in conversation",
    "full_sentences": "appearing able to communicate",
}


def _load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for directory in CASE_DIRS:
        for path in sorted(directory.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            case_id = str(data.get("external_id") or data.get("case_id") or "").strip()
            if not case_id or case_id in seen:
                continue
            seen.add(case_id)
            cases.append(data)
    return sorted(cases, key=lambda item: str(item.get("external_id") or ""))


def _choice(case_id: str, values: tuple[str, ...], salt: str) -> str:
    digest = hashlib.sha256(f"{salt}:{case_id}".encode("utf-8")).digest()
    return values[int.from_bytes(digest[:2], "big") % len(values)]


def _arrival_scene(arrival: str) -> str:
    if "轮椅" in arrival:
        return "seated in a realistic hospital wheelchair"
    if any(term in arrival for term in ("平车", "担架")):
        return "on a realistic emergency stretcher"
    if any(term in arrival for term in ("抱入", "怀抱")):
        return "supported in a caregiver's arms beside the triage chair"
    return "seated in a hospital triage chair after arrival"


def _identity_description(case_data: dict[str, Any]) -> str:
    profile = case_data.get("patient_profile") or {}
    age = str(profile.get("age") or "adult")
    gender = str(profile.get("gender") or "patient")
    identity = str(profile.get("special_identity") or "")
    age_match = re.search(r"\d+", age)
    age_number = int(age_match.group()) if age_match else None
    is_child = "儿童" in identity or (age_number is not None and age_number <= 14)
    if is_child:
        subject = f"synthetic non-identifiable Chinese child, {age}, {gender}"
    else:
        subject = f"synthetic non-identifiable Chinese patient, {age}, {gender}"
    if identity:
        subject += f", clinically consistent with this profile: {identity}"
    return subject


def _state_description(visual: dict[str, Any]) -> str:
    parts = [
        POSE_LABELS.get(str(visual.get("pose")), "a natural seated posture"),
        EXPRESSION_LABELS.get(str(visual.get("facial_expression")), "a concerned expression"),
        BREATHING_LABELS.get(str(visual.get("breathing")), "clinically natural breathing"),
        SKIN_LABELS.get(str(visual.get("skin")), "natural skin color"),
        MOVEMENT_LABELS.get(str(visual.get("movement")), "relatively still"),
        SPEECH_LABELS.get(str(visual.get("speech")), "appearing able to communicate"),
    ]
    perspiration = str(visual.get("perspiration") or "none")
    if perspiration == "marked":
        parts.append("clearly visible sweat on the forehead and clothing")
    elif perspiration == "mild":
        parts.append("mild visible forehead sweat")
    if visual.get("consciousness") == "drowsy":
        parts.append("drowsy but still arousable")
    elif visual.get("consciousness") == "altered":
        parts.append("visibly altered interaction without depicting unconsciousness")
    return ", ".join(parts)


def _common_scene(case_data: dict[str, Any]) -> str:
    case_id = str(case_data.get("external_id") or "case")
    profile = case_data.get("patient_profile") or {}
    arrival = str(profile.get("arrival_mode") or "")
    outfit = _choice(case_id, OUTFIT_COLORS, "outfit")
    curtain = _choice(case_id, CURTAIN_COLORS, "curtain")
    return (
        "An unmistakably authentic modern Chinese hospital emergency-department triage observation bay: "
        f"{curtain} privacy curtain, wall oxygen and suction outlets, an emergency trolley partly visible, "
        "a bedside monitor present with its screen turned away or unreadable, realistic vinyl hospital flooring, "
        "cool neutral clinical lighting. "
        f"The patient wears plain {outfit} everyday clothing and is {_arrival_scene(arrival)}."
    )


def _constraints() -> str:
    return (
        "Highly photorealistic documentary clinical photography, natural skin texture, anatomically correct hands, "
        "medically believable body language, bright natural hospital lighting, patient framed from knees upward with "
        "enough emergency-department context. Synthetic and non-identifiable. No blood or gore. No text, labels, "
        "subtitles, numbers, logos, watermarks, diagnoses, triage levels, vital-sign values, ECG traces, readable "
        "monitor content, arrows, progress bars, symbols, infographic styling, illustration, cartoon, painting, CGI, "
        "3D render, cinematic darkness, glamour photography, smiling stock-photo poses, or medical staff blocking the patient."
    )


def build_prompt(case_data: dict[str, Any]) -> tuple[str, str]:
    timeline = build_visual_timeline(case_data)
    identity = _identity_description(case_data)
    scene = _common_scene(case_data)
    if len(timeline) == 1:
        visual = timeline[0]["visual_state"]
        prompt = (
            "Use case: photorealistic-natural\n"
            "Asset type: patient observation source for an emergency nursing triage training application\n"
            f"Create one wide clinical photograph of a {identity}. {scene} "
            f"Current observable presentation: {_state_description(visual)}. "
            "The posture and facial expression must match the current symptoms without revealing a diagnosis. "
            + _constraints()
        )
        return prompt, "1536x1024"

    state_lines = []
    stage_names = ("Top panel, arrival state", "Middle panel, later state", "Bottom panel, latest state")
    for index, node in enumerate(timeline[:3]):
        state_lines.append(f"{stage_names[index]}: {_state_description(node['visual_state'])}.")
    prompt = (
        "Use case: photorealistic-natural\n"
        "Asset type: three-state patient observation source for an emergency nursing triage training application\n"
        f"Create one vertical three-panel photographic sequence showing the SAME {identity} in all panels. {scene} "
        "Each panel must be a separate wide camera frame stacked vertically with clean horizontal separation and no overlap. "
        "Use the exact same patient face, hair, clothing, arrival equipment, camera angle, focal length, lighting and "
        "emergency-department background in all three panels. The observable condition must become clearly more concerning "
        "from top to bottom while the patient remains consistent with the structured state description. "
        + " ".join(state_lines)
        + " Each panel must remain independently usable after cropping. "
        + _constraints()
    )
    return prompt, "1024x1536"


def write_jobs(output_path: Path, source_dir: Path, skip_existing: bool) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    source_dir.mkdir(parents=True, exist_ok=True)
    jobs: list[dict[str, Any]] = []
    for case_data in _load_cases():
        case_id = str(case_data.get("external_id") or case_data.get("case_id"))
        if skip_existing and (source_dir / f"{case_id}.png").is_file():
            continue
        prompt, size = build_prompt(case_data)
        jobs.append({
            "prompt": prompt,
            "model": "gpt-image-2",
            "quality": "medium",
            "size": size,
            "output_format": "png",
            "out": f"{case_id}.png",
        })
    output_path.write_text(
        "".join(json.dumps(job, ensure_ascii=False) + "\n" for job in jobs),
        encoding="utf-8",
    )
    return len(jobs)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=PROJECT_DIR / "tmp" / "imagegen" / "triage-photo-prompts.jsonl")
    parser.add_argument("--source-dir", type=Path, default=PROJECT_DIR / "output" / "imagegen" / "triage-cases-v1")
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()
    count = write_jobs(args.output, args.source_dir, args.skip_existing)
    print(f"Wrote {count} image generation jobs to {args.output}")


if __name__ == "__main__":
    main()
