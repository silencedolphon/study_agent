// ---------------- 资料 ----------------
const fmtSize = b => b < 1024 ? b + ' B'
  : (b < 1048576 ? (b/1024).toFixed(1) + ' KB' : (b/1048576).toFixed(1) + ' MB');

let DOCS_TAB = 'main';
const DOCS_TABS = { main:'资料', bank:'题库' };

function docsTab(k){
  if (!DOCS_TABS[k] || k === DOCS_TAB) return;
  DOCS_TAB = k;
  go('docs');          // 复用主导航的渲染：切页签后进度条恢复等逻辑一并保留
}

const STATE = {
  new:       {label:'未入库', cls:'warn'},
  changed:   {label:'内容有变', cls:'warn'},
  indexed:   {label:'已入库', cls:'ok'},
};
const DOC_STATUS = {ok:'正常', partial:'部分完成', failed:'处理失败', error:'处理失败'};

let DOCS_PAGE_SUBJECT = '';
const DOCS_UPLOADS = new Map();
async function viewDocs(){
  if (!SUBJ.loaded) await subjLoad();
  const pageSubject = SUBJ.loaded ? SUBJ.cur : '';
  if (!pageSubject || CURRENT !== 'docs') return;
  const tabBar = '<div class="card"><div class="row" id="docs-tabs">' +
    Object.entries(DOCS_TABS).map(([k,label]) => `<button class="ghost ${k === DOCS_TAB ? 'on' : ''}"
      onclick="docsTab('${k}')">${label}</button>`).join(' ') + '</div></div>';
  if (DOCS_TAB === 'bank') return viewQuestionBank(pageSubject, tabBar);
  const [docsRes, rawRes] = await Promise.all([api('/api/docs'), api('/api/raw')]);
  if (SUBJ.cur !== pageSubject || CURRENT !== 'docs' || DOCS_TAB !== 'main') return;
  DOCS_PAGE_SUBJECT = pageSubject;
  const raw = rawRes;
  const coachMode = raw.coach_mode === true;
  const chapterFolder = file => /^(教材|考试资料)\//.test(file.rel.replace(/\\/g,'/'));
  const isBook = file => file.coach_category === '教材';
  const canIngestBook = file => coachMode ? isBook(file) && chapterFolder(file) : chapterFolder(file);
  const documents = docsRes.documents;
  const rawFiles = raw.files;
  const orphans = raw.orphans || [];
  const c = raw.counts || {};
  const pendingFiles = rawFiles.filter(f => f.state !== 'indexed' && f.supported && (!coachMode || canIngestBook(f)));
  const pending = pendingFiles.length;

  const rows = documents.map(d => {
    return `
    <tr>
      <td class="ds-td"><input type="checkbox" class="ds-cb" data-doc="${d.id}"
        title="选择这份资料"></td>
      <td><a href="#" onclick="openDoc(${d.id});return false">${esc(d.title||d.path)}</a>
        <div class="small muted">${esc(d.folder || 'raw/')}</div></td>
      <td>${d.status==='ok'
        ? '<span class="badge ok">正常</span>'
        : `<span class="badge warn">${esc(DOC_STATUS[d.status] || d.status || '待处理')}</span>`}</td>
      <td class="small muted">${fmtTime(d.indexed_at)}</td>
      <td class="ds-actions"><details class="row-actions"><summary aria-label="更多资料操作" title="更多操作">⋯</summary><div class="row-actions-menu">
        ${coachMode ? '' : `<button class="ghost" onclick="reindexOne(${d.id})"
          title="按文件内容重新整理">重新入库</button>`}
        <button class="ghost" onclick="openShareExport(${d.id},
          ${JSON.stringify(d.title||d.path).replace(/"/g,'&quot;')})"
          title="把这份资料打成分享包">导出分享包</button>
        <button class="ghost" onclick="renameDocTitle(${d.id},
          ${JSON.stringify(d.title||'').replace(/"/g,'&quot;')})"
          title="更改看板上显示的标题">修改标题</button>
        <button class="ghost" onclick="renameRawFile(${d.id},
          ${JSON.stringify(d.rel||'').replace(/"/g,'&quot;')},
          ${JSON.stringify((d.rel||'').split('/').pop()||'').replace(/"/g,'&quot;')})"
          title="更改原文件名称">重命名文件</button>
        <button class="ghost" onclick="deleteDoc(${d.id}, ${JSON.stringify(d.path).replace(/"/g,'&quot;')},
          ${JSON.stringify(d.title||d.path).replace(/"/g,'&quot;')})"
          style="color:var(--bad)">移除资料</button>
      </div></details></td>
    </tr>`;
  }).join('');

  const fileRows = rawFiles.map(f => {
    const st = coachMode && !isBook(f) ? {label:f.doc_id ? '原件 · 有旧索引' : '原件', cls:''} :
      f.chapter_upgrade ? {label:'待按章入库', cls:'warn'} : STATE[f.state] || {label:f.state, cls:''};
    const acts = [];
    let primary = '';
    if (canIngestBook(f) && f.supported){
      primary = `<button class="act" data-coach-book="${esc(f.rel)}"
        data-force="${f.state === 'indexed'}">${f.state === 'indexed'?'重新按章入库':'按章入库'}</button>`;
    } else if (!coachMode && f.state === 'indexed') {
      acts.push(`<button class="ghost" onclick="reindex('${esc(f.rel)}', true)">重新入库</button>`);
      acts.push(`<button class="ghost" onclick="deleteDoc(${f.doc_id}, '${esc(f.rel)}', '${esc(f.name)}')"
        style="color:var(--bad)">移除资料</button>`);
    } else if (!coachMode && f.supported) {
      primary = `<button class="act" onclick="reindex('${esc(f.rel)}')">入库</button>`;
    }
    acts.push(`<button class="ghost" onclick="renameRawFile(${f.doc_id || 'null'}, ${JSON.stringify(f.rel).replace(/"/g,'&quot;')}, ${JSON.stringify(f.name).replace(/"/g,'&quot;')})"
      title="更改原文件名称">重命名文件</button>`);
    acts.push(`<button class="ghost" onclick="deleteRaw('${esc(f.rel)}', ${f.doc_id || 'null'})"
      style="color:var(--bad)">删除文件</button>`);
    return `<tr>
      <td><input type="checkbox" class="raw-delete-cb" data-rel="${esc(f.rel)}" aria-label="选择文件 ${esc(f.name)}"></td>
      <td>${f.doc_id ? `<a href="#" onclick="openDoc(${f.doc_id});return false">${esc(f.name)}</a>` : esc(f.name)}
        ${f.supported ? '' : '<span class="badge bad">格式不支持</span>'}
        <div class="small muted" title="${esc(f.rel)}">${esc(f.rel)}</div></td>
      <td class="small">${fmtSize(f.size)}</td>
      <td><span class="badge ${st.cls}">${st.label}</span></td>
      <td class="ds-actions"><div class="row-actions-wrap">${primary}
        <details class="row-actions"><summary aria-label="更多文件操作" title="更多操作">⋯</summary>
        <div class="row-actions-menu">${acts.join('')}</div></details></div></td>
    </tr>`;
  }).join('');

  const orphanNote = orphans.length ? `
    <details class="docs-orphans card" style="margin-top:14px">
      <summary>找不到原文件的资料 · ${orphans.length} 个</summary>
      <div class="sub" style="margin-bottom:10px">原文件可能已被移动或改名，可从列表移除这些记录。</div>
      <table><tbody>${orphans.map(o => `<tr>
        <td>${esc(o.path)}</td>
        <td><button class="ghost" onclick="deleteDoc(${o.id}, '${esc(o.path)}', '${esc(o.path)}')"
          style="color:var(--bad)">移除记录</button></td>
      </tr>`).join('')}</tbody></table>
    </details>` : '';

  $('#view').innerHTML = `
    ${docsRes.stale ? `<div class="card" style="border-color:#7a5a1e;background:#2a2113">
      <b>${esc(docsRes.stale)}</b>
    </div>` : ''}
    ${tabBar}
    <div class="card" style="margin-top:14px">
      <h2>添加资料</h2>
      <div class="sub" style="margin:10px 0 6px">
        ${coachMode ? '教材上传后可在文件列表按章入库。课件和考试资料由操作台按需读取。' : '教材和考试资料上传后可在文件列表按章入库。'}
      </div>
      <div class="row">
        <label>分类文件夹 <select id="im-sub">
          <option>课件</option><option>教材</option><option>考试资料</option>
          ${coachMode ? '<optgroup label="考试资料分类">' + (raw.exam_folders || []).map(folder => `<option value="考试资料/${esc(folder)}">${esc(folder)}</option>`).join('') + '</optgroup>' : ''}
        </select></label>
      </div>
      <div class="dz" id="dz" data-coach-mode="${coachMode}">
        <div class="dz-hint">
          拖放文件或文件夹到这里<br><span class="small">上传至 <strong id="dz-folder"></strong></span>
        </div>
        <div class="dz-foot">
          <button type="button" class="ghost" id="dz-pick">选择文件</button>
          <input type="file" id="dz-files" multiple hidden>
          ${coachMode ? '' : '<label><input type="checkbox" id="dz-auto"> 上传后立即入库（可能产生 AI 费用）</label>'}
        </div>
        <div class="dz-bar-wrap"><div class="dz-bar" id="dz-bar"></div></div>
        <div class="dz-foot" role="status">
          <span id="dz-state">等待文件…</span><span id="dz-pct"></span>
        </div>
        <div id="dz-log"></div>
      </div>
      <div id="tb-log"></div>

      ${coachMode ? `<div class="row"><button class="ghost" onclick="coachGo('lecture')">前往自学教练</button></div>` : `<div class="row docs-main-actions" style="margin-top:16px">
        <button class="act" onclick="reindex(null)">入库待处理文件</button>
        ${pending ? `<span class="badge warn">${pending} 个待入库</span>`
          : `<span class="badge ok">${c.unsupported ? '可入库的都已入库' : '全部已入库'}</span>${
              c.unsupported ? `<span class="badge bad">${c.unsupported} 个格式不支持</span>` : ''}`}
        <details class="row-actions"><summary aria-label="更多资料操作" title="更多操作">⋯</summary>
          <div class="row-actions-menu">
            <button class="ghost" onclick="go('docs')">刷新列表</button>
            <button class="ghost" onclick="reindex(null, true)">全部重新入库</button>
            <button class="ghost" onclick="openCleanup()">清理失效记录</button>
          </div></details>
      </div>`}

      <!-- 方式二：导入分享包（卡 C-0080）。刻意放在卡片末尾：不动上面任何一段
           既有布局与文案，只往下接一节。 -->
      <details class="docs-extra"><summary>导入分享包</summary><div class="docs-extra-body">
      <div class="sub">一键导入课件或教材分享包，包含的切块、预习与知识点会一起导入。</div>
      <div class="row" style="margin-top:8px">
        <input id="sh-zip" placeholder="分享包完整路径，如 D:\\下载\\第一讲-share.zip"
          style="flex:1;min-width:260px">
        <button class="act" id="sh-open">查看并导入</button>
        <button class="act" id="sh-direct">一键导入当前学科</button>
        <button class="ghost" id="sh-pick">选择本机分享包</button>
      </div>
      </div></details>
    </div>
    ${coachMode?'':`<details class="docs-batch" ${BATCH.id?'open':''}><summary>批量选择文件入库</summary>${batchCard(pendingFiles)}</details>`}

    <div class="card" style="margin-top:14px">
      <h2>本机文件 · ${rawFiles.length} 个</h2>
      ${rawFiles.length ? `<div class="row" style="margin:10px 0"><label><input type="checkbox" id="raw-delete-all"> 全选文件</label><button class="ghost" id="raw-delete-selected" style="color:var(--bad)">批量删除文件…</button><span class="small muted">已入库和未入库文件均可选择</span></div><table><thead><tr><th>选择</th><th>文件</th><th>大小</th><th>状态</th>
        <th>操作</th></tr></thead><tbody>${fileRows}</tbody></table>`
        : `<div class="empty">这里还没有文件。可以从上方添加资料。</div>`}
    </div>

    <div class="card" id="docs-indexed" style="margin-top:14px">
      <h2>已入库资料 · ${documents.length} 个</h2>
      ${documents.length ? `<details class="docs-bulk" id="ds-bar" open><summary>批量删除已入库资料 <span class="small muted" id="ds-info">未选择</span></summary><div class="row">
        <button class="ghost" id="ds-all">全选</button>
        <button class="ghost" id="ds-none">取消选择</button>
        <button class="ghost" id="ds-del" style="color:var(--bad)">删除所选…</button>
      </div></details>` : ''}
      ${documents.length ? `<table><thead><tr><th class="ds-select-head" style="width:30px"></th><th>资料</th>
        <th>状态</th><th>添加时间</th><th>操作</th></tr></thead>
        <tbody>${rows}</tbody></table>`
        : `<div class="empty">「${DOCS_TABS[DOCS_TAB]}」还没有已入库的资料。</div>`}
    </div>
    ${orphanNote}`;
  bindShareImport();
  bindDropzone(pageSubject);
  if (!coachMode) bindBatch(pendingFiles);
  document.querySelectorAll('[data-coach-book]').forEach(button=>button.onclick=()=>
    tbIngest(button.dataset.coachBook, button.dataset.force==='true'));
  docSelReset();    // 卡 C-0084：批量真删的选中集。上面三行一行都没动
  const rawAll = $('#raw-delete-all');
  if (rawAll) rawAll.onchange = () => document.querySelectorAll('.raw-delete-cb').forEach(cb => { cb.checked = rawAll.checked; });
  const rawDelete = $('#raw-delete-selected');
  if (rawDelete) rawDelete.onclick = deleteSelectedRawFiles;
}

