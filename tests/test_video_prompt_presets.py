from test_app_shell import browser, serve_page
from playwright.sync_api import expect


def test_prompt_presets_survive_reload_without_submitting(browser, tmp_path):
    page=browser.new_page(viewport={'width':1440,'height':1000})
    requests=serve_page(page,block_scene=True)
    page.route('**/api/video-queue',lambda r:r.fulfill(json={'jobs':[],'running':0,'waiting':0,'limit':2}))
    try:
        page.goto('http://fixture.test/video')
        box=page.locator('.prompt-presets')
        expect(box.locator('.prompt-preset-slots button')).to_have_count(6)
        page.locator('#param_prompt').fill('保留镜头运动，使用自然光')
        box.get_by_role('textbox',name='预设名称').fill('自然光')
        box.get_by_role('button',name='保存当前').click()
        expect(box).to_contain_text('已保存')
        page.reload()
        box=page.locator('.prompt-presets')
        expect(box.locator('.prompt-preset-slots button').first).to_have_text('自然光')
        page.locator('#param_prompt').fill('其他内容')
        box.get_by_role('button',name='套用',exact=True).click()
        expect(page.locator('#param_prompt')).to_have_value('保留镜头运动，使用自然光')
        box.locator('.prompt-preset-slots button').nth(1).click()
        expect(box.get_by_role('button',name='套用',exact=True)).to_be_disabled()
        box.locator('.prompt-preset-slots button').first.click()
        page.once('dialog',lambda d:d.dismiss())
        box.get_by_role('button',name='清空',exact=True).click()
        expect(box.get_by_role('button',name='套用',exact=True)).to_be_enabled()
        page.screenshot(path=str(tmp_path/'presets.png'),full_page=True)
        page.once('dialog',lambda d:d.accept())
        box.get_by_role('button',name='清空',exact=True).click()
        expect(page.locator('#param_prompt')).to_have_value('保留镜头运动，使用自然光')
        page.reload()
        expect(page.locator('.prompt-presets').get_by_role('button',name='套用',exact=True)).to_be_disabled()
        assert not [r for r in requests if r[0]=='POST']
    finally:page.close()


def test_builtin_presets_fill_unsaved_slots_and_come_back_after_clearing(browser, tmp_path):
    import json
    from pathlib import Path
    from test_app_shell import current
    config = json.loads((Path(__file__).resolve().parents[1] / 'config.json').read_text(encoding='utf-8'))
    builtin = next(w for w in config['workflows'] if w['id'] == 'h3_pose_replace')['prompt_presets']
    for workflow in config['workflows']:
        if workflow['id'] == 'h3_pose_replace': workflow['hidden'] = False
    names = [p['name'] for p in builtin]
    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
    requests = serve_page(page, block_scene=True)
    page.route('**/api/workflows', lambda r: r.fulfill(json=config['workflows']))
    page.route('**/api/video-queue', lambda r: r.fulfill(json={'jobs': [], 'running': 0, 'waiting': 0, 'limit': 2}))

    def open_replace():
        host = current(page)
        host.locator('.wb-scheme').click()
        host.locator('.wb-card[data-pick=h3_pose_replace]').click()
        return host.locator('.prompt-presets')

    try:
        page.goto('http://fixture.test/video')
        box = open_replace()
        slots = box.locator('.prompt-preset-slots button')
        expect(slots).to_have_count(6)
        assert slots.all_inner_texts() == names
        expect(box.locator('.prompt-preset-slots button.builtin')).to_have_count(6)
        expect(box).to_contain_text('未保存的位置显示内置预设')
        expect(box.get_by_role('button', name='清空', exact=True)).to_be_disabled()
        slots.nth(2).click()
        box.get_by_role('button', name='套用', exact=True).click()
        expect(page.locator('#param_prompt')).to_have_value(builtin[2]['prompt'])

        slots.first.click()
        page.locator('#param_prompt').fill('我的提示词')
        box.get_by_role('textbox', name='预设名称').fill('我的')
        page.once('dialog', lambda d: d.dismiss())
        box.get_by_role('button', name='保存当前').click()
        expect(slots.first).to_have_text(names[0])
        page.once('dialog', lambda d: d.accept())
        box.get_by_role('button', name='保存当前').click()
        expect(slots.first).to_have_text('我的')
        expect(box.locator('.prompt-preset-slots button.builtin')).to_have_count(5)

        page.reload()
        box = open_replace()
        slots = box.locator('.prompt-preset-slots button')
        expect(slots.first).to_have_text('我的')
        expect(slots.nth(1)).to_have_text(names[1])
        page.locator('#param_prompt').fill('其他')
        box.get_by_role('button', name='套用', exact=True).click()
        expect(page.locator('#param_prompt')).to_have_value('我的提示词')
        page.once('dialog', lambda d: d.accept())
        box.get_by_role('button', name='清空', exact=True).click()
        expect(slots.first).to_have_text(names[0])
        expect(box).to_contain_text('恢复为内置预设')
        box.get_by_role('button', name='套用', exact=True).click()
        expect(page.locator('#param_prompt')).to_have_value(builtin[0]['prompt'])
        page.screenshot(path=str(tmp_path / 'builtin-presets.png'), full_page=True)
        assert not [r for r in requests if r[0] == 'POST']
    finally:
        page.close()
