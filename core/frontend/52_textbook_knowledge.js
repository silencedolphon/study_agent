// 教材知识点：按章整理、出处回查和本地自评复习。
const BOOKKP = {docs: [], chapters: [], docId: 0, chapter: 0, artifact: null,
                open: {}};
// task-42：教材知识点的「窗口阅读」状态（复用全页唯一 evPop 小窗，不另造浮层）。
const BOOKPOP = {open: false, docId: 0, chapter: 0, points: [], idx: 0, page: 0,
                 pages: {}, resolving: {}, chunkPages: {}, sideOpen: false};

function bookToday(){
  const d = new Date(), pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
}
function bookText(value){ return mdToHtml(value || ''); }

function openTextbookReview(docId, chapter){
  BOOKKP.docId = docId;
  BOOKKP.chapter = chapter;
  MINDMAP.mode = 'textbook';
  go('kps');
}

async function mountTextbookKnowledge(){
  BOOKKP.subject = SUBJ.cur;
  const box = $('#book-kp-panel');
  if (!box) return;
  box.innerHTML = '<div class="small muted">正在读取教材…</div>';
  try {
    const options = await api('/api/preview/options');
    BOOKKP.docs = options.textbooks || [];
    if (!BOOKKP.docs.length){
      box.innerHTML = `<div class="empty">还没有入库的教材。<br>
        <button class="ghost" onclick="go('docs')">去导入教材</button></div>`;
      return;
    }
    if (!BOOKKP.docs.some(d => Number(d.doc_id) === Number(BOOKKP.docId)))
      BOOKKP.docId = Number(BOOKKP.docs[0].doc_id);
    await bookLoadChapters();
  } catch(e){ box.innerHTML = `<div class="empty">读取教材失败：${esc(e.message)}</div>`; }
}

async function bookLoadChapters(){
  const d = await api('/api/preview/chapters?doc_id=' + encodeURIComponent(BOOKKP.docId));
  BOOKKP.chapters = d.chapters || [];
  if (!BOOKKP.chapters.some(ch => Number(ch.no) === Number(BOOKKP.chapter)))
    BOOKKP.chapter = BOOKKP.chapters.length ? Number(BOOKKP.chapters[0].no) : 0;
  BOOKKP.open = {};
  await bookLoadSummary();
}

async function bookLoadSummary(){
  BOOKKP.artifact = null;
  if (BOOKKP.docId && BOOKKP.chapter){
    BOOKKP.artifact = await api('/api/textbook-kp/doc?doc_id=' + encodeURIComponent(BOOKKP.docId)
      + '&chapter=' + encodeURIComponent(BOOKKP.chapter));
  }
  bookRender();
}

