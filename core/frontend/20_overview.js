// ---------------- 总览：各页签的学习摘要与快捷入口 ----------------
async function viewOverview(){
  if (!SUBJ.loaded) await subjLoad();
  const subject = SUBJ.loaded ? SUBJ.cur : '';
  // 使用各页签的只读接口；单项失败不影响其它区块，且不触发模型或写入。
  const read = async path => {
    try { return await api(path); }
    catch(e){ return {_overviewError: e.message}; }
  };
  const [d, docsRes, queueRes, mistakeRes, noteRes, reviewRes, bookDueRes, previewRes] =
    await Promise.all([
      read('/api/stats'),
      read('/api/docs'),
      read('/api/queue?limit=6'),
      read('/api/mistakes'),
      read('/api/notes'),
      read('/api/review/coursewares'),
      read('/api/textbook-kp/due'),
      read('/api/preview/options'),
    ]);
  if (!subject || SUBJ.cur !== subject) return;
  if (!d || d._overviewError){
    $('#view').innerHTML = `<div class="empty">总览读取失败：${esc(d && d._overviewError || '数据暂不可用')}<br>
      <button class="ghost" onclick="go('overview')">重新读取</button></div>${shareOverviewMarkup()}`;
    bindShareOverview(subject);
    return;
  }

  const doc = d.documents || {}, k = d.knowledge || {}, m = d.mistakes || {};
  const docs = Array.isArray(docsRes.documents) ? docsRes.documents.slice() : [];
  const queue = Array.isArray(queueRes.queue) ? queueRes.queue : [];
  const mistakes = Array.isArray(mistakeRes.mistakes) ? mistakeRes.mistakes : [];
  const notes = Array.isArray(noteRes.notes) ? noteRes.notes.slice() : [];
  const coursewares = reviewRes.ok === false ? [] : (Array.isArray(reviewRes.items) ? reviewRes.items : []);
  const coursewareKpTotal = coursewares.reduce((sum, x) => sum + (Number(x.n_kps) || 0), 0);
  const coursewareKpDocs = coursewares.filter(x => (Number(x.n_kps) || 0) > 0).length;
  const textbooks = Array.isArray(previewRes.textbooks) ? previewRes.textbooks : [];
  const bookDue = Array.isArray(bookDueRes.chapters) ? bookDueRes.chapters : [];
  const coursewareError = reviewRes._overviewError || reviewRes.error || '';
  const textbookError = previewRes._overviewError || previewRes.error || '';
  const kindTxt = (doc.by_kind||[]).map(x=>`${x.kind} ${x.n}`).join(' · ') || '—';
  const statusBad = (doc.by_status||[]).filter(x=>x.status!=='ok');
  const weak = (d.weakest||[]).map(w => `
    <tr><td><button class="ov-text-link" data-overview-kp="${Number(w.id)}">${esc(w.name)}</button></td>
      <td style="width:190px">
        <div class="bar"><i style="width:${pct(w.mastery)}%"></i></div>
        <span class="small muted">掌握度 ${pct(w.mastery)}%</span></td>
      <td class="small">间隔 ${w.interval_days} 天</td>
      <td class="small">${w.lapses?`<span class="badge bad">遗忘 ${w.lapses}</span>`:'—'}</td>
    </tr>`).join('');

  const summaryCard = (title, value, sub, view) => `
    <div class="card ov-stat">
      <h2><button class="ov-stat-link" data-overview-view="${view}">${title}</button></h2>
      <div class="big">${value}</div><div class="sub">${sub}</div>
    </div>`;
  const panel = (title, view, body, action='查看全部') => `
    <section class="card ov-panel">
      <div class="ov-panel-head"><h2>${title}</h2>
        <button class="ghost" data-overview-view="${view}">${action} →</button></div>
      ${body}
    </section>`;
  const item = (title, meta='', tail='') => `
    <div class="ov-item"><div class="ov-item-main"><div class="ov-item-title">${title}</div>
      ${meta ? `<div class="ov-item-meta">${meta}</div>` : ''}</div>${tail ? `<div class="ov-item-tail">${tail}</div>` : ''}</div>`;

  const queueHtml = queue.length ? queue.map(x => {
    const status = x.status === 'new' ? '<span class="badge">待学习</span>'
      : (Number(x.overdue_days) > 0 ? `<span class="badge warn">逾期 ${Number(x.overdue_days)} 天</span>`
        : '<span class="badge warn">待复习</span>');
    return item(`<button class="ov-text-link" data-overview-kp="${Number(x.id)}">${esc(x.name)}</button>`,
      `掌握度 ${pct(x.mastery)}% · ${esc(x.subject || '未分类')}`, status);
  }).join('') : `<div class="ov-empty">${queueRes._overviewError
    ? `读取失败：${esc(queueRes._overviewError)}` : '今天没有到期知识点。'}</div>`;

  const coursewareHtml = coursewares.length ? coursewares.slice(0,5).map(x => {
    const selftest = x.selftest || {};
    const tested = !!selftest.exists;
    const badge = tested
      ? `<span class="badge ok">熟悉度 ${Math.round((parseFloat(selftest.familiarity)||0)*100)}%</span>`
      : '<span class="badge">待自测</span>';
    const meta = `${Number(x.n_kps)||0} 个知识点${x.terms && x.terms.available ? ` · ${Number(x.terms.n)||0} 个重点名词` : ''}`;
    return item(esc(x.title || `课件 ${x.doc_id}`), meta, badge);
  }).join('') : `<div class="ov-empty">${coursewareError
    ? `读取失败：${esc(coursewareError)}` : '还没有可复习的课件知识点。'}</div>`;

  const previewHtml = textbooks.length ? textbooks.slice(0,5).map(x =>
    item(esc(x.title || `教材 ${x.doc_id}`), `${Number(x.n_chapters)||0} 章`,
      x.has_preview ? '<span class="badge ok">已有预习</span>' : '<span class="badge">待预习</span>')
  ).join('') : `<div class="ov-empty">${textbookError
    ? `读取失败：${esc(textbookError)}` : '还没有入库教材。'}</div>`;

  const bookDueHtml = bookDue.length ? bookDue.slice(0,5).map(x =>
    item(esc(x.title || `教材 ${x.doc_id}`),
      `第 ${Number(x.chapter)} 章 ${esc(x.chapter_name || '')} · ${Number(x.due)||0}/${Number(x.total)||0} 个待回顾`,
      `<button class="ghost ov-small-action" data-overview-book-doc="${Number(x.doc_id)}" data-overview-book-chapter="${Number(x.chapter)}">去回顾</button>`)
  ).join('') : `<div class="ov-empty">${bookDueRes._overviewError || bookDueRes.error
    ? `读取失败：${esc(bookDueRes._overviewError || bookDueRes.error)}` : '教材章节暂无待回顾内容。'}</div>`;

  const openMistakes = mistakes.filter(x => !Number(x.resolved)).slice(0,5);
  const mistakeHtml = openMistakes.length ? openMistakes.map(x => {
    const question = String(x.question || '（题目内容为空）').replace(/\s+/g,' ').slice(0,90);
    const suffix = String(x.question || '').length > 90 ? '…' : '';
    return item(esc(question + suffix),
      `${esc(x.reason || '未分类')}${x.kp_name ? ` · ${esc(x.kp_name)}` : ''}`,
      '<span class="badge bad">未解决</span>');
  }).join('') : `<div class="ov-empty">${mistakeRes._overviewError
    ? `读取失败：${esc(mistakeRes._overviewError)}` : '没有未解决错题。</div>'}`;

  notes.sort((a,b) => (Number(b.created)||Number(b.mtime)||0) - (Number(a.created)||Number(a.mtime)||0));
  const recentNotes = notes.slice(0,5);
  const noteHtml = recentNotes.length ? recentNotes.map(n => item(
    `<button class="ov-text-link" data-overview-note="${esc(n.file)}">${esc(n.title || n.file)}</button>`,
    `${esc(n.source_label || (n.origin === 'deck_chat' ? '课件问答' : '学习笔记'))} · ${esc(fmtTime(n.created || n.mtime))}`,
    `<span class="small muted">${Number(n.chars)||0} 字</span>`
  )).join('') : `<div class="ov-empty">${noteRes._overviewError
    ? `读取失败：${esc(noteRes._overviewError)}` : '还没有笔记。</div>'}`;

  docs.sort((a,b) => (Number(b.indexed_at)||0) - (Number(a.indexed_at)||0));
  const recentDocs = docs.slice(0,5);
  const docsHtml = recentDocs.length ? recentDocs.map(x => item(
    esc(x.title || `资料 ${x.id}`),
    `${esc(({textbook:'教材',courseware:'课件',questionbank:'题库'})[x.role] || x.kind || '资料')} · ${Number(x.n_chunks)||0} 个块${x.indexed_at ? ` · ${esc(fmtTime(x.indexed_at))}` : ''}`,
    x.status === 'ok' ? '<span class="badge ok">已入库</span>' : `<span class="badge warn">${esc(x.status || '待处理')}</span>`
  )).join('') : `<div class="ov-empty">${docsRes._overviewError
    ? `读取失败：${esc(docsRes._overviewError)}` : '还没有资料。</div>'}`;

  const kindBadges = statusBad.length ? `<div class="row" style="margin-top:8px">
    ${statusBad.map(x=>`<span class="badge warn">${esc(x.status)} ${x.n}</span>`).join(' ')}
    </div>` : '';
  const textbookDueTotal = bookDue.reduce((sum,x)=>sum+(Number(x.due)||0),0);
  $('#view').innerHTML = `
    <div class="grid ov-stats">
      ${summaryCard('资料', doc.total || 0, `约 ${((doc.chars||0)/10000).toFixed(1)} 万字`, 'docs')}
      ${summaryCard('课件知识点', coursewareError ? '—' : coursewareKpTotal,
        coursewareError ? '课件知识点数量暂不可用' : `来自 ${coursewareKpDocs} 份已整理课件`, 'kps')}
      ${summaryCard('今日待复习', k.due || 0, `今日已复习 ${k.reviews_today||0} 次`, 'review')}
      ${summaryCard('未解决错题', m.open || 0, `累计 ${m.total||0} 道`, 'mistakes')}
      ${summaryCard('笔记', d.notes || 0, '最近记录可在下方打开', 'notes')}
    </div>
    <section class="card ov-panel" id="overview-timetable" tabindex="-1" aria-label="课程表"></section>
    ${shareOverviewMarkup()}
    <div class="ov-panels">
      ${panel(`今日学习队列 · ${Number(k.due)||0} 项待复习`, 'review', queueHtml)}
      ${panel(coursewareError ? '课件复习与自测' : `课件复习与自测 · ${coursewares.length} 份`, 'review', coursewareHtml)}
      ${panel(textbookError ? '教材预习' : `教材预习 · ${textbooks.filter(x=>x.has_preview).length}/${textbooks.length} 份有记录`, 'preview', previewHtml, '前往预习')}
      ${panel(bookDueRes._overviewError || bookDueRes.error ? '教材待回顾' : `教材待回顾 · ${textbookDueTotal} 个`, 'review', bookDueHtml, '查看复习')}
      ${panel(`未解决错题 · ${Number(m.open)||0} 道`, 'mistakes', mistakeHtml)}
      ${panel(`最近笔记 · ${Number(d.notes)||0} 篇`, 'notes', noteHtml)}
      ${panel('最近入库资料', 'docs', docsHtml)}
      ${panel('资料问答', 'assistant', `<div class="ov-ask">
        <div class="ov-item-title">基于已入库教材和课件提问</div>
        <div class="ov-item-meta">回答会附上对应资料与页码，可从问答页继续追问。</div>
      </div>`, '开始提问')}
    </div>
    <div class="ov-panels ov-secondary">
      <section class="card ov-panel"><div class="ov-panel-head"><h2>资料构成</h2>
        <button class="ghost" data-overview-view="docs">管理资料 →</button></div>
        <div class="row"><span>${esc(kindTxt)}</span></div>${kindBadges}
      </section>
      <section class="card ov-panel"><div class="ov-panel-head"><h2>最薄弱的知识点</h2>
        <button class="ghost" data-overview-view="kps">查看知识点 →</button></div>
        ${weak ? `<table><thead><tr><th>知识点</th><th>掌握度</th>
          <th>复习间隔</th><th>遗忘</th></tr></thead><tbody>${weak}</tbody></table>`
          : `<div class="ov-empty">复习后，这里会显示需要重点回顾的知识点。</div>`}
      </section>
    </div>`;

  $('#view').querySelectorAll('[data-overview-view]').forEach(b =>
    b.onclick = () => go(b.dataset.overviewView));
  $('#view').querySelectorAll('[data-overview-kp]').forEach(b =>
    b.onclick = () => openKp(Number(b.dataset.overviewKp)));
  $('#view').querySelectorAll('[data-overview-note]').forEach(b =>
    b.onclick = () => openNote(b.dataset.overviewNote));
  $('#view').querySelectorAll('[data-overview-book-doc]').forEach(b =>
    b.onclick = () => openTextbookReview(Number(b.dataset.overviewBookDoc), Number(b.dataset.overviewBookChapter)));
  bindShareOverview(subject);
  await mountTimetable();
}

