// ---------------- 页签状态保持（滚动 + 知识点弹窗） ----------------
const UI_PERSIST = {scroll: {}, popup: null, popupSnap: null,
                     keepNavClose: false, restoring: false, holdUntil: 0};

function uiSaveScroll(){
  try { UI_PERSIST.scroll[CURRENT] = window.scrollY || document.documentElement.scrollTop || 0; }
  catch(e){ /* 滚动位置保存失败不影响切页 */ }
}
function uiRestoreScroll(){
  const y = UI_PERSIST.scroll[CURRENT] || 0;
  if (!y) return;
  // 页面内容是异步渲染的：刚渲染完时页面可能还不够高（滚动被钳到 0），
  // 所以分几次重试，等内容/图片把高度撑起来后再落到目标位置。
  let tries = 0;
  const apply = () => {
    if (GUIDE.active) return; // 跟随指南时，滚到当前步骤，不恢复上次浏览位置。
    try { window.scrollTo(0, y); } catch(e){}
    const cur = window.scrollY || document.documentElement.scrollTop || 0;
    if (Math.abs(cur - y) > 8 && tries < 5){
      tries++;
      setTimeout(apply, 160 + tries * 140);
    }
  };
  requestAnimationFrame(apply);
}
function uiRememberPopup(p){
  if (UI_PERSIST.restoring) return;
  UI_PERSIST.popup = Object.assign({view: CURRENT}, p || {});
}
function uiForgetPopup(){ UI_PERSIST.popup = null; }
async function uiRestorePopup(){
  const p = UI_PERSIST.popup;
  if (!p || (p.view || '') !== CURRENT) return;
  UI_PERSIST.restoring = true;
  UI_PERSIST.holdUntil = Date.now() + 2000;
  try {
    // 快照已由 uiShowPopupSnapshot 同步摆回；这里只负责静默刷新内容，
    // 成功后清掉快照（下次切页会从最新 DOM 重新抓）。
    if (p.type === 'mm') await uiRefreshMmPopup(p);
    else if (p.type === 'db') await uiRefreshDbPopup(p);
    else if (p.type === 'coach') await openCoachReader(p.chapter,p.kind,p.point);
    if (UI_PERSIST.popupSnap) uiClearSnapshot();
  } catch(e){ /* 刷新失败就保留快照，绝不清空已显示内容 */ }
  finally {
    UI_PERSIST.restoring = false;
    UI_PERSIST.holdUntil = Date.now() + 1500;
  }
}

// ============ task-36：页签保持修复（快照恢复，不闪不消失） ============
// 用户 bug：打开知识点弹窗→切走→切回，内容闪一下然后消失。
// 根因：①切走时 popup 被 evPopClose 隐藏，切回后要走网络重新渲染，期间先出现
// "正在读取…"占位（闪）；②恢复后滚动位置重试的 window.scroll 事件被 evPopScroll
// 捕获，又把刚恢复的弹窗关掉（消失）。
// 修法：离开前抓 DOM+参数快照；切回时**同步**先把快照摆回来（0ms 即可见），
// 页面渲染完再静默刷新内容；恢复期用 holdUntil 压住"滚动即关"的自动关闭。
// 主动关闭/Esc/评分仍会清空参数+快照，不会自己弹回来。

