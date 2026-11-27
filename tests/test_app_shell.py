"""Browser integration with every network request intercepted; never calls a provider."""
import json
import ast
import hashlib
import subprocess
import mimetypes
from pathlib import Path
from urllib.parse import urlparse, unquote

import pytest
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def test_packaging_preserves_business_functions_and_backend_contracts():
    subprocess.run(['node','frontend/verify-contracts.mjs'],cwd=ROOT,check=True,capture_output=True)
    # Queue admission/recovery is covered by test_video_queue and HTTP regressions.
    # Continue freezing unrelated backend behavior against the transport baseline.
    baseline=subprocess.check_output(['git','show','e853ba6:server.py'],cwd=ROOT).decode('utf8')
    current_source=(ROOT/'server.py').read_text(encoding='utf8')
    def business(source):
        tree=ast.parse(source)
        queue_functions={'normalize_video_thumbnail','_video_waiting','_video_waiting_by_backend','_gpu_waiting','_cloud_slot_used','_gpu_slot_used','dispatch_video_queue',
                         'video_queue_loop','video_queue_snapshot','edit_video_queue',
                         'load_jobs','run_job','main','video_redoable','video_redo_draft','clear_video_ui','scoped_history_jobs',
                         # Optional reference wiring and capability checks have dedicated HTTP/runtime tests.
                         'rh_input_enabled','resolve_upload_capabilities','normalize_rh_workflow_inputs',
                         'rh_build_generic_node_info','rh_build_single_image_graph','rh_submit_single_image_graph','rh_run_generic',
                         # Remix branches and audio admission have dedicated graph/HTTP tests.
                         'validate_h3_remix_inputs','rh_build_h3_remix_graph','rh_submit_h3_multi',
                         'validate_h3_optimized_inputs','rh_build_h3_optimized_graph',
                         'rh_run_video','_upload_media_content_type_from_header',
                         # AV1 upload rejection has dedicated tests in test_video_codec_rejection.
                         'validate_workflow_upload','validate_workflow_upload_file','_mp4_sample_fourccs',
                         '_detect_rejected_video_codec','_check_video_codec_bytes','_check_video_codec_file',
                         'UnsupportedVideoCodec',
                         # 2026-11-11: sidebar library badges (/api/library-counts); covered through the real
                         # server in test_studio_walkthrough_real_server.
                         'owned_history_sources','favorite_in_scope',
                         # 2026-11-12: creator record clearing and the administrator's showcase cards; covered in
                         # test_creator_clear_and_showcase_http and the real-server walkthrough.
                         'clear_creator_ui','creator_record_cleared','_showcase_read','_showcase_write','_showcase_image_kind',
                         'public_showcase','showcase_admin',
                         # 2026-11-12: fixed public RH rejection guidance is covered by
                         # test_cloud_public_errors; terminal/uncertain outcomes by test_cloud_failure_states.
                         'public_job_error',
                         # POINT/COIN validation, query persistence and once-only history backfill are covered
                         # by test_generic_rh_workflow_runtime; owner-only sanitized API amounts by
                         # test_membership_http; all three page labels by test_video_catalog_sections_and_results.
                         'normalize_rh_amount','normalize_rh_coins','normalize_rh_billing','public_rh_billing',
                         'rh_query','backfill_rh_coins','backfill_completed_rh_coins',
                         # 2026-11-18: H3 pose replace/transfer graph, submit and run (tests/test_h3_pose_workflow,
                         # test_watchdog_and_video_bounds, paid runs in docs/h3-pose); outputs lookup moved to .ai.
                         'rh_build_h3_pose_graph','rh_submit_h3_pose','rh_run_h3_pose',
                         'rh_submit_h3_pose_graph','rh_prepare_h3_prompt','rh_total_h3_billing','rh_download_h3_description',
                         'rh_backfill_h3_billing',
                         'rh_failed_task_detail','rh_output_details',
                         # 2026-11-18: built-in prompt presets passed to the browser (name + prompt, at most six) by
                         # tests/test_h3_pose_http and test_video_prompt_presets.
                         'public_workflow','public_prompt_presets',
                         # 2026-11-19: V6 anime stocking physical material rendering and creator postprocess
                         # covered by tests/test_stocking_workflow.py.
                         'rh_build_stocking_graph','rh_submit_stocking_graph','rh_run_stocking_render',
                         '_rh_apply_stocking_postprocess','rh_run',
                         # 2026-11-20: previews download their original in the background (180 s) and are
                         # prepared as soon as results exist; stocking keeps 精修+原图 pairs and the stage-1
                         # task/charge (tests/test_stocking_preview_regression.py).
                         '_PreviewFetch','_download_preview_source','start_remote_preview','prewarm_remote_previews',
                         'public_job_images','_rh_billing_snapshot','_rh_stocking_refine_each',
                         # 2026-11-26: cloud GPU instance ('gpu') channel routing & path normalization
                         # (tests/test_gpu_backend_and_original_styles.py, test_gpu_video_h3_pose.py).
                         '_comfy_url_for','_normalize_gpu_api','comfy_ok','gpu_comfy_ok','_comfy_view_url',
                         'fetch_preview_and_save','ensure_local_original','submit_job','local_run_image','_wait_progress',
                         '_comfy_upload_stream','comfy_upload_file','comfy_upload_temp_file',
                         '_normalize_gpu_h3_graph','_comfy_wait_history','gpu_prepare_h3_prompt','gpu_run_h3_pose',
                         '_interrupt_gpu_comfy','_comfy_queue_missing','_free_gpu_comfy_memory','gpu_build_qwen21_graph','gpu_run_qwen21',
                         'http_json','http_bytes','_parse_gpu_paste','_validate_gpu_url','_load_gpu_runtime_config',
                         '_save_gpu_runtime_config','_effective_gpu_comfy_url','_effective_gpu_token',
                         '_effective_gpu_direct_upload_url','_gpu_auth_headers','_public_gpu_config','_probe_gpu_connection',
                         '_split_gpu_h3_segment_graphs','_concat_mp4_segments','_gpu_has_node',
                         'issue_upload_capability'}
        excluded_names={'SHOWCASE_DIR','SHOWCASE_MAX_IMAGE_BYTES','SHOWCASE_TYPES','_lock_showcase','LIBRARY_SCOPES','VIDEO_QUEUE_LIMIT','VIDEO_QUEUE_SESSION_LIMIT','REJECTED_VIDEO_CODECS',
                        'QWEN21_ASPECT_SIZES',
                        '_UNSUPPORTED_VIDEO_MESSAGES','_MP4_CONTAINER_BOXES','_MP4_MAX_BOXES',
                        '_MP4_MAX_DEPTH','_MKV_SCAN_BYTES',
                        # 2026-11-18: key from RUNNINGHUB_API_KEY_FILE then RUNNINGHUB_API_KEY (test_h3_pose_workflow).
                        'RH_KEY',
                        # 2026-11-20: background preview download limits and state (test_stocking_preview_regression).
                        'PREVIEW_SOURCE_TIMEOUT','PREVIEW_REQUEST_WAIT','PREVIEW_FETCH_LIMIT','PREVIEW_OWNER_PENDING_LIMIT',
                        '_preview_fetch_lock','_preview_fetches','_preview_fetch_slots','STOCKING_FALLBACK_LABEL',
                        # 2026-11-21: 24h site-wide history window and 100-item favorites cap with auto-eviction.
                        'HISTORY_RETENTION_SECONDS','MAX_FAVORITES',
                        # 2026-11-26: cloud GPU instance ('gpu') ComfyUI URL and backend submit lock.
                        'GPU_COMFY_URL','GPU_DIRECT_UPLOAD_URL','_submit_locks',
                        'GPU_CONFIG_FILE','_gpu_config_lock','_gpu_runtime_config',
                        '_gpu_node_cache_lock','_gpu_node_cache',
                        # 2026-11-26: standalone 'sketch_repro' style preset (covered by
                        # tests/test_gpu_backend_and_original_styles.py and tests/test_sketch_prompt_defaults_contract.py).
                        'STYLE_PRESETS'}
        tree.body=[n for n in tree.body if not (
            isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in queue_functions) and not (
            isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in
                excluded_names for t in n.targets)) and not (
            # 2026-11-12: wiring of the showcase administrator callback (tested through HTTP).
            isinstance(n,ast.Assign) and any(isinstance(t,ast.Attribute) and t.attr=='showcase_callback' for t in n.targets)) and not (
            # 2026-11-18: graph builder module for the H3 pose workflows.
            isinstance(n,ast.Import) and [a.name for a in n.names]==['h3_pose_workflow']) and not (
            # 2026-11-19: graph builder module for V6 stocking material rendering.
            isinstance(n,ast.Import) and [a.name for a in n.names]==['stocking_workflow'])]
        for node in tree.body:
            if isinstance(node,ast.ClassDef) and node.name=='Handler':
                node.body=[item for item in node.body if not isinstance(item,ast.FunctionDef) or item.name not in ('do_GET','_send_static','do_POST','_running_job_id')]
        return ast.dump(tree,include_attributes=False)
    assert business(baseline)==business(current_source)
    previous=json.loads(subprocess.check_output(['git','show','e853ba6:config.json'],cwd=ROOT))
    candidate=json.loads((ROOT/'config.json').read_text(encoding='utf8'))
    added=[w for w in candidate['workflows'] if w['id']=='qwen21_wardrobe']
    assert len(added)==1
    assert len([w for w in candidate['workflows'] if w['id']=='h3_remix_full'])==1
    # 2026-11-18: two added H3 pose workflows (owner: 发布); existing entries stay byte-for-byte.
    assert len([w for w in candidate['workflows'] if w['id'] in ('h3_pose_replace','h3_pose_transfer')])==2
    assert len([w for w in candidate['workflows'] if w['id']=='anime_stocking_render'])==1
    candidate['workflows']=[w for w in candidate['workflows'] if w['id'] not in ('qwen21_wardrobe','qwen21_gpu','h3_remix_full','h3_reference_optimized',
                                                                                    'h3_pose','h3_pose_replace','h3_pose_transfer','anime_stocking_render')]
    # 2026-10-20 owner decision: h3_edit_n duration capped at 25 s, the only reviewed change to an existing workflow.
    duration=next(w for w in previous['workflows'] if w['id']=='h3_edit_n')['rh_params']['duration']
    assert 'max' not in duration
    duration['max']=25
    assert candidate==previous, 'Existing workflow definitions must remain intact'


