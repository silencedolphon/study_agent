import {registerHooks} from 'node:module';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

// Repair only an otherwise valid coach_stage payload with a bare TeX command.
// Never guess missing structure or change already valid JSON or other tools.
export function repairStage(input){
  try {JSON.parse(input);return input;} catch {}
  const fixed=input.replace(/\\\\|\\(?:mathrm|mathbf|mathit|mathcal|mathbb|mathsf|operatorname|sqrt|cdot|left|right|alpha|gamma|delta|lambda|mu|sigma|pi|omega|partial|int|sum|infty|approx|leq|geq|overline|underbrace|displaystyle|dfrac|qquad|quad)(?![a-zA-Z])/g,
    m=>m==='\\\\'?m:'\\'+m);
  try {
    const data=JSON.parse(fixed);
    if(Array.isArray(data?.items) && data.items.length &&
       data.items.every(x=>x && typeof x.body==='string' && (x.slide || x.section_kind==='memory'))) return fixed;
  } catch {}
  return input;
}

// The pinned adapter validates tool JSON before the worker sees it. Hold only
// coach_stage deltas until block end so streamed arguments and validation agree.
// Use the same scoped preload as MCP timeouts. No dependency files are changed.
export function patchAdapter(source){
  const delta='block.json += argumentsDelta;';
  const stop='if (block.content.type === "tool-call" && block.json.length > 0) block.content.arguments = block.json;';
  if(!source.includes(delta)||!source.includes(stop)) return source;
  return source.replace(delta,delta+'\nif (isStudyStage(content)) return;')
    .replace(stop,stop+'\n'+
      'if (isStudyStage(block.content) && block.json.length) {\n'+
      '  const args=repairStage(block.json);\n'+
      '  block.content.arguments=args;\n'+
      '  yield {type:"tool-call-delta",index:block.index,id:block.content.id,argumentsDelta:args};\n'+
      '}\n')+
    '\nfunction isStudyStage(c){return c.type==="tool-call" && c.name==="mcp__study_desk__coach_stage";}\n'+
    repairStage.toString()+'\n';
}
if(process.env.STUDY_DSH_RUNTIME){
  const adapter=pathToFileURL(resolve(process.env.STUDY_DSH_RUNTIME,
    'node_modules/@deepseek-ai/dsh-llm-deepseek/lib/index.js')).href;
  registerHooks({load(url,context,nextLoad){
    const result=nextLoad(url,context);
    if(url===adapter && result.source!=null){
      const source=typeof result.source==='string'?result.source:Buffer.from(result.source).toString('utf8');
      return {...result,source:patchAdapter(source)};
    }
    return result;
  }});
}
