// Every startup attempt has its own SDK client. A timeout after submitting a
// prompt could leave work running in DeepSeek, so replay only the handshake.
export async function runTurn({
  createHarness, prompt, signal, isStartupTimeout, report, trace, startupBudget = 40_000, modelBudget = 105_000,
}){
  if (signal.aborted) return {kind: 'stopped'};
  let abort;
  const stopped = new Promise(resolve => {
    abort = () => resolve('stopped');
    signal.addEventListener('abort', abort, {once: true});
  });
  let harness, timer, phase = 'startup';
  try {
    const startupBudgets = [startupBudget, Math.round(startupBudget * 1.5)];
    for (const [index, budget] of startupBudgets.entries()){
      if (signal.aborted) return {kind: 'stopped'};
      harness = createHarness(budget);
      try {
        const outcome = await Promise.race([harness.start(), stopped]);
        if (outcome === 'stopped' || signal.aborted) return {kind: 'stopped'};
        break;
      } catch(error) {
        if (!isStartupTimeout(error)) throw error;
        if (index === startupBudgets.length - 1){
          return {kind: 'startup_timeout', diagnostic: String(error.message || error)};
        }
        report('retrying');
        const timedOut = harness;
        harness = undefined;
        await timedOut.close();
      }
    }
    if (signal.aborted) return {kind: 'stopped'};
    phase = 'model';
    report('model');
    const pending = [harness.run([{type: 'text', text: prompt}], trace ? {onNotification:trace} : undefined), stopped];
    if (modelBudget !== null){
      pending.push(new Promise(resolve => { timer = setTimeout(() => resolve('timeout'), modelBudget); }));
    }
    const outcome = await Promise.race(pending);
    if (typeof outcome === 'string') return {kind: outcome};
    const failure = outcome.finishReason === 'error' && outcome.events?.findLast(
      event => event.type === 'turn/end' && event.data.reason.kind === 'error',
    )?.data.reason.error;
    const diagnostic = failure && [failure.code, failure.message].filter(Boolean).join(' · ');
    return {kind: outcome.finishReason, answer: outcome.finalResponse, ...(diagnostic ? {diagnostic} : {})};
  } catch(error) {
    return {kind: phase === 'startup' ? 'startup_error' : 'error', diagnostic: String(error.message || error)};
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', abort);
    try { await harness?.close(); } catch { /* The dashboard still receives the turn result. */ }
  }
}