def test_all_packaged_resources_are_content_addressed():
    manifest=json.loads((ROOT/'static/app-manifest.json').read_text(encoding='utf8'))
    for url in manifest['assets']:
        file=ROOT/url.lstrip('/')
        assert hashlib.sha256(file.read_bytes()).hexdigest()[:12]==file.name.split('.')[-2]


def serve_page(page, legacy=False, requests=None, block_scene=False):
    requests = requests if requests is not None else []
    def serve(route):
        request = route.request
        path = unquote(urlparse(request.url).path)
        requests.append((request.method, path, request.resource_type))
        if request.method != 'GET':
            return route.fulfill(status=503,json={'error':'offline: paid requests forbidden'})
        if path == '/api/auth/me':
            return route.fulfill(json={'enabled':False,'authenticated':False})
        if path == '/api/workflows':
            return route.fulfill(json=[{'id':'fixture-'+kind,'kind':kind,'backend':'runninghub','name':'测试工作流',
                'rh_media':{},'rh_params':{'prompt':{'type':'text','label':'提示词','default':'测试'}}}
                for kind in ('video','rh_workflow')])
        if path.startswith('/api/'):
            return route.fulfill(json=[])
        if path=='/favicon.ico':return route.fulfill(status=204)
        if block_scene and ('workbench.' in path or path.endswith('/workbench.js')):return route.abort()
        if path in ('/','/realism','/video'):
            file=ROOT/'static'/({'/':'index.html','/realism':'realism.html','/video':'video.html'}[path] if legacy else 'app.html')
        else:file=ROOT/path.lstrip('/')
        if file.resolve().is_relative_to(ROOT/'static') and file.is_file():
            return route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
        return route.fulfill(status=404)
    page.route('**/*',serve)
    return requests


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--disable-webgl'],
                                  **({} if Path(p.chromium.executable_path).exists() else {'channel':'chrome'}))
        yield browser
        browser.close()


