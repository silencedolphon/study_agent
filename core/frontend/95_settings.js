// ---------------- 设置 ----------------
const settingsDialog = $('#setmodal');
const settingsBox = $('#setbox');
let settingsView = null;

const consoleFieldGroups = [
  ['API 与模型', ['CONSOLE_BASE_URL', 'CONSOLE_API_KEY', 'CONSOLE_MODEL', 'CONSOLE_REASONING_EFFORT']],
  ['上下文与输出', ['CONSOLE_CONTEXT_WINDOW', 'CONSOLE_MAX_TOKENS', 'CONSOLE_COMPACTION_PERCENT']],
  ['子代理与工具', ['CONSOLE_MAX_SUBAGENTS', 'CONSOLE_SUBAGENT_MODEL', 'CONSOLE_SUBAGENT_REASONING_EFFORT', 'CONSOLE_LECTURE_REVIEW_EFFORT', 'CONSOLE_LECTURE_SUMMARY_EFFORT', 'CONSOLE_MAX_PARALLEL_TOOL_CALLS']],
  ['超时', ['CONSOLE_TIMEOUT_SECONDS', 'CONSOLE_STARTUP_TIMEOUT_SECONDS', 'CONSOLE_TOOL_TIMEOUT_SECONDS', 'CONSOLE_STREAM_IDLE_TIMEOUT_SECONDS']],
];
const settingChoiceLabels = {auto:'自动', inherit:'跟随主代理', off:'关闭', low:'低', medium:'中', high:'高', max:'最高'};
const settingRoleLabels = {system:'系统提示词', user:'用户提示词', template:'提示词模板', skill:'技能说明', rules:'固定规则'};

function settingsPost(url, body){
  return api(url, {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body),
  });
}

function settingsStatus(host, message, error=false){
  host.textContent=message;
  host.classList.toggle('settings-error', error);
}

function chooseSettingsPage(view, tab){
  if (view.busy) return;
  const selected=$('[data-settings-tab="'+CSS.escape(tab)+'"]',settingsBox);
  if (!selected) return;
  view.tab=tab;
  for (const button of settingsBox.querySelectorAll('[data-settings-tab]')){
    button.setAttribute('aria-current', button===selected ? 'page' : 'false');
  }
  $('#settings-mobile-menu',settingsBox).value=tab;
  const pane=$('#settings-pane', settingsBox);
  pane.innerHTML='';
  if(tab==='appearance'){
    pane.innerHTML='<h3>字体格式</h3><div data-settings-appearance></div>' + kpDisplayPaneHtml();
    kpDisplayBind();
    renderDashboardAppearance($('[data-settings-appearance]',pane));
  } else if(tab==='console'){
    renderConsoleSettings(view,pane);
  } else {
    renderPromptSettings(view,pane,view.groups.find(group=>'prompt:'+group.id===tab));
  }
  pane.scrollTop=0;
}