const WEEK_DAYS = ['周一','周二','周三','周四','周五','周六','周日'];
const TIMETABLE_VIEW = {term:'', weeks:new Map()};
const TIMETABLE_DAY = 86_400_000;

function timetableSlot(row){
  const periods = row.start_period ? (row.start_period===row.end_period
    ? `第 ${row.start_period} 节` : `第 ${row.start_period}–${row.end_period} 节`) : '';
  return [row.start_time ? `${row.start_time}–${row.end_time}` : '',periods].filter(Boolean).join(' · ');
}

function timetableWeeks(weeks){
  const ranges = [];
  for (const week of weeks || []){
    const last = ranges.at(-1);
    if (last && last[1]+1===week) last[1]=week;
    else ranges.push([week,week]);
  }
  return ranges.map(([start,end])=>start===end?String(start):`${start}-${end}`).join(',');
}

function parseTimetableWeeks(text){
  const weeks = new Set();
  for (const part of String(text).split(/[,，、\s]+/).filter(Boolean)){
    const match = /^(\d{1,2})(?:-(\d{1,2}))?$/.exec(part);
    const first = Number(match?.[1]), last = Number(match?.[2] || match?.[1]);
    if (!match || first<1 || last<first || last>60) throw new Error('周次可填写为 1-4,6,8。');
    for (let week=first;week<=last;week++) weeks.add(week);
  }
  return [...weeks];
}

