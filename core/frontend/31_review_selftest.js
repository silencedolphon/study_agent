function reviewTestStorage(key, value){
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch (_) {}
}

function reviewTestDraftPrefix(subject, course){
  return 'study-review-course-draft:'+encodeURIComponent(subject)+':'+encodeURIComponent(course)+':';
}

function legacyReviewTestDraftKey(subject, id){
  return 'study-review-draft:'+subject+':'+id;
}

function reviewTestLocalDraftIds(subject, course){
  const prefix=reviewTestDraftPrefix(subject,course);
  const ids=[];
  try {
    for (let i=0; i<localStorage.length; i++){
      const key=localStorage.key(i);
      if (key?.startsWith(prefix)) ids.push(key.slice(prefix.length));
    }
  } catch (_) {}
  return ids;
}

function clearReviewTestDrafts(subject, course, ids){
  const prefix=reviewTestDraftPrefix(subject,course);
  for (const id of ids){
    reviewTestStorage(prefix+id,null);
    reviewTestStorage(legacyReviewTestDraftKey(subject,id),null);
  }
}

function reviewTestRequest(action, subject, data={}, write=false){
  const path = '/api/review-selftest/' + action;
  return write ? api(path, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({subject,...data})
  }) : api(path+'?'+new URLSearchParams({subject,...data}));
}

