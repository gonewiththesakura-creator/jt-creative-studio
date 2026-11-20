"""2026-11-20 regression: creator results refined by the V6 stocking pass stayed blank.

Live evidence (job a2ec4b12eaa5): the job was done with four refined PNGs of
7.5-8.1 MB, and every /api/rh-preview answered 502 after 25 s because the
preview downloaded its original inside the request with a 25 s cap. Each
retry started again from zero, so a new result never reached the cache.
"""
import threading
import time

import pytest

from test_membership_http import request, wait_for_http_idle
from test_result_image_cache import image_env, membership_env, panel, png  # noqa: F401 (fixtures)


_releases = []


@pytest.fixture(autouse=True)
def isolated_preview_fetches(panel, monkeypatch):
    monkeypatch.setattr(panel, '_preview_fetches', {})
    yield
    for event in _releases:
        event.set()
    _releases.clear()


def slow_source(env, monkeypatch):
    """A source download that outlasts one request's wait until released."""
    started, release = threading.Event(), threading.Event()
    _releases.append(release)

    def download(url, destination, **kwargs):
        env.downloads.append((url, kwargs))
        started.set()
        assert release.wait(10)
        destination.write_bytes(png())

    monkeypatch.setattr(env.panel, 'download_media', download)
    return started, release


def wait_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(.02)
    return False


def test_large_original_slower_than_25_seconds_is_eventually_shown(image_env, monkeypatch):
    """Live job a2ec4b12eaa5: 502 at 25 s on the first load and on every retry."""
    env = image_env

    def provider(url, destination, *, timeout, max_bytes):
        env.downloads.append((url, {'timeout': timeout}))
        if timeout < 40:  # an ~8 MB PNG at ~200 KB/s from the Hong Kong server
            raise TimeoutError('media download timeout')
        destination.write_bytes(png())

    monkeypatch.setattr(env.panel, 'download_media', provider)
    path = '/api/rh-preview/' + env.job['id'] + '/0?size=view'
    statuses = []
    for _ in range(6):  # the gallery's first load plus its five retries
        statuses.append(request(env, 'GET', path, user='alice')[0])
        if statuses[-1] == 200:
            break
        wait_until(lambda: not getattr(env.panel, '_preview_fetches', None))
    assert statuses[-1] == 200, statuses


def test_slow_original_keeps_downloading_after_request_gives_up(image_env, monkeypatch):
    env = image_env
    monkeypatch.setattr(env.panel, 'PREVIEW_REQUEST_WAIT', .2)
    started, release = slow_source(env, monkeypatch)
    path = '/api/rh-preview/' + env.job['id'] + '/0?size='
    status, _, headers = request(env, 'GET', path + 'view', user='alice')
    # Busy, not broken: the gallery retries 503 and does not mark the picture gone.
    assert status == 503 and dict(headers)['Retry-After'] == '3'
    assert started.is_set()
    # A retry while the original is still arriving joins it instead of restarting it.
    assert request(env, 'GET', path + 'thumb', user='alice')[0] == 503
    release.set()
    assert wait_until(lambda: not env.panel._preview_fetches)
    for size in ('thumb', 'view'):
        assert request(env, 'GET', path + size, user='alice')[0] == 200
    assert len(env.downloads) == 1
    assert env.downloads[0][1]['timeout'] == env.panel.PREVIEW_SOURCE_TIMEOUT > 25
    wait_for_http_idle(env)
    assert not env.httpd._media_owner_slots._active


def test_other_account_cannot_start_or_read_a_preview_download(image_env, monkeypatch):
    env = image_env
    monkeypatch.setattr(env.panel, 'PREVIEW_REQUEST_WAIT', .2)
    slow_source(env, monkeypatch)
    path = '/api/rh-preview/' + env.job['id'] + '/0?size=thumb'
    assert request(env, 'GET', path, user='bob')[0] == 404
    assert not env.downloads and not env.panel._preview_fetches


def test_failed_background_download_is_reported_and_retried_fresh(image_env, monkeypatch):
    env = image_env
    calls = []

    def offline(url, destination, **kwargs):
        calls.append(url)
        raise TimeoutError('provider too slow')

    monkeypatch.setattr(env.panel, 'download_media', offline)
    path = '/api/rh-preview/' + env.job['id'] + '/0?size=thumb'
    assert request(env, 'GET', path, user='alice')[0] == 502
    assert request(env, 'GET', path, user='alice')[0] == 502
    assert len(calls) == 2 and not env.panel._preview_fetches
    wait_for_http_idle(env)
    assert not env.httpd._media_owner_slots._active


