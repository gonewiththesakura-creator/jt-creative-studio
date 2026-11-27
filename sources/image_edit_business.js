// Image form keeps its native schema controls; task UI comes from the video runtime.
const imagePreviewUrls=new Map();
function installImageCompactForm(){
 const root=document.querySelector('.creation-scroll'),state=ensureState(current),items=[];
 const options=document.createElement('div');options.className='compact-upload-options';operateControls.prepend(options);
 for(const [key,ref] of controlRefs){
  if(ref.type!=='image')continue;
  for(const toggle of ref.box.querySelectorAll('.reference-toggle'))options.append(toggle);
  items.push({key,type:'image',label:ref.mapping.label||key,box:ref.box,drop:ref.drop,
   filled:()=>!!state.media[key],hasFile:()=>!!state.files?.[key],enabled:()=>isInputEnabled(ref.mapping,state)});
 }
 installCompactUploads(root,items,{before:options});installWorkflowToggleButtons(root);
}
function renderImageControl(key,mapping,state,version){
 const box=controlShell(key,mapping),workflow=current,drop=document.createElement('div'),button=document.createElement('button'),input=document.createElement('input'),status=document.createElement('div'),remove=document.createElement('button'),paste=document.createElement('button');
 const dependency=mapping.depends_on,toggle=dependency&&workflow.rh_params?.[dependency.key];if(toggle?.type==='boolean'){const toggleBox=renderBooleanControl(dependency.key,toggle,state);toggleBox.classList.add('reference-toggle');box.append(toggleBox)}
 drop.className='upload-box drop';drop.tabIndex=0;drop.dataset.mediaKey=key;drop.setAttribute('role','group');drop.setAttribute('aria-label',String(mapping.label||'参考图片'));
 button.type='button';button.className='upload-trigger';button.textContent='▧ 上传'+String(mapping.label||'图片');input.type='file';input.accept='image/png,image/jpeg,image/webp';input.hidden=true;
 const help=document.createElement('small');help.textContent='点击或拖入图片 · JPG / PNG / WebP · 最大30MB';status.className='upload-status';status.setAttribute('aria-live','polite');
 remove.type='button';remove.className='media-remove';remove.title='删除已选择图片';remove.setAttribute('aria-label','删除'+String(mapping.label||'图片'));
 paste.type='button';paste.className='paste-target';paste.textContent='粘贴到这里（Ctrl＋V）';paste.onclick=event=>{event.stopPropagation();drop.focus()};
 const showPreview=()=>{drop.querySelector('img')?.remove();const file=state.files?.[key];if(file){const picture=document.createElement('img'),url=URL.createObjectURL(file),old=imagePreviewUrls.get(workflow.id+':'+key);if(old)URL.revokeObjectURL(old);imagePreviewUrls.set(workflow.id+':'+key,url);picture.src=url;picture.className='local-image-preview';picture.alt='已选择的'+String(mapping.label||'图片');drop.append(picture)}remove.hidden=!file&&!state.media[key];drop.classList.toggle('has-file',!!state.media[key])};
 const active=()=>current?.id===workflow.id&&version===renderVersion&&drop.isConnected;
 const acceptFile=async file=>{
  if(!file||!isInputEnabled(mapping,state))return;if(!['image/png','image/jpeg','image/webp'].includes(file.type)||!file.size||file.size>30*1024*1024){status.textContent='请选择30MB以内的 JPG、PNG 或 WebP 图片';return}
  state.uploading??={};state.files??={};const uploadId=(state.uploadIds[key]||0)+1;state.uploadIds[key]=uploadId;state.files[key]=file;state.uploading[key]=true;delete state.media[key];showPreview();status.textContent='上传中…';updateGenerateAvailability();
  try{const query=new URLSearchParams({workflow:workflow.id,input_key:key,filename:file.name});if(workflow.gpu_only)query.set('backend','gpu');const result=await sendAccountMediaFile('/api/upload?'+query,file,percent=>{if(active()&&state.uploadIds[key]===uploadId)status.textContent=percent<100?'上传中 '+percent+'%':'文件已传完，云端接收中…'});if(state.uploadIds[key]!==uploadId)return;state.media[key]=result.uploadToken;state.mediaNames[key]=file.name;if(active()){drop.classList.add('has-file');status.textContent='✓ '+file.name+' 已上传';status.className='upload-status ok'}}
  catch(error){if(state.uploadIds[key]!==uploadId)return;delete state.media[key];delete state.mediaNames[key];if(active()){status.className='upload-status err';status.textContent='上传未完成：'+error.message;const retry=document.createElement('button');retry.type='button';retry.className='retry';retry.textContent='重试上传';retry.onclick=()=>{retry.remove();acceptFile(file)};box.append(retry)}}
  finally{if(state.uploadIds[key]===uploadId)delete state.uploading[key];if(current?.id===workflow.id)updateGenerateAvailability()}
 };
 remove.onclick=event=>{event.stopPropagation();state.uploadIds[key]=(state.uploadIds[key]||0)+1;delete state.media[key];delete state.mediaNames[key];delete state.files?.[key];delete state.uploading?.[key];const old=imagePreviewUrls.get(workflow.id+':'+key);if(old)URL.revokeObjectURL(old);imagePreviewUrls.delete(workflow.id+':'+key);box.querySelectorAll('.retry').forEach(node=>node.remove());showPreview();status.textContent='尚未上传';status.className='upload-status';updateGenerateAvailability()};
 button.onclick=()=>input.click();drop.onclick=event=>{if(event.target===drop||event.target===help)input.click()};drop.onkeydown=event=>{if(event.target===drop&&(event.key==='Enter'||event.key===' ')){event.preventDefault();input.click()}};input.onchange=()=>{acceptFile(input.files[0]);input.value=''};
 drop.ondragover=event=>{event.preventDefault();drop.classList.add('is-dragging')};drop.ondragleave=()=>drop.classList.remove('is-dragging');drop.ondrop=event=>{event.preventDefault();drop.classList.remove('is-dragging');acceptFile(event.dataTransfer?.files?.[0])};
 drop.append(button,help,paste,remove,input);status.textContent=state.uploading?.[key]?'上传中…':state.media[key]?'✓ '+state.mediaNames[key]+' 已上传':'尚未上传';showPreview();box.append(drop,status);controlRefs.set(key,{type:'image',mapping,control:input,drop,status,box,acceptFile});return box;
}
function pasteImageEditReference(event){
 if(!current||document.body.closest('.page-host')?.hidden||document.getElementById('queueEditor')||histOverlay.classList.contains('open')||favOverlay.classList.contains('open'))return;
 const item=Array.from(event.clipboardData?.items||[]).find(item=>item.kind==='file'&&item.type.startsWith('image/')),file=item?.getAsFile();if(!file)return;
 const refs=Array.from(controlRefs.values()).filter(ref=>ref.type==='image'&&ref.drop.getClientRects().length&&isInputEnabled(ref.mapping,ensureState(current))),focused=refs.find(ref=>ref.drop===document.activeElement||ref.drop.contains(document.activeElement)),target=focused||(refs.length===1?refs[0]:null);if(!target){if(refs.length){event.preventDefault();generateStatus.textContent='请先点击对应图片框的“粘贴到这里”，再按 Ctrl＋V'}return}
 event.preventDefault();target.acceptFile(file);
}
function readParamValue(input){if(input.type==='checkbox')return input.checked;return input.value}
async function submitWorkflow(){
 if(!current||generateBtn.disabled)return;const workflow=current,snapshot=snapshotSelections(),state=ensureState(workflow);generateBtn.disabled=true;generateBtn.setAttribute('aria-busy','true');generateStatus.textContent='正在加入队列…';let pending={};try{pending=JSON.parse(localStorage.getItem(pendingSubmitKey)||'{}')}catch{}
 const client_request_id=pending.workflow===workflow.id&&pending.id?pending.id:'image-edit-'+Date.now()+'-'+Math.random().toString(36).slice(2);localStorage.setItem(pendingSubmitKey,JSON.stringify({workflow:workflow.id,id:client_request_id}));
 const activeEntries=entries=>Object.fromEntries(Object.entries(entries||{}).filter(([key])=>isInputEnabled(workflow.rh_media[key]||{},state))),media=activeEntries(state.media);snapshot.media_names=activeEntries(snapshot.media_names);try{const payload={workflow:workflow.id,media,params:snapshot.params,selection_snapshot:snapshot,client_request_id};if(workflow.gpu_only)payload.generation_backend='gpu';const response=await api('/api/image-edit-generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:AbortSignal.timeout(20000)});localStorage.removeItem(pendingSubmitKey);addTaskCard(response.job_id,workflow.name);persistImageTaskThumbnails(response.job_id,activeEntries(state.files));generateStatus.textContent='✓ 已加入图片编辑队列，任务号：'+response.job_id;await refreshVideoQueue()}
 catch(error){const definitiveRejection=error.status>=400&&error.status<500;if(definitiveRejection)localStorage.removeItem(pendingSubmitKey);generateStatus.textContent='提交未完成：'+error.message+(definitiveRejection?'':'；再次点击会复用同一请求号')}
 finally{generateBtn.setAttribute('aria-busy','false');updateGenerateAvailability()}
}
async function persistImageTaskThumbnails(jobId,files){for(const [key,file] of Object.entries(files)){try{const bitmap=await createImageBitmap(file),canvas=document.createElement('canvas'),scale=Math.min(160/bitmap.width,90/bitmap.height,1);canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();const data=canvas.toDataURL('image/jpeg',.6).split(',')[1];if(data.length>44000)continue;await api('/api/video-thumbnail',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({job_id:jobId,key,data})});await refreshVideoQueue()}catch{/* A thumbnail never retries a generation. */}}}
async function restoreTasks(){return refreshVideoQueue()}
document.querySelectorAll('.config-drawer-head').forEach(button=>button.onclick=()=>button.closest('.config-drawer').classList.toggle('open'));
workflowSelect.onchange=()=>selectWorkflow(workflowSelect.value);generateBtn.onclick=submitWorkflow;galleryPrev.onclick=()=>selectGalleryItem(galleryIndex-1);galleryNext.onclick=()=>selectGalleryItem(galleryIndex+1);
histOpen.onclick=()=>{histOverlay.classList.add('open');history()};favOpen.onclick=()=>{favOverlay.classList.add('open');favorites()};document.querySelectorAll('.library-overlay .close').forEach(button=>button.onclick=()=>button.closest('.library-overlay').classList.remove('open'));
document.addEventListener('paste',pasteImageEditReference);window.addEventListener('pagehide',()=>{imagePreviewUrls.forEach(url=>URL.revokeObjectURL(url));imagePreviewUrls.clear()});
installVideoClearControls();loadWorkflows().then(restoreTasks);
