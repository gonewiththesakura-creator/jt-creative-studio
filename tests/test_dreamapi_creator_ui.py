from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ROOT / "build_unified_three_styles.py",
    ROOT / "static" / "index.html",
    ROOT / "static" / "promptgen.html",
]
# 15f4c40 moved result-gallery rendering into sources/gallery_image_loader.js, which the builder inlines.
GALLERY_SOURCE = ROOT / "sources" / "gallery_image_loader.js"


def gallery_text(path):
    text = path.read_text(encoding="utf8")
    if path.name == "build_unified_three_styles.py":
        assert "__GALLERY_IMAGE_LOADER__" in text
        text += GALLERY_SOURCE.read_text(encoding="utf8")
    return text


def test_creator_exposes_three_generation_channels_and_three_result_panes():
    for path in FILES:
        text = path.read_text(encoding="utf8")
        assert 'id="genCloudBtn"' in text
        assert 'id="genGpuBtn"' in text
        assert 'id="genLocalBtn"' in text
        assert 'id="genApiBtn"' in text
        assert 'id="apiDrawerOpen"' in text
        assert 'id="apiDrawer"' in text
        assert 'id="apiDrawerClose"' in text
        assert "generate('cloud')" in text
        assert "generate('gpu')" in text
        assert "generate('local')" in text
        assert "generate('api')" in text
        assert 'data-result-tab="api"' in text
        assert 'data-result-panel="api"' in text
        assert 'id="genApiStatus"' in text
        assert 'id="genApiResult"' in text
        assert "{cloud:false,local:false,gpu:false,api:false}" in text
        assert "['cloud','local','gpu','api'].map(resumeActiveJob)" in text


def test_creator_api_channel_has_only_trusted_image_options():
    for path in FILES:
        text = path.read_text(encoding="utf8")
        for token in [
            'id="apiModel"', 'id="apiQuality"', 'id="apiFit"',
            'name="apiRatio"', 'value="1:1"', 'value="2:3"',
            'value="3:2"', 'value="9:16"', 'value="16:9"',
            'gpt-image-2.5-flare', 'gpt-image-2.5-sunburst', 'gpt-image-2',
            'value="cover"', 'value="contain"', '每次生成1张',
            'api_model:apiModel.value', 'api_quality:apiQuality.value',
            'api_fit:apiFit.value', "backend==='api'?1:+genBatch.value",
            "backend==='api'?0:+genHd.value",
            "candidate.api_ratio=selectedApiRatio()",
            'API专属生图', '使用当前提示词',
        ]:
            assert token in text, (path, token)
        assert 'id="apiWidth"' not in text
        assert 'id="apiHeight"' not in text
        assert 'value="custom"' not in text.split('id="apiDrawer"', 1)[1]
        assert 'apiBaseUrl' not in text
        assert 'DREAMAPI_KEY' not in text
        assert 'gpt-5.6-sol' not in text
        assert '<option value="gpt-image-2.5-flare" selected>' in text
        assert text.index('value="gpt-image-2.5-flare"') < text.index('value="gpt-image-2"')


def test_api_model_quality_options_are_linked_and_seed_is_not_misrepresented():
    for path in FILES:
        text = gallery_text(path)
        assert 'updateApiQualityOptions' in text
        assert "j.seed_supported===false?'Seed：不适用'" in text
        assert "backendUi(j.generation_backend).label" in text


def test_api_settings_are_captured_and_restored_with_valid_defaults():
    for path in FILES:
        text = path.read_text(encoding="utf8")
        for token in (
            "function defaultApiSettings()",
            "function normalizeApiSettings(snapshot={})",
            "models.includes(snapshot.api_model)&&API_QUALITIES[snapshot.api_model]",
            "qualities.includes(snapshot.api_quality)",
            "fits.includes(snapshot.api_fit)",
            "ratios.includes(snapshot.api_ratio)",
            "api_model:apiModel.value",
            "api_quality:apiQuality.value",
            "api_fit:apiFit.value",
            "api_ratio:selectedApiRatio()",
            "const api=normalizeApiSettings(snapshot)",
            "apiModel.value=api.api_model",
            "updateApiQualityOptions(api.api_quality)",
            "apiFit.value=api.api_fit",
            "input.value===api.api_ratio",
        ):
            assert token in text, (path, token)


def test_api_gallery_displays_requested_and_actual_upstream_settings():
    for path in FILES:
        text = gallery_text(path)
        for token in (
            "j.api_upstream_model",
            "j.api_upstream_quality",
            "j.api_upstream_size",
            "请求质量",
            "上游实际",
        ):
            assert token in text, (path, token)


