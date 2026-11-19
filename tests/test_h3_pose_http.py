"""H3 pose replace / transfer through the member HTTP route: upload tokens -> queued job -> server graph.

No provider is contacted: membership_env forbids run_job/uploads, and the RunningHub submit is intercepted.
"""
import json

from test_membership_http import membership_env, panel, activate, json_request

PROMPT = "subject_definitions:\n<Subject 1> is <Picture 1>.\nsummary:\nReplace the dancer in <Video 1>."


def tokens(env, workflow, background=False):
    owner = env.users["alice"]["owner_key"]
    issue = env.panel.issue_upload_capability
    media = {"source_video": issue("api/src.mp4", workflow, "source_video", "video", "src.mp4", owner),
             "person_image": issue("api/person.png", workflow, "person_image", "image", "person.png", owner)}
    if background:
        media["background_image"] = issue("api/hall.png", workflow, "background_image", "image", "hall.png", owner)
    return media


def submit(env, workflow, media, params, request_id):
    payload = dict(workflow=workflow, prompt=PROMPT, media=media, params=dict(params, prompt=PROMPT),
                   client_request_id=request_id)
    return json_request(env, "POST", "/api/video-generate", payload, "alice")


def test_replace_queues_with_provider_media_and_builds_the_pose_graph(membership_env, monkeypatch):
    env = membership_env
    activate(env, video_units=20)
    status, body, _ = submit(env, "h3_pose_replace", tokens(env, "h3_pose_replace"),
                             {"mode": "single", "duration": 3, "seed": 7}, "pose-replace-1")
    assert status == 200, body
    job = env.panel._jobs[body["job_id"]]
    assert job["status"] == "queued" and job["membership_reserved"]
    assert job["provider_media"] == {"source_video": "api/src.mp4", "person_image": "api/person.png"}
    assert job["params"]["mode"] == "single" and job["params"]["duration"] == 3 and job["prompt"] == PROMPT

    w = env.panel.WORKFLOWS["h3_pose_replace"]
    graph = env.panel.rh_build_h3_pose_graph(job, w)
    assert graph["10"]["inputs"]["video"] == "api/src.mp4" and graph["10"]["inputs"]["frame_load_cap"] == 72
    assert graph["7"]["inputs"]["image"] == "api/person.png" and graph["9"]["inputs"]["noise_seed"] == 7
    assert "70" not in graph and graph["104"]["inputs"]["prompt"] == PROMPT

    calls = []

    def provider(req, timeout):
        body = json.loads(req.data)
        calls.append(body)
        return {"code": 0, "data": {"taskId": "offline-task"}}

    monkeypatch.setattr(env.panel, "_provider_json_request", provider)
    assert env.panel.rh_submit_h3_pose(job, w) == "offline-task" and len(calls) == 1
    assert calls[0]["workflowId"] == w["rh_workflow_id"] and json.loads(calls[0]["workflow"]) == graph


def test_transfer_background_and_split_segments(membership_env):
    env = membership_env
    activate(env, video_units=20)
    status, body, _ = submit(env, "h3_pose_transfer", tokens(env, "h3_pose_transfer", background=True),
                             {"mode": "split", "duration": 10}, "pose-transfer-1")
    assert status == 200, body
    job = env.panel._jobs[body["job_id"]]
    assert job["provider_media"]["background_image"] == "api/hall.png"
    graph = env.panel.rh_build_h3_pose_graph(job, env.panel.WORKFLOWS["h3_pose_transfer"])
    assert graph["70"]["inputs"]["image"] == "api/hall.png"
    assert graph["104"]["inputs"]["ref_images.ref_image_1"] == ["70", 0] and "204" in graph
    assert graph["10"]["inputs"]["frame_load_cap"] == 240


def test_invalid_requests_are_rejected_before_queueing(membership_env):
    env = membership_env
    activate(env, video_units=20)
    media = tokens(env, "h3_pose_replace")
    assert submit(env, "h3_pose_replace", {"source_video": media["source_video"]}, {"mode": "split", "duration": 3},
                  "pose-missing-person")[0] == 400
    assert submit(env, "h3_pose_replace", media, {"mode": "both", "duration": 3}, "pose-bad-mode")[0] == 400
    assert submit(env, "h3_pose_replace", media, {"mode": "split", "duration": 31}, "pose-too-long")[0] == 400
    other = tokens(env, "h3_pose_transfer")
    assert submit(env, "h3_pose_replace", other, {"mode": "split", "duration": 3}, "pose-wrong-token")[0] == 400
    assert not [j for j in env.panel._jobs.values() if j.get("workflow", "").startswith("h3_pose")]


def test_redo_keeps_media_prompt_and_settings(membership_env):
    env = membership_env
    activate(env, video_units=20)
    status, body, _ = submit(env, "h3_pose_replace", tokens(env, "h3_pose_replace"),
                             {"mode": "single", "duration": 3}, "pose-redo-original")
    assert status == 200, body
    job = env.panel._jobs[body["job_id"]]
    job.update(status="error", provider_status="FAILED", video_queued=False, error="offline failure")
    status, body, _ = json_request(env, "POST", "/api/video-generate",
                                   dict(redo_job_id=job["id"], client_request_id="pose-redo"), "alice")
    assert status == 200, body
    child = env.panel._jobs[body["job_id"]]
    assert child["provider_media"] == job["provider_media"] and child["prompt"] == job["prompt"]
    assert child["params"]["mode"] == "single" and child["params"]["duration"] == 3


def test_workflow_api_exposes_six_builtin_prompt_presets(membership_env):
    import pathlib
    import re
    panel = membership_env.panel
    docs = pathlib.Path(__file__).resolve().parents[1] / "docs" / "h3-pose" / "prompts" / "预设模板.json"
    expected = json.loads(docs.read_text(encoding="utf-8"))
    sections = ["subject_definitions", "summary", "retention_analysis", "detailed_description",
                "overall_soundscape", "non_diegetic_music"]
    for workflow in ("h3_pose_replace", "h3_pose_transfer"):
        presets = panel.public_workflow(panel.WORKFLOWS[workflow])["prompt_presets"]
        assert presets == expected[workflow] and len(presets) == 6
        for preset in presets:
            assert set(preset) == {"name", "prompt"} and 0 < len(preset["name"]) <= 24
            assert re.findall(r"^([a-z_]+):$", preset["prompt"], re.M) == sections
            assert ("<Picture 2>" in preset["prompt"]) == (preset["name"].endswith("有背景图"))
    assert all(panel.public_workflow(w)["prompt_presets"] == [] for w in panel.WORKFLOWS.values()
               if not w["id"].startswith("h3_pose"))
    clean = panel.public_prompt_presets
    assert clean(None) == [] and clean("x") == []
    rows = [{"name": "n" * 30, "prompt": "p", "secret": 1}, {"name": "blank", "prompt": "  "}, "bad"] + \
           [{"name": str(i), "prompt": "q"} for i in range(6)]
    assert clean(rows) == [{"name": "n" * 24, "prompt": "p"}, {"name": "0", "prompt": "q"},
                           {"name": "1", "prompt": "q"}, {"name": "2", "prompt": "q"}]