function timetablePeriodName(period){
  const digits = '零一二三四五六七八九';
  const tens = Math.floor(period/10), ones = period%10;
  return '第' + (tens ? (tens===1?'':digits[tens])+'十'+(ones?digits[ones]:'') : digits[ones]) + '节';
}

function timetableCourseKey(title){
  return title.normalize('NFKC').trim().replace(/\s+/g,' ').toLowerCase();
}

function timetableGrid(lessons, nPeriods, firstDay, today, week, courseColors, axis=null){
  const clockKey = row => row.start_time+'–'+row.end_time;
  const clockSlots = [...new Set(lessons.filter(row=>!row.start_period).map(clockKey))].sort();
  const days = WEEK_DAYS.map((_,i)=>{
    const entries = lessons.filter(row=>row.weekday===i+1);
    const blocks = [];
    const numbered = entries.filter(row=>row.start_period).sort((a,b)=>a.start_period-b.start_period);
    for (const lesson of numbered){
      let block = blocks.at(-1);
      if (!block || block.end<lesson.start_period){
        block = {end:0,laneEnds:[],placements:[]};
        blocks.push(block);
      }
      let lane = block.laneEnds.findIndex(end=>end<lesson.start_period);
      if (lane<0) lane = block.laneEnds.length;
      block.end = Math.max(block.end,lesson.end_period);
      block.laneEnds[lane] = lesson.end_period;
      block.placements.push({lesson,lane});
    }
    const clockEntries = clockSlots.map(range=>entries.filter(row=>!row.start_period && clockKey(row)===range));
    const tracks = Math.max(1,...blocks.map(block=>block.laneEnds.length),...clockEntries.map(rows=>rows.length));
    const slots = Array.from({length:nPeriods+clockSlots.length},()=>Array(tracks).fill(null));
    const place = (lesson,firstRow,lastRow,lane,laneCount) => {
      const firstTrack = Math.floor(lane*tracks/laneCount);
      const nextTrack = Math.floor((lane+1)*tracks/laneCount);
      for (let row=firstRow;row<=lastRow;row++) slots[row].fill(false,firstTrack,nextTrack);
      slots[firstRow][firstTrack] = {lesson,rowSpan:lastRow-firstRow+1,colSpan:nextTrack-firstTrack};
    };
    for (const block of blocks){
      for (const {lesson,lane} of block.placements){
        place(lesson,lesson.start_period-1,lesson.end_period-1,lane,block.laneEnds.length);
      }
    }
    clockEntries.forEach((rows,i)=>rows.forEach((lesson,lane)=>place(lesson,nPeriods+i,nPeriods+i,lane,rows.length)));
    return {tracks,slots};
  });
  const lessonCard = item => {
    const lesson=item.original||item;
    if(lesson.kind==='study')return `<div class="ov-lesson ov-study" data-study-date="${esc(lesson.date)}">
      <b>${lesson.conflict?'时间冲突 · ':''}自习</b><strong>${esc(lesson.title)}</strong>
      <span>${esc(timetableSlot(lesson))}</span>${lesson.goal?`<span>${esc(lesson.goal)}</span>`:''}</div>`;
    const content=`<strong>${esc(lesson.title)}</strong><span>${esc(timetableSlot(lesson))}</span>
      ${item.original&&lesson.estimated&&lesson.clock_start?`<span>约 ${lesson.clock_start}–${lesson.clock_end}</span>`:''}
      ${lesson.location || lesson.teacher ? `<span>${esc([lesson.location,lesson.teacher].filter(Boolean).join(' · '))}</span>`:''}
      ${!week && lesson.weeks.length ? `<span>第 ${timetableWeeks(lesson.weeks)} 周</span>` : ''}`;
    return item.preview ? `<div class="ov-lesson">${content}</div>` :
      `<button class="ov-lesson" type="button" data-lesson="${lesson.id}" title="编辑 ${esc(lesson.title)}">${content}</button>`;
  };
  const dates = WEEK_DAYS.map((day,i)=>{
    const value = firstDay===null ? null : firstDay+i*TIMETABLE_DAY;
    const date = value===null ? null : new Date(value);
    return `<th scope="colgroup" colspan="${days[i].tracks}" ${value===today?'class="ov-today" aria-current="date"':''}>${day}${date
      ? `<time datetime="${date.toISOString().slice(0,10)}">${date.getUTCMonth()+1}月${date.getUTCDate()}日</time>` : ''}</th>`;
  }).join('');
  const renderSlots = row => days.map(({slots})=>{
    const cells = slots[row];
    let html = '';
    for (let i=0;i<cells.length;i++){
      const cell = cells[i];
      if (cell===false) continue;
      if (cell){
        const {lesson,rowSpan,colSpan} = cell;
        const hue = courseColors.get(timetableCourseKey(lesson.title));
        html += `<td class="ov-slot ov-occupied${lesson.kind==='study'?' ov-selfstudy':''}${lesson.conflict?' ov-conflict':''}" rowspan="${rowSpan}" colspan="${colSpan}" style="--course-hue:${hue}">${lessonCard(lesson)}</td>`;
      } else {
        const start = i;
        while (cells[i+1]===null) i++;
        html += `<td class="ov-slot" colspan="${i-start+1}"></td>`;
      }
    }
    return html;
  }).join('');
  const periodRows = Array.from({length:nPeriods},(_,i)=>{
    const band=axis?.[i];
    const label=band?band.label:timetablePeriodName(i+1);
    const clock=band?.start?`<time>${band.start}–${band.end}</time>`:'';
    return `<tr><th scope="row" class="ov-period">${label}${clock}</th>${renderSlots(i)}</tr>`;
  }).join('');
  const clockRows = clockSlots.map((range,i)=>
    `<tr><th scope="row" class="ov-period ov-clock">${esc(range)}</th>${renderSlots(nPeriods+i)}</tr>`).join('');
  const columns = days.map(({tracks})=>
    `<colgroup><col class="ov-day-col" span="${tracks}" style="--week-tracks:${WEEK_DAYS.length*tracks}"></colgroup>`).join('');
  return `<table class="ov-week" aria-label="周课程表"><colgroup><col class="ov-period-col"></colgroup>${columns}
    <thead><tr><th scope="col" class="ov-period">节次</th>${dates}</tr></thead>
    <tbody>${periodRows}${clockRows}</tbody></table>`;
}