def test_owner_pending_previews_are_bounded(image_env, monkeypatch):
    env = image_env
    monkeypatch.setattr(env.panel, 'PREVIEW_REQUEST_WAIT', .05)
    monkeypatch.setattr(env.panel, 'PREVIEW_OWNER_PENDING_LIMIT', 1)
    _, release = slow_source(env, monkeypatch)
    env.job['images'].append(dict(env.job['images'][0], url='https://cdn.example/second.png'))
    base = '/api/rh-preview/' + env.job['id']
    assert request(env, 'GET', base + '/0?size=thumb', user='alice')[0] == 503
    assert request(env, 'GET', base + '/1?size=thumb', user='alice')[0] == 503
    assert len(env.downloads) == 1  # the second waits until the first is done
    release.set()
    assert wait_until(lambda: not env.panel._preview_fetches)


def test_finished_result_previews_are_prepared_before_the_gallery_asks(image_env):
    env = image_env
    env.panel.prewarm_remote_previews(env.job)
    assert wait_until(lambda: not env.panel._preview_fetches)
    assert len(env.downloads) == 1
    status, _, _ = request(env, 'GET', '/api/rh-preview/' + env.job['id'] + '/0?size=view', user='alice')
    assert status == 200 and len(env.downloads) == 1


STAGE1 = [{'url': 'https://rh.example/Base_%d.png' % i, 'preview_url': 'x', 'file_type': 'png', 'remote': True,
           'file': 'Base_%d.png' % i, 'size': None, 'stage_id': None, 'stage_label': None} for i in range(3)]


@pytest.fixture
def stocking(panel, monkeypatch):
    calls = {'submitted': [], 'uploaded': []}

    class Response:
        def __init__(self, data):
            self.data = data
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def read(self):
            return self.data

    monkeypatch.setattr(panel.urllib.request, 'urlopen', lambda req, timeout=None: Response(png((64, 64))))
    monkeypatch.setattr(panel, 'rh_upload_file', lambda data, name, ctype=None: calls['uploaded'].append(name) or 'api/' + name)

    def submit(job, w, graph):
        prefix = graph['91']['inputs']['filename_prefix']
        calls['submitted'].append(prefix)
        if prefix in calls.get('fail', ()):
            raise panel.ProviderTaskFailed('RH task failed: 805 fixture')
        return 'stocking-' + prefix[-1]

    def wait(job, task_id, deadline, base, span):
        # rh_query writes the polled task's own charge onto the job.
        job['rh_billing_unit'], job['rh_points'] = 'POINT', '14.45'
        job.pop('rh_coins', None)
        index = task_id[-1]
        return [{'url': 'https://rh-hk-images.xiaoyaoyou.com/o/JT_Creator_Stocking_%s_00001_.png' % index,
                 'outputType': 'png'}]

    monkeypatch.setattr(panel, 'rh_submit_stocking_graph', submit)
    monkeypatch.setattr(panel, '_rh_wait_task', wait)
    job = {'id': 'f' * 12, 'seed': 7, 'rh_task_id': 'stage1-task', 'provider_started': 11.0,
           'rh_billing_unit': 'POINT', 'rh_points': '12.50', 'status': 'running'}
    panel._jobs[job['id']] = job
    return panel, job, calls


def test_refined_images_keep_stage1_task_and_add_up_every_charge(stocking):
    panel, job, calls = stocking
    images = panel._rh_apply_stocking_postprocess(job, [dict(row) for row in STAGE1], '15d_aurora_black')
    # Owner request 2026-11-20: both pictures stay, 精修 first, each linked to the other.
    assert [(row['file'], row['stage_label'], row['compare_with']) for row in images] == [
        (name, label, partner) for i in range(3)
        for name, label, partner in (('JT_Creator_Stocking_%d_00001_.png' % i, '精修', 2 * i + 1),
                                     ('Base_%d.png' % i, '原图', 2 * i))]
    assert [row['stage_id'] for row in images[:2]] == ['stocking_refined', 'stocking_original']
    assert images[1]['url'] == STAGE1[0]['url']
    assert all(row['remote'] and panel.remote_output_is_image(row) for row in images)
    projected = panel.public_job_images(dict(job, images=images))
    assert [row['compare_with'] for row in projected] == [1, 0, 3, 2, 5, 4]
    # Restart recovery and billing backfill still read the stage-1 task.
    assert job['rh_task_id'] == 'stage1-task' and job['provider_started'] == 11.0
    assert job['stocking_task_ids'] == ['stocking-0', 'stocking-1', 'stocking-2']
    assert job['rh_billing_unit'] == 'POINT' and job['rh_points'] == '55.85'  # 12.50 + 3 x 14.45
    assert job['provider_status'] == 'DONE' and job['progress_pct'] == 100