function uiSnapshotPopup(){
  const p = UI_PERSIST.popup;
  if (!p || !EVPOP || EVPOP.style.display === 'none') return;
  UI_PERSIST.popupSnap = {
    kind: 'ev', view: p.view, params: Object.assign({}, p),
    html: EVPOP.innerHTML, cls: EVPOP.className,
    dataset: {kp: EVPOP.dataset.kp || '', deck: EVPOP.dataset.deck || '',
              kpPop: EVPOP.dataset.kpPop || ''},
    side: {side: !!MMSIDE.open, teach: !!MMTEACH.open},
    at: Date.now(),
  };
}
function uiClearSnapshot(kind){
  const s = UI_PERSIST.popupSnap;
  if (!s) return;
  if (!kind || s.kind === kind) UI_PERSIST.popupSnap = null;
}
function uiSnapshotModal(){
  const p = UI_PERSIST.popup;
  const m = document.getElementById('modal');
  if (!p || !m || !m.classList.contains('on')) return;
  UI_PERSIST.popupSnap = {
    kind: 'modal', view: p.view, params: Object.assign({}, p),
    html: (document.getElementById('modalbox') || {}).innerHTML || '',
    at: Date.now(),
  };
}
function uiShowPopupSnapshot(){
  const s = UI_PERSIST.popupSnap;
  if (!s || (s.view || '') !== CURRENT) return;
  UI_PERSIST.holdUntil = Date.now() + 2500;
  if (s.kind === 'ev'){
    if (!EVPOP) return;
    EVPOP.innerHTML = s.html;
    EVPOP.className = s.cls;
    EVPOP.dataset.kp = s.dataset.kp || '';
    EVPOP.dataset.deck = s.dataset.deck || '';
    EVPOP.dataset.kpPop = s.dataset.kpPop || '1';
    EVPOP.dataset.cite = '';
    EVPOP.style.display = 'flex';
    EVPOP.style.visibility = 'hidden';
    MMSIDE.open = !!s.side.side;
    MMTEACH.open = !!s.side.teach;
    try { mmKpScrollGuard(EVPOP); } catch(e){}
    document.addEventListener('click', evPopOutside, true);
    document.addEventListener('keydown', evPopEsc);
    window.addEventListener('scroll', evPopScroll, true);
    try { evPopPlace(null); } catch(e){ EVPOP.style.visibility = 'visible'; }
  } else if (s.kind === 'modal'){
    const m = document.getElementById('modal');
    const box = document.getElementById('modalbox');
    if (!m || !box) return;
    box.innerHTML = s.html;
    m.classList.add('on');
  }
}
async function uiRefreshMmPopup(p){
  const pop = evPopEl();
  // 快照已经在屏幕上，不再 mount "正在读取…" 占位；直接请求后整块替换。
  pop.dataset.kp = String(p.kpId || '');
  pop.dataset.deck = '';
  pop.dataset.kpPop = '1';
  pop.style.display = 'flex';
  pop.style.visibility = 'visible';
  MMPOP.anchor = null;
  MMPOP.docId = p.docId;
  pop.classList.remove('mmkp-has-side', 'mm-tree-open', 'mmkp-has-teach', 'mm-teach-open');
  let d;
  try {
    d = await api('/api/summary-kp?doc_id=' + encodeURIComponent(p.docId) +
                  '&kp_id=' + encodeURIComponent(p.kpId));
  } catch(e){ return; }   // 失败就保留快照，不把内容清掉
  if ((evPopEl().dataset.kp || '') !== String(p.kpId) || CURRENT !== p.view) return;
  UI_PERSIST.holdUntil = Date.now() + 1500;
  mmRenderKp(d, null, false);
}
async function uiRefreshDbPopup(p){
  try { await openKp(p.id); } catch(e){ /* 失败就保留快照 */ }
}
// ---------------- 笔记页签：按课件 → 绑定 KP 分组 ----------------
function noteKpNamesFromTree(tree){
  const out = {};
  const walk = (ns) => {
    (ns || []).forEach(n => {
      if (!n) return;
      if (n.lkp_id) out[String(n.lkp_id)] = n.lkp_name || n.name || '';
      if (Array.isArray(n.lkp_ids)) n.lkp_ids.forEach((id, i) => {
        out[String(id)] = (n.lkp_names || [])[i] || n.name || '';
      });
      if (n.children) walk(n.children);
    });
  };
  walk(tree);
  return out;
}

let NOTES_PAGE_SUBJECT = '';
async function viewNotes(){
  if (!SUBJ.loaded) await subjLoad();
  const pageSubject = SUBJ.loaded ? SUBJ.cur : '';
  const [{notes}, docsRes] = await Promise.all([
    api('/api/notes'),
    api('/api/docs').catch(() => ({documents: []})),
  ]);
  if (!pageSubject || SUBJ.cur !== pageSubject) return;
  const docs = (docsRes && docsRes.documents) || [];
  const docTitle = {};
  docs.forEach(d => { docTitle[String(d.id)] = d.title || ('doc#' + d.id); });
  if (!notes || !notes.length){
    $('#view').innerHTML = `<div class="empty">还没有笔记。<br>
      <span class="small">笔记会一直留在这里，下次打开还能看。<br>
      在「知识点」页打开任一知识点，点【记入笔记】就能写第一条。</span><br>
      <button class="act" id="nt-go-kps">去「知识点」页</button></div>`;
    const b = $('#nt-go-kps');
    if (b) b.onclick = () => go('kps');
    return;
  }
  const byDoc = new Map();
  notes.forEach(n => {
    const did = parseInt(n.doc_id || 0, 10) || 0;
    if (!byDoc.has(did)) byDoc.set(did, []);
    byDoc.get(did).push(n);
  });
  // 拉每份课件的导图树，把 kp_id → 知识点名（失败就用 kp_id，绝不阻塞渲染）
  const kpNames = {};
  await Promise.all([...byDoc.keys()].filter(Boolean).map(async did => {
    try {
      if (byDoc.get(did).every(n=>!n.kp_id || n.kp_name)) return;
      const mm = await api('/api/mindmap?doc_id=' + encodeURIComponent(did));
      Object.assign(kpNames, noteKpNamesFromTree(mm.tree || []));
    } catch(e){ /* 名字拿不到不影响按 kp_id 分组 */ }
  }));
  if (SUBJ.cur !== pageSubject) return;
  NOTES_PAGE_SUBJECT = pageSubject;
  const docIds = [...byDoc.keys()].sort((a, b) => (a ? (b ? a - b : -1) : 1));
  const groupsHtml = docIds.map(did => {
    const list = byDoc.get(did).slice();
    list.sort((a, b) => (b.created || b.mtime || 0) - (a.created || a.mtime || 0));
    const nChars = list.reduce((a, n) => a + (n.chars || 0), 0);
    const latest = list[0] ? (list[0].created || list[0].mtime || 0) : 0;
    const byKp = new Map();
    list.forEach(n => {
      const kid = String(n.kp_id || '');
      if (!byKp.has(kid)) byKp.set(kid, []);
      byKp.get(kid).push(n);
    });
    const kpIds = [...byKp.keys()].sort((a, b) => {
      if (!a) return 1; if (!b) return -1; return a.localeCompare(b, 'zh');
    });
    const kpHtml = kpIds.map(kid => {
      const ns = byKp.get(kid);
      const kpName = kid ? (ns[0].kp_name || kpNames[kid] || (kid.startsWith('coach-') ? '讲义知识点' : '知识点 ' + kid)) : '未绑定知识点';
      const rows = ns.map(n => noteRowHtml(n)).join('');
      return `<details class="nt-kp" data-search="${esc(((kid ? kpName : '未绑定') + ' ' + ns.map(x => (x.title || '') + ' ' + (x.source_label || '')).join(' ')).toLowerCase())}">
        <summary>${kid ? '🔗 ' : ''}${esc(kpName)} · ${ns.length} 篇</summary>
        ${rows}</details>`;
    }).join('');
    const title = did ? (docTitle[String(did)] || ('doc#' + did)) : '未绑定课件';
    return `<details class="nt-grp" data-doc="${did}" open data-search="${esc(((did ? title : '未绑定课件') + ' ' + list.map(x => (x.title || '') + ' ' + (x.source_label || '')).join(' ')).toLowerCase())}">
      <summary>📚 ${esc(title)} <span class="nt-g-meta">${list.length} 篇 · ${nChars} 字${
        latest ? ' · 最近 ' + esc(fmtTime(latest)) : ''}</span>
      </summary>
      ${kpHtml}</details>`;
  }).join('');
  $('#view').innerHTML = `<div class="card rv-card">
    <div class="nt-head"><h2>笔记 · ${notes.length} 篇</h2>
      <input class="nt-search" id="nt-q" placeholder="搜索笔记标题 / 来源 / 知识点…" autocomplete="off">
      <button class="ghost" onclick="noteSelectVisible()">全选可见</button>
      <button class="ghost" onclick="noteDeleteSelected()">删除选中</button>
      <button class="ghost" id="nt-go-kps">去「知识点」页</button></div>
    <div class="small muted" style="margin-bottom:10px">
      按<b>课件 → 绑定知识点</b>分组；没绑定的笔记归到「未绑定」。点标题看全文，
      点「跳到知识点」打开对应知识点窗口。</div>
    <div id="nt-groups">${groupsHtml}</div>
    <div class="nt-empty" id="nt-nomatch" style="display:none">没有匹配的笔记。</div>
  </div>`;
  bindReviewNotes();
}

