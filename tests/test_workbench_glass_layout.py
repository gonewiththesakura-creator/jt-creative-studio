"""Render freshly built pages without scripts/network or paid workflow calls."""
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def built_pages(tmp_path_factory):
    root = tmp_path_factory.mktemp("glass-build")
    # The builders now compose many shared sources and helper modules (e.g. 4aa41f6 added
    # workbench_task_runtime.py and sources/image_edit_*), so copy them all.
    shutil.copytree(ROOT / "sources", root / "sources")
    for helper in ROOT.glob("workbench_*.py"):
        shutil.copy2(helper, root / helper.name)
    shutil.copytree(ROOT / "static" / "singularity", root / "static" / "singularity")
    (root / "static" / "previews").mkdir(parents=True)
    for source in (ROOT / "static" / "previews").glob("realism-*.webp"):
        shutil.copy2(source, root / "static" / "previews" / source.name)
    for name in ("realism", "video"):
        builder = f"build_{name}_workbench.py"
        shutil.copy2(ROOT / builder, root / builder)
        subprocess.run([sys.executable, str(root / builder)], check=True, capture_output=True)
    return {
        name: (root / "static" / f"{name}.html").read_text(encoding="utf8")
        for name in ("realism", "video")
    }


def render_without_network(page, html):
    page.set_content(re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S))


def js_function(html, name):
    """Return the full source of `function name(...){...}`, skipping braces inside string literals."""
    start = html.index("function " + name + "(")
    index, depth, quote, templates = html.index("{", start), 0, None, []
    while True:
        char = html[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = None
            elif quote == "`" and html.startswith("${", index):
                templates.append(depth)
                quote = None
                depth += 1
                index += 1
        elif char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if templates and depth == templates[-1]:
                templates.pop()
                quote = "`"
            elif depth == 0:
                return html[start:index + 1]
        index += 1


def render_real_task_card(page, html, name):
    # Run only actual task DOM factories; omit boot code and provider requests.
    # 4aa41f6: the realism (image-edit) page now shares the video task-card runtime.
    functions = ["fmtTime", "refreshTaskCount", "taskGroup", "addTaskCard"]
    code = "const tasks = new Map();\n" + "\n".join(js_function(html, function) for function in functions)
    page.add_script_tag(content=code)
    page.evaluate("""() => {
        addTaskCard('fixture-task','测试任务');
        document.querySelector('.task-view').hidden = false;
    }""")


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True)
        yield browser
        browser.close()


def render_library_runtime(page, html):
    """Exercise generated library handlers with local fixtures and no provider calls."""
    page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body=""))
    page.goto("http://workbench.test")
    render_without_network(page, html)
    page.add_script_tag(content="""
        const WFS = [], workflows = [];
        const histOverlay = document.getElementById('histOverlay');
        const favOverlay = document.getElementById('favOverlay');
        let historyVersion = 0, favoriteVersion = 0, favoriteTimer = null;
        window.fixtureRows = []; window.fallbackJobs = [];
        async function api(url) {
            if (url.startsWith('/api/jobs?')) return window.fixtureRows;
            if (url.startsWith('/api/job/')) return window.fixtureFull;
            if (url === '/api/favorites') return [];
            throw new Error('Unexpected request: ' + url);
        }
        function renderTaskResult(job) { window.fallbackJobs.push(job.id); }
        function jobConfigurationText() { return '测试配置'; }
    """ + "\n".join(js_function(html, name) for name in (
        "safeMediaUrl", "resultMediaKind", "sourceThumbnail", "configurationDetails", "videoCoinText"
    )) + "\nasync " + js_function(html, "history") + "\nasync " + js_function(html, "favorites"))


@pytest.mark.parametrize("name,label", [("realism", "图片编辑"), ("video", "视频")])
def test_rebuilt_libraries_keep_titles_and_empty_states(browser, built_pages, name, label):
    page = browser.new_page()
    try:
        render_library_runtime(page, built_pages[name])
        page.evaluate("async () => { await history(); await favorites(); }")
        assert page.locator('#histOverlay h2').inner_text() == label + ' · 作品库'
        assert page.locator('#favOverlay h2').inner_text() == label + ' · 收藏'
        assert page.locator('#histList p').inner_text() == '还没有' + label + '记录，生成后会出现在这里。'
        assert page.locator('#favList').inner_text() == '还没有' + label + '收藏。在结果上点收藏，它就会出现在这里。'
    finally:
        page.close()


@pytest.mark.parametrize("name", ["realism", "video"])
@pytest.mark.parametrize("handled", [True, False])
def test_rebuilt_library_requests_lightbox_and_keeps_fallback(browser, built_pages, name, handled):
    page = browser.new_page()
    try:
        render_library_runtime(page, built_pages[name])
        result = page.evaluate("""async handled => {
            window.fixtureRows = [{id:'fixture-job',status:'done',created:1,wf_name:'测试作品',params:{}}];
            window.fixtureFull = {id:'fixture-job',images:[
                {url:'/result/movie.mp4',file:'movie.mp4',file_type:'video/mp4'},
                {url:'/result/archive.zip',file:'archive.zip',file_type:'application/zip'},
                {url:'/result/image.png',preview_url:'/preview/image.webp',file:'image.png',file_type:'image/png'}
            ]};
            const events = [];
            window.addEventListener('jt:lightbox', event => {
                events.push({cancelable:event.cancelable,items:event.detail.items});
                if (handled) event.preventDefault();
            });
            histOverlay.classList.add('open');
            await history();
            const button = document.querySelector('.history-summary button');
            await button.onclick();
            return {events, fallbackJobs:window.fallbackJobs,
                libraryOpen:histOverlay.classList.contains('open'), disabled:button.disabled};
        }""", handled)
        assert result['disabled'] is False
        assert result['libraryOpen'] is handled
        assert result['fallbackJobs'] == ([] if handled else ['fixture-job'])
        assert len(result['events']) == 1
        event = result['events'][0]
        assert event['cancelable'] is True
        assert event['items'] == [
            {'kind': 'video', 'src': 'http://workbench.test/result/movie.mp4',
             'full': 'http://workbench.test/result/movie.mp4', 'jobId': 'fixture-job', 'index': 0,
             'label': '测试作品 · movie.mp4'},
            {'kind': 'image', 'src': 'http://workbench.test/preview/image.webp',
             'full': 'http://workbench.test/result/image.png', 'jobId': 'fixture-job', 'index': 2,
             'label': '测试作品 · image.png'},
        ]
    finally:
        page.close()