function reviewTestTime(seconds, compact=false){
  const date = new Date(Number(seconds)*1000);
  return date.toLocaleString('zh-CN', compact
    ? {month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}
    : {year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
}

function reviewTestScore(value){
  return Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
}

function reviewTestPointList(points, {brief=false}={}){
  if (!points.length) return '<p class="rvt-muted">本次未发现需要加强的知识点。</p>';
  const visible = brief ? points.slice(0,3) : points;
  return `<ul class="rvt-point-list">${visible.map(point=>`<li>
    <button type="button" class="text-btn rvt-point-link" data-rvt-point="${esc(point.point_id)}"
      data-chapter="${esc(point.chapter)}" data-document-id="${esc(point.document_id)}">${esc(point.title)}</button>
    ${!brief && point.note ? `<p>${esc(point.note)}</p>` : ''}
  </li>`).join('')}</ul>${brief && points.length > visible.length
    ? `<p class="rvt-muted">另有 ${points.length-visible.length} 项</p>` : ''}`;
}

function reviewTestQuestionInput(question, index, value){
  const row = document.createElement('li');
  const marker = 'RVTANSWERPLACEHOLDER';
  row.innerHTML = mdToHtml(String(question.prompt).replace('____',marker));
  const field = document.createElement('input');
  field.type = 'text';
  field.name = question.id;
  field.autocomplete = 'off';
  field.maxLength = 1000;
  field.value = typeof value === 'string' ? value : '';
  field.className = 'rvt-blank';
  field.setAttribute('aria-label', `第 ${index+1} 题的答案`);
  const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()){
    const node = walker.currentNode, offset = node.data.indexOf(marker);
    if (offset < 0 || node.parentElement.closest('.katex')) continue;
    node.replaceWith(node.data.slice(0,offset),field,node.data.slice(offset+marker.length));
    return row;
  }
  row.append(field);
  return row;
}

function reviewTestResult(test){
  const marks = new Map((test.marks || []).map(mark=>[mark.question_id,mark]));
  const points = new Map((test.weak_points || []).map(point=>[point.point_id,point]));
  return `<div class="rvt-result-score">${reviewTestScore(test.score)}<span>%</span></div>
    <p class="rvt-muted">完成于 ${esc(reviewTestTime(test.completed_at))}</p>
    <p class="rvt-error" data-rvt-link-error role="status"></p>
    <h3>逐题批改</h3>
    <ol class="rvt-result-details">${test.questions.map(question=>{
      const mark = marks.get(question.id);
      const point = mark?.correct === false ? points.get(question.point_id) : null;
      const status = mark ? (mark.correct ? '正确' : '错误') : '暂无批改';
      return `<li>
        <div class="rvt-result-prompt">${mdToHtml(question.prompt.replace('____','＿＿＿＿'))}</div>
        <dl class="rvt-result-answers">
          <div><dt>你的答案</dt><dd>${esc(test.answers?.[question.id] || '未作答')}</dd></div>
          <div><dt>正确答案</dt><dd>${mark?.answer ? mdToHtml(mark.answer) : '暂无参考答案'}</dd></div>
          <div><dt>批改</dt><dd><strong class="${mark?.correct === false ? 'rvt-wrong' : 'rvt-correct'}">${status}</strong>
            ${mark?.note ? `<p class="rvt-muted">${esc(mark.note)}</p>` : ''}</dd></div>
        </dl>
        ${point ? `<button type="button" class="text-btn rvt-point-link" data-rvt-point="${esc(point.point_id)}"
          data-chapter="${esc(point.chapter)}" data-document-id="${esc(point.document_id)}">复习知识点 · ${esc(point.title)}</button>` : ''}
      </li>`;
    }).join('')}</ol>`;
}

function reviewTestTrendSvg(records){
  const positions = records.length === 1 ? [168] : records.length === 2 ? [28,308] : [28,168,308];
  const points = records.map((row,i)=>[positions[i],112-reviewTestScore(row.score)*.94]);
  const path = points.map(([x,y])=>x+','+y).join(' ');
  const last = points.at(-1);
  return `<svg viewBox="0 0 336 126" class="rvt-trend" role="img" aria-label="${esc(records.map(row=>
    reviewTestTime(row.completed_at,true)+' '+reviewTestScore(row.score)+'%').join('、'))}">
    <g class="rvt-chart-grid"><path d="M28 18H308 M28 65H308 M28 112H308" /></g>
    <g class="rvt-chart-scale"><text x="0" y="21">100</text><text x="6" y="69">50</text><text x="12" y="116">0</text></g>
    ${points.length>1 ? `<path class="rvt-chart-fill" d="M${points[0][0]} 112 L${path.replaceAll(' ',' L')} L${last[0]} 112 Z" />
      <polyline class="rvt-chart-line" points="${path}" />` : ''}
    ${points.map(([x,y],i)=>`<circle class="rvt-chart-dot" cx="${x}" cy="${y}" r="${i===points.length-1 ? 5 : 4}" />`).join('')}
  </svg>`;
}

function mountReviewTestHistory(card, openAttempt){
  let records=[], end=0, drag=null, suppressDragClick=false;
  const axis = $('[data-rvt-axis]',card), trend = $('[data-rvt-trend]',card);
  const prev = $('[data-rvt-prev]',card), next = $('[data-rvt-next]',card);
  function paint(){
    const visible = records.slice(Math.max(0,end-3),end);
    prev.disabled = end <= 3;
    next.disabled = end >= records.length;
    prev.hidden = next.hidden = records.length <= 3;
    card.classList.toggle('rvt-can-drag',records.length>3);
    axis.innerHTML = visible.length ? `<div class="rvt-axis-marks" style="--rvt-points:${visible.length}">
      ${visible.map(row=>`<div class="rvt-stamp" data-rvt-stamp>
        <button class="rvt-stamp-btn" type="button" data-rvt-attempt="${esc(row.id)}" aria-haspopup="dialog"
          aria-label="查看 ${esc(reviewTestTime(row.completed_at))} 的自测答卷，${reviewTestScore(row.score)}%">
          <span class="rvt-tick"></span><b>${reviewTestScore(row.score)}%</b>
          <time datetime="${new Date(Number(row.completed_at)*1000).toISOString()}">${esc(reviewTestTime(row.completed_at,true))}</time>
        </button>
        <div class="rvt-time-tip">
          <b>${esc(reviewTestTime(row.completed_at))}</b>
          ${row.weak_points?.length ? '<span class="rvt-tip-label">需要加强</span>' : ''}
          ${reviewTestPointList(row.weak_points || [],{brief:true})}
        </div>
      </div>`).join('')}</div>` : '<p class="rvt-history-empty">完成自测后，这里会记录每次结果。</p>';
    trend.innerHTML = visible.length ? reviewTestTrendSvg(visible) : '<p class="rvt-history-empty">首次自测完成后出现趋势。</p>';
    $('[data-rvt-range]',card).textContent = records.length > 3
      ? `第 ${end-visible.length+1}–${end} 次 · 共 ${records.length} 次` : (records.length ? `共 ${records.length} 次` : '');
    $('[data-rvt-drag-hint]',card).hidden = records.length <= 3;
  }
  function step(delta){
    const target = Math.max(Math.min(3,records.length),Math.min(records.length,end+delta));
    if (target === end) return;
    end=target;
    paint();
  }
  function finishDrag(){
    if (!drag) return;
    if (drag.active) suppressDragClick=true;
    drag=null;
    card.style.removeProperty('--rvt-shift');
    card.classList.remove('rvt-dragging');
  }
  prev.onclick=()=>step(-1);
  next.onclick=()=>step(1);
  axis.addEventListener('click',event=>{
    const button = event.target.closest('[data-rvt-attempt]');
    if (button) openAttempt(button.dataset.rvtAttempt);
  });
  for(const eventName of ['pointerover','focusout']){
    axis.addEventListener(eventName,event=>{
      const stamp=event.target.closest('[data-rvt-stamp]');
      if (stamp && !stamp.contains(event.relatedTarget)) stamp.classList.remove('rvt-tip-dismissed');
    });
  }
  axis.addEventListener('keydown',event=>{
    if (event.key!=='Escape') return;
    const stamp = event.target.closest('[data-rvt-stamp]');
    if (!stamp) return;
    stamp.classList.add('rvt-tip-dismissed');
    $('.rvt-stamp-btn',stamp).focus();
    event.preventDefault();
    event.stopPropagation();
  });
  card.addEventListener('pointerdown',()=>{ suppressDragClick=false; },true);
  card.addEventListener('click',event=>{
    if (!suppressDragClick || event.detail===0) return;
    suppressDragClick=false;
    event.preventDefault();
    event.stopImmediatePropagation();
  },true);
  for (const pane of [axis,trend]){
    const area = pane.parentElement;
    area.addEventListener('pointerdown',event=>{
      if (records.length<=3 || event.button!==0 || event.target.closest('.rvt-time-tip')) return;
      drag={pointer:event.pointerId,pane:area,start:event.clientX,active:false};
    });
    area.addEventListener('pointermove',event=>{
      if (!drag || drag.pointer!==event.pointerId || drag.pane!==area) return;
      const offset=event.clientX-drag.start;
      if (!drag.active && Math.abs(offset)<7) return;
      if (!drag.active){
        drag.active=true;
        area.setPointerCapture(event.pointerId);
        card.classList.add('rvt-dragging');
      }
      const shifts = Math.trunc(offset/58);
      if (shifts){
        step(-shifts);
        drag.start += shifts*58;
      }
      card.style.setProperty('--rvt-shift',`${(event.clientX-drag.start)*.26}px`);
    });
    for(const event of ['pointerup','pointercancel','lostpointercapture','pointerleave']){
      area.addEventListener(event,()=>{ if(drag?.pane===area && (event!=='pointerleave' || !drag.active)) finishDrag(); });
    }
  }
  return (history,reset=false)=>{
    const atNewest = end===records.length;
    records = history.filter(row=>Number.isFinite(Number(row.completed_at)) && Number(row.completed_at)>0)
      .sort((a,b)=>Number(a.completed_at)-Number(b.completed_at));
    end = reset || atNewest ? records.length : Math.min(end,records.length);
    paint();
  };
}

let reviewTestDestination=null;
async function openReviewTestFromMistakes(courseId,attemptId,subject=SUBJ.cur){
  if (CURRENT!=='mistakes' || subject!==SUBJ.cur || !courseId || !attemptId) return;
  reviewTestDestination={subject,courseId,attemptId};
  await go('review');
}

async function viewReview(){
  const subject = SUBJ.cur;
  const destination = reviewTestDestination?.subject===subject ? reviewTestDestination : null;
  reviewTestDestination=null;
  const view = $('#view');
  view.innerHTML = `<div class="rvt-workspace">
    <div class="card rvt-course">
      <label for="rvt-course-picker">课件</label>
      <select id="rvt-course-picker" disabled><option>正在读取课件…</option></select>
      <button type="button" class="ghost rvt-clear" data-rvt-clear disabled>清除本课件自测数据</button>
      <p data-rvt-course-note class="rvt-muted"></p>
      <p data-rvt-clear-status class="rvt-muted" role="status" hidden></p>
    </div>
    <div class="card rvt-assessment" hidden>
      <div class="rvt-check-head">
        <div><h2>知识点熟悉度</h2><div class="rvt-score" data-rvt-score>—</div>
          <p class="rvt-muted" data-rvt-score-note></p>
          <button type="button" class="text-btn" data-rvt-result hidden>查看最近一次批改</button></div>
        <button class="act" data-rvt-action type="button">开始自测</button>
      </div>
      <p class="rvt-status" data-rvt-status aria-live="polite" hidden></p>
      <div class="rvt-history">
        <div class="rvt-history-head">
          <div><h3>自测记录</h3><small class="rvt-muted" data-rvt-drag-hint hidden>拖动时间轴或趋势图回看</small></div>
          <div class="rvt-history-controls">
            <span data-rvt-range class="rvt-muted"></span>
            <button type="button" class="ghost" data-rvt-prev aria-label="查看较早的自测记录">‹</button>
            <button type="button" class="ghost" data-rvt-next aria-label="查看较新的自测记录">›</button>
          </div>
        </div>
        <div class="rvt-history-panels">
          <div class="rvt-pane"><h4>时间轴</h4><div data-rvt-axis class="rvt-history-track"></div></div>
          <div class="rvt-pane"><h4>熟悉度趋势 <small>%</small></h4><div data-rvt-trend class="rvt-history-track"></div></div>
        </div>
      </div>
    </div>
    ${reviewPracticeMarkup()}
    <dialog class="rvt-dialog" aria-labelledby="rvt-dialog-title"></dialog>
  </div>`;
  const root = $('.rvt-workspace',view), picker = $('#rvt-course-picker',root), card = $('.rvt-assessment',root);
  const courseNote = $('[data-rvt-course-note]',root), action = $('[data-rvt-action]',root);
  const resultButton = $('[data-rvt-result]',root);
  const clearButton = $('[data-rvt-clear]',root), clearStatus = $('[data-rvt-clear-status]',root);
  const dialog = $('.rvt-dialog',root), statusLine = $('[data-rvt-status]',root);
  const paintHistory = mountReviewTestHistory($('.rvt-history',root), openHistoricalResult);
  const selectionKey = 'study-review-course:'+subject;
  const current = ()=>root.isConnected && CURRENT==='review' && SUBJ.cur===subject;
  const selectPracticeCourse=mountReviewPractice($('.rvp-card',root),subject,current);
  let courses=[], state=null, course='', request=0, pending=false, clearing=false, timer=0, openWhenReady=false, historyKey='';
  const attempt = ()=>state?.attempt;
  const active = ()=>['generating','grading'].includes(attempt()?.status);
  const draftKey = id=>reviewTestDraftPrefix(subject,course)+id;
  function checkModal(){
    if (!dialog.open) dialog.showModal();
  }
  dialog.addEventListener('keydown',event=>{
    if (event.key==='/') event.stopPropagation();
  });
  function showDialog(title, content, footer=''){
    dialog.innerHTML = `<div class="rvt-dialog-head"><div><h2 id="rvt-dialog-title">${esc(title)}</h2>
      <p>${esc(state?.course.title || '历史课件')}</p></div>
      <button type="button" class="ghost" data-rvt-close aria-label="关闭自测窗口">关闭</button></div>
      <div class="rvt-dialog-body">${content}</div>${footer ? `<div class="rvt-dialog-footer">${footer}</div>` : ''}`;
    checkModal();
    $('[data-rvt-close]',dialog).onclick=()=>dialog.close();
  }
  function readDraft(id){
    try { return JSON.parse(reviewTestStorage(draftKey(id)) || reviewTestStorage(legacyReviewTestDraftKey(subject,id)) || '{}') || {}; }
    catch (_) { return {}; }
  }
  function openQuestions(){
    const test = attempt();
    const saved = {...test.answers,...readDraft(test.id)};
    showDialog('填空自测','<ol class="rvt-question-list"></ol>',
      '<div><span class="rvt-muted" data-rvt-filled role="status"></span><div class="rvt-error" data-rvt-submit-error role="alert"></div></div><button class="act" type="button" data-rvt-submit>提交批改</button>');
    const list = $('.rvt-question-list',dialog), send = $('[data-rvt-submit]',dialog);
    test.questions.forEach((question,i)=>list.append(reviewTestQuestionInput(question,i,saved[question.id])));
    const fields = [...list.querySelectorAll('input')];
    const values = ()=>Object.fromEntries(fields.map(field=>[field.name,field.value]));
    function updateDraft(){
      const count = fields.filter(field=>field.value.trim()).length;
      $('[data-rvt-filled]',dialog).textContent = `已答 ${count} / ${fields.length} 题`;
      reviewTestStorage(draftKey(test.id),JSON.stringify(values()));
    }
    list.oninput=updateDraft;
    updateDraft();
    send.onclick=()=>{
      $('[data-rvt-submit-error]',dialog).textContent='';
      send.disabled=true;
      void submit(test.id,values());
    };
    fields[0]?.focus();
  }
  function openResult(test){
    showDialog('自测答卷', reviewTestResult(test));
  }
  async function openHistoricalResult(id){
    if (!current() || clearing || !id || !course) return;
    const selected = course;
    showDialog('自测答卷', '<p class="rvt-pending" data-rvt-history-loading role="status">正在读取这次自测…</p>');
    const loading = $('[data-rvt-history-loading]',dialog);
    const viewing = ()=>current() && course===selected && dialog.open && loading.isConnected;
    try {
      const {attempt: completed}=await reviewTestRequest('attempt',subject,{course:selected,attempt_id:id});
      if (!viewing()) return;
      if (completed?.id!==id || completed.status!=='done') throw Error('找不到这次已批改的自测。');
      openResult(completed);
    } catch (error){
      if (viewing()) showDialog('自测答卷',`<p class="rvt-error" role="alert">${esc(error.message)}</p>`);
    }
  }
  function setStatus(message, isError=false){
    statusLine.textContent=message;
    statusLine.hidden=!message;
    statusLine.classList.toggle('rvt-error',isError);
  }
  function apply(data,reset=false){
    state=data;
    const test=attempt(), oldHistoryKey=historyKey;
    const history=data.history || [], recent=history.reduce((previous,row)=>
      !previous || row.completed_at>=previous.completed_at ? row : previous,null);
    if (FIRST?.public_demo) {
      clearButton.hidden=true;
      courseNote.textContent='在线练习仅在当前页面核对答案，AI 自测与历史记录请使用本机版。';
      return;
    }
    card.hidden=false;
    courseNote.textContent = data.course.point_count
      ? `${data.course.point_count} 个知识点`
      : '这份课件尚无可自测的精讲知识点。';
    $('[data-rvt-score]',root).innerHTML = recent ? `${reviewTestScore(recent.score)}<span>%</span>` : '—';
    $('[data-rvt-score-note]',root).textContent = recent ? `最近一次 · ${reviewTestTime(recent.completed_at)}` : '完成首次自测后显示分数';
    resultButton.hidden = !recent;
    resultButton.dataset.rvtAttempt = recent?.id || '';
    action.disabled = pending || clearing || !data.course.point_count || active();
    clearButton.disabled = pending || clearing || active();
    action.textContent = ({generating:'正在生成…',ready:'继续作答',grading:'正在批改…',
      generation_failed:'重新出题',grading_failed:'重试批改'})[test?.status] || '开始自测';
    const messages={generating:'操作台正在为这份课件出题。',grading:'操作台正在批改，成绩会自动出现在这里。',
      generation_failed:'自测题生成失败。',grading_failed:'批改未完成，答案已保存。'};
    setStatus(test?.error || messages[test?.status] || '', Boolean(test?.error));
    historyKey = history.map(row=>row.id).join(',');
    if (reset || oldHistoryKey!==historyKey) paintHistory(history,reset);
    if (test?.status==='ready' && openWhenReady){
      openWhenReady=false;
      if (!dialog.open) openQuestions();
    }
    if (test?.status==='done'){
      reviewTestStorage(draftKey(test.id),null);
      reviewTestStorage(legacyReviewTestDraftKey(subject,test.id),null);
      if (dialog.open && $('[data-rvt-grading]',dialog)) openResult(test);
    }
    if (test?.status==='grading_failed' && dialog.open && $('[data-rvt-grading]',dialog)){
      showDialog('批改未完成','<p class="rvt-error"></p>',
        '<button type="button" class="act" data-rvt-retry>重试批改</button>');
      $('.rvt-error',dialog).textContent = test.error || '答案已保存，可以直接重试。';
      $('[data-rvt-retry]',dialog).onclick=()=>submit(test.id,test.answers || readDraft(test.id));
    }
    clearTimeout(timer);
    if (active()) timer=setTimeout(()=>refresh(),1250);
  }
  function valid(version, selected){ return current() && request===version && course===selected; }
  async function refresh(reset=false){
    if (!current() || !course) return;
    const selected=course, version=++request;
    clearTimeout(timer);
    try {
      const data=await reviewTestRequest('state',subject,{course:selected});
      if (valid(version,selected)){
        apply(data,reset);
        return true;
      }
    } catch (error){
      if (!valid(version,selected)) return;
      setStatus(error.message,true);
      if (active()) timer=setTimeout(()=>refresh(),2500);
      else if (!state) courseNote.textContent=error.message;
    }
  }
  async function write(endpoint, fields={}){
    if (!current() || pending || clearing) return;
    clearTimeout(timer);
    const selected=course, version=++request;
    const submitView=endpoint==='submit' && dialog.open ? $('.rvt-dialog-body',dialog) : null;
    const stillSubmitting=()=>dialog.open && submitView?.isConnected;
    pending=true;
    action.disabled=true;
    clearButton.disabled=true;
    try {
      const data=await reviewTestRequest(endpoint,subject,{course:selected,...fields},true);
      if (!valid(version,selected)) return;
      pending=false;
      if (data.attempt?.status==='grading' && stillSubmitting()){
        showDialog('正在批改', '<p class="rvt-pending" data-rvt-grading>操作台正在核对每一道题。</p>');
      } else if (data.attempt?.status==='done' && stillSubmitting()){
        openResult(data.attempt);
      }
      apply(data);
    } catch (error){
      if (!valid(version,selected)) return;
      pending=false;
      action.disabled=false;
      clearButton.disabled=active();
      setStatus(error.message,true);
      if (stillSubmitting()){
        const submitButton=$('[data-rvt-submit]',dialog);
        if (submitButton){
          submitButton.disabled=false;
          $('[data-rvt-submit-error]',dialog).textContent=error.message;
        } else {
          const detail=$('.rvt-dialog-body .rvt-error',dialog);
          if (detail) detail.textContent=error.message;
        }
      }
    }
  }
  function setClearStatus(message, isError=false){
    clearStatus.textContent=message;
    clearStatus.hidden=!message;
    clearStatus.classList.toggle('rvt-error',isError);
  }
  clearButton.onclick=async()=>{
    const selected=course, version=request, title=state?.course.title;
    if (!current() || !course || state?.course.id!==course || pending || clearing || active()) return;
    if (!await confirmBox(`清除《${title}》的自测数据？`,
      `将永久删除「${subject}」中这份课件的自测题目、答卷、批改、成绩、自测错题和作答草稿。此操作不可撤销。`)) return;
    if (!valid(version,selected) || pending || clearing || active()) return;
    clearing=true;
    ++request;
    clearTimeout(timer);
    picker.disabled=true;
    clearButton.disabled=true;
    action.disabled=true;
    setClearStatus(`正在清除《${title}》的自测数据…`);
    const localDraftIds=reviewTestLocalDraftIds(subject,selected);
    try {
      const {deleted,attempt_ids}=await reviewTestRequest('clear',subject,{course:selected},true);
      clearReviewTestDrafts(subject,selected,new Set([...localDraftIds,...attempt_ids]));
      if (!current() || course!==selected) return;
      openWhenReady=false;
      if (dialog.open) dialog.close();
      apply({...state,attempt:null,history:[]},true);
      await refresh(true);
      if (!current() || course!==selected) return;
      setClearStatus(`已清除《${title}》的 ${deleted} 次自测记录。`);
    } catch(error){
      if (!current()) return;
      setClearStatus(error.message,true);
    } finally {
      if (current()){
        clearing=false;
        picker.disabled=!courses.length;
        clearButton.disabled=!state || active();
        action.disabled=active() || !state?.course.point_count;
      }
    }
  };
  function submit(id, answers){ return write('submit',{attempt_id:id,answers}); }
  picker.onchange=()=>{
    if(dialog.open) dialog.close();
    course=picker.value;
    selectPracticeCourse(course);
    state=null;
    clearButton.disabled=true;
    setClearStatus('');
    pending=false;
    openWhenReady=false;
    card.hidden=true;
    courseNote.textContent='正在读取自测记录…';
    reviewTestStorage(selectionKey,course);
    return refresh(true);
  };
  action.onclick=()=>{
    const test=attempt();
    if (test?.status==='ready') return openQuestions();
    if (test?.status==='grading_failed') return submit(test.id,test.answers || readDraft(test.id));
    openWhenReady=true;
    void write('start');
  };
  resultButton.onclick=()=>openHistoricalResult(resultButton.dataset.rvtAttempt);
  root.addEventListener('click',async event=>{
    const point=event.target.closest('[data-rvt-point]');
    if (!point) return;
    const linkError = dialog.open && $('[data-rvt-link-error]',dialog);
    if (linkError) linkError.textContent='';
    try {
      await openCoachReader(point.dataset.chapter,'lecture',point.dataset.rvtPoint,Number(point.dataset.documentId)||0,true);
      if (!linkError?.isConnected) return;
      if (EVPOP?.dataset.kp===point.dataset.rvtPoint && EVPOP.style.display!=='none') dialog.close();
      else linkError.textContent='这条讲义出处暂时打不开，可继续查看批改结果。';
    } catch (error){
      if (linkError?.isConnected) linkError.textContent='讲义读取失败：'+error.message;
      else toast(error.message);
    }
  });
  try {
    ({courses}=await reviewTestRequest('courses',subject));
    if (!current()) return;
    picker.innerHTML=courses.map(row=>`<option value="${esc(row.id)}">${esc(row.title)}</option>`).join('');
    if (destination && !courses.some(row=>row.id===destination.courseId)){
      // A saved answer sheet can outlive the source file and its lecture.
      course=destination.courseId;
      picker.add(new Option('历史课件（已移出列表）',course,true,true));
      picker.selectedOptions[0].disabled=true;
      picker.disabled=!courses.length;
      courseNote.textContent='这份课件已移出列表，仍可查看已保存的答卷。';
      await openHistoricalResult(destination.attemptId);
      return;
    }
    if (!courses.length){
      picker.innerHTML='<option>暂无课件</option>';
      courseNote.textContent='添加课件并在操作台生成课件精讲后，即可开始自测。';
      return;
    }
    const remembered=reviewTestStorage(selectionKey);
    picker.value=destination?.courseId || courses.find(row=>row.id===remembered)?.id || courses.find(row=>row.point_count)?.id || courses[0].id;
    picker.disabled=clearing;
    const loaded=await picker.onchange();
    if (destination && loaded && current() && course===destination.courseId){
      await openHistoricalResult(destination.attemptId);
    }
  } catch (error){
    if (current()){
      picker.innerHTML='<option>课件暂不可用</option>';
      courseNote.textContent=error.message;
    }
  }
}
