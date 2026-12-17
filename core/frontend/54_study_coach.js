// Coach documents already carry explicit TeX. Keep OCR heuristics out of both
// the Markdown token pass and the text renderer (including titles and tables).
const COACH_MD = window.markdownit({html:false, breaks:true, linkify:false});
COACH_MD.use(texmath, {engine:window.katex, delimiters:['dollars','brackets']});
COACH_MD.renderer.rules.link_open = STUDY_MD.renderer.rules.link_open;
COACH_MD.renderer.rules.image = STUDY_MD.renderer.rules.image;

// texmath's single-dollar regexp skips a closing dollar after a TeX space
// and can consume the next formula. Stop at the first unescaped delimiter.
COACH_MD.inline.ruler.before('math_inline_double', 'coach_inline_math', (state, silent) => {
  const {src, pos, posMax} = state;
  const bracket = src.startsWith('\\[', pos);
  if (!bracket && src[pos] !== '$') return false;
  const open = bracket ? '\\[' : src[pos+1] === '$' ? '$$' : '$';
  const close = bracket ? '\\]' : open;
  const start = pos + open.length;
  for (let end = start; end < posMax; end++) {
    if (open === '$' && src[end] === '\n') break;
    if (src.startsWith(close, end) && end + close.length <= posMax) {
      const latex = src.slice(start, end);
      if (!latex.trim()) break;
      // An unmatched opener in prose must not steal a later "$V$".
      if (open === '$' && /\s$/.test(latex) && !latex.endsWith('\\ ') &&
          /^\$[^\s$][^$\n]*\$/.test(src.slice(end, posMax))) break;
      if (!silent) {
        const token = state.push(open === '$' ? 'math_inline' : 'math_inline_double', 'math', 0);
        token.content = latex;
        token.markup = open;
      }
      state.pos = end + close.length;
      return true;
    }
    if (src[end] === '\\' && src[end+1] !== '\n') end++;
  }
  // Consume just the unmatched marker, without falling through to texmath.
  if (!silent) state.pending += open;
  state.pos = start;
  return true;
});

function coachMathToken(tokens, index) {
  const token = tokens[index];
  const display = token.type !== 'math_inline';
  const escape = COACH_MD.utils.escapeHtml;
  const render = latex => window.katex.renderToString(latex, {
    displayMode:display, trust:false, strict:'ignore', throwOnError:true, maxExpand:1000
  });
  let result;
  try {
    result = render(token.content);
  } catch (error) {
    // Some old JSON outputs doubled every command backslash. Retry only
    // rejected inputs made entirely of doubled commands, never row breaks.
    const source = token.content;
    if (/\\\\[a-zA-Z]/.test(source) && !/\\\\(?:begin|end)\b/.test(source) &&
        !source.replace(/\\\\(?=[a-zA-Z])/g, '').includes('\\')) {
      try { result = render(source.replaceAll('\\\\', '\\')); } catch { /* show original below */ }
    }
  }
  if (!result) {
    // Keep a malformed formula local and readable. Never insert guessed TeX.
    const open = token.markup || token.tag;
    const close = open === '\\[' ? '\\]' : open === '\\(' ? '\\)' : open;
    result = '<code class="katex-error" title="公式格式有误，显示原文">' +
      escape(open + token.content + close) + '</code>';
  }
  if (!display) return '<eq>' + result + '</eq>';
  const numbered = token.type === 'math_block_eqno';
  return '<section' + (numbered ? ' class="eqno"' : '') + '><eqn>' + result + '</eqn>' +
    (numbered ? '<span>(' + escape(token.info) + ')</span>' : '') + '</section>';
}
for (const type of ['math_inline','math_inline_double','math_block','math_block_eqno']) {
  COACH_MD.renderer.rules[type] = coachMathToken;
}
function coachInline(text) { return COACH_MD.renderInline(String(text ?? '')); }
function coachMarkdown(text) {
  return '<div class="markdown-body">' + COACH_MD.render(String(text ?? '')) + '</div>';
}


const COACH_RESULTS = {lecture:'课件精讲', terms:'重点名词', exam:'考点聚焦', selftest:'章节自测'};
let COACH_PREFILL = '';
const COACH_MAP = {chapter:'', documentId:0};

async function coachGo(kind, chapter){
  const data = await api('/api/study-coach/options');
  const title = data.chapters.find(row=>row.key===chapter)?.label;
  const actions = {lecture:'精讲课件',questions:'摘取原题和答案',exam:'聚焦考点',selftest:'生成章节自测',terms:'整理重点名词'};
  COACH_PREFILL = title ? `请为${title}${actions[kind]}` : `我想${actions[kind]}。`;
  go('console');
}

function coachMapCard(){
  return `<div class="card" style="margin-top:14px">
    <h2>学习导图</h2>
    <div id="mm-box" data-coach-map></div>
  </div>`;
}

