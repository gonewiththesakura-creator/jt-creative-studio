// Result actions for the creator's result stream.
// Everything goes through endpoints and controls that already exist:
// /api/favorites (POST, the same call the old result panel makes), the owner-only
// /api/job-prompt/<id>, and the edit/video pages' own image upload inputs.
import {accountFetch} from "/static/assets/api.e4581fedd51a.js";

async function json(response, fallback) {
 let data = null; try { data = await response.json(); } catch {}
 if (!response.ok && response.status !== 202) throw Error(data?.error || fallback + '（' + response.status + '）');
 return data;
}

const prompts = new Map();
export async function fetchPrompt(jobId) {
 if (!jobId) return '';
 if (!prompts.has(jobId)) prompts.set(jobId, accountFetch('/api/job-prompt/' + encodeURIComponent(jobId))
  .then(response => json(response, '提示词读取失败')).then(data => String(data?.prompt || ''))
  .catch(error => { prompts.delete(jobId); throw error; }));
 return prompts.get(jobId);
}

export async function addFavorite(jobId, index) {
 return json(await accountFetch('/api/favorites', {method:'POST', headers:{'Content-Type':'application/json'},
  body:JSON.stringify({job_id:jobId, image_index:index})}), '收藏失败');
}

const TYPES = ['image/png', 'image/jpeg', 'image/webp'];
async function fileFrom(urls, name) {
 let lastError = null;
 for (const url of urls.filter(Boolean)) {
  try {
   const response = await accountFetch(url);
   if (!response.ok) throw Error('图片读取失败（' + response.status + '）');
   const blob = await response.blob();
   const type = TYPES.includes(blob.type) ? blob.type : 'image/png';
   if (!blob.size || blob.size > 30 * 1024 * 1024) throw Error('图片超过 30MB，无法直接送去编辑');
   return new File([blob], name + '.' + type.split('/')[1].replace('jpeg', 'jpg'), {type});
  } catch (error) { lastError = error; }
 }
 throw lastError || Error('没有可用的图片');
}

function visible(node) { return !!node && node.getClientRects().length > 0; }
// The first image slot the destination page currently shows, waiting for it to render.
async function imageInput(shadow, timeout = 6000) {
 const end = performance.now() + timeout;
 while (performance.now() < end) {
  const inputs = [...shadow.querySelectorAll('input[type=file]')].filter(input => {
   const drop = input.closest('.drop');
   if (drop?.dataset.mediaType === 'video') return false;
   if (drop?.dataset.mediaType !== 'image' && !/image/.test(input.accept || '')) return false;
   return visible(drop || input.parentElement) && !input.disabled;
  });
  if (inputs.length) return inputs[0];
  await new Promise(resolve => setTimeout(resolve, 150));
 }
 return null;
}

// Open the image-edit (/realism) or video (/video) page and hand the image to its
// first image slot, exactly as if the person had picked that file.
export async function sendImageTo(path, {url, preview, name = 'jt-result'}) {
 const file = await fileFrom([url, preview], name);
 const router = window.jtApp?.router;
 if (!router) throw Error('页面还没准备好');
 await router.navigate(path, {push:true});
 const page = router.pages.get(path);
 const input = page && await imageInput(page.shadow);
 if (!input) throw Error(path === '/video' ? '当前视频工作流不接收图片，请先切换到图生视频类工作流' : '当前编辑工作流没有图片输入');
 const transfer = new DataTransfer();
 transfer.items.add(file);
 input.files = transfer.files;
 input.dispatchEvent(new Event('change', {bubbles:true}));
 (input.closest('.drop') || input.parentElement)?.scrollIntoView({block:'center', behavior:'smooth'});
 return file;
}

// A small transient notice in the shell (outside page shadow roots).
export function toast(message, bad = false) {
 let node = document.getElementById('jtToast');
 if (!node) { node = document.createElement('div'); node.id = 'jtToast'; node.setAttribute('role', 'status'); document.body.append(node); }
 node.textContent = message; node.dataset.bad = bad ? '1' : ''; node.hidden = false;
 clearTimeout(node._timer); node._timer = setTimeout(() => { node.hidden = true; }, 3200);
}

