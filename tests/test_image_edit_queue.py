import copy
import time
import pytest
from test_server_review_regressions import panel, SESSION_ID, running_server, json_request, session_cookie


def submit(panel, httpd, request='image-edit-test-1'):
    workflow = panel.WORKFLOWS['qwen21_wardrobe']
    media = {key: panel.issue_upload_capability('api/'+key+'.png', workflow['id'], key,
             'image', key+'.png', SESSION_ID) for key in workflow['rh_media']}
    return json_request(httpd, 'POST', '/api/image-edit-generate', {
        'workflow': workflow['id'], 'params': {'prompt': 'change clothing only', 'seed': '23'},
        'media': media, 'client_request_id': request,
        'selection_snapshot': {'media_names': {'person': 'person.png', 'clothing': 'dress.png'}},
    }, cookie=session_cookie(panel))


@pytest.mark.parametrize('terminal', ['done', 'error', 'cancelled'])
def test_image_queue_redo_restores_both_images_prompt_and_settings(panel, terminal):
    with running_server(panel) as httpd:
        status, body, _ = submit(panel, httpd)
        assert status == 200, body
        original = panel._jobs[body['job_id']]
        assert original['style_id'] == 'realism' and original['status'] == 'queued'
        assert original['params']['seed'] == 23
        assert set(original['provider_media']) == {'person', 'clothing'}
        nodes = panel.rh_build_generic_node_info(original, panel.WORKFLOWS[original['workflow']])
        by_node = {row['nodeId']: row['fieldValue'] for row in nodes if row['fieldName']=='image'}
        assert by_node == {'470': 'api/person.png', '475': 'api/clothing.png'}
        original.update(status=terminal, provider_status={'done':'SUCCESS','error':'FAILED','cancelled':'CANCELLED'}[terminal])
        status, result, _ = json_request(httpd, 'POST', '/api/image-edit-generate', {
            'redo_job_id': original['id'], 'client_request_id': 'image-redo-request-1',
        }, cookie=session_cookie(panel))
        assert status == 200, result
        child = panel._jobs[result['job_id']]
        assert child['params']['prompt'] == original['params']['prompt']
        assert child['params']['seed'] != original['params']['seed']
        assert child['provider_media'] == original['provider_media']
        assert child['media'] == original['media']
        assert child['selection_snapshot']['media_names'] == original['selection_snapshot']['media_names']
        assert child['queue_media_expires'] == original['queue_media_expires']
        status, again, _ = json_request(httpd, 'POST', '/api/image-edit-generate', {
            'redo_job_id': original['id'], 'client_request_id': 'image-redo-request-1',
        }, cookie=session_cookie(panel))
        assert status == 200 and again['job_id'] == child['id']
        assert not panel.video_queue_snapshot(SESSION_ID)['jobs']
        assert len(panel.video_queue_snapshot(SESSION_ID, 'realism')['jobs']) == 2
        status, _, _ = json_request(httpd, 'POST', '/api/image-edit-queue', {
            'job_id': child['id'], 'revision': 0, 'action': 'cancel',
        }, cookie=session_cookie(panel, 'other-image-user-1234567890'))
        assert status == 404 and child['status'] == 'queued'
        status, _, _ = json_request(httpd, 'POST', '/api/video-queue', {
            'job_id': child['id'], 'revision': 0, 'action': 'cancel',
        }, cookie=session_cookie(panel))
        assert status == 404 and child['status'] == 'queued'
        panel.edit_video_queue(SESSION_ID, {'job_id':child['id'], 'revision':0, 'action':'cancel'}, 'realism')
        assert child['status'] == 'cancelled'


def test_image_history_cursor_and_clear_keep_waiting_jobs(panel):
    with running_server(panel) as httpd:
        status, body, _ = submit(panel, httpd)
        assert status == 200
        queued = panel._jobs[body['job_id']]
        for i in range(35):
            job = dict(queued, id=f'{i:012x}', status='error', provider_status='FAILED', created=time.time()-100-i)
            panel._jobs[job['id']] = job
        first = panel.scoped_history_jobs(list(panel._jobs.values()), 'realism', limit=20)
        last = first[-1]
        second = panel.scoped_history_jobs(list(panel._jobs.values()), 'realism', limit=20, before=(last['created'], last['id']))
        assert len(first) == 20 and len(second) == 16
        assert not set(j['id'] for j in first) & set(j['id'] for j in second)
        result = panel.clear_video_ui(SESSION_ID, 'errors', 'realism')
        assert len(result['cleared_ids']) == 35
        assert queued['status'] == 'queued' and not queued.get('task_cleared')


def test_image_redo_expired_media_and_running_task_rejected(panel):
    with running_server(panel) as httpd:
        status, body, _ = submit(panel, httpd)
        assert status == 200
        original = panel._jobs[body['job_id']]
        for state, expected in [('running',409), ('done',410)]:
            original.update(status=state, provider_status='RUNNING' if state=='running' else 'SUCCESS', queue_media_expires=0)
            status, _, _ = json_request(httpd, 'POST', '/api/image-edit-generate', {
                'redo_job_id': original['id'], 'client_request_id':'image-invalid-redo-'+state,
            }, cookie=session_cookie(panel))
            assert status == expected