function bookRender(){
  const box = $('#book-kp-panel'); if (!box) return;
  const art = BOOKKP.artifact || {}, points = art.points || [], reviews = art.reviews || {};
  const examFocus = Array.isArray(art.exam_focus) ? art.exam_focus : [];
  const due = points.filter(x => !reviews[x.id] || reviews[x.id].due <= bookToday()).length;
  const docOptions = BOOKKP.docs.map(d => `<option value="${Number(d.doc_id)}"${
    Number(d.doc_id)===Number(BOOKKP.docId)?' selected':''}>${esc(d.title)}</option>`).join('');
  const chapterOptions = BOOKKP.chapters.map(ch => `<option value="${Number(ch.no)}"${
    Number(ch.no)===Number(BOOKKP.chapter)?' selected':''}>第 ${Number(ch.no)} 章 ${esc(ch.name || '')}</option>`).join('');
  let content = '<div class="empty">这一章暂无教材总结。</div>';
  if (!BOOKKP.chapters.length) content = '<div class="empty">这本教材尚未识别出章节，请检查教材入库结果。</div>';
  else if (points.length || examFocus.length){
    const terms = (art.terms || []).length;
    const focusHtml = examFocus.length ? `<details class="book-exam-focus">
      <summary>本章考试重点（${examFocus.length}）</summary>
      <ul>${examFocus.map(x => `<li>${bookText(x)}</li>`).join('')}</ul></details>` : '';
    const termNote = terms ? '' : (art.terms_generation && art.terms_generation.status === 'skipped_existing'
      ? `<p class="small muted">${esc(art.terms_generation.reason || '已检测到已有名词解释')}；本章跳过重复的教材名词总结。</p>`
      : '<p class="small muted">这份总结暂无重点名词。</p>');
    content = `<div class="book-kp-count">${points.length} 个知识点 · ${terms} 个重点名词 · ${examFocus.length} 个考试重点 · ${due} 个待回顾</div>
      ${points.length ? `<button class="act" data-book-window="${esc(points[0].id)}">📖 打开窗口阅读</button>` : ''}
      ${focusHtml}${termNote}`;
  }
  box.innerHTML = `<div class="small muted" style="margin-bottom:10px">查看已有的教材总结，进行回忆练习和自评。</div>
    <div class="book-kp-controls"><select id="book-kp-doc" aria-label="选择教材">${docOptions}</select>
      <select id="book-kp-chapter" aria-label="选择章节" ${chapterOptions?'':'disabled'}>${chapterOptions}</select>
      <button class="ghost" onclick="chapterQuestionsManage('textbook')">管理本章题目</button></div>
    ${art.stale?'<div class="book-kp-error">教材内容已变化，当前显示的是旧总结。</div>':''}
    ${content}`;
  $('#book-kp-doc').onchange = async e => {
    bookWindowClose();
    BOOKKP.docId = Number(e.target.value); BOOKKP.chapter = 0;
    try { await bookLoadChapters(); } catch(err){ toast('读取章节失败：' + err.message); }
  };
  $('#book-kp-chapter').onchange = async e => {
    bookWindowClose();
    BOOKKP.chapter = Number(e.target.value); BOOKKP.open = {};
    try { await bookLoadSummary(); } catch(err){ toast('读取知识点失败：' + err.message); }
  };
  box.querySelectorAll('.book-point').forEach(el => {
    el.ontoggle = () => { BOOKKP.open[el.dataset.point] = el.open; };
  });
  box.querySelectorAll('[data-book-window]').forEach(b => {
    b.onclick = (ev) => { ev.preventDefault(); bookOpenWindow(b.dataset.bookWindow); };
  });
  box.querySelectorAll('[data-book-source]').forEach(b => {
    b.onclick = () => openChunk(Number(b.dataset.bookSource));
  });
  box.querySelectorAll('[data-book-review]').forEach(b => {
    b.onclick = () => bookReview(b.dataset.pointId, b.dataset.bookReview === 'remembered');
  });
}

async function bookReview(pointId, remembered){
  const buttons = [...document.querySelectorAll('[data-book-review]')]
    .filter(b => b.dataset.pointId === pointId);
  buttons.forEach(b => { b.disabled = true; });
  try {
    const docId = BOOKKP.docId, chapter = BOOKKP.chapter;
    const r = await api('/api/textbook-kp/review', {method:'POST',
      headers:{'Content-Type':'application/json'}, body:JSON.stringify({doc_id:docId,
        chapter, point_id:pointId, remembered})});
    if (docId !== BOOKKP.docId || chapter !== BOOKKP.chapter) return;
    BOOKKP.artifact.reviews = BOOKKP.artifact.reviews || {};
    BOOKKP.artifact.reviews[pointId] = r.review;
    bookRender();
    toast('已记录，下次回顾：' + r.review.due);
  } catch(e){ toast('保存复习记录失败：' + e.message); }
  finally { buttons.forEach(b => { b.disabled = false; }); }
}

// ================= task-42：教材知识点「窗口阅读」 =================
// 用户要求：教材知识点总结要和课件知识点窗口一样 —— 左侧目录、中间教材原文页图 + 页码。
// 复用全页唯一 evPop 小窗（不是另造浮层）与现有 .mmkp-shell/.mmkp-side/.mmkp-main/
// .ph/.pbody/.pf/.kpslide/.kppages CSS；窗口里就地切换知识点，不重新请求、不关窗。
function bookWindowClose(){
  BOOKPOP.open = false;
  evPopClose();
}

function bookParsePages(text){
  const out = [];
  const s = String(text || '');
  const re = /p\.?\s*(\d{1,4})(?:\s*[-–—~至]\s*(\d{1,4}))?/gi;
  let m;
  while ((m = re.exec(s))){
    const a = parseInt(m[1], 10) || 0;
    const b = m[2] ? (parseInt(m[2], 10) || a) : a;
    if (!a || b < a) continue;
    for (let n = a; n <= b && n - a < 20; n++) if (out.indexOf(n) < 0) out.push(n);
  }
  return out.sort((a, b) => a - b);
}