def current(page):
    return page.locator('.page-host:not([hidden])')


def test_shadow_hosts_reveal_persistent_canvas():
    """Real WebGL, offline routes: page hosts must not mask the global scene."""
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--use-angle=swiftshader','--enable-unsafe-swiftshader'],
                                  **({} if Path(p.chromium.executable_path).exists() else {'channel':'chrome'}))
        page=browser.new_page(viewport={'width':1440,'height':900})
        # This checks canvas visibility, not animation throughput. Pause before
        # the first frame so software WebGL cannot starve navigation/clicks.
        page.add_init_script("localStorage.setItem('jt-singularity-paused','true')")
        requests=serve_page(page)
        try:
            page.goto('http://fixture.test/')
            page.wait_for_function("document.body.dataset.singularity === 'ready'",timeout=60000)
            expect(page.locator('#singularityMotion')).to_have_attribute('aria-pressed','true')
            for route in ('/','/realism','/video','/'):
                page.locator(f'body > .app-shell > .topbar a[href="{route}"]').click()
                page.wait_for_function('document.body.dataset.page === '+json.dumps(route))
                backgrounds=current(page).evaluate('''host => [host,
                  host.shadowRoot.querySelector('.jt-page-body'),
                  host.shadowRoot.querySelector('.app-shell')].map(el=>getComputedStyle(el).backgroundColor)''')
                assert backgrounds==['rgba(0, 0, 0, 0)']*3, (route,backgrounds)
                assert page.evaluate('jtApp.metrics.renderers')==1
            preview=current(page).locator('.preview-stage')
            assert preview.evaluate("(el)=>Number(getComputedStyle(el).backgroundColor.match(/[\\d.]+/g)[3]??1)") < .2
            # Paint an unmistakable backdrop at the actual canvas layer. Pixel
            # comparison detects opaque ancestors, not just the host declaration.
            page.locator('#singularityCanvas').evaluate("el=>{el.style.background='rgb(255,0,255)';el.querySelectorAll('canvas').forEach(c=>c.style.visibility='hidden')}")
            page.wait_for_timeout(1100)
            visible=preview.screenshot(animations='disabled')
            page.locator('#singularityCanvas').evaluate("el=>el.style.visibility='hidden'")
            hidden=preview.screenshot(animations='disabled')
            from PIL import Image, ImageChops
            import io
            diff=ImageChops.difference(Image.open(io.BytesIO(visible)).convert('RGB'),Image.open(io.BytesIO(hidden)).convert('RGB'))
            assert diff.getbbox(), 'Empty preview masks the global canvas layer'
            preview.evaluate("el=>el.classList.add('has-results')")
            result=preview.evaluate('(el)=>({color:getComputedStyle(el).backgroundColor,image:getComputedStyle(el).backgroundImage})')
            assert result['color']!='rgba(0, 0, 0, 0)' or result['image']!='none'
            assert page.evaluate('document.body.dataset.singularity')=='ready'
            assert not [r for r in requests if r[0]!='GET']
        finally:
            browser.close()