async function mountTimetable(){
  const host = $('#overview-timetable');
  if (!host) return;
  const heading = '<div class="ov-panel-head"><h2>课程表</h2>';
  host.innerHTML = heading + '</div><div class="ov-empty" role="status">正在读取课程表…</div>';
  try {
    const cal = await api('/api/timetable');
    const {lessons,study_sessions=[]}=cal;
    const hasStudy=study_sessions.length>0;
    if (!host.isConnected) return;
    const courseTitles = new Set([...lessons].sort((a,b)=>a.id-b.id).map(row=>timetableCourseKey(row.title)));
    // Step around the hue wheel to keep the first few course colors far apart.
    const courseColors = new Map([...courseTitles].map((title,i)=>[title,((165+i*137.508)%360).toFixed(1)]));
    const now = new Date();
    const today = now.getDay() || 7;
    const todayDate = Date.UTC(now.getFullYear(),now.getMonth(),now.getDate());
    const thisMonday = todayDate-(today-1)*TIMETABLE_DAY;
    const terms = [...new Set(lessons.map(row=>row.term).filter(Boolean))].sort().reverse();
    if (!terms.includes(TIMETABLE_VIEW.term)) TIMETABLE_VIEW.term = terms[0] || '';
    const datedView=hasStudy && (!terms.length || !TIMETABLE_VIEW.byTerm);
    host.innerHTML = heading + `<div class="row">
      <button type="button" class="act" data-start>${hasStudy?'调整自习':'安排学习时间'}</button>
      ${hasStudy?'<button type="button" class="ghost" data-clear>移除自习</button>':''}
      ${hasStudy&&terms.length?`<button type="button" class="ghost" data-mode>${datedView?'按学期查看':'按日期查看'}</button>`:''}
      <button type="button" class="ghost" id="lesson-import">导入教务课表</button>
      <button type="button" class="ghost" id="lesson-add">添加课程</button></div></div>
      ${terms.length&&!datedView?'<div class="row ov-term-controls"><label>学期 <select id="lesson-term">' +
        terms.map(term=>`<option value="${esc(term)}">${esc(term)}</option>`).join('')+
        '</select></label><label>周次 <select id="lesson-week"></select></label></div>':''}
      <div class="small muted" id="lesson-date-hint" hidden></div>
      <div data-calendar></div>`;
    $('#lesson-add',host).onclick = () => editTimetableLesson({weekday:today},host);
    $('#lesson-import',host).onclick = openTimetableImport;
    $('[data-start]',host).onclick=()=>openStudyPlanner();
    const mode=$('[data-mode]',host);
    if(mode)mode.onclick=()=>{TIMETABLE_VIEW.byTerm=datedView;mountTimetable();};
    if(hasStudy)$('[data-clear]',host).onclick=async()=>{
      if(await confirmBox('从课程表移除所有自习？','将移除 '+study_sessions.length+' 次自习及其排课偏好，保留所有教务课程。')){
        try{
          await studyPost('clear',{revision:cal.revision});
          TIMETABLE_VIEW.byTerm=false;
          TIMETABLE_VIEW.monday=null;
          await mountTimetable();
        }catch(e){toast(e.message);}
      }
    };
    const body=$('[data-calendar]',host);
    if(datedView){studyCalendar(body,cal);return;}
    body.innerHTML='<div class="ov-week-scroll" role="region" aria-label="课表" tabindex="0"></div>';
    const termSelect = $('#lesson-term',host), weekSelect = $('#lesson-week',host);
    const hint = $('#lesson-date-hint',host);
    const paint = () => {
      const term = TIMETABLE_VIEW.term;
      const rows = lessons.filter(row=>row.term===term);
      const dates = [...new Set(rows.map(row=>row.term_start_date).filter(Boolean))];
      const termStart = dates.length===1 ? Date.parse(dates[0]) : NaN;
      const dated = Number.isFinite(termStart);
      const currentWeek = dated ? Math.floor((todayDate-termStart)/(7*TIMETABLE_DAY))+1 : 0;
      const lastWeek = rows.reduce((last,row)=>Math.max(last,...row.weeks),1);
      const weekCount = lastWeek===1 && !rows.some(row=>row.weeks.length)
        ? Math.max(1,Math.min(currentWeek,60)) : lastWeek;
      const week = term ? Math.min(TIMETABLE_VIEW.weeks.get(term) ?? (dated ? Math.max(1,currentWeek) : 0),weekCount) : 0;
      const monday = !term ? thisMonday : dated && week>0 ? termStart+(week-1)*7*TIMETABLE_DAY : null;
      if (weekSelect){
        weekSelect.innerHTML = '<option value="0">全部周次</option>' +
          Array.from({length:weekCount},(_,i)=>`<option value="${i+1}">第 ${i+1} 周</option>`).join('');
        weekSelect.value = String(week);
      }
      hint.textContent = dates.length>1 ? '本学期的第 1 周日期不一致。统一后可显示日期。' :
        term && !dated ? '在课程详情中补填第 1 周周一后可显示日期。' :
        term && !week ? '选择具体周次后可查看日期。' : '';
      hint.hidden = !hint.textContent;
      const schedule = lessons.filter(row=>!row.term || row.term===term);
      const entries = schedule.filter(row=>!week || !row.weeks.length || row.weeks.includes(week));
      const nPeriods = schedule.reduce((last,row)=>Math.max(last,row.end_period || 0),12);
      if(hasStudy && monday===null){
        hint.hidden=false;
        hint.textContent+=' 自习按具体日期安排，请切换到「按日期查看」。';
      }
      $('.ov-week-scroll',host).innerHTML = hasStudy && monday!==null ?
        calendarGrid(cal,new Date(monday).toISOString().slice(0,10),false,entries) :
        timetableGrid(entries,nPeriods,monday,todayDate,week,courseColors);
      bindCalendarLessons(host,lessons);
    };
    if (termSelect){
      termSelect.value = TIMETABLE_VIEW.term;
      termSelect.onchange = () => { TIMETABLE_VIEW.term=termSelect.value; paint(); };
      weekSelect.onchange = () => { TIMETABLE_VIEW.weeks.set(TIMETABLE_VIEW.term,Number(weekSelect.value)); paint(); };
    }
    paint();
  } catch(error){
    if (!host.isConnected) return;
    host.innerHTML = heading + '<button type="button" class="ghost">重试</button></div>' +
      `<div class="ov-empty" role="status">${esc(error.message)}</div>`;
    $('button',host).onclick = mountTimetable;
  }
}

