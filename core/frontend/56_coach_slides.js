// 课件内的跳转只认同一份原件中的页码。教材、试卷的编号不参与匹配。
function coachSlideIndex(sections){
  const byFile = new Map();
  sections.forEach(({slide},index)=>{
    const page = Number(slide?.start);
    if (!slide?.file || !Number.isInteger(page) || page<1) return;
    if (!byFile.has(slide.file)) byFile.set(slide.file,new Map());
    const pages = byFile.get(slide.file);
    if (!pages.has(page)) pages.set(page,index);
  });
  return byFile;
}

function coachSlideMatches(text, before, from, pages){
  const found = [];
  const pattern = /(?:第\s*)?\d{1,5}(?:(?:\s*页)?\s*[、,，和及至到–—~～-]\s*(?:第\s*)?\d{1,5})*\s*页|(?:上|下|前|后)一?页|(?:课件|幻灯片|PPTX?)\s*(?:P\.?|页码?|#)\s*\d{1,5}(?![\d.])/gi;
  for (const m of text.matchAll(pattern)){
    const label=m[0], prefix=(before+text.slice(0,m.index)).split(/[。！？；;\n]/).at(-1);
    const named=[...prefix.matchAll(/教材|课本|原书|印刷|书页|纸质|PDF|试卷|习题集|考试资料|课件|幻灯片|PPTX?/gi)].at(-1)?.[0];
    if (/(?:共|总计|合计|连续|全书|全章)\s*$/.test(prefix)) continue;
    if (named && !/(?:后面|前面|前文|下文|上文)\s*$/.test(prefix) && !/^(课件|幻灯片|PPTX?)$/i.test(named) && !/^(课件|幻灯片|PPTX?)/i.test(label)) continue;
    if (/^\d/.test(label) && !/(?:第|课件|幻灯片|PPTX?|见|看|回到|参照|对照|原页)\s*$/i.test(prefix)) continue;
    if (/(?:另|其他|上|下)一?份课件\s*$/.test(prefix) || /第\s*\d+\s*章\s*$/.test(prefix)) continue;
    const nums=(label.match(/\d+/g)||[]).map(Number);
    if (!nums.length && from) nums.push(from+(/^[上前]/.test(label)?-1:1));
    if (nums.length===2 && /[至到–—~～-]/.test(label)){
      const [a,b]=nums;
      if (a>b || b-a>pages.size) continue;
      nums.splice(0,2,...Array.from({length:b-a+1},(_,i)=>a+i));
    }
    const targets=[...new Set(nums)].filter(page=>page!==from && pages.has(page));
    if (targets.length && nums.every(page=>pages.has(page))) found.push({at:m.index,label,targets});
  }
  return found;
}

function coachLinkSlides(content,section,sections,pages,jump){
  if (!pages?.size || !content) return;
  const from=Number(section.slide?.start || 0);
  function link(page,label,related=false){
    const button=document.createElement('button');
    button.type='button';
    button.className='coach-slide-link'+(related?' coach-related':'');
    button.dataset.slidePage=page;
    button.textContent=label;
    button.title=(related?'相关精讲':'查看课件')+' · 第 '+page+' 页 · '+sections[pages.get(page)].title;
    button.setAttribute('aria-label',button.title);
    button.onclick=()=>jump(pages.get(page),button);
    return button;
  }
  const walker=document.createTreeWalker(content,NodeFilter.SHOW_TEXT);
  const nodes=[];
  while(walker.nextNode()){
    const node=walker.currentNode;
    if (!node.parentElement.closest('a,button,code,pre,.katex,.katex-error,math,script,style')) nodes.push(node);
  }
  for (const node of nodes){
    if (!/页|课件|PPT|幻灯片/i.test(node.data)) continue;
    const block=node.parentElement.closest('p,li,td,th,h1,h2,h3,h4,h5,h6') || content;
    const range=document.createRange();
    range.setStart(block,0);
    range.setEnd(node,0);
    const matches=coachSlideMatches(node.data,range.toString(),from,pages);
    if (!matches.length) continue;
    let offset=0;
    const out=[];
    for (const {at,label,targets} of matches){
      out.push(node.data.slice(offset,at));
      if (targets.length===1) out.push(link(targets[0],label));
      else {
        const group=document.createElement('span');
        group.className='coach-slide-group';
        const toggle=document.createElement('button');
        toggle.type='button';
        toggle.className='coach-slide-link';
        toggle.textContent=label+' ▾';
        toggle.setAttribute('aria-expanded','false');
        const list=document.createElement('span');
        list.hidden=true;
        list.append(...targets.map(n=>link(n,'第 '+n+' 页')));
        toggle.onclick=()=>{
          list.hidden=!list.hidden;
          toggle.setAttribute('aria-expanded',String(!list.hidden));
        };
        group.append(toggle,list);
        out.push(group);
      }
      offset=at+label.length;
    }
    node.replaceWith(...out,node.data.slice(offset));
  }
  if (section.section_kind==='memory') coachRelatedSlides(content,sections,pages,link);
}

// 旧清单没有逐条来源。用本课件标题、公式和连续原文定位，明显不唯一时留空。
function coachRelatedSlides(content,sections,pages,link){
  const clean=s=>String(s||'').toLowerCase().replace(/\\(?:mathrm|text|left|right|mathbf|displaystyle)\b/g,'')
    .replace(/\\dfrac/g,'\\frac').replace(/[\s{}$*_]/g,'');
  const records=[...pages].map(([page,i])=>{
    const s=sections[i];
    const title=clean(s.title);
    const topic=title.split(/[：:（(]/)[0].replace(/^[一二三四五六七八九十]+、/,'');
    const formulas=new Set([...String(s.body||'').matchAll(/\$+([^$]+)\$+/g)].map(m=>clean(m[1])));
    return {page,title,topic,formulas,body:clean(s.body||'')};
  });
  // 按页建立短语倒排索引，避免每条清单反复扫描所有精讲。
  const phrases=new Map();
  for (const record of records){
    for (const run of record.body.match(/[\u3400-\u9fff]{4,}/g)||[]){
      for (let i=0;i+4<=run.length;i++){
        const term=run.slice(i,i+4);
        if (!phrases.has(term)) phrases.set(term,new Set());
        const hits=phrases.get(term);
        if (hits.size<4) hits.add(record);
      }
    }
  }
  function plain(el){
    const tmp=el.cloneNode(true);
    tmp.querySelectorAll('button,a,code,pre').forEach(n=>n.remove());
    tmp.querySelectorAll('.katex').forEach(n=>n.replaceWith(' '+(n.querySelector('annotation')?.textContent||'')+' '));
    return clean(tmp.textContent);
  }
  for(const el of content.querySelectorAll('tbody tr,li,p,h2,h3,h4')){
    if (el.closest('blockquote,pre') || el.querySelector('.coach-slide-link,li,table') ||
        (el.tagName==='P' && el.closest('li,td,th'))) continue;
    const row=el.tagName==='TR';
    const text=plain(el);
    const key=(row?plain(el.cells[0]):text.split(/[：:，。？?（(]/)[0]).replace(/^[a-z\d一二三四五六七八九十]+[.、]/,'');
    const score=new Map();
    // 一个小结可能归纳了连续几页以「一、二、三…」区分的同类内容。
    const series=records.filter(r=>r.topic.length>=4 && /[一二三四五六七八九十]$/.test(r.topic) &&
        key.includes(r.topic.slice(0,-1)));
    const host=row?el.cells[0]:el;
    if (series.length>1 && series.length<=6 && new Set(series.map(r=>r.topic.slice(0,-1))).size===1){
      for(const {page} of series) host.append(' ',link(page,'相关 · 第 '+page+' 页',true));
      continue;
    }
    function credit(matches,weight){
      if (!matches.length || matches.length>3) return;
      for(const {page} of matches) score.set(page,(score.get(page)||0)+weight/matches.length);
    }
    const term=key.replace(/[a-z\\0-9/]+$/,'') || key;
    if (row){
      // 对照表的行名常常只有“单位”“微分式”等，列标题合起来才描述真正的主题。
      const columns=Array.from(el.closest('table')?.tHead?.rows[0]?.cells||[],plain)
        .filter(s=>s.length>=2 && s.length<=12);
      const topics=records.filter(r=>columns.filter(c=>r.title.includes(c)).length>=2);
      if (topics.length===1) credit(topics,20);
    }
    if (term.length>=3 && term.length<=18){
      credit(records.filter(r=>r.title.includes(term)),12);
      credit(records.filter(r=>r.topic===term || r.topic.startsWith(term) || r.topic.endsWith(term)),18);
    }
    const direct=records.filter(r=>r.topic.length>=3 && key.startsWith(r.topic));
    if (direct.length===1) credit(direct,18);
    for (const token of new Set(key.match(/[a-z]{3,}/g)||[])){
      if (!/^(frac|times|cdot|quad|begin|end|ln|log)$/.test(token)) credit(records.filter(r=>r.title.includes(token)),7);
    }
    if (key.length>=4 && key.length<=14){
      const parts=new Set(key.match(/[\u3400-\u9fff]{2}/g)||[]);
      if (parts.size>1) credit(records.filter(r=>[...parts].every(p=>r.title.includes(p))),12);
    }
    const grams=new Set();
    for (const run of text.match(/[\u3400-\u9fff]{4,}/g)||[]){
      for(let i=0;i+4<=run.length;i++) grams.add(run.slice(i,i+4));
    }
    for (const term of grams){
      credit(records.filter(r=>r.title.includes(term)),4);
      credit([...(phrases.get(term)||[])],1);
    }
    const equations=new Set([...el.querySelectorAll('.katex annotation')].map(m=>clean(m.textContent))
      .filter(tex=>tex.length>=4 && /[=<>]/.test(tex)));
    for (const tex of equations){
      credit(records.filter(r=>r.formulas.has(tex)),(tex.length>=9?14:8)/Math.max(1,Math.sqrt(equations.size)));
    }
    const [[page,best]=[],[,second=0]=[]]=[...score].sort((a,b)=>b[1]-a[1]);
    if (best>=7 && best>=second*1.4 && (!row || equations.size<2 || best>=10)){
      host.append(' ',link(page,'相关 · 第 '+page+' 页',true));
    }
  }
}
