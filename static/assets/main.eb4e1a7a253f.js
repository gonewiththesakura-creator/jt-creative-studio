import "/static/assets/retired-upload-storage.04c0ee0da954.js";
import "/static/assets/accretion-layout.6a3694cf6f9e.js";
import {accountFetch} from "/static/assets/api.e4581fedd51a.js";
import {toast} from "/static/assets/media-actions.4bae07f8db05.js";
import {createRouter} from "/static/assets/router.41e204aedabd.js";
import {initializeAccount} from "/static/assets/account.d2d9c7a3c9e9.js";
import {initializeLoginScene,revealWorkbenchFromLogin} from "/static/assets/login-scene.659131d536e8.js";
const manifest=JSON.parse(document.getElementById('appManifest').textContent);
window.jtApp={router:null,metrics:{renderers:0,firstFrame:null}};
initializeLoginScene();
function openGpuConfigDialog(refreshStatus){
 let dlg=document.getElementById('gpuConfigDialog');
 if(!dlg){
  dlg=document.createElement('dialog');
  dlg.id='gpuConfigDialog';
  dlg.className='account-dialog gpu-config-dialog';
  dlg.setAttribute('aria-labelledby','gpuCfgTitle');
  dlg.innerHTML=`
   <div class="account-dialog-head">
    <div><p class="account-eyebrow">ADMIN · GPU INSTANCE</p><h2 id="gpuCfgTitle">云实例连接配置</h2></div>
    <button type="button" class="account-close" id="gpuCfgClose" aria-label="关闭">×</button>
   </div>
   <form class="gpu-cfg-form" id="gpuCfgForm">
    <div class="gpu-cfg-meta" id="gpuCfgSource">正在读取当前配置…</div>
    <label for="gpuCfgUrl">云实例地址 (ComfyUI URL)</label>
    <input id="gpuCfgUrl" type="url" autocomplete="off" spellcheck="false" placeholder="https://8188-cpod-xxxx.pod.compshare.cn">
    <p class="account-help">支持直接粘贴「Token-----https://...」自动拆分；保存后热生效，无需重启服务。</p>
    <label for="gpuCfgToken">访问 Token（可选）</label>
    <input id="gpuCfgToken" type="password" autocomplete="new-password" spellcheck="false" placeholder="留空表示保持现有或无 Token">
    <label class="gpu-cfg-check" id="gpuCfgClearWrap" hidden><input type="checkbox" id="gpuCfgClearTok"><span>清除已保存的 Token</span></label>
    <label class="gpu-cfg-check"><input type="checkbox" id="gpuCfgDirect" checked><span>启用管理员浏览器直传（参考图/视频不经阿里云中转）</span></label>
    <div class="gpu-test-result" id="gpuTestResult" hidden></div>
    <div class="gpu-cfg-actions">
     <button type="button" class="account-secondary" id="gpuCfgTest">测试连接</button>
     <button type="button" class="account-secondary account-danger" id="gpuCfgReset">恢复默认隧道</button>
     <button type="submit" class="account-primary" id="gpuCfgSave">保存并生效</button>
    </div>
   </form>`;
  document.body.appendChild(dlg);
  const el=id=>dlg.querySelector('#'+id);
  const splitPaste=()=>{
   const raw=(el('gpuCfgUrl').value||'').trim();
   const idx=raw.indexOf('-----');
   if(idx>0){
    const left=raw.slice(0,idx).trim();
    const right=raw.slice(idx+5).trim();
    if(/^https?:\/\//i.test(right)){
     el('gpuCfgUrl').value=right.replace(/\/+$/,'');
     if(left&&!el('gpuCfgToken').value.trim())el('gpuCfgToken').value=left;
     if(el('gpuCfgClearTok'))el('gpuCfgClearTok').checked=false;
    }
   }
  };
  el('gpuCfgUrl').addEventListener('input',splitPaste);
  el('gpuCfgClose').onclick=()=>dlg.close();
  dlg.addEventListener('click',ev=>{if(ev.target===dlg){const r=dlg.getBoundingClientRect();if(ev.clientX<r.left||ev.clientX>r.right||ev.clientY<r.top||ev.clientY>r.bottom)dlg.close()}});
  const renderTestBox=(res,isErr=false)=>{
   const box=el('gpuTestResult');
   box.hidden=false;
   box.dataset.ok=res&&res.ok?'1':'0';
   if(isErr||!res||!res.ok){
    box.textContent='连接失败：'+((res&&res.error)||'请求异常');
    return;
   }
   const parts=[];
   if(typeof res.latency_ms==='number')parts.push(`延迟 ${res.latency_ms} ms`);
   if(res.gpu_name)parts.push(`GPU: ${res.gpu_name}`);
   if(res.vram_total_gb!=null)parts.push(`显存 ${res.vram_free_gb}/${res.vram_total_gb} GB`);
   if(res.ram_total_gb!=null)parts.push(`内存 ${res.ram_free_gb}/${res.ram_total_gb} GB`);
   if(res.comfy_version)parts.push(`ComfyUI ${res.comfy_version}`);
   if(res.cors_ok===true)parts.push('✓ 浏览器直传 CORS 已开启');
   else if(res.cors_ok===false)parts.push('⚠ 未检测到直传 CORS（将自动走中转）');
   box.textContent='连接正常 · '+parts.join(' · ');
  };
  const syncFromConfig=cfg=>{
   el('gpuCfgUrl').value=cfg.comfy_url||cfg.effective_url||'';
   el('gpuCfgToken').value='';
   el('gpuCfgToken').placeholder=cfg.has_token?`已保存 (${cfg.token_preview||'***'})，留空保持不变`:'可选；如实例无需校验可留空';
   el('gpuCfgClearWrap').hidden=!cfg.has_token;
   el('gpuCfgClearTok').checked=false;
   el('gpuCfgDirect').checked=cfg.direct_upload_enabled!==false;
   const srcLabel=cfg.source==='runtime'?'热配置生效中':(cfg.source==='env'?'当前使用默认环境变量/隧道':'尚未配置实例');
   el('gpuCfgSource').textContent=`状态：${srcLabel}`+(cfg.effective_url?` · ${cfg.effective_url}`:'');
  };
  dlg._loadConfig=async()=>{
   el('gpuTestResult').hidden=true;
   el('gpuCfgSource').textContent='正在读取当前配置…';
   try{
    const r=await accountFetch('/api/admin/gpu-config',{signal:AbortSignal.timeout(8000)});
    const d=await r.json().catch(()=>({}));
    if(!r.ok)throw Error(d.error||'HTTP '+r.status);
    syncFromConfig(d);
   }catch(err){
    el('gpuCfgSource').textContent='读取失败：'+(err.message||'未知错误');
   }
  };
  const setBusy=busy=>{['gpuCfgTest','gpuCfgReset','gpuCfgSave'].forEach(id=>{el(id).disabled=busy})};
  el('gpuCfgTest').onclick=async()=>{
   splitPaste();
   const box=el('gpuTestResult');
   box.hidden=false;box.dataset.ok='';box.textContent='正在探测实例连通性与 CORS…';
   setBusy(true);
   try{
    const r=await accountFetch('/api/admin/gpu-config/test',{
     method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({comfy_url:el('gpuCfgUrl').value.trim(),token:el('gpuCfgToken').value.trim()}),
     signal:AbortSignal.timeout(15000)
    });
    const d=await r.json().catch(()=>({}));
    renderTestBox(d,!r.ok);
   }catch(err){
    renderTestBox({ok:false,error:err.message||'请求超时'},true);
   }finally{setBusy(false)}
  };
  el('gpuCfgReset').onclick=async()=>{
   setBusy(true);
   try{
    const r=await accountFetch('/api/admin/gpu-config',{
     method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({action:'reset'}),signal:AbortSignal.timeout(8000)
    });
    const d=await r.json().catch(()=>({}));
    if(!r.ok)throw Error(d.error||'重置失败');
    syncFromConfig(d.config||{});
    window.dispatchEvent(new CustomEvent('jt:gpu-config-changed'));
    el('gpuTestResult').hidden=true;
    toast('已恢复默认隧道配置');
    refreshStatus(false);
   }catch(err){toast(err.message||'重置失败',true)}
   finally{setBusy(false)}
  };
  el('gpuCfgForm').onsubmit=async ev=>{
   ev.preventDefault();
   splitPaste();
   setBusy(true);
   try{
    const r=await accountFetch('/api/admin/gpu-config',{
     method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({
      comfy_url:el('gpuCfgUrl').value.trim(),
      token:el('gpuCfgToken').value.trim(),
      clear_token:Boolean(el('gpuCfgClearTok').checked),
      direct_upload_enabled:Boolean(el('gpuCfgDirect').checked)
     }),
     signal:AbortSignal.timeout(8000)
    });
    const d=await r.json().catch(()=>({}));
    if(!r.ok)throw Error(d.error||'保存失败');
    syncFromConfig(d.config||{});
    window.dispatchEvent(new CustomEvent('jt:gpu-config-changed'));
    toast('云实例连接已更新并立即生效');
    refreshStatus(false);
   }catch(err){toast(err.message||'保存失败',true)}
   finally{setBusy(false)}
  };
 }
 if(!dlg.open)dlg.showModal();
 dlg._loadConfig();
}
function installGpuStatusMonitor(account){
 const pill=document.getElementById('gpuStatusPill');
 if(!pill||pill._gpuBound)return;
 pill._gpuBound=true;
 const isAdmin=Boolean(account&&account.user&&account.user.is_admin);
 const label=pill.querySelector('span');
 let timer=0,lastError='';
 const refresh=async(manual=false)=>{
  clearTimeout(timer);
  try{
   const r=await accountFetch('/api/health',{signal:AbortSignal.timeout(8000)});
   if(!r.ok)throw Error('HTTP '+r.status);
   const h=await r.json();
   const state=h.gpu_comfy_ok?(h.gpu_busy||h.gpu_running?'busy':'online'):'offline';
   pill.dataset.state=state;
   pill.hidden=false;
   lastError=h.gpu_error||'';
   if(state==='online')label.textContent=h.gpu_waiting?'云实例在线 · 排队 '+h.gpu_waiting:'云实例在线';
   else if(state==='busy')label.textContent=h.gpu_waiting?'实例运行中 · 排队 '+h.gpu_waiting:'云实例运行中';
   else label.textContent='云实例离线';
   pill.title=(lastError?lastError+' · ':'')+(isAdmin?'点击配置或测试云实例连接':'点击刷新云实例状态');
   if(manual){
    if(state==='offline'&&lastError)toast('云实例离线：'+lastError,true);
    else toast(label.textContent+'（点击结果卡片可取消卡顿任务）');
   }
  }catch(err){
   pill.dataset.state='offline';pill.hidden=false;
   label.textContent='状态未知';lastError=err.message||'健康检查失败';
   pill.title=lastError+(isAdmin?' · 点击配置云实例连接':' · 点击重试');
   if(manual)toast('云实例状态检查失败：'+lastError,true);
  }finally{
   if(!document.hidden)timer=setTimeout(()=>refresh(false),15000);
  }
 };
 pill.onclick=()=>isAdmin?openGpuConfigDialog(refresh):refresh(true);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh(false)});
 refresh(false);
}
// One visual-only scene starts behind the login gate. Private pages and their
// data requests still wait for the authenticated account response below.
requestAnimationFrame(()=>requestAnimationFrame(()=>import(manifest.singularity).catch(error=>{console.warn('Scene unavailable:',error.message);document.body.dataset.singularity='fallback'})));
const account=await initializeAccount();
installGpuStatusMonitor(account);
const router=createRouter(manifest);
window.jtApp.router=router;
await router.navigate(location.pathname);
if(account.entryTransition)await revealWorkbenchFromLogin();
// Configuration loading may be slow; do not compete with it for first interaction.
const initial=router.pages.get(location.pathname);
if(initial)await new Promise(resolve=>{
 const ready=()=>!initial.shadow.querySelector('#genApiBtn:disabled, #workflowSelect:disabled, .config-loading');
 if(ready())return resolve();
 const observer=new MutationObserver(()=>{if(ready()){observer.disconnect();clearTimeout(timer);resolve()}});
 observer.observe(initial.shadow,{subtree:true,childList:true,attributes:true,attributeFilter:['disabled']});
 const timer=setTimeout(()=>{observer.disconnect();resolve()},3000);
});
// Two paint opportunities before importing any graphics modules.
requestAnimationFrame(()=>requestAnimationFrame(()=>{
 const connection=navigator.connection||{};
 if(!connection.saveData&&!/2g/.test(connection.effectiveType||''))setTimeout(()=>{
  const preload=()=>Object.keys(manifest.pages).filter(path=>path!==location.pathname).forEach(path=>router.preload(path).catch(()=>{}));
  if('requestIdleCallback'in window)requestIdleCallback(preload);else preload();
 },4000);
}));
