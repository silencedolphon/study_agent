// Link only page references in the rendered reading view. Exported Markdown stays portable.
function coachTextbookPageMatches(text, before='', hasBookRef=false){
  const page = /(?<tag>(?:教材|课本|原书)\s*(?:第|页(?:码)?)?|(?:印刷|纸质)页(?:码)?|书页(?:码)?|PDF\s*(?:物理页(?:码)?|页码|第|pp?\.?)?|pp?\.|第)\s*[:：]?\s*(?<start>\d{1,5})(?:\s*(?:[-–—−~～至到]|\bto\b)\s*(?:pp?\.\s*)?(?<end>\d{1,5}))?\s*(?<unit>页)?/gi;
  const source = /教材|课本|原书|课件|幻灯片|PPTX?|试卷|习题集|考试资料/gi;
  const isBook = label=>/^(教材|课本|原书)$/.test(label);
  const matches = [];
  for(const m of text.matchAll(page)){
    const {tag,start,end,unit} = m.groups;
    const first = Number(start), last = Number(end || start);
    if(!first || last<first || last-first>=50 || (tag==='第' && !unit)) continue;
    if((/^p/i.test(tag) && !/^pdf/i.test(tag)) && /[A-Za-z0-9]/.test(text[m.index-1] || '')) continue;
    const clause = (before+text.slice(0,m.index)).split(/[。！？；;\n]/u).at(-1);
    const named = [...clause.matchAll(source)].at(-1)?.[0];
    const printed = /^(印刷|纸质|书页)/.test(tag);
    const direct = /^(教材|课本|原书)/.test(tag);
    const pdf = /^PDF/i.test(tag);
    const scoped = named ? isBook(named) : (printed || (hasBookRef && tag!=='第'));
    if(!direct && !scoped) continue;
    if(direct && !unit && !tag.includes('页')) continue;
    const numbering = pdf ? 'pdf' : /^pp?\.$/i.test(tag) || tag==='第' ? 'auto' : 'printed';
    const label = m[0].trimEnd();
    matches.push({at:m.index,label,start:first,end:last,numbering});
    if(!unit){
      const remainder = text.slice(m.index+label.length);
      const at=m.index+label.length;
      for(const entry of remainder.match(/^\s*(?:、\s*\d{1,5})+/)?.[0].matchAll(/、\s*(\d{1,5})/g) || []){
        const value=Number(entry[1]);
        if(value) matches.push({at:at+entry.index+entry[0].lastIndexOf(entry[1]),label:entry[1],start:value,end:value,numbering});
      }
    }
  }
  return matches;
}

function coachLessonText(section){
  const book = section.refs?.filter(ref=>ref.source==='book' || ref.source==='book_original') || [];
  const ranges = book.flatMap(ref=>Array.from(String(ref.label || '').matchAll(/p\.\s*(\d+)(?:\s*[-–—]\s*(\d+))?/gi),
    ([,start,end])=>start+':'+(end || start)));
  return `<div class="coach-text"${book.length?` data-coach-book="${esc(ranges.join(','))}"`:''}>${coachMarkdown(section.body)}</div>`;
}

function coachTextbookPageConvention(sections){
  return sections.some(({body})=>/所有教材页码[^。\n]{0,20}(?:均为|统一用|均指)[^。\n]{0,30}PDF\s*(?:物理)?页码/i.test(body)) ? 'pdf' : '';
}

function coachLinkTextbookPages(host,chapter,convention=''){
  const docId = Number(/^([1-9]\d*):\d+$/.exec(chapter || '')?.[1]);
  if(!docId) return;
  for(const content of host.querySelectorAll('.coach-text')){
    const nodes = [];
    const walk = document.createTreeWalker(content,NodeFilter.SHOW_TEXT);
    while(walk.nextNode()) nodes.push(walk.currentNode);
    for(const node of nodes){
      if(node.parentElement.closest('a, button, pre, code, .katex, .katex-error')) continue;
      const block = node.parentElement.closest('p, li, th, td, h1, h2, h3, h4, h5, h6') || content;
      const preceding = document.createRange();
      preceding.setStart(block,0);
      preceding.setEnd(node,0);
      const citations = coachTextbookPageMatches(node.data,preceding.toString(),content.hasAttribute('data-coach-book'));
      if(!citations.length) continue;
      const children = [];
      let offset=0;
      for(const item of citations){
        const button=document.createElement('button');
        button.type='button';
        button.className='coach-book-page-link';
        button.textContent=item.label;
        button.setAttribute('aria-label','查看教材原页 '+item.label);
        const citation = item.numbering==='auto' && convention ? {...item,numbering:convention} : item;
        button.addEventListener('click',()=>coachTextbookPopup(button,docId,citation,content.dataset.coachBook || ''));
        children.push(node.data.slice(offset,item.at),button);
        offset=item.at+item.label.length;
      }
      node.replaceWith(...children,node.data.slice(offset));
    }
  }
}

