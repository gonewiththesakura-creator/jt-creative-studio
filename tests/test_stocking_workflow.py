"""Unit tests for V6 anime stocking physical material rendering & creator postprocess."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
import stocking_workflow


def test_stocking_graph_all_combinations_valid():
    for preset_id, spec in stocking_workflow.STOCKING_PRESETS.items():
        for level in stocking_workflow.DENOISE_OFFSETS:
            for protect_face in (True, False):
                g = stocking_workflow.build_graph(
                    "sample_anime.png",
                    preset_id=preset_id,
                    user_prompt="keep lavender ribbon",
                    protect_face=protect_face,
                    denoise_level=level,
                    seed=123456,
                )
                assert "8" in g and g["8"]["class_type"] == "LoadImage"
                assert g["8"]["inputs"]["image"] == "sample_anime.png"
                assert "91" in g and g["91"]["class_type"] == "SaveImage"
                if spec["use_captioner"]:
                    assert "14" in g and g["14"]["class_type"] == "RH_Captioner"
                    assert "140" in g and g["140"]["class_type"] == "easy promptConcat"
                else:
                    assert "14" not in g
                # V7 masked stocking-only blend: no FaceDetailer, no miaomiaoRealskin;
                # SAM stocking mask eroded inward (-5) + soft feather (2) + ImageCompositeMasked + ImageBlend.
                assert "55" not in g and "20" not in g
                assert g["62"]["class_type"] == "GroundingDinoSAMSegment (segment anything)"
                assert g["63"]["class_type"] == "GrowMask" and g["63"]["inputs"]["expand"] == -5
                assert g["65"]["class_type"] == "ImageBlur" and g["65"]["inputs"]["blur_radius"] == 2
                assert g["67"]["class_type"] == "ImageCompositeMasked"
                assert g["67"]["inputs"]["destination"] == ["8", 0]
                assert g["68"]["class_type"] == "ImageBlend"
                assert g["68"]["inputs"]["blend_factor"] == stocking_workflow.BLEND_FACTORS[level]
                assert g["91"]["inputs"]["images"] == ["68", 0]
                for nid, node in g.items():
                    for k, val in node["inputs"].items():
                        if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str):
                            assert val[0] in g, f"Dangling link {val} in {nid}.{k}"


def test_public_workflow_exposes_anime_stocking_render():
    assert "anime_stocking_render" in server.WORKFLOWS
    w = server.WORKFLOWS["anime_stocking_render"]
    assert w["kind"] == "rh_workflow"
    assert w.get("stocking_render") is True
    pw = server.public_workflow(w)
    preset_param = pw["rh_params"]["stocking_preset"]
    assert preset_param["ui_style"] == "chips"
    assert preset_param["default"] == "auto_preserve"
    option_values = [o["value"] for o in preset_param["options"]]
    assert option_values == [
        "auto_preserve",
        "5d_mocha_nude",
        "15d_milk_white",
        "15d_aurora_black",
        "25d_ash_gray",
        "50d_velvet_black",
    ]


def test_rh_build_stocking_graph_uses_deterministic_seed():
    w = server.WORKFLOWS["anime_stocking_render"]
    job = {
        "id": "job123",
        "provider_media": {"source_image": "rh_uploaded_abc.png"},
        "params": {
            "stocking_preset": "15d_aurora_black",
            "denoise_level": "standard",
            "protect_face": True,
            "prompt": "",
            "seed": -1,
        },
    }
    g1 = server.rh_build_stocking_graph(job, w)
    g2 = server.rh_build_stocking_graph(job, w)
    assert g1["18"]["inputs"]["seed"] == g2["18"]["inputs"]["seed"]
    assert g1["18"]["inputs"]["seed"] >= 0
    assert g1["8"]["inputs"]["image"] == "rh_uploaded_abc.png"