async function openSettings(tab='appearance'){
  if (typeof tab !== 'string') tab='appearance';
  if (settingsDialog.open){
    if (settingsView?.ready) chooseSettingsPage(settingsView,tab);
    return;
  }
  const view={tab,ready:false,busy:false,fields:[],groups:[],values:new Map(),promptDrafts:new Map()};
  settingsView=view;
  settingsBox.innerHTML=`
    <header class="settings-heading">
      <h2 id="settings-title">设置</h2>
      <div class="settings-heading-actions">
        <button type="button" class="text-btn" data-settings-guide>使用指南</button>
        <button type="button" class="ghost" data-settings-close autofocus>关闭</button>
      </div>
    </header>
    <div class="settings-layout">
      <nav class="settings-menu" aria-label="设置分类"></nav>
      <div class="settings-mobile-switch">
        <label for="settings-mobile-menu">设置分类</label>
        <select id="settings-mobile-menu"></select>
      </div>
      <section id="settings-pane" class="settings-main" aria-label="设置内容"></section>
    </div>`;
  $('[data-settings-close]',settingsBox).onclick=closeSettings;
  $('[data-settings-guide]',settingsBox).onclick=()=>void startUserGuide();
  const menu=$('.settings-menu',settingsBox);
  const mobile=$('#settings-mobile-menu',settingsBox);
  const button=(id,label)=>`<button type="button" data-settings-tab="${esc(id)}">${esc(label)}</button>`;
  const option=(id,label)=>`<option value="${esc(id)}">${esc(label)}</option>`;
  menu.innerHTML=button('appearance','页面设置')+button('console','操作台参数');
  mobile.innerHTML=option('appearance','页面设置')+option('console','操作台参数');
  mobile.onchange=()=>{
    chooseSettingsPage(view,mobile.value);
    mobile.value=view.tab;
  };
  menu.onclick=event=>{
    const selected=event.target.closest('[data-settings-tab]');
    if(selected) chooseSettingsPage(view,selected.dataset.settingsTab);
  };
  settingsDialog.showModal();
  chooseSettingsPage(view,tab==='console' ? tab : 'appearance');
  try {
    if (FIRST?.public_demo) {
      $('[data-settings-tab="console"]',menu).remove();
      $('option[value="console"]',mobile).remove();
      chooseSettingsPage(view,'appearance');
      return;
    }
    const data=await api('/api/settings');
    if(settingsView!==view) return;
    view.ready=true;
    view.fields=data.pipelines.find(pipeline=>pipeline.id==='console')?.fields || [];
    view.groups=data.prompt_groups || [];
    menu.insertAdjacentHTML('beforeend', view.groups.length ? '<div class="settings-menu-label">功能提示词</div>'+
      view.groups.map(group=>button('prompt:'+group.id,group.label)).join('') : '');
    if(view.groups.length){
      mobile.insertAdjacentHTML('beforeend','<optgroup label="功能提示词">'+
        view.groups.map(group=>option('prompt:'+group.id,group.label)).join('')+'</optgroup>');
    }
    if (view.tab==='console' || tab.startsWith('prompt:') && view.tab==='appearance'){
      chooseSettingsPage(view,view.tab==='console' ? view.tab : tab);
    }
  } catch(error){
    if(settingsView!==view) return;
    view.loadError=error.message;
    if(view.tab==='console') chooseSettingsPage(view,'console');
    else toast('未能读取操作台参数和提示词。'+error.message);
  }
}

function closeSettings(){
  if (!settingsDialog.open) return true;
  if(settingsView.busy) return false;
  if((settingsView.values.size || settingsView.promptDrafts.size) &&
     !window.confirm('设置有未保存的改动。关闭后将丢弃这些改动，确定关闭吗？')) return false;
  settingsDialog.close();
  settingsView=null;
  settingsBox.replaceChildren();
  return true;
}

function consoleFieldInput(field, value){
  const id='setting-'+field.key;
  if(field.type==='enum'){
    return `<select id="${id}" data-setting="${field.key}">
      ${field.choices.map(choice=>`<option value="${esc(choice)}" ${choice===value?'selected':''}>${esc(choice==='inherit' && field.key.startsWith('CONSOLE_LECTURE_') ? '跟随子代理' : settingChoiceLabels[choice] || choice)}</option>`).join('')}
    </select>`;
  }
  if(field.type==='secret'){
    const placeholder=field.set ? '已配置，留空保留现有密钥' : '输入 API 密钥';
    return `<input id="${id}" data-setting="${field.key}" type="password"
      autocomplete="new-password" spellcheck="false" placeholder="${esc(placeholder)}" value="${esc(value)}">`;
  }
  if(field.type==='bool'){
    return `<input id="${id}" data-setting="${field.key}" type="checkbox" ${Number(value)?'checked':''}>`;
  }
  const numeric=field.type==='int' || field.type==='float';
  return `<input id="${id}" data-setting="${field.key}" type="${numeric?'number':'text'}"
    ${numeric?`min="${field.min ?? ''}" max="${field.max ?? ''}" step="${field.type==='int'?'1':'any'}" required`:'spellcheck="false"'}
    value="${esc(value)}">`;
}