async function deleteSelectedRawFiles(){
  const paths = Array.from(document.querySelectorAll('.raw-delete-cb:checked')).map(cb => cb.dataset.rel);
  if (!paths.length) return toast('请先勾选要删除的文件');
  const expected_subject = DOCS_PAGE_SUBJECT;
  if (!expected_subject) return toast('学科信息尚未加载，请刷新页面');
  try {
    const plan = await api('/api/raw/delete-batch', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({paths, expected_subject, dry_run:true})});
    const ok = await confirmBox('批量删除文件？', `将永久删除 ${paths.length} 个文件，其中 ${plan.indexed} 个已入库文件的索引和部分整理结果也会删除。教材的按章预习和总结文件可能保留。此操作不可撤销。`);
    if (!ok) return;
    const result = await api('/api/raw/delete-batch', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({paths, expected_subject, signatures:plan.signatures, confirm:true})});
    const errors = result.errors || [];
    if (errors.length) {
      modal(`<h2>批量删除结果</h2><div class="sub">已删除 ${result.deleted} 个文件；以下文件删除未完全成功：</div><div class="small" style="margin:12px 0;white-space:pre-wrap">${errors.map(x=>esc(x.path + '：' + x.error)).join('<br>')}</div><button class="ghost" onclick="closeModal();go('docs')">关闭</button>`);
      return;
    }
    toast(`已删除 ${result.deleted} 个文件`);
    await go('docs');
  } catch(e){ toast('批量删除失败：' + e.message); }
}