function coachTextbookPageChoice(candidates,ranges){
  if(candidates.length===2 && candidates[0].pages.every((row,i)=>row.page===candidates[1].pages[i]?.page)) return candidates[0];
  const overlap = candidates.filter(({pages})=>pages.some(({page})=>
    ranges.split(',').some(range=>{
      const [lo,hi]=range.split(':').map(Number);
      return page>=lo && page<=hi;
    })
  ));
  return overlap.length===1 ? overlap[0] : null;
}

async function coachTextbookPopup(button,docId,citation,ranges){
  const dialog = document.createElement('dialog');
  dialog.className='coach-textbook-dialog';
  dialog.setAttribute('aria-labelledby','coach-textbook-title');
  dialog.innerHTML=`<div class="coach-book-head">
    <div><h2 id="coach-textbook-title">教材原页</h2><p class="small muted" data-book-title></p></div>
    <button type="button" class="ghost" data-book-close>关闭</button>
  </div><div class="coach-book-toolbar" hidden>
    <button type="button" class="ghost" data-book-prev>‹ 上一页</button>
    <span data-book-page aria-live="polite"></span>
    <button type="button" class="ghost" data-book-next>下一页 ›</button>
  </div><div class="coach-book-body"><p role="status">正在查找教材原页…</p></div>`;
  (button.closest('.evpop') || document.body).append(dialog);
  const get = s=>$(s,dialog);
  const body = get('.coach-book-body'), prev=get('[data-book-prev]'), next=get('[data-book-next]');
  get('[data-book-close]').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>dialog.remove());
  dialog.addEventListener('keydown',event=>{ if(event.key==='Escape') event.stopPropagation(); });
  dialog.showModal();
  try{
    const subject=SUBJ.cur;
    const resolve=async numbering=>{
      const query=new URLSearchParams({subject,doc_id:docId,start:citation.start,end:citation.end,numbering});
      return {...await api('/api/study-coach/textbook-pages?'+query),numbering};
    };
    const candidates=citation.numbering==='auto'
      ? (await Promise.allSettled(['printed','pdf'].map(resolve))).flatMap(row=>row.status==='fulfilled'?[row.value]:[])
      : [await resolve(citation.numbering)];
    if(!dialog.open) return;
    if(!candidates.length) throw new Error('没有可定位的教材页。');
    const selected=citation.numbering==='auto' ? coachTextbookPageChoice(candidates,ranges) : candidates[0];
    const openPages=({title,pages,numbering})=>{
      get('[data-book-title]').textContent=title;
      get('.coach-book-toolbar').hidden=false;
      const isPrinted=numbering==='printed';
      let current=0;
      function paint(index){
        current=index;
        const {label,page,url}=pages[index];
        const display=isPrinted?`印刷页 ${label} · PDF 第 ${page} 页`:`PDF 第 ${page} 页`;
        get('[data-book-page]').textContent=display;
        prev.hidden=next.hidden=pages.length===1;
        prev.disabled=index===0;
        next.disabled=index===pages.length-1;
        const status=document.createElement('p'), image=document.createElement('img');
        status.setAttribute('role','status');
        status.textContent='正在加载原页…';
        image.alt=title+' · '+display;
        image.decoding='async';
        image.hidden=true;
        image.onload=()=>{status.hidden=true;image.hidden=false;};
        image.onerror=()=>{status.textContent='教材原页暂时无法加载。';};
        body.replaceChildren(status,image);
        body.scrollTop=0;
        image.src=url;
      }
      prev.onclick=()=>paint(current-1);
      next.onclick=()=>paint(current+1);
      paint(0);
    };
    if(selected) return openPages(selected);
    body.innerHTML='<p>这条引用没有标明页码口径，请选择要对照的页。</p>';
    const options=document.createElement('div');
    options.className='coach-book-choices row';
    for(const candidate of candidates){
      const choose=document.createElement('button');
      choose.type='button';
      choose.className='ghost';
      choose.textContent=candidate.numbering==='printed'?'按教材印刷页':'按 PDF 物理页';
      choose.onclick=()=>openPages(candidate);
      options.append(choose);
    }
    body.append(options);
  }catch(error){
    if(dialog.open) get('[role=status]').textContent=error.message;
  }
}