function mountCoachMapList(lectures){
  const box = $('#mm-box');
  const pendingDoc = MINDMAP.pendingDoc;
  MINDMAP.pendingDoc = 0;
  if (!lectures.length){
    COACH_MAP.documentId = 0;
    box.innerHTML = '<div class="empty">还没有课件精讲。可在操作台请主代理精讲课件。</div>';
    return;
  }
  box.innerHTML = `
    <div class="mm-doc-controls">
      <select id="mm-doc" aria-label="课件精讲" style="flex:1;min-width:260px">
        ${lectures.map(item=>`<option value="${esc(item.chapter)}">${esc(item.title)}</option>`).join('')}
      </select>
      <button type="button" class="ghost mm-tree-toggle" id="coach-map-toggle" aria-expanded="false">
        <span class="mm-tree-toggle-icon" aria-hidden="true">⌄</span><span>展开导图</span>
      </button>
    </div>
    <div id="coach-map-tree"></div>`;
  const selector = $('#mm-doc',box), tree = $('#coach-map-tree',box), toggle = $('#coach-map-toggle',box);
  selector.value = lectures.find(item=>item.document_id===pendingDoc)?.chapter
    || lectures.find(item=>item.chapter===COACH_MAP.chapter)?.chapter || lectures[0].chapter;
  selector.onchange = () => {
    const chapter = selector.value;
    const lecture = lectures.find(item=>item.chapter===chapter);
    COACH_MAP.chapter = chapter;
    COACH_MAP.documentId = lecture.document_id;
    return mountCoachMap(tree,toggle,lecture,()=>selector.value===chapter);
  };
  return selector.onchange();
}

async function mountCoachMap(tree,toggle,lecture,isSelected){
  const sync = () => {
    const branches = [...tree.querySelectorAll('details')];
    const open = branches.length ? branches.every(branch=>branch.open) : !tree.hidden;
    toggle.lastElementChild.textContent = open ? '收起导图' : '展开导图';
    toggle.setAttribute('aria-expanded', String(open));
  };
  tree.hidden = false;
  tree.innerHTML = '<div class="small muted">加载中…</div>';
  toggle.disabled = true;
  toggle.lastElementChild.textContent = '展开导图';
  toggle.setAttribute('aria-expanded','false');
  try {
    const {outputs} = await api('/api/study-coach/library?' + new URLSearchParams({chapter:lecture.chapter}));
    if (!tree.isConnected || !isSelected()) return;
    const sections = (outputs.find(item=>item.kind==='lecture')?.sections || [])
      .filter(section=>!['terms','exam'].includes(section.section_kind));
    if (!sections.length){
      tree.innerHTML = '<div class="empty">这一章还没有精讲正文。</div>';
      return;
    }
    const indices = sections.map((_,i)=>i);
    tree.innerHTML = `<div class="coach-course-tree"><ul>${coachLectureToc(sections,indices,lecture.title)}</ul></div>`;
    tree.querySelectorAll('[data-coach-section]').forEach(button=>button.onclick=()=>{
      const section = sections[Number(button.dataset.coachSection)];
      openCoachReader(lecture.chapter,'lecture',section.point_id).catch(error=>toast(error.message));
    });
    const branches = [...tree.querySelectorAll('details')];
    if (!branches.length) tree.hidden = true;
    branches.forEach(branch=>branch.addEventListener('toggle',sync));
    toggle.onclick = () => {
      if (branches.length){
        const next = !branches.every(branch=>branch.open);
        branches.forEach(branch=>branch.open = next);
      } else tree.hidden = !tree.hidden;
      sync();
    };
    toggle.disabled = false;
    sync();
  } catch(error){
    if (tree.isConnected && isSelected()) tree.textContent = '精讲读取失败：' + error.message;
  }
}

let coachTermsChoice = '';
let coachTermsOpen = false;
async function mountCoachTerms(){
  const selector = $('#term-doc'), button = $('#term-unfold'), box = $('#term-box');
  const subject = SUBJ.cur;
  const current = () => box.isConnected && SUBJ.cur === subject;
  selector.disabled = button.disabled = true;
  try {
    const {chapters} = await api('/api/study-coach/terms');
    if (!current()) return;
    if (!chapters.length){
      box.innerHTML = '<div class="empty">还没有名词解释。可在操作台请主代理整理指定章节的重点名词。</div>';
      return;
    }
    selector.innerHTML = chapters.map(chapter=>`<option value="${esc(chapter.key)}">${esc(chapter.title)} · ${chapter.count} 组</option>`).join('');
    if (chapters.some(chapter=>chapter.key===coachTermsChoice)) selector.value = coachTermsChoice;
    selector.disabled = false;
    let request = 0;
    const show = async () => {
      const key = selector.value, version = ++request;
      coachTermsChoice = key;
      button.disabled = false;
      button.textContent = coachTermsOpen ? '收起' : '展开';
      button.setAttribute('aria-expanded',String(coachTermsOpen));
      const chapter = chapters.find(item=>item.key===key);
      box.innerHTML = coachTermsOpen ? '<div class="small muted">加载中…</div>'
        : `<div class="small muted">共 ${chapter.count} 组名词解释</div>`;
      if (!coachTermsOpen) return;
      try {
        const {sections} = await api('/api/study-coach/terms?' + new URLSearchParams({chapter:key}));
        if (!current() || version !== request) return;
        box.innerHTML = sections.map(section=>`<div class="coach-side-item">
          <strong>${coachInline(section.title)}</strong>${coachLessonText(section)}
          ${section.refs?.length ? `<div class="coach-refs">${coachSourceMarkup(section.refs)}</div>` : ''}</div>`).join('');
        bindCoachSources(box);
        coachLinkTextbookPages(box,key);
      } catch(error){
        if (current() && version === request) box.textContent = '读取名词解释失败：' + error.message;
      }
    };
    selector.onchange = show;
    button.onclick = () => { coachTermsOpen = !coachTermsOpen; show(); };
    await show();
  } catch(error){
    if (current()) box.textContent = '读取名词解释失败：' + error.message;
  }
}

