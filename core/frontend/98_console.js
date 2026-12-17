function consoleUsage(usage){
  const stages={main:'主代理',write:'精讲撰写',review:'异常页复核',summary:'记忆清单',other:'其他子代理'};
  const rows=Object.entries(usage||{}).filter(([key,row])=>Object.hasOwn(stages,key)&&row?.totalTokens);
  if(!rows.length) return '';
  const number=n=>Number(n||0).toLocaleString('zh-CN');
  const total=key=>number(rows.reduce((n,[,row])=>n+Number(row[key]||0),0));
  return '<details class="console-trace" data-token-usage><summary>Token 用量 · '+total('totalTokens')+
    '（含缓存读取 '+total('cacheReadTokens')+'）</summary><div style="overflow:auto"><table>'+
    '<thead><tr><th>阶段</th><th>会话数</th><th>未缓存输入</th><th>缓存读取</th><th>输出</th><th>合计</th></tr></thead><tbody>'+
    rows.map(([key,r])=>'<tr><th>'+stages[key]+'</th>'+['sessions','inputTokens','cacheReadTokens','outputTokens','totalTokens']
      .map(k=>'<td>'+number(r[k])+'</td>').join('')+'</tr>').join('')+
    '</tbody></table></div><small>按本轮已返回用量统计，含推理输出。未返回用量的请求不计入，实际费用以服务商账单为准。</small></details>';
}

const CONSOLE_EXAMPLES = ['看看当前学科有哪些资料', '查看我的待复习内容', '检查正在运行的任务'];
const CONSOLE_STATES = {running:'处理中', done:'已回复', failed:'失败', stopped:'已停止',
  partial:'回复未完成',
  pending:'等待确认', executing:'正在提交', executed:'已执行', rejected:'已取消', expired:'已失效',
  answered:'已回答', skipped:'已跳过'};
const CONSOLE_PHASES = {startup:'正在启动 DeepSeek Harness…', retrying:'启动超时，正在自动重试…',
  model:'DeepSeek 正在处理…', saving:'正在核对并保存成果…'};

