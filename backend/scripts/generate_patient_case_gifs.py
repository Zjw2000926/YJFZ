"""Generate one animated patient observation asset for every case state.

The generated GIFs are presentation assets only. They deliberately omit vital
sign values, diagnoses, triage levels, and future-state information. The
current patient state's structured visual vocabulary remains the source of
truth, while this script turns that vocabulary into a deterministic bedside
scene for the browser.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
PUBLIC_DIR = PROJECT_DIR / "frontend" / "public" / "patient-gifs"
CASE_DIRS = (
    BACKEND_DIR / "triage_data" / "cases",
    BACKEND_DIR / "triage_data" / "cases_dynamic",
)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.patient_visual_service import build_visual_timeline  # noqa: E402


WIDTH = 480
HEIGHT = 270
FRAME_COUNT = 10
FRAME_DURATION_MS = 130


def _safe_key(value: Any) -> str:
    key = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "generic")).strip("-.")
    return key or "generic"


def _text(value: Any) -> str:
    if isinstance(value, list):
        return "，".join(str(item) for item in value if item)
    return str(value or "")


def _case_files() -> list[Path]:
    return sorted(path for directory in CASE_DIRS for path in directory.glob("*.json"))


def _load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in _case_files():
        data = json.loads(path.read_text(encoding="utf-8"))
        case_id = _safe_key(data.get("external_id") or data.get("case_id"))
        if case_id in seen:
            continue
        seen.add(case_id)
        cases.append(data)
    return cases


def _seed(case_id: str) -> int:
    return int(hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:12], 16)


def _palette(case_id: str) -> dict[str, tuple[int, int, int]]:
    seed = _seed(case_id)
    shirt_options = (
        (41, 98, 126),
        (62, 103, 81),
        (126, 72, 82),
        (92, 81, 131),
        (119, 92, 45),
        (55, 94, 112),
    )
    accent_options = ((33, 111, 150), (17, 122, 101), (180, 83, 9), (159, 18, 57))
    skin_options = ((239, 193, 154), (215, 160, 116), (188, 128, 88), (242, 207, 174))
    hair_options = ((42, 34, 31), (74, 52, 39), (31, 41, 55), (91, 70, 54))
    return {
        "shirt": shirt_options[seed % len(shirt_options)],
        "accent": accent_options[(seed // 7) % len(accent_options)],
        "skin": skin_options[(seed // 13) % len(skin_options)],
        "hair": hair_options[(seed // 19) % len(hair_options)],
        "trousers": (47 + seed % 18, 55 + seed % 16, 66 + seed % 14),
    }


def _contains(text: str, *terms: str) -> bool:
    return any(term and term in text for term in terms)


def _clinical_kind(case_data: dict[str, Any], state: dict[str, Any]) -> str:
    source = "，".join(
        _text(value)
        for value in (
            case_data.get("title"),
            case_data.get("category"),
            case_data.get("training_focus"),
            state.get("state_name"),
            state.get("appearance"),
            state.get("symptom_description"),
            state.get("chief_complaint"),
        )
        if value
    )
    if _contains(source, "胸痛", "胸闷", "心悸", "心血管"):
        return "chest"
    if _contains(source, "呼吸", "气促", "喘", "哮喘", "低氧", "窒息"):
        return "respiratory"
    if _contains(source, "腹痛", "肚子", "呕吐", "腹泻", "消化"):
        return "abdomen"
    if _contains(source, "孕", "阴道流血", "产妇", "胎"):
        return "maternity"
    if _contains(source, "卒中", "偏瘫", "口角", "言语", "抽搐", "头痛", "神经"):
        return "neurologic"
    if _contains(source, "外伤", "创伤", "骨折", "伤口", "出血", "烧伤"):
        return "trauma"
    if _contains(source, "皮疹", "过敏", "荨麻疹"):
        return "allergy"
    if _contains(source, "眼", "视力"):
        return "eye"
    if _contains(source, "鼻出血", "鼻血"):
        return "nosebleed"
    if _contains(source, "精神", "焦虑", "自伤", "烦躁"):
        return "mental"
    if _contains(source, "发热", "感染", "寒战"):
        return "infection"
    return "general"


def _age_number(profile: dict[str, Any]) -> int:
    match = re.search(r"\d+", _text(profile.get("age")))
    return int(match.group()) if match else 35


def _state_source(case_data: dict[str, Any], state: dict[str, Any]) -> str:
    return "，".join(
        _text(value)
        for value in (
            state.get("state_name"),
            state.get("appearance"),
            state.get("symptom_description"),
            state.get("chief_complaint"),
            state.get("mental_status"),
            case_data.get("patient_profile", {}).get("appearance"),
        )
        if value
    )


def _mix(left: tuple[int, int, int], right: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    amount = max(0.0, min(1.0, amount))
    return tuple(round(a + (b - a) * amount) for a, b in zip(left, right))


def _line(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], fill: Any, width: int = 5) -> None:
    draw.line([(round(x), round(y)) for x, y in points], fill=fill, width=width, joint="curve")


def _draw_room(draw: ImageDraw.ImageDraw, accent: tuple[int, int, int], case_seed: int) -> None:
    draw.rectangle((0, 0, WIDTH, 176), fill=(239, 245, 246))
    draw.rectangle((0, 176, WIDTH, HEIGHT), fill=(214, 225, 226))
    draw.line((0, 176, WIDTH, 176), fill=(157, 176, 180), width=2)
    draw.rounded_rectangle((18, 18, 109, 150), radius=3, fill=(217, 232, 235), outline=(119, 145, 151), width=2)
    draw.ellipse((92, 81, 99, 88), fill=(88, 105, 111))
    draw.rounded_rectangle((346, 31, 453, 102), radius=5, fill=(250, 252, 252), outline=(180, 197, 201), width=2)
    draw.line((359, 67, 440, 67), fill=_mix(accent, (255, 255, 255), 0.35), width=4)
    draw.line((399, 42, 399, 91), fill=_mix(accent, (255, 255, 255), 0.35), width=4)
    stripe = 16 + (case_seed % 22)
    draw.rectangle((0, 166, WIDTH, 171), fill=_mix(accent, (255, 255, 255), 0.55))
    draw.rectangle((119, 122, 153, 171), fill=(232, 238, 239), outline=(155, 173, 177))
    draw.ellipse((130, 132, 142, 144), fill=_mix(accent, (255, 255, 255), 0.25))
    draw.rectangle((119 + stripe // 8, 155, 153 - stripe // 8, 159), fill=(173, 190, 193))


def _draw_chair(draw: ImageDraw.ImageDraw, scene: str, x: float, y: float, scale: float) -> None:
    steel = (91, 108, 116)
    seat = (113, 136, 148)
    if scene == "stretcher":
        draw.rounded_rectangle((x - 73 * scale, y + 38 * scale, x + 76 * scale, y + 57 * scale), radius=5, fill=(213, 226, 229), outline=steel, width=3)
        _line(draw, [(x - 58 * scale, y + 56 * scale), (x - 58 * scale, y + 84 * scale)], steel, 4)
        _line(draw, [(x + 58 * scale, y + 56 * scale), (x + 58 * scale, y + 84 * scale)], steel, 4)
        draw.ellipse((x - 68 * scale, y + 78 * scale, x - 48 * scale, y + 98 * scale), outline=steel, width=4)
        draw.ellipse((x + 48 * scale, y + 78 * scale, x + 68 * scale, y + 98 * scale), outline=steel, width=4)
    elif scene == "wheelchair":
        draw.ellipse((x - 65 * scale, y + 10 * scale, x + 19 * scale, y + 94 * scale), outline=steel, width=max(3, round(5 * scale)))
        draw.ellipse((x + 24 * scale, y + 58 * scale, x + 55 * scale, y + 89 * scale), outline=steel, width=max(2, round(4 * scale)))
        _line(draw, [(x - 24 * scale, y - 24 * scale), (x - 15 * scale, y + 39 * scale), (x + 35 * scale, y + 39 * scale)], seat, max(5, round(8 * scale)))
        _line(draw, [(x - 11 * scale, y + 38 * scale), (x + 22 * scale, y + 72 * scale)], steel, 4)
    else:
        draw.rounded_rectangle((x - 43 * scale, y - 18 * scale, x + 45 * scale, y + 44 * scale), radius=8, fill=(195, 211, 215), outline=steel, width=3)
        draw.rounded_rectangle((x - 50 * scale, y + 32 * scale, x + 52 * scale, y + 53 * scale), radius=6, fill=(177, 198, 203), outline=steel, width=3)
        _line(draw, [(x - 35 * scale, y + 51 * scale), (x - 46 * scale, y + 93 * scale)], steel, 4)
        _line(draw, [(x + 35 * scale, y + 51 * scale), (x + 46 * scale, y + 93 * scale)], steel, 4)


def _draw_patient(
    draw: ImageDraw.ImageDraw,
    case_data: dict[str, Any],
    state: dict[str, Any],
    visual: dict[str, Any],
    palette: dict[str, tuple[int, int, int]],
    progress: float,
    frame: int,
) -> None:
    profile = case_data.get("patient_profile") or {}
    age = _age_number(profile)
    gender = _text(profile.get("gender"))
    source = _state_source(case_data, state)
    kind = _clinical_kind(case_data, state)
    phase = 2 * math.pi * frame / FRAME_COUNT
    base_severity = max(1, min(3, int(visual.get("severity") or 1)))
    if bool(case_data.get("is_dynamic") or case_data.get("case_type") == "dynamic"):
        # Some source states reuse the initial appearance string. Preserve the
        # clinical pose but make the real timeline progression perceptible.
        severity = max(1 + round(progress * 2), base_severity - round((1 - progress) * 2))
    else:
        severity = base_severity
    restless = visual.get("movement") == "restless"
    breathe_rate = 2 if visual.get("breathing") == "rapid" else 1.5 if visual.get("breathing") == "labored" else 1
    breathe = math.sin(phase * breathe_rate)
    sway = math.sin(phase * 1.5) * (4 if restless else 1.2)
    weak_drop = 7 * progress + (5 if visual.get("movement") == "weak" else 0)
    x = 238 + sway
    y = 82 + weak_drop + breathe * (1.2 + severity * 0.45)
    scale = 0.82 if age < 15 else 1.0
    scene = _text(visual.get("scene") or "triage_chair")
    pose = _text(visual.get("pose") or "seated")
    if pose == "lying":
        scene = "stretcher"
    _draw_chair(draw, scene, x, y + 76, scale)

    base_skin = palette["skin"]
    if visual.get("skin") == "pale" or progress > 0.78:
        skin = _mix(base_skin, (244, 241, 230), 0.26 + progress * 0.48)
    elif visual.get("skin") == "cyanotic":
        skin = _mix(base_skin, (151, 164, 207), 0.45)
    elif visual.get("skin") == "flushed":
        skin = _mix(base_skin, (216, 91, 91), 0.3)
    else:
        skin = base_skin

    if pose == "lying":
        body_y = y + 62
        draw.rounded_rectangle((x - 70, body_y - 20, x + 50, body_y + 24), radius=18, fill=palette["shirt"], outline=(41, 55, 62), width=2)
        draw.ellipse((x + 42, body_y - 26, x + 84, body_y + 16), fill=skin, outline=(93, 70, 61), width=2)
        _line(draw, [(x - 55, body_y + 18), (x - 85, body_y + 42)], palette["trousers"], 18)
        return

    torso_width = 53 * scale
    torso_height = (74 + breathe * 2.4) * scale
    torso_top = y + 43 * scale
    torso_box = (x - torso_width / 2, torso_top, x + torso_width / 2, torso_top + torso_height)
    draw.rounded_rectangle(torso_box, radius=16, fill=palette["shirt"], outline=(43, 56, 63), width=2)
    if kind == "maternity":
        draw.ellipse((x - 28 * scale, torso_top + 38 * scale, x + 37 * scale, torso_top + 89 * scale), fill=_mix(palette["shirt"], (255, 255, 255), 0.12), outline=(43, 56, 63), width=2)

    neck_y = y + 36 * scale
    draw.rounded_rectangle((x - 9 * scale, neck_y, x + 9 * scale, neck_y + 14 * scale), radius=4, fill=skin)
    head_r = 25 * scale
    head_x = x - 5 * progress + (-4 * progress if visual.get("movement") == "weak" else 0)
    head_y = y + (13 + 4 * progress) * scale
    draw.ellipse((head_x - head_r, head_y - head_r, head_x + head_r, head_y + head_r), fill=skin, outline=(91, 67, 58), width=2)

    hair = palette["hair"] if age < 62 else _mix(palette["hair"], (210, 214, 214), min(0.82, (age - 55) / 35))
    draw.pieslice((head_x - head_r - 1, head_y - head_r - 2, head_x + head_r + 1, head_y + head_r), 185, 357, fill=hair)
    if gender == "女" and age < 60:
        draw.ellipse((head_x + 18 * scale, head_y - 4 * scale, head_x + 32 * scale, head_y + 32 * scale), fill=hair)

    blink = frame in {4, 9}
    eye_y = head_y + 1 * scale
    eye_color = (49, 54, 58)
    if blink or visual.get("consciousness") in {"drowsy", "unresponsive"}:
        _line(draw, [(head_x - 14 * scale, eye_y), (head_x - 5 * scale, eye_y)], eye_color, 2)
        _line(draw, [(head_x + 5 * scale, eye_y), (head_x + 14 * scale, eye_y)], eye_color, 2)
    else:
        draw.ellipse((head_x - 13 * scale, eye_y - 2, head_x - 7 * scale, eye_y + 4), fill=eye_color)
        draw.ellipse((head_x + 7 * scale, eye_y - 2, head_x + 13 * scale, eye_y + 4), fill=eye_color)
    brow_tilt = 4 if severity >= 2 else 1
    _line(draw, [(head_x - 15 * scale, eye_y - 8), (head_x - 5 * scale, eye_y - 8 + brow_tilt)], (91, 67, 58), 2)
    _line(draw, [(head_x + 5 * scale, eye_y - 8 + brow_tilt), (head_x + 15 * scale, eye_y - 8)], (91, 67, 58), 2)
    mouth_y = head_y + 14 * scale
    if visual.get("breathing") in {"rapid", "labored"} or severity >= 3:
        draw.ellipse((head_x - 5 * scale, mouth_y - 2, head_x + 5 * scale, mouth_y + 7), fill=(116, 62, 62), outline=(74, 51, 51))
    else:
        draw.arc((head_x - 8 * scale, mouth_y - 4, head_x + 8 * scale, mouth_y + 8), 195, 345, fill=(101, 61, 61), width=2)
    if age >= 65:
        draw.arc((head_x - 18 * scale, head_y + 3, head_x - 3 * scale, head_y + 17), 35, 135, fill=(147, 113, 97), width=1)
        draw.arc((head_x + 3 * scale, head_y + 3, head_x + 18 * scale, head_y + 17), 45, 145, fill=(147, 113, 97), width=1)

    shoulder_y = torso_top + 14 * scale
    elbow_y = torso_top + 49 * scale
    hand_radius = 8 * scale
    left_shoulder = (x - torso_width / 2 + 5, shoulder_y)
    right_shoulder = (x + torso_width / 2 - 5, shoulder_y)
    if pose == "clutching_chest" or kind == "chest":
        left_hand = (x + 2 * scale, torso_top + 31 * scale)
        right_hand = (x + 15 * scale, torso_top + 47 * scale)
    elif pose == "guarding_abdomen" or kind in {"abdomen", "maternity"}:
        left_hand = (x - 10 * scale, torso_top + 61 * scale)
        right_hand = (x + 14 * scale, torso_top + 65 * scale)
    elif kind == "neurologic":
        left_hand = (head_x - 22 * scale, head_y + 10 * scale)
        right_hand = (x + 35 * scale, elbow_y + 20 * scale)
    elif kind == "eye":
        left_hand = (head_x - 11 * scale, head_y)
        right_hand = (x + 36 * scale, elbow_y + 17 * scale)
    elif kind == "nosebleed":
        left_hand = (head_x + 1 * scale, head_y + 11 * scale)
        right_hand = (x + 34 * scale, elbow_y + 15 * scale)
    elif pose == "tripod" or kind == "respiratory":
        left_hand = (x - 48 * scale, torso_top + 76 * scale)
        right_hand = (x + 48 * scale, torso_top + 76 * scale)
    else:
        left_hand = (x - 36 * scale, elbow_y + 19 * scale)
        right_hand = (x + 36 * scale, elbow_y + 19 * scale)
    for shoulder, hand in ((left_shoulder, left_hand), (right_shoulder, right_hand)):
        elbow = ((shoulder[0] + hand[0]) / 2 + (3 if hand[0] < x else -3), elbow_y)
        _line(draw, [shoulder, elbow, hand], skin, max(8, round(11 * scale)))
        draw.ellipse((hand[0] - hand_radius, hand[1] - hand_radius, hand[0] + hand_radius, hand[1] + hand_radius), fill=skin, outline=(116, 83, 70), width=1)

    hip_y = torso_top + torso_height - 3
    knee_y = hip_y + 45 * scale
    foot_y = knee_y + 42 * scale
    for side in (-1, 1):
        hip = (x + side * 15 * scale, hip_y)
        knee = (x + side * (25 + 4 * progress) * scale, knee_y)
        foot = (x + side * 34 * scale, foot_y)
        _line(draw, [hip, knee, foot], palette["trousers"], max(11, round(15 * scale)))
        draw.ellipse((foot[0] - 13 * scale, foot[1] - 5 * scale, foot[0] + 13 * scale, foot[1] + 7 * scale), fill=(42, 48, 53))

    if kind == "allergy":
        for dx, dy in ((-16, 24), (12, 35), (-9, 54), (18, 60)):
            draw.ellipse((x + dx - 3, torso_top + dy - 3, x + dx + 3, torso_top + dy + 3), fill=(190, 49, 65))
    if kind == "trauma":
        draw.rounded_rectangle((x - 39 * scale, knee_y - 11 * scale, x - 14 * scale, knee_y + 5 * scale), radius=3, fill=(236, 239, 235), outline=(177, 60, 60), width=2)
    if kind == "infection":
        draw.arc((head_x - 17, head_y - 3, head_x + 17, head_y + 23), 25, 155, fill=(176, 66, 67), width=2)

    sweat_level = 2 if visual.get("perspiration") == "marked" else 1 if visual.get("perspiration") == "mild" else 0
    sweat_level = max(sweat_level, round(progress * 2))
    for index in range(sweat_level + (1 if severity >= 3 else 0)):
        offset = (frame * 3 + index * 13) % 22
        sx = head_x + (head_r + 7 + index * 6) * scale
        sy = head_y - 13 * scale + offset * 0.8
        draw.ellipse((sx - 3, sy - 5, sx + 3, sy + 4), fill=(57, 154, 202))

    if progress >= 0.45:
        distress = (177, 72, 55) if progress < 0.8 else (153, 27, 27)
        radius = 37 + 5 * math.sin(phase)
        draw.arc((x - radius, torso_top + 5, x + radius, torso_top + 76), 205, 263, fill=distress, width=2)
        draw.arc((x - radius, torso_top + 5, x + radius, torso_top + 76), 277, 335, fill=distress, width=2)


def _frame(
    case_data: dict[str, Any],
    state: dict[str, Any],
    visual: dict[str, Any],
    state_index: int,
    state_count: int,
    frame_index: int,
) -> Image.Image:
    case_id = _safe_key(case_data.get("external_id") or case_data.get("case_id"))
    palette = _palette(case_id)
    progress = state_index / max(1, state_count - 1)
    image = Image.new("RGB", (WIDTH, HEIGHT), (239, 245, 246))
    draw = ImageDraw.Draw(image)
    _draw_room(draw, palette["accent"], _seed(case_id))
    _draw_patient(draw, case_data, state, visual, palette, progress, frame_index)
    # A neutral observation frame grounds the animation without revealing an answer.
    draw.rounded_rectangle((12, 235, 468, 260), radius=5, fill=(248, 250, 250), outline=(185, 199, 202), width=1)
    marker_x = 25 + round(progress * 420)
    draw.line((27, 247, 449, 247), fill=(190, 202, 204), width=3)
    draw.ellipse((marker_x - 6, 241, marker_x + 6, 253), fill=palette["accent"], outline=(255, 255, 255), width=2)
    return image


def _save_asset(
    case_data: dict[str, Any],
    state: dict[str, Any],
    visual: dict[str, Any],
    state_index: int,
    state_count: int,
    destination: Path,
) -> tuple[Path, Path]:
    frames = [_frame(case_data, state, visual, state_index, state_count, index) for index in range(FRAME_COUNT)]
    destination.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(destination.with_suffix(".png"), optimize=True)
    frames[0].save(
        destination,
        save_all=True,
        append_images=frames[1:],
        duration=FRAME_DURATION_MS,
        loop=0,
        optimize=True,
        disposal=2,
    )
    return destination, destination.with_suffix(".png")


def generate() -> dict[str, Any]:
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "version": "triage_patient_gifs_v1",
        "frame_count": FRAME_COUNT,
        "frame_duration_ms": FRAME_DURATION_MS,
        "cases": {},
    }
    for case_data in _load_cases():
        case_id = _safe_key(case_data.get("external_id") or case_data.get("case_id"))
        timeline = build_visual_timeline(case_data)
        patient_states = sorted(
            [item for item in case_data.get("patient_states") or [] if isinstance(item, dict)],
            key=lambda item: int(item.get("time_minute") or 0),
        )
        if not patient_states:
            patient_states = [{}]
        entries: list[dict[str, Any]] = []
        for index, node in enumerate(timeline):
            state = patient_states[min(index, len(patient_states) - 1)]
            visual = node["visual_state"]
            gif_path = PUBLIC_DIR / case_id / f"state-{index}.gif"
            gif_path, poster_path = _save_asset(case_data, state, visual, index, len(timeline), gif_path)
            entries.append({
                "state_index": index,
                "state_id": node.get("state_id") or "initial",
                "minute": int(node.get("minute") or 0),
                "gif": "/" + gif_path.relative_to(PROJECT_DIR / "frontend" / "public").as_posix(),
                "poster": "/" + poster_path.relative_to(PROJECT_DIR / "frontend" / "public").as_posix(),
            })
        manifest["cases"][case_id] = {
            "case_name": case_data.get("display_name") or case_data.get("title") or case_id,
            "is_dynamic": bool(case_data.get("is_dynamic") or case_data.get("case_type") == "dynamic"),
            "states": entries,
        }
    (PUBLIC_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


if __name__ == "__main__":
    # Preserve the historical entry point without allowing the former flat
    # illustration renderer to overwrite the approved photorealistic assets.
    from render_patient_photo_gifs import main as render_photorealistic_assets

    render_photorealistic_assets()
