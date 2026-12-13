// Run with node tools/check_coach_math.cjs. Uses the shipped browser libraries.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const dir = path.join(__dirname, '..', 'core', 'frontend');
const source = name => fs.readFileSync(path.join(dir, name + '.js'), 'utf8');
const window = {katex: require(path.join(dir, 'vendor_katex.js')),
                markdownit: require(path.join(dir, 'vendor_markdown_it.js'))};
const texmath = require(path.join(dir, 'vendor_texmath.js'));
const {coachInline, coachMarkdown, mdToHtml} = Function('window','texmath','esc',
  source('10_assistant').split('function linkCites(')[0] + '\n' +
  source('54_study_coach').split('const COACH_RESULTS')[0] +
  '\nreturn {coachInline,coachMarkdown,mdToHtml};')(window, texmath, window.markdownit().utils.escapeHtml);
const tex = html => [...html.matchAll(/<annotation encoding="application\/x-tex">([\s\S]*?)<\/annotation>/g)].map(m=>m[1]);

for (const render of [coachMarkdown,coachInline]) {
  const labels = 'A/B/P 与 α/β/π，9/7/5，RSS/WRSS，覆盖 4/4，mg/L';
  assert.ok(render(labels).includes(labels));
  const units = render(String.raw`（$1\ \mu$g/ml$\ =1\ $mg/L）；后续正文 $V$ 差 1000 倍`);
  assert.deepEqual(tex(units), ['1\\ \\mu','\\ =1\\ ','V']);
  assert.ok(units.includes('mg/L）；后续正文'));
  assert.deepEqual(tex(render(String.raw`$r_\\infty=R$`)), ['r_\\infty=R']);
  assert.deepEqual(tex(render(String.raw`$\frac{A}{B/P}$ 和 $t_{1/2}$、\(k_{12}\)`)), ['\\frac{A}{B/P}','t_{1/2}','k_{12}']);
  const bad = render(String.raw`$\frac{1}$ 后面 $V$ 与 $C$`);
  assert.match(bad,/katex-error/);
  assert.ok(bad.includes('$\\frac{1}$'));
  assert.deepEqual(tex(bad), ['V','C']);
  assert.deepEqual(tex(render('残留 $x 另一个 $V$ 仍可读')), ['V']);
  assert.ok(!render('$\\bogus{<script>}$').includes('<script>'));
}
const aligned = String.raw`\begin{cases}x=1\\[2mm]y=2\end{cases}`;
assert.deepEqual(tex(coachMarkdown('$$'+aligned+'$$')), [aligned]);
assert.deepEqual(tex(coachMarkdown('$$\nx=1\n$$\n$$y=2$$')).map(s=>s.trim()), ['x=1','y=2']);
assert.deepEqual(tex(coachMarkdown('| 符号 | 公式 |\n|---|---|\n| A/B/P | $a/b$ |')), ['a/b']);
assert.deepEqual(tex(coachMarkdown('`$x$`\n\n```tex\n$$a=b$$\n```')), []);
assert.doesNotMatch(coachMarkdown('![a](https://example.com/file.png)'), /<img/);
assert.match(coachMarkdown('[阅读](https://example.com)'), /noopener noreferrer/);
assert.deepEqual(tex(mdToHtml('1/43')), ['\\frac{1}{43}']);
console.log('OK: coach formulas, boundaries, escaped commands, fallback, tables, code, links, legacy rendering');
