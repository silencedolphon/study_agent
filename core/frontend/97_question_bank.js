const Q_BANK_ALL = 'all-chapters';
const Q_BANK_VIEW = {subject:'', source:'', chapter:null, kind:null, offset:0, tags:[]};
function questionBankApi(subject, path='', values={}){
  return api('/api/question-bank' + path + '?' + new URLSearchParams({subject, ...values}));
}

function questionBankPost(subject, path, values){
  return api('/api/question-bank/' + path, {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({subject, ...values})});
}

async function viewQuestionBank(subject, tabs){
  if (Q_BANK_VIEW.subject !== subject) Object.assign(Q_BANK_VIEW, {subject, source:'', chapter:null, kind:null, offset:0, tags:[]});
  $('#view').innerHTML = tabs + `<div class="card" id="question-bank">
    <h2>题库</h2>
    <div class="qb-scope">
      <label>资料来源 <select id="qb-browse-source"></select></label>
      <label>章节 <select id="qb-chapter"></select></label>
    </div>
    <div id="qb-type-grid" class="qb-type-grid" role="group" aria-label="题型"></div>
    <div class="row qb-list-heading" hidden>
      <h3 id="qb-list-title"></h3>
      <button class="ghost" id="qb-tag-build" hidden>研判本章考点</button>
    </div>
    <div id="qb-exam-tools" class="row" hidden>
      <details id="qb-tag-filter"><summary>考点筛选</summary><div id="qb-tag-options"></div></details>
      <details id="qb-tag-distribution"><summary>考点分布</summary><div id="qb-tag-counts"></div></details>
    </div>
    <div id="qb-questions"></div><div id="qb-pages" class="row"></div>
    <details id="qb-management" class="qb-management">
      <summary>摘题与数据管理</summary>
      <p class="small muted">在操作台描述要摘取的章节和资料，由子代理读取原件。</p>
      <button class="act" type="button" id="qb-coach">打开操作台摘题</button>
      <div class="row" aria-label="题库数据管理">
        <button class="ghost" type="button" id="qb-clear-questions" style="color:var(--bad)">清除摘题数据</button>
        <button class="ghost" type="button" id="qb-clear-exam-tags" style="color:var(--bad)">清除考点数据</button>
      </div>
    </details></div>`;
  const host = $('#question-bank');
  const chapterSelect = $('#qb-chapter', host);
  const sourceSelect = $('#qb-browse-source', host), typeGrid = $('#qb-type-grid', host);
  const questionsHost = $('#qb-questions', host);
  const pagesHost = $('#qb-pages', host), listTitle = $('#qb-list-title', host);
  const management = $('#qb-management', host);
  const current = () => host.isConnected && SUBJ.cur === subject && CURRENT === 'docs' && DOCS_TAB === 'bank';
  const key = value => value || 'unassigned';
  const selectedChapter = () => Q_BANK_VIEW.chapter && Q_BANK_VIEW.chapter !== Q_BANK_ALL;
  const sourceFilter = () => Q_BANK_VIEW.source ? {source_id:Q_BANK_VIEW.source} : {};
  const examBuild = $('#qb-tag-build', host);
  let displayRequest = 0, catalogRequest = 0;
  $('#qb-coach', host).onclick = () => coachGo('questions', selectedChapter() ? Q_BANK_VIEW.chapter : null);
  examBuild.onclick = () => {
    if (selectedChapter()) coachGo('exam', Q_BANK_VIEW.chapter);
  };
  const clearQuestions = $('#qb-clear-questions', host);
  const clearExamTags = $('#qb-clear-exam-tags', host);

  async function clearBankData(scope){
    const questions = scope === 'questions';
    const title = questions ? '清除摘题数据' : '清除考点数据';
    clearQuestions.disabled = clearExamTags.disabled = true;
    try {
      const report = await questionBankPost(subject, 'clear', {scope, dry_run:true});
      if (!current()) return;
      const counts = report.counts;
      if (!Object.values(counts).some(Boolean)) return toast('当前学科没有可清除的数据');
      const tags = Number(counts.question_exam_tag || 0);
      const message = questions
        ? `将永久删除当前学科的 ${Number(counts.question_bank_items || 0)} 条摘题记录、${tags} 条考点记录，以及关联的答案和生成缓存。原资料与入库切块保留。`
        : `将永久删除当前学科的 ${tags} 条考点记录，连同人工锁定的标签、章节词表、生成记录和缓存。题目和答案保留。`;
      if (!await confirmBox(title + '？', message + ' 此操作不可撤销。') || !current()) return;
      await questionBankPost(subject, 'clear', {scope, confirmed:true, expected:counts});
      if (!current()) return;
      Q_BANK_VIEW.tags = [];
      if (questions){
        Q_BANK_VIEW.chapter = null;
        Q_BANK_VIEW.source = '';
        Q_BANK_VIEW.kind = null;
        $('#qb-exam-tools', host).hidden = true;
        examBuild.hidden = true;
      }
      await load(false, true);
      toast(title + '完成');
    } catch(error){ if (current()) toast(error.message); }
    finally { clearQuestions.disabled = clearExamTags.disabled = false; }
  }
  clearQuestions.onclick = () => clearBankData('questions');
  clearExamTags.onclick = () => clearBankData('exam_tags');

  function tagChip(meta){
    if (meta.status === 'generating') return '<span class="badge" aria-live="polite">生成中…</span>';
    const title = meta.status === 'done' ? meta.tag + (meta.locked ? ' · 人工锁定' : '') :
      (meta.status === 'failed' ? '待人工确认 · ' + (meta.failure_reason || '可重试') : '生成或编辑考点');
    const text = meta.status === 'done' ? meta.tag : meta.status === 'failed' ? '待确认' : '考点';
    return `<button class="badge qb-exam-chip ${meta.status === 'failed' ? 'warn' : ''}" type="button"
      title="${esc(title)}" aria-label="${esc(title)}">${esc(text)}${meta.locked ? ' <span aria-hidden="true">🔒</span>' : ''}</button>`;
  }

  function tagEditor(item){
    const tag = item.exam_tag || {};
    modal(`<h2>题目考点</h2>
      ${tag.failure_reason ? `<p class="sub">${esc(tag.failure_reason)}</p>` : ''}
      ${tag.model_label ? `<p class="sub">模型返回 ${esc(tag.model_label)}</p>` : ''}
      <label>考法短语 <input id="qb-edit-tag" maxlength="10" value="${esc(tag.status === 'done' ? tag.tag : (tag.suggested_tag || ''))}" placeholder="4–10 个字符"></label>
      <p><label><input id="qb-edit-lock" type="checkbox" ${tag.source !== 'manual' || tag.locked ? 'checked' : ''}> 人工锁定</label></p>
      <div class="row"><button class="act" id="qb-edit-save">保存</button>
        <button class="ghost" id="qb-edit-close">取消</button></div>`);
    $('#qb-edit-close').onclick = closeModal;
    $('#qb-edit-save').onclick = async event => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await questionBankPost(subject, 'tags/edit',
          {id:item.id, tag:$('#qb-edit-tag').value, locked:$('#qb-edit-lock').checked});
        closeModal();
        await displayQuestions(false, true);
      } catch(error){ toast(error.message); }
      finally { button.disabled = false; }
    };
  }

  function attachTag(slot, item){
    const meta = item.exam_tag || {status:'pending'};
    const markup = tagChip(meta);
    if (slot.dataset.markup === markup) return;
    slot.dataset.markup = markup;
    slot.dataset.status = meta.status;
    slot.innerHTML = markup;
    const button = $('button', slot);
    if (button) button.onclick = () => tagEditor(item);
  }

  function attachAnswer(slot, item){
    const answer = questionBankAnswerMarkup(item);
    const content = answer ? `<details><summary>查看${answer.label}</summary>${answer.body}</details>` : '';
    if (slot.dataset.content === content) return;
    const opened = $('details', slot)?.open;
    slot.dataset.content = content;
    slot.innerHTML = content;
    if (opened && $('details', slot)) $('details', slot).open = true;
    bindQuestionBankSources(slot);
  }

  function paintDistribution(data){
    const tools = $('#qb-exam-tools', host);
    const stats = data.exam_distribution;
    tools.hidden = !stats || !Q_BANK_VIEW.chapter;
    if (!stats || tools.hidden) return;
    const options = $('#qb-tag-options', host);
    const labels = stats.labels || [];
    options.innerHTML = labels.length ? labels.map(row => `<label>
      <input type="checkbox" value="${esc(row.tag)}" ${Q_BANK_VIEW.tags.includes(row.tag) ? 'checked' : ''}>
      ${esc(row.tag)} · ${Number(row.count)}</label>`).join('') : '<span class="sub">暂无考点</span>';
    if (Q_BANK_VIEW.tags.length) options.insertAdjacentHTML('beforeend', '<button class="text-btn" type="button">清除筛选</button>');
    options.onchange = () => {
      Q_BANK_VIEW.tags = [...options.querySelectorAll('input:checked')].map(input => input.value);
      displayQuestions(true).catch(error => toast(error.message));
    };
    const clear = $('button', options);
    if (clear) clear.onclick = () => {
      Q_BANK_VIEW.tags = [];
      displayQuestions(true).catch(error => toast(error.message));
    };
    $('#qb-tag-filter summary', host).textContent = Q_BANK_VIEW.tags.length ? `考点筛选（${Q_BANK_VIEW.tags.length}）` : '考点筛选';
    const countRows = group => (group.labels || []).map(row => `<div>
      ${esc(row.tag)} · ${Number(row.count)} 题 · ${Math.round(row.count * 100 / Math.max(group.total, 1))}%</div>`).join('');
    $('#qb-tag-counts', host).innerHTML = `<p class="sub">${Q_BANK_VIEW.chapter === Q_BANK_ALL ? '全库' : '本章'}
      ${Number(stats.total)} 题 · 待确认 ${Number(stats.failed)} · 未生成 ${Number(stats.pending)}</p>` + countRows(stats) +
      (stats.chapters || []).map(chapter => `<details><summary>${esc(chapter.name)} · ${Number(chapter.total)} 题</summary>
        ${countRows(chapter) || '<span class="sub">暂无考点</span>'}</details>`).join('');
  }

  function chapterOptions(chapters){
    return chapters.map(ch => `<option value="${esc(ch.key)}">${esc(ch.label)} · ${esc(ch.source)}</option>`).join('');
  }

  function paintTypes(data){
    const types = data.question_types || [];
    const focused = typeGrid.contains(document.activeElement) ? document.activeElement.dataset.qbType : '';
    const markup = types.map(type => `<button type="button" class="qb-type" data-qb-type="${esc(type.key)}"
      aria-pressed="${type.key === data.selected_type}">
      <span>${esc(type.label)}</span><span class="qb-type-count">${Number(type.count)} 题</span></button>`).join('');
    if (typeGrid.dataset.markup !== markup){
      typeGrid.dataset.markup = markup;
      typeGrid.innerHTML = markup;
      if (focused) safeFocus([...typeGrid.children].find(button => button.dataset.qbType === focused));
    }
    const selection = types.find(type => type.key === data.selected_type);
    listTitle.closest('.qb-list-heading').hidden = !types.length;
    listTitle.textContent = selection ? `${selection.label} · ${selection.count} 题` : '题目';
  }

  typeGrid.onclick = event => {
    const button = event.target.closest('[data-qb-type]');
    if (!button || Q_BANK_VIEW.kind === button.dataset.qbType) return;
    Q_BANK_VIEW.kind = button.dataset.qbType;
    displayQuestions(true).catch(error => toast(error.message));
  };

  function paintPages(count, offset){
    pagesHost.innerHTML = count > 40 || offset ? `
      <button class="ghost" id="qb-prev" ${offset ? '' : 'disabled'}>上一页</button>
      <span class="small muted">${Math.floor(offset/40)+1} / ${Math.ceil(count/40)} 页</span>
      <button class="ghost" id="qb-next" ${offset+40 < count ? '' : 'disabled'}>下一页</button>` : '';
    for (const [id, delta] of [['qb-prev',-40],['qb-next',40]]){
      const button = $('#' + id, pagesHost);
      if (button) button.onclick = () => { Q_BANK_VIEW.offset += delta; displayQuestions().catch(e => toast(e.message)); };
    }
  }

  async function displayQuestions(reset=false, patchTags=false){
    if (reset) Q_BANK_VIEW.offset = 0;
    const requested = Q_BANK_VIEW.chapter, offset = Q_BANK_VIEW.offset;
    const requestedSource = Q_BANK_VIEW.source, requestedType = Q_BANK_VIEW.kind || 'auto';
    const request = ++displayRequest;
    if (requested === null){
      paintTypes({});
      paintPages(0, 0);
      $('#qb-exam-tools', host).hidden = true;
      questionsHost.innerHTML = '<div class="empty">这里还没有摘取的题目。</div>';
      return;
    }
    const tags = JSON.stringify(Q_BANK_VIEW.tags);
    const data = await questionBankApi(subject, '',
      {chapter:key(requested), ...sourceFilter(), question_type:requestedType, offset, tags});
    if (!current() || request !== displayRequest || requested !== Q_BANK_VIEW.chapter ||
        requestedSource !== Q_BANK_VIEW.source || offset !== Q_BANK_VIEW.offset) return;
    Q_BANK_VIEW.kind = data.selected_type || null;
    paintDistribution(data);
    paintTypes(data);
    examBuild.hidden = !selectedChapter();
    const count = data.filtered_count || 0;
    const lastOffset = Math.floor(Math.max(count - 1, 0) / 40) * 40;
    if (offset > lastOffset){
      Q_BANK_VIEW.offset = lastOffset;
      return displayQuestions();
    }
    paintPages(count, offset);
    const context = JSON.stringify([requested, requestedSource, data.selected_type, offset, tags]);
    const slots = [...questionsHost.querySelectorAll('[data-qb-tag-slot]')];
    if (patchTags && questionsHost.dataset.context === context && slots.length === data.items.length &&
        slots.every((slot, i) => slot.dataset.qbTagSlot === data.items[i].id)){
      slots.forEach((slot, i) => {
        attachTag(slot, data.items[i]);
        attachAnswer($('[data-qb-answer-slot]', slot.closest('.qbank-item')), data.items[i]);
      });
      return;
    }
    const open = new Set([...questionsHost.querySelectorAll('details.qbank-item[open]')].map(row => row.dataset.question));
    const scrollTop = document.scrollingElement?.scrollTop;
    const rows = data.items.map(item => `<details class="qbank-item" data-question="${esc(item.id)}" ${open.has(item.id) ? 'open' : ''}>
      <summary>${requested === Q_BANK_ALL ? `<span class="qb-item-chapter">${esc(item.chapter_name)}</span>` : ''}
      ${mdInline(item.stem.split('\n')[0].slice(0, 110))}${item.incomplete ? ' <span class="badge warn">原题待核对</span>' : ''}</summary>
      ${questionBankPromptMarkup(item)}
      ${questionBankOptionMarkup(item)}
      ${item.fidelity_flags?.includes('image_options_kept_as_group') ? '<p class="small muted">选项图按原页成组保留。</p>' : ''}
      ${item.fidelity_flags?.includes('source_answer_not_located') ? '<p class="small muted">未找到可确认的原文答案。</p>' : ''}
      ${item.coach_workbook ? `<p class="small muted">原书第 ${esc(item.coach_workbook.chapter)} 章 · ${esc(item.coach_workbook.heading)}${item.coach_workbook.shared_label ? ` · 共用选项 ${esc(item.coach_workbook.shared_label)}` : ''}</p>` : ''}
      ${item.coach_workbook?.visual_transcription ? '<p class="small muted">原图转录，可打开裁片核对。</p>' : ''}
      ${item.coach_workbook?.answer_status === 'absent' && !item.answer ? '<p class="small muted">未在原书答案页找到对应答案。</p>' : ''}
      ${item.fidelity_flags?.some(flag => flag === 'source_text_unavailable' || flag === 'source_answer_text_unavailable') ?
        '<p class="small muted">部分图形或公式没有可核对的文字，已保留出处。</p>' : ''}
      <div data-qb-answer-slot></div>
      ${item.coach_refs?.length ? '<div class="coach-refs">' + coachSourceMarkup(item.coach_refs) + '</div>' : ''}
      <p class="small muted"><button class="text-btn" data-qb-source="${Number(item.doc_id)}">来源 · ${esc(item.title)}</button> ${item.refs.map(ref => `<button class="text-btn" data-qb-chunk="${Number(ref.chunk_id)}">${esc(ref.ref || '查看出处')}</button>`).join(' ')}</p>
      <div class="row"><label>移到章节 <select aria-label="移到章节"><option value="">待归章</option>${chapterOptions(data.chapters)}</select></label>
      <button class="ghost" data-qb-assign="${esc(item.id)}">保存章节</button></div><div class="qb-exam-slot" data-qb-tag-slot="${esc(item.id)}"></div></details>`).join('');
    questionsHost.dataset.context = context;
    questionsHost.innerHTML = rows || '<div class="empty">当前筛选范围内没有这类题目。</div>';
    questionsHost.querySelectorAll('[data-qb-tag-slot]').forEach((slot, i) => attachTag(slot, data.items[i]));
    questionsHost.querySelectorAll('[data-qb-answer-slot]').forEach((slot, i) => attachAnswer(slot, data.items[i]));
    if (patchTags && scrollTop != null) document.scrollingElement.scrollTop = scrollTop;
    bindQuestionBankSources(questionsHost);
    questionsHost.querySelectorAll('[data-qb-assign]').forEach((button, i) => {
      const select = $('select', button.closest('.qbank-item'));
      select.value = data.items[i].chapter;
      button.onclick = async () => {
        button.disabled = true;
        try {
          await questionBankPost(subject, 'assign', {id:button.dataset.qbAssign, chapter:select.value});
          await load(false, true);
        } catch(e){ toast(e.message); }
        finally { button.disabled = false; }
      };
    });
  }

  async function load(init=false, reset=false){
    const request = ++catalogRequest;
    const data = await questionBankApi(subject, '', sourceFilter());
    if (!current() || request !== catalogRequest) return;
    const sourceOptions = data.browse_sources || [];
    if (Q_BANK_VIEW.source && !sourceOptions.some(doc => String(doc.id) === Q_BANK_VIEW.source)){
      Q_BANK_VIEW.source = '';
      Q_BANK_VIEW.kind = null;
      return load(init, true);
    }
    sourceSelect.innerHTML = '<option value="">全部资料</option>' + sourceOptions.map(doc =>
      `<option value="${Number(doc.id)}">${esc(doc.category)} · ${esc(doc.title)}（${Number(doc.count)}）</option>`).join('');
    sourceSelect.value = Q_BANK_VIEW.source;
    sourceSelect.disabled = !sourceOptions.length;
    const groups = data.groups;
    if (!groups.length || (Q_BANK_VIEW.chapter !== Q_BANK_ALL && !groups.some(ch => ch.key === Q_BANK_VIEW.chapter))){
      Q_BANK_VIEW.chapter = groups[0]?.key ?? null;
      Q_BANK_VIEW.kind = null;
      Q_BANK_VIEW.tags = [];
      reset = true;
    }
    chapterSelect.innerHTML = groups.length ? '<option value="all-chapters">全部章节</option>' + groups.map(ch => `<option value="${esc(key(ch.key))}">
      ${esc(ch.label)}${ch.source ? ' · ' + esc(ch.source) : ''}（${ch.count}）</option>`).join('') : '<option>暂无题目</option>';
    chapterSelect.disabled = !groups.length;
    if (groups.length) chapterSelect.value = key(Q_BANK_VIEW.chapter);
    chapterSelect.onchange = () => {
      Q_BANK_VIEW.tags = [];
      Q_BANK_VIEW.kind = null;
      Q_BANK_VIEW.chapter = chapterSelect.value === 'unassigned' ? '' : chapterSelect.value;
      displayQuestions(true).catch(e => toast(e.message));
    };
    if (init) management.open = !groups.length;
    await displayQuestions(reset);
  }

  sourceSelect.onchange = () => {
    Q_BANK_VIEW.source = sourceSelect.value;
    Q_BANK_VIEW.kind = null;
    Q_BANK_VIEW.tags = [];
    displayRequest++;
    chapterSelect.disabled = true;
    load(false, true).catch(error => toast(error.message));
  };

  await load(true, true);
}