def test_main_creator_keeps_cloud_local_on_one_row_and_api_separate():
    for path in FILES:
        text = path.read_text(encoding="utf8")
        mobile = text.split("@media(max-width:480px)", 1)[1].split("@media(prefers-reduced-motion", 1)[0]
        assert ".generation-actions{grid-template-columns:repeat(2,minmax(0,1fr));" in mobile, path
        assert ".generation-actions{grid-template-columns:1fr 1fr" not in mobile, path
        assert 'id="apiDrawerOpen"' in text


def test_creator_api_settings_are_a_non_modal_upward_popover_in_the_builder():
    text = (ROOT / "build_unified_three_styles.py").read_text(encoding="utf8")
    assert 'class="api-popover" id="apiDrawer" hidden inert' in text
    assert 'aria-expanded="false" aria-controls="apiDrawer"' in text
    assert 'class="api-popover-head"' in text
    assert 'bottom:calc(100% + 8px)' in text
    assert 'max-height:var(--api-popover-max-height,min(70vh,680px))' in text
    assert "WORKBENCH_CSS=re.sub(r'\\.api-drawer-backdrop" in text
    assert "html=html.replace('</aside><div class=\"api-drawer-backdrop\" id=\"apiDrawerBackdrop\"></div>','</aside>')" in text
    assert "html=re.sub(r\"const setApiDrawer=open=>\\{.*?apiDrawerBackdrop" in text
    assert "apiDrawerOpen.after(apiDrawer)" in text
    assert "apiDrawer.hidden=false" in text
    assert "apiDrawer.inert=false" in text
    assert "apiDrawer.inert=true" in text
    assert "apiDrawer.hidden=true" in text
    assert "apiDrawerOpen.setAttribute('aria-expanded','true')" in text
    assert "apiDrawerOpen.setAttribute('aria-expanded','false')" in text
    assert "if(event.key==='Escape'&&!apiDrawer.hidden)setApiPopover(false)" in text


def test_creator_api_popover_uses_trigger_anchor_and_viewport_safe_height():
    text = (ROOT / "build_unified_three_styles.py").read_text(encoding="utf8")
    assert 'class="api-popover-anchor"' in text
    assert '.api-popover-anchor{position:relative}' in text
    assert 'max-height:var(--api-popover-max-height,min(70vh,680px))' in text
    assert "function refreshApiPopoverBounds()" in text
    assert "const visibleTop=Math.max(8,paneRect.top+8)" in text
    assert "apiDrawer.style.setProperty('--api-popover-max-height',Math.max(0,Math.floor(anchorRect.top-visibleTop-8))+'px')" in text
    assert "apiModel.focus({preventScroll:true})" in text
    assert "addEventListener('resize',refreshApiPopoverBounds)" in text


def test_creator_mobile_footer_returns_to_normal_flow_in_the_builder():
    text = (ROOT / "build_unified_three_styles.py").read_text(encoding="utf8")
    assert ".creation-footer{position:static" in text
    assert "WORKBENCH_CSS=re.sub(r'\\.creation-scroll\\{padding-bottom:calc" in text


def test_creator_static_config_does_not_publish_lora_filenames():
    path = ROOT / "static" / "index.html"
    text = path.read_text(encoding="utf8")
    assert ".safetensors" not in text, path
    assert '"lora1"' not in text and '"lora2"' not in text, path


def test_creator_has_no_numeric_progress_label_markup_or_css():
    for page in FILES:
        assert "liquid-percent" not in page.read_text(encoding="utf8"), page


def test_api_generation_keeps_progress_on_action_without_fake_percentages():
    for path in FILES[1:]:
        text = path.read_text(encoding="utf8")
        for token in (
            "function installApiProgress()",
            "genApiBtn.dataset.state=state.tone",
            "genApiBtn.textContent='API · '",
            "function describeApiProgress(job,override={})",
            "API_PROCESSING_RESULT",
            "API_FITTING_RESULT",
            "已完成 · 再次生成",
            "function formatApiElapsed(startedAt)",
            "function creatorPhaseText(job)",
            "status.textContent=creatorPhaseText(next)",
            "setInterval(()=>renderApiProgress",
        ):
            assert token in text, (path, token)
        assert "estimatedProgress" not in text, path
        assert "预计剩余" not in text, path


def test_api_progress_covers_terminal_retry_and_refresh_recovery_states():
    for path in FILES:
        text = path.read_text(encoding="utf8")
        for token in (
            "function isApiCancelled(job)",
            "function isTerminalJob(job)",
            "function startApiProgress(job,override={})",
            "function finishApiProgress(job,override={})",
            "function pauseApiProgress(message",
            "生成失败",
            "任务已取消",
            "不会重复提交",
            "刷新页面会继续恢复",
            "installApiProgress();",
        ):
            assert token in text, (path, token)
