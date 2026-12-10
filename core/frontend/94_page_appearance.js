// 页面显示偏好与当前浏览器绑定。
const PAGE_APPEARANCE_KEY = 'study_agent_page_appearance_v1';
const PAGE_APPEARANCE_FONTS = {
  system: {label:'系统默认', family:''},
  sans: {label:'黑体', family:'"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",SimHei,sans-serif'},
  serif: {label:'宋体', family:'Georgia,"Songti SC",SimSun,"Noto Serif CJK SC",serif'},
  kai: {label:'楷体', family:'KaiTi,"Kaiti SC",STKaiti,"Songti SC",SimSun,serif'},
};
const PAGE_APPEARANCE_DEFAULT = {font:'system', textSize:100, mathSize:100};
const PAGE_APPEARANCE_RANGES = {textSize:[80, 150], mathSize:[55, 150]};
const PAGE_APPEARANCE_SAMPLE = String.raw`牛顿第二定律：$F=ma$

麦克斯韦方程组

$$
\begin{aligned}
\nabla \cdot \mathbf{E} &= \frac{\rho}{\varepsilon_0} \\
\nabla \cdot \mathbf{B} &= 0 \\
\nabla \times \mathbf{E} &= -\frac{\partial \mathbf{B}}{\partial t} \\
\nabla \times \mathbf{B} &= \mu_0\mathbf{J} \\
 &\quad+\mu_0\varepsilon_0\frac{\partial\mathbf{E}}{\partial t}
\end{aligned}
$$`;

function pageAppearanceSize(value, [min, max]){
  return Number.isFinite(value)
    ? Math.min(max, Math.max(min, 5 * Math.round(value / 5)))
    : 100;
}

function readDashboardAppearance(){
  try {
    const saved = JSON.parse(localStorage.getItem(PAGE_APPEARANCE_KEY));
    if (saved && typeof saved === 'object'){
      return {
        font:Object.hasOwn(PAGE_APPEARANCE_FONTS, saved.font) ? saved.font : 'system',
        textSize:pageAppearanceSize(saved.textSize, PAGE_APPEARANCE_RANGES.textSize),
        mathSize:pageAppearanceSize(saved.mathSize, PAGE_APPEARANCE_RANGES.mathSize),
      };
    }
  } catch (error) {}
  return {...PAGE_APPEARANCE_DEFAULT};
}

let pageAppearance = readDashboardAppearance();

function applyDashboardAppearance(){
  const root = document.documentElement;
  const style = root.style;
  const family = PAGE_APPEARANCE_FONTS[pageAppearance.font].family;
  if (family) style.setProperty('--page-font-family', family);
  else style.removeProperty('--page-font-family');
  style.setProperty('--page-text-scale', pageAppearance.textSize / 100);
  style.setProperty('--page-math-size', (pageAppearance.mathSize / 50) + 'em');
  root.toggleAttribute('data-page-math-scaled', pageAppearance.textSize !== 100 || pageAppearance.mathSize !== 100);
}

applyDashboardAppearance();

function renderDashboardAppearance(host){
  const fontOptions = Object.entries(PAGE_APPEARANCE_FONTS)
    .map(([value, font]) => `<option value="${value}">${font.label}</option>`).join('');
  const range = (key, label) => {
    const [min, max] = PAGE_APPEARANCE_RANGES[key];
    return `<label class="page-appearance-range">
      <span>${label}</span>
      <input type="range" min="${min}" max="${max}" step="5" data-appearance-size="${key}">
      <output aria-hidden="true"></output>
    </label>`;
  };
  host.innerHTML = `<div class="settings-card page-appearance-settings">
    <div class="page-appearance-controls">
      <label for="page-appearance-font">字体样式
        <select id="page-appearance-font">${fontOptions}</select>
      </label>
      ${range('textSize', '正文字号')}
      ${range('mathSize', 'LaTeX 公式大小')}
    </div>
    <div class="page-appearance-actions">
      <button type="button" class="ghost" data-appearance-reset>恢复默认</button>
      <span class="small muted" data-appearance-status>自动保存在当前浏览器</span>
    </div>
    <div class="page-appearance-preview" aria-label="实时预览">${mdToHtml(PAGE_APPEARANCE_SAMPLE)}</div>
  </div>`;

  const font = host.querySelector('#page-appearance-font');
  const sliders = host.querySelectorAll('[data-appearance-size]');
  const status = host.querySelector('[data-appearance-status]');
  function paint(){
    font.value = pageAppearance.font;
    for (const slider of sliders){
      const value = pageAppearance[slider.dataset.appearanceSize];
      slider.value = value;
      slider.setAttribute('aria-valuetext', value + '%');
      slider.nextElementSibling.value = value + '%';
    }
  }
  function save(){
    applyDashboardAppearance();
    paint();
    try {
      localStorage.setItem(PAGE_APPEARANCE_KEY, JSON.stringify(pageAppearance));
      status.textContent = '自动保存在当前浏览器';
    } catch (error) {
      status.textContent = '当前浏览器无法保存显示偏好';
    }
  }
  font.onchange = () => {
    pageAppearance.font = font.value;
    save();
  };
  for (const slider of sliders){
    slider.oninput = () => {
      pageAppearance[slider.dataset.appearanceSize] = slider.valueAsNumber;
      save();
    };
  }
  host.querySelector('[data-appearance-reset]').onclick = () => {
    pageAppearance = {...PAGE_APPEARANCE_DEFAULT};
    save();
  };
  paint();
}