function questionBankSourcePieces(parts, item){
  const captions = {table_crop:'原表',image_crop:'原图',formula_crop:'公式原图',text_crop:'原文裁片'};
  return (parts || []).map(part => {
    if (part.type === 'formula_candidate'){
      const delimiter = part.display ? '$$' : '$';
      const math = delimiter + part.latex + delimiter;
      return (part.display ? mdToHtml(math) : mdInline(math)) +
        (part.label?.display ? ` <span class="small muted">${esc(part.label.display)}</span>` : '');
    }
    if (!Object.hasOwn(captions,part.type)){
      return part.type === 'caption' ? `<div class="small muted">${esc(part.text || '')}</div>` : esc(part.text || '');
    }
    const location = part.source?.location || 'PDF 页';
    const hash = part.asset?.sha256, label = captions[part.type] + ' · ' + location + ' ' + Number(part.source?.page);
    const grid = part.type === 'table_crop' && Array.isArray(part.grid_candidate) ?
      '<details><summary>查看识别出的表格候选</summary><div style="overflow:auto"><table>' +
      part.grid_candidate.map(row => '<tr>' + row.map(cell => `<td>${esc(cell?.text || '')}</td>`).join('') +
        '</tr>').join('') + '</table></div></details>' : '';
    if (!/^[0-9a-f]{64}$/.test(hash || '')) return grid || `<div class="small muted">${esc(label)} · 裁片不可用</div>`;
    const href = '/api/question-bank/crop?' + new URLSearchParams({subject:SUBJ.cur,id:item.id,sha:hash});
    return `<figure class="qb-source-crop"><a href="${esc(href)}" target="_blank" rel="noopener">
      <img loading="lazy" src="${esc(href)}" alt="${esc(label + '（裁片缺失时，请查看来源）')}"></a>
      <figcaption class="small muted">${esc(label)}</figcaption>${grid}</figure>`;
  }).join('');
}

