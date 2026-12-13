function sharePost(path, body){
  return api('/api/share/' + path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
}

function shareMounted(node){
  return node?.isConnected && $('#modal').classList.contains('on');
}

function shareWatchProgress(node){
  const tick = async () => {
    if (!shareMounted(node)) return;
    try {
      const p = await api('/api/share/progress');
      if (p.active === true) node.textContent = `${p.stage}${p.total ? ` · ${p.done}/${p.total}` : ''}`;
    } catch(e){ /* The operation reports its own result. */ }
  };
  const timer = setInterval(tick, 700);
  return () => clearInterval(timer);
}

function shareOverviewMarkup(){
  if (FIRST?.public_demo) return "";
  return `<section class="card ov-panel" id="overview-share" tabindex="-1" aria-labelledby="share-title">
    <div class="ov-panel-head"><h2 id="share-title">分享包</h2>
      <button class="act" id="share-export" type="button">导出分享包</button></div>
    <div class="share-drop" id="share-drop"><span>拖放 ZIP 分享包到这里</span>
      <button class="ghost" id="share-pick" type="button">选择 ZIP 文件</button>
      <input type="file" accept=".zip,application/zip" id="share-file" hidden></div>
  </section>`;
}

function bindShareOverview(subject){
  if (FIRST?.public_demo) return;
  const drop = $('#share-drop');
  const input = $('#share-file');
  $('#share-export').onclick = () => openShareExport(subject);
  $('#share-pick').onclick = () => input.click();
  const receive = files => {
    if (files.length !== 1) return toast('请每次选择一个 ZIP 分享包。');
    void uploadShareFile(files[0], subject);
  };
  input.onchange = () => { receive(input.files); input.value = ''; };
  drop.ondragover = event => { event.preventDefault(); drop.classList.add('drag-over'); };
  drop.ondragleave = event => {
    if (!drop.contains(event.relatedTarget)) drop.classList.remove('drag-over');
  };
  drop.ondrop = event => {
    event.preventDefault();
    drop.classList.remove('drag-over');
    receive(event.dataTransfer.files);
  };
}

function shareChildOptions(entries){
  const groups = new Map();
  for (const entry of entries){
    const location = entry.location || {};
    const label = entry.unclassified ? '待归类' : [location.module, location.tab || location.slot].filter(Boolean).join(' / ');
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push(entry);
  }
  return groups;
}

function shareRenderChildren(panel, entries, selected, change){
  panel.innerHTML = `<input class="share-search" type="search" placeholder="搜索题目、知识点或其他产物" aria-label="搜索这份资料的子内容">
    <div class="row"><button class="ghost" type="button" data-share-check="all">选中搜索结果</button>
      <button class="ghost" type="button" data-share-check="none">清空子内容选择</button></div>
    <div class="share-items"></div>`;
  const search = $('.share-search', panel), list = $('.share-items', panel);
  const render = () => {
    const query = search.value.trim().toLowerCase();
    const visible = entries.filter(item => (item.title + ' ' + (item.location?.slot || item.location?.tab || '')).toLowerCase().includes(query));
    list.innerHTML = [...shareChildOptions(visible)].map(([label, rows]) => `<fieldset>
      <legend>${esc(label)} · ${rows.length}</legend>${rows.map(row => `<label class="share-check">
        <input type="checkbox" value="${esc(row.id)}" ${selected.has(row.id) ? 'checked' : ''}>
        <span>${esc(row.title)}${row.count > 1 ? ` · ${Number(row.count)} 项` : ''}</span></label>`).join('')}</fieldset>`).join('')
      || '<div class="empty">没有匹配的题目或知识点。</div>';
    return visible;
  };
  search.oninput = render;
  list.onchange = event => {
    const box = event.target;
    if (box.checked) selected.add(box.value);
    else selected.delete(box.value);
    change();
  };
  $('[data-share-check="all"]', panel).onclick = () => { render().forEach(row => selected.add(row.id)); render(); change(); };
  $('[data-share-check="none"]', panel).onclick = () => { selected.clear(); render(); change(); };
  render();
}

async function openShareExport(subject){
  modal(`<h2>导出分享包</h2><div id="share-export-body" aria-live="polite">正在读取 ${esc(subjCurName())} 的可分享内容…</div>`);
  const body = $('#share-export-body');
  let catalog;
  try {
    catalog = await api('/api/share/catalog');
    if (catalog.subject !== subject || SUBJ.cur !== subject) throw new Error('学科已切换，请重新选择。');
  } catch(error){ if (shareMounted(body)) body.textContent = error.message; return; }
  if (!shareMounted(body)) return;
  const records = {docs:new Set(), children:new Map(), points:new Set(), files:new Set(), notes:new Set()};
  const docs = catalog.documents || [], files = catalog.raw_files || [], points = catalog.points || [], notes = catalog.notes || [];
  const nonempty = docs.length || files.length || points.length || notes.length;
  body.innerHTML = `<div class="row share-scope">
      <label><input type="radio" name="share-scope" value="subject"> 整个学科</label>
      <label><input type="radio" name="share-scope" value="selection" checked> 自选内容</label></div>
    <div class="sub" id="share-whole" hidden>${docs.length} 份资料 · ${files.length} 份本机原文件 · ${points.length} 个独立知识点</div>
    <div id="share-custom">
      ${docs.length ? `<details class="share-find"><summary>跨资料查找题目或知识点</summary>
        <form id="share-find" class="row"><input type="search" required maxlength="200" aria-label="跨资料查找子内容" placeholder="输入题干或知识点名称">
          <button class="ghost" type="submit">查找</button></form>
        <div id="share-find-results" class="share-items" aria-live="polite"></div></details>` : ''}
      <label class="share-search-label">查找资料、原文件、笔记或独立知识点
      <input id="share-search" class="share-search" type="search" placeholder="按名称筛选"></label>
      <div class="share-selection" id="share-selection">
        ${docs.length ? `<h3>资料与子内容</h3>${docs.map(doc => `<article class="share-doc" data-share-row="${esc(doc.title || '')}">
          <div class="row"><label class="share-check"><input type="checkbox" data-share-doc="${doc.id}">
            <span>${esc(doc.title || '未命名资料')}</span></label>
            <button class="ghost" type="button" data-share-children="${doc.id}" aria-expanded="false">选题目、知识点等</button></div>
          <div class="share-child-panel" hidden></div></article>`).join('')}` : ''}
        ${points.length ? `<h3>独立知识点</h3>${points.map(point => `<label class="share-check" data-share-row="${esc(point.title)}">
          <input type="checkbox" data-share-point="${point.id}"><span>${esc(point.title)}</span></label>`).join('')}` : ''}
        ${files.length ? `<h3>只分享原文件</h3>${files.map(file => `<label class="share-check" data-share-row="${esc(file)}">
          <input type="checkbox" data-share-file="${esc(file)}"><span>${esc(file)}</span></label>`).join('')}` : ''}
        ${notes.length ? `<h3>笔记</h3>${notes.map(note => `<label class="share-check" data-share-row="${esc(note)}">
          <input type="checkbox" data-share-note="${esc(note)}"><span>${esc(note)}</span></label>`).join('')}` : ''}
        ${nonempty ? '' : '<div class="empty">这个学科还没有可分享的内容。</div>'}
      </div></div>
    <div class="row share-options"><label><input type="checkbox" id="share-orig" checked> 包含原文件</label>
      <label><input type="checkbox" id="share-pages"> 包含已有页图</label>
      ${notes.length ? `<label id="share-notes-option" hidden><input type="checkbox" id="share-notes"> 包含我的笔记（${notes.length} 篇）</label>` : ''}</div>
    <div class="sub" id="share-selected" aria-live="polite"></div>
    <div class="row share-options"><button type="button" class="act" id="share-submit">开始导出</button>
      <button type="button" class="ghost" onclick="closeModal()">取消</button>
      <span class="sub" id="share-export-status" aria-live="polite"></span></div>`;
  const scope = () => $('input[name="share-scope"]:checked', body).value;
  const button = $('#share-submit', body);
  const original = $('#share-orig', body), pages = $('#share-pages', body);
  const withNotes = $('#share-notes', body);
  const updateChildSummary = (docId, selected) => {
    const toggle = $(`[data-share-children="${docId}"]`, body);
    toggle.textContent = selected.size ? `已选 ${selected.size} 个子内容` : '选题目、知识点等';
  };
  const update = () => {
    const whole = scope() === 'subject';
    const children = [...records.children].reduce((sum, [id, selected]) => sum + (records.docs.has(id) ? 0 : selected.size), 0);
    $('#share-custom', body).hidden = whole;
    $('#share-whole', body).hidden = !whole;
    if (withNotes) $('#share-notes-option', body).hidden = !whole;
    original.disabled = pages.disabled = !whole && !records.docs.size;
    $('#share-selected', body).textContent = whole ? '' : `已选 ${records.docs.size} 份完整资料、${children} 个子内容、${records.points.size} 个独立知识点、${records.files.size} 份原文件、${records.notes.size} 篇笔记`;
    button.disabled = whole ? !(docs.length || points.length || files.length && original.checked || withNotes?.checked)
      : !(records.docs.size || children || records.points.size || records.files.size || records.notes.size);
  };
  for (const [selector, collection, numeric] of [
    ['data-share-doc', records.docs, true], ['data-share-point', records.points, true],
    ['data-share-file', records.files, false], ['data-share-note', records.notes, false],
  ]){
    for (const box of body.querySelectorAll(`[${selector}]`)){
      box.onchange = () => {
        const value = box.getAttribute(selector);
        const key = numeric ? Number(value) : value;
        if (box.checked) collection.add(key);
        else collection.delete(key);
        update();
      };
    }
  }
  body.querySelectorAll('input[name="share-scope"]').forEach(radio => radio.onchange = () => {
    pages.checked = scope() === 'subject';
    update();
  });
  original.onchange = update;
  if (withNotes) withNotes.onchange = update;
  const finder = $('#share-find', body);
  if (finder) finder.onsubmit = async event => {
    event.preventDefault();
    const results = $('#share-find-results', body);
    results.textContent = '正在查找…';
    const query = $('input', finder).value.trim();
    const submit = $('button', finder);
    submit.disabled = true;
    try {
      const found = await sharePost('find', {query, expected_subject:subject});
      if (!shareMounted(body)) return;
      results.innerHTML = found.items.length ? found.items.map(item => `<label class="share-check">
          <input type="checkbox" data-doc="${item.doc_id}" value="${esc(item.id)}" ${records.children.get(item.doc_id)?.has(item.id) ? 'checked' : ''}>
          <span>${esc(item.title)} <span class="small muted">· ${esc(item.doc_title)} · ${esc(item.location?.slot || item.location?.tab || '')}</span></span></label>`).join('')
        : '<p class="sub">没有找到匹配的子内容。</p>';
      if (found.truncated || found.skipped_docs){
        const status = document.createElement('p');
        status.className = 'sub';
        status.textContent = [found.truncated ? '请缩小关键词范围以查看其余匹配。' : '',
          found.skipped_docs ? `${found.skipped_docs} 份资料的子内容暂无法读取。` : ''].filter(Boolean).join(' ');
        results.append(status);
      }
    } catch(error){ results.textContent = error.message; }
    finally { submit.disabled = false; }
  };
  const foundPanel = $('#share-find-results', body);
  if (foundPanel) foundPanel.onchange = event => {
    const checkbox = event.target;
    const docId = Number(checkbox.dataset.doc);
    const selected = records.children.get(docId) || new Set();
    records.children.set(docId, selected);
    if (checkbox.checked){
      selected.add(checkbox.value);
      records.docs.delete(docId);
      $(`[data-share-doc="${docId}"]`, body).checked = false;
    } else selected.delete(checkbox.value);
    const doc = $(`[data-share-doc="${docId}"]`, body).closest('.share-doc');
    doc.querySelectorAll('.share-child-panel input[type="checkbox"]').forEach(box => {
      box.checked = selected.has(box.value);
    });
    updateChildSummary(docId, selected);
    update();
  };
  $('#share-search', body).oninput = event => {
    const query = event.target.value.trim().toLowerCase();
    body.querySelectorAll('[data-share-row]').forEach(row => row.hidden = !row.dataset.shareRow.toLowerCase().includes(query));
  };
  body.querySelectorAll('[data-share-children]').forEach(toggle => toggle.onclick = async () => {
    const id = Number(toggle.dataset.shareChildren);
    const doc = toggle.closest('.share-doc');
    const panel = $('.share-child-panel', doc);
    panel.hidden = !panel.hidden;
    toggle.setAttribute('aria-expanded', String(!panel.hidden));
    if (panel.hidden || panel.dataset.loaded) return;
    panel.textContent = '正在读取子内容…';
    toggle.disabled = true;
    try {
      const item = await sharePost('estimate', {doc_id:id, expected_subject:subject});
      if (!panel.isConnected) return;
      const entries = item.children || [];
      if (entries.length){
        const selected = records.children.get(id) || new Set();
        records.children.set(id, selected);
        shareRenderChildren(panel, entries, selected, () => {
          if (selected.size){
            records.docs.delete(id);
            $('[data-share-doc]', doc).checked = false;
          }
          updateChildSummary(id, selected);
          foundPanel?.querySelectorAll(`input[data-doc="${id}"]`).forEach(box => {
            box.checked = selected.has(box.value);
          });
          update();
        });
      } else {
        panel.textContent = '这份资料没有可单独分享的子内容。';
      }
      panel.dataset.loaded = '1';
    } catch(error){ panel.textContent = error.message; }
    finally { toggle.disabled = false; }
  });
  button.onclick = async () => {
    if (SUBJ.cur !== subject) return toast('学科已切换，请重新选择导出内容。');
    const mode = scope();
    const request = {scope:mode, expected_subject:subject, with_original:original.checked, with_pages:pages.checked,
      with_notes:mode === 'subject' && !!withNotes?.checked, documents:[], points:[], raw_files:[], notes:[]};
    if (mode === 'selection'){
      request.documents = [...records.docs].map(doc_id => ({doc_id}));
      request.points = [...records.points];
      request.raw_files = [...records.files];
      request.notes = [...records.notes];
      for (const [doc_id, selected] of records.children){
        if (!records.docs.has(doc_id) && selected.size) request.documents.push({doc_id, children:[...selected]});
      }
      if (request.documents.length === 1 && !request.points.length && !request.raw_files.length && !request.notes.length){
        Object.assign(request, request.documents[0], {scope:'document', minimize_context:!!request.documents[0].children});
      }
    }
    const status = $('#share-export-status', body);
    button.disabled = true;
    status.textContent = '正在导出…';
    const stop = shareWatchProgress(status);
    try {
      const result = await sharePost('export', request);
      if (shareMounted(body)) shareExportResult(result);
    } catch(error){ status.textContent = error.message; update(); }
    finally { stop(); }
  };
  update();
}

function shareWarnings(warnings){
  return warnings?.length ? `<details><summary>查看 ${warnings.length} 条提示</summary><ul>${warnings.map(warning =>
    `<li>${esc(warning)}</li>`).join('')}</ul></details>` : '';
}

function shareExportResult(result){
  const totals = result.counts || {};
  modal(`<h2>分享包已导出</h2><p>${esc(result.name)} · ${fmtSize(result.bytes)}</p>
    <div class="sub">${result.n_docs != null ? `${result.n_docs} 份资料 · ${result.n_files} 份单独原文件 · ${result.n_points} 个独立知识点 · ${result.n_notes || 0} 篇笔记 · ` : ''}${result.n_children ?? result.children?.length ?? 0} 个子内容 · ${totals.chunks ?? 0} 个切块</div>
    ${shareWarnings(result.warnings)}
    <div class="row share-options"><a class="act" href="/api/share/download?name=${encodeURIComponent(result.name)}" download>下载 ZIP</a>
      <button type="button" class="ghost" onclick="closeModal()">关闭</button></div>`);
}

function shareUpload(file, status){
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/share/upload?name=' + encodeURIComponent(file.name));
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.responseType = 'json';
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) status.textContent = `正在上传 · ${Math.round(100 * event.loaded / event.total)}%`;
    };
    xhr.onload = () => xhr.status === 200 ? resolve(xhr.response) : reject(new Error(xhr.response?.error || `上传失败（HTTP ${xhr.status}）`));
    xhr.onerror = () => reject(new Error('上传中断，请重新拖放分享包。'));
    xhr.send(file);
  });
}