function bindShareImport(){
  const shOpen = $('#sh-open');
  if (shOpen) shOpen.onclick = () => {
    const z = $('#sh-zip').value.trim();
    if (!z) return toast('请先填写分享包路径，或点「从 share\\ 目录选一个」');
    openShareImport(z);
  };
  const shPick = $('#sh-pick');
  if (shPick) shPick.onclick = () => sharePickFromDir();
  const shDirect = $('#sh-direct');
  if (shDirect) shDirect.onclick = () => shareImportDirect($('#sh-zip').value.trim());

}

// ---------------- 资料上传 ----------------
let DZ_BUSY = false;

async function filesFromDrop(data){
  const files = Array.from(data.files);
  const entries = Array.from(data.items || [], item=>item.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.some(entry=>entry.isDirectory)) return files;
  const found = [];
  async function collect(entry){
    if (entry.isFile){
      found.push(await new Promise((resolve,reject)=>entry.file(resolve,reject)));
    } else if (entry.isDirectory){
      const reader = entry.createReader();
      for (;;){
        const batch = await new Promise((resolve,reject)=>reader.readEntries(resolve,reject));
        if (!batch.length) break;
        for (const child of batch) await collect(child);
      }
    }
  }
  for (const entry of entries) await collect(entry);
  return found;
}