function questionBankPromptMarkup(item){
  return `<div class="qb-source-body">${item.pieces?.length ? questionBankSourcePieces(item.pieces,item) : mdToHtml(item.stem)}
    ${questionBankSourcePieces(item.visuals,item)}${questionBankFigureMarkup(item)}</div>`;
}

function questionBankAnswerMarkup(item){
  if (String(item.answer || '').trim() || item.answer_pieces?.length || item.answer_visuals?.length || item.coach_answer_figures?.length){
    const text = item.answer_pieces?.length ? questionBankSourcePieces(item.answer_pieces,item) : mdToHtml(item.answer || '');
    const refs = (item.answer_refs || []).map(ref =>
      `<button type="button" class="text-btn" data-qb-chunk="${Number(ref.chunk_id)}">答案出处 ${esc(ref.ref || '')}</button>`);
    return {label:'原文答案', body:text + questionBankSourcePieces(item.answer_visuals,item) +
      coachSourceMarkup(item.coach_answer_figures,true) + refs.join(' ') + coachSourceMarkup(item.coach_answer_refs)};
  }
  if (item.exam_reference_answer?.answer) return {label:'AI 参考答案',
    body:'<p class="sub">根据题面生成，供核对。</p>' + mdToHtml(item.exam_reference_answer.answer)};
  return null;
}