@pytest.mark.parametrize('width',[390,1440])
def test_keep_alive_navigation_and_back_forward(browser,width):
    page=browser.new_page(viewport={'width':width,'height':900})
    requests=serve_page(page)
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    try:
        page.goto('http://fixture.test/')
        expect(current(page).locator('#genApiBtn')).to_be_enabled()
        current(page).locator('input[name=promptModeRadio][value=manual]').check()
        current(page).locator('#manualPositive').fill('状态保留测试')
        current(page).locator('.acc-chip[data-group=params]').click()
        current(page).locator('#genSeed').fill('123456')
        page.locator('body > .app-shell > .topbar a[href="/realism"]').click()
        # 2026-11-10: the scheme card stands in for the select, which stays in the page but is no longer drawn.
        expect(current(page).locator('.wb-scheme')).to_be_visible()
        # DOM state, including custom properties and file objects, must retain identity.
        current(page).evaluate('(host)=>host.shadowRoot.querySelector("#workflowSelect").dataset.kept="realism"')
        page.locator('body > .app-shell > .topbar a[href="/video"]').click()
        expect(current(page).locator('#wfForm textarea')).to_be_visible()
        current(page).locator('#wfForm textarea').fill('视频参数保留')
        page.locator('body > .app-shell > .topbar a[href="/"]').click()
        expect(current(page).locator('#manualPositive')).to_have_value('状态保留测试')
        expect(current(page).locator('#genSeed')).to_have_value('123456')
        page.go_back();expect(current(page).locator('#wfForm textarea')).to_have_value('视频参数保留')
        page.go_back();expect(current(page).locator('#workflowSelect')).to_have_attribute('data-kept','realism')
        page.go_forward();expect(current(page).locator('#wfForm textarea')).to_have_value('视频参数保留')
        assert len([r for r in requests if r[2]=='document'])==1
        assert len([r for r in requests if r[1]=='/api/workflows'])==1
        assert not [r for r in requests if r[0]!='GET']
        assert not errors, errors
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    finally:page.close()