function bookAddPages(out, val){
  if (val === undefined || val === null) return;
  if (Array.isArray(val)){
    val.forEach(v => {
      const n = parseInt(v, 10);
      if (n > 0 && out.indexOf(n) < 0) out.push(n);
      else bookParsePages(v).forEach(p => { if (out.indexOf(p) < 0) out.push(p); });
    });
    return;
  }
  bookParsePages(val).forEach(p => { if (out.indexOf(p) < 0) out.push(p); });
}

// 同步能拿到的页码：point.pages / page_start~page_end / sources[].pages·page·ref /
// point.source_ref·ref·refs·pages_label（task-41 新字段没有时也能至少解析出 p.N）。
function bookPointPagesSync(point){
  const out = [];
  if (!point) return out;
  bookAddPages(out, point.pages);
  if (point.page_start) {
    const a = parseInt(point.page_start, 10) || 0;
    const b = parseInt(point.page_end, 10) || a;
    if (a > 0) for (let n = a; n <= b && n - a < 20; n++) if (out.indexOf(n) < 0) out.push(n);
  }
  (point.sources || []).forEach(s => {
    if (!s || typeof s !== 'object') return;
    bookAddPages(out, s.pages);
    bookAddPages(out, s.page);
    bookAddPages(out, s.page_start);
    bookAddPages(out, s.ref);
    bookAddPages(out, s.source_ref);
    bookAddPages(out, s.cite);
    bookAddPages(out, s.page_label);
  });
  ['source_ref', 'ref', 'refs', 'pages_label', 'page_label', 'page'].forEach(k => {
    bookAddPages(out, point[k]);
  });
  return out.sort((a, b) => a - b);
}

// 后端老产物只有 source_ids（chunk id）：通过 /api/chunk 取 target.ref（p.N / p.N-M）兜底。
async function bookResolvePointPages(point){
  if (!point || !point.id) return;
  if (BOOKPOP.pages[point.id] !== undefined) return;
  if (BOOKPOP.resolving[point.id]) return;
  BOOKPOP.resolving[point.id] = true;
  const ids = (point.source_ids || []).slice(0, 3);
  const pages = [];
  for (const id of ids){
    let ps = BOOKPOP.chunkPages[id];
    if (!ps){
      try {
        const d = await api('/api/chunk?id=' + encodeURIComponent(id) + '&before=0&after=0');
        const ref = (d && d.target && (d.target.ref || d.target.source_ref)) ||
                    (((d && d.context) || [])[0] || {}).ref || '';
        ps = bookParsePages(ref);
      } catch(e){ ps = []; }
      BOOKPOP.chunkPages[id] = ps;
    }
    ps.forEach(p => { if (pages.indexOf(p) < 0) pages.push(p); });
  }
  pages.sort((a, b) => a - b);
  BOOKPOP.pages[point.id] = pages;
  BOOKPOP.resolving[point.id] = false;
  if (BOOKPOP.open && BOOKPOP.points[BOOKPOP.idx] &&
      String(BOOKPOP.points[BOOKPOP.idx].id) === String(point.id)) bookWindowPaint();
}

function bookEnsurePages(point){
  if (!point) return [];
  if (BOOKPOP.pages[point.id] !== undefined) return BOOKPOP.pages[point.id];
  const sync = bookPointPagesSync(point);
  if (sync.length){ BOOKPOP.pages[point.id] = sync; return sync; }
  BOOKPOP.pages[point.id] = [];
  if ((point.source_ids || []).length) bookResolvePointPages(point);
  return [];
}

function bookPageUrl(page, dpi){
  return '/api/teach-page?doc_id=' + encodeURIComponent(BOOKPOP.docId) +
         '&page=' + encodeURIComponent(page) + '&dpi=' + dpi;
}
function bookPageLabel(pages){
  if (!pages || !pages.length) return '';
  return pages.length > 1
    ? 'p.' + pages[0] + '–p.' + pages[pages.length - 1]
    : 'p.' + pages[0];
}

