import json
import pathlib

import h3_pose_workflow as h3

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_lengths_are_17k_plus_5():
    for frames in (1, 5, 6, 120, 121, 124, 242, 720):
        n = h3.valid_length(frames)
        assert n >= frames and (n - 5) % 17 == 0


def test_split_segments_cover_clip():
    segs = h3.plan_segments(242, "split")
    assert [s[0] for s in segs] == [0, 121]
    assert sum(s[2] for s in segs) == 242
    assert h3.plan_segments(242, "single") == [(0, 243, 242)]


def test_graph_matches_measured_reference_graph():
    ref = json.loads((ROOT / "docs/h3-pose/workflows/H3_人物替换_split.api.json").read_text(encoding="utf-8"))
    g = h3.build_graph("replace", "split", ref["10"]["inputs"]["video"], ref["7"]["inputs"]["image"],
                       ref["104"]["inputs"]["prompt"], ref["10"]["inputs"]["frame_load_cap"],
                       seed=ref["9"]["inputs"]["noise_seed"], filename_prefix=ref["91"]["inputs"]["filename_prefix"])
    # Since 2026-11-18 the reference video is the scaled frames (cheaper); everything else is unchanged.
    for seg in ("104", "204"):
        assert g[seg]["inputs"].pop("ref_videos.ref_video_0") == [str(int(seg) - 3), 0]
        assert ref[seg]["inputs"].pop("ref_videos.ref_video_0") == [str(int(seg) - 4), 0]
    assert g == ref


def test_background_becomes_second_reference_image():
    g = h3.build_graph("transfer", "single", "v.mp4", "p.png", "six-section prompt", 120, background="bg.png")
    ref = g["104"]["inputs"] if "104" in g else next(r["inputs"] for r in g.values()
                                                     if r["class_type"] == "MiniMaxH3ReferenceToVideo")
    assert ref["ref_images.ref_image_1"] == ["70", 0]
    assert g["70"]["inputs"]["image"] == "bg.png"


def test_key_file_wins_over_stale_env(tmp_path):
    key_file = tmp_path / "k.txt"
    key_file.write_text("new-key\n", encoding="utf-8")
    env = {"RUNNINGHUB_API_KEY": "old-key", "RUNNINGHUB_API_KEY_FILE": str(key_file)}
    assert h3.load_rh_key(env) == "new-key"
    assert h3.load_rh_key({"RUNNINGHUB_API_KEY": "old-key"}) == "old-key"
    assert h3.load_rh_key({"RUNNINGHUB_API_KEY_FILE": str(tmp_path / "missing")}) == ""


def test_config_registers_both_modes():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    rows = {w["id"]: w for w in cfg["workflows"]}
    for wid, task in (("h3_pose_replace", "replace"), ("h3_pose_transfer", "transfer")):
        w = rows[wid]
        assert w["kind"] == "video" and w["h3_pose_task"] == task
        assert [o["value"] for o in w["rh_params"]["mode"]["options"]] == ["split", "single"]
        assert w["rh_params"]["prompt"]["required"] is True and "<Picture 1>" in w["rh_params"]["prompt"]["default"]
        assert w["rh_media"]["source_video"]["required"] and w["rh_media"]["person_image"]["required"]
    assert rows["h3_pose_transfer"]["rh_media"]["background_image"]["required"] is False