@pytest.mark.parametrize('path',['/','/realism','/video'])
def test_direct_route_refresh_and_scene_failure(browser,path):
    page=browser.new_page(reduced_motion='reduce')
    serve_page(page,block_scene=True)
    try:
        page.goto('http://fixture.test'+path)
        expect(current(page).locator('.creation-pane')).to_be_visible()
        page.reload()
        expect(current(page).locator('.creation-pane')).to_be_visible()
        assert page.evaluate('document.body.dataset.page')==path
        assert page.locator('iframe').count()==0
    finally:page.close()


@pytest.mark.parametrize('path',['/','/realism','/video'])
def test_phone_generate_dock_stays_reachable_without_covering_the_form(browser,path):
    """Accretion dock: generate stays on screen; a long form scrolls in its own panel above the dock."""
    page=browser.new_page(viewport={'width':390,'height':844},reduced_motion='reduce')
    requests=serve_page(page)
    try:
        page.goto('http://fixture.test'+path)
        expect(current(page).locator('.creation-footer')).to_be_visible()
        if path=='/':current(page).locator('.acc-chip[data-group=person]').click()
        expect(current(page).locator('.creation-scroll')).to_be_visible()
        # A form several screens long must neither push generate off screen nor slide under the dock.
        # The creator shows one group at a time; its long group is the character options.
        target='#drawers' if path=='/' else '.creation-scroll'
        current(page).evaluate("(host,target)=>host.shadowRoot.querySelector(target).insertAdjacentHTML('beforeend','<div id=\"dockFixture\" style=\"height:2400px\"></div>')",target)
        dock=current(page).evaluate('''host=>{const root=host.shadowRoot,pane=root.querySelector('.creation-pane'),footer=root.querySelector('.creation-footer'),panel=root.querySelector('.creation-scroll');
            const generate=[...footer.querySelectorAll('button.primary')].find(button=>button.offsetParent).getBoundingClientRect();
            return {position:getComputedStyle(pane).position,background:getComputedStyle(pane).backgroundColor,top:generate.top,bottom:generate.bottom,
              footerTop:footer.getBoundingClientRect().top,panelTop:panel.getBoundingClientRect().top,panelBottom:panel.getBoundingClientRect().bottom,scrollable:panel.scrollHeight>panel.clientHeight}}''')
        assert dock['position']=='fixed' and dock['top']>=0 and dock['bottom']<=844, dock
        assert dock['panelTop']>=0 and dock['panelBottom']<=dock['footerTop']+1 and dock['scrollable'], dock
        # Opaque enough to read over the scene.
        assert float((dock['background'].split(',')+['1'])[3].strip(' )') if dock['background'].startswith('rgba') else 1)>=.85, dock
        # The end of the form scrolls into the panel, above the dock.
        end=current(page).evaluate('''host=>{const root=host.shadowRoot,panel=root.querySelector('.creation-scroll');panel.scrollTop=panel.scrollHeight;
            return {fixture:root.querySelector('#dockFixture').getBoundingClientRect().bottom,footer:root.querySelector('.creation-footer').getBoundingClientRect().top}}''')
        assert end['fixture']<=end['footer']+1, end
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not [r for r in requests if r[0]!='GET']
    finally:page.close()


