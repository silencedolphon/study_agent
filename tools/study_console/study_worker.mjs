import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

export const name = 'study-worker';
export const inject = ['tools', 'subagents'];
export async function apply(ctx) {
  const module = resolve(process.env.STUDY_DSH_RUNTIME, 'node_modules/@deepseek-ai/dsh-tools/lib/index.js');
  const {defineTool} = await import(pathToFileURL(module));
  const endpoint = new URL('worker', process.env.STUDY_CONSOLE_MCP_URL);
  const maxWorkers = Number(process.env.STUDY_CONSOLE_MAX_SUBAGENTS);
  const workerModel = process.env.STUDY_CONSOLE_SUBAGENT_MODEL;
  const workerEffort = process.env.STUDY_CONSOLE_SUBAGENT_EFFORT;
  const agentOptions = {
    ...(workerModel && {model: workerModel}),
    ...(workerEffort && {reasoningEffort: workerEffort}),
  };
  async function bridge(values, signal){
    const response = await fetch(endpoint, {method:'POST', signal, headers:{'Content-Type':'application/json',
      Authorization:'Bearer '+process.env.STUDY_CONSOLE_MCP_TOKEN}, body:JSON.stringify(values)});
    const payload=await response.json();
    if (!response.ok) throw new Error(payload.error || '学习任务提交失败');
    return payload;
  }

  // Check the effective subagent model using the same catalog as the MCP client.
  async function canReadImages(exec){
    const route = exec.agent.session.requestHeader()?.config;
    const provider = route?.provider ?? exec.agent.options.provider;
    const model = workerModel || route?.model || exec.agent.options.model;
    try {
      if (!ctx.get('attachments')) return false;
      const info = await ctx.get('llm').resolveModelInfo(provider, model, exec.signal);
      return info.inputModalities?.includes('image') === true;
    } catch {
      exec.signal.throwIfAborted();
      return false;
    }
  }

  async function runWorker(taskId, exec, vision){
    let plan, child, stop;
    try {
      plan = await bridge({action:'begin', task_id:taskId, can_read_images:vision}, exec.signal);
      child = await ctx.subagents.startActivation({provider:'spawn',label:plan.label,delivery:'caller',signal:exec.signal,
        parent:exec.agent,maxDepth:1,agentOptions,prompt:[{type:'text',text:plan.prompt}]});
      stop = () => { void child.dispose().catch(()=>{}); };
      exec.signal.addEventListener('abort', stop, {once:true});
      if (exec.signal.aborted) stop();
      const result = await child.result;
      exec.signal.throwIfAborted();
      return await bridge({action:'finish', worker_id:plan.worker_id, status:result.stopReason || 'unknown'}, exec.signal);
    } catch (error) {
      exec.signal.throwIfAborted();
      const message = String(error?.message || error).slice(0, 480);
      if (plan) await bridge({action:'release', worker_id:plan.worker_id, diagnostic:message}, exec.signal).catch(()=>{});
      return {status:'failed', message};
    } finally {
      if (stop) exec.signal.removeEventListener('abort', stop);
      await child?.dispose().catch(()=>{});
    }
  }

  ctx.effect(()=>ctx.tools.register(defineTool({
    name:'study_worker',
    description:`同时派发一组独立任务给不同的原生 Harness 子代理。传入 study_plan 返回的 task_id，每批最多 ${maxWorkers} 个，返回各自的保存结果。`,
    parameters:{task_ids:{type:'array',items:{type:'string'},required:true}},
    output:{schema:{type:'array',items:{type:'object',additionalProperties:false,properties:{
      task_id:{type:'string',required:true},status:{type:'string',required:true},
      message:{type:'string',required:true},reason:{type:'string'}}}},
      render:(_args,value)=>[{type:'text',text:JSON.stringify(value)}]},
    isConcurrencySafe:()=>false,
    async execute({task_ids:taskIds}, exec){
      if (!exec.agent || exec.agent.session.header.parentSession) throw new Error('只有主代理可以派发学习任务');
      if (taskIds.length < 1 || taskIds.length > maxWorkers) throw new Error(`每批可派发 1–${maxWorkers} 名子代理`);
      if (new Set(taskIds).size !== taskIds.length) throw new Error('请勿重复传入同一个 task_id');
      const vision = await canReadImages(exec);
      return Promise.all(taskIds.map(async taskId => ({task_id:taskId, ...await runWorker(taskId, exec, vision)})));
    },
  })));
}