function coachLibraryCard(review=false){
  return `<div class="card" id="coach-library" data-coach-review="${review}" hidden></div>`;
}

async function mountCoachLibrary(){
  const host = $('#coach-library');
  if (!host) return;
  try {
    const {enabled, outputs} = await api('/api/study-coach/library');
    if (!host.isConnected || !enabled) return;
    const review = host.dataset.coachReview === 'true';
    const rows = review ? outputs.filter(item=>item.kind==='selftest') : outputs.filter(item=>item.kind==='lecture');
    host.hidden = false;
    if (!review){
      $('#coach-legacy-kp')?.setAttribute('hidden','');
      $('#term-kp-filter')?.setAttribute('hidden','');
    }
    host.innerHTML = `<h2>${review ? '章节自测' : '章节精讲'}</h2>
      ${rows.length ? '<ul class="coach-output-list">' + rows.map((item,index)=>`<li><button class="ghost" data-coach-output="${index}">
        ${esc(item.title)}</button></li>`).join('')+'</ul>' : '<p class="small muted">可在操作台直接用自然语言生成。</p>'}
      <button class="ghost" data-coach-new>打开操作台</button>`;
    $('[data-coach-new]',host).onclick=()=>coachGo(review?'selftest':'lecture');
    host.querySelectorAll('[data-coach-output]').forEach(button=>button.onclick=()=>{
      const item=rows[Number(button.dataset.coachOutput)];
      openCoachReader(item.chapter,item.kind).catch(error=>toast(error.message));
    });
  } catch (error){ if (host.isConnected) toast(error.message); }
}

function coachSourceMarkup(refs, showPages=false){
  return (refs || []).map(ref=>{
    const from = Number(ref.start), to = Number(ref.end);
    const label = ref.label || (ref.kind==='pdf' ? 'PDF 第 ' : '位置 ') + from + (to>from?'–'+to:'');
    const chunk = ref.chunk_ids?.[0];
    if (chunk) return `<button type="button" class="text-btn" data-coach-chunk="${Number(chunk)}">${esc(ref.name+' · '+label)}</button>`;
    if (['pdf','pptx'].includes(ref.kind) && ref.file && typeof ref.version==='string'){
      const link = page => coachPageUrl(ref, page);
      const caption = `<a href="${esc(link(from))}" target="_blank" rel="noopener">${esc(ref.name+' · '+label)}</a>`;
      if (showPages) return Array.from({length:to-from+1},(_,i)=>`<figure class="qb-source-crop">
        <img loading="lazy" src="${esc(link(from+i))}" alt="${esc(ref.name)} 第 ${from+i} 页">
        <figcaption>${ref.figure_kind==='table'?'原表 · ':ref.figure_kind==='image'?'原图 · ':''}${esc(ref.name)} · 第 ${from+i} 页</figcaption></figure>`).join('');
      return caption;
    }
    return `<span class="small muted">${esc(ref.name+' · '+label)}</span>`;
  }).join(' ');
}

function coachPageUrl(ref, page, preview=false){
  return '/api/study-coach/page?' + new URLSearchParams({subject:SUBJ.cur, file:ref.file, page, version:ref.version,
    ...(ref.crop ? {crop:JSON.stringify(ref.crop)} : {}), ...(preview ? {preview:'1'} : {})});
}

function bindCoachSources(host){
  host.querySelectorAll('[data-coach-chunk]').forEach(button=>button.onclick=()=>
    openChunk(Number(button.dataset.coachChunk)).catch(error=>toast(error.message)));
}

let coachReaderRequest = 0;