function noteRowHtml(n){
  const canJump = !!(n.kp_id && n.doc_id);
  const meta = [noteSourceText(n), n.chars ? n.chars + ' 字' : '',
                fmtTime(n.created || n.mtime)].filter(Boolean).join(' · ');
  return `<div class="nt-note" data-search="${esc(((n.title || '') + ' ' + (noteSourceText(n) || '') + ' ' + (n.kp_id || '')).toLowerCase())}">
    <input type="checkbox" class="nt-delete-cb" aria-label="选择笔记" value="${esc(n.file)}">
    <a href="#" data-note="${esc(n.file)}">${esc(n.title)}</a>
    <span class="nt-meta">${esc(meta)}</span>
    ${canJump ? `<span class="nt-act"><button class="ghost" data-jump="${esc(n.doc_id)}"
      data-kp="${esc(n.kp_id)}">跳到知识点</button></span>` : ''}
  </div>`;
}

function bindReviewNotes(){
  const q = $('#nt-q');
  if (q) q.oninput = () => {
    const v = (q.value || '').trim().toLowerCase();
    let hit = 0;
    document.querySelectorAll('#view .nt-note').forEach(row => {
      const ok = !v || (row.dataset.search || '').indexOf(v) >= 0;
      row.style.display = ok ? '' : 'none';
      if (ok) hit++;
    });
    document.querySelectorAll('#view .nt-kp').forEach(kp => {
      const rows = [...kp.querySelectorAll('.nt-note')];
      const vis = rows.filter(r => r.style.display !== 'none').length;
      kp.style.display = (v && !vis) ? 'none' : '';
      if (v && vis) kp.open = true;
    });
    document.querySelectorAll('#view .nt-grp').forEach(g => {
      const rows = [...g.querySelectorAll('.nt-note')];
      const vis = rows.filter(r => r.style.display !== 'none').length;
      g.style.display = (v && !vis) ? 'none' : '';
      if (v && vis) g.open = true;
    });
    const no = $('#nt-nomatch');
    if (no) no.style.display = (v && !hit) ? '' : 'none';
  };
  $('#view').querySelectorAll('a[data-note]').forEach(a => {
    a.onclick = e => { e.preventDefault(); openNote(a.dataset.note); };
  });
  $('#view').querySelectorAll('button[data-jump]').forEach(b => {
    b.onclick = () => mmJumpToKp(parseInt(b.dataset.jump, 10), b.dataset.kp, '');
  });
  const g = $('#nt-go-kps');
  if (g) g.onclick = () => go('kps');
}
