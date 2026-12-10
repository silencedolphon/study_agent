function reviewPracticeMarkup(){
  return `<section class="card rvp-card" aria-labelledby="rvp-title" hidden>
    <h2 id="rvp-title">题库练习</h2>
    <div class="rvp-filters" hidden>
      <label>题型 <select data-rvp-type></select></label>
      <label hidden>考点 <select data-rvp-tag></select></label>
    </div>
    <p class="rvt-muted" data-rvp-status role="status"></p>
    <button type="button" class="ghost" data-rvp-retry hidden>重新读取</button>
    <div data-rvp-question></div>
    <div class="rvp-pages" aria-label="题目切换" hidden>
      <button type="button" class="ghost" data-rvp-prev>上一题</button>
      <button type="button" class="ghost" data-rvp-next>下一题</button>
    </div>
  </section>`;
}

function reviewPracticeChoices(item){
  const group = item.coach_group;
  const structured = Object.keys(item.option_pieces || {});
  const options = item.options || [];
  const groupOptions = group?.options || [];
  const matchesGroup = groupOptions.length === options.length && groupOptions.every((text,i)=>text===options[i]);
  const groupKeys = groupOptions.length ? questionBankTextOptionEntries(groupOptions,group.keys || []).map(row=>row.key) :
    (group?.keys || []).flatMap(key=>/^[A-Z]+$/.test(key) ? [...key] : [key]);
  const individual = structured.length || matchesGroup ? structured : questionBankTextOptionEntries(options).map(row=>row.key);
  return [...new Set([...groupKeys,...individual].filter(Boolean))];
}

function reviewPracticeFields(item, draft){
  const keys = item.practice_kind==='judgment' ? ['正确','错误'] : reviewPracticeChoices(item);
  if (keys.length){
    const multi = !['single','judgment'].includes(item.practice_kind);
    const answered = Array.isArray(draft.value) ? draft.value : [];
    return `<fieldset class="rvp-choices"><legend>${multi ? '选择答案（可多选）' : '选择答案'}</legend><div>
      ${keys.map(key=>`<label><input type="${multi?'checkbox':'radio'}" name="rvp-answer" value="${esc(key)}"
        ${answered.includes(key)?'checked':''}><span>${esc(key)}</span></label>`).join('')}
    </div></fieldset>`;
  }
  const value = esc(typeof draft.value==='string' ? draft.value : '');
  return `<label class="rvp-text">你的答案
    ${item.practice_kind==='blank' ? `<input name="rvp-answer" type="text" maxlength="8000" autocomplete="off" value="${value}">` :
      `<textarea name="rvp-answer" rows="3" maxlength="8000">${value}</textarea>`}
  </label>`;
}

