// One calendar for weekly lessons and date-specific study sessions.
const STUDY_PLAN_PATH = '/api/timetable/study-schedule';
function studyIntent(text){
  const s=text.replace(/\s/g,'');
  if (/不要安排|取消|删除|清除|为什么|原理|如何实现|只想了解|仅查看/.test(s)) return false;
  return /(?:排进|放进|加到|排到|写入|写到|安排到).{0,6}(?:课程表|课表)/.test(s)&&/(?:学习|自习|复习|备考)/.test(s) ||
    /^(?:学习计划|学习表|学习时间表|自习计划|复习计划)$/.test(s) ||
    /(?:安排|排个|规划|排进课表|把课表排好|制[定订]|定制|做|生成|设计|调整|重排|定个|拟|想要).{0,42}(?:学习|自习|复习|备考)(?:计划|时间|安排|日程|表|时段|规划)|(?:帮我|为我|请)(?:安排|规划).{0,16}(?:学习|自习|复习|备考)[。！!吗？?]?$/.test(s) ||
    /(?:学习|自习|复习|备考)(?:时间|计划|日程|表).{0,12}(?:安排|规划|排一|调整|重排|怎么排)/.test(s);
}
function studyPost(action,body){
  return api(STUDY_PLAN_PATH+'/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
}
function studyOffset(iso,n){
  return new Date(Date.parse(iso)+86400000*n).toISOString().slice(0,10);
}
function studyStats(plan){
  const n=plan.slots.length, missing=plan.short.reduce((v,s)=>v+s.count,0);
  const mins=plan.slots.reduce((v,s)=>v+plan.preferences.subjects[s.subject].minutes,0);
  return '已排 '+n+' / '+(missing+n)+' 次 · '+(mins>=60?Math.floor(mins/60)+' 小时 ':'')+(mins%60?mins%60+' 分钟':'');
}
function studyMonday(day){
  return studyOffset(day,-(new Date(day).getUTCDay()+6)%7);
}
function studyCourseColors(cal){
  const keys=[...new Set([...cal.lessons,...cal.study_sessions].map(r=>timetableCourseKey(r.title)))];
  return new Map(keys.map((k,i)=>[k,((165+i*137.508)%360).toFixed(1)]));
}
function calendarGrid(cal, monday, preview=false, selected=null){
  const next=studyOffset(monday,7);
  const rows=selected || cal.lessons.filter(r=>{
    if(!r.term_start_date)return true;
    const day=studyOffset(monday,r.weekday-1);
    const week=1+Math.floor((Date.parse(day)-Date.parse(r.term_start_date))/604800000);
    return week>0 && (!r.weeks.length||r.weeks.includes(week));
  });
  const sessions=cal.study_sessions.filter(s=>s.date>=monday && s.date<next);
  const all=[...rows,...sessions];
  // Convert both kinds of event to intervals on one chronological grid. Keep
  // school period captions but split a period when it holds successive events.
  const start=r=>r.clock_start||r.start_time;
  const end=r=>r.clock_end||r.end_time;
  const timed=all.filter(start);
  const axis=[];
  const overlaps=(r,a,b)=>start(r)<b && end(r)>a;
  const boundaries=cal.bells.flat();
  // A 20-minute session shouldn't cut every 45-minute period into fragments.
  // Only split when consecutive events on the same day would share a cell.
  const edgeEvents=timed.filter(r=>!cal.bells.some(([a,b])=>overlaps(r,a,b)));
  const edges=[...new Set([...boundaries,...edgeEvents.flatMap(r=>[start(r),end(r)])])].sort();
  for(let i=0;i<edges.length-1;i++){
    const a=edges[i], b=edges[i+1];
    const period=cal.bells.findIndex(([x,y])=>a>=x&&a<y)+1;
    if(!period&&!edgeEvents.some(r=>overlaps(r,a,b)))continue;
    const events=timed.filter(r=>overlaps(r,a,b));
    const cuts=events.filter(r=>start(r)>a && events.some(q=>
      q.weekday===r.weekday && end(q)<=start(r))).map(start);
    const marks=[...new Set([a,...cuts,b])].sort();
    for(let j=0;j<marks.length-1;j++){
      const x=marks[j],y=marks[j+1];
      const label=period&&!j?timetablePeriodName(period):'';
      axis.push({period,label,start:x,end:y,events:events.filter(r=>overlaps(r,x,y))});
    }
  }
  const lastPeriod=Math.max(cal.bells.length,...all.filter(r=>!start(r)).map(r=>r.end_period));
  for(let i=cal.bells.length+1;i<=lastPeriod;i++)axis.push({label:timetablePeriodName(i),period:i});
  const entries=all.map(r=>{
    const positions=axis.flatMap((col,i)=>(start(r)?col.events?.includes(r):
      col.period>=r.start_period&&col.period<=r.end_period)?[i+1]:[]);
    return {...r,original:r,preview,start_period:positions[0],end_period:positions.at(-1)};
  });
  return timetableGrid(entries,axis.length,Date.parse(monday),Date.parse(cal.today),1,studyCourseColors(cal),axis);
}
function studyCalendar(host,cal,preview=false){
  const first=cal.study_sessions[0]?.date||cal.today;
  const current=studyMonday(cal.today);
  const upcoming=cal.study_sessions.find(s=>s.date>=cal.today)?.date;
  let monday=studyMonday(preview?first:(TIMETABLE_VIEW.monday || upcoming || cal.today));
  const paint=()=>{
    if(!preview)TIMETABLE_VIEW.monday=monday;
    const until=studyOffset(monday,6);
    const clashes=cal.study_sessions.filter(r=>r.conflict);
    host.innerHTML=`<div class="sp-week">
      <button type="button" class="ghost" data-week="-1" aria-label="上一周">‹</button>
      <strong>${monday} 至 ${until.slice(5)}</strong>
      <button type="button" class="ghost" data-week="1" aria-label="下一周">›</button>
      <button type="button" class="ghost" data-week="today" ${current===monday?'disabled':''}>本周</button>
      <button type="button" class="ghost" data-week="first" ${studyMonday(first)===monday?'disabled':''}>首次自习</button>
      <span class="small muted">本周自习 ${cal.study_sessions.filter(s=>s.date>=monday&&s.date<=until).length} 次</span>
      </div>
      ${cal.changed?`<div class="sp-warn">课程已有变化。${clashes.length?
          `有 ${clashes.length} 次自习与课程或预留时间冲突。<button type="button" class="ghost" data-week="conflict">查看冲突</button>`:
          '当前自习与课程没有冲突。'}可点「调整自习」重新排课。</div>`:''}
      <div class="ov-week-scroll" role="region" aria-label="课表" tabindex="0">${calendarGrid(cal,monday,preview)}</div>
      ${cal.lessons.some(r=>r.estimated)?'<p class="small muted">标有「约」的上课时间由节次估算，实际时间以学校作息为准。</p>':''}`;
    host.querySelectorAll('[data-week]').forEach(b=>b.onclick=()=>{
      const val=b.dataset.week;
      monday=val==='today'?current:val==='first'?studyMonday(first):val==='conflict'?studyMonday(clashes[0].date):studyOffset(monday,7*Number(val));
      paint();
    });
    if(!preview)bindCalendarLessons(host,cal.lessons);
  };
  paint();
}
function bindCalendarLessons(box,lessons){
  box.querySelectorAll('[data-lesson]').forEach(button=>button.onclick=()=>{
    const lesson=lessons.find(row=>row.id===Number(button.dataset.lesson));
    if(lesson)editTimetableLesson(lesson,$('#overview-timetable'));
  });
}
async function showStudyTimetable(day){
  TIMETABLE_VIEW.byTerm=false;
  TIMETABLE_VIEW.monday=day||null;
  if(CURRENT!=='overview')await go('overview');
  else await mountTimetable();
  requestAnimationFrame(()=>$('#overview-timetable')?.scrollIntoView({block:'start'}));
}
async function mountStudySchedule(){
  const mini=$('#console-study-plan');
  if(!mini)return;
  try{
    const {plan}=await api(STUDY_PLAN_PATH);
    if(!mini.isConnected)return;
    mini.innerHTML=`<button type="button" class="ghost">安排学习时间</button>${plan?'<button type="button" class="ghost" data-sp-view>查看课程表 →</button>':''}`;
    $('button',mini).onclick=()=>openStudyPlanner();
    const view=$('[data-sp-view]',mini);
    if(view)view.onclick=()=>showStudyTimetable();
  }catch(e){if(mini.isConnected)mini.textContent=e.message;}
}

function studyDefaults(state,request){
  const p=state.plan?.preferences || {start:state.today,weeks:2,subjects:[],prefer:'any',limit:2,gap:15,buffer:20,
    weekend:'none',off:[]};
  if(!p.weekend){
    const prior=new Set((p.windows||[]).flatMap(w=>w.days));
    p.weekend=prior.has(6)?prior.has(7)?'both':'sat':prior.has(7)?'sun':'none';
  }
  delete p.windows;
  delete p.periods;
  if(p.start<state.today) p.start=state.today;
  const names=SUBJ.list.map(s=>s.name).filter(n=>request.includes(n)&&!SUBJ.list.some(s=>s.name!==n&&s.name.includes(n)&&request.includes(s.name)&&!request.replaceAll(s.name,'').includes(n)));
  if(names.length||!p.subjects.length) p.subjects=(names.length?names:[subjCurName()]).map(name=>
    p.subjects.find(s=>s.name===name)||{name,times:3,minutes:45,priority:2,goal:'巩固基础'});
  const n=tok=>Number(tok)||'一二三四五六七'.indexOf(tok)+1;
  const freq=request.match(/每(?:周|星期)\s*([1-7一二三四五六七])\s*[次天]/);
  const duration=request.match(/每次\s*(\d+)\s*(分钟|小时)/);
  for(const s of p.subjects){
    if(freq) s.times=n(freq[1]);
    if(duration) s.minutes=Number(duration[1])*(duration[2]==='小时'?60:1);
  }
  if(/周末.{0,3}(?:不学|不排|不安排|休息|留空)/.test(request))p.weekend='none';
  else if(/只(?:加|在|安排)?周六/.test(request))p.weekend='sat';
  else if(/只(?:加|在|安排)?周日/.test(request))p.weekend='sun';
  else if(/周末(?:也|可|可以|要)?(?:学习|复习|自习|安排)/.test(request))p.weekend='both';
  return p;
}
async function openStudyPlanner(request=''){
  const page=CURRENT;
  let state;
  try{state=await api(STUDY_PLAN_PATH);}catch(e){toast(e.message);return;}
  if(CURRENT!==page) return;
  const p=studyDefaults(state,request);
  const steps=['学科与目标','学习节奏','排课偏好','预览课程表'];
  let step=0,preview=null,locked=false;
  const opts=(values,current)=>values.map(([k,v])=>`<option value="${esc(k)}" ${k===current?'selected':''}>${esc(v)}</option>`).join('');
  const close=()=>{if(!locked)closeModal();};
  modal('<div id="sp-planner"></div>');
  const root=$('#sp-planner');
  const error=msg=>{const el=$('[data-msg]',root);el.textContent=msg;el.hidden=false;el.scrollIntoView({block:'nearest'});};
  const add=name=>{
    if(!name.trim())return error('请填写学科名称。');
    if(p.subjects.some(s=>s.name===name.trim()))return error('这门学科已选。');
    if(p.subjects.length>=12)return error('一次最多规划 12 门学科。');
    p.subjects.push({name:name.trim(),times:3,minutes:45,priority:2,goal:'巩固基础'});paint();
  };
  function weekendState(){
    const key=p.weekend;
    root.querySelectorAll('[data-weekend]').forEach(b=>b.setAttribute('aria-pressed',String(key===b.dataset.weekend)));
  }
  function body(){
    if(step===0) return `<h3>这段时间想学什么？</h3>
      <p class="muted small">可以多选。每门课都能设置自己的目标、频率和优先级。</p>
      <div class="sp-wrap">${SUBJ.list.map(s=>`<button type="button" class="ghost" data-pick="${esc(s.name)}" aria-pressed="${p.subjects.some(c=>c.name===s.name)}">${esc(s.name)}</button>`).join('')}</div>
      <div class="sp-line"><input placeholder="其他学科或考试，如英语六级" maxlength="100" id="sp-custom"><button type="button" class="ghost" data-add>添加</button></div>
      <datalist id="sp-goals">${['巩固基础','预习新课','考前冲刺','刷题与订正','背诵记忆','整理笔记'].map(x=>'<option value="'+x+'"></option>').join('')}</datalist>
      ${p.subjects.map((s,i)=>`<div class="sp-box"><div class="sp-title"><strong>${esc(s.name)}</strong><button type="button" class="ghost" data-remove="${i}">移除</button></div>
        <div class="sp-grid"><label>具体目标 · 可直接改写<input list="sp-goals" data-field="goal" data-idx="${i}" maxlength="100" placeholder="如完成第 9 章习题" value="${esc(s.goal)}"></label>
        <label>时间不够时<select data-field="priority" data-idx="${i}">${opts([[3,'优先保留'],[2,'正常安排'],[1,'有空再学']],s.priority)}</select></label></div></div>`).join('')}`;
    if(step===1) return `<h3>从哪天开始，计划坚持多久？</h3>
      <div class="sp-grid"><label>开始日期<input type="date" required data-key="start" min="${state.today}" value="${p.start}"></label>
      <label>持续周数<input type="number" required min="1" max="16" data-key="weeks" value="${p.weeks}"></label></div>
      <h3>每门课，一周想学几次？</h3><p class="small muted">从起始日算起，每 7 天为一周。同一学科每天最多一次，尽量分散安排。</p>
      ${p.subjects.map((s,i)=>`<div class="sp-box"><strong>${esc(s.name)}</strong>
       <div class="sp-grid"><label>每周次数<input type="number" min="1" max="7" required data-field="times" data-idx="${i}" value="${s.times}"></label>
       <label>每次多少分钟<input type="number" min="10" max="240" required data-field="minutes" data-idx="${i}" value="${s.minutes}"></label></div></div>`).join('')}
      <div class="sp-grid"><label>每天最多安排几次<input required type="number" min="1" max="5" data-key="limit" value="${p.limit}"></label>
       <label>两次学习之间休息几分钟<input required type="number" min="0" max="120" data-key="gap" value="${p.gap}"></label></div>
      <label>一周怎么安排更适合你？<select data-key="rhythm">${opts([['spread','分散到不同日期，减轻单日负担'],['compact','尽量集中到几天，留出完整休息日']],p.rhythm||'spread')}</select></label>
      <div class="sp-hint" data-total></div>`;
    if(step===2) return `<h3>周末也想安排学习吗？</h3>
      <div class="sp-wrap">${[['none','周末休息'],['sat','只加周六'],['sun','只加周日'],['both','周末两天都可排']].map(([k,v])=>`<button type="button" class="ghost" data-weekend="${k}">${v}</button>`).join('')}</div>
      <div class="sp-hint">${state.lessons?'已读取 '+state.lessons+' 条课程记录，自动寻找课间和课后的空档。':'课程表还没有课程，将先按默认作息安排。'}<br>在 08:00–12:00、14:00–18:00 和 19:00–22:00 内排自习，避开午休和晚饭。</div>
      <div class="sp-grid"><label>优先安排在<select data-key="prefer">${opts([['any','都可以'],['am','上午'],['pm','下午'],['night','晚上']],p.prefer)}</select></label>
      <label>上课前后各预留几分钟<input required type="number" min="0" max="120" data-key="buffer" value="${p.buffer}"></label></div>
      <h3>还有哪天想休息？（可选）</h3>
      <div class="sp-line"><input type="date" id="sp-off" aria-label="休息日" min="${p.start}" max="${studyOffset(p.start,p.weeks*7-1)}"><button type="button" class="ghost" data-off>添加休息日</button></div>
      <div class="sp-wrap">${p.off.map(d=>`<button type="button" class="ghost" data-undo="${d}">${d} ×</button>`).join('')}</div>
`;
    const plan=preview.plan;
    return `<h3>${studyStats(plan)}</h3><p class="small muted">共 ${p.weeks} 周 · 上课前后各留 ${p.buffer} 分钟 · 学习间隔至少 ${p.gap} 分钟</p>
      ${plan.notes.map(n=>'<div class="sp-hint">'+esc(n)+'</div>').join('')}
      ${plan.short.length?`<p class="sp-warn">有 ${plan.short.reduce((a,x)=>a+x.count,0)} 次未排下，涉及第 ${[...new Set(plan.short.map(x=>x.week))].join('、')} 周。可以返回调整，或仅保存已排时段。</p>`:''}
      <p class="small muted">${state.plan?'写入后会替换此前安排的自习，保留原有课程。':'自习会直接写入总览的课程表。'}</p>
      <div data-calendar></div>`;
  }
  function total(){
    if(step!==1)return;
    const count=p.subjects.reduce((v,s)=>v+s.times,0),mins=p.subjects.reduce((v,s)=>v+s.times*s.minutes,0);
    $('[data-total]',root).textContent='每周目标 · '+count+' 次，共 '+Math.floor(mins/60)+' 小时 '+(mins%60?mins%60+' 分钟':'')+
        (count>p.limit*7?' · 超出每日次数限制，可返回调整。':'');
  }
  function paint(){
    root.innerHTML=`<div class="sp-title"><h2 tabindex="-1">安排学习时间</h2><button type="button" class="ghost" data-close aria-label="关闭">✕</button></div>
      <div class="sp-steps">${steps.map((label,i)=>`<span class="${i===step?'active':i<step?'passed':''}">${i+1} ${label}</span>`).join('')}</div>
      <form><div class="sp-body">${body()}</div>
      <div class="sp-warn" role="alert" hidden data-msg></div>
      <footer><button type="button" class="ghost" data-back>${step?'上一步':'取消'}</button><button type="submit" class="act" ${step===3&&!preview.plan.slots.length?'disabled':''}>${step<2?'下一步':step===2?'自动排课并预览':'写入课程表'}</button></footer></form>`;
    if(step===3) studyCalendar($('[data-calendar]',root),preview.calendar,true);
    total();
    weekendState();
    $('#modal').scrollTop=0;
  }
  root.oninput=e=>{
    const el=e.target,d=el.dataset;
    if(d.key) p[d.key]=el.type==='number'?Number(el.value):el.value;
    if(d.field)p.subjects[d.idx][d.field]=['number','select-one'].includes(el.type)?Number(el.value):el.value;
    total();
  };
  root.onclick=e=>{
    const b=e.target.closest('button[type=button]');
    if(!b||locked||!root.contains(b))return;
    const d=b.dataset;
    if('week' in d || b.closest('[data-calendar]'))return;
    if('close' in d)return close();
    if('back' in d){if(step===0)return close();step--;}
    if(d.pick){
      const i=p.subjects.findIndex(s=>s.name===d.pick);
      if(i<0)return add(d.pick);
      p.subjects.splice(i,1);
    }
    if('add' in d)return add($('#sp-custom',root).value);
    if('remove' in d)p.subjects.splice(+d.remove,1);
    if('weekend' in d){p.weekend=d.weekend;weekendState();return;}
    if('off' in d){
      const el=$('#sp-off',root);
      if(!el.value||!el.checkValidity())return error('请选择计划范围内的休息日。');
      p.off=[...new Set([...p.off,el.value])].sort();
    }
    if(d.undo)p.off=p.off.filter(day=>day!==d.undo);
    paint();
  };
  root.onsubmit=async e=>{
    e.preventDefault();
    if(locked)return;
    if(step===0&&$('#sp-custom',root).value.trim())return add($('#sp-custom',root).value);
    if(!p.subjects.length)return error('请先选择或添加学科。');
    if(step<2){
      if(step===1)p.off=p.off.filter(d=>d>=p.start&&d<studyOffset(p.start,p.weeks*7));
      step++;paint();return;
    }
    locked=true;
    const btn=$('[type=submit]',root);
    btn.disabled=true;
    try{
      if(step===2){
        preview=await studyPost('preview',{preferences:p,revision:state.revision});
        if(root.isConnected){step++;paint();}
      }else{
        await studyPost('save',{preferences:p,revision:state.revision,token:preview.token});
        if(!root.isConnected)return;
        closeModal();toast('自习已写入课程表。');
        await showStudyTimetable(preview.plan.slots[0].day);
      }
    }catch(err){if(root.isConnected)error(err.message);}
    finally{locked=false;btn.disabled=false;}
  };
  paint();
}
