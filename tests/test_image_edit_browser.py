import json
from pathlib import Path
import pytest
from playwright.sync_api import expect
from test_app_shell import browser, serve_page, current
from test_workbench_glass_layout import built_pages

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = json.loads((ROOT/'config.json').read_text(encoding='utf-8'))['workflows']
if isinstance(WORKFLOWS, dict): WORKFLOWS=list(WORKFLOWS.values())


@pytest.mark.parametrize('width', [390,1440])
@pytest.mark.parametrize('use_clothing', [True,False])
def test_image_editor_upload_paste_queue_redo_and_remove(browser, tmp_path, width, use_clothing):
    page=browser.new_page(viewport={'width':width,'height':1000}, reduced_motion='reduce')
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    serve_page(page,block_scene=True)
    page.route('**/api/workflows',lambda route:route.fulfill(json=WORKFLOWS))
    jobs=[];submitted=[];uploads=[];drafts=[]
    page.route('**/api/image-edit-queue',lambda route:route.fulfill(json={'jobs':jobs,'running':0,'waiting':len(jobs),'limit':2}))
    def upload(route):
        uploads.append(route.request.post_data_json)
        route.fulfill(json={'upload_id':str(len(uploads))})
    page.route('**/api/upload-start',upload)
    page.route('**/api/upload-chunk?*',lambda route:route.fulfill(json={'offset':len(route.request.post_data_buffer)}))
    page.route('**/api/upload-finish',lambda route:route.fulfill(json={'uploadToken':'token-'+route.request.post_data_json['upload_id']}))
    def generate(route):
        payload=route.request.post_data_json;submitted.append(payload)
        jobs.append({'id':'a'*12,'workflow':'qwen21_wardrobe','wf_name':'Qwen 2.1 · 固定人物换装','status':'queued','position':1,'editable':True,'revision':0,'media':{'person':'person.png','clothing':'dress.png'},'params':payload['params'],'created':1,'style_id':'realism','images':[]})
        route.fulfill(json={'job_id':'a'*12})
    page.route('**/api/image-edit-generate',generate)
    def restore(route):
        drafts.append(route.request.method)
        route.fulfill(json=dict(jobs[0],media={key:{'filename':key+'.png','valid':True,'token':token}
                                              for key,token in submitted[0]['media'].items()}))
    page.route('**/api/image-edit-redo-draft?job_id=*',restore)
    try:
        page.goto('http://fixture.test/realism')
        host=current(page)
        expect(host.locator('#workflowSelect')).to_have_value('qwen21_wardrobe')
        expect(host.locator('.drop')).to_have_count(2)
        page.evaluate("""() => {const b=document.createElement('canvas');b.width=20;b.height=20; b.getContext('2d').fillRect(0,0,20,20);window.testPng=b.toDataURL('image/png').split(',')[1]}""")
        import base64
        image=base64.b64decode(page.evaluate('window.testPng'))
        host.locator('.drop[data-media-key="person"] input[type=file]').set_input_files({'name':'person.png','mimeType':'image/png','buffer':image})
        expect(host.locator('.upload-status.ok')).to_have_count(1)
        toggle=host.get_by_role('button',name='使用图二参考图',exact=True)
        expect(toggle).to_have_attribute('aria-pressed','true')
        toggle.click()
        expect(host.locator('.drop[data-media-key="clothing"]')).to_be_hidden()
        expect(host.locator('#generateBtn')).to_be_enabled()
        toggle.click()
        host.locator('.compact-media-slot[data-slot=clothing]').click()
        expect(host.locator('.drop[data-media-key="clothing"]')).to_be_visible()
        expect(host.locator('#generateBtn')).to_be_disabled()
        host.locator('.drop[data-media-key="clothing"] .paste-target').click()
        host.locator('.drop[data-media-key="clothing"]').evaluate("""(el,base64) => {const file=new File([Uint8Array.from(atob(base64),c=>c.charCodeAt(0))],'dress.png',{type:'image/png'});const dt=new DataTransfer();dt.items.add(file);el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))}""",page.evaluate('window.testPng'))
        expect(host.locator('.upload-status.ok')).to_have_count(2)
        assert len(uploads)==2
        remove=host.locator('.drop[data-media-key="person"] .media-remove')
        assert remove.text_content()==''
        host.locator('.compact-media-slot[data-slot=person]').click()
        remove.click()
        expect(host.locator('#generateBtn')).to_be_disabled()
        host.locator('.drop[data-media-key="person"] input[type=file]').set_input_files({'name':'person.png','mimeType':'image/png','buffer':image})
        expect(host.locator('#generateBtn')).to_be_enabled()
        toggle.click()
        expect(host.locator('.drop[data-media-key="clothing"]')).to_be_hidden()
        toggle.click()
        host.locator('.compact-media-slot[data-slot=clothing]').click()
        expect(host.locator('.drop[data-media-key="clothing"] .local-image-preview')).to_be_visible()
        expect(host.locator('#generateBtn')).to_be_enabled()
        if not use_clothing:toggle.click()
        host.locator('#generateBtn').click()
        expect(host.locator('.task-card')).to_have_count(1)
        assert submitted[0]['media']==({'person':'token-3','clothing':'token-2'} if use_clothing else {'person':'token-3'})
        assert submitted[0]['params']['use_clothing'] is use_clothing
        expect(host.locator('.task-badge')).to_contain_text('排队')
        jobs[0].update(status='error',editable=False,redoable=True,provider_status='FAILED',error='offline failure')
        page.reload()
        expect(current(page).locator('.task-redo')).to_have_count(1)
        current(page).locator('.task-card').hover()
        with page.expect_request('**/api/image-edit-redo-draft?job_id=*'):
            current(page).locator('.task-redo-quick').click()
        expect(current(page).locator('#generateStatus')).to_contain_text('已恢复任务配置')
        assert drafts==['GET'] and len(submitted)==1
        expect(current(page).locator('#generateBtn')).to_be_enabled()
        current(page).locator('#generateBtn').click()
        expect(current(page).locator('#generateStatus')).to_contain_text('已加入图片编辑队列')
        assert len(submitted)==2 and 'redo_job_id' not in submitted[-1]
        assert submitted[-1]['media']==submitted[0]['media']
        assert errors==[]
        page.screenshot(path=str(tmp_path/f'image-edit-{width}.png'))
    finally:page.close()