function openTimetableImport(){
  modal(`<h2>导入教务课表</h2><form id="school-timetable-form" class="ov-lesson-form" autocomplete="off">
    <label>读取方式<select name="mode"><option value="offline">上传 HAR 或 JSON</option>
      <option value="live">从华科 HUB 读取</option></select></label>
    <label id="school-timetable-file">课表文件<input name="file" type="file" accept=".har,.json,application/json"></label>
    <label id="school-timetable-curl" hidden>课表请求的 cURL (bash)
      <textarea name="curl" rows="3" autocomplete="off" spellcheck="false"></textarea>
      <small>登录教务并打开课表，在网络面板找到 getStudentScheduleByXqh 或 getStudentScheduleByzc，再复制 cURL (bash)。只在此窗口粘贴。</small></label>
    <label>学期<input name="term" placeholder="例如 2026-2027-1" maxlength="30">
      <small>在线、HAR 和原始 JSON 需要填写。已标注学期的标准课表可留空。</small></label>
    <label>第 1 周周一（选填）<input name="term_start_date" type="date"></label>
    <div id="school-timetable-result" aria-live="polite"></div>
    <div class="row ov-lesson-actions">
      <button type="button" class="ghost" id="school-timetable-close">关闭</button>
      <button type="submit" class="act">读取课表</button>
      <button type="button" class="act" id="school-timetable-save" hidden>导入到总览</button>
    </div></form>`);
  const form=$('#school-timetable-form'), result=$('#school-timetable-result',form);
  const submit=$('button[type=submit]',form), save=$('#school-timetable-save',form);
  let prepared = null;
  const alive = () => form.isConnected && $('#school-timetable-form')===form;
  const errorLine = text => { result.textContent=text; result.classList.add('console-error'); };
  form.elements.mode.onchange = () => {
    const live = form.elements.mode.value === 'live';
    $('#school-timetable-file',form).hidden=live;
    $('#school-timetable-curl',form).hidden=!live;
    form.elements.curl.value='';
  };
  $('#school-timetable-close',form).onclick=closeModal;
  form.onsubmit = async event=>{
    event.preventDefault();
    if (submit.disabled) return;
    const {mode,file,curl,term,term_start_date}=form.elements;
    const attachment = file.files[0];
    const request = {mode:mode.value,term:term.value,term_start_date:term_start_date.value};
    if (request.mode==='offline' && !attachment) return errorLine('请选择 HAR 或 JSON 文件。');
    if (attachment?.size>16*1024*1024 && request.mode==='offline') return errorLine('文件超过 16 MB，请只导出课表页的请求。');
    prepared=null;
    save.hidden=true;
    submit.disabled=true;
    result.classList.remove('console-error');
    result.textContent='正在读取教务课表…';
    try {
      const content = request.mode==='live' ? curl.value : await attachment.text();
      curl.value='';
      const preview = await api('/api/timetable/prepare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...request,content})});
      if (!alive()) return;
      prepared=preview;
      result.innerHTML = `<p>${esc([preview.school,preview.term].filter(Boolean).join(' · '))}
        · ${preview.courses} 门课 · ${preview.meetings} 条安排</p><ul class="ov-import-preview">${preview.rows.map(row=>
        `<li>${esc(WEEK_DAYS[row.weekday-1]+' · '+timetableSlot(row)+' · '+row.title)}</li>`).join('')}</ul>
        ${preview.warning_count ? '<p class="small muted">来源报告有解析提示，请核对课表预览。</p>' : ''}`;
      save.hidden=false;
    } catch(error){ if(alive()) errorLine(error.message); }
    finally{ submit.disabled=false; }
  };
  save.onclick = async () => {
    if (!prepared || save.disabled) return;
    save.disabled=submit.disabled=true;
    try {
      const done=await api('/api/timetable/import',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({import_id:prepared.id})});
      TIMETABLE_VIEW.term=done.term;
      if (alive()) closeModal();
      toast(done.message);
      if (CURRENT==='overview') await mountTimetable();
    } catch(error){ if(alive()) errorLine(error.message); }
    finally{ save.disabled=submit.disabled=false; }
  };
}