def completed_image_edit(panel, workflow_id='qwen21_wardrobe'):
    workflow = panel.WORKFLOWS[workflow_id]
    media = {key: key + '.png' for key in workflow.get('rh_media', {})}
    params = {key: 'Restore this image configuration' for key in ('prompt', 'instruction', 'requirements')
              if key in workflow.get('rh_params', {})}
    _, params = panel.normalize_rh_workflow_inputs(workflow, media, params)
    job = dict(id='aabbcc123456', workflow=workflow_id, wf_name=workflow['name'],
               style_id='realism', generation_backend='cloud', status='done',
               provider_status='SUCCESS', created=time.time() - 100, params=params,
               media=media, provider_media={key: 'api/private-' + name for key, name in media.items()},
               queue_media_expires=time.time() + 300,
               request_session_hash=panel._session_hash(SESSION_ID), images=[])
    panel._jobs[job['id']] = job
    return job


@pytest.mark.parametrize('workflow_id', ['qwen21_wardrobe', 'realcomic', 'realism_4k_text'])
def test_image_edit_redo_draft_preserves_owner_ttl_and_never_enqueues(panel, monkeypatch, workflow_id):
    original = completed_image_edit(panel, workflow_id)
    before = copy.deepcopy(panel._jobs)

    def forbidden(*args, **kwargs):
        pytest.fail('Reading an image-edit draft must not enqueue or contact a provider')

    for name in ('dispatch_video_queue', 'run_job', 'rh_submit', 'rh_submit_ai_app',
                 'rh_submit_single_image_graph'):
        monkeypatch.setattr(panel, name, forbidden)
    workflow = panel.WORKFLOWS[workflow_id]
    with running_server(panel) as httpd:
        for path in ('/api/image-edit-redo-draft?job_id=', '/api/image-edit-redo-draft/'):
            status, draft, _ = json_request(httpd, 'GET', path + original['id'], cookie=session_cookie(panel))
            assert status == 200, draft
            assert draft['workflow'] == workflow_id
            assert draft['params'] == panel.public_job_params(original)
            assert draft['expires'] == original['queue_media_expires']
            assert 'api/private-' not in str(draft)
            tokens = {key: item['token'] for key, item in draft['media'].items()}
            resolved, names = panel.resolve_upload_capabilities(workflow, tokens, SESSION_ID, draft['params'])
            assert resolved == original['provider_media'] and names == original['media']
            for token in tokens.values():
                saved = panel._upload_capabilities[panel._upload_token_hash(token)]
                assert saved['expires'] == original['queue_media_expires']
            if tokens:
                with pytest.raises(ValueError, match='session mismatch'):
                    panel.resolve_upload_capabilities(workflow, tokens, 'other-owner-session-123456', draft['params'])
        assert panel._jobs == before


def test_image_edit_redo_draft_rejects_nonowner_wrong_page_and_unresolved_jobs(panel):
    original = completed_image_edit(panel)
    with running_server(panel) as httpd:
        path = '/api/image-edit-redo-draft?job_id=' + original['id']
        status, _, _ = json_request(httpd, 'GET', path,
                                    cookie=session_cookie(panel, 'other-owner-session-123456'))
        assert status == 404
        status, _, _ = json_request(httpd, 'GET', '/api/image-edit-redo-draft', cookie=session_cookie(panel))
        assert status == 404
        status, _, _ = json_request(httpd, 'GET', '/api/video-redo-draft?job_id=' + original['id'],
                                    cookie=session_cookie(panel))
        assert status == 409
        for state in ('queued', 'running', 'recovering'):
            original['status'] = state
            status, body, _ = json_request(httpd, 'GET', path, cookie=session_cookie(panel))
            assert status == 409 and '暂不能重做' in body['error']
        original.update(status='done', style_id='video', workflow='h3_edit_n')
        status, body, _ = json_request(httpd, 'GET', path, cookie=session_cookie(panel))
        assert status == 409 and '所属工作台' in body['error']
        original['style_id'] = 'realism'
        status, body, _ = json_request(httpd, 'GET', path, cookie=session_cookie(panel))
        assert status == 409 and '图片编辑工作流' in body['error']
    assert list(panel._jobs) == [original['id']]
    assert not panel._upload_capabilities


def test_expired_image_edit_redo_draft_restores_params_without_reissuing_media(panel):
    original = completed_image_edit(panel)
    original['queue_media_expires'] = time.time() - 10
    before = copy.deepcopy(original)
    with running_server(panel) as httpd:
        status, draft, _ = json_request(httpd, 'GET', '/api/image-edit-redo-draft?job_id=' + original['id'],
                                        cookie=session_cookie(panel))
    assert status == 200 and draft['expired'] is True
    assert draft['params'] == panel.public_job_params(original)
    for key, item in draft['media'].items():
        assert item['filename'] == original['media'][key]
        assert item['expires'] == original['queue_media_expires']
        assert item['expired'] is True and item['valid'] is False and item['token'] is None
    assert not panel._upload_capabilities
    assert panel._jobs == {original['id']: before}