function sendDroppedFile(file, subject, folder, progress){
  return new Promise((resolve,reject)=>{
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload?' + new URLSearchParams({subject,folder,file:file.name}));
    xhr.setRequestHeader('Content-Type','application/octet-stream');
    xhr.upload.onprogress = event=>progress(event.loaded);
    xhr.onload = ()=>{
      let result;
      try { result = JSON.parse(xhr.responseText); } catch(_error){}
      if (xhr.status >= 200 && xhr.status < 300 && result?.saved?.length) resolve(result.saved[0]);
      else reject(new Error(result?.error || ('上传失败（HTTP ' + xhr.status + '）')));
    };
    xhr.onerror = xhr.onabort = ()=>reject(new Error('连接中断，请重试这个文件。'));
    xhr.send(file);
  });
}

function bindDropzone(subject){
  const zone = $('#dz');
  const folder = $('#im-sub'), path = $('#dz-folder'), picker = $('#dz-files'), pick = $('#dz-pick');
  if (!DOCS_UPLOADS.has(subject)) DOCS_UPLOADS.set(subject, {folder:folder.value});
  const upload = DOCS_UPLOADS.get(subject);
  if (Array.from(folder.options).some(option=>option.value === upload.folder)) folder.value = upload.folder;
  folder.onchange = ()=>{
    upload.folder = folder.value;
    path.textContent = folder.value;
  };
  folder.onchange();
  const state = $('#dz-state'), log = $('#dz-log'), bar = $('#dz-bar'), pct = $('#dz-pct');
  if (upload.receipt) log.innerHTML = upload.receipt;
  const onPage = ()=>zone.isConnected && CURRENT === 'docs' && DOCS_TAB === 'main' && SUBJ.cur === subject;
  const hasFiles = event=>Array.from(event.dataTransfer?.types || []).includes('Files');

  if (!window.__dzWinBound){
    window.__dzWinBound = true;
    window.addEventListener('dragover', event=>{
      if ($('#dz') && hasFiles(event)) event.preventDefault();
    });
    window.addEventListener('drop', event=>{
      if ($('#dz') && hasFiles(event)) event.preventDefault();
    });
  }
  zone.ondragover = event=>{
    if (hasFiles(event)){
      event.preventDefault();
      zone.classList.add('on');
    }
  };
  zone.ondragleave = event=>{
    if (!zone.contains(event.relatedTarget)) zone.classList.remove('on');
  };
  zone.ondrop = event=>{
    event.preventDefault();
    zone.classList.remove('on');
    if (hasFiles(event)) uploadFiles(()=>filesFromDrop(event.dataTransfer));
  };
  pick.onclick = ()=>picker.click();
  picker.onchange = ()=>{
    const files = Array.from(picker.files);
    picker.value = '';
    uploadFiles(()=>files);
  };

  async function uploadFiles(getFiles){
    if (DZ_BUSY) return toast('上一批文件仍在上传');
    const destination = folder.value;
    const auto = $('#dz-auto')?.checked;
    DZ_BUSY = true;
    folder.disabled = pick.disabled = true;
    const saved = [], errors = [];
    log.innerHTML = '';
    state.textContent = '准备上传…';
    bar.style.width = '0%';
    pct.textContent = '';
    try {
      const files = await getFiles();
      if (!files.length){
        state.textContent = '没有可上传的文件';
        return;
      }
      const total = files.reduce((sum,file)=>sum+file.size,0);
      let processed = 0;
      for (const [index,file] of files.entries()){
        if (SUBJ.cur !== subject) break;
        state.textContent = '正在上传 ' + (index+1) + '/' + files.length + ' · ' + file.name;
        try {
          saved.push(await sendDroppedFile(file,subject,destination,loaded=>{
            const value = total ? Math.floor((processed+loaded)*100/total) : 0;
            bar.style.width = pct.textContent = value + '%';
          }));
        } catch(error){
          errors.push(file.name + '：' + error.message);
        }
        processed += file.size;
      }
      state.textContent = errors.length ? '上传有失败项' : '上传完成';
      if (saved.length && !errors.length) bar.style.width = pct.textContent = '100%';
      upload.receipt = (saved.length ? '<div class="dz-line ok">已上传 ' + saved.length +
        ' 个文件到 <strong>' + esc(destination) + '</strong></div>' : '') +
        saved.filter(item=>item.renamed).map(item=>'<div class="dz-line">同名文件已另存为 ' + esc(item.name) + '</div>').join('') +
        errors.map(error=>'<div class="dz-line bad">' + esc(error) + '</div>').join('');
      log.innerHTML = upload.receipt;
      if (saved.length && onPage()){
        await go('docs');
        const paths = saved.filter(item=>item.kind !== 'unknown').map(item=>item.rel);
        if (auto && paths.length && CURRENT === 'docs' && SUBJ.cur === subject){
          if (/^(教材|考试资料)(\/|$)/.test(destination)) await tbIngest(paths);
          else await reindex(paths);
        }
      }
    } catch(error){
      state.textContent = '上传失败';
      if (onPage()) toast(error.message);
    } finally {
      DZ_BUSY = false;
      folder.disabled = pick.disabled = false;
    }
  }
}


