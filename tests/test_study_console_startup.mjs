import test from 'node:test';
import assert from 'node:assert/strict';
import {runTurn} from '../tools/study_console/turn.mjs';

class StartupTimeout extends Error {}
const timedOut = async () => { throw new StartupTimeout('initialize timed out'); };
const completed = async () => ({finalResponse:'科目名称是什么？', finishReason:'completed'});

function fixture(start, run = completed){
  const steps = [];
  const control = new AbortController();
  return {
    steps, control,
    run: bindings => runTurn({
      createHarness(budget){
        steps.push(['create', budget]);
        return {
          start: () => start(budget),
          run: blocks => { steps.push(['prompt', blocks[0].text]); return run(); },
          close: async () => { steps.push(['close', budget]); },
        };
      },
      prompt: '为我新建一个学科',
      signal: control.signal,
      isStartupTimeout: e => e instanceof StartupTimeout,
      report: phase => steps.push([phase]),
      ...bindings,
    }),
  };
}

test('recreates the harness after a startup timeout and sends the prompt once', async () => {
  const f = fixture(budget => budget === 40_000 ? timedOut() : Promise.resolve());
  assert.deepEqual(await f.run(), {kind:'completed', answer:'科目名称是什么？'});
  assert.deepEqual(f.steps, [
    ['create', 40_000], ['retrying'], ['close', 40_000], ['create', 60_000],
    ['model'], ['prompt', '为我新建一个学科'], ['close', 60_000],
  ]);
});

test('two startup timeouts return a startup failure without calling the model', async () => {
  const f = fixture(timedOut);
  assert.equal((await f.run()).kind, 'startup_timeout');
  assert.equal(f.steps.filter(([step]) => step === 'create').length, 2);
  assert.ok(!f.steps.some(([step]) => step === 'prompt'));
});

test('a model timeout after prompt submission does not start another harness', async () => {
  const f = fixture(async () => {}, () => new Promise(() => {}));
  assert.equal((await f.run({modelBudget: 5})).kind, 'timeout');
  assert.equal(f.steps.filter(([step]) => step === 'prompt').length, 1);
  assert.equal(f.steps.filter(([step]) => step === 'create').length, 1);
});

test('an unlimited model turn remains cancellable after the old deadline', async t => {
  t.mock.timers.enable({apis:['setTimeout']});
  let modelStarted;
  const ready = new Promise(resolve => { modelStarted = resolve; });
  const f = fixture(async () => {}, () => {
    modelStarted();
    return new Promise(() => {});
  });
  const outcome = f.run({modelBudget:null});
  await ready;
  t.mock.timers.tick(30 * 60_000);
  await Promise.resolve();
  assert.ok(!f.steps.some(([step]) => step === 'close'));
  f.control.abort();
  assert.equal((await outcome).kind, 'stopped');
  assert.deepEqual(f.steps.at(-1), ['close', 40_000]);
});

test('cancelling the startup closes it without starting the model', async () => {
  const f = fixture(() => new Promise(() => {}));
  const outcome = f.run();
  f.control.abort();
  assert.equal((await outcome).kind, 'stopped');
  assert.deepEqual(f.steps, [['create', 40_000], ['close', 40_000]]);
});

test('preserves the structured provider failure from the SDK terminal event', async () => {
  const f = fixture(async () => {}, async () => ({finishReason:'error',finalResponse:'',events:[
    {type:'turn/end',data:{reason:{kind:'error',error:{code:'HTTP_ERROR',message:'Upstream connection closed'}}}},
  ]}));
  assert.deepEqual(await f.run(), {kind:'error',answer:'',diagnostic:'HTTP_ERROR · Upstream connection closed'});
});
