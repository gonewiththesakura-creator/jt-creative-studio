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
    # The merged entry carries short hints (appended as 补充要求), not full six-section templates.
    merged = panel.public_workflow(panel.WORKFLOWS["h3_pose"])["prompt_presets"]
    assert [p["name"] for p in merged] == ["舞蹈大动作", "口播近景", "礼服薄纱", "整套换装", "多人只换主角", "保持原镜头节奏"]
    for preset in merged:
        assert set(preset) == {"name", "prompt"} and len(preset["name"]) <= 8 and 0 < len(preset["prompt"]) <= 120
        assert "<" not in preset["prompt"] and ">" not in preset["prompt"] and not h3.is_six_section(preset["prompt"])
    assert all(panel.public_workflow(w)["prompt_presets"] == [] for w in panel.WORKFLOWS.values()
               if not w["id"].startswith("h3_pose"))
    clean = panel.public_prompt_presets
    assert clean(None) == [] and clean("x") == []
    rows = [{"name": "n" * 30, "prompt": "p", "secret": 1}, {"name": "blank", "prompt": "  "}, "bad"] + \
           [{"name": str(i), "prompt": "q"} for i in range(6)]
    assert clean(rows) == [{"name": "n" * 24, "prompt": "p"}, {"name": "0", "prompt": "q"},
                           {"name": "1", "prompt": "q"}, {"name": "2", "prompt": "q"}]


import pytest
import h3_pose_workflow as h3


@pytest.mark.parametrize('workflow,keep,background', [('h3_pose',True,True),('h3_pose',False,True),
    ('h3_pose',False,False),('h3_pose_replace',True,False),('h3_pose_transfer',False,False)])
@pytest.mark.parametrize('hint_kind', ['empty', 'line', 'template', 'preset', 'short', 'concrete'])
def test_two_stage_pose(membership_env, monkeypatch, workflow, keep, background, hint_kind):
    panel = membership_env.panel
    w = panel.WORKFLOWS[workflow]
    hint = {'empty':'', 'line':'手部清晰', 'template':panel.WORKFLOWS['h3_pose_replace']['rh_params']['prompt']['default'],
            'preset':panel.WORKFLOWS['h3_pose_transfer']['prompt_presets'][0]['prompt'],
            'short':panel.WORKFLOWS['h3_pose']['prompt_presets'][0]['prompt'],
            'concrete':h3.compose_prompt('replace', {'person':'短发白衣', 'target':'银发蓝裙'})}[hint_kind]
    job = dict(id='offline', workflow=workflow, params=dict(prompt=hint, keep_background=keep, duration=3),
               provider_media=dict(source_video='v.mp4', person_image='p.png', **({'background_image':'bg.png'} if background else {})))
    # Old schemas require prompt; their defaults also enter the automatic path.
    if not hint and workflow != 'h3_pose':
        job['params'].pop('prompt')
        hint = w['rh_params']['prompt']['default']
    submitted = []
    def provider(req, timeout):
        graph = json.loads(json.loads(req.data)['workflow'])
        submitted.append(graph)
        return {'code':0, 'data':{'taskId':'describe' if '40' in graph else 'video'}}
    monkeypatch.setattr(panel, '_provider_json_request', provider)
    monkeypatch.setattr(panel, 'save_jobs', lambda: None)
    def wait(job, task_id, *args):
        assert job.get('rh_task_id') == (None if task_id == 'describe' else 'video')
        if task_id == 'describe':
            job['h3_describe_points'] = '6.5'
        else:
            job['h3_video_points'] = '65.3'
        panel.rh_total_h3_billing(job)
        return [{'url':'https://rh-images.xiaomy.net/result.mp4'}]
    monkeypatch.setattr(panel, '_rh_wait_task', wait)
    monkeypatch.setattr(panel, 'rh_output_details', lambda tid: [{'fileUrl':'https://rh-images.xiaomy.net/h3desc_target.txt'}])
    monkeypatch.setattr(panel, 'rh_download_h3_description', lambda url:'银发蓝裙')
    panel.rh_run_h3_pose(job,w)
    auto = hint_kind != 'concrete'
    assert len(submitted) == (2 if auto else 1)
    task = w.get('h3_pose_task') or ('replace' if keep else 'transfer')
    graph = submitted[-1]
    assert ('70' in graph) == (task == 'transfer' and background)
    assert ('73' in graph) == (task == 'transfer' and not background)
    assert graph['103']['inputs']['end_percent'] == h3.CONTROL_END
    assert graph['102']['inputs']['detect_face'] == 'enable'
    expected = h3.compose_prompt(task, h3.parse_descriptions({'target':'银发蓝裙'}), hint=hint,
                                  has_background=task == 'transfer') if auto else hint
    assert graph['104']['inputs']['prompt'] == job['h3_prompt'] == expected
    if hint_kind == 'short':
        assert '补充要求：' + hint + '。' in job['h3_prompt']
    assert job['rh_points'] == ('71.8' if auto else '65.3')