async function openCoachReader(chapter,kind,start=0,documentId=0,exact=false){
  const request = ++coachReaderRequest;
  const subject = SUBJ.cur, view = CURRENT;
  const data = await api('/api/study-coach/library?' + new URLSearchParams(documentId ? {doc_id:documentId} : {chapter}));
  if (request !== coachReaderRequest || subject !== SUBJ.cur || view !== CURRENT) return;
  const output = data.outputs.find(item=>item.kind===kind);
  if (!output) return toast('本章还没有这类成果。');
  const sections=[...output.sections];
  if(kind==='lecture'){
    for(const supplement of data.outputs.filter(item=>['terms','exam'].includes(item.kind))){
      if(!sections.some(section=>section.section_kind===supplement.kind))
        sections.push(...supplement.sections.map(section=>({...section,section_kind:supplement.kind})));
    }
    if (exact && !sections.some(section=>section.point_id===start))
      return toast('这条出处对应的讲义节已更新，请重新提问获取新的引用。');
    return mountCoachLecture(output, sections, start);
  }
  if (!sections.length) return toast('本章还没有可以阅读的内容。');
  evPopClose();
  const popup = evPopEl();
  popup.dataset.kpPop = '1';
  evPopMount(null,`<div class="coach-reader"><div class="ph row"><h2>${coachInline(output.title)}</h2>
    <button class="ghost" id="coach-close-reader">关闭</button></div>
    <div class="coach-reader-layout pbody"><aside><nav aria-label="章节目录" id="coach-toc"></nav></aside>
    <article id="coach-reading"></article></div></div>`);
  $('#coach-close-reader').onclick=evPopClose;
  const article = $('#coach-reading'), toc=$('#coach-toc');
  const groups = {children:new Map(), nodes:[]};
  sections.forEach((section,index)=>{
    let group=groups;
    for (const label of section.outline || (section.section_kind ? [COACH_RESULTS[section.section_kind]] : [])){
      if(!group.children.has(label)) group.children.set(label,{children:new Map(),nodes:[]});
      group=group.children.get(label);
    }
    group.nodes.push(index);
  });
  const paintToc = group=>group.nodes.map(index=>`<button type="button" class="ghost" data-coach-section="${index}">${coachInline(sections[index].title)}</button>`).join('')+
    [...group.children].map(([label,child])=>`<details open><summary>${coachInline(label)}</summary>${paintToc(child)}</details>`).join('');
  toc.innerHTML=paintToc(groups);
  const drafts = new Map(), revealed=new Set();
  const pageConvention=coachTextbookPageConvention(sections);
  function paint(index){
    const section = sections[index];
    toc.querySelectorAll('[data-coach-section]').forEach(button=>
      button.setAttribute('aria-current',Number(button.dataset.coachSection)===index?'true':'false'));
    article.innerHTML=`<h3>${coachInline(section.title)}</h3>
      ${coachLessonText(section)}
      ${kind==='selftest' ? `<label>你的答案 <textarea id="coach-attempt" rows="4"></textarea></label>
        <button type="button" class="ghost" id="coach-reveal">对照参考答案</button>
        <div id="coach-solution" ${revealed.has(index)?'':'hidden'}>${coachMarkdown(section.answer)}</div>` : ''}
      <div class="coach-refs" aria-label="引用来源">${coachSourceMarkup(section.refs)}</div>`;
    bindCoachSources(article);
    coachLinkTextbookPages(article,output.chapter,pageConvention);
    article.scrollTop=0;
    if(kind==='selftest'){
      const input=$('#coach-attempt',article), reveal=$('#coach-reveal',article);
      input.value=drafts.get(index)||'';
      reveal.disabled=!input.value.trim();
      input.oninput=()=>{drafts.set(index,input.value);reveal.disabled=!input.value.trim();};
      reveal.onclick=()=>{revealed.add(index);$('#coach-solution',article).hidden=false;};
    }
  }
  toc.querySelectorAll('[data-coach-section]').forEach(button=>button.onclick=()=>paint(Number(button.dataset.coachSection)));
  const initial = typeof start === 'string' ? sections.findIndex(section=>section.point_id === start) : start;
  if (exact && initial < 0) { evPopClose(); return toast('这条出处对应的讲义节已更新。'); }
  paint(sections[initial] ? initial : 0);
}