function editTimetableLesson(lesson,host){
  modal(`<h2>${lesson.id?'编辑课程':'添加课程'}</h2>
    <form id="lesson-form" class="ov-lesson-form">
      <label>课程名称<input name="title" required maxlength="100" value="${esc(lesson.title || '')}"></label>
      <div class="ov-lesson-when">
        <label>星期<select name="weekday">${WEEK_DAYS.map((day,i)=>`<option value="${i+1}" ${i+1===lesson.weekday?'selected':''}>${day}</option>`).join('')}</select></label>
        <label>开始<input name="start_time" type="time" value="${esc(lesson.start_time || '')}"></label>
        <label>结束<input name="end_time" type="time" value="${esc(lesson.end_time || '')}"></label>
      </div>
      <label>地点（选填）<input name="location" maxlength="120" value="${esc(lesson.location || '')}"></label>
      <details ${lesson.term || lesson.start_period || lesson.teacher || lesson.weeks?.length?'open':''}><summary>学期、节次与教师</summary>
        <div class="ov-lesson-when">
          <label>学期<input name="term" placeholder="例如 2026-2027-1" maxlength="30" value="${esc(lesson.term || '')}"></label>
          <label>开始节次<input type="number" name="start_period" min="1" max="30" value="${esc(lesson.start_period || '')}"></label>
          <label>结束节次<input type="number" name="end_period" min="1" max="30" value="${esc(lesson.end_period || '')}"></label>
        </div>
        <label>第 1 周周一<input type="date" name="term_start_date" value="${esc(lesson.term_start_date || '')}"></label>
        <label>上课周次<input name="weeks" placeholder="例如 1-4,6,8" value="${esc(timetableWeeks(lesson.weeks))}"></label>
        <label>教师<input name="teacher" maxlength="120" value="${esc(lesson.teacher || '')}"></label>
      </details>
      <label>备注（选填）<textarea name="notes" maxlength="500" rows="3">${esc(lesson.notes || '')}</textarea></label>
      <p class="small" id="lesson-error" role="alert" hidden></p>
      <div class="row ov-lesson-actions">
        ${lesson.id?'<button type="button" class="ghost" id="lesson-delete">删除课程</button>':''}
        <button type="button" class="ghost" id="lesson-cancel">取消</button>
        <button type="submit" class="act">保存</button>
      </div>
    </form>`);
  const form = $('#lesson-form'), remove = $('#lesson-delete',form);
  const controls = [...form.elements];
  const target = lesson.id ? {id:lesson.id,revision:lesson.revision} : {};
  const submit = async (action, payload) => {
    controls.forEach(control=>control.disabled=true);
    const errorLine = $('#lesson-error',form);
    errorLine.hidden = true;
    try {
      await api('/api/timetable/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if (form.isConnected && $('#lesson-form') === form) closeModal();
      if (host.isConnected) await mountTimetable();
    } catch(error){
      errorLine.textContent = error.message;
      errorLine.hidden = false;
    } finally {
      controls.forEach(control=>control.disabled=false);
    }
  };
  form.onsubmit = event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    try {
      submit('save',{...data,weekday:Number(data.weekday), start_period:Number(data.start_period)||null,
        end_period:Number(data.end_period)||null,weeks:parseTimetableWeeks(data.weeks),...target});
    } catch(error){
      const target = $('#lesson-error',form);
      target.textContent=error.message;
      target.hidden=false;
    }
  };
  $('#lesson-cancel',form).onclick = closeModal;
  if (remove) remove.onclick = async () => {
    // The existing confirmation dialog occupies the same modal.
    if (await confirmBox('删除课程？',`将从每周课程表移除「${lesson.title}」。`)){
      try {
        await api('/api/timetable/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(target)});
      } catch(error){ toast(error.message); }
      if (host.isConnected) await mountTimetable();
    } else if (host.isConnected) editTimetableLesson(lesson,host);
  };
  safeFocus(form.elements.title);
}