function bookWindowShellHtml(){
  return `<div class="mmkp-shell">
    <aside class="mmkp-side" id="bookkp-side"><div class="mms-empty">左栏目录加载中…</div></aside>
    <div class="mmkp-main">
      <div class="ph">
        <div class="src"><div class="loc" id="bookkp-loc"></div>
          <div class="hdg" id="bookkp-hdg"></div></div>
        <button class="mmkp-toggle" id="bookkp-treebtn" title="展开 / 收起左侧目录">☰ 目录</button>
        <button class="pclose" onclick="bookWindowClose()" title="关闭（Esc）">✕</button>
      </div>
      <div class="pbody" id="bookkp-body"></div>
      <div class="pf" id="bookkp-foot">
        <button class="ghost" id="bookkp-prev">‹ 上一知识点</button>
        <button class="ghost" id="bookkp-next">下一知识点 ›</button>
        <span class="pmeta" id="bookkp-status"></span>
        <span class="pmeta" id="bookkp-pagestat"></span>
        <span style="flex:1"></span>
        <button class="ghost" id="bookkp-close2">关闭</button>
      </div>
    </div></div>`;
}

function bookPointExcerpts(point){
  const srcs = Array.isArray(point.sources) ? point.sources.filter(s =>
    s && (s.text || s.excerpt || s.quote || s.content)) : [];
  if (srcs.length) return {kind: 'quotes', list: srcs};
  const ids = (point.source_ids || []).slice(0, 6);
  return {kind: 'chunks', list: ids};
}

function bookSlideHtml(point){
  const pages = BOOKPOP.pages[point.id] || [];
  if (!pages.length){
    const resolving = !!BOOKPOP.resolving[point.id];
    const ids = (point.source_ids || []).length;
    return `<div class="kpslide" id="bookkp-slide"><div class="small muted">教材原文</div>
      <div class="bookkp-nopages" id="bookkp-nopages">${resolving
        ? '正在从原文出处解析页码…'
        : (ids ? '这条知识点暂时解析不到教材页码（产物未记录 pages，chunk 出处也没有页码）。'
                 : '这条知识点没有可定位的教材页码（产物未记录 pages/sources）。')}
        <br><span class="small">页码与页图只用于对照教材；不影响上面的总结与复习。</span></div>
      ${bookExcerptsHtml(point)}</div>`;
  }
  const page = pages.indexOf(BOOKPOP.page) >= 0 ? BOOKPOP.page : pages[0];
  BOOKPOP.page = page;
  const url110 = bookPageUrl(page, 110);
  const url150 = bookPageUrl(page, 150);
  return `<div class="kpslide" id="bookkp-slide">
    <div class="small muted">教材原文 · doc#${esc(BOOKPOP.docId || '')} ·
      <span class="bookkp-pagelabel" id="bookkp-pagelabel">当前 p.${page}${
        pages.length > 1 ? '（范围 ' + esc(bookPageLabel(pages)) + '）' : ''}</span></div>
    <div class="kppages" id="bookkp-pages">${pages.map(p =>
      `<span class="kppage${p === page ? ' on' : ''}" data-page="${p}"
        title="看 p.${p} 的教材页图">p.${p}</span>`).join('')}</div>
    <div id="bookkp-figbox">
      <a class="bookkp-openfull" id="bookkp-openfull" href="${url150}" target="_blank"
         rel="noopener" title="点开原尺寸（dpi=150）">
        <img class="kpslideimg" id="bookkp-pageimg" src="${url110}"
             alt="教材 p.${page} 页图（点开原尺寸）"></a>
      <div class="bookkp-pageerr" id="bookkp-pageerr" hidden>这一页的教材图暂时读不到
        （可能教材 PDF 未入库、页号超出范围或渲染失败）。页码与下方原文摘录仍可参考。</div>
    </div>
    ${bookExcerptsHtml(point)}</div>`;
}

function bookExcerptsHtml(point){
  const ex = bookPointExcerpts(point);
  if (!ex.list.length) return '';
  if (ex.kind === 'quotes'){
    const items = ex.list.map((s, i) => {
      const txt = s.text || s.excerpt || s.quote || s.content || '';
      const pg = bookPageLabel(bookParsePages(s.ref || s.source_ref || s.pages || s.page || ''));
      const cid = s.chunk_id || s.source_id || s.id || (s.chunk_ids && s.chunk_ids[0]);
      return `<div class="bookkp-quote"><div class="small muted">摘录 ${i + 1}${pg ? ' · ' + esc(pg) : ''}</div>
        <div>${bookText(txt)}</div>${cid ? `<button class="ghost bookkp-chunk" data-chunk="${esc(cid)}">看上下文（chunk ${esc(cid)}）</button>` : ''}</div>`;
    }).join('');
    return `<details class="bookkp-excerpts"><summary>原文摘录（${ex.list.length} 条）</summary>${items}</details>`;
  }
  return `<details class="bookkp-excerpts"><summary>原文出处（${ex.list.length} 个原文块）</summary>
    <div class="small muted" style="line-height:1.8">老产物只记录了原文块 id：点一个块可看它附近的原文。</div>
    <div class="row" style="gap:6px;flex-wrap:wrap;margin-top:6px">${ex.list.map(id =>
      `<button class="ghost bookkp-chunk" data-chunk="${esc(id)}">chunk ${esc(id)}</button>`).join('')}</div>
  </details>`;
}