async function uploadShareFile(file, subject){
  if (!file || !/\.zip$/i.test(file.name)) return toast('请选择 ZIP 分享包。');
  modal(`<h2>导入分享包</h2><p>${esc(file.name)}</p><div id="share-import-body" aria-live="polite">正在上传…</div>`);
  const body = $('#share-import-body');
  try {
    const upload = await shareUpload(file, body);
    if (shareMounted(body)) await shareInspectUpload(upload, subject, body);
  } catch(error){ if (shareMounted(body)) body.textContent = error.message; }
}

async function shareInspectUpload(upload, subject, body){
  body.textContent = '正在校验分享包…';
  let info;
  try { info = await sharePost('inspect', {...upload, subject}); }
  catch(error){ if (shareMounted(body)) body.textContent = error.message; return; }
  if (!shareMounted(body)) return;
  const subjects = SUBJ.list.length ? SUBJ.list : [{slug:subject, name:subject}];
  const total = info.collection
    ? `${info.n_docs} 份资料 · ${info.n_files} 份单独原文件 · ${info.n_points} 个独立知识点 · ${info.n_notes || 0} 篇笔记 · ${info.n_children} 个子内容`
    : `${info.chunks_n} 个切块 · ${info.children.length} 个子内容${info.includes?.original ? ' · 含原文件' : ''}`;
  const conflict = info.collection ? info.conflict_n : Number(!!info.conflict);
  const mismatches = (info.documents || []).filter(doc => !doc.importable).map(doc => doc.title);
  body.innerHTML = `<h3>${esc(info.title || upload.name)}</h3><div class="sub">${total} · ${fmtSize(info.bytes)}</div>
    ${info.source?.subject ? `<div class="sub">来源学科 ${esc(info.source.subject)}</div>` : ''}
    ${info.documents?.length ? `<details><summary>查看资料清单</summary><ul>${info.documents.map(doc =>
      `<li>${esc(doc.title)}${doc.conflict ? ' · 目标库已有' : ''}${doc.importable ? '' : ' · 向量模型不一致'}</li>`).join('')}</ul></details>` : ''}
    ${info.children?.length ? `<details><summary>查看子内容清单</summary><ul>${info.children.map(child =>
      `<li>${esc(child.title)}${child.location?.slot ? ` · ${esc(child.location.slot)}` : ''}</li>`).join('')}</ul></details>` : ''}
    ${shareWarnings(info.warnings)}
    ${info.importable ? '' : `<p class="notice">${esc(info.reason || `以下资料的嵌入模型与接收库不同：${mismatches.join('、')}`)}</p>`}
    <label class="row share-options">目标学科 <select id="share-target">${subjects.map(item =>
      `<option value="${esc(item.slug)}" ${item.slug === info.target.slug ? 'selected' : ''}>${esc(item.name)}</option>`).join('')}</select></label>
    ${conflict ? `<div class="sub">目标库已有 ${conflict} 份同源资料。</div>` : ''}
    <label class="row share-options">已有内容 <select id="share-conflict">
      <option value="merge">合并缺失内容</option><option value="skip">跳过已存在内容</option>
      <option value="overwrite">覆盖包内匹配的子内容</option></select></label>
    <div class="row share-options"><button type="button" class="act" id="share-import-go" ${info.importable ? '' : 'disabled'}>开始导入</button>
      <button type="button" class="ghost" onclick="closeModal()">取消</button>
      <span class="sub" id="share-import-status" aria-live="polite"></span></div>`;
  $('#share-target', body).onchange = event => shareInspectUpload(upload, event.target.value, body);
  const button = $('#share-import-go', body);
  button.onclick = async () => {
    const status = $('#share-import-status', body);
    const action = $('#share-conflict', body).value;
    if (action === 'overwrite' && !confirm('覆盖会更新包中匹配的子内容。确定继续？')) return;
    button.disabled = true;
    $('#share-target', body).disabled = true;
    status.textContent = '正在导入…';
    const stop = shareWatchProgress(status);
    try {
      const result = await sharePost('import', {...upload, subject:info.target.slug, on_conflict:action});
      if (shareMounted(body)) shareImportResult(result, target => shareInspectUpload(upload, info.target.slug, target));
    } catch(error){ status.textContent = error.message; button.disabled = false; $('#share-target', body).disabled = false; }
    finally { stop(); }
  };
}