// ---- 入库进度条 ----
//
// 入库可能跑十几分钟到几小时（识图约 25 秒/页），只弹一句 toast 的话
// 用户完全不知道是在跑、卡住了、还是已经死了。
// 进度状态在后端是进程内的一个字典，这里每秒轮询一次。
// 轮询接口**不加库锁**（否则会和正在入库的请求抢锁，进度永远不动）。
let _progTimer = null;

function _fmtDur(sec){
  sec = Math.max(0, Math.round(sec||0));
  if (sec < 60) return sec + ' 秒';
  const m = Math.floor(sec/60), s = sec%60;
  if (m < 60) return m + ' 分' + (s ? s + ' 秒' : '');
  return Math.floor(m/60) + ' 小时' + (m%60 ? (m%60) + ' 分' : '');
}

// 卡 C-0124：知识点整理进度条的**秒级心跳**（在两次 1.5 秒轮询之间本地走秒）。
// 后端 `since_last_call_s` 只在调用返回时更新，若只显示它，界面每 15 分钟才动一次，
// 看着就是卡死；这里用后端给的基准 + 本地时间差把它续成连续走秒。
// ⚠ 必须声明在 `renderProgress()` **之前** —— 它是 `let`，落在后面会踩 TDZ
// （`Cannot access 'KP_HEART' before initialization`），整块进度渲染直接不执行。
let KP_HEART = { at: 0, done: -1, since: 0 };