@pytest.mark.parametrize('workflow_id', ['qwen21_wardrobe', 'realism_qwen_zi', 'realcomic', 'realism_4k_text'])
@pytest.mark.parametrize('expired', [False, True])
def test_rebuilt_image_redo_restores_native_form_without_submission(browser, built_pages, workflow_id, expired):
    """Run the actual rebuilt native page; every request is intercepted locally."""
    page=browser.new_page(viewport={'width':1440,'height':1000},reduced_motion='reduce')
    requests=serve_page(page,block_scene=True)
    page.route('**/realism',lambda route:route.fulfill(body=built_pages['realism'],content_type='text/html'))
    page.route('**/api/workflows',lambda route:route.fulfill(json=WORKFLOWS))
    workflow=next(w for w in WORKFLOWS if w['id']==workflow_id)
    params={key:mapping.get('default',workflow.get('params_defaults',{}).get(key,''))
            for key,mapping in workflow.get('rh_params',{}).items()}
    prompt_key=next(key for key in ('prompt','instruction','requirements') if key in params)
    params[prompt_key]='Original image configuration'
    if 'negative' in params:params['negative']='Original negative prompt'
    if 'seed' in params:params['seed']='1234567890123456'
    if workflow_id=='qwen21_wardrobe':params.update(use_clothing=False,resolution=0,steps=23,cfg=1.7)
    if workflow_id=='realism_4k_text':params.update(use_custom_size=True,width=768,height=1024,stage1_lora=True)
    names={key:key+'.png' for key in workflow.get('rh_media',{})
           if key!='clothing'}
    source=dict(id='original',workflow=workflow_id,wf_name=workflow['name'],status='error',
                provider_status='FAILED',error='Offline failure',redoable=True,editable=False,
                params=params,media=names,created=1,images=[])
    draft=dict(source,media={key:dict(filename=name,valid=not expired,expired=expired,
                                     token=None if expired else 'upl_'+key+'x'*40)
                            for key,name in names.items()})
    if workflow_id=='qwen21_wardrobe' and not expired:
        # A disabled optional reference must not block the still-valid required image.
        draft['media']['clothing']=dict(filename='old-clothing.png',valid=False,expired=True,token=None)
    page.route('**/api/image-edit-queue',lambda route:route.fulfill(json={
        'jobs':[source],'running':0,'waiting':0,'limit':2}))
    posts=[];drafts=[];errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    def restore(route):
        drafts.append(route.request.method);route.fulfill(json=draft)
    def generate(route):
        posts.append(route.request.post_data_json);route.fulfill(json={'job_id':'new-image-job'})
    page.route('**/api/image-edit-redo-draft?job_id=original',restore)
    page.route('**/api/image-edit-generate',generate)
    try:
        page.goto('http://fixture.test/realism')
        page.locator('.task-card').hover();page.locator('.task-redo-quick').click()
        expect(page.locator('#generateStatus')).to_contain_text('已恢复任务配置')
        assert drafts==['GET'] and posts==[]
        expect(page.locator('#workflowSelect')).to_have_value(workflow_id)
        for key,value in params.items():
            control=page.locator('[data-control-key="'+key+'"] > textarea, [data-control-key="'+key+'"] > input, [data-control-key="'+key+'"] > select, [data-control-key="'+key+'"] .bool-row input').first
            if isinstance(value,bool):
                assert control.is_checked() is value
            else:expect(control).to_have_value(str(value))
        if expired and names:
            expect(page.locator('#generateBtn')).to_be_disabled()
            for key in names:
                expect(page.locator('[data-control-key="'+key+'"] .upload-status')).to_contain_text('原素材已过期，请重新上传')
        else:
            expect(page.locator('#generateBtn')).to_be_enabled()
            page.locator('[data-control-key="'+prompt_key+'"] textarea').fill('Modified image configuration')
            page.locator('#generateBtn').click()
            expect(page.locator('#generateStatus')).to_contain_text('已加入图片编辑队列')
            assert len(posts)==1 and 'redo_job_id' not in posts[0]
            assert posts[0]['workflow']==workflow_id
            assert posts[0]['params'][prompt_key]=='Modified image configuration'
            assert posts[0]['media']=={key:'upl_'+key+'x'*40 for key in names}
        assert not errors
        assert not [request for request in requests if request[0]!='GET']
    finally:page.close()