function coachOutline(section, title){
  const path = (Array.isArray(section.outline) ? section.outline : []).map(label=>String(label).trim()).filter(Boolean);
  const chapter = label => label.normalize('NFKC').replace(/^第\s*[\d一二三四五六七八九十百]+\s*章\s*/, '')
    .split(/[（(·]/)[0].replace(/\s+[A-Za-z].*$/, '').replace(/\s+/g, '');
  if (path[0] && /^第\s*[\d一二三四五六七八九十百]+\s*章/.test(path[0]) && chapter(path[0]) === chapter(title))
    path.shift();
  if (path[0] && /跨章/.test(path[0]) && !path[0].startsWith('跨章习题：')) path.unshift('跨章习题');
  if (path[0]?.startsWith('跨章习题：')) path.splice(0, 1, '跨章习题', path[0].slice('跨章习题：'.length));
  if (!path.length){
    const header = /^(第[一二三四五六七八九十百\d]+节)\s*[｜|：:]/.exec(section.title);
    if (header) path.push(header[1]);
  }
  return path.filter((label,i)=>label !== section.title && label !== path[i-1]);
}

function coachLectureToc(sections, indices, title){
  const root = {children:[]};
  const decks = new Map();
  for (const index of indices){
    const slide = sections[index].slide;
    if (slide?.file) decks.set(slide.file, slide.name || slide.file);
  }
  const groups = new Map();
  for (const index of indices){
    let branch = root;
    const section = sections[index];
    const file = section.slide?.file || section.scope;
    if (decks.size > 1 && decks.has(file)){
      if (!groups.has(file)){
        const group = {file, label:decks.get(file), children:[]};
        groups.set(file,group);
        root.children.push(group);
      }
      branch = groups.get(file);
    }
    for (const label of coachOutline(sections[index], title)){
      const last = branch.children.at(-1);
      if (last?.label === label){ branch = last; continue; }
      const child = {label, children:[]};
      branch.children.push(child);
      branch = child;
    }
    branch.children.push({index});
  }
  const render = nodes => nodes.map(node => {
    if (node.children){
      if (!node.file && node.children.length === 1 && !node.children[0].children) return render(node.children);
      return `<li><details><summary class="mms-node">${node.file ? esc(node.label) : coachInline(node.label)}</summary>
        <ul class="mms-kids">${render(node.children)}</ul></details></li>`;
    }
    const section = sections[node.index];
    const title = section.title.replace(/\s*[（(](?:课件)?原页\s*\d+[）)]\s*$/, '');
    return `<li><button type="button" class="mms-node mms-kp" data-coach-section="${node.index}">${coachInline(title)}${section.slide
      ? `<span class="mms-pg">第 ${esc(section.slide.start)} 页</span>` : ''}</button></li>`;
  }).join('');
  return render(root.children);
}

// Organize rendered blocks only. Keep source Markdown, math, tables and links intact.
function coachFocusLesson(host,section){
  if (!section.slide || section.section_kind && section.section_kind !== 'lecture') return;
  const md=host.querySelector('.coach-text > .markdown-body');
  if (!md || md.querySelector(':scope > .coach-extra')) return;
  const blocks=[...md.children];
  const divider=blocks.findIndex(el=>el.matches('h2') && el.textContent.trim()==='补充');
  const extra=document.createElement('details');
  extra.className='kpmore coach-extra';
  const summary=document.createElement('summary');
  extra.append(summary);
  if (divider>0 && divider<blocks.length-1){
    summary.textContent='补充讲解';
    extra.append(...blocks.slice(divider+1));
    blocks[divider].replaceWith(extra);
    return;
  }
  // Older handouts have no divider. Promote only explicitly labelled reasoning
  // in recognized templates, leaving unfamiliar layouts in their original order.
  const intro=blocks[0]?.querySelector(':scope > strong:first-child')?.textContent || '';
  summary.textContent='其余讲解与课件摘录';
  if (/^这一页要解决什么/.test(intro) && blocks[1]?.matches('ul')){
    const list=blocks[1], items=[...list.children];
    const why=items.filter(li=>/^(?:追问.{0,5}为什么|逐条.{0,4}为什|逐条理解为何|为什么|为何|因果链|一句话机制|机制|原理|分类逻辑|关键联系|与.{1,10}(?:的联系|对比|衔接)|读图结论)/.test(li.textContent.trim()));
    if (!why.length || why.length===items.length) return;
    const lead=document.createElement('ul');
    const limits=items.filter(li=>/^(?:成立条件|适用条件|使用条件|适用边界|前提|例外|限制条件|.{0,6}提醒[（(].*可疑)/.test(li.textContent.trim()));
    lead.append(...why,...limits);
    extra.append(...blocks);
    if (list.children.length===0) list.remove();
    md.append(lead,extra);
  } else if (/^(考试结论|本页要点)/.test(intro)){
    const headers=blocks.map((el,i)=>({i,label:el.matches('p') ?
      el.querySelector(':scope > strong:first-child')?.textContent || '' : ''}))
      .filter(h=>/^(?:[一二三四五六七八九十\d]+[.、．]|教材对应)/.test(h.label));
    const key=headers.find(h=>/为什么|因果|机制|判别|操作流程|术语对比|把.{1,6}讲透|对比表|分类对照|怎样|如何/.test(h.label)
      && !/怎样背|如何记|自测|记忆抓手|口诀/.test(h.label));
    if (!key || !key.i) return;
    const end=headers.find(h=>h.i>key.i && !/成立条件|适用条件|适用边界|使用条件|限制条件|例外/.test(h.label))?.i ?? blocks.length;
    const lead=blocks.slice(key.i,end);
    if (lead.length===1 && lead[0].children.length===1 && lead[0].textContent.trim()===key.label) return;
    extra.append(...blocks);
    md.append(...lead,extra);
  }
}

function coachLecturePages(section){
  if (section.section_kind === 'memory') return [];
  if (section.slide) return [section.slide];
  const pages = new Map();
  for (const ref of section.refs || []){
    if (!['pdf','pptx'].includes(ref.kind) || !ref.file) continue;
    const start = Number(ref.start), end = Number(ref.end ?? start);
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 || end < start) continue;
    for (let page = start; page <= Math.min(end, start+15); page++){
      pages.set(`${ref.file}:${page}`,{...ref,start:page,end:page});
    }
  }
  return [...pages.values()];
}

function mountCoachLecture(output, sections, start){
  const restoring = UI_PERSIST.restoring;
  const pageConvention=coachTextbookPageConvention(sections);
  if (!restoring) evPopClose();
  const popup = evPopEl();
  popup.dataset.kpPop = '1';
  popup.classList.add('mmkp-has-side', 'mmkp-has-teach', 'coach-kp-popup');
  const indices = sections.flatMap((section,i)=>['terms','exam'].includes(section.section_kind) ? [] : [i]);
  const examIndices = sections.flatMap((section,i)=>section.section_kind === 'exam' ? [i] : []);
  const wanted = typeof start === 'string' ? sections.findIndex(section=>section.point_id === start) : start;
  if (typeof start === 'string' && wanted < 0) toast('这条笔记对应的知识点已更新，已打开原章节。');
  let index = indices.includes(wanted) ? wanted : (indices[0] ?? -1);
  const selectedPages = new Map();
  let showSlide = true;
  let readingExam = false;
  let lectureScroll = 0;
  const chosen = sections[wanted]?.section_kind;
  if (chosen === 'terms' || (!indices.length && !examIndices.length)) popup.classList.add('mm-teach-open');
  evPopMount(null, `<div class="mmkp-shell">
    <aside class="mmkp-side" id="coach-toc"><nav aria-label="章节目录">
      <div class="mms-ttl">章节目录</div>
      ${indices.length ? `<ul class="mms-kids mms-root">${coachLectureToc(sections,indices,output.title)}</ul>`
                       : '<p class="mms-empty">本章还没有精讲正文。</p>'}
    </nav></aside>
    <div class="mmkp-main">
      <div class="ph"><div class="src"><div class="loc" id="coach-point-title"></div>
        <div class="hdg">${coachInline(output.title)}</div></div>
        <button class="mmkp-toggle" id="coach-treebtn" aria-expanded="false">目录</button>
        <button type="button" class="ghost" id="coach-exam-btn" aria-controls="mmkp-body">考点聚焦</button>
        <button class="mmkp-teachbtn" id="coach-sidebtn" aria-expanded="false" aria-controls="coach-supplements">名词解释</button>
        <button class="pclose" id="coach-close-reader" aria-label="关闭知识点窗口">✕</button>
      </div>
      <div class="pbody" id="mmkp-body"></div>
      <footer class="pf" id="coach-lecture-footer">
        <div class="coach-kp-nav"><button type="button" class="ghost" id="coach-slide-back" hidden></button>
          <button class="ghost" id="mmkp-prev">‹ 上一知识点</button>
          <button class="ghost" id="mmkp-next">下一知识点 ›</button><span class="pmeta" id="coach-order"></span></div>
        <div class="coach-kp-actions">
          <button class="ghost" id="mmkp-note">记入笔记</button>
          <button class="ghost" id="mmkp-notes">查看笔记</button>
          <button class="ghost" id="mmkp-links-btn">知识联系</button>
          <button class="ghost" id="mmkp-search">检索此主题</button>
          <button class="ghost" id="coach-export-point">导出知识点</button>
        </div>
      </footer>
    </div>
    <aside class="mmkp-teach" id="coach-supplements" aria-label="名词解释">
      <div class="mteach-h"><b>名词解释</b>
        <button class="mteach-x" id="coach-side-close" aria-label="收起右侧栏">✕</button></div>
      <div id="coach-side-body"></div>
    </aside></div>`);
  const get = selector => $(selector,popup);
  const body = get('#mmkp-body'), tree = get('#coach-toc'), sideBody = get('#coach-side-body');
  const treeBtn = get('#coach-treebtn'), sideBtn = get('#coach-sidebtn'), examBtn = get('#coach-exam-btn');
  const byFile = coachSlideIndex(sections);
  const trail = [];
  const back = get('#coach-slide-back');
  function jump(target,button){
    const slide=get('#coach-point-slide');
    trail.push({pos:index,top:body.scrollTop,open:slide?.open ?? showSlide,
      expanded:!!body.querySelector('.coach-extra[open]'),
      anchor:[...body.querySelectorAll('[data-slide-page]')].indexOf(button),
      offset:button.getBoundingClientRect().top-body.getBoundingClientRect().top});
    showSlide=true;
    showSide('mm-tree-open',false);
    paint(target);
    back.focus({preventScroll:true});
  }
  back.onclick=()=>{
    const previous=trail.pop();
    if (!previous) return;
    showSlide=previous.open;
    paint(previous.pos);
    const extra=body.querySelector('.coach-extra');
    if (extra && previous.expanded) extra.open=true;
    const anchor=body.querySelectorAll('[data-slide-page]')[previous.anchor];
    anchor?.closest('.coach-slide-group')?.querySelector('button[aria-expanded="false"]')?.click();
    const restore=()=>{
      if (anchor?.isConnected){
        body.scrollTop+=anchor.getBoundingClientRect().top-body.getBoundingClientRect().top-previous.offset;
      } else body.scrollTop=previous.top;
    };
    restore();
    anchor?.focus({preventScroll:true});
    // 课件图片可能在正文之后才解码，按原链接的可视位置重新对齐一次。
    const image=get('#coach-slide-preview img');
    if (image && !image.complete){
      const top=body.scrollTop;
      const align=()=>{
        if (image.isConnected && Math.abs(body.scrollTop-top)<2) restore();
      };
      image.addEventListener('load',align,{once:true});
      image.addEventListener('error',align,{once:true});
    }
  };
  function showSide(name, open){
    popup.classList.toggle(name, open);
    treeBtn.setAttribute('aria-expanded', String(popup.classList.contains('mm-tree-open')));
    sideBtn.setAttribute('aria-expanded', String(popup.classList.contains('mm-teach-open')));
  }
  function paintSide(focus=-1){
    const selected = sections.flatMap((section,i)=>section.section_kind==='terms' ? [{section,i}] : []);
    sideBody.innerHTML = selected.length ? selected.map(({section,i})=>`<details class="coach-side-item" ${focus===i?'open':''}>
      <summary>${coachInline(section.title)}</summary><div>${coachLessonText(section)}
      ${section.refs?.length ? `<div class="coach-refs">${coachSourceMarkup(section.refs)}</div>` : ''}</div></details>`).join('')
      : '<p class="small muted">本章还没有名词解释。</p>';
    bindCoachSources(sideBody);
    coachLinkTextbookPages(sideBody,output.chapter,pageConvention);
    if (focus >= 0) $('details[open]',sideBody)?.scrollIntoView({block:'nearest'});
  }
  function notePanel(action, point){
    action(point);
    const panel = body.querySelector('#mmkp-noteedit:not([hidden]), #mmkp-notelist:not([hidden])');
    panel?.scrollIntoView({block:'nearest'});
  }
  function paint(pos, exam=false){
    readingExam = exam;
    if (!exam) index = pos;
    const section = sections[pos];
    const seq = indices.indexOf(pos);
    get('#mmkp-prev').disabled = seq <= 0;
    get('#mmkp-next').disabled = seq < 0 || seq >= indices.length-1;
    get('#coach-order').textContent = seq >= 0 ? `${seq+1} / ${indices.length}` : '';
    get('#coach-point-title').innerHTML = exam ? '考点聚焦' : coachInline(section?.title || '本章精讲');
    const previous=sections[trail.at(-1)?.pos];
    back.hidden=!previous;
    back.textContent=previous?.slide ? `↩ 返回第 ${previous.slide.start} 页` : '↩ 返回记忆清单';
    get('#coach-lecture-footer').hidden = exam || !section;
    examBtn.textContent = exam ? '返回精讲' : '考点聚焦';
    popup.dataset.kp = section?.point_id || '';
    MMPOP.anchor = null;
    MMPOP.docId = output.document_id;
    tree.querySelectorAll('[data-coach-section]').forEach(btn=>{
      const current = Number(btn.dataset.coachSection) === pos;
      btn.classList.toggle('on',current);
      if (current) btn.setAttribute('aria-current','true');
      else btn.removeAttribute('aria-current');
      if (current){
        for(let branch=btn.parentElement;branch && tree.contains(branch);branch=branch.parentElement){
          if (branch.tagName === 'DETAILS') branch.open = true;
        }
        btn.scrollIntoView({block:'nearest'});
      }
    });
    uiRememberPopup({type:'coach', chapter:output.chapter, kind:'lecture', point:section?.point_id || pos});
    if (exam){
      body.innerHTML = examIndices.length ? `<article id="coach-exam-reading">${examIndices.map(i=>{
        const item = sections[i];
        return `<div class="coach-exam-section" id="coach-exam-section-${i}">
          <h3>${coachInline(item.title)}</h3>
          ${coachLessonText(item)}
          ${item.refs?.length ? `<div class="coach-refs" aria-label="引用来源">${coachSourceMarkup(item.refs)}</div>` : ''}
        </div>`;
      }).join('')}</article>` : '<p class="small muted">本章还没有考点聚焦。</p>';
      body.scrollTop = 0;
      if (pos !== examIndices[0]){
        get('#coach-exam-section-' + pos)?.scrollIntoView({block:'start'});
      }
      bindCoachSources(body);
      coachLinkTextbookPages(body,output.chapter,pageConvention);
      return;
    }
    if (!section){
      body.innerHTML = '<p class="small muted">本章还没有精讲正文。</p>';
      return;
    }
    const refs = section.refs || [];
    const pages = coachLecturePages(section);
    let source = pages[selectedPages.get(pos) ?? 0];
    const point = {kp_id:section.point_id, doc_id:output.document_id, name:section.title,
      pages_label:source ? `${source.name} · 第 ${source.start} 页` : output.title};
    body.innerHTML = `
      ${source ? `<details id="coach-point-slide" class="kpslide" ${showSlide?'open':''}>
        <summary id="coach-page-label">原页 · ${esc(source.name)} · 第 ${esc(source.start)} 页</summary>
        ${pages.length > 1 ? `<label class="coach-page-select">原页 <select id="coach-page-select">${pages.map((ref,i)=>
          `<option value="${i}" ${ref===source?'selected':''}>${esc(ref.name)} · 第 ${esc(ref.start)} 页</option>`).join('')}</select></label>` : ''}
        <div class="coach-slide-preview" id="coach-slide-preview"></div></details>` : ''}
      ${coachLessonText(section)}
      ${refs.length ? `<details class="kpmore"><summary>引用来源</summary><div class="coach-refs">${coachSourceMarkup(refs)}</div></details>` : ''}
      <div id="mmkp-links" hidden></div><div id="mmkp-noteedit" hidden></div><div id="mmkp-notelist" hidden></div>`;
    bindCoachSources(body);
    const file=section.slide?.file || section.scope;
    coachFocusLesson(body,section);
    coachLinkSlides(body.querySelector('.coach-text'),section,sections,byFile.get(file),jump);
    coachLinkTextbookPages(body,output.chapter,pageConvention);
    body.scrollTop=0;
    get('#mmkp-links-btn').textContent = '知识联系';
    get('#mmkp-note').onclick = ()=>notePanel(mmNoteEdit,point);
    get('#mmkp-notes').onclick = ()=>notePanel(mmNoteList,point);
    get('#mmkp-links-btn').onclick = ()=>mmLinksToggle(point);
    get('#mmkp-search').onclick = ()=>{evPopClose();doSearch(section.title).catch(error=>toast(error.message));};
    get('#coach-export-point').onclick = ()=>coachExportPoint(section,output,point.pages_label);
    const slide = get('#coach-point-slide');
    if (slide){
      const preview = get('#coach-slide-preview');
      if (showSlide) coachShowSlide(source, preview);
      slide.ontoggle = ()=>{
        if (!slide.isConnected) return;
        showSlide = slide.open;
        if (showSlide) coachShowSlide(source, preview);
      };
      const picker = get('#coach-page-select');
      if (picker) picker.onchange = ()=>{
        selectedPages.set(pos, Number(picker.value));
        source = pages[Number(picker.value)];
        point.pages_label = `${source.name} · 第 ${source.start} 页`;
        get('#coach-page-label').textContent = '原页 · ' + point.pages_label;
        preview.replaceChildren();
        coachShowSlide(source, preview);
      };
    }
  }
  tree.onclick = event=>{
    const btn = event.target.closest('[data-coach-section]');
    if (!btn) return;
    showSide('mm-tree-open',false);
    paint(Number(btn.dataset.coachSection));
  };
  get('#mmkp-prev').onclick = ()=>paint(indices[indices.indexOf(index)-1]);
  get('#mmkp-next').onclick = ()=>paint(indices[indices.indexOf(index)+1]);
  get('#coach-close-reader').onclick = evPopClose;
  treeBtn.onclick=()=>{
    const open = !popup.classList.contains('mm-tree-open');
    if (open) showSide('mm-teach-open',false);
    showSide('mm-tree-open',open);
  };
  sideBtn.onclick=()=>{
    const open = !popup.classList.contains('mm-teach-open');
    if (open) showSide('mm-tree-open',false);
    showSide('mm-teach-open',open);
  };
  get('#coach-side-close').onclick=()=>showSide('mm-teach-open',false);
  examBtn.onclick=()=>{
    showSide('mm-tree-open',false);
    showSide('mm-teach-open',false);
    if (readingExam){
      paint(index);
      body.scrollTop = lectureScroll;
    } else {
      lectureScroll = body.scrollTop;
      paint(examIndices[0] ?? -1, true);
    }
  };
  showSide('mm-teach-open',popup.classList.contains('mm-teach-open'));
  if (chosen === 'exam' || (index < 0 && examIndices.length && chosen !== 'terms')){
    paint(chosen === 'exam' ? wanted : examIndices[0], true);
  } else {
    paint(index);
  }
  paintSide(chosen === 'terms' ? wanted : -1);
  mmKpScrollGuard(popup);
}

function coachShowSlide(ref, host){
  if (!host || host.childElementCount) return;
  const original = coachPageUrl(ref,ref.start);
  const preview = coachPageUrl(ref,ref.start,true);
  host.innerHTML = `<p class="small muted" role="status">正在加载原页…</p>
    <a href="${esc(original)}" target="_blank" rel="noopener" title="查看原尺寸">
      <img class="kpslideimg" decoding="async" fetchpriority="high" alt="${esc(ref.name)} 第 ${esc(ref.start)} 页"></a>`;
  const img = $('img',host), message = $('[role=status]',host);
  img.onload = ()=>{message.hidden=true;};
  img.onerror = ()=>{
    img.classList.add('coach-image-error');
    message.textContent='这页预览暂时读不到。';
    const link = $('a',host);
    link.classList.add('text-btn');
    link.textContent='查看原图';
  };
  img.src = preview;
}

function coachExportPoint(section, output, source){
  const refs = (section.refs || []).map(ref=>`- ${ref.name} · ${ref.label || `第 ${ref.start} 页`}`);
  const markdown = `# ${section.title}\n\n${output.title}\n\n${section.body}\n\n## 出处\n\n- ${source}\n${refs.join('\n')}\n`;
  const url = URL.createObjectURL(new Blob([markdown],{type:'text/markdown;charset=utf-8'}));
  const a = document.createElement('a');
  a.href=url;
  a.download=(section.title.replace(/[<>:"/\\|?*]/g,'-').slice(0,100) || '知识点') + '.md';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