function consolePost(path, body){
  return api('/api/console/' + path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
}

function consoleMarkdown(text){
  const fragment = document.createElement('template');
  fragment.innerHTML = mdToHtml(text);
  fragment.content.querySelectorAll('a, img').forEach(node =>
    node.replaceWith(node.getAttribute('alt') || node.textContent));
  return fragment.innerHTML;
}

function consoleQuestionHtml(action, turn){
  const open = action.status === 'pending' && turn.status === 'running';
  const fields = action.questions.map((question,index)=>{
    const legend = question.header ? `${question.header} · ${question.question}` : question.question;
    const answer = action.answers?.find(item=>item.id===question.id);
    const detail = question.detail ? `<p class="small muted">${esc(question.detail)}</p>` : '';
    if (!open) return `<div><strong>${esc(legend)}</strong>
      ${answer ? `<p>${esc([...answer.selected,answer.custom].filter(Boolean).join('、'))}</p>` : ''}</div>`;
    return `<fieldset data-question-item="${esc(question.id)}" data-multi="${question.multiSelect}">
      <legend>${esc(legend)}</legend>${detail}
      ${question.options.map(option=>`<label class="console-question-option">
        <input type="${question.multiSelect?'checkbox':'radio'}" name="option-${index}" value="${esc(option.label)}">
        <span>${esc(option.label)}${option.description ? `<small>${esc(option.description)}</small>` : ''}</span>
      </label>`).join('')}
      <label class="console-question-custom">${question.options.length?'也可填写自己的回答':'你的回答'}
        <textarea rows="2"></textarea></label>
    </fieldset>`;
  }).join('');
  const heading = `<strong>${esc(action.title)}</strong><span class="small muted">${open?'等待回答':esc(CONSOLE_STATES[action.status]||action.status)}</span>`;
  return open ? `<form class="console-approval console-question" data-question-form="${esc(action.id)}" data-turn="${esc(turn.id)}">
    ${heading}${fields}
    <p class="console-error" data-question-error role="alert" hidden></p>
    <div class="row"><button class="act" type="submit">提交回答</button>
      <button class="ghost" type="button" data-skip-question>跳过</button></div>
  </form>` : `<div class="console-approval console-question">${heading}${fields}</div>`;
}

async function viewConsole(){
  const host = document.createElement('section');
  host.className = 'console-page';
  host.innerHTML = `
    <div class="console-heading"><div><h1>操作台</h1><p>用自然语言查资料、安排学习和运行任务。</p></div><span id="console-subject" class="console-subject"></span></div>
    <div class="console-layout">
      <section class="card console-work" aria-label="指令对话">
        <div class="console-work-head"><strong>指令对话</strong><button type="button" class="ghost" id="console-new">新对话</button></div>
        <div class="console-log" id="console-log" role="log" aria-live="polite"></div>
        <form class="console-form">
          <div class="console-examples" aria-label="常用指令">${CONSOLE_EXAMPLES.map((value, i) =>
            `<button type="button" class="ghost" data-example="${i}">${esc(value)}</button>`).join('')}</div>
          <label class="console-sr" for="console-input">输入指令</label>
          <textarea id="console-input" rows="3" placeholder="想在这个学科做什么？"></textarea>
          <div id="console-attachments" class="small muted" aria-live="polite"></div>
          <div class="console-actions">
            <span class="small muted" id="console-status" role="status"></span>
            <select id="console-folder" aria-label="上传资料分类" hidden>
              <option>教材</option><option>课件</option><option>考试资料</option>
            </select>
            <button type="button" class="ghost" id="console-attach" hidden>添加资料</button>
            <input type="file" id="console-files" multiple hidden>
            <button type="button" class="ghost" id="console-stop" hidden>停止</button>
            <button type="submit" class="act" id="console-send">发送指令</button>
          </div>
        </form>
      </section>
      <aside class="card console-tasks" aria-label="运行任务">
        <div class="console-task-head"><h2>任务进度</h2><button type="button" class="ghost" id="console-refresh">刷新</button></div>
        <div id="console-study-plan"></div>
        <div id="console-tasks"><p class="small muted">正在读取…</p></div>
        <details><summary>可操作的功能</summary><div id="console-catalog"></div></details>
      </aside>
    </div>`;
  $('#view').replaceChildren(host);
  const input = $('#console-input', host), log = $('#console-log', host);
  const composer = $('.console-form', host);
  const status = $('#console-status', host), send = $('#console-send', host), stop = $('#console-stop', host);
  const fresh = $('#console-new', host), tasks = $('#console-tasks', host);
  if (!SUBJ.loaded) await subjLoad();
  if (!host.isConnected) return;
  const subject = SUBJ.cur, key = 'study-console:' + subject, draftKey = key + ':draft';
  const query = values => new URLSearchParams({subject, ...values});
  const current = () => host.isConnected && SUBJ.cur === subject && CURRENT === 'console';
  let thread = sessionStorage.getItem(key) || '';
  let threadRevision = '';
  let restored = !thread;
  let timer, busy = false, ready = false, pending = false, paintKey = '', turns = [], idleTick = 0;
  let pollGeneration = 0;
  let desk = false, emptyLibrary = false, attachments = [];
  $('#console-subject', host).textContent = subjCurName();
  input.value = COACH_PREFILL || sessionStorage.getItem(draftKey) || '';
  COACH_PREFILL = '';
  input.oninput = () => {
    if (!ready) buttons();
    try { sessionStorage.setItem(draftKey, input.value); }
    catch { sessionStorage.removeItem(draftKey); }
  };
  function buttons(message){
    send.disabled = busy || pending || (!ready && !studyIntent(input.value));
    stop.hidden = !busy || turns.at(-1)?.phase === 'saving';
    stop.disabled = pending;
    fresh.disabled = busy || pending;
    $('#console-attach',host).disabled = pending || busy;
    $('#console-folder',host).disabled = pending || busy;
    const phase = CONSOLE_PHASES[turns.at(-1)?.phase] || CONSOLE_PHASES.model;
    const waiting = busy && turns.at(-1)?.actions.some(action=>action.kind==='question' && action.status==='pending');
    status.textContent = message ?? (waiting ? '请回答对话中的补充问题' : busy ? phase : ready ? 'DeepSeek Harness' : '正在检查 DeepSeek Harness…');
  }
  function actionHtml(action, turn){
    if (action.kind === 'question') return consoleQuestionHtml(action,turn);
    if (action.kind === 'open'){
      return `<button type="button" class="ghost" data-open="${esc(action.target)}"
        data-doc-id="${esc(action.doc_id || '')}">${esc(action.title)}</button>`;
    }
    return `<div class="console-approval">
      <strong>${esc(action.title)}</strong><span class="small muted">${esc(CONSOLE_STATES[action.status] || action.status)}</span>
      ${action.summary ? `<p>${esc(action.summary)}</p>` : ''}${action.result ? `<p>${esc(action.result)}</p>` : ''}
      ${action.kind === 'confirm' && action.status === 'pending' && turn.status === 'done' ? `<div class="row">
        <button type="button" class="act" data-decision="approve" data-turn="${esc(turn.id)}" data-action="${esc(action.id)}">确认执行</button>
        <button type="button" class="ghost" data-decision="reject" data-turn="${esc(turn.id)}" data-action="${esc(action.id)}">取消</button>
      </div>` : ''}
    </div>`;
  }
  function renderTurn(turn){
    const template = document.createElement('template');
    template.innerHTML = `
      <article class="console-turn" data-turn-id="${esc(turn.id)}" data-revision="${turn.revision}">
      <div class="console-user">${esc(turn.prompt)}</div>
      <div class="console-reply">
        <div class="console-reply-head"><strong>${turn.actions.some(a=>a.target==='study_schedule')?'学习助手':'DeepSeek'}</strong><span class="small muted">${esc(CONSOLE_STATES[turn.status] || turn.status)}</span></div>
        ${turn.answer ? `<div class="console-reply-text">${consoleMarkdown(turn.answer)}</div>` : ''}
        ${turn.error ? `<p class="console-error">${esc(turn.error)}</p>` : ''}
        ${consoleUsage(turn.usage)}
        ${turn.thinking?.length ? `<details class="console-trace"><summary>DeepSeek 思考</summary>
          ${turn.thinking.map(block=>`<details><summary>${esc(block.role)}</summary><p class="console-thinking">${esc(block.text)}</p></details>`).join('')}</details>` : ''}
        ${turn.activities.length ? `<details class="console-trace" ${turn.status === 'running' ? 'open' : ''}>
          <summary>任务思路与操作 · ${turn.activities.length}</summary><ul>${turn.activities.map(line => `<li>${esc(line)}</li>`).join('')}</ul>
        </details>` : ''}
        ${turn.actions.map(action => actionHtml(action, turn)).join('')}
      </div></article>`;
    return template.content.firstElementChild;
  }
  function draw(){
    const next = JSON.stringify([restored, desk, emptyLibrary, turns.map(t=>[t.id,t.revision])]);
    if (next === paintKey) return;
    paintKey = next;
    const previousScroll = log.scrollTop;
    const follow = log.scrollHeight - log.clientHeight - previousScroll < 72;
    const drafts = new Map([...log.querySelectorAll('[data-question-form]')].map(form=>[form.dataset.questionForm,form]));
    const focus = document.activeElement;
    const editing = focus?.closest('[data-question-form]');
    const articles = new Map([...log.querySelectorAll('.console-turn')].map(node=>[node.dataset.turnId,node]));
    const last = turns.at(-1);
    if(last?.status==='done' && last.actions.some(a=>a.target==='study_schedule') &&
        sessionStorage.getItem(key+':planner')!==last.id && !$('#modal').classList.contains('on')){
      sessionStorage.setItem(key+':planner',last.id);
      openStudyPlanner(last.prompt);
    }
    const reveal = follow && last?.answer?.length > 4000 &&
      !articles.get(last.id)?.querySelector('.console-reply-text');
    if (turns.length){
      const nodes = turns.map(turn=>{
        const existing = articles.get(turn.id);
        if(existing?.dataset.revision === String(turn.revision)) return existing;
        const node=renderTurn(turn);
        if(existing?.querySelector('[data-token-usage][open]')) node.querySelector('[data-token-usage]')?.setAttribute('open','');
        return node;
      });
      log.replaceChildren(...nodes);
    } else log.innerHTML = !restored ? '<div class="console-empty">正在恢复对话…</div>' : `
      <div class="console-empty"><span aria-hidden="true">⌘</span><h2>今天想先做什么？</h2>
      <p>${emptyLibrary ? '这是一个新学科。选择「教材」，再拖入教材或点「添加资料」。' : desk ? '可以直接说「精讲第 11 章课件」或「入库这两份课件，只做文字提取」。' : '可以先查资料或进度。'}</p></div>`;
    let newQuestion = false;
    log.querySelectorAll('[data-question-form]').forEach(form=>{
      const draft = drafts.get(form.dataset.questionForm);
      if (!draft) newQuestion = true;
      else if (draft !== form) form.replaceWith(draft);
    });
    if (editing && editing.isConnected) safeFocus(focus);
    if (reveal){
      const reply = $('.console-reply-head',log.lastElementChild);
      log.scrollTop += reply.getBoundingClientRect().top - log.getBoundingClientRect().top;
    } else if (follow || (newQuestion && !editing)) log.scrollTop = log.scrollHeight;
    else log.scrollTop = previousScroll;
  }
  async function poll(){
    clearTimeout(timer);
    if (!current()) return;
    const requested = thread;
    const generation = ++pollGeneration;
    try {
      const data = await api('/api/console/state?' + query({thread:requested,since:threadRevision}));
      if (!current() || requested !== thread || generation !== pollGeneration) return;
      ready = data.ready;
      if (thread && !data.thread){
        thread = '';
        sessionStorage.removeItem(key);
      }
      threadRevision = data.revision || '';
      if (!data.unchanged) turns = data.turns || [];
      restored = true;
      busy = turns.at(-1)?.status === 'running';
      buttons(data.reason || undefined);
      draw();
    } catch(e){
      if (generation !== pollGeneration) return;
      if (current()){
        try {
          const data = await api('/api/subjects');
          if (current() && data.current && data.current !== subject) return subjApply(data, '已切换学科');
        } catch(_error){}
        if (current()) buttons(e.message);
      }
    }
    if (current() && generation === pollGeneration) timer = setTimeout(() => {
      if (++idleTick % 4 === 0) refreshTasks();
      poll();
    }, busy ? 850 : 2700);
  }
  async function refreshTasks(){
    try {
      const data = await api('/api/console/tasks?' + query({}));
      if (!current()) return;
      tasks.innerHTML = data.tasks.length ? `<ul>${data.tasks.map(task =>
        `<li><strong>${esc(task.title)}</strong><span class="small muted">${esc(task.detail)}</span></li>`).join('')}</ul>` :
        '<p class="small muted">当前没有运行中的任务。</p>';
      $('#console-catalog', host).innerHTML = data.catalog.map(group =>
        `<p><strong>${esc(group.title)}</strong><span>${esc(group.items.join('、'))}</span></p>`).join('');
    } catch(e){ if (current()) tasks.textContent = e.message; }
  }
  $('#console-refresh', host).onclick = refreshTasks;
  fresh.onclick = () => {
    thread = '';
    threadRevision = '';
    turns = [];
    restored = true;
    sessionStorage.removeItem(key);
    draw();
    poll();
    safeFocus(input);
  };
  host.querySelectorAll('[data-example]').forEach(button => button.onclick = () => {
    input.value = CONSOLE_EXAMPLES[Number(button.dataset.example)];
    input.oninput();
    safeFocus(input);
  });
  stop.onclick = async () => {
    try { await consolePost('stop', {subject, thread}); }
    catch(e){ if (current()) buttons(e.message); }
    finally { if (current()) poll(); }
  };
  async function replyQuestion(form, skip){
    if (pending) return;
    const errorLine = $('[data-question-error]',form);
    const answers = [...form.querySelectorAll('[data-question-item]')].map(group=>({
      id: group.dataset.questionItem,
      selected: [...group.querySelectorAll('input:checked')].map(option=>option.value),
      custom: $('textarea',group).value,
    }));
    if (!skip && answers.some(item=>!item.selected.length && !item.custom.trim())){
      errorLine.textContent = '请为每个问题选择选项或填写回答。';
      errorLine.hidden = false;
      return;
    }
    errorLine.hidden = true;
    pending = true;
    const controls = [...form.elements].filter(control=>control.tagName !== 'FIELDSET');
    controls.forEach(control=>control.disabled = true);
    buttons('正在提交回答…');
    try {
      const data = await consolePost('answer',{subject,thread,turn:form.dataset.turn,
        action:form.dataset.questionForm,...(skip ? {skip:true} : {answers})});
      if (!current()) return;
      ++pollGeneration;
      turns = data.turns;
      threadRevision = data.revision;
      draw();
    } catch(e){
      errorLine.textContent = e.message;
      errorLine.hidden = false;
    } finally {
      controls.forEach(control=>control.disabled = false);
      pending = false;
      if (current()) poll();
    }
  }
  log.onsubmit = event=>{
    const form = event.target.closest('[data-question-form]');
    if (form){ event.preventDefault(); replyQuestion(form,false); }
  };
  log.oninput = event=>{
    const group = event.target.closest('[data-question-item][data-multi="false"]');
    if (!group) return;
    const custom = $('textarea',group);
    if (event.target.matches('input')) custom.value = '';
    if (event.target === custom && custom.value.trim()){
      const selected = $('input:checked',group);
      if (selected) selected.checked = false;
    }
  };
  log.onclick = async event => {
    const skip = event.target.closest('[data-skip-question]');
    if (skip) return replyQuestion(skip.form,true);
    const button = event.target.closest('button[data-decision],button[data-open]');
    if (!button || pending) return;
    if (button.dataset.open){
      const target = button.dataset.open;
      if (target === 'settings') return openSettings();
      if (target === 'guide') return startUserGuide();
      if (target === 'document') return openDoc(Number(button.dataset.docId));
      if (target === 'study_schedule') return openStudyPlanner();
      if (target === 'timetable_import') return openTimetableImport();
      if (target === 'timetable'){
        await go('overview');
        const table = $('#overview-timetable');
        table?.scrollIntoView({block:'center'});
        safeFocus(table);
        return;
      }
      if (target === 'share'){
        await go('overview');
        const share = $('#overview-share');
        share?.scrollIntoView({block:'center'});
        safeFocus(share);
        return;
      }
      const docs = {materials:'', upload:'#im-sub', data_delete:'#raw-delete-selected', bank:'', bank_clear:'#qb-clear-questions'};
      const terms = {term_edit:'#term-add', knowledge_links:'#mm-doc'};
      if (Object.hasOwn(docs, target) || Object.hasOwn(terms, target)){
        const isDocs = Object.hasOwn(docs, target);
        if (isDocs) DOCS_TAB = ['bank', 'bank_clear'].includes(target) ? 'bank' : 'main';
        await go(isDocs ? 'docs' : 'kps');
        const selector = isDocs ? docs[target] : terms[target];
        if (selector){
          const control = $(selector);
          if (control?.closest('details')) control.closest('details').open = true;
          control?.scrollIntoView({block:'center'});
          safeFocus(control);
        }
        return;
      }
      if (Object.hasOwn(VIEWS, target)) return go(target);
      return;
    }
    pending = true;
    buttons('正在提交…');
    try {
      const result = await consolePost('decision', {subject, thread, turn:button.dataset.turn, action:button.dataset.action, decision:button.dataset.decision});
      if (result.subject && result.subject !== subject){
        const data = await api('/api/subjects');
        subjApply(data, '已切换学科');
      } else if (result.refresh_subjects){
        await subjLoad();
        $('#console-subject', host).textContent = subjCurName();
      }
    } catch(e){ if (current()) buttons(e.message); }
    finally { pending = false; if (current()) { poll(); refreshTasks(); } }
  };
  async function sendPrompt(prompt){
    const planner=!attachments.length && studyIntent(prompt);
    if (busy || pending || (!ready&&!planner)) return toast('请等待当前操作结束或检查 DeepSeek Harness 状态。');
    pending = true;
    buttons('正在发送…');
    try {
      const data = await consolePost('start', {subject, thread, prompt, attachments, planner});
      thread = data.thread;
      sessionStorage.setItem(key, thread);
      attachments = [];
      $('#console-attachments',host).textContent = '';
      if (input.value === prompt){
        input.value = '';
        sessionStorage.removeItem(draftKey);
      }
      if (!current()) return;
      turns = data.turns;
      threadRevision = data.revision;
      busy = turns.at(-1)?.status === 'running';
      draw();
    } catch(e){ if (current()) toast(e.message); }
    finally { pending = false; if (current()) poll(); }
  }
  composer.onsubmit = event => {
    event.preventDefault();
    const prompt = input.value;
    if (prompt.trim()) return sendPrompt(prompt);
  };
  input.onkeydown = event => {
    if (event.key === 'Enter' && !event.isComposing && (event.ctrlKey || event.metaKey)){
      event.preventDefault();
      composer.requestSubmit();
    }
  };
  const chooser = $('#console-files',host);
  const folder = $('#console-folder',host);
  let chosenFolder = false;
  folder.onchange = ()=>{ chosenFolder = true; };
  $('#console-attach',host).onclick = ()=>chooser.click();
  chooser.onchange = ()=>uploadMaterials(Array.from(chooser.files));
  composer.ondragover = event => { if(desk && event.dataTransfer.types.includes('Files')) event.preventDefault(); };
  composer.ondrop = event => {
    if (!desk || !event.dataTransfer.files.length) return;
    event.preventDefault();
    uploadMaterials(Array.from(event.dataTransfer.files));
  };
  async function uploadMaterials(files){
    if (!desk || !files.length || busy || pending) return;
    if (attachments.length + files.length > 15) return toast('一条指令最多附带 15 个资料文件。');
    const category = !chosenFolder && files.every(file=>/\.pptx?$/i.test(file.name)) ? '课件' : folder.value;
    pending=true;
    buttons('正在上传资料…');
    try {
      const body = new FormData();
      body.append('folder',category);
      for (const file of files) body.append('file',file);
      const result = await api('/api/upload?'+query({}),{method:'POST',body});
      if(!current()) return;
      attachments=[...new Set([...attachments,...result.saved.map(item=>item.rel)])];
      $('#console-attachments',host).textContent = attachments.map(file=>file.split(/[\\/]/).at(-1)).join('、');
      if (category==='教材' && !input.value.trim()){
        input.value = '请把本轮上传的教材分章并入库。';
        pending=false;
        if(ready) await sendPrompt(input.value);
      } else safeFocus(input);
    } catch(e){ if(current()) toast(e.message); }
    finally { pending=false; chooser.value=''; if(current()) buttons(); }
  }
  buttons();
  draw();
  await Promise.all([poll(), refreshTasks(), mountStudySchedule(),api('/api/study-coach/options').then(data=>{
    if(!current()) return;
    desk=!!data.enabled;
    emptyLibrary=desk&&!data.chapters.length;
    $('#console-attach',host).hidden=!desk;
    folder.hidden=!desk;
    paintKey='';
    draw();
  }).catch(e=>{if(current()) toast(e.message);})]);
}
