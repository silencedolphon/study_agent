// ---------------- 错题 ----------------
let MISTAKES_PAGE_SUBJECT = '';
async function viewMistakes(){
  const view = $('#view');
  view.innerHTML = `<div class="mk-workspace">
    <section class="card" data-mk-selftest><h2>自测错题</h2><p class="muted">正在读取…</p></section>
    <section data-mk-book><div class="card"><h2>错题本</h2><p class="muted">正在读取…</p></div></section>
  </div>`;
  const root = view.firstElementChild;
  MISTAKES_PAGE_SUBJECT = '';
  if (!SUBJ.loaded){
    try { await subjLoad(); }
    catch (error){
      if (root.isConnected) root.innerHTML = `<div class="card">学科读取失败：${esc(error.message)}</div>`;
      return;
    }
  }
  if (!root.isConnected || CURRENT !== 'mistakes') return;
  const subject = SUBJ.cur;
  const current = () => root.isConnected && CURRENT === 'mistakes' && SUBJ.cur === subject;
  const selftest = $('[data-mk-selftest]',root);
  const book = $('[data-mk-book]',root);
  async function loadSection(host, title, request, render){
    try {
      const data = await request();
      if (current()) render(data);
    } catch (error){
      if (!current()) return;
      host.innerHTML = `<div class="${host===book?'card':''}"><h2>${title}</h2>
        <p role="status">读取失败：${esc(error.message)}</p><button type="button" class="ghost">重试</button></div>`;
      $('button',host).onclick = event=>{
        event.currentTarget.disabled = true;
        if (current()) void loadSection(host,title,request,render);
      };
    }
  }
  selftest.onclick = async event=>{
    const link = event.target.closest('[data-mk-attempt],[data-mk-point]');
    if (!link || !current()) return;
    try {
      if (link.hasAttribute('data-mk-point')){
        await openCoachReader(link.dataset.chapter,'lecture',link.dataset.mkPoint,Number(link.dataset.documentId)||0,true);
      } else {
        await openReviewTestFromMistakes(link.closest('[data-mk-course]').dataset.mkCourse,link.dataset.mkAttempt,subject);
      }
    } catch(error){ if (current()) toast(error.message); }
  };
  await Promise.all([
    loadSection(selftest,'自测错题',()=>reviewTestRequest('mistakes',subject),data=>{
      if (data.enabled === false) selftest.hidden = true;
      else renderSelftestMistakes(selftest,data.courses);
    }),
    loadSection(book,'错题本',()=>api('/api/mistakes'),data=>{
      MISTAKES_PAGE_SUBJECT = subject;
      renderMistakeBook(book,data);
    })
  ]);
}

function selftestMistakeRecord(record){
  const date = record.completed_at ? reviewTestTime(record.completed_at) : '日期未记录';
  return `<div class="mk-record">
    <div class="mk-record-head"><span class="small muted">${esc(date)}</span>
      ${record.attempt_id ? `<button type="button" class="text-btn" data-mk-attempt="${esc(record.attempt_id)}">查看原答卷</button>` : ''}
    </div>
    <dl class="rvt-result-answers">
      <div><dt>你的答案</dt><dd class="mk-submitted">${esc(record.user_answer || '未作答')}</dd></div>
      <div><dt>正确答案</dt><dd>${record.correct_answer ? mdToHtml(record.correct_answer) : '暂无参考答案'}</dd></div>
      <div><dt>批改</dt><dd>${record.note ? mdToHtml(record.note) : '回答错误'}</dd></div>
    </dl></div>`;
}

function renderSelftestMistakes(host,courses){
  const total = courses.reduce((sum,course)=>sum+course.questions.length,0);
  host.innerHTML = `<h2>自测错题${total ? ' · '+total+' 道' : ''}</h2>
    ${total ? courses.map((course,courseIndex)=>`<details class="mk-course" data-mk-course="${esc(course.id)}" ${courseIndex===0?'open':''}>
      <summary><strong>${esc(course.title || '历史课件')}</strong><span>${course.questions.length} 道</span></summary>
      <div class="mk-questions">${course.questions.map((question,index)=>{
        const count = question.occurrences.length;
        return `<details class="mk-question" data-mk-question="${index}">
          <summary><span class="mk-prompt">${mdInline(question.prompt.replace('____','＿＿＿＿'))}</span>
            <span class="mk-count">错 ${count} 次</span></summary>
          <div class="mk-question-detail"></div>
        </details>`;
      }).join('')}</div>
    </details>`).join('') : '<p class="muted">当前学科还没有自测错题。</p>'}`;
  const byCourse = new Map(courses.map(course=>[course.id,course]));
  host.addEventListener('toggle',event=>{
    const row = event.target;
    if (!row.open || !row.hasAttribute('data-mk-question')) return;
    const detail = $('.mk-question-detail',row);
    if (detail.childElementCount) return;
    const course = byCourse.get(row.closest('[data-mk-course]').dataset.mkCourse);
    const question = course.questions[Number(row.dataset.mkQuestion)];
    const {point,occurrences} = question;
    detail.innerHTML = `${point?.point_id && (point.chapter || point.document_id)
      ? `<button type="button" class="text-btn mk-point" data-mk-point="${esc(point.point_id)}" data-chapter="${esc(point.chapter)}"
          data-document-id="${esc(point.document_id)}">复习知识点${point.title ? ' · '+esc(point.title) : ''}</button>`
      : point?.title ? `<span class="small muted">知识点 · ${esc(point.title)}</span>` : ''}
      ${occurrences[0] ? selftestMistakeRecord(occurrences[0]) : ''}
      ${occurrences.length>1 ? `<details class="mk-earlier"><summary>更早的作答（${occurrences.length-1} 次）</summary>
        ${occurrences.slice(1).map(selftestMistakeRecord).join('')}</details>` : ''}`;
  },true);
}

