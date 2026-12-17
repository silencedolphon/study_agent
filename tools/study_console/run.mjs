import {watchUsage} from './usage.mjs';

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
const {
  prompt, model, desk, reviewSelftest, reasoningEffort, maxTokens,
  contextWindow, compactionHeadroom, compactionThreshold, maxParallelTools,
  maxWorkers, workerModel, workerEffort, reviewEffort, summaryEffort, toolTimeoutMs, streamIdleTimeoutMs, startupBudgetMs, modelBudgetMs,
} = JSON.parse(line);
const here = name=>fileURLToPath(new URL(name,import.meta.url));
const patches = [patch];
const connection = {
  baseURL: process.env.STUDY_CONSOLE_BASE_URL,
  defaultContextWindow: contextWindow,
  streamIdleTimeoutMs,
};
if (contextWindow !== 1_048_576) {
  // Named models carry their own window, which takes precedence over the profile default.
  const {resolveAdapterOptions} = await import(pathToFileURL(resolve(runtime, 'node_modules/@deepseek-ai/dsh-llm-deepseek/lib/index.js')));
  connection.models = resolveAdapterOptions({}).models.map(entry => ({...entry, contextWindow}));
}
const runtimePatch = resolve(home, 'study-runtime.patch.yml');
await writeFile(runtimePatch, JSON.stringify([
  {id: 'llm-deepseek', config: connection},
  {id: 'compaction-basic', config: {headroomTokens: compactionHeadroom, thresholdRatio: compactionThreshold}},
  {id: 'agent-loop', config: {maxParallelToolCalls: maxParallelTools, agents: []}},
]));
patches.push(runtimePatch);
if(desk){
  const overlay = (await readFile(here('study.patch.yml'),'utf8'))
    .replace('STUDY_SKILL_MODULE',JSON.stringify(new URL('coach_skill/dsh/index.mjs',import.meta.url).href))
    .replace('TIMETABLE_SKILL_MODULE',JSON.stringify(new URL('timetable_skill/index.mjs',import.meta.url).href))
    .replace('STUDY_WORKER_MODULE',JSON.stringify(new URL('study_worker.mjs',import.meta.url).href))
    .replace('MAX_SUBAGENTS', String(maxWorkers));
  const path=resolve(home,'study.patch.yml');
  await writeFile(path,overlay);
  patches.push(path);
}
if(reviewSelftest){
  const overlay = (await readFile(here('review-selftest.patch.yml'),'utf8'))
    .replace('REVIEW_SKILL_MODULE',JSON.stringify(new URL('review_selftest_skill/index.mjs',import.meta.url).href));
  const path=resolve(home,'review-selftest.patch.yml');
  await writeFile(path,overlay);
  patches.push(path);
}
const noMcpDeadline = new URL('mcp_unlimited.mjs', import.meta.url).href;
const env = {
  ...process.env,
  STUDY_DSH_RUNTIME: runtime,
  STUDY_CONSOLE_MAX_SUBAGENTS: String(maxWorkers),
  STUDY_CONSOLE_SUBAGENT_MODEL: workerModel,
  STUDY_CONSOLE_SUBAGENT_EFFORT: workerEffort ?? '',
  STUDY_LECTURE_REVIEW_EFFORT: reviewEffort || 'inherit',
  STUDY_LECTURE_SUMMARY_EFFORT: summaryEffort || 'inherit',
  STUDY_CONSOLE_TOOL_TIMEOUT_MS: String(toolTimeoutMs),
  NODE_OPTIONS: [process.env.NODE_OPTIONS, `--import=${noMcpDeadline}`].filter(Boolean).join(' '),
};
const childSessions = new Set();
const trace = notification=>{
  if (notification.method==='subagent.started'){
    childSessions.add(notification.params.childSessionId);
    write({event:'activity',label:'原生子代理已启动'});
  }
  if (notification.method==='subagent.finished') write({event:'activity',label:'原生子代理已结束'});
  const record=notification.method==='session.event' && notification.params.event;
  if(record?.type==='tool/call' && record.data.name==='skill') write({event:'activity',label:'调用 Harness 技能加载器'});
  if(desk && record?.type==='assistant/message'){
    const thinking=record.data.message.content.filter(block=>block.type==='reasoning' && block.text)
      .map(block=>block.text).join('\n').slice(0,16_000);
    if(thinking) write({event:'thinking',role:childSessions.has(notification.params.sessionId)?'子代理':'主代理',text:thinking});
  }
};
const stopUsage = desk ? watchUsage(home,usage=>write({event:'usage',usage})) : null;
const result = await runTurn({
  createHarness: initializeTimeoutMs => new DeepSeekHarness({
    profile: 'sdk-minimal', processCwd: home, cwd: home, dshHome: home,
    patches, provider: 'deepseek-official', model, initializeTimeoutMs,
    reasoningEffort: reasoningEffort ?? undefined, maxTokens, env,
    onUserQuestion: reviewSelftest ? async()=>({cancelled:true}) : onUserQuestion,
  }),
  prompt,
  signal: interruption.signal,
  startupBudget: startupBudgetMs,
  modelBudget: modelBudgetMs,
  trace: desk || reviewSelftest ? trace : undefined,
  isStartupTimeout: error => error instanceof RequestTimeoutError,
  report: phase => write({event: 'phase', phase}),
});
stopUsage?.();
input.close();
if (result.diagnostic) result.diagnostic = result.diagnostic.slice(0, 2000);
write(result);
