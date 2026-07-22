"""Render photorealistic case sources into per-state browser animations.

Input sources are either a single landscape frame for a static case or a
vertical three-panel sequence for a dynamic case. The renderer crops each
state, adds a subtle loop that resembles breathing/camera presence, and emits
PNG, GIF, and animated WebP assets. It never changes clinical case data.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
DEFAULT_SOURCE_DIR = PROJECT_DIR / "output" / "imagegen" / "triage-cases-v1"
DEFAULT_ASSET_DIR = PROJECT_DIR / "frontend" / "public" / "patient-gifs"
CASE_DIRS = (
    BACKEND_DIR / "triage_data" / "cases",
    BACKEND_DIR / "triage_data" / "cases_dynamic",
)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.patient_visual_service import build_visual_timeline  # noqa: E402


OUTPUT_SIZE = (480, 270)
FRAME_COUNT = 10
FRAME_DURATION_MS = 190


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


def _split_source(source: Image.Image, state_count: int) -> list[Image.Image]:
    source = ImageOps.exif_transpose(source).convert("RGB")
    if state_count <= 1:
        return [source]
    panels: list[Image.Image] = []
    for index in range(state_count):
        top = round(index * source.height / state_count)
        bottom = round((index + 1) * source.height / state_count)
        # Remove the generated separator while retaining maximum clinical context.
        inset = max(2, round((bottom - top) * 0.008))
        panels.append(source.crop((0, top + inset, source.width, bottom - inset)))
    return panels


def _fitted_panel(panel: Image.Image) -> Image.Image:
    return ImageOps.fit(
        panel.convert("RGB"),
        OUTPUT_SIZE,
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.48),
    )


def _torso_breath(frame: Image.Image, phase: float, amplitude: float) -> Image.Image:
    width, height = frame.size
    left, top, right, bottom = (
        round(width * 0.25),
        round(height * 0.27),
        round(width * 0.75),
        round(height * 0.94),
    )
    patch = frame.crop((left, top, right, bottom))
    delta = amplitude * (0.5 + 0.5 * math.sin(phase))
    scale_x = 1.0 + delta * 0.004
    scale_y = 1.0 + delta * 0.006
    resized = patch.resize(
        (max(1, round(patch.width * scale_x)), max(1, round(patch.height * scale_y))),
        Image.Resampling.BICUBIC,
    )
    resized = ImageOps.fit(resized, patch.size, method=Image.Resampling.BICUBIC, centering=(0.5, 0.86))
    mask = Image.new("L", patch.size, 0)
    mask_inner = Image.new("L", (max(1, patch.width - 20), max(1, patch.height - 14)), 220)
    mask.paste(mask_inner, (10, 7))
    mask = mask.filter(ImageFilter.GaussianBlur(radius=18))
    output = frame.copy()
    output.paste(resized, (left, top), mask)
    return output


def _animate(panel: Image.Image, visual: dict[str, Any]) -> list[Image.Image]:
    base = _fitted_panel(panel)
    breathing = str(visual.get("breathing") or "regular")
    movement = str(visual.get("movement") or "still")
    amplitude = 1.0
    if breathing == "rapid":
        amplitude = 1.35
    elif breathing == "labored":
        amplitude = 1.7
    if movement in {"restless", "weak"}:
        amplitude += 0.25

    frames: list[Image.Image] = []
    for index in range(FRAME_COUNT):
        phase = 2 * math.pi * index / FRAME_COUNT
        zoom = 1.004 + 0.0025 * (0.5 + 0.5 * math.sin(phase))
        enlarged = base.resize(
            (round(base.width * zoom), round(base.height * zoom)),
            Image.Resampling.LANCZOS,
        )
        x_shift = round(math.sin(phase) * (0.65 if movement == "restless" else 0.25))
        y_shift = round(math.cos(phase) * (0.6 if movement == "weak" else 0.3))
        left = max(0, min(enlarged.width - base.width, (enlarged.width - base.width) // 2 + x_shift))
        top = max(0, min(enlarged.height - base.height, (enlarged.height - base.height) // 2 + y_shift))
        frame = enlarged.crop((left, top, left + base.width, top + base.height))
        frame = _torso_breath(frame, phase, amplitude)
        brightness = 1.0 + 0.006 * math.sin(phase)
        frame = ImageEnhance.Brightness(frame).enhance(brightness)
        frames.append(frame)
    return frames


def _save_state(
    frames: list[Image.Image],
    state_dir: Path,
    state_index: int,
    force: bool = False,
) -> dict[str, Any]:
    state_dir.mkdir(parents=True, exist_ok=True)
    poster_path = state_dir / f"state-{state_index}.png"
    gif_path = state_dir / f"state-{state_index}.gif"
    webp_path = state_dir / f"state-{state_index}.webp"
    if not force and poster_path.is_file() and gif_path.is_file() and webp_path.is_file():
        return {
            "gif": f"/patient-gifs/{state_dir.name}/state-{state_index}.gif",
            "webp": f"/patient-gifs/{state_dir.name}/state-{state_index}.webp",
            "poster": f"/patient-gifs/{state_dir.name}/state-{state_index}.png",
            "gif_bytes": gif_path.stat().st_size,
            "webp_bytes": webp_path.stat().st_size,
        }
    frames[0].save(poster_path, optimize=True)

    palette = frames[0].convert("P", palette=Image.Palette.ADAPTIVE, colors=256)
    gif_frames = [
        frame.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG)
        for frame in frames
    ]
    gif_frames[0].save(
        gif_path,
        save_all=True,
        append_images=gif_frames[1:],
        duration=FRAME_DURATION_MS,
        loop=0,
        optimize=True,
        disposal=1,
    )
    frames[0].save(
        webp_path,
        save_all=True,
        append_images=frames[1:],
        duration=FRAME_DURATION_MS,
        loop=0,
        quality=82,
        method=6,
    )
    return {
        "gif": f"/patient-gifs/{state_dir.name}/state-{state_index}.gif",
        "webp": f"/patient-gifs/{state_dir.name}/state-{state_index}.webp",
        "poster": f"/patient-gifs/{state_dir.name}/state-{state_index}.png",
        "gif_bytes": gif_path.stat().st_size,
        "webp_bytes": webp_path.stat().st_size,
    }


def render(source_dir: Path, asset_dir: Path, force: bool = False) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "version": "triage_patient_photoreal_v2",
        "visual_style": "photorealistic_clinical",
        "source_type": "synthetic_ai_generated",
        "clinical_boundary": "presentation_only_no_diagnosis_or_scoring",
        # Encoders may merge nearly identical micro-motion frames. This is the
        # requested source count; asset QA verifies that every output remains
        # animated instead of requiring an exact post-optimization count.
        "target_frame_count": FRAME_COUNT,
        "minimum_animated_frames": 2,
        "frame_duration_ms": FRAME_DURATION_MS,
        "preferred_format": "webp",
        "fallback_format": "gif",
        "cases": {},
    }
    missing: list[str] = []
    for case_data in _load_cases():
        case_id = str(case_data.get("external_id") or case_data.get("case_id"))
        source_path = source_dir / f"{case_id}.png"
        if not source_path.is_file():
            missing.append(case_id)
            continue
        timeline = build_visual_timeline(case_data)
        with Image.open(source_path) as source:
            panels = _split_source(source, len(timeline))
        entries: list[dict[str, Any]] = []
        for index, (node, panel) in enumerate(zip(timeline, panels)):
            state_dir = asset_dir / case_id
            webp_path = state_dir / f"state-{index}.webp"
            if not force and webp_path.is_file():
                files = _save_state([], state_dir, index, force=False)
            else:
                files = _save_state(_animate(panel, node["visual_state"]), state_dir, index, force=force)
            entries.append({
                "state_index": index,
                "state_id": node.get("state_id") or "initial",
                "minute": int(node.get("minute") or 0),
                **files,
            })
        manifest["cases"][case_id] = {
            "case_name": case_data.get("display_name") or case_data.get("title") or case_id,
            "is_dynamic": len(timeline) > 1,
            "states": entries,
        }
    if missing:
        raise FileNotFoundError(f"Missing photorealistic source images: {', '.join(missing)}")
    asset_dir.mkdir(parents=True, exist_ok=True)
    (asset_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--asset-dir", type=Path, default=DEFAULT_ASSET_DIR)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    manifest = render(args.source_dir, args.asset_dir, force=args.force)
    states = sum(len(case["states"]) for case in manifest["cases"].values())
    gif_bytes = sum(state["gif_bytes"] for case in manifest["cases"].values() for state in case["states"])
    webp_bytes = sum(state["webp_bytes"] for case in manifest["cases"].values() for state in case["states"])
    print(
        f"Rendered {states} photorealistic states for {len(manifest['cases'])} cases "
        f"(GIF {gif_bytes / 1024 / 1024:.1f} MiB, WebP {webp_bytes / 1024 / 1024:.1f} MiB)"
    )


if __name__ == "__main__":
    main()