@pytest.mark.parametrize("name", ["realism", "video"])
@pytest.mark.parametrize("width", [320, 390, 820])
def test_phone_footer_stays_in_flow_and_long_tasks_fit(browser, built_pages, name, width):
    page = browser.new_page(viewport={"width": width, "height": 844})
    try:
        render_without_network(page, built_pages[name])
        render_real_task_card(page, built_pages[name], name)
        page.evaluate("""() => {
            document.querySelector('.creation-scroll').insertAdjacentHTML('beforeend', '<div class="control form"><textarea aria-label="测试提示词">长提示词</textarea></div>');
            document.querySelector('.status').textContent = '生成失败：' + 'longfilename'.repeat(32);
            document.querySelector('.task-name').textContent = 'reference_file_'.repeat(30);
            document.querySelector('.task-meta').textContent = '任务恢复中，正在重新读取远程状态。'.repeat(10);
        }""")
        result = page.evaluate("""() => {
            const footer = document.querySelector('.creation-footer');
            const scroll = document.querySelector('.creation-scroll');
            const preview = document.querySelector('.preview-pane');
            const task = document.querySelector('.task-card');
            return {
                position:getComputedStyle(footer).position,
                ordered:footer.getBoundingClientRect().top >= scroll.getBoundingClientRect().bottom - 1 && preview.getBoundingClientRect().top >= footer.getBoundingClientRect().bottom - 1,
                overflow:document.documentElement.scrollWidth > innerWidth,
                taskOverflow:task.scrollWidth > task.clientWidth + 1,
                fontSize:parseFloat(getComputedStyle(scroll.querySelector('textarea')).fontSize),
                closeSize:parseFloat(getComputedStyle(document.querySelector('.close')).minHeight)
            };
        }""")
        assert result["position"] == "static", result
        assert result["ordered"] and not result["overflow"] and not result["taskOverflow"], result
        assert result["fontSize"] >= 16 and result["closeSize"] >= 44, result
    finally:
        page.close()


@pytest.mark.parametrize("name", ["realism", "video"])
def test_background_variables_reach_inert_layer_and_reduced_motion_stops_edges(browser, built_pages, name):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    try:
        render_without_network(page, built_pages[name])
        page.locator('.creation-pane').hover()
        result = page.evaluate("""() => {
            const root = document.documentElement;
            root.style.setProperty('--app-background-image', 'linear-gradient(rgb(0, 0, 0), rgb(255, 0, 0))');
            root.style.setProperty('--app-background-opacity', '.4');
            const layer = document.querySelector('.app-background');
            if (!layer) return {layer:false};
            const background = getComputedStyle(layer, '::before');
            const shell = document.querySelector('.creation-pane');
            return {layer:true, image:background.backgroundImage, opacity:background.opacity,
                inert:getComputedStyle(layer).pointerEvents === 'none',
                edgeMotion:getComputedStyle(shell,'::after').transitionDuration,
                edgeTransform:getComputedStyle(shell,'::after').transform,
                columns:getComputedStyle(document.querySelector('.studio-grid')).gridTemplateColumns.split(' ').length,
                overflow:document.documentElement.scrollWidth > innerWidth};
        }""")
        assert result["layer"] and result["inert"], result
        assert "linear-gradient" in result["image"] and result["opacity"] == "0.4", result
        assert result["edgeMotion"] == "0s" and result["edgeTransform"] == "none", result
        assert result["columns"] == 2 and not result["overflow"], result
    finally:
        page.close()


@pytest.mark.parametrize("name", ["realism", "video"])
def test_phone_library_keeps_close_visible_and_wide_media_inside_scroll(browser, built_pages, name):
    page = browser.new_page(viewport={"width": 320, "height": 640})
    try:
        render_without_network(page, built_pages[name])
        result = page.evaluate("""() => {
            const overlay = document.querySelector('#favOverlay');
            overlay.classList.add('open');
            const list = overlay.querySelector('.library-scroll');
            list.innerHTML = ('<div class="job"><video width="1920" height="1080" controls></video><div class="note">' + 'filename_'.repeat(80) + '</div></div>').repeat(8);
            list.scrollTop = list.scrollHeight;
            const close = overlay.querySelector('.close').getBoundingClientRect();
            const panel = overlay.querySelector('.library-panel').getBoundingClientRect();
            return {closeVisible:close.top >= 0 && close.bottom <= innerHeight,
                closeSize:close.height, panelFits:panel.bottom <= innerHeight,
                scrolls:list.scrollTop > 0, overflow:list.scrollWidth > list.clientWidth,
                mediaFits:list.querySelector('video').getBoundingClientRect().right <= panel.right};
        }""")
        assert result["closeVisible"] and result["closeSize"] >= 44 and result["panelFits"], result
        assert result["scrolls"] and not result["overflow"] and result["mediaFits"], result
    finally:
        page.close()
