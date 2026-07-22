import json
from pathlib import Path

from PIL import Image, ImageChops


PROJECT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_DIR / "backend"
ASSET_DIR = PROJECT_DIR / "frontend" / "public" / "patient-gifs"


def _case_documents():
    paths = sorted((BACKEND_DIR / "triage_data" / "cases").glob("*.json"))
    paths += sorted((BACKEND_DIR / "triage_data" / "cases_dynamic").glob("*.json"))
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def test_patient_visual_manifest_covers_every_case_and_current_state():
    manifest = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))
    cases = _case_documents()

    assert manifest["version"] == "triage_patient_photoreal_v2"
    assert manifest["visual_style"] == "photorealistic_clinical"
    assert manifest["source_type"] == "synthetic_ai_generated"
    assert manifest["preferred_format"] == "webp"
    assert manifest["fallback_format"] == "gif"
    assert set(manifest["cases"]) == {item["external_id"] for item in cases}
    for case in cases:
        expected_states = len(case.get("patient_states") or []) or 1
        actual_states = manifest["cases"][case["external_id"]]["states"]
        assert len(actual_states) == expected_states
        assert [item["state_index"] for item in actual_states] == list(range(expected_states))


def test_all_patient_visuals_have_animated_webp_gif_and_reduced_motion_poster():
    manifest = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))

    for case in manifest["cases"].values():
        for state in case["states"]:
            gif_path = PROJECT_DIR / "frontend" / "public" / state["gif"].lstrip("/")
            webp_path = PROJECT_DIR / "frontend" / "public" / state["webp"].lstrip("/")
            poster_path = PROJECT_DIR / "frontend" / "public" / state["poster"].lstrip("/")
            assert gif_path.is_file()
            assert webp_path.is_file()
            assert poster_path.is_file()
            for animation_path in (gif_path, webp_path):
                image = Image.open(animation_path)
                assert image.size == (480, 270)
                assert image.n_frames >= manifest["minimum_animated_frames"]
                image.seek(0)
                first_frame = image.convert("RGB").copy()
                image.seek(1)
                second_frame = image.convert("RGB").copy()
                assert ImageChops.difference(first_frame, second_frame).getbbox() is not None
                image.close()


def test_every_case_has_a_visually_distinct_baseline_asset():
    manifest = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))
    baseline_files = [
        PROJECT_DIR / "frontend" / "public" / case["states"][0]["gif"].lstrip("/")
        for case in manifest["cases"].values()
    ]

    assert len({path.read_bytes() for path in baseline_files}) == len(baseline_files)


def test_dynamic_case_uses_distinct_visual_for_each_real_timeline_node():
    manifest = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))
    states = manifest["cases"]["TRIAGE-002"]["states"]

    assert [item["minute"] for item in states] == [0, 8, 15]
    assert len({item["gif"] for item in states}) == 3
    assert len({item["webp"] for item in states}) == 3
    assert len({(PROJECT_DIR / "frontend" / "public" / item["gif"].lstrip("/")).read_bytes() for item in states}) == 3
    assert len({(PROJECT_DIR / "frontend" / "public" / item["webp"].lstrip("/")).read_bytes() for item in states}) == 3