function renderProgress(p, sel){
  // sel 默认入库进度条；知识点整理（卡 C-0035）复用同一个渲染，只是换容器。
  const box = $(sel || '#ingest-progress');
  if (!box) return;
  if (!p || (!p.active && !p.status)) { box.innerHTML = ''; return; }
  const pct = p.percent || 0;
  const stepTxt = p.total ? `${p.done}/${p.total}` : '';
  const files = (p.files_total > 1)
    ? `<span class="muted">文件 ${Math.min(p.files_done+1, p.files_total)}/${p.files_total}</span>` : '';
  const stageRow = (p.stages||[]).map((s, i) => {
    const cls = !p.active ? 'done'
      : (i < p.stage_index ? 'done' : (i === p.stage_index ? 'now' : ''));
    return `<span class="pstep ${cls}">${esc(s)}</span>`;
  }).join('<span class="muted"> › </span>');
  const tail = p.active
    ? `${files}<span class="muted">已用 ${_fmtDur(p.elapsed)}</span>`
    : (p.status === 'done'
        ? `<span class="badge ok">完成</span><span class="muted">用时 ${_fmtDur(p.elapsed)}</span>`
        : `<span class="badge bad">失败</span><span class="muted">${esc(p.error||'')}</span>`);
  // 预习失败后给一个明确的"重新预习"入口（不用回章节列表里找）。
  const retryBtn = (!p.active && p.status === 'failed' && p.kind === 'preview'
    && typeof PV !== 'undefined' && PV.docId)
    ? `<button class="ghost" style="margin-left:8px" onclick="pvRetryFromProgress()">重新预习</button>`
    : '';
  // 卡 C-0124：知识点整理**单次调用实测最慢 914 秒**（15 分钟），期间阶段名与条数
  // 都不变 ⇒ 界面看着就是卡死。这里补一个**心跳**：把"这一条已经等了多久"和
  // "同类调用的中位耗时"直接写出来，并在两次轮询之间**本地走秒**（轮询 1.5 秒一次，
  // 但秒数要连续动，用户才看得出进程还活着）。
  let kpExtra = '';
  if (p.kind === 'kp_build' && p.active) {
    let waited = Number(p.since_last_call_s || 0);
    if (KP_HEART.at && KP_HEART.done === (p.kp_done||0)) {
      waited = KP_HEART.since + (Date.now() - KP_HEART.at)/1000;
    }
    KP_HEART = {at: Date.now(), done: (p.kp_done||0), since: waited};
    const eta = Number(p.eta_call_s || 0);
    const beat = waited >= 5
      ? `<span class="muted" title="模型网关高峰期单次调用可能十几分钟；只要这个秒数在走，进程就是活的">
           ⏳ 当前一条等待 <b>${_fmtDur(waited)}</b>${eta ? `（同类中位 ${_fmtDur(eta)}）` : ''}</span>`
      : '';
    kpExtra = `<span class="muted">已出 ${p.kp_done||0}/${p.kp_total||0} 条 ·
                 CNY${(p.cost_cny||0).toFixed(4)}</span>${beat}`;
  }
  box.innerHTML = `
    <div class="pwrap">
      <div class="phead">
        <b>${esc(p.label||'')}</b>
        <span class="muted">${esc(p.stage||'')} ${esc(stepTxt)} ${esc(p.note||'')}</span>
        <span style="flex:1"></span>${kpExtra}${tail}${retryBtn}
      </div>
      <div class="pbar${p.active ? ' active' : ''}"><i style="width:${pct}%"></i></div>
      <div class="pfoot">${stageRow}<span style="flex:1"></span><b>${pct}%</b></div>
    </div>`;
}

let _ingestRequestActive = false;
async function pollProgress(){
  try {
    const p = await api('/api/ingest/progress');
    renderProgress(p);
    if (p.active || _ingestRequestActive) return true;
    // 跑完了：停在结果上 5 秒再收起来，否则用户什么都没看清就没了
    if (p.status) { setTimeout(() => { const b=$('#ingest-progress'); if(b) b.innerHTML=''; }, 5000); }
    return false;
  } catch(e){ return false; }
}

function watchProgress(){
  if (_progTimer) return;
  const tick = async () => {
    const still = await pollProgress();
    if (!still) { clearInterval(_progTimer); _progTimer = null; }
  };
  tick();
  _progTimer = setInterval(tick, 1000);
}