@pytest.mark.parametrize('upload_is_target', [False, True])
def test_rebuilt_image_redo_isolates_late_upload_and_preserves_other_workflow(browser, built_pages, upload_is_target):
    page=browser.new_page(viewport={'width':1440,'height':1000},reduced_motion='reduce')
    serve_page(page,block_scene=True)
    page.route('**/realism',lambda route:route.fulfill(body=built_pages['realism'],content_type='text/html'))
    page.route('**/api/workflows',lambda route:route.fulfill(json=WORKFLOWS))
    workflow=next(w for w in WORKFLOWS if w['id']=='qwen21_wardrobe')
    params={'prompt':'Restored image prompt','seed':'23','use_clothing':False}
    source=dict(id='original',workflow=workflow['id'],wf_name=workflow['name'],status='error',
                provider_status='FAILED',redoable=True,editable=False,params=params,
                media={'person':'original.png'},created=1,images=[])
    token='upl_original'+'x'*40
    draft=dict(source,media={'person':{'filename':'original.png','valid':True,'token':token}})
    page.route('**/api/image-edit-queue',lambda route:route.fulfill(json={
        'jobs':[source],'running':0,'waiting':0,'limit':2}))
    page.route('**/api/image-edit-redo-draft?job_id=original',lambda route:route.fulfill(json=draft))
    page.route('**/api/upload-start',lambda route:route.fulfill(json={'upload_id':'pending-upload'}))
    page.route('**/api/upload-chunk?*',lambda route:route.fulfill(json={'offset':len(route.request.post_data_buffer)}))
    pending=[];posts=[];errors=[]
    page.route('**/api/upload-finish',lambda route:pending.append(route))
    page.route('**/api/image-edit-generate',lambda route:(posts.append(route.request.post_data_json),
                                                     route.fulfill(json={'job_id':'new-job'})))
    page.on('pageerror',lambda error:errors.append(str(error)))
    try:
        page.goto('http://fixture.test/realism')
        expect(page.locator('#workflowSelect')).to_have_value('qwen21_wardrobe')
        if not upload_is_target:
            page.locator('#workflowSelect').select_option('realism_qwen_zi')
            page.locator('[data-control-key="instruction"] textarea').fill('Keep this other workflow draft')
        key='person' if upload_is_target else 'image'
        image=bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000b49444154789c636000020000050001a5f645400000000049454e44ae426082')
        page.locator('.drop[data-media-key="'+key+'"] input[type=file]').set_input_files(
            {'name':'late.png','mimeType':'image/png','buffer':image})
        expect(page.locator('.upload-status').filter(has_text='上传中')).to_have_count(1)
        # Let the normal resumable upload reach its held final response.
        page.wait_for_function("() => document.querySelector('.upload-status').textContent.includes('接收中')")
        assert len(pending)==1
        page.locator('.task-card').hover();page.locator('.task-redo-quick').click()
        expect(page.locator('#generateStatus')).to_contain_text('已恢复任务配置')
        pending[0].fulfill(json={'uploadToken':'upl_late_upload'+'x'*40})
        expect(page.locator('[data-control-key="person"] .upload-status')).to_have_text('✓ original.png 已上传')
        page.locator('#generateBtn').click()
        expect(page.locator('#generateStatus')).to_contain_text('已加入图片编辑队列')
        assert len(posts)==1 and posts[0]['media']=={'person':token}
        if not upload_is_target:
            page.locator('#workflowSelect').select_option('realism_qwen_zi')
            expect(page.locator('[data-control-key="instruction"] textarea')).to_have_value('Keep this other workflow draft')
            expect(page.locator('[data-control-key="image"] .upload-status')).to_have_text('✓ late.png 已上传')
            expect(page.locator('#generateBtn')).to_be_enabled()
        assert not errors
    finally:page.close()


