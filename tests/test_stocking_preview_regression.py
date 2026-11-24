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


def test_history_retention_hides_finished_jobs_older_than_24h_sitewide(membership_env):
    """2026-11-21 Batch 1: finished jobs >24h are hidden site-wide; active jobs stay visible."""
    from test_membership_http import json_request, put_job
    env = membership_env
    now = time.time()
    old = now - env.panel.HISTORY_RETENTION_SECONDS - 120
    fresh = now - 60
    assert env.panel.HISTORY_RETENTION_SECONDS == 24 * 3600
    put_job(env, 'alice', 'c1' + '0' * 10, 'done', workflow='anima02', style_id='cold', video_queued=False, created=fresh)
    put_job(env, 'alice', 'c2' + '0' * 10, 'done', workflow='anima02', style_id='cold', video_queued=False, created=old)
    put_job(env, 'alice', 'c3' + '0' * 10, 'running', workflow='anima02', style_id='cold', video_queued=False, created=old)
    put_job(env, 'alice', 'r1' + '0' * 10, 'done', workflow='member-workflow', style_id='realism', video_queued=False, created=fresh)
    put_job(env, 'alice', 'r2' + '0' * 10, 'done', workflow='member-workflow', style_id='realism', video_queued=False, created=old)
    put_job(env, 'alice', 'v1' + '0' * 10, 'done', workflow='member-video', style_id='video', video_queued=False, created=fresh)
    put_job(env, 'alice', 'v2' + '0' * 10, 'done', workflow='member-video', style_id='video', video_queued=False, created=old)
    put_job(env, 'alice', 'v3' + '0' * 10, 'queued', workflow='member-video', style_id='video', video_queued=True, created=old)

    for scope, expected in (('creator', {'c1' + '0' * 10, 'c3' + '0' * 10}),
                            ('realism', {'r1' + '0' * 10}),
                            ('video', {'v1' + '0' * 10, 'v3' + '0' * 10})):
        status, rows, _ = json_request(env, 'GET', f'/api/jobs?scope={scope}&limit=30', user='alice')
        assert status == 200 and {r['id'] for r in rows} == expected
        status, counts, _ = json_request(env, 'GET', f'/api/library-counts?scope={scope}', user='alice')
        assert status == 200 and counts['history'] == len(expected)

    status, vq, _ = json_request(env, 'GET', '/api/video-queue', user='alice')
    assert status == 200 and {r['id'] for r in vq['jobs']} == {'v1' + '0' * 10, 'v3' + '0' * 10}
    # Direct job access still works for favorites / links.
    assert json_request(env, 'GET', '/api/job/' + 'c2' + '0' * 10, user='alice')[0] == 200


def test_favorites_cap_100_auto_evicts_oldest_for_videos_and_images(membership_env, monkeypatch):
    """2026-11-21 Batch 1: favorites cap is 100 and auto-evicts oldest on overflow (no 409)."""
    from test_membership_http import activate, json_request, put_job
    env = membership_env
    activate(env, 'alice')
    assert env.panel.MAX_FAVORITES == 100
    monkeypatch.setattr(env.panel, 'MAX_FAVORITES', 2)
    job = put_job(env, 'alice', 'v9' + '0' * 10, 'done', workflow='member-video', style_id='video', video_queued=False,
                  images=[{'url': 'https://cdn.example/out.mp4', 'file_type': 'mp4', 'remote': True}])
    owner_hash = env.panel._jobs[job['id']]['request_session_hash']
    old_file = env.panel.FAVORITES_DIR / 'oldest.png'
    old_file.write_bytes(png((16, 16)))
    env.panel._favorites = {
        'oldest': {'id': 'oldest', 'created': 10.0, 'owner_session_hash': owner_hash, 'image_path': str(old_file), 'style_id': 'cold'},
        'newer': {'id': 'newer', 'created': 20.0, 'owner_session_hash': owner_hash, 'image_path': '', 'style_id': 'cold'},
        'other': {'id': 'other', 'created': 1.0, 'owner_session_hash': 'different-owner', 'image_path': '', 'style_id': 'cold'},
    }
    status, fav, _ = json_request(env, 'POST', '/api/favorites', {'job_id': job['id'], 'image_index': 0}, user='alice')
    assert status == 202 and fav['archive_status'] == 'saving'
    assert 'oldest' not in env.panel._favorites and not old_file.exists()
    assert {'newer', fav['id'], 'other'} == set(env.panel._favorites)