function renderConsoleSettings(view,pane){
  pane.innerHTML='<h3>操作台参数</h3>';
  if (!view.ready || !view.fields.length){
    const status=document.createElement('p');
    status.className='settings-status';
    settingsStatus(status,view.loadError || (view.ready ? '当前看板未提供操作台参数。' : '正在读取参数…'),Boolean(view.loadError));
    pane.append(status);
    return;
  }
  const byKey=new Map(view.fields.map(field=>[field.key,field]));
  const assigned=new Set(consoleFieldGroups.flatMap(([,keys])=>keys));
  const other=view.fields.filter(field=>!assigned.has(field.key)).map(field=>field.key);
  const groups=other.length ? [...consoleFieldGroups,['其他参数',other]] : consoleFieldGroups;
  pane.insertAdjacentHTML('beforeend',`
    <form class="settings-form">
      ${groups.map(([title,keys])=>{
        const fields=keys.map(key=>byKey.get(key)).filter(Boolean);
        if(!fields.length) return '';
        return `<fieldset><legend>${title}</legend><div class="settings-fields">
          ${fields.map(field=>`<div class="settings-field">
            <label for="setting-${field.key}">${esc(field.label)}</label>
            ${consoleFieldInput(field,view.values.get(field.key) ?? field.value)}
            ${field.hint ? `<small>${esc(field.hint)}</small>` : ''}
          </div>`).join('')}
        </div></fieldset>`;
      }).join('')}
      <div class="settings-actions">
        <button type="submit" class="act" ${view.busy || !view.values.size?'disabled':''}>保存参数</button>
        <span class="settings-status" role="status" aria-live="polite"></span>
      </div>
    </form>`);
  const form=$('form',pane), save=$('button[type="submit"]',form), status=$('[role="status"]',form);
  form.oninput=event=>{
    const field=byKey.get(event.target.dataset.setting);
    if(!field) return;
    const value=field.type==='bool' ? String(+event.target.checked) : event.target.value;
    if(value===String(field.value ?? '') || field.type==='secret' && !value.trim()) view.values.delete(field.key);
    else view.values.set(field.key,value);
    save.disabled=view.busy || !view.values.size;
    settingsStatus(status,'');
  };
  form.onsubmit=async event=>{
    event.preventDefault();
    if(view.busy || !view.values.size) return;
    view.busy=true;
    const changes=Object.fromEntries(view.values);
    const inputs=[...form.querySelectorAll('[data-setting]')];
    inputs.forEach(input=>{input.disabled=true;});
    save.disabled=true;
    settingsStatus(status,'正在保存…');
    try {
      const result=await settingsPost('/api/settings',{values:changes});
      for(const field of view.fields){
        const stored=result.values?.[field.key];
        if(stored===undefined) continue;
        if(field.type==='secret') Object.assign(field,stored);
        else field.value=stored;
      }
      for(const key of result.saved || []) view.values.delete(key);
      if(result.saved?.some(key=>key==='CONSOLE_API_KEY' || key==='CONSOLE_BASE_URL')){
        await Promise.all([refreshChatAvailability(), loadFirstrun(true)]);
      }
      if(form.isConnected){
        renderConsoleSettings(view,pane);
        settingsStatus($('[role="status"]',pane), result.errors?.join('　') || '已保存。后续操作台任务将使用新参数。',Boolean(result.errors?.length));
      }
    } catch(error){
      if(form.isConnected) settingsStatus(status,error.message,true);
    } finally {
      view.busy=false;
      inputs.forEach(input=>{input.disabled=false;});
      save.disabled=!view.values.size;
      const liveSave=$('.settings-form button[type="submit"]',pane);
      if(liveSave) liveSave.disabled=!view.values.size;
    }
  };
}