function renderMistakeBook(host,{mistakes,stats}){
  const reasonTxt = (stats.by_reason||[]).map(r =>
    `<span class="badge warn">${esc(r.reason)} ${r.n}</span>`).join(' ') || '—';
  const rows = mistakes.map(m => `
    <tr>
      <td><input type="checkbox" class="mk-ck" value="${m.id}"></td>
      <td>${m.resolved?'<span class="badge ok">已解决</span>'
                      :'<span class="badge bad">未解决</span>'}</td>
      <td>${mdToHtml(m.question||'')}
        ${m.kp_name?`<div class="small muted">知识点：${esc(m.kp_name)}</div>`:''}</td>
      <td class="small">${esc(m.reason||'未分类')}</td>
      <td class="small">${mdToHtml(m.my_answer||'—')}</td>
      <td class="small">${mdToHtml(m.right_answer||'—')}</td>
      <td class="small muted">${fmtTime(m.created_at)}</td>
      <td><button class="text-btn" onclick="delMistakes([${m.id}])"
        style="color:var(--bad)">删除</button></td>
    </tr>`).join('');
  const nResolved = mistakes.filter(m => m.resolved).length;
  host.innerHTML = `
    ${mistakes.length ? `<div class="card">
      <h2>错因分布</h2><div class="row">${reasonTxt}</div>
      ${(stats.repeated_kps&&stats.repeated_kps.length)
        ? `<div class="sub" style="margin-top:10px">反复出错：
            ${stats.repeated_kps.map(k=>`${esc(k.name)}（${k.n}次）`).join('、')}</div>`
        : ''}
    </div>` : ''}
    <div class="card" style="margin-top:14px">
      <h2>错题本 · ${mistakes.length} 道</h2>
      ${mistakes.length ? `
        <div class="row" style="margin:10px 0 14px">
          <label class="row" style="gap:6px">
            <input type="checkbox" id="mk-all"> 全选
          </label>
          <button class="ghost" onclick="delSelectedMistakes()">删除选中</button>
          <details class="row-actions"><summary aria-label="更多错题操作" title="更多操作">⋯</summary>
            <div class="row-actions-menu">
              ${nResolved ? `<button class="ghost" onclick="delMistakes(null, true)">删除已解决的 ${nResolved} 道</button>` : ''}
              <button class="ghost" onclick="delMistakes(null, false, true)" style="color:var(--bad)">清空错题本</button>
            </div></details>
        </div>
        <div class="mk-table"><table><thead><tr><th></th><th>状态</th><th>题目</th><th>错因</th>
        <th>我的答案</th><th>正确答案</th><th>时间</th><th></th></tr></thead>
        <tbody>${rows}</tbody></table></div>`
        : `<div class="empty">还没有错题记录。</div>`}
    </div>`;
  const all = $('#mk-all');
  if (all) all.onclick = () => {
    document.querySelectorAll('.mk-ck').forEach(c => c.checked = all.checked);
  };
}

function delSelectedMistakes(){
  const ids = [...document.querySelectorAll('.mk-ck')]
    .filter(c => c.checked).map(c => parseInt(c.value));
  if (!ids.length) return toast('请先勾选要删除的错题');
  delMistakes(ids);
}

async function delMistakes(ids, onlyResolved, all){
  const expected_subject = MISTAKES_PAGE_SUBJECT;
  const root = $('.mk-workspace');
  const current = () => root?.isConnected && CURRENT==='mistakes' && SUBJ.cur===expected_subject;
  if (!expected_subject || !current()) return toast('请重新打开当前学科的错题本');
  const what = all ? '错题本中的全部记录'
    : onlyResolved ? '所有已解决的错题'
    : ids && ids.length === 1 ? `错题 #${ids[0]}`
    : `选中的 ${ids ? ids.length : 0} 道错题`;
  const ok = await confirmBox(
    '删除错题确认',
    `将删除${what}。\n\n此操作不可撤销。错题本身是独立记录，` +
    `删除不影响资料与知识点。`);
  if (!ok || !current()) return;
  try {
    // 清空全部必须显式带 all:true，不能靠"没选中任何项"来推断，
    // 否则空选择会被误解成清空。
    const body = {expected_subject};
    if (all) body.all = true;
    else if (onlyResolved) body.only_resolved = true;
    else if (ids && ids.length) body.ids = ids;
    else return toast('未指定要删除的错题');
    const r = await api('/api/mistake/delete', {method:'POST',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    if (!current()) return;
    if (r.error) return toast(r.error);
    toast(`已删除 ${r.deleted} 道错题，剩余 ${r.remaining} 道`);
    go('mistakes');
  } catch(e){ if (current()) toast('删除失败：' + e.message); }
}

// 统一的确认框：用模态而不是 confirm()，这样能排版、能显示多行影响说明
function confirmBox(title, text){
  return new Promise(resolve => {
    modal(`
      <h2>${esc(title)}</h2>
      <div class="sub" style="margin:12px 0;line-height:1.9;white-space:pre-wrap">${esc(text)}</div>
      <div class="row" style="margin-top:18px">
        <button class="act" id="cb-ok" style="background:var(--bad);color:#fff">确认</button>
        <button class="ghost" id="cb-no">取消</button>
      </div>`);
    $('#cb-ok').onclick = () => { closeModal(); resolve(true); };
    $('#cb-no').onclick = () => { closeModal(); resolve(false); };
  });
}