function bookWindowBodyHtml(point){
  const art = BOOKKP.artifact || {};
  const pts = (point.key_points || []).map(x => `<li>${bookText(x)}</li>`).join('');
  const questions = (point.questions || []).map(q => `<div class="book-question">
    <div class="book-question-text">${bookText(q.question)}</div><details><summary>查看答案</summary><div>${bookText(q.answer)}</div></details></div>`).join('');
  const terms = (art.terms || []).map(t => `<li><b>${esc(t.term || '')}</b>
    ${t.en && t.en !== t.term ? ' · ' + esc(t.en) : ''}<div>${bookText(t.definition || '')}</div></li>`).join('');
  return `<div class="small muted" style="margin-bottom:8px">
      ${esc(art.chapter_name || ('第 ' + BOOKPOP.chapter + ' 章'))}
      ${art.title ? ' · ' + esc(art.title) : ''}
      ${point.source_scope === 'segment' ? ' · 参考本段资料' : ''}</div>
    <div>${bookText(point.summary)}</div>
    ${pts ? `<ul class="lkppts">${pts}</ul>` : ''}
    ${point.memory_tip ? `<div><b>记忆提示：</b>${bookText(point.memory_tip)}</div>` : ''}
    ${point.pitfall ? `<div><b>易错点：</b>${bookText(point.pitfall)}</div>` : ''}
    <details class="book-practice"><summary>先回忆，再看答案</summary>${questions}
      <div class="row"><button class="ghost" data-book-review="again" data-point-id="${esc(point.id)}">还没记住</button>
      <button class="ghost" data-book-review="remembered" data-point-id="${esc(point.id)}">记住了</button></div></details>
    ${terms ? `<details class="book-practice"><summary>本章重点名词（${(art.terms || []).length}）</summary><ul>${terms}</ul></details>` : ''}
    <h3 class="bookkp-sec">教材原文与页码</h3>
    ${bookSlideHtml(point)}`;
}

function bookWindowPaint(){
  if (!BOOKPOP.open) return;
  const pop = evPopEl();
  const point = BOOKPOP.points[BOOKPOP.idx];
  if (!point) return;
  const art = BOOKKP.artifact || {};
  bookEnsurePages(point);
  const pages = BOOKPOP.pages[point.id] || [];
  if (pages.length && pages.indexOf(BOOKPOP.page) < 0) BOOKPOP.page = pages[0];
  const n = BOOKPOP.points.length;
  const body = document.getElementById('bookkp-body');
  const oldScroll = body ? body.scrollTop : 0;

  const loc = document.getElementById('bookkp-loc');
  if (loc) loc.innerHTML = `${mdInline(point.title)} <span class="badge">教材知识点</span>`;
  const hdg = document.getElementById('bookkp-hdg');
  if (hdg) hdg.textContent = `${art.chapter_name || ('第 ' + BOOKPOP.chapter + ' 章')}${
    art.title ? ' · ' + art.title : ''} · doc#${BOOKPOP.docId}`;

  const side = document.getElementById('bookkp-side');
  if (side){
    const oldSide = side.scrollTop;
    side.innerHTML = `<div class="mms-ttl">本章知识点 · ${n} 条</div>
      <ul class="mms-kids mms-root">${BOOKPOP.points.map((p, i) => {
        const ps = BOOKPOP.pages[p.id];
        const lab = ps === undefined ? '' : bookPageLabel(ps);
        return `<li><a href="#" class="mms-node mms-kp bookkp-dir${i === BOOKPOP.idx ? ' on' : ''}"
          data-bookkp-idx="${i}" title="${esc(p.title || '')}">${i + 1}. ${mdInline(p.title || p.id || '')}${
          lab ? `<span class="mms-pg">${esc(lab)}</span>` : ''}</a></li>`;
      }).join('')}</ul>`;
    side.scrollTop = oldSide;
  }

  if (body){
    body.innerHTML = bookWindowBodyHtml(point);
    body.scrollTop = oldScroll;
    body.querySelectorAll('[data-book-review]').forEach(b => {
      b.onclick = () => bookReview(b.dataset.pointId, b.dataset.bookReview === 'remembered');
    });
  }

  const status = document.getElementById('bookkp-status');
  if (status) status.textContent = `第 ${BOOKPOP.idx + 1} / ${n} 条`;
  const pstat = document.getElementById('bookkp-pagestat');
  if (pstat) pstat.textContent = pages.length ? bookPageLabel(pages) : '暂无页码';
  const prev = document.getElementById('bookkp-prev');
  if (prev){ prev.disabled = BOOKPOP.idx <= 0; prev.onclick = () => bookWindowStep(-1); }
  const next = document.getElementById('bookkp-next');
  if (next){ next.disabled = BOOKPOP.idx >= n - 1; next.onclick = () => bookWindowStep(1); }
  const close2 = document.getElementById('bookkp-close2');
  if (close2) close2.onclick = () => bookWindowClose();
  const treeBtn = document.getElementById('bookkp-treebtn');
  if (treeBtn) treeBtn.onclick = () => {
    BOOKPOP.sideOpen = !BOOKPOP.sideOpen;
    pop.classList.toggle('mm-tree-open', BOOKPOP.sideOpen);
    evPopPlace(null);
  };
  document.querySelectorAll('#bookkp-side .bookkp-dir').forEach(a => {
    a.onclick = (e) => {
      e.preventDefault();
      bookmarkClickDir(parseInt(a.dataset.bookkpIdx, 10));
    };
  });
  bindBookWindowSlide();
  evPopPlace(null);
}