function renderPromptSettings(view,pane,group){
  if(!group) return;
  if(!group.prompts.length){
    pane.innerHTML=`<h3>${esc(group.label)}</h3><p class="settings-status">${esc(group.description || '这项功能没有单独的提示词。')}</p>`;
    return;
  }
  pane.innerHTML=`<h3>${esc(group.label)}</h3>
    <div class="settings-prompt-list">
      ${group.prompts.map(prompt=>`<details class="settings-prompt" data-prompt-id="${esc(prompt.id)}">
        <summary><span>${esc(prompt.label)}</span><small data-prompt-label>${prompt.overridden?'已修改':''}</small></summary>
        <div class="settings-prompt-content"></div>
      </details>`).join('')}
    </div>`;
  for (const row of pane.querySelectorAll('[data-prompt-id]')){
    const prompt=group.prompts.find(item=>item.id===row.dataset.promptId);
    const host=$('.settings-prompt-content',row);
    row.addEventListener('toggle',()=>{
      if(!row.open || host.childElementCount) return;
      void readPrompt();
    });
    async function readPrompt(){
      host.innerHTML='<p class="settings-status" role="status">正在读取提示词…</p>';
      try {
        const data=await api('/api/settings/prompt?name='+encodeURIComponent(prompt.id));
        if(host.isConnected) editSettingsPrompt(view,host,prompt,data);
      } catch(error){
        if(!host.isConnected) return;
        host.innerHTML='<p class="settings-status" role="status"></p><button type="button" class="ghost">重试</button>';
        settingsStatus($('[role="status"]',host), error.message,true);
        $('button',host).onclick=readPrompt;
      }
    }
    if(group.prompts.length===1 || view.promptDrafts.has(prompt.id)) row.open=true;
  }
}

function editSettingsPrompt(view,host,prompt,data){
  const role=settingRoleLabels[data.role] || data.role || '提示词';
  host.innerHTML=`
    <label class="settings-prompt-role" for="settings-prompt-${esc(prompt.id)}">${esc(role)}</label>
    <textarea id="settings-prompt-${esc(prompt.id)}" spellcheck="false" ${data.editable===false?'readonly':''}></textarea>
    ${data.placeholders?.length ? `<p class="settings-status">保留这些占位符 ${data.placeholders.map(value=>`<code>${esc(value)}</code>`).join(' ')}</p>` : ''}
    <div class="settings-actions">
      ${data.editable===false ? '<span class="settings-status">固定内容</span>' :
        '<button type="button" class="act" data-prompt-save>保存提示词</button><button type="button" class="ghost" data-prompt-reset>恢复默认</button>'}
      <span class="settings-status" role="status" aria-live="polite"></span>
    </div>`;
  const text=$('textarea',host), save=$('[data-prompt-save]',host), reset=$('[data-prompt-reset]',host), status=$('[role="status"]',host);
  text.value=view.promptDrafts.get(prompt.id) ?? data.text;
  if (!save) return;
  function update(){
    save.disabled=view.busy || !view.promptDrafts.has(prompt.id);
    reset.disabled=view.busy || (!data.overridden && !view.promptDrafts.has(prompt.id));
  }
  update();
  text.oninput=()=>{
    if(text.value===data.text) view.promptDrafts.delete(prompt.id);
    else view.promptDrafts.set(prompt.id,text.value);
    settingsStatus(status,'');
    update();
  };
  async function write(restore){
    if(view.busy) return;
    if(restore && !data.overridden){
      text.value=data.text;
      text.oninput();
      return;
    }
    if(restore && !window.confirm('将用默认提示词替换当前版本，确定恢复吗？')) return;
    view.busy=true;
    text.readOnly=true;
    update();
    settingsStatus(status,restore?'正在恢复…':'正在保存…');
    try{
      data=await settingsPost('/api/settings/prompt',restore ?
        {name:prompt.id,reset:true} : {name:prompt.id,text:text.value});
      view.promptDrafts.delete(prompt.id);
      prompt.overridden=data.overridden;
      if(host.isConnected){
        text.value=data.text;
        $('[data-prompt-label]',host.closest('details')).textContent=data.overridden?'已修改':'';
        settingsStatus(status,restore?'已恢复默认提示词。':'已保存。该功能下次运行时使用新提示词。');
      }
    } catch(error){
      if(host.isConnected) settingsStatus(status,error.message,true);
    } finally {
      view.busy=false;
      text.readOnly=false;
      update();
    }
  }
  save.onclick=()=>void write(false);
  reset.onclick=()=>void write(true);
}

$('#set-btn').onclick=()=>openSettings();
settingsDialog.addEventListener('click',event=>{
  if(event.target===settingsDialog) closeSettings();
});
settingsDialog.addEventListener('keydown',event=>{
  if(event.key==='/' || event.key==='Escape') event.stopPropagation();
});
settingsDialog.addEventListener('cancel',event=>{
  event.preventDefault();
  closeSettings();
});