function bindQuestionBankSources(host){
  bindCoachSources(host);
  host.querySelectorAll('[data-qb-chunk]').forEach(button => {
    button.onclick = () => openChunk(Number(button.dataset.qbChunk)).catch(error => toast(error.message));
  });
  host.querySelectorAll('[data-qb-source]').forEach(button => {
    button.onclick = () => openDoc(Number(button.dataset.qbSource));
  });
}

function questionBankFigureMarkup(item){
  const shared = item.coach_group?.figures || [];
  const figureKey = ref => JSON.stringify([ref.file, ref.start, ref.end, ref.crop]);
  const sharedKeys = new Set(shared.map(figureKey));
  return coachSourceMarkup((item.coach_figures || []).filter(ref => !sharedKeys.has(figureKey(ref))), true);
}

function questionBankOptionMarkup(item){
  const options = item.options || [];
  const group = item.coach_group;
  const groupOptions = group?.options || [];
  const duplicateGroupOptions = groupOptions.length === options.length &&
    groupOptions.every((text, i) => text === options[i]);
  const structured = Object.entries(item.option_pieces || {});
  const separateOptions = structured.length ? `<ul>${structured.map(([letter,parts]) =>
    `<li><strong>${esc(letter)}.</strong> ${questionBankSourcePieces(parts,item)}</li>`).join('')}</ul>` :
    (duplicateGroupOptions ? '' : questionBankTextOptions(options));
  return coachGroupMarkup(item, structured.length > 0 && duplicateGroupOptions) + separateOptions;
}