function bookmarkClickDir(idx){
  if (!BOOKPOP.open || !(idx >= 0)) return;
  BOOKPOP.idx = idx; BOOKPOP.page = 0;
  bookWindowPaint();
}

function bookWindowStep(delta){
  if (!BOOKPOP.open) return;
  const i = BOOKPOP.idx + delta;
  if (i < 0 || i >= BOOKPOP.points.length) return;
  BOOKPOP.idx = i; BOOKPOP.page = 0;
  bookWindowPaint();
}

function bindBookWindowSlide(){
  const pop = evPopEl();
  pop.querySelectorAll('#bookkp-pages .kppage').forEach(chip => {
    chip.onclick = () => {
      BOOKPOP.page = parseInt(chip.dataset.page, 10) || 0;
      bookWindowPaint();
    };
  });
  pop.querySelectorAll('.bookkp-chunk').forEach(b => {
    b.onclick = () => openChunk(Number(b.dataset.chunk));
  });
  const img = document.getElementById('bookkp-pageimg');
  const err = document.getElementById('bookkp-pageerr');
  if (img){
    const fail = () => {
      if (err) err.hidden = false;
      img.style.display = 'none';
      evPopPlace(null);
    };
    img.onerror = fail;
    img.onload = () => evPopPlace(null);
    if (img.complete && img.naturalWidth === 0) fail();
  }
}

async function bookOpenWindow(pointId){
  const art = BOOKKP.artifact || {};
  const pts = art.points || [];
  if (!pts.length){ toast('这一章还没有知识点，先整理本章'); return; }
  let idx = pts.findIndex(p => String(p.id) === String(pointId));
  if (idx < 0) idx = 0;
  BOOKPOP.open = true;
  BOOKPOP.docId = Number(art.doc_id || BOOKKP.docId) || 0;
  BOOKPOP.chapter = Number(BOOKKP.chapter) || 0;
  BOOKPOP.points = pts;
  BOOKPOP.idx = idx;
  BOOKPOP.page = 0;
  BOOKPOP.pages = {};
  BOOKPOP.chunkPages = {};
  BOOKPOP.resolving = {};
  const pop = evPopEl();
  pop.dataset.kpPop = '1';
  pop.dataset.kp = '';
  pop.classList.add('mmkp-has-side');
  pop.classList.remove('mm-tree-open', 'mmkp-has-teach', 'mm-teach-open');
  BOOKPOP.sideOpen = false;
  MMSIDE.open = false; MMTEACH.open = false;
  evPopMount(null, bookWindowShellHtml());
  bookWindowPaint();
}