// Shell lightbox (2026-11-12): a picture or a video opens above whatever page or library is on
// screen. A click on the backdrop or Escape closes it; a picture can go full screen. Pages inside
// shadow roots ask for it with a cancelable `jt:lightbox` window event carrying
// {items:[{kind:'image'|'video', src, full, label, jobId, index}], index}.
const LB_ICON = {
 heart:'<path d="M12 19.5s-7-4.3-7-9.3A3.9 3.9 0 0 1 12 8a3.9 3.9 0 0 1 7 2.2c0 5-7 9.3-7 9.3Z"/>',
 spark:'<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z"/><path d="M18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z"/>',
 download:'<path d="M12 4v11M7.5 11 12 15.5 16.5 11M5 19.5h14"/>',
 expand:'<path d="M14 4.5h5.5V10M10 19.5H4.5V14M19.5 4.5 13.5 10.5M4.5 19.5l6-6"/>',
 image:'<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><circle cx="9" cy="9.5" r="1.4"/><path d="m4.5 17 5-5 3.5 3.5 2.5-2.5 4 4"/>',
 x:'<path d="M6 6l12 12M18 6 6 18"/>',
};
const lbIcon = name => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${LB_ICON[name]}</svg>`;
let lightbox = null, lbItems = [], lbAt = 0, lbFocus = null, lbCmp = 50, lbDrag = null, lbSplit = true;
function lbSetCmp(wrap, at) {
 lbCmp = Math.round(Math.max(0, Math.min(100, at)));
 wrap.style.setProperty('--cmp', lbCmp + '%');
 wrap.querySelector('.lb-cmp-line')?.setAttribute('aria-valuenow', lbCmp);
}
function lbHasOriginal(item) {
 if (!item || item.kind === 'video') return false;
 const afterDiff = item.full && item.full !== (item.src || item.full);
 const beforeDiff = item.beforeSrc && item.beforeFull && item.beforeFull !== item.beforeSrc;
 return !!(afterDiff || beforeDiff);
}
function lbStopVideos(box) {
 box?.querySelectorAll('video').forEach(v => { v.pause(); v.removeAttribute('src'); v.load(); });
}
function lbShow() {
 const item = lbItems[lbAt], stage = lightbox.querySelector('.lb-stage');
 lbStopVideos(stage);
 const isCmp = item.kind !== 'video' && !!item.beforeSrc;
 const afterUrl = item.showingOriginal && item.full ? item.full : (item.src || item.full);
 const beforeUrl = item.showingOriginal && item.beforeFull ? item.beforeFull : item.beforeSrc;
 if (isCmp && lbSplit) {
  const wrap = document.createElement('div');
  wrap.className = 'lb-cmp';
  wrap.style.setProperty('--cmp', lbCmp + '%');
  const afterImg = document.createElement('img');
  afterImg.className = 'lb-cmp-b'; afterImg.alt = '精修'; afterImg.src = afterUrl;
  const beforeImg = document.createElement('img');
  beforeImg.className = 'lb-cmp-a'; beforeImg.alt = '原图'; beforeImg.src = beforeUrl;
  const line = document.createElement('i');
  line.className = 'lb-cmp-line'; line.tabIndex = 0; line.setAttribute('role', 'slider');
  line.setAttribute('aria-label', '左右拖动，对比原图和精修'); line.setAttribute('aria-valuemin', '0'); line.setAttribute('aria-valuemax', '100'); line.setAttribute('aria-valuenow', String(lbCmp));
  const tl = document.createElement('span'); tl.className = 'lb-cmp-tag lb-cmp-tl'; tl.textContent = '原图';
  const tr = document.createElement('span'); tr.className = 'lb-cmp-tag lb-cmp-tr'; tr.textContent = item.afterTag || '精修';
  wrap.append(afterImg, beforeImg, line, tl, tr);
  stage.replaceChildren(wrap);
 } else {
  const media = document.createElement(item.kind === 'video' ? 'video' : 'img');
  if (item.kind === 'video') {
   media.controls = true; media.playsInline = true; media.autoplay = true; media.preload = 'metadata';
   const err = document.createElement('div'), msg = document.createElement('span'), retry = document.createElement('button');
   err.className = 'lb-video-err'; err.hidden = true;
   retry.type = 'button'; retry.className = 'lb-btn'; retry.textContent = '重新加载视频';
   err.append(msg, retry);
   let tries = 0, retryTimer = 0;
   const delays = [900, 1800, 3000, 4500];
   const reloadVideo = () => {
    clearTimeout(retryTimer);
    if (!media.isConnected || lbItems[lbAt] !== item) return;
    err.hidden = true;
    media.load();
    media.play().catch(() => {});
   };
   retry.onclick = event => { event.stopPropagation(); tries = 0; reloadVideo(); };
   media.onloadeddata = () => { clearTimeout(retryTimer); err.hidden = true; };
   media.onerror = () => {
    if (!media.isConnected || lbItems[lbAt] !== item) return;
    if (tries < delays.length) {
     msg.textContent = `视频通道繁忙，正在自动重试（${tries + 1}/${delays.length}）…`;
     err.hidden = false;
     clearTimeout(retryTimer);
     retryTimer = setTimeout(reloadVideo, delays[tries++]);
    } else {
     msg.textContent = '视频暂时未能加载，请点击重试';
     err.hidden = false;
    }
   };
   media.src = item.full || item.src;
   stage.replaceChildren(media, err);
  } else {
   media.alt = item.label || '作品'; media.src = afterUrl; media.title = '点击全屏';
   stage.replaceChildren(media);
  }
 }
 lightbox.querySelector('.lb-note').textContent = [item.label, lbItems.length > 1 ? (lbAt + 1) + ' / ' + lbItems.length : ''].filter(Boolean).join(' · ');
 const download = lightbox.querySelector('[data-lb=download]'), dlBefore = lightbox.querySelector('[data-lb=download-before]'), fav = lightbox.querySelector('[data-lb=fav]'), orig = lightbox.querySelector('[data-lb=original]'), refine = lightbox.querySelector('[data-lb=refine]'), cmpBtn = lightbox.querySelector('[data-lb=cmp]');
 download.href = item.full || item.src;
 download.querySelector('span').textContent = isCmp ? '下载精修图' : '下载原文件';
 dlBefore.hidden = !isCmp;
 if (isCmp) dlBefore.href = item.beforeFull || item.beforeSrc;
 if (cmpBtn) { cmpBtn.hidden = !isCmp; cmpBtn.querySelector('span').textContent = lbSplit ? '纯精修图' : '拖动对比'; }
 const canOrig = lbHasOriginal(item);
 orig.hidden = !canOrig;
 orig.disabled = !!item.showingOriginal;
 orig.querySelector('span').textContent = item.showingOriginal ? '已显示原图' : '查看原图';
 refine.hidden = !(item.canRefine && item.jobId);
 fav.hidden = !item.jobId; fav.disabled = false; fav.dataset.state = item.saved ? 'saved' : ''; fav.querySelector('span').textContent = item.saved ? '已收藏' : '收藏';
 lightbox.querySelectorAll('[data-lb=prev],[data-lb=next]').forEach(button => { button.hidden = lbItems.length < 2; });
}
export function closeLightbox() {
 if (!lightbox || lightbox.hidden) return;
 lbDrag = null;
 if (document.fullscreenElement === lightbox) document.exitFullscreen().catch(() => {});
 lbStopVideos(lightbox);
 lightbox.querySelector('.lb-stage').replaceChildren();
 lightbox.hidden = true;
 lbFocus?.focus?.(); lbFocus = null;
}
export function openLightbox({items = [], index = 0} = {}) {
 lbItems = items.filter(item => item && (item.src || item.full));
 if (!lbItems.length) return false;
 if (!lightbox) {
  lightbox = document.createElement('div');
  lightbox.id = 'jtLightbox'; lightbox.hidden = true; lightbox.tabIndex = -1;
  lightbox.setAttribute('role', 'dialog'); lightbox.setAttribute('aria-modal', 'true'); lightbox.setAttribute('aria-label', '查看作品');
  lightbox.innerHTML = `<p class="lb-note"></p><div class="lb-stage"></div>`
   + `<button type="button" class="lb-nav lb-prev" data-lb="prev" aria-label="上一个">‹</button><button type="button" class="lb-nav lb-next" data-lb="next" aria-label="下一个">›</button>`
   + `<div class="lb-bar"><button type="button" class="lb-btn" data-lb="fav">${lbIcon('heart')}<span>收藏</span></button>`
   + `<button type="button" class="lb-btn" data-lb="cmp" hidden>${lbIcon('image')}<span>纯精修图</span></button>`
   + `<button type="button" class="lb-btn" data-lb="refine" hidden>${lbIcon('spark')}<span>丝袜精修</span></button>`
   + `<button type="button" class="lb-btn" data-lb="original" hidden>${lbIcon('image')}<span>查看原图</span></button>`
   + `<a class="lb-btn" data-lb="download-before" target="_blank" rel="noopener noreferrer" download hidden>${lbIcon('download')}<span>下载原图</span></a>`
   + `<a class="lb-btn" data-lb="download" target="_blank" rel="noopener noreferrer" download>${lbIcon('download')}<span>下载原文件</span></a>`
   + `<button type="button" class="lb-btn" data-lb="full">${lbIcon('expand')}<span>全屏</span></button>`
   + `<button type="button" class="lb-btn" data-lb="close">${lbIcon('x')}<span>关闭</span></button></div>`;
  document.body.append(lightbox);
  const fullscreen = () => { if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); else lightbox.requestFullscreen?.().catch(() => {}); };
  const slide = (wrap, x) => { const rect = wrap.getBoundingClientRect(); if (rect.width) lbSetCmp(wrap, (x - rect.left) / rect.width * 100); };
  lightbox.addEventListener('pointerdown', event => {
   const wrap = event.target.closest?.('.lb-cmp');
   if (!wrap || event.button > 0) return;
   lbDrag = wrap;
   wrap.setPointerCapture?.(event.pointerId);
   event.preventDefault();
   slide(wrap, event.clientX);
  });
  lightbox.addEventListener('pointermove', event => { if (lbDrag?.isConnected) slide(lbDrag, event.clientX); else lbDrag = null; });
  for (const type of ['pointerup', 'pointercancel']) lightbox.addEventListener(type, () => { lbDrag = null; });
  lightbox.addEventListener('click', event => {
   const action = event.target.closest('[data-lb]')?.dataset.lb;
   if (action === 'close') closeLightbox();
   else if (action === 'full') fullscreen();
   else if (action === 'prev' || action === 'next') { lbAt = (lbAt + (action === 'next' ? 1 : lbItems.length - 1)) % lbItems.length; lbShow(); }
   else if (action === 'cmp') { lbSplit = !lbSplit; lbShow(); }
   else if (action === 'refine') {
    const item = lbItems[lbAt];
    const rJob = item?.refineJobId || item?.jobId;
    const rIdx = item?.refineJobId ? (item.refineIndex || 0) : (item?.index || 0);
    if (rJob) openStockingRefineModal({jobId: rJob, index: rIdx});
   }
   else if (action === 'original') {
    const item = lbItems[lbAt], btn = lightbox.querySelector('[data-lb=original]');
    if (!item || item.showingOriginal || btn.disabled) return;
    btn.disabled = true; btn.querySelector('span').textContent = '加载原图中…';
    const urls = [item.full, item.beforeSrc ? item.beforeFull : ''].filter(Boolean);
    Promise.all(urls.map(url => new Promise((res, rej) => { const im = new Image(); im.onload = res; im.onerror = rej; im.src = url; })))
     .then(() => { item.showingOriginal = true; if (lbItems[lbAt] === item) lbShow(); },
      () => { if (lbItems[lbAt] === item) { btn.disabled = false; btn.querySelector('span').textContent = '查看原图'; } toast('原图加载失败，可直接点击下载原文件', true); });
   }
   else if (action === 'fav') {
    const item = lbItems[lbAt], button = lightbox.querySelector('[data-lb=fav]');
    if (item.saved || button.disabled) return;
    button.disabled = true;
    addFavorite(item.jobId, item.index || 0).then(() => { item.saved = true; if (lbItems[lbAt] === item) { button.dataset.state = 'saved'; button.querySelector('span').textContent = '已收藏'; } toast('已收藏，可在「收藏」页查看'); },
     error => toast(error.message, true)).finally(() => { button.disabled = false; });
   }
   else if (action) return;
   else if (event.target.closest('.lb-cmp')) return;
   else if (event.target.matches('.lb-stage img')) fullscreen();
   else if (!event.target.closest('video,.lb-video-err')) closeLightbox(); // the backdrop
  });
  // Capture on window: Escape closes the lightbox only, not the library underneath it.
  addEventListener('keydown', event => {
   if (lightbox.hidden) return;
   if (event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); closeLightbox(); }
   else if ((event.key === 'ArrowLeft' || event.key === 'ArrowRight') && document.activeElement?.classList?.contains('lb-cmp-line')) {
    event.preventDefault(); event.stopImmediatePropagation();
    const wrap = document.activeElement.closest('.lb-cmp');
    if (wrap) lbSetCmp(wrap, lbCmp + (event.key === 'ArrowLeft' ? -5 : 5));
   }
   else if (lbItems.length > 1 && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
    lbAt = (lbAt + (event.key === 'ArrowRight' ? 1 : lbItems.length - 1)) % lbItems.length; lbShow();
   }
  }, true);
  addEventListener('jt:route', closeLightbox);
 }
 lbCmp = 50;
 lbSplit = true;
 lbAt = Math.max(0, Math.min(lbItems.length - 1, Number(index) || 0));
 lbFocus = document.activeElement?.shadowRoot?.activeElement || document.activeElement;
 lbShow();
 lightbox.hidden = false;
 lightbox.focus();
 return true;
}
addEventListener('jt:lightbox', event => { if (openLightbox(event.detail)) event.preventDefault(); });

export async function refineStocking(jobId, index, {preset = 'auto_preserve', thickness = 'default', strength = 'standard'} = {}) {
 return json(await accountFetch('/api/stocking-generate', {method:'POST', headers:{'Content-Type':'application/json'},
  body:JSON.stringify({job_id:jobId, image_index:index, stocking_preset:preset, stocking_thickness:thickness, stocking_strength:strength})}), '提交丝袜精修失败');
}
export async function cancelCreatorQueued(jobId) {
 return json(await accountFetch('/api/creator-queue', {method:'POST', headers:{'Content-Type':'application/json'},
  body:JSON.stringify({action:'cancel', job_id:jobId})}), '取消排队失败');
}
export async function cancelRunningGpuJob(jobId) {
 return json(await accountFetch('/api/creator-queue', {method:'POST', headers:{'Content-Type':'application/json'},
  body:JSON.stringify({action:'cancel_running', job_id:jobId})}), '取消任务失败');
}

const REFINE_PRESETS = [['auto_preserve','自动识别原丝袜'],['5d_mocha_nude','液态肉丝'],['15d_milk_white','奶白'],['15d_aurora_black','极光黑'],['25d_ash_gray','烟灰珠光'],['50d_velvet_black','天鹅绒黑']];
const REFINE_THICKNESS = [['default','默认'],['5d','5D 超薄'],['15d','15D 轻透'],['25d','25D 半透'],['50d','50D 微透'],['80d','80D 厚绒']];
const REFINE_STRENGTH = [['light','轻度（更快）'],['standard','标准（推荐）'],['deep','强力微距']];
let refineModal = null, refineTarget = null;
const readRefinePrefs = () => { try { return JSON.parse(localStorage.getItem('jt-stocking-refine') || '{}') || {}; } catch { return {}; } };
const saveRefinePrefs = p => { try { localStorage.setItem('jt-stocking-refine', JSON.stringify(p)); } catch {} };

export function openStockingRefineModal({jobId, index = 0, onSubmitted} = {}) {
 if (!jobId) return;
 const prefs = {preset:'auto_preserve', thickness:'default', strength:'standard', ...readRefinePrefs()};
 refineTarget = {jobId, index, onSubmitted, prefs};
 if (!refineModal) {
  refineModal = document.createElement('div');
  refineModal.id = 'jtRefineModal'; refineModal.hidden = true;
  refineModal.setAttribute('role', 'dialog'); refineModal.setAttribute('aria-modal', 'true'); refineModal.setAttribute('aria-label', '单张丝袜精修');
  const chips = (group, list) => list.map(([v, l]) => `<button type="button" class="rf-chip" data-group="${group}" data-val="${v}">${l}</button>`).join('');
  refineModal.innerHTML = `<div class="rf-card"><div class="rf-head"><h3>✨ 单张丝袜精修</h3><button type="button" class="rf-close" data-rf="close" aria-label="关闭">×</button></div>`
   + `<p class="rf-note">使用 Qwen 2.1 微距丝袜渲染，仅精修这一张（约 55 秒），100% 保持原画风、五官与服饰不变，完成后支持大图左右对比。</p>`
   + `<div class="rf-label">丝袜材质色系</div><div class="rf-grid">${chips('preset', REFINE_PRESETS)}</div>`
   + `<div class="rf-label">丝袜厚度（D 数）</div><div class="rf-grid">${chips('thickness', REFINE_THICKNESS)}</div>`
   + `<div class="rf-label">精修强度</div><div class="rf-grid">${chips('strength', REFINE_STRENGTH)}</div>`
   + `<div class="rf-foot"><button type="button" class="lb-btn" data-rf="close">取消</button><button type="button" class="lb-btn rf-go" data-rf="submit">开始精修这一张</button></div></div>`;
  document.body.append(refineModal);
  const close = () => { refineModal.hidden = true; refineTarget = null; };
  refineModal.addEventListener('click', async event => {
   if (event.target === refineModal || event.target.closest('[data-rf=close]')) return close();
   const chip = event.target.closest('.rf-chip');
   if (chip && refineTarget) {
    refineTarget.prefs[chip.dataset.group] = chip.dataset.val;
    saveRefinePrefs(refineTarget.prefs);
    refineModal.querySelectorAll(`.rf-chip[data-group="${chip.dataset.group}"]`).forEach(b => b.classList.toggle('active', b === chip));
    return;
   }
   const go = event.target.closest('[data-rf=submit]');
   if (go && refineTarget && !go.disabled) {
    go.disabled = true; go.textContent = '提交中…';
    const current = refineTarget;
    try {
     const res = await refineStocking(current.jobId, current.index, current.prefs);
     close();
     closeLightbox();
     toast(res?.status === 'queued'
      ? `已加入丝袜精修排队（第 ${res.queue_position || 1} 位），完成后将自动合并到原卡片`
      : '已提交单张丝袜精修（约 55 秒），完成后将直接合并到原卡片中');
     current.onSubmitted?.();
     dispatchEvent(new CustomEvent('jt:stocking-refined'));
    } catch (error) {
     toast(error.message, true);
    } finally {
     go.disabled = false; go.textContent = '开始精修这一张';
    }
   }
  });
  addEventListener('keydown', event => { if (!refineModal.hidden && event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); close(); } }, true);
  addEventListener('jt:route', close);
 }
 for (const group of ['preset', 'thickness', 'strength']) {
  refineModal.querySelectorAll(`.rf-chip[data-group="${group}"]`).forEach(b => b.classList.toggle('active', b.dataset.val === prefs[group]));
 }
 refineModal.hidden = false;
 refineModal.querySelector('[data-rf=submit]')?.focus();
}