function questionBankTextOptionEntries(options, keys=[]){
  const entries = options.map((value, i) => {
    const text = String(value ?? '');
    const prefix = /^\s*(?:[（(]\s*([a-zＡ-Ｚａ-ｚ])\s*[）)]|([a-zＡ-Ｚａ-ｚ])\s*[.．、:：)）])\s*/iu.exec(text);
    const key = keys[i] || prefix?.[1] || prefix?.[2] || '';
    return {key: key.normalize('NFKC').toUpperCase(), text: prefix ? text.slice(prefix[0].length) : text};
  });
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  const used = new Set(entries.map(entry => entry.key));
  return entries.map(({key, text}, i) => {
    if (!key) {
      const next = alphabet[i];
      key = next && !used.has(next) ? next : [...alphabet].find(letter => !used.has(letter)) || String(i + 1);
      used.add(key);
    }
    return {key, text};
  });
}

function questionBankTextOptions(options, keys=[]){
  if (!options.length) return '';
  return '<ul>' + questionBankTextOptionEntries(options,keys).map(({key,text}) =>
    `<li><strong>${esc(key)}.</strong> ${mdInline(text)}</li>`).join('') + '</ul>';
}

// 每道配比或比较题展开后都要能看到共用选项，包括首题不在当前分页时。
function coachGroupMarkup(item, skipTextOptions=false){
  const group = item.coach_group;
  if (!group) return '';
  const label = group.label || item.coach_workbook?.shared_label || '';
  const keys = group.keys || [];
  const options = group.options || [];
  const figures = group.figures || [];
  const list = skipTextOptions ? '' : questionBankTextOptions(options, keys);
  if (!list && !figures.length) return '';
  const images = figures.map((ref, i) => {
    // 当同一裁片包含几个选项时，旧题库的映射可能写成 AB。
    const key = !options.length || keys.length === figures.length ? keys[i] || '' : '';
    const letters = /^[A-Z]+$/.test(key) ? [...key].join('、') : key;
    const caption = `${letters ? letters + ' · ' : ''}共用选项${label ? ' ' + label : ''}`;
    return `<figure class="qb-source-crop">
      <img loading="lazy" src="${esc(coachPageUrl(ref, ref.start))}" alt="${esc(caption)}">
      <figcaption>${esc(caption)}</figcaption></figure>`;
  }).join('');
  return `<div class="qb-group">${list}${images}</div>`;
}