def test_scene_controls_share_one_topbar_menu(browser):
    page=browser.new_page(viewport={'width':1440,'height':900},reduced_motion='reduce')
    serve_page(page)
    try:
        page.goto('http://fixture.test/')
        toggle=page.locator('#sceneMenuOpen')
        expect(toggle).to_be_visible()
        visible=page.locator('body > .app-shell > .topbar .topbar-tools').evaluate("el=>[...el.querySelectorAll('button')].filter(b=>b.offsetParent).map(b=>b.id)")
        assert visible==['favOpen','histOpen','sceneMenuOpen'], visible
        items=['#singularityMotion','#singularityFocus','#appearanceOpen']
        for item in items:expect(page.locator(item)).to_be_hidden()
        toggle.click()
        expect(toggle).to_have_attribute('aria-expanded','true')
        for item in items:expect(page.locator('#sceneMenu '+item)).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#sceneMenu')).to_be_hidden()
        expect(toggle).to_have_attribute('aria-expanded','false')
        expect(toggle).to_be_focused()
        toggle.click()
        page.locator('#appearanceOpen').click()
        expect(page.locator('#appearancePanel')).to_be_visible()
        expect(page.locator('#sceneMenu')).to_be_hidden()
        page.keyboard.press('Escape')
        expect(page.locator('#appearancePanel')).to_be_hidden()
        expect(toggle).to_be_focused()
        toggle.click()
        page.locator('body > .app-shell > .topbar .brand').click()
        expect(page.locator('#sceneMenu')).to_be_hidden()
    finally:page.close()


def test_creator_loads_only_selected_style_then_switches(browser):
    page=browser.new_page();requests=serve_page(page,block_scene=True)
    try:
        page.goto('http://fixture.test/')
        expect(current(page).locator('#genApiBtn')).to_be_enabled()
        styles=[r[1] for r in requests if '/assets/style-' in r[1]]
        assert len(styles)==1,styles
        assert not any('style-configs.' in r[1] for r in requests)
        current(page).locator('.acc-chip[data-group=style]').click()
        current(page).locator('[data-style=graphic]').click()
        expect(current(page).locator('[data-style=graphic]')).to_have_class('active')
        assert len([r for r in requests if '/assets/style-' in r[1]])==2
    finally:page.close()