def test_every_video_workflow_has_shared_upload_and_retains_parameters(browser):
    page=browser.new_page(reduced_motion='reduce')
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    serve_page(page,block_scene=True)
    page.route('**/api/workflows',lambda route:route.fulfill(json=WORKFLOWS))
    try:
        page.goto('http://fixture.test/video')
        host=current(page)
        for workflow in [w for w in WORKFLOWS if w.get('kind')=='video' and not w.get('hidden')]:
            host.locator('.wb-scheme').click();host.locator('.wb-card[data-pick="'+workflow['id']+'"]').click()
            expect(host.locator('.drop')).to_have_count(len(workflow.get('rh_media',{})))
            expect(host.locator('.paste-target')).to_have_count(sum(m.get('type')=='image' for m in workflow.get('rh_media',{}).values()))
            for remove in host.locator('.media-remove').all():assert remove.text_content()==''
        ids=[w['id'] for w in WORKFLOWS if w.get('kind')=='video' and not w.get('hidden') and 'prompt' in w.get('rh_params',{})]
        host.locator('.wb-scheme').click();host.locator('.wb-card[data-pick="'+ids[0]+'"]').click()
        host.locator('#param_prompt').fill('keep this prompt')
        host.locator('.wb-scheme').click();host.locator('.wb-card[data-pick="'+ids[1]+'"]').click()
        host.locator('.wb-scheme').click();host.locator('.wb-card[data-pick="'+ids[0]+'"]').click()
        expect(host.locator('#param_prompt')).to_have_value('keep this prompt')
        assert errors==[]
    finally:page.close()