def test_feed_uses_thumbs_and_lightbox_shows_before_after_and_ondemand_original():
    """2026-11-21 Batch 1: feed cards load thumb_url only; clicking opens #jtLightbox with Before/After + on-demand original."""
    import json
    import mimetypes
    from pathlib import Path
    from urllib.parse import urlparse
    from playwright.sync_api import sync_playwright, expect

    root = Path(__file__).resolve().parents[1]
    pic = png((64, 96))
    seen = []
    job = {
        'id': 'cmp123456789', 'status': 'done', 'generation_backend': 'cloud', 'style_id': 'cold',
        'width': 768, 'height': 1024, 'batch': 1, 'seed': 42, 'created': time.time(),
        'images': [
            {'url': '/api/result-media/cmp123456789/0', 'preview_url': '/api/rh-preview/cmp123456789/0?size=view',
             'thumb_url': '/api/rh-preview/cmp123456789/0?size=thumb', 'stage_id': 'stocking_refined',
             'stage_label': '精修', 'compare_with': 1},
            {'url': '/api/result-media/cmp123456789/1', 'preview_url': '/api/rh-preview/cmp123456789/1?size=view',
             'thumb_url': '/api/rh-preview/cmp123456789/1?size=thumb', 'stage_id': 'stocking_original',
             'stage_label': '原图', 'compare_with': 0},
        ],
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--disable-webgl'])
        page = browser.new_page(viewport={'width': 1280, 'height': 800})
        def serve(route):
            url = route.request.url
            parsed = urlparse(url)
            seen.append(parsed.path + (('?' + parsed.query) if parsed.query else ''))
            if parsed.path == '/api/auth/me': return route.fulfill(json={'enabled': False, 'authenticated': False})
            if parsed.path == '/api/jobs': return route.fulfill(json=[job])
            if parsed.path.startswith(('/api/rh-preview/', '/api/result-media/')):
                return route.fulfill(body=pic, content_type='image/png', headers={'Cache-Control': 'no-store'})
            if parsed.path.startswith('/api/'): return route.fulfill(json=[])
            file = root / ('static/app.html' if parsed.path == '/' else parsed.path.lstrip('/'))
            if file.resolve().is_relative_to(root / 'static') and file.is_file():
                return route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
            return route.fulfill(status=404)
        page.route('**/*', serve)
        page.goto('http://fixture.test/')
        host = page.locator('.page-host:not([hidden])')
        shot = host.locator('.acc-shot').first
        expect(shot.locator('img')).to_be_visible()
        # Small feed card: single thumb only, no inline .acc-cmp slider, no eager view/original fetch.
        assert shot.locator('img').get_attribute('src') == '/api/rh-preview/cmp123456789/0?size=thumb'
        assert host.locator('.acc-cmp').count() == 0
        assert not any('size=view' in u or '/api/result-media/' in u for u in seen), seen
        # Clicking card opens full-size #jtLightbox with Before/After slider using ?size=view (still no original).
        shot.click()
        box = page.locator('#jtLightbox')
        expect(box).to_be_visible()
        expect(box.locator('.lb-cmp')).to_be_visible()
        expect(box.locator('[data-lb=download-before]')).to_have_attribute('href', '/api/result-media/cmp123456789/1')
        expect(box.locator('[data-lb=download]')).to_have_attribute('href', '/api/result-media/cmp123456789/0')
        assert not any('/api/result-media/' in u for u in seen), seen
        # Keyboard slider moves divider.
        slider = box.locator('.lb-cmp-line')
        slider.focus()
        page.keyboard.press('ArrowRight')
        assert slider.get_attribute('aria-valuenow') == '55'
        # Clicking 查看原图 loads originals on demand.
        orig_btn = box.locator('[data-lb=original]')
        expect(orig_btn).to_be_visible()
        orig_btn.click()
        expect(orig_btn).to_contain_text('已显示原图')
        assert '/api/result-media/cmp123456789/0' in seen and '/api/result-media/cmp123456789/1' in seen
        page.keyboard.press('Escape')
        expect(box).to_be_hidden()
        browser.close()


def test_cos_myqcloud_preview_uses_imagemogr2_fast_derivative_and_falls_back(image_env, monkeypatch):
    """2026-11-24: COS myqcloud previews fetch compact imageMogr2 JPEG first, fallback to raw, and leave non-COS URLs alone."""
    env = image_env
    assert env.panel.PREVIEW_FETCH_LIMIT == 8
    assert env.panel.PREVIEW_OWNER_PENDING_LIMIT == 64

    calls = []

    def fake_download(url, destination, **kwargs):
        calls.append((url, kwargs))
        destination.write_bytes(png((16, 16)))

    monkeypatch.setattr(env.panel, 'download_media', fake_download)
    cos_item = {'url': 'https://rh-hk-images-1252422369.cos.ap-hongkong.myqcloud.com/output/raw.png', 'file': 'raw.png'}
    data = env.panel._download_preview_source(cos_item, 50_000_000)
    assert data and cos_item['url'].endswith('/output/raw.png')
    assert len(calls) == 1
    assert calls[0][0] == 'https://rh-hk-images-1252422369.cos.ap-hongkong.myqcloud.com/output/raw.png?imageMogr2/thumbnail/1536x1536>/format/jpg/quality/88'
    assert calls[0][1]['timeout'] == 45

    calls.clear()

    def flaky_ci_download(url, destination, **kwargs):
        calls.append((url, kwargs))
        if 'imageMogr2/' in url:
            raise RuntimeError('ci unavailable')
        destination.write_bytes(png((16, 16)))

    monkeypatch.setattr(env.panel, 'download_media', flaky_ci_download)
    data_fallback = env.panel._download_preview_source(cos_item, 50_000_000)
    assert data_fallback and len(calls) == 2
    assert 'imageMogr2/' in calls[0][0]
    assert calls[1][0] == cos_item['url'] and calls[1][1]['timeout'] == env.panel.PREVIEW_SOURCE_TIMEOUT

    calls.clear()
    monkeypatch.setattr(env.panel, 'download_media', fake_download)
    other_item = {'url': 'https://cdn.example/out.png?token=1', 'file': 'out.png'}
    data_other = env.panel._download_preview_source(other_item, 50_000_000)
    assert data_other and len(calls) == 1
    assert calls[0][0] == other_item['url']
    assert calls[0][1] == {'timeout': env.panel.PREVIEW_SOURCE_TIMEOUT, 'max_bytes': 50_000_000}


def test_creator_24h_feed_shows_over_12_batches_and_keyed_poll_never_refetches_thumbs(membership_env):
    """2026-11-24: Creator feed shows >12 <24h batches via limit=60 and never wipes completed <img> DOM nodes on poll."""
    import json
    import mimetypes
    from pathlib import Path
    from urllib.parse import quote, urlparse
    from playwright.sync_api import sync_playwright, expect
    from test_membership_http import activate, json_request, put_job

    env = membership_env
    activate(env, 'alice')
    now = time.time()
    for i in range(25):
        put_job(env, 'alice', f'batch{i:07d}', 'done', workflow='anima02', style_id='sketch',
                video_queued=False, created=now - (25 - i) * 60)

    # Default omitted limit stays 12 for legacy callers; limit=60 returns all 25 <24h creator batches.
    st_default, default_rows, _ = json_request(env, 'GET', '/api/jobs?scope=creator', user='alice')
    assert st_default == 200 and len(default_rows) == 12
    st_60, rows_60, _ = json_request(env, 'GET', '/api/jobs?scope=creator&limit=60', user='alice')
    assert st_60 == 200 and len(rows_60) == 25 and rows_60[0]['id'] == 'batch0000024'

    st_p1, p1, _ = json_request(env, 'GET', '/api/jobs?scope=creator&limit=10', user='alice')
    cursor = quote(json.dumps([p1[-1]['created'], p1[-1]['id']]), safe='')
    st_p2, p2, _ = json_request(env, 'GET', f'/api/jobs?scope=creator&limit=10&before={cursor}', user='alice')
    assert st_p1 == 200 and st_p2 == 200 and len(p1) == 10 and len(p2) == 10
    assert not ({r['id'] for r in p1} & {r['id'] for r in p2})

    root = Path(__file__).resolve().parents[1]
    pic = png((64, 96))
    poll_count = {'n': 0}
    thumb_hits = {}
    base_ts = time.time()
    completed_jobs = [
        {
            'id': f'donejob{i:05d}', 'status': 'done', 'generation_backend': 'cloud', 'style_id': 'sketch',
            'width': 768, 'height': 1360, 'batch': 1, 'seed': i, 'created': base_ts - 600 + i * 10,
            'images': [
                {'url': f'/api/result-media/donejob{i:05d}/0',
                 'preview_url': f'/api/rh-preview/donejob{i:05d}/0?size=view',
                 'thumb_url': f'/api/rh-preview/donejob{i:05d}/0?size=thumb'},
            ],
        }
        for i in range(16)
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--disable-webgl'])
        page = browser.new_page(viewport={'width': 1280, 'height': 800})

        def serve(route):
            parsed = urlparse(route.request.url)
            if parsed.path == '/api/auth/me':
                return route.fulfill(json={'enabled': False, 'authenticated': False})
            if parsed.path == '/api/jobs':
                poll_count['n'] += 1
                pct = min(90, 15 + (poll_count['n'] - 1) * 40)
                running = {
                    'id': 'runjob000001', 'status': 'running', 'generation_backend': 'cloud', 'style_id': 'sketch',
                    'width': 768, 'height': 1360, 'batch': 1, 'progress_pct': pct, 'created': base_ts + 100,
                    'images': [],
                }
                return route.fulfill(json=[running, *completed_jobs])
            if parsed.path.startswith('/api/rh-preview/'):
                thumb_hits[parsed.path] = thumb_hits.get(parsed.path, 0) + 1
                return route.fulfill(body=pic, content_type='image/png',
                                     headers={'Cache-Control': 'private, no-store'})
            if parsed.path.startswith('/api/'):
                return route.fulfill(json=[])
            file = root / ('static/app.html' if parsed.path == '/' else parsed.path.lstrip('/'))
            if file.resolve().is_relative_to(root / 'static') and file.is_file():
                return route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
            return route.fulfill(status=404)

        page.route('**/*', serve)
        page.goto('http://fixture.test/')
        host = page.locator('.page-host:not([hidden])')
        expect(host.locator('.acc-group')).to_have_count(17, timeout=10000)
        newest_done = host.locator('.acc-group[data-job="donejob00015"]')
        shot_box = newest_done.locator('.acc-shot').first.bounding_box()
        assert shot_box and shot_box['height'] > 200, shot_box
        expect(newest_done.locator('img.acc-art')).to_be_visible()

        page.evaluate("""() => {
            const root = document.querySelector('.page-host:not([hidden])')?.shadowRoot || document;
            window.__savedImgs = {
                a: root.querySelector('.acc-group[data-job="donejob00015"] img.acc-art'),
                b: root.querySelector('.acc-group[data-job="donejob00014"] img.acc-art'),
            };
        }""")
        expect(host.locator('.acc-group[data-job="runjob000001"] .acc-prog b')).to_have_text('90%', timeout=12000)
        assert poll_count['n'] >= 3
        kept = page.evaluate("""() => {
            const root = document.querySelector('.page-host:not([hidden])')?.shadowRoot || document;
            return {
                sameA: !!window.__savedImgs.a && root.querySelector('.acc-group[data-job="donejob00015"] img.acc-art') === window.__savedImgs.a,
                sameB: !!window.__savedImgs.b && root.querySelector('.acc-group[data-job="donejob00014"] img.acc-art') === window.__savedImgs.b,
            };
        }""")
        assert kept == {'sameA': True, 'sameB': True}, kept
        assert thumb_hits.get('/api/rh-preview/donejob00015/0') == 1, thumb_hits
        assert thumb_hits.get('/api/rh-preview/donejob00014/0') == 1, thumb_hits
        browser.close()


def test_non_faststart_video_range_probe_and_player_retry_recover_cleanly(membership_env, monkeypatch, tmp_path):
    """2026-11-24: video Range handoff avoids 499->503 self-collision and both /video + lightbox players retry transient 503."""
    import io
    import mimetypes
    import re
    import shutil
    import subprocess
    from pathlib import Path
    from types import SimpleNamespace
    from urllib.parse import urlparse
    from playwright.sync_api import sync_playwright, expect
    import membership_media
    from test_membership_http import activate, put_job, request

    env = membership_env
    activate(env, 'alice')
    vid_hex = 'f' + '1' * 11
    put_job(env, 'alice', vid_hex, 'done', workflow='member-video', style_id='video', video_queued=False,
            images=[{'url': 'https://cdn.example/video.mp4', 'file': 'video.mp4', 'file_type': 'mp4', 'remote': True}])

    # Restore real stream_media and mock open_media to verify Range slot handoff vs non-Range 503.
    monkeypatch.setattr(env.panel, 'stream_media', membership_media.stream_media)

    def fake_open(url, byte_range, **kwargs):
        data = b'0123456789abcdef'
        headers = {'Content-Type': 'video/mp4', 'Content-Length': str(len(data)),
                   'Content-Range': f'bytes 0-{len(data) - 1}/32'}
        body = io.BytesIO(data)
        resp = SimpleNamespace(status=206 if byte_range else 200,
                               getheader=lambda k, d=None: headers.get(k, d), read1=body.read)
        return SimpleNamespace(close=lambda: None), resp

    monkeypatch.setattr(membership_media, 'open_media', fake_open)
    path = '/api/result-media/' + vid_hex + '/0'
    handler = SimpleNamespace(server=env.httpd, path=path, _membership_session={'user': env.users['alice']})
    leases = [membership_media.acquire_media_slot(handler), membership_media.acquire_media_slot(handler)]
    assert all(leases)
    try:
        # Non-Range request stays zero-wait (503 immediately while 2 slots busy).
        assert request(env, 'GET', path, user='alice')[0] == 503
        # Releasing one slot after 0.18s lets a video Range seek wait briefly and succeed with 206.
        timer = threading.Timer(0.18, lambda: leases and membership_media.release_media_slot(leases.pop()))
        timer.start()
        try:
            st, body, hdrs = request(env, 'GET', path, user='alice', headers={'Range': 'bytes=0-15'})
            assert st == 206 and body == b'0123456789abcdef' and 'Content-Range' in dict(hdrs)
        finally:
            timer.cancel()
    finally:
        while leases:
            membership_media.release_media_slot(leases.pop())

    # Playwright verification: non-faststart MP4 + transient 503 on both /video main player and #jtLightbox.
    mp4 = tmp_path / 'nonfaststart.mp4'
    subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'color=c=orange:s=160x90:r=12',
                    '-t', '0.5', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(mp4)], check=True)
    mp4_bytes = mp4.read_bytes()
    vid_item = {'url': '/api/result-media/vid000000001/0', 'preview_url': '/api/result-media/vid000000001/0',
                'file': 'nonfaststart.mp4', 'file_type': 'mp4', 'remote': True}
    vid_job = {'id': 'vid000000001', 'status': 'done', 'workflow': 'h3_pose', 'wf_name': 'H3 姿势迁移',
               'created': time.time() - 60, 'editable': False, 'cancellable': False, 'images': [vid_item]}
    root = Path(__file__).resolve().parents[1]
    fail_next = {'n': 2}
    media_hits = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--disable-webgl'])
        page = browser.new_page(viewport={'width': 1280, 'height': 800})

        def serve(route):
            req = route.request
            parsed = urlparse(req.url)
            if parsed.path == '/api/auth/me':
                return route.fulfill(json={'enabled': False, 'authenticated': False})
            if parsed.path == '/api/workflows':
                return route.fulfill(json=[{'id': 'h3_pose', 'name': 'H3 姿势迁移', 'kind': 'video',
                                           'section': '动作迁移', 'rh_media': {}, 'rh_params': {}}])
            if parsed.path == '/api/video-queue':
                return route.fulfill(json={'running': 0, 'limit': 2, 'waiting': 0, 'draining': False, 'jobs': [vid_job]})
            if parsed.path == '/api/jobs':
                return route.fulfill(json=[vid_job])
            if parsed.path == '/api/job/vid000000001':
                return route.fulfill(json=vid_job)
            if parsed.path == '/api/result-media/vid000000001/0':
                media_hits.append(req.headers.get('range', ''))
                if fail_next['n'] > 0:
                    fail_next['n'] -= 1
                    return route.fulfill(status=503, content_type='application/json',
                                         body='{"error":"media capacity busy"}')
                rng = req.headers.get('range', '')
                m = re.fullmatch(r'bytes=(\d+)-(\d*)', rng)
                total = len(mp4_bytes)
                start = int(m.group(1)) if m else 0
                end = int(m.group(2)) if (m and m.group(2)) else total - 1
                end = min(end, total - 1)
                chunk = mp4_bytes[start:end + 1]
                return route.fulfill(
                    status=206 if m else 200,
                    body=chunk,
                    content_type='video/mp4',
                    headers={
                        'Accept-Ranges': 'bytes',
                        'Content-Length': str(len(chunk)),
                        **({'Content-Range': f'bytes {start}-{end}/{total}'} if m else {}),
                    },
                )
            if parsed.path.startswith('/api/'):
                return route.fulfill(json=[])
            file = root / ('static/app.html' if parsed.path in ('/', '/video', '/realism') else parsed.path.lstrip('/'))
            if file.resolve().is_relative_to(root / 'static') and file.is_file():
                return route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
            return route.fulfill(status=404)

        page.route('**/*', serve)
        page.goto('http://fixture.test/video')
        host = page.locator('.page-host:not([hidden])')
        player = host.locator('#galleryMain video')
        expect(player).to_be_visible(timeout=10000)
        page.wait_for_function("""() => {
            const root = document.querySelector('.page-host:not([hidden])')?.shadowRoot || document;
            const v = root.querySelector('#galleryMain video');
            return v && !v.error && v.readyState >= 1 && v.videoWidth === 160;
        }""", timeout=10000)
        assert fail_next['n'] == 0 and len(media_hits) >= 3

        # Open library (#histOpen) and verify #jtLightbox video also recovers from a 503.
        fail_next['n'] = 1
        hits_before = len(media_hits)
        page.locator('#histOpen').first.click()
        play_btn = host.locator('#histList').get_by_role('button', name='播放结果').first
        expect(play_btn).to_be_visible(timeout=5000)
        play_btn.click()
        lb_video = page.locator('#jtLightbox video')
        expect(lb_video).to_be_visible(timeout=10000)
        page.wait_for_function("""() => {
            const v = document.querySelector('#jtLightbox video');
            return v && !v.error && v.readyState >= 1 && v.videoWidth === 160;
        }""", timeout=10000)
        assert fail_next['n'] == 0 and len(media_hits) > hits_before + 1
        browser.close()