// ---------------- 教材入库专线（卡 C-0089；C-0122 从重建中恢复）----------------
//
// 与「方式一」的分工：方式一只把文件放进 raw 目录，入不入库、怎么入库由下面的
// 「入库」按钮决定；这个按钮**一条龙**跑完整条教材专线（拷进 raw 的教材目录
// → 本地免费 OCR 识图 → 按章切块 → 入库）。
//
// 人已拍板"一条龙、不用问我"，所以这里**没有**确认步骤。省下的那点交互，
// 用"把识别到的章列出来"（tbRender）补回去——事后能核对，才敢不问。
async function tbIngest(selectedPath, force=false){
  const paths = Array.isArray(selectedPath) ? selectedPath : [selectedPath];
  if (!paths.length || !paths.every(Boolean)) return;
  if (force && !await confirmBox('重新按章入库？', '重建切块后，旧出处可能失效。')) return;
  watchProgress();   // 请求会一直挂着（几百页教材要一两个小时），先开轮询
  toast('正在按章入库…');
  try {
    const r = await api('/api/ingest/textbook', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({paths, force})});
    toast(r.error || r.summary || '教材入库完成');
    await go('docs');      // 先刷页面（顺带刷新列表），再把回执渲染回去
    tbRender(r);
  } catch(e){
    toast('教材入库失败：' + e.message);
  } finally {
    pollProgress();
  }
}

// 入库回执：**逐份**列出识别到的章（章号 + 章名 + 页范围）与块数变化。
// 这是"一条龙、不做逐步确认"这个选择的对价——没有确认步骤，就必须让人
// 事后看得见到底发生了什么（章识别降级也照实标出来）。
function tbRender(r){
  const box = $('#tb-log');
  if (!box) return;
  const docs = (r && r.docs) || [];
  if (!docs.length){
    box.innerHTML = r && r.error
      ? `<div class="sub" style="margin-top:10px;color:var(--bad)">教材入库未执行：${esc(r.error)}</div>`
      : '';
    return;
  }
  const rows = docs.map(d => {
    const chs = (d.chapters || []).map(c => {
      const pg = c.page_start
        ? 'p.' + c.page_start + (c.page_end && c.page_end !== c.page_start
            ? '-' + c.page_end : '')
        : '—';
      return `<tr><td>${esc(c.label)}</td><td class="small">${esc(pg)}</td></tr>`;
    }).join('');
    const statusText = {added:'已导入', updated:'已更新', failed:'处理失败', skipped:'已跳过'}[d.status]
      || DOC_STATUS[d.status] || d.status || '已处理';
    const head = `<div class="small" style="margin-top:10px">
      <b>${esc(d.title || d.path)}</b>
      <span class="badge ${d.status === 'failed' ? 'bad' : d.status === 'skipped' ? 'warn' : 'ok'}">${esc(statusText)}</span>
      ${d.chapters_n != null ? `<span class="muted">识别到 ${d.chapters_n} 章</span>` : ''}
      ${d.fallback ? ' <span class="badge warn">章节识别不完整，已按整本书导入</span>' : ''}
      ${d.reason ? `<span class="muted">${esc(d.reason)}</span>` : ''}
    </div>`;
    const table = chs
      ? `<table><thead><tr><th>章</th><th>页范围</th></tr></thead>
          <tbody>${chs}</tbody></table>`
      : `<div class="small muted">没有识别到章节</div>`;
    const warn = (d.warnings || []).length
      ? `<div class="sub small" style="color:var(--warn)">${d.warnings.map(esc).join('<br>')}</div>`
      : '';
    return head + table + warn;
  }).join('');
  box.innerHTML = `<div class="sub" style="margin-top:12px"><b>教材入库结果</b></div>` + rows;
}

