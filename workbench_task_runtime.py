"""Reuse the video workbench's maintained task interactions on image editing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent


IMAGE_EDIT_RESTORE_DRAFT = r'''function restoreImageEditTaskDraft(draft,fallbackJob){
    const workflowId=draft?.workflow||fallbackJob?.workflow,workflow=workflows.find(item=>item.id===workflowId);
    if(!workflow)throw new Error('未找到对应的图片编辑工作流');
    if(current)snapshotSelections();
    const previous=stateByWorkflow.get(workflow.id);
    for(const key of Object.keys(previous?.uploadIds||{}))previous.uploadIds[key]++;
    for(const [key,url] of imagePreviewUrls)if(key.startsWith(workflow.id+':')){URL.revokeObjectURL(url);imagePreviewUrls.delete(key)}
    stateByWorkflow.delete(workflow.id);
    const state=ensureState(workflow),rawParams={...(fallbackJob?.params||{}),...(draft?.params||{})};
    Object.assign(state.params,rawParams);
    const mediaEntries=draft?.media||{};let expiredCount=0,firstExpired=null,firstRestored=null;
    for(const key of Object.keys(workflow.rh_media||{})){
        const item=mediaEntries[key];if(!item)continue;
        const filename=String(item.filename||item.name||key),token=item.valid!==false&&!item.expired?String(item.token||''):'';
        state.mediaNames[key]=filename;
        if(token){state.media[key]=token;firstRestored??=key}else{expiredCount++;firstExpired??=key}
    }
    selectWorkflow(workflow.id);commonDrawer.classList.add('open');advancedDrawer.classList.add('open');
    for(const [key,item] of Object.entries(mediaEntries)){
        const ref=controlRefs.get(key);if(ref?.type!=='image')continue;
        const valid=!!state.media[key];
        ref.status.textContent=valid?'✓ '+state.mediaNames[key]+' 已上传':state.mediaNames[key]+' · 原素材已过期，请重新上传';
        ref.status.className='upload-status '+(valid?'ok':'err');ref.drop.classList.toggle('is-expired',!valid);
        const thumbnail=valid&&safeMediaUrl(item.thumbnail||draft?.thumbnails?.[key]);
        if(thumbnail){const image=document.createElement('img');image.src=thumbnail;image.className='local-image-preview';image.alt=state.mediaNames[key];ref.drop.append(image)}
    }
    const target=firstExpired||firstRestored;if(target)document.querySelector('.compact-media-slot[data-slot="'+target+'"]:not([hidden])')?.click();
    document.querySelector('.creation-scroll')?.scrollTo({top:0,behavior:'instant'});
    return{expiredCount};
}'''


def image_edit_task_runtime():
    source = (ROOT / 'sources/video_business.js').read_text(encoding='utf-8')
    start = source.index('function safeMediaUrl(')
    submit = source.index('async function generate(){')
    library = source.index('let historyVersion=0;')
    end = source.index("window.addEventListener('pagehide'")
    code = source[start:submit] + source[library:end]
    restore_start = code.index('function restoreVideoTaskDraft(')
    restore_end = code.index('\nasync function redoVideoTask(', restore_start)
    code = code[:restore_start] + IMAGE_EDIT_RESTORE_DRAFT + code[restore_end:]
    for old, new in (
        ('/api/video-redo-draft', '/api/image-edit-redo-draft'),
        ('restoreVideoTaskDraft(draft,t.job)', 'restoreImageEditTaskDraft(draft,t.job)'),
        ('redoVideoTask', 'redoImageEditTask'),
        ('pendingVideoSubmitKey', 'pendingSubmitKey'),
        ('/api/video-generate', '/api/image-edit-generate'),
        ('/api/video-queue', '/api/image-edit-queue'),
        ('/api/video-clear', '/api/image-edit-clear'),
        ("scope:'video'", "scope:'realism'"),
        ("f.style_id==='video'||String(f.favorite_media_type||'').startsWith('video/')",
         "f.style_id==='realism'||['realism','realcomic'].includes(f.selection_snapshot?.source_page)"),
        ('WFS', 'workflows'), ('videoEmpty', 'previewEmpty'), ('genStatus', 'generateStatus'),
        ('原视频首帧', '参考图片'), ('原视频', '参考图片'),
        ('暂无首帧', '暂无缩略图'), ('视频任务', '图片编辑任务'),
        ('视频历史', '图片编辑历史'), ('视频记录', '图片编辑记录'),
        ('视频收藏', '图片编辑收藏'),
        ('视频提示词与 LoRA 详情', '图片提示词与参数详情'),
        ('播放结果', '查看结果'), ('播放器列表', '结果列表'),
    ):
        code = code.replace(old, new)
    return code.replace('d.append(promptNode,holder,configurationDetails(f));',
        "const apply=document.createElement('button');apply.type='button';apply.className='dl apply';apply.textContent='套用参数';apply.onclick=()=>applySnapshot(f.selection_snapshot);d.append(promptNode,holder,configurationDetails(f),apply);")