@pytest.mark.parametrize('failure', ['task', 'target', 'transport'])
def test_description_failure_never_submits_video(membership_env, monkeypatch, failure):
    panel = membership_env.panel
    w = panel.WORKFLOWS['h3_pose']
    job = dict(id='offline', params={}, provider_media=dict(source_video='v', person_image='p'))
    calls = []
    def submit(job,w,graph,describe=False):
        assert describe
        calls.append(graph)
        if failure == 'transport': raise RuntimeError('uncertain')
        job['h3_describe_task_id'] = 'describe'
        return 'describe'
    def wait(job,*args):
        job['h3_describe_points'] = '6.5'
        panel.rh_total_h3_billing(job)
        if failure == 'task': raise panel.ProviderTaskFailed('failed')
        return [{}]
    monkeypatch.setattr(panel,'rh_submit_h3_pose_graph',submit)
    monkeypatch.setattr(panel,'_rh_wait_task',wait)
    monkeypatch.setattr(panel,'rh_output_details',lambda tid:[])
    with pytest.raises(panel.ProviderTaskFailed,match='提示词自动生成失败，未提交视频生成（未扣视频积分）'):
        panel.rh_run_h3_pose(job,w)
    assert len(calls) == 1 and not job.get('rh_task_id')
    if failure != 'transport': assert job['rh_points'] == '6.5'


def test_query_stage_billing_is_idempotent(membership_env,monkeypatch):
    panel = membership_env.panel
    job = {'h3_describe_task_id':'describe'}
    def provider(req,timeout):
        tid = json.loads(req.data)['taskId']
        return dict(status='SUCCESS',results=[{}],usage=dict(settleMode='POINT',chargedPoint='6.5' if tid=='describe' else '65.3'))
    monkeypatch.setattr(panel,'_provider_json_request',provider)
    for tid in ('describe','describe','video','video'):
        panel.rh_query(tid,job)
    assert job['h3_describe_points']=='6.5' and job['h3_video_points']=='65.3' and job['rh_points']=='71.8'


@pytest.mark.parametrize('status',['running','recovering'])
def test_restart_description_is_failed_without_video(membership_env,monkeypatch,status):
    panel = membership_env.panel
    jobs = {'interrupted':dict(id='interrupted',status=status,generation_backend='cloud',h3_describe_task_id='describe')}
    monkeypatch.setattr(panel,'_load_json_object',lambda *args:jobs)
    monkeypatch.setattr(panel,'save_jobs',lambda:None)
    monkeypatch.setattr(panel,'_provider_json_request',lambda *args,**kwargs:pytest.fail('startup must not submit'))
    panel.load_jobs()
    job = jobs['interrupted']
    assert job['status']=='error' and not job.get('rh_task_id') and not job['queue_hold']
    assert '未提交视频生成' in job['error']


@pytest.mark.parametrize('keep', [True, False])
def test_combined_empty_prompt_admission_and_old_tokens(membership_env, keep):
    env = membership_env
    activate(env, video_units=20)
    media = tokens(env, 'h3_pose_transfer', background=True)
    status, body, _ = json_request(env, 'POST', '/api/video-generate', dict(
        workflow='h3_pose', prompt='', media=media,
        params=dict(prompt='', keep_background=keep, duration=3),
        client_request_id='merged-empty-' + str(keep)), 'alice')
    assert status == 200, body
    job = env.panel._jobs[body['job_id']]
    assert job['params']['keep_background'] is keep and job['prompt'] == ''
    assert ('background_image' in job['provider_media']) is (not keep)
    job['h3_prompt'] = 'generated full prompt'
    status, detail, _ = json_request(env, 'GET', '/api/job/' + job['id'], None, 'alice')
    assert status == 200 and detail['h3_prompt'] == job['h3_prompt']


def test_description_backfill_preserves_failed_state(membership_env, monkeypatch):
    panel = membership_env.panel
    job = dict(status='error', provider_status='DESCRIBE_INTERRUPTED', h3_describe_task_id='describe')
    monkeypatch.setattr(panel, 'save_jobs', lambda: None)
    monkeypatch.setattr(panel, '_provider_json_request', lambda *args, **kwargs: dict(
        status='SUCCESS', results=[{}], usage=dict(settleMode='POINT', chargedPoint='6.5')))
    assert panel.backfill_rh_coins(job) == '6.5'
    assert job['status'] == 'error' and job['provider_status'] == 'DESCRIBE_INTERRUPTED'
    assert not job.get('rh_task_id') and job['h3_describe_points'] == '6.5'


@pytest.mark.parametrize('url', ['http://rh-images.xiaomy.net/a.txt', 'https://evil.test/a.txt',
    'https://runninghub.ai.evil.test/a.txt', 'https://user:password@rh-images.xiaomy.net/a.txt'])
def test_description_url_boundary(membership_env, monkeypatch, url):
    import membership_media
    import urllib.parse
    # Background threads (ComfyUI websocket) share socket.getaddrinfo: fail lookups with an ordinary
    # network error instead of pytest.fail, then prove the description host itself was never resolved.
    lookups = []
    def no_dns(host, *args, **kwargs):
        lookups.append(host)
        raise OSError('DNS disabled in this test')
    monkeypatch.setattr(membership_media.socket, 'getaddrinfo', no_dns)
    with pytest.raises(ValueError):
        membership_env.panel.rh_download_h3_description(url)
    assert urllib.parse.urlsplit(url).hostname not in lookups