def test_failed_refinement_keeps_the_paid_stage1_image(stocking):
    panel, job, calls = stocking
    calls['fail'] = ('JT_Creator_Stocking_1',)
    images = panel._rh_apply_stocking_postprocess(job, [dict(row) for row in STAGE1], 'auto_preserve')
    assert [row['file'] for row in images] == ['JT_Creator_Stocking_0_00001_.png', 'Base_0.png', 'Base_1.png',
                                               'JT_Creator_Stocking_2_00001_.png', 'Base_2.png']
    assert images[2]['stage_label'] == panel.STOCKING_FALLBACK_LABEL and images[2]['url'] == STAGE1[1]['url']
    assert 'compare_with' not in images[2] and images[3]['compare_with'] == 4 and images[4]['compare_with'] == 3
    assert job['rh_task_id'] == 'stage1-task'
    assert job['rh_points'] == '41.40'  # the failed task was never polled, so never billed here


def test_cancel_during_refinement_still_restores_stage1_billing(stocking, monkeypatch):
    panel, job, calls = stocking

    def cancelled(*args, **kwargs):
        raise panel.ProviderTaskCancelled('RH_TASK_STOPPED')

    monkeypatch.setattr(panel, '_rh_wait_task', cancelled)
    with pytest.raises(panel.ProviderTaskCancelled):
        panel._rh_apply_stocking_postprocess(job, [dict(row) for row in STAGE1], 'auto_preserve')
    assert job['rh_task_id'] == 'stage1-task'
    assert job['rh_billing_unit'] == 'POINT' and job['rh_points'] == '12.50'


def test_creator_cloud_run_prewarms_refined_previews(image_env, monkeypatch):
    env = image_env
    panel = env.panel
    job = env.job
    job.update(workflow='anima02', style_id='cold', stocking_preset='auto_preserve', seed=3, images=[])
    stage1 = [{'url': 'https://rh.example/Base_0.png', 'outputType': 'png'}]
    monkeypatch.setattr(panel, 'rh_build_node_info', lambda job: [])
    monkeypatch.setattr(panel, 'rh_submit', lambda wfid, nodes: 'stage1-task')
    monkeypatch.setattr(panel, '_rh_wait_task', lambda *args: stage1)
    refined = [{'url': 'https://rh-hk-images.xiaoyaoyou.com/o/JT_Creator_Stocking_0_00001_.png',
                'file': 'JT_Creator_Stocking_0_00001_.png', 'file_type': 'png', 'remote': True}]
    monkeypatch.setattr(panel, '_rh_apply_stocking_postprocess', lambda job, images, preset: refined)
    panel.rh_run(job, panel.JOBS_DIR / job['id'], {'rh_workflow_id': 'fixture'})
    assert job['images'] == refined and job['rh_task_id'] == 'stage1-task'
    assert wait_until(lambda: not panel._preview_fetches)
    assert [url for url, _ in env.downloads] == [refined[0]['url']]
    status, _, _ = request(env, 'GET', '/api/rh-preview/' + job['id'] + '/0?size=thumb', user='alice')
    assert status == 200 and len(env.downloads) == 1


def test_each_pair_preview_starts_as_soon_as_that_pair_is_refined(image_env, monkeypatch):
    env = image_env
    panel = env.panel
    seen_before_second_task = []

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def read(self):
            return png((64, 64))

    monkeypatch.setattr(panel.urllib.request, 'urlopen', lambda req, timeout=None: Response())
    monkeypatch.setattr(panel, 'rh_upload_file', lambda data, name, ctype=None: 'api/' + name)

    def submit(job, w, graph):
        index = graph['91']['inputs']['filename_prefix'][-1]
        if index == '1':
            assert wait_until(lambda: len(env.downloads) == 2)
            seen_before_second_task.extend(url for url, _ in env.downloads)
        return 'stocking-' + index

    monkeypatch.setattr(panel, 'rh_submit_stocking_graph', submit)
    monkeypatch.setattr(panel, '_rh_wait_task', lambda job, task_id, *a: [
        {'url': 'https://rh-hk-images.xiaoyaoyou.com/o/JT_Creator_Stocking_%s_00001_.png' % task_id[-1], 'outputType': 'png'}])
    images = panel._rh_apply_stocking_postprocess(env.job, [dict(row) for row in STAGE1[:2]], 'auto_preserve')
    assert sorted(seen_before_second_task) == sorted([images[0]['url'], images[1]['url']])
    assert wait_until(lambda: not panel._preview_fetches)
    env.job['images'] = images
    for index in range(4):
        assert request(env, 'GET', '/api/rh-preview/%s/%d?size=thumb' % (env.job['id'], index), user='alice')[0] == 200
    assert len(env.downloads) == 4
