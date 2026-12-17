// Offline checks for the scoped TeX recovery and incremental usage reader.
import assert from 'node:assert/strict';
import {mkdtempSync,writeFileSync,rmSync,mkdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {repairStage} from './study_console/lecture_json.mjs';
import {watchUsage} from './study_console/usage.mjs';

const valid=JSON.stringify({items:[{section_kind:'memory',body:'$\\mathrm{A}+\\mu$'}]});
const broken=valid.replace('\\\\mathrm','\\mathrm');
assert.equal(repairStage(broken),valid);
assert.equal(repairStage(valid),valid);
for(const s of [broken.slice(0,-1),broken.replace('memory','exam'),broken.replace('mathrm','unknown')])
  assert.equal(repairStage(s),s);
const dir=mkdtempSync(join(tmpdir(),'lecture-test-'));
try {
  const session=join(dir,'sessions','test');
  mkdirSync(session,{recursive:true});
  const rows=[{type:'session',parentSession:'main'},
    {type:'subagent/descriptor',data:{label:'test · 汇总'}},
    {type:'assistant/message',data:{usage:{inputTokens:5,outputTokens:4,cacheReadTokens:20,totalTokens:29}}}];
  writeFileSync(join(session,'session.v4.jsonl'),rows.map(x=>JSON.stringify(x)).join('\n')+'\n');
  let counts;
  const done=watchUsage(dir,x=>counts=x);
  done();done();
  assert.equal(counts.summary.sessions,1);
  assert.equal(counts.summary.totalTokens,29);
  assert.equal(counts.summary.cacheReadTokens,20);
}finally{rmSync(dir,{recursive:true,force:true});}
console.log('TeX escape and usage checks passed.');