function shareContentResult(report){
  if (!report) return '';
  return `<div class="sub">归位 ${report.success} 项 · 跳过 ${report.skipped} 项 · 待归类 ${report.unclassified} 项</div>
    ${report.issues?.length ? `<details><summary>查看处理明细</summary><ul>${report.issues.map(issue =>
      `<li>${esc(issue.title)} · ${esc(issue.reason)}</li>`).join('')}</ul></details>` : ''}`;
}

function shareImportResult(result, retry){
  const counts = result.counts || {};
  const points = result.points || {};
  const title = result.status === 'partial' ? '部分内容已导入' : result.status === 'skipped' ? '已跳过重复资料' : '分享包已导入';
  modal(`<h2>${title}</h2><p>${esc(result.title || '')}</p>
    ${result.collection ? `<div class="sub">成功 ${counts.imported} 项 · 跳过 ${counts.skipped} 项 · 失败 ${counts.failed} 项</div>
      <div class="sub">独立知识点已处理 ${points.imported || 0} 项 · 跳过 ${points.skipped || 0} 项 · 待关联出处 ${points.pending_sources || 0} 项</div>
      <details ${counts.failed ? 'open' : ''}><summary>查看逐项导入结果</summary><ul>${result.results.map(item =>
        `<li>${esc(item.title)} · ${item.status === 'failed' ? esc(item.error) : item.status === 'skipped' ? '跳过' : '已导入'}${shareContentResult(item.content_report)}</li>`).join('')}</ul></details>`
      : `<div class="sub">${result.status === 'skipped' ? esc(result.hint || result.reason) : `${counts.chunks ?? 0} 个切块 · ${counts.embeddings ?? 0} 个向量`}</div>
        ${shareContentResult(result.content_report)}`}
    ${shareWarnings(result.warnings)}
    <div class="row share-options">${result.status === 'partial' ? '<button class="ghost" id="share-retry">检查并重试</button>' : ''}
      <button class="act" id="share-complete">完成</button></div>`);
  if ($('#share-retry')) $('#share-retry').onclick = () => {
    modal('<h2>重试导入</h2><div id="share-retry-body" aria-live="polite"></div>');
    retry($('#share-retry-body'));
  };
  $('#share-complete').onclick = () => { closeModal(); if (CURRENT === 'overview') void go('overview'); };
}

loadFirstrun().then(info=>go(info?.example && (info.public_demo || !exampleDismissed()) ? 'overview' : 'assistant'));
