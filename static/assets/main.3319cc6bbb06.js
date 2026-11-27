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
function installGpuStatusMonitor(){
 const pill=document.getElementById('gpuStatusPill');
 if(!pill||pill._gpuBound)return;
 pill._gpuBound=true;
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
   pill.title=(lastError?lastError+' · ':'')+'点击刷新云实例状态';
   if(manual){
    if(state==='offline'&&lastError)toast('云实例离线：'+lastError,true);
    else toast(label.textContent+'（点击结果卡片可取消卡顿任务）');
   }
  }catch(err){
   pill.dataset.state='offline';pill.hidden=false;
   label.textContent='状态未知';lastError=err.message||'健康检查失败';
   pill.title=lastError+' · 点击重试';
   if(manual)toast('云实例状态检查失败：'+lastError,true);
  }finally{
   if(!document.hidden)timer=setTimeout(()=>refresh(false),15000);
  }
 };
 pill.onclick=()=>refresh(true);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh(false)});
 refresh(false);
}
// One visual-only scene starts behind the login gate. Private pages and their
// data requests still wait for the authenticated account response below.
requestAnimationFrame(()=>requestAnimationFrame(()=>import(manifest.singularity).catch(error=>{console.warn('Scene unavailable:',error.message);document.body.dataset.singularity='fallback'})));
const account=await initializeAccount();
installGpuStatusMonitor();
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
