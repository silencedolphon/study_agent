
import { createInterface } from 'node:readline';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { runTurn } from './turn.mjs';

const [runtime, home, patch] = process.argv.slice(2);
const { DeepSeekHarness, RequestTimeoutError } = await import(pathToFileURL(resolve(runtime, 'node_modules/@deepseek-ai/dsh-sdk-client/lib/index.js')));
const input = createInterface({input: process.stdin, terminal: false});
const interruption = new AbortController();
const write = value => process.stdout.write(JSON.stringify(value) + '\n');
const questions = new Map();

function onUserQuestion(request, {signal}){
  if (signal.aborted || interruption.signal.aborted) return Promise.resolve({cancelled:true});
  const {requestId, questions: items} = request;
  const event = {event:'question', requestId, questions:items};
  if (JSON.stringify(event).length > 60_000) return Promise.resolve({cancelled:true});
  return new Promise(resolve => {
    const finish = result => {
      questions.delete(requestId);
      signal.removeEventListener('abort', cancel);
      resolve(result);
    };
    const cancel = () => {
      write({event:'question_cancelled', requestId});
      finish({cancelled:true});
    };
    questions.set(requestId, finish);
    signal.addEventListener('abort', cancel, {once:true});
    write(event);
  });
}

const line = await new Promise((resolve, reject) => {
  let first = true;
  input.on('line', value => {
    if (first) {
      first = false;
      resolve(value);
    } else if (value === 'stop') {
      interruption.abort();
    } else {
      try {
        const message = JSON.parse(value);
        if (message.type === 'question_answer') questions.get(message.requestId)?.(message.result);
      } catch { /* Only the dashboard writes to this pipe. */ }
    }
  });
  input.on('close', () => first ? reject(new Error('No input')) : interruption.abort());
});
const {prompt, model, coach, desk} = JSON.parse(line);
// The pinned Harness always sends max_tokens. Use the official model's full
// single-response allowance for coach tasks, without a separate chapter token budget.
const generation = coach || desk ? {reasoningEffort: 'max', maxTokens: 393_216} : {maxTokens: 4096};
const here = name=>fileURLToPath(new URL(name,import.meta.url));
const patches = [patch];
if(desk){
  const overlay = (await readFile(here('study.patch.yml'),'utf8'))
    .replace('STUDY_SKILL_MODULE',JSON.stringify(new URL('coach_skill/dsh/index.mjs',import.meta.url).href))
    .replace('TIMETABLE_SKILL_MODULE',JSON.stringify(new URL('timetable_skill/index.mjs',import.meta.url).href))
    .replace('STUDY_WORKER_MODULE',JSON.stringify(new URL('study_worker.mjs',import.meta.url).href));
  const path=resolve(home,'study.patch.yml');
  await writeFile(path,overlay);
  patches.push(path);
}
const noMcpDeadline = new URL('mcp_unlimited.mjs', import.meta.url).href;
const env = {...process.env, STUDY_DSH_RUNTIME:runtime,
  NODE_OPTIONS:[process.env.NODE_OPTIONS, `--import=${noMcpDeadline}`].filter(Boolean).join(' ')};
const childSessions = new Set();
const trace = notification=>{
  if (notification.method==='subagent.started'){
    childSessions.add(notification.params.childSessionId);
    write({event:'activity',label:'原生子代理已启动'});
  }
  if (notification.method==='subagent.finished') write({event:'activity',label:'原生子代理已结束'});
  const record=notification.method==='session.event' && notification.params.event;
  if(record?.type==='tool/call' && record.data.name==='skill') write({event:'activity',label:'调用 Harness 技能加载器'});
  if(record?.type==='assistant/message'){
    const thinking=record.data.message.content.filter(block=>block.type==='reasoning' && block.text)
      .map(block=>block.text).join('\n').slice(0,16_000);
    if(thinking) write({event:'thinking',role:childSessions.has(notification.params.sessionId)?'子代理':'主代理',text:thinking});
  }
};
const result = await runTurn({
  createHarness: initializeTimeoutMs => new DeepSeekHarness({
    profile: 'sdk-minimal', processCwd: home, cwd: home, dshHome: home,
    patches, provider: 'deepseek-official', model, initializeTimeoutMs,
    ...generation, env, onUserQuestion,
  }),
  prompt,
  signal: interruption.signal,
  modelBudget: null,
  trace: desk ? trace : undefined,
  isStartupTimeout: error => error instanceof RequestTimeoutError,
  report: phase => write({event: 'phase', phase}),
});
input.close();
if (result.diagnostic) result.diagnostic = result.diagnostic.slice(0, 2000);
write(result);