function mountReviewPractice(card, subject, current){
  const filters = $('.rvp-filters',card), typeSelect = $('[data-rvp-type]',card), tagSelect = $('[data-rvp-tag]',card);
  const questionHost = $('[data-rvp-question]',card), status = $('[data-rvp-status]',card);
  const pages = $('.rvp-pages',card), prev = $('[data-rvp-prev]',card), next = $('[data-rvp-next]',card);
  const retry = $('[data-rvp-retry]',card), drafts = new Map();
  let course='', offset=0, request=0;

  function paintQuestion(item, typeLabel){
    const courseDrafts = drafts.get(course);
    if (!courseDrafts.has(item.id)) courseDrafts.set(item.id,{value:'',checked:false,mark:''});
    const draft = courseDrafts.get(item.id);
    const answer = questionBankAnswerMarkup(item);
    const tag = item.exam_tag?.status==='done' ? item.exam_tag.tag : '';
    const refTitle = answer?.label || '';
    questionHost.innerHTML = `<article class="rvp-question">
      <p class="rvp-metadata">${[typeLabel,item.chapter_name,tag].filter(Boolean).map(esc).join(' · ')}
        ${item.incomplete ? '<span class="badge warn">原题待核对</span>' : ''}</p>
      ${questionBankPromptMarkup(item)}${questionBankOptionMarkup(item)}
      <div class="rvp-response">${reviewPracticeFields(item,draft)}</div>
      <div class="rvp-actions">
        <button type="button" class="act" data-rvp-check>${answer ? '核对答案' : '记录作答'}</button>
        <span class="rvt-muted" data-rvp-feedback role="status" tabindex="-1"></span>
      </div>
      ${answer ? `<div class="rvp-answer" data-rvp-answer hidden><h3 tabindex="-1">${esc(refTitle)}</h3>${answer.body}
        <div class="rvp-marks" role="group" aria-label="自评结果">
          <button type="button" class="ghost" data-rvp-mark="correct">答对了</button>
          <button type="button" class="ghost" data-rvp-mark="retry">需要再练</button>
        </div></div>` : ''}
      <p class="rvp-origins rvt-muted"><button type="button" class="text-btn" data-qb-source="${Number(item.doc_id)}">来源 · ${esc(item.title)}</button>
        ${(item.refs || []).map(ref=>`<button type="button" class="text-btn" data-qb-chunk="${Number(ref.chunk_id)}">${esc(ref.ref || '查看出处')}</button>`).join(' ')}
        ${coachSourceMarkup(item.coach_refs)}</p>
    </article>`;
    bindQuestionBankSources(questionHost);
    const response = $('.rvp-response',questionHost), check = $('[data-rvp-check]',questionHost);
    const feedback = $('[data-rvp-feedback]',questionHost), reference = $('[data-rvp-answer]',questionHost);
    const marks = [...questionHost.querySelectorAll('[data-rvp-mark]')];
    const text = response.querySelector('textarea,input[type="text"]');
    function paintResponse(){
      const values = typeof draft.value==='string' ? draft.value.trim() : draft.value.length;
      check.disabled = !values || draft.checked;
      feedback.textContent = draft.checked ?
        (answer ? ({correct:'已标记答对',retry:'已标记需要再练'})[draft.mark] || '请核对后自评' : '已记录作答 · 暂无可核对的答案') :
        (answer ? '' : '暂无可核对的答案');
      if (reference) reference.hidden = !draft.checked;
      marks.forEach(mark=>mark.setAttribute('aria-pressed',String(mark.dataset.rvpMark===draft.mark)));
    }
    function updateDraft(){
      draft.value = text ? text.value : [...response.querySelectorAll('input:checked')].map(input=>input.value);
      draft.checked=false;
      draft.mark='';
      paintResponse();
    }
    response.addEventListener(text ? 'input' : 'change',updateDraft);
    check.onclick=()=>{
      draft.checked=true;
      paintResponse();
      (reference ? $('h3',reference) : feedback).focus();
    };
    marks.forEach(mark=>mark.onclick=()=>{
      draft.mark = draft.mark===mark.dataset.rvpMark ? '' : mark.dataset.rvpMark;
      paintResponse();
    });
    paintResponse();
  }

  async function load(focusQuestion=false){
    const version=++request;
    if (!course) return;
    const type=typeSelect.value, tag=tagSelect.value;
    status.classList.remove('rvt-error');
    status.textContent='正在读取练习题…';
    questionHost.replaceChildren();
    prev.disabled=next.disabled=true;
    retry.hidden=true;
    try {
      const data=await reviewTestRequest('practice',subject,{course,offset,question_type:type,tag});
      if (version!==request || !current()) return;
      offset=data.offset;
      const types=data.question_types, tags=data.exam_distribution.labels;
      typeSelect.replaceChildren(new Option('全部题型',''),...types.map(row=>new Option(`${row.label} · ${row.count}`,row.key)));
      tagSelect.replaceChildren(new Option('全部考点',''),...tags.map(row=>new Option(`${row.tag} · ${row.count}`,row.tag)));
      typeSelect.value=type;
      if (tag && !tags.some(row=>row.tag===tag)){
        offset=0;
        return load(focusQuestion);
      }
      tagSelect.value=tag;
      tagSelect.parentElement.hidden=!tags.length;
      filters.hidden=!data.exam_distribution.total;
      const count=data.filtered_count;
      pages.hidden=count<=1;
      prev.disabled=offset<=0;
      next.disabled=offset+1>=count;
      status.textContent=count ? `第 ${offset+1} / ${count} 题` :
        data.exam_distribution.total ? '当前筛选范围内没有题目。' : '这份课件及关联章节暂无题目，可在资料的题库中摘取或归章。';
      const item=data.items[0];
      if (!item) return;
      paintQuestion(item, types.find(row=>row.key===item.question_type)?.label);
      if (focusQuestion){
        const article=$('.rvp-question',questionHost);
        article.tabIndex=-1;
        article.focus();
      }
    } catch (error){
      if (version!==request || !current()) return;
      status.classList.add('rvt-error');
      status.textContent=error.message;
      pages.hidden=true;
      retry.hidden=false;
    }
  }

  prev.onclick=()=>{ offset--; void load(true); };
  next.onclick=()=>{ offset++; void load(true); };
  typeSelect.onchange=tagSelect.onchange=()=>{ offset=0; void load(); };
  retry.onclick=()=>load();
  return selected=>{
    course=selected;
    offset=0;
    typeSelect.replaceChildren();
    tagSelect.replaceChildren();
    filters.hidden=pages.hidden=true;
    card.hidden=!course;
    if (course && !drafts.has(course)) drafts.set(course,new Map());
    void load();
  };
}