def test_task_recovery_keeps_polling_when_page_is_hidden_without_resubmit(browser):
    page=browser.new_page();requests=serve_page(page)
    page.add_init_script("sessionStorage.setItem('jt-active-main-api','mock-running')")
    terminal=False;polls=[]
    def status(route):
        polls.append(True)
        route.fulfill(json={'id':'mock-running','generation_backend':'api','status':'error' if terminal else 'running',
            'provider_status':'API_ERROR' if terminal else 'API_GENERATING','created':1,'error':'离线模拟失败','elapsed':1,'images':[]})
    page.route('**/api/job/mock-running',status)
    try:
        page.goto('http://fixture.test/')
        expect(current(page).locator('#genApiBtn')).to_have_attribute('aria-busy','true')
        page.locator('body > .app-shell > .topbar a[href="/video"]').click()
        expect(current(page).locator('#wfForm')).to_be_visible()
        terminal=True
        page.wait_for_function("sessionStorage.getItem('jt-active-main-api')===null",timeout=15000)
        page.locator('body > .app-shell > .topbar a[href="/"]').click()
        expect(current(page).locator('#genApiBtn')).to_be_enabled()
        expect(current(page).locator('#genApiBtn')).to_contain_text('生成失败')
        assert len(polls)>=2
        assert not [r for r in requests if r[0]!='GET']
    finally:page.close()


def test_static_routes_and_immutable_headers_over_real_local_http():
    import importlib.util
    import threading
    import urllib.request
    spec=importlib.util.spec_from_file_location('shell_http',ROOT/'server.py')
    panel=importlib.util.module_from_spec(spec);spec.loader.exec_module(panel)
    class Handler(panel.Handler):
        def _upload_session(self,create=False):return ('test',None)
        def log_message(self,*args):pass
    server=panel.BoundedHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for route in ['/','/realism','/video']:
            with opener.open(f'http://127.0.0.1:{server.server_port}'+route,timeout=5) as response:
                assert b'pageRoot' in response.read()
                assert 'no-cache' in response.headers['Cache-Control']
        manifest=json.loads((ROOT/'static/app-manifest.json').read_text(encoding='utf8'))
        for route in [manifest['main'],manifest['pages']['/']['markup'],manifest['pages']['/']['css']]:
            with opener.open(f'http://127.0.0.1:{server.server_port}'+route,timeout=5) as response:
                assert response.headers['Cache-Control']=='public, max-age=31536000, immutable'
    finally:server.shutdown();server.server_close();thread.join(timeout=5)


def test_scoped_api_settings_and_shared_appearance(browser):
    page=browser.new_page();serve_page(page)
    try:
        page.goto('http://fixture.test/')
        expect(current(page).locator('#genApiBtn')).to_be_enabled()
        current(page).locator('.acc-chip[data-group=engine]').click()
        current(page).locator('.acc-option[data-engine=api]').click()
        current(page).locator('#apiDrawerOpen').click()
        expect(current(page).locator('#apiModel')).to_be_visible()
        current(page).locator('#apiModel').select_option('gpt-image-2')
        page.keyboard.press('Escape')
        expect(current(page).locator('#apiDrawer')).to_be_hidden()
        page.locator('#sceneMenuOpen').click()
        expect(page.locator('#appearanceOpen')).to_be_visible()
        page.locator('#appearanceOpen').click()
        page.locator('input[type=number][data-appearance=glassBlur]').fill('7')
        page.locator('input[type=number][data-appearance=glassOpacity]').fill('0.32')
        page.keyboard.press('Escape')
        assert current(page).locator('.creation-pane').evaluate('(el)=>getComputedStyle(el).backdropFilter')=='none'
        assert '0.32' in current(page).locator('.creation-pane').evaluate('(el)=>getComputedStyle(el).backgroundColor')
        page.locator('body > .app-shell > .topbar a[href="/video"]').click()
        page.locator('body > .app-shell > .topbar a[href="/"]').click()
        current(page).locator('#apiDrawerOpen').click()
        expect(current(page).locator('#apiModel')).to_have_value('gpt-image-2')
        page.keyboard.press('Escape')
        page.locator('body > .app-shell > .topbar #histOpen').click()
        expect(current(page).locator('#histOverlay')).to_have_class('library-overlay open')
    finally:page.close()