async function reindex(rel, force, noFigures){
  let autoKp = false;
  try {
    const options = await api('/api/ingest/options');
    autoKp = !!options.auto_kp;
    if (autoKp && !await confirmBox('入库并整理知识点？',
      '课件入库后将自动整理知识点，会额外调用模型并产生费用；调用次数和费用需入库后才能按实际材料确定。已有完整总结会复用。' +
      (rel ? '' : '\n\n已入库但尚无完整总结的课件也会检查并整理。') +
      '\n\n可在入库设置中关闭。')) return;
  } catch(e){ toast('无法读取入库设置：' + e.message); return; }
  // 识图会让入库慢很多（实测约 25 秒/页），所以提示里要说清楚。
  // 批量入库仍建议走命令行 tools/reimport_all.py —— 按资料提交、中断可续。
  _ingestRequestActive = true;
  watchProgress();   // 入库与知识点阶段之间也保持轮询
  if (rel) go('docs');
  toast(rel
    ? (noFigures ? '正在入库（跳过识图）…' : '正在入库（含图片理解，可能需要很久）…')
    : '正在入库全部待处理文件，可能要几分钟到几小时…');
  try {
    const body = {force: !!force, auto_kp: autoKp};
    if (rel) body.paths = Array.isArray(rel) ? rel : [rel];
    if (noFigures) body.no_figures = true;
    const r = await api('/api/ingest', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    if (r.error) { toast(r.error); return; }
    const bad = (r.details||[]).filter(d => d.status !== 'added' && d.status !== 'updated');
    let msg = r.summary;
    if (bad.length) msg += '｜' + bad.slice(0,2).map(d =>
      `${d.path}: ${d.reason||d.status}`).join('；');
    toast(msg);
    go('docs');
  } catch(e){ toast('入库失败：' + e.message); }
  finally { _ingestRequestActive = false; pollProgress(); }   // 收尾时立刻刷新
}

async function reindexOne(docId){
  // 从已入库文档反查它在 raw 里的相对路径，再触发重建。
  // 必须用后端给的 d.rel（相对 raw/，卡 C-0023）：d.path 是相对**项目根**的
  // （raw\a\b.docx），直接递给 /api/ingest 会被拼成 raw\raw\... 报「路径不存在」。
  const {documents} = await api('/api/docs');
  const d = documents.find(x => x.id === docId);
  if (!d) return toast('找不到该文档');
  if (!d.rel) return toast('该文档没有对应的 raw/ 相对路径，无法重建');
  reindex(d.rel, true);
}

function purgeSummary(p){
  if (!p || !p.orphan_kps) return '';
  const names = (p.names||[]).slice(0,6).join('、');
  return `\n· 另有 ${p.orphan_kps} 个失去出处的知识点会被清理` +
         (names ? `（${names}${p.names.length>6?'…':''}）` : '') +
         (p.reviews ? `\n  含 ${p.reviews} 条复习记录` : '') +
         (p.mistakes_unlinked ? `\n· ${p.mistakes_unlinked} 道相关错题会保留` : '');
}

async function deleteDoc(docId, rel, label){
  if (docId === null || docId === undefined) return toast('该文件尚未入库');
  // 先问后端"删掉它会影响什么"，把影响范围摆给用户看，而不是让他猜
  let pv = null;
  try { pv = await api('/api/doc/delete', {method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({doc_id: docId, dry_run: true})}); } catch(e){}
  const purge = purgeSummary(pv && pv.orphan_preview);
  modal(`
    <h2>移除资料</h2>
    <div style="margin:12px 0">${esc(label)}</div>
    <div class="sub" style="line-height:1.9">
      · 问答和搜索将不再引用这份资料<br>
      · 相关知识点会解除与它的关联<br>
      · <b>电脑里的原文件会保留</b>，以后可以重新入库
      ${purge ? '<br>' + esc(purge).replace(/\n/g,'<br>') : ''}
    </div>
    <div class="row" style="margin-top:18px">
      <button class="act" id="cd-ok">确认移除</button>
      <button class="ghost" onclick="closeModal()">取消</button>
    </div>`);
  $('#cd-ok').onclick = async () => {
    closeModal();
    try {
      const r = await api('/api/doc/delete', {method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({doc_id: docId, delete_file: false,
                              purge_orphans: true})});
      let msg = `已移除资料：${r.title}`;
      const g = r.purged || {};
      if (g.deleted_kps) msg += `；已清理 ${g.deleted_kps} 个失去出处的知识点`;
      toast(msg);
      go('docs');
    } catch(e){ toast('移除失败：' + e.message); }
  };
}

async function deleteRaw(rel, docId){
  let pv = null;
  if (docId) {
    try { pv = await api('/api/doc/delete', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({doc_id: docId, dry_run: true})}); } catch(e){}
  }
  const purge = purgeSummary(pv && pv.orphan_preview);
  modal(`
    <h2 style="color:var(--bad)">永久删除文件</h2>
    <div style="margin:12px 0">${esc(rel)}</div>
    <div class="sub" style="line-height:1.9">
      · 文件会<b>从电脑中永久删除</b>，无法撤销${docId ? '<br>· 资料库里的内容也会移除' : ''}
      ${purge ? '<br>' + esc(purge).replace(/\n/g,'<br>') : ''}
    </div>
    <div class="sub" style="margin-top:12px">
      如果只想从资料库移除，请使用「移除资料」，原文件会保留。
    </div>
    <div class="row" style="margin-top:18px">
      <button class="act" id="dr-del" style="background:var(--bad);color:#fff">确认永久删除</button>
      <button class="ghost" onclick="closeModal()">取消</button>
    </div>`);
  $('#dr-del').onclick = async () => {
    closeModal();
    try {
      if (docId) {
        const r = await api('/api/doc/delete', {method:'POST',
          headers:{'Content-Type':'application/json'},
          body: JSON.stringify({doc_id: docId, delete_file: true,
                                purge_orphans: true})});
        const g = r.purged || {};
        toast(`文件与资料记录已删除${g.deleted_kps ? `，清理 ${g.deleted_kps} 个失去出处的知识点` : ''}`);
      } else {
        await api('/api/raw/delete', {method:'POST',
          headers:{'Content-Type':'application/json'}, body: JSON.stringify({rel})});
        toast('文件已删除');
      }
      go('docs');
    } catch(e){ toast('删除失败：' + e.message); }
  };
}

